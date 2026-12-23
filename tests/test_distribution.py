# Author: Vagan Sarukhanov
# Company: Magnetoring LLC (Armenia)
# Email: vagan@magnetoring.am
# Date: 21.12.2026
"""Windows packaging checks. The installer is always inspected as data."""
import ctypes as ct
from ctypes import wintypes as wt
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import struct
import subprocess
import sys
import time
import uuid

import pytest

from agent import desktop, windows
from agent.office_sync import Agent, SyncError
from officebridge_i18n import translate

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "dist/OfficeBridgeAgent"
BINARY = "OfficeBridgeAgent.exe"
VERSION = "0.1.0"  # Immutable historical installer fixture
SETUP = ROOT / f"dist/release/OfficeBridge-Agent-{VERSION}-win-x64-Setup.exe"
artifact = pytest.mark.skipif(os.getenv("OFFICEBRIDGE_CHECK_PACKAGE") != "1",
                              reason="Build the Windows candidate first")


def test_entry_commands(tmp_path, monkeypatch):
    folder = tmp_path / "Test Agent"
    monkeypatch.setattr(sys, "executable", str(folder / "python.exe"))
    assert windows.command() == subprocess.list2cmdline([
        str(folder / "pythonw.exe"), str(ROOT / "agent/desktop.py"), "--auto"])
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(folder / BINARY))
    assert windows.command() == f'"{folder / BINARY}" --auto'


def test_frozen_boundaries(tmp_path, monkeypatch):
    install = tmp_path / "Programs" / "OfficeBridge Agent"
    profile = tmp_path / "profile"
    share = tmp_path / "share"
    runtime = install / "_internal"
    sibling = install / "licenses"
    for folder in (runtime, sibling, profile, share):
        folder.mkdir(parents=True)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(install / BINARY))
    monkeypatch.setenv("LOCALAPPDATA", str(profile))
    home = windows.home()
    assert home == profile / "OfficeBridge"
    token = secrets.token_urlsafe(24)
    for path in (install.parent, install, runtime, sibling, home, profile):
        with pytest.raises(SyncError) as exc:
            Agent("https://localhost", token, path, home / "state.json")
        assert exc.value.args == ("sync.separate",)
    assert Agent("https://localhost", token, share, home / "state.json").root == share


def test_installer_policy():
    script = (ROOT / "packaging/windows/agent.iss").read_text(encoding="utf-8")
    for line in ("PrivilegesRequired=lowest", "SetupArchitecture=x64", "ArchitecturesAllowed=x64os",
                 "AppId=Magnetoring.OfficeBridge.Agent", "DisableDirPage=yes",
                 "DefaultDirName={#Target}", "UsePreviousAppDir=no"):
        assert line in script.splitlines()
    assert r"{localappdata}\Programs\OfficeBridge Agent" in script
    assert "{userprograms}" in script and "{userdesktop}" in script
    assert 'Tasks: desktopicon' in script and 'Flags: unchecked' in script
    assert set(re.findall(r'^Name: "(\w+)"; MessagesFile:', script, re.M)) == {"en", "ru", "hy"}
    assert script.count("ProfileBusy()") == 3
    assert "(Current = Expected)" in script and "RegDeleteValue" in script
    assert not re.search(r"(?i)RegWrite|DelTree|DeleteFile|\[(Registry|Run|InstallDelete|UninstallDelete)\]", script)
    files = script.split("[Files]")[1].split("[Icons]")[0].strip()
    assert len(files.splitlines()) == 1 and 'DestDir: "{app}"' in files


