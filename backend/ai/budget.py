"""Task-level daily token budgets with atomic reservations (H-1).

A budget caps how many tokens one task may use per UTC day. It is OFF unless configured.

Where limits come from (first match wins):
  1. a saved admin budget (PUT /api/admin/ai/budgets): database setting 'budget:<task>' (or config.json locally);
  2. environment AI_TOKEN_BUDGET_<TASK>;
  3. a built-in default for internal tasks (the model-health monitor: MONITOR_DEFAULT_DAILY_TOKENS).
0 or nothing means "no limit".

Every provider ATTEMPT (each retry and each fallback model) is bracketed by:
  reserve(task, tokens)  an upper bound for the attempt (prompt estimate + max output tokens). Refused with
                         BudgetExceeded before any provider call when consumed + reserved + tokens > limit.
  finalize(...)          one of
                         settle    -> charge the provider-reported tokens (or the estimate, flagged estimated)
                         uncertain -> the outcome is unknown (timeout, connection loss, 5xx): charge the full
                                      reservation; never released automatically
                         release   -> refused before inference (429, auth, configuration, bad request): charge 0
  An abandoned reservation (the process died) expires and is charged in full; a late settlement with
  provider-reported usage reconciles it once (an estimate never lowers the full charge).

Database mode: the reservation, the limit lookup and the counters are one SQL transaction holding the (day, task)
row lock (ai_budget_reserve), so concurrent requests and instances cannot overshoot, and the saved admin budget is
read inside that transaction, so a stale cache cannot apply an old limit. The UTC day is the database's.
Local mode (tests, development): the same algorithm in memory, counters seeded once per UTC day from the usage log.
"""
from __future__ import annotations

import asyncio
import logging
import os
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from . import state_backend, state_store
from .errors import BudgetExceeded

log = logging.getLogger("vocabist.ai.budget")

MAX_DAILY_TOKENS = 10_000_000_000
MAX_ATTEMPT_TOKENS = 100_000_000          # ai_budget_reserve / ai_budget_finalize accept at most this per attempt
DEFAULT_TTL_S = 180
# refused before inference: nothing was processed, the reservation is released
RELEASE_CODES = {"rate_limited", "auth_error", "configuration_error", "bad_request", "model_unavailable", "model_degraded",
                 "unsupported_operation", "token_budget_exhausted", "no_model_available",
                 "endpoint_missing", "unsupported_request"}      # the last two: monitor probe categories


def _today() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


class _Counters:
    def __init__(self) -> None:
        self.day = ""
        self.used: Dict[str, int] = {}
        self.reserved: Dict[str, int] = {}
        self.open: Dict[str, "Reservation"] = {}
        self.seeded = False
        self.lock = asyncio.Lock()


_c = _Counters()


@dataclass
class Reservation:
    id: str
    task: str
    tokens: int
    request_id: str
    day: str
    mode: str
    limit: Optional[int] = None
    limit_source: Optional[str] = None
    expires_at: float = 0.0
    status: str = "RESERVED"
    meta: Dict[str, Any] = field(default_factory=dict)


def reset() -> None:
    """Forget every in-memory counter (tests; local mode)."""
    _c.day, _c.used, _c.reserved, _c.open, _c.seeded = "", {}, {}, {}, False


def _roll() -> None:
    d = _today()
    if _c.day != d:
        _c.day, _c.used, _c.reserved, _c.seeded = d, {}, {}, False
        _c.open = {k: r for k, r in _c.open.items() if r.day == d}


def tokens_of(event: Dict[str, Any]) -> int:
    """Tokens a usage event counts against a budget: what the ledger charged, else reported total, else estimate."""
    for k in ("charged_tokens", "tokens_used", "total_tokens", "est_total_tokens"):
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
    except Exception:  # noqa: BLE001 - local mode only: an unreadable log starts at zero
        return
    for e in events:
        if str(e.get("ts", ""))[:10] == today and e.get("task"):
            _c.used[e["task"]] = _c.used.get(e["task"], 0) + tokens_of(e)


def env_limit(task: str, default: Optional[int] = None):
    """(limit, source) from the environment or the built-in default. Saved admin budgets are not included."""
    raw = os.environ.get("AI_TOKEN_BUDGET_" + task.upper())
    if raw:
        try:
            n = int(raw)
            return (n, "environment") if n > 0 else (None, None)
        except ValueError:
            return None, None
    if default:
        return int(default), "default"
    return None, None


def limit_for(task: str, cfg: Optional[Dict[str, Any]], default: Optional[int] = None) -> Optional[int]:
    entry = ((cfg or {}).get("budgets") or {}).get(task)
    if isinstance(entry, dict):
        if entry.get("enabled", True) is False:
            return None
        n = entry.get("daily_tokens")
        return n if isinstance(n, int) and n > 0 else None
    return env_limit(task, default)[0]


