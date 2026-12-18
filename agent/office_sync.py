# Author: Vagan Sarukhanov
# Company: Magnetoring LLC (Armenia)
# Email: vagan@magnetoring.am
# Date: 17.12.2026
"""Одна папка, один агент. В сеть уходят только относительные имена."""
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import secrets
import shutil
import ssl
import stat
import tempfile
import unicodedata
from urllib.parse import quote, urlsplit

import httpx

DIR = "dir"
META = ".officebridge"
BLOCK = 256 * 1024


class SyncError(Exception):
    pass


def require(ok, message):
    if not ok:
        raise SyncError(message)


def origin(url):
    parsed = urlsplit(url)
    require(parsed.scheme == "https" and parsed.hostname and not parsed.username
            and "@" not in parsed.netloc and not parsed.query and not parsed.fragment
            and parsed.path in ("", "/") and not re.search(r"[\s\\%]", url)
            and parsed.port != 0, "Укажите адрес вида https://localhost:8443")
    return "https://" + parsed.netloc.lower()


def valid(name):
    require(isinstance(name, str) and name and name.casefold() != META
            and not name.endswith((" ", ".")) and len(name.encode("utf-16-le")) <= 510
            and unicodedata.normalize("NFC", name) == name
            and not re.search(r'[<>:"/\\|?*\x00-\x1f]', name)
            and not re.fullmatch(r"CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|(?:COM|LPT)[1-9¹²³]",
                                 name.split(".")[0].rstrip().upper()),
            "Недопустимое или зарезервированное имя Windows")
    return name


def info(path):
    s = path.lstat()
    require(not stat.S_ISLNK(s.st_mode) and not getattr(s, "st_file_attributes", 0)
            & stat.FILE_ATTRIBUTE_REPARSE_POINT, "Обнаружена ссылка или точка повторной обработки")
    require(stat.S_ISDIR(s.st_mode) or (stat.S_ISREG(s.st_mode) and s.st_nlink == 1),
            "Небезопасный тип файла или жёсткая ссылка")
    return s


def identity(path):
    try:
        for ancestor in reversed(path.parents):
            info(ancestor)
        s = info(path)
    except OSError as exc:
        raise SyncError("Локальная папка недоступна. Проверьте путь, подключение диска и права доступа.") from exc
    require(stat.S_ISDIR(s.st_mode), "Выбранная папка недоступна")
    return [s.st_dev, s.st_ino, getattr(s, "st_birthtime_ns", 0)]


def atomic(path, value):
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
        require(os.path.samestat(before, os.fstat(file.fileno())), "Файл сменился при открытии")
        result = hashlib.file_digest(file, "sha256").hexdigest()
    after = info(path)
    require(os.path.samestat(before, after) and before.st_mtime_ns == after.st_mtime_ns
            and before.st_size == after.st_size, "Файл меняется, повторим сверку")
    return result


def unique(paths):
    require(len({p.casefold() for p in paths}) == len(paths), "Коллизия имён без учёта регистра")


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
            require(cursor in rows and len(parts) < len(rows), "Ошибка дерева на сервере")
            parent = rows[cursor]
            require(cursor == key or parent["folder"], "Неверный родитель")
            parts.append(valid(parent["name"]))
            cursor = parent["parent"]
        name = "/".join(reversed(parts))
        require(name not in tree and (row["folder"] or re.fullmatch("[a-f0-9]{64}", row["sha"])),
                "Неверное описание файла")
        tree[name] = DIR if row["folder"] else row["sha"]
        ids[name] = key
    unique(tree)
    return tree, ids


