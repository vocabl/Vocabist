"""Task-level daily token budgets (soft limits, safe exhaustion).

A budget caps how many tokens one task may use per UTC day. It exists so a runaway job or a bad
loop cannot burn through a shared free-endpoint quota unnoticed. It is OFF unless configured.

Where limits come from (first match wins):
  1. admin configuration persisted in the AI state store: config["budgets"][task] =
     {"daily_tokens": N, "enabled": true}  (PUT /api/admin/ai/budgets);
  2. environment AI_TOKEN_BUDGET_<TASK> (daily tokens, e.g. AI_TOKEN_BUDGET_VOCABULARY_GENERATION=2000000).
A value of 0 or a missing value means "no limit".

How it behaves:
  * the gateway checks the budget BEFORE a request starts; when the day's tokens are used up it
    raises BudgetExceeded without calling any provider (so exhaustion costs no further request);
  * it is a soft limit: a request already in flight when the limit is crossed completes, so a day
    can overshoot by at most one request's tokens;
  * usage is counted from what each call actually used: provider-reported tokens when the provider
    gave them, otherwise the gateway's estimate (flagged as estimated in the usage record);
  * counters are in memory per process and seeded once per UTC day from the usage log, so a
    restart does not give a spent budget back.
"""
from __future__ import annotations

import os
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from . import state_store
from .errors import BudgetExceeded

MAX_DAILY_TOKENS = 10_000_000_000


def _today() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


class _Counters:
    def __init__(self) -> None:
        self.day = ""
        self.used: Dict[str, int] = {}
        self.seeded = False


_c = _Counters()


def reset() -> None:
    """Forget every counter (tests, and the admin 'reset today' action)."""
    _c.day, _c.used, _c.seeded = "", {}, False


def _roll() -> None:
    d = _today()
    if _c.day != d:
        _c.day, _c.used, _c.seeded = d, {}, False


def tokens_of(event: Dict[str, Any]) -> int:
    """Tokens a usage event counts against a budget: reported total, else the estimate."""
    for k in ("tokens_used", "total_tokens", "est_total_tokens"):
        v = event.get(k)
        if isinstance(v, (int, float)) and v > 0:
            return int(v)
    return 0


async def _seed() -> None:
    _roll()
    if _c.seeded:
        return
    _c.seeded = True
    today = _c.day
    try:
        events = (await state_store.read_usage(limit=20000)
                  + await state_store.read_usage(limit=20000, monitor=True))
    except Exception:  # noqa: BLE001 - an unreadable log must not block AI calls
        return
    for e in events:
        if str(e.get("ts", ""))[:10] == today and e.get("task"):
            _c.used[e["task"]] = _c.used.get(e["task"], 0) + tokens_of(e)


def limit_for(task: str, cfg: Optional[Dict[str, Any]], default: Optional[int] = None) -> Optional[int]:
    entry = ((cfg or {}).get("budgets") or {}).get(task)
    if isinstance(entry, dict):
        if entry.get("enabled", True) is False:
            return None
        n = entry.get("daily_tokens")
        if isinstance(n, int) and n > 0:
            return n
        return None
    raw = os.environ.get("AI_TOKEN_BUDGET_" + task.upper())
    if raw:
        try:
            n = int(raw)
            return n if n > 0 else None
        except ValueError:
            return None
    return default


async def check(task: str, cfg: Optional[Dict[str, Any]], default: Optional[int] = None) -> None:
    """Raise BudgetExceeded if the task has used its daily budget. No-op without a limit.
    `default` is the limit for an internal task (model health checks) that has no admin or environment setting."""
    limit = limit_for(task, cfg, default)
    if limit is None:
        return
    await _seed()
    used = _c.used.get(task, 0)
    if used >= limit:
        raise BudgetExceeded(
            f"daily token budget for '{task}' is used up ({used} of {limit})",
            detail="the budget resets at 00:00 UTC; an admin can raise it in AI settings")


def add(task: str, tokens: int) -> None:
    """Count tokens a finished call used. Before the day's counters are seeded from the usage log
    this is a no-op: the seed will read this call's own usage record, so adding it here as well
    would count it twice."""
    _roll()
    if tokens and tokens > 0 and _c.seeded:
        _c.used[task] = _c.used.get(task, 0) + int(tokens)


async def status(cfg: Optional[Dict[str, Any]], tasks) -> list:
    await _seed()
    out = []
    for t in tasks:
        limit = limit_for(t, cfg)
        used = _c.used.get(t, 0)
        out.append({"task": t, "daily_limit": limit, "used_today": used,
                    "remaining": None if limit is None else max(0, limit - used),
                    "exhausted": limit is not None and used >= limit,
                    "source": ("admin" if isinstance(((cfg or {}).get("budgets") or {}).get(t), dict)
                               else "environment" if limit is not None else None)})
    return out
