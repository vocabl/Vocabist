"""Session token storage (session_tokens.py): only SHA-256 hashes are stored, sessions
from before the change keep working and are upgraded once, revocation and expiry still
work, and raw tokens never reach storage, logs or responses other than the sign-in.
In process, test repository; no database (tests/test_pg_session_tokens.py covers SQL)."""
import asyncio
import copy
import hashlib
import logging
import os
import sys
from datetime import timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import password_reset  # noqa: E402
import server  # noqa: E402
import session_tokens as st  # noqa: E402
from passwords import hash_password  # noqa: E402

PASSWORD = "correct-horse-1"


class Repo:
    def __init__(self):
        self.users = {"u1": {"user_id": "u1", "email": "a@example.test", "name": "A", "tier": "free",
                             "onboarded": True, "password_hash": hash_password(PASSWORD)}}
        self.sessions = {}
        self.events = []
        self.lookups = []
        self.rehashes = 0

    async def get_user_by_email(self, email):
        return copy.deepcopy(next((u for u in self.users.values() if u["email"] == email), None))

    async def get_user_by_id(self, uid):
        return copy.deepcopy(self.users.get(uid))

    async def update_user(self, uid, upd):
        self.users[uid].update(upd)

    async def create_session(self, doc):
        self.sessions[doc["session_token"]] = dict(doc)

    async def get_session(self, token):
        self.lookups.append(token)
        await asyncio.sleep(0)                       # let concurrent requests interleave
        return copy.deepcopy(self.sessions.get(token))

    async def rehash_session(self, raw, hashed):
        await asyncio.sleep(0)
        if raw in self.sessions:                      # one conditional update, like SQL
            row = self.sessions.pop(raw)
            self.sessions[hashed] = {**row, "session_token": hashed}
            self.rehashes += 1

    async def delete_session(self, token):
        self.sessions.pop(token, None)

    async def delete_user_sessions(self, uid):
        for t in [t for t, s in self.sessions.items() if s["user_id"] == uid]:
            del self.sessions[t]

    async def delete_user_sessions_except(self, uid, keep):
        for t in [t for t, s in self.sessions.items() if s["user_id"] == uid and t != keep]:
            del self.sessions[t]

    async def log_event(self, uid, ev, props):
        self.events.append((uid, ev, props))


@pytest.fixture
def env(monkeypatch):
    repo = Repo()
    monkeypatch.setattr(server, "repo", repo)
    password_reset.reset_rate_limits()
    server.app.dependency_overrides.clear()
    yield TestClient(server.app), repo
    password_reset.reset_rate_limits()


def bearer(t):
    return {"Authorization": f"Bearer {t}"}


def login(client):
    r = client.post("/api/auth/login", json={"email": "a@example.test", "password": PASSWORD})
    assert r.status_code == 200
    return r.json()["token"]


def legacy_session(repo, token, days=7):
    repo.sessions[token] = {"session_token": token, "user_id": "u1",
                            "created_at": server.now_utc(), "expires_at": server.now_utc() + timedelta(days=days)}


def test_format_and_hash():
    t = st.new_token()
    assert len(t) == 43 and ":" not in t and st.new_token() != t
    assert st.hash_token(t) == "h1:" + hashlib.sha256(t.encode()).hexdigest() and st.is_hashed(st.hash_token(t))
    assert not st.is_hashed(t)


def test_new_sessions_store_only_the_hash(env):
    client, repo = env
    token = login(client)
    assert list(repo.sessions) == [st.hash_token(token)] and token not in str(repo.sessions)
    assert client.get("/api/auth/me", headers=bearer(token)).status_code == 200
    assert repo.lookups == [st.hash_token(token)]            # one indexed lookup, no raw lookup


def test_legacy_session_works_and_is_upgraded_once(env):
    client, repo = env
    old = st.new_token()
    legacy_session(repo, old)
    assert client.get("/api/auth/me", headers=bearer(old)).status_code == 200
    assert list(repo.sessions) == [st.hash_token(old)] and repo.rehashes == 1
    assert client.get("/api/auth/me", headers=bearer(old)).status_code == 200   # now via the hash
    assert repo.rehashes == 1


def test_concurrent_requests_with_one_legacy_token_all_succeed(env):
    _, repo = env
    old = st.new_token()
    legacy_session(repo, old)

    async def many():
        return await asyncio.gather(*(st.lookup_session(repo, old) for _ in range(20)))
    results = asyncio.run(many())
    assert all(r and r["user_id"] == "u1" for r in results)
    assert list(repo.sessions) == [st.hash_token(old)] and repo.rehashes == 1


def test_expired_revoked_invalid_and_leaked_hash(env):
    client, repo = env
    expired = st.new_token()
    legacy_session(repo, expired, days=-1)
    assert client.get("/api/auth/me", headers=bearer(expired)).json()["detail"] == "Session expired"
    token = login(client)
    for bad in ("", "x" * 600, "not-a-session", st.hash_token(token)):    # a stored hash is not a token
        assert client.get("/api/auth/me", headers=bearer(bad)).status_code == 401, bad[:10]
    assert client.post("/api/auth/logout", headers=bearer(token)).status_code == 200
    assert st.hash_token(token) not in repo.sessions
    assert client.get("/api/auth/me", headers=bearer(token)).status_code == 401       # revoked


def test_logout_ends_a_legacy_session_too(env):
    client, repo = env
    old = st.new_token()
    legacy_session(repo, old)
    repo.rehash_session = None                                   # upgrade unavailable: row stays raw
    assert client.post("/api/auth/logout", headers=bearer(old)).status_code == 200
    assert old not in repo.sessions and client.get("/api/auth/me", headers=bearer(old)).status_code == 401


def test_password_change_ends_other_sessions_and_keeps_this_one(env):
    client, repo = env
    phone, tablet = login(client), login(client)
    legacy = st.new_token()
    legacy_session(repo, legacy)
    assert phone != tablet                                       # every sign-in gets its own token
    r = client.post("/api/auth/password", headers=bearer(phone),
                    json={"current_password": PASSWORD, "new_password": "another-pass-2"})
    assert r.status_code == 200
    assert client.get("/api/auth/me", headers=bearer(phone)).status_code == 200
    for other in (tablet, legacy):
        assert client.get("/api/auth/me", headers=bearer(other)).status_code == 401


def test_password_reset_ends_every_session(env):
    client, repo = env
    token = login(client)
    asyncio.run(repo.delete_user_sessions("u1"))                 # what password_reset.confirm does
    assert client.get("/api/auth/me", headers=bearer(token)).status_code == 401


def test_raw_tokens_never_logged_or_echoed(env, caplog):
    client, repo = env
    caplog.set_level(logging.DEBUG)
    token = login(client)
    old = st.new_token()
    legacy_session(repo, old)
    for t in (token, old, "wrong-token-value-123"):
        r = client.get("/api/auth/me", headers=bearer(t))
        assert t not in r.text
    client.post("/api/auth/logout", headers=bearer(token))
    for t in (token, old, "wrong-token-value-123"):
        assert t not in caplog.text and st.hash_token(t) not in caplog.text
    assert all(token not in str(e) for e in repo.events)