def signature(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


class Agent:
    def __init__(self, url, token, folder, state, cert="", log=print, stopped=lambda: False):
        self.url = origin(url)
        require(re.fullmatch(r"[A-Za-z0-9_-]{20,128}", token), "Проверьте токен агента")
        self.root = Path(folder)
        require(self.root.is_absolute() and not str(self.root).startswith("\\\\")
                and self.root != self.root.parent and ".." not in self.root.parts,
                "Выберите локальную папку обмена")
        self.root_id = identity(self.root)
        self.root = self.root.resolve(strict=True)
        self.state = Path(state)
        home = self.state.parent.resolve()
        project = Path(__file__).resolve().parents[1]
        require(not home.is_relative_to(self.root) and not self.root.is_relative_to(home)
                and not project.is_relative_to(self.root) and not self.root.is_relative_to(project),
                "Выберите отдельную папку вне программы и настроек")
        self.meta = self.root / META
        self.marker = None
        self.log, self.stopped = log, stopped
        try:
            self.context = ssl.create_default_context(cafile=cert or None)
        except OSError as exc:
            raise SyncError("Не удалось загрузить сертификат HTTPS. Проверьте путь и формат PEM.") from exc
        self.token = token

    def guard(self):
        require(not self.stopped(), "Сверка приостановлена")
        require(identity(self.root) == self.root_id, "Локальная папка заменена. Проверьте настройки.")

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
        require(info(marker).st_size == 48, "Занята служебная папка .officebridge")
        content = marker.read_bytes()
        require(re.fullmatch(rb"OfficeBridge-v1:[a-f0-9]{32}", content),
                "Занята служебная папка .officebridge")
        return content.decode()

    def private_dir(self, name):
        self.prepare()
        folder = self.meta / name
        folder.mkdir(mode=0o700, exist_ok=True)
        info(folder)
        return folder

    def keep_base(self, tree):
        # При удалении на ПК и одновременной замене через Web старых байтов
        # уже нет ни в общем каталоге, ни в API. Держим одну текущую копию.
        cache = self.private_dir("base")
        for key, digest in tree.items():
            if digest == DIR:
                continue
            dest = cache / digest
            if os.path.lexists(dest) and fingerprint(dest) == digest:
                continue
            path = self.target(key)
            info(path)
            with tempfile.NamedTemporaryFile(dir=cache, delete=False) as out:
                tmp = Path(out.name)
            try:
                shutil.copyfile(path, tmp)
                require(fingerprint(tmp) == digest, "Файл изменился при подтверждении")
                tmp.replace(dest)
            finally:
                tmp.unlink(missing_ok=True)
        return cache

    def recycle_base(self, key, digest):
        prev = self.private_dir("base") / digest
        require(fingerprint(prev) == digest, "Нет подтверждённой копии для корзины")
        dst = self.private_dir("Корзина") / signature([key, digest])
        dst.mkdir(mode=0o700, exist_ok=True)
        info(dst)
        saved = dst / valid(key.split("/")[-1])
        if not os.path.lexists(saved):
            with tempfile.NamedTemporaryFile(dir=dst, delete=False) as out:
                tmp = Path(out.name)
            try:
                shutil.copyfile(prev, tmp)
                require(fingerprint(tmp) == digest, "Не удалось записать копию в корзину")
                tmp.rename(saved)
            finally:
                tmp.unlink(missing_ok=True)
        require(fingerprint(saved) == digest, "Не удалось сохранить удалённую копию")
        self.log("Удалённая версия сохранена в локальной корзине: " + key)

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
        self.log("Нет подтверждённого состояния. Объединение без удалений.")
        return {}, {}, {}, None

    def request(self, method, path, **kwargs):
        self.guard()
        response = self.client.request(method, "/api/" + path, **kwargs)
        response.raise_for_status()
        return response.json()

    def refresh(self, expected=None):
        data = self.request("GET", "state")
        require(expected is None or expected == data["revision"],
                "Дерево изменилось во время обмена, повторим сверку")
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
            require(os.path.samestat(before, os.fstat(f.fileno())), "Источник подменён")
            def blocks():
                while chunk := f.read(BLOCK):
                    require(not self.stopped(), "Пауза")
                    yield chunk
            self.mutate("upload", params=query, content=blocks(), headers={
                "X-Name": quote(name, safe=""), "Content-Length": str(before.st_size),
                "X-SHA256": digest})
        require(self.remote.get(key) == digest, "Не подтверждена загрузка")
        self.log("На сервер: " + key)

    def archive(self, key, digest):
        path = self.target(key)
        require(fingerprint(path) == digest, "Локальная версия изменилась")
        trash = self.private_dir("Корзина")
        dest = trash / secrets.token_hex(12)
        dest.mkdir(mode=0o700)
        saved = dest / path.name
        path.rename(saved)
        require(fingerprint(saved) == digest, "Обнаружена правка. Файл сохранён в локальной корзине.")
        return saved

    def download(self, key, digest, prior=None):
        self.prepare()
        with tempfile.NamedTemporaryFile(dir=self.meta, delete=False) as out:
            tmp = Path(out.name)
        try:
            h = hashlib.sha256()
            with self.client.stream("GET", f"/api/file/{self.ids[key]}", params={"sha": digest}) as r:
                r.raise_for_status()
                require(r.headers.get("X-SHA256") == digest, "Неверный заголовок SHA-256")
                with tmp.open("wb") as out:
                    for part in r.iter_bytes(BLOCK):
                        require(not self.stopped(), "Пауза")
                        h.update(part)
                        out.write(part)
                    out.flush()
                    os.fsync(out.fileno())
            require(h.hexdigest() == digest, "Ошибка SHA-256 при скачивании")
            self.refresh(self.rev)
            path = self.target(key)
            saved = self.archive(key, prior) if prior else None
            try:
                # На Windows rename отказывает при занятом назначении.
                require(not os.path.lexists(path), "Имя уже занято на диске")
                tmp.rename(path)
            except BaseException:
                if saved and not os.path.lexists(path):
                    saved.rename(path)
                raise
            if saved and fingerprint(saved) == prior:
                saved.unlink()
            self.log("С сервера: " + key)
        finally:
            tmp.unlink(missing_ok=True)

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
        raise SyncError("Выберите другое имя для конфликтной копии")

    def move(self, old, new, digest):
        source, dest = self.target(old), self.target(new)
        require(fingerprint(source) == digest, "Локальный объект изменился")
        require(not os.path.lexists(dest) or source == dest, "Имя занято")
        source.rename(dest)
        self.log(f"Переименование: {old} → {new}")

    def reconcile(self):
        self.marker = self.prepare()
        self.request("POST", "heartbeat", json={})
        self.refresh()
        nodes = {}
        local = scan(self.root, nodes)
        base, ids, old_nodes, original_state = self.read_base()

        def subtree(tree, key):
            return {k: v for k, v in tree.items() if k == key or k.startswith(key + "/")}

        def unchanged(tree, key):
            return subtree(tree, key) == subtree(base, key)

        # Серверное переименование без изменения содержимого сохраняет id.
        now = {v: k for k, v in self.ids.items()}
        for old in sorted(ids, key=len):
            new = now.get(ids[old])
            if (new and new != old and old in local and old not in self.remote
                    and new not in local and unchanged(local, old)
                    and old.rpartition("/")[0] == new.rpartition("/")[0]):
                self.move(old, new, local[old])
                local = scan(self.root)

        # Локальное переименование в пределах одного родителя.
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
                self.log("Переименовано на сервере: " + name)

        unique(set(local) | set(self.remote))
        for key in sorted(set(local) & set(self.remote)):
            if (local[key] == DIR) != (self.remote[key] == DIR):
                new = self.conflict_name(key, local[key])
                self.move(key, new, local[key])
                local = scan(self.root)
                for k in subtree(base, key):
                    del base[k]

        # Сначала создание и перенос, удаления только после успешной передачи.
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
                    self.log("Удаление и правка: сохраняем изменённую копию " + key)
                    if left is None and prior != DIR:
                        self.recycle_base(key, prior)
                if left == DIR:
                    self.mutate("mkdir", json={"name": name, "parent": self.ids.get(parent)})
                    self.log("Папка на сервере: " + key)
                elif right == DIR:
                    self.target(key).mkdir()
                    self.log("Папка на диске: " + key)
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
                    require(fingerprint(self.target(new)) == left, "Имя конфликтной копии занято")
                    self.download(key, right, left)
                else:
                    self.move(key, new, left)
                    self.download(key, right)
                self.log("Конфликт. Обе версии сохранены: " + new)

        if pending:
            self.refresh(self.rev)
            checked = scan(self.root)
            for key, on_disk in pending:
                self.guard()
                require(self.marker == self.prepare(), "Служебная папка изменилась. Удаления отменены.")
                require(original_state and self.state.read_bytes() == original_state,
                        "Состояние изменилось. Удаления отменены.")
                if on_disk:
                    require(unchanged(checked, key) and key not in self.remote,
                            "Изменение перед удалением с диска")
                    self.archive(key, checked[key])
                    self.log("В локальную корзину: " + key)
                else:
                    require(not os.path.lexists(self.target(key)) and unchanged(self.remote, key),
                            "Изменение перед удалением на сервере")
                    self.mutate("trash", json={"id": self.ids[key]})
                    self.log("В корзину сервера: " + key)

        nodes = {}
        final = scan(self.root, nodes)
        require(final == self.remote, "Есть новые изменения, повторим сверку")
        cache = self.keep_base(final)
        self.refresh(self.rev)
        self.guard()
        require(self.marker == self.prepare(), "Служебная папка изменилась")
        data = {"origin": self.url, "folder": str(self.root), "root": self.root_id,
                "revision": self.rev, "tree": final, "ids": self.ids, "nodes": nodes,
                "marker": self.marker}
        atomic(self.state, {"data": data, "checksum": signature(data)})
        active = set(final.values())
        for item in cache.iterdir():
            if re.fullmatch("[0-9a-f]{64}", item.name) and item.name not in active:
                info(item)
                item.unlink()

    def cycle(self):
        self.guard()
        with httpx.Client(base_url=self.url, verify=self.context, timeout=30, trust_env=False,
                          headers={"Authorization": "Bearer " + self.token,
                                   "X-OfficeBridge": "1"}) as self.client:
            self.reconcile()
