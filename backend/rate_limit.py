"""Rate limits and daily quotas: one place, shared across processes, never silently off.

Audit 2026-12-07: SEC-02 (forgeable client IP), SEC-03 (per-process, partial limits),
SEC-08 (no quotas on paid AI paths).

Design
------
Every limit has two layers:

  1. LOCAL: an in-process sliding window. It is always applied, needs no I/O and keeps
     working when the database is unreachable.
  2. SHARED: an atomic counter in PostgreSQL (`public.rate_limit_hit`, migration 023), so a
     restart or a second instance does not reset or multiply a limit.

A request passes only if both layers allow it. If the shared store fails (error, timeout or
migration 023 not applied yet) the failure is logged and the LOCAL layer still enforces the
limit: protection is reduced to per-process, never removed.

Daily quotas (`reserve_quota`) use fixed windows aligned to 00:00 UTC. Their local layer is
a per-process daily counter that is checked and incremented without an `await` in between,
so concurrent requests cannot both take the last slot.

Client IP (`client_ip`) never trusts a client-supplied X-Forwarded-For entry. See its
docstring and docs/PRODUCTION_SECURITY_RUNBOOK.md.

Logging: key material is hashed; no email, IP, token or request content is logged.
"""
from __future__ import annotations

import asyncio
import hashlib
import ipaddress
import json
import logging
import math
import os
import time
from collections import deque
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Deque, Dict, Optional, Tuple

from fastapi import HTTPException, Request

log = logging.getLogger("vocabist.ratelimit")

# --------------------------------------------------------------------------------------
# client IP
# --------------------------------------------------------------------------------------


def _int_env(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default


def trusted_proxy_hops() -> int:
    """How many reverse proxies of ours sit in front of the app (default 1: Render / Cloud
    Run edge). 0 = the app is reached directly: forwarding headers are ignored."""
    return max(0, min(_int_env("TRUSTED_PROXY_HOPS", 1), 5))


def _trusted_peer(peer: Optional[str]) -> bool:
    """Optional extra guard: TRUSTED_PROXY_CIDRS (comma separated). When set, forwarding
    headers are honoured only if the socket peer is inside one of them."""
    raw = (os.environ.get("TRUSTED_PROXY_CIDRS") or "").strip()
    if not raw:
        return True
    try:
        ip = ipaddress.ip_address(peer or "")
    except ValueError:
        return False
    for cidr in raw.split(","):
        try:
            if ip in ipaddress.ip_network(cidr.strip(), strict=False):
                return True
        except ValueError:
            continue
    return False


def client_ip(request: Request) -> str:
    """Address of the real client, safe against forged X-Forwarded-For.

    Each reverse proxy APPENDS the address it received the connection from. With N trusted
    proxies in front of us, the entry N places from the right was written by our own
    outermost proxy and is the real client; every entry to its left was supplied by the
    caller and is ignored. (Using the first entry, as uvicorn does with
    `--forwarded-allow-ips='*'`, lets any caller choose its own rate-limit bucket.)

    Falls back to the socket peer when the header is absent, malformed or shorter than the
    trusted hop count.
    """
    peer = request.client.host if request.client else None
    hops = trusted_proxy_hops()
    if hops and _trusted_peer(peer):
        raw = request.headers.get("x-forwarded-for", "")
        parts = [p.strip() for p in raw.split(",") if p.strip()]
        if len(parts) >= hops:
            candidate = parts[-hops]
            try:
                return str(ipaddress.ip_address(candidate))
            except ValueError:
                pass
    return peer or "unknown"


def key_hash(value: str) -> str:
    """Opaque key: limiter tables and logs hold no addresses or emails."""
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:32]


# --------------------------------------------------------------------------------------
# local layer
# --------------------------------------------------------------------------------------


