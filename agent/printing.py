# Author: Vagan Sarukhanov
# Company: Magnetoring LLC (Armenia)
# Email: vagan@magnetoring.am
# Date: 24.12.2026
"""Independent outbound print loop and durable at-most-once handoff journal."""
import hashlib
import json
import os
import secrets
import sqlite3
import ssl
import tempfile
import threading
import time

import httpx

from . import winprint
from .office_sync import Message, atomic, info, origin


def diagnostic(exc, phase, key=""):
    """Keep document names, paths, exception text and credentials out of the UI."""
    ref = key[:8] if len(key)>=8 and all(c in "0123456789abcdef" for c in key[:8]) else "-"
    if isinstance(exc, winprint.DriverError):
        phase = exc.stage
        code = "timeout" if exc.timeout else ("Win32 "+str(exc.code) if exc.code else "driver")
        if phase=="confirmation" and not exc.timeout:
            code = "declined"
    elif isinstance(exc,httpx.HTTPStatusError):
        code = "HTTP "+str(exc.response.status_code)
    elif isinstance(exc,(httpx.TimeoutException,TimeoutError)):
        code = "timeout"
    elif isinstance(exc,httpx.TransportError):
        code = "transport"
    elif isinstance(exc,sqlite3.Error):
        code = "SQLite"
    elif isinstance(exc,PermissionError):
        code = "denied"
    elif isinstance(exc,InterruptedError):
        code = "interrupted"
    elif isinstance(exc,OSError) and type(getattr(exc,"winerror",None)) is int:
        code = "Win32 "+str(exc.winerror)
    else:
        code = "validation" if isinstance(exc,ValueError) else "error"
    return Message("print.diagnostic",dict(ref=ref,phase=phase,code=code))


def call(client, action, **data):
    return client.post("/api/print/"+action,json=data).raise_for_status().json()


def journal(db, bindings=None):
    with db:
        db.execute("""CREATE TABLE IF NOT EXISTS attempts(
            id TEXT PRIMARY KEY, attempt TEXT, printer TEXT, spool INTEGER,
            result TEXT, delivered INTEGER DEFAULT 0, created INTEGER DEFAULT (unixepoch()), evidence INTEGER)""")
        for key,printer,number in db.execute("""SELECT id,printer,spool FROM attempts
                                             WHERE result IS NULL AND spool IS NOT NULL""").fetchall():
            observe(db,(bindings or {}).get(printer),key,number)
        db.execute("UPDATE attempts SET result='unknown' WHERE result IS NULL")


def observe(db,binding,key,number):
    if binding:
        try:
            flags = winprint.status(binding,number,"OfficeBridge "+key)
        except Exception:
            return
        db.execute("UPDATE attempts SET evidence=? WHERE id=?", (flags,key))


def flush(db, client, agent):
    for key, attempt, result in db.execute("SELECT id,attempt,result FROM attempts WHERE delivered=0"):
        try:
            call(client,"result",agent=agent,id=key,attempt=attempt,state=result)
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code not in (404,409):
                raise
        with db:
            db.execute("UPDATE attempts SET delivered=1 WHERE id=?", (key,))


