# Author: Vagan Sarukhanov
# Company: Magnetoring LLC (Armenia)
# Email: vagan@magnetoring.am
# Date: 17.12.2026
"""Windows functions for the current user."""
import base64
import ctypes as ct
from ctypes import wintypes as wt
import os
from pathlib import Path
import subprocess
import sys
import winreg

from officebridge_i18n import PACKS


def preferred_language():
    # MUI_LANGUAGE_NAME returns a double-null terminated list in preference order.
    get_names = ct.windll.kernel32.GetUserPreferredUILanguages
    count, size = wt.DWORD(), wt.DWORD()
    if get_names(8, ct.byref(count), None, ct.byref(size)) and size.value:
        names = ct.create_unicode_buffer(size.value)
        if get_names(8, ct.byref(count), names, ct.byref(size)):
            for name in names[:].split("\0"):
                code = name.lower().split("-")[0]
                if code in PACKS:
                    return code
    return "en"


class Blob(ct.Structure):
    _fields_ = [("size", wt.DWORD), ("data", ct.c_void_p)]


def protect(data, origin, decrypt=False):
    """Use DPAPI without a UI or CRYPTPROTECT_LOCAL_MACHINE."""
    source = ct.create_string_buffer(data)
    entropy = ct.create_string_buffer(origin.encode())
    src = Blob(len(data), ct.addressof(source))
    extra = Blob(len(entropy.raw), ct.addressof(entropy))
    result = Blob()
    crypt = ct.WinDLL("crypt32", use_last_error=True)
    fn = crypt.CryptUnprotectData if decrypt else crypt.CryptProtectData
    if not fn(ct.byref(src), None, ct.byref(extra), None, None, 1, ct.byref(result)):
        raise ct.WinError(ct.get_last_error())
    try:
        return ct.string_at(result.data, result.size)
    finally:
        ct.memset(result.data, 0, result.size)
        ct.windll.kernel32.LocalFree(ct.c_void_p(result.data))


def encode(token, origin):
    return base64.b64encode(protect(token.encode(), origin)).decode("ascii")


def decode(secret, origin):
    return protect(base64.b64decode(secret, validate=True), origin, True).decode()


RUN = r"Software\Microsoft\Windows\CurrentVersion\Run"
VALUE = "OfficeBridgeAgent"


def command():
    if getattr(sys, "frozen", False):
        return subprocess.list2cmdline([sys.executable, "--auto"])
    pythonw = Path(sys.executable).with_name("pythonw.exe")
    script = Path(__file__).with_name("desktop.py").resolve()
    return subprocess.list2cmdline([str(pythonw), str(script), "--auto"])


def autostart(enabled=None):
    access = winreg.KEY_READ | (winreg.KEY_SET_VALUE if enabled is not None else 0)
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN, 0, access) as key:
            try:
                current = winreg.QueryValueEx(key, VALUE)[0]
            except FileNotFoundError:
                current = None
            if enabled is None:
                return current == command()
            if current is not None and current != command():
                raise OSError("windows.owner")
            if enabled:
                if len(command()) > 260:
                    raise OSError("windows.length")
                winreg.SetValueEx(key, VALUE, 0, winreg.REG_SZ, command())
            elif current:
                winreg.DeleteValue(key, VALUE)
    except FileNotFoundError:
        if enabled:
            raise
        return False


_locks = {}


def locked(directory):
    handle = _locks.get(directory.resolve())
    return (handle is not None and not handle.closed
            and os.path.samestat((directory / "agent.lock").lstat(), os.fstat(handle.fileno())))


def lock(directory):
    import msvcrt
    handle = (directory / "agent.lock").open("a+b")
    handle.seek(0)
    try:
        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError:
        handle.close()
        raise
    _locks[directory.resolve()] = handle
    return handle


def home():
    path = Path(os.environ["LOCALAPPDATA"]) / "OfficeBridge"
    path.mkdir(mode=0o700, exist_ok=True)
    if path.is_symlink() or path.is_junction():
        raise OSError("windows.home")
    return path
