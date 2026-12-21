# Author: Vagan Sarukhanov
# Company: Magnetoring LLC (Armenia)
# Email: vagan@magnetoring.am
# Date: 21.12.2026
"""Stage 3 recovery invariants on new disposable stores only."""
import secrets
import sqlite3
import subprocess
import sys

import pytest

from agent import windows
from agent.office_sync import Agent, SyncError
from server import objects, store
from stage3_lab import Lab, MIB, PROJECT, sha, state, upload


def orphan(home, data):
    root = home / "objects"
    key = secrets.token_hex(16)
    objects.track(root, key, sha(data))
    path = root / key
    path.write_bytes(data)
    return path


def crash(script, path):
    child = subprocess.run([sys.executable, "-B", "-c", script, str(path)],
                           cwd=PROJECT, timeout=30, capture_output=True)
    assert child.returncode == 72, child.stderr


SERVER = """
import os, sys
from pathlib import Path
from server import store
home = Path(sys.argv[1])
rename = Path.rename
def interrupt(path, dest):
    result = rename(path, dest)
    if dest.parent == home / 'quarantine':
        os._exit(72)
    return result
Path.rename = interrupt
store.init(home / 'officebridge.db')
"""


def test_repeat_server_recovery(tmp_path):
    with Lab(tmp_path, limit=1, quota=1) as lab:
        home, c = lab.data, lab.admin
        for name in ("live", "trash"):
            upload(c, name, name.encode()).raise_for_status()
            rows = state(c)["entries"]
        key = next(row["id"] for row in rows if row["name"] == "trash")
        c.post("/api/trash", json={"id": key}).raise_for_status()
        with pytest.raises(OSError):
            store.init(lab.db)
        lab.stop()
        with store.transaction(lab.db) as db:
            for row in db.execute("SELECT object_key,sha FROM entries"):
                objects.track(home / "objects", *row)
        unknown = home / "objects" / secrets.token_hex(16)
        unknown.write_bytes(b"unknown")
        partial = unknown.with_suffix(".part")
        partial.write_bytes(b"untracked")
        files = [orphan(home, data) for data in (b"one", b"two")]
        for n in (1, 2):
            crash(SERVER, home)
            assert len(list((home / "quarantine").iterdir())) == n
        for _ in range(2):
            store.init(lab.db)
        assert not list((home / "pending").iterdir())
        assert unknown.read_bytes() == b"unknown" and partial.read_bytes() == b"untracked"
        assert [(home / "quarantine" / f.name).read_bytes() for f in files] == [b"one", b"two"]
        lab.start()
        c = lab.login()
        used = len(b"livetrashunknownuntrackedonetwo")
        assert state(c)["used"] == used
        assert upload(c, "over", bytes(MIB - used + 1)).status_code == 413
        c.post("/api/restore", json={"id": key}).raise_for_status()
        for row in state(c)["entries"]:
            assert c.get(f"/api/file/{row['id']}").content == row["name"].encode()


@pytest.mark.parametrize("damage", ["database", "foreign", "bad_key", "hardlink", "hash",
                                     "missing", "collision", "count", "bytes", "junction"])
def test_fail_closed(tmp_path, damage, monkeypatch):
    db = tmp_path / "officebridge.db"
    store.init(db)
    path = orphan(tmp_path, b"private")
    held = tmp_path / "quarantine"
    sentinel = tmp_path / "outside"
    sentinel.write_bytes(b"safe")
    if damage == "database":
        db.write_bytes(b"invalid")
    elif damage == "foreign":
        with sqlite3.connect(db) as conn:
            conn.execute("INSERT INTO entries(folder,parent) VALUES(1,999)")
    elif damage == "bad_key":
        with store.transaction(db) as conn:
            store.create(conn, None, "file", "../outside", sha(b"safe"), 4)
    elif damage == "hardlink":
        (path.parent / "other").hardlink_to(sentinel)
    elif damage == "hash":
        path.write_bytes(b"unexpected")
    elif damage == "missing":
        db.unlink()
    elif damage == "collision":
        (held / path.name).write_bytes(b"existing")
    elif damage == "count":
        monkeypatch.setattr(objects, "MAX_HELD", 1)
        (held / "held").write_bytes(b"existing")
    elif damage == "junction":
        import _winapi
        held.rmdir()
        _winapi.CreateJunction(str(tmp_path), str(held))
    try:
        with pytest.raises((OSError, sqlite3.DatabaseError)):
            with objects.exclusive(tmp_path):
                store.initialize_locked(db, 1 if damage == "bytes" else MIB)
        assert path.read_bytes() == (b"unexpected" if damage == "hash" else b"private")
        assert sentinel.read_bytes() == b"safe"
        if damage in {"collision", "count"}:
            assert next(held.iterdir()).read_bytes() == b"existing"
    finally:
        if damage == "junction":
            held.rmdir()


