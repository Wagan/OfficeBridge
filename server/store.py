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


def policy_values(mb, days, auto):
    check(all(isinstance(v, str) and re.fullmatch("[0-9]{1,9}", v) and int(v) > 0
              for v in (mb, days)) and auto in ("0", "1"), "error.trash_settings")
    return int(mb), int(days), int(auto)


def initial_policy(upgrade=False):
    return policy_values(os.getenv("OFFICEBRIDGE_TRASH_MB", "1024"),
                         os.getenv("OFFICEBRIDGE_TRASH_DAYS", "30"),
                         "0" if upgrade else os.getenv("OFFICEBRIDGE_TRASH_AUTO", "1"))


def schema2(db, policy):
    db.execute("ALTER TABLE entries ADD COLUMN deleted_at INTEGER")
    db.execute("ALTER TABLE settings ADD COLUMN trash_mb INTEGER")
    db.execute("ALTER TABLE settings ADD COLUMN trash_days INTEGER")
    db.execute("ALTER TABLE settings ADD COLUMN trash_auto INTEGER")
    db.execute("UPDATE settings SET trash_mb=?,trash_days=?,trash_auto=?", policy)
    db.execute("CREATE INDEX trash_groups ON entries(trash)")
    db.execute("CREATE INDEX trash_objects ON entries(object_key)")
    db.execute("PRAGMA user_version=2")


def initialize_locked(path, quota):
    fresh = not path.exists()
    if fresh:
        try:
            policy = initial_policy()
        except HTTPException as error:
            raise SystemExit(translate(error.detail)) from error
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
            if db.execute("PRAGMA user_version").fetchone()[0] != 2:
                raise SystemExit(translate("server.schema_upgrade"))
            db.execute("SELECT object_key,deleted_at FROM entries LIMIT 0")
            db.execute("SELECT trash_mb,trash_days,trash_auto FROM settings LIMIT 0")
    elif any(os.path.lexists(path.parent / name) for name in ("pending", "quarantine")):
        raise OSError(translate("migration.integrity"))
    root = objects.directory(path.parent / "objects")
    with transaction(path) as db:
        # Keep fresh schema creation and policy initialization atomic.
        db.executescript("""
        BEGIN EXCLUSIVE;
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
        if fresh:
            schema2(db, policy)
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
        db.execute("UPDATE entries SET deleted_at=unixepoch() WHERE id=?", (key,))
    else:
        check(not restore or row["trash"] == key, "error.restore")
        name = valid_name(row["name"] if restore and name is None else name)
        available(db, row["parent"], name, key)
        db.execute("UPDATE entries SET name=?,folded=?,modified=unixepoch() WHERE id=?",
                   (name, name.casefold(), key))
        if restore:
            db.execute("UPDATE entries SET trash=NULL,deleted_at=NULL WHERE trash=?", (key,))
    return row["name"]


def storage(db, quota, reserved):
    working, trash, roots, protected = db.execute("""
        SELECT coalesce(sum(CASE WHEN trash IS NULL THEN size END),0),
               coalesce(sum(CASE WHEN trash IS NOT NULL THEN size END),0),
               count(CASE WHEN trash=id THEN 1 END),
               count(CASE WHEN trash=id AND deleted_at IS NULL THEN 1 END)
        FROM entries""").fetchone()
    protected_bytes = 0
    if protected:
        protected_bytes = db.execute("""SELECT coalesce(sum(size),0) FROM entries
            WHERE trash IN (SELECT id FROM entries WHERE trash=id AND deleted_at IS NULL)""").fetchone()[0]
    total = working + trash + reserved
    warning = next((level for level in (100, 90, 80) if total*100 >= quota*level), 0)
    return dict(working=working, trash_bytes=trash, trash_roots=roots, protected_roots=protected,
                protected_bytes=protected_bytes,
                reserved=reserved, used=total, available=max(0, quota-total), warning=warning)


def next_purge(db, now):
    mb, days, enabled = db.execute("SELECT trash_mb,trash_days,trash_auto FROM settings").fetchone()
    if enabled != 1:
        return None
    policy_values(str(mb), str(days), str(enabled))
    total = db.execute("SELECT coalesce(sum(size),0) FROM entries WHERE trash IS NOT NULL").fetchone()[0]
    cutoff = now - days * 86400
    row = db.execute("""
        SELECT id,deleted_at FROM entries AS r
        WHERE trash=id AND typeof(deleted_at)='integer' AND deleted_at BETWEEN 1 AND ?
          AND (deleted_at<=? OR (? AND EXISTS (
              SELECT 1 FROM entries WHERE trash=r.id AND size>0)))
        ORDER BY deleted_at,id LIMIT 1""", (now, cutoff, total > mb * 1024**2)).fetchone()
    if row:
        return row[0], "audit.expired" if row[1] <= cutoff else "audit.capacity"
    return None


def purge(db, root, key, actor, action):
    row = entry(db, key, True)
    check(row["trash"] == key, "error.confirm")
    # Reject broken trees and objects also referenced outside the selected group.
    invalid = db.execute("""SELECT 1 FROM entries e WHERE e.trash=? AND
        ((e.id!=? AND NOT EXISTS (SELECT 1 FROM entries p
          WHERE p.id=e.parent AND p.folder=1 AND p.trash=e.trash))
         OR (e.folder=0 AND EXISTS (SELECT 1 FROM entries other
             WHERE other.object_key=e.object_key AND other.id!=e.id))) LIMIT 1""", (key, key))
    check(not invalid.fetchone(), "error.integrity", 500)
    removed = []
    size = 0
    for obj, sha, length in db.execute(
            "SELECT object_key,sha,size FROM entries WHERE trash=? AND folder=0", (key,)):
        path = objects.location(root, obj)
        check(objects.regular(path).st_size == length, "error.integrity", 500)
        removed.append((path, objects.track(root, obj, sha), length))
        size += length
    # Keep independently deleted children recoverable.
    db.execute("""UPDATE entries SET parent=NULL WHERE trash!=?
                  AND parent IN (SELECT id FROM entries WHERE trash=?)""", (key, key))
    db.execute("DELETE FROM entries WHERE trash=?", (key,))
    db.execute("UPDATE settings SET revision=revision+1")
    log(db, actor, action, f"{row['name']} · #{key} · {len(removed)} / {size} B")
    return removed
