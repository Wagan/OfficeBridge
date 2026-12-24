# Author: Vagan Sarukhanov
# Company: Magnetoring LLC (Armenia)
# Email: vagan@magnetoring.am
# Date: 21.12.2026
"""Service modes, offline maintenance and internal Linux release validation."""
import gzip
import importlib.util
import io
import json
import os
from pathlib import Path
import secrets
import sys
import tarfile
from types import SimpleNamespace

import pytest

from server import __main__ as launcher, store
from stage3_lab import Lab, MIB, PROJECT, client, sha, state, upload, verify

FILES = PROJECT / "packaging/server"
SPEC = importlib.util.spec_from_file_location("ob_maintenance", FILES / "manage.py")
ops = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(ops)


@pytest.fixture
def initialized(tmp_path, monkeypatch):
    lab = Lab(tmp_path)
    lab.data = tmp_path / "mount"
    lab.data.mkdir()
    lab.db = lab.data / "officebridge.db"
    lab.cert = lab.data / "localhost.crt"
    lab.instance = secrets.token_hex(16)
    monkeypatch.setenv("OFFICEBRIDGE_DATA", str(lab.data))
    monkeypatch.setenv("OFFICEBRIDGE_INSTANCE", lab.instance)
    with monkeypatch.context() as patch:
        patch.setattr(sys, "stdin", SimpleNamespace(isatty=lambda: True))
        patch.setattr("builtins.input", lambda _: "admin")
        patch.setattr(launcher.getpass, "getpass", lambda _: lab.password)
        patch.setattr(launcher.uvicorn, "run", lambda *a, **k: pytest.fail("Listener during init"))
        launcher.main("--init")
    assert (lab.data / "instance").read_text() == lab.instance
    if os.name == "posix":
        for item in lab.data.rglob("*"):
            assert not item.stat().st_mode & 0o077
    with store.transaction(lab.db) as db:
        row, = db.execute("SELECT * FROM users")
        assert row["admin"] and store.matches(lab.password, row["password"])
        assert db.execute("PRAGMA user_version").fetchone()[0] == 2
    try:
        yield lab
    finally:
        lab.stop()


@pytest.mark.parametrize("damage", ["empty", "wrong_id", "key", "certificate", "database", "schema",
                                    "admin", "objects", "duplicate_init"])
def test_strict_startup(initialized, damage, monkeypatch):
    lab = initialized
    mode = "--serve"
    if damage == "empty":
        folder = lab.data.parent / "empty"
        folder.mkdir()
        monkeypatch.setenv("OFFICEBRIDGE_DATA", str(folder))
    elif damage == "wrong_id":
        monkeypatch.setenv("OFFICEBRIDGE_INSTANCE", secrets.token_hex(16))
    elif damage == "schema":
        with store.transaction(lab.db) as db:
            db.execute("PRAGMA user_version=9")
    elif damage == "admin":
        with store.transaction(lab.db) as db:
            db.execute("UPDATE users SET active=0")
    elif damage == "duplicate_init":
        mode = "--init"
        monkeypatch.setattr(sys, "stdin", SimpleNamespace(isatty=lambda: True))
    else:
        item = {"key": lab.data / "localhost.key", "certificate": lab.cert,
                "database": lab.db, "objects": lab.data / "objects"}[damage]
        item.rename(lab.home / "retained")
    before = ops.manifest(lab.data)
    monkeypatch.setattr("builtins.input", lambda _: pytest.fail("Prompt on restart"))
    monkeypatch.setattr(launcher.uvicorn, "run", lambda *a, **k: pytest.fail("Unsafe startup"))
    with pytest.raises((SystemExit, OSError)):
        launcher.main(mode)
    assert ops.manifest(lab.data) == before
    if damage == "empty":
        assert not (folder / "officebridge.db").exists()


def test_noninteractive_init(tmp_path, monkeypatch):
    monkeypatch.setenv("OFFICEBRIDGE_DATA", str(tmp_path))
    monkeypatch.setenv("OFFICEBRIDGE_INSTANCE", secrets.token_hex(16))
    monkeypatch.setattr(sys, "stdin", SimpleNamespace(isatty=lambda: False))
    with pytest.raises(SystemExit):
        launcher.main("--init")
    assert not (tmp_path / "officebridge.db").exists()


