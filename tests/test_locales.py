# Author: Vagan Sarukhanov
# Company: Magnetoring LLC (Armenia)
# Email: vagan@magnetoring.am
# Date: 18.12.2026
import json
from pathlib import Path
import shutil
import subprocess
import sys
import threading

import httpx
import pytest
from playwright.sync_api import expect, sync_playwright

import officebridge_i18n as i18n
from agent import desktop, windows
from agent.office_sync import Message
from server import store


@pytest.fixture
def catalogs(tmp_path):
    return shutil.copytree(i18n.ROOT, tmp_path / "locales")


def test_standalone_and_discovery(catalogs):
    script = Path(i18n.__file__)
    cmd = [sys.executable, "-I", "-S", str(script), "--check"]
    subprocess.run(cmd, check=True, cwd=catalogs)
    data = json.loads((catalogs / "en.json").read_bytes())
    data["meta"] = {"code": "fr", "nativeName": "Français"}
    data["messages"]["sync.rename"] = "{new} / {old}"
    (catalogs / "fr.json").write_text(json.dumps(data), encoding="utf-8")
    assert i18n.discover(catalogs, True)["fr"]["meta"]["nativeName"] == "Français"
    local = shutil.copy(script, catalogs.parent)
    (catalogs / "fr.json").write_bytes(b"{}")
    assert subprocess.run([*cmd[:3], local, "--check"], cwd=catalogs).returncode != 0
    assert "fr" not in i18n.discover(catalogs)


@pytest.mark.parametrize("value", [
    "", None, 12, "{other}", "{name}{name}", "{name.prop}", "{name[0]}", "{name!s}",
    "{name:02}", "{{name}}", "<script>{name}</script>", "javascript:alert({name})",
    "onclick=run() {name}", "eval({name})", "$" + "{name}",
])
def test_bad_message_falls_back_only_at_runtime(catalogs, value):
    path = catalogs / "hy.json"
    pack = json.loads(path.read_bytes())
    pack["messages"]["sync.uploaded"] = value
    path.write_text(json.dumps(pack), encoding="utf-8")
    with pytest.raises(ValueError):
        i18n.discover(catalogs, True)
    messages = i18n.discover(catalogs)["hy"]["messages"]
    assert messages["sync.uploaded"] == "Uploaded: {name}"
    assert messages["web.files"] == "Ֆայլեր"


@pytest.mark.parametrize("payload", [
    b"\xff", b"{", b'{"a":1,"a":2}', b'{"__proto__":{}}', b'[]', b'null',
])
def test_invalid_catalog(catalogs, payload):
    (catalogs / "ru.json").write_bytes(payload)
    with pytest.raises(ValueError):
        i18n.discover(catalogs, True)
    assert "ru" not in i18n.discover(catalogs)


def test_keys_and_metadata(catalogs):
    path = catalogs / "ru.json"
    pack = json.loads(path.read_bytes())
    del pack["messages"]["web.login"]
    pack["messages"]["unknown.key"] = "extra"
    path.write_text(json.dumps(pack), encoding="utf-8")
    with pytest.raises(ValueError, match="missing .*extra"):
        i18n.discover(catalogs, True)
    messages = i18n.discover(catalogs)["ru"]["messages"]
    assert messages["web.login"] == "Username" and "unknown.key" not in messages
    pack["meta"]["code"] = "fr"
    path.write_text(json.dumps(pack), encoding="utf-8")
    assert "ru" not in i18n.discover(catalogs)
    (catalogs / "en.json").unlink()
    with pytest.raises(ValueError, match="missing en"):
        i18n.discover(catalogs)


def test_windows_preference():
    assert windows.preferred_language() in i18n.PACKS


def test_formats():
    assert i18n.language("hy-AM") == "hy"
    assert i18n.language("missing") == "en"
    assert i18n.translate("sync.rename", "en", old="{new}", new="X") == "Renamed: {new} → X"
    assert "42" in i18n.translate("migration.write", "hy", key=42)


