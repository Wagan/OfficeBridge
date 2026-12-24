# Author: Vagan Sarukhanov
# Company: Magnetoring LLC (Armenia)
# Email: vagan@magnetoring.am
# Date: 23.12.2026
"""DAV integration over a local verified TLS connection and synthetic data."""
import hashlib
import ssl
from urllib.parse import quote
from xml.etree import ElementTree

import httpx
import pytest

from conftest import start_service
from server import store


LOCK = b"""<D:lockinfo xmlns:D="DAV:"><D:lockscope><D:exclusive/></D:lockscope>
<D:locktype><D:write/></D:locktype></D:lockinfo>"""


@pytest.fixture
def drive(tmp_path_factory, monkeypatch):
    monkeypatch.setenv("OFFICEBRIDGE_WEBDAV", "1")
    server = start_service(tmp_path_factory, 1024, 800)
    url, tls, password, path = next(server)
    with store.transaction(path) as db:
        store.add_user(db, "alice", password)
    with httpx.Client(base_url=url, verify=tls, trust_env=False, auth=("alice", password)) as dav, \
            httpx.Client(base_url=url, verify=tls, trust_env=False, headers={"X-OfficeBridge": "1"}) as api:
        api.post("/api/login", json=dict(login="admin", password=password)).raise_for_status()
        yield dav, api, path, password
    next(server, None)


def state(api):
    data = api.get("/api/state").raise_for_status().json()
    api.headers["X-Revision"] = str(data["revision"])
    return data


def lock(dav, path, seconds=120):
    result = dav.request("LOCK", path, content=LOCK, headers={
        "Timeout": f"Second-{seconds}", "Depth": "0", "Content-Type": "application/xml"})
    return result.raise_for_status().headers["lock-token"]


def test_disabled_by_default(client):
    assert client.request("PROPFIND", "/dav/").status_code == 404


def test_authentication_and_paths(drive):
    dav, api, _, password = drive
    assert "DAV" in dav.options("/").headers["ms-author-via"]
    assert dav.options("/dav").headers["dav"] == "1, 2"
    assert api.get("/dav/").status_code == 401  # Browser cookie is insufficient.
    assert dav.get("/dav/", auth=("alice", "wrong")).status_code == 401
    assert dav.get("/dav/", auth=None, headers={"Authorization": "Bearer synthetic"}).status_code == 401
    assert dav.put("/dav/x", content=b"a", headers={"Origin": "https://example.invalid"}).status_code == 403
    for name in ("%2e%2e", "a%2fb", "a%5Cb", "CON", "%252e%252e", "x%20"):
        assert dav.put("/dav/"+name, content=b"x").status_code == 400
    assert dav.request("PROPFIND", "/dav/", headers={"Depth": "infinity"}).status_code == 403
    assert dav.request("PROPFIND", "/dav/", headers={"Depth": "0"},
                       auth=("admin", password)).status_code == 207
    data = state(api)
    assert data["webdav"] and not data["entries"]
    key = next(x["id"] for x in data["users"] if x["login"] == "alice")
    api.post("/api/toggle", json={"id": key}).raise_for_status()
    assert dav.put("/dav/new", content=b"x").status_code == 401


def test_distinct_escaped_paths(drive):
    dav, _, _, _ = drive
    parent = quote("/dav/First folder")
    nested = parent + "/" + quote("Вторая  папка")
    for folder in (parent, nested):
        dav.request("MKCOL", folder).raise_for_status()
        listing = dav.request("PROPFIND", folder, headers={"Depth": "0"}).raise_for_status()
        assert ElementTree.fromstring(listing.content).find(".//{DAV:}href").text == folder + "/"
    names = ("plain.txt", "a b.txt", "a%20b.txt", "a+b.txt", "Отчёт 1 & #50%.xlsx")
    files = {nested + "/" + quote(name): name.encode() for name in names}
    for path, data in files.items():
        assert dav.put(path, content=data).status_code == 201
    listing = dav.request("PROPFIND", nested + "/", headers={"Depth": "1"}).raise_for_status()
    hrefs = {e.text for e in ElementTree.fromstring(listing.content).iter("{DAV:}href")}
    assert hrefs == set(files) | {nested + "/"}
    for path, data in files.items():
        assert dav.head(path).headers["content-length"] == str(len(data))
        assert dav.get(path, headers={"Translate": "f"}).content == data
    original = nested + "/a%20b.txt"
    copy = parent + "/" + quote("Копия 1.txt")
    dav.request("COPY", original, headers={"Destination": copy}).raise_for_status()
    assert dav.get(copy).content == files[original]
    for invalid in ("a%2fb", "a%255Cb", "%252e%252e", "bad%20", "%FF"):
        assert dav.request("MOVE", copy, headers={"Destination": parent + "/" + invalid}).status_code == 400
    assert dav.get(copy).content == files[original]


