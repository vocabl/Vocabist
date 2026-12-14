"""Phrasal verbs, idioms, expressions and comparisons (expressions.py, expression_content.py,
practice_engine expression modes, content audit). Pure: no database, no network."""
import copy
import os
import subprocess
import sys
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest  # noqa: E402

import expressions as ex  # noqa: E402
from content_quality import publish_readiness, uses_word  # noqa: E402
from expression_content import COMPARISONS, EXPRESSIONS, PHRASAL_VERBS  # noqa: E402
from practice_engine import build_question, generate_question, score_answer  # noqa: E402
from seed_data import TOPICS  # noqa: E402

BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def codes(r, kind="blocking"):
    return {x["code"] for x in r[kind]}


def test_curated_expressions_pass_the_gate_with_valid_grammar_labels():
    slugs = {t["slug"] for t in TOPICS}
    assert len(PHRASAL_VERBS) >= 10 and len(EXPRESSIONS) >= 18
    assert len({e["headword"] for e in EXPRESSIONS}) == len(EXPRESSIONS)
    for e in EXPRESSIONS:
        r = publish_readiness({**e, "provenance": "CURATED"})
        assert r["ready"], (e["headword"], r["blocking"])
        assert e["topic"] in slugs, e["headword"]
        assert e["practice_items"].get("context"), e["headword"]
    for pv in PHRASAL_VERBS:
        ph = pv["phrasal"]
        assert ph["transitivity"] in ex.TRANSITIVITY
        assert (ph["separable"] is None) == (ph["transitivity"] == "intransitive"), pv["headword"]
        if ph["separable"] is not None:
            assert "order" in pv["practice_items"], pv["headword"]


def test_expression_rules_block_malformed_content():
    give_up = copy.deepcopy(PHRASAL_VERBS[0])
    bad = [({"phrasal": {**give_up["phrasal"], "verb": "take"}}, "MALFORMED_PHRASAL"),
           ({"phrasal": {**give_up["phrasal"], "transitivity": "sometimes"}}, "MALFORMED_PHRASAL"),
           ({"phrasal": {**give_up["phrasal"], "transitivity": "intransitive"}}, "MALFORMED_PHRASAL"),
           ({"phrasal": {**give_up["phrasal"], "separable": None}}, "MALFORMED_PHRASAL"),
           ({"entry_type": "idiom"}, "MALFORMED_PHRASAL"),
           ({"entry_type": "slang"}, "INVALID_ENTRY_TYPE"),
           ({"practice_items": {"particle": {**give_up["practice_items"]["particle"], "answer": 9}}},
            "MALFORMED_PRACTICE_ITEM"),
           ({"practice_items": {"context": {**give_up["practice_items"]["context"],
                                            "sentence": "No blank here."}}}, "MALFORMED_PRACTICE_ITEM"),
           ({"regional_notes": [{"variant": "texan", "note": "x"}]}, "MALFORMED_REGIONAL_NOTE")]
    for change, code in bad:
        assert code in codes(publish_readiness({**give_up, **change, "provenance": "CURATED"})), (change, code)
    idiom = copy.deepcopy(next(e for e in EXPRESSIONS if e["entry_type"] == "idiom"))
    assert "FORCED_ANTONYM" in codes(publish_readiness({**idiom, "antonyms": ["over the weather"]}))
    ai = {**give_up, "provenance": "AI_GENERATED"}
    assert "AI_NOT_REVIEWED" in codes(publish_readiness(ai)) and publish_readiness(ai, reviewed=True)["ready"]


def test_uses_word_understands_inflected_and_separated_phrasal_verbs():
    assert uses_word("My dad gave up smoking.", "give up")
    assert uses_word("Could you turn the music down?", "turn down")         # object in the middle
    assert uses_word("I'm looking forward to it.", "look forward to")
    assert uses_word("He was brought up by his aunt.", "bring up")
    assert not uses_word("He gave the book to me.", "give up")
    assert not uses_word("Turn left, then go down the road a long way.", "turn down")   # too far apart
    assert uses_word("She said hello.", "say") and uses_word("I made a cake.", "make")


def _pool():
    return [{**copy.deepcopy(e), "id": e["headword"].replace(" ", "-").replace("'", "")} for e in EXPRESSIONS]


