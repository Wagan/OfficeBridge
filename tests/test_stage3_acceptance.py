# Author: Vagan Sarukhanov
# Company: Magnetoring LLC (Armenia)
# Email: vagan@magnetoring.am
# Date: 21.12.2026
"""Unattended M1 and M3 rehearsals. Never edit Windows startup or trust settings."""
import copy
import json
from pathlib import Path
import shutil
import subprocess
import sys
import time

import pytest
from playwright.sync_api import expect, sync_playwright

from agent import desktop, windows
from agent.office_sync import Agent, atomic
from officebridge_i18n import translate
from server import store
from stage3_lab import Lab, PROJECT, browser_page, client, relay, sha, state, upload, verify


def save_profile(lab, url):
    atomic(lab.profile / "settings.json", {
        "url": url, "folder": str(lab.root), "cert": str(lab.cert), "interval": 10,
        "language": "en", "secret": windows.encode(lab.token, url)})


def test_m1_timing_and_offline_start(tmp_path):
    # A fresh Tcl process and synthetic Run-key response. No account or registry changes.
    with Lab(tmp_path) as lab, relay(lab.url) as link:
        save_profile(lab, link.url)
        link.offline = True
        script = """
import runpy, sys, pytest
from pathlib import Path
sys.path.insert(0, str(Path(sys.argv[1]).resolve().parent))
with pytest.MonkeyPatch.context() as patch:
    runpy.run_path(sys.argv[1])["exercise_window"](Path(sys.argv[2]), patch)
"""
        with subprocess.Popen([sys.executable, "-B", "-c", script, __file__, str(tmp_path)],
                              cwd=PROJECT, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as child:
            try:
                for _ in range(300):
                    if (tmp_path / "offline").exists() or child.poll() is not None:
                        break
                    time.sleep(.05)
                link.offline = False
                output, err = child.communicate(timeout=90)
                assert child.returncode == 0, err.decode(errors="replace")[-500:]
                print(output.decode().strip())
                assert (tmp_path / "offline").exists()
            finally:
                if child.poll() is None:
                    subprocess.run(["taskkill.exe", "/PID", str(child.pid), "/T", "/F"], capture_output=True)
        assert state(lab.admin)["seen"]


def exercise_window(tmp, patch):
    patch.setattr(windows, "autostart", lambda: True)
    patch.setattr(sys, "argv", ["desktop.py", "--auto"])
    patch.setattr(desktop.messagebox, "showerror", lambda *_: pytest.fail("Unexpected error dialog"))
    cfg = json.loads((tmp / "profile" / "settings.json").read_bytes())
    original = Agent.cycle
    timings = []

    def measure(agent):
        start = time.monotonic()
        result = original(agent)
        timings.append((start, time.monotonic()))
        return result

    patch.setattr(Agent, "cycle", measure)
    root = desktop.tk.Tk()
    root.withdraw()
    ui = desktop.Window(root, tmp / "profile")

    def wait(predicate, limit=45):
        deadline = time.monotonic()+limit
        while not predicate() and time.monotonic() < deadline:
            root.update()
            time.sleep(.02)
        assert predicate()

    try:
        wait(lambda: ui.lost_connection, 8)
        (tmp / "offline").touch()
        wait(lambda: ui.status.get() == translate("agent.online", "en"), 20)
        assert translate("agent.recovered", "en") in ui.journal.get("1.0", "end")
        for interval in (10, 5):
            if interval == 5:
                timings.clear()
                ui.inputs["interval"].delete(0, "end")
                ui.inputs["interval"].insert(0, "5")
                ui.start()
            wait(lambda: len(timings) >= 4 and ui.status.get() == translate("agent.online", "en"))
            waits = [timings[i+1][0]-timings[i][1] for i in range(3)]
            print(interval, [round(v, 3) for v in waits])
            assert all(abs(v-interval) <= 2 for v in waits)
            for code in ("ru", "hy", "en"):
                ui.selector.current(ui.codes.index(code))
                ui.switch()
                assert ui.status.get() == translate("agent.online", code)
                assert translate("agent.recovered", code) in ui.journal.get("1.0", "end")
            ui.pause()
            wait(lambda: ui.worker is None)
        current = json.loads((tmp / "profile" / "settings.json").read_bytes())
        assert windows.decode(current["secret"], current["url"]) == windows.decode(cfg["secret"], cfg["url"])
    finally:
        ui.stop.set()
        if ui.worker:
            ui.worker.join(10)
        root.destroy()


def manifest(root):
    return {p.relative_to(root).as_posix(): sha(p.read_bytes()) if p.is_file() else None
            for p in root.rglob("*")}


def check_copy(root, expected):
    if manifest(root) != expected:
        raise ValueError("Incomplete or corrupt backup")
    with store.transaction(root / "server" / "officebridge.db") as db:
        assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert not db.execute("PRAGMA foreign_key_check").fetchall()
        refs = set()
        for row in db.execute("SELECT * FROM entries WHERE folder=0"):
            refs.add(row["object_key"])
            content = (root / "server" / "objects" / row["object_key"]).read_bytes()
            assert sha(content) == row["sha"] and len(content) == row["size"]
        assert refs == {p.name for p in (root / "server" / "objects").iterdir()}


def test_m3_complete_restore(tmp_path):
    source, backup, restored = (tmp_path / name for name in ("source", "backup", "restored"))
    for directory in (source, backup, restored):
        directory.mkdir(mode=0o700)
    with Lab(source, limit=4, quota=11) as lab:
        save_profile(lab, lab.url)
        atomic(source / "config.json", {"url": lab.url, "limit": lab.limit, "quota": lab.quota})
        a, c = lab.agent(), lab.admin
        blocked = next(u for u in state(c)["users"] if u["login"] == "beta")
        c.post("/api/toggle", json={"id": blocked["id"]}).raise_for_status()
        (a.root / "folder").mkdir()
        (a.root / "folder" / "empty").touch()
        file = a.root / "report"
        file.write_bytes(b"v1")
        trash = a.root / "deleted"
        trash.write_bytes(b"recover")
        a.cycle()
        rows = {e["name"]: e for e in state(c)["entries"]}
        upload(c, "report", b"remote", rows["report"]["id"]).raise_for_status()
        state(c)
        c.post("/api/trash", json={"id": rows["deleted"]["id"]}).raise_for_status()
        file.write_bytes(b"local")
        a.cycle()
        other, = [p for p in a.root.iterdir() if p.is_file() and p != file]
        expected = {"report": b"remote", other.name: b"local", "folder": None, "folder/empty": b""}
        revision = verify(c, a, expected)
        assert next((a.meta / "Корзина").rglob("deleted")).read_bytes() == b"recover"
    start = time.monotonic()
    original = manifest(source)
    shutil.copytree(source, backup, dirs_exist_ok=True)
    check_copy(backup, original)
    shutil.copytree(backup, restored, dirs_exist_ok=True)
    obj = next((restored / "server" / "objects").iterdir())
    obj.unlink()
    with pytest.raises(ValueError, match="Incomplete"):
        check_copy(restored, original)
    shutil.copy2(backup / obj.relative_to(restored), obj)
    check_copy(restored, original)
    cfg = json.loads((restored / "config.json").read_bytes())
    # Rebind the test harness to the restored paths only. No fallback to source.
    new = copy.copy(lab)
    new.home = restored
    new.data, new.root, new.profile = (restored / d for d in ("server", "share", "profile"))
    new.db = new.data / "officebridge.db"
    new.cert = new.data / "localhost.crt"
    new.url, new.limit, new.quota = cfg["url"], cfg["limit"], cfg["quota"]
    settings = json.loads((new.profile / "settings.json").read_bytes())
    new.token = windows.decode(settings["secret"], settings["url"])
    assert new.token == lab.token
    settings.update(folder=str(new.root), cert=str(new.cert))
    atomic(new.profile / "settings.json", settings)
    try:
        new.start()
        c = new.login()
        user = new.login("alpha")
        with client(new.url, new.cert) as denied:
            assert denied.post("/api/login", json={"login": "beta", "password": new.password}).status_code == 401
        before = state(c)
        assert before["max_file"] == 4*1024**2 and before["quota"] == 11*1024**2
        a = new.agent()
        messages = []
        a.log = messages.append
        a.cycle()
        assert any(m.key == "sync.merge" for m in messages)
        assert verify(c, a, expected) == revision
        assert state(c)["seen"]
        user.post("/api/restore", json={"id": rows["deleted"]["id"]}).raise_for_status()
        expected["deleted"] = b"recover"
        a.cycle()
        verify(c, a, expected)
        upload(c, "from-web", b"web").raise_for_status()
        (a.root / "from-agent").write_bytes(b"pc")
        expected.update({"from-web": b"web", "from-agent": b"pc"})
        a.cycle()
        verify(c, a, expected)
        assert manifest(source) == original == manifest(backup)
        print("M3 copy through restored exchange, seconds", round(time.monotonic()-start, 2))
    finally:
        new.stop()


def test_m1_regular_user_and_agent(tmp_path):
    with Lab(tmp_path) as lab, sync_playwright() as pw:
        browser = pw.chromium.launch(channel="msedge", headless=True)
        page = browser_page(browser, lab, "alpha")
        a, c = lab.agent(), lab.admin
        assert not page.locator("[data-tab=settings]").is_visible()
        assert not page.locator("[data-tab=events]").is_visible()
        name = "Office-Офис-Գրասենյակ.txt"
        path = a.root / name
        path.write_bytes(b"start")
        a.cycle()
        page.click("#refresh")
        expect(page.locator("#list")).to_contain_text(name)
        page.select_option("#language", "ru")
        page.once("dialog", lambda dialog: dialog.accept())
        page.get_by_text(translate("web.replace", "ru"), exact=True).click()
        with page.expect_response(lambda r: r.url.endswith("/api/state")):
            page.set_input_files("#picker", {"name": name, "mimeType": "text/plain", "buffer": b"web"})
        path.write_bytes(b"local")
        a.cycle()
        copy_name, = [f.name for f in a.root.iterdir() if f.is_file() and f != path]
        expected = {name: b"web", copy_name: b"local"}
        rev = verify(c, a, expected)
        page.click("#refresh")
        expect(page.locator("#list")).to_contain_text(copy_name)
        page.select_option("#language", "hy")
        assert state(c)["revision"] == rev
        row = page.locator(".item").filter(has=page.get_by_text(name, exact=True))
        page.once("dialog", lambda dialog: dialog.accept())
        row.get_by_text(translate("web.trash", "hy"), exact=True).click()
        expect(page.locator("#list .item")).to_have_count(1)
        a.cycle()
        assert not path.exists()
        page.click("[data-tab=trash]")
        page.once("dialog", lambda dialog: dialog.accept(name))
        page.get_by_text(translate("web.restore", "hy"), exact=True).click()
        expect(page.locator("#list")).to_contain_text(translate("web.empty_trash", "hy"))
        a.cycle()
        verify(c, a, expected)
        assert state(c)["events"][0]["action_id"] == "audit.download"
        assert any(e.get("action_id") == "audit.restore" and e["actor"] == "alpha"
                   for e in state(c)["events"])
        browser.close()
