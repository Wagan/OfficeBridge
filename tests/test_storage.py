# Author: Vagan Sarukhanov
# Company: Magnetoring LLC (Armenia)
# Email: vagan@magnetoring.am
# Date: 17.12.2026
import hashlib
import secrets
import shutil

import pytest

from server import objects, store
from server.migrate import checksum, migrate


@pytest.fixture
def legacy_db(tmp_path):
    seed = tmp_path / "seed"
    seed.mkdir()
    store.init(seed / "officebridge.db")
    path = tmp_path / "officebridge.db"
    shutil.copyfile(seed / path.name, path)
    with store.transaction(path) as db:
        db.execute("DROP INDEX trash_objects")
        db.execute("ALTER TABLE entries DROP COLUMN object_key")
        db.execute("ALTER TABLE entries DROP COLUMN size")
        db.execute("ALTER TABLE entries ADD COLUMN content BLOB")
        store.add_user(db, "admin", secrets.token_hex(18), True)
        store.log(db, "admin", "Проверка")
        db.execute("UPDATE settings SET revision=7,token=?", (secrets.token_hex(32),))
        db.execute("""INSERT INTO entries(id,name,folded,folder,modified)
                      VALUES(1,'root','root',1,1)""")
        for key, data in [(2,b""), (3,b"x" * (objects.CHUNK + 25)), (4,b"trash")]:
            db.execute("""INSERT INTO entries(id,parent,name,folded,folder,modified,content,sha,trash)
                          VALUES(?,1,?,?,0,1,?,?,?)""",
                       (key, str(key), str(key), data, hashlib.sha256(data).hexdigest(),
                        key if key == 4 else None))
    return path


def test_migration_with_trash(legacy_db):
    path = legacy_db
    original = checksum(path)
    with pytest.raises(SystemExit):
        store.init(path)
    assert checksum(path) == original
    backup = migrate(path.parent)
    assert checksum(backup) == original
    assert not store.init(path)
    with store.transaction(path) as db:
        assert "content" not in [r[1] for r in db.execute("PRAGMA table_info(entries)")]
        db.execute("ATTACH DATABASE ? AS old", (str(backup),))
        for table in ("users", "events", "sessions", "settings", "sqlite_sequence"):
            assert db.execute(f"SELECT * FROM {table}").fetchall() == db.execute(
                f"SELECT * FROM old.{table}").fetchall()
        assert store.used(db) == objects.CHUNK + 30
        for row in db.execute("SELECT * FROM entries WHERE folder=0"):
            with objects.open_object(path.parent / "objects", row["object_key"]) as f:
                assert objects.verify(f, row["size"], row["sha"])
        assert store.entry(db, 4, True)["trash"] == 4
        store.change(db, "restore", 4, None)
        assert store.entry(db, 4)["parent"] == 1
    with pytest.raises(RuntimeError):
        migrate(path.parent)


def test_wrong_hash_keeps_source(legacy_db):
    with store.transaction(legacy_db) as db:
        db.execute("UPDATE entries SET sha='bad' WHERE id=4")
    before = checksum(legacy_db)
    with pytest.raises(RuntimeError):
        migrate(legacy_db.parent)
    assert checksum(legacy_db) == before
    assert checksum(next(legacy_db.parent.glob("backup-*/officebridge.db"))) == before
    assert not (legacy_db.parent / "objects").exists()


def test_failed_switch(legacy_db, monkeypatch):
    def fail(*args):
        raise PermissionError
    monkeypatch.setattr("server.migrate.os.replace", fail)
    before = checksum(legacy_db)
    with pytest.raises(PermissionError):
        migrate(legacy_db.parent)
    assert checksum(legacy_db) == before
    assert not (legacy_db.parent / "objects").exists()


def test_object_protection(tmp_path):
    root = objects.directory(tmp_path / "objects")
    with pytest.raises(OSError):
        objects.open_object(root, "../officebridge.db")
    source = tmp_path / "external"
    source.write_bytes(b"synthetic")
    (root / ("1"*32)).hardlink_to(source)
    with pytest.raises(OSError):
        objects.open_object(root, "1"*32)


def test_cleanup_after_incomplete_write(tmp_path):
    root = objects.directory(tmp_path / "objects")
    with pytest.raises(OSError):
        with objects.Pending(root) as obj:
            obj.write(b"partial")
            raise OSError
    assert not list(root.iterdir())
    (root / ("a"*32 + ".part")).touch()
    store.init(tmp_path / "officebridge.db")
    assert not list(root.iterdir())