def test_service_restart_backup_and_agent(initialized, tmp_path):
    lab = initialized
    lab.limit, lab.quota = 128, 10240
    cmd = ["-m", "server", "--serve"]
    lab.start(cmd)
    c = lab.login()
    assert state(c)["quota"] == 10240*MIB and state(c)["max_file"] == 128*MIB
    lab.token = c.post("/api/token").raise_for_status().json()["token"]
    a = lab.agent()
    (lab.root / "agent").write_bytes(b"from-agent")
    a.cycle()
    state(c)
    upload(c, "trash", b"recover").raise_for_status()
    key = next(x["id"] for x in state(c)["entries"] if x["name"] == "trash")
    c.post("/api/trash", json={"id": key}).raise_for_status()
    revision = state(c)["revision"]
    lab.stop()
    (lab.data / "quarantine" / "item").write_bytes(b"held")
    settings, backups = tmp_path / "etc", tmp_path / "backups"
    settings.mkdir()
    backups.mkdir()
    (settings / "server.env").write_text("OFFICEBRIDGE_INSTANCE=" + lab.instance)
    before = ops.manifest(lab.data)
    dest = ops.backup(lab.data, settings, backups, lab.instance)
    assert ops.manifest(dest / "data") == before == ops.manifest(lab.data)
    assert ops.manifest(dest / "config") == ops.manifest(settings)
    assert (dest / "data/quarantine/item").read_bytes() == b"held"
    lab.start(cmd)
    c = lab.login()
    assert state(c)["revision"] == revision
    assert state(c)["used"] == len(b"from-agentrecoverheld")
    c.post("/api/restore", json={"id": key}).raise_for_status()
    a.cycle()
    verify(c, a, {"agent": b"from-agent", "trash": b"recover"})
    lab.stop()
    next((dest / "data/objects").iterdir()).write_bytes(b"damage")
    with pytest.raises(SystemExit):
        ops.verify_data(dest / "data", lab.instance)


def test_compatibility_contract(tmp_path):
    with Lab(tmp_path) as lab, client(lab.url, lab.cert) as guest:
        path = "/api/compatibility"
        assert guest.get(path).status_code == 401
        before = state(lab.admin)
        regular = lab.login("alpha")
        guest.headers["Authorization"] = "Bearer " + lab.token
        for c in (lab.admin, regular, guest):
            response = c.get(path).raise_for_status()
            assert response.headers["cache-control"] == "no-store"
            assert response.json() == {"server_version":"0.2.1", "api_min":1,
                                       "api_max":1, "schema_version":2}
        after = state(lab.admin)
        assert [before[k] for k in ("revision", "seen", "entries")] == [
            after[k] for k in ("revision", "seen", "entries")]
        lab.admin.post("/api/token").raise_for_status()
        assert guest.get(path).status_code == 401


def test_source_defaults(tmp_path, monkeypatch):
    lab = Lab(tmp_path)
    monkeypatch.setenv("OFFICEBRIDGE_DATA", str(lab.data))
    for name in ("OFFICEBRIDGE_QUOTA_MB", "OFFICEBRIDGE_FILE_MB"):
        monkeypatch.delenv(name, raising=False)
    seen = []
    monkeypatch.setattr(launcher, "application", lambda *args: seen.append(args))
    monkeypatch.setattr(launcher.uvicorn, "run", lambda *a, **kw: None)
    launcher.main()
    assert seen == [(lab.db, 512*MIB, 32*MIB)]


@pytest.mark.parametrize("separate", [False, True])
def test_capacity(tmp_path, monkeypatch, separate):
    env = tmp_path / "server.env"
    env.write_text((FILES / "env.example").read_text().replace("INSTANCE=", "INSTANCE="+secrets.token_hex(16)))
    values = ops.config(env)
    assert values["OFFICEBRIDGE_FILE_MB"] == "128" and values["OFFICEBRIDGE_QUOTA_MB"] == "5120"
    paths = [tmp_path / n for n in ("data", "backup", "images", "config")]
    for path in paths:
        path.mkdir()
    data, backups, images, settings = paths
    (data / "quarantine").mkdir()
    (data / "quarantine/held").write_bytes(bytes(MIB))
    original = ops.manifest(data)
    if separate:
        # Simulate another filesystem without mounting or filling a volume.
        monkeypatch.setattr(ops, "device", lambda p: int(p == backups))
    free = {p: 32*1024*MIB for p in paths}
    monkeypatch.setattr(ops.shutil, "disk_usage", lambda p: SimpleNamespace(free=free[p]))
    ops.capacity(values, *paths, 128*MIB)
    if separate:
        free[backups] = 1026*MIB
    else:
        # Fits the data allocation alone, insufficient when image scratch is included.
        free.update({p: (int(values["OFFICEBRIDGE_QUOTA_MB"]) + 1360)*MIB for p in paths})
    with pytest.raises(SystemExit, match="Insufficient"):
        ops.capacity(values, *paths, 128*MIB)
    assert ops.manifest(data) == original and not list(backups.iterdir())


