"""Per-model circuit breaker (in-process).

Phase 1 measured a hosted endpoint that stopped answering for minutes (Inkling 2 Small: 12 of 12
calls timed out after about 3 minutes each). Without a breaker every request keeps paying that
timeout before it falls back. The breaker counts consecutive failures that say the *endpoint* is
unhealthy and then skips that model for a cool-down, so requests move straight to the next model.

What counts: timeouts, connection errors, provider 5xx and "model not found" (404/410).
What does not: rate limits (a quota, handled by the gateway's provider-level skip), malformed
output (a model-quality problem, not an outage), bad requests and auth/config errors.

Safety rules:
  * the breaker never removes the last way to serve a request: when every candidate in a chain is
    open, the gateway ignores the breaker for that request (one probe is better than certain failure);
  * after the cool-down one request is allowed through (half-open); success closes the circuit,
    failure re-opens it for another cool-down;
  * local mode: state is per process; database mode (H-1, migration 029): the circuit is shared by every
    instance in ai_model_runtime (read through a 5 s cache), the half-open probe slot is claimed atomically by one
    caller, and a circuit without updates for an hour is treated as closed;
  * AI_CIRCUIT_BREAKER=0 disables it.

Configuration (environment): AI_CIRCUIT_THRESHOLD (default 5), AI_CIRCUIT_COOLDOWN_S (default 60).
"""
from __future__ import annotations

import os
import time
from typing import Any, Callable, Dict, List, Optional

from . import errors

DEFAULT_THRESHOLD = 5
DEFAULT_COOLDOWN_S = 60.0

CLOSED, OPEN, HALF_OPEN = "closed", "open", "half_open"


def counts_toward_circuit(err: BaseException) -> bool:
    """Does this failure say the endpoint (not the request or the quota) is unhealthy?"""
    if isinstance(err, (errors.TimeoutError_, errors.ConnectionError_, errors.ProviderServerError)):
        return True
    if isinstance(err, errors.ModelUnavailable):
        return True
    return False


class CircuitBreaker:
    def __init__(self, *, threshold: Optional[int] = None, cooldown_s: Optional[float] = None,
                 clock: Callable[[], float] = time.monotonic, enabled: Optional[bool] = None):
        self._threshold = threshold
        self._cooldown_s = cooldown_s
        self._enabled = enabled
        self._clock = clock
        self._state: Dict[str, Dict[str, Any]] = {}

    # configuration is read lazily so tests and admins can change the environment at runtime
    @property
    def enabled(self) -> bool:
        if self._enabled is not None:
            return self._enabled
        return os.environ.get("AI_CIRCUIT_BREAKER", "1").strip().lower() not in ("0", "false", "off", "no")

    @property
    def threshold(self) -> int:
        if self._threshold is not None:
            return self._threshold
        try:
            return max(1, int(os.environ.get("AI_CIRCUIT_THRESHOLD", DEFAULT_THRESHOLD)))
        except ValueError:
            return DEFAULT_THRESHOLD

    @property
    def cooldown_s(self) -> float:
        if self._cooldown_s is not None:
            return self._cooldown_s
        try:
            return max(1.0, float(os.environ.get("AI_CIRCUIT_COOLDOWN_S", DEFAULT_COOLDOWN_S)))
        except ValueError:
            return DEFAULT_COOLDOWN_S

    def _entry(self, key: str) -> Dict[str, Any]:
        return self._state.setdefault(key, {"failures": 0, "opened_at": None, "probing": False,
                                            "probe_started": None, "last_error": "", "opened_count": 0})

    def status(self, key: str) -> str:
        if not self.enabled:
            return CLOSED
        e = self._state.get(key)
        if not e or e["opened_at"] is None:
            return CLOSED
        if self._clock() - e["opened_at"] >= self.cooldown_s:
            return HALF_OPEN
        return OPEN

    def allow(self, key: str) -> bool:
        """May a request go to this model now? Half-open admits exactly one probe at a time."""
        st = self.status(key)
        if st == CLOSED:
            return True
        if st == OPEN:
            return False
        e = self._entry(key)
        if e["probing"] and not self._probe_stale(e):
            return False
        e["probing"] = True
        e["probe_started"] = self._clock()
        return True

    def _probe_stale(self, e: Dict[str, Any]) -> bool:
        """A probe whose outcome was never reported (the request died with an unexpected exception, or the
        process was cancelled mid-call) must not hold the half-open slot forever: after one more cool-down the
        slot is given up and another probe may go."""
        started = e.get("probe_started")
        return started is not None and self._clock() - started >= self.cooldown_s

    def would_allow(self, key: str) -> bool:
        """allow() without taking the half-open probe slot (used to look at a whole chain)."""
        st = self.status(key)
        if st == CLOSED:
            return True
        return st == HALF_OPEN and (not self._entry(key)["probing"] or self._probe_stale(self._entry(key)))

    def record_success(self, key: str) -> None:
        e = self._state.get(key)
        if e:
            e.update(failures=0, opened_at=None, probing=False, probe_started=None, last_error="")

    def record_failure(self, key: str, err: BaseException) -> None:
        if not self.enabled or not counts_toward_circuit(err):
            if self._state.get(key, {}).get("probing"):
                self._state[key]["probing"] = False      # a non-health failure ends the probe, circuit unchanged
            return
        e = self._entry(key)
        e["failures"] += 1
        e["last_error"] = getattr(err, "code", type(err).__name__)
        if e["probing"] or e["failures"] >= self.threshold:
            if e["opened_at"] is None or e["probing"]:
                e["opened_count"] += 1
            e["opened_at"] = self._clock()
            e["probing"] = False

    def snapshot(self) -> List[Dict[str, Any]]:
        out = []
        for key, e in sorted(self._state.items()):
            st = self.status(key)
            retry_in = None
            if st == OPEN and e["opened_at"] is not None:
                retry_in = max(0.0, round(self.cooldown_s - (self._clock() - e["opened_at"]), 1))
            out.append({"model": key, "state": st, "consecutive_failures": e["failures"],
                        "last_error": e["last_error"], "retry_in_s": retry_in,
                        "times_opened": e["opened_count"]})
        return out

    def reset(self, key: Optional[str] = None) -> None:
        if key is None:
            self._state.clear()
        else:
            self._state.pop(key, None)


