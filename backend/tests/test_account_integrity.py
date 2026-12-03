"""Account deletion, auth/ownership and session-token checks, in process.

The real FastAPI routes (register, login, me, logout, account delete) run
against an in-memory multi-user repository. No network, no real database and
no real student accounts are touched."""
import asyncio
import copy
import json
import os
import sys
from datetime import timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import server  # noqa: E402
from ai import state_store  # noqa: E402
from db.base import DatabaseRepository  # noqa: E402

USER_DATA_TABLES = DatabaseRepository.USER_DATA_TABLES


class MultiRepo:
    """Just enough of the repository for auth + account deletion, keyed by user."""

    def __init__(self):
        self.users = {}
        self.sessions = {}
        self.tables = {t: [] for t in USER_DATA_TABLES if t != "user_sessions"}
        self.delete_calls = 0

    async def get_user_by_email(self, email):
        return next((copy.deepcopy(u) for u in self.users.values() if u["email"] == email), None)

    async def get_user_by_id(self, uid): return copy.deepcopy(self.users.get(uid))
    async def create_user(self, doc): self.users[doc["user_id"]] = copy.deepcopy(doc)
    async def create_session(self, doc): self.sessions[doc["session_token"]] = copy.deepcopy(doc)
    async def get_session(self, token): return copy.deepcopy(self.sessions.get(token))
    async def delete_session(self, token): self.sessions.pop(token, None)

    def seed(self, uid):
        for t in self.tables:
            self.tables[t].append({"user_id": uid, "table": t})

    def rows(self, uid):
        n = sum(1 for rows in self.tables.values() for r in rows if r["user_id"] == uid)
        return n + sum(1 for s in self.sessions.values() if s["user_id"] == uid)

    async def delete_user_account(self, uid):
        self.delete_calls += 1
        removed = {"user_sessions": 0}
        for tok in [k for k, s in self.sessions.items() if s["user_id"] == uid]:
            self.sessions.pop(tok)
            removed["user_sessions"] += 1
        for t, rows in self.tables.items():
            keep = [r for r in rows if r["user_id"] != uid]
            removed[t] = len(rows) - len(keep)
            self.tables[t] = keep
        removed["users"] = 1 if self.users.pop(uid, None) else 0
        return removed


@pytest.fixture
def env(monkeypatch, tmp_path):
    repo = MultiRepo()
    monkeypatch.setattr(server, "repo", repo)
    server.app.dependency_overrides.clear()
    old_dir = state_store._DIR
    state_store.configure(str(tmp_path))
    client = TestClient(server.app)
    yield client, repo
    state_store.configure(old_dir)


def _register(client, email, password="secret123"):
    r = client.post("/api/auth/register", json={"email": email, "password": password, "name": "Test"})
    assert r.status_code == 200, r.text
    return r.json()["token"], r.json()["user"]["user_id"]


def _h(token): return {"Authorization": f"Bearer {token}"}


def test_wrong_password_does_not_delete(env):
    client, repo = env
    tok, uid = _register(client, "del-a@vocabist.app")
    repo.seed(uid)
    for body in ({"password": "wrong-pass"}, {}, {"confirm_email": "del-a@vocabist.app"}):
        r = client.post("/api/account/delete", json=body, headers=_h(tok))
        assert r.status_code == 403
    assert uid in repo.users and repo.rows(uid) > 0 and repo.delete_calls == 0


def test_delete_requires_a_session(env):
    client, repo = env
    _, uid = _register(client, "del-b@vocabist.app")
    assert client.post("/api/account/delete", json={"password": "secret123"}).status_code == 401
    assert client.post("/api/account/delete", json={"password": "secret123"}, headers=_h("not-a-token")).status_code == 401
    assert uid in repo.users


