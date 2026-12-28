"""Adversarial security, privacy & integrity regression tests for PR #32 Social Ecosystem."""
from __future__ import annotations

import asyncio
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from fastapi import FastAPI, Header
from fastapi.testclient import TestClient

import personal_vocab as pv
import social_routes as sr
import social_store as ss


def _make_app(monkeypatch):
    monkeypatch.setenv("SOCIAL_PERSISTENCE_BACKEND", "memory")
    srepo = ss.InMemorySocialRepository()
    pvrepo = pv.InMemoryPersonalVocabRepository()
    users = {
        "tok-a": {"user_id": "user_a", "email": "a@example.test", "name": "Aarav"},
        "tok-b": {"user_id": "user_b", "email": "b@example.test", "name": "Diya"},
        "tok-c": {"user_id": "user_c", "email": "c@example.test", "name": "Kabir"},
        "tok-mod": {"user_id": "user_mod", "email": "mod@example.test", "name": "Mod"},
    }

    async def _get_user(authorization: str | None = Header(default=None)):
        tok = (authorization or "").replace("Bearer ", "").strip()
        return users[tok]

    app = FastAPI()
    app.include_router(
        sr.build_social_router(
            get_current_user=_get_user,
            get_social_repo=lambda: srepo,
            get_pv_repo=lambda: pvrepo,
            is_admin_user=lambda u: u.get("user_id") == "user_mod",
        ),
        prefix="/api",
    )
    return TestClient(app), srepo, pvrepo


def _h(tok: str) -> dict:
    return {"Authorization": f"Bearer {tok}"}


def test_private_community_pack_leak_fixed_and_offline_revocation_check(monkeypatch):
    client, srepo, _ = _make_app(monkeypatch)
    comm = client.post("/api/social/communities", headers=_h("tok-a"), json={
        "name": "Private Env Study", "visibility": "private", "join_policy": "approval",
    }).json()["community"]
    cid = comm["id"]
    pack = client.post(f"/api/social/communities/{cid}/packs", headers=_h("tok-a"), json={
        "title": "Secret Draft Pack",
    }).json()["pack"]

    # Non-member B cannot enumerate private community packs
    assert client.get(f"/api/social/communities/{cid}/packs", headers=_h("tok-b")).status_code == 403
    acc_before = client.get(f"/api/social/communities/{cid}/packs/{pack['id']}/access", headers=_h("tok-b")).json()
    assert acc_before["authorized"] is False
    assert acc_before["reason"] == "membership_revoked"
    assert acc_before["invalidate_cached"] is True

    # Approve B -> access granted; ban B -> access revoked immediately
    client.post(f"/api/social/communities/{cid}/join", headers=_h("tok-b"))
    client.post(f"/api/social/communities/{cid}/members/user_b/role", headers=_h("tok-a"), json={"role": "member", "status": "active"})
    assert client.get(f"/api/social/communities/{cid}/packs", headers=_h("tok-b")).status_code == 200
    assert client.get(f"/api/social/communities/{cid}/packs/{pack['id']}/access", headers=_h("tok-b")).json()["authorized"] is True

    client.post(f"/api/social/communities/{cid}/members/user_b/role", headers=_h("tok-a"), json={"role": "member", "status": "banned"})
    assert client.get(f"/api/social/communities/{cid}/packs", headers=_h("tok-b")).status_code == 403
    acc_banned = client.get(f"/api/social/communities/{cid}/packs/{pack['id']}/access", headers=_h("tok-b")).json()
    assert acc_banned["authorized"] is False and acc_banned["reason"] == "member_banned"


def test_owner_rejoin_never_demotes_role(monkeypatch):
    client, _, _ = _make_app(monkeypatch)
    cid = client.post("/api/social/communities", headers=_h("tok-a"), json={"name": "Role Safe Group"}).json()["community"]["id"]
    rejoin = client.post(f"/api/social/communities/{cid}/join", headers=_h("tok-a")).json()
    assert rejoin["already_member"] is True
    assert rejoin["membership"]["role"] == "owner"


def test_feed_community_privacy_enforced(monkeypatch):
    client, _, _ = _make_app(monkeypatch)
    cid = client.post("/api/social/communities", headers=_h("tok-a"), json={"name": "Closed Circle", "visibility": "private"}).json()["community"]["id"]
    # Non-member cannot post into community
    assert client.post("/api/social/feed", headers=_h("tok-b"), json={"activity_type": "resource_shared", "summary": "Intrusion", "community_id": cid}).status_code == 403
    # Owner posts private community activity; non-member cannot see it in discovery feed or community feed
    act = client.post("/api/social/feed", headers=_h("tok-a"), json={"activity_type": "resource_shared", "summary": "Private tip", "community_id": cid, "visibility": "community"}).json()["activity"]
    assert client.get(f"/api/social/feed?community_id={cid}", headers=_h("tok-b")).status_code == 403
    disc_ids = [i["id"] for i in client.get("/api/social/feed?scope=discovery", headers=_h("tok-b")).json()["items"]]
    assert act["id"] not in disc_ids


