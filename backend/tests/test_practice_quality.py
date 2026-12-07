"""Question quality rules (pure): one defensible answer, no leaked clues, adaptive tiers."""
import os
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from practice_engine import (  # noqa: E402
    build_question, generate_question, needs_reinforcement, score_answer, select_practice_mode,
)
from practice_session import (  # noqa: E402
    find_attempt, new_session_id, session_events, session_started_at, summarize_session, valid_session_id,
)

NOW = datetime(2026, 12, 3, 12, 0, tzinfo=timezone.utc)


def W(i, d, pos="adjective", syn=(), ant=(), ex=None, easy=None, **kw):
    w = {"id": i, "headword": i, "simple_definition": d, "part_of_speech": pos, "cefr": "B2", "topic": "emotions",
         "example": ex, "easy_example": easy,
         "relations": {"synonyms": [{"headword": s} for s in syn], "antonyms": [{"headword": a} for a in ant]}}
    w.update(kw)
    return w


RESILIENT = W("resilient", "able to recover quickly from difficulties", syn=("tough", "hardy"), ant=("fragile",),
              ex="Children are often remarkably resilient.", easy="He stayed resilient after the setback.")
POOL = [
    RESILIENT,
    W("tough", "strong enough to deal with difficulties"),                 # synonym: must never be a distractor
    W("hardy", "able to survive difficult conditions"),
    W("fragile", "easily broken or damaged"),
    W("curious", "eager to know or learn something"),
    W("anxious", "worried and nervous about something"),
    W("generous", "willing to give more than is expected"),
    W("honest", "telling the truth and not cheating"),
    W("patient", "able to wait calmly without getting annoyed"),
    W("cheerful", "happy and positive in mood"),
    W("brave", "ready to face danger or pain"),
]


def test_meaning_question_never_offers_a_synonyms_definition():
    q = build_question(RESILIENT, "multiple_choice", POOL)
    assert q and q["answer"] == RESILIENT["simple_definition"]
    for d in ("strong enough to deal with difficulties", "able to survive difficult conditions"):
        assert d not in q["options"]
    assert len(set(q["options"])) == 4


def test_word_recognition_excludes_synonyms_and_explains_distractors():
    q = build_question(RESILIENT, "word_recognition", POOL)
    assert q["answer"] == "resilient" and not {"tough", "hardy", "fragile"} & set(q["options"])
    notes = q["metadata"]["option_notes"]
    assert all(o in notes for o in q["options"] if o != "resilient")


def test_synonym_question_has_exactly_one_synonym():
    q = build_question(RESILIENT, "synonym_select", POOL)
    assert q["answer"] == "tough" and "hardy" not in q["options"] and "fragile" not in q["options"]


def test_reverse_relation_is_respected():
    # "brave" lists resilient as a synonym: it must not be a distractor for resilient
    pool = POOL + [W("bold", "willing to take risks", syn=("resilient",))]
    for _ in range(3):
        q = build_question(RESILIENT, "word_recognition", pool)
        assert "bold" not in q["options"]


def test_fill_blank_never_leaks_an_inflection():
    achieve = W("achieve", "to succeed in reaching a goal", pos="verb",
                ex="The country aims to achieve a big reduction.", easy="She achieved her goal.")
    only_inflected = W("achieve", "to succeed in reaching a goal", pos="verb", ex="She achieved her goal.", easy=None)
    pool = [achieve] + [W(f"v{i}", f"verb meaning number {i} here", pos="verb") for i in range(6)]
    q = build_question(achieve, "fill_blank", pool)
    assert q and "_____d" not in q["prompt"] and "achieve" not in q["prompt"].lower().replace("_____", "")
    assert build_question(only_inflected, "fill_blank", [only_inflected] + pool[1:]) is None   # skipped, not a bad question


def test_fill_blank_does_not_match_inside_other_words():
    art = W("art", "paintings and other creative work", pos="noun", ex="We will start soon.", easy=None)
    pool = [art] + [W(f"n{i}", f"thing number {i} here", pos="noun") for i in range(6)]
    assert build_question(art, "fill_blank", pool) is None


def test_listening_and_sentence_modes():
    q = build_question(RESILIENT, "listening_choice", POOL)
    assert q["audio"] is True and q["answer"] == "resilient" and "resilient" not in q["prompt"]
    sp = build_question(RESILIENT, "listening_spelling", POOL)
    assert sp["input"] == "text" and score_answer(sp, " Resilient ")["correct"] is True
    su = build_question(RESILIENT, "sentence_usage", POOL)
    assert su["metadata"]["scored"] is False


