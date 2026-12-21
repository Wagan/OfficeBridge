# Author: Vagan Sarukhanov
# Company: Magnetoring LLC (Armenia)
# Email: vagan@magnetoring.am
# Date: 21.12.2026
"""M2. Run explicitly from the repository root with Python on Windows."""
import ctypes as ct
import multiprocessing as mp
from pathlib import Path
import random
import statistics
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx
from playwright.sync_api import sync_playwright

from agent.office_sync import Agent
from stage3_lab import Lab, MIB, relay, state, verify, browser_page


def worker(args, channel, stop):
    agent = Agent(*args, log=lambda _: None)
    while not stop.is_set():
        start = time.monotonic()
        try:
            agent.cycle()
            result = agent.rev
        except httpx.TransportError:
            result = -1
        channel.put((start, time.monotonic() - start, result))
        if stop.wait(10):
            break


def sample(pid):
    kernel = ct.windll.kernel32
    handle = ct.c_void_p(kernel.OpenProcess(0x410, False, pid))
    assert handle
    try:
        # PROCESS_MEMORY_COUNTERS_EX starts with two DWORDs followed by nine SIZE_Ts.
        class Memory(ct.Structure):
            _fields_ = [("size", ct.c_uint32), ("faults", ct.c_uint32), ("values", ct.c_size_t * 9)]

        memory = Memory()
        memory.size = ct.sizeof(memory)
        count = ct.c_uint32()
        ticks = [ct.c_int64() for _ in range(4)]
        assert ct.windll.psapi.GetProcessMemoryInfo(handle, ct.byref(memory), memory.size)
        assert kernel.GetProcessHandleCount(handle, ct.byref(count))
        assert kernel.GetProcessTimes(handle, *(ct.byref(v) for v in ticks))
        return (round(memory.values[-1] / MIB, 2), count.value, (ticks[2].value + ticks[3].value) / 1e7)
    finally:
        kernel.CloseHandle(handle)


def build(lab):
    rng = random.Random(21)
    expected = {}
    for i in range(50):
        folder = f"group{i//5}"
        if i % 5:
            folder += f"/sub{i%5}"
        (lab.root / folder).mkdir()
        expected[folder] = None
        for j in range(20):
            name = f"{folder}/item{j:02}.bin"
            expected[name] = rng.randbytes(1024 * (1 + (20*i+j) % 64))
            (lab.root / name).write_bytes(expected[name])
    return expected


def run(lab, link, duration):
    channel, stop = mp.Queue(), mp.Event()
    a = lab.agent(link.url)
    expected = build(lab)
    files = [key for key, value in expected.items() if value is not None]
    process = mp.Process(target=worker, args=((link.url, lab.token, lab.root, a.state, str(lab.cert)), channel, stop))
    process.start()
    try:
        pid = int((lab.home / "pid").read_text())
        print("started", time.strftime("%H:%M:%S"), sample(pid), sample(process.pid), flush=True)
        for label in ("initial", "batch"):
            begin = time.monotonic()
            if label == "batch":
                for name in files[:100]:
                    expected[name] += b"batch"
                    (lab.root / name).write_bytes(expected[name])
            _, elapsed, revision = channel.get(timeout=3600)
            print(label, round(elapsed, 2), "s, wall", round(time.monotonic()-begin, 2),
                  "revision", revision, sample(pid), sample(process.pid), flush=True)
            assert revision == verify(lab.admin, a, expected, download=False)
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="msedge", headless=True)
            pages = [browser_page(browser, lab, login) for login in ("alpha", "beta")]
            errors = []
            for page in pages:
                page.on("pageerror", lambda e: errors.append(type(e).__name__))
            start = time.monotonic()
            history, cycles = [], []
            mutations = failures = recovery = 0
            down = False
            for minute in range(duration+1):
                while time.monotonic()-start < minute*60:
                    time.sleep(min(1, max(0, start+minute*60-time.monotonic())))
                assert process.is_alive() and lab.process.poll() is None
                while not channel.empty():
                    stamp, elapsed, rev = channel.get()
                    cycles.append(elapsed)
                    if rev == -1:
                        assert link.offline
                        down = True
                        failures += 1
                    elif down:
                        recovery += 1
                        down = False
                link.offline = minute in (35, 75)
                if minute % 5 == 0 and minute < duration:
                    name = files[mutations]
                    expected[name] += bytes([mutations])
                    (lab.root / name).write_bytes(expected[name])
                    mutations += 1
                for page in pages:
                    page.evaluate("async () => {await refresh()}")
                    assert page.evaluate("state.entries.length") == 1050
                revision_now = state(lab.admin)["revision"]
                if minute % 5 in (3, 4) or minute == duration:
                    assert revision_now == revision + mutations
                    assert verify(lab.admin, a, expected, download=False) == revision_now
                memory = (sample(pid), sample(process.pid))
                disk = sum(p.stat().st_size for p in lab.home.rglob("*") if p.is_file())
                history.append((minute, memory, disk))
                if minute % 10 == 0:
                    print("minute", minute, "revision", revision_now, memory, "disk", disk,
                          "cycles", len(cycles), "errors", failures, recovery, flush=True)
                assert not errors
            browser.close()
        for i, label in enumerate(("server", "agent")):
            def medians(first):
                return [statistics.median(m[i][j] for minute, m, _ in history
                                          if first <= minute < first+30 and minute % 5 in (3, 4))
                        for j in (0, 1)]
            print(label, "initial/final idle", medians(10), medians(duration-30),
                  "peaks", [max(m[i][j] for _, m, _ in history) for j in (0, 1)],
                  "CPU seconds", round(history[-1][1][i][2] - history[0][1][i][2], 2))
        print("cycles", len(cycles), "median/max", statistics.median(cycles), max(cycles),
              "disk min/max", min(h[2] for h in history), max(h[2] for h in history),
              "elapsed", time.monotonic()-start, flush=True)
        assert failures and recovery == 2 and not down
        assert verify(lab.admin, a, expected) == revision + mutations
        print("Final manifest and downloads verified", flush=True)
    finally:
        stop.set()
        process.join(20)
        if process.is_alive():
            process.terminate()
            process.join()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as work:
        lab = Lab(Path(work))
        # The Windows venv launcher may have a different PID from the interpreter.
        original_start = lab.start
        lab.start = lambda: original_start(["-c", (
            "from server.__main__ import main; import os,pathlib; "
            "(pathlib.Path(os.environ['OFFICEBRIDGE_DATA']).parent/'pid').write_text(str(os.getpid())); main()"
        )])
        with lab, relay(lab.url) as link:
            run(lab, link, 120)
