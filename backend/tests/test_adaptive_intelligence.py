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
