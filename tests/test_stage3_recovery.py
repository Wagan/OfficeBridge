# Author: Vagan Sarukhanov
# Company: Magnetoring LLC (Armenia)
# Email: vagan@magnetoring.am
# Date: 21.12.2026
"""A4–A5. Real TLS disconnections and abrupt exits of disposable processes."""
import os
from pathlib import Path
import queue
import subprocess
import sys
import threading
from types import SimpleNamespace

import httpx
import pytest

from agent import desktop
from server import store
from stage3_lab import Lab, MIB, PROJECT, relay, state, upload, verify


@pytest.mark.parametrize("direction,percent", [
    ("upload", 25), ("upload", 90), ("download", 25), ("download", 90), ("lost_reply", 100)])
def test_a4_disconnect(tmp_path, direction, percent, monkeypatch):
    with Lab(tmp_path) as lab, relay(lab.url) as link:
        c = lab.admin
        a = lab.agent(link.url)
        path = a.root / "payload"
        path.write_bytes(b"old")
        a.cycle()
        initial = a.state.read_bytes()
        key = state(c)["entries"][0]["id"]
        data = os.urandom(16 * MIB)
        downloading = direction == "download"
        if downloading:
            upload(c, path.name, data, key).raise_for_status()
        else:
            path.write_bytes(data)
        attempts = []
        wire = [0, 0]
        broken = threading.Event()
        send = httpx.Client.send
        iterate = httpx.Response.iter_bytes

        def observe(client, request, **kwargs):
            if request.url.port == link.server_address[1] and request.url.path == "/api/upload":
                attempts.append(0)
                source = request.stream

                class Count(httpx.SyncByteStream):
                    def __iter__(self):
                        for chunk in source:
                            attempts[-1] += len(chunk)
                            yield chunk

                request.stream = Count()
            return send(client, request, **kwargs)

        def receive(response, *args, **kwargs):
            measure = response.request.url.port == link.server_address[1] and "x-sha256" in response.headers
            if measure:
                assert "range" not in response.request.headers
                attempts.append(0)
            for block in iterate(response, *args, **kwargs):
                if measure:
                    attempts[-1] += len(block)
                yield block

        def interrupt(side, block):
            if broken.is_set():
                return False
            if direction == "lost_reply":
                cut = side == 1 and wire[0] >= len(data)
            else:
                cut = side == int(downloading) and wire[side] >= len(data)*percent/100
            if cut:
                broken.set()
                return True
            wire[side] += len(block)
            return False

        link.cut = interrupt
        monkeypatch.setattr(httpx.Client, "send", observe)
        monkeypatch.setattr(httpx.Response, "iter_bytes", receive)
        loop = SimpleNamespace(events=queue.Queue(), stop=threading.Event())
        thread = threading.Thread(target=desktop.Window.run, args=(loop, a, 1))
        thread.start()
        try:
            assert loop.events.get(timeout=5)[0] == "status"
            assert loop.events.get(timeout=60)[0] == "offline"
            assert broken.is_set() and a.state.read_bytes() == initial
            if downloading:
                assert path.read_bytes() == b"old"
            else:
                expected = data if direction == "lost_reply" else b"old"
                assert c.get(f"/api/file/{key}").content == expected
            for _ in range(3):
                assert loop.events.get(timeout=5)[0] == "status"
                assert loop.events.get(timeout=60)[0] == "success"
                assert state(c)["revision"] == 2
        finally:
            loop.stop.set()
            thread.join(35)
        assert not thread.is_alive()
        print(direction, percent, "wire", wire, "body attempts", attempts)
        assert len(attempts) == (1 if direction == "lost_reply" else 2)
        assert attempts[-1] == len(data)
        assert not list((lab.data / "objects").glob("*.part"))
        verify(c, a, {"payload": data})


# Child processes exit without unwinding context managers or finally blocks.
SERVER_CRASH = """
import os
from server import objects
from server.__main__ import main
phase = {phase!r}
original = objects.Pending.publish
write = objects.Pending.write
discard = objects.discard

def staging(self, block):
    write(self, block)
    self.file.flush()
    if self.size >= 262144:
        os._exit(73)

def published(self):
    original(self)
    os._exit(73)

def committed(path):
    if not path.suffix:
        os._exit(73)
    discard(path)

if phase == "staging":
    objects.Pending.write = staging
elif phase == "published":
    objects.Pending.publish = published
else:
    objects.discard = committed
main()
"""


def inspect_db(lab):
    with store.transaction(lab.db) as db:
        assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert not db.execute("PRAGMA foreign_key_check").fetchall()
        refs = {r[0] for r in db.execute("SELECT object_key FROM entries WHERE folder=0")}
    files = list((lab.data / "objects").iterdir())
    assert refs <= {p.name for p in files}
    assert not any(p.suffix == ".part" for p in files)
    return [p.stat().st_size for p in files if p.name not in refs]


