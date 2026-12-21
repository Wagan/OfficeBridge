# Author: Vagan Sarukhanov
# Company: Magnetoring LLC (Armenia)
# Email: vagan@magnetoring.am
# Date: 17.12.2026
import hashlib
import json
import os
import time

import httpx
import pytest

from agent import office_sync as sync
from agent import windows
from agent.office_sync import Agent, SyncError


@pytest.fixture
def pair(tmp_path, service, admin):
    url, _, _, db = service
    token = admin.post("/api/token").json()["token"]
    folder = tmp_path / "share"
    folder.mkdir()
    profile = tmp_path / "profile"
    profile.mkdir()
    params = (url, token, folder, profile/"state.json", str(db.parent/"localhost.crt"))
    return Agent(*params, log=lambda _:None), admin


def entries(c):
    data = c.get("/api/state").json()
    c.headers["X-Revision"] = str(data["revision"])
    return {e["name"]:e for e in data["entries"] if not e["trash"]}


def change(c, op, **args):
    entries(c)
    c.post("/api/" + op, json=args).raise_for_status()


def send(c, name, content, parent=0, replace=0):
    entries(c)
    c.post("/api/upload", params={"parent":parent,"replace":replace}, content=content,
           headers={"X-Name":sync.quote(name), "X-SHA256":hashlib.sha256(content).hexdigest()}).raise_for_status()


def test_bidirectional_and_restart(pair, service):
    a,c = pair
    folder = a.root/"Офис"
    folder.mkdir()
    (folder/"Вложенная").mkdir()
    file = folder/"данные.txt"
    file.write_bytes(b"abc")
    (a.root/"empty").touch()
    change(c,"mkdir", name="web")
    send(c,"файл", b"from server",entries(c)["web"]["id"])
    a.cycle()
    rows = entries(c)
    assert rows["empty"]["size"] == 0
    assert rows["Вложенная"]["parent"] == rows["Офис"]["id"]
    key = rows["данные.txt"]["id"]
    assert c.get(f"/api/file/{key}").content == b"abc"
    assert (a.root/"web"/"файл").read_bytes() == b"from server"
    assert c.get("/api/state").json()["seen"]
    assert a.token not in a.state.read_text(encoding="utf-8")
    a = Agent(a.url,a.token,a.root,a.state, str(service[3].parent/"localhost.crt"))
    file.write_bytes(b"changed")
    a.cycle()
    assert c.get(f"/api/file/{key}").content == b"changed"
    send(c,"данные.txt",b"remote",rows["Офис"]["id"],key)
    a.cycle()
    assert file.read_bytes() == b"remote"
    before = c.get("/api/state").json()["revision"]
    a.cycle()
    assert c.get("/api/state").json()["revision"] == before


def test_conflict_and_replay(pair):
    a,c = pair
    file = a.root/"a.txt"
    file.write_bytes(b"v1")
    a.cycle()
    send(c,"a.txt", b"server",replace=entries(c)["a.txt"]["id"])
    file.write_bytes(b"local")
    a.cycle()
    a.cycle()
    assert {p.read_bytes() for p in a.root.glob("*.txt")} == {b"local",b"server"}
    rows = entries(c)
    assert len(rows) == 2
    for name,row in rows.items():
        expected = b"server" if name == "a.txt" else b"local"
        remote = c.get(f"/api/file/{row['id']}")
        remote.raise_for_status()
        assert remote.content == (a.root / name).read_bytes() == expected
        assert (sync.fingerprint(a.root / name) == hashlib.sha256(remote.content).hexdigest()
                == row["sha"] == remote.headers["X-SHA256"] == hashlib.sha256(expected).hexdigest())


def test_quota_conflict_keeps_both(pair):
    a,c = pair
    (a.root/"a").write_bytes(b"x"*600)
    send(c,"a",b"y"*600)
    with pytest.raises(httpx.HTTPStatusError) as error:
        a.cycle()
    assert error.value.response.status_code == 413
    assert (a.root/"a").read_bytes() == b"x"*600
    assert c.get("/api/file/" + str(entries(c)["a"]["id"])).content == b"y"*600


