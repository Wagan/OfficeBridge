# Author: Vagan Sarukhanov
# Company: Magnetoring LLC (Armenia)
# Email: vagan@magnetoring.am
# Date: 22.12.2026
"""Storage management on temporary profiles and synthetic objects only."""
import asyncio
import hashlib
import sqlite3
from types import SimpleNamespace

import pytest

from server import __main__ as launcher, app, migrate, objects, store
from stage3_lab import Lab, MIB, client, state, upload


def deleted(db, root, name, size, stamp, parent=None):
    with objects.Pending(root) as obj:
        obj.write(b"x" * size)
        obj.publish()
        store.create(db, parent, name, obj.key, obj.sha.hexdigest(), size)
    key = db.execute("SELECT last_insert_rowid()").fetchone()[0]
    store.change(db, "trash", key, None)
    db.execute("UPDATE entries SET deleted_at=? WHERE id=?", (stamp, key))
    return key, obj.final


@pytest.mark.parametrize("used,level", [(799, 0), (800, 80), (801, 80), (899, 80), (900, 90),
                                        (901, 90), (999, 90), (1000, 100), (1001, 100)])
def test_thresholds(tmp_path, used, level):
    path = tmp_path / "test.db"
    store.init(path)
    with store.transaction(path) as db:
        deleted(db, tmp_path / "objects", "gone", 100, 1)
        store.create(db, None, "work", "a"*32, "b"*64, 500)
        assert store.storage(db, 1000, used-600) == dict(
            working=500, trash_bytes=100, reserved=used-600, used=used,
            available=max(0, 1000-used), warning=level, trash_roots=1, protected_roots=0, protected_bytes=0)


def test_policy_access_restart_and_confirmation(tmp_path, monkeypatch):
    with Lab(tmp_path) as lab:
        c = lab.admin
        assert state(c)["policy"] == dict(mb=1024, days=30, auto=True)
        policy = dict(mb="5", days="7", auto="0")
        for key, bad in [("mb", "0"), ("days", "-1"), ("auto", "2"), ("mb", "1.5")]:
            assert c.post("/api/trash_policy", json={**policy, key: bad}).status_code == 400
        regular = lab.login("alpha")
        with client(lab.url, lab.cert) as agent:
            agent.headers["Authorization"] = "Bearer " + lab.token
            for other in (regular, agent):
                assert "policy" not in state(other)
                assert other.post("/api/trash_policy", json=policy).status_code == 403
                assert other.post("/api/empty_trash", json={"confirm": "empty"}).status_code == 403
        c.post("/api/trash_policy", json=policy).raise_for_status()
        assert c.post("/api/trash_policy", json=policy).status_code == 409
        assert state(c)["policy"] == dict(mb=5, days=7, auto=False)
        upload(c, "sample", b"archive").raise_for_status()
        key = state(c)["entries"][0]["id"]
        c.post("/api/trash", json={"id": key}).raise_for_status()
        assert c.post("/api/empty_trash", json={"confirm": "empty"}).status_code == 409
        lab.stop()
        monkeypatch.setenv("OFFICEBRIDGE_TRASH_AUTO", "1")
        lab.start()
        c = lab.login()
        s = state(c)
        assert s["policy"] == dict(mb=5, days=7, auto=False)
        assert s["trash_bytes"] == 7 and s["working"] == 0
        assert c.post("/api/empty_trash", json={}).status_code == 400
        assert c.post("/api/empty_trash", json={"confirm": "empty"}).json() == {
            "completed": 1, "partial": False}
        s = state(c)
        assert s["used"] == 0 and s["available"] == s["quota"]
        assert s["events"][0]["action_id"] == "audit.empty"
        assert s["events"][0]["actor"] == "admin"


def test_expiry_capacity_and_protected_groups(tmp_path, monkeypatch):
    path = tmp_path / "test.db"
    root = tmp_path / "objects"
    store.init(path)
    now = 1800000000
    with store.transaction(path) as db:
        db.execute("UPDATE settings SET trash_mb=1,trash_days=1,trash_auto=0")
        store.create(db, None, "tree")
        protected, old = deleted(db, root, "legacy", 1, None, 1)
        store.change(db, "trash", 1, None)
        db.execute("UPDATE entries SET deleted_at=? WHERE id=1", (now-86400,))
        first, a = deleted(db, root, "first", 10, now-86399)
        second, b = deleted(db, root, "second", MIB-1, now-86399)
        assert store.next_purge(db, now) is None
        db.execute("UPDATE settings SET trash_auto=1")
        assert store.next_purge(db, now) == (1, "audit.expired")
    for folder in ("quarantine", "recovered"):
        objects.directory(tmp_path / folder).joinpath("keep").write_bytes(b"held")
    application = app.application(path)
    monkeypatch.setattr(app, "time", SimpleNamespace(time=lambda: now))
    assert asyncio.run(application.state.cleanup()) == dict(completed=2, partial=False)
    assert not a.exists() and old.exists() and b.exists()
    with store.transaction(path) as db:
        assert store.entry(db, protected, True)["parent"] is None
        assert store.next_purge(db, now) is None
        assert store.next_purge(db, now+1) == (second, "audit.expired")
        assert [r[0] for r in db.execute("SELECT action FROM events ORDER BY id")] == [
            "audit.expired", "audit.capacity"]
        store.change(db, "restore", protected, None)
        store.change(db, "trash", protected, None)
        assert db.execute("SELECT deleted_at FROM entries WHERE id=?", (protected,)).fetchone()[0]
    for folder in ("quarantine", "recovered"):
        assert (tmp_path / folder / "keep").read_bytes() == b"held"


