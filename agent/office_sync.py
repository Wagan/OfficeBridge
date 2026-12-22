# Author: Vagan Sarukhanov
# Company: Magnetoring LLC (Armenia)
# Email: vagan@magnetoring.am
# Date: 17.12.2026
"""One folder and one agent. Only relative names travel over the network."""
from contextlib import contextmanager, suppress
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import secrets
import shutil
import ssl
import stat
import sys
import tempfile
import unicodedata
from urllib.parse import quote, urlsplit

import httpx

from officebridge_i18n import translate

DIR = "dir"
META = ".officebridge"
BLOCK = 256 * 1024


@dataclass
class Message:
    key: str
    params: dict

    def render(self, lang=None):
        return translate(self.key, lang, **self.params)

    def __str__(self):
        return self.render()


class SyncError(Exception):
    def __str__(self):
        return translate(self.args[0])


def require(ok, message):
    if not ok:
        raise SyncError(message)


def origin(url):
    parsed = urlsplit(url)
    require(parsed.scheme == "https" and parsed.hostname and not parsed.username
            and "@" not in parsed.netloc and not parsed.query and not parsed.fragment
            and parsed.path in ("", "/") and not re.search(r"[\s\\%]", url)
            and parsed.port != 0, "sync.url")
    return "https://" + parsed.netloc.lower()


def valid(name):
    require(isinstance(name, str) and name and name.casefold() != META
            and not name.endswith((" ", ".")) and len(name.encode("utf-16-le")) <= 510
            and unicodedata.normalize("NFC", name) == name
            and not re.search(r'[<>:"/\\|?*\x00-\x1f]', name)
            and not re.fullmatch(r"CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|(?:COM|LPT)[1-9¹²³]",
                                 name.split(".")[0].rstrip().upper()),
            "sync.name")
    return name


def info(path):
    s = path.lstat()
    require(not stat.S_ISLNK(s.st_mode) and not getattr(s, "st_file_attributes", 0)
            & stat.FILE_ATTRIBUTE_REPARSE_POINT, "sync.link")
    require(stat.S_ISDIR(s.st_mode) or (stat.S_ISREG(s.st_mode) and s.st_nlink == 1),
            "sync.unsafe")
    return s


def identity(path):
    try:
        for ancestor in reversed(path.parents):
            info(ancestor)
        s = info(path)
    except OSError as exc:
        raise SyncError("sync.unavailable") from exc
    require(stat.S_ISDIR(s.st_mode), "sync.folder")
    return [s.st_dev, s.st_ino, getattr(s, "st_birthtime_ns", 0)]


