# Author: Vagan Sarukhanov
# Company: Magnetoring LLC (Armenia)
# Email: vagan@magnetoring.am
# Date: 16.12.2026
import hashlib
import secrets
from urllib.parse import quote

import httpx
import pytest


def state(c):
    data = c.get("/api/state").json()
    c.headers["X-Revision"] = str(data["revision"])
    return data


def upload(c, data=b"abc", name="Документ.txt", parent=0, replace=0, sha=None):
    return c.post("/api/upload", params={"parent": parent, "replace": replace}, content=data,
                  headers={"X-Name": quote(name), "X-SHA256": sha or hashlib.sha256(data).hexdigest()})


def test_tls_and_login(client, service):
    with pytest.raises(httpx.ConnectError):
        httpx.get(service[0], trust_env=False)
    assert 'data-i18n="web.signin"' in client.get("/").text
    assert "Вход" in client.get("/locales").json()["ru"]["messages"]["web.signin"]
    for asset in ("app.js", "style.css"):
        assert client.get("/web/" + asset).status_code == 200
    assert client.get("/api/state").status_code == 401
    assert client.get("/api/file/1").status_code == 401
    assert client.post("/api/login", json={}).status_code == 401
    assert client.post("/api/login", headers={"Origin": "https://example.invalid"}).status_code == 403
    client.headers.clear()
    assert client.post("/api/login").status_code == 403


def test_roles_and_revocation(admin, service):
    creds = {"login": "тест", "password": secrets.token_hex(10)}
    assert admin.post("/api/user", json=creds).status_code == 200
    key = state(admin)["users"][-1]["id"]
    with httpx.Client(base_url=service[0], verify=service[1], trust_env=False,
                      headers={"X-OfficeBridge": "1"}) as c:
        assert c.post("/api/login", json=creds).status_code == 200
        assert "users" not in state(c)
        assert upload(c).status_code == 200
        assert state(admin)["entries"][0]["name"] == "Документ.txt"
        for op in ("toggle", "token", "revoke", "user", "purge", "heartbeat"):
            assert c.post("/api/" + op).status_code == 403
        assert admin.post("/api/toggle", json={"id": key}).status_code == 200
        assert c.get("/api/state").status_code == 401
        assert c.post("/api/login", json=creds).status_code == 401
    admin.post("/api/logout")
    assert admin.get("/api/state").status_code == 401


def test_agent_token(admin):
    token = admin.post("/api/token").json()["token"]
    auth = {"Authorization": "Bearer " + token}
    assert admin.post("/api/heartbeat", headers=auth).status_code == 200
    assert state(admin)["seen"]
    assert token not in admin.get("/api/state").text
    assert admin.post("/api/user", headers=auth).status_code == 403
    assert "events" not in admin.get("/api/state", headers=auth).json()
    admin.post("/api/revoke")
    assert admin.get("/api/state", headers=auth).status_code == 401


def test_agent_exchange_and_rotation(admin, service):
    with httpx.Client(base_url=service[0], verify=service[1], trust_env=False,
                      headers={"X-OfficeBridge": "1"}) as agent:
        token = admin.post("/api/token").json()["token"]
        agent.headers["Authorization"] = "Bearer " + token
        assert state(agent)["revision"] == 0
        assert upload(agent, b"from agent").status_code == 200
        key = state(admin)["entries"][0]["id"]
        assert admin.get(f"/api/file/{key}").content == b"from agent"
        assert upload(admin, b"from web", replace=key).status_code == 200
        assert upload(agent, b"stale", replace=key).status_code == 409
        assert agent.get(f"/api/file/{key}").content == b"from web"
        admin.post("/api/token")
        assert agent.get("/api/state").status_code == 401


def test_independent_trash_items(admin):
    admin.post("/api/mkdir", json={"name": "Папка"})
    root = state(admin)["entries"][0]["id"]
    upload(admin, parent=root)
    child = state(admin)["entries"][1]["id"]
    for key in [child, root]:
        assert admin.post("/api/trash", json={"id": key}).status_code == 200
        state(admin)
    assert admin.post("/api/restore", json={"id": child}).status_code == 404
    assert admin.post("/api/purge", json={"id": root, "confirm": "Папка"}).status_code == 200
    state(admin)
    assert admin.post("/api/restore", json={"id": child}).status_code == 200
    assert admin.get(f"/api/file/{child}").content == b"abc"


@pytest.mark.parametrize("name", ["../a", "C:foo", "a/b", "b\\c", "NUL.txt", "foo.", "..",
                                  "COM1", "bad ", "a:b", "a\x00b", "x"*256])
def test_paths(admin, name):
    assert admin.post("/api/mkdir", json={"name": name}).status_code == 400
    assert upload(admin, name=name).status_code == 400


def test_files_and_conflict(admin):
    assert upload(admin, b"").status_code == 200
    assert upload(admin, name="другой").status_code == 409
    key = state(admin)["entries"][0]["id"]
    assert upload(admin, name="ДОКУМЕНТ.TXT").status_code == 409
    assert upload(admin, replace=key, sha="bad").status_code == 400
    assert admin.get(f"/api/file/{key}").content == b""
    assert upload(admin, replace=key).status_code == 200
    assert upload(admin, b"wrong", replace=key).status_code == 409
    assert admin.get(f"/api/file/{key}").content == b"abc"
    assert state(admin)["used"] == 3
    assert admin.post("/api/rename", json={"id": key, "name": "новый"}).status_code == 200
    assert state(admin)["entries"][0]["name"] == "новый"


def test_trash_and_quota(admin):
    assert admin.post("/api/mkdir", json={"name": "Офис"}).status_code == 200
    root = state(admin)["entries"][0]["id"]
    assert upload(admin, b"a"*801, parent=root).status_code == 413
    assert upload(admin, b"a"*750, parent=root).status_code == 200
    child = state(admin)["entries"][1]["id"]
    assert admin.post("/api/trash", json={"id": root}).status_code == 200
    assert state(admin)["used"] == 750
    assert admin.get(f"/api/file/{child}").status_code == 404
    assert upload(admin, b"x"*300).status_code == 413
    assert admin.post("/api/mkdir", json={"name": "Офис"}).status_code == 200
    state(admin)
    assert admin.post("/api/restore", json={"id": root}).status_code == 409
    assert admin.post("/api/restore", json={"id": root, "name": "Архив"}).status_code == 200
    assert admin.get(f"/api/file/{child}").content == b"a"*750
    state(admin)
    admin.post("/api/trash", json={"id": root})
    state(admin)
    assert admin.post("/api/purge", json={"id": root}).status_code == 400
    assert admin.post("/api/purge", json={"id": root, "confirm": "Архив"}).status_code == 200
    assert state(admin)["used"] == 0
