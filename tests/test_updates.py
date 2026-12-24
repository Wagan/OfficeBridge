# Author: Vagan Sarukhanov
# Company: Magnetoring LLC (Armenia)
# Email: vagan@magnetoring.am
# Date: 23.12.2026
"""Offline release fixtures. Never start a real installer or invoke Docker."""
import hashlib
import io
import json
import os
from pathlib import Path
import secrets
import sqlite3
import tarfile
from types import SimpleNamespace

import httpx
import pytest

from agent import updates
from agent.office_sync import Agent
import officebridge_updates as u

ROOT = Path(__file__).resolve().parents[1]
PUBLISHED = ROOT/"dist/prerelease"


@pytest.fixture
def host(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT/"packaging/server"))
    import upgrade
    return upgrade


@pytest.mark.parametrize("tag", ["server-v0.1.0-rc3", "server-v0.1.1-rc1", "agent-v0.1.0-rc1"])
@pytest.mark.skipif(not (PUBLISHED/"OfficeBridge.cer").is_file(), reason="Local public release fixtures absent")
def test_published(tag):
    cert = (PUBLISHED/"OfficeBridge.cer").read_bytes()
    data = (PUBLISHED/tag/"manifest.json").read_bytes()
    sig = (PUBLISHED/tag/"manifest.sig").read_bytes()
    m = u.signed(tag.split("-")[0], tag, cert, data, sig)
    u.check_file(ROOT/"dist/release"/m["file"], m)
    for args in [(cert+b"!", data, sig), (cert, data+b" ", sig), (cert, data, sig[::-1])]:
        with pytest.raises(u.UpdateError):
            u.verify(*args)


def candidate(tag, content=b"test"):
    component, label = tag.split("-v")
    version = label.split("-")[0]
    return dict(tag=tag, component=component, version=version, platform=u.PLATFORM[component],
                signature_algorithm="RSA-3072-PKCS1-v1_5-SHA256", certificate_sha256=u.PIN,
                file=(f"OfficeBridge-Server-{label}-linux-amd64.tar.gz" if component == "server"
                      else f"OfficeBridge-Agent-{version}-win-x64-Setup.exe"),
                api_min=1, api_max=1, server_schema=2, source_revision="1"*40,
                image_id="sha256:"+"a"*64, image_tag="officebridge-server:"+label,
                bytes=len(content), sha256=hashlib.sha256(content).hexdigest())


@pytest.mark.parametrize("action", "preflight install init start stop backup update rollback status uninstall upgrade recover".split())
def test_public_command_requires_signature(action, host, monkeypatch, tmp_path):
    ops = host.manage
    app = tmp_path/"release"/"app"
    app.mkdir(parents=True)
    monkeypatch.setattr(host, "ROOT", tmp_path)
    monkeypatch.setattr(ops, "HERE", app)
    monkeypatch.setattr(ops, "sys", SimpleNamespace(platform="linux", path=[]))
    monkeypatch.setattr(ops, "os", SimpleNamespace(uname=lambda: SimpleNamespace(machine="x86_64"),
                        geteuid=lambda: 0, umask=lambda _: None, chdir=lambda _: None))
    monkeypatch.setattr("sys.argv", ["manage.py", action])
    monkeypatch.setattr(ops.subprocess, "run", lambda *a, **kw: pytest.fail("Command before verification"))
    with pytest.raises(SystemExit, match="Cannot verify installed"):
        ops.main()


def test_public_manager_rejects_internal(host, monkeypatch):
    monkeypatch.setattr("sys.argv", ["manage.py", "status", "--internal"])
    with pytest.raises(SystemExit) as error:
        host.manage.main()
    assert error.value.code == 2