def test_public_resources_and_errors(client):
    response = client.get("/locales")
    assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
    assert "default-src 'self'" in response.headers["content-security-policy"]
    assert response.json() == i18n.PACKS
    assert client.get("/locales/en.json").status_code == 404
    assert client.get("/api/state").json() == {
        "detail": "Требуется вход", "message_id": "error.sign_in", "params": {}}
    assert isinstance(client.get("/api/file/invalid").json()["detail"], list)
    forbidden = client.post("/api/login", headers={"Origin": "https://example.invalid"})
    assert forbidden.status_code == 403 and forbidden.json()["message_id"] == "error.forbidden"


def test_audit_compatibility(service, admin):
    with store.transaction(service[3]) as db:
        assert db.execute("SELECT action FROM events ORDER BY id DESC LIMIT 1").fetchone()[0] == "audit.login"
        store.log(db, "[агент]", "Переименование", "Մեկ → Два")
        store.log(db, "admin", "unknown <action>")
    events = admin.get("/api/state").json()["events"]
    assert events[0]["action"] == "unknown <action>" and "action_id" not in events[0]
    assert events[1]["action"] == "Переименование" and events[1]["action_id"] == "audit.rename"
    assert events[1]["actor"] == "[агент]" and events[1]["target"] == "Մեկ → Два"
    assert events[2]["action"] == "Вход" and events[2]["action_id"] == "audit.login"
    with store.transaction(service[3]) as db:
        assert db.execute("SELECT action FROM events WHERE id=?", (events[1]["id"],)).fetchone()[0] == "Переименование"


def test_legacy_and_current_http_errors():
    for body, key in [({"detail": "old"}, "agent.revoked"),
                      ({"message_id": "unknown"}, "agent.revoked"),
                      ({"message_id": "error.token", "params": {}}, "error.token")]:
        response = httpx.Response(401, json=body, request=httpx.Request("GET", "https://localhost"))
        with pytest.raises(httpx.HTTPStatusError) as err:
            response.raise_for_status()
        assert desktop.error_text(err.value, "hy") == i18n.translate(key, "hy")


@pytest.mark.parametrize("secret", [False, True])
def test_agent_language_only(tmp_path, secret):
    run_tk_check("check_agent", tmp_path, secret)


def test_entry_shortcuts(tmp_path):
    run_tk_check("check_shortcuts", tmp_path)


def run_tk_check(check, tmp_path, secret=False):
    # Give each launch its own Tcl interpreter and Windows standard handles.
    script = """import runpy, sys, pytest
from pathlib import Path
with pytest.MonkeyPatch.context() as patch:
    runpy.run_path(sys.argv[1])[sys.argv[4]](Path(sys.argv[2]), patch, sys.argv[3] == 'True')
"""
    subprocess.run([sys.executable, "-B", "-c", script, __file__, str(tmp_path), str(secret), check],
                   check=True, timeout=20, stdout=subprocess.PIPE)


