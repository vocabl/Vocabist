"""Authentication / authorization regression sweep (audit baseline: 117 of 117 protected API
operations answered 401 without a token). Walks the live route table, so a new route that forgets
its auth dependency fails here. Local only: in-memory repository, dummy environment."""
import asyncio
import os
import re
import sys
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, HERE)

import server  # noqa: E402
import session_tokens  # noqa: E402
from security_fakes import ContentRepo  # noqa: E402

PW = "correct-horse-1"
BASELINE_PROTECTED = 117

# Intentionally public (everything else must demand a valid session). Each has its own protection.
PUBLIC = {
    ("GET", "/api/"), ("GET", "/api/auth/providers"),
    ("POST", "/api/auth/register"), ("POST", "/api/auth/login"), ("POST", "/api/auth/google"),
    ("POST", "/api/auth/password-reset/request"), ("POST", "/api/auth/password-reset/validate"),
    ("POST", "/api/auth/password-reset/confirm"),
    ("POST", "/api/auth/email/verify"),                     # single-use emailed token
    ("GET", "/api/tts/{key}.{ext}"),                        # unguessable 256-bit content hash
    ("POST", "/api/billing/revenuecat/webhook"),            # shared-secret Authorization header
}


def operations():
    spec = server.app.openapi()["paths"]
    for path, ops in spec.items():
        for m in ops:
            if m.upper() in ("GET", "POST", "PUT", "PATCH", "DELETE"):
                yield m.upper(), path


def call(c, method, path, headers=None):
    url = re.sub(r"\{[^}]+\}", "x", path)
    kw = {"json": {}} if method in ("POST", "PUT", "PATCH") else {}
    return c.request(method, url, headers=headers or {}, **kw)


@pytest.fixture(scope="module")
def world():
    repo = ContentRepo()
    repo.add_user("alice", "alice@example.org", PW, verified=True)
    repo.add_user("bob", "bob@example.org", PW, verified=True)
    old = server.repo
    server.repo = repo
    os.environ["RL_LOGIN_FAIL_IP"] = "1000/60"
    c = TestClient(server.app)
    tok = {}
    for n in ("alice", "bob"):
        r = c.post("/api/auth/login", json={"email": f"{n}@example.org", "password": PW})
        tok[n] = {"Authorization": "Bearer " + r.json()["token"]}
    yield c, repo, tok
    server.repo = old
    os.environ.pop("RL_LOGIN_FAIL_IP", None)


def test_the_route_table_still_has_at_least_the_audited_protected_operations(world):
    protected = [(m, p) for m, p in operations() if (m, p) not in PUBLIC and p not in ("/healthz", "/readyz")]
    assert len(protected) >= BASELINE_PROTECTED, len(protected)


def test_every_protected_operation_returns_401_without_a_token(world):
    c, _, _ = world
    bad = []
    n = 0
    for m, p in operations():
        if (m, p) in PUBLIC:
            continue
        r = call(c, m, p)
        n += 1
        if r.status_code != 401:
            bad.append((m, p, r.status_code))
    assert not bad, bad
    assert n >= BASELINE_PROTECTED


@pytest.mark.parametrize("header", [
    {"Authorization": "Bearer "},
    {"Authorization": "Bearer not-a-real-token"},
    {"Authorization": "Bearer " + "A" * 600},
    {"Authorization": "Bearer h1:" + "0" * 64},                    # a stored-hash presented as a token
    {"Authorization": "Basic YWxpY2U6cHc="},
    {"Authorization": "bearer lowercase-scheme"},
    {"X-Authorization": "Bearer x"},
])
def test_invalid_or_malformed_tokens_are_refused_everywhere(world, header):
    c, _, _ = world
    bad = [(m, p, call(c, m, p, header).status_code) for m, p in operations() if (m, p) not in PUBLIC]
    assert all(s == 401 for _, _, s in bad), [b for b in bad if b[2] != 401]


