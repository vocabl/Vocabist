"""Daily Learning Engine: today's plan, its progress, and streak rules.

Pure functions (no I/O, no FastAPI) over data the API already stores:

* ``user_word_progress`` rows, scheduled by the existing deterministic engine in
  ``adaptive_learning.py`` (this module never changes scheduling values).
* ``answer_submitted`` events (server-scored answers, one per attempt id).
* ``learning_session_started`` events (which session belongs to which activity).
* ``daily_plan_created`` events: the frozen plan of one local day.

Plan of a day (local time, from the app's ``Date.getTimezoneOffset()``):

  1. review   due words, highest priority first, at most ``target`` (a missed-day
              backlog never turns into one huge day; the rest stays due).
  2. weak     up to 3 practised words with recent misses, not already in 1.
  3. new      unseen words, within the day's remaining new-word allowance and the
              room left in the target. Mastered or already-seen words never count
              as new.
  4. context  up to 2 words practised again in a sentence (``context_choice``).
  5. recall   up to 3 recently learned words, recalled from memory
              (``definition_recall``) before they are due.

Progress: a review, weak or new item is done once that word has a server-scored
answer today, in any session. Context and recall items are done only by an answer
in a session started for that activity, because they are separate exercises on
words that may also appear in 1-3.

Local time: every calculation here takes a ``LocalTZ`` from ``resolve_tz``: the
app's IANA zone (``Intl`` timeZone, DST-aware) or, from older apps, its current
UTC offset. Plan creation, plan progress, session completion, streaks and the Home
summary all use the same ``local_day`` / ``local_midnight_utc``.

Daily new-word limit: a word is "new" on the local day its progress row is
created (its first scored answer). The server caps unseen words when building any
session, and refuses (409) a first answer on an unseen word once the day's limit is
used, under a per-user lock, so concurrent requests cannot exceed it.

A completed learning day (counts toward the streak and weekly consistency):
  * server-scored answers (``answer_submitted``) recorded that local day,
  * counted by distinct word: a duplicate attempt id is ignored and answering the
    same word again adds nothing,
  * at least ``STREAK_MIN_WORDS`` (5) distinct words, or every item of that day's
    plan when the plan is smaller (minimum 1),
  * unscored exercises (``sentence_usage``), lesson cards and opening a session
    never count.
Response times are recorded with each answer for future analysis; they are not
used to decide anything yet.
"""
from __future__ import annotations

import math
import re
from datetime import date, datetime, timedelta, timezone, tzinfo
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple, Union
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

PLAN_VERSION = 1
STREAK_MIN_WORDS = 5
MAX_WEAK = 3
MAX_CONTEXT = 2
MAX_RECALL = 3
RECALL_MIN_AGE = timedelta(days=1)    # not something answered minutes ago
RECALL_MAX_AGE = timedelta(days=21)

# Seconds per item (lesson card + question for new words), for the time estimate.
SECONDS_PER_ITEM = {"review": 20, "weak": 30, "new": 45, "context": 30, "recall": 25}
ACTIVITY_ORDER = ("review", "weak", "new", "context", "recall")
ACTIVITY_MODE = {"context": "context_choice", "recall": "definition_recall"}
SESSION_SCOPED = {"context", "recall"}
ACTIVITY_COPY = {
    "review": ("Review due words", "Recall words that are due today."),
    "weak": ("Strengthen weak words", "Words you missed recently."),
    "new": ("Learn new words", "Meet each word, then check it makes sense."),
    "context": ("Use words in context", "Choose the word that fits the sentence."),
    "recall": ("Quick recall check", "Recall recent words from memory."),
}
LEARNED = {"LEARNING", "RECALLING", "MASTERED"}


# ---------------------------------------------------------------------------
# time
# ---------------------------------------------------------------------------