@pytest.mark.parametrize("platform,mode", [("nt", None), ("posix", "--init"), ("posix", "--serve")])
def test_private_mask_precedes_storage(tmp_path, monkeypatch, platform, mode):
    events = []
    env = {"OFFICEBRIDGE_DATA":str(tmp_path), "OFFICEBRIDGE_INSTANCE":"a"*32}
    monkeypatch.setattr(launcher, "os", SimpleNamespace(
        name=platform, environ=env, getenv=env.get,
        umask=lambda mask: events.append(mask)))

    def first_access(directory):
        assert directory == tmp_path
        assert events == ([0o077] if platform == "posix" else [])
        raise RuntimeError("first access")

    monkeypatch.setattr(launcher.objects, "exclusive", first_access)
    with pytest.raises(RuntimeError, match="first access"):
        launcher.main(mode)


def test_source_start(tmp_path, monkeypatch):
    directory = tmp_path / "source"
    monkeypatch.setenv("OFFICEBRIDGE_DATA", str(directory))
    monkeypatch.setenv("OFFICEBRIDGE_PORT", "18443")
    monkeypatch.setattr("builtins.input", lambda _: "admin")
    password = secrets.token_hex(16)
    monkeypatch.setattr(launcher.getpass, "getpass", lambda _: password)
    starts = []
    monkeypatch.setattr(launcher.uvicorn, "run", lambda app, **kw: starts.append(kw))
    launcher.main()
    assert len(starts) == 1 and starts[0]["host"] == "127.0.0.1" and starts[0]["port"] == 18443
    for name in ("officebridge.db", "localhost.key", "server.lock", "localhost.crt"):
        path = directory / name
        assert path.is_file()
        if os.name == "posix":
            assert not path.stat().st_mode & 0o077


def fake_archive(path, fault):
    """Tiny synthetic descriptors and data only. Never invoke Docker."""
    def pack(files):
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w") as tar:
            for name, content in files.items():
                member = tarfile.TarInfo(name)
                member.size = len(content)
                tar.addfile(member, io.BytesIO(content))
        return buf.getvalue()

    def encode(item):
        return json.dumps(item).encode()

    files = {"oci-layout":encode({"imageLayoutVersion":"1.0.0"})}

    def blob(data, media):
        key = sha(data)
        files["blobs/sha256/"+key] = data
        return dict(digest="sha256:"+key, size=len(data), mediaType=ops.OCI+media)

    version = ops.VERSION
    component = dict(version=version, api_min=2 if fault == "api" else 1, api_max=2)
    raw = pack({"app/packaging/release/components.json":encode({"server":component})})
    layer = blob(gzip.compress(raw), "layer.v1.tar+gzip")
    diff = "sha256:"+sha(raw if fault != "diff" else b"other")
    settings = dict(User="10001:10001", Cmd=["--serve"], Entrypoint=["python","-B","-u","-m","server"],
                    Labels={"org.opencontainers.image.version":version,
                            "am.magnetoring.officebridge.build":"other" if fault == "build" else ops.BUILD})
    cfg = blob(encode(dict(os="linux", architecture="amd64", config=settings,
                           rootfs=dict(type="layers", diff_ids=[diff]))), "config.v1+json")
    manifest = blob(encode(dict(schemaVersion=2, mediaType=ops.OCI+"manifest.v1+json",
                                config=cfg, layers=[layer])), "manifest.v1+json")
    manifest["annotations"] = {"org.opencontainers.image.ref.name":ops.TAG,
                               "io.containerd.image.name":"docker.io/library/"+ops.TAG}
    manifest["platform"] = dict(os="linux", architecture="amd64")
    files["index.json"] = encode(dict(schemaVersion=2, mediaType=ops.OCI+"index.v1+json", manifests=[manifest]))
    files["manifest.json"] = encode([dict(Config="blobs/sha256/"+cfg["digest"][7:],
                                         RepoTags=["other" if fault == "tag" else ops.TAG],
                                         Layers=["blobs/sha256/"+layer["digest"][7:]])])
    for kind, desc in (("config", cfg), ("manifest", manifest), ("layer", layer)):
        if fault == kind:
            key = "blobs/sha256/"+desc["digest"][7:]
            files[key] = b"!"+files[key][1:]
    (path/"image.tar").write_bytes(pack(files))
    (path/"image.id").write_text("wrong" if fault == "expected" else cfg["digest"])
    return manifest["digest"], cfg["digest"], [diff]


