"""Home screen summary: today's goal, reviews due and the last 7 days of activity.

Pure functions over data the API already stores (user_word_progress rows and
`answer_submitted` analytics events), so the Home screen never shows invented
numbers. Days are learning days in the student's clock (an IANA zone, or the
JavaScript `Date.getTimezoneOffset()` value from older apps).

A word counts as new on the learning day it was started (daily_plan.first_learning_days,
the same rule as the daily new-word allowance), not on its progress row's creation time
in today's clock, so Home's "new today" always equals the allowance used.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Optional

import smart_review

from daily_plan import (LocalTZ, event_local_day, first_learning_days, local_day as _plan_local_day,
                        local_midnight_utc)

WEEK_DAYS = 7
OVERDUE_AFTER = timedelta(days=1)


def _aware(v: Any) -> Optional[datetime]:
    if v is None:
        return None
    if isinstance(v, str):
        try:
            v = datetime.fromisoformat(v.replace("Z", "+00:00"))
        except ValueError:
            return None
    if not isinstance(v, datetime):
        return None
    return v if v.tzinfo else v.replace(tzinfo=timezone.utc)


def daily_target(daily_minutes: Optional[int]) -> int:
    """Same rule the mission uses to size a day's words."""
    return max(5, round((daily_minutes or 10) * 1.2))


def _local_day(dt: Any, tz: LocalTZ) -> Optional[date]:
    """Same local-day rule as the daily plan and streak (daily_plan.local_day)."""
    return _plan_local_day(dt, tz)


def window_start(now: datetime, tz_offset_minutes: LocalTZ) -> datetime:
    """UTC instant at which the 7-day local window starts (local midnight, 6 days ago).
    Accepts an IANA zone or a getTimezoneOffset() value."""
    local_today = _plan_local_day(now, tz_offset_minutes)
    return local_midnight_utc(local_today - timedelta(days=WEEK_DAYS - 1), tz_offset_minutes)


def _current_streak(profile: Dict[str, Any], server_today: date) -> int:
    """The stored streak only counts while the student studied today or yesterday."""
    last = profile.get("last_active_date")
    if hasattr(last, "isoformat"):
        last = last.isoformat()
    if not last:
        return 0
    last = str(last)[:10]
    if last in (server_today.isoformat(), (server_today - timedelta(days=1)).isoformat()):
        return int(profile.get("streak") or 0)
    return 0


def build_home_summary(
    profile: Dict[str, Any],
    progresses: Iterable[Dict[str, Any]],
    answer_events: Optional[Iterable[Dict[str, Any]]],
    now: datetime,
    tz_offset_minutes: LocalTZ = 0,
    server_today: Optional[date] = None,
    today: Optional[date] = None,
) -> Dict[str, Any]:
    """`answer_events=None` means the activity log could not be read; the response
    then says so (`activity_available: False`) instead of reporting zeros."""
    now = _aware(now) or datetime.now(timezone.utc)
    tz = tz_offset_minutes  # IANA zone or getTimezoneOffset() minutes
    # `today` is the learning day from the server (never earlier than a recorded day).
    today = today or _plan_local_day(now, tz)
    days = [today - timedelta(days=i) for i in range(WEEK_DAYS - 1, -1, -1)]
    per_day = {d: {"date": d.isoformat(), "answered": 0, "correct": 0, "new_words": 0} for d in days}
    progresses = list(progresses)

    answer_events = list(answer_events) if answer_events is not None else None
    # The learning day each word was started (stamped once; never moved by travel).
    first_day = first_learning_days(answer_events or [], progresses, tz)
    for d in first_day.values():
        if d in per_day:
            per_day[d]["new_words"] += 1
    practiced_today: set = {wid for wid, d in first_day.items() if d == today}
    due = overdue = 0
    learned = mastered = 0
    for p in progresses:
        wid = p.get("word_id")
        if _local_day(p.get("last_reviewed_at"), tz) == today:
            practiced_today.add(wid)
        status = p.get("status")
        if status in ("LEARNING", "RECALLING", "MASTERED"):
            learned += 1
        if status == "MASTERED":
            mastered += 1

    # Same numbers as /today and the Smart Review queue: words still being learned
    # that are due, plus mastered words in maintenance up to the daily cap.
    bd = smart_review.breakdown(progresses, now)
    due, overdue = bd["due"], bd["overdue"]

    activity_available = answer_events is not None
    answered_today = correct_today = 0
    for e in answer_events or []:
        d = event_local_day(e, tz)   # the day stamped when answered (travel-safe)
        if d not in per_day:
            continue
        props = e.get("props") or {}
        per_day[d]["answered"] += 1
        if props.get("correct"):
            per_day[d]["correct"] += 1
        if d == today:
            answered_today += 1
            if props.get("correct"):
                correct_today += 1
            if props.get("word_id"):
                practiced_today.add(props["word_id"])

    new_today = sum(1 for d in first_day.values() if d == today)
    reviews_today = len(practiced_today) - new_today
    target = daily_target(profile.get("daily_minutes"))

    week = [per_day[d] for d in days]
    answered_week = sum(d["answered"] for d in week)
    correct_week = sum(d["correct"] for d in week)
    return {
        "date": today.isoformat(),
        "is_new_student": len(progresses) == 0,
        "activity_available": activity_available,
        "goal": {
            "target": target,
            "done": min(target, len(practiced_today)),
            "daily_minutes": profile.get("daily_minutes") or 10,
        },
        "today": {
            "words_practiced": len(practiced_today),
            "new_words": new_today,
            "reviews": reviews_today,
            "answered": answered_today,
            "correct": correct_today,
        },
        "reviews": {"due": due, "overdue": overdue},
        "week": {
            "days": week,
            "answered": answered_week,
            "correct": correct_week,
            "accuracy": round(100 * correct_week / answered_week) if answered_week else None,
            "words_learned": sum(d["new_words"] for d in week),
            "active_days": sum(1 for d in week if d["answered"] or d["new_words"]),
        },
        "totals": {
            "words_learned": learned,
            "words_mastered": mastered,
            # Local day (same clock as the plan), so the streak matches the day the app shows.
            "streak": _current_streak(profile, server_today or today),
            "longest_streak": int(profile.get("longest_streak") or 0),
        },
    }
