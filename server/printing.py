# Author: Vagan Sarukhanov
# Company: Magnetoring LLC (Armenia)
# Email: vagan@magnetoring.am
# Date: 24.12.2026
"""Single-agent print queue. Only a granted attempt can cross the spool boundary."""
import asyncio
import json
import os
import sqlite3
import re
import secrets
import shutil
import time

from fastapi import HTTPException, Request
from fastapi.responses import StreamingResponse

from . import objects
from .store import check, transaction, log

MIB = 1024**2
DEFAULTS = dict(pdf_mb=128, pages=500, copies=99, impressions=1000, waiting=50,
                quota_mb=1024, hours=24, history=30)
OPTIONS = dict(orientation=("portrait", "landscape"), color=("mono", "color"),
               sides=("simplex", "long", "short"), dpi=(300, 600))
MAXIMUM = dict(pdf_mb=512, pages=10000, copies=9999, impressions=999999, waiting=500,
               quota_mb=999999, hours=8760, history=3650)
DDL = [
    """CREATE TABLE print_meta(id INTEGER PRIMARY KEY CHECK(id=1), version INTEGER,
       limits TEXT NOT NULL, agent TEXT, seen INTEGER, last_printer TEXT)""",
    """CREATE TABLE print_printers(id TEXT PRIMARY KEY, agent TEXT NOT NULL, name TEXT,
       caps TEXT, published INTEGER NOT NULL)""",
    """CREATE TABLE print_jobs(id TEXT PRIMARY KEY, owner INTEGER REFERENCES users(id),
       request_key TEXT, agent TEXT, printer TEXT, label TEXT, ticket TEXT, format TEXT,
       sha TEXT, size INTEGER, blob TEXT UNIQUE, created INTEGER, state TEXT, changed INTEGER,
       attempt TEXT, deadline INTEGER, reason TEXT, capabilities TEXT, cancel INTEGER DEFAULT 0,
       UNIQUE(owner,request_key))""",
    "CREATE INDEX print_wait ON print_jobs(state,created)",
]


def initialize(path):
    from . import ipp

    restore = path.parent / "print-restore"
    with transaction(path) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='print_meta'").fetchone():
            for sql in DDL:
                db.execute(sql)
            db.execute("INSERT INTO print_meta(id,version,limits) VALUES(1,1,?)", (json.dumps(DEFAULTS),))
        meta = db.execute("SELECT version FROM print_meta WHERE id=1").fetchone()
        if not meta or meta[0] != 1:
            return False
        if db.execute("PRAGMA foreign_key_check(print_jobs)").fetchone():
            return False
        ipp.initialize(db, restore.exists())
        db.execute("UPDATE print_meta SET seen=NULL")
        if restore.exists():
            objects.regular(restore)
            for job in db.execute("""SELECT * FROM print_jobs
                                 WHERE state IN ('held','queued','leased','dispatch')""").fetchall():
                update(db, job, "unknown")
            db.execute("UPDATE print_jobs SET attempt=NULL,deadline=NULL WHERE state='unknown'")
            db.execute("UPDATE print_printers SET published=0")
        for row in db.execute("SELECT * FROM print_jobs WHERE state IN ('held','queued','leased','dispatch')").fetchall():
            try:
                with objects.open_object(path.parent/"print", row["blob"]) as stream:
                    intact = objects.verify(stream, row["size"],row["sha"])
            except OSError:
                intact = False
            if not intact:
                update(db,row,"unknown" if row["state"]=="dispatch" else "failed","integrity")
    restore.unlink(missing_ok=True)
    return True


def identifier(value):
    check(isinstance(value, str) and re.fullmatch("[0-9a-f]{32}", value), "error.parameters")
    return value


def bounded(value, maximum):
    check(type(value) is int and 1 <= value <= maximum, "error.print_limit", 413)
    return value


def capabilities(caps):
    check(type(caps) is dict and set(caps) == {*OPTIONS, "media", "copies"}, "error.parameters")
    bounded(caps["copies"], 9999)
    for k, options in OPTIONS.items():
        values = caps[k]
        check(isinstance(values, list) and 0 < len(values) <= len(options)
              and all(type(x) is type(options[0]) and x in options for x in values), "error.parameters")
    media = caps["media"]
    check(isinstance(media, list) and 0 < len(media) <= 128 and all(
        type(x) is str and re.fullmatch(r"[a-z0-9_-]{1,60}", x) for x in media), "error.parameters")
    return json.dumps(caps, sort_keys=True)


