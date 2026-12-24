# Author: Vagan Sarukhanov
# Company: Magnetoring LLC (Armenia)
# Email: vagan@magnetoring.am
# Date: 21.12.2026
"""Optional real loopback Nginx exercise using temporary certificates and data."""
import hashlib
import os
from pathlib import Path
import subprocess
import time
from urllib.parse import quote, urlsplit
from xml.etree import ElementTree

import httpx
import pytest

from server.__main__ import certificate
from stage3_lab import Lab, MIB, PROJECT, client, free_port, state


@pytest.mark.skipif(not os.getenv("OB_TEST_NGINX"), reason="Requires a verified portable Nginx")
@pytest.mark.parametrize("protocol", ["api", "webdav"])
def test_verified_proxy(tmp_path, monkeypatch, protocol):
    if protocol == "webdav":
        monkeypatch.setenv("OFFICEBRIDGE_WEBDAV", "1")
    exe = Path(os.environ["OB_TEST_NGINX"]).resolve(strict=True)
    prefix = tmp_path / "proxy"
    prefix.mkdir()
    (prefix / "logs").mkdir()
    (prefix / "temp").mkdir()
    cert, key = certificate(prefix)
    template = (PROJECT / "packaging/server/nginx.conf.example").read_text(encoding="utf-8")
    with Lab(tmp_path, limit=128, quota=5120) as lab:
        port = free_port()
        url = f"https://127.0.0.1:{port}"
        site = (template.replace("listen 443 ssl", f"listen 127.0.0.1:{port} ssl")
                .replace("exchange.example.invalid", "127.0.0.1")
                .replace("/etc/officebridge/public-chain.pem", cert.as_posix())
                .replace("/etc/officebridge/public-key.pem", key.as_posix())
                .replace("127.0.0.1:18443", f"127.0.0.1:{urlsplit(lab.url).port}"))
        args = [str(exe), "-p", prefix.as_posix()+"/", "-c", "nginx.conf"]
        for trust in ((lab.cert,) if protocol == "webdav" else (cert, lab.cert)):
            config = site.replace("/etc/officebridge/backend.crt", trust.as_posix())
            (prefix / "nginx.conf").write_text("events {}\nhttp {\n" + config + "\n}\n", encoding="utf-8")
            subprocess.run([*args, "-t"], cwd=prefix, check=True, timeout=15)
            process = subprocess.Popen(args, cwd=prefix)
            try:
                with client(url, cert) as c:
                    for _ in range(120):
                        assert process.poll() is None
                        try:
                            reply = c.get("/locales")
                            break
                        except httpx.ConnectError:
                            time.sleep(.05)
                    else:
                        pytest.fail("No TLS listener")
                    if trust == cert:
                        assert reply.status_code == 502
                        continue
                    reply.raise_for_status()
                    if protocol == "webdav":
                        c.auth = ("admin", lab.password)
                        assert c.options("/dav/").headers["ms-author-via"] == "DAV"
                        assert c.request("PROPFIND", "/dav/", headers={"Depth": "1"}).status_code == 207
                        payload = os.urandom(2*MIB)
                        folder = quote("/dav/Рабочая папка")
                        dest = folder + "/" + quote("Отчёт 1 + #50%.bin")
                        c.request("MKCOL", folder).raise_for_status()
                        c.put("/dav/proxy%20file.bin", content=payload).raise_for_status()
                        c.request("MOVE", "/dav/proxy%20file.bin",
                                  headers={"Destination": url + dest}).raise_for_status()
                        listing = c.request("PROPFIND", folder, headers={"Depth": "1"}).raise_for_status()
                        assert dest in {e.text for e in ElementTree.fromstring(listing.content).iter("{DAV:}href")}
                        assert c.head(dest).headers["content-length"] == str(len(payload))
                        assert c.get(dest, headers={"Translate": "f"}).content == payload
                        continue
                    c.headers["Origin"] = url
                    c.post("/api/login", json={"login": "admin", "password": lab.password}).raise_for_status()
                    assert c.get("/api/compatibility").json()["api_max"] == 1
                    status = state(c)
                    assert status["max_file"] == 128*MIB and status["quota"] == 5120*MIB
                    source = tmp_path / "sample"
                    with source.open("wb") as stream:
                        for _ in range(128):
                            stream.write(os.urandom(MIB))
                    with source.open("rb") as stream:
                        digest = hashlib.file_digest(stream, "sha256").hexdigest()
                    headers = {"X-Name": "sample", "X-SHA256": digest}
                    start = time.monotonic()
                    with source.open("rb") as stream:
                        if os.getenv("OB_SLOW_UPLOAD") == "1":
                            def paced():
                                while block := stream.read(MIB):
                                    time.sleep(.8)
                                    yield block

                            response = c.post("/api/upload", content=paced(), timeout=30,
                                              headers={**headers, "Content-Length": str(128*MIB)})
                            assert time.monotonic() - start > 100
                        else:
                            response = c.post("/api/upload", content=stream, headers=headers)
                    assert response.raise_for_status().json()["sha"] == digest
                    row, = state(c)["entries"]
                    assert row["size"] == 128*MIB and row["sha"] == digest
                    mid = time.monotonic()
                    saved = tmp_path / "download"
                    with c.stream("GET", f"/api/file/{row['id']}") as response, saved.open("wb") as out:
                        assert response.raise_for_status().headers["x-sha256"] == digest
                        for block in response.iter_bytes():
                            out.write(block)
                    end = time.monotonic()
                    with saved.open("rb") as stream:
                        assert hashlib.file_digest(stream, "sha256").hexdigest() == digest
                    assert saved.stat().st_size == 128*MIB
                    print("Verified", digest, "upload", round(mid-start, 3), "download", round(end-mid, 3))
                    with source.open("ab") as stream:
                        stream.write(b"x")
                    with source.open("rb") as stream:
                        assert c.post("/api/upload", headers=headers, content=stream).status_code == 413
                    assert len(state(c)["entries"]) == 1
            finally:
                if process.poll() is None:
                    subprocess.run([*args, "-s", "quit"], cwd=prefix, check=True, timeout=15)
                    process.wait(30)
