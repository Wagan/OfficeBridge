# Author: Vagan Sarukhanov
# Company: Magnetoring LLC (Armenia)
# Email: vagan@magnetoring.am
# Date: 17.12.2026
import hashlib
from http.client import HTTPSConnection
import json
import socket
import struct
import time

import httpx
import pytest

from conftest import start_service
from server import objects, store


@pytest.fixture
def large(large_service):
    url, context, password, path = large_service
    with httpx.Client(base_url=url, verify=context, trust_env=False,
                      headers={"X-OfficeBridge":"1"}) as c:
        assert c.post("/api/login", json={"login":"admin","password":password}).is_success
        c.headers["X-Revision"] = str(c.get("/api/state").json()["revision"])
        yield c, path


def test_stream_and_corruption(large, monkeypatch):
    c, path = large
    data = bytes(range(256)) * 1024
    digest = hashlib.sha256()
    for _ in range(32):
        digest.update(data)
    blocks = []
    write = objects.Pending.write

    def track(self, block):
        blocks.append(len(block))
        write(self, block)

    monkeypatch.setattr(objects.Pending, "write", track)
    headers = {"Content-Length":str(len(data)*32), "X-Name":"stream", "X-SHA256":digest.hexdigest()}
    assert c.post("/api/upload", content=(data for _ in range(32)), headers=headers).is_success
    assert max(blocks) < len(data)*32 and sum(blocks) == len(data)*32
    item = c.get("/api/state").json()["entries"][0]
    key = item["id"]
    with store.transaction(path) as db:
        obj = path.parent / "objects" / store.entry(db,key)["object_key"]
    assert obj.is_file()
    assert c.get("/web/" + obj.name).status_code == 404
    assert c.get(f"/api/file/{key}?sha=bad").status_code == 409
    received = hashlib.sha256()
    with c.stream("GET", f"/api/file/{key}") as response:
        assert response.headers["x-sha256"] == digest.hexdigest()
        for block in response.iter_bytes(65536):
            received.update(block)
    assert received.digest() == digest.digest()
    with obj.open("r+b") as f:
        f.write(b"!")
    assert c.get(f"/api/file/{key}").status_code == 500


def test_tcp_reset(large, large_service, caplog):
    c, path = large
    url, context, _, _ = large_service
    port = int(url.split(":")[-1])
    before = c.get("/api/state").json()
    root = path.parent / "objects"
    with context.wrap_socket(socket.create_connection(("127.0.0.1", port)),
                             server_hostname="127.0.0.1") as peer:
        cookie = c.cookies.get("__Host-officebridge")
        request = (f"POST /api/upload HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n"
                   f"Cookie: __Host-officebridge={cookie}\r\nX-OfficeBridge: 1\r\n"
                   f"X-Revision: {before['revision']}\r\nX-Name: broken\r\n"
                   "Content-Length: 1000000\r\n\r\n")
        peer.sendall(request.encode() + b"x"*65536)
        for _ in range(100):
            if list(root.glob("*.part")):
                break
            time.sleep(.01)
        assert list(root.glob("*.part"))
        peer.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER,
                        struct.pack("HH" if hasattr(socket,"SO_EXCLUSIVEADDRUSE") else "ii",1,0))
    for _ in range(100):
        if not list(root.glob("*.part")):
            break
        time.sleep(.01)
    assert not list(root.glob("*.part"))
    after = c.get("/api/state").json()
    assert (after["revision"], after["used"]) == (before["revision"], before["used"])
    assert "Exception in callback" not in caplog.text
    data = b"retry"
    assert c.post("/api/upload", content=data, headers={
        "X-Name":"broken", "X-SHA256":hashlib.sha256(data).hexdigest()}).is_success