def test_namespace_and_recycle(drive):
    dav, api, _, _ = drive
    folder = "/dav/Документы"
    name = folder+"/Նամակ 1.docx"
    assert dav.request("MKCOL", folder).status_code == 201
    assert dav.put(name, content=b"original").status_code == 201
    assert dav.get(name.upper().replace("DAV", "dav")).content == b"original"
    listing = dav.request("PROPFIND", folder+"/", headers={"Depth": "1"})
    assert listing.status_code == 207
    assert quote(name) in [e.text for e in ElementTree.fromstring(listing.content).iter("{DAV:}href")]
    assert dav.head(name).headers["content-length"] == "8"
    assert dav.get(name, headers={"Range": "bytes=1-3"}).content == b"rig"
    for dest in ("https://other.invalid/dav/new", "/api/file", "/dav/%2e%2e/x"):
        assert dav.request("MOVE", name, headers={"Destination": dest}).is_error
    dest = str(dav.base_url).rstrip("/") + "/dav/copy"
    dav.request("COPY", name, headers={"Destination": dest}).raise_for_status()
    assert dav.get("/dav/copy").content == b"original"
    dav.request("MOVE", "/dav/copy", headers={"Destination": quote(folder+"/new")}).raise_for_status()
    assert dav.get(folder+"/new").content == b"original"
    assert dav.request("MOVE", folder, headers={"Destination": quote(folder+"/sub")}).is_error
    assert dav.delete(folder).status_code == 204
    data = state(api)
    assert data["revision"] == 5 and len(data["entries"]) == 1
    assert data["entries"][0]["trash"] and data["used"] == 16
    assert any(e["action_id"] == "audit.copy" and e["actor"] == "alice" for e in data["events"])
    api.post("/api/restore", json={"id": data["entries"][0]["id"]}).raise_for_status()
    assert dav.get(name).content == b"original"


def test_replace_conditions_and_quota(drive):
    dav, api, path, _ = drive
    f = "/dav/book.xlsx"
    etag = dav.put(f, content=b"A"*600).raise_for_status().headers["etag"]
    assert dav.put(f, content=b"B").status_code == 412
    assert dav.put(f, content=b"B", headers={"If-None-Match": "*"}).is_error
    assert dav.put(f, content=b"B"*600, headers={"If-Match": etag}).status_code == 507
    assert dav.put("/dav/big", content=b"B"*801).status_code == 413
    assert dav.get(f).content == b"A"*600
    dav.put(f, content=b"B", headers={"If-Match": etag}).raise_for_status()
    assert dav.put(f, content=b"C", headers={"If-Match": etag}).status_code == 412
    assert dav.get(f).content == b"B"
    assert state(api)["revision"] == 2
    assert not list((path.parent/"pending").iterdir())