@pytest.mark.parametrize("action", ["update", "rollback"])
@pytest.mark.parametrize("case", ["manifest_id", "config_id", "unrelated", "descriptor", "rootfs",
                                  "schema", "api", "tag", "expected", "config", "manifest", "layer",
                                  "diff", "platform", "compose", "retag", "build", "upgrade_v1"])
def test_transition(tmp_path, monkeypatch, case, action):
    monkeypatch.chdir(tmp_path)
    manifest, config, layers = fake_archive(tmp_path, case)
    events = []
    (tmp_path/"instance").write_text("lab")
    (tmp_path/"server.lock").touch()
    with ops.closing(ops.sqlite3.connect("officebridge.db")) as db:
        version = {"schema": 9, "upgrade_v1": 1}.get(case, 2)
        db.execute(f"PRAGMA user_version={version}")

    def docker(*cmd, **kwargs):
        events.append(cmd[1])
        if cmd[1] == "inspect":
            item = dict(Id=manifest, Os="linux", Architecture="amd64", RootFS={"Layers":layers})
            if case == "config_id":
                item["Id"] = config
            else:
                item["Descriptor"] = {"digest":"wrong" if case == "descriptor" else manifest}
            if case == "unrelated" or (case == "retag" and "backup" in events):
                item["Id"] = "sha256:"+"0"*64
            if case == "rootfs":
                item["RootFS"]["Layers"] = []
            if case == "platform":
                item["Architecture"] = "arm64"
            return json.dumps([item])

    def compose(*cmd, **kwargs):
        events.append(cmd[0])
        if cmd[0] == "run":
            assert cmd[-1] == "--migrate"
            with ops.closing(ops.sqlite3.connect("officebridge.db")) as db:
                db.execute("PRAGMA user_version=2")
        return json.dumps({"services":{"server":dict(image="other" if case == "compose" else ops.TAG,
                                                     platform="linux/amd64", pull_policy="never")}})

    monkeypatch.setitem(sys.modules, "fcntl", SimpleNamespace(LOCK_EX=2, LOCK_NB=4, flock=lambda *a: None))
    monkeypatch.setattr(ops, "backup", lambda *a: events.append("backup"))
    args = action, docker, compose, tmp_path, "lab", None, None
    if case == "upgrade_v1" and action == "update":
        monkeypatch.setattr(ops, "verify_data", lambda *a: events.append("verified"))
        ops.prepare_transition(*args)
        assert events == ["config", "load", "inspect", "stop", "backup", "inspect", "run", "verified"]
    elif case in ("manifest_id", "config_id"):
        ops.prepare_transition(*args)
        assert events == ["config", "load", "inspect", "stop", "backup", "inspect"]
    else:
        with pytest.raises(SystemExit):
            ops.prepare_transition(*args)
        if case == "retag":
            assert events[-2:] == ["backup", "inspect"]
        else:
            assert "stop" not in events and "backup" not in events
            if case not in ("unrelated", "descriptor", "rootfs", "platform"):
                assert "load" not in events


