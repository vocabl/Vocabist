"""Smart Review (smart_review.py): answer ratings, FSRS-6 updates, mastery stages,
maintenance review and the queue. Pure and deterministic: no database, no network."""
import os
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest  # noqa: E402

import fsrs_scheduler as fs  # noqa: E402
import smart_review as sr  # noqa: E402
from practice_engine import select_practice_mode  # noqa: E402

T0 = datetime(2026, 3, 2, 9, 0, tzinfo=timezone.utc)
META = {"cefr": "B1"}
WORD = {"headword": "resilient", "simple_definition": "able to recover quickly", "example": "Children are resilient.",
        "synonyms": ["tough"], "antonyms": ["fragile"]}


def answer(prev, correct, mode, now, rt=4000, **kw):
    u = sr.review_update(prev, correct, rt, META, now, mode=mode, fuzz_key=f"k:{now.isoformat()}", **kw)
    return {**sr.storable(u), "word_id": "w"}, u


# ---------------------------------------------------------------------------- ratings

@pytest.mark.parametrize("correct, mode, kw, want", [
    (False, "spelling", {}, fs.Rating.Again),
    (True, "multiple_choice", {}, fs.Rating.Hard),                     # recognition is not recall
    (True, "true_false", {"response_time_ms": 900}, fs.Rating.Hard),   # fast recognition is still Hard
    (True, "spelling", {"first_answer": True}, fs.Rating.Hard),        # straight after the lesson card
    (True, "spelling", {"hint_used": True}, fs.Rating.Hard),
    (True, "spelling", {"response_time_ms": 30_000}, fs.Rating.Hard),
    (True, "spelling", {"response_time_ms": 800}, fs.Rating.Good),     # fast is never Easy by itself
    (True, "fill_blank", {}, fs.Rating.Good),
    (True, "spelling", {"self_rating": "easy"}, fs.Rating.Easy),       # only the learner's own statement
    (True, "multiple_choice", {"self_rating": "easy"}, fs.Rating.Hard),
    (False, "spelling", {"self_rating": "easy"}, fs.Rating.Again),
    (True, "context_choice", {"self_rating": "hard"}, fs.Rating.Hard),
])
def test_rating_rules(correct, mode, kw, want):
    assert sr.rating_for(correct, mode, **kw)[0] == want


def test_skill_tiers():
    assert sr.skill_of("multiple_choice") == "recognition" and sr.skill_of("listening_choice") == "recognition"
    assert sr.skill_of("spelling") == "recall" and sr.skill_of("listening_spelling") == "recall"
    assert sr.skill_of("fill_blank") == "context" and sr.skill_of(None) == "recognition"


# ---------------------------------------------------------------------------- updates

def test_first_answer_and_stored_fields():
    p, u = answer(None, True, "multiple_choice", T0)
    assert u["srs_rating"] == "hard" and u["srs_state"] == int(fs.State.Review) and u["srs_reps"] == 1
    assert u["srs_stability"] == pytest.approx(fs.DEFAULT_PARAMETERS[1], abs=1e-6)   # FSRS-6 w1 (Hard)
    assert u["next_review_at"] - T0 == timedelta(days=1) and u["scheduler_version"] == 2
    assert u["status"] == "LEARNING" and sr.stage_of(p) == "recognition"
    assert "srs_rating" not in p and "srs_rating_reason" not in p
    assert u["mastery_score"] > 0 and "rated_hard" in u["last_reason_codes"]          # display scores kept


def test_wrong_first_answer_is_seen_and_due_tomorrow():
    p, u = answer(None, False, "multiple_choice", T0)
    assert u["status"] == "SEEN" and u["srs_rating"] == "again" and sr.stage_of(p) == "exposure"
    assert u["next_review_at"] - T0 == timedelta(days=1)


def test_updates_are_deterministic_per_attempt():
    prev, _ = answer(None, True, "multiple_choice", T0)
    later = T0 + timedelta(days=30)
    a = sr.review_update(prev, True, 4000, META, later, mode="spelling", fuzz_key="u:w:att-1")
    b = sr.review_update(prev, True, 4000, META, later, mode="spelling", fuzz_key="u:w:att-1")
    assert a == b


def test_lapse_relearns_in_minutes_and_keeps_history():
    p = {"word_id": "w", "status": "MASTERED", "times_seen": 10, "times_correct": 10, "srs_stability": 60.0,
         "srs_difficulty": 4.0, "srs_state": 2, "srs_lapses": 0, "scheduler_version": 2,
         "skills": {"recognition": 3, "recall": 4, "context": 3, "gap_success": True},
         "first_mastered_at": T0 - timedelta(days=90), "last_reviewed_at": T0 - timedelta(days=60),
         "recent_results": [1, 1, 1]}
    p2, u = answer(p, False, "spelling", T0)
    assert u["srs_state"] == int(fs.State.Relearning) and u["next_review_at"] - T0 == timedelta(minutes=10)
    assert u["srs_lapses"] == 1 and u["status"] != "MASTERED"
    assert u["first_mastered_at"] == T0 - timedelta(days=90)                 # historical mastery kept
    p3, u3 = answer(p2, True, "spelling", T0 + timedelta(minutes=12))
    assert u3["srs_state"] == int(fs.State.Review) and u3["next_review_at"] - u3["last_reviewed_at"] >= timedelta(days=1)


