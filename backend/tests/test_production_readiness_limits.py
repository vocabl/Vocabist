"""Regression tests for Production Readiness 1.0 rate-limit hardening."""
import os
import sys

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import password_reset  # noqa: E402
import server  # noqa: E402


@pytest.fixture(autouse=True)
def _reset_limits():
    password_reset.reset_rate_limits()
    server._import_hits.clear()
    server._visual_hits.clear()
    yield
    password_reset.reset_rate_limits()
    server._import_hits.clear()
    server._visual_hits.clear()


def test_register_rate_limit_enforced(monkeypatch):
    client = TestClient(server.app)

    async def _exists(_email):
        return {"user_id": "u_existing"}

    monkeypatch.setattr(server.repo, "get_user_by_email", _exists)
    limit = password_reset.LIMITS["register_ip"].limit
    for i in range(limit):
        r = client.post("/api/auth/register", json={
            "email": f"user{i}@example.com", "password": "password123", "name": "Test"
        })
        assert r.status_code == 409
    blocked = client.post("/api/auth/register", json={
        "email": "user_over@example.com", "password": "password123", "name": "Test"
    })
    assert blocked.status_code == 429
    assert "Retry-After" in blocked.headers


def test_google_auth_rate_limit_enforced(monkeypatch):
    client = TestClient(server.app)
    monkeypatch.setenv("GOOGLE_OAUTH_CLIENT_IDS", "")
    limit = password_reset.LIMITS["google_auth_ip"].limit
    for _ in range(limit):
        r = client.post("/api/auth/google", json={"id_token": "x" * 30})
        assert r.status_code == 503
    blocked = client.post("/api/auth/google", json={"id_token": "x" * 30})
    assert blocked.status_code == 429
    assert "Retry-After" in blocked.headers


def test_words_import_rate_limit_enforced(monkeypatch):
    client = TestClient(server.app)
    server.app.dependency_overrides[server.get_current_user] = lambda: {"user_id": "u_imp", "tier": "free"}

    async def _ensure(_hw):
        return "w_1"

    monkeypatch.setattr(server, "ensure_word", _ensure)
    try:
        limit = server.IMPORT_WORD_LIMIT["free"]
        for _ in range(limit):
            r = client.post("/api/words/import", json={"headword": "lucid"})
            assert r.status_code == 200
        blocked = client.post("/api/words/import", json={"headword": "lucid"})
        assert blocked.status_code == 429
    finally:
        server.app.dependency_overrides.pop(server.get_current_user, None)


def test_visual_capture_rate_limit_enforced(monkeypatch):
    client = TestClient(server.app)
    server.app.dependency_overrides[server.get_current_user] = lambda: {"user_id": "u_vis", "tier": "free"}
    monkeypatch.setenv("NVIDIA_API_KEY", "nvapi-test-key")

    async def _fake_extract(*_args, **_kwargs):
        return {"entries": []}

    import ai.tasks.multimodal as multimodal
    monkeypatch.setattr(multimodal, "extract_from_image", _fake_extract)
    try:
        limit = server.VISUAL_CAPTURE_LIMIT["free"]
        for _ in range(limit):
            r = client.post("/api/visual-capture/extract", json={
                "image": "data:image/png;base64,iVBORw0KGgo=",
                "max_words": 5,
            })
            assert r.status_code == 200
        blocked = client.post("/api/visual-capture/extract", json={
            "image": "data:image/png;base64,iVBORw0KGgo=",
            "max_words": 5,
        })
        assert blocked.status_code == 429
    finally:
        server.app.dependency_overrides.pop(server.get_current_user, None)