@artifact
def test_payload():
    assert (APP / "LICENSE").read_bytes() == (ROOT / "LICENSE").read_bytes()
    assert "vagan@magnetoring.am" in (APP / "THIRD-PARTY-NOTICES.txt").read_text()
    # Compare both files with the verified certifi 2026.11.20 wheel.
    for relative, expected in {
        "licenses/certifi-0.txt": "e93716da6b9c0d5a4a1df60fe695b370f0695603d21f6f83f053e42cfc10caf7",
        "_internal/certifi/cacert.pem": "bb92c6ac31c92f4f553bffd6bf093db02c858c23e111b0b4df9bafa3fdbe00d1",
    }.items():
        assert hashlib.sha256((APP / relative).read_bytes()).hexdigest() == expected
    internal = APP / "_internal"
    for relative in ("python312.dll", "tk86t.dll", "tcl86t.dll", "_ssl.pyd", "certifi/cacert.pem"):
        assert (internal / relative).is_file()
    # RC1 carries the original metadata and catalogs from 254272c.
    assert hashlib.sha256(SETUP.read_bytes()).hexdigest() == (
        "c2f81c44e01a1e12ef71a7aaa33de247ae562d6e1bd9835e5a55c39c4a376f54")
    assert {p.name for p in (internal / "locales").iterdir()} == {"en.json", "ru.json", "hy.json"}
    for relative, expected in {
        "locales/en.json": "cdef309c5062cdcba5a909d2f26cd6772de95db30a57560f84a37aca8740346b",
        "locales/ru.json": "4bb4342043f183e937d91fc04692ae334bb4efa48037dfad11a520cddbcd8648",
        "locales/hy.json": "15243cc967d896d45c7c07392e3abd4c386c90f1097231de1a22048467263895",
        "packaging/release/components.json": "9578459af7e4d4e3bb1170c3340a93ccaafc5602a5b7041c34ba35ffb389797e",
    }.items():
        assert hashlib.sha256((internal / relative).read_bytes()).hexdigest() == expected
    assert json.loads((internal / "packaging/release/components.json").read_bytes())["agent"] == (
        {"version": VERSION, "api_min": 1, "api_max": 1})
    for p in APP.rglob("*"):
        assert not p.is_symlink() and not p.is_junction()
        assert p.name.lower() not in {"settings.json", "state.json", ".officebridge", "pending",
                                      "objects", "quarantine", ".env", "agent.lock", "server.lock"}
        if p.is_file():
            assert p.suffix.lower() not in {".key", ".pfx", ".p12", ".crt", ".db", ".part", ".log",
                                            ".bak", ".sqlite", ".token", ".py", ".bat", ".env"}
            if p.suffix.lower() == ".pem":
                assert p == internal / "certifi/cacert.pem"
            data = p.read_bytes()
            assert not re.search(rb"-----BEGIN (?:[A-Z]+ )*PRIVATE KEY-----|Bearer [A-Za-z0-9_-]{20,}", data)
            for value in (str(ROOT), str(Path.home())):
                for encoding in ("utf-8", "utf-16le"):
                    assert value.encode(encoding).lower() not in data.lower(), p.name


@artifact
def test_binary_metadata():
    assert SETUP.with_suffix(".exe.sha256").read_text().split() == [
        hashlib.sha256(SETUP.read_bytes()).hexdigest(), SETUP.name]
    for path in (APP / BINARY, SETUP):
        buf = path.read_bytes()
        offset = struct.unpack_from("<I", buf, 60)[0]
        assert buf[offset:offset+6] == b"PE\x00\x00\x64\x86"
        script = ("(Get-Item -LiteralPath $env:OB_BINARY).VersionInfo | Select-Object "
                  "ProductName,CompanyName,FileDescription,Comments,FileVersion,ProductVersion | ConvertTo-Json")
        meta = json.loads(subprocess.check_output(["powershell.exe", "-NoProfile", "-Command", script],
                                                  env=dict(os.environ, OB_BINARY=str(path))))
        # Inno Setup pads fixed-width Windows version strings with spaces.
        meta = {key: value.rstrip(" ") for key, value in meta.items()}
        assert meta["ProductName"] == "OfficeBridge Agent"
        assert meta["CompanyName"] == "Magnetoring LLC (Armenia)"
        assert meta["ProductVersion"] == meta["FileVersion"] == VERSION
        fields = meta["Comments"] + meta["FileDescription"]
        assert "Vagan Sarukhanov" in fields and "vagan@magnetoring.am" in fields