def test_replace_while_open_and_purge(admin, service):
    root = service[3].parent / "objects"
    def send(data, key=0):
        return admin.post(f"/api/upload?replace={key}", content=data, headers={
            "X-Name":"test", "X-SHA256":hashlib.sha256(data).hexdigest()})

    def refresh():
        state = admin.get("/api/state").json()
        admin.headers["X-Revision"] = str(state["revision"])
        return state["entries"][0]["id"]

    assert send(b"old").is_success
    key = refresh()
    with store.transaction(service[3]) as db:
        old = store.entry(db, key)["object_key"]
    reader = objects.open_object(root, old)
    try:
        assert send(b"new", key).is_success
        assert reader.read() == b"old"
        assert admin.get(f"/api/file/{key}").content == b"new"
    finally:
        objects.release(reader)
    assert not (root / old).exists()
    refresh()
    with store.transaction(service[3]) as db:
        new = store.entry(db, key)["object_key"]
    assert admin.post("/api/trash", json={"id":key}).is_success
    assert (root / new).exists()
    refresh()
    assert admin.post("/api/purge", json={"id":key, "confirm":"test"}).is_success
    assert not (root / new).exists()


def test_disk_failure_keeps_original(admin, monkeypatch):
    def send(data, key=0):
        return admin.post(f"/api/upload?replace={key}", content=data, headers={
            "X-Name":"test", "X-SHA256":hashlib.sha256(data).hexdigest()})

    assert send(b"original").is_success
    state = admin.get("/api/state").json()
    key = state["entries"][0]["id"]
    admin.headers["X-Revision"] = str(state["revision"])
    def full(self):
        raise OSError("synthetic disk error")
    monkeypatch.setattr(objects.Pending, "publish", full)
    assert send(b"other", key).status_code == 503
    assert admin.get(f"/api/file/{key}").content == b"original"
    assert admin.get("/api/state").json()["revision"] == state["revision"]

@pytest.mark.parametrize("scenario", ["first_byte", "stalled", "total", "progress"])
def test_upload_deadlines(tmp_path_factory, monkeypatch, scenario):
    monkeypatch.setenv("OFFICEBRIDGE_UPLOAD_TIMEOUT", "3")
    monkeypatch.setenv("OFFICEBRIDGE_UPLOAD_IDLE_TIMEOUT", "1")
    service = start_service(tmp_path_factory, 1024, 800)
    url, context, password, path = next(service)
    conn = HTTPSConnection("127.0.0.1", int(url.split(":")[-1]), context=context, timeout=6)
    try:
        with httpx.Client(base_url=url, verify=context, trust_env=False,
                          headers={"X-OfficeBridge": "1"}) as c:
            c.post("/api/login", json={"login": "admin", "password": password}).raise_for_status()
            before = c.get("/api/state").json()
            payload = b"abcdefgh"
            headers = {"X-Name": "paced", "X-Revision": str(before["revision"]),
                       "X-SHA256": hashlib.sha256(payload).hexdigest()}
            started = time.monotonic()
            conn.request("POST", "/api/upload", body=b"" if scenario == "first_byte" else payload[:1],
                         headers={**headers, "Content-Length": str(len(payload)), "X-OfficeBridge": "1",
                                  "Cookie": "__Host-officebridge=" + c.cookies["__Host-officebridge"]})
            if scenario in ("total", "progress"):
                for byte in payload[1:7] if scenario == "total" else payload[1:]:
                    time.sleep(.42 if scenario == "total" else .20)
                    conn.send(bytes([byte]))
            response = conn.getresponse()
            result = json.loads(response.read())
            elapsed = time.monotonic() - started
            assert not list((path.parent / "objects").glob("*.part"))
            assert not list((path.parent / "pending").iterdir())
            if scenario == "progress":
                assert 1 < elapsed < 3 and response.status == 200
                assert result["sha"] == headers["X-SHA256"]
                return
            assert response.status == 408 and result["message_id"] == "error.upload_timeout"
            assert result["params"] == {} and result["detail"]
            if scenario == "total":
                assert 2.95 <= elapsed < 3.45
            else:
                assert .95 <= elapsed < 2
            after = c.get("/api/state").json()
            for field in ("entries", "revision", "used"):
                assert after[field] == before[field]
            assert c.post("/api/upload", content=payload, headers=headers).is_success
    finally:
        conn.close()
        service.close()
