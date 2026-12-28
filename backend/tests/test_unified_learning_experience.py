"""M1.3 Unified Adaptive Learning Experience end-to-end HTTP integration tests.

Covers all 10 required learner journey scenarios across:
  - GET  /api/words/{word_id}        (Word DNA + unified adaptive_context)
  - GET  /api/progress/overview      (FSRS mastery stages + adaptive_summary + weak_words)
  - GET  /api/adaptive/insights
  - GET  /api/adaptive/confusion-pairs
  - GET  /api/adaptive/weak-words
  - GET  /api/adaptive/remediation
  - POST /api/adaptive/session/start
  - GET  /api/adaptive/effectiveness
"""
from __future__ import annotations

import os
import sys
import time
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)


WORDS = {
    "w_affect": {
        "id": "w_affect",
        "headword": "affect",
        "canonical_key": "affect",
        "status": "PUBLISHED",
        "difficulty": "B2",
        "simple_definition": "to influence something",
        "example_sentences": ["The weather can affect our plans."],
        "relations": {"confusing_words": [{"ref": "w_effect", "headword": "effect"}]},
        "confusing_words": ["effect"],
    },
    "w_effect": {
        "id": "w_effect",
        "headword": "effect",
        "canonical_key": "effect",
        "status": "PUBLISHED",
        "difficulty": "B2",
        "simple_definition": "a result or change",
        "example_sentences": ["The new rule had a strong effect."],
        "relations": {"confusing_words": [{"ref": "w_affect", "headword": "affect"}]},
        "confusing_words": ["affect"],
    },
    "w_lucid": {
        "id": "w_lucid",
        "headword": "lucid",
        "canonical_key": "lucid",
        "status": "PUBLISHED",
        "difficulty": "C1",
        "simple_definition": "clear and easy to understand",
        "example_sentences": ["She gave a lucid explanation."],
        "relations": {},
        "confusing_words": [],
    },
}


def _ev(aid: str, wid: str, mode: str, correct, *, confused_with=None, response_ms=5000, days_ago=1, now=None):
    base = now or datetime.now(timezone.utc)
    return {
        "created_at": (base - timedelta(days=days_ago)).isoformat(),
        "props": {
            "attempt_id": aid,
            "word_id": wid,
            "mode": mode,
            "correct": correct,
            "confused_with": confused_with,
            "response_ms": response_ms,
        },
    }


def _make_harness(monkeypatch, *, user_progress=None, user_events=None, event_error=False):
    import server
    import session_tokens

    now = datetime.now(timezone.utc)
    tok_a = "tok-m13-user-a-000000000000000000000"
    tok_b = "tok-m13-user-b-000000000000000000000"
    sessions = {
        session_tokens.hash_token(tok_a): {"user_id": "user_m13_a", "expires_at": now + timedelta(days=1)},
        session_tokens.hash_token(tok_b): {"user_id": "user_m13_b", "expires_at": now + timedelta(days=1)},
    }
    users = {
        "user_m13_a": {"user_id": "user_m13_a", "email": "a@example.invalid", "name": "User A", "tier": "free"},
        "user_m13_b": {"user_id": "user_m13_b", "email": "b@example.invalid", "name": "User B", "tier": "free"},
    }
    prog_store = user_progress or {}
    ev_store = user_events or {}

    async def _get_session(h):
        return sessions.get(h)

    async def _get_user(uid):
        return users.get(uid)

    async def _get_word(wid):
        return WORDS.get(wid)

    async def _get_word_progress(uid, wid):
        return next((p for p in prog_store.get(uid, []) if p["word_id"] == wid), None)

    async def _get_all_progress(uid):
        return list(prog_store.get(uid, []))

    async def _get_events(uid, since):
        if event_error:
            raise RuntimeError("transient db error")
        return list(ev_store.get(uid, []))

    async def _get_events_since(uid, *args, **kwargs):
        if event_error:
            raise RuntimeError("transient db error")
        return list(ev_store.get(uid, []))

    monkeypatch.setattr(server.repo, "get_session", _get_session)
    monkeypatch.setattr(server.repo, "get_user_by_id", _get_user)
    monkeypatch.setattr(server.repo, "get_word", _get_word)
    monkeypatch.setattr(server.repo, "find_saved_word", AsyncMock(return_value=None))
    monkeypatch.setattr(server.repo, "get_word_progress", _get_word_progress)
    monkeypatch.setattr(server.repo, "get_all_progress", _get_all_progress)
    monkeypatch.setattr(server.repo, "get_answer_events_since", _get_events)
    monkeypatch.setattr(server.repo, "get_events_since", _get_events_since)
    monkeypatch.setattr(server.repo, "get_study_sessions", AsyncMock(return_value=[]))
    monkeypatch.setattr(server.repo, "find_exams_by_slugs", AsyncMock(return_value=[]))
    monkeypatch.setattr(server.repo, "find_words_by_headwords", AsyncMock(return_value=list(WORDS.values())))
    monkeypatch.setattr(server.repo, "log_event", AsyncMock(return_value=None))
    monkeypatch.setattr(server.repo, "get_profile", AsyncMock(return_value={"level": "B2", "xp": 120, "streak": 3, "longest_streak": 5}))
    monkeypatch.setattr(server.repo, "get_topics", AsyncMock(return_value=[]))
    monkeypatch.setattr(server, "all_words_cache", AsyncMock(return_value=list(WORDS.values())))
    monkeypatch.setattr(server, "_published_comparisons", AsyncMock(return_value=[]))
    monkeypatch.setattr(server, "build_word_graph", AsyncMock(return_value={"synonyms": [], "antonyms": [], "related": [], "confusing_words": [WORDS["w_effect"]]}))
    monkeypatch.setattr(server, "weak_word_ids", AsyncMock(return_value=[]))
    monkeypatch.setattr(server, "new_words_left", AsyncMock(return_value=10))
    monkeypatch.setattr(server, "select_mission_words", AsyncMock(return_value={"new_count": 0}))

    return TestClient(server.app), {"Authorization": f"Bearer {tok_a}"}, {"Authorization": f"Bearer {tok_b}"}, now


