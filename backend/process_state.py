"""Bounded in-process state for caches, duplicate defences and hourly limits.

The API runs one uvicorn worker per instance (Dockerfile) and Render runs one instance, so
these dicts are the whole picture today. The database stays authoritative wherever it matters
(unique indexes for answer attempts and session completion, atomic RPCs for plans and the
new-word allowance). What this module adds is a ceiling: no dict grows with the number of
users or URLs for the life of the process, and an overflow evicts the oldest entries instead
of clearing everything (clearing every duplicate-answer entry at once let retries through the
first line of defence at busy times). Pure standard library; tested in tests/test_process_state.py."""
from __future__ import annotations

import asyncio
from typing import Any, Dict, Hashable, List


def bounded_put(d: Dict[Hashable, Any], key: Hashable, value: Any, max_items: int) -> None:
    """Insert or refresh `key` as the newest entry; evict the oldest entries beyond `max_items`
    (dicts keep insertion order)."""
    d.pop(key, None)
    d[key] = value
    while len(d) > max_items:
        d.pop(next(iter(d)))


def prune_unlocked(locks: Dict[Hashable, asyncio.Lock], max_items: int) -> None:
    """Drop locks nobody holds once there are more than `max_items`. A held lock is never
    dropped, so two requests for the same key keep excluding each other."""
    if len(locks) <= max_items:
        return
    for k, lk in list(locks.items()):
        if not lk.locked():
            locks.pop(k, None)


def window_hits(d: Dict[Hashable, List[float]], key: Hashable, now: float, window_s: float = 3600.0) -> List[float]:
    """The timestamps of `key` still inside the window (older ones are forgotten)."""
    return [t for t in d.get(key, []) if now - t < window_s]


def record_hits(d: Dict[Hashable, List[float]], key: Hashable, hits: List[float], max_keys: int,
                now: float, window_s: float = 3600.0) -> None:
    """Store a user's hits; when there are more than `max_keys` users, first forget users with
    no hit left in the window, then the least recently active ones."""
    bounded_put(d, key, hits, max_keys + 1)
    if len(d) > max_keys:
        for k in [k for k, v in d.items() if k != key and not any(now - t < window_s for t in v)]:
            d.pop(k, None)
        while len(d) > max_keys:
            d.pop(next(iter(d)))