def test_expired_session_is_refused_and_so_is_a_deleted_user(world):
    c, repo, _ = world
    token = "expired-token-for-test-" + "x" * 20
    asyncio.run(repo.create_session({"session_token": session_tokens.hash_token(token), "user_id": "alice",
                                     "created_at": datetime.now(timezone.utc) - timedelta(days=9),
                                     "expires_at": datetime.now(timezone.utc) - timedelta(seconds=1)}))
    h = {"Authorization": "Bearer " + token}
    for path in ("/api/auth/me", "/api/profile", "/api/saved", "/api/entitlements", "/api/admin/me"):
        r = c.get(path, headers=h)
        assert r.status_code == 401 and r.json()["detail"] == "Session expired", path
    ghost = "ghost-token-for-test-" + "x" * 20
    asyncio.run(repo.create_session({"session_token": session_tokens.hash_token(ghost), "user_id": "nobody",
                                     "created_at": datetime.now(timezone.utc), "expires_at": datetime.now(timezone.utc) + timedelta(days=1)}))
    assert c.get("/api/auth/me", headers={"Authorization": "Bearer " + ghost}).status_code == 401


def test_a_logged_out_token_stops_working(world):
    c, repo, _ = world
    t = c.post("/api/auth/login", json={"email": "alice@example.org", "password": PW}).json()["token"]
    h = {"Authorization": "Bearer " + t}
    assert c.get("/api/auth/me", headers=h).status_code == 200
    assert c.post("/api/auth/logout", headers=h).status_code == 200
    assert c.get("/api/auth/me", headers=h).status_code == 401


def test_every_admin_operation_refuses_an_ordinary_signed_in_user(world):
    c, _, tok = world
    admin_ops = [(m, p) for m, p in operations() if p.startswith("/api/admin/") and p != "/api/admin/me"]
    assert len(admin_ops) >= 40
    bad = [(m, p, call(c, m, p, tok["alice"]).status_code) for m, p in admin_ops]
    assert all(s == 403 for _, _, s in bad), [b for b in bad if b[2] != 403]
    assert c.get("/api/admin/me", headers=tok["alice"]).json()["is_admin"] is False


def test_admin_operations_are_not_reachable_with_claims_in_the_request(world):
    c, _, tok = world
    h = {**tok["alice"], "X-Admin": "true", "X-User-Email": "boss@example.org"}
    assert c.get("/api/admin/dashboard?is_admin=true&email=boss@example.org", headers=h).status_code == 403
    assert c.post("/api/admin/entitlements/grant", json={"email": "alice@example.org", "days": 30, "reason": "self grant"},
                  headers=h).status_code == 403


def test_user_a_never_sees_user_b_records(world):
    c, repo, tok = world
    repo.saved = {"w1"}
    saved_for = {"alice": ["w1"], "bob": ["w2", "w3"]}

    async def per_user(uid):
        return list(saved_for[uid])

    async def words_by_ids(ids):
        return [dict(repo.words[i]) for i in ids]
    repo.get_saved_words_sorted = per_user
    repo.find_words_by_ids = words_by_ids
    a = c.get("/api/saved", headers=tok["alice"]).json()["words"]
    b = c.get("/api/saved", headers=tok["bob"]).json()["words"]
    assert [w["id"] for w in a] == ["w1"] and [w["id"] for w in b] == ["w2", "w3"]
    # identity comes from the token only: ids in the query string or headers are ignored
    r = c.get("/api/auth/me?user_id=bob&email=bob@example.org", headers={**tok["alice"], "X-User-Id": "bob"})
    assert r.json()["user"]["user_id"] == "alice"
    assert c.get("/api/entitlements?user_id=bob", headers=tok["alice"]).status_code == 200


def test_public_operations_are_exactly_the_documented_ones(world):
    """A new unauthenticated route must be a conscious decision: add it to PUBLIC with its protection."""
    c, _, _ = world
    open_ops = []
    for m, p in operations():
        r = call(c, m, p)
        if r.status_code != 401:
            open_ops.append((m, p))
    assert set(open_ops) <= PUBLIC, sorted(set(open_ops) - PUBLIC)