@pytest.mark.parametrize("change", ["none", "signature", "archive", "compose", "checksums", "tag"])
def test_installed_server_bundle(change, host, monkeypatch, tmp_path):
    monkeypatch.setattr(host, "ROOT", tmp_path)
    folder = tmp_path/"release"
    signed, app = folder/"signed", folder/"app"
    signed.mkdir(parents=True)
    tag = "server-v0.2.1-rc1"
    archive = signed/candidate(tag)["file"]
    files = {"compose.yaml": b"original", "image.id": candidate(tag)["image_id"].encode(),
             "SHA256SUMS": b"original checksums"}
    with tarfile.open(archive, "w:gz") as tar:
        for name, data in files.items():
            item = tarfile.TarInfo(archive.name.removesuffix(".tar.gz")+"/"+name)
            item.size = len(data)
            tar.addfile(item, io.BytesIO(data))
    host.unpack(archive, app)
    raw = json.dumps(candidate("server-v0.2.0-rc1" if change == "tag" else tag, archive.read_bytes())).encode()
    (signed/"manifest.json").write_bytes(raw)
    (signed/"OfficeBridge.cer").write_bytes(b"cert")
    (signed/"manifest.sig").write_bytes(b"bad" if change == "signature" else b"sig")
    def verify(cert, payload, sig):
        u.require((cert, payload, sig) == (b"cert", raw, b"sig"))
    monkeypatch.setattr(u, "verify", verify)
    monkeypatch.setattr(u, "fetch", lambda *args: pytest.fail("Unexpected network access"))
    calls = []
    monkeypatch.setattr(host.subprocess, "run", lambda cmd, **kw: calls.append((cmd, kw["cwd"])))
    if change == "none":
        host.verify_installed(app)
        assert calls == [(["/usr/bin/sha256sum", "--check", "--strict", "SHA256SUMS"], app)]
        return
    if change in ("archive", "compose", "checksums"):
        {"archive": archive, "compose": app/"compose.yaml", "checksums": app/"SHA256SUMS"}[change].write_bytes(b"changed")
    with pytest.raises(SystemExit):
        host.verify_installed(app)
    assert not calls


@pytest.fixture
def feed(monkeypatch):
    assets = {}
    def fetch(url, limit=65536, out=None):
        data = assets[url]
        if out:
            out.write(data)
        else:
            return data
    monkeypatch.setattr(u, "fetch", fetch)
    # Isolate parsing from signature tests above. No signing key required.
    monkeypatch.setattr(u, "verify", lambda *args: None)

    def publish(*tags):
        rows = [dict(tag_name=t, draft=False, prerelease="-rc" in t) for t in tags]
        assets[u.API+"?per_page=100&page=1"] = json.dumps(rows).encode()
        for tag in tags:
            base = f"{u.RELEASES}/download/{tag}/"
            m = candidate(tag)
            assets[base+"manifest.json"] = json.dumps(m).encode()
            assets[base+"OfficeBridge.cer"] = assets[base+"manifest.sig"] = b"fixture"
            assets[base+m["file"]] = b"test"
            assets[base+m["file"]+".sha256"] = (m["sha256"]+"  "+m["file"]).encode()
        return assets
    return publish


def test_order(feed):
    feed("server-v0.1.2-rc10", "agent-v9.0.0", "server-v0.1.2-rc2", "server-v0.1.1")
    assert u.discover("server", "server-v0.1.1-rc1")["tag"] == "server-v0.1.1"
    assert u.discover("server", "server-v0.1.1", True)["tag"] == "server-v0.1.2-rc10"
    assert u.discover("server", "server-v0.1.2", True) is None
    assert u.version("agent", "agent-v01.1.2") is None


@pytest.mark.parametrize("component,old", [("agent","agent-v0.1.2-rc1"),("server","server-v0.1.3-rc1"),
                                           ("server","server-v0.2.0-rc1")])
def test_print_preview_metadata(component,old,feed):
    tag = "server-v0.2.1-rc1" if old=="server-v0.2.0-rc1" else component+"-v0.2.0-rc1"
    feed(old,tag)
    assert u.discover(component,old,False) is None
    assert u.discover(component,old,True)["tag"] == tag
    assert u.discover(component,tag,True) is None


def test_pages(feed):
    items = feed("server-v0.2.0")
    first = u.API+"?per_page=100&page=1"
    items[first[:-1]+"2"] = items[first]
    items[first] = json.dumps([dict(draft=True, tag_name="server-v9.0.0")]*100).encode()
    assert u.discover("server", "server-v0.1.0")["version"] == "0.2.0"
    items[first[:-1]+"2"] = b'{"error":"rate limit"}'
    with pytest.raises(u.UpdateError):
        u.discover("server", "server-v0.1.0")


@pytest.mark.parametrize("change", [dict(api_min=2), dict(server_schema=4), dict(file="../x"),
                                    dict(tag="server-v1.0.0"), dict(platform="win-x64"),
                                    dict(component="agent"), dict(image_tag="unrelated"),
                                    dict(bytes=-1), dict(signature_algorithm="unknown")])
def test_reject_metadata(feed, change):
    tag = "server-v0.1.3"
    assets = feed(tag)
    assets[f"{u.RELEASES}/download/{tag}/manifest.json"] = json.dumps(candidate(tag)|change).encode()
    with pytest.raises(u.UpdateError):
        u.discover("server", "server-v0.1.2")


