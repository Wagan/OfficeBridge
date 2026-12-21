# Author: Vagan Sarukhanov
# Company: Magnetoring LLC (Armenia)
# Email: vagan@magnetoring.am
# Date: 21.12.2026
"""A6. Payload limits, logical quota and bounded disk-error injection."""
import errno
import hashlib
import os
from pathlib import Path
import time

import httpx
import pytest
from playwright.sync_api import sync_playwright

from agent import desktop
from server import objects
from stage3_lab import Lab, MIB, browser_page, sha, state, upload, verify


def test_a6_quota_including_pending_and_trash(admin):
    upload(admin, "trash", b"t"*192).raise_for_status()
    key = state(admin)["entries"][0]["id"]
    admin.post("/api/trash", json={"id": key}).raise_for_status()
    state(admin)
    upload(admin, "active", b"a"*128).raise_for_status()
    before = state(admin)
    key = next(x["id"] for x in before["entries"] if not x["trash"])
    available = before["quota"] - before["used"]
    assert available == 704
    assert upload(admin, "active", b"x"*(available+1), key).status_code == 413
    assert state(admin)["revision"] == before["revision"]
    assert admin.get(f"/api/file/{key}").content == b"a"*128
    upload(admin, "active", b"x"*available, key).raise_for_status()
    assert state(admin)["used"] == 896
    upload(admin, "exact", b"x"*128).raise_for_status()
    assert state(admin)["used"] == 1024
    assert upload(admin, "overflow", b"x").status_code == 413


def disk_full(*args):
    raise OSError(errno.ENOSPC, "Synthetic full volume")


@pytest.mark.parametrize("point", ["write", "flush"])
def test_a6_server_disk(admin, service, monkeypatch, point):
    upload(admin, "data", b"original").raise_for_status()
    before = state(admin)
    key = before["entries"][0]["id"]
    root = service[3].parent / "objects"
    prior = set(root.iterdir())
    with monkeypatch.context() as patch:
        if point == "flush":
            patch.setattr(objects.os, "fsync", disk_full)
        else:
            patch.setattr(objects.Pending, "write", disk_full)
        response = upload(admin, "data", b"replacement", key)
        assert response.status_code == 503 and response.json()["message_id"] == "error.storage"
    assert set(root.iterdir()) == prior
    assert state(admin)["revision"] == before["revision"]
    assert admin.get(f"/api/file/{key}").content == b"original"
    upload(admin, "data", b"replacement", key).raise_for_status()
    assert admin.get(f"/api/file/{key}").content == b"replacement"


@pytest.mark.parametrize("point", ["write", "flush"])
def test_a6_agent_disk(tmp_path, monkeypatch, point):
    with Lab(tmp_path) as lab:
        a, c = lab.agent(), lab.admin
        file = a.root / "data"
        file.write_bytes(b"old")
        a.cycle()
        previous = a.state.read_bytes()
        prior = set(a.meta.iterdir())
        upload(c, file.name, b"new", state(c)["entries"][0]["id"]).raise_for_status()
        original = Path.open

        def opened(path, mode="r", *args, **kwargs):
            result = original(path, mode, *args, **kwargs)
            if path.parent == a.meta and mode == "wb":
                result.write = disk_full
            return result

        with monkeypatch.context() as patch:
            if point == "write":
                patch.setattr(Path, "open", opened)
            else:
                patch.setattr(os, "fsync", disk_full)
            with pytest.raises(OSError) as exc:
                a.cycle()
            assert desktop.error_message(exc.value).key == "agent.disk"
        assert set(a.meta.iterdir()) == prior
        assert file.read_bytes() == b"old" and a.state.read_bytes() == previous
        a.cycle()
        verify(c, a, {"data": b"new"})


def create_file(path, size):
    digest = hashlib.sha256()
    block = bytes(range(256)) * 4096
    with path.open("wb") as stream:
        while size:
            part = block[:size]
            stream.write(part)
            digest.update(part)
            size -= len(part)
    return digest.hexdigest()


@pytest.mark.parametrize("limit", [32, 128])
def test_a6_agent_boundary(tmp_path, limit):
    with Lab(tmp_path, limit) as lab:
        a, c = lab.agent(), lab.admin
        file = lab.root / "boundary"
        for delta in (-1, 0, 1):
            size = limit*MIB + delta
            digest = create_file(file, size)
            previous = state(c)
            if delta == 1:
                saved = a.state.read_bytes()
                with pytest.raises(httpx.HTTPStatusError) as err:
                    a.cycle()
                assert err.value.response.status_code == 413
                assert a.state.read_bytes() == saved and state(c)["revision"] == previous["revision"]
                assert state(c)["entries"] == previous["entries"]
                assert not list((lab.data / "objects").glob("*.part"))
                continue
            start = time.monotonic()
            a.cycle()
            row = state(c)["entries"][0]
            assert row["sha"] == digest and row["size"] == size
            # Rebuild from the remote side with deliberately missing confirmed state.
            file.unlink()
            a.state.unlink()
            a.cycle()
            with file.open("rb") as stream:
                assert hashlib.file_digest(stream, "sha256").hexdigest() == digest
            print("Agent round trip", size, round(time.monotonic()-start, 2))


@pytest.mark.parametrize("limit", [32, 128])
def test_a6_browser_boundary(tmp_path, limit):
    with Lab(tmp_path, limit) as lab, sync_playwright() as pw:
        browser = pw.chromium.launch(channel="msedge", headless=True)
        page = browser_page(browser, lab, "alpha")
        errors = []
        page.on("pageerror", lambda exc: errors.append(type(exc).__name__))
        for delta in (-1, 0, 1):
            size = limit*MIB + delta
            path = tmp_path / f"payload{size}.bin"
            digest = create_file(path, size)
            before = state(lab.admin)
            start = time.monotonic()
            page.set_input_files("#picker", str(path))
            if delta == 1:
                page.wait_for_selector("#notice")
                assert "File limit" in page.inner_text("#notice")
                assert state(lab.admin)["revision"] == before["revision"]
                continue
            page.wait_for_function("n => state.entries.some(e => e.name === n)", arg=path.name, timeout=120000)
            row = next(e for e in state(lab.admin)["entries"] if e["name"] == path.name)
            assert row["sha"] == digest and row["size"] == size
            print("Edge upload", size, round(time.monotonic()-start, 2))
            # The intercepted 128 MiB response closes the target even with a synthetic
            # route. Verify that save separately in native Edge without interception.
            if delta == 0 and limit == 32:
                start = time.monotonic()
                with page.expect_download(timeout=120000) as download:
                    page.get_by_text(path.name, exact=True).click()
                with download.value.path().open("rb") as stream:
                    assert hashlib.file_digest(stream, "sha256").hexdigest() == digest
                print("Edge download", size, round(time.monotonic()-start, 2))
        assert not errors
        browser.close()