breaker = CircuitBreaker()


# --------------------------------------------------------------------------- #
# Shared breaker (database mode). The gateway uses these async functions; the in-process `breaker` above is the
# local-mode implementation and keeps the enable flag, threshold and cool-down settings for both.
# --------------------------------------------------------------------------- #
from datetime import datetime, timezone  # noqa: E402

from . import state_backend  # noqa: E402

SHARED_TTL_S = 5.0
STALE_AFTER_S = 3600.0
_shared: Dict[str, Any] = {"rows": {}, "at": 0.0, "offset": 0.0}


def _ts(v: Any) -> Optional[float]:
    if not v:
        return None
    try:
        d = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
        return (d if d.tzinfo else d.replace(tzinfo=timezone.utc)).timestamp()
    except ValueError:
        return None


def reset_shared_cache() -> None:
    _shared.update({"rows": {}, "at": 0.0, "offset": 0.0})


async def _rows(force: bool = False) -> Optional[Dict[str, Dict[str, Any]]]:
    db = await state_backend.ensure()
    if db is None:
        return None
    if force or time.monotonic() - _shared["at"] > SHARED_TTL_S:
        try:
            rows = await db.model_runtime_list()
        except state_backend.StateUnavailable:
            return _shared["rows"]                 # protective only: the last view, never more permissive than closed
        _shared["rows"] = {r["model"]: r for r in rows}
        _shared["at"] = time.monotonic()
        now_db = _ts(rows[0]["now"]) if rows else None
        _shared["offset"] = (now_db - time.time()) if now_db else 0.0
    return _shared["rows"]


def _shared_status(row: Optional[Dict[str, Any]]) -> str:
    if not breaker.enabled or not row:
        return CLOSED
    now = time.time() + _shared["offset"]
    opened = _ts(row.get("cb_opened_at"))
    updated = _ts(row.get("updated_at")) or 0.0
    if opened is None or now - updated > STALE_AFTER_S:
        return CLOSED
    return HALF_OPEN if now - opened >= breaker.cooldown_s else OPEN


async def would_allow_async(key: str) -> bool:
    rows = await _rows()
    if rows is None:
        return breaker.would_allow(key)
    row = rows.get(key)
    st = _shared_status(row)
    if st == CLOSED:
        return True
    if st == OPEN:
        return False
    started = _ts(row.get("cb_probe_started"))
    return not row.get("cb_probe_holder") or (started is not None
                                               and time.time() + _shared["offset"] - started >= breaker.cooldown_s)


async def allow_async(key: str) -> bool:
    rows = await _rows()
    if rows is None:
        return breaker.allow(key)
    st = _shared_status(rows.get(key))
    if st == CLOSED:
        return True
    if st == OPEN:
        return False
    db = await state_backend.ensure()
    got = await db.circuit_try_probe(key, state_backend.instance_id(), int(breaker.cooldown_s))
    _shared["at"] = 0.0
    return got


async def record_async(key: str, *, success: bool, latency_ms: int, err: Optional[BaseException] = None,
                       message: str = "") -> None:
    """One provider attempt finished: runtime status and the circuit in one database update."""
    db = await state_backend.ensure()
    if db is None:
        if success:
            breaker.record_success(key)
        elif err is not None:
            breaker.record_failure(key, err)
        return
    counts = bool(err is not None and breaker.enabled and counts_toward_circuit(err))
    # provider error text is redacted first: a credential-like message must neither be stored nor make the database
    # refuse the update (which would abort the fallback chain of the request that failed)
    out = await db.model_record(key, success, latency_ms, state_backend.redact((message or "")[:200]) or None,
                                state_backend.redact(getattr(err, "code", None)) if err is not None else None,
                                counts, breaker.threshold)
    row = dict(_shared["rows"].get(key) or {"model": key})
    row.update({"status": out.get("status"), "cb_failures": out.get("cb_failures"),
                "cb_opened_at": out.get("cb_opened_at"), "cb_opened_count": out.get("cb_opened_count"),
                "updated_at": out.get("now"), "cb_probe_holder": None, "cb_probe_started": None})
    _shared["rows"][key] = row


async def snapshot_async() -> List[Dict[str, Any]]:
    rows = await _rows(force=True)
    if rows is None:
        return breaker.snapshot()
    out = []
    now = time.time() + _shared["offset"]
    for key, r in sorted(rows.items()):
        st = _shared_status(r)
        opened = _ts(r.get("cb_opened_at"))
        retry_in = max(0.0, round(breaker.cooldown_s - (now - opened), 1)) if st == OPEN and opened else None
        out.append({"model": key, "state": st, "consecutive_failures": int(r.get("cb_failures") or 0),
                    "last_error": r.get("cb_last_error") or "", "retry_in_s": retry_in,
                    "times_opened": int(r.get("cb_opened_count") or 0), "shared": True})
    return out
