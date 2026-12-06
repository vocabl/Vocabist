"""Resumable practice sessions (migration 015): pure helpers.

A session is the one /practice/start already issues (id "s<ms>_<hex>", attempt keys
"<session_id>:<position>"). PostgreSQL stores its ordered question snapshot and which
positions are answered or skipped (public.learning_sessions); answers, XP, streaks and
completions stay in their own tables. These helpers turn a stored row into what the API
returns. Nothing here writes or decides an outcome.
"""
from __future__ import annotations

import copy
import re
from datetime import date, datetime
from typing import Any, Dict, Iterable, List, Optional, Set

STATUSES = ("active", "completed", "abandoned")
REQUEST_ID = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
MAX_ITEMS = 100

# Fields that would give away the answer of an item not answered yet.
_ANSWER_FIELDS = ("answer", "correct_answer", "explanation")


def valid_request_id(v: Any) -> bool:
    return isinstance(v, str) and bool(REQUEST_ID.match(v))


def position_of(session_id: Optional[str], attempt_id: Optional[str]) -> Optional[int]:
    """The item position encoded in an attempt key "<session_id>:<n>", else None."""
    if not session_id or not attempt_id or not attempt_id.startswith(session_id + ":"):
        return None
    tail = attempt_id[len(session_id) + 1:]
    if not tail.isdigit() or len(tail) > 3:
        return None
    return int(tail)


def _answered_positions(state: Dict[str, Any]) -> Set[int]:
    out = set()
    for k in (state.get("answered") or {}):
        try:
            out.add(int(k))
        except (TypeError, ValueError):
            pass
    return out


def next_position(state: Dict[str, Any]) -> Optional[int]:
    """The first item neither answered nor skipped; None when every item is done."""
    done = _answered_positions(state) | {int(p) for p in (state.get("skipped") or [])}
    for i in range(int(state.get("item_count") or 0)):
        if i not in done:
            return i
    return None


def safe_question(q: Dict[str, Any], result: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """An item as sent to the app. Unanswered: without the answer, the explanation or
    per-option notes. Answered: complete, with its recorded result."""
    out = copy.deepcopy(q)
    if result is None:
        for k in _ANSWER_FIELDS:
            out.pop(k, None)
        if isinstance(out.get("metadata"), dict):
            out["metadata"].pop("option_notes", None)
    else:
        out["result"] = {"correct": bool(result.get("correct"))}
    return out


def strip_answers(questions: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return [safe_question(q, None) for q in questions]


def _iso(v: Any) -> Any:
    if isinstance(v, (datetime, date)):
        return v.isoformat()
    return v


def public_session(state: Dict[str, Any], questions: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
    """The session as returned by the API. `questions` (the stored snapshot) adds the
    items, safe for the app; without it only the counts and position are returned."""
    answered = state.get("answered") or {}
    nxt = next_position(state)
    item_count = int(state.get("item_count") or 0)
    skipped = sorted({int(p) for p in (state.get("skipped") or [])})
    out = {
        "session_id": state.get("session_id"),
        "status": state.get("status"),
        "source": state.get("source"),
        "ref": state.get("ref"),
        "mode": state.get("mode"),
        "plan_date": _iso(state.get("plan_date")),
        "learning_day": _iso(state.get("learning_day")),
        "timezone": state.get("timezone"),
        "created_at": _iso(state.get("created_at")),
        "last_activity_at": _iso(state.get("last_activity_at")),
        "completed_at": _iso(state.get("completed_at")),
        "revision": int(state.get("revision") or 1),
        "total": item_count,
        "answered_count": int(state.get("answered_count") or 0),
        "correct_count": sum(1 for r in answered.values() if isinstance(r, dict) and r.get("correct")),
        "skipped": skipped,
        "remaining": 0 if nxt is None else item_count - len(_answered_positions(state) | set(skipped)),
        "next_position": nxt,
        "answered": {str(k): {"correct": bool(v.get("correct"))} for k, v in answered.items() if isinstance(v, dict)},
        "completion": state.get("completion"),
    }
    if questions is not None:
        out["questions"] = [safe_question(q, answered.get(str(i))) for i, q in enumerate(questions)]
        out["next_question"] = out["questions"][nxt] if nxt is not None and nxt < len(out["questions"]) else None
    return out