@pytest.mark.parametrize("filename", ["Book.xlsx", "Рабочая книга 1.xlsx"])
def test_lock_across_clients_and_temporary_save(drive, filename):
    dav, api, _, password = drive
    f = "/dav/" + filename
    dav.put(f, content=b"one").raise_for_status()
    token = lock(dav, f)
    cond = {"If": f"({token})"}
    assert dav.request("LOCK", f, headers=cond).status_code == 200
    assert dav.request("LOCK", f, headers=cond, auth=("admin", password)).is_error
    assert dav.delete(f.lower()).is_error
    assert dav.put(f, content=b"two", headers=cond, auth=("admin", password)).is_error
    data = state(api)
    key = data["entries"][0]["id"]
    assert api.post("/api/trash", json={"id": key}).status_code == 409
    headers = {"X-Name": quote(filename), "X-SHA256": hashlib.sha256(b"bad").hexdigest()}
    assert api.post(f"/api/upload?replace={key}", headers=headers, content=b"bad").status_code == 409
    assert dav.get(f).content == b"one"
    dav.put(f, content=b"two", headers=cond).raise_for_status()
    dav.put("/dav/save.tmp", content=b"three").raise_for_status()
    dest = str(dav.base_url).rstrip("/") + quote(f)
    move = {"Destination": dest, "Overwrite": "T", "If": f"<{dest}> ({token})"}
    dav.request("MOVE", "/dav/save.tmp", headers=move).raise_for_status()
    assert dav.get(f).content == b"three"
    assert dav.request("UNLOCK", f, headers={"Lock-Token": token}).status_code == 204
    assert dav.get("/dav/save.tmp").status_code == 404
    assert any(row["trash"] for row in state(api)["entries"])


def test_lock_new_file_and_empty_upload(drive):
    dav, api, _, _ = drive
    path = "/dav/new.docx"
    token = lock(dav, path)
    assert dav.get(path).content == b""
    dav.put(path, content=b"saved", headers={"If": f"({token})"}).raise_for_status()
    dav.request("UNLOCK", path, headers={"Lock-Token": token}).raise_for_status()
    assert dav.put("/dav/empty", content=b"").status_code == 201
    assert state(api)["revision"] == 3


def test_agent_and_browser_share_the_same_revision(drive, tmp_path):
    from agent.office_sync import Agent
    dav, api, path, _ = drive
    token = api.post("/api/token").raise_for_status().json()["token"]
    folder, profile = tmp_path/"share", tmp_path/"profile"
    folder.mkdir()
    profile.mkdir()
    agent = Agent(str(dav.base_url).rstrip("/"), token, folder, profile/"state.json",
                  str(path.parent/"localhost.crt"), log=lambda _: None)
    state(api)
    dav.put("/dav/report.docx", content=b"from DAV").raise_for_status()
    assert api.post("/api/mkdir", json={"name": "stale"}).status_code == 409
    agent.cycle()
    report = folder/"report.docx"
    assert report.read_bytes() == b"from DAV"
    report.write_bytes(b"from agent")
    lock_token = lock(dav, "/dav/report.docx")
    with pytest.raises(httpx.HTTPStatusError) as error:
        agent.cycle()
    assert error.value.response.status_code == 409
    assert report.read_bytes() == b"from agent"
    assert dav.get("/dav/report.docx").content == b"from DAV"
    dav.request("UNLOCK", "/dav/report.docx", headers={"Lock-Token": lock_token}).raise_for_status()
    agent.cycle()
    assert dav.get("/dav/report.docx").content == b"from agent"
    key = state(api)["entries"][0]["id"]
    assert api.get(f"/api/file/{key}").content == b"from agent"
    api.post("/api/rename", json={"id": key, "name": "final.docx"}).raise_for_status()
    assert dav.get("/dav/final.docx").content == b"from agent"
    assert api.get("/api/compatibility").json() == {
        "server_version": "0.1.3", "api_min": 1, "api_max": 1, "schema_version": 2}