# ---------------------------------------------------------------------------- mastery

def test_mastery_needs_recall_context_and_a_long_gap():
    # many correct recognition answers in one sitting never make a word MASTERED
    p = None
    for i in range(12):
        p, u = answer(p, True, "multiple_choice", T0 + timedelta(minutes=i))
    assert u["status"] == "LEARNING"
    assert u["srs_stability"] == pytest.approx(fs.DEFAULT_PARAMETERS[1])   # cramming adds no stability
    # recall evidence alone is not enough while the memory is still weak (stability < 3)
    p, u = answer(p, True, "spelling", T0 + timedelta(days=2))
    assert sr.stage_of(p) == "independent_recall" and u["status"] == "LEARNING"
    # recall and context answered at their due dates: RECALLING, but no long-gap success yet
    for mode in ("spelling", "fill_blank", "spelling"):
        p, u = answer(p, True, mode, u["next_review_at"])
    assert u["status"] == "RECALLING" and sr.stage_of(p) == "contextual_use"
    assert not p["skills"].get("gap_success") or u["srs_stability"] < sr.MASTERY_MIN_STABILITY


def test_simulated_learner_reaches_mastery_only_with_spaced_evidence():
    """Answer every word correctly when it is due, with the mode the engine picks:
    mastery needs weeks, not one session, and arrives through recall and context."""
    p, now, history = None, T0, []
    for _ in range(12):
        mode, _r = select_practice_mode(WORD, p, now=now)
        p, u = answer(p, True, mode, now)
        history.append((mode, u["status"], (now - T0).days))
        if u["status"] == "MASTERED":
            break
        now = u["next_review_at"]
    modes = [m for m, _, _ in history]
    assert history[-1][1] == "MASTERED", history
    assert any(sr.skill_of(m) == "recall" for m in modes) and any(sr.skill_of(m) == "context" for m in modes)
    assert history[-1][2] >= 21                                              # weeks of spacing, not one day
    assert p["first_mastered_at"] == now


def test_legacy_mastered_rows_keep_their_status_until_a_miss():
    legacy = {"word_id": "w", "status": "MASTERED", "times_seen": 9, "times_correct": 9, "review_interval": 30,
              "difficulty": 0.2, "last_reviewed_at": T0 - timedelta(days=31), "updated_at": T0 - timedelta(days=31),
              "recent_results": [1, 1, 1]}
    card = sr.card_from_progress(legacy)
    assert card.stability == 30 and card.difficulty == pytest.approx(2.8) and card.state == fs.State.Review
    p, u = answer(legacy, True, "multiple_choice", T0)
    assert u["status"] == "MASTERED" and u["skills"]["legacy_mastered"] is True
    assert u["first_mastered_at"] == T0 - timedelta(days=31)
    p, u = answer(p, False, "multiple_choice", T0 + timedelta(days=40))
    assert u["status"] != "MASTERED" and u["skills"]["legacy_mastered"] is False
    assert u["first_mastered_at"] == T0 - timedelta(days=31)


# ---------------------------------------------------------------------------- queue

def _row(wid, status, last_days, stability, due_days):
    return {"word_id": wid, "status": status, "times_seen": 3, "srs_stability": stability,
            "last_reviewed_at": T0 - timedelta(days=last_days), "next_review_at": T0 - timedelta(days=due_days)}


def test_queue_order_caps_maintenance_and_pages():
    rows = [_row("a", "LEARNING", 10, 2.0, 7), _row("b", "LEARNING", 3, 2.0, 1), _row("c", "RECALLING", 30, 25.0, 5)]
    rows += [_row(f"m{i}", "MASTERED", 60 + i, 50.0, 10) for i in range(8)]
    rows += [_row("later", "LEARNING", 1, 5.0, -3)]                           # not due yet
    q = sr.build_queue(rows, T0, limit=20)
    ids = [r["word_id"] for r in q]
    assert ids[:2] == ["a", "b"] and "later" not in ids
    assert sum(r["status"] == "MASTERED" for r in q) == sr.MAINTENANCE_MAX == 5
    rs = [sr.retrievability(r, T0) for r in q]
    assert rs == sorted(rs)
    assert [r["word_id"] for r in sr.build_queue(rows, T0, limit=4)][:3] == ids[:3]
    assert sum(r["status"] == "MASTERED" for r in sr.build_queue(rows, T0, limit=4)) <= sr.maintenance_cap(4) == 2
    page2 = sr.build_queue(rows, T0, limit=3, offset=3, maint_cap=5)
    assert [r["word_id"] for r in page2] == [r["word_id"] for r in sr.build_queue(rows, T0, maint_cap=5)][3:6]
    bd = sr.breakdown(rows, T0)
    assert bd == {"due": 3 + 5, "learning_due": 3, "maintenance_due": 8, "maintenance_today": 5, "overdue": 3}


