# Author: Vagan Sarukhanov
# Company: Magnetoring LLC (Armenia)
# Email: vagan@magnetoring.am
# Date: 24.12.2026

import hashlib
import json
import os
from pathlib import Path
import secrets
import sqlite3
import threading
from contextlib import contextmanager, ExitStack

import httpx
import pytest

from server import store, printing
from conftest import start_service

AGENT = "a"*32
PRINTER = "b"*32
PDF = b"%PDF-1.7\nsynthetic"
TICKET = dict(media="a4", orientation="portrait", color="mono", sides="simplex", dpi=300, copies=2)
CAPS = {k:list(v) for k,v in printing.OPTIONS.items()} | dict(media=["a4"],copies=120)
DEVICE = dict(id=PRINTER, name="Test Alpha", caps=CAPS)


def send(client, data=PDF, key=None, ticket=TICKET, entry=None):
    headers = {"X-Print-Key":key or secrets.token_hex(16), "X-Printer":PRINTER,
               "X-SHA256":hashlib.sha256(data).hexdigest(), "X-Ticket":json.dumps(ticket)}
    if entry:
        headers["X-Entry"] = str(entry)
    return client.post("/api/print/submit",headers=headers,content=b"" if entry else data)


def command(client, op, **args):
    return client.post("/api/print/"+op,json={"agent":AGENT,**args})


@pytest.fixture
def site(tmp_path_factory):
    with ExitStack() as stack:
        service = stack.enter_context(contextmanager(start_service)(tmp_path_factory, 1024, 800))
        url, tls, password, path = service

        def session(login=None):
            c = stack.enter_context(httpx.Client(base_url=url,verify=tls,trust_env=False,
                                    headers={"X-OfficeBridge":"1","X-Revision":"0"}))
            if login:
                c.post("/api/login",json=dict(login=login,password=password)).raise_for_status()
            return c

        admin = session("admin")
        for login in ("one","two"):
            admin.post("/api/user",json=dict(login=login,password=password)).raise_for_status()
        agent = session()
        agent.headers["Authorization"] = "Bearer "+admin.post("/api/token",json={}).json()["token"]
        command(agent,"publish",printers=[DEVICE]).raise_for_status()
        yield admin, session("one"), session("two"), agent, path


def test_permissions_and_limits(site):
    admin, one, two, agent, path = site
    assert command(one,"claim").status_code == 403
    assert command(agent,"claim",agent="c"*32).status_code == 403
    assert agent.get("/api/print").status_code == 403
    assert one.post("/api/print/limits",json=printing.DEFAULTS).status_code == 403
    assert send(one,b"hello").status_code == 400
    assert send(one,ticket=TICKET | {"copies":100}).status_code == 413
    assert send(one,ticket=TICKET | {"dpi":1200}).status_code == 409
    limits = printing.DEFAULTS | dict(waiting=1)
    admin.post("/api/print/limits",json=limits).raise_for_status()
    key = secrets.token_hex(16)
    job = send(one,key=key).raise_for_status().json()
    assert job == send(one,key=key).json()
    assert send(one,PDF+b"2",key).status_code == 409
    assert send(two).status_code == 413
    assert not two.get("/api/print").json()["jobs"]
    assert admin.get("/api/print").json()["jobs"][0]["login"] == "one"
    assert two.post("/api/print/cancel",json=job).status_code == 409
    lease = command(agent,"claim").json()
    one.post("/api/print/cancel",json=job).raise_for_status()
    assert command(agent,"permit",**job,attempt=lease["attempt"],pages=1).status_code == 409
    assert not list((path.parent/"print").iterdir())
    send(one).raise_for_status()
    uid = next(u["id"] for u in admin.get("/api/state").json()["users"] if u["login"]=="one")
    admin.post("/api/toggle",json=dict(id=uid)).raise_for_status()
    assert one.get("/api/print").status_code == 401
    assert not command(agent,"claim").json()
    send(two).raise_for_status()
    admin.post("/api/revoke",json={}).raise_for_status()
    assert command(agent,"claim").status_code == 401
    assert two.get("/api/print").json()["jobs"][0]["state"]=="cancelled"


