# Author: Vagan Sarukhanov
# Company: Magnetoring LLC (Armenia)
# Email: vagan@magnetoring.am
# Date: 21.12.2026
"""Local Ubuntu operator commands. Never execute configuration as shell code."""
import argparse
from contextlib import closing
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import stat
import subprocess
import sys
import tarfile
import tempfile
import time

MIB = 1024**2
HERE = Path(__file__).resolve().parent
ENV = Path("/etc/officebridge/server.env")
VERSION = "0.2.1"
BUILD = "rc1"
TAG = f"officebridge-server:{VERSION}-{BUILD}"
OCI = "application/vnd.oci.image."


def require(condition, message):
    if not condition:
        raise SystemExit(message)


def config(path):
    values = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line or line.startswith("#"):
            continue
        key, sep, value = line.partition("=")
        require(sep and key not in values and re.fullmatch(r"[a-zA-Z0-9_./-]+", value),
                "Invalid or missing setting: " + key)
        values[key] = value
    expected = {"OFFICEBRIDGE_"+s for s in ("INSTANCE", "PORT", "LANG", "QUOTA_MB", "FILE_MB")}
    for key, default in (("OFFICEBRIDGE_UPLOAD_TIMEOUT", "600"),
                         ("OFFICEBRIDGE_UPLOAD_IDLE_TIMEOUT", "60")):
        expected.add(key)
        value = values.setdefault(key, default)
        require(re.fullmatch("[0-9]{1,9}", value) and int(value) > 0, "Invalid " + key)
    for key, default in (("OFFICEBRIDGE_TRASH_MB", "1024"), ("OFFICEBRIDGE_TRASH_DAYS", "30"),
                         ("OFFICEBRIDGE_TRASH_AUTO", "0")):
        expected.add(key)
        value = values.setdefault(key, default)
        valid = value in ("0", "1") if key.endswith("_AUTO") else (
            re.fullmatch("[0-9]{1,9}", value) and int(value) > 0)
        require(valid, "Invalid " + key)
    expected.add("OFFICEBRIDGE_WEBDAV")
    require(values.setdefault("OFFICEBRIDGE_WEBDAV", "0") in ("0", "1"), "Invalid WebDAV setting")
    require(values.keys() == expected | {"OB_DATA_DIR", "OB_BACKUP_DIR", "OB_RESERVE_MB"},
            "Unexpected settings")
    require(re.fullmatch("[0-9a-f]{32}", values["OFFICEBRIDGE_INSTANCE"]), "Invalid instance ID")
    require(1024 <= int(values["OFFICEBRIDGE_PORT"]) <= 65535
            and 1 <= int(values["OFFICEBRIDGE_FILE_MB"]) <= 128
            and int(values["OFFICEBRIDGE_QUOTA_MB"]) >= int(values["OFFICEBRIDGE_FILE_MB"])
            and int(values["OB_RESERVE_MB"]) > 0, "Invalid port or limits")
    return values


def regular(path):
    info = path.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and not path.is_junction(),
            "Unsafe file in storage")
    return info.st_size


def tree(root):
    require(root.is_absolute() and root.resolve(strict=True) == root and root.is_dir()
            and root != root.parent, "Invalid storage directory")
    for item in root.iterdir():
        if stat.S_ISDIR(item.lstat().st_mode) and not item.is_junction():
            yield from tree(item)
        else:
            yield item, regular(item)


def device(path):
    return path.stat().st_dev


