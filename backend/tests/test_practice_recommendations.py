"""Evidence-based practice recommendations (practice_recommendations.py). Pure."""
import os
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import practice_recommendations as pr  # noqa: E402

NOW = datetime(2026, 12, 6, 12, 0, tzinfo=timezone.utc)
WORDS = {i: {"id": i, "headword": i} for i in ("affect", "effect", "calm", "brave", "eager", "quiet", "loud")}


def P(i, status="LEARNING", recent=(1,), skills=None, due_days=5):
    return {"word_id": i, "status": status, "times_seen": 4, "recent_results": list(recent),
            "skills": skills or {}, "next_review_at": NOW + timedelta(days=due_days),
            "last_reviewed_at": NOW - timedelta(days=1), "srs_stability": 5.0, "scheduler_version": 2}


def E(i, ok, mode="multiple_choice", confused=None):
    props = {"word_id": i, "correct": ok, "mode": mode}
    if confused:
        props["confused_with"] = confused
    return {"props": props, "created_at": NOW}


def kinds(recs):
    return [r["kind"] for r in recs]


def test_new_learner_gets_no_fake_personal_advice():
    assert pr.recommendations([], [], WORDS, NOW) == []


def test_each_recommendation_is_backed_by_evidence():
    prog = [P("affect", recent=(1, 0, 0)), P("calm", skills={"recognition": 3, "recall": 0}),
            P("brave", "RECALLING", skills={"recognition": 2, "recall": 1, "context": 0}),
            P("eager", "MASTERED", skills={"recognition": 3, "recall": 2, "context": 2}),
            P("quiet", due_days=-2), {"word_id": "unpublished", "times_seen": 3, "status": "LEARNING",
                                      "recent_results": [0, 0]}]
    ev = [E("affect", False, confused="effect"), E("affect", False, confused="effect"), E("calm", True)]
    recs = pr.recommendations(prog, ev, WORDS, NOW, sentence_ids={"brave"})
    k = kinds(recs)
    assert k[0] == "review" and recs[0]["evidence"]["overdue"] == 1            # overdue reviews first
    by = {r["kind"]: r for r in recs}
    assert by["struggling"]["word_ids"] == ["affect"] and "2 of your last 3" in by["struggling"]["reason"]
    assert by["confusion"]["word_ids"] == ["affect", "effect"] and by["confusion"]["mode"] == "multiple_choice"
    assert "2 times" in by["confusion"]["reason"]
    assert by["recall_gap"]["word_ids"] == ["calm"] and by["recall_gap"]["mode"] == "spelling"
    assert by["context_gap"]["word_ids"] == ["brave"] and by["context_gap"]["mode"] == "fill_blank"
    assert by["use_it"]["word_ids"] == ["eager"]                                 # brave already has a sentence
    assert all("unpublished" not in r["word_ids"] for r in recs)
    assert all(r["reason"] and r["href"] for r in recs)


def test_one_confusion_is_not_a_pattern_and_listening_needs_enough_answers():
    prog = [P("affect"), P("loud")]
    one = pr.recommendations(prog, [E("affect", False, confused="effect")], WORDS, NOW)
    assert "confusion" not in kinds(one)
    few = [E("loud", False, "listening_choice")] * 4
    assert "listening_gap" not in kinds(pr.recommendations(prog, few, WORDS, NOW))
    many = few + [E("loud", True, "listening_choice")] * 2
    recs = pr.recommendations(prog, many, WORDS, NOW)
    lg = next(r for r in recs if r["kind"] == "listening_gap")
    assert "33% of your last 6" in lg["reason"]
    assert "listening_gap" not in kinds(pr.recommendations(prog, many, WORDS, NOW, audio=False))


def test_path_stage_and_time_available():
    path = {"id": "lp_x", "status": "active", "title": "Professional English",
            "next_activity": {"stage": "s1", "title": "Essential vocabulary", "href": "/session?source=path&ref=lp_x:s1"},
            "stages": [{"key": "s1", "word_ids": ["calm", "brave", "eager"], "done_items": 1, "total_items": 3}]}
    recs = pr.recommendations([], [], WORDS, NOW, path=path)
    assert recs[0]["kind"] == "path" and "2 items left" in recs[0]["reason"]
    assert recs[0]["href"].endswith("lp_x:s1")
    paused = pr.recommendations([], [], WORDS, NOW, path={**path, "status": "paused"})
    assert paused == []
    many = [P(w, recent=(0, 0)) for w in WORDS]
    short = next(r for r in pr.recommendations(many, [], WORDS, NOW, minutes=3) if r["kind"] == "struggling")
    assert len(short["word_ids"]) == 3 and short["estimated_minutes"] == 3


def test_question_why_uses_engine_reasons_without_jargon():
    assert pr.question_why(["weak_recall", "needs_recall"]) == "You recognise this word. Now recall it without options."
    assert pr.question_why(["high_recognition"]).startswith("A new word")
    assert pr.question_why([]) is None
    for _, text in pr.WHY:
        assert "FSRS" not in text and "stability" not in text
