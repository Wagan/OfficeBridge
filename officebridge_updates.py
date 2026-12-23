# Author: Vagan Sarukhanov
# Company: Magnetoring LLC (Armenia)
# Email: vagan@magnetoring.am
# Date: 23.12.2026
"""Manual release checks shared by the desktop, web app and isolated host manager."""
import base64
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import subprocess
import time
import urllib.parse
import urllib.request

PIN = "9b96a3d9108a298009c777cf41711e77bda215d68f12ec4b00d17af547b0a3e1"
RELEASES = "https://github.com/Wagan/OfficeBridge/releases"
API = "https://api.github.com/repos/Wagan/OfficeBridge/releases"
HOSTS = {"api.github.com", "github.com", "release-assets.githubusercontent.com",
         "objects.githubusercontent.com"}
PLATFORM = {"agent": "win-x64", "server": "linux-amd64"}
LIMIT = 512 * 1024**2


class UpdateError(Exception):
    pass


def require(ok, key="update.invalid"):
    if not ok:
        raise UpdateError(key)


def version(component, tag):
    match = re.fullmatch(component + r"-v(\d+)\.(\d+)\.(\d+)(?:-rc([1-9]\d*))?", tag, re.ASCII)
    if not match or any(len(x) > 8 or str(int(x)) != x for x in match.groups() if x):
        return None
    major, minor, patch, rc = match.groups()
    return int(major), int(minor), int(patch), rc is None, int(rc or 0)


def safe(url):
    parsed = urllib.parse.urlsplit(url)
    require(parsed.scheme == "https" and parsed.netloc in HOSTS)
    return url


class Redirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return super().redirect_request(req, fp, code, msg, headers, safe(newurl))


def fetch(url, limit=65536, out=None):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), Redirect())
    opener.addheaders = [("User-Agent", "OfficeBridge-updates")]
    deadline = time.monotonic() + (300 if out else 30)
    buf = bytearray()
    try:
        with opener.open(safe(url), timeout=15) as response:
            require(response.status == 200, "update.unavailable")
            while chunk := response.read(65536):
                require(time.monotonic() < deadline, "update.unavailable")
                limit -= len(chunk)
                require(limit >= 0)
                if out:
                    out.write(chunk)
                else:
                    buf.extend(chunk)
    except (OSError, http.client.HTTPException) as exc:
        raise UpdateError("update.unavailable") from exc
    return bytes(buf)


def decode(raw):
    def unique(pairs):
        result = dict(pairs)
        require(len(result) == len(pairs))
        return result
    try:
        return json.loads(raw.decode("utf-8"), object_pairs_hook=unique)
    except (ValueError, RecursionError) as exc:
        raise UpdateError("update.invalid") from exc


def verify(cert, raw, signature):
    require(hashlib.sha256(cert).hexdigest() == PIN and len(signature) == 384)
    try:
        if os.name == "nt":
            script = """
$ErrorActionPreference='Stop'
$v=[Console]::In.ReadToEnd().Split(',')
$c=[Security.Cryptography.X509Certificates.X509Certificate2]::new([Convert]::FromBase64String($v[0]))
$r=[Security.Cryptography.X509Certificates.RSACertificateExtensions]::GetRSAPublicKey($c)
if ($r.KeySize -ne 3072 -or !$r.VerifyData([Convert]::FromBase64String($v[1]),
    [Convert]::FromBase64String($v[2]),[Security.Cryptography.HashAlgorithmName]::SHA256,
    [Security.Cryptography.RSASignaturePadding]::Pkcs1)) {exit 1}
"""
            shell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
            subprocess.run([str(shell), "-NoProfile", "-NonInteractive", "-Command", script],
                           input=b",".join(map(base64.b64encode, (cert, raw, signature))),
                           creationflags=subprocess.CREATE_NO_WINDOW, capture_output=True,
                           timeout=15, check=True)
        elif Path("/usr/bin/openssl").is_file():
            import tempfile
            with tempfile.TemporaryDirectory() as tmp:
                key, sig = Path(tmp)/"pub", Path(tmp)/"sig"
                sig.write_bytes(signature)
                subprocess.run(["/usr/bin/openssl", "x509", "-inform", "DER", "-pubkey",
                                "-noout", "-out", key], input=cert, capture_output=True, check=True)
                subprocess.run(["/usr/bin/openssl", "dgst", "-sha256", "-verify", key,
                                "-signature", sig], input=raw, capture_output=True, check=True)
        else:
            # Slim application image already includes cryptography.
            from cryptography import x509
            from cryptography.hazmat.primitives import hashes
            from cryptography.hazmat.primitives.asymmetric import padding
            key = x509.load_der_x509_certificate(cert).public_key()
            require(key.key_size == 3072)
            key.verify(signature, raw, padding.PKCS1v15(), hashes.SHA256())
    except Exception as exc:
        raise UpdateError("update.invalid") from exc