def ttl_for(timeout_s: Optional[float]) -> int:
    return int(max(30, min(3600, (timeout_s or 120) + 60)))


def decide(success: bool, error_code: Optional[str], tokens: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """The ledger outcome of one finished attempt. Uncertain outcomes are charged in full, never released."""
    t = tokens or {}
    total = int(t.get("total") or 0)
    if success:
        return {"outcome": "settle", "actual": total, "estimated": bool(t.get("estimated"))}
    if (error_code or "") in RELEASE_CODES:
        return {"outcome": "release", "actual": None, "estimated": None}
    if total > 0 and not t.get("estimated"):
        return {"outcome": "settle", "actual": total, "estimated": False}       # provider reported usage
    if error_code == "malformed_output" and total > 0:
        return {"outcome": "settle", "actual": total, "estimated": True}        # an answer arrived; estimated
    return {"outcome": "uncertain", "actual": None, "estimated": None}


# --------------------------------------------------------------------------- #
# Reservations
# --------------------------------------------------------------------------- #
async def reserve(task: str, tokens: int, *, request_id: Optional[str] = None, default: Optional[int] = None,
                  timeout_s: Optional[float] = None, reservation_id: Optional[str] = None) -> Reservation:
    """Reserve tokens for one provider attempt. Raises BudgetExceeded (nothing reserved) or StateUnavailable."""
    tokens = max(1, min(int(tokens), MAX_ATTEMPT_TOKENS))
    rid = reservation_id or str(uuid.uuid4())
    req = (request_id or uuid.uuid4().hex)[:128]
    ttl = ttl_for(timeout_s)
    db = await state_backend.ensure()
    if db is not None:
        lim, src = env_limit(task, default)
        out = await db.budget_reserve(rid, task, tokens, lim, src, ttl, req)
        if not out.get("granted") and out.get("status") not in (None, "REFUSED"):
            # a replayed id whose reservation is already finished or expired: it never authorises another call
            raise state_backend.StateConflict(f"VOCABIST_RESERVATION_CONFLICT: {rid} is {out.get('status')}")
        if not out.get("granted"):
            raise BudgetExceeded(
                f"daily token budget for '{task}' cannot cover this request ({out.get('consumed')} used, "
                f"{out.get('reserved')} reserved of {out.get('limit')}; {tokens} needed)",
                detail="the budget resets at 00:00 UTC; an admin can raise it in AI settings")
        return Reservation(rid, task, tokens, req, str(out.get("day")), "database", out.get("limit"),
                           out.get("limit_source"), time.time() + ttl)
    async with _c.lock:
        await _seed()
        _expire_local()
        cfg = await state_store.load_config()
        limit = limit_for(task, cfg, default)
        used, held = _c.used.get(task, 0), _c.reserved.get(task, 0)
        if limit is not None and used + held + tokens > limit:
            raise BudgetExceeded(
                f"daily token budget for '{task}' cannot cover this request ({used} used, {held} reserved of "
                f"{limit}; {tokens} needed)",
                detail="the budget resets at 00:00 UTC; an admin can raise it in AI settings")
        _c.reserved[task] = held + tokens
        r = Reservation(rid, task, tokens, req, _c.day, "local", limit, None, time.time() + ttl)
        _c.open[rid] = r
        return r


async def finalize(res: Optional[Reservation], outcome: str, actual: Optional[int], estimated: Optional[bool],
                   event: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Finish a reservation and record its usage event (one transaction in database mode). Idempotent."""
    if res is None:
        if event is not None:
            await state_store.append_usage(event)
        return {"status": None, "charged": 0, "applied": False}
    if actual is not None:
        actual = max(0, min(int(actual), MAX_ATTEMPT_TOKENS))   # the ledger's bound for one attempt
    if res.mode == "database":
        db = await state_backend.ensure()
        last: Optional[BaseException] = None
        for attempt in range(3):                       # the ids make a retried call safe
            try:
                out = await db.budget_finalize(res.id, outcome, actual, estimated, event)
                res.status = out.get("status") or res.status
                return out
            except state_backend.StateUnavailable as e:
                last = e
                await asyncio.sleep(0.2 * (attempt + 1))
        log.error("budget reservation %s could not be finalized (%s); it expires and is charged in full",
                  res.id, type(last).__name__)
        raise last  # type: ignore[misc]
    async with _c.lock:
        _roll()
        cur = _c.open.get(res.id)
        charged = 0
        applied = False
        if cur is not None and cur.status == "RESERVED":
            charged = int(actual or 0) if outcome == "settle" else (cur.tokens if outcome == "uncertain" else 0)
            if cur.day == _c.day:
                _c.reserved[cur.task] = max(0, _c.reserved.get(cur.task, 0) - cur.tokens)
                _c.used[cur.task] = _c.used.get(cur.task, 0) + charged
            cur.status = {"settle": "SETTLED", "uncertain": "UNCERTAIN", "release": "RELEASED"}[outcome]
            applied = True
        elif cur is not None and cur.status in ("UNCERTAIN", "EXPIRED") and outcome == "settle" and estimated is not True:
            charged = int(actual or 0)
            if cur.day == _c.day:
                _c.used[cur.task] = max(0, _c.used.get(cur.task, 0) - cur.tokens + charged)
            cur.status = "SETTLED"
            applied = True
        res.status = cur.status if cur is not None else res.status
    if event is not None and applied:
        event = dict(event, charged_tokens=charged, reservation_id=res.id)
        await state_store.append_usage(event)
    return {"status": res.status, "charged": charged, "applied": applied}


def _expire_local() -> int:
    now = time.time()
    n = 0
    for r in _c.open.values():
        if r.status == "RESERVED" and r.expires_at < now:
            r.status = "EXPIRED"
            if r.day == _c.day:
                _c.reserved[r.task] = max(0, _c.reserved.get(r.task, 0) - r.tokens)
                _c.used[r.task] = _c.used.get(r.task, 0) + r.tokens
            n += 1
    return n


async def expire_abandoned() -> int:
    """Charge reservations whose process died (recovery loop)."""
    db = await state_backend.ensure()
    if db is not None:
        return await db.budget_expire()
    async with _c.lock:
        return _expire_local()


# --------------------------------------------------------------------------- #
# Compatibility (local mode) and status
# --------------------------------------------------------------------------- #
async def check(task: str, cfg: Optional[Dict[str, Any]], default: Optional[int] = None) -> None:
    """Raise BudgetExceeded if the task has used its daily budget (no reservation; a read-only pre-check)."""
    db = await state_backend.ensure()
    if db is not None:
        for row in await status(cfg, [task], default=default):
            if row["exhausted"]:
                raise BudgetExceeded(f"daily token budget for '{task}' is used up",
                                     detail="the budget resets at 00:00 UTC; an admin can raise it in AI settings")
        return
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
    """Local mode only: count tokens of a call made without a reservation."""
    _roll()
    if tokens and tokens > 0 and _c.seeded:
        _c.used[task] = _c.used.get(task, 0) + int(tokens)


async def status(cfg: Optional[Dict[str, Any]], tasks, default: Optional[int] = None,
                 defaults: Optional[Dict[str, int]] = None) -> List[Dict[str, Any]]:
    defaults = dict(defaults or {})
    db = await state_backend.ensure()
    out = []
    if db is not None:
        rows = {r["task"]: r for r in await db.budget_status(None)}
        for t in tasks:
            r = rows.get(t) or {}
            admin = r.get("admin_value")
            if isinstance(admin, dict):
                n = admin.get("daily_tokens")
                limit = n if admin.get("enabled", True) is not False and isinstance(n, int) and n > 0 else None
                source = "admin"
            else:
                limit, source = env_limit(t, defaults.get(t, default))
            used, held = int(r.get("consumed") or 0), int(r.get("reserved") or 0)
            out.append({"task": t, "daily_limit": limit, "used_today": used, "reserved_now": held,
                        "open_reservations": int(r.get("open") or 0),
                        "remaining": None if limit is None else max(0, limit - used - held),
                        "exhausted": limit is not None and used + held >= limit, "source": source,
                        "version": int(r.get("admin_version") or 0), "day": r.get("day")})
        return out
    await _seed()
    meta = (cfg or {}).get("_meta") or {}
    for t in tasks:
        limit = limit_for(t, cfg, defaults.get(t, default))
        used, held = _c.used.get(t, 0), _c.reserved.get(t, 0)
        out.append({"task": t, "daily_limit": limit, "used_today": used, "reserved_now": held,
                    "open_reservations": sum(1 for r in _c.open.values() if r.task == t and r.status == "RESERVED"),
                    "remaining": None if limit is None else max(0, limit - used - held),
                    "exhausted": limit is not None and used + held >= limit,
                    "source": ("admin" if isinstance(((cfg or {}).get("budgets") or {}).get(t), dict)
                               else "environment" if limit is not None else None),
                    "version": int((meta.get(f"budget:{t}") or {}).get("version") or 0), "day": _c.day})
    return out
