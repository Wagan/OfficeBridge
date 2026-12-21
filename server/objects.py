# Author: Vagan Sarukhanov
# Company: Magnetoring LLC (Armenia)
# Email: vagan@magnetoring.am
# Date: 17.12.2026
"""Immutable objects with server-generated names."""
import hashlib
import logging
import os
import re
import secrets
import stat
from contextlib import contextmanager
from pathlib import Path

from officebridge_i18n import translate

CHUNK = 256 * 1024
_retired = set()


def directory(path):
    path.mkdir(mode=0o700, exist_ok=True)
    if path.is_symlink() or path.is_junction() or not path.is_dir():
        raise OSError(translate("storage.directory"))
    return path


def location(root, key):
    if not re.fullmatch("[0-9a-f]{32}", key or "") or root.is_symlink() or root.is_junction():
        raise OSError(translate("storage.reference"))
    return root / key


def open_object(root, key):
    path = location(root, key)
    regular(path)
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
        # Windows can hold the file open until a concurrent download finishes.
        _retired.add(path)
    except OSError:
        logging.warning(translate("storage.discard"))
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


def regular(path):
    s = path.lstat()
    if (not stat.S_ISREG(s.st_mode) or s.st_nlink != 1
            or getattr(s, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise OSError(translate("storage.type"))
    return s


@contextmanager
def exclusive(home):
    # Protect staging too, including the interval outside SQLite transactions.
    for path in (*home.absolute().parents, home):
        if not path.is_dir() or path.is_symlink() or path.is_junction():
            raise OSError(translate("storage.directory"))
    lock = home / "server.lock"
    if os.path.lexists(lock):
        regular(lock)
    with lock.open("a+b") as handle:
        try:
            if os.name == "nt":
                import msvcrt
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise OSError(translate("storage.locked")) from exc
        yield


def track(root, key, sha):
    # A private receipt precedes both publication and retirement. A random
    # object-shaped name alone never proves that we own an orphan.
    location(root, key)
    if not re.fullmatch("[0-9a-f]{64}", sha or ""):
        raise OSError(translate("storage.reference"))
    receipt = directory(root.parent / "pending") / f"{key}.{sha}"
    if not os.path.lexists(receipt):
        receipt.touch(mode=0o600, exist_ok=False)
    if regular(receipt).st_size:
        raise OSError(translate("storage.type"))
    return receipt


MAX_HELD = 128


def cleanup(root, db, quota):
    held = directory(root.parent / "quarantine")
    pending = directory(root.parent / "pending")
    refs = set()
    for folder, key, size, sha in db.execute("SELECT folder,object_key,size,sha FROM entries"):
        if folder == 1 and key is None:
            continue
        if folder != 0 or key in refs:
            raise OSError(translate("storage.reference"))
        with open_object(root, key) as stream:
            if not verify(stream, size, sha):
                raise OSError(translate("storage.reference"))
        refs.add(key)

    # Validate the complete inventory before any move. Never follow links.
    inventory = {p.name: regular(p) for p in root.iterdir()}
    sizes = [regular(p).st_size for p in held.iterdir()]
    moves = []
    receipts = []
    for receipt in pending.iterdir():
        if regular(receipt).st_size or not re.fullmatch("[0-9a-f]{32}[.][0-9a-f]{64}", receipt.name):
            continue
        key, sha = receipt.name.split(".")
        if key in inventory and key not in refs:
            with open_object(root, key) as stream:
                if not verify(stream, inventory[key].st_size, sha):
                    raise OSError(translate("storage.reference"))
            moves.append(key)
        receipts.append(receipt)
    parts = {p.name for p in pending.iterdir()
             if re.fullmatch("[a-f0-9]{32}[.]part", p.name) and not regular(p).st_size}
    moves.extend(name for name, s in inventory.items() if name in parts or
                 (not s.st_size and re.fullmatch("[a-f0-9]{32}[.]part", name)))
    receipts.extend(pending / name for name in parts)
    if (len(sizes) + len(moves) > MAX_HELD
            or sum(sizes) + sum(inventory[k].st_size for k in moves) > quota):
        raise OSError(translate("storage.full"))
    for key in moves:
        source = root / key
        dest = held / key
        if os.path.lexists(dest) or not os.path.samestat(regular(source), inventory[key]):
            raise OSError(translate("storage.reference"))
        source.rename(dest)
    for receipt in receipts:
        receipt.unlink()
    if sizes or moves:
        logging.warning(translate("storage.held"))


def reserved(root, db):
    refs = {row[0] for row in db.execute("SELECT object_key FROM entries")}
    return (sum(regular(p).st_size for p in (root.parent / "quarantine").iterdir())
            + sum(regular(p).st_size for p in root.iterdir() if p.name not in refs))