def validate(db, printer, ticket, limits):
    p = db.execute("SELECT * FROM print_printers WHERE id=? AND published=1", (printer,)).fetchone()
    check(p and isinstance(ticket, dict) and set(ticket) == {*OPTIONS, "media", "copies"},
          "error.print_printer", 409)
    caps = json.loads(p["caps"])
    bounded(ticket["copies"], min(limits["copies"], caps["copies"], limits["impressions"]))
    for key in (*OPTIONS, "media"):
        check(type(ticket[key]) is type(caps[key][0]) and ticket[key] in caps[key], "error.print_printer", 409)
    return p


def update(db, job, state, reason=None):
    db.execute("UPDATE print_jobs SET state=?,reason=?,changed=unixepoch() WHERE id=?",
               (state, reason, job["id"]))
    log(db, "[system]", "audit.print", job["id"] + " " + state)


def sweep(db, limits):
    now = int(time.time())
    for job in db.execute("SELECT * FROM print_jobs WHERE state IN ('held','queued','leased','dispatch')").fetchall():
        if job["state"] == "dispatch":
            if job["deadline"] < now:
                update(db, job, "unknown")
        elif job["created"] + limits["hours"] * 3600 <= now:
            update(db, job, "expired")
        elif job["state"] == "leased" and job["deadline"] < now:
            update(db, job, "queued")
    db.execute("""DELETE FROM print_jobs WHERE state IN ('failed','cancelled','expired','submitted')
               AND changed < ?""", (now - limits["history"] * 86400,))


def limits_for(db):
    return json.loads(db.execute("SELECT limits FROM print_meta").fetchone()[0])


def revoke(db, owner=None):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='print_jobs'").fetchone():
        return
    version = db.execute("SELECT version FROM print_meta").fetchone()
    if not version or version[0] != 1:
        return
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='ipp_keys'").fetchone():
        if owner is None:
            db.execute("DELETE FROM ipp_links WHERE pending=1")
        else:
            db.execute("DELETE FROM ipp_keys WHERE owner=?", (owner,))
            db.execute("DELETE FROM ipp_links WHERE owner=? AND pending=1", (owner,))
    if owner is None:
        db.execute("UPDATE print_printers SET published=0")
        db.execute("UPDATE print_meta SET agent=NULL,seen=NULL")
    for job in db.execute("SELECT * FROM print_jobs WHERE state IN ('held','queued','leased','dispatch')").fetchall():
        if owner is None or owner == job["owner"]:
            update(db, job, "unknown" if job["state"] == "dispatch" else "cancelled")


def publish(db, agent, printers):
    check(type(printers) is list and len(printers) <= 32, "error.parameters")
    current = db.execute("SELECT agent FROM print_meta").fetchone()[0]
    check(current in (None, agent), "error.denied", 403)
    db.execute("UPDATE print_meta SET agent=?,seen=unixepoch()", (agent,))
    previous = {r[0] for r in db.execute("SELECT id FROM print_printers WHERE published=1")}
    db.execute("UPDATE print_printers SET published=0")
    ids = set()
    for item in printers:
        check(isinstance(item, dict), "error.parameters")
        key, name = identifier(item.get("id")), item.get("name")
        if item.get("paused") is True:
            check(key not in ids, "error.parameters")
            ids.add(key)
            db.execute("UPDATE print_printers SET published=2 WHERE id=? AND agent=?", (key,agent))
            continue
        check(key not in ids and isinstance(name, str) and name.isprintable()
              and 0 < len(name) <= 120, "error.parameters")
        ids.add(key)
        caps = capabilities(item.get("caps"))
        old = db.execute("SELECT * FROM print_printers WHERE id=?", (key,)).fetchone()
        check(not old or old["agent"] == agent, "error.denied", 403)
        if key not in previous or old["caps"] != caps or name != old["name"]:
            log(db, "[system]", "audit.print", key)
        previous.discard(key)
        db.execute("""INSERT INTO print_printers VALUES(?,?,?,?,1) ON CONFLICT(id) DO UPDATE
                   SET name=excluded.name,caps=excluded.caps,published=1""", (key, agent, name, caps))
    for key in previous:
        log(db, "[system]", "audit.print", key)
    for job in db.execute("""SELECT * FROM print_jobs WHERE state IN ('held','queued','leased') AND
                         printer IN (SELECT id FROM print_printers WHERE published=0)""").fetchall():
        update(db, job, "cancelled")