def check_shortcuts(tmp_path, monkeypatch, unused):
    import ctypes as ct
    from types import SimpleNamespace
    import uuid

    # Keep focus and keyboard layout changes inside a disposable Windows desktop.
    user = ct.WinDLL("user32")
    user.CreateDesktopW.restype = ct.c_void_p
    desk = user.CreateDesktopW("OfficeBridge" + uuid.uuid4().hex, None, None, 0, 0x1ff, None)
    assert desk and user.SetThreadDesktop(ct.c_void_p(desk))
    monkeypatch.setattr(windows, "autostart", lambda: False)
    root = desktop.tk.Tk()
    try:
        # Exercise Tk's own masking, copy, cut and paste without the system clipboard.
        root.tk.eval("""
            rename ::tk::GetSelection savedSelection
            proc ::tk::GetSelection {args} {return "sample"}
            rename clipboard savedClipboard
            proc clipboard {cmd args} {
                if {$cmd eq "append"} {set ::copied [lindex $args end]}
            }
        """)
        ui = desktop.Window(root, tmp_path)
        root.update()
        layouts = (ct.c_void_p * 128)()
        count = user.GetKeyboardLayoutList(len(layouts), layouts)
        assert count
        for layout in layouts[:count]:
            assert user.ActivateKeyboardLayout(ct.c_void_p(layout), 0)
            root.update()
            for field, entry in ui.inputs.items():
                entry.focus_force()
                root.update()
                entry.delete(0, "end")

                def press(key):
                    entry.event_generate("<KeyPress>", keycode=ord(key), state=4)

                press("V")
                assert entry.get() == "sample"
                press("A")
                assert entry.selection_present()
                for key in ("C", "X"):
                    root.setvar("copied", "")
                    press(key)
                    assert root.getvar("copied") == ("●" * 6 if field == "token" else "sample")
                assert entry.get() == ""
                entry.event_generate("<KeyPress>", keycode=45, state=1)
                assert entry.get() == "sample"
                for state in ("disabled", "readonly"):
                    entry.configure(state=state)
                    for key in "ACXV":
                        press(key)
                    assert entry.get() == "sample"
                    entry.configure(state="normal")

        # Non-Latin key labels, including simulated Armenian input, must be immaterial.
        target = ui.inputs["token"]
        for labels in ("acvx", "фсмч", "աբգդ"):
            for key, label in zip("ACVX", labels):
                event = SimpleNamespace(widget=target, keycode=ord(key), keysym=label, state=4)
                assert desktop.entry_shortcut(event) == "break"
                event.state |= 0x20000
                assert desktop.entry_shortcut(event) is None
    finally:
        root.destroy()


def check_agent(tmp_path, monkeypatch, secret):
    monkeypatch.setattr(windows, "preferred_language", lambda: "hy")
    monkeypatch.setattr(windows, "autostart", lambda: False)
    monkeypatch.setattr(desktop.Agent, "cycle", lambda _: pytest.fail("unexpected cycle"))
    monkeypatch.setattr(windows, "encode", lambda *_: pytest.fail("unexpected token update"))
    settings = tmp_path / "settings.json"
    saved = {"interval": 10, "folder": "original", "custom": True}
    if secret:
        saved["secret"] = "opaque-test-value"
    settings.write_text(json.dumps(saved), encoding="utf-8")
    root = desktop.tk.Tk()
    root.withdraw()
    try:
        ui = desktop.Window(root, tmp_path)
        root.update_idletasks()
        assert ui.lang == "hy" and "Գործակալ" in root.title()
        assert ui.labels["agent.folder"].get() == "Տեղական պանակ"
        ui.inputs["token"].insert(0, "draft")
        ui.inputs["folder"].insert("end", "-draft")
        ui.auto.set(True)
        ui.event(Message("sync.uploaded", {"name": "Ա-{name}-Я.txt"}))
        worker = threading.Thread(target=ui.stop.wait, daemon=True)
        ui.worker = worker
        worker.start()
        try:
            for code in ("en", "hy", "ru"):
                ui.selector.current(ui.codes.index(code))
                ui.switch()
                assert ui.worker is worker and worker.is_alive() and not ui.stop.is_set()
                assert json.loads(settings.read_bytes()) == dict(saved, language=code)
                assert ui.inputs["token"].get() == "draft" and ui.auto.get()
                assert ui.inputs["folder"].get() == "original-draft"
                line = i18n.translate("sync.uploaded", code, name="Ա-{name}-Я.txt")
                assert line in ui.journal.get("1.0", "end")
                assert not (tmp_path / "state.json").exists()
        finally:
            ui.stop.set()
            worker.join(2)
        assert desktop.Window(desktop.tk.Toplevel(root), tmp_path).lang == "ru"
    finally:
        root.destroy()


