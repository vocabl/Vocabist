"""Comprehensive tests for Offline Learning & Cross-Device Synchronisation."""
from __future__ import annotations

import os
import sys
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock

from fastapi.testclient import TestClient

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

WORDS = [
    {"id": f"w_off_{i}", "headword": hw, "simple_definition": f"meaning of {hw}", "cefr": "B2", "part_of_speech": "adjective", "synonyms": [f"syn_{i}"], "exam_tags": ["ssc_cgl"]}
    for i, hw in enumerate(["lucid", "abate", "candid", "mitigate", "vivid", "serene"], start=1)
]


def _make_harness(monkeypatch):
    import server
    import session_tokens

    now = datetime.now(timezone.utc)
    tok_a = "tok-sync-a-0000000000000000000000000"
    tok_b = "tok-sync-b-0000000000000000000000000"
    sessions = {
        session_tokens.hash_token(tok_a): {"user_id": "u_sync_a", "expires_at": now + timedelta(days=1)},
        session_tokens.hash_token(tok_b): {"user_id": "u_sync_b", "expires_at": now + timedelta(days=1)},
    }
    users = {
        "u_sync_a": {"user_id": "u_sync_a", "email": "sa@example.invalid", "role": "user", "email_verified": True, "tier": "free"},
        "u_sync_b": {"user_id": "u_sync_b", "email": "sb@example.invalid", "role": "user", "email_verified": True, "tier": "free"},
    }
    by_id = {w["id"]: w for w in WORDS}

    monkeypatch.setenv("SYNC_PERSISTENCE_BACKEND", "memory")
    monkeypatch.setenv("PERSONAL_VOCAB_BACKEND", "memory")
    monkeypatch.setenv("GAMES_PERSISTENCE_BACKEND", "memory")
    server._sync_repo_cache["instance"] = None
    server._pv_repo_cache["instance"] = None
    server._games_repo_cache["instance"] = None

    monkeypatch.setattr(server.repo, "get_session", lambda h: AsyncMock(return_value=sessions.get(h))())
    monkeypatch.setattr(server.repo, "get_user_by_id", lambda uid: AsyncMock(return_value=users.get(uid))())
    monkeypatch.setattr(server.repo, "find_published_words", AsyncMock(return_value=WORDS))
    monkeypatch.setattr(server.repo, "get_word", lambda wid: AsyncMock(return_value=by_id.get(wid))())
    monkeypatch.setattr(server.repo, "get_saved_words_sorted", AsyncMock(return_value=[]))
    monkeypatch.setattr(server.repo, "get_all_progress", AsyncMock(return_value=[]))
    monkeypatch.setattr(server.repo, "get_answer_events_since", AsyncMock(return_value=[]))
    monkeypatch.setattr(server.repo, "log_event", AsyncMock(return_value=None))

    return TestClient(server.app), {"Authorization": f"Bearer {tok_a}"}, {"Authorization": f"Bearer {tok_b}"}


def test_unauthenticated_sync_rejected(monkeypatch):
    client, _, _ = _make_harness(monkeypatch)
    assert client.get("/api/sync/status").status_code == 401
    assert client.post("/api/sync/push", json={"device_id": "dev_12345678", "operations": []}).status_code == 401
    assert client.get("/api/sync/pull?device_id=dev_12345678").status_code == 401


def test_device_registration_revocation_and_isolation(monkeypatch):
    client, ha, hb = _make_harness(monkeypatch)
    r = client.post("/api/sync/devices/register", headers=ha, json={"device_id": "dev_alpha_001", "platform": "ios", "device_name": "Phone A", "user_id": "u_sync_b"})
    assert r.status_code == 200 and r.json()["device"]["device_id"] == "dev_alpha_001"
    # User B cannot see or revoke User A's device
    assert len(client.get("/api/sync/devices", headers=hb).json()["devices"]) == 0
    assert client.delete("/api/sync/devices/dev_alpha_001", headers=hb).status_code == 404

    # Revoking blocks push, pull, and silent re-register
    assert client.delete("/api/sync/devices/dev_alpha_001", headers=ha).status_code == 200
    assert client.post("/api/sync/push", headers=ha, json={"device_id": "dev_alpha_001", "operations": []}).status_code == 403
    assert client.get("/api/sync/pull?device_id=dev_alpha_001", headers=ha).status_code == 403
    assert client.post("/api/sync/devices/register", headers=ha, json={"device_id": "dev_alpha_001", "platform": "ios"}).status_code == 403


