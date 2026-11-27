"""Accounts: the first one is the admin (with the setup code), later ones wait for approval."""

import json

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from hiapp.auth import UserStore
from hiapp.server import create_app

PW = "correct horse"


@pytest.fixture
def store(tmp_path):
    return UserStore(tmp_path / "users.json")


@pytest.fixture
def client(store):
    with TestClient(create_app(users=store)) as c:
        yield c


def _register(c, name, code=""):
    return c.post("/api/auth/register", json={"name": name, "password": PW, "setup_code": code})


def _login(c, name, password=PW):
    return c.post("/api/auth/login", json={"name": name, "password": password})


def _error(r, status, code, args=None):
    assert r.status_code == status, r.text
    body = r.json()
    assert body["code"] == code
    assert body["args"] == (args or {})
    assert isinstance(body["detail"], str) and body["detail"]
    return body["detail"]


def test_api_needs_login(client, store):
    assert _error(client.get("/api/configs"), 401, "login_required") == "Please log in first"
    assert client.get("/").status_code == 200  # the page itself loads, to show the login form
    me = client.get("/api/auth/me").json()
    assert me == {"required": True, "user": None, "first": True}


def test_first_account_needs_setup_code_and_is_admin(client, store):
    assert _error(_register(client, "alice", "wrong"), 403, "setup_code") == (
        "The first account is the admin; enter the setup code printed in the server terminal")
    r = _register(client, "alice", store.setup_code)
    assert r.status_code == 200 and r.json()["admin"] and r.json()["approved"]
    assert _login(client, "alice").status_code == 200
    assert client.get("/api/configs").status_code == 200
    assert client.get("/api/auth/me").json()["user"]["name"] == "alice"


def test_later_accounts_wait_for_approval(client, store):
    _register(client, "alice", store.setup_code)
    r = _register(client, "bob")
    assert r.status_code == 200 and not r.json()["approved"] and not r.json()["admin"]
    assert _error(_register(client, "BOB"), 409, "name_taken") == "That username is taken"
    assert _error(_login(client, "bob"), 403, "pending") == (
        "This account is waiting for admin approval")

    with TestClient(create_app(users=store)) as bob:
        _login(client, "alice")
        assert client.post("/api/auth/users/bob/approve").status_code == 200
        assert _login(bob, "bob").status_code == 200
        assert bob.get("/api/configs").status_code == 200
        assert _error(bob.get("/api/auth/users"), 403, "admin_only") == (  # not an admin
            "Only admins can manage users")

        # Removing bob ends his login at once.
        assert client.delete("/api/auth/users/bob").status_code == 200
        assert bob.get("/api/configs").status_code == 401
    assert _error(client.delete("/api/auth/users/alice"), 400, "delete_self") == (
        "You can't delete yourself")
    assert _error(client.delete("/api/auth/users/carol"), 404, "no_user") == "No such user"
    assert _error(client.post("/api/auth/users/carol/approve"), 404, "no_user")


def test_bad_name_and_short_password(client, store):
    r = client.post("/api/auth/register", json={"name": "a b", "password": PW})
    assert _error(r, 400, "bad_name") == "Username: 1 to 32 letters, digits, or _ . -"
    r = client.post("/api/auth/register", json={"name": "alice", "password": "short"})
    assert _error(r, 400, "short_password", {"min": 8}) == (
        "Password must be at least 8 characters")


def test_wrong_password_and_lockout(client, store):
    _register(client, "alice", store.setup_code)
    for _ in range(5):
        assert _error(_login(client, "alice", "nope nope"), 401, "bad_login") == (
            "Wrong username or password")
    assert _error(_login(client, "alice"), 429, "rate_limited") == (
        "Too many failed attempts; try again in a few minutes")
    assert _error(_login(client, "nobody"), 401, "bad_login")


def test_logout_and_websocket(client, store):
    _register(client, "alice", store.setup_code)
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("/api/stream") as ws:
            ws.receive_json()
    _login(client, "alice")
    with client.websocket_connect("/api/stream") as ws:
        assert ws.receive_json()["type"] == "idle"
    client.post("/api/auth/logout")
    assert client.get("/api/configs").status_code == 401


def test_store_keeps_hashes_not_secrets(tmp_path, store):
    store.register("alice", PW, store.setup_code)
    sid = store.login("alice", PW)
    text = (tmp_path / "users.json").read_text()
    assert PW not in text and sid not in text
    assert (tmp_path / "users.json").stat().st_mode & 0o077 == 0
    # A restart keeps accounts and logins.
    again = UserStore(tmp_path / "users.json")
    assert again.user_for(sid)["name"] == "alice"
    assert json.loads(text)["users"]["alice"]["admin"] is True


def test_no_accounts_on_localhost():
    with TestClient(create_app()) as c:
        assert c.get("/api/configs").status_code == 200
        assert c.get("/api/auth/me").json() == {"required": False, "user": None}
