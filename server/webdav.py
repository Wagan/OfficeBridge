# Author: Vagan Sarukhanov
# Company: Magnetoring LLC (Armenia)
# Email: vagan@magnetoring.am
# Date: 23.12.2026
"""Opt-in WebDAV view of the existing OfficeBridge namespace."""
import asyncio
import base64
from collections import deque
from contextlib import AbstractContextManager, contextmanager
from email.utils import parsedate_to_datetime
import logging
import re
import time
from urllib.parse import quote, unquote, urlsplit

from a2wsgi import WSGIMiddleware
from fastapi import HTTPException, Response
from starlette.datastructures import Headers
from wsgidav import util
from wsgidav.dav_error import DAVError
from wsgidav.dav_provider import DAVCollection, DAVNonCollection, DAVProvider
from wsgidav.error_printer import ErrorPrinter
from wsgidav.request_resolver import RequestResolver
from wsgidav.wsgidav_app import WsgiDAVApp

from . import objects, store
from .exchange import advance

METHODS = "OPTIONS PROPFIND GET HEAD PUT MKCOL DELETE MOVE COPY LOCK UNLOCK PROPPATCH".split()
READ = {"OPTIONS", "PROPFIND", "GET", "HEAD"}
COLUMNS = "id,parent,name,folder,size,sha,object_key,modified"
ROOT = dict(id=None, parent=None, name="", folder=True, modified=None)
XML_LIMIT = 65536


def require(ok, status=409):
    if not ok:
        raise DAVError(status)


def segments(path):
    if path in ("", "/"):
        return []
    require(path.startswith("/") and "//" not in path, 400)
    try:
        return [store.valid_name(s) for s in path.strip("/").split("/")]
    except (HTTPException, UnicodeError):
        raise DAVError(400) from None


def resolve(db, path):
    row, canonical = ROOT, ""
    for name in segments(path):
        if not row["folder"]:
            return None, None
        row = db.execute(f"SELECT {COLUMNS} FROM entries WHERE parent IS ? AND folded=? "
                         "AND trash IS NULL", (row["id"], name.casefold())).fetchone()
        if row is None:
            return None, None
        canonical += "/" + row["name"]
    return row, canonical or "/"


def child(parent, name):
    return parent.rstrip("/") + "/" + name


def ref(path):
    return quote("/dav" + path.rstrip("/"))


def api_path(db, key):
    names = []
    while key:
        row = store.entry(db, key)
        names.append(row["name"])
        key = row["parent"]
    return "/" + "/".join(reversed(names))


def active(db, env):
    actor = env["wsgidav.auth.user_name"]
    require(db.execute("SELECT 1 FROM users WHERE id=? AND login=? AND active=1",
                       (env["ob.id"], actor)).fetchone(), 403)
    return actor


@contextmanager
def transaction(provider, env):
    try:
        with store.transaction(provider.exchange.path) as db:
            active(db, env)
            yield db
    except HTTPException as error:
        raise DAVError(error.status_code) from None


class Provider(DAVProvider):
    def __init__(self, exchange):
        super().__init__()
        self.exchange = exchange

    def get_resource_inst(self, path, environ):
        if path is None:
            return None
        # LOCK on an unmapped URL needs a lockroot href before the 201 reply.
        new = environ.get("ob.new_lock")
        if new and new.path == path:
            return new
        with transaction(self, environ) as db:
            row, canonical = resolve(db, path)
        if row is None:
            return None
        cls = Folder if row["folder"] else File
        return cls(canonical, environ, row)

    def api_check(self, db, op, key, parent):
        # API clients cannot submit DAV tokens, even for the same account.
        targets = []
        if op == "restore":
            parent = store.entry(db, key, True)["parent"]
        if op in ("create", "mkdir", "restore"):
            targets.append((api_path(db, parent), "0"))
        else:
            path = api_path(db, key)
            targets.append((path, "infinity"))
            if op != "replace":
                targets.append((path.rpartition("/")[0], "0"))
        try:
            for path, depth in targets:
                self.lock_manager.check_write_permission(url=ref(path), depth=depth,
                                                         token_list=[], principal="")
        except DAVError:
            raise HTTPException(409, "error.locked") from None


