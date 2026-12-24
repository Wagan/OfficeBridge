# Author: Vagan Sarukhanov
# Company: Magnetoring LLC (Armenia)
# Email: vagan@magnetoring.am
# Date: 23.12.2026
"""Stage signed per-user installers without modifying the synchronized tree."""
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

import httpx

from agent import windows
from agent.office_sync import Agent, atomic, info
import officebridge_updates as releases


def profile(home, settings):
    token = windows.decode(settings["secret"], settings["url"])
    agent = Agent(settings["url"], token, settings["folder"], home/"state.json", settings["cert"])
    if agent.state.exists():
        info(agent.state)
        info(agent.meta)
        info(agent.meta/"owner")
        agent.marker = (agent.meta/"owner").read_text("ascii")
        releases.require(agent.marker.startswith("OfficeBridge-v1:") and len(agent.marker) == 48)
        agent.rev = float("inf")
        releases.require(agent.read_base()[-1] is not None, "update.incompatible")
    else:
        releases.require(not agent.meta.exists(), "update.incompatible")
    return agent


def check_peer(home, settings):
    agent = profile(home, settings)
    response = httpx.get(agent.url + "/api/compatibility", verify=agent.context,
                         headers={"Authorization": "Bearer " + agent.token},
                         timeout=15, trust_env=False)
    response.raise_for_status()
    peer = response.json()
    releases.compatible(dict(peer, server_schema=peer.get("schema_version")))


def stage(home, settings, installed, candidate):
    check_peer(home, settings)
    previous = releases.manifest("agent", installed)
    folder = Path(tempfile.mkdtemp(prefix="upgrade-", dir=home))
    releases.download(previous, folder/"previous")
    releases.download(candidate, folder/"next")
    check_peer(home, settings)
    return folder


def installer(folder, tag):
    m = releases.manifest("agent", tag, folder)
    path = folder / m["file"]
    releases.check_file(path, m)
    return path


def launch(home, settings, folder, installed, target, running):
    # Called only by the profile lock owner after the sync thread has finished.
    releases.require(windows.locked(home))
    profile(home, settings)
    backup = folder/"profile"
    backup.mkdir(mode=0o700)
    for name in ("settings.json", "state.json", "printers.json", *(p.name for p in home.glob("print-*.sqlite"))):
        source = home/name
        if source.exists():
            info(source)
            shutil.copyfile(source, backup/name)
            releases.require((backup/name).read_bytes() == source.read_bytes())
    installer(folder/"previous", installed)
    path = installer(folder/"next", target)
    atomic(home/"upgrade.json", dict(folder=folder.name, previous=installed,
                                     target=target, running=running))
    try:
        subprocess.Popen([str(path)], cwd=path.parent)
    except OSError:
        (home/"upgrade.json").unlink(missing_ok=True)
        raise


def pending(home):
    path = home/"upgrade.json"
    info(path)
    record = json.loads(path.read_bytes())
    releases.require(re.fullmatch(r"upgrade-[A-Za-z0-9_-]+", record["folder"]))
    folder = home/record["folder"]
    releases.require(folder.parent == home and folder.name.startswith("upgrade-")
                     and folder.resolve(strict=True) == folder)
    releases.require(releases.version("agent", record["previous"])
                     and releases.version("agent", record["target"])
                     and releases.version("agent", record["previous"]) < releases.version("agent", record["target"]))
    return folder, record
