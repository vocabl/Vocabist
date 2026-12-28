"""M0 Stabilization & Security Regression Tests (fix/m0-stabilisation)."""
import os
import sys
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import email_verification as ev  # noqa: E402
import password_reset as pr  # noqa: E402
import rate_limit  # noqa: E402
import server  # noqa: E402
from admin_routes import is_admin_user  # noqa: E402
from db.supabase_repo import escape_like  # noqa: E402


def _reset_limiters():
    rate_limit.reset_local()
    pr.reset_rate_limits()


def test_client_ip_ignores_forged_left_xff(monkeypatch):
    monkeypatch.setenv("TRUSTED_PROXY_HOPS", "1")
    req = SimpleNamespace(
        client=SimpleNamespace(host="10.0.0.5"),
        headers={"x-forwarded-for": "1.2.3.4, 203.0.113.9"},
    )
    assert rate_limit.client_ip(req) == "203.0.113.9"


def test_client_ip_falls_back_to_peer_when_hops_zero(monkeypatch):
    monkeypatch.setenv("TRUSTED_PROXY_HOPS", "0")
    req = SimpleNamespace(
        client=SimpleNamespace(host="10.0.0.5"),
        headers={"x-forwarded-for": "203.0.113.9"},
    )
    assert rate_limit.client_ip(req) == "10.0.0.5"


def test_email_is_verified_rules():
    assert ev.email_is_verified(None) is False
    assert ev.email_is_verified({"password_hash": None}) is True
    assert ev.email_is_verified({"password_hash": "h", "email_verified": False}) is False
    assert ev.email_is_verified({"password_hash": "h", "email_verified": True}) is True
    assert ev.email_is_verified({"password_hash": "h", "email_verified_at": datetime.now(timezone.utc)}) is True


def test_is_admin_user_blocks_unverified_password_account(monkeypatch):
    monkeypatch.setenv("ADMIN_EMAILS", "admin@example.test")
    monkeypatch.delenv("ADMIN_USER_IDS", raising=False)
    assert is_admin_user({"user_id": "u1", "email": "admin@example.test", "password_hash": "h", "email_verified": False}) is False
    assert is_admin_user({"user_id": "u1", "email": "admin@example.test", "password_hash": "h", "email_verified": True}) is True
    assert is_admin_user({"user_id": "u1", "email": "admin@example.test", "password_hash": None}) is True


def test_security_headers_and_request_id_sanitization():
    client = TestClient(server.app)
    r1 = client.get("/healthz", headers={"X-Request-ID": "valid-req_1.0"})
    assert r1.status_code == 200
    assert r1.headers["X-Request-ID"] == "valid-req_1.0"
    assert r1.headers["X-Content-Type-Options"] == "nosniff"
    assert r1.headers["X-Frame-Options"] == "DENY"
    assert r1.headers["Referrer-Policy"] == "no-referrer"

    r2 = client.get("/healthz", headers={"X-Request-ID": "bad\nheader\r\ninjection"})
    assert r2.status_code == 200
    assert r2.headers["X-Request-ID"] != "bad\nheader\r\ninjection"
    assert len(r2.headers["X-Request-ID"]) == 16


def test_verify_email_page_csp_headers():
    client = TestClient(server.app)
    r = client.get("/verify-email")
    assert r.status_code == 200
    assert r.headers["Cache-Control"] == "no-store"
    assert "nonce-" in r.headers["Content-Security-Policy"]


@pytest.mark.asyncio
async def test_google_pre_hijack_clears_unverified_password_and_sessions(monkeypatch):
    _reset_limiters()
    fake_user = {
        "user_id": "user_victim0001",
        "email": "victim@example.test",
        "name": "Victim",
        "password_hash": "attacker_hash",
        "email_verified": False,
        "tier": "free",
        "onboarded": False,
    }
    updates = []
    deleted_sessions = []

    fake_repo = SimpleNamespace(
        get_user_by_email=AsyncMock(return_value=fake_user),
        get_user_by_id=AsyncMock(return_value={**fake_user, "password_hash": None, "email_verified": True}),
        update_user=AsyncMock(side_effect=lambda uid, u: updates.append((uid, u))),
        delete_user_sessions=AsyncMock(side_effect=lambda uid: deleted_sessions.append(uid)),
        create_session=AsyncMock(),
    )
    monkeypatch.setattr(server, "repo", fake_repo)
    monkeypatch.setattr(server, "verify_google_id_token", AsyncMock(return_value={
        "email": "victim@example.test",
        "email_verified": "true",
        "name": "Victim",
    }))

    res = await server.google_sign_in(server.GoogleSignInBody(id_token="x" * 25))
    assert res["token"]
    assert deleted_sessions == ["user_victim0001"]
    assert updates and updates[0][1]["password_hash"] is None
    assert updates[0][1]["email_verified"] is True


