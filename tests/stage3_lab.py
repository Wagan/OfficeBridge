# Author: Vagan Sarukhanov
# Company: Magnetoring LLC (Armenia)
# Email: vagan@magnetoring.am
# Date: 21.12.2026
"""Loopback-only helpers for synthetic Stage 3 installations."""
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import secrets
import select
import socket
import socketserver
import ssl
import subprocess
import sys
import threading
import time
from urllib.parse import quote, urlsplit

import httpx

from agent.office_sync import Agent
from server import store
from server.__main__ import certificate

PROJECT = Path(__file__).resolve().parents[1]
MIB = 1024**2


def sha(data):
    return hashlib.sha256(data).hexdigest()


def state(c):
    data = c.get("/api/state").raise_for_status().json()
    c.headers["X-Revision"] = str(data["revision"])
    return data


def upload(c, name, data, replace=0, parent=0):
    return c.post("/api/upload", params={"replace": replace, "parent": parent}, content=data,
                  headers={"X-Name": quote(name), "X-SHA256": sha(data)})


def verify(c, agent, expected, download=True):
    """Compare a separately generated path -> bytes (None for folders) manifest."""
    data = state(c)
    rows = {r["id"]: r for r in data["entries"] if not r["trash"]}
    ids = {}
    tree = {}
    assert len(rows) == len(expected)
    for key, row in rows.items():
        name = row["name"]
        parent = row["parent"]
        seen = set()
        while parent:
            assert parent not in seen and rows[parent]["folder"]
            seen.add(parent)
            name = rows[parent]["name"] + "/" + name
            parent = rows[parent]["parent"]
        ids[name] = key
        content = expected[name]
        assert bool(row["folder"]) == (content is None)
        tree[name] = "dir" if content is None else sha(content)
        if content is not None:
            assert row["size"] == len(content) and row["sha"] == tree[name]
            if download:
                response = c.get(f"/api/file/{key}").raise_for_status()
                assert response.headers["x-sha256"] == tree[name] and response.content == content
    disk = {p.relative_to(agent.root).as_posix(): None if p.is_dir() else p.read_bytes()
            for p in agent.root.rglob("*") if agent.meta not in (p, *p.parents)}
    assert disk == expected
    signed = json.loads(agent.state.read_bytes())
    saved = signed["data"]
    assert sha(json.dumps(saved, sort_keys=True).encode()) == signed["checksum"]
    assert saved["tree"] == tree and saved["ids"] == ids and saved["revision"] == data["revision"]
    return data["revision"]


def client(url, cert):
    assert urlsplit(url).hostname == "127.0.0.1"
    return httpx.Client(base_url=url, verify=ssl.create_default_context(cafile=str(cert)),
                        trust_env=False, headers={"X-OfficeBridge": "1"}, timeout=60)


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class Lab:
    def __init__(self, path, limit=32, quota=512):
        self.home = path
        self.data = path / "server"
        self.root = path / "share"
        self.profile = path / "profile"
        for folder in (self.data, self.root, self.profile):
            folder.mkdir(mode=0o700)
        self.db = self.data / "officebridge.db"
        self.cert, _ = certificate(self.data)
        self.limit, self.quota = limit, quota
        self.url = f"https://127.0.0.1:{free_port()}"
        self.password = secrets.token_urlsafe(20)
        assert store.init(self.db)
        with store.transaction(self.db) as db:
            for name in ("admin", "alpha", "beta"):
                store.add_user(db, name, self.password, name == "admin")
        self.clients = []
        self.process = None

    def login(self, name="admin"):
        c = client(self.url, self.cert)
        self.clients.append(c)
        c.post("/api/login", json={"login": name, "password": self.password}).raise_for_status()
        state(c)
        return c

    def agent(self, url=None):
        return Agent(url or self.url, self.token, self.root, self.profile / "state.json",
                     str(self.cert), log=lambda _: None)

    def start(self, command=None):
        assert self.process is None
        env = dict(os.environ, OFFICEBRIDGE_PORT=str(urlsplit(self.url).port),
                   OFFICEBRIDGE_DATA=str(self.data), OFFICEBRIDGE_FILE_MB=str(self.limit),
                   OFFICEBRIDGE_QUOTA_MB=str(self.quota), LOCALAPPDATA=str(self.profile))
        self.process = subprocess.Popen([sys.executable, "-B", *(command or ["-m", "server"])],
                                        cwd=PROJECT, env=env, stdin=subprocess.DEVNULL,
                                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        with client(self.url, self.cert) as c:
            for _ in range(100):
                assert self.process.poll() is None
                try:
                    c.get("/locales").raise_for_status()
                    return
                except httpx.ConnectError:
                    time.sleep(.05)
        raise TimeoutError("Test server failed to start")

    def stop(self):
        for c in self.clients:
            c.close()
        self.clients.clear()
        if self.process is not None:
            if self.process.poll() is None:
                # The Windows venv launcher also owns an interpreter subprocess.
                subprocess.run(["taskkill.exe", "/PID", str(self.process.pid), "/T", "/F"],
                               check=True, capture_output=True)
            self.process.wait(10)
            self.process = None

    def __enter__(self):
        try:
            self.start()
            self.admin = self.login()
            self.token = self.admin.post("/api/token").raise_for_status().json()["token"]
            return self
        except BaseException:
            self.stop()
            raise

    def __exit__(self, *exc):
        self.stop()


class Relay(socketserver.BaseRequestHandler):
    """Forward encrypted bytes only between two loopback sockets."""
    def handle(self):
        server = self.server
        try:
            if server.offline:
                return
            with socket.create_connection(server.upstream, timeout=30) as peer:
                sockets = [self.request, peer]
                while not server.offline:
                    for src in select.select(sockets, [], [], .2)[0]:
                        direction = sockets.index(src)
                        block = src.recv(16384)
                        if not block:
                            return
                        if server.cut(direction, block):
                            return
                        sockets[1-direction].sendall(block)
        except OSError:
            return


@contextmanager
def relay(url):
    assert urlsplit(url).hostname == "127.0.0.1"
    with socketserver.ThreadingTCPServer(("127.0.0.1", 0), Relay) as server:
        server.daemon_threads = True
        server.upstream = ("127.0.0.1", urlsplit(url).port)
        server.url = f"https://127.0.0.1:{server.server_address[1]}"
        server.offline = False
        server.cut = lambda direction, block: False
        t = threading.Thread(target=server.serve_forever, args=(.05,), daemon=True)
        t.start()
        try:
            yield server
        finally:
            server.offline = True
            server.shutdown()
            t.join()


def browser_page(browser, lab, login, lang="en"):
    page = browser.new_page(locale=lang)
    page.set_default_timeout(60000)
    http = client(lab.url, lab.cert)

    def forward(route):
        req = route.request
        if not req.url.startswith(lab.url + "/"):
            route.abort()
            return
        http.cookies.clear()
        response = http.request(req.method, req.url, headers=req.all_headers(), content=req.post_data_buffer)
        route.fulfill(status=response.status_code, headers=dict(response.headers), body=response.content)

    page.route("**/*", forward)
    page.on("close", lambda _: http.close())
    page.goto(lab.url)
    page.fill("#signin [name=login]", login)
    page.fill("#signin [name=password]", lab.password)
    page.click("#signin button")
    page.wait_for_selector("#workspace")
    return page