class SlidingWindowLimiter:
    """At most `limit` hits per `window_s` seconds per key (in-process)."""

    def __init__(self, limit: int, window_s: float, clock: Callable[[], float] = time.monotonic):
        self.limit = limit
        self.window_s = window_s
        self.clock = clock
        self._hits: Dict[str, Deque[float]] = {}

    def hit(self, key: str) -> Optional[int]:
        """Record a hit. None if allowed, else seconds until the next allowed hit."""
        now = self.clock()
        q = self._hits.setdefault(key, deque())
        while q and now - q[0] >= self.window_s:
            q.popleft()
        if len(q) >= self.limit:
            return max(1, math.ceil(self.window_s - (now - q[0])))
        q.append(now)
        if len(self._hits) > 50_000:  # bound memory under abuse
            for k in [k for k, v in self._hits.items() if not v or now - v[-1] >= self.window_s]:
                self._hits.pop(k, None)
        return None

    def peek(self, key: str) -> Optional[int]:
        now = self.clock()
        q = self._hits.get(key)
        while q and now - q[0] >= self.window_s:
            q.popleft()
        if q and len(q) >= self.limit:
            return max(1, math.ceil(self.window_s - (now - q[0])))
        return None

    def reset(self) -> None:
        self._hits.clear()


# --------------------------------------------------------------------------------------
# policies (all overridable from the environment, no redeploy of code needed)
# --------------------------------------------------------------------------------------

MINUTE, HOUR, DAY = 60, 3600, 86400

# name -> {tier: (limit, window_s)}; "*" applies to every tier.
POLICIES: Dict[str, Dict[str, Tuple[int, int]]] = {
    # --- authentication (keyed by client IP or hashed email; tier-less) ---
    "login_fail_email": {"*": (10, 15 * MINUTE)},
    "login_fail_ip": {"*": (50, 15 * MINUTE)},
    "register_ip": {"*": (10, HOUR)},
    "register_global": {"*": (300, HOUR)},          # all clients together: account-farming brake
    "google_ip": {"*": (30, 15 * MINUTE)},
    "google_fail_ip": {"*": (10, 15 * MINUTE)},
    "verify_ip": {"*": (30, 15 * MINUTE)},
    "verify_resend_user": {"*": (3, HOUR)},
    "request_email": {"*": (3, 30 * MINUTE)},
    "request_ip": {"*": (10, HOUR)},
    "validate_ip": {"*": (30, 15 * MINUTE)},
    "confirm_ip": {"*": (10, 15 * MINUTE)},
    "password_change_user": {"*": (10, 15 * MINUTE)},
    # --- request rates on endpoints that fan out to paid or slow providers (per user) ---
    "lookup_user": {"*": (60, MINUTE)},
    "import_user": {"*": (30, MINUTE)},
    "practice_build_user": {"*": (30, MINUTE)},
    "search_user": {"*": (120, MINUTE)},
    "visual_extract_rate": {"*": (3, MINUTE)},
    "visual_import_user": {"free": (10, HOUR), "pro": (60, HOUR)},
    "extract_text_user": {"free": (60, HOUR), "pro": (600, HOUR)},
    "extract_pdf_user": {"free": (10, HOUR), "pro": (100, HOUR)},
    "translate_user": {"free": (40, HOUR), "pro": (400, HOUR)},
    "sentence_user": {"free": (20, HOUR), "pro": (200, HOUR)},
    # --- daily / hourly quotas on paid AI work (per user, shared store) ---
    "q_visual_extract": {"free": (3, DAY), "pro": (30, DAY)},
    "q_semantic_search": {"free": (150, HOUR), "pro": (1500, HOUR)},
    "q_ai_define": {"free": (20, DAY), "pro": (200, DAY)},
    "q_ai_coach": {"free": (3, DAY), "pro": (9999, DAY)},
}


def policy(name: str, tier: Optional[str] = None) -> Tuple[int, int]:
    """(limit, window_s). Env override: RL_<NAME> or RL_<NAME>_<TIER> = "limit/window_s"
    (window optional), e.g. RL_Q_VISUAL_EXTRACT_FREE=5."""
    t = tier if tier in ("free", "pro") else "free"
    spec = POLICIES[name]
    limit, window = spec.get(t) or spec["*"]
    for var in (f"RL_{name.upper()}_{t.upper()}", f"RL_{name.upper()}"):
        raw = os.environ.get(var)
        if raw:
            try:
                parts = raw.split("/")
                limit = max(1, int(parts[0]))
                if len(parts) > 1:
                    window = max(1, int(parts[1]))
            except ValueError:
                log.warning(json.dumps({"event": "bad_rate_limit_override", "var": var}))
            break
    return limit, window