@pytest.mark.skipif(os.getenv("OB_CHECK_SERVER_PACKAGE") != "1", reason="Build the server archive first")
@pytest.mark.parametrize("suffix", ["", "-rc2", "-rc3"])
def test_image(tmp_path, monkeypatch, suffix):
    base = f"OfficeBridge-Server-0.1.0{suffix}-linux-amd64"
    file = PROJECT / "dist/release" / (base + ".tar.gz")
    historical = {
        "": "bcf7d8fdc9255bed9edf6c19793b11ae57dd2a2a4bc6d66f2065738500cfe982",
        "-rc2": "1ec51b74b950b0c9c0cb9a6e33a847a208685cdc6536ef5e11440db0a693979a",
    }
    # Immutable 0.1.0 releases must match their own sources, not the next server.
    historical["-rc3"] = "002ecd21d8b1dc3d70faa87b6b8c95222eea2cf2e80fc5c7eab3fad43270e07c"
    assert ops.digest(file) == historical[suffix]
    monkeypatch.setattr(ops, "VERSION", "0.1.0")
    monkeypatch.setattr(ops, "TAG", "officebridge-server:0.1.0" + suffix)
    monkeypatch.setattr(ops, "BUILD", suffix[1:] or None)
    pins = {
        "locales/en.json": "4abcf1a39507a104e3cff02338643cb61c51d4297af92cf5f26b248af2c0a780",
        "locales/ru.json": "f68d3426ed62b31b4a4911ffa1e7491c0ddb79eab0824bdb98d7e2ee40a432a2",
        "locales/hy.json": "4061a48da09c9b91dee9f51929e91cb8990ff988c00d7218e5e482b8c96d0c4a",
        "server/__main__.py": "5436c3c76ad3ea6774a7eee931c4d45aaa5ebdeae4bb9468d4fcde9a2f38c102",
        "server/app.py": "15e83e0e6456932de457d43ff59707f96cef0291e82c2245b8a81056b7415c17",
        "web/index.html": "6c4048298d56808776953a4c2705615596232bd8103504478cef3c23f067ca09",
        "packaging/release/components.json": "9578459af7e4d4e3bb1170c3340a93ccaafc5602a5b7041c34ba35ffb389797e",
        "officebridge_i18n.py": "f9663cd1feb8ddd70464834008205dbe907e491fed1e152a7e6384d69b198410",
        "LICENSE": "cfc7749b96f63bd31c3c42b5c471bf756814053e847c10f3eb003417bc523d30",
        "packaging/server/manage.py": "0ec122d4b66109b881f575f9d90e5ee801f433168895ba9f66a8b6aa84fc01e6",
        "packaging/server/manage.sh": "b3e9d04a4de329d72fb0434a88dbf93dda697ec3a1815933004c16dfaec40ef5",
        "packaging/server/compose.yaml": "32b8110ca19b8824d36d814d610b154ecfb0158f0eb88a51ced8da680742f43f",
        "packaging/server/env.example": "a9b48f8561be32427b04643bf8371d7e7c3d215042580d8803eb61564fe4d34f",
    }
    assert Path(str(file)+".sha256").read_text().split() == [ops.digest(file), file.name]
    with tarfile.open(file) as package:
        parts = {Path(p.name).name: package.extractfile(p).read() for p in package}
        assert len(parts) == len(package.getmembers())
        assert all(p.isfile() and p.name == base + "/" + Path(p.name).name
                   for p in package)
    assert f"    image: {ops.TAG}" in parts["compose.yaml"].decode().splitlines()
    if suffix:
        assert b"OFFICEBRIDGE_QUOTA_MB=5120" in parts["env.example"].splitlines()
        assert b"OFFICEBRIDGE_FILE_MB=128" in parts["env.example"].splitlines()
    if suffix == "-rc3":
        for name in ("manage.py", "manage.sh", "compose.yaml", "env.example"):
            assert sha(parts[name]) == pins["packaging/server/" + name]
    for line in parts["SHA256SUMS"].decode().splitlines():
        checksum, name = line.split()
        assert sha(parts[name]) == checksum
    archive = tmp_path / "image.tar"
    archive.write_bytes(parts["image.tar"])
    if suffix != "-rc3":
        with monkeypatch.context() as patch:
            patch.setattr(ops, "TAG", "officebridge-server:0.1.0-rc3")
            patch.setattr(ops, "BUILD", "rc3")
            with pytest.raises(SystemExit, match="tag"):
                ops.image_identity(archive, parts["image.id"].decode().strip())
    identity = ops.image_identity(archive, parts["image.id"].decode().strip())
    with tarfile.open(fileobj=io.BytesIO(parts["image.tar"])) as img:
        def read(name):
            return img.extractfile(name).read()
        def blob(desc):
            key = desc["digest"].split(":")[1]
            data = read("blobs/sha256/"+key)
            assert sha(data) == key and len(data) == desc["size"]
            return data
        index = json.loads(read("index.json"))
        manifest = json.loads(blob(index["manifests"][0]))
        config = json.loads(blob(manifest["config"]))
        assert config["config"]["Labels"]["org.opencontainers.image.version"] == "0.1.0"
        if suffix:
            assert config["config"]["Labels"]["am.magnetoring.officebridge.build"] == suffix[1:]
            assert identity[0] != "sha256:a742c1eb6f33ac58eb1e0e0584528ca27eed663c9ade022b96db8057b1d25609"
            assert identity[1] != "sha256:a491fb273ef5bc14dc31926e7f645b14dd41a466b6b83a29780cffdae105a6d1"
        assert identity == (index["manifests"][0]["digest"], manifest["config"]["digest"],
                            config["rootfs"]["diff_ids"])
        assert config["architecture"] == "amd64" and config["os"] == "linux"
        assert config["config"]["User"] == "10001:10001"
        assert config["config"]["Cmd"] == ["--serve"]
        assert manifest["config"]["digest"] == parts["image.id"].decode().strip()
        assert json.loads(read("manifest.json"))[0]["RepoTags"] == [ops.TAG]
        for layer, key in zip(manifest["layers"], config["rootfs"]["diff_ids"], strict=True):
            raw = gzip.decompress(blob(layer))
            assert "sha256:"+sha(raw) == key
        with tarfile.open(fileobj=io.BytesIO(raw)) as app:
            names = set(app.getnames())
            if suffix == "-rc3":
                assert sha(app.extractfile("app/server/app.py").read()) == pins["server/app.py"]
            for path in ("server/__main__.py", "web/index.html", "officebridge_i18n.py",
                         "packaging/release/components.json", "LICENSE", "locales/en.json",
                         "locales/ru.json", "locales/hy.json"):
                content = app.extractfile("app/"+path).read()
                # The accepted, immutable VPS candidate predates the POSIX umask fix.
                if path == "server/__main__.py" and not suffix:
                    assert sha(content) == "69d55fefdf5be4e422ba8fdf0bb3d95f582457b746f36bcababce777edeffe5a"
                elif suffix != "-rc3" and path.startswith("locales/"):
                    assert sha(content) == {
                        "locales/en.json": "cdef309c5062cdcba5a909d2f26cd6772de95db30a57560f84a37aca8740346b",
                        "locales/ru.json": "4bb4342043f183e937d91fc04692ae334bb4efa48037dfad11a520cddbcd8648",
                        "locales/hy.json": "15243cc967d896d45c7c07392e3abd4c386c90f1097231de1a22048467263895",
                    }[path]
                else:
                    assert sha(content) == pins[path]
            assert not any(n.endswith((".key", ".db", ".crt", ".pyc", ".pfx", ".env")) for n in names)
            assert all(app.extractfile(n).read(4) == b"\x7fELF" for n in names if n.endswith(".so"))

