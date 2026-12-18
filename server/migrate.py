# Author: Vagan Sarukhanov
# Company: Magnetoring LLC (Armenia)
# Email: vagan@magnetoring.am
# Date: 17.12.2026
"""Явная автономная миграция остановленного сервера этапа 1."""
import argparse
import hashlib
import os
import shutil
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path

from . import objects


def legacy(path):
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        return any(row[1] == "content" for row in db.execute("PRAGMA table_info(entries)"))


def checksum(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").digest()


def offline(path):
    if any(Path(str(path) + suffix).exists() for suffix in ("-wal", "-shm", "-journal")):
        raise RuntimeError("Обнаружены служебные файлы SQLite. Проверьте остановку сервера.")


def integrity(db):
    if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)] or db.execute(
            "PRAGMA foreign_key_check").fetchone():
        raise RuntimeError("Не пройдена проверка целостности SQLite")


def convert(db, root):
    integrity(db)
    db.execute("PRAGMA foreign_keys=ON")
    db.execute("BEGIN")
    db.execute("ALTER TABLE entries ADD COLUMN object_key TEXT")
    db.execute("ALTER TABLE entries ADD COLUMN size INTEGER")
    if db.execute("SELECT 1 FROM entries WHERE folder=1 AND content IS NOT NULL").fetchone():
        raise RuntimeError("Неожиданное содержимое каталога")
    for key, sha, size in db.execute("SELECT id,sha,length(content) FROM entries WHERE folder=0"):
        with objects.Pending(root) as obj:
            with db.blobopen("entries", "content", key, readonly=True) as blob:
                while block := blob.read(objects.CHUNK):
                    obj.write(block)
            if obj.sha.hexdigest() != sha or obj.size != size:
                raise RuntimeError(f"Контрольная сумма исходного объекта {key} не совпадает")
            obj.publish()
            with objects.open_object(root, obj.key) as file:
                if not objects.verify(file, size, sha):
                    raise RuntimeError(f"Ошибка записи объекта {key}")
            db.execute("UPDATE entries SET object_key=?,size=? WHERE id=?", (obj.key, size, key))
    db.execute("ALTER TABLE entries DROP COLUMN content")
    db.commit()
    db.execute("VACUUM")
    integrity(db)


def migrate(directory):
    path = directory / "officebridge.db"
    offline(path)
    if not legacy(path):
        raise RuntimeError("База не содержит столбца BLOB этапа 1")
    root = directory / "objects"
    if root.exists():
        raise RuntimeError("Каталог objects уже существует. Проверьте предыдущую попытку.")
    backup_dir = Path(tempfile.mkdtemp(prefix="backup-stage1-", dir=directory))
    backup = backup_dir / path.name
    shutil.copyfile(path, backup)
    original = checksum(backup)
    if checksum(path) != original:
        raise RuntimeError("База изменилась во время резервирования")
    with tempfile.TemporaryDirectory(prefix="migration-", dir=directory) as work:
        candidate = Path(work) / path.name
        staged = objects.directory(Path(work) / "objects")
        shutil.copyfile(backup, candidate)
        with closing(sqlite3.connect(candidate)) as db:
            convert(db, staged)
        offline(path)
        if checksum(path) != original or checksum(backup) != original:
            raise RuntimeError("Источник или копия изменились. Переключение отменено.")
        staged.rename(root)
        try:
            os.replace(candidate, path)
        except OSError:
            root.rename(staged)
            raise
    return backup


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="Каталог с officebridge.db")
    args = parser.parse_args()
    print("Резервная копия:", migrate(args.directory.resolve()))