def schema_one_fixture(lab):
    with store.transaction(lab.db) as db:
        db.execute("DROP INDEX trash_groups")
        db.execute("DROP INDEX trash_objects")
        db.execute("ALTER TABLE entries DROP COLUMN deleted_at")
        for column in ("trash_auto", "trash_days", "trash_mb"):
            db.execute("ALTER TABLE settings DROP COLUMN " + column)
        db.execute("PRAGMA user_version=1")


def test_schema_upgrade_rollback_and_agent(tmp_path, monkeypatch):
    lab = Lab(tmp_path)
    with lab:
        c = lab.admin
        upload(c, "active", b"office").raise_for_status()
        state(c)
        upload(c, "old", b"trash").raise_for_status()
        key = next(x["id"] for x in state(c)["entries"] if x["name"] == "old")
        c.post("/api/trash", json={"id": key}).raise_for_status()
        before = state(c)
        lab.stop()
        schema_one_fixture(lab)
        original = migrate.checksum(lab.db)
        with pytest.raises(SystemExit):
            store.init(lab.db)
        with monkeypatch.context() as patch:
            def fail(db, values):
                db.execute("ALTER TABLE entries ADD COLUMN deleted_at INTEGER")
                raise sqlite3.OperationalError("interrupted")
            patch.setattr(store, "schema2", fail)
            with pytest.raises(sqlite3.OperationalError):
                migrate.upgrade_source(lab.data)
        assert migrate.checksum(lab.db) == original
        monkeypatch.setenv("OFFICEBRIDGE_TRASH_AUTO", "1")
        backup = migrate.upgrade_source(lab.data)
        assert migrate.checksum(backup / lab.db.name) == original
        for folder in ("objects", "pending", "quarantine"):
            assert (backup / folder).is_dir()
        with objects.exclusive(lab.data):
            migrate.upgrade_locked(lab.db)
        with store.transaction(lab.db) as db:
            db.execute("ATTACH DATABASE ? AS old", (str(backup / lab.db.name),))
            for table in ("events", "users", "sessions", "entries", "settings"):
                cols = ",".join(r[1] for r in db.execute(f"PRAGMA old.table_info({table})"))
                assert list(db.execute(f"SELECT {cols} FROM {table} ORDER BY rowid")) == list(
                    db.execute(f"SELECT {cols} FROM old.{table} ORDER BY rowid"))
        lab.start()
        c = lab.login()
        after = state(c)
        assert after["revision"] == before["revision"] and after["used"] == before["used"]
        assert not after["policy"]["auto"] and after["protected_roots"] == 1
        assert after["protected_bytes"] == len(b"trash")
        c.post("/api/trash_policy", json=dict(auto="1", days="1", mb="1")).raise_for_status()
        agent = lab.agent()
        agent.cycle()
        assert (lab.root / "active").read_bytes() == b"office"
        assert not (lab.root / "old").exists()
        (lab.root / "active").write_bytes(b"from agent")
        agent.cycle()
        row = next(e for e in state(c)["entries"] if e["name"] == "active")
        assert row["sha"] == hashlib.sha256(b"from agent").hexdigest()
        c.post("/api/restore", json={"id": key}).raise_for_status()
        agent.cycle()
        assert (lab.root / "old").read_bytes() == b"trash"


def test_hourly_lifespan_without_startup_purge(tmp_path, monkeypatch):
    path = tmp_path / "test.db"
    store.init(path)
    with store.transaction(path) as db:
        _, file = deleted(db, tmp_path / "objects", "expired", 8, 1)

    async def simulate():
        tick = asyncio.Event()
        calls = []

        async def wait(seconds):
            if seconds:
                calls.append(seconds)
                await tick.wait()
                tick.clear()
            await asyncio.sleep(0)

        monkeypatch.setattr(app, "asyncio", SimpleNamespace(
            sleep=wait, create_task=asyncio.create_task, CancelledError=asyncio.CancelledError))
        server = app.application(path)
        async with server.router.lifespan_context(server):
            await asyncio.sleep(0)
            assert calls == [3600] and file.exists()
            tick.set()
            for _ in range(10):
                await asyncio.sleep(0)
            assert calls == [3600, 3600] and not file.exists()
        assert not [t for t in asyncio.all_tasks() if t != asyncio.current_task()]

    asyncio.run(simulate())