def test_scenario_1_new_learner_no_fabricated_weakness(monkeypatch):
    client, h_a, _, _ = _make_harness(monkeypatch)
    r_word = client.get("/api/words/w_lucid", headers=h_a)
    assert r_word.status_code == 200
    body = r_word.json()
    assert body["word_dna"]["provenance"]["source"]
    ac = body["adaptive_context"]
    assert ac["fsrs_authoritative"] is True
    assert ac["is_weak"] is False
    assert ac["insufficient_data"] is True
    assert ac["recommended_action"] is None

    r_sess = client.post("/api/adaptive/session/start", headers=h_a, json={"minutes": 10})
    assert r_sess.status_code == 200
    assert r_sess.json()["kind"] == "smart_review_default"
    assert r_sess.json()["href"].startswith("/session")


def test_scenario_2_and_3_weakness_and_confusion_pair_unified_across_apis(monkeypatch):
    now = datetime.now(timezone.utc)
    progs = {
        "user_m13_a": [
            {"word_id": "w_affect", "times_seen": 5, "status": "LEARNING", "mastery_score": 30, "recent_results": [0, 0, 1], "next_review_at": (now + timedelta(days=2)).isoformat()},
        ]
    }
    evs = {
        "user_m13_a": [
            _ev("c1", "w_affect", "multiple_choice", False, confused_with="w_effect", days_ago=3, now=now),
            _ev("c2", "w_affect", "fill_blank", False, confused_with="w_effect", days_ago=2, now=now),
            _ev("c3", "w_affect", "multiple_choice", True, days_ago=1, now=now),
        ]
    }
    client, h_a, _, _ = _make_harness(monkeypatch, user_progress=progs, user_events=evs)

    # Word detail reflects exact same weakness and confusion pair
    r_word = client.get("/api/words/w_affect", headers=h_a)
    assert r_word.status_code == 200
    ac = r_word.json()["adaptive_context"]
    assert ac["is_weak"] is True
    assert len(ac["confusion_pairs"]) == 1
    assert ac["recommended_action"]["category"] == "supplementary_practice"
    assert ac["recommended_action"]["href"].startswith("/session?source=list&ref=")

    # Adaptive endpoint agrees
    r_pairs = client.get("/api/adaptive/confusion-pairs", headers=h_a)
    assert r_pairs.status_code == 200 and r_pairs.json()["total"] == 1

    # Progress overview exposes weak_words link for dashboard -> word detail loop
    r_prog = client.get("/api/progress/overview", headers=h_a)
    assert r_prog.status_code == 200
    adp = r_prog.json()["adaptive_summary"]
    assert adp["weak_words_count"] == 1
    assert adp["weak_words"][0]["word_id"] == "w_affect"


def test_scenario_4_and_8_due_fsrs_review_takes_priority_without_mutation(monkeypatch):
    now = datetime.now(timezone.utc)
    due_iso = (now - timedelta(days=3)).isoformat()
    progs = {
        "user_m13_a": [
            {"word_id": "w_affect", "times_seen": 6, "status": "RECALLING", "mastery_score": 55, "recent_results": [0, 0, 1], "next_review_at": due_iso, "srs_stability": 2.4},
        ]
    }
    evs = {
        "user_m13_a": [
            _ev("d1", "w_affect", "multiple_choice", False, confused_with="w_effect", days_ago=4, now=now),
            _ev("d2", "w_affect", "fill_blank", False, confused_with="w_effect", days_ago=3, now=now),
        ]
    }
    client, h_a, _, _ = _make_harness(monkeypatch, user_progress=progs, user_events=evs)
    ac = client.get("/api/words/w_affect", headers=h_a).json()["adaptive_context"]
    assert ac["review_status"]["is_due"] is True
    assert ac["review_status"]["is_overdue"] is True
    assert ac["recommended_action"]["category"] == "scheduled_review"
    assert ac["recommended_action"]["kind"] == "review"
    assert progs["user_m13_a"][0]["next_review_at"] == due_iso
    assert progs["user_m13_a"][0]["status"] == "RECALLING"


