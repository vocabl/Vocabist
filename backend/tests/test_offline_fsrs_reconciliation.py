"""Authoritative FSRS-6 offline review reconciliation & reliability tests."""
from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from fastapi import FastAPI
from fastapi.testclient import TestClient

import offline_sync as osync
import offline_sync_routes as osr
import personal_vocab as pv


def _make_harness(monkeypatch):
    monkeypatch.setenv("SYNC_PERSISTENCE_BACKEND", "memory")
    sync_repo = osync.InMemorySyncRepository()
    pv_repo = pv.InMemoryPersonalVocabRepository()

    class _DummyWordsRepo:
        async def find_published_words(self):
            return [{"id": "w_001", "headword": "lucid", "simple_definition": "clear and easy to understand"}]

    app = FastAPI()

    async def _fake_user():
        return {"user_id": "user_fsrs_test_a", "email": "a@example.test"}

    router = osr.build_offline_sync_router(
        get_current_user=_fake_user,
        get_repo=lambda: _DummyWordsRepo(),
        get_sync_repo=lambda: sync_repo,
        get_pv_repo=lambda: pv_repo,
        get_games_repo=lambda: None,
    )
    app.include_router(router, prefix="/api")
    return TestClient(app), sync_repo


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat()


def _review_op(op_id: str, key: str, word_id: str, rating: int, ts: str, seq: int = 0, extra: dict | None = None):
    payload = {"word_id": word_id, "rating": rating, "client_ts": ts, "client_seq": seq}
    if extra:
        payload.update(extra)
    return {
        "operation_id": op_id,
        "idempotency_key": key,
        "op_type": "review_event",
        "client_ts": ts,
        "payload": payload,
    }


def test_1_offline_review_then_sync_schedules_fsrs6(monkeypatch):
    client, _ = _make_harness(monkeypatch)
    t0 = datetime.now(timezone.utc) - timedelta(hours=3)
    res = client.post("/api/sync/push", json={
        "device_id": "dev-phone-1",
        "operations": [_review_op("op1", "rev-key-0001", "w_001", 3, _iso(t0), seq=1)],
    })
    assert res.status_code == 200
    ack = res.json()["acks"][0]
    assert ack["status"] == "applied"
    rec = ack["fsrs_reconciliation"]
    assert rec["scheduled"] is True
    assert rec["replayed_event_count"] == 1
    assert rec["policy"] == "fsrs6_deterministic_event_replay_v1"
    assert rec["stability"] > 0
    assert rec["difficulty"] > 0
    assert rec["due"] is not None
    assert rec["mastered_claimed"] is False
    assert rec["fsrs_authoritative"] is True


def test_2_duplicate_review_replay_does_not_double_schedule(monkeypatch):
    client, sync_repo = _make_harness(monkeypatch)
    t0 = datetime.now(timezone.utc) - timedelta(hours=2)
    op = _review_op("op-dup", "rev-dup-key-1", "w_001", 3, _iso(t0), seq=1)
    first = client.post("/api/sync/push", json={"device_id": "dev-phone-1", "operations": [op]}).json()["acks"][0]
    second = client.post("/api/sync/push", json={"device_id": "dev-phone-1", "operations": [op]}).json()["acks"][0]
    assert first["status"] == "applied"
    assert second["status"] == "duplicate"
    assert second["fsrs_reconciliation"] == first["fsrs_reconciliation"]
    assert len(sync_repo.review_events) == 1


def test_3_multiple_offline_reviews_advance_stability(monkeypatch):
    client, _ = _make_harness(monkeypatch)
    base = datetime.now(timezone.utc) - timedelta(days=5)
    ops = [
        _review_op("op-m1", "rev-multi-001", "w_001", 3, _iso(base), seq=1),
        _review_op("op-m2", "rev-multi-002", "w_001", 3, _iso(base + timedelta(days=1)), seq=2),
        _review_op("op-m3", "rev-multi-003", "w_001", 4, _iso(base + timedelta(days=4)), seq=3),
    ]
    res = client.post("/api/sync/push", json={"device_id": "dev-phone-1", "operations": ops}).json()
    assert len(res["acks"]) == 3
    r1 = res["acks"][0]["fsrs_reconciliation"]
    r3 = res["acks"][2]["fsrs_reconciliation"]
    assert r3["replayed_event_count"] == 3
    assert r3["stability"] > r1["stability"]
    assert r3["card_state"] == "review"


