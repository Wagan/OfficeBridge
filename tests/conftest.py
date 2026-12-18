# Author: Vagan Sarukhanov
# Company: Magnetoring LLC (Armenia)
# Email: vagan@magnetoring.am
# Date: 16.12.2026
import os
import secrets
import socket
import ssl
import threading
import time

import httpx
import pytest
import uvicorn

from server import store
from server.__main__ import certificate
from server.app import application


@pytest.fixture(scope="session")
def service(tmp_path_factory):
    yield from start_service(tmp_path_factory, 1024, 800)


@pytest.fixture(scope="module")
def large_service(tmp_path_factory):
    yield from start_service(tmp_path_factory, 32 * 1024**2, 16 * 1024**2)


def start_service(tmp_path_factory, quota, maximum):
    directory = tmp_path_factory.mktemp("office")
    path = directory / "test.db"
    cert, key = certificate(directory)
    password = secrets.token_urlsafe(18)
    store.init(path)
    with store.transaction(path) as db:
        store.add_user(db, "admin", password, True)
    context = ssl.create_default_context(cafile=str(cert))
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        url = "https://127.0.0.1:" + str(sock.getsockname()[1])
        config = uvicorn.Config(application(path, quota, maximum), ssl_certfile=str(cert),
                                loop="asyncio:SelectorEventLoop" if os.name == "nt" else "auto",
                                ssl_keyfile=str(key), access_log=False, ws="none", proxy_headers=False)
        server = uvicorn.Server(config)
        thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        for _ in range(100):
            if server.started:
                break
            time.sleep(.05)
        assert server.started
        try:
            yield url, context, password, path
        finally:
            server.should_exit = True
            thread.join(5)


@pytest.fixture
def client(service):
    url, context, password, path = service
    with store.transaction(path) as db:
        db.execute("DELETE FROM entries")
        db.execute("DELETE FROM sessions")
        db.execute("DELETE FROM users WHERE admin=0")
        db.execute("UPDATE settings SET token=NULL,seen=NULL,revision=0")
    with httpx.Client(base_url=url, verify=context, trust_env=False,
                      headers={"X-OfficeBridge": "1"}) as http:
        yield http


@pytest.fixture
def admin(client, service):
    r = client.post("/api/login", json={"login": "admin", "password": service[2]})
    assert r.status_code == 200 and "HttpOnly" in r.headers["set-cookie"]
    client.headers["X-Revision"] = "0"
    return client
