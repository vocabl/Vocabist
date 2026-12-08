"""Practice session bookkeeping on top of existing data (no new tables).

A session id encodes its start time so answers and the summary can be read back
from the existing ``answer_submitted`` analytics events (props carry
``session_id`` and ``attempt_id``). That gives:
  * duplicate-answer protection that survives retries and app restarts,
  * a completion summary built only from answers the server actually recorded.
Progress itself is still written only by the existing adaptive engine.
"""
from __future__ import annotations

import re
import secrets
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Optional

_SID = re.compile(r"^s(\d{13})_[0-9a-f]{8}$")
_ATTEMPT = re.compile(r"^[A-Za-z0-9:_\-.]{6,120}$")
# how far back answers may be read for a session (start time is client-visible)
MAX_SESSION_AGE = timedelta(days=3)


def new_session_id(now_ms: Optional[int] = None) -> str:
    return f"s{int(now_ms if now_ms is not None else time.time() * 1000):013d}_{secrets.token_hex(4)}"


def valid_session_id(sid: Optional[str]) -> bool:
    return bool(sid and _SID.match(sid))


def valid_attempt_id(aid: Optional[str]) -> bool:
    return bool(aid and _ATTEMPT.match(aid))


def session_started_at(sid: str, now: datetime) -> Optional[datetime]:
    """Start time encoded in the id, clamped so a forged id cannot make the
    server scan more than MAX_SESSION_AGE of history."""
    m = _SID.match(sid or "")
    if not m:
        return None
    started = datetime.fromtimestamp(int(m.group(1)) / 1000, tz=timezone.utc)
    if started > now + timedelta(minutes=5):
        return None
    return max(started, now - MAX_SESSION_AGE) - timedelta(minutes=1)


def session_events(events: Iterable[Dict[str, Any]], sid: str) -> List[Dict[str, Any]]:
    """Answer events for one session, first submission per attempt only, oldest first."""
    rows = [e for e in events if (e.get("props") or {}).get("session_id") == sid]
    rows.sort(key=lambda e: str(e.get("created_at") or ""))
    seen, out = set(), []
    for e in rows:
        aid = (e.get("props") or {}).get("attempt_id")
        if aid and aid in seen:
            continue
        if aid:
            seen.add(aid)
        out.append(e)
    return out


def find_attempt(events: Iterable[Dict[str, Any]], sid: str, attempt_id: str) -> Optional[Dict[str, Any]]:
    for e in session_events(events, sid):
        if (e.get("props") or {}).get("attempt_id") == attempt_id:
            return e
    return None


def summarize_session(events: List[Dict[str, Any]], words: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    """Counts and per-word outcomes from recorded answers only."""
    per: Dict[str, Dict[str, Any]] = {}
    order: List[str] = []
    for e in events:
        p = e.get("props") or {}
        wid = p.get("word_id")
        if not wid:
            continue
        if wid not in per:
            order.append(wid)
            per[wid] = {"word_id": wid, "correct": 0, "wrong": 0,
                        "mastery_before": p.get("mastery_before"), "mastery_after": p.get("mastery_after"),
                        "status_before": p.get("status_before"), "status_after": p.get("status_after")}
        r = per[wid]
        r["correct" if p.get("correct") else "wrong"] += 1
        r["mastery_after"] = p.get("mastery_after", r["mastery_after"])
        r["status_after"] = p.get("status_after", r["status_after"])
    out_words = []
    for wid in order:
        r = per[wid]
        w = words.get(wid) or {}
        before, after = r.get("mastery_before"), r.get("mastery_after")
        improved = isinstance(before, (int, float)) and isinstance(after, (int, float)) and after > before
        out_words.append({**r, "headword": w.get("headword") or wid,
                          "simple_definition": w.get("simple_definition"),
                          "improved": bool(improved), "needs_review": r["wrong"] > 0})
    answered = sum(r["correct"] + r["wrong"] for r in per.values())
    correct = sum(r["correct"] for r in per.values())
    return {
        "answered": answered,
        "correct": correct,
        "accuracy": round(100 * correct / answered) if answered else None,
        "words_practised": len(order),
        "words": out_words,
        "needs_review": [w["word_id"] for w in out_words if w["needs_review"]],
        "improved": [w["word_id"] for w in out_words if w["improved"]],
        "newly_mastered": [w["word_id"] for w in out_words
                           if w.get("status_after") == "MASTERED" and w.get("status_before") != "MASTERED"],
    }