def test_delete_and_edit(pair):
    a,c = pair
    p = a.root/"doc"
    p.write_bytes(b"old")
    a.cycle()
    change(c,"trash",id=entries(c)["doc"]["id"])
    p.write_bytes(b"edit")
    a.cycle()
    assert p.read_bytes() == b"edit"
    assert any(e["trash"] for e in c.get("/api/state").json()["entries"])
    p.unlink()
    send(c,"doc",b"web",replace=entries(c)["doc"]["id"])
    a.cycle()
    assert p.read_bytes() == b"web"
    assert next((a.meta/"Корзина").rglob("doc")).read_bytes() == b"edit"


def test_rename_and_trash(pair):
    a,c = pair
    d = a.root/"tree"
    d.mkdir()
    (d/"file").write_bytes(b"keep")
    a.cycle()
    rows = entries(c)
    change(c,"rename",id=rows["tree"]["id"],name="folder")
    a.cycle()
    assert (a.root/"folder"/"file").read_bytes() == b"keep"
    (a.root/"folder"/"file").rename(a.root/"folder"/"other")
    a.cycle()
    assert entries(c)["other"]["id"] == rows["file"]["id"]
    change(c,"trash",id=rows["tree"]["id"])
    a.cycle()
    assert not (a.root/"folder").exists()
    assert next((a.meta/"Корзина").rglob("other")).read_bytes() == b"keep"
    change(c,"restore",id=rows["tree"]["id"])
    a.cycle()
    (a.root/"folder"/"other").unlink()
    (a.root/"folder").rmdir()
    a.cycle()
    assert not entries(c)
    assert c.get("/api/state").json()["entries"][0]["trash"]


@pytest.mark.parametrize("damage", ["gone","corrupt","root","replaced","partial"])
def test_no_unsafe_deletion(pair,damage,monkeypatch):
    a,c = pair
    p = a.root/"keep"
    p.write_bytes(b"keep")
    a.cycle()
    p.unlink()
    if damage == "gone":
        a.state.unlink()
    elif damage == "corrupt":
        a.state.write_bytes(b"{")
    elif damage in ("root","replaced"):
        a.root.rename(a.root.with_name("away"))
        if damage == "replaced":
            a.root.mkdir()
    else:
        def denied(path):
            raise PermissionError
        monkeypatch.setattr(sync.os,"scandir",denied)
    if damage in ("gone","corrupt"):
        a.cycle()
        assert p.read_bytes() == b"keep"
    else:
        with pytest.raises((OSError,SyncError)) as error:
            a.cycle()
        if damage == "root":
            from agent.desktop import error_text
            assert "Локальная папка недоступна" in error_text(error.value, "ru")
    assert "keep" in entries(c)


def test_wrong_tls_and_revocation(pair):
    from agent.desktop import error_text
    a,c = pair
    with pytest.raises(httpx.ConnectError) as failed:
        Agent(a.url,a.token,a.root,a.state).cycle()
    assert "Сертификат HTTPS" in error_text(failed.value, "ru")
    change(c,"revoke")
    with pytest.raises(httpx.HTTPStatusError) as err:
        a.cycle()
    assert err.value.response.status_code == 401
    with pytest.raises(SyncError):
        Agent("http://localhost",a.token,a.root,a.state)


@pytest.mark.parametrize("name", ["..","C:abc","a/b","a\\b","NUL.txt",".officebridge","file:stream"])
def test_names(name):
    with pytest.raises(SyncError):
        sync.valid(name)


def test_links(pair):
    a,c = pair
    source = a.root.parent / "outside"
    source.write_bytes(b"outside")
    (a.root/"link").hardlink_to(source)
    with pytest.raises(SyncError):
        a.cycle()
    assert not entries(c)


def test_dpapi_and_lock(tmp_path):
    token = os.urandom(24).hex()
    encrypted = windows.encode(token,"https://localhost")
    assert token not in encrypted
    assert windows.decode(encrypted,"https://localhost") == token
    with pytest.raises(OSError):
        windows.decode(encrypted,"https://example.invalid")
    with windows.lock(tmp_path):
        with pytest.raises(OSError):
            windows.lock(tmp_path)