class Resource:
    def __init__(self, path, environ, row):
        super().__init__(path, environ)
        self.row = row
        self.exchange = self.provider.exchange

    def get_last_modified(self):
        return self.row["modified"]

    def set_property_value(self, name, value, *, dry_run=False):
        if name != "{urn:schemas-microsoft-com:}Win32LastModifiedTime":
            raise DAVError(403)
        require(self.row["id"] and value is not None, 403)
        try:
            stamp = parsedate_to_datetime(value.text)
            require(stamp.tzinfo is not None and 1970 <= stamp.year <= 9999, 409)
            modified = int(stamp.timestamp())
        except (ValueError, TypeError, OverflowError, OSError):
            raise DAVError(409) from None
        if not dry_run:
            self.check_write(self.path)
            with transaction(self.provider, self.environ) as db:
                db.execute("UPDATE entries SET modified=? WHERE id=?", (modified, self.row["id"]))
                advance(db)
                store.log(db, active(db, self.environ), "audit.timestamp", self.path)

    def check_write(self, path, depth="0"):
        self.provider.lock_manager.check_write_permission(
            url=ref(path), depth=depth, token_list=self.environ.get("wsgidav.ifLockTokenList", []),
            principal=self.environ["wsgidav.auth.user_name"])

    def guarded(self, path, row, *, destination=False):
        # Overwrite: T alone does not establish which version the client edited.
        self.check_write(path)
        locks = self.provider.lock_manager.get_indirect_url_lock_list(ref(path))
        if locks:
            return
        etag = '"{}-{}"'.format(row["id"], row["sha"])
        require(not destination and self.environ.get("HTTP_IF_MATCH") == etag, 412)

    def handle_delete(self):
        require(self.row["id"], 403)
        self.check_write(self.path, "infinity")
        with transaction(self.provider, self.environ) as db:
            store.change(db, "trash", self.row["id"], None)
            advance(db)
            store.log(db, active(db, self.environ), "audit.trash", self.path)
        self.provider.lock_manager.remove_all_locks_from_url(ref(self.path), recursive=True)
        return True

    def destination(self, db, path):
        parts = segments(path)
        require(parts and self.row["id"], 403)
        parent, base = resolve(db, "/" + "/".join(parts[:-1]))
        require(parent and parent["folder"])
        name = parts[-1]
        target, actual = resolve(db, path)
        dest = child(base, name)
        self.check_write(base)
        require(not self.is_collection or not (base == self.path or base.startswith(self.path + "/")), 403)
        if target and target["id"] != self.row["id"]:
            require(not target["folder"] and not self.is_collection, 403)
            self.guarded(actual, target, destination=True)
            # Retain the canonical spelling and therefore the destination lock URL.
            name, dest = target["name"], actual
        return parent["id"], name, target, dest

    def handle_move(self, dest_path):
        with transaction(self.provider, self.environ) as db:
            parent, name, target, dest = self.destination(db, dest_path)
            key = self.row["id"]
            if target and target["id"] != key:
                store.change(db, "trash", target["id"], None)
                store.log(db, active(db, self.environ), "audit.trash", dest)
            store.available(db, parent, name, key)
            db.execute("UPDATE entries SET parent=?,name=?,folded=?,modified=unixepoch() WHERE id=?",
                       (parent, name, name.casefold(), key))
            advance(db)
            store.log(db, active(db, self.environ), "audit.rename", self.path + " → " + dest)
        self.provider.lock_manager.remove_all_locks_from_url(ref(self.path), recursive=True)
        return True

    def handle_copy(self, dest_path, *, depth_infinity):
        require(not self.is_collection, 403)
        with transaction(self.provider, self.environ) as db:
            parent, name, target, _ = self.destination(db, dest_path)
            require(not target or target["id"] != self.row["id"], 403)
            self.capacity(db, self.row["size"])
        with self.exchange.pending() as obj, self.get_content() as source:
            while block := source.read(objects.CHUNK):
                obj.write(block)
            require(obj.sha.hexdigest() == self.row["sha"], 500)

            def authorize(db):
                self.destination(db, dest_path)
                return active(db, self.environ)

            self.exchange.publish(obj, parent, name, target and target["id"], authorize, "audit.copy")
        return True