@pytest.mark.asyncio
async def test_login_constant_time_runs_dummy_bcrypt_for_missing_user(monkeypatch):
    _reset_limiters()
    fake_repo = SimpleNamespace(get_user_by_email=AsyncMock(return_value=None))
    monkeypatch.setattr(server, "repo", fake_repo)
    import passwords
    spy = AsyncMock(return_value=False)
    monkeypatch.setattr(passwords, "verify_password_async", spy)

    req = SimpleNamespace(client=SimpleNamespace(host="127.0.0.1"), headers={})
    with pytest.raises(server.HTTPException) as exc:
        await server.login(server.LoginBody(email="missing@example.com", password="password123"), req)
    assert exc.value.status_code == 401
    assert spy.await_count == 1
    assert spy.await_args.args[1] == passwords._DUMMY_BCRYPT_HASH


def test_extract_pdf_rejects_non_pdf_magic_bytes(monkeypatch):
    fake_repo = SimpleNamespace()
    monkeypatch.setattr(server, "repo", fake_repo)
    server.app.dependency_overrides[server.get_current_user] = lambda: {"user_id": "u1", "tier": "free"}
    try:
        client = TestClient(server.app)
        r = client.post(
            "/api/extract-pdf",
            files={"file": ("not_a_pdf.pdf", b"NOT_A_PDF_HEADER_DATA", "application/pdf")},
        )
        assert r.status_code == 400
    finally:
        server.app.dependency_overrides.clear()


def test_bulk_approve_requires_reviewed_true(monkeypatch):
    import session_tokens
    from datetime import timedelta
    tok = "tok_admin_bulk_approve_test"
    fake_repo = SimpleNamespace(
        get_session=AsyncMock(return_value={
            "session_token": session_tokens.hash_token(tok),
            "user_id": "admin1",
            "expires_at": datetime.now(timezone.utc) + timedelta(days=1),
        }),
        get_user_by_id=AsyncMock(return_value={
            "user_id": "admin1",
            "email": "admin@example.com",
            "email_verified": True,
            "tier": "free",
        }),
    )
    monkeypatch.setattr(server, "repo", fake_repo)
    monkeypatch.setenv("ADMIN_EMAILS", "admin@example.com")
    monkeypatch.delenv("ADMIN_USER_IDS", raising=False)
    client = TestClient(server.app)
    r = client.post(
        "/api/admin/vocabulary/bulk-approve",
        headers={"Authorization": f"Bearer {tok}"},
        json={"word_ids": ["w1"], "reviewed": False},
    )
    assert r.status_code == 422


@pytest.mark.asyncio
async def test_delete_account_clears_all_hit_and_result_caches(monkeypatch):
    _reset_limiters()
    uid = "user_del000001"
    server._reply_hits[uid] = [1.0]
    server._speak_hits[uid] = [1.0]
    server._content_audio_hits[uid] = [1.0]
    server._speak_results[(uid, "req1")] = {"ok": True}

    fake_repo = SimpleNamespace(
        delete_user_account=AsyncMock(return_value={"users": 1}),
        get_user_by_id=AsyncMock(return_value=None),
    )
    monkeypatch.setattr(server, "repo", fake_repo)
    with patch("ai.state_store.forget_user_usage", AsyncMock(return_value=0)):
        out = await server.delete_account(
            server.AccountDeleteBody(confirm_email="u@example.test"),
            {"user_id": uid, "email": "u@example.test", "password_hash": None},
        )
    assert out["deleted"] is True
    assert uid not in server._reply_hits
    assert uid not in server._speak_hits
    assert uid not in server._content_audio_hits
    assert (uid, "req1") not in server._speak_results


def test_escape_like_used_for_wildcards():
    assert escape_like("100%_test\\x") == "100\\%\\_test\\\\x"