def test_failed_disposal_and_recovery(admin, service, monkeypatch):
    path = service[3]
    root = path.parent / "objects"
    with store.transaction(path) as db:
        _, file = deleted(db, root, "held", 20, 1)
        _, other = deleted(db, root, "keep", 4, 1)
    state(admin)
    discard = objects.discard
    with monkeypatch.context() as patch:
        patch.setattr(objects, "discard", lambda p: None if p == file else discard(p))
        r = admin.post("/api/empty_trash", json={"confirm": "empty"})
        assert r.json() == {"completed": 1, "partial": True}
        s = state(admin)
        assert s["used"] == 24 and s["reserved"] == 20 and s["trash_bytes"] == 4
        assert s["events"][0]["action_id"] == "audit.deferred"
        assert other.exists() and file.exists()
    # Keep the shared HTTPS fixture free of retained objects.
    discard(file)
    for receipt in (root.parent / "pending").glob(file.name + ".*"):
        discard(receipt)
    assert state(admin)["reserved"] == 0


def test_purge_crash_boundaries(tmp_path):
    root = tmp_path / "objects"
    path = tmp_path / "test.db"
    store.init(path)
    with store.transaction(path) as db:
        key, file = deleted(db, root, "sample", 12, 1)
    with pytest.raises(RuntimeError):
        with store.transaction(path) as db:
            store.purge(db, root, key, "admin", "audit.purge")
            raise RuntimeError("before commit")
    store.init(path)
    with store.transaction(path) as db:
        assert file.read_bytes() == b"x"*12
        assert store.entry(db, key, True)["trash"] == key
        assert not list(db.execute("SELECT id FROM events"))
        store.purge(db, root, key, "admin", "audit.purge")
    # Simulate termination after commit and before physical disposal.
    store.init(path)
    store.init(path)
    assert (tmp_path / "quarantine" / file.name).read_bytes() == b"x"*12
    with store.transaction(path) as db:
        assert objects.reserved(root, db) == 12
        assert db.execute("SELECT count(*) FROM events").fetchone()[0] == 1


def test_concurrent_restore_stops_cleanup(tmp_path):
    path = tmp_path / "test.db"
    store.init(path)
    with store.transaction(path) as db:
        _, first = deleted(db, tmp_path / "objects", "one", 3, 1)
        key, second = deleted(db, tmp_path / "objects", "two", 4, 1)
        _, third = deleted(db, tmp_path / "objects", "three", 5, 1)
    server = app.application(path)

    async def race():
        job = asyncio.create_task(server.state.cleanup())
        await asyncio.sleep(0)
        assert not first.exists()
        with store.transaction(path) as db:
            store.change(db, "restore", key, None)
            app.advance(db)
        assert await job == dict(completed=1, partial=True)
    asyncio.run(race())
    assert second.exists() and third.exists()


def test_ambiguous_reference_blocks_purge(tmp_path):
    path = tmp_path / "test.db"
    store.init(path)
    with store.transaction(path) as db:
        _, file = deleted(db, tmp_path / "objects", "old", 5, 1)
        store.create(db, None, "live", file.name, "a"*64, 5)
    with pytest.raises(app.HTTPException, match="error.integrity"):
        asyncio.run(app.application(path).state.cleanup())
    assert file.read_bytes() == b"x"*5


def test_packaged_migration_and_config(tmp_path, monkeypatch):
    lab = Lab(tmp_path)
    marker = "a"*32
    (lab.data / "instance").write_text(marker)
    monkeypatch.setenv("OFFICEBRIDGE_DATA", str(lab.data))
    monkeypatch.setenv("OFFICEBRIDGE_INSTANCE", marker)
    monkeypatch.setenv("OFFICEBRIDGE_TRASH_MB", "77")
    monkeypatch.setenv("OFFICEBRIDGE_TRASH_DAYS", "14")
    monkeypatch.setenv("OFFICEBRIDGE_TRASH_AUTO", "1")
    schema_one_fixture(lab)
    with pytest.raises(SystemExit):
        launcher.main("--serve")
    launcher.main("--migrate")
    with store.transaction(lab.db) as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == 2
        assert tuple(db.execute("SELECT trash_mb,trash_days,trash_auto FROM settings").fetchone()) == (77,14,0)
    fresh = tmp_path / "fresh"
    fresh.mkdir()
    store.init(fresh / "officebridge.db")
    with store.transaction(fresh / "officebridge.db") as db:
        assert tuple(db.execute("SELECT trash_mb,trash_days,trash_auto FROM settings").fetchone()) == (77,14,1)


def test_failed_backup_never_migrates(tmp_path, monkeypatch):
    lab = Lab(tmp_path)
    before = migrate.checksum(lab.db)

    def no_space(*args):
        raise OSError("no space")

    monkeypatch.setattr(migrate.shutil, "copy2", no_space)
    monkeypatch.setattr(migrate, "upgrade_locked", lambda _: pytest.fail("No verified snapshot"))
    with pytest.raises(OSError, match="no space"):
        migrate.upgrade_source(lab.data)
    assert migrate.checksum(lab.db) == before