def test_edge_switch(service, client):
    url, _, password, _ = service
    requests, errors = [], []
    interrupt = True

    def forward(route):
        nonlocal interrupt
        req = route.request
        if not req.url.startswith(url + "/"):
            route.abort()
            return
        requests.append(req.url)
        if interrupt and req.url == url + "/locales":
            interrupt = False
            route.abort("connectionreset")
            return
        client.cookies.clear()
        response = client.request(req.method, req.url, headers=req.all_headers(), content=req.post_data_buffer)
        route.fulfill(status=response.status_code, headers=dict(response.headers), body=response.content)

    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="msedge", headless=True)
        page = browser.new_page(locale="hy-AM", viewport={"width": 375, "height": 800})
        page.set_default_timeout(8000)
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.route("**/*", forward)
        page.goto(url)
        expect(page.locator("#signin h1")).to_have_text("Մուտք OfficeBridge", timeout=8000)
        assert requests.count(url + "/locales") == 2
        page.fill("#signin [name=login]", "admin")
        page.fill("#signin [name=password]", password)
        page.select_option("#language", "en")
        assert page.input_value("#signin [name=login]") == "admin"
        page.click("#signin button")
        expect(page.locator("#who")).to_contain_text("Administrator")
        mixed = "Ա-{name}-Я"
        page.once("dialog", lambda dialog: dialog.accept(mixed))
        page.click("#folder")
        page.get_by_text("📁 " + mixed).click()
        expect(page.locator("#crumbs")).to_contain_text(mixed)
        page.set_input_files("#picker", {"name": mixed + ".txt", "mimeType": "text/plain", "buffer": b"demo"})
        expect(page.locator("#list")).to_contain_text(mixed + ".txt")
        before = list(requests)
        for code in ("ru", "hy", "en"):
            page.select_option("#language", code)
            expect(page.locator("#crumbs")).to_contain_text(mixed)
            expect(page.locator("#list")).to_contain_text(mixed + ".txt")
        assert requests == before
        page.click("[data-tab=settings]")
        page.once("dialog", lambda dialog: dialog.accept())
        page.click("#issue")
        expect(page.locator("#secret")).to_be_visible()
        token = page.input_value("#secret")
        assert token
        page.fill("#create [name=login]", "draft")
        before = list(requests)
        for code in ("hy", "en", "ru"):
            page.select_option("#language", code)
            assert page.title() == i18n.translate("web.title", code)
            assert page.input_value("#create [name=login]") == "draft"
            assert page.input_value("#secret") == token and page.is_visible("#secret")
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            assert page.evaluate("t('sync.rename',{old:'{new}',new:'Ա'})") == i18n.translate(
                "sync.rename", code, old="{new}", new="Ա")
            assert page.evaluate("Object.values(localStorage)") == [code]
        assert before == requests
        page.reload()
        expect(page.locator("#who")).to_contain_text("Администратор")
        page.click("[data-tab=events]")
        expect(page.locator("#list")).to_contain_text("Выдача токена")
        page.select_option("#language", "hy")
        expect(page.locator("#list")).to_contain_text("Նշանի տրամադրում")
        page.click("#exit")
        expect(page.locator("#signin")).to_be_visible()
        page.add_init_script("Object.defineProperty(window, 'localStorage', {get(){throw Error()}})")
        page.reload()
        expect(page.locator("#signin")).to_be_visible()
        page.select_option("#language", "en")
        expect(page.locator("#signin h1")).to_have_text("Sign in to OfficeBridge")
        page.fill("#signin [name=login]", "invalid")
        page.fill("#signin [name=password]", "invalid")
        page.click("#signin button")
        expect(page.locator("#notice")).to_have_text("Invalid username or password")
        page.select_option("#language", "hy")
        expect(page.locator("#notice")).to_have_text(i18n.translate("error.credentials", "hy"))
        assert not errors
        browser.close()
