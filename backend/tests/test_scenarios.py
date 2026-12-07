"""Contextual English scenarios (scenarios.py, scenario_content.py): publish gate, learner
view without answers, server scoring, recommendations. Pure."""
import copy
import os
import sys
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest  # noqa: E402

import scenarios as sc  # noqa: E402
from scenario_content import SCENARIOS  # noqa: E402


def test_curated_scenarios_pass_the_gate_and_are_varied():
    assert len(SCENARIOS) >= 8 and len({s["id"] for s in SCENARIOS}) == len(SCENARIOS)
    assert len({s["category"] for s in SCENARIOS}) >= 8
    assert {s["level"] for s in SCENARIOS} >= {"A2", "B1", "B2", "C1"}
    for s in SCENARIOS:
        r = sc.readiness(s)
        assert r["ready"], (s["id"], r["blocking"])
        assert len({q["type"] for q in s["questions"]}) >= sc.MIN_QUESTION_TYPES
    answers = Counter(q["answer"] for s in SCENARIOS for q in s["questions"])
    assert len(answers) >= 3 and max(answers.values()) < 0.5 * sum(answers.values())   # no "always A"


def test_gate_blocks_bad_content():
    base = copy.deepcopy(SCENARIOS[0])
    assert "AI_NOT_REVIEWED" in {b["code"] for b in sc.readiness({**base, "provenance": "AI_GENERATED"})["blocking"]}
    assert sc.readiness({**base, "provenance": "AI_GENERATED"}, reviewed=True)["ready"]
    bad_q = copy.deepcopy(base)
    bad_q["questions"][0]["answer"] = 7
    assert "MALFORMED_QUESTION" in {b["code"] for b in sc.readiness(bad_q)["blocking"]}
    same = copy.deepcopy(base)
    for q in same["questions"]:
        q["type"] = "natural_expression"
    assert "FEW_QUESTION_TYPES" in {b["code"] for b in sc.readiness(same)["blocking"]}
    vocab = {**base, "vocabulary": [{"headword": "ubiquitous", "note": "found everywhere"}]}
    assert "VOCABULARY_NOT_IN_TEXT" in {b["code"] for b in sc.readiness(vocab)["blocking"]}
    region = {**base, "regional_notes": [{"variant": "indian", "note": "x"}]}
    assert "MALFORMED_REGIONAL_NOTE" in {b["code"] for b in sc.readiness(region)["blocking"]}
    cjk = {**base, "context": base["context"] + " 幅"}
    assert "NON_ENGLISH_TEXT" in {b["code"] for b in sc.readiness(cjk)["blocking"]}
    assert "INVALID_CATEGORY" in {b["code"] for b in sc.readiness({**base, "category": "x"})["blocking"]}


def test_learner_view_hides_answers_and_links_published_words():
    s = next(x for x in SCENARIOS if x["id"] == "giving-feedback-to-a-colleague")
    v = sc.public_view({**s, "status": "PUBLISHED", "reviewed_by": "admin"}, {"candid": "w_candid"})
    assert all(set(q) == {"type", "type_label", "prompt", "options"} for q in v["questions"])
    assert "reviewed_by" not in v and "status" not in v
    assert next(x for x in v["vocabulary"] if x["headword"] == "candid")["word_id"] == "w_candid"
    assert next(x for x in v["vocabulary"] if x["headword"] == "key points")["word_id"] is None
    assert v["writing_task"]["word_id"] == "w_candid"


def test_scoring_and_recommendation_order():
    s = SCENARIOS[0]
    right = [q["answer"] for q in s["questions"]]
    assert sc.score(s, right)["correct"] == len(right)
    assert sc.score(s, [(a + 1) % len(q["options"]) for a, q in zip(right, s["questions"])])["correct"] == 0
    with pytest.raises(ValueError):
        sc.score(s, right[:-1])
    pub = [{"id": "a", "category": "shopping", "level": "A2"}, {"id": "b", "category": "meetings", "level": "B1"},
           {"id": "c", "category": "meetings", "level": "C1"}, {"id": "d", "category": "meetings", "level": "B2"}]
    ids = [x["id"] for x in sc.recommend(pub, "B1", ["meetings"], {"b"})]
    assert ids == ["d", "c", "a", "b"]      # not done first; then goal category; then closest level