@artifact
@pytest.mark.parametrize("language", ["en", "ru", "hy"])
def test_frozen_window(tmp_path, monkeypatch, language):
    """Launch only the agent executable on a new non-interactive Windows desktop."""
    work = tmp_path / "Работа Հայ"
    profile = work / "OfficeBridge"
    profile.mkdir(parents=True)
    config = profile / "settings.json"
    initial = json.dumps({"language": language}).encode()
    config.write_bytes(initial)
    exe = shutil.copytree(APP, work / "Programs/OfficeBridge Agent") / BINARY
    for var in ("LOCALAPPDATA", "APPDATA", "TEMP", "TMP"):
        monkeypatch.setenv(var, str(work))
    monkeypatch.setenv("PATH", str(Path(os.environ["SystemRoot"]) / "System32"))
    for var in ("PYTHONHOME", "PYTHONPATH", "TCL_LIBRARY", "TK_LIBRARY", "VIRTUAL_ENV"):
        monkeypatch.delenv(var, raising=False)
    user = ct.WinDLL("user32", use_last_error=True)
    kernel = ct.WinDLL("kernel32", use_last_error=True)
    user.CreateDesktopW.restype = wt.HANDLE
    name = "OfficeBridge" + uuid.uuid4().hex
    desk = wt.HANDLE(user.CreateDesktopW(name, None, None, 0, 0x1ff, None))
    assert desk.value

    class Startup(ct.Structure):
        _fields_ = [("cb", wt.DWORD), ("reserved", wt.LPWSTR), ("desktop", wt.LPWSTR),
                    ("title", wt.LPWSTR), ("flags", wt.DWORD * 8), ("reserved2", wt.LPVOID),
                    ("handles", wt.HANDLE * 3)]

    class Process(ct.Structure):
        _fields_ = [("process", wt.HANDLE), ("thread", wt.HANDLE), ("pid", wt.DWORD), ("tid", wt.DWORD)]

    si = Startup(cb=ct.sizeof(Startup), desktop=name)
    pi = Process()
    found = []

    @ct.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
    def inspect(hwnd, unused):
        pid = wt.DWORD()
        h = wt.HWND(hwnd)
        user.GetWindowThreadProcessId(h, ct.byref(pid))
        if pid.value == pi.pid and user.IsWindowVisible(h):
            title = ct.create_unicode_buffer(256)
            user.GetWindowTextW(h, title, len(title))
            if title.value == translate("agent.title", language) + " " + VERSION:
                found.append(h)
        return True

    try:
        args = ct.create_unicode_buffer(subprocess.list2cmdline([str(exe)]))
        if not kernel.CreateProcessW(str(exe), args, None, None, False, 0, None,
                                     str(work), ct.byref(si), ct.byref(pi)):
            raise ct.WinError(ct.get_last_error())
        handle = wt.HANDLE(pi.process)
        deadline = time.monotonic() + 20
        while not found and time.monotonic() < deadline:
            assert kernel.WaitForSingleObject(handle, 100) == 258
            user.EnumDesktopWindows(desk, inspect, 0)
        assert found and (profile / "agent.lock").is_file()
        assert user.PostMessageW(found[0], 0x10, 0, 0)
        assert kernel.WaitForSingleObject(handle, 10000) == 0
        code = wt.DWORD()
        assert kernel.GetExitCodeProcess(handle, ct.byref(code)) and code.value == 0
        assert config.read_bytes() == initial and not (profile / "state.json").exists()
    finally:
        if pi.process:
            if kernel.WaitForSingleObject(handle, 0) == 258:
                kernel.TerminateProcess(handle, 1)
                kernel.WaitForSingleObject(handle, 5000)
            kernel.CloseHandle(wt.HANDLE(pi.thread))
            kernel.CloseHandle(handle)
        user.CloseDesktop(desk)