@pytest.mark.parametrize("url", ["http://github.com/x", "https://github.com.evil.invalid",
                                 "https://127.0.0.1/", "file:///tmp/x"])
def test_redirect(url):
    with pytest.raises(u.UpdateError):
        u.safe(url)


@pytest.mark.parametrize("suffix,data", [("",b"tes"), ("",b"fake"), (".sha256",b"wrong")])
def test_download(feed, tmp_path, suffix, data):
    m = candidate("agent-v0.1.3")
    assets = feed(m["tag"])
    assets[f"{u.RELEASES}/download/{m['tag']}/{m['file']}"+suffix] = data
    with pytest.raises(u.UpdateError):
        u.download(m, tmp_path/"staging")


def test_admin_only(admin, service, monkeypatch):
    called = []
    def lookup(component, installed, preview):
        called.append((component, installed, preview))
        return candidate("server-v0.1.4-rc1")
    monkeypatch.setattr(u, "discover", lookup)
    creds = dict(login="visitor", password=secrets.token_hex(14))
    admin.post("/api/user", json=creds).raise_for_status()
    with httpx.Client(base_url=service[0], verify=service[1], trust_env=False,
                      headers={"X-OfficeBridge":"1"}) as guest:
        assert guest.post("/api/updates").status_code == 401
        guest.post("/api/login", json=creds).raise_for_status()
        assert guest.post("/api/updates").status_code == 403
    assert called == []
    result = admin.post("/api/updates?preview=true").raise_for_status().json()
    assert result["tag"] == "server-v0.1.4-rc1"
    assert called == [("server", "server-v0.2.1-rc1", True)]
    assert admin.post("/api/upgrade").status_code in (404,405)


def test_agent_handoff(tmp_path, admin, service, feed, monkeypatch):
    home = tmp_path/"profile"
    home.mkdir()
    folder = tmp_path/"share"
    folder.mkdir()
    token = admin.post("/api/token").raise_for_status().json()["token"]
    settings = dict(url=service[0], folder=str(folder), cert=str(service[3].parent/"localhost.crt"),
                    secret="synthetic", interval=10)
    (home/"settings.json").write_text(json.dumps(settings))
    monkeypatch.setattr(updates.windows, "decode", lambda *_:token)
    agent = Agent(settings["url"], token, folder, home/"state.json", settings["cert"])
    agent.cycle()
    from agent.printing import journal
    import sqlite3
    key = "a"*32
    (home/"printers.json").write_text(json.dumps(dict(agent=key,url=settings["url"],bindings={})))
    ledger = home/("print-"+key+".sqlite")
    db = sqlite3.connect(ledger)
    journal(db)
    db.close()
    before = {p.name:p.read_bytes() for p in [*home.glob("*.json"),ledger]}
    old, new = "agent-v0.1.2-rc1", "agent-v0.2.0-rc1"
    feed(old, new)
    stage = updates.stage(home, settings, old, candidate(new))
    started = []
    monkeypatch.setattr(updates.subprocess, "Popen", lambda cmd, **kw:started.append(cmd))
    with pytest.raises(u.UpdateError):
        updates.launch(home, settings, stage, old, new, True)
    with updates.windows.lock(home):
        updates.launch(home, settings, stage, old, new, True)
    assert started == [[str(stage/"next"/candidate(new)["file"])]]
    assert updates.pending(home)[1]["running"]
    assert {name:(home/name).read_bytes() for name in before} == before
    assert {name:(stage/"profile"/name).read_bytes() for name in before} == before
    # Simulate the confirmed reopening, then stage another release from the same profile.
    (home/"upgrade.json").unlink()
    latest = "agent-v0.2.0"
    feed(new, latest)
    second = updates.stage(home, settings, new, candidate(latest))
    with updates.windows.lock(home):
        updates.launch(home, settings, second, new, latest, False)
    active, receipt = updates.pending(home)
    assert active == second and receipt["previous"] == new and receipt["target"] == latest
    assert receipt["running"] is False
    assert {name:(home/name).read_bytes() for name in before} == before
    assert updates.installer(second/"previous", new).is_file()
    Path(started[0][0]).write_bytes(b"fake")
    with pytest.raises(u.UpdateError):
        updates.installer(stage/"next", new)
    (home/"state.json").write_text("{}")
    with pytest.raises(u.UpdateError):
        updates.profile(home, settings)


@pytest.mark.parametrize("member", ["../outside", "nested/file", "/absolute"])
def test_archive_rejected(host, tmp_path, member):
    archive = tmp_path/"bundle.tar.gz"
    with tarfile.open(archive, "w:gz") as t:
        t.addfile(tarfile.TarInfo("bundle/"+member))
    with pytest.raises(SystemExit):
        host.unpack(archive, tmp_path/"stage")


