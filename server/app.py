# Author: Vagan Sarukhanov
# Company: Magnetoring LLC (Armenia)
# Email: vagan@magnetoring.am
# Date: 16.12.2026
import asyncio
from asyncio import Lock
import officebridge_updates as updates
import hmac
import logging
from contextlib import asynccontextmanager, suppress
import json
import os
import secrets
import sqlite3
import time
from pathlib import Path
from urllib.parse import quote, unquote

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from starlette.requests import ClientDisconnect

from officebridge_i18n import PACKS, translate
from . import objects, store
from .store import check, digest, entry, log, transaction

WEB = Path(__file__).resolve().parents[1] / "web"
COMPONENT = json.loads((WEB.parent / "packaging/release/components.json").read_bytes())["server"]
COOKIE = "__Host-officebridge"
MIB = 1024**2


# Legacy clients and historical rows use the original Russian action labels.
ACTIONS = {translate(key, "ru"): key for key in PACKS["en"]["messages"] if key.startswith("audit.")}


def event_record(row):
    event = dict(row)
    action = event["action"]
    key = ACTIONS.get(action, action)
    if key in ACTIONS.values():
        event.update(action_id=key, action=translate(key, "ru"))
    return event


def problem(key, status):
    return JSONResponse({"detail": translate(key, "ru"), "message_id": key, "params": {}}, status)


def identity(db, request, agent=False, admin=False):
    bearer = request.headers.get("authorization")
    if bearer:
        check(agent and bearer.startswith("Bearer "), "error.denied", 403)
        token = db.execute("SELECT token FROM settings").fetchone()[0]
        check(token and hmac.compare_digest(token, digest(bearer[7:])), "error.token", 401)
        return {"login": "[агент]", "admin": False}
    user = db.execute("""SELECT users.* FROM users JOIN sessions ON users.id=sessions.user
        WHERE hash=? AND expires>unixepoch() AND active=1""",
        (digest(request.cookies.get(COOKIE, "")),)).fetchone()
    check(user, "error.sign_in", 401)
    check(not admin or user["admin"], "error.admin", 403)
    return user


def revision(db):
    return db.execute("SELECT revision FROM settings").fetchone()[0]


def expected(db, request):
    check(str(revision(db)) == request.headers.get("x-revision"),
          "error.changed", 409)


def advance(db):
    db.execute("UPDATE settings SET revision=revision+1")


async def body(request, limit):
    data = bytearray()
    async with asyncio.timeout(90):
        async for part in request.stream():
            check(len(data) + len(part) <= limit, "error.limit", 413)
            data.extend(part)
    return data


async def fields(request):
    raw = await body(request, 8192)
    try:
        data = json.loads(raw or b"{}")
        if not isinstance(data, dict):
            raise ValueError
        for key, value in data.items():
            if key in ("parent", "id"):
                if value is not None and (type(value) != int or not 0 < value < 2**63):
                    raise ValueError
            elif not isinstance(value, str) or len(value.encode()) > 1024:
                raise ValueError
        return data
    except (ValueError, RecursionError):
        raise HTTPException(400, "error.parameters") from None


class FileStream(StreamingResponse):
    def __init__(self, file, row, finished):
        self.finished = finished
        self.file = file
        super().__init__(iter(lambda: file.read(objects.CHUNK), b""),
                         media_type="application/octet-stream", headers={
            "Content-Disposition": "attachment; filename*=UTF-8''" + quote(row["name"], safe=""),
            "Content-Length": str(row["size"]), "X-SHA256": row["sha"]})

    async def __call__(self, scope, receive, send):
        try:
            await super().__call__(scope, receive, send)
        finally:
            self.finished()
            objects.release(self.file)


def upload_timeouts():
    total = os.getenv("OFFICEBRIDGE_UPLOAD_TIMEOUT", "600")
    idle = os.getenv("OFFICEBRIDGE_UPLOAD_IDLE_TIMEOUT", "60")
    if not all(v.isascii() and v.isdecimal() and len(v) <= 9 and int(v) > 0
               for v in (total, idle)):
        raise SystemExit(translate("server.upload_timeouts"))
    return int(total), int(idle)


async def receive_upload(request, obj, length, total, idle):
    clock = asyncio.get_running_loop().time
    start = clock()
    deadline = start + total
    timer = asyncio.timeout_at(min(deadline, start + idle))
    try:
        async with timer:
            async for block in request.stream():
                now = clock()
                # Buffered reads can complete without yielding to the timer callback.
                check(now < timer.when(), "error.upload_timeout", 408)
                if block:
                    check(obj.size + len(block) <= length, "error.size", 413)
                    obj.write(block)
                    timer.reschedule(min(deadline, now + idle))
    except TimeoutError as exc:
        if not timer.expired():
            raise
        raise HTTPException(408, "error.upload_timeout") from exc