def aware(v: Any) -> Optional[datetime]:
    if v is None:
        return None
    if isinstance(v, str):
        try:
            v = datetime.fromisoformat(v.replace("Z", "+00:00"))
        except ValueError:
            return None
    if isinstance(v, date) and not isinstance(v, datetime):
        return datetime(v.year, v.month, v.day, tzinfo=timezone.utc)
    if not isinstance(v, datetime):
        return None
    return v if v.tzinfo else v.replace(tzinfo=timezone.utc)


# A student's clock: an IANA zone (DST-aware, preferred) or a fixed UTC offset in
# JavaScript getTimezoneOffset() minutes (UTC minus local) for older apps.
LocalTZ = Union[tzinfo, int]

_ZONE_NAME = re.compile(r"^[A-Za-z][A-Za-z0-9_+\-]*(?:/[A-Za-z0-9_+\-]+){0,2}$")


def clamp_offset(tz: Any) -> int:
    """JavaScript getTimezoneOffset(): minutes, UTC minus local. Real range is -840..720."""
    try:
        v = int(tz)
    except (TypeError, ValueError):
        return 0
    return max(-840, min(840, v))


def resolve_tz(name: Optional[str], offset_minutes: Any = None) -> Tuple[LocalTZ, str]:
    """The clock to use, and a label for responses/logs.

    1. A valid IANA name ("Asia/Kolkata"): exact, including daylight-saving changes.
    2. Otherwise the client's current offset (correct today; a past day across a DST
       change may be off by the size of the change).
    3. Otherwise UTC (only when the client sent nothing).
    """
    if isinstance(name, str) and len(name) <= 64 and _ZONE_NAME.match(name):
        try:
            return ZoneInfo(name), name
        except (ZoneInfoNotFoundError, ValueError, OSError):
            pass
    if offset_minutes is not None:
        try:
            off = clamp_offset(int(offset_minutes))
        except (TypeError, ValueError):
            off = None
        if off is not None:
            east = -off
            sign = "+" if east >= 0 else "-"
            return off, f"UTC{sign}{abs(east) // 60:02d}:{abs(east) % 60:02d}"
    return 0, "UTC"


_OFFSET_LABEL = re.compile(r"^UTC([+-])(\d{2}):(\d{2})$")


def tz_from_label(label: Any) -> Optional[LocalTZ]:
    """The clock an answer was recorded in, from its stored `tz` label (tz_label):
    an IANA name, "UTC" or "UTC+05:30". None when missing or not understood."""
    if not isinstance(label, str) or not label or len(label) > 64:
        return None
    if label == "UTC":
        return 0
    m = _OFFSET_LABEL.match(label)
    if m:
        east = int(m.group(2)) * 60 + int(m.group(3))
        if east > 14 * 60:
            return None
        return -east if m.group(1) == "+" else east
    if _ZONE_NAME.match(label):
        try:
            return ZoneInfo(label)
        except (ZoneInfoNotFoundError, ValueError, OSError):
            return None
    return None


def tz_label(tz: LocalTZ) -> str:
    if isinstance(tz, int):
        return "UTC" if tz == 0 else resolve_tz(None, tz)[1]
    return getattr(tz, "key", None) or str(tz)


def local_day(dt: Any, tz: LocalTZ) -> Optional[date]:
    d = aware(dt)
    if not d:
        return None
    if isinstance(tz, int):
        return (d - timedelta(minutes=tz)).date()
    return d.astimezone(tz).date()


def local_midnight_utc(day: date, tz: LocalTZ) -> datetime:
    """The UTC instant at which local `day` begins.

    For a zone, midnight is resolved with fold=0. If midnight does not exist (a DST
    gap at 00:00), that gives the instant the gap starts, which is when the day begins.
    """
    if isinstance(tz, int):
        return datetime(day.year, day.month, day.day, tzinfo=timezone.utc) + timedelta(minutes=tz)
    return datetime(day.year, day.month, day.day, tzinfo=tz).astimezone(timezone.utc)