_local: Dict[Tuple[str, str, int, int], SlidingWindowLimiter] = {}


def _local_limiter(name: str, tier: Optional[str]) -> SlidingWindowLimiter:
    limit, window = policy(name, tier)
    k = (name, tier or "*", limit, window)
    lim = _local.get(k)
    if lim is None:
        lim = _local[k] = SlidingWindowLimiter(limit, window)
    return lim


def reset_local() -> None:
    """Tests, and password_reset.reset_rate_limits()."""
    for lim in _local.values():
        lim.reset()
    _daily.clear()
    _store_failures["count"] = 0


# --------------------------------------------------------------------------------------
# shared layer
# --------------------------------------------------------------------------------------

_store_failures = {"count": 0, "last_log": 0.0}


def store_failures() -> int:
    """How many times the shared counter store failed since start (for /readyz and ops)."""
    return _store_failures["count"]


def _note_store_failure(name: str, exc: Exception) -> None:
    _store_failures["count"] += 1
    now = time.monotonic()
    if now - _store_failures["last_log"] > 60:   # one line a minute, no secrets
        _store_failures["last_log"] = now
        log.warning(json.dumps({"event": "rate_limit_store_unavailable", "limit": name,
                                "error": type(exc).__name__, "fallback": "local_enforced"}))


async def _shared_hit(repo: Any, name: str, key: str, limit: int, window_s: int, cost: int) -> Optional[Dict[str, Any]]:
    """The shared counter's answer, or None when there is no shared store / it failed."""
    fn = getattr(repo, "rate_limit_hit", None)
    if fn is None:
        return None
    try:
        return await asyncio.wait_for(fn(f"{name}:{key}", limit, window_s, cost), timeout=3)
    except Exception as e:
        _note_store_failure(name, e)
        return None


def _too_many(retry_after: int, message: Optional[str] = None) -> HTTPException:
    minutes = max(1, math.ceil(retry_after / 60))
    return HTTPException(
        status_code=429,
        detail=message or f"Too many attempts. Try again in {minutes} minute{'s' if minutes != 1 else ''}.",
        headers={"Retry-After": str(int(retry_after))})


async def consume(repo: Any, name: str, key: str, *, tier: Optional[str] = None,
                  message: Optional[str] = None) -> None:
    """Count one request against limit `name` for `key`; raise 429 when over the limit."""
    k = key_hash(key)
    retry = _local_limiter(name, tier).hit(k)
    if retry is not None:
        raise _too_many(retry, message)
    limit, window = policy(name, tier)
    r = await _shared_hit(repo, name, k, limit, window, 1)
    if r is not None and not r.get("allowed", True):
        raise _too_many(int(r.get("retry_after") or window), message)


async def blocked_for(repo: Any, name: str, key: str, *, tier: Optional[str] = None) -> Optional[int]:
    """Seconds until `key` may try again, without counting (None = not blocked)."""
    k = key_hash(key)
    retry = _local_limiter(name, tier).peek(k)
    if retry is not None:
        return retry
    limit, window = policy(name, tier)
    r = await _shared_hit(repo, name, k, limit, window, 0)
    if r is not None and r.get("hits", 0) >= limit:
        return int(r.get("retry_after") or window)
    return None


async def record(repo: Any, name: str, key: str, *, tier: Optional[str] = None) -> None:
    """Count one event (for example a failed sign-in) without raising."""
    k = key_hash(key)
    _local_limiter(name, tier).hit(k)
    limit, window = policy(name, tier)
    await _shared_hit(repo, name, k, limit, window, 1)


