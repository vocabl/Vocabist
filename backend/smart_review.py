"""Smart Review: FSRS-6 scheduling and evidence-based mastery for words.

Deterministic, no AI, no I/O. Three parts:

1. rating_for()      maps one answer to an FSRS rating (Again / Hard / Good / Easy).
2. review_update()   the progress update for one answer. The existing engine
                     (adaptive_learning.update_progress) still computes the scores
                     the app displays (mastery, confidence, counts, recent results);
                     FSRS-6 (fsrs_scheduler) now decides when the word is due, and the
                     mastery stages below decide its status.
3. due / queue       which words are due, in what order, with mastered words kept in
                     maintenance review (capped so they never crowd out weak words).

Rating rules (a product decision, documented in docs/SMART_REVIEW.md):
  * wrong                                       -> Again
  * right, but: recognition-only question (multiple choice, true/false, ...),
    first answer straight after the lesson card, a hint was used, or the answer
    took more than SLOW_ANSWER_MS                -> Hard
  * right, independent recall or use in context -> Good
  * Easy only when the learner explicitly says the word was easy, and only on a
    correct recall/context answer. Speed alone never gives Easy.

Mastery stages (status in brackets, unchanged names so old apps keep working):
  exposure (SEEN) -> recognition (LEARNING) -> independent recall (RECALLING)
  -> contextual use (RECALLING) -> long-term retention (MASTERED).
MASTERED needs all of: FSRS stability >= 21 days, at least one correct recall
answer and one correct context answer, one correct answer after a gap of at least
14 days, and no miss among the last 3 answers. A miss drops the current status;
first_mastered_at (historical mastery) is kept.
"""
from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Optional, Tuple

import fsrs_scheduler as fs
from adaptive_learning import update_progress as legacy_update

SCHEDULER_VERSION_LEGACY = 1     # backfilled from the old engine's interval (migration 017)
SCHEDULER_VERSION_FSRS6 = 2      # last updated by FSRS-6

RECOGNITION_MODES = {"multiple_choice", "synonym_select", "antonym_select", "true_false",
                     "word_recognition", "confusing_words", "word_family", "listening_choice",
                     "listening_sentence"}
RECALL_MODES = {"spelling", "definition_recall", "listening_spelling"}
CONTEXT_MODES = {"fill_blank", "sentence_completion", "context_choice", "word_usage", "collocation",
                 "particle_choice", "word_order", "expression_context"}
LISTENING_MODES = {"listening_choice", "listening_spelling", "listening_sentence"}

SLOW_ANSWER_MS = 25_000
MASTERY_MIN_STABILITY = 21.0
MASTERY_GAP_DAYS = 14
RECALLING_MIN_STABILITY = 3.0

MAINTENANCE_SHARE = 0.3          # at most 30 % of a review set is maintenance ...
MAINTENANCE_MAX = 5              # ... and never more than 5 words
OVERDUE_AFTER = timedelta(days=1)

STAGES = ("exposure", "recognition", "independent_recall", "contextual_use", "long_term_retention")


def skill_of(mode: Optional[str]) -> str:
    if mode in RECALL_MODES:
        return "recall"
    if mode in CONTEXT_MODES:
        return "context"
    return "recognition"


# --------------------------------------------------------------------------- time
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


def _utc(v: datetime) -> datetime:
    return _aware(v).astimezone(timezone.utc)


# --------------------------------------------------------------------------- rating
def rating_for(correct: bool, mode: Optional[str], *, first_answer: bool = False,
               hint_used: bool = False, response_time_ms: Optional[int] = None,
               self_rating: Optional[str] = None) -> Tuple[fs.Rating, str]:
    """(rating, reason). See the module docstring."""
    if not correct:
        return fs.Rating.Again, "incorrect"
    tier = skill_of(mode)
    if hint_used:
        return fs.Rating.Hard, "hint_used"
    if first_answer:
        return fs.Rating.Hard, "just_taught"
    if tier == "recognition":
        return fs.Rating.Hard, "recognition_only"
    if response_time_ms and response_time_ms > SLOW_ANSWER_MS:
        return fs.Rating.Hard, "slow_answer"
    if self_rating == "hard":
        return fs.Rating.Hard, "self_rated_hard"
    if self_rating == "easy":
        return fs.Rating.Easy, "self_rated_easy"
    return fs.Rating.Good, "independent_recall" if tier == "recall" else "used_in_context"


# --------------------------------------------------------------------------- memory state
def legacy_stability(prev: Dict[str, Any]) -> float:
    """The backfill rule of migration 017 for rows the old engine scheduled."""
    return max(float(prev.get("review_interval") or 0), 1.0)