def compatible(info):
    low, high, schema = (info.get(k) for k in ("api_min", "api_max", "server_schema"))
    require(all(type(v) is int for v in (low, high, schema)) and low == 1 <= high
            and schema in (1, 2), "update.incompatible")


def signed(component, tag, cert, raw, sig):
    verify(cert, raw, sig)
    m = decode(raw)
    require(isinstance(m, dict) and component in PLATFORM and version(component, tag))
    label = tag.split("-v")[1]
    base = label.split("-")[0]
    name = (f"OfficeBridge-Agent-{base}-win-x64-Setup.exe" if component == "agent"
            else f"OfficeBridge-Server-{label}-linux-amd64.tar.gz")
    require(m.get("signature_algorithm") == "RSA-3072-PKCS1-v1_5-SHA256"
            and m.get("certificate_sha256") == PIN and m.get("tag") == tag
            and m.get("version") == base and m.get("component") == component
            and m.get("platform") == PLATFORM[component] and m.get("file") == name
            and type(m.get("bytes")) is int and 0 < m["bytes"] <= LIMIT
            and re.fullmatch("[0-9a-f]{64}", str(m.get("sha256")))
            and re.fullmatch("[0-9a-f]{40}", str(m.get("source_revision"))))
    compatible(m)
    if component == "server":
        require(m.get("image_tag") == "officebridge-server:" + label
                and re.fullmatch("sha256:[0-9a-f]{64}", str(m.get("image_id"))), "update.incompatible")
    return m


def manifest(component, tag, folder=None):
    require(component in PLATFORM and version(component, tag))
    def asset(name):
        return fetch(f"{RELEASES}/download/{tag}/{name}") if folder is None else (folder/name).read_bytes()
    return signed(component, tag, asset("OfficeBridge.cer"), asset("manifest.json"), asset("manifest.sig"))


def discover(component, installed, preview=False):
    require(component in PLATFORM)
    current = version(component, installed)
    require(current)
    candidates = {}
    for page in range(1, 11):
        entries = decode(fetch(f"{API}?per_page=100&page={page}", 4194304))
        require(isinstance(entries, list))
        for item in entries:
            require(isinstance(item, dict) and isinstance(item.get("tag_name"), str))
            tag = item["tag_name"]
            order = version(component, tag)
            if item.get("draft") is not False or not order or order <= current:
                continue
            require(item.get("prerelease") is (not order[3]))
            if preview or order[3]:
                candidates[order] = tag
        if len(entries) < 100:
            break
    else:
        raise UpdateError("update.unavailable")
    if candidates:
        candidate = manifest(component, candidates[max(candidates)])
        require(component != "server" or candidate["server_schema"] == 2, "update.incompatible")
        return candidate


def check_file(path, m):
    require(path.is_file() and not path.is_symlink() and path.stat().st_nlink == 1
            and path.stat().st_size == m["bytes"])
    with path.open("rb") as stream:
        require(hashlib.file_digest(stream, "sha256").hexdigest() == m["sha256"])


def download(m, folder):
    """Keep the original signed evidence alongside the payload for offline recovery."""
    folder.mkdir(mode=0o700, parents=True, exist_ok=False)
    base = f"{RELEASES}/download/{m['tag']}/"
    for name in ("OfficeBridge.cer", "manifest.json", "manifest.sig"):
        (folder/name).write_bytes(fetch(base + name))
    require(manifest(m["component"], m["tag"], folder) == m)
    path = folder / m["file"]
    require(fetch(base + path.name + ".sha256").split() ==
            [m["sha256"].encode(), path.name.encode()])
    with path.open("xb") as out:
        fetch(base + path.name, m["bytes"], out)
    check_file(path, m)
    return path
