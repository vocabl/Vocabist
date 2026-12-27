"""Comprehensive tests for Adaptive Vocabulary Intelligence (M1.1).

Covers all 8 required learner scenarios, deterministic error classification,
confusion-pair thresholds, response-time intelligence, FSRS authority
preservation, remediation effectiveness, API contracts, and idempotency.
"""
from __future__ import annotations

import os
import sys
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import adaptive_intelligence as ai  # noqa: E402
import smart_review as sr  # noqa: E402

NOW = datetime(2026, 12, 27, 6, 0, tzinfo=timezone.utc)
WORDS = {
    "w_affect": {"id": "w_affect", "headword": "affect", "relations": {"confusing_words": [{"ref": "w_effect", "headword": "effect"}]}},
    "w_effect": {"id": "w_effect", "headword": "effect", "relations": {"confusing_words": [{"ref": "w_affect", "headword": "affect"}]}},
    "w_lucid": {"id": "w_lucid", "headword": "lucid", "relations": {}},
    "w_candid": {"id": "w_candid", "headword": "candid", "relations": {}},
}


def _ev(aid: str, wid: str, mode: str, correct: bool, *, confused_with=None, response_ms=None, days_ago=1):
    return {
        "created_at": (NOW - timedelta(days=days_ago)).isoformat(),
        "props": {
            "attempt_id": aid,
            "word_id": wid,
            "mode": mode,
            "correct": correct,
            "confused_with": confused_with,
            "response_ms": response_ms,
        },
    }


def test_scenario_1_repeated_confusion_pair_detected_and_prioritised():
    events = [
        _ev("a1", "w_affect", "multiple_choice", False, confused_with="w_effect", days_ago=5),
        _ev("a2", "w_affect", "fill_blank", False, confused_with="w_effect", days_ago=3),
        _ev("a3", "w_effect", "multiple_choice", True, confused_with="w_affect", days_ago=2),
        _ev("a4", "w_effect", "fill_blank", True, confused_with="w_affect", days_ago=1),
    ]
    pairs = ai.detect_confusion_pairs(events, WORDS)
    assert len(pairs) == 1
    p = pairs[0]
    assert {p["word_a"], p["word_b"]} == {"affect", "effect"}
    assert p["frequency"] == 2
    assert p["cross_mode"] is True
    assert p["verified_relation"] is True
    assert p["improving"] is True
    assert p["href"].startswith("/session?source=list&ref=")


def test_scenario_2_single_isolated_mistake_does_not_create_confusion_pair():
    events = [_ev("a1", "w_affect", "multiple_choice", False, confused_with="w_effect", days_ago=1)]
    assert ai.detect_confusion_pairs(events, WORDS) == []


def test_scenario_3_slow_correct_answer_is_hesitation_not_knowledge_failure():
    t = ai.analyze_response_time(sr.SLOW_ANSWER_MS + 5_000, "multiple_choice", True)
    assert t["is_slow"] is True
    assert t["status"] == "slow_correct_hesitation"
    cats = ai.classify_error_categories(correct=True, mode="multiple_choice", response_ms=sr.SLOW_ANSWER_MS + 5_000)
    assert cats == ["slow_uncertain_response"]
    # Missing timing data handled gracefully
    assert ai.analyze_response_time(None, "multiple_choice", True)["status"] == "timing_missing"


def test_scenario_4_and_5_remediation_effectiveness_improved_vs_declined():
    cutoff = NOW - timedelta(days=7)
    improved_events = [
        _ev("p1", "w_lucid", "fill_blank", False, response_ms=30000, days_ago=10),
        _ev("p2", "w_lucid", "fill_blank", False, response_ms=28000, days_ago=9),
        _ev("p3", "w_lucid", "fill_blank", True, response_ms=20000, days_ago=8),
        _ev("q1", "w_lucid", "fill_blank", True, response_ms=9000, days_ago=5),
        _ev("q2", "w_lucid", "fill_blank", True, response_ms=8000, days_ago=4),
        _ev("q3", "w_lucid", "fill_blank", True, response_ms=7000, days_ago=2),
    ]
    res_up = ai.measure_remediation_effectiveness(improved_events, cutoff)
    assert res_up["evidence_status"] == "sufficient"
    assert res_up["outcome"] == "improved"
    assert res_up["delta_accuracy_pct"] > 0

    declined_events = [
        _ev("p1", "w_candid", "fill_blank", True, days_ago=10),
        _ev("p2", "w_candid", "fill_blank", True, days_ago=9),
        _ev("p3", "w_candid", "fill_blank", True, days_ago=8),
        _ev("q1", "w_candid", "fill_blank", False, days_ago=5),
        _ev("q2", "w_candid", "fill_blank", False, days_ago=4),
        _ev("q3", "w_candid", "fill_blank", False, days_ago=2),
    ]
    res_down = ai.measure_remediation_effectiveness(declined_events, cutoff)
    assert res_down["outcome"] == "declined"


