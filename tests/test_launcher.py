# Author: Vagan Sarukhanov
# Company: Magnetoring LLC (Armenia)
# Email: vagan@magnetoring.am
# Date: 16.12.2026
import os
import secrets
import socket
import ssl
import subprocess
import time
from pathlib import Path

import httpx
import pytest

from server import store
from server import __main__ as launcher


def test_initial_setup(tmp_path, monkeypatch):
    password = secrets.token_urlsafe(18)
    answers = iter([password, "mismatch", password, password])
    monkeypatch.setenv("OFFICEBRIDGE_DATA", str(tmp_path))
    monkeypatch.setattr("builtins.input", lambda _: "Проверка")
    monkeypatch.setattr(launcher.getpass, "getpass", lambda _: next(answers))
    starts = []
    monkeypatch.setattr(launcher.uvicorn, "run", lambda app, **opts: starts.append(opts))
    launcher.main()
    cert = (tmp_path / "localhost.crt").read_bytes()
    launcher.main()
    assert (tmp_path / "localhost.crt").read_bytes() == cert
    assert len(starts) == 2 and starts[0]["host"] == "127.0.0.1"
    with store.transaction(tmp_path / "officebridge.db") as db:
        rows = db.execute("SELECT * FROM users").fetchall()
        assert len(rows) == 1 and rows[0]["admin"]
        assert store.matches(password, rows[0]["password"])
        assert password not in rows[0]["password"]


@pytest.mark.skipif(os.name != "nt", reason="Запуск BAT проверяется на Windows")
def test_batch(tmp_path):
    path = tmp_path / "officebridge.db"
    password = secrets.token_urlsafe(18)
    assert store.init(path)
    with store.transaction(path) as db:
        store.add_user(db, "local", password, True)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    root = Path(__file__).resolve().parents[1]
    process = subprocess.Popen(
        ["cmd.exe", "/d", "/c", "start_server.bat"], cwd=root,
        env={**os.environ, "OFFICEBRIDGE_PORT": str(port), "OFFICEBRIDGE_DATA": str(tmp_path)},
        creationflags=subprocess.CREATE_NO_WINDOW, stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    try:
        for _ in range(100):
            if process.poll() is not None:
                pytest.fail("Запуск BAT завершился досрочно")
            if (tmp_path / "localhost.crt").exists():
                try:
                    with socket.create_connection(("127.0.0.1", port), timeout=.2):
                        break
                except OSError:
                    pass
            time.sleep(.1)
        context = ssl.create_default_context(cafile=str(tmp_path / "localhost.crt"))
        with httpx.Client(base_url=f"https://127.0.0.1:{port}", verify=context, trust_env=False) as c:
            assert c.get("/").status_code == 200
            assert c.post("/api/login", headers={"X-OfficeBridge": "1"},
                          json={"login": "local", "password": password}).status_code == 200
    finally:
        if process.poll() is None:
            # Завершаем только созданный тестом процесс BAT и его дочерний сервер.
            subprocess.run(["taskkill.exe", "/PID", str(process.pid), "/T", "/F"],
                           check=True, capture_output=True)
        process.wait(timeout=5)
