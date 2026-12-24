# Author: Vagan Sarukhanov
# Company: Magnetoring LLC (Armenia)
# Email: vagan@magnetoring.am
# Date: 24.12.2026
"""Independent wire fixtures against the loopback HTTPS server, no physical output."""
import base64
import hashlib
import sqlite3
import struct
import pytest

from test_printing import site, command, send, PDF, PRINTER, DEVICE, AGENT
from server import printing, store

HOST = "print.example.invalid"
PATH = "/ipp/printers/" + PRINTER
URI = ("ipps://" + HOST + ":443" + PATH).encode()
HEAD = {"Host": HOST, "Content-Type": "application/ipp"}


def field(name, tag, value):
    name = name.encode()
    if type(value) is int:
        value = struct.pack(">i", value)
    return struct.pack(">BH", tag, len(name))+name+struct.pack(">H", len(value))+value


def frame(op, attrs=b"", data=b"", uri=URI, rid=31):
    return (struct.pack(">BBHi", 2, 0, op, rid)+b"\x01"+
            field("attributes-charset", 71, b"utf-8")+field("attributes-natural-language", 72, b"en")+
            field("printer-uri", 69, uri)+field("requesting-user-name", 66, b"admin")+attrs+b"\x03"+data)


def issue(client):
    key = client.post("/api/native/issue", headers={"Host":HOST}, json={}).raise_for_status().json()
    return "Basic "+base64.b64encode((key["login"]+":"+key["password"]).encode()).decode()


def post(client, data, auth=None, path=PATH):
    headers = HEAD.copy()
    if auth:
        headers["Authorization"] = auth
    request = client.build_request("POST", path, headers=headers, content=data)
    request.headers.pop("X-OfficeBridge", None)
    request.headers.pop("cookie", None)
    return client.send(request)


def ipp(client, auth, op, attrs=b"", data=b"", status=0, **kw):
    r = post(client, frame(op, attrs, data, **kw), auth)
    assert r.status_code == 200 and r.headers["content-type"] == "application/ipp", r.content[:80]
    assert r.content[:8] == struct.pack(">BBHi", 2, 0, status, kw.get("rid", 31)), r.content[:80]
    assert r.content.endswith(b"\x03")
    return r.content


def job(n):
    return field("job-id", 33, n)


LAST = field("last-document", 34, b"\x01")
FORMAT = field("document-format", 73, b"application/pdf")


@pytest.fixture
def native(site):
    admin, one, two, agent, path = site
    assert post(one, frame(11)).status_code == 404
    assert one.post("/api/native/enable", headers=HEAD).status_code == 403
    admin.post("/api/native/enable", headers=HEAD).raise_for_status()
    return site, issue(one), issue(two)


def test_discovery_and_security(native):
    (admin, one, two, agent, path), a, b = native
    out = ipp(one, None, 11)
    assert URI in out and b"application/pdf" in out and b"image/" not in out
    assert b"Test Alpha" not in out and AGENT.encode() not in out
    for op in (2,4,5,6,8,9,10):
        assert post(one, frame(op)).status_code == 401
    assert post(agent, frame(10)).status_code == 401
    assert post(one, frame(11), path=PATH+"/").status_code == 404
    for uri in (URI+b"?a", URI+b"/", URI.replace(b"443", b"80"), URI.replace(b"ipps", b"ipp")):
        ipp(one, a, 11, uri=uri, status=0x400)
    assert post(one, frame(11), path=PATH+"?secret=no").status_code == 404
    missing = PATH.replace(PRINTER, "d"*32)
    assert post(one, frame(11), path=missing).content[2:4] == b"\x04\x00"
    absent = URI.replace(PRINTER.encode(), b"d"*32)
    assert post(one, frame(11, uri=absent), path=missing).content[2:4] == b"\x04\x06"
    replacement = issue(one)
    assert post(one, frame(10), replacement).status_code == 200
    assert post(one, frame(10), a).status_code == 401
    one.post("/api/native/revoke",json={}).raise_for_status()
    assert post(one, frame(10), replacement).status_code == 401
    assert one.get("/api/print").json()["native"]["login"] is None
    ipp(two,b,4)
    uid = next(u["id"] for u in admin.get("/api/state").json()["users"] if u["login"]=="two")
    admin.post("/api/toggle",json=dict(id=uid)).raise_for_status()
    assert post(one,frame(4),b).status_code == 401
    admin.post("/api/native/disable",json={}).raise_for_status()
    assert post(one,frame(11)).status_code == 404
    assert send(one).status_code == 200