def capacity(values, data, backups, images, config_dir, image_size):
    # Existing bytes have already reduced free space. Charge only additional copies and growth.
    require(not data.is_relative_to(backups) and not backups.is_relative_to(data),
            "Backups and data must be separate")
    total = used = db = 0
    for path, size in tree(data):
        total += size + 4096
        if path.relative_to(data).parts[0] in ("objects", "quarantine"):
            used += size
        if path.name == "officebridge.db":
            db = size
    settings = sum(size + 4096 for _, size in tree(config_dir))
    growth = max(0, int(values["OFFICEBRIDGE_QUOTA_MB"])*MIB - used)
    staging = int(values["OFFICEBRIDGE_FILE_MB"])*MIB
    requests = [(data, growth + staging + max(64*MIB, 2*db) + total),
                (backups, total + settings + MIB), (images, 4*image_size)]
    groups = {}
    for path, amount in requests:
        volume = device(path)
        free = shutil.disk_usage(path).free
        first, available, needed = groups.get(volume, (path, free, int(values["OB_RESERVE_MB"])*MIB))
        groups[volume] = first, min(available, free), needed + amount
    for path, free, required in groups.values():
        print(f"{path}: available={free} required={required} shortfall={max(0,required-free)} bytes")
    require(all(free >= required for _, free, required in groups.values()), "Insufficient disk space")


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def image_identity(archive, expected_config):
    """Verify the single-platform bundle produced by build.py before Docker loads tags."""
    with tarfile.open(archive, "r:") as tar:
        members = tar.getmembers()
        names = {m.name for m in members}
        require(len(names) == len(members) and all(m.isfile() for m in members),
                "Unsafe or duplicate image member")

        def blob(desc, media):
            key = desc["digest"]
            require(re.fullmatch(r"sha256:[0-9a-f]{64}", key) and desc["mediaType"] == OCI + media,
                    "Invalid image descriptor")
            member = tar.getmember("blobs/sha256/" + key[7:])
            require(member.size == desc["size"], "Wrong descriptor size")
            with tar.extractfile(member) as stream:
                require("sha256:" + hashlib.file_digest(stream, "sha256").hexdigest() == key,
                        "Image blob digest mismatch")
            return tar.extractfile(member)

        require(json.load(tar.extractfile("oci-layout")) == {"imageLayoutVersion":"1.0.0"},
                "Unsupported OCI layout")
        index = json.load(tar.extractfile("index.json"))
        require(index["schemaVersion"] == 2 and index["mediaType"] == OCI + "index.v1+json"
                and len(index["manifests"]) == 1, "Expected one OCI image")
        desc = index["manifests"][0]
        require(desc["platform"] == {"os":"linux", "architecture":"amd64"}
                and desc["annotations"]["org.opencontainers.image.ref.name"] == TAG
                and desc["annotations"]["io.containerd.image.name"] == "docker.io/library/" + TAG,
                "Unexpected image tag or platform")
        image = json.load(blob(desc, "manifest.v1+json"))
        require(image["schemaVersion"] == 2 and image["mediaType"] == desc["mediaType"]
                and image["config"]["digest"] == expected_config, "Wrong image configuration")
        cfg = json.load(blob(image["config"], "config.v1+json"))
        settings = cfg["config"]
        require((cfg["os"], cfg["architecture"], settings["User"]) == ("linux", "amd64", "10001:10001")
                and settings["Labels"]["org.opencontainers.image.version"] == VERSION
                and settings["Labels"].get("am.magnetoring.officebridge.build") == BUILD
                and settings["Entrypoint"] == ["python", "-B", "-u", "-m", "server"]
                and settings["Cmd"] == ["--serve"], "Incompatible server image")
        layers = image["layers"]
        diffs = cfg["rootfs"]["diff_ids"]
        require(cfg["rootfs"]["type"] == "layers" and layers and len(layers) == len(diffs),
                "Wrong layer count")
        legacy = [{"Config":"blobs/sha256/" + expected_config[7:], "RepoTags":[TAG],
                   "Layers":["blobs/sha256/" + layer["digest"][7:] for layer in layers]}]
        require(names == {"oci-layout", "index.json", "manifest.json", "blobs/sha256/" + desc["digest"][7:],
                          legacy[0]["Config"], *legacy[0]["Layers"]}, "Unexpected image members")
        require(json.load(tar.extractfile("manifest.json")) == legacy, "Conflicting Docker manifest")
        for layer, diff in zip(layers, diffs, strict=True):
            with blob(layer, "layer.v1.tar+gzip") as raw, gzip.GzipFile(fileobj=raw) as stream:
                require("sha256:" + hashlib.file_digest(stream, "sha256").hexdigest() == diff,
                        "Wrong uncompressed layer digest")
        # The builder places the application and its compatibility contract in the final layer.
        with tarfile.open(fileobj=tar.extractfile(legacy[0]["Layers"][-1]), mode="r:gz") as app:
            component = json.load(app.extractfile("app/packaging/release/components.json"))["server"]
        require(component["version"] == VERSION
                and component["api_min"] <= 1 <= component["api_max"], "Incompatible server API")
        return desc["digest"], expected_config, diffs


def verify_loaded(docker, identity):
    manifest_id, config_id, diffs = identity
    result = json.loads(docker("image", "inspect", TAG, capture=True))
    require(len(result) == 1, "Ambiguous image")
    item = result[0]
    descriptor = item.get("Descriptor")
    require(item["Id"] in (manifest_id, config_id)
            and (descriptor is None or descriptor.get("digest") == manifest_id)
            and (item["Os"], item["Architecture"]) == ("linux", "amd64")
            and item["RootFS"]["Layers"] == diffs, "Wrong loaded image")


