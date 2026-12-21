# Author: Vagan Sarukhanov
# Company: Magnetoring LLC (Armenia)
# Email: vagan@magnetoring.am
# Date: 17.12.2026
"""Explicit offline migration from Stage 1."""
import argparse
import hashlib
import os
import shutil
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path

from officebridge_i18n import translate
from . import objects


def legacy(path):
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        return any(row[1] == "content" for row in db.execute("PRAGMA table_info(entries)"))


def checksum(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").digest()


def offline(path):
    if any(Path(str(path) + suffix).exists() for suffix in ("-wal", "-shm", "-journal")):
        raise RuntimeError(translate("migration.sqlite"))


def integrity(db):
    if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)] or db.execute(
            "PRAGMA foreign_key_check").fetchone():
        raise RuntimeError(translate("migration.integrity"))


def convert(db, root):
    integrity(db)
    db.execute("PRAGMA foreign_keys=ON")
    db.execute("BEGIN")
    db.execute("ALTER TABLE entries ADD COLUMN object_key TEXT")
    db.execute("ALTER TABLE entries ADD COLUMN size INTEGER")
    if db.execute("SELECT 1 FROM entries WHERE folder=1 AND content IS NOT NULL").fetchone():
        raise RuntimeError(translate("migration.contents"))
    for key, sha, size in db.execute("SELECT id,sha,length(content) FROM entries WHERE folder=0"):
        with objects.Pending(root) as obj:
            with db.blobopen("entries", "content", key, readonly=True) as blob:
                while block := blob.read(objects.CHUNK):
                    obj.write(block)
            if obj.sha.hexdigest() != sha or obj.size != size:
                raise RuntimeError(translate("migration.checksum", key=key))
            obj.publish()
            with objects.open_object(root, obj.key) as file:
                if not objects.verify(file, size, sha):
                    raise RuntimeError(translate("migration.write", key=key))
            db.execute("UPDATE entries SET object_key=?,size=? WHERE id=?", (obj.key, size, key))
    db.execute("ALTER TABLE entries DROP COLUMN content")
    db.commit()
    db.execute("VACUUM")
    integrity(db)


def migrate(directory):
    path = directory / "officebridge.db"
    offline(path)
    if not legacy(path):
        raise RuntimeError(translate("migration.blob"))
    root = directory / "objects"
    if root.exists():
        raise RuntimeError(translate("migration.exists"))
    backup_dir = Path(tempfile.mkdtemp(prefix="backup-stage1-", dir=directory))
    backup = backup_dir / path.name
    shutil.copyfile(path, backup)
    original = checksum(backup)
    if checksum(path) != original:
        raise RuntimeError(translate("migration.changed"))
    with tempfile.TemporaryDirectory(prefix="migration-", dir=directory) as work:
        candidate = Path(work) / path.name
        staged = objects.directory(Path(work) / "objects")
        shutil.copyfile(backup, candidate)
        with closing(sqlite3.connect(candidate)) as db:
            convert(db, staged)
        offline(path)
        if checksum(path) != original or checksum(backup) != original:
            raise RuntimeError(translate("migration.cancel"))
        staged.rename(root)
        try:
            os.replace(candidate, path)
        except OSError:
            root.rename(staged)
            raise
    return backup


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help=translate("migration.directory"))
    args = parser.parse_args()
    print(translate("migration.backup"), migrate(args.directory.resolve()))