def test_scenario_6_insufficient_practice_history_honest_reporting():
    events = [_ev("a1", "w_lucid", "multiple_choice", False, days_ago=1)]
    model = ai.build_weakness_model([], events, WORDS, NOW)
    assert model["insufficient_data"] is True
    for sk in model["skills"]:
        assert sk["evidence_level"] == "insufficient"
        assert sk["accuracy"] is None
    eff = ai.measure_remediation_effectiveness(events, NOW - timedelta(days=3))
    assert eff["evidence_status"] == "insufficient_data"


def test_scenario_7_strong_recognition_weak_recall():
    events = (
        [_ev(f"r{i}", "w_lucid", "multiple_choice", True, days_ago=i + 1) for i in range(6)]
        + [_ev(f"d{i}", "w_lucid", "definition_recall", False, days_ago=i + 1) for i in range(5)]
    )
    model = ai.build_weakness_model([], events, WORDS, NOW)
    by_skill = {s["skill"]: s for s in model["skills"]}
    assert by_skill["recognition"]["status"] == "strong"
    assert by_skill["recall"]["status"] == "weak"


def test_scenario_8_strong_recall_weak_context():
    events = (
        [_ev(f"d{i}", "w_lucid", "definition_recall", True, days_ago=i + 1) for i in range(6)]
        + [_ev(f"c{i}", "w_lucid", "fill_blank", False, days_ago=i + 1) for i in range(5)]
    )
    model = ai.build_weakness_model([], events, WORDS, NOW)
    by_skill = {s["skill"]: s for s in model["skills"]}
    assert by_skill["recall"]["status"] == "strong"
    assert by_skill["context"]["status"] == "weak"


def test_error_taxonomy_and_idempotency():
    # Duplicate attempt_id counted only once
    dup = _ev("same_id", "w_affect", "spelling", False, days_ago=1)
    report = ai.classify_learner_events([dup, dup])
    assert report["total_attempts"] == 1
    assert report["category_counts"]["spelling_error"] == 1
    assert "collocation_mistake" in ai.classify_error_categories(correct=False, mode="collocation")
    assert "pronunciation_mistake" in ai.classify_error_categories(correct=False, mode="listening_choice")
    assert "sentence_construction_error" in ai.classify_error_categories(correct=False, mode="sentence_usage")
    assert "repeated_mistake" in ai.classify_error_categories(correct=False, mode="multiple_choice", recent_results=[0, 1, 0])


def test_fsrs_authority_preserved_in_adaptive_prioritisation():
    due_prog = {
        "word_id": "w_affect",
        "times_seen": 4,
        "status": "LEARNING",
        "recent_results": [0, 0, 1],
        "next_review_at": (NOW - timedelta(days=2)).isoformat(),
        "srs_stability": 1.5,
    }
    orig_next_review = due_prog["next_review_at"]
    orig_status = due_prog["status"]
    insights = ai.build_adaptive_insights([due_prog], [], WORDS, NOW)
    assert insights["fsrs_authoritative"] is True
    assert due_prog["next_review_at"] == orig_next_review
    assert due_prog["status"] == orig_status


@pytest.mark.asyncio
async def test_adaptive_endpoints_user_scoped_and_validated(monkeypatch):
    import server

    monkeypatch.setattr(server.repo, "get_all_progress", AsyncMock(return_value=[]))
    monkeypatch.setattr(server, "all_words_cache", AsyncMock(return_value=list(WORDS.values())))
    monkeypatch.setattr(server.repo, "get_answer_events_since", AsyncMock(return_value=[]))

    user = {"user_id": "user_000000000099"}
    ins = await server.adaptive_insights(minutes=10, user=user)
    assert ins["fsrs_authoritative"] is True
    pairs = await server.adaptive_confusion_pairs(offset=0, limit=10, user=user)
    assert pairs["total"] == 0 and pairs["pairs"] == []
    weak = await server.adaptive_weak_words(user=user)
    assert weak["weak_words"] == []
    rem = await server.adaptive_remediation(minutes=10, user=user)
    assert isinstance(rem["recommendations"], list)
    sess = await server.adaptive_session_start(server.AdaptiveSessionBody(minutes=10), user=user)
    assert sess["href"].startswith("/session")
    eff = await server.adaptive_effectiveness(started_at=None, user=user)
    assert eff["evidence_status"] == "no_remediation_recorded"
    with pytest.raises(server.HTTPException) as exc:
        await server.adaptive_effectiveness(started_at="not-a-date", user=user)
    assert exc.value.status_code == 422