AGENT = """
import os, sys, secrets, hashlib
from pathlib import Path
from agent.office_sync import Agent
from agent import windows
home = Path(sys.argv[1])
a = Agent('https://localhost', secrets.token_urlsafe(24), home / 'share', home / 'profile' / 'state.json')
digest = hashlib.sha256(b'confirmed').hexdigest()
with windows.lock(home / 'profile'):
    a.marker = a.prepare()
    if {stage}:
        with a.stage(digest) as tmp:
            tmp.write_bytes({data!r})
            os._exit(72)
    unlink = Path.unlink
    rename = Path.rename
    def removed(path, *args, **kwargs):
        result = unlink(path, *args, **kwargs)
        if path.suffix == '.part':
            os._exit(72)
        return result
    def moved(path, dest):
        result = rename(path, dest)
        if dest.parent.name == 'recovered':
            os._exit(72)
        return result
    Path.unlink = removed
    Path.rename = moved
    a.recover({{digest}})
"""


@pytest.fixture
def local(tmp_path):
    (tmp_path / "profile").mkdir()
    (tmp_path / "share").mkdir()
    a = Agent("https://localhost", secrets.token_urlsafe(24), tmp_path / "share",
              tmp_path / "profile" / "state.json")
    a.marker = a.prepare()
    (a.private_dir("base") / sha(b"confirmed")).write_bytes(b"confirmed")
    return a


@pytest.mark.parametrize("data", [b"conf", b"unique"])
def test_repeat_agent_cleanup(tmp_path, local, data):
    a = local
    trash = a.private_dir("Корзина") / "saved"
    trash.write_bytes(b"historic")
    unknown = a.meta / ("ob-file-" + "0"*32 + ".part")
    unknown.write_bytes(b"unknown")
    for _ in range(2):
        crash(AGENT.format(stage=True, data=data), tmp_path)
    active = {sha(b"confirmed")}
    a.recover(active)
    assert len(list(a.meta.glob("*.part"))) == 3
    for _ in range(2):
        crash(AGENT.format(stage=False, data=data), tmp_path)
    with windows.lock(a.state.parent):
        a.recover(active)
        a.recover(active)
    assert not list((a.state.parent / "staging").iterdir())
    assert list(a.meta.glob("*.part")) == [unknown]
    assert unknown.read_bytes() == b"unknown" and trash.read_bytes() == b"historic"
    assert [p.read_bytes() for p in (a.meta / "recovered").glob("*")] == (
        [data, data] if data == b"unique" else [])


def test_wrong_owner_and_unsafe_stage(tmp_path, local):
    a = local
    crash(AGENT.format(stage=True, data=b"conf"), tmp_path)
    tmp = next(a.meta.glob("*.part"))
    marker = a.meta / "owner"
    old = marker.read_bytes()
    with windows.lock(a.state.parent):
        marker.write_bytes(b"OfficeBridge-v1:" + secrets.token_hex(16).encode())
        with pytest.raises(SyncError):
            a.recover({sha(b"confirmed")})
        marker.write_bytes(old)
        other = tmp_path / "other"
        other.hardlink_to(tmp)
        with pytest.raises(SyncError):
            a.recover({sha(b"confirmed")})
        assert other.read_bytes() == tmp.read_bytes() == b"conf"


@pytest.mark.parametrize("sibling", [False, True])
def test_replacement_edits(tmp_path, monkeypatch, sibling):
    with Lab(tmp_path) as lab:
        a = lab.agent()
        path = a.root / "file"
        path.write_bytes(b"first")
        a.cycle()
        trash = a.private_dir("Корзина")
        untouched = trash / "empty"
        untouched.mkdir()
        upload(lab.admin, "file", b"second", state(lab.admin)["entries"][0]["id"]).raise_for_status()
        archive = a.archive

        def edit(*args):
            saved = archive(*args)
            target = saved.with_name("extra") if sibling else saved
            target.write_bytes(b"late edit")
            return saved

        monkeypatch.setattr(a, "archive", edit)
        a.cycle()
        assert untouched.is_dir() and path.read_bytes() == b"second"
        assert next(trash.rglob("extra" if sibling else "file")).read_bytes() == b"late edit"
