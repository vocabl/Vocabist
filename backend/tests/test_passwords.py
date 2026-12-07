"""Password hashing without passlib: compatibility and API regression tests."""
import copy
import os
import sys

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import passwords  # noqa: E402
import server  # noqa: E402

# Created with the previous production stack (passlib 1.7.4 CryptContext
# schemes=["bcrypt"], bcrypt 4.1.3, cost 12) for this synthetic password.
LEGACY_PASSWORD = "poc-synthetic-Passw0rd!"
LEGACY_HASH = "$2b$12$5CvyCsX9YJJ1rcFOLfTCAe9vp1VCtRtXk7Bhj4dg5JXfUVcyln3tK"


# ------------------------------------------------------------------ unit
def test_legacy_passlib_hash_still_verifies():
    assert passwords.verify_password(LEGACY_PASSWORD, LEGACY_HASH)


def test_wrong_password_rejected():
    assert not passwords.verify_password("not-the-password", LEGACY_HASH)


def test_new_hash_keeps_format_and_cost():
    h = passwords.hash_password("fresh-password-1")
    assert h.startswith("$2b$12$") and len(h) == 60
    assert passwords.verify_password("fresh-password-1", h)
    assert not passwords.verify_password("fresh-password-2", h)


@pytest.mark.parametrize("bad", [None, "", "not-a-hash", "$2b$12$short", "$1$abc$def", 12345])
def test_invalid_stored_hash_fails_safely(bad):
    assert passwords.verify_password("whatever-1", bad) is False


def test_empty_password_never_verifies():
    assert not passwords.verify_password("", LEGACY_HASH)
    assert not passwords.verify_password(None, LEGACY_HASH)


def test_72_byte_limit_is_enforced_not_truncated():
    ok = "a" * 72
    too_long = "a" * 73
    h = passwords.hash_password(ok)
    assert passwords.verify_password(ok, h)
    with pytest.raises(passwords.PasswordTooLong):
        passwords.hash_password(too_long)
    # A 73-byte input must not "match" the hash of its first 72 bytes.
    assert passwords.verify_password(too_long, h) is False


def test_limit_counts_utf8_bytes_not_characters():
    pw = "é" * 36  # 72 bytes
    assert passwords.password_byte_length(pw) == 72
    assert passwords.verify_password(pw, passwords.hash_password(pw))
    with pytest.raises(passwords.PasswordTooLong):
        passwords.hash_password("é" * 37)  # 74 bytes


# ------------------------------------------------------------------ API
class AuthRepo:
    def __init__(self):
        self.users = {"u1": {"user_id": "u1", "email": "legacy@x.org", "name": "Legacy", "tier": "free",
                             "password_hash": LEGACY_HASH}}
        self.sessions = {}
        self.events = []

    async def get_user_by_email(self, email):
        return copy.deepcopy(next((u for u in self.users.values() if u["email"] == email), None))

    async def get_user_by_id(self, uid):
        return copy.deepcopy(self.users.get(uid))

    async def create_user(self, doc):
        self.users[doc["user_id"]] = dict(doc)

    async def update_user(self, uid, upd):
        self.users[uid].update(upd)

    async def create_session(self, doc):
        self.sessions[doc["session_token"]] = dict(doc)

    async def get_session(self, token):
        return copy.deepcopy(self.sessions.get(token))

    async def delete_user_sessions_except(self, uid, keep):
        for t in [t for t, s in self.sessions.items() if s["user_id"] == uid and t != keep]:
            del self.sessions[t]

    async def log_event(self, uid, ev, props):
        self.events.append((uid, ev))

    async def delete_user_account(self, uid):
        self.users.pop(uid, None)
        return {"users": 1}


@pytest.fixture
def api(monkeypatch):
    repo = AuthRepo()
    monkeypatch.setattr(server, "repo", repo)
    yield TestClient(server.app), repo


def _bearer(token):
    return {"Authorization": f"Bearer {token}"}