@pytest.mark.parametrize("phase", ["staging", "published", "committed"])
def test_a5_server_exit(tmp_path, phase):
    with Lab(tmp_path) as lab:
        a = lab.agent()
        path = lab.root / "file"
        path.write_bytes(b"original")
        a.cycle()
        leftovers = []
        for iteration in range(2):
            prior = path.read_bytes()
            data = bytes([iteration]) * MIB
            lab.stop()
            lab.start(["-c", SERVER_CRASH.format(phase=phase)])
            c = lab.login()
            current = state(c)
            key = current["entries"][0]["id"]
            with pytest.raises(httpx.TransportError):
                upload(c, "file", data, key)
            assert lab.process.wait(10) == 73
            lab.stop()
            lab.start()
            c = lab.login()
            leftovers.append(inspect_db(lab))
            expected = data if phase == "committed" else prior
            assert c.get(f"/api/file/{key}").content == expected
            assert state(c)["revision"] == current["revision"] + int(phase == "committed")
            for _ in range(3):
                a.cycle()
                verify(c, a, {"file": expected})
        print(phase, "unreferenced object sizes", leftovers)
        assert not any(leftovers), "Unreferenced server objects survived restart"


AGENT_CRASH = """
import sys, os, httpx
from pathlib import Path
from agent.office_sync import Agent
from agent.windows import lock
phase, url, directory = sys.argv[1:]
home = Path(directory)
profile = home / "profile"
a = Agent(url, sys.stdin.read(), home / "share", profile / "state.json",
          str(home / "server" / "localhost.crt"), log=lambda _: None)
read = httpx.Response.iter_bytes
archive = a.archive
replace = Path.replace

def interrupted(self, *args, **kwargs):
    for chunk in read(self, *args, **kwargs):
        yield chunk
        if "x-sha256" in self.headers:
            os._exit(74)

def archived(*args):
    archive(*args)
    os._exit(74)

def saving(path, dest):
    if dest == a.state:
        os._exit(74)
    return replace(path, dest)

if phase == "download":
    httpx.Response.iter_bytes = interrupted
elif phase == "archive":
    a.archive = archived
else:
    Path.replace = saving
with lock(profile):
    a.cycle()
"""


@pytest.mark.parametrize("phase", ["download", "archive", "saving"])
def test_a5_agent_exit(tmp_path, phase):
    with Lab(tmp_path) as lab:
        c = lab.admin
        a = lab.agent()
        path = lab.root / "file"
        path.write_bytes(b"original")
        a.cycle()
        leftovers = []
        for iteration in range(2):
            current = state(c)
            old_state = a.state.read_bytes()
            data = bytes([iteration]) * MIB
            upload(c, "file", data, current["entries"][0]["id"]).raise_for_status()
            child = subprocess.run([sys.executable, "-B", "-c", AGENT_CRASH, phase, lab.url, str(tmp_path)],
                                   input=lab.token.encode(), cwd=PROJECT, timeout=60, capture_output=True)
            assert child.returncode == 74
            assert a.state.read_bytes() == old_state
            assert not inspect_db(lab)
            with desktop.windows.lock(lab.profile):
                a = lab.agent()
                for _ in range(3):
                    a.cycle()
                    assert verify(c, a, {"file": data}) == current["revision"] + 1
            left = [p.stat().st_size for p in (*a.meta.iterdir(), *lab.profile.iterdir())
                    if p.is_file() and p.name not in {"owner", "state.json", "agent.lock"}]
            leftovers.append(left)
        trash = [p for p in (a.meta / "Корзина").rglob("*") if p.is_file()]
        print(phase, "private temporary sizes", leftovers, "trash file count", len(trash))
        assert not any(leftovers), "Private temporary files survived restart"


def test_a5_normal_replacements(tmp_path):
    """Control for the crash cases. A successful replacement needs no archived copy."""
    with Lab(tmp_path) as lab:
        a, c = lab.agent(), lab.admin
        file = a.root / "current"
        file.write_bytes(b"first")
        a.cycle()
        key = state(c)["entries"][0]["id"]
        for n in range(10):
            data = bytes([n])
            upload(c, "current", data, key).raise_for_status()
            a.cycle()
            verify(c, a, {"current": data})
        a.cycle()
        trash = a.meta / "Корзина"
        empty = sum(p.is_dir() and not any(p.iterdir()) for p in trash.glob("*"))
        print("Empty archive directories after 10 successful replacements", empty)
        assert not empty, "Empty archive directories accumulated without a crash"