def legacy_difficulty(prev: Dict[str, Any]) -> float:
    d = prev.get("difficulty")
    try:
        d = float(d)
    except (TypeError, ValueError):
        d = 0.5
    return min(max(1.0 + 9.0 * min(max(d, 0.0), 1.0), fs.MIN_DIFFICULTY), fs.MAX_DIFFICULTY)


def card_from_progress(prev: Optional[Dict[str, Any]]) -> fs.Card:
    if not prev or int(prev.get("times_seen") or 0) <= 0:
        return fs.Card()
    last = _aware(prev.get("last_reviewed_at"))
    s, d = prev.get("srs_stability"), prev.get("srs_difficulty")
    if s is None or d is None:
        s, d = legacy_stability(prev), legacy_difficulty(prev)
        state = fs.State.Review
    else:
        state = fs.State(int(prev.get("srs_state") or fs.State.Review))
    step = 0 if state in (fs.State.Learning, fs.State.Relearning) else None
    return fs.Card(state=state, step=step, stability=float(s), difficulty=float(d),
                   due=_aware(prev.get("next_review_at")), last_review=last)


def stability_of(p: Dict[str, Any]) -> float:
    s = p.get("srs_stability")
    return float(s) if s is not None else legacy_stability(p)


_SCHED_FOR_R = fs.Scheduler(enable_fuzzing=False)


def retrievability(p: Dict[str, Any], now: datetime) -> float:
    """FSRS-6 probability of recall now (same formula as public.fsrs_retrievability)."""
    s, last = stability_of(p), _aware(p.get("last_reviewed_at"))
    if last is None:
        return 0.0
    return _SCHED_FOR_R.retrievability(fs.Card(state=fs.State.Review, step=None, stability=s,
                                               difficulty=5.0, last_review=_utc(last)), _utc(now))


