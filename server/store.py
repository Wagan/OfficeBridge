# Author: Vagan Sarukhanov
# Company: Magnetoring LLC (Armenia)
# Email: vagan@magnetoring.am
# Date: 16.12.2026
import hashlib
import hmac
import os
import re
import secrets
import sqlite3
import unicodedata
from contextlib import contextmanager

from fastapi import HTTPException

from officebridge_i18n import translate
from . import objects


def check(ok, message, status=400):
    if not ok:
        raise HTTPException(status, message)


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def password_hash(password, salt=None):
    salt = salt or secrets.token_hex(16)
    key = hashlib.scrypt(password.encode(), salt=salt.encode(), n=2**15, r=8,
                         p=3, maxmem=64 * 1024**2)
    return salt + ":" + key.hex()


def matches(password, stored):
    return hmac.compare_digest(stored, password_hash(password, stored.split(":")[0]))


def validate_user(name, password):
    check(re.fullmatch(r"[\w.-]{1,48}", name), "error.login")
    check(12 <= len(password) <= 128 and password.strip(),
          "error.password")


def valid_name(name):
    name = unicodedata.normalize("NFC", name)
    check(name and not name.endswith((" ", ".")) and len(name.encode("utf-16-le")) <= 510
          and not re.search(r'[<>:"/\\|?*\x00-\x1f]', name), "error.name")
    check(not re.fullmatch(r"CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|(?:COM|LPT)[1-9¹²³]",
                           name.split(".")[0].rstrip().upper()), "error.reserved")
    return name


@contextmanager
def transaction(path):
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    try:
        db.execute("PRAGMA foreign_keys=ON")
        with db:
            db.execute("BEGIN IMMEDIATE")
            yield db
    finally:
        db.close()


def init(path):
    with objects.exclusive(path.parent):
        return initialize_locked(path, 512 * 1024**2)


def initialize_locked(path, quota):
    for suffix in ("", "-journal", "-wal", "-shm"):
        candidate = path.with_name(path.name + suffix)
        if os.path.lexists(candidate):
            objects.regular(candidate)
    if path.exists():
        from .migrate import legacy
        if legacy(path):
            raise SystemExit(translate("server.old"))
        with transaction(path) as db:
            for table in ("users", "sessions", "settings", "entries", "events"):
                if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                                  (table,)).fetchone():
                    raise OSError(translate("migration.integrity"))
            if not db.execute("SELECT 1 FROM settings WHERE id=1").fetchone():
                raise OSError(translate("migration.integrity"))
            db.execute("SELECT object_key FROM entries LIMIT 0")
    elif any(os.path.lexists(path.parent / name) for name in ("pending", "quarantine")):
        raise OSError(translate("migration.integrity"))
    root = objects.directory(path.parent / "objects")
    with transaction(path) as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS users(
          id INTEGER PRIMARY KEY, login TEXT UNIQUE, password TEXT, admin INTEGER, active INTEGER DEFAULT 1);
        CREATE TABLE IF NOT EXISTS sessions(
          hash TEXT PRIMARY KEY, user INTEGER REFERENCES users, expires INTEGER);
        CREATE TABLE IF NOT EXISTS settings(
          id INTEGER PRIMARY KEY CHECK(id=1), revision INTEGER DEFAULT 0, token TEXT, seen INTEGER);
        INSERT OR IGNORE INTO settings(id) VALUES(1);
        CREATE TABLE IF NOT EXISTS entries(
          id INTEGER PRIMARY KEY AUTOINCREMENT, parent INTEGER REFERENCES entries,
          name TEXT, folded TEXT, folder INTEGER, object_key TEXT, size INTEGER, sha TEXT,
          trash INTEGER, modified INTEGER);
        CREATE UNIQUE INDEX IF NOT EXISTS names ON entries(ifnull(parent,0),folded)
          WHERE trash IS NULL;
        CREATE TABLE IF NOT EXISTS events(
          id INTEGER PRIMARY KEY, stamp INTEGER, actor TEXT, action TEXT, target TEXT);
        """)
        # executescript ends the previous transaction.
        db.execute("BEGIN EXCLUSIVE")
        if ([r[0] for r in db.execute("PRAGMA integrity_check")] != ["ok"]
                or db.execute("PRAGMA foreign_key_check").fetchone()):
            raise OSError(translate("migration.integrity"))
        objects.cleanup(root, db, quota)
        return not db.execute("SELECT 1 FROM users").fetchone()


def add_user(db, login, password, admin=False):
    validate_user(login, password)
    check(not db.execute("SELECT 1 FROM users WHERE login=?", (login.casefold(),)).fetchone(),
          "error.login_taken", 409)
    db.execute("INSERT INTO users(login,password,admin) VALUES(?,?,?)",
               (login.casefold(), password_hash(password), int(admin)))


def log(db, actor, action, target=""):
    db.execute("INSERT INTO events(stamp,actor,action,target) VALUES(unixepoch(),?,?,?)",
               (actor, action, target))
    db.execute("DELETE FROM events WHERE id <= last_insert_rowid()-2000")


def used(db):
    return db.execute("SELECT coalesce(sum(size),0) FROM entries").fetchone()[0]


def entry(db, key, deleted=False):
    row = db.execute("SELECT id,name,parent,folder,trash,sha,object_key,size FROM entries WHERE id=?", (key,)).fetchone()
    check(row and (row["trash"] is not None) == deleted, "error.item", 404)
    return row


def available(db, parent, name, exclude=0):
    if parent is not None:
        check(entry(db, parent)["folder"], "error.parent")
    check(not db.execute("""SELECT 1 FROM entries WHERE parent IS ? AND folded=?
          AND trash IS NULL AND id!=?""", (parent, name.casefold(), exclude)).fetchone(),
          "error.taken", 409)


def create(db, parent, name, object_key=None, sha=None, size=None):
    name = valid_name(name)
    available(db, parent, name)
    db.execute("""INSERT INTO entries(parent,name,folded,folder,object_key,sha,size,modified)
                  VALUES(?,?,?,?,?,?,?,unixepoch())""",
               (parent, name, name.casefold(), object_key is None, object_key, sha, size))


def change(db, op, key, name):
    restore = op == "restore"
    row = entry(db, key, restore)
    if op == "trash":
        # Group only items deleted together.
        db.execute("""WITH RECURSIVE tree(id) AS (
            SELECT ? UNION ALL SELECT e.id FROM entries e JOIN tree t ON e.parent=t.id
            WHERE e.trash IS NULL)
            UPDATE entries SET trash=? WHERE id IN (SELECT id FROM tree)""", (key, key))
    else:
        check(not restore or row["trash"] == key, "error.restore")
        name = valid_name(row["name"] if restore and name is None else name)
        available(db, row["parent"], name, key)
        db.execute("UPDATE entries SET name=?,folded=?,modified=unixepoch() WHERE id=?",
                   (name, name.casefold(), key))
        if restore:
            db.execute("UPDATE entries SET trash=NULL WHERE trash=?", (key,))
    return row["name"]
