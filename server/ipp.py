# Author: Vagan Sarukhanov
# Company: Magnetoring LLC (Armenia)
# Email: vagan@magnetoring.am
# Date: 24.12.2026
"""Opt-in IPPS ingress. Payloads and dispatch belong to the existing print queue."""
import asyncio
import base64
from collections import deque
import hashlib
import hmac
import json
import re
import secrets
import struct
import time
import uuid

from fastapi import HTTPException, Request, Response

from . import objects, printing
from .ipp_codec import (Fault, MAX_HEADER, OPERATIONS, Reader, get, group, integer,
                        reply, require)
from .store import check, log, transaction

MEDIA = {"a3": b"iso_a3_297x420mm", "a4": b"iso_a4_210x297mm", "a5": b"iso_a5_148x210mm",
         "letter": b"na_letter_8.5x11in", "legal": b"na_legal_8.5x14in"}
FIELDS = {
    "media": ("media", 68, MEDIA),
    "orientation": ("orientation-requested", 35, {"portrait": 3, "landscape": 4}),
    "color": ("print-color-mode", 68, {"mono": b"monochrome", "color": b"color"}),
    "sides": ("sides", 68, {"simplex": b"one-sided", "long": b"two-sided-long-edge",
                            "short": b"two-sided-short-edge"}),
    "dpi": ("printer-resolution", 50, {n: integer(n)*2 + b"\x03" for n in (300, 600)}),
}
STATES = {
    "incoming": (4, b"job-incoming"), "held": (4, b"job-hold-until-specified"),
    "queued": (3, b"none"), "leased": (5, b"job-interpreting"),
    "dispatch": (5, b"job-printing"), "unknown": (6, b"processing-to-stop-point"),
    "cancelled": (7, b"job-canceled-by-user"), "expired": (8, b"aborted-by-system"),
    "failed": (8, b"aborted-by-system"), "submitted": (9, b"queued-in-device"),
}
START = time.monotonic()


def initialize(db, restored):
    db.execute("CREATE TABLE IF NOT EXISTS ipp_site(id INTEGER PRIMARY KEY CHECK(id=1), host TEXT)")
    db.execute("""CREATE TABLE IF NOT EXISTS ipp_keys(owner INTEGER PRIMARY KEY REFERENCES users,
                  alias TEXT UNIQUE NOT NULL, verifier BLOB NOT NULL)""")
    # pending=1 has no payload. Only print_jobs can be dispatched.
    db.execute("""CREATE TABLE IF NOT EXISTS ipp_links(
        number INTEGER PRIMARY KEY AUTOINCREMENT CHECK(number BETWEEN 1 AND 2147483647),
        job TEXT NOT NULL UNIQUE, owner INTEGER NOT NULL REFERENCES users, printer TEXT NOT NULL,
        ticket TEXT NOT NULL, caps TEXT NOT NULL, created INTEGER NOT NULL, pending INTEGER NOT NULL)""")
    if restored:
        db.execute("DELETE FROM ipp_site")
        db.execute("DELETE FROM ipp_keys")
        db.execute("DELETE FROM ipp_links WHERE pending=1")


def expire(db):
    db.execute("""DELETE FROM ipp_links WHERE
        (pending<>0 AND created < unixepoch()-600) OR
        (pending=0 AND NOT EXISTS (SELECT 1 FROM print_jobs WHERE id=ipp_links.job))""")


def site(db):
    row = db.execute("SELECT host FROM ipp_site WHERE id=1").fetchone()
    return row and row[0]


def info(db, user):
    row = db.execute("SELECT alias FROM ipp_keys WHERE owner=?", (user["id"],)).fetchone()
    return dict(host=site(db), login=row and row[0])


def hostname(request):
    host = request.headers.get("host", "").lower()
    check(len(request.headers.getlist("host")) == 1 and len(host) <= 259 and
          re.fullmatch(r"[a-z0-9][a-z0-9.-]*(?::443)?", host), "error.parameters")
    return host.removesuffix(":443")