# --------------------------------------------------------------------------------------
# quotas
# --------------------------------------------------------------------------------------

_daily: Dict[Tuple[str, int, str], int] = {}


def _window_end(window_s: int) -> datetime:
    now = datetime.now(timezone.utc).timestamp()
    start = math.floor(now / window_s) * window_s
    return datetime.fromtimestamp(start + window_s, tz=timezone.utc)


class QuotaExceeded(HTTPException):
    """429 with a structured body the app can show (feature, limit, reset time)."""


def _quota_error(feature: str, tier: str, limit: int, window_s: int, retry_after: Optional[int] = None) -> HTTPException:
    resets = _window_end(window_s)
    retry = retry_after or max(1, int((resets - datetime.now(timezone.utc)).total_seconds()))
    unit = "day" if window_s >= DAY else "hour" if window_s >= HOUR else "window"
    return QuotaExceeded(
        status_code=429,
        detail={"code": "QUOTA_EXCEEDED", "feature": feature, "limit": limit, "tier": tier,
                "resets_at": resets.isoformat(), "upgrade": tier != "pro",
                "message": f"You have used your {unit}ly allowance for this feature ({limit})."
                           + (" Upgrade to Vocabist Pro for more." if tier != "pro" else " It resets soon.")},
        headers={"Retry-After": str(retry)})


async def reserve_quota(repo: Any, user: Dict[str, Any], quota: str, *, cost: int = 1,
                        raise_on_exceed: bool = True, limit: Optional[int] = None) -> bool:
    """Take `cost` units of quota `quota` (policy name "q_...") for this user, atomically.

    Returns True when granted. When exhausted: raises QuotaExceeded (default) or returns
    False so the caller can degrade (for example fall back to text-only search).
    Tier comes from the server-side user record (`get_current_user`), never from the request.
    """
    tier = "pro" if user.get("tier") == "pro" else "free"
    p_limit, window = policy(quota, tier)
    limit = p_limit if limit is None else limit      # `limit`: the caller's own source of truth (entitlements)
    uid = user["user_id"]

    # local layer: check-and-increment with no await in between (atomic on the event loop)
    day_key = (quota, window, key_hash(uid) + ":" + str(int(datetime.now(timezone.utc).timestamp() // window)))
    used = _daily.get(day_key, 0)
    if used + cost > limit:
        if raise_on_exceed:
            raise _quota_error(quota, tier, limit, window)
        return False
    _daily[day_key] = used + cost
    if len(_daily) > 100_000:                      # bound memory: drop other windows
        for k in [k for k in _daily if k != day_key][:50_000]:
            _daily.pop(k, None)

    # shared layer: the database counter is the authority across restarts and instances
    r = await _shared_hit(repo, quota, key_hash(uid), limit, window, cost)
    if r is not None and not r.get("allowed", True):
        _daily[day_key] = max(0, _daily.get(day_key, 0) - cost)  # keep local view in step
        await _shared_hit(repo, quota, key_hash(uid), limit, window, -cost)   # give back the unit we just took
        if raise_on_exceed:
            raise _quota_error(quota, tier, limit, window, int(r.get("retry_after") or 0) or None)
        return False
    log.info(json.dumps({"event": "quota_reserved", "quota": quota, "tier": tier,
                         "user_ref": key_hash(uid)[:12], "shared": r is not None}))
    return True


async def refund_quota(repo: Any, user: Dict[str, Any], quota: str, *, cost: int = 1,
                       limit: Optional[int] = None) -> None:
    """Return units when the paid call did not happen or failed before any cost was incurred."""
    tier = "pro" if user.get("tier") == "pro" else "free"
    p_limit, window = policy(quota, tier)
    limit = p_limit if limit is None else limit
    uid = user["user_id"]
    day_key = (quota, window, key_hash(uid) + ":" + str(int(datetime.now(timezone.utc).timestamp() // window)))
    if day_key in _daily:
        _daily[day_key] = max(0, _daily[day_key] - cost)
    await _shared_hit(repo, quota, key_hash(uid), limit, window, -cost)
