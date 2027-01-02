"""Rate limits and daily quotas: one place, shared across processes, never silently off.

Ported and adapted for M0 stabilization from PR #2 (SEC-02, SEC-03, SEC-08).
Design:
  1. LOCAL: an in-process sliding window (always applied, no I/O).
  2. SHARED: an atomic counter in PostgreSQL (`public.rate_limit_hit`, migration 031)
     when available; falls back to LOCAL if 031 is not yet applied or DB is unreachable.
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
from datetime import datetime, timezone
from typing import Any, Callable, Deque, Dict, Optional, Tuple

from fastapi import HTTPException, Request

log = logging.getLogger("vocabist.ratelimit")


def _int_env(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default


def trusted_proxy_hops() -> int:
    return max(0, min(_int_env("TRUSTED_PROXY_HOPS", 1), 5))


def _trusted_peer(peer: Optional[str]) -> bool:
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
    """Real client IP, safe against forged X-Forwarded-For."""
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
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:32]


class SlidingWindowLimiter:
    def __init__(self, limit: int, window_s: float, clock: Callable[[], float] = time.monotonic):
        self.limit = limit
        self.window_s = window_s
        self.clock = clock
        self._hits: Dict[str, Deque[float]] = {}

    def hit(self, key: str) -> Optional[int]:
        now = self.clock()
        q = self._hits.setdefault(key, deque())
        while q and now - q[0] >= self.window_s:
            q.popleft()
        if len(q) >= self.limit:
            return max(1, math.ceil(self.window_s - (now - q[0])))
        q.append(now)
        if len(self._hits) > 50_000:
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


MINUTE, HOUR, DAY = 60, 3600, 86400

POLICIES: Dict[str, Dict[str, Tuple[int, int]]] = {
    "login_fail_email": {"*": (10, 15 * MINUTE)},
    "login_fail_ip": {"*": (50, 15 * MINUTE)},
    "register_ip": {"*": (10, HOUR)},
    "register_global": {"*": (300, HOUR)},
    "google_ip": {"*": (30, 15 * MINUTE)},
    "google_fail_ip": {"*": (10, 15 * MINUTE)},
    "verify_ip": {"*": (30, 15 * MINUTE)},
    "verify_resend_user": {"*": (3, HOUR)},
    "request_email": {"*": (3, 30 * MINUTE)},
    "request_ip": {"*": (10, HOUR)},
    "validate_ip": {"*": (30, 15 * MINUTE)},
    "confirm_ip": {"*": (10, 15 * MINUTE)},
    "password_change_user": {"*": (10, 15 * MINUTE)},
    "account_delete_user": {"*": (5, 15 * MINUTE)},
    "library_share_ip": {"*": (30, MINUTE)},
    "social_follow": {"*": (40, MINUTE)},
    "social_connection_request": {"*": (25, MINUTE)},
    "social_feed_post": {"*": (20, MINUTE)},
    "social_community_create": {"*": (5, HOUR)},
    "social_community_join": {"*": (20, MINUTE)},
    "social_discussion_create": {"*": (15, MINUTE)},
    "social_reply_create": {"*": (30, MINUTE)},
    "social_collection_invite": {"*": (30, MINUTE)},
    "social_challenge_create": {"*": (10, MINUTE)},
    "social_challenge_join": {"*": (30, MINUTE)},
    "social_challenge_submit": {"*": (30, MINUTE)},
    "social_dm_send": {"*": (30, MINUTE)},
    "social_report_create": {"*": (15, MINUTE)},
    "social_discover": {"*": (60, MINUTE)},
    # Admin 2.0: failed step-up re-authentications (separate from sign-in, so they cannot lock sign-in),
    # token-consuming admin AI routes (SEC-11) and support actions that reach a user.
    "admin_step_up_fail": {"*": (5, 15 * MINUTE)},
    "admin_step_up_fail_ip": {"*": (20, 15 * MINUTE)},
    "admin_ai": {"*": (30, MINUTE)},
    "admin_support_action": {"*": (30, HOUR)},
    # single-use markers: a Google step-up nonce (10 minutes valid) is accepted once; admin Google sign-ins
    "admin_step_up_nonce": {"*": (1, 15 * MINUTE)},
    "admin_google_login_fail_ip": {"*": (10, 15 * MINUTE)},
}

# Security markers that environment overrides (RL_*) must never loosen.
NO_OVERRIDE = frozenset({"admin_step_up_nonce"})


def policy(name: str, tier: Optional[str] = None) -> Tuple[int, int]:
    t = tier if tier in ("free", "pro") else "free"
    spec = POLICIES[name]
    limit, window = spec.get(t) or spec["*"]
    if name in NO_OVERRIDE:
        return limit, window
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
_daily: Dict[Tuple[str, int, str], int] = {}
_store_failures = {"count": 0, "last_log": 0.0}


def _local_limiter(name: str, tier: Optional[str]) -> SlidingWindowLimiter:
    limit, window = policy(name, tier)
    k = (name, tier or "*", limit, window)
    lim = _local.get(k)
    if lim is None:
        lim = _local[k] = SlidingWindowLimiter(limit, window)
    return lim


def reset_local() -> None:
    for lim in _local.values():
        lim.reset()
    _daily.clear()
    _store_failures["count"] = 0


def _note_store_failure(name: str, exc: Exception) -> None:
    _store_failures["count"] += 1
    now = time.monotonic()
    if now - _store_failures["last_log"] > 60:
        _store_failures["last_log"] = now
        log.warning(json.dumps({
            "event": "rate_limit_store_unavailable",
            "limit": name,
            "error": type(exc).__name__,
            "fallback": "local_enforced",
        }))


async def _shared_hit(repo: Any, name: str, key: str, limit: int, window_s: int, cost: int) -> Optional[Dict[str, Any]]:
    fn = getattr(repo, "rate_limit_hit", None)
    if fn is None:
        return None
    try:
        return await asyncio.wait_for(fn(f"{name}:{key}", limit, window_s, cost), timeout=3)
    except NotImplementedError:
        return None
    except Exception as e:
        _note_store_failure(name, e)
        return None


def _too_many(retry_after: int, message: Optional[str] = None) -> HTTPException:
    minutes = max(1, math.ceil(retry_after / 60))
    return HTTPException(
        status_code=429,
        detail=message or f"Too many attempts. Try again in {minutes} minute{'s' if minutes != 1 else ''}.",
        headers={"Retry-After": str(int(retry_after))},
    )


async def consume(
    repo: Any, name: str, key: str, *, tier: Optional[str] = None, message: Optional[str] = None
) -> None:
    k = key_hash(key)
    retry = _local_limiter(name, tier).hit(k)
    if retry is not None:
        raise _too_many(retry, message)
    limit, window = policy(name, tier)
    r = await _shared_hit(repo, name, k, limit, window, 1)
    if r is not None and not r.get("allowed", True):
        raise _too_many(int(r.get("retry_after") or window), message)


async def blocked_for(repo: Any, name: str, key: str, *, tier: Optional[str] = None) -> Optional[int]:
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
    k = key_hash(key)
    _local_limiter(name, tier).hit(k)
    limit, window = policy(name, tier)
    await _shared_hit(repo, name, k, limit, window, 1)