def test_expression_questions_are_authored_and_scored_on_the_server():
    pool = _pool()
    put_off = next(w for w in pool if w["headword"] == "put off")
    order = build_question(put_off, "word_order", pool)
    assert order["answer"] == "The meeting is tomorrow, but we could put it off." and len(order["options"]) == 2
    assert score_answer(order, order["answer"])["correct"] and not score_answer(order, order["options"][0] if
                                                                              order["options"][0] != order["answer"]
                                                                              else order["options"][1])["correct"]
    particle = build_question(put_off, "particle_choice", pool)
    assert particle["answer"] == "off" and "____" in particle["prompt"] and "postponed" not in particle["prompt"]
    ctx = build_question(put_off, "expression_context", pool)
    assert ctx["answer"] == "put off" and ctx["explanation"].startswith("An event")
    mc = build_question(put_off, "multiple_choice", pool)
    defs = {w["simple_definition"] for w in pool}
    assert set(mc["options"]) <= defs                                       # distractors are other expressions
    idiom = next(w for w in pool if w["headword"] == "a piece of cake")
    assert build_question(idiom, "particle_choice", pool) is None             # not a phrasal verb
    assert build_question(idiom, "word_order", pool) is None


def test_mode_choice_moves_from_meaning_to_use_to_recall():
    pool = _pool()
    w = next(x for x in pool if x["headword"] == "give up")
    modes = {}
    for st in ("NEW", "LEARNING", "RECALLING", "MASTERED"):
        q = generate_question(w, pool, {"status": st, "times_seen": 2, "times_correct": 1, "recent_results": [1],
                                        "mastery_score": 50})
        modes[st] = q["mode"]
    assert modes == {"NEW": "multiple_choice", "LEARNING": "expression_context", "RECALLING": "word_order",
                     "MASTERED": "definition_recall"}
    import smart_review as sr
    assert {sr.skill_of(m) for m in ("particle_choice", "word_order", "expression_context")} == {"context"}


def test_comparisons_gate_view_and_scoring():
    assert len(COMPARISONS) >= 6
    for c in COMPARISONS:
        assert ex.comparison_readiness(c)["ready"], (c["id"], ex.comparison_readiness(c)["blocking"])
    c = copy.deepcopy(COMPARISONS[0])
    assert "MALFORMED_ITEMS" in {b["code"] for b in ex.comparison_readiness({**c, "headwords": ["borrow", "loan"]})["blocking"]}
    assert "AI_NOT_REVIEWED" in {b["code"] for b in ex.comparison_readiness({**c, "provenance": "AI_GENERATED"})["blocking"]}
    assert "MALFORMED_ERROR" in {b["code"] for b in ex.comparison_readiness(
        {**c, "typical_errors": [{"wrong": "x", "right": "x"}]})["blocking"]}
    v = ex.comparison_view(c, {"borrow": "w_borrow"})
    assert all(set(q) == {"prompt", "options"} for q in v["questions"])
    assert v["items"][0]["word_id"] == "w_borrow" and v["items"][1]["word_id"] is None
    right = [q["answer"] for q in c["questions"]]
    assert ex.score_comparison(c, right)["correct"] == len(right)
    with pytest.raises(ValueError):
        ex.score_comparison(c, right[:1])
    assert [x["id"] for x in ex.comparisons_for("Lend", COMPARISONS)] == ["borrow-vs-lend"]
    answers = Counter(q["answer"] for c in COMPARISONS for q in c["questions"])
    assert answers[0] < sum(answers.values())             # not every right answer can be the first option


def test_content_audit_reports_exact_counts():
    out = subprocess.run([sys.executable, os.path.join(BACKEND, "tools", "content_audit.py")], capture_output=True,
                         text=True, check=True).stdout
    import json
    r = json.loads(out)
    bank = r["word_bank.json"]
    assert bank["total"] == 210 and bank["blocking"].get("AI_NOT_REVIEWED") == 210
    assert bank["publish_ready_now"] == 0
    expr = r["expression_content.EXPRESSIONS"]
    # AI-drafted (provenance corrected in 7.1): blocked only until a person reviews them
    assert expr["publish_ready_now"] == 0 and expr["blocking"].get("AI_NOT_REVIEWED") == len(EXPRESSIONS)
    assert expr["publish_ready_if_reviewed"] == len(EXPRESSIONS)
    assert set(bank["audit"]) <= set(__import__("tools.content_audit", fromlist=["AUDIT_CODES"]).AUDIT_CODES) | {
        "DUPLICATE_HEADWORD"}


def test_a_context_item_on_an_entry_without_headword_is_reported_not_crashing():
    import expressions as ex
    w = {"entry_type": "expression", "headword": "", "practice_items": {"context": {
        "sentence": "____ it.", "options": ["a b", "c d"], "answer": 0, "explanation": "x"}}}
    codes = {p["code"] for p in ex.expression_problems(w)}
    assert "MALFORMED_PRACTICE_ITEM" in codes