def prepare_image(action, docker, compose, data, instance):
    service = json.loads(compose("config", "--format", "json", capture=True))["services"]["server"]
    require(service["image"] == TAG and service["platform"] == "linux/amd64"
            and service["pull_policy"] == "never", "Unexpected Compose target")
    try:
        identity = image_identity(Path("image.tar"), Path("image.id").read_text().strip())
    except (OSError, EOFError, ValueError, KeyError, TypeError, AttributeError, tarfile.TarError) as error:
        raise SystemExit("Invalid image archive") from error
    if action in ("update", "rollback", "start"):
        require((data / "instance").read_text() == instance, "Unexpected installation")
        path = data / "officebridge.db"
        regular(path)
        with closing(sqlite3.connect(path.as_uri()+"?mode=ro", uri=True)) as db:
            version = db.execute("PRAGMA user_version").fetchone()[0]
            require(version == 2 or (version == 1 and action == "update"), "Incompatible schema")
    if action in ("install", "update", "rollback"):
        docker("image", "load", "--input", "image.tar")
    if action != "preflight":
        verify_loaded(docker, identity)
    return identity


def prepare_transition(action, docker, compose, data, instance, settings, backups, saved=None):
    if action != "backup":
        identity = prepare_image(action, docker, compose, data, instance)
    if action in ("backup", "update", "rollback"):
        import fcntl
        require((data / "instance").read_text() == instance, "Unexpected installation")
        compose("stop")
        with (data / "server.lock").open("rb") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            snapshot = backup(data, settings, backups, instance)
            if saved:
                saved(snapshot)
        if action != "backup":
            # A long backup leaves time for another operator to change a mutable tag.
            verify_loaded(docker, identity)
        if action == "update":
            uri = (data / "officebridge.db").as_uri() + "?mode=ro"
            with closing(sqlite3.connect(uri, uri=True)) as db:
                previous = db.execute("PRAGMA user_version").fetchone()[0]
            if previous == 1:
                compose("run", "--rm", "--no-deps", "--pull", "never", "server", "--migrate")
                verify_data(data, instance)
                with closing(sqlite3.connect(uri, uri=True)) as db:
                    require(db.execute("PRAGMA user_version").fetchone() == (2,), "Migration incomplete")


def manifest(root):
    return {path.relative_to(root).as_posix():digest(path) for path, _ in tree(root)}


def verify_data(root, instance):
    require((root / "instance").read_text() == instance, "Wrong installation")
    for item in ("localhost.crt", "localhost.key", "officebridge.db"):
        regular(root / item)
    require(not any(root.glob("officebridge.db-*")), "SQLite sidecars require offline review")
    with closing(sqlite3.connect((root / "officebridge.db").as_uri()+"?mode=ro", uri=True)) as db:
        require(db.execute("PRAGMA user_version").fetchone() in ((1,), (2,))
                and db.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
                and not db.execute("PRAGMA foreign_key_check").fetchone(), "Database verification failed")
        for key, size, sha in db.execute("SELECT object_key,size,sha FROM entries WHERE folder=0"):
            require(re.fullmatch("[0-9a-f]{32}", key or ""), "Unsafe object key")
            obj = root / "objects" / key
            require(regular(obj) == size and digest(obj) == sha, "Object verification failed")
        if db.execute("SELECT 1 FROM sqlite_master WHERE name='print_meta'").fetchone():
            require(db.execute("SELECT version FROM print_meta WHERE id=1").fetchone() == (1,),
                    "Unsupported print schema")
            for key, size, sha in db.execute("""SELECT blob,size,sha FROM print_jobs
                    WHERE state IN ('held','queued','leased','dispatch')"""):
                require(re.fullmatch("[0-9a-f]{32}", key or ""), "Unsafe print key")
                obj = root / "print" / key
                require(not obj.parent.is_symlink() and regular(obj) == size and digest(obj) == sha,
                        "Print snapshot verification failed")