def test_snapshot_and_leases(site):
    admin, one, two, agent, path = site
    def upload(data, replace=0):
        one.post("/api/upload?parent=0&replace="+str(replace),content=data,
                 headers={"X-Name":"sample.pdf","X-SHA256":hashlib.sha256(data).hexdigest()}
                 ).raise_for_status()
        state = one.get("/api/state").json()
        one.headers["X-Revision"] = str(state["revision"])
        return state["entries"][0]["id"]

    entry = upload(PDF)
    job = send(one,entry=entry).raise_for_status().json()
    upload(PDF+b"2",entry)
    assert send(one,entry=entry).status_code == 409
    first = command(agent,"claim").json()["attempt"]
    assert command(agent,"content",**job,attempt=first).content == PDF
    assert command(agent,"renew",**job,attempt=first).status_code == 200
    with store.transaction(path) as db:
        db.execute("UPDATE print_jobs SET deadline=1")
    attempt = command(agent,"claim").json()["attempt"]
    assert attempt != first
    assert command(agent,"permit",**job,attempt=first,pages=1).status_code == 404
    assert command(agent,"permit",**job,attempt=attempt,pages=501).status_code == 413
    assert command(agent,"permit",**job,attempt=attempt,pages=500).json()["granted"]
    assert command(agent,"permit",**job,attempt=attempt,pages=1).status_code == 409
    with store.transaction(path) as db:
        db.execute("UPDATE print_jobs SET deadline=1")
    assert not command(agent,"claim").json()
    assert one.get("/api/print").json()["jobs"][0]["state"]=="unknown"
    for _ in range(2):
        command(agent,"result",**job,attempt=attempt,state="submitted").raise_for_status()
    assert one.get("/api/state").json()["revision"] == 2


@pytest.mark.skipif(os.name!="nt",reason="Windows Agent")
def test_executor(site, tmp_path, monkeypatch):
    from agent import printing as worker
    admin, one, two, agent, path = site
    output = []

    @contextmanager
    def fake_decode(*args):
        yield [(1,1)],None

    def fake_spool(binding,ticket,sizes,stream,title,permit,record,cancelled):
        permit(len(sizes))
        record(47)
        assert not cancelled()
        output.append(title)
        if stream:
            for w,h in sizes:
                for y in range(0,h,256):
                    n = 4*w*min(h-y,256)
                    assert len(stream.read(n)) == n

    monkeypatch.setattr(worker.winprint,"spool",fake_spool)
    if os.getenv("OB_TEST_PDF"):
        data = Path(os.environ["OB_TEST_PDF"]).read_bytes()
    else:
        data = PDF
        monkeypatch.setattr(worker.winprint,"decode",fake_decode)
    send(one,data).raise_for_status()
    old = command(agent,"claim").json()
    with sqlite3.connect(tmp_path/"journal.db") as db:
        worker.journal(db)
        def run(job):
            return worker.execute(db,agent,AGENT,{PRINTER:{}},job,threading.Event())
        assert run(old) == "submitted"
        assert db.execute("SELECT spool,delivered FROM attempts").fetchone()==(47,1)
        with store.transaction(path) as server:
            server.execute("UPDATE print_jobs SET state='queued'")
        assert run(command(agent,"claim").json()) == "unknown"
        assert len(output) == 1
        send(one).raise_for_status()
        new = command(agent,"claim").json()
        next((path.parent/"print").iterdir()).write_bytes(b"X"*len(PDF))
        assert run(new) == "failed"
        assert one.get("/api/print").json()["jobs"][0]["reason"]=="integrity"
        assert len(output)==1


def _hang_after_start(pipe, op, args):
    import time
    from agent.winprint import _send
    with pipe:
        _send(pipe,"permit",1)
        pipe.recv_bytes()
        _send(pipe,"record",71)
        pipe.recv_bytes()
        time.sleep(60)


