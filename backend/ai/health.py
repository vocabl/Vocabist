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
  * state is per process and never persisted; a restart starts with every circuit closed;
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
