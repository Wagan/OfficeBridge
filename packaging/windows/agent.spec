# Author: Vagan Sarukhanov
# Company: Magnetoring LLC (Armenia)
# Email: vagan@magnetoring.am
# Date: 21.12.2026
"""One-directory Windows build. Run through build.ps1 from a clean build environment."""
import hashlib
from importlib.metadata import distribution
import json
import os
from pathlib import Path
import shutil
import sys
import urllib.request

from PyInstaller.utils.win32 import versioninfo as vi
from PyInstaller.utils.hooks import collect_dynamic_libs, collect_data_files

root = Path(SPECPATH).parents[1]
metadata = root / "packaging/release/components.json"
version = json.loads(metadata.read_bytes())["agent"]["version"]
numeric = tuple(map(int, version.split("."))) + (0,)
name = "OfficeBridgeAgent"
strings = {
    "CompanyName": "Magnetoring LLC (Armenia)",
    "FileDescription": "OfficeBridge Agent",
    "ProductName": "OfficeBridge Agent",
    "OriginalFilename": name + ".exe",
    "InternalName": name,
    "FileVersion": version,
    "ProductVersion": version,
    "Author": "Vagan Sarukhanov",
    "Email": "vagan@magnetoring.am",
    "Comments": "Author: Vagan Sarukhanov | Company: Magnetoring LLC (Armenia) | Email: vagan@magnetoring.am",
}
info = vi.VSVersionInfo(
    ffi=vi.FixedFileInfo(filevers=numeric, prodvers=numeric),
    kids=[vi.StringFileInfo([vi.StringTable("040904B0", [
        vi.StringStruct(k, v) for k, v in strings.items()])]),
        vi.VarFileInfo([vi.VarStruct("Translation", [1033, 1200])])])

a = Analysis([str(root / "agent/desktop.py")], pathex=[str(root)],
             datas=[(str(metadata), "packaging/release"), (str(root / "locales/*.json"), "locales")]
             + collect_data_files("pypdfium2") + collect_data_files("pypdfium2_raw"),
             binaries=collect_dynamic_libs("pypdfium2_raw"),
             hiddenimports=["anyio._backends._asyncio"], excludes=["pytest", "playwright", "adodbapi"])
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name=name, console=False,
          version=info, upx=False, strip=False)
bundle = COLLECT(exe, a.binaries, a.datas, name=name, upx=False, strip=False)

app = Path(DISTPATH) / name
shutil.copyfile(root / "LICENSE", app / "LICENSE")
notices = app / "licenses"
notices.mkdir()
python = Path(sys.base_prefix)
shutil.copyfile(python / "LICENSE.txt", notices / "CPython.txt")
shutil.copyfile(python / "tcl/tk8.6/license.terms", notices / "Tk.txt")
shutil.copyfile(Path(os.environ["OB_ISCC"]).with_name("license.txt"), notices / "InnoSetup.txt")
# The Windows Python installation does not include these two standalone notices.
for component, source, digest in [
    ("Tcl", "tcltk/tcl/core-8-6-15/license.terms",
     "c0a69a2bfd757361ec7e6143973b103c90409316b49e9c88db26ad6388e79f16"),
    ("OpenSSL", "openssl/openssl/openssl-3.0.16/LICENSE.txt",
     "7d5450cb2d142651b8afa315b5f238efc805dad827d91ba367d8516bc9d49e7a"),
    ("zlib", "madler/zlib/v1.3.1/LICENSE",
     "845efc77857d485d91fb3e0b884aaa929368c717ae8186b66fe1ed2495753243"),
]:
    with urllib.request.urlopen("https://raw.githubusercontent.com/" + source, timeout=30) as reply:
        content = reply.read()
    if hashlib.sha256(content).hexdigest() != digest:
        raise ValueError(component)
    (notices / (component + ".txt")).write_bytes(content)

lines = ["OfficeBridge Agent " + version, strings["Comments"], "Apache License 2.0 (LICENSE)", "",
         "Original third-party terms are in licenses/.",
         "CPython 3.12.10 and Microsoft runtime notices, Tcl/Tk 8.6.15, OpenSSL 3.0.16, zlib 1.3.1.",
         "Installer built with Inno Setup 7.1.1. See licenses/InnoSetup.txt.", ""]
for package in ("httpx", "httpcore", "anyio", "certifi", "h11", "idna", "typing_extensions",
                "pyinstaller", "pyinstaller-hooks-contrib", "pypdfium2", "pywin32"):
    dist = distribution(package)
    terms = [p for p in dist.files if "licenses" in p.parts or
             p.name.lower().startswith(("license", "copying", "notice"))]
    if not terms:
        raise ValueError(package)
    for i, term in enumerate(terms):
        target = notices / f"{package}-{i}.txt"
        shutil.copyfile(term.locate(), target)
        lines.append(f"{package} {dist.version} - licenses/{target.name}")
    if package == "certifi":
        lines.append("Unmodified MPL-2.0 CA bundle source distribution: "
                     f"https://pypi.org/project/certifi/{dist.version}/#files")
(app / "THIRD-PARTY-NOTICES.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