class Folder(Resource, DAVCollection):
    def get_member_list(self):
        with transaction(self.provider, self.environ) as db:
            rows = db.execute(f"SELECT {COLUMNS} FROM entries WHERE parent IS ? "
                              "AND trash IS NULL ORDER BY folded LIMIT 4097", (self.row["id"],)).fetchall()
        require(len(rows) <= 4096, 507)
        return [(Folder if r["folder"] else File)(child(self.path, r["name"]), self.environ, r)
                for r in rows]

    def get_member_names(self):
        return [r.row["name"] for r in self.get_member_list()]

    def create_collection(self, name):
        with transaction(self.provider, self.environ) as db:
            store.create(db, self.row["id"], name)
            advance(db)
            store.log(db, active(db, self.environ), "audit.mkdir", child(self.path, name))

    def create_empty_resource(self, name):
        name = segments("/" + name)[0]
        require("HTTP_IF_MATCH" not in self.environ, 412)
        if self.environ.get("HTTP_IF"):
            require(self.provider.lock_manager.get_indirect_url_lock_list(self.get_ref_url()), 412)
        row = dict(id=None, parent=self.row["id"], name=name, size=0, sha=None, modified=None)
        resource = File(child(self.path, name), self.environ, row)
        if self.environ["REQUEST_METHOD"] == "LOCK":
            self.environ["ob.new_lock"] = resource
        return resource


class Reader(AbstractContextManager):
    """Release deferred objects when the last Windows reader closes."""
    def __init__(self, file):
        self.file = file
        self.read, self.seek = file.read, file.seek

    def close(self):
        objects.release(self.file)

    def __exit__(self, *exc):
        self.close()


class File(Resource, DAVNonCollection):
    def get_content_length(self):
        return self.row["size"]

    def support_ranges(self):
        return True

    def support_etag(self):
        return True

    def get_etag(self):
        return f"{self.row['id']}-{self.row['sha']}" if self.row["id"] else None

    def get_content(self):
        file = objects.open_object(self.exchange.root, self.row["object_key"])
        try:
            require(objects.verify(file, self.row["size"], self.row["sha"]), 500)
            with transaction(self.provider, self.environ) as db:
                row, _ = resolve(db, self.path)
                require(row and row["object_key"] == self.row["object_key"], 412)
                store.log(db, active(db, self.environ), "audit.download", self.path)
            return Reader(file)
        except BaseException:
            objects.release(file)
            raise

    def capacity(self, db, size):
        require(size <= self.exchange.maximum, 413)
        require(store.used(db) + self.exchange.reserved() + size <= self.exchange.quota, 507)

    def authorize(self, db):
        actor = active(db, self.environ)
        if self.row["id"]:
            self.guarded(self.path, self.row)
        else:
            self.check_write(self.path.rpartition("/")[0])
        return actor

    def begin_write(self, *, content_type=None):
        self.length = int(self.environ["CONTENT_LENGTH"])
        with transaction(self.provider, self.environ) as db:
            self.authorize(db)
            self.capacity(db, self.length)
        self.pending = self.exchange.pending()
        self.obj = self.pending.__enter__()
        return self

    def write(self, data):
        require(self.obj.size + len(data) <= self.length, 413)
        self.obj.write(data)

    def close(self):
        # WsgiDAV closes its sink before reporting the final transfer result.
        pass

    def end_write(self, *, with_errors):
        if not hasattr(self, "obj"):
            return
        try:
            if not with_errors:
                require(self.obj.size == self.length, 400)
                self.commit(self.obj)
        finally:
            self.pending.__exit__(None, None, None)

    def commit(self, obj):
        try:
            key = self.exchange.publish(obj, self.row["parent"], self.row["name"],
                                        self.row["id"], self.authorize)
        except HTTPException as error:
            raise DAVError(507 if error.status_code == 413 else error.status_code) from None
        self.row = dict(self.row, id=key, sha=obj.sha.hexdigest(), size=obj.size)