@pytest.mark.skipif(os.name!="nt",reason="Windows driver boundary")
def test_driver_hang(site,tmp_path,monkeypatch):
    from agent import printing as worker
    from agent.office_sync import Agent
    from concurrent.futures import ThreadPoolExecutor
    import time
    admin,one,two,agent,path=site
    send(one).raise_for_status()
    claim=command(agent,"claim").json()
    share=tmp_path/"share"
    profile=tmp_path/"profile"
    share.mkdir()
    profile.mkdir()
    sync=Agent(str(agent.base_url),agent.headers["Authorization"].split()[1],share,
               profile/"state.json",str(path.parent/"localhost.crt"),log=lambda _:None)

    @contextmanager
    def decode(*args):
        yield [(1,1)],None

    monkeypatch.setattr(worker.winprint,"decode",decode)
    monkeypatch.setattr(worker.winprint,"_driver",_hang_after_start)
    monkeypatch.setattr(worker.winprint,"DRIVER_TIMEOUT",3)
    ledger=profile/"ledger.sqlite"
    def execute():
        with sqlite3.connect(ledger) as db:
            worker.journal(db)
            return worker.execute(db,agent,AGENT,{PRINTER:{}},claim,threading.Event())
    with ThreadPoolExecutor(1) as pool:
        result=pool.submit(execute)
        for _ in range(100):
            if one.get("/api/print").json()["jobs"][0]["state"]=="dispatch":
                break
            time.sleep(.04)
        else:
            pytest.fail("No permit")
        (share/"sync.txt").write_bytes(b"concurrent")
        sync.cycle()
        assert one.get("/api/state").json()["entries"][0]["name"]=="sync.txt"
        assert not result.done()
        assert result.result(timeout=8)=="unknown"
    with sqlite3.connect(ledger) as db:
        worker.journal(db)
        assert db.execute("SELECT spool,result,delivered FROM attempts").fetchone()==(71,"unknown",1)
    assert one.get("/api/print").json()["jobs"][0]["state"]=="unknown"
    assert not command(agent,"claim").json()


def test_concurrent_queue(site):
    from concurrent.futures import ThreadPoolExecutor
    admin,one,two,agent,path=site
    admin.post("/api/print/limits",json=printing.DEFAULTS | dict(waiting=1)).raise_for_status()
    with ThreadPoolExecutor(2) as pool:
        replies=list(pool.map(lambda c:send(c,PDF.ljust(524288,b" ")),(one,two)))
        assert sorted(r.status_code for r in replies)==[200,413]
        claimed=list(pool.map(lambda _:command(agent,"claim").raise_for_status().json(),range(2)))
        assert sum(bool(row) for row in claimed)==1
    assert len(list((path.parent/"print").iterdir()))==1
    assert not list((path.parent/"print").glob("*.part"))


def test_trial_and_unpublished(tmp_path,monkeypatch):
    from fastapi.testclient import TestClient
    from server.app import application
    path=tmp_path/"officebridge.db"
    store.init(path)
    with store.transaction(path) as db:
        store.add_user(db,"admin","synthetic password",True)
    monkeypatch.setenv("OFFICEBRIDGE_TRIAL","1")
    with TestClient(application(path),base_url="https://testserver",headers={"X-OfficeBridge":"1"}) as c:
        c.post("/api/login",json=dict(login="admin",password="synthetic password")).raise_for_status()
        assert c.get("/api/state").status_code==200
        c.headers["Authorization"]="Bearer "+c.post("/api/token",json={}).json()["token"]
        for op in ("publish","claim","permit"):
            assert command(c,op,printers=[DEVICE]).status_code==503


@pytest.mark.skipif(os.name!="nt" or not os.getenv("OB_TEST_PDF"),reason="Optional isolated PDFium lab")
def test_decoder_bounds():
    from agent.winprint import decode
    import io
    data = Path(os.environ["OB_TEST_PDF"]).read_bytes()
    with pytest.raises(OverflowError):
        with decode(io.BytesIO(data),len(data),600,1):
            pytest.fail("Page bound bypassed")
    with pytest.raises(ValueError):
        with decode(io.BytesIO(PDF),len(PDF),600,2):
            pytest.fail("Invalid document accepted")
    with decode(io.BytesIO(data),len(data),600,500) as (sizes,stream):
        assert len(sizes)>1
        for w,h in sizes:
            for y in range(0,h,256):
                n=4*w*min(256,h-y)
                assert len(stream.read(n))==n


