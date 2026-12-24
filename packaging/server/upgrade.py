# Author: Vagan Sarukhanov
# Company: Magnetoring LLC (Armenia)
# Email: vagan@magnetoring.am
# Date: 23.12.2026
"""Root-only, interactive release switch. No HTTP or remote management interface."""
from contextlib import chdir, closing
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import socket
import sqlite3
import subprocess
import tarfile
import tempfile
import time

import manage
from manage import require
import officebridge_updates as releases

ROOT = Path("/opt/officebridge")


def message(key, **params):
    path = manage.HERE/"updates.json"
    if path.exists():
        catalog = json.loads(path.read_bytes())
        messages = catalog.get(os.getenv("OFFICEBRIDGE_LANG"), catalog["en"])
    else:
        messages = json.loads((manage.HERE.parents[1]/"locales/en.json").read_bytes())["messages"]
    return messages["update."+key].format(**params)


def save(path, record):
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as f:
        json.dump(record, f)
        f.flush()
        os.fsync(f.fileno())
    os.replace(f.name, path)
    fd = os.open(path.parent, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def promote(folder):
    with tempfile.TemporaryDirectory(dir=ROOT) as temp:
        link = Path(temp)/"current"
        link.symlink_to(folder)
        link.replace(ROOT/"current")


def unpack(archive, target):
    target.mkdir(mode=0o700)
    prefix = archive.name.removesuffix(".tar.gz") + "/"
    remaining = 1024**3
    with tarfile.open(archive, "r:gz") as package:
        for member in package:
            name = member.name.removeprefix(prefix)
            remaining -= member.size
            require(member.name.startswith(prefix) and member.isfile() and remaining >= 0
                    and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*", name), "Unsafe bundle")
            with (target/name).open("xb") as out:
                shutil.copyfileobj(package.extractfile(member), out)
            if name == "manage.sh":
                (target/name).chmod(0o700)


def bundle(m, folder=None):
    if folder is None:
        folder = Path(tempfile.mkdtemp(prefix=m["tag"]+"-", dir=ROOT))
        archive = releases.download(m, folder/"signed")
        unpack(archive, folder/"app")
    else:
        require(folder.parent == ROOT and folder.resolve(strict=True) == folder, "Unsafe release path")
        archive = folder/"signed"/m["file"]
        releases.check_file(archive, m)
        # Revalidate extracted files against the signed archive, including the checksum list.
        with tarfile.open(archive, "r:gz") as package:
            for member in package:
                file = folder/"app"/Path(member.name).name
                require(member.isfile() and manage.regular(file) == member.size
                        and manage.digest(file) == hashlib.file_digest(
                            package.extractfile(member), "sha256").hexdigest(), "Changed release")
    directory = folder/"app"
    subprocess.run(["/usr/bin/sha256sum", "--check", "--strict", "SHA256SUMS"], cwd=directory,
                   stdout=subprocess.DEVNULL, check=True)
    require((directory/"image.id").read_text().strip() == m["image_id"], "Wrong signed image ID")
    return directory


def verify_installed(directory):
    """Authenticate the local manager and payload before any Docker operation."""
    folder = directory.parent
    require(folder.parent == ROOT and directory == folder/"app"
            and directory.resolve(strict=True) == directory, "Unexpected release directory")
    tag = "server-v" + manage.TAG.split(":")[1]
    try:
        m = releases.manifest("server", tag, folder/"signed")
        require(bundle(m, folder) == directory, "Unexpected manager directory")
    except (releases.UpdateError, OSError, EOFError, ValueError, tarfile.TarError,
            subprocess.CalledProcessError):
        raise SystemExit("Cannot verify installed server release") from None


def previous(record):
    folder = Path(record["previous"])
    require(folder.parent == ROOT and folder.resolve(strict=True) == folder, "Unsafe previous path")
    m = releases.manifest("server", record["from"], folder/"signed")
    require(m["image_id"] == record["image"], "Unexpected previous image")
    return bundle(m, folder)


def manager(directory):
    spec = importlib.util.spec_from_file_location("verified_manager", directory/"manage.py")
    ops = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ops)
    return ops


def compose_for(docker, directory):
    def compose(*cmd, **kwargs):
        return docker("compose", "-p", "officebridge", "--env-file", str(manage.ENV),
                      "-f", str(directory/"compose.yaml"), *cmd, **kwargs)
    return compose


def probe(port, data, running):
    for _ in range(60):
        result = subprocess.run(["/usr/bin/curl", "-q", "--silent", "--fail", "--noproxy", "*",
                                 "--max-time", "3", "--cacert", str(data/"localhost.crt"),
                                 "--output", os.devnull, f"https://127.0.0.1:{port}/locales"])
        if result.returncode == 0 and running():
            return
        time.sleep(1)
    raise SystemExit("HTTPS check failed. Run manage.sh recover.")


def trial(docker, compose, data, name):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    cid = compose("run", "-d", "--rm", "--name", name, "--no-deps", "--pull", "never", "-e",
                  f"OFFICEBRIDGE_PORT={port}", "-e", "OFFICEBRIDGE_TRIAL=1", "server", capture=True).strip()
    require(re.fullmatch("[0-9a-f]{12,64}", cid), "Unknown validation container")
    try:
        probe(port, data, lambda: docker("inspect", "-f", "{{.State.Running}}", cid,
                                         capture=True).strip() == "true")
    finally:
        docker("stop", cid)


def schema(data):
    path = data/"officebridge.db"
    manage.regular(path)
    with closing(sqlite3.connect(path.as_uri()+"?mode=ro", uri=True)) as db:
        return db.execute("PRAGMA user_version").fetchone()[0]


def start(compose, values, data):
    compose("up", "--detach", "--no-build", "--pull", "never")
    probe(values["OFFICEBRIDGE_PORT"], data,
          lambda: compose("ps", "--status", "running", "-q", "server", capture=True).strip())


def recover(journal, record, docker, values, data):
    require(record["instance"] == values["OFFICEBRIDGE_INSTANCE"], "Different instance")
    print("Previous:", record["from"], "Target:", record["to"], "Phase:", record["phase"],
          "Backup:", record.get("snapshot", "not completed"))
    old = previous(record)
    ops = manager(old)
    compose = compose_for(docker, old)
    if record["phase"] == "opening":
        # A crash can occur after Compose starts the new service but before link promotion.
        target = Path(record["target"])
        require(target.parent.parent == ROOT and target.resolve(strict=True) == target,
                "Invalid target path")
        m = releases.manifest("server", record["to"], target.parent/"signed")
        require(bundle(m, target.parent) == target and m["image_id"] == record["target_id"],
                "Unexpected recovery target")
        current = compose_for(docker, target)
        cid = current("ps", "--status", "running", "-q", "server", capture=True).strip()
        require(re.fullmatch("[0-9a-f]{12,64}", cid), message("review"))
        live, = json.loads(docker("inspect", cid, capture=True))
        identity = manager(target).image_identity(target/"image.tar", m["image_id"])
        require(live["Image"] in identity[:2] and schema(data) == m["server_schema"], message("review"))
        probe(values["OFFICEBRIDGE_PORT"], data, lambda: True)
        promote(target)
        save(journal, dict(record, phase="complete"))
        print(message("done"))
        return
    require(record["phase"] in ("prepared", "offline", "validating"), message("review"))
    require(schema(data) == record["schema"],
            "Schema changed. Restore the matching offline snapshot before reverting.")
    if input(message("restore")+" ").lower() != "y":
        return
    if record["phase"] == "validating":
        name = record["trial"]
        require(re.fullmatch("officebridge-test-[0-9a-f]{24}", name), "Unknown validation container")
        ids = docker("ps", "-q", "--filter", f"name=^/{name}$", capture=True).split()
        for cid in ids:
            trial_info, = json.loads(docker("inspect", cid, capture=True))
            require(trial_info["Name"] == "/"+name and trial_info["Config"]["Image"] == record["target_image"]
                    and "OFFICEBRIDGE_INSTANCE="+record["instance"] in trial_info["Config"]["Env"],
                    "Unexpected validation container")
            docker("stop", cid)
    with chdir(old):
        ops.prepare_image("start", docker, compose, data, record["instance"])
        compose("stop")
        ops.verify_data(data, record["instance"])
        start(compose, values, data)
    if (old/"upgrade.py").is_file():
        promote(old)
    save(journal, dict(record, phase="recovered"))


def switch(journal, record, target, docker, values, data, backups):
    instance = record["instance"]
    ops = manager(target)
    compose = compose_for(docker, target)
    require(ops.TAG == record["target_image"], "Wrong target manager")

    def mark(phase, **changes):
        record.update(phase=phase, **changes)
        save(journal, record)

    with chdir(target):
        compose("config", "--quiet")
        images = Path(docker("info", "--format", "{{.DockerRootDir}}", capture=True))
        require(images.is_absolute(), "Unknown Docker storage")
        ops.capacity(values, data, backups, images, manage.ENV.parent, Path("image.tar").stat().st_size)
        ops.prepare_image("preflight", docker, compose, data, instance)
        require(schema(data) in (1, 2), "Unsupported schema")
        mark("prepared")
        ops.prepare_transition("update", docker, compose, data, instance, manage.ENV.parent, backups,
                               saved=lambda path: mark("offline", snapshot=str(path)))
        ops.verify_data(data, instance)
        require(schema(data) == 2, "Unexpected schema")
        name = "officebridge-test-" + os.urandom(12).hex()
        mark("validating", trial=name)
        trial(docker, compose, data, name)
        ops.verify_data(data, instance)
        ops.verify_loaded(docker, ops.image_identity(Path("image.tar"), record["target_id"]))
        mark("opening")
        start(compose, values, data)
        promote(target)
        mark("complete")


def run(action, docker, values, data, backups, image_ids):
    import fcntl
    ROOT.mkdir(mode=0o755, exist_ok=True)
    require(ROOT.resolve() == ROOT and ROOT.stat().st_uid == 0 and not ROOT.stat().st_mode & 0o022,
            "Unsafe installation root")
    os.environ["OFFICEBRIDGE_LANG"] = values["OFFICEBRIDGE_LANG"]
    with (ROOT/"upgrade.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            operate(action, docker, values, data, backups, image_ids)
        except releases.UpdateError as error:
            raise SystemExit(message(str(error).split(".")[-1])) from None
        except (OSError, sqlite3.Error, subprocess.CalledProcessError, ValueError, tarfile.TarError):
            raise SystemExit(message("stopped")) from None


def operate(action, docker, values, data, backups, image_ids):
    journal = ROOT/"transition.json"
    last = json.loads(journal.read_bytes()) if journal.exists() else {}
    if action == "recover":
        require(last, "No recorded transition")
        return recover(journal, last, docker, values, data)
    require(last.get("phase") in (None, "complete", "recovered"), "Run manage.sh recover first")
    require(len(image_ids) == 1, "Expected exactly one server container")
    live, = json.loads(docker("inspect", image_ids[0], capture=True))
    require(live["State"]["Running"], "Server is not running")
    image = live["Config"]["Image"]
    require(image.startswith("officebridge-server:"), "Unknown server image")
    tag = "server-v" + image.split(":")[1]
    require(releases.version("server", tag), "Unknown installed build")
    preview = input(message("channel")+" ").lower()
    require(preview in ("", "r"), "Unknown channel")
    m = releases.discover("server", tag, preview == "r")
    if not m:
        print(message("current", installed=tag))
        return
    print(message("offer", installed=tag, tag=m["tag"], size=f'{m["bytes"]/1048576:.1f} MiB'),
          releases.RELEASES + "/tag/" + m["tag"])
    if input(message("confirm")+" ").lower() != "y":
        return
    # Each candidate is capped at 512 MiB compressed and 1 GiB extracted.
    required = (1 if (ROOT/"current").is_symlink() else 2) * (releases.LIMIT + 1024**3)
    require(shutil.disk_usage(ROOT).free >= required + int(values["OB_RESERVE_MB"])*1024**2,
            "Insufficient staging space")
    current = ROOT/"current"
    if current.is_symlink():
        directory = current.resolve(strict=True)
        require(directory == manage.HERE and directory.parent.parent == ROOT, "Wrong current manager")
        old = releases.manifest("server", tag, directory.parent/"signed")
        previous_dir = bundle(old, directory.parent)
    else:
        require(not current.exists(), "Unexpected current path")
        old = releases.manifest("server", tag)
        previous_dir = bundle(old)
    prior = manager(previous_dir)
    with chdir(previous_dir):
        identity = prior.image_identity(Path("image.tar"), old["image_id"])
        prior.verify_loaded(docker, identity)
        require(live["Image"] in identity[:2] and schema(data) == old["server_schema"],
                "Unexpected live image or database")
    target = bundle(m)
    record = dict(instance=values["OFFICEBRIDGE_INSTANCE"], previous=str(previous_dir.parent),
                  image=old["image_id"], schema=old["server_schema"], target=str(target),
                  target_image=m["image_tag"], target_id=m["image_id"])
    record.update({"from":tag, "to":m["tag"]})
    switch(journal, record, target, docker, values, data, backups)
    print(message("done"), m["tag"], message("backup"), record["snapshot"])