def authenticate(exchange, value):
    try:
        scheme, encoded = value.split(" ", 1)
        if scheme.lower() != "basic" or len(encoded) > 2048:
            return None
        name, password = base64.b64decode(encoded, validate=True).decode().split(":", 1)
    except (ValueError, UnicodeError):
        return None
    with store.transaction(exchange.path) as db:
        user = db.execute("SELECT id,login,password,active FROM users WHERE login=?",
                          (name.casefold(),)).fetchone()
    stored = user["password"] if user else "0" * 32 + ":" + "0" * 64
    if store.matches(password, stored) and user and user["active"]:
        return user["id"], user["login"]


def validate_path(raw):
    require(raw.startswith("/dav/") and not re.search(r"%(?![a-fA-F0-9]{2})|%2f|%5c|%25(?:2e|2f|5c)", raw, re.I), 400)
    path = unquote(raw, errors="strict")
    segments(path[4:])
    return path


class Gateway:
    def __init__(self, app, *, provider, total, idle):
        self.app, self.provider = app, provider
        self.total, self.idle = total, idle
        self.failures = deque()
        self.slots = asyncio.Semaphore(4)
        self.auth_slots = asyncio.Semaphore(2)
        # Library diagnostics may include request XML and submitted lock tokens.
        logger = logging.getLogger("wsgidav")
        logger.propagate = False
        logger.handlers[:] = [logging.NullHandler()]
        self.dav = WsgiDAVApp({
            "provider_mapping": {"/dav": provider},
            "middleware_stack": [ErrorPrinter, RequestResolver],
            "verbose": 0, "logging": {"enable": False},
            "dir_browser": {"enable": False}, "suppress_version_info": True,
            "lock_storage": True, "property_manager": None,
        })
        self.bridge = WSGIMiddleware(self.dispatch, workers=4, send_queue_size=2)

    def dispatch(self, env, start):
        env["ob.id"], env["wsgidav.auth.user_name"] = env["asgi.scope"]["ob.user"]
        exchange = self.provider.exchange
        method = env["REQUEST_METHOD"]
        writing = method not in READ
        if writing and not exchange.writer.acquire(False):
            start("423 Locked", [("Content-Length", "0")])
            return
        try:
            if writing and exchange.uploading:
                start("423 Locked", [("Content-Length", "0")])
                return
            if method == "LOCK":
                # Bound abandoned leases, including those held by revoked accounts.
                timeout = util.read_timeout_value_header(env.get("HTTP_TIMEOUT", ""))
                seconds = min(timeout, 3600) if timeout and timeout > 0 else 3600
                env["HTTP_TIMEOUT"] = f"Second-{int(seconds)}"
            if method == "LOCK" and env.get("HTTP_IF"):
                util.parse_if_header_dict(env)
                for token in env["wsgidav.ifLockTokenList"]:
                    lock = self.provider.lock_manager.get_lock(token)
                    if not lock or lock["principal"] != env["wsgidav.auth.user_name"]:
                        start("412 Precondition Failed", [("Content-Length", "0")])
                        return

            def respond(status, headers, exc_info=None):
                new = env.get("ob.new_lock")
                if new and status.startswith("201"):
                    try:
                        with exchange.pending() as obj:
                            new.commit(obj)
                    except Exception:
                        self.provider.lock_manager.remove_all_locks_from_url(new.get_ref_url())
                        raise
                return start(status, headers, exc_info)

            yield from self.dav(env, respond)
        finally:
            if writing:
                exchange.writer.release()

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        path, method = scope["path"], scope["method"]
        if path != "/dav" and not path.startswith("/dav/") and not (path == "/" and method == "OPTIONS"):
            return await self.app(scope, receive, send)
        headers = Headers(scope=scope)

        async def reply(status, **extra):
            await Response(status_code=status, headers=extra)(scope, receive, send)

        origin = "https://" + headers.get("host", "")
        if scope["scheme"] != "https" or not headers.get("host") or headers.get("origin", origin) != origin:
            return await reply(403)
        if method not in METHODS:
            return await reply(405)
        if method == "OPTIONS":
            return await reply(200, **{"DAV": "1, 2", "MS-Author-Via": "DAV", "Allow": ", ".join(METHODS)})
        if self.slots.locked():
            return await reply(503)
        async with self.slots:
            while self.failures and self.failures[0] < time.monotonic() - 60:
                self.failures.popleft()
            if len(self.failures) >= 10:
                return await reply(429)
            async with self.auth_slots:
                user = await asyncio.to_thread(authenticate, self.provider.exchange, headers.get("authorization", ""))
            if not user:
                if headers.get("authorization"):
                    self.failures.append(time.monotonic())
                return await reply(401, **{"WWW-Authenticate": 'Basic realm="OfficeBridge", charset="UTF-8"'})
            try:
                raw = scope.get("raw_path", b"").decode("ascii")
                require(len(raw) <= 8192 and len(headers.get("if", "")) <= 8192, 400)
                require(validate_path(raw + "/" if raw == "/dav" else raw) == ("/dav/" if path == "/dav" else path), 400)
                if method in ("COPY", "MOVE"):
                    target = urlsplit(headers.get("destination", ""))
                    require(not target.query and not target.fragment and
                            ((not target.scheme and not target.netloc) or
                             (target.scheme == "https" and target.netloc.lower() == headers["host"].lower())), 403)
                    require(";" not in validate_path(target.path), 400)
                if method == "PROPFIND":
                    require(headers.get("depth") in ("0", "1"), 403)
                if method == "PUT":
                    require("content-length" in headers, 411)
                length = int(headers.get("content-length", "0"))
                require(length >= 0 and "transfer-encoding" not in headers, 400)
                require(length <= (self.provider.exchange.maximum if method == "PUT" else XML_LIMIT), 413)
            except DAVError as error:
                return await reply(error.value)
            except (ValueError, UnicodeError):
                return await reply(400)

            deadline = time.monotonic() + self.total
            received = 0

            async def bounded():
                nonlocal received
                try:
                    event = await asyncio.wait_for(receive(), min(self.idle, deadline - time.monotonic()))
                except TimeoutError:
                    raise DAVError(408) from None
                received += len(event.get("body", b""))
                require(event["type"] == "http.request" and received <= length, 400)
                require(event.get("more_body") or received == length, 400)
                return event

            async def safe_send(event):
                if event["type"] == "http.response.start" and method in ("GET", "HEAD"):
                    event["headers"].append((b"content-disposition", b"attachment"))
                await send(event)

            clean = [(k, v) for k, v in scope["headers"] if k not in (b"authorization", b"cookie")
                     and not k.startswith(b"x-forwarded-")]
            await self.bridge(dict(scope, path="/dav/" if path == "/dav" else path,
                                   headers=clean, **{"ob.user": user}), bounded, safe_send)


def mount(app, exchange, total, idle):
    exchange.dav = Provider(exchange)
    app.add_middleware(Gateway, provider=exchange.dav, total=total, idle=idle)