def test_4_reverse_chronological_order_produces_identical_schedule(monkeypatch):
    client_fwd, _ = _make_harness(monkeypatch)
    client_rev, _ = _make_harness(monkeypatch)
    base = datetime.now(timezone.utc) - timedelta(days=6)
    e1 = _review_op("op-o1", "rev-order-001", "w_001", 3, _iso(base), seq=1)
    e2 = _review_op("op-o2", "rev-order-002", "w_001", 4, _iso(base + timedelta(days=2)), seq=2)
    e3 = _review_op("op-o3", "rev-order-003", "w_001", 2, _iso(base + timedelta(days=5)), seq=3)

    fwd_acks = client_fwd.post("/api/sync/push", json={"device_id": "dev-phone-1", "operations": [e1, e2, e3]}).json()["acks"]
    rev_acks = client_rev.post("/api/sync/push", json={"device_id": "dev-phone-1", "operations": [e3, e2, e1]}).json()["acks"]

    fwd_final = fwd_acks[-1]["fsrs_reconciliation"]
    rev_final = rev_acks[-1]["fsrs_reconciliation"]
    assert rev_acks[1]["out_of_order_replayed"] is True
    assert rev_final["stability"] == fwd_final["stability"]
    assert rev_final["difficulty"] == fwd_final["difficulty"]
    assert rev_final["due"] == fwd_final["due"]
    assert rev_final["card_state"] == fwd_final["card_state"]
    assert rev_final["event_order"] == fwd_final["event_order"]


def test_5_two_devices_concurrent_reviews_converge_identically(monkeypatch):
    client_ab, _ = _make_harness(monkeypatch)
    client_ba, _ = _make_harness(monkeypatch)
    base = datetime.now(timezone.utc) - timedelta(days=4)
    dev_a_op = _review_op("op-da", "rev-dev-a-001", "w_001", 3, _iso(base), seq=1)
    dev_b_op = _review_op("op-db", "rev-dev-b-001", "w_001", 1, _iso(base + timedelta(hours=30)), seq=1)

    client_ab.post("/api/sync/push", json={"device_id": "dev-alpha-1", "operations": [dev_a_op]})
    ab_final = client_ab.post("/api/sync/push", json={"device_id": "dev-beta-02", "operations": [dev_b_op]}).json()["acks"][0]["fsrs_reconciliation"]

    client_ba.post("/api/sync/push", json={"device_id": "dev-beta-02", "operations": [dev_b_op]})
    ba_final = client_ba.post("/api/sync/push", json={"device_id": "dev-alpha-1", "operations": [dev_a_op]}).json()["acks"][0]["fsrs_reconciliation"]

    assert ab_final["stability"] == ba_final["stability"]
    assert ab_final["difficulty"] == ba_final["difficulty"]
    assert ab_final["due"] == ba_final["due"]
    assert ab_final["card_state"] == ba_final["card_state"]


def test_6_extended_offline_period_computes_low_retrievability(monkeypatch):
    client_old, _ = _make_harness(monkeypatch)
    old_ts = datetime.now(timezone.utc) - timedelta(days=120)
    old_rec = client_old.post("/api/sync/push", json={
        "device_id": "dev-phone-1",
        "operations": [_review_op("op-old", "rev-old-0001", "w_001", 3, _iso(old_ts), seq=1)],
    }).json()["acks"][0]["fsrs_reconciliation"]

    client_now, _ = _make_harness(monkeypatch)
    now_ts = datetime.now(timezone.utc) - timedelta(minutes=5)
    now_rec = client_now.post("/api/sync/push", json={
        "device_id": "dev-phone-1",
        "operations": [_review_op("op-now", "rev-now-0001", "w_001", 3, _iso(now_ts), seq=1)],
    }).json()["acks"][0]["fsrs_reconciliation"]

    assert old_rec["scheduled"] is True
    assert 0.0 < old_rec["retrievability"] < now_rec["retrievability"]
    assert old_rec["retrievability"] < 0.7