def backup(data, settings, backups, instance):
    # The caller must stop the service and hold the installation lock.
    staging = Path(tempfile.mkdtemp(prefix=".incomplete-", dir=backups))
    index = {}
    for name, source in (("data", data), ("config", settings)):
        before = manifest(source)
        target = staging / name
        shutil.copytree(source, target, symlinks=True)
        require(before == manifest(target) == manifest(source), "Backup changed during copy")
        index[name] = before
    verify_data(staging / "data", instance)
    # A restored queue may describe jobs that were printed after this snapshot.
    # Keep the original database byte-for-byte intact and mark only the copy.
    snapshot = staging / "data"
    with closing(sqlite3.connect((snapshot/"officebridge.db").as_uri()+"?mode=ro", uri=True)) as db:
        native = (db.execute("SELECT 1 FROM sqlite_master WHERE name='ipp_site'").fetchone()
                  and db.execute("SELECT 1 FROM ipp_site").fetchone())
        if native or (db.execute("SELECT 1 FROM sqlite_master WHERE name='print_jobs'").fetchone()
                      and db.execute("SELECT 1 FROM print_jobs WHERE state IN ('held','queued','leased','dispatch')").fetchone()):
            marker = snapshot / "print-restore"
            marker.touch(exist_ok=True)
            index["data"]["print-restore"] = digest(marker)
    (staging / "manifest.json").write_text(json.dumps(index, sort_keys=True), encoding="utf-8")
    final = backups / ("snapshot-" + staging.name.removeprefix(".incomplete-"))
    staging.rename(final)
    print("Verified backup", final)
    return final


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices="preflight install init start stop backup update rollback status uninstall upgrade recover".split())
    args = parser.parse_args()
    managed = args.action in ("upgrade", "recover")
    require(sys.platform == "linux" and os.uname().machine == "x86_64"
            and os.geteuid() == 0, "Run as root on Ubuntu amd64")
    os.umask(0o077)
    os.chdir(HERE)
    sys.path.insert(0, str(HERE))
    import upgrade
    upgrade.verify_installed(HERE)
    regular(ENV)
    values = config(ENV)
    data, backups = (Path(values[k]) for k in ("OB_DATA_DIR", "OB_BACKUP_DIR"))
    instance = values["OFFICEBRIDGE_INSTANCE"]
    require(ENV.stat().st_uid == 0 and not ENV.stat().st_mode & 0o077, "Protect server.env")
    require(data.stat().st_uid == 10001 and all(p.stat().st_uid == 0 for p in (backups, ENV.parent, HERE)),
            "Check directory ownership")
    for folder in (data, backups, ENV.parent, HERE):
        require(folder.resolve(strict=True) == folder and folder.is_dir()
                and not folder.stat().st_mode & 0o022, "Unsafe directory")
    require(not (data.stat().st_mode | backups.stat().st_mode) & 0o077, "Private directories required")
    require(not any(a.is_relative_to(b) for a in (data, backups, ENV.parent, HERE)
                    for b in (data, backups, ENV.parent, HERE) if a != b)
            and len({data, backups, ENV.parent, HERE}) == 4, "Overlapping paths")
    env = {"PATH":"/usr/sbin:/usr/bin:/sbin:/bin", "HOME":"/root", **values}

    def docker(*cmd, capture=False):
        result = subprocess.run(["docker", "--host=unix:///var/run/docker.sock", *cmd],
                                env=env, check=True, text=True, stdout=subprocess.PIPE if capture else None)
        return result.stdout.strip() if capture else None

    def compose(*cmd, **kwargs):
        return docker("compose", "-p", "officebridge", "--env-file", str(ENV),
                      "-f", "compose.yaml", *cmd, **kwargs)

    action = args.action
    compose("config", "--quiet")
    ids = docker("ps", "-aq", "--filter", "label=com.docker.compose.project=officebridge", capture=True)
    for cid in ids.split():
        existing, = json.loads(docker("inspect", cid, capture=True))
        cfg = existing["Config"]
        require(cfg["Labels"].get("com.docker.compose.service") == "server"
                and "OFFICEBRIDGE_INSTANCE="+instance in cfg["Env"]
                and any(m["Source"] == str(data) and m["Destination"] == "/data"
                        for m in existing["Mounts"]), "Compose project collision")
    if managed:
        upgrade.run(action, docker, values, data, backups, image_ids=ids.split())
        return
    if ids and action in ("install", "init"):
        raise SystemExit("Existing containers. Use the reviewed update procedure.")
    if action in ("status", "stop", "uninstall"):
        compose({"status":"ps", "stop":"stop", "uninstall":"down"}[action])
        return
    image_dir = Path(docker("info", "--format", "{{.DockerRootDir}}", capture=True))
    require(image_dir.is_absolute(), "Unknown Docker storage")
    capacity(values, data, backups, image_dir, ENV.parent, Path("image.tar").stat().st_size)
    prepare_transition(action, docker, compose, data, instance, ENV.parent, backups)
    if action in ("preflight", "install", "backup"):
        return
    if action == "init":
        compose("run", "--rm", "--no-deps", "--pull", "never", "server", "--init")
        return
    require((data / "instance").read_text() == instance, "Unexpected installation")
    compose("up", "--detach", "--no-build", "--pull", "never")
    for _ in range(60):
        probe = subprocess.run(["curl", "-q", "--silent", "--fail", "--noproxy", "*", "--max-time", "3",
                                "--cacert", str(data / "localhost.crt"), "--output", os.devnull,
                                "https://127.0.0.1:" + values["OFFICEBRIDGE_PORT"] + "/locales"], env=env)
        if probe.returncode == 0 and compose("ps", "--status", "running", "-q", "server", capture=True):
            return
        time.sleep(1)
    raise SystemExit("Service not verified. Keep external writes closed and inspect the installation.")


if __name__ == "__main__":
    main()