def test_delete_removes_only_the_signed_in_user(env):
    client, repo = env
    tok_a, a = _register(client, "del-c@vocabist.app")
    tok_b, b = _register(client, "del-d@vocabist.app")
    repo.seed(a)
    repo.seed(b)
    # AI usage log: A's lines are anonymised, B's are kept
    with open(state_store._USAGE_PATH, "w") as f:
        f.write(json.dumps({"user_id": a, "tokens": 5}) + "\n" + json.dumps({"user_id": b, "tokens": 7}) + "\n")
    server._RECENT_ATTEMPTS[(a, "x1")] = {"correct": True}
    server._RECENT_ATTEMPTS[(b, "x2")] = {"correct": True}
    # a body can never name another user: extra fields are ignored, ownership is the token
    r = client.post("/api/account/delete", json={"password": "secret123", "user_id": b}, headers=_h(tok_a))
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["deleted"] is True and out["removed"]["users"] == 1 and out["removed"]["ai_usage_log_anonymised"] == 1
    assert a not in repo.users and repo.rows(a) == 0
    assert b in repo.users and repo.rows(b) == len(repo.tables) + 1      # B's data + B's session untouched
    lines = [json.loads(x) for x in open(state_store._USAGE_PATH)]
    assert lines == [{"user_id": None, "tokens": 5}, {"user_id": b, "tokens": 7}]
    assert (a, "x1") not in server._RECENT_ATTEMPTS and (b, "x2") in server._RECENT_ATTEMPTS
    # A's old token no longer works and A cannot sign in again
    assert client.get("/api/auth/me", headers=_h(tok_a)).status_code == 401
    assert client.post("/api/auth/login", json={"email": "del-c@vocabist.app", "password": "secret123"}).status_code == 401
    assert client.get("/api/auth/me", headers=_h(tok_b)).status_code == 200
    server._RECENT_ATTEMPTS.clear()


def test_google_account_confirms_with_email(env):
    client, repo = env
    uid = "user_google1"
    repo.users[uid] = {"user_id": uid, "email": "g@vocabist.app", "name": "G", "password_hash": None,
                       "tier": "free", "onboarded": True}
    tok = "tok_google_1"
    repo.sessions[tok] = {"session_token": tok, "user_id": uid, "expires_at": server.now_utc() + timedelta(days=1)}
    assert client.post("/api/account/delete", json={"password": "anything"}, headers=_h(tok)).status_code == 403
    assert client.post("/api/account/delete", json={"confirm_email": "other@vocabist.app"}, headers=_h(tok)).status_code == 403
    r = client.post("/api/account/delete", json={"confirm_email": " G@Vocabist.app "}, headers=_h(tok))
    assert r.status_code == 200 and uid not in repo.users


def test_incomplete_delete_is_reported(env, monkeypatch):
    client, repo = env
    tok, uid = _register(client, "del-e@vocabist.app")

    async def broken(u):
        repo.delete_calls += 1
        return {"users": 0}                     # store claims success but the user is still there
    monkeypatch.setattr(repo, "delete_user_account", broken)
    r = client.post("/api/account/delete", json={"password": "secret123"}, headers=_h(tok))
    assert r.status_code == 500 and uid in repo.users

    async def failing(u):
        raise RuntimeError("db down")
    monkeypatch.setattr(repo, "delete_user_account", failing)
    r = client.post("/api/account/delete", json={"password": "secret123"}, headers=_h(tok))
    assert r.status_code == 500 and "db down" not in r.text


def test_logout_invalidates_token_and_expired_tokens_fail(env):
    client, repo = env
    tok, uid = _register(client, "del-f@vocabist.app")
    assert client.get("/api/auth/me", headers=_h(tok)).status_code == 200
    assert client.post("/api/auth/logout", headers=_h(tok)).status_code == 200
    assert client.get("/api/auth/me", headers=_h(tok)).status_code == 401
    tok2 = "tok_expired"
    repo.sessions[tok2] = {"session_token": tok2, "user_id": uid, "expires_at": server.now_utc() - timedelta(minutes=1)}
    assert client.get("/api/auth/me", headers=_h(tok2)).status_code == 401
    assert client.get("/api/auth/me").status_code == 401


def test_forget_user_usage_ignores_empty_id(tmp_path):
    old = state_store._DIR
    state_store.configure(str(tmp_path))
    try:
        with open(state_store._USAGE_PATH, "w") as f:
            f.write(json.dumps({"user_id": None}) + "\n")
        assert asyncio.run(state_store.forget_user_usage("")) == 0
        assert asyncio.run(state_store.forget_user_usage("nobody")) == 0
    finally:
        state_store.configure(old)