def event_local_day(e: Dict[str, Any], tz: LocalTZ) -> Optional[date]:
    """The learning day an answer belongs to (Home, streak, allowance, Progress charts).

    1. `local_date`, stamped when the answer was recorded: the learning day under the
       travel policy. Kept for ever, so later travel never moves the answer.
    2. Otherwise the answer's timestamp in the clock it was recorded in (`tz` label).
    3. Otherwise (answers from before either was stored) the timestamp in `tz`, the
       student's current clock. With an IANA zone, each date uses that date's own
       UTC offset (daylight saving). See event_calendar_day / uses_fallback_clock.
    """
    ld = (e.get("props") or {}).get("local_date")
    if isinstance(ld, str):
        try:
            return date.fromisoformat(ld)
        except ValueError:
            pass
    return event_calendar_day(e, tz)


def event_calendar_day(e: Dict[str, Any], tz: LocalTZ) -> Optional[date]:
    """The local calendar date on which an answer was given: its timestamp in the clock
    recorded with it, else in `tz`. This can be earlier than its learning day (after
    flying west the learning day does not move back; see effective_learning_day)."""
    recorded = tz_from_label((e.get("props") or {}).get("tz"))
    return local_day(e.get("created_at"), tz if recorded is None else recorded)


def uses_fallback_clock(e: Dict[str, Any]) -> bool:
    """True when an answer has neither a valid `local_date` nor a recorded clock, so its
    day can only be estimated with the student's current clock."""
    p = e.get("props") or {}
    ld = p.get("local_date")
    if isinstance(ld, str):
        try:
            date.fromisoformat(ld)
            return False
        except ValueError:
            pass
    return tz_from_label(p.get("tz")) is None


def recorded_learning_days(answer_events: Iterable[Dict[str, Any]],
                           plan_events: Iterable[Dict[str, Any]] = ()) -> Set[date]:
    """Learning days the server has already recorded: stamped answers and stored plans."""
    out: Set[date] = set()
    for e in answer_events:
        ld = (e.get("props") or {}).get("local_date")
        if isinstance(ld, str):
            try:
                out.add(date.fromisoformat(ld))
            except ValueError:
                pass
    for e in plan_events:
        pd = (e.get("props") or {}).get("plan_date")
        if isinstance(pd, str):
            try:
                out.add(date.fromisoformat(pd))
            except ValueError:
                pass
    return out


def effective_learning_day(clock_day: date, recorded: Iterable[date]) -> date:
    """Today's learning day. Learning days never move backwards.

    It is the later of the date on the student's clock and the latest learning day already
    recorded. Flying west across midnight (or switching the manual zone back) therefore
    continues the current learning day instead of reopening a past one. Its plan, streak
    day and new-word allowance are not granted twice. Real zones span UTC-12..UTC+14 (26
    hours), so at one instant two clocks can be up to two dates apart; recorded days more
    than two days after the clock cannot come from any real zone and are ignored.
    """
    latest = max((d for d in recorded if d <= clock_day + timedelta(days=2)), default=clock_day)
    return max(clock_day, latest)


def first_learning_days(answer_events: Iterable[Dict[str, Any]],
                        progresses: Iterable[Dict[str, Any]], tz: LocalTZ) -> Dict[str, date]:
    """word_id -> the learning day the word was started (its new-word day). One rule for
    the allowance, Home, the daily plan and Progress:

    1. `first_learning_day` on the progress row (written once by the database together
       with the first answer; migration 012).
    2. Otherwise the `local_date` stamped on the word's first answer (`new_word`).
    3. Otherwise (legacy rows) the progress row's creation time in `tz`.

    A word appears once, however many times it was answered.
    """
    out: Dict[str, date] = {}
    rows = [p for p in progresses if p.get("word_id")]
    for p in rows:
        d = _as_date(p.get("first_learning_day"))
        if d:
            out[p["word_id"]] = d
    stamped: Dict[str, Tuple[datetime, date]] = {}
    for e in answer_events:
        props = e.get("props") or {}
        wid = props.get("word_id")
        if not (props.get("new_word") and wid) or wid in out:
            continue
        d = event_local_day(e, tz)
        at = aware(e.get("created_at")) or datetime.max.replace(tzinfo=timezone.utc)
        if d and (wid not in stamped or at < stamped[wid][0]):
            stamped[wid] = (at, d)
    for wid, (_, d) in stamped.items():
        out[wid] = d
    for p in rows:
        if p["word_id"] not in out:
            d = local_day(p.get("created_at"), tz)
            if d:
                out[p["word_id"]] = d
    return out


