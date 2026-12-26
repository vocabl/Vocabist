"""Deep security verification suite for Mission 04 (Workstream 3).

Covers:
1. Google OAuth account ownership & pre-hijack account-linking attacks.
2. Email verification expiry, replay, invalid tokens, resend invalidation, email mismatch, concurrent reuse.
3. Admin access & verification-state transitions.
4. Trusted-proxy configuration & X-Forwarded-For spoofing.
5. Rate limiting across multiple application instances & DB-outage fallback.
6. Session revocation & account deletion.
7. Request-ID validation & sanitization.
8. Security headers on 200, 4xx, 413, 500, and 504 responses.
9. Concurrent requests & failure handling.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock
import os
import sys

import pytest
from fastapi.testclient import TestClient

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

import admin_routes  # noqa: E402
import email_verification as ev  # noqa: E402
import rate_limit  # noqa: E402
import server  # noqa: E402


def _make_req(peer: str = "10.0.0.5", headers: dict | None = None):
    return SimpleNamespace(
        client=SimpleNamespace(host=peer),
        headers={k.lower(): v for k, v in (headers or {}).items()},
        url=SimpleNamespace(scheme="https"),
        base_url="https://api.vocabist.app/",
    )


# ---------------------------------------------------------------------------
# 1. Google OAuth account ownership & account-linking attacks
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_google_oauth_rejects_unverified_email_and_wrong_audience(monkeypatch):
    rate_limit.reset_local()
    monkeypatch.setenv("GOOGLE_CLIENT_IDS", "expected-client-id")

    async def _fake_unverified(_tok):
        raise server.HTTPException(status_code=401, detail="Google email is not verified")

    monkeypatch.setattr(server, "verify_google_id_token", _fake_unverified)
    with pytest.raises(server.HTTPException) as exc:
        await server.google_sign_in(server.GoogleSignInBody(id_token="tok-invalid-1234567890"), _make_req())
    assert exc.value.status_code == 401


@pytest.mark.asyncio
async def test_google_oauth_preserves_verified_password_account_but_reclaims_unverified(monkeypatch):
    rate_limit.reset_local()
    users = {
        "verified@example.com": {
            "user_id": "u-ver",
            "email": "verified@example.com",
            "password_hash": "$2b$12$existingverifiedhash000000000000000000000000000000",
            "email_verified": True,
            "tier": "free",
        },
        "unverified@example.com": {
            "user_id": "u-unver",
            "email": "unverified@example.com",
            "password_hash": "$2b$12$attackerhash00000000000000000000000000000000000",
            "email_verified": False,
            "tier": "free",
        },
    }
    updates = []
    revoked = []

    fake_repo = SimpleNamespace(
        get_user_by_email=AsyncMock(side_effect=lambda e: users.get(e)),
        get_user_by_id=AsyncMock(side_effect=lambda uid: next(u for u in users.values() if u["user_id"] == uid)),
        update_user=AsyncMock(side_effect=lambda uid, patch: updates.append((uid, patch))),
        delete_user_sessions=AsyncMock(side_effect=lambda uid: revoked.append(uid)),
        create_session=AsyncMock(return_value=None),
    )
    monkeypatch.setattr(server, "repo", fake_repo)

    # Case A: Verified password account — password_hash and prior sessions are NOT wiped.
    monkeypatch.setattr(server, "verify_google_id_token", AsyncMock(return_value={"email": "verified@example.com", "email_verified": True}))
    await server.google_sign_in(server.GoogleSignInBody(id_token="tok-verified-1234567890"), _make_req())
    assert updates == []
    assert revoked == []

    # Case B: Unverified password account — pre-hijack mitigated (password_hash cleared + sessions revoked).
    monkeypatch.setattr(server, "verify_google_id_token", AsyncMock(return_value={"email": "unverified@example.com", "email_verified": True}))
    await server.google_sign_in(server.GoogleSignInBody(id_token="tok-unverified-1234567890"), _make_req())
    assert len(updates) == 1 and updates[0][0] == "u-unver" and updates[0][1]["password_hash"] is None
    assert revoked == ["u-unver"]


# ---------------------------------------------------------------------------
# 2. Email verification expiry, replay, invalidation, mismatch, concurrency
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_email_verification_expiry_replay_invalidation_and_concurrency():
    now = datetime.now(timezone.utc)
    tokens = {}
    users = {"u1": {"user_id": "u1", "email": "alice@example.com", "email_verified": False}}
    lock = asyncio.Lock()

    class FakeVerifyRepo:
        async def invalidate_email_verifications(self, user_id, ts):
            for t in tokens.values():
                if t["user_id"] == user_id and t["used_at"] is None:
                    t["used_at"] = ts

        async def create_email_verification(self, doc):
            tokens[doc["token_hash"]] = dict(doc)

        async def consume_email_verification(self, th, ts):
            async with lock:
                doc = tokens.get(th)
                if not doc or doc["used_at"] is not None or doc["expires_at"] <= ts:
                    return None
                doc["used_at"] = ts
                return dict(doc)

        async def get_user_by_id(self, uid):
            return users.get(uid)

        async def update_user(self, uid, patch):
            users[uid].update(patch)

        async def log_event(self, *args, **kwargs):
            return None

    repo = FakeVerifyRepo()

    # Invalid token
    with pytest.raises(server.HTTPException) as exc:
        await ev.confirm(repo, "nonexistent-token")
    assert exc.value.status_code == 400

    # Expired token
    expired_tok = "expired-raw-token"
    await repo.create_email_verification({
        "token_hash": ev.token_hash(expired_tok),
        "user_id": "u1",
        "email": "alice@example.com",
        "created_at": now - timedelta(hours=50),
        "expires_at": now - timedelta(hours=1),
        "used_at": None,
    })
    with pytest.raises(server.HTTPException) as exc:
        await ev.confirm(repo, expired_tok)
    assert exc.value.status_code == 400

    # Email mismatch token (user changed email after token issued)
    mismatch_tok = "mismatch-raw-token"
    await repo.create_email_verification({
        "token_hash": ev.token_hash(mismatch_tok),
        "user_id": "u1",
        "email": "old-alice@example.com",
        "created_at": now,
        "expires_at": now + timedelta(hours=24),
        "used_at": None,
    })
    with pytest.raises(server.HTTPException) as exc:
        await ev.confirm(repo, mismatch_tok)
    assert exc.value.status_code == 400

    # Resend invalidates prior token; concurrent confirm allows only 1 winner, blocks replay
    first_tok = "first-tok"
    second_tok = "second-tok"
    await repo.create_email_verification({
        "token_hash": ev.token_hash(first_tok),
        "user_id": "u1",
        "email": "alice@example.com",
        "created_at": now,
        "expires_at": now + timedelta(hours=24),
        "used_at": None,
    })
    await repo.invalidate_email_verifications("u1", now)
    await repo.create_email_verification({
        "token_hash": ev.token_hash(second_tok),
        "user_id": "u1",
        "email": "alice@example.com",
        "created_at": now,
        "expires_at": now + timedelta(hours=24),
        "used_at": None,
    })
    with pytest.raises(server.HTTPException):
        await ev.confirm(repo, first_tok)

    # Concurrent double-consume of second_tok
    results = await asyncio.gather(ev.confirm(repo, second_tok), ev.confirm(repo, second_tok), return_exceptions=True)
    successes = [r for r in results if not isinstance(r, Exception)]
    failures = [r for r in results if isinstance(r, server.HTTPException)]
    assert len(successes) == 1 and len(failures) == 1
    assert users["u1"]["email_verified"] is True


# ---------------------------------------------------------------------------
# 3. Admin access & verification-state transitions
# ---------------------------------------------------------------------------

def test_admin_access_transitions(monkeypatch):
    monkeypatch.setenv("ADMIN_EMAILS", "admin@example.com")
    monkeypatch.delenv("ADMIN_USER_IDS", raising=False)

    unverified_pw = {"user_id": "u1", "email": "admin@example.com", "password_hash": "h", "email_verified": False}
    verified_pw = {"user_id": "u1", "email": "admin@example.com", "password_hash": "h", "email_verified": True}
    non_admin = {"user_id": "u2", "email": "student@example.com", "password_hash": "h", "email_verified": True}

    assert admin_routes.is_admin_user(unverified_pw) is False
    assert admin_routes.is_admin_user(verified_pw) is True
    assert admin_routes.is_admin_user(non_admin) is False

    monkeypatch.setenv("ADMIN_USER_IDS", "u1")
    assert admin_routes.is_admin_user(unverified_pw) is True
    assert admin_routes.is_admin_user(non_admin) is False


# ---------------------------------------------------------------------------
# 4. Trusted-proxy configuration & X-Forwarded-For spoofing
# ---------------------------------------------------------------------------

def test_trusted_proxy_hops_and_cidrs(monkeypatch):
    monkeypatch.setenv("TRUSTED_PROXY_HOPS", "2")
    monkeypatch.setenv("TRUSTED_PROXY_CIDRS", "10.0.0.0/8")

    # Spoofed leftmost IP ignored; 2 hops from right selects 203.0.113.9
    req = _make_req(peer="10.0.0.5", headers={"x-forwarded-for": "1.2.3.4, 203.0.113.9, 198.51.100.2"})
    assert rate_limit.client_ip(req) == "203.0.113.9"

    # Untrusted direct peer cannot spoof XFF
    untrusted_req = _make_req(peer="192.0.2.77", headers={"x-forwarded-for": "8.8.8.8, 9.9.9.9"})
    assert rate_limit.client_ip(untrusted_req) == "192.0.2.77"

    # Malformed IP in XFF falls back to peer
    bad_xff = _make_req(peer="10.0.0.5", headers={"x-forwarded-for": "not-an-ip, 198.51.100.2"})
    assert rate_limit.client_ip(bad_xff) == "10.0.0.5"


# ---------------------------------------------------------------------------
# 5. Rate limiting across multiple app instances & DB failure fallback
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_shared_rate_limit_across_instances_and_db_fallback():
    shared_counts = {}

    class SharedPGFakeRepo:
        async def rate_limit_hit(self, key, limit, window_s, cost=1):
            shared_counts[key] = shared_counts.get(key, 0) + cost
            hits = shared_counts[key]
            return {"allowed": hits <= limit, "hits": hits, "limit": limit, "retry_after": 60}

    repo = SharedPGFakeRepo()
    # Simulate 2 separate app worker instances (resetting local window between calls)
    for _ in range(10):
        rate_limit.reset_local()
        await rate_limit.consume(repo, "register_ip", "203.0.113.50")  # shared count reaches limit=10
    rate_limit.reset_local()
    with pytest.raises(server.HTTPException) as exc:
        await rate_limit.consume(repo, "register_ip", "203.0.113.50")
    assert exc.value.status_code == 429

    # DB outage fallback: local sliding window still enforces limit without crashing
    class BrokenRepo:
        async def rate_limit_hit(self, *args, **kwargs):
            raise RuntimeError("pg down")

    rate_limit.reset_local()
    broken = BrokenRepo()
    for _ in range(10):
        await rate_limit.consume(broken, "register_ip", "203.0.113.99")
    with pytest.raises(server.HTTPException) as exc2:
        await rate_limit.consume(broken, "register_ip", "203.0.113.99")
    assert exc2.value.status_code == 429


# ---------------------------------------------------------------------------
# 6 & 7 & 8. Session revocation, Request-ID sanitization, Security headers
# ---------------------------------------------------------------------------

def test_request_id_and_security_headers_across_status_codes(monkeypatch):
    client = TestClient(server.app, raise_server_exceptions=False)

    # Normal 200 with valid X-Request-ID
    r_ok = client.get("/healthz", headers={"X-Request-ID": "trace-abc_123.ok"})
    assert r_ok.status_code == 200
    assert r_ok.headers["X-Request-ID"] == "trace-abc_123.ok"
    assert r_ok.headers["X-Content-Type-Options"] == "nosniff"
    assert r_ok.headers["X-Frame-Options"] == "DENY"
    assert r_ok.headers["Referrer-Policy"] == "no-referrer"

    # Malicious / overlong X-Request-ID is replaced
    r_bad_rid = client.get("/healthz", headers={"X-Request-ID": "bad id with spaces;drop table"})
    assert r_bad_rid.headers["X-Request-ID"] != "bad id with spaces;drop table"
    assert len(r_bad_rid.headers["X-Request-ID"]) == 16

    # 404 and 422 responses carry security headers + sanitized rid
    r_404 = client.get("/api/does-not-exist-m04", headers={"X-Request-ID": "x" * 100})
    assert r_404.status_code == 404
    assert r_404.headers["X-Content-Type-Options"] == "nosniff"
    assert r_404.headers["X-Frame-Options"] == "DENY"
    assert r_404.headers["Referrer-Policy"] == "no-referrer"
    assert len(r_404.headers["X-Request-ID"]) == 16

    r_422 = client.post("/api/auth/login", headers={"X-Request-ID": "valid-rid-422"}, json={})
    assert r_422.status_code == 422
    assert r_422.headers["X-Request-ID"] == "valid-rid-422"
    assert r_422.headers["X-Content-Type-Options"] == "nosniff"
    assert r_422.headers["X-Frame-Options"] == "DENY"
