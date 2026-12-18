# Author: Vagan Sarukhanov
# Company: Magnetoring LLC (Armenia)
# Email: vagan@magnetoring.am
# Date: 17.12.2026
"""Проверка настоящего события CTRL_C_EVENT в отдельной консоли Windows."""
import asyncio
import ctypes
import os
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest


def controller():
    # Только в собственной консоли, без присоединения к окну пользователя.
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    ids = (ctypes.c_ulong * 32)()
    count = kernel.GetConsoleProcessList(ids, len(ids))
    assert 0 < count <= len(ids) and os.getpid() in ids[:count]
    assert int(os.environ["PYTEST_PARENT"]) not in ids[:count]
    port = int(os.environ["OFFICEBRIDGE_PORT"])
    with subprocess.Popen([sys.executable, "-B", "-m", "server"],
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT) as child:
        try:
            for _ in range(150):
                try:
                    with socket.create_connection(("127.0.0.1", port), timeout=.1):
                        break
                except OSError:
                    time.sleep(.04)
            else:
                raise AssertionError("Сервер не запустился")
            signal.signal(signal.SIGINT, signal.SIG_IGN)
            assert kernel.GenerateConsoleCtrlEvent(signal.CTRL_C_EVENT, 0)
            output, _ = child.communicate(timeout=10)
            assert child.returncode == 0
            assert "Сервер OfficeBridge остановлен." in output.decode("utf-8")
            assert b"Traceback" not in output
            with socket.socket() as test:
                test.bind(("127.0.0.1", port))
        finally:
            if child.poll() is None:
                child.terminate()


@pytest.mark.skipif(os.name != "nt", reason="Windows console")
def test_ctrl_c(tmp_path):
    import secrets
    from server import store
    path = tmp_path / "officebridge.db"
    store.init(path)
    with store.transaction(path) as db:
        store.add_user(db, "test", secrets.token_hex(18), True)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    startup = subprocess.STARTUPINFO()
    startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    startup.wShowWindow = subprocess.SW_HIDE
    result = subprocess.run([sys.executable, "-B", str(Path(__file__).resolve())],
                            creationflags=subprocess.CREATE_NEW_CONSOLE, startupinfo=startup,
                            env={**os.environ, "PYTEST_PARENT":str(os.getpid()), "PYTHONUTF8":"1",
                                 "OFFICEBRIDGE_PORT":str(port), "OFFICEBRIDGE_DATA":str(tmp_path)},
                            capture_output=True, timeout=30)
    assert result.returncode == 0, result.stderr.decode("utf-8", errors="replace")


@pytest.mark.skipif(os.name != "nt", reason="Windows socket")
def test_reset_during_socket_shutdown():
    class ResetOnShutdown(socket.socket):
        def shutdown(self, how):
            raise ctypes.WinError(10054)

    async def simulate():
        loop = asyncio.get_running_loop()
        errors = []
        loop.set_exception_handler(lambda _, ctx: errors.append(ctx))
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            listener.listen()
            with socket.create_connection(listener.getsockname()):
                conn, _ = listener.accept()
                with ResetOnShutdown(fileno=conn.detach()) as end:
                    transport, _ = await loop.create_connection(asyncio.Protocol, sock=end)
                    transport.close()
                    await asyncio.sleep(.05)
        return errors

    # Модель конкретного отказа shutdown(), без изменения обработчиков сервера.
    proactor = asyncio.run(simulate(), loop_factory=asyncio.ProactorEventLoop)
    assert len(proactor) == 1 and proactor[0]["exception"].winerror == 10054
    assert "_call_connection_lost" in proactor[0]["message"]
    assert not asyncio.run(simulate(), loop_factory=asyncio.SelectorEventLoop)


if __name__ == "__main__":
    controller()