def atomic(path, value, agent=None):
    if agent:
        content = json.dumps(value, ensure_ascii=False).encode()
        with agent.stage(hashlib.sha256(content).hexdigest(), state=True) as tmp:
            with tmp.open("wb") as stream:
                stream.write(content)
                stream.flush()
                os.fsync(stream.fileno())
            tmp.replace(path)
        return
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False, mode="w", encoding="utf-8") as f:
        tmp = Path(f.name)
        try:
            json.dump(value, f, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
        except BaseException:
            f.close()
            tmp.unlink(missing_ok=True)
            raise
    try:
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def fingerprint(path):
    before = info(path)
    if stat.S_ISDIR(before.st_mode):
        return DIR
    with path.open("rb") as file:
        require(os.path.samestat(before, os.fstat(file.fileno())), "sync.opened")
        result = hashlib.file_digest(file, "sha256").hexdigest()
    after = info(path)
    require(os.path.samestat(before, after) and before.st_mtime_ns == after.st_mtime_ns
            and before.st_size == after.st_size, "sync.changing")
    return result


def unique(paths):
    require(len({p.casefold() for p in paths}) == len(paths), "sync.case")


def scan(root, nodes=None):
    result = {}
    def walk(folder, prefix):
        with os.scandir(folder) as listing:
            for item in listing:
                if not prefix and item.name == META:
                    info(Path(item.path))
                    continue
                key = prefix + valid(item.name)
                path = Path(item.path)
                result[key] = fingerprint(path)
                if nodes is not None:
                    s = info(path)
                    nodes[key] = [s.st_dev, s.st_ino, getattr(s, "st_birthtime_ns", 0)]
                if result[key] == DIR:
                    walk(path, key + "/")
    walk(root, "")
    unique(result)
    return result


def snapshot(data):
    rows = {r["id"]: r for r in data["entries"] if r["trash"] is None}
    tree, ids = {}, {}
    for key, row in rows.items():
        parts = []
        cursor = key
        while cursor is not None:
            require(cursor in rows and len(parts) < len(rows), "sync.tree")
            parent = rows[cursor]
            require(cursor == key or parent["folder"], "sync.parent")
            parts.append(valid(parent["name"]))
            cursor = parent["parent"]
        name = "/".join(reversed(parts))
        require(name not in tree and (row["folder"] or re.fullmatch("[a-f0-9]{64}", row["sha"])),
                "sync.metadata")
        tree[name] = DIR if row["folder"] else row["sha"]
        ids[name] = key
    unique(tree)
    return tree, ids


def signature(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


class Agent:
    def __init__(self, url, token, folder, state, cert="", log=print, stopped=lambda: False):
        self.url = origin(url)
        require(re.fullmatch(r"[A-Za-z0-9_-]{20,128}", token), "sync.token")
        self.root = Path(folder)
        require(self.root.is_absolute() and not str(self.root).startswith("\\\\")
                and self.root != self.root.parent and ".." not in self.root.parts,
                "sync.choose")
        self.root_id = identity(self.root)
        self.root = self.root.resolve(strict=True)
        self.state = Path(state)
        home = self.state.parent.resolve()
        project = (Path(sys.executable).resolve().parent if getattr(sys, "frozen", False)
                   else Path(__file__).resolve().parents[1])
        require(not home.is_relative_to(self.root) and not self.root.is_relative_to(home)
                and not project.is_relative_to(self.root) and not self.root.is_relative_to(project),
                "sync.separate")
        self.meta = self.root / META
        self.marker = None
        self.log, self.stopped = log, stopped
        try:
            self.context = ssl.create_default_context(cafile=cert or None)
        except OSError as exc:
            raise SyncError("sync.certificate") from exc
        self.token = token

    def guard(self):
        require(not self.stopped(), "sync.stopped")
        require(identity(self.root) == self.root_id, "sync.replaced")

    def target(self, key):
        self.guard()
        path = self.root
        for part in key.split("/"):
            info(path)
            path /= valid(part)
        return path

    def prepare(self):
        self.guard()
        if not os.path.lexists(self.meta):
            self.meta.mkdir(mode=0o700)
            with (self.meta / "owner").open("xb") as f:
                f.write(b"OfficeBridge-v1:" + secrets.token_hex(16).encode())
        info(self.meta)
        marker = self.meta / "owner"
        require(info(marker).st_size == 48, "sync.private")
        content = marker.read_bytes()
        require(re.fullmatch(rb"OfficeBridge-v1:[a-f0-9]{32}", content),
                "sync.private")
        return content.decode()

    def private_dir(self, name):
        self.prepare()
        folder = self.meta / name
        folder.mkdir(mode=0o700, exist_ok=True)
        info(folder)
        return folder

    def scope(self):
        require(self.prepare() == self.marker, "sync.marker")
        return signature([self.marker, self.url, self.root_id, str(self.root), str(self.state)])

    @contextmanager
    def stage(self, digest, state=False):
        # Only the private profile may authorize recovery in the share.
        profile = self.state.parent
        identity(profile)
        records = profile / "staging"
        records.mkdir(mode=0o700, exist_ok=True)
        identity(records)
        parent = profile if state else self.meta
        kind = "state" if state else "file"
        name = f"ob-{kind}-{secrets.token_hex(16)}.part"
        tmp = parent / name
        scope = self.scope()
        tmp.touch(mode=0o600, exist_ok=False)
        tag = self.stage_id(tmp, scope)
        ticket = records / f"{scope[:24]}.{name}.{digest}.{tag}"
        ticket.touch(mode=0o600, exist_ok=False)
        try:
            yield tmp
        finally:
            if os.path.lexists(tmp):
                require(self.stage_id(tmp, self.scope()) == tag, "sync.private")
                tmp.unlink()
            ticket.unlink()

    @staticmethod
    def stage_id(path, scope):
        s = info(path)
        require(stat.S_ISREG(s.st_mode), "sync.private")
        return signature([scope, s.st_dev, s.st_ino, getattr(s, "st_birthtime_ns", 0)])[:32]

    def recover(self, active):
        from agent import windows
        profile = self.state.parent
        records = profile / "staging"
        if not windows.locked(profile) or not os.path.lexists(records):
            return
        identity(records)
        scope = self.scope()
        for ticket in records.iterdir():
            match = re.fullmatch(scope[:24] + r"[.](ob-(state|file)-[a-f0-9]{32}[.]part)"
                                 r"[.]([a-f0-9]{64})[.]([a-f0-9]{32})", ticket.name)
            if not match or info(ticket).st_size or not ticket.is_file():
                continue
            name, kind, digest, tag = match.groups()
            tmp = (profile if kind == "state" else self.meta) / name
            require(scope == self.scope(), "sync.marker")
            if not os.path.lexists(tmp):
                ticket.unlink()
                continue
            if self.stage_id(tmp, scope) != tag:
                continue
            actual = fingerprint(tmp)
            duplicate = kind == "state" and actual == digest
            if kind == "file" and digest in active:
                # Only discard a complete copy or a proven prefix of a
                # verified, confirmed base. Preserve divergent bytes.
                base = self.private_dir("base") / digest
                require(fingerprint(base) == digest, "sync.confirm")
                with tmp.open("rb") as part, base.open("rb") as source:
                    duplicate = all(block == source.read(len(block))
                                    for block in iter(lambda: part.read(BLOCK), b""))
            require(self.stage_id(tmp, self.scope()) == tag and fingerprint(tmp) == actual,
                    "sync.changing")
            if duplicate:
                tmp.unlink()
            else:
                recovered = tmp.parent / "recovered"
                recovered.mkdir(mode=0o700, exist_ok=True)
                identity(recovered)
                dest = recovered / name
                require(not os.path.lexists(dest), "sync.occupied")
                tmp.rename(dest)
            ticket.unlink()

    def keep_base(self, tree):
        # Keep one confirmed copy in case a web replacement coincides with local deletion.
        cache = self.private_dir("base")
        for key, digest in tree.items():
            if digest == DIR:
                continue
            dest = cache / digest
            if os.path.lexists(dest):
                require(fingerprint(dest) == digest, "sync.confirm")
                continue
            path = self.target(key)
            info(path)
            with self.stage(digest) as tmp:
                shutil.copyfile(path, tmp)
                require(fingerprint(tmp) == digest, "sync.confirm")
                tmp.replace(dest)
        return cache

    def recycle_base(self, key, digest):
        prev = self.private_dir("base") / digest
        require(fingerprint(prev) == digest, "sync.no_copy")
        dst = self.private_dir("Корзина") / signature([key, digest])
        dst.mkdir(mode=0o700, exist_ok=True)
        info(dst)
        saved = dst / valid(key.split("/")[-1])
        if not os.path.lexists(saved):
            with self.stage(digest) as tmp:
                shutil.copyfile(prev, tmp)
                require(fingerprint(tmp) == digest, "sync.trash_write")
                tmp.rename(saved)
        require(fingerprint(saved) == digest, "sync.deleted_copy")
        self.log(Message("sync.saved", {"name": key}))

    def read_base(self):
        try:
            signed = self.state.read_bytes()
            raw = json.loads(signed)
            data = raw["data"]
            if (signature(data) == raw["checksum"] and data["origin"] == self.url
                    and data["folder"] == str(self.root) and data["root"] == self.root_id
                    and data["marker"] == self.marker and data["revision"] <= self.rev):
                return data["tree"], data["ids"], data["nodes"], signed
        except (FileNotFoundError, UnicodeError, ValueError, KeyError, TypeError):
            pass
        self.log(Message("sync.merge", {}))
        return {}, {}, {}, None

    def request(self, method, path, **kwargs):
        self.guard()
        response = self.client.request(method, "/api/" + path, **kwargs)
        response.raise_for_status()
        return response.json()

    def refresh(self, expected=None):
        data = self.request("GET", "state")
        require(expected is None or expected == data["revision"],
                "sync.changed")
        self.rev = data["revision"]
        self.remote, self.ids = snapshot(data)
        self.client.headers["X-Revision"] = str(self.rev)

    def mutate(self, op, **kwargs):
        self.request("POST", op, **kwargs)
        self.refresh(self.rev + 1)

    def upload(self, key, digest, source=None):
        path = self.target(source or key)
        parent, _, name = key.rpartition("/")
        query = {"parent": self.ids[parent] if parent else 0, "replace": self.ids.get(key, 0)}
        before = info(path)
        with path.open("rb") as f:
            require(os.path.samestat(before, os.fstat(f.fileno())), "sync.source")
            def blocks():
                while chunk := f.read(BLOCK):
                    require(not self.stopped(), "sync.pause")
                    yield chunk
            self.mutate("upload", params=query, content=blocks(), headers={
                "X-Name": quote(name, safe=""), "Content-Length": str(before.st_size),
                "X-SHA256": digest})
        require(self.remote.get(key) == digest, "sync.unconfirmed")
        self.log(Message("sync.uploaded", {"name": key}))

    def archive(self, key, digest):
        path = self.target(key)
        require(fingerprint(path) == digest, "sync.local")
        trash = self.private_dir("Корзина")
        dest = trash / secrets.token_hex(12)
        dest.mkdir(mode=0o700)
        saved = dest / path.name
        path.rename(saved)
        require(fingerprint(saved) == digest, "sync.edited")
        return saved

    def download(self, key, digest, prior=None):
        self.prepare()
        with self.stage(digest) as tmp:
            h = hashlib.sha256()
            with self.client.stream("GET", f"/api/file/{self.ids[key]}", params={"sha": digest}) as r:
                r.raise_for_status()
                require(r.headers.get("X-SHA256") == digest, "sync.header")
                with tmp.open("wb") as out:
                    for part in r.iter_bytes(BLOCK):
                        require(not self.stopped(), "sync.pause")
                        h.update(part)
                        out.write(part)
                    out.flush()
                    os.fsync(out.fileno())
            require(h.hexdigest() == digest, "sync.digest")
            self.refresh(self.rev)
            path = self.target(key)
            saved = self.archive(key, prior) if prior else None
            container = identity(saved.parent) if saved else None
            try:
                # Windows rename fails when the destination exists.
                require(not os.path.lexists(path), "sync.occupied")
                tmp.rename(path)
            except BaseException:
                if saved and not os.path.lexists(path) and identity(saved.parent) == container:
                    saved.rename(path)
                    with suppress(OSError):
                        saved.parent.rmdir()
                raise
            if saved and identity(saved.parent) == container and fingerprint(saved) == prior:
                saved.unlink()
                with suppress(OSError):
                    saved.parent.rmdir()
            self.log(Message("sync.downloaded", {"name": key}))

    def conflict_name(self, key, digest):
        p = PurePosixPath(key)
        for i in range(1000):
            suffix = "" if not i else f"-{i}"
            name = f"{p.stem[:70]} (конфликт {digest[:10]}{suffix}){p.suffix[:30]}"
            candidate = str(p.with_name(name))
            if digest != DIR and self.remote.get(candidate) == digest:
                return candidate
            if candidate not in self.remote and not os.path.lexists(self.target(candidate)):
                return candidate
        raise SyncError("sync.conflict_name")

    def move(self, old, new, digest):
        source, dest = self.target(old), self.target(new)
        require(fingerprint(source) == digest, "sync.object")
        require(not os.path.lexists(dest) or source == dest, "sync.taken")
        source.rename(dest)
        self.log(Message("sync.rename", {"old": old, "new": new}))

    def reconcile(self):
        self.marker = self.prepare()
        self.request("POST", "heartbeat", json={})
        self.refresh()
        nodes = {}
        local = scan(self.root, nodes)
        base, ids, old_nodes, original_state = self.read_base()
        previous = set(base.values())

        def subtree(tree, key):
            return {k: v for k, v in tree.items() if k == key or k.startswith(key + "/")}

        def unchanged(tree, key):
            return subtree(tree, key) == subtree(base, key)

        # Server renames preserve the ID for unchanged content.
        now = {v: k for k, v in self.ids.items()}
        for old in sorted(ids, key=len):
            new = now.get(ids[old])
            if (new and new != old and old in local and old not in self.remote
                    and new not in local and unchanged(local, old)
                    and old.rpartition("/")[0] == new.rpartition("/")[0]):
                self.move(old, new, local[old])
                local = scan(self.root)

        # Local rename under the same parent.
        for old in sorted(base, key=len):
            if (old in local or old not in self.remote or not unchanged(self.remote, old)
                    or ids.get(old) != self.ids.get(old)):
                continue
            candidates = [k for k in local if k not in base and k not in self.remote
                          and k.rpartition("/")[0] == old.rpartition("/")[0]
                          and nodes.get(k) == old_nodes.get(old) and local[k] == base[old]]
            if len(candidates) == 1:
                name = candidates[0].split("/")[-1]
                self.mutate("rename", json={"id": self.ids[old], "name": name})
                self.log(Message("sync.renamed", {"name": name}))

        unique(set(local) | set(self.remote))
        for key in sorted(set(local) & set(self.remote)):
            if (local[key] == DIR) != (self.remote[key] == DIR):
                new = self.conflict_name(key, local[key])
                self.move(key, new, local[key])
                local = scan(self.root)
                for k in subtree(base, key):
                    del base[k]

        # Create and move first. Delete only after a successful transfer.
        pending = []
        order = sorted(set(local) | set(self.remote), key=lambda k: (k.count("/"), k))
        for key in order:
            self.guard()
            if any(key.startswith(k + "/") for k, _ in pending):
                continue
            left, right, prior = local.get(key), self.remote.get(key), base.get(key)
            if left == right:
                continue
            parent, _, name = key.rpartition("/")
            if left is None or right is None:
                exists = local if left else self.remote
                if prior and unchanged(exists, key) and (left or ids.get(key) == self.ids[key]):
                    pending.append((key, bool(left)))
                    continue
                if prior and (left or right) != DIR:
                    self.log(Message("sync.keep", {"name": key}))
                    if left is None and prior != DIR:
                        self.recycle_base(key, prior)
                if left == DIR:
                    self.mutate("mkdir", json={"name": name, "parent": self.ids.get(parent)})
                    self.log(Message("sync.remote_folder", {"name": key}))
                elif right == DIR:
                    self.target(key).mkdir()
                    self.log(Message("sync.local_folder", {"name": key}))
                elif left:
                    self.upload(key, left)
                else:
                    self.download(key, right)
            elif left == prior:
                self.download(key, right, left)
            elif right == prior and ids.get(key) == self.ids[key]:
                self.upload(key, left)
            else:
                new = self.conflict_name(key, left)
                if self.remote.get(new) != left:
                    self.upload(new, left, key)
                if os.path.lexists(self.target(new)):
                    require(fingerprint(self.target(new)) == left, "sync.conflict_taken")
                    self.download(key, right, left)
                else:
                    self.move(key, new, left)
                    self.download(key, right)
                self.log(Message("sync.conflict", {"name": new}))

        if pending:
            self.refresh(self.rev)
            checked = scan(self.root)
            for key, on_disk in pending:
                self.guard()
                require(self.marker == self.prepare(), "sync.private_changed")
                require(original_state and self.state.read_bytes() == original_state,
                        "sync.state")
                if on_disk:
                    require(unchanged(checked, key) and key not in self.remote,
                            "sync.disk_change")
                    self.archive(key, checked[key])
                    self.log(Message("sync.local_trash", {"name": key}))
                else:
                    require(not os.path.lexists(self.target(key)) and unchanged(self.remote, key),
                            "sync.server_change")
                    self.mutate("trash", json={"id": self.ids[key]})
                    self.log(Message("sync.server_trash", {"name": key}))

        nodes = {}
        final = scan(self.root, nodes)
        require(final == self.remote, "sync.retry")
        cache = self.keep_base(final)
        self.refresh(self.rev)
        self.guard()
        require(self.marker == self.prepare(), "sync.marker")
        data = {"origin": self.url, "folder": str(self.root), "root": self.root_id,
                "revision": self.rev, "tree": final, "ids": self.ids, "nodes": nodes,
                "marker": self.marker}
        atomic(self.state, {"data": data, "checksum": signature(data)}, self)
        active = set(final.values())
        self.recover(active)
        for item in cache.iterdir():
            if (item.name in previous and item.name not in active
                    and re.fullmatch("[0-9a-f]{64}", item.name) and fingerprint(item) == item.name):
                item.unlink()

    def cycle(self):
        self.guard()
        with httpx.Client(base_url=self.url, verify=self.context, timeout=30, trust_env=False,
                          headers={"Authorization": "Bearer " + self.token,
                                   "X-OfficeBridge": "1"}) as self.client:
            self.reconcile()