def test_existing_user_logs_in_with_legacy_hash(api):
    client, repo = api
    r = client.post("/api/auth/login", json={"email": "legacy@x.org", "password": LEGACY_PASSWORD})
    assert r.status_code == 200 and r.json()["token"]
    import session_tokens
    s = repo.sessions[session_tokens.hash_token(r.json()["token"])]     # only the hash is stored
    assert r.json()["token"] not in repo.sessions
    assert (s["expires_at"] - s["created_at"]).days == 7  # 7-day sessions preserved


def test_login_wrong_and_overlong_passwords_are_401_not_500(api):
    client, _ = api
    assert client.post("/api/auth/login", json={"email": "legacy@x.org", "password": "nope"}).status_code == 401
    assert client.post("/api/auth/login", json={"email": "legacy@x.org", "password": "x" * 200}).status_code == 401


def test_repeated_failed_sign_ins_are_limited_per_address(api):
    import password_reset
    client, _ = api
    password_reset.reset_rate_limits()
    try:
        for _ in range(10):
            assert client.post("/api/auth/login", json={"email": "legacy@x.org", "password": "guess"}).status_code == 401
        r = client.post("/api/auth/login", json={"email": "legacy@x.org", "password": LEGACY_PASSWORD})
        assert r.status_code == 429 and int(r.headers["Retry-After"]) > 0     # even the right password waits
        assert "sign-in attempts" in r.json()["detail"]
        # another address is not affected by this one's failures
        assert client.post("/api/auth/login", json={"email": "new@x.org", "password": "guess"}).status_code == 401
    finally:
        password_reset.reset_rate_limits()
    assert client.post("/api/auth/login", json={"email": "legacy@x.org", "password": LEGACY_PASSWORD}).status_code == 200


def test_register_hashes_with_bcrypt_and_rejects_overlong(api):
    client, repo = api
    r = client.post("/api/auth/register", json={"email": "new@x.org", "password": "brand-new-1", "name": "N"})
    assert r.status_code == 200
    new = next(u for u in repo.users.values() if u["email"] == "new@x.org")
    assert new["password_hash"].startswith("$2b$12$")
    assert client.post("/api/auth/login", json={"email": "new@x.org", "password": "brand-new-1"}).status_code == 200
    r2 = client.post("/api/auth/register", json={"email": "long@x.org", "password": "y" * 73, "name": "L"})
    assert r2.status_code == 422 and "72 bytes" in r2.text


def test_password_change_flow(api):
    client, repo = api
    token = client.post("/api/auth/login", json={"email": "legacy@x.org", "password": LEGACY_PASSWORD}).json()["token"]
    bad = client.post("/api/auth/password", headers=_bearer(token),
                      json={"current_password": "wrong", "new_password": "changed-pass-1"})
    assert bad.status_code == 400
    too_long = client.post("/api/auth/password", headers=_bearer(token),
                           json={"current_password": LEGACY_PASSWORD, "new_password": "z" * 73})
    assert too_long.status_code == 422
    ok = client.post("/api/auth/password", headers=_bearer(token),
                     json={"current_password": LEGACY_PASSWORD, "new_password": "changed-pass-1"})
    assert ok.status_code == 200
    h = repo.users["u1"]["password_hash"]
    assert h.startswith("$2b$12$") and passwords.verify_password("changed-pass-1", h)
    assert not passwords.verify_password(LEGACY_PASSWORD, h)


def test_account_delete_requires_correct_password(api):
    client, repo = api
    token = client.post("/api/auth/login", json={"email": "legacy@x.org", "password": LEGACY_PASSWORD}).json()["token"]
    assert client.post("/api/account/delete", headers=_bearer(token), json={"password": "wrong"}).status_code == 403
    assert client.post("/api/account/delete", headers=_bearer(token), json={"password": "x" * 100}).status_code == 403
    assert "u1" in repo.users
    ok = client.post("/api/account/delete", headers=_bearer(token), json={"password": LEGACY_PASSWORD})
    assert ok.status_code == 200 and "u1" not in repo.users


def test_no_passlib_dependency():
    assert not hasattr(server, "pwd_ctx")