def test_strict_boolean_correctness_rejects_strings_and_non_bools():
    bad_events = [
        _ev("b1", "w_lucid", "multiple_choice", "false", days_ago=1),
        _ev("b2", "w_lucid", "multiple_choice", "true", days_ago=1),
        _ev("b3", "w_lucid", "multiple_choice", None, days_ago=1),
        _ev("b4", "w_lucid", "multiple_choice", 1, days_ago=1),
        _ev("b5", "w_lucid", "multiple_choice", 0, days_ago=1),
        _ev("b6", "w_lucid", "multiple_choice", [], days_ago=1),
        _ev("ok1", "w_lucid", "multiple_choice", False, days_ago=1),
    ]
    report = ai.classify_learner_events(bad_events)
    assert report["total_attempts"] == 1
    assert report["skipped_invalid_attempts"] == 6
    assert ai.classify_error_categories(correct="false", mode="multiple_choice") == []


def test_malformed_word_dna_relations_handled_safely():
    weird_words = {
        "w_a": {"id": "w_a", "headword": "alpha", "relations": {"confusing_words": ["beta", 123, None, {"ref": ""}, {"headword": "Beta"}]}},
        "w_b": {"id": "w_b", "headword": "beta", "relations": "not-a-dict"},
    }
    events = [
        _ev("m1", "w_a", "multiple_choice", False, confused_with="w_b", days_ago=2),
        _ev("m2", "w_a", "fill_blank", False, confused_with="w_b", days_ago=1),
    ]
    pairs = ai.detect_confusion_pairs(events, weird_words)
    assert len(pairs) == 1
    assert pairs[0]["verified_relation"] is True


def test_timestamps_response_times_and_generators():
    # Missing, malformed, naive, and future timestamps
    events = [
        {"created_at": None, "props": {"attempt_id": "t1", "word_id": "w_lucid", "mode": "multiple_choice", "correct": False}},
        {"created_at": "not-a-ts", "props": {"attempt_id": "t2", "word_id": "w_lucid", "mode": "multiple_choice", "correct": False}},
        {"created_at": (NOW + timedelta(days=5)).isoformat(), "props": {"attempt_id": "t3", "word_id": "w_lucid", "mode": "multiple_choice", "correct": False}},
        {"created_at": (NOW - timedelta(days=1)).replace(tzinfo=None).isoformat(), "props": {"attempt_id": "t4", "word_id": "w_lucid", "mode": "multiple_choice", "correct": True}},
    ]
    model = ai.build_weakness_model([], events, WORDS, NOW)
    assert model["undated_events_skipped"] == 2
    assert model["skills"][0]["answered"] == 1  # only naive->UTC valid past event counted

    # Invalid / extreme response_ms
    for bad_ms in (-10, True, False, float("nan"), float("inf"), "abc", 999_999_999):
        r = ai.analyze_response_time(bad_ms, "multiple_choice", True)
        assert r["status"] == "timing_invalid"
        assert r["is_slow"] is False
        assert r["response_ms"] is None

    # Future & malformed remediation timestamps
    assert ai.measure_remediation_effectiveness(events, NOW + timedelta(days=2), now=NOW)["evidence_status"] == "future_remediation_timestamp"
    assert ai.measure_remediation_effectiveness(events, "bad-date", now=NOW)["evidence_status"] == "invalid_remediation_timestamp"

    # One-pass generators work cleanly across multiple passes
    gen_events = (_ev(f"g{i}", "w_affect", "multiple_choice", False, confused_with="w_effect", days_ago=1) for i in range(3))
    gen_progs = ({"word_id": "w_affect", "times_seen": 3, "status": "LEARNING", "recent_results": [0, 0, 0]} for _ in range(1))
    recs = ai.prioritise_adaptive_practice(gen_progs, gen_events, WORDS, NOW)
    assert any(r["kind"] == "confusion_remediation" for r in recs)


def test_all_nine_skills_have_supported_remediation_targets():
    assert set(ai.SKILL_KEYS) == set(ai.SKILL_REMEDIATION_MAP.keys())
    for sk, (mode, title, reason, target_kind) in ai.SKILL_REMEDIATION_MAP.items():
        assert mode and title and reason
        assert target_kind in ("list", "word_page")


