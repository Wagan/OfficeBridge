# Author: Vagan Sarukhanov
# Company: Magnetoring LLC (Armenia)
# Email: vagan@magnetoring.am
# Date: 17.12.2026
"""Неизменяемые объекты. Имена генерирует только сервер."""
import hashlib
import logging
import os
import re
import secrets
import stat
from pathlib import Path

CHUNK = 256 * 1024
_retired = set()


def directory(path):
    path.mkdir(mode=0o700, exist_ok=True)
    if path.is_symlink() or path.is_junction() or not path.is_dir():
        raise OSError("Недопустимый каталог хранилища")
    return path


def location(root, key):
    if not re.fullmatch("[0-9a-f]{32}", key or "") or root.is_symlink() or root.is_junction():
        raise OSError("Недопустимая ссылка на содержимое")
    return root / key


def open_object(root, key):
    path = location(root, key)
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or getattr(
            info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise OSError("Недопустимый тип объекта")
    return path.open("rb")


def verify(file, size, sha):
    result = hashlib.sha256()
    while block := file.read(CHUNK):
        result.update(block)
    ok = file.tell() == size and result.hexdigest() == sha
    file.seek(0)
    return ok


def discard(path):
    try:
        path.unlink(missing_ok=True)
    except PermissionError:
        # Windows может удерживать файл до завершения параллельного скачивания.
        _retired.add(path)
    except OSError:
        logging.warning("Не удалось удалить выведенный из использования объект")
    else:
        _retired.discard(path)


def release(file):
    file.close()
    path = Path(file.name)
    if path in _retired:
        discard(path)


class Pending:
    def __init__(self, root):
        self.key = secrets.token_hex(16)
        self.final = location(root, self.key)
        self.temp = self.final.with_suffix(".part")
        self.sha = hashlib.sha256()
        self.size = 0

    def __enter__(self):
        self.file = self.temp.open("xb")
        return self

    def write(self, block):
        self.file.write(block)
        self.sha.update(block)
        self.size += len(block)

    def publish(self):
        self.file.flush()
        os.fsync(self.file.fileno())
        self.file.close()
        if self.final.exists():
            raise FileExistsError
        self.temp.rename(self.final)

    def __exit__(self, *exc):
        try:
            self.file.close()
        finally:
            discard(self.temp)


def cleanup(root):
    # Только при подготовке единственного экземпляра сервера.
    for path in root.iterdir():
        if re.fullmatch(r"[a-f0-9]{32}\.part", path.name):
            discard(path)