def manage(db, user, op, request):
    uid = user["id"]
    result = {}
    if op in ("enable", "disable"):
        check(user["admin"], "error.admin", 403)
        if op == "enable":
            check(not site(db), "error.changed", 409)
            db.execute("INSERT INTO ipp_site VALUES(1,?)", (hostname(request),))
        else:
            db.execute("DELETE FROM ipp_site")
            db.execute("DELETE FROM ipp_keys")
            db.execute("DELETE FROM ipp_links WHERE pending=1")
    elif op in ("issue", "revoke"):
        db.execute("DELETE FROM ipp_keys WHERE owner=?", (uid,))
        db.execute("DELETE FROM ipp_links WHERE owner=? AND pending=1", (uid,))
        if op == "issue":
            check(site(db) == hostname(request), "error.denied", 403)
            alias, password = "ipp-" + secrets.token_hex(8), secrets.token_urlsafe(24)
            # A uniformly random 192-bit password, never a user-chosen password.
            db.execute("INSERT INTO ipp_keys VALUES(?,?,?)",
                       (uid, alias, hashlib.sha256(password.encode()).digest()))
            result = dict(login=alias, password=password)
    else:
        raise HTTPException(404, "error.operation")
    log(db, user["login"], "audit.ipp_" + op)
    return result


def credentials(header):
    if not header.lower().startswith("basic ") or len(header) > 160:
        return None
    try:
        pair = base64.b64decode(header[6:], validate=True)
    except ValueError:
        return None
    if not re.fullmatch(rb"ipp-[0-9a-f]{16}:[a-zA-Z0-9_-]{32}", pair):
        return None
    alias, password = pair.split(b":")
    return alias.decode(), hashlib.sha256(password).digest()


def authenticate(db, proof):
    if not proof:
        return None
    alias, digest = proof
    row = db.execute("""SELECT u.id,u.login,u.admin,k.verifier FROM users u
                        JOIN ipp_keys k ON u.id=k.owner
                        WHERE u.active=1 AND k.alias=?""", (alias,)).fetchone()
    valid = hmac.compare_digest(digest, row["verifier"] if row else bytes(32))
    return row if valid else None


def choices(p):
    caps = json.loads(p["caps"])
    fields = {}
    for key, (name, tag, mapping) in FIELDS.items():
        values = {mapping[v]: v for v in caps[key] if v in mapping}
        require(values, 0x0502)
        fields[key] = (name, tag, values)
    return fields, caps["copies"]


def describe(p, uri, limits):
    fields, copies = choices(p)
    attrs = [
        ("printer-uri-supported", 69, uri),
        ("printer-uuid", 69, ("urn:uuid:" + str(uuid.uuid5(uuid.NAMESPACE_URL, uri.decode()))).encode()),
        ("printer-name", 66, b"OfficeBridge " + p["id"][:8].encode()),
        ("printer-make-and-model", 65, b"OfficeBridge PDF"),
        ("printer-info", 65, b"OfficeBridge PDF"),
        ("uri-security-supported", 68, b"tls"), ("uri-authentication-supported", 68, b"basic"),
        ("printer-state", 35, 3), ("printer-state-reasons", 68, b"none"),
        ("printer-is-accepting-jobs", 34, b"\x01"),
        ("printer-up-time", 33, int(time.monotonic()-START)),
        ("ipp-versions-supported", 68, b"1.1", b"2.0"), ("operations-supported", 35, *OPERATIONS),
        ("charset-configured", 71, b"utf-8"), ("charset-supported", 71, b"utf-8"),
        ("natural-language-configured", 72, b"en"), ("generated-natural-language-supported", 72, b"en"),
        ("document-format-supported", 73, b"application/pdf"),
        ("document-format-default", 73, b"application/pdf"),
        ("color-supported", 34, bytes(["color" in fields["color"][2].values()])),
        ("multiple-document-jobs-supported", 34, b"\x00"),
        ("copies-supported", 51, integer(1)+integer(min(copies, limits["copies"], limits["impressions"]))),
        ("copies-default", 33, 1), ("compression-supported", 68, b"none"),
        ("print-quality-default", 35, 4), ("print-quality-supported", 35, 4),
        ("document-format-varying-attributes", 68, b"none"),
        ("job-creation-attributes-supported", 68, b"copies", *(v[0].encode() for v in fields.values())),
    ]
    for name, tag, values in fields.values():
        attrs.extend([(name+"-default", tag, next(iter(values))), (name+"-supported", tag, *values)])
    return group(4, *attrs)