def test_native_to_protocol_one(native):
    (admin, one, two, agent, path), a, b = native
    attrs = (b"\x02"+field("orientation-requested",35,4)+field("print-color-mode",68,b"color")+
             field("copies",33,2)+field("sides",68,b"two-sided-long-edge")+
             field("printer-resolution",50,struct.pack(">iiB",600,600,3)))
    ipp(one,a,4,FORMAT+attrs)
    assert job(1) in ipp(one,a,5,attrs)
    assert job(2) in ipp(two,b,5)
    assert job(1) in ipp(one,a,10) and job(2) not in ipp(one,a,10)
    for op in (6,8,9):
        ipp(two,b,op,job(1)+(LAST if op==6 else b""),status=0x406)
    ipp(two,b,8,job(2))
    ipp(two,b,6,job(2)+LAST,PDF,status=0x404)
    ipp(one,a,6,job(1),PDF,status=0x509)
    data = frame(6,job(1)+LAST+FORMAT,PDF)
    r = post(one,(data[i:i+1] for i in range(len(data))),a)
    assert job(1) in r.content, r.content
    assert job(1) in ipp(one,a,6,job(1)+LAST,PDF,rid=111)
    ipp(one,a,6,job(1)+LAST,PDF+b"2",status=0x40e)
    assert not two.get("/api/print").json()["jobs"]
    jobs=admin.get("/api/print").json()["jobs"]
    assert len(jobs)==1 and jobs[0]["login"]=="one" and jobs[0]["ipp"]==1
    assert printing.initialize(path)
    lease = command(agent,"claim").json()
    assert lease["ticket"] == dict(orientation="landscape",dpi=600,media="a4",color="color",copies=2,sides="long")
    assert lease["printer"]==PRINTER and lease["sha"]==hashlib.sha256(PDF).hexdigest()
    ref = dict(id=lease["id"],attempt=lease["attempt"])
    assert command(agent,"content",**ref).content==PDF
    assert command(agent,"permit",**ref,pages=1).json()["granted"]
    command(agent,"result",**ref,state="submitted").raise_for_status()
    assert b"queued-in-device" in ipp(one,a,9,job(1))
    assert b"queued-in-device" in ipp(one,a,6,job(1)+LAST,PDF)
    assert not command(agent,"claim").json()
    with sqlite3.connect(path) as db:
        assert db.execute("PRAGMA user_version").fetchone()==(2,)
        assert db.execute("SELECT version FROM print_meta").fetchone()==(1,)
        assert not db.execute("PRAGMA foreign_key_check").fetchall()


def test_retry_and_routing(native):
    (admin, one, two, agent, path), a, b = native
    second = "f"*32
    command(agent,"publish",printers=[DEVICE,DEVICE | dict(id=second,name="Other")]).raise_for_status()
    assert job(1) in ipp(one,a,2,FORMAT,PDF)
    assert b"Possible duplicate" in ipp(one,a,2,FORMAT,PDF,rid=99)
    other = PATH.replace(PRINTER,second)
    assert post(one,frame(9,job(1),uri=URI.replace(PRINTER.encode(),second.encode())),a,other).content[2:4]==b"\x04\x06"
    jobs=one.get("/api/print").json()["jobs"]
    held=next(j for j in jobs if j["state"]=="held")
    ipp(one,a,8,job(1))
    assert not command(agent,"claim").json()
    url="/api/native/release/"+held["id"]
    assert two.post(url,json={}).status_code==409
    one.post(url,json={}).raise_for_status()
    assert one.post(url,json={}).status_code==409
    assert command(agent,"claim").json()["id"]==held["id"]
    ipp(one,a,8,job(2))
    assert job(3) in ipp(one,a,2,FORMAT,PDF+b"x")
    assert job(4) in ipp(two,b,2,FORMAT,PDF)
    assert job(4) in ipp(two,b,10) and job(3) not in ipp(two,b,10)


