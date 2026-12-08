"""Home screen summary: today's goal, reviews due and the last 7 days of activity.

Pure functions over data the API already stores (user_word_progress rows and
`answer_submitted` analytics events), so the Home screen never shows invented
numbers. Days are computed in the student's local time using the JavaScript
`Date.getTimezoneOffset()` value (minutes, UTC minus local) sent by the app.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Optional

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


def _local_day(dt: Any, offset: timedelta) -> Optional[date]:
    d = _aware(dt)
    return (d + offset).date() if d else None


def window_start(now: datetime, tz_offset_minutes: int) -> datetime:
    """UTC instant at which the 7-day local window starts (local midnight, 6 days ago)."""
    offset = timedelta(minutes=-tz_offset_minutes)
    local_today = (now + offset).date()
    first = local_today - timedelta(days=WEEK_DAYS - 1)
    return datetime(first.year, first.month, first.day, tzinfo=timezone.utc) - offset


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
    tz_offset_minutes: int = 0,
    server_today: Optional[date] = None,
) -> Dict[str, Any]:
    """`answer_events=None` means the activity log could not be read; the response
    then says so (`activity_available: False`) instead of reporting zeros."""
    now = _aware(now) or datetime.now(timezone.utc)
    offset = timedelta(minutes=-tz_offset_minutes)
    today = (now + offset).date()
    days = [today - timedelta(days=i) for i in range(WEEK_DAYS - 1, -1, -1)]
    per_day = {d: {"date": d.isoformat(), "answered": 0, "correct": 0, "new_words": 0} for d in days}
    progresses = list(progresses)

    first_seen: Dict[str, Optional[date]] = {}
    practiced_today: set = set()
    due = overdue = 0
    learned = mastered = 0
    for p in progresses:
        wid = p.get("word_id")
        created = _local_day(p.get("created_at"), offset)
        first_seen[wid] = created
        if created in per_day:
            per_day[created]["new_words"] += 1
        if _local_day(p.get("last_reviewed_at"), offset) == today:
            practiced_today.add(wid)
        status = p.get("status")
        if status in ("LEARNING", "RECALLING", "MASTERED"):
            learned += 1
        if status == "MASTERED":
            mastered += 1
        nr = _aware(p.get("next_review_at"))
        if nr and nr <= now and status != "MASTERED":
            due += 1
            if now - nr >= OVERDUE_AFTER:
                overdue += 1

    activity_available = answer_events is not None
    answered_today = correct_today = 0
    for e in answer_events or []:
        d = _local_day(e.get("created_at"), offset)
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

    new_today = sum(1 for wid in practiced_today if first_seen.get(wid) == today)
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
            "streak": _current_streak(profile, server_today or date.today()),
            "longest_streak": int(profile.get("longest_streak") or 0),
        },
    }