def ticket_for(p, attrs, limits, saved=None):
    fields, copies = choices(p)
    ticket = dict(saved or {})
    for key, (name, tag, values) in fields.items():
        if saved and name not in attrs:
            continue
        value = get(attrs, name, tag, next(iter(values)))
        require(value in values, 0x040b)
        ticket[key] = values[value]
    ticket["copies"] = get(attrs, "copies", 33, ticket.get("copies", 1))
    require(1 <= ticket["copies"] <= min(copies, limits["copies"], limits["impressions"]), 0x040b)
    require(not saved or ticket == saved, 0x040e)
    require(get(attrs, "print-quality", 35, 4) == 4, 0x040b)
    require(get(attrs, "compression", 68, b"none") == b"none", 0x040f)
    require(get(attrs, "document-format", 73, b"application/pdf") == b"application/pdf", 0x040a)
    if get(attrs, "ipp-attribute-fidelity", 34) == b"\x01":
        allowed = {"attributes-charset", "attributes-natural-language", "printer-uri", "job-uri",
                   "job-id", "last-document", "requesting-user-name", "job-name", "document-name",
                   "document-format", "compression", "copies", "print-quality", "ipp-attribute-fidelity",
                   "requested-attributes", *(v[0] for v in fields.values())}
        require(attrs.keys() <= allowed, 0x040b)
    require(not attrs.keys() & {"page-ranges", "number-up", "job-hold-until", "finishings",
                                 "job-password", "job-password-encryption"}, 0x040b)
    return ticket


def job_group(uri, number, state):
    code, reason = STATES[state]
    attrs = [("job-id", 33, number), ("job-uri", 69, uri+b"/jobs/"+str(number).encode()),
             ("job-printer-uri", 69, uri), ("job-state", 35, code), ("job-state-reasons", 68, reason)]
    if state == "held":
        attrs.append(("job-state-message", 65, b"Possible duplicate. Review in OfficeBridge Web."))
    elif state == "submitted":
        attrs.append(("job-state-message", 65, b"Submitted to Windows spooler. Output unconfirmed."))
    return group(2, *attrs)


def target(attrs, uri):
    printer = get(attrs, "printer-uri", 69)
    job = get(attrs, "job-uri", 69)
    number = get(attrs, "job-id", 33)
    uris = (uri, uri.replace(b":443/", b"/"))
    if job is not None:
        prefix, sep, suffix = job.rpartition(b"/jobs/")
        require(sep and prefix in uris and re.fullmatch(rb"[1-9][0-9]{0,9}", suffix))
        require(number in (None, int(suffix)) and (printer is None or printer in uris))
        number = int(suffix)
    else:
        require(printer in uris)
    require(number is None or 0 < number <= 2147483647)
    return number


def link(db, user, p, ticket):
    job = secrets.token_hex(16)
    n = db.execute("""INSERT INTO ipp_links(job,owner,printer,ticket,caps,created,pending)
                      VALUES(?,?,?,?,?,unixepoch(),1)""",
                   (job, user["id"], p["id"], json.dumps(ticket, sort_keys=True), p["caps"])).lastrowid
    log(db, user["login"], "audit.print", job)
    return n, job


def lookup(db, number, user, printer, admin=False):
    row = db.execute("""SELECT * FROM ipp_links WHERE number=? AND printer=? AND (owner=? OR ?)""",
                     (number, printer, user["id"], admin and user["admin"])).fetchone()
    require(row, 0x0406)
    return row


def current(db, row):
    if row["pending"]:
        return "incoming" if row["pending"] == 1 else "cancelled"
    job = db.execute("SELECT state FROM print_jobs WHERE id=?", (row["job"],)).fetchone()
    require(job, 0x0406)
    return job[0]


def control(db, op, attrs, uri, p, user, limits, number, reservations, root):
    if op == 11:
        return describe(p, uri, limits)
    if op in (4, 5):
        ticket = ticket_for(p, attrs, limits)
        if op == 4:
            return b""
        printing.reserve(db, root, reservations, limits, 0)
        number, _ = link(db, user, p, ticket)
        return job_group(uri, number, "incoming")
    if op == 10:
        which = get(attrs, "which-jobs", 68, b"not-completed")
        require(which in (b"not-completed", b"completed", b"all"), 0x040b)
        count = get(attrs, "limit", 33, 100)
        require(count > 0)
        # Native listing always defaults to this identity, including for administrators.
        rows = db.execute("""SELECT l.number,CASE l.pending WHEN 1 THEN 'incoming'
            WHEN 2 THEN 'cancelled' ELSE j.state END AS status FROM ipp_links l
            LEFT JOIN print_jobs j ON j.id=l.job WHERE l.owner=? AND l.printer=?
            AND (? OR (status IN ('submitted','failed','expired','cancelled'))=?)
            ORDER BY l.number DESC LIMIT ?""",
            (user["id"], p["id"], which == b"all", which == b"completed", min(count, 500)))
        return b"".join(job_group(uri, r[0], r[1]) for r in rows)
    row = lookup(db, number, user, p["id"], admin=True)
    state = current(db, row)
    if op == 8:
        if state == "incoming":
            db.execute("UPDATE ipp_links SET pending=2 WHERE number=?", (number,))
            log(db, user["login"], "audit.print", row["job"])
        else:
            require(state in ("held", "queued", "leased", "dispatch"), 0x0404)
            job = db.execute("SELECT * FROM print_jobs WHERE id=?", (row["job"],)).fetchone()
            printing.cancel(db, job, user)
        return b""
    return job_group(uri, number, state)