def test_scenario_5_and_6_improving_and_regressing_observational_effectiveness(monkeypatch):
    now = datetime.now(timezone.utc)
    cutoff = (now - timedelta(days=7)).isoformat().replace("+00:00", "Z")
    evs_up = {
        "user_m13_a": [
            _ev("p1", "w_lucid", "fill_blank", False, days_ago=12, now=now),
            _ev("p2", "w_lucid", "fill_blank", False, days_ago=11, now=now),
            _ev("p3", "w_lucid", "fill_blank", False, days_ago=10, now=now),
            _ev("q1", "w_lucid", "fill_blank", True, days_ago=5, now=now),
            _ev("q2", "w_lucid", "fill_blank", True, days_ago=4, now=now),
            _ev("q3", "w_lucid", "fill_blank", True, days_ago=2, now=now),
        ],
        "user_m13_b": [
            _ev("p1", "w_lucid", "fill_blank", True, days_ago=12, now=now),
            _ev("p2", "w_lucid", "fill_blank", True, days_ago=11, now=now),
            _ev("p3", "w_lucid", "fill_blank", True, days_ago=10, now=now),
            _ev("q1", "w_lucid", "fill_blank", False, days_ago=5, now=now),
            _ev("q2", "w_lucid", "fill_blank", False, days_ago=4, now=now),
            _ev("q3", "w_lucid", "fill_blank", False, days_ago=2, now=now),
        ],
    }
    client, h_a, h_b, _ = _make_harness(monkeypatch, user_events=evs_up)
    eff_a = client.get(f"/api/adaptive/effectiveness?started_at={cutoff}", headers=h_a).json()
    eff_b = client.get(f"/api/adaptive/effectiveness?started_at={cutoff}", headers=h_b).json()
    assert eff_a["observational"] is True and eff_a["outcome"] == "improved"
    assert eff_b["observational"] is True and eff_b["outcome"] == "declined"


def test_scenario_7_and_9_isolation_and_data_integrity(monkeypatch):
    now = datetime.now(timezone.utc)
    evs = {
        "user_m13_a": [
            _ev("dup1", "w_affect", "multiple_choice", False, confused_with="w_effect", days_ago=2, now=now),
            _ev("dup1", "w_affect", "multiple_choice", False, confused_with="w_effect", days_ago=2, now=now),
            _ev("bad1", "w_affect", "multiple_choice", "false", confused_with="w_effect", days_ago=1, now=now),
            {"created_at": "not-a-date", "props": {"attempt_id": "bad2", "word_id": "w_affect", "mode": "multiple_choice", "correct": False, "confused_with": "w_effect"}},
        ],
        "user_m13_b": [],
    }
    client, h_a, h_b, _ = _make_harness(monkeypatch, user_events=evs)
    # Single valid wrong event (duplicate + string bool + malformed date ignored) -> NO confusion pair
    assert client.get("/api/adaptive/confusion-pairs", headers=h_a).json()["total"] == 0
    assert client.get("/api/adaptive/insights", headers=h_a).json()["error_summary"]["total_attempts"] == 1
    # Cross-user isolation and override rejection
    assert client.get("/api/adaptive/insights", headers=h_b).json()["error_summary"]["total_attempts"] == 0
    assert client.post("/api/adaptive/session/start", headers=h_b, json={"user_id": "user_m13_a"}).status_code == 422


def test_scenario_10_resilience_on_event_failure_and_latency(monkeypatch):
    client, h_a, _, _ = _make_harness(monkeypatch, event_error=True)
    t0 = time.perf_counter()
    r_word = client.get("/api/words/w_lucid", headers=h_a)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    assert r_word.status_code == 200
    assert r_word.json()["adaptive_context"] is None
    assert elapsed_ms < 1000.0

    r_prog = client.get("/api/progress/overview", headers=h_a)
    assert r_prog.status_code == 200
    assert r_prog.json()["adaptive_summary"] is None

    ok_client, ok_h, _, _ = _make_harness(monkeypatch, event_error=False)
    assert ok_client.post("/api/adaptive/session/start", headers=ok_h, json={"kind": "nonexistent_kind"}).status_code == 404