def test_retrievability_formula_matches_fsrs6():
    r = _row("x", "LEARNING", 30, 30.0, 0)
    assert sr.retrievability(r, T0) == pytest.approx(0.9, abs=1e-9)        # t = S gives 90 %
    assert sr.retrievability({"word_id": "n", "status": "NEW"}, T0) == 0.0


# ---------------------------------------------------------------------------- progress estimates

def test_memory_summary_is_labelled_and_separates_current_from_past_mastery():
    rows = [
        {**_row("a", "LEARNING", 30, 30.0, 0), "skills": {"recognition": 2}, "times_correct": 2},
        {**_row("b", "MASTERED", 5, 60.0, -55), "skills": {"recall": 2, "context": 1}, "times_correct": 6,
         "first_mastered_at": T0 - timedelta(days=40)},
        {**_row("c", "RECALLING", 2, 9.0, -2), "skills": {"recall": 1, "context": 1}, "times_correct": 5,
         "first_mastered_at": T0 - timedelta(days=70)},                      # mastered once, then missed
        {"word_id": "n", "status": "NEW", "times_seen": 0},
    ]
    m = sr.memory_summary(rows, T0)
    assert m["is_estimate"] is True and m["model"] == "FSRS-6" and "not test results" in m["note"]
    assert m["words_estimated"] == 3 and 0 < m["estimated_recall"] < 1
    assert m["stages"] == {"exposure": 0, "recognition": 1, "independent_recall": 0, "contextual_use": 1,
                           "long_term_retention": 1}
    assert m["mastered_now"] == 1 and m["mastered_ever"] == 2
    assert sum(m["upcoming"]) == 1 and m["upcoming"][2] == 1          # c is due in exactly 48 h: window 2 (48-72 h)
    assert sr.memory_summary([], T0)["estimated_recall"] is None


# ---------------------------------------------------------------------------- clocks

def test_schedules_are_utc_and_unaffected_by_daylight_saving():
    """FSRS works on absolute UTC time: an answer just before a DST change gets the same
    interval as one a week earlier, and review dates never land on a non-existent or
    repeated local hour. Local days are applied only when counting, not scheduling."""
    from zoneinfo import ZoneInfo
    berlin_switch = datetime(2026, 3, 29, 0, 30, tzinfo=timezone.utc)           # 01:30 CET, clocks jump at 02:00
    ny_switch = datetime(2026, 11, 1, 5, 30, tzinfo=timezone.utc)               # 01:30 EDT, clocks fall back
    base = {"word_id": "w", "status": "LEARNING", "times_seen": 2, "times_correct": 1, "srs_stability": 6.0,
            "srs_difficulty": 5.0, "srs_state": 2, "scheduler_version": 2, "recent_results": [1]}
    for t in (berlin_switch, ny_switch):
        a = sr.review_update({**base, "last_reviewed_at": t - timedelta(days=6)}, True, 4000, META, t,
                             mode="spelling", fuzz_key="k")
        b = sr.review_update({**base, "last_reviewed_at": t - timedelta(days=13)}, True, 4000, META,
                             t - timedelta(days=7), mode="spelling", fuzz_key="k")
        assert a["next_review_at"] - t == b["next_review_at"] - (t - timedelta(days=7))
        assert a["next_review_at"].utcoffset() == timedelta(0)
        assert (a["next_review_at"] - t) % timedelta(days=1) == timedelta(0)     # whole UTC days
    # the local wall-clock time of the due date may move by the DST hour; the instant does not
    due = sr.review_update({**base, "last_reviewed_at": berlin_switch - timedelta(days=6)}, True, 4000, META,
                           berlin_switch, mode="spelling", fuzz_key="k")["next_review_at"]
    assert due.astimezone(ZoneInfo("Europe/Berlin")).utcoffset() == timedelta(hours=2)


def test_due_exactly_at_midnight_and_naive_times():
    midnight = datetime(2026, 6, 1, tzinfo=timezone.utc)
    row = _row("m", "LEARNING", 5, 5.0, 0)
    row["next_review_at"] = midnight
    assert sr.is_due(row, midnight) and not sr.is_due(row, midnight - timedelta(microseconds=1))
    row["next_review_at"] = midnight.replace(tzinfo=None)                       # naive values are UTC
    assert sr.is_due(row, midnight)
    with pytest.raises(ValueError):
        fs.Scheduler().review_card(fs.Card(), fs.Rating.Good, datetime(2026, 6, 1))   # naive "now" refused