def worker(db, op, agent, data, limits):
    if op == "publish":
        publish(db, agent, data.get("printers"))
        return {"protocol": 1}
    check(db.execute("SELECT 1 FROM print_meta WHERE agent=?", (agent,)).fetchone(), "error.denied", 403)
    db.execute("UPDATE print_meta SET seen=unixepoch()")
    if op == "claim":
        if db.execute("SELECT 1 FROM print_jobs WHERE state IN ('leased','dispatch')").fetchone():
            return {}
        job = db.execute("""SELECT j.* FROM print_jobs j JOIN users u ON u.id=j.owner AND u.active
            JOIN print_printers p ON p.id=j.printer AND p.published=1
            WHERE j.agent=? AND j.state='queued'
            ORDER BY j.printer IS (SELECT last_printer FROM print_meta), j.created,j.rowid LIMIT 1""",
            (agent,)).fetchone()
        if job is None:
            return {}
        attempt = secrets.token_hex(16)
        db.execute("UPDATE print_meta SET last_printer=?", (job["printer"],))
        db.execute("""UPDATE print_jobs SET state='leased',attempt=?,deadline=unixepoch()+180
                   WHERE id=?""", (attempt, job["id"]))
        return dict(id=job["id"], attempt=attempt, printer=job["printer"], ticket=json.loads(job["ticket"]),
                    size=job["size"], sha=job["sha"], format=job["format"], limits=limits)
    job = db.execute("SELECT * FROM print_jobs WHERE id=? AND agent=? AND attempt=?",
                     (identifier(data.get("id")), agent, identifier(data.get("attempt")))).fetchone()
    check(job, "error.missing", 404)
    if op == "progress":
        return {"cancel":bool(job["cancel"]) or job["state"] != "dispatch"}
    if op == "result":
        state = data.get("state")
        check(state in ("failed", "submitted", "unknown"), "error.parameters")
        if job["state"] == state:
            return {}
        check((job["state"] == "leased" and state in ("unknown","failed")) or
              (job["state"] in ("dispatch", "unknown") and state != "failed"), "error.changed", 409)
        reason = data.get("reason")
        check(reason in (None, "pdf", "limit", "device", "integrity"), "error.parameters")
        update(db, job, state, reason)
        return {}
    check(job["state"] == "leased", "error.changed", 409)
    if op == "renew":
        db.execute("UPDATE print_jobs SET deadline=unixepoch()+180 WHERE id=?", (job["id"],))
        return {}
    check(op == "permit", "error.operation", 404)
    check(db.execute("SELECT 1 FROM users WHERE id=? AND active", (job["owner"],)).fetchone(),
          "error.denied", 403)
    ticket = json.loads(job["ticket"])
    target = validate(db, job["printer"], ticket, limits)
    check(target["caps"] == job["capabilities"], "error.print_printer",409)
    pages = bounded(data.get("pages"), limits["pages"])
    bounded(pages * ticket["copies"], limits["impressions"])
    bounded(job["size"], limits["pdf_mb"] * MIB)
    update(db, job, "dispatch")
    db.execute("UPDATE print_jobs SET deadline=unixepoch()+900 WHERE id=?", (job["id"],))
    return {"granted": True}


def reserve(db, root, reservations, limits, length, *, replacing=False, streaming=False):
    count, used = db.execute("""SELECT count(*),coalesce(sum(size),0) FROM print_jobs
                                WHERE state IN ('held','queued','leased')""").fetchone()
    busy = db.execute("SELECT coalesce(sum(size),0) FROM print_jobs WHERE state='dispatch'").fetchone()[0]
    pending = db.execute("SELECT count(*) FROM ipp_links WHERE pending=1").fetchone()[0]
    reserved = sum(reservations.values())
    available = min(limits["quota_mb"] * MIB - used - busy, shutil.disk_usage(root).free - 64 * MIB)
    # A Create-Job slot is already counted until its Send-Document commits.
    uploads = sum(not isinstance(key, int) for _, key in reservations)
    if streaming:
        length = min(length, available - reserved)
        check(length > 0, "error.print_limit", 413)
    check(len(reservations) < 4 and count + pending + uploads - replacing < limits["waiting"]
          and reserved + length <= available, "error.print_limit", 413)
    return length