def test_7_malformed_and_invalid_review_payloads_rejected(monkeypatch):
    client, sync_repo = _make_harness(monkeypatch)
    ts = _iso(datetime.now(timezone.utc) - timedelta(minutes=10))
    bad_ops = [
        _review_op("op-bad1", "rev-bad-0001", "w_001", 9, ts),
        _review_op("op-bad2", "rev-bad-0002", "w_001", 0, ts),
        _review_op("op-bad3", "rev-bad-0003", "", 3, ts),
        _review_op("op-bad4", "rev-bad-0004", "w_001", 3, ts, extra={"response_ms": -50}),
        _review_op("op-bad5", "rev-bad-0005", "w_001", 3, ts, extra={"client_seq": "nope"}),
    ]
    res = client.post("/api/sync/push", json={"device_id": "dev-phone-1", "operations": bad_ops}).json()
    statuses = [a["status"] for a in res["acks"]]
    assert statuses == ["rejected"] * 5
    assert len(sync_repo.review_events) == 0


def test_8_and_9_fake_mastered_and_fabricated_intervals_and_future_clock_ignored(monkeypatch):
    client, _ = _make_harness(monkeypatch)
    future_ts = datetime.now(timezone.utc) + timedelta(days=365)
    ack = client.post("/api/sync/push", json={
        "device_id": "dev-phone-1",
        "operations": [_review_op(
            "op-spoof",
            "rev-spoof-001",
            "w_001",
            1,  # Again
            _iso(future_ts),
            extra={
                "status": "MASTERED",
                "mastered": True,
                "srs_stability": 9999.0,
                "srs_difficulty": 0.1,
                "interval": 3650,
                "next_review_at": "2099-01-01T00:00:00Z",
                "xp_awarded": 5000,
            },
        )],
    }).json()["acks"][0]
    assert ack["status"] == "applied"
    assert ack["clock_skew_clamped"] is True
    assert "status:MASTERED" in ack["ignored_fields"]
    assert "srs_stability" in ack["ignored_fields"]
    assert "interval" in ack["ignored_fields"]
    assert "xp_awarded" in ack["ignored_fields"]
    rec = ack["fsrs_reconciliation"]
    assert rec["mastered_claimed"] is False
    assert rec["stability"] < 10.0  # NOT 9999!
    assert rec["card_state"] == "learning"


def test_10_partial_batch_failure_then_retry_is_idempotent(monkeypatch):
    client, sync_repo = _make_harness(monkeypatch)
    ts = _iso(datetime.now(timezone.utc) - timedelta(hours=1))
    good_op = _review_op("op-p1", "rev-part-001", "w_001", 3, ts, seq=1)
    bad_op = _review_op("op-p2", "rev-part-002", "w_001", 99, ts, seq=2)
    fixed_op = _review_op("op-p2-fix", "rev-part-003", "w_001", 4, _iso(datetime.now(timezone.utc) - timedelta(minutes=20)), seq=2)

    first = client.post("/api/sync/push", json={"device_id": "dev-phone-1", "operations": [good_op, bad_op]}).json()
    assert [a["status"] for a in first["acks"]] == ["applied", "rejected"]
    assert len(sync_repo.review_events) == 1

    retry = client.post("/api/sync/push", json={"device_id": "dev-phone-1", "operations": [good_op, fixed_op]}).json()
    assert [a["status"] for a in retry["acks"]] == ["duplicate", "applied"]
    assert len(sync_repo.review_events) == 2
    assert retry["acks"][1]["fsrs_reconciliation"]["replayed_event_count"] == 2