def test_http_adaptive_auth_validation_and_two_user_isolation(monkeypatch):
    from fastapi.testclient import TestClient
    import server
    import session_tokens

    now = datetime.now(timezone.utc)
    tok_a = "tok-user-a-valid-00000000000000000000"
    tok_b = "tok-user-b-valid-00000000000000000000"
    tok_exp = "tok-expired-000000000000000000000000"

    sessions = {
        session_tokens.hash_token(tok_a): {"user_id": "user_00000000000a", "expires_at": now + timedelta(days=1)},
        session_tokens.hash_token(tok_b): {"user_id": "user_00000000000b", "expires_at": now + timedelta(days=1)},
        session_tokens.hash_token(tok_exp): {"user_id": "user_00000000000a", "expires_at": now - timedelta(hours=1)},
    }
    users = {
        "user_00000000000a": {"user_id": "user_00000000000a", "email": "a@example.com", "tier": "free"},
        "user_00000000000b": {"user_id": "user_00000000000b", "email": "b@example.com", "tier": "free"},
    }
    seen_progress_uids = []
    seen_event_uids = []

    async def _get_session(token_hash):
        return sessions.get(token_hash)

    async def _get_user(uid):
        return users.get(uid)

    async def _get_progress(uid):
        seen_progress_uids.append(uid)
        if uid == "user_00000000000a":
            return [{"word_id": "w_affect", "times_seen": 4, "status": "LEARNING", "recent_results": [0, 0, 1], "next_review_at": (now - timedelta(days=2)).isoformat()}]
        return []

    async def _get_events(uid, since):
        seen_event_uids.append(uid)
        if uid == "user_00000000000a":
            return [
                _ev("ea1", "w_affect", "multiple_choice", False, confused_with="w_effect", days_ago=2),
                _ev("ea2", "w_affect", "fill_blank", False, confused_with="w_effect", days_ago=1),
            ]
        return []

    monkeypatch.setattr(server.repo, "get_session", _get_session)
    monkeypatch.setattr(server.repo, "get_user_by_id", _get_user)
    monkeypatch.setattr(server.repo, "get_all_progress", _get_progress)
    monkeypatch.setattr(server.repo, "get_answer_events_since", _get_events)
    monkeypatch.setattr(server, "all_words_cache", AsyncMock(return_value=list(WORDS.values())))

    client = TestClient(server.app)

    # 1. Unauthenticated requests rejected with 401 on every adaptive endpoint
    for method, path in [
        ("GET", "/api/adaptive/insights"),
        ("GET", "/api/adaptive/confusion-pairs"),
        ("GET", "/api/adaptive/weak-words"),
        ("GET", "/api/adaptive/remediation"),
        ("POST", "/api/adaptive/session/start"),
        ("GET", "/api/adaptive/effectiveness"),
    ]:
        resp = client.request(method, path, json={} if method == "POST" else None)
        assert resp.status_code == 401, (method, path, resp.status_code)

    # 2. Invalid and expired tokens rejected with 401
    assert client.get("/api/adaptive/insights", headers={"Authorization": "Bearer invalid-token"}).status_code == 401
    assert client.get("/api/adaptive/insights", headers={"Authorization": f"Bearer {tok_exp}"}).status_code == 401

    # 3. User A sees own confusion pair & weak words; User B sees empty isolated state
    h_a = {"Authorization": f"Bearer {tok_a}"}
    h_b = {"Authorization": f"Bearer {tok_b}"}
    r_a = client.get("/api/adaptive/confusion-pairs", headers=h_a)
    r_b = client.get("/api/adaptive/confusion-pairs", headers=h_b)
    assert r_a.status_code == 200 and r_a.json()["total"] == 1
    assert r_b.status_code == 200 and r_b.json()["total"] == 0
    assert client.get("/api/adaptive/weak-words", headers=h_b).json()["weak_words"] == []
    assert "user_00000000000a" in seen_progress_uids and "user_00000000000b" in seen_progress_uids
    assert "user_00000000000a" in seen_event_uids and "user_00000000000b" in seen_event_uids

    # 4. Cannot override user_id in request body (extra="forbid" -> 422)
    assert client.post("/api/adaptive/session/start", headers=h_b, json={"user_id": "user_00000000000a"}).status_code == 422

    # 5. Unknown requested remediation kind returns 404 (no silent fallback)
    assert client.post("/api/adaptive/session/start", headers=h_a, json={"kind": "does_not_exist"}).status_code == 404

    # 6. Strict query parameter validation -> 422
    assert client.get("/api/adaptive/insights?minutes=1", headers=h_a).status_code == 422
    assert client.get("/api/adaptive/confusion-pairs?offset=-1", headers=h_a).status_code == 422
    assert client.get("/api/adaptive/confusion-pairs?limit=500", headers=h_a).status_code == 422
    future_ts = (now + timedelta(days=5)).isoformat().replace("+00:00", "Z")
    assert client.get(f"/api/adaptive/effectiveness?started_at={future_ts}", headers=h_a).status_code == 422