def enqueue(db, user, p, key, encoded, obj, *, jid=None, state="queued"):
    jid = jid or secrets.token_hex(16)
    obj.publish()
    db.execute("""INSERT INTO print_jobs(id,owner,request_key,agent,printer,label,ticket,format,
        sha,size,blob,created,state,changed,capabilities) VALUES(?,?,?,?,?,?,?,'application/pdf',
        ?,?,?,unixepoch(),?,unixepoch(),?)""",
        (jid,user["id"],key,p["agent"],p["id"],p["name"],encoded,obj.sha.hexdigest(),obj.size,
         obj.key,state,p["caps"]))
    log(db,user["login"],"audit.print",jid)
    return jid


def cancel(db, job, user):
    if job["state"] == "dispatch":
        db.execute("UPDATE print_jobs SET cancel=1 WHERE id=?", (job["id"],))
        update(db, job, "unknown")
    else:
        update(db, job, "cancelled")
    log(db, user["login"], "audit.print", job["id"])


def mount(app, path, identity, body, receive_upload, total, idle):
    from . import ipp
    root = objects.directory(path.parent / "print")
    ready = initialize(path) and os.getenv("OFFICEBRIDGE_TRIAL") != "1"
    reservations = {}

    def prepare(db):
        check(ready, "error.print_unavailable", 503)
        limits = limits_for(db)
        sweep(db, limits)
        ipp.expire(db)
        return limits

    def cleanup():
        if not ready or reservations:
            return
        with transaction(path) as db:
            prepare(db)
            keep = {r[0] for r in db.execute(
                "SELECT blob FROM print_jobs WHERE state IN ('held','queued','leased','dispatch')")}
        for item in root.iterdir():
            if re.fullmatch(r"[a-f0-9]{32}(\.part)?", item.name) and item.name not in keep:
                objects.discard(item)

    cleanup()
    if ready:
        ipp.mount(app, path, root, identity, prepare, reservations, total, idle, cleanup)

    @app.get("/api/print")
    async def status(request: Request):
        with transaction(path) as db:
            user = identity(db, request)
            limits = prepare(db)
            printers = [dict(id=r["id"], name=r["name"], caps=json.loads(r["caps"]))
                        for r in db.execute("SELECT * FROM print_printers WHERE published=1 ORDER BY name")]
            jobs = [dict(r, ticket=json.loads(r["ticket"])) for r in db.execute("""
                SELECT j.id,j.label,j.ticket,j.created,j.changed,j.state,j.reason,u.login,
                (SELECT number FROM ipp_links WHERE job=j.id) AS ipp FROM print_jobs j
                JOIN users u ON u.id=j.owner WHERE j.owner=? OR ?
                ORDER BY j.state IN ('held','queued','leased','dispatch') DESC, j.rowid DESC LIMIT 501""",
                (user["id"], user["admin"]))]
            seen = db.execute("SELECT seen FROM print_meta").fetchone()[0]
            return dict(printers=printers, jobs=jobs, native=ipp.info(db, user), limits=limits, maximum=MAXIMUM, protocol=1,
                        seen=seen, stale=not seen or time.time()-seen>90)

    @app.post("/api/print/submit")
    async def submit(request: Request):
        h = request.headers
        key = identifier(h.get("x-print-key"))
        printer = identifier(h.get("x-printer"))
        sha = h.get("x-sha256", "")
        check(re.fullmatch("[a-f0-9]{64}", sha), "error.parameters")
        try:
            ticket = json.loads(h.get("x-ticket", ""))
            source = int(h.get("x-entry", "0"))
            length = int(h.get("content-length", "0"))
        except (ValueError, RecursionError):
            raise HTTPException(400, "error.parameters") from None
        check(0 <= source < 2**63 and not h.get("transfer-encoding"), "error.parameters")
        encoded = json.dumps(ticket, sort_keys=True)
        with transaction(path) as db:
            user = identity(db, request)
            limits = prepare(db)
            owner = user["id"]
            old = db.execute("SELECT * FROM print_jobs WHERE owner=? AND request_key=?", (owner,key)).fetchone()
            if old:
                check((old["sha"], old["printer"], old["ticket"]) == (sha, printer, encoded),
                      "error.changed", 409)
                return {"id": old["id"]}
            validate(db, printer, ticket, limits)
            if source:
                row = db.execute("SELECT * FROM entries WHERE id=? AND folder=0 AND trash IS NULL", (source,)).fetchone()
                check(row and row["sha"] == sha and not length, "error.changed", 409)
                length = row["size"]
            bounded(length, limits["pdf_mb"]*MIB)
            check((owner,key) not in reservations, "error.changed", 409)
            reserve(db, root, reservations, limits, length)
        reservations[owner,key] = length
        try:
            with objects.Pending(root) as obj:
                if source:
                    def copy():
                        src = objects.open_object(path.parent/"objects", row["object_key"])
                        try:
                            while block := src.read(objects.CHUNK):
                                check(obj.size+len(block) <= length, "error.integrity")
                                obj.write(block)
                        finally:
                            objects.release(src)
                    await asyncio.to_thread(copy)
                else:
                    await receive_upload(request, obj, length, total, idle)
                check(obj.size == length and obj.sha.hexdigest() == sha, "error.integrity")
                obj.file.flush()
                with obj.temp.open("rb") as f:
                    check(f.read(5) == b"%PDF-", "error.print_pdf")
                with transaction(path) as db:
                    check(identity(db, request)["id"] == owner, "error.denied", 403)
                    check(limits_for(db) == limits, "error.changed", 409)
                    p = validate(db, printer, ticket, limits)
                    if source:
                        check(db.execute("""SELECT 1 FROM entries WHERE id=? AND trash IS NULL
                              AND object_key=? AND sha=?""", (source,row["object_key"],sha)).fetchone(),
                              "error.changed", 409)
                    jid = enqueue(db, user, p, key, encoded, obj)
            return {"id": jid}
        finally:
            reservations.pop((owner,key),None)

    @app.post("/api/print/{op}")
    async def command(op: str, request: Request):
        try:
            data = json.loads(await body(request, 65536))
        except (ValueError, RecursionError):
            raise HTTPException(400, "error.parameters") from None
        check(isinstance(data, dict), "error.parameters")
        with transaction(path) as db:
            if op in ("limits", "cancel"):
                user = identity(db, request, admin=op=="limits")
                prepare(db)
                if op == "limits":
                    check(set(data) == set(DEFAULTS), "error.parameters")
                    for k,v in data.items():
                        bounded(v, MAXIMUM[k])
                    db.execute("UPDATE print_meta SET limits=?", (json.dumps(data),))
                    log(db,user["login"],"audit.print_policy")
                else:
                    job = db.execute("SELECT * FROM print_jobs WHERE id=? AND (owner=? OR ?)",
                                     (identifier(data.get("id")), user["id"], user["admin"])).fetchone()
                    check(job and job["state"] in ("held","queued","leased","dispatch"), "error.changed",409)
                    cancel(db, job, user)
                result = {}
            else:
                check(request.headers.get("authorization"), "error.agent_only",403)
                identity(db, request, agent=True)
                limits = prepare(db)
                agent = identifier(data.get("agent"))
                if op == "content":
                    job = db.execute("""SELECT * FROM print_jobs WHERE id=? AND agent=? AND attempt=?
                                     AND state='leased'""", (identifier(data.get("id")),agent,
                                     identifier(data.get("attempt")))).fetchone()
                    check(job, "error.missing",404)
                    f = objects.open_object(root, job["blob"])
                    def chunks():
                        try:
                            while block := f.read(objects.CHUNK):
                                yield block
                        finally:
                            objects.release(f)
                    return StreamingResponse(chunks(), media_type="application/pdf",
                                             headers={"Content-Length":str(job["size"])})
                result = worker(db, op, agent, data, limits)
        if op in ("cancel","result") and not reservations:
            cleanup()
        return result

    async def maintenance():
        while True:
            await asyncio.sleep(60)
            if not reservations:
                try:
                    cleanup()
                except (OSError, sqlite3.Error):
                    pass
    return maintenance