def commit_document(db, user, p, ticket, obj, number):
    if number:
        row = lookup(db, number, user, p["id"])
        require(row["caps"] == p["caps"] and row["pending"] != 2, 0x0404)
        job = row["job"]
        if not row["pending"]:
            old = db.execute("SELECT sha,size FROM print_jobs WHERE id=?", (job,)).fetchone()
            require(old and tuple(old) == (obj.sha.hexdigest(), obj.size), 0x040e)
            return number, current(db, row)
    else:
        number, job = link(db, user, p, ticket)
    encoded = json.dumps(ticket, sort_keys=True)
    # A transport request ID can change on retry or be reused for a different document.
    duplicate = db.execute("""SELECT 1 FROM print_jobs j JOIN ipp_links l ON l.job=j.id
        WHERE j.owner=? AND j.printer=? AND j.ticket=? AND j.sha=?
        AND j.created>=unixepoch()-600 LIMIT 1""",
        (user["id"], p["id"], encoded, obj.sha.hexdigest())).fetchone()
    state = "held" if duplicate else "queued"
    printing.enqueue(db, user, p, "ipp:"+job, encoded, obj, jid=job, state=state)
    db.execute("UPDATE ipp_links SET pending=0 WHERE number=?", (number,))
    return number, state


def mount(app, path, root, identity, prepare, reservations, total, idle, cleanup):
    failures = deque()  # bounded by the global and per-alias windows
    active = set()

    @app.post("/api/native/{op}")
    async def settings(op: str, request: Request):
        with transaction(path) as db:
            user = identity(db, request)
            prepare(db)
            return manage(db, user, op, request)

    @app.post("/api/native/release/{job}")
    async def release(job: str, request: Request):
        with transaction(path) as db:
            user = identity(db, request)
            limits = prepare(db)
            row = db.execute("SELECT * FROM print_jobs WHERE id=? AND owner=? AND state='held'",
                             (printing.identifier(job), user["id"])).fetchone()
            check(row and site(db), "error.changed", 409)
            p = printing.validate(db, row["printer"], json.loads(row["ticket"]), limits)
            check(p["caps"] == row["capabilities"], "error.changed", 409)
            printing.update(db, row, "queued")
            log(db, user["login"], "audit.print", job)
        return {}

    async def process(request, printer, host, reader, header):
        _, op, _ = header
        uri = f"ipps://{host}:443/ipp/printers/{printer}".encode()
        authorization = request.headers.get("authorization", "")
        with transaction(path) as db:
            if site(db) != host:
                return Response(status_code=404)
            user = None
            if authorization or op != 11:
                now = time.monotonic()
                while failures and failures[0][0] <= now - 60:
                    failures.popleft()
                if not authorization:
                    return Response(status_code=401, headers={"WWW-Authenticate": 'Basic realm="OfficeBridge IPPS"'})
                proof = credentials(authorization)
                bucket = proof[0] if proof else "unknown"
                if len(failures) >= 300 or sum(k == bucket for _, k in failures) >= 30:
                    return Response(status_code=429, headers={"Retry-After": "60"})
                user = authenticate(db, proof)
                if not user:
                    failures.append((now, bucket))
                    return Response(status_code=401, headers={"WWW-Authenticate": 'Basic realm="OfficeBridge IPPS"'})
        require(op in OPERATIONS, 0x0501)
        attrs = await reader.attributes()
        number = target(attrs, uri)
        route_job = request.path_params.get("job_number")
        if route_job is not None:
            require(op in (6, 8, 9) and str(number) == route_job)
        require((number is not None) == (op in (6, 8, 9)))
        if op not in (2, 6):
            require(not reader.chunk and not await reader.next_chunk())
        length = request.headers.get("content-length")
        with transaction(path) as db:
            require(site(db) == host, 0x0403)
            if user:
                user = authenticate(db, proof)
                require(user, 0x0403)
            p = db.execute("SELECT * FROM print_printers WHERE id=? AND published=1", (printer,)).fetchone()
            require(p, 0x0406)
            limits = prepare(db)
            if op not in (2, 6):
                return reply(header, groups=control(db, op, attrs, uri, p, user, limits,
                                                    number, reservations, root))
            row = None
            if op == 6:
                require(get(attrs, "last-document", 34) == b"\x01", 0x0509)
                row = lookup(db, number, user, printer)
                require(row["pending"] != 2 and row["caps"] == p["caps"], 0x0404)
            ticket = ticket_for(p, attrs, limits, json.loads(row["ticket"]) if row else None)
            maximum = limits["pdf_mb"] * printing.MIB
            bound = int(length) - reader.used if length else maximum
            require(0 < bound <= maximum, 0x0408)
            slot = (user["id"], number or secrets.token_hex(16))
            require(slot not in reservations, 0x0507)
            replay = row is not None and row["pending"] == 0
            if not replay:
                bound = printing.reserve(db, root, reservations, limits, bound,
                                         replacing=bool(row), streaming=length is None)
            # Retries need only a digest. Never create a second payload or reserve another queue slot.
            require(len(reservations) < 4, 0x0507)
            reservations[slot] = 0 if replay else bound
        try:
            with objects.Pending(root) as obj:
                prefix = bytearray()
                async for part in reader.document():
                    require(obj.size + len(part) <= bound, 0x0408)
                    prefix.extend(part[:5-len(prefix)])
                    require(b"%PDF-".startswith(prefix), 0x0411)
                    if replay:
                        obj.sha.update(part)
                        obj.size += len(part)
                    else:
                        obj.write(part)
                require(prefix == b"%PDF-" and (not length or bound == obj.size), 0x0411)
                with transaction(path) as db:
                    require(site(db) == host and authenticate(db, proof), 0x0403)
                    require(prepare(db) == limits, 0x0404)
                    latest = printing.validate(db, printer, ticket, limits)
                    require(latest["caps"] == p["caps"], 0x0404)
                    jid, state = commit_document(db, user, p, ticket, obj, number)
                    return reply(header, groups=job_group(uri, jid, state))
        finally:
            reservations.pop(slot, None)

    @app.post("/ipp/printers/{printer}/jobs/{job_number}")
    @app.post("/ipp/printers/{printer}")
    async def gateway(printer: str, request: Request):
        if not re.fullmatch("[a-f0-9]{32}", printer) or request.url.query or \
                request.scope.get("raw_path") != request.url.path.encode():
            return Response(status_code=404)
        if request.headers.get("content-type", "").lower() != "application/ipp" or \
                request.headers.get("content-encoding"):
            return Response(status_code=415)
        if "job_number" in request.path_params and not re.fullmatch(
                "[1-9][0-9]{0,9}", request.path_params["job_number"]):
            return Response(status_code=404)
        host = hostname(request)
        length = request.headers.get("content-length")
        if (length is not None and not re.fullmatch("[0-9]{1,10}", length)) or \
                len(request.headers.getlist("authorization")) > 1:
            return Response(status_code=400)
        with transaction(path) as db:
            if site(db) != host:
                return Response(status_code=404)
        if len(active) >= 12:
            return Response(status_code=503)
        reader = Reader(request, idle, total)
        active.add(reader)
        header = None
        try:
            async with asyncio.timeout(total):
                header = struct.unpack(">2sHi", await reader.take(8))
                require(header[0] in (b"\x01\x01", b"\x02\x00"), 0x0503)
                require(header[2] > 0)
                if length:
                    require(int(length) <= MAX_HEADER + printing.MAXIMUM["pdf_mb"] * printing.MIB, 0x0408)
                response = await process(request, printer, host, reader, header)
                if header[1] == 8 and response.status_code == 200 and response.body[2:4] == b"\0\0":
                    cleanup()
                return response
        except TimeoutError:
            return Response(status_code=408)
        except Fault as fault:
            return reply(header, fault.status) if header else Response(status_code=400)
        except HTTPException as error:
            return reply(header, {413: 0x0507, 503: 0x0502}.get(error.status_code, 0x0404))
        finally:
            active.discard(reader)