def test_webdav_configuration(tmp_path):
    env = tmp_path / "server.env"
    key = "OFFICEBRIDGE_WEBDAV"
    template = (FILES / "env.example").read_text().replace("INSTANCE=", "INSTANCE="+secrets.token_hex(16))
    assert key + "=0" in template
    assert key + ": ${" + key + ":-0}" in (FILES / "compose.yaml").read_text()
    env.write_text(template.replace(key+"=0", ""))
    assert ops.config(env)[key] == "0"
    env.write_text(template.replace(key+"=0", key+"=1"))
    assert ops.config(env)[key] == "1"
    env.write_text(template.replace(key+"=0", key+"=2"))
    with pytest.raises(SystemExit):
        ops.config(env)


def test_upload_configuration(tmp_path, monkeypatch):
    from server.app import upload_timeouts

    env = tmp_path / "server.env"
    template = (FILES / "env.example").read_text().replace("INSTANCE=", "INSTANCE="+secrets.token_hex(16))
    total, idle = "OFFICEBRIDGE_UPLOAD_TIMEOUT", "OFFICEBRIDGE_UPLOAD_IDLE_TIMEOUT"
    for key in (total, idle):
        monkeypatch.delenv(key, raising=False)
    assert upload_timeouts() == (600, 60)
    env.write_text("\n".join(line for line in template.splitlines() if not line.startswith((total, idle))))
    assert (ops.config(env)[total], ops.config(env)[idle]) == ("600", "60")
    for key, default in ((total, "600"), (idle, "60")):
        assert f"{key}={default}" in template.splitlines()
        assert key + ": ${" + key + ":-" + default + "}" in (FILES / "compose.yaml").read_text()
        for bad in ("0", "-1", "1.5", "x", "1000000000"):
            env.write_text(template.replace(key+"="+default, key+"="+bad))
            monkeypatch.setenv(key, bad)
            with pytest.raises(SystemExit):
                ops.config(env)
            with pytest.raises(SystemExit):
                upload_timeouts()
        monkeypatch.delenv(key)