def new_words_started(day: date, answer_events: Iterable[Dict[str, Any]],
                      progresses: Iterable[Dict[str, Any]], tz: LocalTZ) -> int:
    """New words started on learning day `day` (first_learning_days). The day is fixed
    when the word is started, so a later time-zone change cannot free or double-count
    allowance."""
    return sum(1 for d in first_learning_days(answer_events, progresses, tz).values() if d == day)


def daily_target(daily_minutes: Optional[int]) -> int:
    """Items in a day's plan. Same rule as the mission and Home goal (home_summary)."""
    return max(5, round((daily_minutes or 10) * 1.2))


# ---------------------------------------------------------------------------
# composing a plan
# ---------------------------------------------------------------------------


def new_words_started_on(progresses: Iterable[Dict[str, Any]], day: date, tz: LocalTZ) -> int:
    """Words first met on `day` (local). Used for the per-day new-word allowance."""
    return sum(1 for p in progresses if local_day(p.get("created_at"), tz) == day)


def cap_new_words(word_ids: Sequence[str], seen_ids: Set[str], left: Optional[int]) -> Tuple[List[str], int]:
    """Keep every already-seen word; keep unseen words only up to `left` (None = no limit).
    Order is preserved. Returns (ids, number held back)."""
    if left is None:
        return list(word_ids), 0
    out: List[str] = []
    held: Set[str] = set()
    unseen = 0
    for wid in word_ids:
        if wid in seen_ids:
            out.append(wid)
        elif wid in out or wid in held:
            continue
        elif unseen < left:
            out.append(wid)
            unseen += 1
        else:
            held.add(wid)
    return out, len(held)