def test_pack_download_push_dedupe_fsrs_protection_and_cross_device_pull(monkeypatch):
    client, ha, hb = _make_harness(monkeypatch)
    packs = client.get("/api/sync/packs", headers=ha).json()["packs"]
    assert any(p["pack_id"] == "core_canonical" for p in packs)
    dl = client.get("/api/sync/packs/core_canonical", headers=ha).json()
    assert dl["word_count"] == 6 and len(dl["integrity_hash"]) == 64

    # Device A pushes review event with forbidden FSRS/MASTERED/XP/user_id overrides
    push_body = {
        "device_id": "dev_alpha_002",
        "operations": [
            {
                "operation_id": "op_rev_1",
                "idempotency_key": "idem_rev_word1_0001",
                "op_type": "review_event",
                "client_ts": "2026-12-28T08:00:00+00:00",
                "payload": {
                    "word_id": "w_off_1",
                    "rating": 4,
                    "correct": True,
                    "status": "MASTERED",
                    "interval": 999,
                    "srs_stability": 100.0,
                    "xp_awarded": 5000,
                    "user_id": "u_sync_b",
                },
            },
            {
                "operation_id": "op_game_1",
                "idempotency_key": "idem_game_word1_0001",
                "op_type": "game_attempt",
                "payload": {"game_id": "match_cards", "score": 99999, "xp_awarded": 500},
            },
        ],
    }
    res = client.post("/api/sync/push", headers=ha, json=push_body)
    assert res.status_code == 200
    acks = res.json()["acks"]
    assert acks[0]["status"] == "applied"
    assert "status:MASTERED" in acks[0]["ignored_fields"]
    assert "interval" in acks[0]["ignored_fields"]
    assert "srs_stability" in acks[0]["ignored_fields"]
    assert "xp_awarded" in acks[0]["ignored_fields"]
    assert "user_id" in acks[0]["ignored_fields"]
    assert acks[1]["xp_awarded"] == 0 and acks[1]["fsrs_mastery_modified"] is False

    # Replay same batch -> deterministic duplicate
    res2 = client.post("/api/sync/push", headers=ha, json=push_body)
    assert all(a["status"] == "duplicate" for a in res2.json()["acks"])

    # Device B pulls incremental operations for User A
    pull_b = client.get("/api/sync/pull?device_id=dev_beta_002&cursor=0", headers=ha).json()
    assert len(pull_b["operations"]) == 2 and pull_b["next_cursor"] >= 2

    # User B receives zero operations belonging to User A
    pull_other = client.get("/api/sync/pull?device_id=dev_other_002&cursor=0", headers=hb).json()
    assert len(pull_other["operations"]) == 0


def test_out_of_order_review_conflict_preservation_and_resolution(monkeypatch):
    client, ha, _ = _make_harness(monkeypatch)

    # Create personal entry
    e_res = client.post("/api/library/words", headers=ha, json={"headword": "arcane", "personal_notes": "server note v1"})
    assert e_res.status_code == 200
    base_ts = "2020-01-01T00:00:00+00:00"

    # Device B pushes stale concurrent note edit -> preserved as conflict (NOT overwritten!)
    p = client.post("/api/sync/push", headers=ha, json={
        "device_id": "dev_beta_003",
        "operations": [{
            "operation_id": "op_note_conflict",
            "idempotency_key": "idem_note_conf_0001",
            "op_type": "personal_vocab_upsert",
            "base_updated_at": base_ts,
            "payload": {"headword": "arcane", "personal_notes": "offline note v2"},
        }],
    }).json()
    assert p["acks"][0]["status"] == "conflict"
    cid = p["conflicts"][0]["id"]
    assert client.get("/api/sync/conflicts", headers=ha).json()["total"] == 1

    # Resolve with merge -> keeps BOTH notes safely
    res = client.post(f"/api/sync/conflicts/{cid}/resolve", headers=ha, json={"resolution": "merge"})
    assert res.status_code == 200 and res.json()["conflict"]["status"] == "resolved_merged"
    entry = client.get(f"/api/library/words/{e_res.json()['entry']['id']}", headers=ha).json()["entry"]
    assert "server note v1" in entry["personal_notes"] and "offline note v2" in entry["personal_notes"]

    # Archived collection cannot be resurrected by stale offline op
    col_id = client.post("/api/library/collections", headers=ha, json={"name": "Old Col"}).json()["collection"]["id"]
    client.patch(f"/api/library/collections/{col_id}", headers=ha, json={"is_archived": True})
    arch_p = client.post("/api/sync/push", headers=ha, json={
        "device_id": "dev_beta_003",
        "operations": [{
            "operation_id": "op_col_resurrect",
            "idempotency_key": "idem_col_resurrect_1",
            "op_type": "collection_upsert",
            "entity_id": col_id,
            "payload": {"id": col_id, "name": "Resurrected"},
        }],
    }).json()
    assert arch_p["acks"][0]["status"] == "conflict"
    assert arch_p["acks"][0]["error"] == "collection_archived"


def test_batch_size_limit_and_503_outage_no_fallback(monkeypatch):
    client, ha, _ = _make_harness(monkeypatch)
    too_many = [{"operation_id": f"op_{i}", "idempotency_key": f"idem_batch_{i:04d}", "op_type": "game_attempt", "payload": {}} for i in range(55)]
    assert client.post("/api/sync/push", headers=ha, json={"device_id": "dev_batch_001", "operations": too_many}).status_code == 422

    import server
    async def _boom():
        raise ConnectionError("sync db down")
    monkeypatch.delenv("SYNC_PERSISTENCE_BACKEND", raising=False)
    monkeypatch.setattr(server.repo, "_client", _boom)
    server._sync_repo_cache["instance"] = None
    assert client.get("/api/sync/status", headers=ha).status_code == 503