def test_directory_rename_and_new_child(pair):
    a,c = pair
    folder = a.root/"old"
    folder.mkdir()
    (folder/"item").write_bytes(b"one")
    a.cycle()
    key = entries(c)["old"]["id"]
    folder.rename(a.root/"new")
    a.cycle()
    assert entries(c)["new"]["id"] == key
    change(c,"trash",id=key)
    (a.root/"new"/"added").write_bytes(b"local")
    a.cycle()
    assert "added" in entries(c)
    assert (a.root/"new"/"added").read_bytes() == b"local"


def test_file_folder_collision(pair):
    a,c = pair
    send(c,"same",b"remote")
    (a.root/"same").mkdir()
    (a.root/"same"/"nested").touch()
    a.cycle()
    assert (a.root/"same").read_bytes() == b"remote"
    assert "nested" in entries(c)


def test_missing_marker_prevents_delete(pair):
    a,c = pair
    (a.root/"keep").write_bytes(b"keep")
    a.cycle()
    (a.root/"keep").unlink()
    a.meta.rename(a.root.parent/"old-meta")
    a.cycle()
    assert (a.root/"keep").read_bytes() == b"keep"
    assert "keep" in entries(c)


def test_conflict_after_lost_reply(pair,monkeypatch):
    a,c = pair
    (a.root/"conflict.txt").write_bytes(b"local")
    send(c,"conflict.txt",b"remote")
    original = a.upload
    def offline(*args):
        original(*args)
        raise httpx.ReadError("synthetic response loss")
    with monkeypatch.context() as m:
        m.setattr(a,"upload",offline)
        with pytest.raises(httpx.ReadError):
            a.cycle()
    a.cycle()
    assert len(entries(c)) == 2
    assert {p.read_bytes() for p in a.root.glob("*.txt")} == {b"local",b"remote"}


def test_lost_state_during_scan(pair,monkeypatch):
    a,c = pair
    (a.root/"doc").touch()
    a.cycle()
    (a.root/"doc").unlink()
    real = sync.scan
    def loss(folder,nodes=None):
        data = real(folder,nodes)
        if nodes is None:
            a.state.unlink()
        return data
    monkeypatch.setattr(sync,"scan",loss)
    with pytest.raises(OSError):
        a.cycle()
    assert "doc" in entries(c)


def test_download_failure_keeps_original(pair,monkeypatch):
    a,c = pair
    path = a.root/"data"
    path.write_bytes(b"old")
    a.cycle()
    send(c,"data",b"new",replace=entries(c)["data"]["id"])
    state = a.state.read_bytes()
    chunks = httpx.Response.iter_bytes
    def corrupt(response,*args,**kwargs):
        if "x-sha256" in response.headers:
            yield b"bad"
        else:
            yield from chunks(response,*args,**kwargs)
    with monkeypatch.context() as m:
        m.setattr(httpx.Response,"iter_bytes",corrupt)
        with pytest.raises(SyncError):
            a.cycle()
    assert path.read_bytes() == b"old"
    assert state == a.state.read_bytes()
    a.cycle()
    assert path.read_bytes() == b"new"


def test_stream_retry(large_service,tmp_path,monkeypatch):
    url,ctx,password,db = large_service
    with httpx.Client(base_url=url,verify=ctx,trust_env=False,
                      headers={"X-OfficeBridge":"1"}) as c:
        c.post("/api/login",json={"login":"admin","password":password}).raise_for_status()
        token = c.post("/api/token").json()["token"]
        root = tmp_path/"folder"
        root.mkdir()
        state = tmp_path/"settings"/"state.json"
        state.parent.mkdir()
        agent = Agent(url,token,root,state,str(db.parent/"localhost.crt"))
        path = root/"test.bin"
        with path.open("wb") as file:
            for _ in range(12):
                file.write(os.urandom(sync.BLOCK))
        expected = sync.fingerprint(path)
        # Interrupt a real HTTPS request after the first block.
        source = httpx.Client.send
        def fail(client,req,**kw):
            if req.url.path == "/api/upload":
                stream = req.stream
                class Partial(httpx.SyncByteStream):
                    def __iter__(self):
                        yield next(iter(stream))
                        raise httpx.WriteError("synthetic disconnect")
                req.stream = Partial()
            return source(client,req,**kw)
        with monkeypatch.context() as m:
            m.setattr(httpx.Client,"send",fail)
            with pytest.raises(httpx.WriteError):
                agent.cycle()
        assert "test.bin" not in entries(c)
        agent.cycle()
        assert entries(c)["test.bin"]["sha"] == expected
        path.unlink()
        state.unlink()
        agent.cycle()
        assert sync.fingerprint(path) == expected
        entries(c)
        c.post("/api/trash",json={"id":entries(c)["test.bin"]["id"]}).raise_for_status()