def test_sequence(host, tmp_path, monkeypatch):
    # Exercise transition records and exact previous selection without host Docker or root.
    monkeypatch.setattr(host, "ROOT", tmp_path)
    monkeypatch.setattr(host.os, "fsync", lambda fd: None)
    if os.name == "nt":
        def save(path, record):
            path.write_text(json.dumps(record))
        monkeypatch.setattr(host, "save", save)
    data = tmp_path/"data"
    data.mkdir()
    with sqlite3.connect(data/"officebridge.db") as db:
        db.execute("PRAGMA user_version=2")
    calls = []
    journal = tmp_path/"transition.json"
    values = {"OFFICEBRIDGE_INSTANCE":"fixture"}
    monkeypatch.setattr(host, "trial", lambda *_:calls.append("trial"))
    monkeypatch.setattr(host, "start", lambda *_:calls.append("start"))
    monkeypatch.setattr(host, "promote", lambda path:calls.append(path))
    monkeypatch.setattr(host, "bundle", lambda m, folder:folder/"app")
    monkeypatch.setattr(u, "manifest", lambda component, tag, folder:candidate(tag))
    def transition(*args, saved):
        calls.append("offline")
        saved(tmp_path/"snapshot")
    def docker(*cmd, **kwargs):
        return str(tmp_path)
    def noop(*args):
        pass
    for i in [2,3,4]:
        target = tmp_path/str(i)/"app"
        target.mkdir(parents=True)
        (target/"image.tar").touch()
        if i == 2:
            continue
        tag = f"server-v0.1.{i}"
        old = f"server-v0.1.{i-1}"
        record = {"instance":"fixture","previous":str(tmp_path/str(i-1)), "from":old, "to":tag,
                  "schema":2, "image":candidate(old)["image_id"], "target_image":candidate(tag)["image_tag"],
                  "target_id":candidate(tag)["image_id"]}
        ops = SimpleNamespace(TAG=record["target_image"], capacity=noop, prepare_image=noop,
                              prepare_transition=transition, verify_data=noop, verify_loaded=noop,
                              image_identity=noop)
        monkeypatch.setattr(host, "manager", lambda directory:ops)
        host.switch(journal, record, target, docker, values, data, tmp_path)
        saved = json.loads(journal.read_bytes())
        assert saved["phase"] == "complete"
        assert host.previous(saved) == tmp_path/str(i-1)/"app"
        assert calls[-4:] == ["offline","trial","start",target]
    with pytest.raises(SystemExit, match="Writes"):
        host.recover(journal, saved, docker, values, data)
    monkeypatch.setattr(host, "trial", lambda *_:pytest.fail("unexpected validation"))
    saved["phase"] = "offline"
    monkeypatch.setattr("builtins.input", lambda *_:"y")
    host.recover(journal, saved, docker, values, data)
    assert json.loads(journal.read_bytes())["phase"] == "recovered"


def test_agent_dialog(tmp_path):
    # Isolate Tk's process-wide Windows file handles from the other GUI fixtures.
    import subprocess
    import sys
    script = """import runpy, sys, pytest
from pathlib import Path
with pytest.MonkeyPatch.context() as patch:
    runpy.run_path(sys.argv[1])["agent_dialog"](Path(sys.argv[2]), patch)
"""
    subprocess.run([sys.executable, "-B", "-c", script, __file__, str(tmp_path)],
                   check=True, timeout=20, stdout=subprocess.PIPE)


def agent_dialog(tmp_path, monkeypatch):
    from agent import desktop
    import time
    checks = []
    monkeypatch.setattr(desktop.windows, "autostart", lambda:False)
    monkeypatch.setattr(u, "discover", lambda *args:checks.append(args) or candidate("agent-v0.1.3"))
    monkeypatch.setattr(desktop.messagebox, "askyesnocancel", lambda *_:None)
    root = desktop.tk.Tk()
    root.withdraw()
    try:
        ui = desktop.Window(root, tmp_path)
        monkeypatch.setattr(desktop.sys, "frozen", True, raising=False)
        assert not checks
        ui.preview.set(True)
        ui.check_button.invoke()
        until = time.monotonic()+4
        while ui.updating and time.monotonic() < until:
            root.update()
            time.sleep(.02)
        assert checks == [("agent", "agent-v0.2.0-rc1", True)]
        assert not ui.updating and not ui.ready
        assert not list(tmp_path.iterdir())
    finally:
        root.destroy()