def test_shared_collection_source_idor_and_collaborator_revocation(monkeypatch):
    client, _, pvrepo = _make_app(monkeypatch)
    # Create personal collection owned by User A
    a_col = asyncio.run(pvrepo.create_collection({
        "id": "pcol_owner_a", "user_id": "user_a", "name": "A Secret", "description": "",
        "icon": "book", "color": "#000", "is_archived": False, "created_at": ss.now_iso(), "updated_at": ss.now_iso(),
    }))
    # User B attempts to forge A's source_collection_id -> 403!
    assert client.post("/api/social/collections", headers=_h("tok-b"), json={
        "title": "Stolen Source", "source_collection_id": a_col["id"],
    }).status_code == 403

    # User A creates private shared collection, invites B, then revokes B
    sc = client.post("/api/social/collections", headers=_h("tok-a"), json={
        "title": "Private Collab", "visibility": "private", "word_items": [{"headword": "lucid"}],
    }).json()["collection"]
    assert client.post(f"/api/social/collections/{sc['id']}/collaborators", headers=_h("tok-a"), json={"user_id": "user_b", "role": "editor"}).status_code == 200
    # Owner cannot be removed
    assert client.delete(f"/api/social/collections/{sc['id']}/collaborators/user_a", headers=_h("tok-b")).status_code == 422
    # Revoke B -> B loses copy access immediately
    assert client.delete(f"/api/social/collections/{sc['id']}/collaborators/user_b", headers=_h("tok-a")).status_code == 200
    assert client.post(f"/api/social/collections/{sc['id']}/copy", headers=_h("tok-b")).status_code == 403


def test_challenge_participation_expiry_and_bool_guards(monkeypatch):
    client, _, _ = _make_app(monkeypatch)
    # Non-participant cannot submit results
    ch = client.post("/api/social/challenges", headers=_h("tok-a"), json={"title": "Word Sprint", "game_id": "match_cards"}).json()["challenge"]
    assert client.post(f"/api/social/challenges/{ch['id']}/results", headers=_h("tok-b"), json={
        "idempotency_key": "no-join-run-01", "correct_count": 3, "total_count": 5,
    }).status_code == 403

    # Boolean ints rejected cleanly
    client.post(f"/api/social/challenges/{ch['id']}/join", headers=_h("tok-b"))
    assert client.post(f"/api/social/challenges/{ch['id']}/results", headers=_h("tok-b"), json={
        "idempotency_key": "bool-run-0001", "correct_count": True, "total_count": 5,
    }).status_code == 422

    # Expired challenge rejects join & results
    past = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
    exp_ch = client.post("/api/social/challenges", headers=_h("tok-a"), json={"title": "Expired Run", "game_id": "speed_blitz", "ends_at": past}).json()["challenge"]
    assert client.post(f"/api/social/challenges/{exp_ch['id']}/join", headers=_h("tok-b")).status_code == 409


def test_duplicate_report_rejected_and_bounded_rate_limiter(monkeypatch):
    client, _, _ = _make_app(monkeypatch)
    assert client.post("/api/social/reports", headers=_h("tok-a"), json={"target_type": "profile", "target_id": "user_c", "reason": "spam"}).status_code == 200
    assert client.post("/api/social/reports", headers=_h("tok-a"), json={"target_type": "profile", "target_id": "user_c", "reason": "spam"}).status_code == 409

    limiter = ss.SocialRateLimiter(max_keys=100)
    assert limiter.allow("dm", "u1", limit=2, window_seconds=60, now=1.0) is True
    assert limiter.allow("dm", "u1", limit=2, window_seconds=60, now=2.0) is True
    assert limiter.allow("dm", "u1", limit=2, window_seconds=60, now=3.0) is False
    # After window elapses, allowed again
    assert limiter.allow("dm", "u1", limit=2, window_seconds=60, now=65.0) is True


def test_supabase_add_block_deletes_connections_both_directions():
    deleted_tables: list[str] = []

    class _FakeQuery:
        def __init__(self, table):
            self._table = table
            self._op = None
        def upsert(self, row, on_conflict=None):
            self._op = "upsert"
            return self
        def delete(self):
            self._op = "delete"
            return self
        def eq(self, col, val):
            return self
        async def execute(self):
            if self._op == "delete":
                deleted_tables.append(self._table)
            return type("R", (), {"data": [{"id": "blk_1"}]})()

    class _FakeSB:
        def table(self, name):
            return _FakeQuery(name)

    async def _get_sb():
        return _FakeSB()

    repo = ss.SupabaseSocialRepository(_get_sb)
    asyncio.run(repo.add_block("u_a", "u_b"))
    assert deleted_tables.count("social_follows") == 2
    assert deleted_tables.count("social_connections") == 2
