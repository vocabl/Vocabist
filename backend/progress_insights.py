"""Student progress insights. Pure functions over data the API already stores;
nothing is written and no second learning engine is introduced.

Definitions (existing rules, unchanged):
  encountered  a progress row with at least one recorded answer (times_seen > 0).
               Opening or saving a word does not create one.
  learned      status LEARNING, RECALLING or MASTERED (same as /progress
               `words_learned`; it includes mastered words).
  mastered     status MASTERED: mastery >= 85, confidence >= 80 and 4 correct
               answers in a row (adaptive_learning.calculate_learning_state).
  in review    encountered, not mastered, with a scheduled next review.
  due          in review with next_review_at <= now (same rule as the mission).
Answer metrics use `answer_submitted` events, one per question attempt
(duplicate attempt ids counted once).

Daily charts use learning days, the same days as Home, the streak and the new-word
allowance (daily_plan.event_local_day / first_learning_days):
  * an answer goes on the `local_date` stamped when it was recorded (never moved by
    later travel);
  * an older answer without a stamp goes on its local date in the clock recorded with
    it (`tz`), else in the student's current clock. With an IANA zone every date uses
    its own UTC offset, so 23- and 25-hour daylight-saving days are exact. Answers
    placed by the current clock are counted in `activity.fallback_events`;
  * the chart ends on today's learning day (it may be a day ahead of the calendar
    after flying west, as the travel policy keeps learning days from moving back).
Timestamps stay in UTC; nothing stored is rewritten.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Optional

from daily_plan import (LocalTZ, event_local_day, first_learning_days, local_day, local_midnight_utc,
                        uses_fallback_clock)

CEFR_LEVELS = ["A1", "A2", "B1", "B2", "C1", "C2"]
LEARNED = {"LEARNING", "RECALLING", "MASTERED"}
WINDOW_DAYS = 30
MIN_ANSWERS_FOR_RATE = 5      # fewer answers than this -> no percentage shown
SOURCE_LABELS = {
    "mission": "Today's session", "new": "Learn new words", "review": "Review",
    "slipping": "Review", "weak": "Strengthen weak words", "saved": "Saved words",
    "topic": "Topic practice", "level": "Level practice", "exam": "Exam practice",
    "word": "Single word", "list": "Practice set",
}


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


def _rate(correct: int, total: int) -> Optional[int]:
    return round(100 * correct / total) if total >= MIN_ANSWERS_FOR_RATE else None


def dedupe_answers(events: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Oldest first; an attempt id seen twice is counted once."""
    rows = sorted((e for e in events if (e.get("props") or {}).get("word_id")),
                  key=lambda e: _aware(e.get("created_at")) or datetime.min.replace(tzinfo=timezone.utc))
    seen, out = set(), []
    for e in rows:
        aid = (e.get("props") or {}).get("attempt_id")
        if aid:
            if aid in seen:
                continue
            seen.add(aid)
        out.append(e)
    return out


def vocabulary_counts(progresses: List[Dict[str, Any]], now: datetime) -> Dict[str, int]:
    enc = [p for p in progresses if int(p.get("times_seen", 0) or 0) > 0]
    in_review = [p for p in enc if p.get("status") != "MASTERED" and _aware(p.get("next_review_at"))]
    due = [p for p in in_review if _aware(p["next_review_at"]) <= now]
    overdue = [p for p in due if now - _aware(p["next_review_at"]) >= timedelta(days=1)]
    return {
        "encountered": len(enc),
        "learned": sum(1 for p in enc if p.get("status") in LEARNED),
        "mastered": sum(1 for p in enc if p.get("status") == "MASTERED"),
        "in_review": len(in_review),
        "due": len(due),
        "overdue": len(overdue),
    }