def test_web_updates(client, service, monkeypatch):
    from playwright.sync_api import sync_playwright, expect
    calls = []
    def lookup(*args):
        calls.append(args)
        return candidate("server-v0.1.4-rc1")
    monkeypatch.setattr(u, "discover", lookup)
    def forward(route):
        req = route.request
        if not req.url.startswith(service[0]+"/"):
            route.abort()
            return
        client.cookies.clear()
        response = client.request(req.method, req.url, headers=req.all_headers(), content=req.post_data_buffer)
        route.fulfill(status=response.status_code, headers=dict(response.headers), body=response.content)
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="msedge", headless=True)
        page = browser.new_page(locale="en-US")
        page.set_default_timeout(5000)
        page.route("**/*", forward)
        page.goto(service[0])
        page.fill("#signin [name=login]", "admin")
        page.fill("#signin [name=password]", service[2])
        page.click("#signin button")
        page.click("[data-tab=settings]")
        assert calls == []
        page.check("#preview")
        page.click("#checkUpdate")
        expect(page.locator("#updateResult")).to_contain_text("server-v0.1.4-rc1")
        expect(page.locator("#upgrade code")).to_have_text("sudo /opt/officebridge/current/manage.sh upgrade")
        for code in ("hy", "ru", "en"):
            page.select_option("#language", code)
            expect(page.locator("#checkUpdate")).to_be_visible()
        assert calls == [("server", "server-v0.2.1-rc1", True)]
        page.uncheck("#preview")
        expect(page.locator("#upgrade")).to_be_hidden()
        browser.close()


@pytest.mark.parametrize("phase", ["completed", "interrupted", "incompatible"])
def test_restart_after_open(host, tmp_path, monkeypatch, phase):
    monkeypatch.setattr(host, "ROOT", tmp_path)
    target = tmp_path/"release"/"app"
    target.mkdir(parents=True)
    tag = "server-v0.1.3"
    m = candidate(tag)
    actions = []
    record = dict(phase="opening", target=str(target), target_id=m["image_id"], instance="test")
    record.update({"from":"server-v0.1.2", "to":tag})
    monkeypatch.setattr(host, "previous", lambda r:tmp_path/"old")
    monkeypatch.setattr(host, "manager", lambda d:SimpleNamespace(image_identity=lambda *_:(m["image_id"],)))
    monkeypatch.setattr(u, "manifest", lambda *args:m)
    monkeypatch.setattr(host, "bundle", lambda *_:target)
    monkeypatch.setattr(host, "probe", lambda *_:actions.append("verified"))
    monkeypatch.setattr(host, "schema", lambda *_:1 if phase=="incompatible" else 2)
    monkeypatch.setattr(host, "promote", lambda path:actions.append(path))
    monkeypatch.setattr(host, "save", lambda path, r:actions.append(r["phase"]))
    def docker(*cmd, **kw):
        if cmd[0] == "inspect":
            return json.dumps([dict(Image=m["image_id"])])
        assert "ps" in cmd
        return "" if phase=="interrupted" else "0"*64
    args = (tmp_path/"journal", record, docker, dict(OFFICEBRIDGE_INSTANCE="test",
            OFFICEBRIDGE_PORT="18443"), tmp_path)
    if phase == "completed":
        host.recover(*args)
        assert actions == ["verified",target,"complete"]
    else:
        with pytest.raises(SystemExit):
            host.recover(*args)
        assert not actions


def test_reject_duplicate_and_unavailable(monkeypatch):
    with pytest.raises(u.UpdateError):
        u.decode(b'{"file":"a","file":"b"}')
    def fail(*args, **kwargs):
        raise TimeoutError
    monkeypatch.setattr(u.urllib.request.OpenerDirector, "open", fail)
    with pytest.raises(u.UpdateError, match="update.unavailable"):
        u.discover("agent", "agent-v0.1.2")


def test_no_background_or_forced_upgrade(host, monkeypatch, tmp_path, feed):
    monkeypatch.setattr(host, "ROOT", tmp_path)
    feed("server-v0.1.3-rc1")
    def docker(*cmd, **kw):
        assert cmd == ("inspect","abc")
        return json.dumps([{"State":{"Running":True},
                            "Config":{"Image":"officebridge-server:0.1.2-rc1"}}])
    for answers in ([""], ["r", "n"]):
        monkeypatch.setattr("builtins.input", lambda *_:answers.pop(0))
        host.operate("upgrade", docker, {}, tmp_path, tmp_path, ["abc"])
        assert not answers and not list(tmp_path.iterdir())
