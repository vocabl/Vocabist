"""Regression tests for onboarding personalisation in mission and daily plan candidate ranking."""

from __future__ import annotations

import os
import sys

os.environ.setdefault("DB_BACKEND", "mongo")
os.environ.setdefault("VOCABIST_ALLOW_LEGACY_DB", "1")
BACKEND = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, BACKEND)

import server  # noqa: E402


def test_mission_candidate_key_prefers_level_and_goal_topics():
    words = [
        {"id": "w_c2_acad", "cefr": "C2", "topic": "academic", "academic_importance": 5, "frequency": 2},
        {"id": "w_a2_ev", "cefr": "A2", "topic": "everyday", "academic_importance": 1, "frequency": 5},
        {"id": "w_a2_biz", "cefr": "A2", "topic": "business", "academic_importance": 4, "frequency": 5},
        {"id": "w_b1_ev", "cefr": "B1", "topic": "everyday", "academic_importance": 3, "frequency": 4},
    ]

    # A2 learner with everyday goal should receive A2 everyday words first, not C2 academic.
    ranked_a2 = sorted(words, key=lambda w: server._mission_candidate_key(w, "A2", {"everyday"}))
    assert [w["id"] for w in ranked_a2[:3]] == ["w_a2_ev", "w_a2_biz", "w_b1_ev"]
    assert ranked_a2[-1]["id"] == "w_c2_acad"

    # C1 learner with academic goal should receive C2 academic (distance 1, matching topic) ahead of A2.
    ranked_c1 = sorted(words, key=lambda w: server._mission_candidate_key(w, "C1", {"academic"}))
    assert ranked_c1[0]["id"] == "w_c2_acad"

    # When level and goals are unset, falls back to academic_importance, frequency, id.
    ranked_default = sorted(words, key=lambda w: server._mission_candidate_key(w, None, set()))
    assert ranked_default[0]["id"] == "w_c2_acad"
    assert ranked_default[1]["id"] == "w_a2_biz"


def test_goal_topics_for_profile_maps_saved_goals():
    topics = server._goal_topics_for_profile({"preferences": {"learning_goals": ["everyday", "academic"]}})
    assert "everyday" in topics
    assert "academic" in topics
    assert "science" in topics
    assert server._goal_topics_for_profile({}) == set()