def compose_plan(
    *,
    day: date,
    now: datetime,
    tz: LocalTZ,
    daily_minutes: Optional[int],
    due_ranked: Sequence[Dict[str, Any]],
    weak_ranked: Sequence[Dict[str, Any]],
    progresses: Sequence[Dict[str, Any]],
    new_candidates: Sequence[Dict[str, Any]],
    daily_new_allowance: int,
    new_started: Optional[int] = None,
) -> Dict[str, Any]:
    """Build the frozen plan for `day`.

    due_ranked:      due progress rows in Smart Review order, mastered words capped
                     (server: smart_review.build_queue).
    weak_ranked:     practised, not-mastered rows, weakest first.
    progresses:      all of the user's progress rows.
    new_candidates:  published words, best first; may include seen words (filtered).
    """
    now = aware(now) or datetime.now(timezone.utc)
    target = daily_target(daily_minutes)
    by_word = {p.get("word_id"): p for p in progresses if p.get("word_id")}
    seen: Set[str] = set(by_word)

    # due_ranked is the Smart Review queue: mastered words in it are maintenance review,
    # already capped (smart_review.build_queue), so they are kept.
    review = _ids(due_ranked, exclude=set(), limit=target, skip_status=set())
    backlog = max(0, len(_ids(due_ranked, exclude=set(), limit=10**9, skip_status=set())) - len(review))
    taken = set(review)

    room = max(0, target - len(review))
    weak = _ids(weak_ranked, exclude=taken, limit=min(MAX_WEAK, room), skip_status={"MASTERED", "NEW"})
    taken |= set(weak)

    started = new_started if new_started is not None else new_words_started_on(progresses, day, tz)
    allowance_left = max(0, daily_new_allowance - started)
    room = max(0, target - len(review) - len(weak))
    new: List[str] = []
    for w in new_candidates:
        wid = w.get("id")
        if not wid or wid in seen or wid in taken or wid in new:
            continue
        if len(new) >= min(allowance_left, room):
            break
        new.append(wid)
    taken |= set(new)

    # Recall check: learned words, last practised 1 to 21 days ago, not due yet.
    recall_pool = []
    for p in progresses:
        wid = p.get("word_id")
        last = aware(p.get("last_reviewed_at"))
        nxt = aware(p.get("next_review_at"))
        if not wid or wid in taken or p.get("status") not in ("LEARNING", "RECALLING") or not last:
            continue
        if not (RECALL_MIN_AGE <= now - last <= RECALL_MAX_AGE) or (nxt and nxt <= now):
            continue
        recall_pool.append(p)
    recall_pool.sort(key=lambda p: (float(p.get("mastery_score") or 0), str(p.get("word_id"))))
    recall = [p["word_id"] for p in recall_pool[:MAX_RECALL]]
    taken |= set(recall)

    # Context: prefer reviewed or weak words (already known); otherwise today's new words.
    context = (review + weak + new)[:MAX_CONTEXT]

    word_lists = {"review": review, "weak": weak, "new": new, "context": context, "recall": recall}
    activities = []
    for kind in ACTIVITY_ORDER:
        ids = word_lists[kind]
        if not ids:
            continue
        title, description = ACTIVITY_COPY[kind]
        activities.append({
            "id": kind,
            "kind": kind,
            "title": title,
            "description": description,
            "mode": ACTIVITY_MODE.get(kind),
            "word_ids": list(ids),
            "estimated_minutes": max(1, math.ceil(len(ids) * SECONDS_PER_ITEM[kind] / 60)),
        })
    return {
        "version": PLAN_VERSION,
        "date": day.isoformat(),
        "timezone": tz_label(tz),
        "target": target,
        "activities": activities,
        "review_backlog": backlog,
        "new_allowance_left": max(0, allowance_left - len(new)),
        "estimated_minutes": max(1, math.ceil(sum(
            len(a["word_ids"]) * SECONDS_PER_ITEM[a["kind"]] for a in activities) / 60)) if activities else 0,
    }


def _ids(rows: Iterable[Dict[str, Any]], exclude: Set[str], limit: int, skip_status: Set[str]) -> List[str]:
    out: List[str] = []
    for p in rows:
        if len(out) >= limit:
            break
        wid = p.get("word_id")
        if not wid or wid in exclude or wid in out or p.get("status") in skip_status:
            continue
        out.append(wid)
    return out


def pick_stored_plan_event(events: Iterable[Dict[str, Any]], day: date) -> Optional[Dict[str, Any]]:
    """The first stored `daily_plan_created` event for `day` with a usable plan (two
    concurrent creations without a database guard resolve to the same one)."""
    best, best_key = None, None
    for e in events:
        props = e.get("props") or {}
        plan = props.get("plan")
        if props.get("plan_date") != day.isoformat() or not isinstance(plan, dict):
            continue
        if plan.get("version") != PLAN_VERSION or not isinstance(plan.get("activities"), list):
            continue
        at = aware(e.get("created_at")) or datetime.max.replace(tzinfo=timezone.utc)
        key = (at, e.get("id") if isinstance(e.get("id"), int) else 0)
        if best_key is None or key < best_key:
            best, best_key = e, key
    return best


def pick_stored_plan(events: Iterable[Dict[str, Any]], day: date) -> Optional[Dict[str, Any]]:
    """The first plan stored for `day` (see pick_stored_plan_event)."""
    e = pick_stored_plan_event(events, day)
    return (e.get("props") or {}).get("plan") if e else None


