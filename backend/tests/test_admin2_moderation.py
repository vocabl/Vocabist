"""SEC-10 / OI-06: the non-functional "restrict" moderation action is refused, removals are honest, and the
social moderation routes use the Admin 2.0 moderation.act permission with the admin session limit."""
import asyncio
from datetime import datetime, timedelta, timezone

import pytest

from tests.test_social_learning import _h, _make_app


def _report(client, target_type="activity"):
    act = client.post("/api/social/feed", headers=_h("tok-c"),
                      json={"activity_type": "resource_shared", "summary": "Suspicious link"}).json()["activity"]
    return client.post("/api/social/reports", headers=_h("tok-a"),
                       json={"target_type": target_type, "target_id": act["id"], "reason": "spam"}).json()["report"]


def test_restrict_is_refused_and_the_report_stays_open(monkeypatch):
    client, srepo, _ = _make_app(monkeypatch)
    rep = _report(client)
    r = client.post(f"/api/social/moderation/reports/{rep['id']}/resolve", headers=_h("tok-mod"),
                    json={"action": "restrict", "note": "x"})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "restrict_not_available"
    reports = client.get("/api/social/moderation/reports", headers=_h("tok-mod")).json()["reports"]
    assert [x["status"] for x in reports if x["id"] == rep["id"]] == ["pending"]


def test_content_that_cannot_be_removed_is_not_marked_actioned(monkeypatch):
    client, srepo, _ = _make_app(monkeypatch)
    rep = _report(client, target_type="comment")
    r = client.post(f"/api/social/moderation/reports/{rep['id']}/resolve", headers=_h("tok-mod"),
                    json={"action": "remove_content"})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "removal_not_supported"
    assert client.post(f"/api/social/moderation/reports/{rep['id']}/resolve", headers=_h("tok-mod"),
                       json={"action": "escalate"}).json()["report"]["status"] == "escalated"


@pytest.fixture
def perms(monkeypatch):
    import server
    monkeypatch.setenv("ADMIN_EMAILS", "mod@example.test,ops@example.test")
    monkeypatch.setenv("ADMIN_USER_IDS", "u_mod,u_ops")
    monkeypatch.setenv("ADMIN_ROLES", "u_mod:moderator,u_ops:platform_ops")
    return server


def _with_session(server, created):
    return server._CURRENT_SESSION.set({"session_token": "h1:x", "created_at": created.isoformat(),
                                        "expires_at": (created + timedelta(days=7)).isoformat()})


def test_social_moderation_needs_the_moderation_permission_and_a_fresh_admin_session(perms):
    server = perms
    now = datetime.now(timezone.utc)
    mod = {"user_id": "u_mod", "email": "mod@example.test"}
    ops = {"user_id": "u_ops", "email": "ops@example.test"}
    tok = _with_session(server, now)
    try:
        assert asyncio.run(server._social_is_admin_user(mod)) is True
        assert asyncio.run(server._social_is_admin_user(ops)) is False            # an admin, but without moderation.act
    finally:
        server._CURRENT_SESSION.reset(tok)
    tok = _with_session(server, now - timedelta(hours=13))
    try:
        assert asyncio.run(server._social_is_admin_user(mod)) is False            # 12-hour admin limit applies here too
    finally:
        server._CURRENT_SESSION.reset(tok)