def activity(events: List[Dict[str, Any]], progresses: List[Dict[str, Any]], now: datetime,
             tz: LocalTZ, days: int = WINDOW_DAYS, today: Optional[date] = None) -> Dict[str, Any]:
    """Per learning day: answers, correct, words started that day (see module notes).
    `tz` is the student's clock (IANA zone or getTimezoneOffset minutes); `today` is the
    learning day from the server (defaults to today's date in `tz`)."""
    today = today or local_day(now, tz)
    span = [today - timedelta(days=i) for i in range(days - 1, -1, -1)]
    per = {d: {"date": d.isoformat(), "answered": 0, "correct": 0, "new_words": 0} for d in span}
    fallback = 0
    for e in events:
        d = event_local_day(e, tz)
        if d in per:
            per[d]["answered"] += 1
            per[d]["correct"] += 1 if (e.get("props") or {}).get("correct") else 0
            fallback += uses_fallback_clock(e)
    encountered = {p.get("word_id") for p in progresses if int(p.get("times_seen", 0) or 0) > 0}
    for wid, d in first_learning_days(events, progresses, tz).items():
        if d in per and wid in encountered:
            per[d]["new_words"] += 1
    rows = [per[d] for d in span]

    def window(n):
        part = rows[-n:]
        return {"answered": sum(r["answered"] for r in part), "correct": sum(r["correct"] for r in part),
                "new_words": sum(r["new_words"] for r in part),
                "active_days": sum(1 for r in part if r["answered"] > 0)}
    return {"days": rows, "last_7": window(7), "last_30": window(days), "fallback_events": fallback}


def recall(events: List[Dict[str, Any]], progresses: List[Dict[str, Any]], window_start: datetime,
           now: datetime, tz: LocalTZ = 0) -> Dict[str, Any]:
    """Three separate rates, each with its own denominator.
    all_time    progress counters (times_correct / all answers ever recorded)
    first_try   the first answer ever given to a word, for words first answered
                inside the window (so the answer is truly the first one)
    review      answers to words that had already been answered before
    recent_7    all answers in the last 7 days
    weekly      all answers per 7-day block, oldest first (no block with < 5 answers gets a rate)
    """
    created = {p["word_id"]: _aware(p.get("created_at")) for p in progresses if p.get("word_id")}
    tc = sum(int(p.get("times_correct", 0) or 0) for p in progresses)
    tw = sum(int(p.get("times_wrong", 0) or 0) for p in progresses)
    first_seen: set = set()
    ft = [0, 0]
    rv = [0, 0]
    for e in events:
        props = e.get("props") or {}
        wid, ok = props.get("word_id"), bool(props.get("correct"))
        c = created.get(wid)
        if wid not in first_seen:
            first_seen.add(wid)
            if c and c >= window_start:
                ft[0] += ok
                ft[1] += 1
                continue
            if not c:
                continue       # cannot tell whether it was the first answer
        rv[0] += ok
        rv[1] += 1
    recent = [e for e in events if (_aware(e.get("created_at")) or now) >= now - timedelta(days=7)]
    rc = sum(1 for e in recent if (e.get("props") or {}).get("correct"))
    weekly = []
    for i in range(3, -1, -1):
        lo, hi = now - timedelta(days=7 * (i + 1)), now - timedelta(days=7 * i)
        block = [e for e in events if lo < (_aware(e.get("created_at")) or now) <= hi]
        bc = sum(1 for e in block if (e.get("props") or {}).get("correct"))
        weekly.append({"start": local_day(lo, tz).isoformat(), "end": local_day(hi, tz).isoformat(),
                       "answered": len(block), "accuracy": _rate(bc, len(block))})
    return {
        "all_time": {"correct": tc, "wrong": tw, "accuracy": _rate(tc, tc + tw)},
        "recent_7": {"correct": rc, "answered": len(recent), "accuracy": _rate(rc, len(recent))},
        "first_try": {"correct": ft[0], "answered": ft[1], "accuracy": _rate(ft[0], ft[1])},
        "review": {"correct": rv[0], "answered": rv[1], "accuracy": _rate(rv[0], rv[1])},
        "weekly": weekly,
        "min_answers": MIN_ANSWERS_FOR_RATE,
    }


def _group_counts(progresses, key_of) -> Dict[str, Dict[str, int]]:
    out: Dict[str, Dict[str, int]] = {}
    for p in progresses:
        if int(p.get("times_seen", 0) or 0) <= 0:
            continue
        k = key_of(p.get("word_id"))
        if not k:
            continue
        g = out.setdefault(k, {"encountered": 0, "learned": 0, "mastered": 0, "due": 0})
        g["encountered"] += 1
        g["learned"] += p.get("status") in LEARNED
        g["mastered"] += p.get("status") == "MASTERED"
    return out


