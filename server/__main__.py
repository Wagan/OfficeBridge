# Author: Vagan Sarukhanov
# Company: Magnetoring LLC (Armenia)
# Email: vagan@magnetoring.am
# Date: 16.12.2026
import getpass
import hashlib
import ipaddress
import os
import re
import sqlite3
import ssl
import sys
import warnings
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

import uvicorn
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import HTTPException

from officebridge_i18n import translate
from . import objects, store
from .app import application, MIB


def certificate(directory):
    cert, key = directory / "localhost.crt", directory / "localhost.key"
    if not cert.exists() and not key.exists():
        private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "localhost")])
        now = datetime.now(timezone.utc)
        signed = (x509.CertificateBuilder().subject_name(name).issuer_name(name)
                  .public_key(private.public_key()).serial_number(x509.random_serial_number())
                  .not_valid_before(now - timedelta(minutes=5)).not_valid_after(now + timedelta(days=365))
                  .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
                  .add_extension(x509.SubjectAlternativeName([x509.DNSName("localhost"),
                                 x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]), critical=False)
                  .add_extension(x509.ExtendedKeyUsage([x509.ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
                  .sign(private, hashes.SHA256()))
        with key.open("xb") as file:
            file.write(private.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                             serialization.NoEncryption()))
        with cert.open("xb") as file:
            file.write(signed.public_bytes(serialization.Encoding.PEM))
    return cert, key


def check_installation(directory, path, instance, migrating=False):
    marker = directory / "instance"
    cert, key = directory / "localhost.crt", directory / "localhost.key"
    for item in (path, marker, cert, key):
        objects.regular(item)
    if marker.read_text(encoding="ascii") != instance:
        raise SystemExit(translate("storage.directory"))
    for name in ("objects", "pending", "quarantine"):
        folder = directory / name
        if not folder.is_dir() or folder.is_symlink() or folder.is_junction():
            raise SystemExit(translate("storage.directory"))
    ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER).load_cert_chain(cert, key)
    for suffix in ("-wal", "-journal", "-shm"):
        sidecar = directory / (path.name + suffix)
        if os.path.lexists(sidecar):
            objects.regular(sidecar)
    # Open an existing database only. Allow SQLite to recover a hot journal.
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=rw", uri=True)) as db:
        if (db.execute("PRAGMA user_version").fetchone()[0] not in ((1, 2) if migrating else (2,))
                or not db.execute("SELECT 1 FROM users WHERE active=1 AND admin=1").fetchone()):
            raise SystemExit(translate("migration.integrity"))


def main(mode=None):
    # The container does not inherit the host management shell's umask.
    if os.name == "posix":
        os.umask(0o077)
    if mode not in (None, "--init", "--serve", "--migrate"):
        raise SystemExit(translate("launch.server"))
    directory = Path(os.environ.get("OFFICEBRIDGE_DATA", Path(__file__).resolve().parents[1] / "data"))
    instance = os.getenv("OFFICEBRIDGE_INSTANCE", "")
    if mode:
        if (not os.getenv("OFFICEBRIDGE_DATA") or not directory.is_absolute()
                or ".." in directory.parts or not re.fullmatch("[a-f0-9]{32}", instance)):
            raise SystemExit(translate("storage.directory"))
    else:
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = directory / "officebridge.db"
    port = int(os.getenv("OFFICEBRIDGE_PORT", "8443"))
    quota = int(os.getenv("OFFICEBRIDGE_QUOTA_MB", "512")) * MIB
    maximum = int(os.getenv("OFFICEBRIDGE_FILE_MB", "32")) * MIB
    if not (1 <= port <= 65535 and quota > 0 and 0 < maximum <= 128*MIB):
        raise SystemExit(translate("server.limits"))
    with objects.exclusive(directory):
        if mode == "--init":
            if not sys.stdin.isatty() or any(p.name != "server.lock" for p in directory.iterdir()):
                raise SystemExit(translate("migration.contents"))
            with warnings.catch_warnings():
                warnings.simplefilter("error", getpass.GetPassWarning)
                run(directory, path, port, quota, maximum, mode)
            with (directory / "instance").open("x", encoding="ascii") as marker:
                marker.write(instance)
            return
        if mode == "--migrate":
            from .migrate import upgrade_locked
            check_installation(directory, path, instance, migrating=True)
            upgrade_locked(path)
            return
        if mode == "--serve":
            check_installation(directory, path, instance)
        run(directory, path, port, quota, maximum, mode)


def run(directory, path, port, quota, maximum, mode=None):
    if store.initialize_locked(path, quota):
        if mode == "--serve":
            raise SystemExit(translate("migration.integrity"))
        print(translate("server.setup"))
        while True:
            login = input(translate("server.login")).strip()
            password = getpass.getpass(translate("server.password"))
            if password != getpass.getpass(translate("server.repeat")):
                print(translate("server.mismatch"))
                continue
            try:
                with store.transaction(path) as db:
                    if not db.execute("SELECT 1 FROM users").fetchone():
                        store.add_user(db, login, password, True)
                break
            except HTTPException as error:
                print(translate(error.detail))
        del password
    cert, key = certificate(directory)
    print(translate("server.certificate", path=cert.resolve()))
    print(translate("server.hash", digest=hashlib.sha256(cert.read_bytes()).hexdigest()))
    if mode == "--init":
        return
    print(translate("server.address", port=port), flush=True)
    # Proactor calls shutdown() even after the client resets TCP.
    loop = "asyncio:SelectorEventLoop" if os.name == "nt" else "auto"
    uvicorn.run(application(path, quota, maximum), host="127.0.0.1", port=port, loop=loop,
                ssl_certfile=str(cert), ssl_keyfile=str(key), access_log=False,
                proxy_headers=False, ws="none", log_level="warning")
    print(translate("server.stopped"), flush=True)


if __name__ == "__main__":
    main(*sys.argv[1:])