def test_autostart_mock(monkeypatch):
    import contextlib
    data = {}
    registry = windows.winreg
    monkeypatch.setattr(registry,"OpenKey",lambda *a:contextlib.nullcontext("fake"))
    def query(*args):
        if "value" not in data:
            raise FileNotFoundError
        return data["value"],1
    monkeypatch.setattr(registry,"QueryValueEx",query)
    monkeypatch.setattr(registry,"SetValueEx",lambda *args:data.update(value=args[-1]))
    monkeypatch.setattr(registry,"DeleteValue",lambda *args:data.clear())
    assert not windows.autostart()
    windows.autostart(True)
    assert windows.autostart() and data["value"].endswith("--auto")
    windows.autostart(False)
    assert not data


def test_window_loop(pair,service,monkeypatch):
    from agent import desktop
    a,c = pair
    home = a.state.parent
    errors = []
    monkeypatch.setattr(windows,"autostart",lambda: False)
    monkeypatch.setattr(desktop.messagebox,"askokcancel",lambda *args:True)
    monkeypatch.setattr(desktop.messagebox,"showerror",lambda *args:errors.append(args[0]))
    root = desktop.tk.Tk()
    root.withdraw()
    # The initial test launcher profile has no secret.
    (home/"settings.json").write_text(json.dumps(dict(language="ru",url=a.url,folder=str(a.root),
        cert=str(service[3].parent/"localhost.crt"),interval=10)),encoding="utf-8")
    ui = desktop.Window(root,home)
    def wait(predicate):
        deadline = time.monotonic()+10
        while not predicate() and time.monotonic()<deadline:
            root.update()
            time.sleep(.025)
        assert predicate()
    try:
        assert ui.inputs["interval"].get() == "10"
        initial = ui.journal.get("1.0","end")
        assert "Введите токен" in initial and "Токен сохранён" not in initial
        assert ui.save() is None and errors == ["Настройки"]
        errors.clear()
        for field,value in dict(url=a.url,cert=str(service[3].parent/"localhost.crt"),
                                folder=str(a.root),token=a.token,interval="1").items():
            ui.inputs[field].delete(0,"end")
            ui.inputs[field].insert(0,value)
        calls = []
        method = Agent.cycle
        def fail_twice(agent):
            calls.append(1)
            if len(calls) <= 2:
                raise httpx.ConnectError("synthetic network outage")
            return method(agent)
        monkeypatch.setattr(Agent,"cycle",fail_twice)
        ui.start()
        assert not errors
        wait(lambda:"Синхронизировано" in ui.status.get())
        assert len(calls) >= 3 and "—" not in ui.last.get()
        log = ui.journal.get("1.0","end")
        assert a.token not in log
        assert log.count("Не удалось подключиться") == 1
        assert log.count("Связь восстановлена. Синхронизация успешно возобновлена.") == 1
        cfg = (home/"settings.json").read_text(encoding="utf-8")
        assert a.token not in cfg
        assert windows.decode(json.loads(cfg)["secret"],a.url) == a.token
        # Exercise the live worker between successful cycles without changing its schedule.
        worker = ui.worker
        settings = json.loads(cfg)
        state_bytes = a.state.read_bytes()
        for code in ("hy", "en", "ru"):
            ui.selector.current(ui.codes.index(code))
            ui.switch()
            assert ui.worker is worker and worker.is_alive() and not ui.stop.is_set()
            assert json.loads((home/"settings.json").read_bytes()) == dict(settings, language=code)
            assert a.state.read_bytes() == state_bytes
        ui.pause()
        wait(lambda: ui.worker is None)
        assert "Приостановлено" in ui.status.get()
        ui.start()
        wait(lambda:"Синхронизировано" in ui.status.get())
        assert ui.journal.get("1.0","end").count("Связь восстановлена.") == 1
    finally:
        ui.stop.set()
        if ui.worker:
            ui.worker.join(10)
        root.destroy()