def by_level(published: List[Dict[str, Any]], progresses: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Only published words count, so each level reads 'x of available'."""
    cefr = {w["id"]: (w.get("cefr") or "").upper() for w in published if w.get("id")}
    avail = {l: 0 for l in CEFR_LEVELS}
    for c in cefr.values():
        if c in avail:
            avail[c] += 1
    g = _group_counts(progresses, lambda wid: cefr.get(wid) if cefr.get(wid) in avail else None)
    return [{"cefr": l, "available": avail[l], **{k: g.get(l, {}).get(k, 0) for k in ("encountered", "learned", "mastered")}}
            for l in CEFR_LEVELS]


def by_topic(published: List[Dict[str, Any]], progresses: List[Dict[str, Any]], topics: List[Dict[str, Any]],
             now: datetime) -> List[Dict[str, Any]]:
    topic_of = {w["id"]: w.get("topic") for w in published if w.get("id")}
    avail: Dict[str, int] = {}
    for t in topic_of.values():
        if t:
            avail[t] = avail.get(t, 0) + 1
    g = _group_counts(progresses, topic_of.get)
    for p in progresses:
        t = topic_of.get(p.get("word_id"))
        nr = _aware(p.get("next_review_at"))
        if t in g and p.get("status") != "MASTERED" and nr and nr <= now and int(p.get("times_seen", 0) or 0) > 0:
            g[t]["due"] += 1
    out = []
    for t in topics:
        slug = t.get("slug")
        if not avail.get(slug):
            continue
        row = g.get(slug, {"encountered": 0, "learned": 0, "mastered": 0, "due": 0})
        out.append({"slug": slug, "name": t.get("name") or slug, "icon": t.get("icon"),
                    "available": avail[slug], **row})
    out.sort(key=lambda r: (-r["encountered"], -r["available"]))
    return out


def strengthen_reasons(p: Dict[str, Any], now: datetime) -> List[str]:
    recent = list(p.get("recent_results") or [])[-3:]
    reasons = []
    misses = recent.count(0)
    if misses:
        reasons.append("Missed your last answer" if len(recent) == 1
                       else f"Missed {misses} of your last {len(recent)} answers")
    nr = _aware(p.get("next_review_at"))
    if nr and nr <= now:
        days = (now - nr).days
        reasons.append(f"Review overdue by {days} {'day' if days == 1 else 'days'}" if days >= 1 else "Due for review")
    reasons.append(f"Mastery {round(float(p.get('mastery_score', 0) or 0))}%")
    return reasons


def recent_sessions(sessions: List[Dict[str, Any]], completed_events: List[Dict[str, Any]],
                    answer_events: List[Dict[str, Any]], tz: LocalTZ, limit: int = 8) -> List[Dict[str, Any]]:
    """Completed study sessions that recorded at least one answer, newest first.
    Words practised comes from the session's own answers when the completion
    event links them (sessions from before that link existed show no count).
    The date is the learning day of the session's first answer when linked, else the
    session's time in `tz` (that date's own offset for an IANA zone)."""
    words_by_sid: Dict[str, set] = {}
    day_by_sid: Dict[str, date] = {}
    for e in answer_events:
        p = e.get("props") or {}
        if p.get("session_id"):
            words_by_sid.setdefault(p["session_id"], set()).add(p.get("word_id"))
            d = event_local_day(e, tz)
            if d and (p["session_id"] not in day_by_sid or d < day_by_sid[p["session_id"]]):
                day_by_sid[p["session_id"]] = d
    links = []
    for e in completed_events:
        p = e.get("props") or {}
        if p.get("session_id"):
            links.append((_aware(e.get("created_at")), p.get("answered"), p["session_id"]))
    rows = [s for s in sessions if int(s.get("answered", 0) or 0) > 0 and _aware(s.get("created_at"))]
    rows.sort(key=lambda s: _aware(s["created_at"]), reverse=True)
    out = []
    for s in rows[:limit]:
        t = _aware(s["created_at"])
        words, day = None, None
        for lt, ans, sid in links:
            if lt and abs((lt - t).total_seconds()) <= 60 and ans == s.get("answered") and sid in words_by_sid:
                words = len(words_by_sid[sid])
                day = day_by_sid.get(sid)
                break
        answered, correct = int(s.get("answered", 0)), int(s.get("correct", 0) or 0)
        out.append({
            "label": SOURCE_LABELS.get(s.get("source") or "", "Practice"),
            "date": (day or local_day(t, tz)).isoformat(),
            "answered": answered, "correct": correct,
            "accuracy": round(100 * correct / answered) if answered else None,
            "minutes": round((s.get("duration_ms") or 0) / 60000) if s.get("duration_ms") else None,
            "words": words,
        })
    return out


def next_step(counts: Dict[str, int], strengthen: List[Dict[str, Any]], new_available: int,
              level: Optional[str]) -> Dict[str, str]:
    """One action, from real counts, in the same order the app already favours
    (due reviews first, then recent misses, then new words)."""
    if counts["due"]:
        n = counts["due"]
        return {"kind": "review", "title": f"You have {n} {'word' if n == 1 else 'words'} waiting for review",
                "action": "Review now", "href": "/session?source=review"}
    missed = [w for w in strengthen if any(r.startswith("Missed") for r in w.get("reasons", []))]
    if missed:
        return {"kind": "weak", "title": "Practise the words you missed recently",
                "action": "Practise", "href": "/session?source=weak"}
    if new_available:
        lvl = f" {level}" if level in CEFR_LEVELS else ""
        return {"kind": "new", "title": f"Continue learning{lvl} vocabulary",
                "action": "Learn new words", "href": "/session?source=new"}
    return {"kind": "discover", "title": "You've finished today's new words. Explore a topic you enjoy",
            "action": "Explore", "href": "/(tabs)/discover"}


def window_start(now: datetime, tz: LocalTZ, days: int = WINDOW_DAYS, today: Optional[date] = None) -> datetime:
    """UTC instant at which the first chart day begins (local midnight, DST-aware)."""
    first: date = (today or local_day(now, tz)) - timedelta(days=days - 1)
    return local_midnight_utc(first, tz)


# --------------------------------------------------------------------------- skills & reading
SKILLS = ("recognition", "recall", "context")
LISTENING = {"listening_choice", "listening_spelling", "listening_sentence"}


def skill_accuracy(events: Iterable[Dict[str, Any]]) -> Dict[str, Any]:
    """Accuracy per skill over the window: recognition (choose the answer), recall (produce
    it), context (use it in a sentence frame), plus listening answers. Each answer counts
    once (events are deduped by the caller); a rate needs MIN_ANSWERS_FOR_RATE answers.
    Uses the event's stored `skill`; older events fall back to their mode."""
    import smart_review
    tally = {s: [0, 0] for s in SKILLS + ("listening",)}
    for e in events:
        props = e.get("props") or {}
        if not props.get("word_id"):
            continue
        ok = bool(props.get("correct"))
        sk = props.get("skill") if props.get("skill") in SKILLS else smart_review.skill_of(props.get("mode"))
        tally[sk][0] += ok
        tally[sk][1] += 1
        if props.get("mode") in LISTENING:
            tally["listening"][0] += ok
            tally["listening"][1] += 1
    return {k: {"answered": t, "correct": c, "accuracy": _rate(c, t)} for k, (c, t) in tally.items()}


def reading_activity(events: Iterable[Dict[str, Any]]) -> Dict[str, Any]:
    """Articles finished (comprehension check submitted) in the window. An article read
    twice counts once in `articles`; the score is the latest attempt per article."""
    latest: Dict[str, Dict[str, Any]] = {}
    checks = 0
    for e in sorted(events, key=lambda e: _aware(e.get("created_at")) or datetime.min.replace(tzinfo=timezone.utc)):
        props = e.get("props") or {}
        aid = props.get("article_id")
        if not aid:
            continue
        checks += 1
        latest[aid] = props
    correct = sum(int(p.get("correct") or 0) for p in latest.values())
    total = sum(int(p.get("total") or 0) for p in latest.values())
    return {"articles": len(latest), "checks": checks,
            "comprehension": round(100 * correct / total) if total else None}