def drop_unavailable_words(plan: Dict[str, Any], available: Set[str]) -> Dict[str, Any]:
    """Remove words that no longer exist (or were unpublished) since the plan was made."""
    acts = []
    for a in plan.get("activities", []):
        ids = [w for w in a.get("word_ids", []) if w in available]
        if ids:
            acts.append({**a, "word_ids": ids})
    return {**plan, "activities": acts}


# ---------------------------------------------------------------------------
# progress
# ---------------------------------------------------------------------------


def dedupe_answers(events: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Oldest first; an attempt id seen twice is counted once (as progress_insights)."""
    rows = sorted((e for e in events if (e.get("props") or {}).get("word_id")),
                  key=lambda e: aware(e.get("created_at")) or datetime.min.replace(tzinfo=timezone.utc))
    seen, out = set(), []
    for e in rows:
        aid = (e.get("props") or {}).get("attempt_id")
        if aid:
            if aid in seen:
                continue
            seen.add(aid)
        out.append(e)
    return out


def plan_sessions(started_events: Iterable[Dict[str, Any]], day: date) -> Dict[str, str]:
    """session_id -> activity id, for plan sessions started for `day`."""
    out: Dict[str, str] = {}
    for e in started_events:
        p = e.get("props") or {}
        if p.get("source") == "plan" and p.get("plan_date") == day.isoformat() and p.get("session_id") and p.get("ref"):
            out[str(p["session_id"])] = str(p["ref"])
    return out


def plan_progress(
    plan: Dict[str, Any],
    answer_events: Iterable[Dict[str, Any]],
    sessions: Dict[str, str],
    tz: LocalTZ,
    seen_ids: Optional[Set[str]] = None,
    new_allowance_left: Optional[int] = None,
) -> Dict[str, Any]:
    """Per-activity and overall progress from today's recorded answers.

    With `seen_ids` and `new_allowance_left`, plan items on words the student has never
    met are limited to the remaining daily new-word allowance. Items beyond it are
    `deferred` (for example after new words were learned from a topic), so they are not
    offered and the plan can still be completed today.
    """
    day = date.fromisoformat(plan["date"])
    answered_any: Set[str] = set()
    answered_in: Dict[str, Set[str]] = {}
    correct = answered = 0
    plan_words: Set[str] = set()
    for a in plan.get("activities", []):
        plan_words |= set(a.get("word_ids", []))
    for e in dedupe_answers(answer_events):
        if event_local_day(e, tz) != day:
            continue
        p = e.get("props") or {}
        wid = p.get("word_id")
        answered_any.add(wid)
        act = sessions.get(str(p.get("session_id") or ""))
        if act:
            answered_in.setdefault(act, set()).add(wid)
        if wid in plan_words:
            answered += 1
            correct += 1 if p.get("correct") else 0

    def is_done(a: Dict[str, Any], wid: str) -> bool:
        pool = answered_in.get(a["id"], set()) if a["kind"] in SESSION_SCOPED else answered_any
        return wid in pool

    # Unseen words still to do, in plan order: only the first `new_allowance_left` may be served.
    servable_unseen: Optional[Set[str]] = None
    if seen_ids is not None and new_allowance_left is not None:
        order: List[str] = []
        for a in plan.get("activities", []):
            for wid in a.get("word_ids", []):
                if wid not in seen_ids and not is_done(a, wid) and wid not in order:
                    order.append(wid)
        servable_unseen = set(order[:max(0, new_allowance_left)])

    activities = []
    done_items = total_items = deferred_items = 0
    next_activity = None
    for a in plan.get("activities", []):
        ids = list(a.get("word_ids", []))
        done_ids = [w for w in ids if is_done(a, w)]
        remaining, deferred = [], []
        for w in ids:
            if is_done(a, w):
                continue
            if servable_unseen is not None and w not in seen_ids and w not in servable_unseen:
                deferred.append(w)
            else:
                remaining.append(w)
        completed = not remaining
        if not completed and next_activity is None:
            next_activity = a["id"]
        total = len(ids) - len(deferred)
        done_items += len(done_ids)
        total_items += total
        deferred_items += len(deferred)
        activities.append({
            **a,
            "done": len(done_ids),
            "total": total,
            "deferred": len(deferred),
            "remaining_word_ids": remaining,
            "completed": completed,
            "estimated_minutes_left": (
                max(1, math.ceil(len(remaining) * SECONDS_PER_ITEM[a["kind"]] / 60)) if remaining else 0),
        })
    return {
        "activities": activities,
        "done_items": done_items,
        "total_items": total_items,
        "deferred_items": deferred_items,
        # Something was planned and nothing servable is left (done, or deferred by the limit).
        "completed": (total_items + deferred_items) > 0 and next_activity is None,
        "next_activity": next_activity,
        "minutes_left": sum(a["estimated_minutes_left"] for a in activities),
        "answered": answered,
        "correct": correct,
        "accuracy": round(100 * correct / answered) if answered else None,
    }


# ---------------------------------------------------------------------------
# streaks and consistency
# ---------------------------------------------------------------------------


def distinct_words_by_day(answer_events: Iterable[Dict[str, Any]], tz: LocalTZ) -> Dict[date, int]:
    per: Dict[date, Set[str]] = {}
    for e in dedupe_answers(answer_events):
        d = event_local_day(e, tz)
        if d:
            per.setdefault(d, set()).add((e.get("props") or {}).get("word_id"))
    return {d: len(s) for d, s in per.items()}


def day_qualifies(words_answered: int, plan_total: Optional[int]) -> bool:
    """Enough real work for the day to count toward a streak."""
    need = STREAK_MIN_WORDS if not plan_total else min(STREAK_MIN_WORDS, plan_total)
    return words_answered >= max(1, need)


def next_streak(
    streak: int,
    longest: int,
    last_active: Any,
    today: date,
    qualifies: bool,
) -> Tuple[int, int, Optional[str]]:
    """Streak after a finished session. Returns (streak, longest, last_active_date).

    Unchanged unless today qualifies and is not already counted. Continues from
    yesterday, otherwise restarts at 1.
    """
    last = _as_date(last_active)
    streak, longest = int(streak or 0), int(longest or 0)
    # `last` after `today` happens after flying west across midnight: that day is already
    # counted, so nothing changes (no reset, no double count).
    if not qualifies or (last is not None and last >= today):
        return streak, max(longest, streak), last.isoformat() if last else None
    streak = streak + 1 if last == today - timedelta(days=1) else 1
    return streak, max(longest, streak), today.isoformat()


def current_streak(streak: Any, last_active: Any, today: date) -> int:
    """The stored streak only counts while the last counted day is today or yesterday."""
    last = _as_date(last_active)
    if last is not None and last >= today - timedelta(days=1):   # includes a "future" day after travel
        return int(streak or 0)
    return 0


def week_consistency(
    answer_events: Iterable[Dict[str, Any]],
    plan_totals: Dict[str, int],
    today: date,
    tz: LocalTZ,
    days: int = 7,
) -> Dict[str, Any]:
    """Qualifying days among the last `days` local days (today included)."""
    counts = distinct_words_by_day(answer_events, tz)
    out = []
    for i in range(days - 1, -1, -1):
        d = today - timedelta(days=i)
        words = counts.get(d, 0)
        out.append({"date": d.isoformat(), "words": words,
                    "qualified": day_qualifies(words, plan_totals.get(d.isoformat()))})
    return {"days": out, "qualified_days": sum(1 for x in out if x["qualified"]), "of": days}


def _as_date(v: Any) -> Optional[date]:
    if v is None or v == "":
        return None
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    try:
        return date.fromisoformat(str(v)[:10])
    except ValueError:
        return None