def test_outbox_and_paused_device(site, tmp_path, monkeypatch):
    from agent import printing as worker
    admin,one,two,agent,path = site
    job=send(one).raise_for_status().json()
    command(agent,"publish",printers=[dict(id=PRINTER,paused=True)]).raise_for_status()
    assert not command(agent,"claim").json()
    assert not one.get("/api/print").json()["printers"]
    command(agent,"publish",printers=[DEVICE]).raise_for_status()
    claim=command(agent,"claim").json()
    command(agent,"permit",**job,attempt=claim["attempt"],pages=1).raise_for_status()
    with sqlite3.connect(tmp_path/"ledger.sqlite") as db:
        worker.journal(db)
        with db:
            db.execute("INSERT INTO attempts(id,attempt,printer,spool) VALUES(?,?,?,47)",
                       (claim["id"],claim["attempt"],PRINTER))
        observed=[]
        monkeypatch.setattr(worker.winprint,"status",lambda b,n,title:observed.append((n,title)) or 16)
        worker.journal(db,{PRINTER:{"name":"synthetic"}})
        assert observed==[(47,"OfficeBridge "+claim["id"])]
        assert db.execute("SELECT evidence,result,delivered FROM attempts").fetchone()==(16,"unknown",0)
        worker.flush(db,agent,AGENT)
        assert db.execute("SELECT delivered FROM attempts").fetchone()==(1,)
    assert one.get("/api/print").json()["jobs"][0]["state"]=="unknown"
    assert not command(agent,"claim").json()


@pytest.mark.skipif(os.name!="nt",reason="Windows Agent")
def test_independent_worker(site, tmp_path, monkeypatch):
    from agent import printing as worker, windows
    import queue
    admin,one,two,agent,path=site
    config=dict(url=str(agent.base_url).rstrip("/"),secret="synthetic",cert=str(path.parent/"localhost.crt"))
    monkeypatch.setattr(windows,"decode",lambda *_:agent.headers["Authorization"].split()[1])
    monkeypatch.setattr(worker.winprint,"probe",lambda n:(n+"-id",CAPS))
    worker.configure(tmp_path,config["url"],["test-one","test-two"])
    saved=worker.selection(tmp_path,config["url"])
    saved["agent"]=AGENT
    worker.atomic(tmp_path/"printers.json",saved)
    worker.configure(tmp_path,config["url"],["test-two","test-one"])
    assert worker.selection(tmp_path,config["url"])==saved
    controller=worker.Controller(tmp_path,queue.Queue())
    controller.configure(config)
    assert controller.poll()
    try:
        assert controller.events.get(timeout=5)==("log","print.ready")
        assert len(one.get("/api/print").json()["printers"])==2
        assert one.get("/api/state").json()["revision"]==0
    finally:
        controller.configure()
        controller.thread.join(5)
    assert not controller.poll()


def test_verified_snapshot(tmp_path):
    from stage3_lab import Lab
    import runpy
    ops = runpy.run_path("packaging/server/manage.py")
    lab = Lab(tmp_path)
    instance = secrets.token_hex(16)
    (lab.data/"instance").write_text(instance)
    lab.start()
    try:
        admin = lab.login()
        token = admin.post("/api/token").json()["token"]
        worker = lab.login()
        worker.headers["Authorization"] = "Bearer "+token
        command(worker,"publish",printers=[DEVICE]).raise_for_status()
        send(admin).raise_for_status()
    finally:
        lab.stop()
    settings, backups = tmp_path/"settings",tmp_path/"backups"
    settings.mkdir()
    backups.mkdir()
    dest = ops["backup"](lab.data, settings, backups, instance)
    copy = dest/"data"
    assert not (lab.data/"print-restore").exists()
    assert ops["manifest"](copy)==json.loads((dest/"manifest.json").read_bytes())["data"]
    assert (copy/"print-restore").is_file()
    assert printing.initialize(copy/"officebridge.db")
    with store.transaction(copy/"officebridge.db") as db:
        assert db.execute("SELECT state FROM print_jobs").fetchone()[0]=="unknown"
        assert not db.execute("SELECT 1 FROM print_printers WHERE published").fetchone()
    next((lab.data/"print").iterdir()).write_bytes(b"damaged")
    with pytest.raises(SystemExit):
        ops["verify_data"](lab.data,instance)


def test_quota_and_ticket_change(site):
    admin,one,two,agent,path=site
    limits=printing.DEFAULTS | dict(quota_mb=1,impressions=3)
    admin.post("/api/print/limits",json=limits).raise_for_status()
    send(one,PDF.ljust(1024**2,b" ")).raise_for_status()
    assert send(two).status_code==413
    lease=command(agent,"claim").json()
    args=dict(id=lease["id"],attempt=lease["attempt"])
    assert command(agent,"permit",**args,pages=2).status_code==413
    changed=DEVICE | dict(caps=CAPS | dict(media=["a4","a5"]))
    command(agent,"publish",printers=[changed]).raise_for_status()
    assert command(agent,"permit",**args,pages=1).status_code==409
    command(agent,"publish",printers=[]).raise_for_status()
    assert one.get("/api/print").json()["jobs"][0]["state"]=="cancelled"