def application(path, quota=512*MIB, max_file=32*MIB):
    total_timeout, idle_timeout = upload_timeouts()
    root = path.parent / "objects"
    with transaction(path) as db:
        held = objects.reserved(root, db)
    deferred = {}
    uploading = False
    downloads = 0

    def reserved():
        for item in list(deferred):
            if not os.path.lexists(item):
                del deferred[item]
        return held + sum(deferred.values())

    def dispose(removed):
        failed = False
        for item, receipt, length in removed:
            objects.discard(item)
            if os.path.lexists(item):
                deferred[item] = length
                failed = True
            else:
                objects.discard(receipt)
        if failed:
            with transaction(path) as db:
                log(db, "[system]", "audit.deferred")
        return not failed

    async def cleanup(request=None, data=None):
        automatic = request is None
        completed = 0
        current = None
        now = int(time.time())
        while True:
            try:
                with transaction(path) as db:
                    if automatic:
                        if uploading or downloads:
                            break
                        choice = store.next_purge(db, now)
                        if not choice:
                            break
                        key, action = choice
                        actor = "[system]"
                    else:
                        actor = identity(db, request, admin=True)["login"]
                        if current is None:
                            expected(db, request)
                            check(data.get("confirm") == "empty", "error.confirm")
                        check(not uploading, "error.upload_busy", 429)
                        row = db.execute("SELECT id FROM entries WHERE trash=id ORDER BY id LIMIT 1").fetchone()
                        if not row:
                            break
                        key, action = row[0], "audit.empty"
                    if current is not None:
                        check(revision(db) == current, "error.changed", 409)
                    removed = store.purge(db, root, key, actor, action)
                    current = revision(db)
                completed += 1
                if not dispose(removed):
                    return {"completed": completed, "partial": True}
            except (HTTPException, OSError, sqlite3.Error):
                if not completed:
                    raise
                return {"completed": completed, "partial": True}
            await asyncio.sleep(0)
        return {"completed": completed, "partial": False}

    async def schedule():
        while True:
            await asyncio.sleep(3600)
            try:
                if (await cleanup())["partial"]:
                    logging.warning(translate("web.partial"))
            except (HTTPException, OSError, sqlite3.Error):
                logging.exception(translate("web.partial"))

    @asynccontextmanager
    async def lifespan(app):
        task = asyncio.create_task(schedule())
        try:
            yield
        finally:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.state.cleanup = cleanup
    attempts = []

    @app.middleware("http")
    async def security(request: Request, call_next):
        origin = request.headers.get("origin")
        if (request.url.scheme != "https" or
                (origin and origin != "https://" + request.headers["host"]) or
                (request.method == "POST" and request.headers.get("x-officebridge") != "1")):
            return problem("error.forbidden", 403)
        try:
            response = await call_next(request)
        except ClientDisconnect:
            return Response(status_code=499)
        except (sqlite3.Error, OSError):
            return problem("error.storage", 503)
        response.headers.update({
            "Cache-Control": "no-store",
            "Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'; object-src 'none'; base-uri 'none'",
            "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "no-referrer",
        })
        return response

    @app.exception_handler(HTTPException)
    async def application_error(request, exc):
        return problem(exc.detail, exc.status_code)

    update_lock = Lock()

    @app.post("/api/updates")
    async def check_updates(request: Request, preview: bool = False):
        with transaction(path) as db:
            identity(db, request, admin=True)
        check(not update_lock.locked(), "update.unavailable", 429)
        tag = "server-v" + COMPONENT["version"]
        if COMPONENT.get("build"):
            tag += "-" + COMPONENT["build"]
        async with update_lock:
            try:
                release = await asyncio.to_thread(updates.discover, "server", tag, preview)
            except updates.UpdateError as error:
                return problem(str(error), 503)
        return {"installed": tag, "tag": release["tag"] if release else None,
                "bytes": release["bytes"] if release else 0}

    @app.get("/api/compatibility")
    async def compatibility(request: Request):
        with transaction(path) as db:
            identity(db, request, agent=True)
        return {"server_version": COMPONENT["version"], "api_min": COMPONENT["api_min"],
                "api_max": COMPONENT["api_max"], "schema_version": 2}

    @app.get("/locales")
    async def locales():
        return {code: {name: dict(values) for name, values in pack.items()}
                for code, pack in PACKS.items()}

    @app.get("/")
    async def index():
        return FileResponse(WEB / "index.html")

    @app.get("/web/{asset}")
    async def asset_file(asset: str):
        check(asset in ("app.js", "sha256.js", "style.css"), "error.missing", 404)
        return FileResponse(WEB / asset)

    @app.post("/api/login")
    async def login(request: Request, response: Response):
        data = await fields(request)
        now = time.monotonic()
        attempts[:] = [t for t in attempts if now - t < 60]
        check(len(attempts) < 10, "error.attempts", 429)
        attempts.append(now)
        with transaction(path) as db:
            user = db.execute("SELECT * FROM users WHERE login=?",
                              (data.get("login", "").casefold(),)).fetchone()
            password = data.get("password", "")
            stored = user["password"] if user else "0" * 32 + ":" + "0" * 64
            good = store.matches(password, stored)
            check(user and good and user["active"], "error.credentials", 401)
            attempts.pop()
            token = secrets.token_urlsafe(32)
            db.execute("DELETE FROM sessions WHERE expires<=unixepoch() OR hash=?",
                       (digest(request.cookies.get(COOKIE, "")),))
            db.execute("INSERT INTO sessions VALUES(?,?,unixepoch()+28800)", (digest(token), user["id"]))
            log(db, user["login"], "audit.login")
            response.set_cookie(COOKIE, token, secure=True, httponly=True, samesite="strict", max_age=28800)
        return {}

    @app.get("/api/state")
    async def state(request: Request):
        with transaction(path) as db:
            user = identity(db, request, agent=True)
            config = db.execute("SELECT * FROM settings").fetchone()
            result = dict(login=user["login"], admin=bool(user["admin"]), revision=config["revision"],
                          seen=config["seen"], registered=bool(config["token"]), **store.storage(db, quota, reserved()),
                          quota=quota, max_file=min(max_file, quota))
            result["entries"] = [dict(r) for r in db.execute("""SELECT id,parent,name,folder,
                sha,modified,trash,size,deleted_at FROM entries
                WHERE trash IS NULL OR (trash=id AND ?) ORDER BY folder DESC,folded""",
                (not request.headers.get("authorization"),))]
            if user["admin"]:
                result["policy"] = dict(mb=config["trash_mb"], days=config["trash_days"],
                                        auto=bool(config["trash_auto"]))
                result["users"] = [dict(r) for r in db.execute("SELECT id,login,admin,active FROM users")]
                result["events"] = [event_record(r) for r in db.execute("SELECT * FROM events ORDER BY id DESC LIMIT 100")]
            return result

    @app.get("/api/file/{key}")
    async def download(key: int, request: Request, sha: str | None = None):
        check(0 < key < 2**63, "error.file_id")
        with transaction(path) as db:
            user = identity(db, request, agent=True)
            row = entry(db, key)
            check(not row["folder"], "error.folder")
            check(sha is None or sha == row["sha"], "error.version", 409)
        nonlocal downloads

        def finished():
            nonlocal downloads
            downloads -= 1

        file = objects.open_object(root, row["object_key"])
        downloads += 1
        try:
            check(await asyncio.to_thread(objects.verify, file, row["size"], row["sha"]),
                  "error.integrity", 500)
            with transaction(path) as db:
                user = identity(db, request, agent=True)
                check(entry(db, key)["object_key"] == row["object_key"], "error.version", 409)
                log(db, user["login"], "audit.download", row["name"])
            return FileStream(file, row, finished)
        except BaseException:
            finished()
            objects.release(file)
            raise

    @app.post("/api/upload")
    async def upload(request: Request, parent: int = 0, replace: int = 0):
        nonlocal uploading
        check(0 <= parent < 2**63 and 0 <= replace < 2**63, "error.id")
        with transaction(path) as db:
            identity(db, request, agent=True)
            expected(db, request)
            limit = min(max_file, quota - store.used(db) - reserved())
        check(not uploading, "error.upload_busy", 429)
        name = store.valid_name(unquote(request.headers.get("x-name", "")))
        length = request.headers.get("content-length", "")
        check(length.isdigit() and len(length) <= 12 and int(length) <= limit,
              "error.space", 413)
        uploading = True
        old_key = None
        marker = None
        try:
            with objects.Pending(root) as obj:
                candidate = objects.directory(root.parent / "pending") / obj.temp.name
                candidate.touch(mode=0o600, exist_ok=False)
                marker = candidate
                await receive_upload(request, obj, int(length), total_timeout, idle_timeout)
                sha = obj.sha.hexdigest()
                check(obj.size == int(length) and sha == request.headers.get("x-sha256"),
                      "error.digest")
                with transaction(path) as db:
                    user = identity(db, request, agent=True)
                    expected(db, request)
                    check(store.used(db) + reserved() + obj.size <= quota, "error.quota", 413)
                    if replace:
                        old = entry(db, replace)
                        check(not old["folder"] and old["name"] == name and old["parent"] == (parent or None),
                              "error.target", 409)
                        old_key = old["object_key"]
                        old_size = objects.regular(objects.location(root, old_key)).st_size
                        retired = objects.track(root, old_key, old["sha"])
                        db.execute("""UPDATE entries SET object_key=?,size=?,sha=?,modified=unixepoch()
                                      WHERE id=?""", (obj.key, obj.size, sha, replace))
                    else:
                        store.create(db, parent or None, name, obj.key, sha, obj.size)
                    advance(db)
                    log(db, user["login"], "audit.replace" if replace else "audit.upload", name)
                    published = objects.track(root, obj.key, sha)
                    obj.publish()
            objects.discard(published)
            if old_key:
                previous = objects.location(root, old_key)
                dispose([(previous, retired, old_size)])
            return {"sha": sha}
        finally:
            if marker is not None and not os.path.lexists(obj.temp):
                objects.discard(marker)
            uploading = False

    @app.post("/api/{op}")
    async def command(op: str, request: Request, response: Response):
        data = await fields(request)
        if op == "empty_trash":
            return await cleanup(request, data)
        removed = []
        key = data.get("id")
        name = data.get("name")
        actions = {"mkdir": "audit.mkdir", "rename": "audit.rename", "trash": "audit.trash",
                   "restore": "audit.restore", "purge": "audit.purge"}
        with transaction(path) as db:
            user = identity(db, request, agent=op in ("mkdir", "rename", "trash", "heartbeat"),
                            admin=op not in (*actions, "logout", "heartbeat") or op == "purge")
            actor = user["login"]
            if op == "logout":
                db.execute("DELETE FROM sessions WHERE hash=?", (digest(request.cookies.get(COOKIE, "")),))
                response.delete_cookie(COOKIE, secure=True, httponly=True, samesite="strict")
                log(db, actor, "audit.logout")
            elif op == "heartbeat":
                check(request.headers.get("authorization"), "error.agent_only", 403)
                db.execute("UPDATE settings SET seen=unixepoch()")
            elif op == "user":
                login = data.get("login", "")
                store.add_user(db, login, data.get("password", ""))
                log(db, actor, "audit.user", login)
            elif op == "toggle":
                target = db.execute("SELECT * FROM users WHERE id=? AND admin=0", (key,)).fetchone()
                check(target, "error.user", 404)
                db.execute("UPDATE users SET active=1-active WHERE id=?", (key,))
                db.execute("DELETE FROM sessions WHERE user=?", (key,))
                log(db, actor, "audit.block" if target["active"] else "audit.unblock", target["login"])
            elif op in ("token", "revoke"):
                token = secrets.token_urlsafe(32) if op == "token" else None
                db.execute("UPDATE settings SET token=?,seen=NULL", (digest(token) if token else None,))
                log(db, actor, "audit.issue" if token else "audit.revoke")
                return {"token": token}
            elif op == "trash_policy":
                expected(db, request)
                values = store.policy_values(data.get("mb"), data.get("days"), data.get("auto"))
                db.execute("UPDATE settings SET trash_mb=?,trash_days=?,trash_auto=?", values)
                advance(db)
                log(db, actor, "audit.policy")
            elif op in actions:
                expected(db, request)
                if op in ("mkdir", "rename"):
                    check(name, "error.name_required")
                if op == "mkdir":
                    store.create(db, data.get("parent"), name)
                    target = name
                elif op == "purge":
                    row = entry(db, key, True)
                    check(row["trash"] == key and data.get("confirm") == row["name"],
                          "error.confirm")
                    removed = store.purge(db, root, key, actor, "audit.purge")
                else:
                    target = store.change(db, op, key, name)
                    if op == "rename":
                        target += " → " + name
                if op != "purge":
                    advance(db)
                    log(db, actor, actions[op], target)
            else:
                raise HTTPException(404, "error.operation")
        if removed and not dispose(removed):
            return {"partial": True}
        return {}

    return app