def test_bounds(native):
    (admin, one, two, agent, path), a, b = native
    assert post(one,b"short",a).status_code==400
    ipp(one,a,0x12,status=0x501)
    ipp(one,a,4,field("copies",33,1)*2,status=0x400)
    ipp(one,a,4,field("copies",33,100),status=0x40b)
    ipp(one,a,4,field("media",68,b"na_legal_8.5x14in"),status=0x40b)
    ipp(one,a,4,field("document-format",73,b"image/jpeg"),status=0x40a)
    ipp(one,a,2,FORMAT,b"invalid",status=0x411)
    ipp(one,a,4,b"\x44\xff\xff",status=0x409)
    ipp(one,a,4,data=b"extra",status=0x400)
    admin.post("/api/print/limits",json=printing.DEFAULTS | dict(waiting=1,pdf_mb=1)).raise_for_status()
    ipp(one,a,2,FORMAT,PDF+b"x"*1048576,status=0x408)
    ipp(one,a,5)
    assert send(two).status_code==413
    ipp(one,a,5,status=0x507)
    with store.transaction(path) as db:
        db.execute("UPDATE ipp_links SET created=1")
    assert send(two).status_code==200
    ipp(one,a,9,job(1),status=0x406)
    for _ in range(30):
        assert post(one,frame(10),"Basic bad").status_code==401
    assert post(one,frame(10),"Basic bad").status_code==429
    ipp(two,b,10)



def test_cancel_revoke_and_restore(native):
    (admin, one, two, agent, path), a, b = native
    ipp(one,a,5)
    address = field("job-uri",69, URI+b"/jobs/1")
    assert job(1) in post(one, frame(9,address), a, PATH+"/jobs/1").content
    assert post(one, frame(9,address), a, PATH+"/jobs/2").content[2:4]==b"\x04\x00"
    one.post("/api/native/revoke",json={}).raise_for_status()
    assert post(one,frame(6,job(1)+LAST,PDF),a).status_code==401
    ipp(one,issue(one),9,job(1),status=0x406)
    ipp(two,b,2,FORMAT,PDF)
    ipp(two,b,2,FORMAT,PDF)
    assert job(2) in ipp(two,b,10) and job(3) in ipp(two,b,10)
    (path.parent/"print-restore").touch()
    assert printing.initialize(path)
    assert post(two,frame(10),b).status_code==404
    assert not command(agent,"claim").json()
    with store.transaction(path) as db:
        assert not db.execute("SELECT 1 FROM ipp_keys").fetchone()
        assert {r[0] for r in db.execute("SELECT state FROM print_jobs")}=={"unknown"}


def test_stream_revocation_and_limits(native):
    (admin, one, two, agent, path), a, b = native
    import time
    def chunks():
        yield frame(2,FORMAT,PDF)
        until = time.monotonic()+3
        while not list((path.parent/"print").glob("*.part")):
            assert time.monotonic()<until
            time.sleep(.02)
        one.post("/api/native/revoke",json={}).raise_for_status()
        yield b"tail"
    assert post(two,chunks(),a).content[2:4]==b"\x04\x03"
    assert not list((path.parent/"print").iterdir())
    assert not command(agent,"claim").json()
    admin.post("/api/print/limits",json=printing.DEFAULTS | dict(pdf_mb=1,quota_mb=1)).raise_for_status()
    ipp(two,b,2,FORMAT,PDF.ljust(1024**2,b" "))
    ipp(two,b,2,FORMAT,PDF,status=0x507)
    assert send(one).status_code==413


def test_native_browser(site):
    from playwright.sync_api import sync_playwright, expect
    admin, _, _, _, _ = site
    url = str(admin.base_url).rstrip("/")
    def forward(route):
        req = route.request
        if not req.url.startswith(url+"/"):
            return route.abort()
        headers = req.all_headers()
        headers["host"] = HOST
        if "origin" in headers:
            headers["origin"] = "https://"+HOST
        response = admin.request(req.method, req.url, headers=headers, content=req.post_data_buffer)
        route.fulfill(status=response.status_code, headers=dict(response.headers), body=response.content)
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="msedge",headless=True)
        page = browser.new_page(locale="en-US")
        page.set_default_timeout(5000)
        page.route("**/*",forward)
        page.on("dialog", lambda d: d.accept())
        page.goto(url)
        page.locator("[data-tab=settings]").click()
        page.get_by_text("Enable IPPS", exact=True).click()
        expect(page.get_by_text("Disable IPPS", exact=True)).to_be_visible()
        page.locator("[data-tab=printers]").click()
        page.locator(".nativePrint summary").click()
        expect(page.locator(".nativePrint code")).to_have_text(URI.decode())
        page.get_by_text("Generate print password",exact=True).click()
        expect(page.locator(".nativePrint input")).to_be_visible()
        page.locator(".nativePrint").get_by_text("Revoke", exact=True).click()
        expect(page.locator(".nativePrint input")).to_have_count(0)
        for lang in ("ru","hy","en"):
            page.locator("#language").select_option(lang)
            expect(page.locator(".nativePrint summary")).to_be_visible()
        browser.close()


