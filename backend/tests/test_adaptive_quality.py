"""M1.2 Adaptive Vocabulary Intelligence real-world quality, stability, fairness,
effectiveness, FSRS-authority, and performance benchmark tests.
"""
from __future__ import annotations

import json
import os
import sys
import time
from datetime import datetime, timedelta, timezone

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

import adaptive_intelligence as ai  # noqa: E402
from tools.eval_adaptive_quality import run_evaluation  # noqa: E402

NOW = datetime(2026, 12, 27, 12, 0, tzinfo=timezone.utc)
WORDS = {
    f"w_{i}": {"id": f"w_{i}", "headword": f"word{i}", "relations": {}}
    for i in range(60)
}
WORDS["w_affect"] = {"id": "w_affect", "headword": "affect", "relations": {"confusing_words": [{"ref": "w_effect", "headword": "effect"}]}}
WORDS["w_effect"] = {"id": "w_effect", "headword": "effect", "relations": {"confusing_words": [{"ref": "w_affect", "headword": "affect"}]}}


def _ev(aid: str, wid: str, mode: str, correct: bool, *, confused_with=None, response_ms=5000, days_ago=1):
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


def _canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str)


def test_m12_ten_profile_evaluation_meets_target():
    report = run_evaluation()
    assert report["profiles_evaluated"] == 10
    assert report["meets_target"] is True, report
    assert report["score_pct"] == 100.0, [
        (p["id"], p["failed_checks"]) for p in report["profiles"] if not p["all_passed"]
    ]


def test_zero_event_cold_start_gets_honest_default_without_fabricated_weakness():
    ins = ai.build_adaptive_insights([], [], WORDS, NOW)
    assert ins["weakness_model"]["insufficient_data"] is True
    assert ins["weakness_model"]["weak_words"] == []
    assert ins["weakness_model"]["weakest_skills"] == []
    assert ins["confusion_pairs"] == []
    assert any(r["kind"] == "smart_review_default" for r in ins["recommendations"])
    assert ins["fsrs_authoritative"] is True


def test_recognition_only_learner_not_falsely_flagged_weak_in_independent_usage():
    progs = [
        {"word_id": f"w_{i}", "times_seen": 5, "status": "LEARNING", "recent_results": [1, 1, 1], "skills": {"recognition": 4}}
        for i in range(6)
    ]
    events = [_ev(f"r{i}", f"w_{i}", "multiple_choice", True, days_ago=1) for i in range(6)]
    wm = ai.build_weakness_model(progs, events, WORDS, NOW)
    by_skill = {s["skill"]: s for s in wm["skills"]}
    assert by_skill["recognition"]["status"] == "strong"
    assert by_skill["independent_usage"]["status"] == "insufficient_data"
    assert by_skill["independent_usage"]["accuracy"] is None


def test_stale_confusion_pairs_excluded_from_active_recommendations():
    stale_events = [
        _ev("s1", "w_affect", "multiple_choice", False, confused_with="w_effect", days_ago=45),
        _ev("s2", "w_affect", "fill_blank", False, confused_with="w_effect", days_ago=40),
    ]
    assert ai.detect_confusion_pairs(stale_events, WORDS, now=NOW) == []
    ins = ai.build_adaptive_insights([], stale_events, WORDS, NOW)
    assert ins["confusion_pairs"] == []
    assert all(r["kind"] not in ("confusion", "confusion_remediation") for r in ins["recommendations"])


def test_input_order_stability_and_duplicate_invariance():
    progs = [
        {"word_id": "w_1", "times_seen": 4, "status": "LEARNING", "recent_results": [0, 0, 1], "skills": {}},
        {"word_id": "w_2", "times_seen": 4, "status": "LEARNING", "recent_results": [1, 1, 1], "skills": {}},
        {"word_id": "w_3", "times_seen": 4, "status": "LEARNING", "recent_results": [0, 0, 0], "skills": {}},
    ]
    events = [
        _ev("a1", "w_affect", "multiple_choice", False, confused_with="w_effect", days_ago=3),
        _ev("a2", "w_affect", "fill_blank", False, confused_with="w_effect", days_ago=2),
        _ev("a3", "w_1", "spelling", False, days_ago=2),
        _ev("a4", "w_1", "spelling", False, days_ago=1),
        _ev("a5", "w_3", "spelling", False, days_ago=1),
        _ev("a6", "w_3", "spelling", False, days_ago=1),
        _ev("a7", "w_2", "spelling", True, days_ago=1),
    ]
    base = ai.build_adaptive_insights(progs, events, WORDS, NOW)
    reordered = ai.build_adaptive_insights(list(reversed(progs)), list(reversed(events)), WORDS, NOW)
    duplicated = ai.build_adaptive_insights(progs, events + events, WORDS, NOW)
    assert _canon(base) == _canon(reordered)
    assert _canon(base) == _canon(duplicated)


def test_effectiveness_observational_and_post_regression_uncertain():
    cutoff = NOW - timedelta(days=7)
    events = [
        # Pre: 0/3 (0%)
        _ev("p1", "w_1", "fill_blank", False, days_ago=12),
        _ev("p2", "w_1", "fill_blank", False, days_ago=11),
        _ev("p3", "w_1", "fill_blank", False, days_ago=10),
        # Post early: 2/2 (100%), Post late: 0/2 (0%) -> overall 50% (+50 delta) BUT regressed!
        _ev("q1", "w_1", "fill_blank", True, days_ago=6),
        _ev("q2", "w_1", "fill_blank", True, days_ago=5),
        _ev("q3", "w_1", "fill_blank", False, days_ago=2),
        _ev("q4", "w_1", "fill_blank", False, days_ago=1),
    ]
    eff = ai.measure_remediation_effectiveness(events, cutoff, now=NOW)
    assert eff["observational"] is True
    assert eff["post_regression_detected"] is True
    assert eff["outcome"] == "uncertain"
    assert eff["pre_window_days"] == 30
    assert eff["post_window_days"] == 7
    assert any("declined" in lim.lower() for lim in eff["limitations"])


def test_slow_but_accurate_gets_optional_fluency_tip_not_weakness():
    progs = [{"word_id": f"w_{i}", "times_seen": 5, "status": "LEARNING", "recent_results": [1, 1, 1], "skills": {}} for i in range(3)]
    events = [_ev(f"e{i}", f"w_{i % 3}", "multiple_choice", True, response_ms=32000, days_ago=1) for i in range(6)]
    ins = ai.build_adaptive_insights(progs, events, WORDS, NOW)
    assert ins["weakness_model"]["weak_words"] == []
    assert ins["weakness_model"]["weakest_skills"] == []
    by_skill = {s["skill"]: s for s in ins["weakness_model"]["skills"]}
    assert by_skill["recognition"]["status"] == "strong"
    assert by_skill["recognition"]["fluency_note"] is not None
    assert any(r["kind"] == "fluency_practice" for r in ins["recommendations"])


def test_performance_scales_cleanly_on_large_and_duplicate_heavy_histories():
    progs = [{"word_id": f"w_{i}", "times_seen": 5, "status": "LEARNING", "recent_results": [1, 0, 1]} for i in range(50)]
    events = [
        _ev(f"ev_{i}", f"w_{i % 50}", "multiple_choice", i % 3 != 0, response_ms=5000, days_ago=(i % 20) + 1)
        for i in range(2000)
    ]
    t0 = time.perf_counter()
    res = ai.build_adaptive_insights(progs, events, WORDS, NOW)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    assert res["error_summary"]["total_attempts"] == 2000
    assert elapsed_ms < 2000.0, f"2000-event adaptive computation too slow: {elapsed_ms:.1f} ms"