def test_browser(site):
    from playwright.sync_api import sync_playwright, expect
    admin, one, _, agent, path = site
    url = str(admin.base_url).rstrip("/")
    admin.post("/api/upload?parent=0&replace=0",content=PDF,
               headers={"X-Name":"sample.pdf","X-SHA256":hashlib.sha256(PDF).hexdigest()}
               ).raise_for_status()
    def forward(route):
        req = route.request
        if not req.url.startswith(url+"/"):
            return route.abort()
        reply = admin.request(req.method, req.url, headers=req.all_headers(),content=req.post_data_buffer)
        route.fulfill(status=reply.status_code, headers=dict(reply.headers),body=reply.content)

    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="msedge",headless=True)
        page = browser.new_page(locale="en-US")
        page.set_default_timeout(5000)
        page.route("**/*",forward)
        errors = []
        page.on("pageerror",lambda e: errors.append(str(e)))
        page.goto(url)
        page.get_by_role("button",name="Print PDF",exact=True).click()
        expect(page.locator("#list strong")).to_have_text("sample.pdf")
        page.locator("#list [name=dpi]").select_option("600")
        page.locator("#list button").click()
        expect(page.locator("#list strong")).to_have_text("Waiting")
        page.locator("#list button").click()
        expect(page.locator("#list strong")).to_have_text("Cancelled")
        page.locator("[data-tab=printers]").click()
        page.locator("#list input[type=file]").set_input_files(
            dict(name="test.pdf",mimeType="application/pdf",buffer=PDF))
        page.locator("#list button").click()
        expect(page.locator("#list strong")).to_have_count(2)
        for code in ("ru","hy","en"):
            page.locator("#language").select_option(code)
            expect(page.locator("#list strong")).to_have_count(2)
        page.locator("[data-tab=settings]").click()
        page.locator("#printLimits [name=hours]").fill("12")
        with page.expect_response("**/api/print/limits") as response:
            page.locator("#printLimits form button").click()
        assert response.value.ok and admin.get("/api/print").json()["limits"]["hours"]==12
        assert not errors
        browser.close()


def test_expiry_and_crash(site):
    admin, one, two, agent, path = site
    send(one).raise_for_status()
    with store.transaction(path) as db:
        db.execute("UPDATE print_jobs SET created=1")
    assert not command(agent,"claim").json()
    assert one.get("/api/print").json()["jobs"][0]["state"]=="expired"
    job = send(two).raise_for_status().json()
    attempt = command(agent,"claim").json()["attempt"]
    command(agent,"permit",**job,attempt=attempt,pages=2).raise_for_status()
    admin.post("/api/print/cancel",json=job).raise_for_status()
    assert command(agent,"progress",**job,attempt=attempt).json()["cancel"]
    assert two.get("/api/print").json()["jobs"][0]["state"]=="unknown"
    assert not command(agent,"claim").json()


def test_legacy_and_restore(tmp_path, monkeypatch):
    from server.app import application
    from fastapi.testclient import TestClient
    path = tmp_path/"officebridge.db"
    store.init(path)
    with store.transaction(path) as db:
        store.add_user(db,"admin","synthetic password",True)
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert "print_meta" not in tables
    application(path)
    store.init(path)
    assert printing.initialize(path)
    with store.transaction(path) as db:
        assert db.execute("PRAGMA user_version").fetchone()[0]==2
        assert db.execute("PRAGMA integrity_check").fetchone()[0]=="ok"
        assert not db.execute("PRAGMA foreign_key_check").fetchall()
        assert db.execute("SELECT version FROM print_meta").fetchone()[0]==1
        db.execute("UPDATE print_meta SET version=999")
    with TestClient(application(path),base_url="https://testserver",headers={"X-OfficeBridge":"1"}) as client:
        client.post("/api/login",json=dict(login="admin",password="synthetic password")).raise_for_status()
        assert client.get("/api/print").status_code==503
        assert client.get("/api/state").status_code==200
        assert client.post("/api/revoke",json={}).status_code==200