def test_wire_boundaries_and_session_guards(native):
    (admin, one, two, agent, path), a, b = native
    assert one.post(PATH,headers={"Host":HOST},content=frame(11)).status_code==415
    assert one.post(PATH,headers=HEAD | {"Origin":"https://"+HOST},content=frame(11)).status_code==404
    assert one.post(PATH,headers=HEAD | {"Host":"wrong.example.invalid"},content=frame(11)).status_code==404
    assert post(one,frame(11).replace(b"utf-8",b"ascii")).content[2:4]==b"\x04\x0d"
    ipp(one,a,4,field("job-name",66,b"a\x03b"))
    ipp(one,a,4,field("job-id",33,0),status=0x400)
    ipp(one,a,4,field("copies",33,b"x"),status=0x400)
    ipp(one,a,4,field("copies",33,1)+field("copies",33,2),status=0x400)
    ipp(one,a,4,field("job-name",66,b"x"*32767)+field("document-name",66,b"x"*32767),status=0x408)
    ipp(one,a,4,field("requested-attributes",68,b"all")+field("",68,b"copies"))
    ipp(one,a,5)
    ipp(one,a,6,job(1)+LAST+b"\x02"+field("copies",33,3),PDF,status=0x40e)
    assert not one.get("/api/print").json()["jobs"]
    assert admin.get("/api/compatibility").json()==dict(server_version="0.2.1",api_min=1,api_max=1,schema_version=2)
    assert one.get("/api/print").json()["protocol"]==1


def test_idle_timeout():
    import asyncio
    from server.ipp_codec import Reader

    class Stalled:
        async def stream(self):
            yield b"123"
            await asyncio.sleep(10)

    with pytest.raises(TimeoutError):
        asyncio.run(Reader(Stalled(),.01,2).take(8))


def test_chunked_quota_fidelity_and_private_credentials(native):
    (admin, one, two, agent, path), a, b = native
    admin.post("/api/print/limits", json=printing.DEFAULTS | dict(quota_mb=1)).raise_for_status()
    ipp(one, a, 4, field("ipp-attribute-fidelity",34,b"\x01")+
        field("unsupported-option",68,b"extra"),status=0x40b)
    result = post(one, iter([frame(2,FORMAT),PDF]), a)
    assert job(1) in result.content
    assert command(agent,"claim").json()["printer"] == PRINTER
    ipp(one,a,8,job(1))
    assert not list((path.parent/"print").iterdir())
    raw = base64.b64decode(a[6:]).partition(b":")[2]
    with store.transaction(path) as db:
        assert len(db.execute("SELECT verifier FROM ipp_keys LIMIT 1").fetchone()[0])==32
        assert not any(raw in line.encode() for line in db.iterdump())
    assert raw not in one.get("/api/print").content
    assert raw not in ipp(one,a,9,job(1))


def test_unmodified_agent_contract(native, tmp_path, monkeypatch):
    import os
    if os.name != "nt":
        pytest.skip("Windows Agent")
    from agent import printing as worker
    from contextlib import contextmanager
    import threading
    (_, one, _, agent, path), a, _ = native
    outputs = []

    @contextmanager
    def decode(*args):
        yield [(1, 1)], None

    def spool(binding, ticket, sizes, stream, title, permit, record, cancelled):
        permit(len(sizes))
        record(1)
        assert not cancelled()
        outputs.append(ticket)

    monkeypatch.setattr(worker.winprint, "decode", decode)
    monkeypatch.setattr(worker.winprint, "spool", spool)
    ipp(one,a,2,FORMAT+b"\x02"+field("copies",33,2)+field("orientation-requested",35,4), PDF)
    with sqlite3.connect(tmp_path/"journal.db") as db:
        worker.journal(db)
        lease=command(agent,"claim").json()
        assert worker.execute(db,agent,AGENT,{PRINTER:{}},lease,threading.Event())=="submitted"
    assert len(outputs)==1 and outputs[0]["copies"]==2 and outputs[0]["orientation"]=="landscape"
    assert b"queued-in-device" in ipp(one,a,9,job(1))