def execute(db, client, agent, bindings, job, stop, events=None):
    key, ticket = job["id"],job["ticket"]
    lease = dict(agent=agent,id=key,attempt=job["attempt"])
    if db.execute("SELECT 1 FROM attempts WHERE id=?", (key,)).fetchone():
        # A restored server may offer an already dispatched job under a new lease.
        call(client,"result",**lease,state="unknown")
        return "unknown"
    reason = "device"
    intent = False
    phase = "binding"

    def permit(pages):
        nonlocal intent, phase
        phase = "permit"
        if stop.is_set():
            raise InterruptedError
        with db:
            db.execute("INSERT INTO attempts(id,attempt,printer) VALUES(?,?,?)",
                       (key,job["attempt"],job["printer"]))
        intent = True
        try:
            grant = call(client,"permit",**lease,pages=pages)
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code in (403,404,409,413):
                with db:
                    db.execute("DELETE FROM attempts WHERE id=?", (key,))
                intent = False
            raise
        if grant.get("granted") is not True or stop.is_set():
            raise InterruptedError

    def record(number):
        nonlocal phase
        phase = "journal"
        with db:
            db.execute("UPDATE attempts SET spool=? WHERE id=?", (number,key))

    next_check = 0
    def cancelled():
        nonlocal next_check
        if time.monotonic() >= next_check:
            next_check = time.monotonic()+2
            try:
                return call(client,"progress",**lease)["cancel"]
            except httpx.HTTPStatusError:
                return True
            except httpx.TransportError:
                # Already authorized. A transient disconnect cannot restart the job.
                pass
        return False

    try:
        binding = bindings[job["printer"]]
        limits = job["limits"]
        reason = "integrity"
        phase = "download"
        if job["format"] != "application/pdf" or not 0 < job["size"] <= min(1024, limits["pdf_mb"])*1048576:
            raise ValueError
        directory = db.execute("PRAGMA database_list").fetchone()[2]
        with tempfile.TemporaryFile(dir=os.path.dirname(directory) or None) as f:
            sha = hashlib.sha256()
            deadline = time.monotonic()+45
            with client.stream("POST","/api/print/content",json=lease) as r:
                r.raise_for_status()
                for chunk in r.iter_bytes(262144):
                    if stop.is_set() or f.tell()+len(chunk)>job["size"]:
                        raise InterruptedError
                    if time.monotonic() > deadline:
                        call(client,"renew",**lease)
                        deadline = time.monotonic()+45
                    f.write(chunk)
                    sha.update(chunk)
            if f.tell()!=job["size"] or sha.hexdigest()!=job["sha"]:
                raise ValueError
            f.seek(0)
            reason = "pdf"
            phase = "PDF"
            maximum = min(limits["pages"],limits["impressions"]//ticket["copies"])
            with winprint.decode(f,job["size"],ticket["dpi"],maximum) as (sizes,stream):
                reason = "device"
                phase = "spool"
                winprint.spool(binding,ticket,sizes,stream,"OfficeBridge "+key,permit,record,cancelled)
                phase = "PDF.finish"
                if not intent:
                    raise RuntimeError
                with db:
                    number = db.execute("SELECT spool FROM attempts WHERE id=?", (key,)).fetchone()[0]
                    observe(db,binding,key,number)
        result = "submitted"
    except Exception as exc:
        if events is not None:
            events.put(("log",diagnostic(exc,phase,key)))
        if not intent:
            if isinstance(exc,httpx.TransportError) or stop.is_set():
                raise
            if isinstance(exc,OverflowError):
                reason="limit"
            call(client,"result",**lease,state="failed",reason=reason)
            return "failed"
        result = "unknown"
    with db:
        db.execute("UPDATE attempts SET result=? WHERE id=?", (result,key))
    flush(db, client, agent)
    return result


def selection(home, url):
    file = home/"printers.json"
    if file.exists():
        info(file)
        data = json.loads(file.read_bytes())
        if data["url"] == url:
            return data
    return dict(url=url,agent=secrets.token_hex(16),bindings={})


def configure(home, url, names):
    if len(names)>32:
        raise ValueError
    data = selection(home,url)
    selected = {}
    for name in names:
        fingerprint, _ = winprint.probe(name)
        key = next((k for k,v in data["bindings"].items() if v["fingerprint"]==fingerprint),
                   secrets.token_hex(16))
        selected[key]=dict(name=name,fingerprint=fingerprint)
    data["bindings"]=selected
    atomic(home/"printers.json", data)


def publication(bindings, events=None):
    printers=[]
    for key, binding in bindings.items():
        name=binding["name"]
        try:
            fingerprint,caps=winprint.probe(name)
            if fingerprint!=binding["fingerprint"]:
                raise ValueError
        except Exception as exc:
            if events is not None:
                events.put(("log",diagnostic(exc,"probe")))
            printers.append(dict(id=key,paused=True))
            continue
        # The local Windows queue path is never used as a remote device address.
        printers.append(dict(id=key,name=name.split(chr(92))[-1],caps=caps))
    return printers


def serve(home, config, stop, events):
    from . import windows
    previous=None
    def report(key):
        nonlocal previous
        if key!=previous:
            events.put(("log","print."+key))
            previous=key

    while not stop.is_set():
        phase = "profile"
        try:
            if not (home/"printers.json").exists() or not config.get("secret"):
                return
            url=origin(config["url"])
            info(home/"printers.json")
            data=json.loads((home/"printers.json").read_bytes())
            if data["url"]!=url:
                return
            agent=data["agent"]
            if len(agent)!=32 or any(ch not in "0123456789abcdef" for ch in agent):
                raise ValueError
            token=windows.decode(config["secret"],url)
            ctx=ssl.create_default_context(cafile=config.get("cert") or None)
            ledger=home/("print-"+agent+".sqlite")
            for suffix in ("","-journal","-wal","-shm"):
                item=ledger.with_name(ledger.name+suffix)
                if os.path.lexists(item):
                    info(item)
            db=sqlite3.connect(ledger)
            try:
                journal(db,data["bindings"])
                with httpx.Client(base_url=url,verify=ctx,trust_env=False,timeout=30,
                                  headers={"Authorization":"Bearer "+token,"X-OfficeBridge":"1"}) as client:
                    next_publish=0
                    while not stop.is_set():
                        phase = "ack"
                        flush(db,client,agent)
                        if time.monotonic()>=next_publish:
                            phase = "publish"
                            printers=publication(data["bindings"],events)
                            response=call(client,"publish",agent=agent,printers=printers)
                            if response.get("protocol")!=1:
                                raise ValueError
                            if not printers:
                                return
                            next_publish=time.monotonic()+60
                            report("device" if any(p.get("paused") for p in printers) else "ready")
                        phase = "claim"
                        job=call(client,"claim",agent=agent)
                        if job:
                            phase = "execute"
                            report(execute(db,client,agent,data["bindings"],job,stop,events))
                        else:
                            stop.wait(5)
            finally:
                db.close()
        except Exception as exc:
            events.put(("log",diagnostic(exc,phase)))
            report("offline" if isinstance(exc,httpx.TransportError) else "failed")
            stop.wait(12+secrets.randbelow(7))


class Controller:
    def __init__(self,home,events):
        self.home,self.events=home,events
        self.stop=threading.Event()
        self.thread=None
        self.pending=None

    def configure(self,config=None):
        self.pending=dict(config) if config else None
        self.stop.set()

    def poll(self):
        if self.thread and self.thread.is_alive():
            return True
        if self.pending:
            self.stop.clear()
            self.thread=threading.Thread(target=serve,args=(self.home,self.pending,self.stop,self.events))
            self.pending=None
            self.thread.start()
            return True
        return False
