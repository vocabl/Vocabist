"""Smart Review insights (smart_review.review_insights) and Progress skill/reading metrics
(progress_insights.skill_accuracy / reading_activity). Pure: no database, no network."""
import os
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import progress_insights as pi  # noqa: E402
import smart_review as sr  # noqa: E402

NOW = datetime(2026, 12, 3, 12, 0, tzinfo=timezone.utc)


def P(wid, status, *, last_days=1, next_in_days=None, recent=(1,), stability=10.0, mastered_days=None):
    return {"word_id": wid, "status": status, "times_seen": 3, "times_correct": 2,
            "last_reviewed_at": NOW - timedelta(days=last_days),
            "next_review_at": None if next_in_days is None else NOW + timedelta(days=next_in_days),
            "recent_results": list(recent), "srs_stability": stability, "srs_difficulty": 5.0,
            "scheduler_version": 2,
            "first_mastered_at": None if mastered_days is None else NOW - timedelta(days=mastered_days)}


def test_review_insights_counts_and_orders():
    rows = [
        P("missed", "LEARNING", recent=(1, 0), next_in_days=-1),                  # last answer wrong, due
        P("faded", "LEARNING", last_days=40, stability=2.0, next_in_days=-20),     # low estimated recall
        P("fine", "RECALLING", stability=30.0, next_in_days=10),
        P("soon", "LEARNING", stability=30.0, next_in_days=2),                    # due within 3 days
        P("new_master", "MASTERED", mastered_days=3, stability=40.0, next_in_days=30),
        P("old_master", "MASTERED", mastered_days=60, last_days=5, stability=40.0, next_in_days=30),
        P("slipped_master", "MASTERED", mastered_days=60, last_days=5, recent=(1, 0), stability=40.0,
          next_in_days=30),
        {"word_id": "unseen", "status": "SEEN", "times_seen": 0},
    ]
    ins = sr.review_insights(rows, NOW)
    assert ins["is_estimate"] is True and ins["model"] == "FSRS-6"
    assert ins["due"] == 2 and ins["estimated_minutes"] == 2                      # 2 items at 1.2 per minute
    assert ins["needs_attention"]["count"] == 2
    assert ins["needs_attention"]["word_ids"][0] == "faded"                       # weakest first
    assert ins["recently_mastered"] == {"count": 1, "word_ids": ["new_master"]}
    assert ins["maintained"] == {"count": 2}                                      # last answer correct only
    assert ins["forget_soon"]["word_ids"] == ["soon"] and ins["forget_soon"]["days"] == 3


def test_review_insights_empty_and_minutes():
    ins = sr.review_insights([], NOW)
    assert ins["due"] == 0 and ins["estimated_minutes"] == 0 and ins["needs_attention"]["count"] == 0
    assert [sr.estimated_minutes(n) for n in (0, 1, 6, 12, 13)] == [0, 1, 5, 10, 11]


def E(mode, ok, skill=None, wid="w"):
    props = {"word_id": wid, "correct": ok, "mode": mode}
    if skill:
        props["skill"] = skill
    return {"props": props, "created_at": NOW}


def test_skill_accuracy_separates_recognition_recall_context_and_listening():
    ev = ([E("multiple_choice", True)] * 5 + [E("spelling", True)] * 3 + [E("spelling", False)] * 2
          + [E("collocation", True)] * 4 + [E("listening_choice", False, skill="recognition")] * 5
          + [E("fill_blank", True)] + [{"props": {"correct": True, "mode": "spelling"}}])   # no word: ignored
    s = pi.skill_accuracy(ev)
    assert s["recognition"] == {"answered": 10, "correct": 5, "accuracy": 50}
    assert s["recall"] == {"answered": 5, "correct": 3, "accuracy": 60}
    assert s["context"] == {"answered": 5, "correct": 5, "accuracy": 100}
    assert s["listening"] == {"answered": 5, "correct": 0, "accuracy": 0}
    assert pi.skill_accuracy([E("spelling", True)])["recall"]["accuracy"] is None   # too few answers


def test_reading_activity_counts_each_article_once_with_latest_score():
    ev = [{"props": {"article_id": "a", "correct": 1, "total": 3}, "created_at": NOW - timedelta(days=2)},
          {"props": {"article_id": "a", "correct": 3, "total": 3}, "created_at": NOW - timedelta(days=1)},
          {"props": {"article_id": "b", "correct": 2, "total": 4}, "created_at": NOW}]
    r = pi.reading_activity(ev)
    assert r == {"articles": 2, "checks": 3, "comprehension": 71}                  # (3 + 2) / (3 + 4)
    assert pi.reading_activity([]) == {"articles": 0, "checks": 0, "comprehension": None}