def test_adaptive_tiers_follow_learner_state():
    assert select_practice_mode(RESILIENT, {"status": "NEW"})[0] == "multiple_choice"
    assert select_practice_mode(RESILIENT, {"status": "LEARNING"})[0] == "word_recognition"
    assert select_practice_mode(RESILIENT, {"status": "RECALLING"})[0] == "fill_blank"
    assert select_practice_mode(RESILIENT, {"status": "MASTERED", "mastery_score": 95})[0] == "spelling"
    # repeated mistakes step back to recognition and ask for a recap card
    shaky = {"status": "RECALLING", "mastery_score": 55, "recent_results": [1, 0, 0]}
    m, reasons = select_practice_mode(RESILIENT, shaky)
    assert m == "multiple_choice" and "repeated_errors" in reasons and needs_reinforcement(shaky)
    q = generate_question(RESILIENT, POOL, shaky)
    assert q["reinforce"] is True
    # long gap since the last review: recognition first even for a recalled word
    gap = {"status": "RECALLING", "mastery_score": 70, "recent_results": [1, 1], "last_reviewed_at": NOW - timedelta(days=40)}
    m, reasons = select_practice_mode(RESILIENT, gap, now=NOW)
    assert m == "word_recognition" and "long_gap" in reasons


def test_modes_ask_for_the_missing_skill_evidence():
    # recognised twice, never recalled: ask for recall (Smart Review needs it for RECALLING)
    m, reasons = select_practice_mode(RESILIENT, {"status": "LEARNING", "recent_results": [1, 1],
                                                  "skills": {"recognition": 2, "recall": 0}})
    assert m == "spelling" and "needs_recall" in reasons
    # recalled, never used in context: ask in context (needed for MASTERED)
    m, reasons = select_practice_mode(RESILIENT, {"status": "RECALLING", "recent_results": [1],
                                                  "skills": {"recognition": 2, "recall": 1, "context": 0}})
    assert m == "fill_blank" and "needs_context_evidence" in reasons
    # after a mistake the learner is not pushed to a harder mode
    m, reasons = select_practice_mode(RESILIENT, {"status": "LEARNING", "recent_results": [1, 0],
                                                  "mastery_score": 30, "skills": {"recognition": 3}})
    assert "needs_recall" not in reasons and m == "multiple_choice"


def test_audio_modes_skipped_when_audio_is_off():
    p = {"status": "MASTERED", "mastery_score": 95}
    q = generate_question(RESILIENT, POOL, p, requested_mode="listening_spelling", allow_audio=False)
    assert q and q["mode"] != "listening_spelling" and not q.get("audio")


def test_session_ids_and_window():
    sid = new_session_id(int(NOW.timestamp() * 1000))
    assert valid_session_id(sid) and not valid_session_id("x") and not valid_session_id("s123_zz")
    assert session_started_at(sid, NOW) == NOW - timedelta(minutes=1)
    old = new_session_id(int((NOW - timedelta(days=30)).timestamp() * 1000))
    assert session_started_at(old, NOW) == NOW - timedelta(days=3, minutes=1)     # scan is bounded
    future = new_session_id(int((NOW + timedelta(days=1)).timestamp() * 1000))
    assert session_started_at(future, NOW) is None


def test_summary_counts_first_submission_only():
    ev = lambda wid, ok, aid, t, mb, ma, sb="LEARNING", sa="LEARNING": {  # noqa: E731
        "props": {"word_id": wid, "correct": ok, "attempt_id": aid, "session_id": "S", "mastery_before": mb,
                  "mastery_after": ma, "status_before": sb, "status_after": sa}, "created_at": t}
    events = [ev("a", True, "S:0", "1", 30, 45), ev("a", True, "S:0", "2", 45, 60),       # duplicate attempt
              ev("b", False, "S:1", "3", 50, 40), ev("c", True, "S:2", "4", 85, 92, "RECALLING", "MASTERED"),
              {"props": {"word_id": "z", "session_id": "OTHER", "correct": True}, "created_at": "5"}]
    rows = session_events(events, "S")
    assert len(rows) == 3 and find_attempt(events, "S", "S:1")["props"]["word_id"] == "b"
    s = summarize_session(rows, {"a": {"headword": "alpha"}})
    assert (s["answered"], s["correct"], s["accuracy"], s["words_practised"]) == (3, 2, 67, 3)
    assert s["needs_review"] == ["b"] and s["improved"] == ["a", "c"] and s["newly_mastered"] == ["c"]
    assert s["words"][0]["headword"] == "alpha"
    assert summarize_session([], {})["accuracy"] is None


def test_collocation_blanks_the_exact_headword_with_same_pos_distractors():
    # "the storm abated" lacks the headword; the doubled phrase is ambiguous: both skipped.
    w = dict(RESILIENT, collocations=["remarkably resilient", "the storm abated", "resilient resilient"])
    q = build_question(w, "collocation", POOL)
    assert q and q["answer"] == "resilient"
    assert q["metadata"]["collocation"] == "remarkably resilient"
    assert q["prompt"].endswith("remarkably ____")
    assert not {"tough", "hardy"} & set(q["options"])
    assert len(set(q["options"])) == 4
    assert score_answer(q, "Resilient")["correct"] is True
    assert score_answer(q, "curious")["correct"] is False


def test_collocation_skipped_without_an_exact_headword_match():
    w = dict(RESILIENT, collocations=["resiliently recover", "the storm abated"])
    assert build_question(w, "collocation", POOL) is None
    assert build_question(dict(RESILIENT, collocations=[]), "collocation", POOL) is None
