"""Discover overview: real counts, own-exam only, honest recommendations."""
import os
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from discover_overview import build_discover_overview, build_suggestions  # noqa: E402

NOW = datetime(2026, 12, 3, 10, 0, tzinfo=timezone.utc)
TOPICS = [{"slug": "everyday", "name": "Everyday English"}, {"slug": "science", "name": "Science & Nature"}]
EXAMS = [{"slug": "ielts", "name": "IELTS"}, {"slug": "toefl", "name": "TOEFL"}]


def W(i, cefr, topic, exams=(), imp=0, freq=0):
    return {"id": i, "headword": i, "cefr": cefr, "topic": topic, "exam_relevance": list(exams),
            "academic_importance": imp, "frequency": freq, "simple_definition": f"def {i}"}


PUB = [
    W("a", "B1", "everyday", imp=1), W("b", "B1", "everyday", ("ielts",), imp=5),
    W("c", "B2", "science", ("ielts",), imp=3), W("d", "B1", "science", freq=9),
    W("e", "C1", "science"), W("f", None, "everyday"),
]


def test_level_counts_are_real_and_include_empty_levels():
    o = build_discover_overview({"level": "B1"}, PUB, [], TOPICS, EXAMS)
    counts = {l["cefr"]: l["word_count"] for l in o["levels"]}
    assert counts == {"A1": 0, "A2": 0, "B1": 3, "B2": 1, "C1": 1, "C2": 0}
    assert [l["cefr"] for l in o["levels"] if l["is_student_level"]] == ["B1"]
    assert o["published_total"] == 6


def test_new_student_gets_level_recommendations_ranked_like_mission():
    o = build_discover_overview({"level": "B1"}, PUB, [], TOPICS, EXAMS)
    assert o["recommended"]["reason"] == "New words at your level (B1)"
    assert [w["id"] for w in o["recommended"]["words"]] == ["b", "a", "d"]
    assert o["active_exam"] is None and o["continue_topic"] is None


def test_exam_student_sees_only_their_exam_and_unseen_words():
    progresses = [{"word_id": "b", "status": "LEARNING", "last_reviewed_at": NOW}]
    o = build_discover_overview({"level": "B2", "exam_slug": "ielts"}, PUB, progresses, TOPICS, EXAMS)
    assert o["active_exam"] == {"slug": "ielts", "name": "IELTS", "word_count": 2, "practised": 1}
    assert o["recommended"]["reason"] == "For your IELTS preparation"
    assert [w["id"] for w in o["recommended"]["words"]] == ["c"]


def test_continue_topic_and_topic_progress():
    progresses = [
        {"word_id": "a", "status": "MASTERED", "last_reviewed_at": NOW - timedelta(days=3)},
        {"word_id": "d", "status": "LEARNING", "last_reviewed_at": NOW - timedelta(hours=1)},
    ]
    o = build_discover_overview({}, PUB, progresses, TOPICS, EXAMS, saved_ids=["c"])
    assert o["topic_progress"] == {"everyday": {"practised": 1, "mastered": 1}, "science": {"practised": 1, "mastered": 0}}
    assert o["continue_topic"] == {"slug": "science", "name": "Science & Nature", "practised": 1, "total": 3}
    # no level, no exam: falls back to the topic; saved word c is not re-recommended
    assert o["recommended"]["reason"] == "More from Science & Nature"
    assert [w["id"] for w in o["recommended"]["words"]] == ["e"]


def test_nothing_to_recommend_is_reported_as_empty():
    o = build_discover_overview({"level": "C2"}, PUB, [], TOPICS, EXAMS)
    assert o["recommended"] == {"reason": None, "words": []}


def _rel(w, **fields):
    return {**w, "relations": {f: [{"ref": None, "headword": h} for h in hs] for f, hs in fields.items()}}


def test_suggestions_explain_why_and_never_repeat_known_words():
    calm = _rel(W("calm", "B1", "everyday"), antonyms=["anxious"], synonyms=["peaceful", "saved1"])
    pub = [calm, W("anxious", "B1", "everyday"), W("peaceful", "B2", "everyday"), W("saved1", "B1", "everyday"),
           W("harbour", "A2", "everyday"), W("lvl", "B1", "science", imp=9), W("gone", "B1", "science")]
    prog = [{"word_id": "calm", "status": "LEARNING", "last_reviewed_at": NOW},
            {"word_id": "gone", "status": "SEEN", "last_reviewed_at": NOW - timedelta(days=3)}]
    read = [{"id": "art1", "title": "A Busy Saturday", "vocabulary": [{"headword": "Harbour"}, {"headword": "calm"}]}]
    s = build_suggestions({"level": "B1"}, pub, prog, ["saved1"], read)
    by = {x["id"]: x for x in s}
    assert not {"calm", "gone", "saved1"} & set(by)                           # practised or saved: never suggested
    assert by["anxious"]["source"] == "connected" and by["anxious"]["via"]["relation"] == "antonyms"
    assert by["anxious"]["reason"] == "The opposite of “calm”, which you practised"
    assert by["peaceful"]["reason"].startswith("Similar in meaning to “calm”")
    assert by["harbour"]["source"] == "reading" and by["harbour"]["reason"] == "From “A Busy Saturday”, which you read"
    assert by["lvl"]["source"] == "level" and by["lvl"]["reason"] == "New at your level (B1)"
    assert [x["source"] for x in s] == sorted((x["source"] for x in s), key=["connected", "reading", "level"].index)
    assert all(x["reason"] for x in s) and len(s) == len(by)


def test_saved_words_are_anchors_and_limits_hold():
    star = _rel(W("star", "B1", "science"), related=[f"r{i}" for i in range(10)])
    pub = [star] + [W(f"r{i}", "B1", "science") for i in range(10)]
    s = build_suggestions({"level": None}, pub, [], ["star"], [])
    assert len(s) == 4 and all(x["reason"] == "Connected to “star”, which you saved" for x in s)
    assert len(build_suggestions({"level": "B1"}, pub, [], [], [], limit=3)) == 3
    assert build_suggestions({}, [], [], [], []) == []
