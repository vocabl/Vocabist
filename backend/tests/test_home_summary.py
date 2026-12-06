"""Home summary: real counts only, local-day boundaries, honest degraded state."""
import os
import sys
from datetime import date, datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from home_summary import build_home_summary, daily_target, window_start  # noqa: E402

NOW = datetime(2026, 12, 2, 6, 0, tzinfo=timezone.utc)  # 11:30 in India (UTC+5:30)
IST = -330  # JS getTimezoneOffset() for UTC+5:30


def _ev(word_id, correct, at):
    return {"props": {"word_id": word_id, "correct": correct}, "created_at": at}


def test_new_student_has_no_activity():
    s = build_home_summary({"daily_minutes": 10}, [], [], NOW, IST, server_today=date(2026, 12, 2))
    assert s["is_new_student"] is True
    assert s["activity_available"] is True
    assert s["goal"] == {"target": 12, "done": 0, "daily_minutes": 10}
    assert s["today"]["words_practiced"] == 0
    assert s["reviews"] == {"due": 0, "overdue": 0}
    assert len(s["week"]["days"]) == 7 and s["week"]["days"][-1]["date"] == "2026-12-02"
    assert s["week"]["accuracy"] is None
    assert s["totals"]["streak"] == 0


def test_today_goal_reviews_and_week_counts():
    progresses = [
        # first learned today (local), reviewed today
        {"word_id": "a", "status": "LEARNING", "created_at": NOW - timedelta(hours=1),
         "last_reviewed_at": NOW - timedelta(hours=1), "next_review_at": NOW + timedelta(days=1)},
        # learned 3 days ago, reviewed today -> counts as a review
        {"word_id": "b", "status": "RECALLING", "created_at": NOW - timedelta(days=3),
         "last_reviewed_at": NOW - timedelta(minutes=30), "next_review_at": NOW + timedelta(days=3)},
        # due now (not overdue)
        {"word_id": "c", "status": "LEARNING", "created_at": NOW - timedelta(days=2),
         "last_reviewed_at": NOW - timedelta(days=2), "next_review_at": NOW - timedelta(hours=2)},
        # overdue by 3 days
        {"word_id": "d", "status": "SEEN", "created_at": NOW - timedelta(days=20),
         "last_reviewed_at": NOW - timedelta(days=10), "next_review_at": NOW - timedelta(days=3)},
        # mastered and due: maintenance review (counted in due, never "overdue")
        {"word_id": "e", "status": "MASTERED", "created_at": NOW - timedelta(days=30),
         "last_reviewed_at": NOW - timedelta(days=30), "next_review_at": NOW - timedelta(days=5)},
    ]
    events = [
        _ev("a", True, NOW - timedelta(hours=1)),
        _ev("b", False, NOW - timedelta(minutes=30)),
        _ev("b", True, NOW - timedelta(minutes=29)),
        _ev("c", True, NOW - timedelta(days=2)),
        _ev("x", True, NOW - timedelta(days=9)),  # outside the window: ignored
    ]
    prof = {"daily_minutes": 5, "streak": 4, "longest_streak": 9, "last_active_date": "2026-12-01"}
    s = build_home_summary(prof, progresses, events, NOW, IST, server_today=date(2026, 12, 2))

    assert s["goal"]["target"] == 6  # same rule as the mission
    assert s["today"] == {"words_practiced": 2, "new_words": 1, "reviews": 1, "answered": 3, "correct": 2}
    assert s["goal"]["done"] == 2
    assert s["reviews"] == {"due": 3, "overdue": 1}
    assert s["week"]["answered"] == 4 and s["week"]["correct"] == 3 and s["week"]["accuracy"] == 75
    assert s["week"]["words_learned"] == 3  # a (today), b (3 days ago), c (2 days ago)
    # learned = LEARNING + RECALLING + MASTERED (same definition as /progress)
    assert s["totals"] == {"words_learned": 4, "words_mastered": 1, "streak": 4, "longest_streak": 9}
    assert s["is_new_student"] is False


def test_local_day_boundary_uses_student_timezone():
    # 20:00 UTC on Dec 1 is already Dec 2 in India
    late = datetime(2026, 12, 1, 20, 0, tzinfo=timezone.utc)
    s = build_home_summary({}, [], [_ev("a", True, late)], NOW, IST, server_today=date(2026, 12, 2))
    assert s["today"]["answered"] == 1
    s_utc = build_home_summary({}, [], [_ev("a", True, late)], NOW, 0, server_today=date(2026, 12, 2))
    assert s_utc["today"]["answered"] == 0 and s_utc["week"]["days"][-2]["answered"] == 1


def test_stale_streak_is_not_reported():
    prof = {"streak": 12, "last_active_date": "2026-11-20"}
    s = build_home_summary(prof, [], [], NOW, 0, server_today=date(2026, 12, 2))
    assert s["totals"]["streak"] == 0


def test_unavailable_activity_log_is_flagged_not_zeroed():
    s = build_home_summary({}, [], None, NOW, 0, server_today=date(2026, 12, 2))
    assert s["activity_available"] is False


def test_naive_and_string_timestamps_are_accepted():
    progresses = [{"word_id": "a", "status": "LEARNING", "created_at": "2026-12-02T05:00:00Z",
                   "last_reviewed_at": datetime(2026, 12, 2, 5, 0), "next_review_at": "2026-12-01T00:00:00+00:00"}]
    s = build_home_summary({}, progresses, [], NOW, 0, server_today=date(2026, 12, 2))
    assert s["today"]["new_words"] == 1 and s["reviews"]["due"] == 1


def test_window_start_is_local_midnight_six_days_back():
    ws = window_start(NOW, IST)
    assert ws == datetime(2026, 11, 26, 0, 0, tzinfo=timezone.utc) - timedelta(minutes=330)
    assert daily_target(None) == 12 and daily_target(2) == 5