def test_folder_locks_expiry_and_timestamp(drive):
    import time
    dav, api, _, _ = drive
    dav.request("MKCOL", "/dav/dir").raise_for_status()
    name = "/dav/dir/f"
    dav.put(name, content=b"data").raise_for_status()
    key = next(x["id"] for x in state(api)["entries"] if x["folder"])
    token = lock(dav, name)
    assert api.post("/api/rename", json={"id": key, "name": "new"}).status_code == 409
    assert dav.delete("/dav/DIR").is_error
    dav.request("UNLOCK", name, headers={"Lock-Token": token}).raise_for_status()
    token = lock(dav, "/dav/dir", 1)
    assert api.post("/api/mkdir", json={"parent": key, "name": "other"}).status_code == 409
    time.sleep(1.05)
    assert dav.request("LOCK", "/dav/dir", headers={"If": f"({token})"}).status_code == 412
    api.post("/api/mkdir", json={"parent": key, "name": "other"}).raise_for_status()
    body = b"""<D:propertyupdate xmlns:D="DAV:" xmlns:Z="urn:schemas-microsoft-com:">
    <D:set><D:prop><Z:Win32LastModifiedTime>Wed, 23 Dec 2026 10:00:00 GMT</Z:Win32LastModifiedTime>
    </D:prop></D:set></D:propertyupdate>"""
    result = dav.request("PROPPATCH", name, content=body, headers={"Content-Type": "application/xml"})
    assert result.status_code == 207 and "200 OK" in result.text
    assert dav.head(name).headers["last-modified"] == "Wed, 23 Dec 2026 10:00:00 GMT"


def test_incomplete_upload_rolls_back(drive):
    import base64
    import socket
    import time
    dav, api, path, password = drive
    auth = base64.b64encode(("alice:"+password).encode()).decode()
    tls = ssl.create_default_context(cafile=str(path.parent/"localhost.crt"))
    with socket.create_connection((dav.base_url.host, dav.base_url.port)) as raw:
        with tls.wrap_socket(raw, server_hostname=dav.base_url.host) as sock:
            sock.sendall((f"PUT /dav/partial HTTP/1.1\r\nHost: {dav.base_url.host}\r\n"
                          f"Authorization: Basic {auth}\r\nContent-Length: 120\r\n\r\nshort").encode())
            for _ in range(100):
                if list((path.parent/"pending").iterdir()):
                    break
                time.sleep(.03)
            else:
                pytest.fail("No upload in progress")
    for _ in range(100):
        if not list((path.parent/"pending").iterdir()):
            break
        time.sleep(.03)
    assert not list((path.parent/"pending").iterdir())
    assert state(api)["revision"] == 0
    assert dav.get("/dav/partial").status_code == 404
    assert dav.put("/dav/next", content=b"ok").status_code == 201


def test_browser_drive_address_in_all_languages(drive):
    from playwright.sync_api import sync_playwright, expect
    from officebridge_i18n import PACKS
    _, api, _, password = drive
    origin = str(api.base_url).rstrip("/")

    def forward(route):
        req = route.request
        if not req.url.startswith(origin + "/"):
            return route.abort()
        api.cookies.clear()
        response = api.request(req.method, req.url, headers=req.all_headers(), content=req.post_data_buffer)
        route.fulfill(status=response.status_code, headers=dict(response.headers), body=response.content)

    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="msedge", headless=True)
        page = browser.new_page(locale="en-US")
        page.route("**/*", forward)
        page.goto(origin)
        page.fill("#signin [name=login]", "alice")
        page.fill("#signin [name=password]", password)
        page.click("#signin button")
        for language in ("hy", "ru", "en"):
            page.select_option("#language", language)
            expect(page.locator("#davHelp")).to_have_text(PACKS[language]["messages"]["web.dav_map"])
            expect(page.locator("#davUrl")).to_be_visible()
            expect(page.locator("#davUrl")).to_have_text(origin + "/dav/")
        browser.close()


def test_no_blind_overwrite_or_active_browser_content(drive):
    dav, api, _, _ = drive
    dav.put("/dav/test.html", content=b"<script>1</script>").raise_for_status()
    result = dav.get("/dav/test.html")
    assert result.headers["content-disposition"] == "attachment"
    assert "sandbox" in result.headers["content-security-policy"]
    dav.put("/dav/source", content=b"other").raise_for_status()
    for method in ("COPY", "MOVE"):
        for flag in ("F", "T"):
            response = dav.request(method, "/dav/source",
                                   headers={"Destination": "/dav/TEST.html", "Overwrite": flag})
            assert response.status_code == 412
    assert dav.get("/dav/test.html").content == result.content
    assert dav.get("/dav/source").content == b"other"
    assert state(api)["revision"] == 2
