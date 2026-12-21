# Author: Vagan Sarukhanov
# Company: Magnetoring LLC (Armenia)
# Email: vagan@magnetoring.am
# Date: 21.12.2026
"""A1–A3. Access, state integrity and concurrency on temporary HTTPS installations."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
import hashlib
import os
from pathlib import Path
import secrets
import socket
import ssl
import threading
import time

import httpx
import pytest

from agent import office_sync as sync
from server import __main__ as launcher, store
from stage3_lab import Lab, client, sha, state, upload, verify


@pytest.fixture
def lab(tmp_path):
    with Lab(tmp_path) as installation:
        yield installation


def agent_client(lab):
    c = client(lab.url, lab.cert)
    c.headers["Authorization"] = "Bearer " + lab.token
    lab.clients.append(c)
    return c


def test_a1_permissions(lab):
    admin = lab.admin
    guest = client(lab.url, lab.cert)
    lab.clients.append(guest)
    revoked = agent_client(lab)
    lab.token = admin.post("/api/token").raise_for_status().json()["token"]
    user, agent = lab.login("alpha"), agent_client(lab)
    assert guest.get("/").is_success and guest.get("/locales").is_success
    assert guest.get("/web/app.js").is_success
    for private in ("localhost.key", "officebridge.db", "objects"):
        assert guest.get("/web/" + private).status_code == 404
    for i, c in enumerate((admin, user, agent)):
        name = f"doc{i}.txt"
        state(c)
        upload(c, name, b"inert").raise_for_status()
        row = next(r for r in state(c)["entries"] if r["name"] == name)
        assert c.get(f"/api/file/{row['id']}").content == b"inert"
        c.post("/api/mkdir", json={"name": f"dir{i}"}).raise_for_status()
        state(c)
        c.post("/api/rename", json={"id": row["id"], "name": name + ".new"}).raise_for_status()
        state(c)
        c.post("/api/trash", json={"id": row["id"]}).raise_for_status()
        state(c)
        if c is agent:
            assert c.post("/api/restore", json={"id": row["id"]}).status_code == 403
            assert not any(e["trash"] for e in state(c)["entries"])
        else:
            c.post("/api/restore", json={"id": row["id"]}).raise_for_status()
    full = state(admin)
    target = next(x["id"] for x in full["users"] if x["login"] == "beta")
    item = next(x["id"] for x in full["entries"] if x["name"] == "doc0.txt.new")
    operations = {"user": {"login": "fresh", "password": secrets.token_hex(12)},
                  "toggle": {"id": target}, "token": {}, "revoke": {},
                  "purge": {"id": row["id"], "confirm": name + ".new"}}
    shared = {"mkdir": {"name": "new"}, "rename": {"id": item, "name": "file"},
              "trash": {"id": item}, "restore": {"id": row["id"]}, "logout": {}}
    for c in (guest, revoked, user, agent):
        c.headers["X-Revision"] = str(full["revision"])
        if c in (guest, revoked):
            assert c.get("/api/state").status_code == 401
            assert c.get(f"/api/file/{item}").status_code == 401
            assert upload(c, "other", b"priv").status_code == 401
            for op, payload in shared.items():
                status = 403 if c is revoked and op in ("restore", "logout") else 401
                assert c.post("/api/" + op, json=payload).status_code == status
        else:
            assert not ({"users", "events"} & state(c).keys())
        for op, payload in operations.items():
            assert c.post("/api/" + op, json=payload).status_code == (401 if c is guest else 403)
        if c is agent:
            assert c.post("/api/logout").status_code == 403
        assert c.post("/api/heartbeat").status_code == (200 if c is agent else 401 if c in (guest, revoked) else 403)
    assert admin.post("/api/heartbeat").status_code == 403
    assert state(admin)["revision"] == full["revision"]
    for op, payload in operations.items():
        admin.post("/api/" + op, json=payload).raise_for_status()
    user.post("/api/logout").raise_for_status()
    with store.transaction(lab.db) as db:
        db.execute("UPDATE sessions SET expires=0")
        logs = str([tuple(r) for r in db.execute("SELECT * FROM events")])
        assert all(value not in logs for value in (lab.token, lab.password, admin.cookies["__Host-officebridge"]))
    assert admin.get(f"/api/file/{item}").status_code == 401
    assert admin.post("/api/restore", json={"id": row["id"]}).status_code == 401


@pytest.mark.parametrize("role", ["agent", "user"])
def test_a1_revoke_during_upload(lab, role):
    c = agent_client(lab) if role == "agent" else lab.login("alpha")
    admin = lab.admin
    user = next(r["id"] for r in state(admin)["users"] if r["login"] == "alpha")
    before = state(c)
    content = b"x"*524288

    def chunks():
        yield content[:262144]
        for _ in range(200):
            if list((lab.data / "objects").glob("*.part")):
                break
            time.sleep(.01)
        else:
            pytest.fail("No in-progress upload")
        if role == "agent":
            admin.post("/api/revoke").raise_for_status()
        else:
            admin.post("/api/toggle", json={"id": user}).raise_for_status()
        yield content[262144:]

    response = c.post("/api/upload", content=chunks(), headers={
        "Content-Length": str(len(content)), "X-Name": "revoked", "X-SHA256": sha(content)})
    assert response.status_code == 401
    assert state(admin)["revision"] == before["revision"]
    assert not list((lab.data / "objects").iterdir())


def test_a1_tls_identity(service, tmp_path, monkeypatch):
    address = ("127.0.0.1", int(service[0].rsplit(":", 1)[1]))
    with socket.create_connection(address) as raw, pytest.raises(ssl.SSLCertVerificationError) as wrong:
        service[1].wrap_socket(raw, server_hostname="wrong.invalid")
    assert wrong.value.verify_code == 62

    class Past(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.now(tz) - timedelta(days=400)

    with monkeypatch.context() as patch:
        patch.setattr(launcher, "datetime", Past)
        cert, key = launcher.certificate(tmp_path)
    server = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server.load_cert_chain(cert, key)
    context = ssl.create_default_context(cafile=str(cert))
    with socket.socket() as listener, ThreadPoolExecutor(1) as pool:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        listener.settimeout(4)

        def accept():
            with listener.accept()[0] as raw, pytest.raises(ssl.SSLError):
                server.wrap_socket(raw, server_side=True)

        task = pool.submit(accept)
        with socket.create_connection(listener.getsockname()) as raw, pytest.raises(ssl.SSLCertVerificationError) as expired:
            context.wrap_socket(raw, server_hostname="localhost")
        task.result()
        assert expired.value.verify_code == 10


def test_a1_nested_junction_and_inert_file(lab):
    import _winapi
    a = lab.agent()
    outside = lab.home / "sentinel"
    outside.mkdir()
    (outside / "private").write_bytes(b"untouched")
    folder = a.root / "folder"
    folder.mkdir()
    junction = folder / "junction"
    _winapi.CreateJunction(str(outside), str(junction))
    try:
        assert junction.is_junction()
        with pytest.raises(sync.SyncError):
            a.cycle()
        assert not state(lab.admin)["entries"]
        assert (outside / "private").read_bytes() == b"untouched"
    finally:
        junction.rmdir()
    data = b"@echo off\r\necho synthetic\r\n"
    upload(lab.admin, "sample.bat", data).raise_for_status()
    a.cycle()
    verify(lab.admin, a, {"folder": None, "sample.bat": data})
    with pytest.raises(sync.SyncError):
        sync.Agent(lab.url, lab.token, lab.profile, a.state, str(lab.cert))


@pytest.mark.parametrize("damage", ["subtree", "changed", "marker", "rollback", "replace"])
def test_a2_state(lab, damage, monkeypatch):
    a = lab.agent()
    c = lab.admin
    deep = a.root / "deep" / "nested"
    deep.mkdir(parents=True)
    file = deep / "test"
    file.write_bytes(b"confirmed")
    missing = a.root / "present"
    missing.write_bytes(b"keep")
    a.cycle()
    saved = a.state.read_bytes()
    old = state(c)
    if damage != "replace":
        missing.unlink()
    if damage == "marker":
        (a.meta / "owner").write_bytes(b"OfficeBridge-v1:" + secrets.token_hex(16).encode())
    if damage == "rollback":
        with store.transaction(lab.db) as db:
            db.execute("UPDATE settings SET revision=revision-1")
    if damage == "replace":
        file.write_bytes(b"new")
    with monkeypatch.context() as patch:
        if damage == "subtree":
            scan = os.scandir

            def denied(path):
                if Path(path) == deep:
                    raise PermissionError
                return scan(path)
            patch.setattr(os, "scandir", denied)
        if damage == "changed":
            digest = hashlib.file_digest

            def change(stream, *args, **kwargs):
                result = digest(stream, *args, **kwargs)
                if Path(stream.name) == file:
                    file.write_bytes(b"changed while reading")
                return result
            patch.setattr(hashlib, "file_digest", change)
        if damage == "replace":
            replace = Path.replace

            def fail(path, dest):
                if dest == a.state:
                    raise PermissionError
                return replace(path, dest)
            patch.setattr(Path, "replace", fail)
        if damage in ("marker", "rollback"):
            a.cycle()
            assert missing.read_bytes() == b"keep"
        else:
            with pytest.raises((sync.SyncError, PermissionError)):
                a.cycle()
            assert a.state.read_bytes() == saved
            if damage != "replace":
                assert state(c)["revision"] == old["revision"]
                missing.write_bytes(b"keep")
    assert not any(x["trash"] for x in state(c)["entries"])
    a.cycle()
    manifest = {"deep": None, "deep/nested": None, "deep/nested/test": file.read_bytes(), "present": b"keep"}
    rev = verify(c, a, manifest)
    for _ in range(2):
        a.cycle()
        assert state(c)["revision"] == rev


def test_a3_races(lab):
    clients = [lab.login("alpha"), lab.login("beta"), agent_client(lab)]
    actors = [state(c)["login"] for c in clients]
    admin = lab.admin
    counts = {200: 0, 409: 0, 429: 0}

    def race(ops):
        before = state(admin)
        barrier = threading.Barrier(len(ops), timeout=10)

        def compete(i):
            c = clients[i]
            assert state(c)["revision"] == before["revision"]
            barrier.wait()
            return ops[i][0](c).status_code

        with ThreadPoolExecutor(len(ops)) as pool:
            codes = list(pool.map(compete, range(len(ops))))
        assert codes.count(200) == 1 and set(codes) <= set(counts)
        for code in codes:
            counts[code] += 1
        winner = codes.index(200)
        after = state(admin)
        assert after["revision"] == before["revision"] + 1
        event = after["events"][0]
        assert event["id"] == before["events"][0]["id"] + 1
        assert (event["actor"], event["action_id"], event["target"]) == (actors[winner], *ops[winner][1:])
        return winner

    for n in range(10):
        name = f"doc{n}"
        state(admin)
        upload(admin, name, b"start").raise_for_status()
        key = next(x["id"] for x in state(admin)["entries"] if x["name"] == name)
        winner = race([(lambda c, i=i: upload(c, name, bytes([i]), key), "audit.replace", name)
                       for i in range(3)])
        assert admin.get(f"/api/file/{key}").content == bytes([winner])
        other = name + "-edited"
        winner = race([(lambda c: c.post("/api/rename", json={"id": key, "name": other}),
                        "audit.rename", name + " → " + other),
                       (lambda c: c.post("/api/trash", json={"id": key}), "audit.trash", name)])
        if winner == 0:
            admin.post("/api/trash", json={"id": key}).raise_for_status()
            name = other
        race([(lambda c: c.post("/api/restore", json={"id": key}), "audit.restore", name),
              (lambda c: c.post("/api/mkdir", json={"name": name}), "audit.mkdir", name)])
        names = [f"independent-{n}-{i}" for i in range(3)]
        winner = race([(lambda c, k=k: upload(c, k, k.encode()), "audit.upload", k) for k in names])
        for i, c in enumerate(clients):
            if i != winner:
                rev = state(c)["revision"]
                upload(c, names[i], names[i].encode()).raise_for_status()
                assert state(c)["revision"] == rev + 1
                event = state(admin)["events"][0]
                assert (event["actor"], event["action_id"], event["target"]) == (
                    actors[i], "audit.upload", names[i])
        entries = {x["name"]: x for x in state(admin)["entries"] if not x["trash"]}
        for k in names:
            assert admin.get("/api/file/" + str(entries[k]["id"])).content == k.encode()
    print("A3 concurrent status counts", counts)


def test_a3_open_download(lab):
    reader, writer = lab.login("alpha"), lab.login("beta")
    original = os.urandom(8 * 1024**2)
    upload(writer, "large", original).raise_for_status()
    key = state(writer)["entries"][0]["id"]
    with reader.stream("GET", f"/api/file/{key}") as response:
        chunks = response.raise_for_status().iter_bytes(65536)
        prefix = next(chunks)
        upload(writer, "large", b"after", key).raise_for_status()
        assert prefix + b"".join(chunks) == original
    assert reader.get(f"/api/file/{key}").content == b"after"