# --------------------------------------------------------------------------- mastery
def _skills(prev: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    raw = (prev or {}).get("skills")
    out = dict(raw) if isinstance(raw, dict) else {}
    for k in ("recognition", "recall", "context", "listening"):
        try:
            out[k] = max(0, int(out.get(k) or 0))
        except (TypeError, ValueError):
            out[k] = 0
    return out


def stage_of(p: Dict[str, Any]) -> str:
    sk = _skills(p)
    st = p.get("status")
    if st == "MASTERED":
        return "long_term_retention"
    if sk["context"] > 0 and sk["recall"] > 0:
        return "contextual_use"
    if sk["recall"] > 0 or st == "RECALLING":
        return "independent_recall"
    if int(p.get("times_correct") or 0) > 0:
        return "recognition"
    return "exposure"


def derive_status(times_correct: int, stability: float, skills: Dict[str, Any],
                  recent: List[int], lapsed_now: bool) -> str:
    if times_correct <= 0:
        return "SEEN"
    if skills.get("legacy_mastered") and not lapsed_now:
        return "MASTERED"
    last3 = list(recent)[-3:]
    if (stability >= MASTERY_MIN_STABILITY and skills["recall"] > 0 and skills["context"] > 0
            and skills.get("gap_success") and 0 not in last3):
        return "MASTERED"
    if skills["recall"] > 0 and stability >= RECALLING_MIN_STABILITY and 0 not in last3[-1:]:
        return "RECALLING"
    return "LEARNING"


def review_update(prev: Optional[Dict[str, Any]], correct: bool, response_time_ms: Optional[int],
                  word_meta: Optional[Dict[str, Any]], now: datetime, *, mode: Optional[str] = None,
                  hint_used: bool = False, self_rating: Optional[str] = None,
                  fuzz_key: Optional[str] = None,
                  scheduler: Optional[fs.Scheduler] = None) -> Dict[str, Any]:
    """The full progress update for one answer (same keys as the old engine plus the
    FSRS and skill columns of migration 017)."""
    now = _utc(now)
    out = legacy_update(prev, correct, response_time_ms, word_meta, now)
    sched = scheduler or fs.vocab_scheduler()
    first = not prev or int(prev.get("times_seen") or 0) <= 0
    rating, why = rating_for(correct, mode, first_answer=first, hint_used=hint_used,
                             response_time_ms=response_time_ms, self_rating=self_rating)
    before = card_from_progress(prev)
    after = sched.review_card(before, rating, now, fuzz_key=fuzz_key)

    skills = _skills(prev)
    if prev and prev.get("scheduler_version") is None and "legacy_mastered" not in skills:
        # Row never backfilled by migration 017 (e.g. MongoDB): same rule as the backfill.
        skills["legacy_mastered"] = prev.get("status") == "MASTERED"
    was_legacy_mastered = bool(skills.get("legacy_mastered"))
    last = _aware((prev or {}).get("last_reviewed_at"))
    lapsed = rating == fs.Rating.Again
    if correct:
        skills[skill_of(mode)] += 1
        if mode in LISTENING_MODES:
            skills["listening"] += 1
        if last is not None and (now - _utc(last)) >= timedelta(days=MASTERY_GAP_DAYS):
            skills["gap_success"] = True
    if lapsed and skills.get("legacy_mastered"):
        skills["legacy_mastered"] = False        # the old MASTERED label ends at the first miss

    status = derive_status(int(out.get("times_correct") or 0), float(after.stability), skills,
                           list(out.get("recent_results") or []), lapsed)
    first_mastered = (prev or {}).get("first_mastered_at")
    if not first_mastered and was_legacy_mastered and prev:
        first_mastered = _aware(prev.get("last_reviewed_at")) or _aware(prev.get("updated_at")) or now
    if status == "MASTERED" and not first_mastered:
        first_mastered = now

    prev_reps = int((prev or {}).get("srs_reps") or 0)
    prev_lapses = int((prev or {}).get("srs_lapses") or 0)
    was_review = before.state == fs.State.Review and not first
    interval = after.due - now
    out.update({
        "status": status,
        "next_review_at": after.due,
        "review_interval": max(0, interval.days),
        "srs_stability": round(float(after.stability), 6),
        "srs_difficulty": round(float(after.difficulty), 6),
        "srs_state": int(after.state),
        "srs_reps": prev_reps + 1,
        "srs_lapses": prev_lapses + (1 if lapsed and was_review else 0),
        "scheduler_version": SCHEDULER_VERSION_FSRS6,
        "skills": skills,
        "first_mastered_at": first_mastered,
        "srs_rating": rating.name.lower(),
        "srs_rating_reason": why,
    })
    codes = list(out.get("last_reason_codes") or [])
    codes.append(f"rated_{rating.name.lower()}")
    out["last_reason_codes"] = codes
    return out


# Keys review_update adds that are not columns (kept out of the stored row).
NON_COLUMN_KEYS = ("srs_rating", "srs_rating_reason")


def storable(update: Dict[str, Any]) -> Dict[str, Any]:
    return {k: v for k, v in update.items() if k not in NON_COLUMN_KEYS}


# --------------------------------------------------------------------------- due + queue
def is_due(p: Dict[str, Any], now: datetime) -> bool:
    nr = _aware(p.get("next_review_at"))
    return bool(nr and nr <= now)


def is_maintenance(p: Dict[str, Any]) -> bool:
    return p.get("status") == "MASTERED"


def maintenance_cap(limit: int) -> int:
    return min(MAINTENANCE_MAX, max(1, math.ceil(limit * MAINTENANCE_SHARE))) if limit > 0 else 0


def queue_key(p: Dict[str, Any], now: datetime):
    """Lowest predicted recall first, then the longest-waiting, then word id (stable)."""
    nr = _aware(p.get("next_review_at")) or now
    return (round(retrievability(p, now), 9), nr, str(p.get("word_id") or ""))


def build_queue(progresses: Iterable[Dict[str, Any]], now: datetime, limit: Optional[int] = None,
                offset: int = 0, maint_cap: Optional[int] = None) -> List[Dict[str, Any]]:
    """Due words for a review set: ordered by queue_key, maintenance (mastered) words
    capped at `maint_cap` (default maintenance_cap(limit)). Same order as the SQL
    function public.review_queue (migration 017)."""
    now = _utc(now)
    due = sorted((p for p in progresses if is_due(p, now)), key=lambda p: queue_key(p, now))
    cap = maint_cap if maint_cap is not None else (maintenance_cap(limit) if limit else MAINTENANCE_MAX)
    out, m = [], 0
    for p in due:
        if is_maintenance(p):
            if m >= cap:
                continue
            m += 1
        out.append(p)
    out = out[offset:]
    return out[:limit] if limit is not None else out


def breakdown(progresses: Iterable[Dict[str, Any]], now: datetime) -> Dict[str, int]:
    """Counts for the app. `due` is what a review set can hold today: every due word
    that is still being learned, plus mastered words up to the maintenance cap."""
    now = _utc(now)
    learning = maint = overdue = 0
    for p in progresses:
        if not is_due(p, now):
            continue
        if is_maintenance(p):
            maint += 1
        else:
            learning += 1
            if now - _aware(p["next_review_at"]) >= OVERDUE_AFTER:
                overdue += 1
    return {"due": learning + min(maint, MAINTENANCE_MAX), "learning_due": learning,
            "maintenance_due": maint, "maintenance_today": min(maint, MAINTENANCE_MAX),
            "overdue": overdue}


# --------------------------------------------------------------------------- insights
ITEMS_PER_MINUTE = 1.2            # same pace as the daily target (home_summary.daily_target)
ATTENTION_RECALL = 0.7            # estimated recall below this: the word needs attention
RECENT_MASTERED_DAYS = 14
MAINTAINED_DAYS = 30
FORGET_SOON_DAYS = 3
INSIGHT_IDS = 5


def estimated_minutes(items: int) -> int:
    return math.ceil(items / ITEMS_PER_MINUTE) if items > 0 else 0


def review_insights(progresses: Iterable[Dict[str, Any]], now: datetime) -> Dict[str, Any]:
    """Smart Review at a glance (all model estimates, never test results):
    - needs_attention: words still being learned whose last answer was wrong or whose
      estimated recall is below 70 %, weakest first;
    - recently_mastered: mastered for the first time in the last 14 days, newest first;
    - maintained: mastered words answered correctly in the last 30 days;
    - forget_soon: not due yet, but due within 3 days: FSRS schedules a review when
      predicted recall reaches the target, so these are the next likely to slip.
    Each list holds at most 5 word ids; counts are complete."""
    now = _utc(now)
    rows = [p for p in progresses if int(p.get("times_seen") or 0) > 0 and p.get("word_id")]
    attention, mastered_recent, forget = [], [], []
    maintained = 0
    for p in rows:
        r = retrievability(p, now) if p.get("last_reviewed_at") else 1.0
        recent = list(p.get("recent_results") or [])
        last = _aware(p.get("last_reviewed_at"))
        if p.get("status") == "MASTERED":
            fm = _aware(p.get("first_mastered_at"))
            if fm and now - _utc(fm) <= timedelta(days=RECENT_MASTERED_DAYS):
                mastered_recent.append((-_utc(fm).timestamp(), p["word_id"]))
            if last and now - _utc(last) <= timedelta(days=MAINTAINED_DAYS) and recent[-1:] == [1]:
                maintained += 1
        elif (recent[-1:] == [0]) or r < ATTENTION_RECALL:
            attention.append((round(r, 9), p["word_id"]))
        nr = _aware(p.get("next_review_at"))
        if nr and now < _utc(nr) <= now + timedelta(days=FORGET_SOON_DAYS):
            forget.append((_utc(nr).timestamp(), p["word_id"]))
    due = breakdown(rows, now)["due"]

    def top(xs):
        return [w for _, w in sorted(xs)[:INSIGHT_IDS]]

    return {
        "is_estimate": True, "model": "FSRS-6", "note": MEMORY_NOTE,
        "due": due, "estimated_minutes": estimated_minutes(due),
        "needs_attention": {"count": len(attention), "word_ids": top(attention)},
        "recently_mastered": {"count": len(mastered_recent), "word_ids": top(mastered_recent)},
        "maintained": {"count": maintained},
        "forget_soon": {"count": len(forget), "word_ids": top(forget), "days": FORGET_SOON_DAYS},
    }


# --------------------------------------------------------------------------- progress
MEMORY_NOTE = ("Estimates from the FSRS-6 memory model, based on your answers. They are "
               "predictions, not test results.")


def memory_summary(progresses: Iterable[Dict[str, Any]], now: datetime) -> Dict[str, Any]:
    """For the Progress screen. `estimated_recall` is the model's average chance of
    recalling a practised word right now (null with no practised word); `mastered_now`
    is the current state, `mastered_ever` includes words mastered once and since missed;
    `upcoming` counts reviews falling due in each of the next 7 days (24-hour windows
    from now)."""
    now = _utc(now)
    rows = [p for p in progresses if int(p.get("times_seen") or 0) > 0]
    stages = {s: 0 for s in STAGES}
    rs: List[float] = []
    upcoming = [0] * 7
    mastered_now = mastered_ever = 0
    for p in rows:
        stages[stage_of(p)] += 1
        if p.get("last_reviewed_at"):
            rs.append(retrievability(p, now))
        if p.get("status") == "MASTERED":
            mastered_now += 1
        if p.get("status") == "MASTERED" or p.get("first_mastered_at"):
            mastered_ever += 1
        nr = _aware(p.get("next_review_at"))
        if nr and nr > now:
            d = int((nr - now).total_seconds() // 86400)
            if d < 7:
                upcoming[d] += 1
    return {
        "is_estimate": True, "model": "FSRS-6", "note": MEMORY_NOTE,
        "estimated_recall": round(sum(rs) / len(rs), 2) if rs else None,
        "words_estimated": len(rs), "stages": stages,
        "mastered_now": mastered_now, "mastered_ever": mastered_ever,
        "due_now": breakdown(rows, now), "upcoming": upcoming,
    }
