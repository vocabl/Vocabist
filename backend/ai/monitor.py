"""AI model availability monitor.

Detects when a model endpoint becomes unavailable, overloaded, rate limited or recovers, and keeps a short,
sanitized history for the admin panel.

How a check works (no native per-model health endpoint exists):
  NVIDIA's hosted API has no endpoint that says "this model is serving". `GET /v1/models` lists catalogue ids
  (Phase 1: it omitted Magpie, and listed models that answered HTTP 503), so it proves nothing about one model.
  Every check is therefore a MINIMAL INFERENCE PROBE sent through the existing provider adapter (same
  authentication, error mapping and timeouts as production traffic), in the cheapest request shape the model
  supports: a 24-token chat reply, a one-text embedding, a one-word speech synthesis, a two-passage rerank.
  Never a vocabulary prompt; never a write to any table; never a change to routing.

Accounting: each probe is a real provider call. It is recorded as a usage event of task `model_health_check`
(excluded from the normal usage statistics, reported separately) and counted against that task's own daily token
budget (default MONITOR_DEFAULT_DAILY_TOKENS), so monitoring cannot spend an unbounded quota. A spent budget
pauses probes; it never marks a model unhealthy.

Scheduling: an in-process asyncio loop, started only when AI_MONITOR_SCHEDULER=1 on the instance that should
run it. State is per instance (files in the AI state directory), so exactly ONE instance may run the scheduler
(see docs/ai/MONITORING.md); a file lock stops two workers sharing a disk from both running it. Manual checks
work on any instance, run through the backend, and are rate limited.

Statuses and transitions are defined once, in transition(): a single transient failure never marks a model
UNAVAILABLE; HTTP 429, authentication, configuration and missing-endpoint results are definitive.
"""
from __future__ import annotations

import asyncio
import copy
import logging
import os
import random
import time
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Deque, Dict, List, Optional, Set, Tuple

from . import budget, deployment, errors, registry, state_backend, state_store, usage
from .providers import get_provider
from .providers.nvidia import _redact
from .schemas import Capability

log = logging.getLogger("vocabist.ai.monitor")

MONITOR_TASK = usage.MONITOR_TASK


class HealthStatus:
    AVAILABLE = "AVAILABLE"
    DEGRADED = "DEGRADED"
    UNAVAILABLE = "UNAVAILABLE"
    RATE_LIMITED = "RATE_LIMITED"
    AUTH_ERROR = "AUTH_ERROR"
    CONFIGURATION_ERROR = "CONFIGURATION_ERROR"
    UNKNOWN = "UNKNOWN"


ALL_STATUSES = (HealthStatus.AVAILABLE, HealthStatus.DEGRADED, HealthStatus.UNAVAILABLE, HealthStatus.RATE_LIMITED,
                HealthStatus.AUTH_ERROR, HealthStatus.CONFIGURATION_ERROR, HealthStatus.UNKNOWN)
INTERVALS = (30, 60, 300)            # seconds: fast, normal (default), slow
DEFAULT_INTERVAL_S = 60
MAX_FAST_MODELS = 3                  # 30 s polling is for a few selected models only
MAX_BACKOFF_S = 300
DEFINITIVE_BACKOFF_S = 3600
SLOW_RETRY_CATEGORIES = {"endpoint_missing", "auth_error", "configuration_error", "provider_degraded"}
IDLE_TICK_S = 15.0                   # how often a disabled Auto-Pinger re-reads its switch
PROBE_MAX_TOKENS = 24
PROBE_RESERVE_TOKENS = 64            # prompt estimate + 24 output tokens, rounded up
SCHEDULER_LEASE = "monitor-scheduler"
LEASE_TTL_S = 60
JITTER = 0.10
HISTORY_FIELDS = 12

# failure categories that are definitive on their own (one occurrence decides the status)
DEFINITIVE = {"rate_limited": HealthStatus.RATE_LIMITED, "auth_error": HealthStatus.AUTH_ERROR,
              "configuration_error": HealthStatus.CONFIGURATION_ERROR, "endpoint_missing": HealthStatus.UNAVAILABLE}
RECOVERING_FROM = {HealthStatus.UNAVAILABLE, HealthStatus.RATE_LIMITED, HealthStatus.AUTH_ERROR,
                   HealthStatus.CONFIGURATION_ERROR}


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except ValueError:
        return default


def failure_threshold() -> int:
    return max(1, _env_int("AI_MONITOR_FAILURE_THRESHOLD", 3))


def recover_successes() -> int:
    return max(1, _env_int("AI_MONITOR_RECOVER_SUCCESSES", 2))


def degraded_latency_ms() -> int:
    return max(1000, _env_int("AI_MONITOR_DEGRADED_MS", 10000))


def probe_timeout_s() -> float:
    return float(max(5, _env_int("AI_MONITOR_TIMEOUT_S", 30)))


def default_daily_tokens() -> int:
    return max(1000, _env_int("MONITOR_DEFAULT_DAILY_TOKENS", 300_000))


def retention_days() -> int:
    return max(1, _env_int("AI_MONITOR_RETENTION_DAYS", 7))


def keep_per_model() -> int:
    return max(50, _env_int("AI_MONITOR_KEEP_PER_MODEL", 1000))


def scheduler_policy() -> str:
    """Who decides whether the Auto-Pinger runs:
      "on"    AI_MONITOR_SCHEDULER=1/true/yes: the environment turns it on (the admin switch cannot turn it off);
      "off"   AI_MONITOR_SCHEDULER=0/false/no/off: the environment forbids it (the admin switch cannot turn it on);
      "admin" unset: the saved admin setting monitor:global.scheduler_enabled decides, default OFF. Database mode
              only (the PostgreSQL lease makes one leader across instances); local mode needs the variable."""
    v = os.environ.get("AI_MONITOR_SCHEDULER", "").strip().lower()
    if v in ("1", "true", "yes", "on"):
        return "on"
    if v in ("0", "false", "no", "off"):
        return "off"
    return "admin"


def scheduler_requested() -> bool:
    return scheduler_policy() == "on"


def scheduler_enabled(mon_cfg: Optional[Dict[str, Any]]) -> bool:
    """The effective Auto-Pinger switch (see scheduler_policy). Never on by default."""
    p = scheduler_policy()
    if p != "admin":
        return p == "on"
    return (mon_cfg or {}).get("scheduler_enabled") is True


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


# --------------------------------------------------------------------------- #
# Probe
# --------------------------------------------------------------------------- #
@dataclass
class ProbeResult:
    ok: bool
    latency_ms: int
    method: str = "inference_probe"
    category: Optional[str] = None
    http_status: Optional[int] = None
    error: str = ""
    retry_after: Optional[float] = None
    raw_usage: Dict[str, Any] = field(default_factory=dict)
    tokens: Dict[str, Any] = field(default_factory=dict)
    served_model: Optional[str] = None


def classify(exc: BaseException) -> Tuple[str, Optional[str]]:
    """(failure category, definitive status or None). Definitive: one occurrence decides the status."""
    if isinstance(exc, errors.RateLimited):
        return "rate_limited", HealthStatus.RATE_LIMITED
    if isinstance(exc, errors.AuthError):
        return "auth_error", HealthStatus.AUTH_ERROR
    if isinstance(exc, errors.ConfigurationError):
        return "configuration_error", HealthStatus.CONFIGURATION_ERROR
    if isinstance(exc, errors.ModelDegraded):
        return "provider_degraded", None            # provider-side; recovers on its own, checked less often
    if isinstance(exc, errors.ModelUnavailable):
        if getattr(exc, "http_status", None) in (404, 410):
            return "endpoint_missing", HealthStatus.UNAVAILABLE
        return "unsupported_request", None          # another 4xx: our probe shape, not proof of an outage
    if isinstance(exc, (errors.BadRequest, errors.UnsupportedOperation)):
        return "unsupported_request", None
    if isinstance(exc, errors.TimeoutError_):
        return "timeout", None
    if isinstance(exc, errors.ConnectionError_):
        return "connection", None
    if isinstance(exc, errors.ProviderServerError):
        return ("overloaded" if getattr(exc, "http_status", None) == 503 else "server_error"), None
    if isinstance(exc, errors.MalformedOutput):
        return "malformed_output", None
    return "internal_error", None


def sanitize(category: str, exc: BaseException) -> str:
    """One short line for the admin panel: the category and the gateway's own message. Never headers, request or
    response bodies, or key-shaped text."""
    msg = getattr(exc, "message", None) or type(exc).__name__
    return _redact(f"{category}: {msg}").replace("\n", " ")[:160]


def _probe_spec(spec: registry.ModelSpec) -> registry.ModelSpec:
    """A shallow copy for the probe: a short timeout, and no output floor (a reasoning model's 6,000-token floor
    is for vocabulary generation; a probe only needs the endpoint to answer)."""
    s = copy.copy(spec)
    s.min_output_tokens = None
    s.timeout_s = min(spec.timeout_s, probe_timeout_s())
    return s


def probe_request(spec: registry.ModelSpec):
    """(kind, send, messages for the token estimate): the ONE minimal request per capability, shared by the monitor
    and the admin "Ping". Each capability goes to its own endpoint: a rerank model is asked to rank two passages on
    the retrieval endpoint, never sent a chat completion (which NVIDIA answers with 404 for a rerank model)."""
    provider = get_provider(spec.provider)
    ps = _probe_spec(spec)
    if spec.has(Capability.EMBEDDING):
        return "embedding", (lambda: provider.embed(ps, ["health check"], input_type="query")), [{"content": "health check"}]
    if spec.has(Capability.SPEECH):
        return "speech", (lambda: provider.speech(ps, "ok")), [{"content": "ok"}]
    if spec.has(Capability.RERANK):
        return "rerank", (lambda: provider.rerank(ps, "health", ["a", "b"])), [{"content": "health a b"}]
    if spec.has(Capability.TRANSLATION) and not spec.has(Capability.CHAT):
        msgs = [{"role": "user", "content": "Translate to French: hello"}]
    else:
        msgs = [{"role": "user", "content": "Reply with: ok"}]
    return "chat", (lambda: provider.chat(ps, msgs, temperature=0.0, max_tokens=PROBE_MAX_TOKENS)), msgs


async def _send(spec: registry.ModelSpec) -> Tuple[Dict[str, Any], Optional[str], List[Dict[str, Any]], str]:
    """-> (raw usage, served model, messages used for the estimate, output text)."""
    kind, send, msgs = probe_request(spec)
    out = await send() or {}
    if kind == "embedding":
        dims = spec.embedding_dims
        vecs = out.get("vectors") or []
        if not vecs or (dims and any(not isinstance(v, list) or len(v) != dims for v in vecs)):
            raise errors.MalformedOutput("embedding probe returned an unexpected vector")
        return out.get("usage") or {}, out.get("served_model"), msgs, ""
    if kind == "speech":
        return {}, None, msgs, ""
    if kind == "rerank":
        return out.get("usage") or {}, None, msgs, ""
    return out.get("usage") or {}, out.get("served_model"), msgs, out.get("text") or ""


async def run_probe(spec: registry.ModelSpec) -> ProbeResult:
    from .gateway import call_usage            # imported here: gateway does not import this module
    t0 = time.monotonic()
    try:
        raw, served, msgs, text = await _send(spec)
    except asyncio.CancelledError:
        raise
    except Exception as e:  # noqa: BLE001 - every failure is classified, none escapes the scheduler
        cat, _definitive = classify(e)
        ra = getattr(e, "retry_after", None)
        reported = getattr(e, "usage", None)
        tokens = call_usage(reported, messages=[], prompt_processed=False)
        return ProbeResult(False, int((time.monotonic() - t0) * 1000), category=cat,
                           http_status=getattr(e, "http_status", None), error=sanitize(cat, e), retry_after=ra,
                           raw_usage=reported or {}, tokens=tokens)
    return ProbeResult(True, int((time.monotonic() - t0) * 1000), raw_usage=raw, served_model=served,
                       tokens=call_usage(raw, messages=msgs, output=text))


# --------------------------------------------------------------------------- #
# State transitions (pure)
# --------------------------------------------------------------------------- #
def transition(prev: Optional[Dict[str, Any]], res: ProbeResult, ts: str, *, threshold: Optional[int] = None,
               recover: Optional[int] = None, slow_ms: Optional[int] = None) -> Dict[str, Any]:
    """The new health record after one probe.

    Success:
      * from UNKNOWN or AVAILABLE/DEGRADED: AVAILABLE, or DEGRADED when the probe took longer than slow_ms;
      * from UNAVAILABLE, RATE_LIMITED, AUTH_ERROR or CONFIGURATION_ERROR: DEGRADED until `recover` consecutive
        successes, then AVAILABLE (a model does not flip back on one lucky answer).
    Failure:
      * HTTP 429, authentication, configuration and 404/410 results are definitive: the status follows at once;
      * a transient failure (timeout, connection, 5xx, overload, malformed output, unsupported probe) makes the
        model DEGRADED, and UNAVAILABLE only after `threshold` consecutive failures.
    """
    threshold = failure_threshold() if threshold is None else threshold
    recover = recover_successes() if recover is None else recover
    slow_ms = degraded_latency_ms() if slow_ms is None else slow_ms
    p = dict(prev or {})
    prev_status = p.get("status", HealthStatus.UNKNOWN)
    p["checks_total"] = int(p.get("checks_total", 0)) + 1
    p["last_checked"] = ts
    p["last_latency_ms"] = res.latency_ms
    p["last_http_status"] = res.http_status if not res.ok else 200
    p["method"] = res.method
    if res.ok:
        p["consecutive_failures"] = 0
        p["consecutive_successes"] = int(p.get("consecutive_successes", 0)) + 1
        p["last_success"] = ts
        p["retry_after_until"] = None
        recovering = bool(p.get("needs_recovery")) or prev_status in RECOVERING_FROM
        if recovering and p["consecutive_successes"] < recover:
            status = HealthStatus.DEGRADED
        elif res.latency_ms > slow_ms:
            status = HealthStatus.DEGRADED
        else:
            status = HealthStatus.AVAILABLE
        p["last_error_category"] = None if status == HealthStatus.AVAILABLE else (
            "recovering" if recovering and p["consecutive_successes"] < recover else "slow_response")
        if recovering and p["consecutive_successes"] < recover:
            p["needs_recovery"] = True
        elif status == HealthStatus.AVAILABLE or p["consecutive_successes"] >= recover:
            p["needs_recovery"] = False
        if status == HealthStatus.AVAILABLE:
            p["last_error"] = ""
    else:
        p["consecutive_failures"] = int(p.get("consecutive_failures", 0)) + 1
        p["consecutive_successes"] = 0
        p["last_failure"] = ts
        p["last_error_category"] = res.category
        p["last_error"] = res.error
        definitive = DEFINITIVE.get(res.category or "")
        if definitive:
            status = definitive
        elif p["consecutive_failures"] >= threshold:
            status = HealthStatus.UNAVAILABLE
        else:
            status = HealthStatus.DEGRADED
        if status in RECOVERING_FROM:
            p["needs_recovery"] = True          # a flaky model must show consecutive successes before AVAILABLE
        p["retry_after_until"] = ((datetime.fromisoformat(ts) + timedelta(seconds=res.retry_after)).isoformat()
                                  if res.retry_after else None)
    if status != prev_status:
        p["status_since"] = ts
        p["previous_status"] = prev_status
    p.setdefault("status_since", ts)
    p["status"] = status
    return p


def next_delay(interval_s: int, rec: Dict[str, Any], rng: random.Random = random) -> float:
    """Seconds until the next check: the interval with +/-10% jitter (no synchronized bursts), exponential backoff
    while a model keeps failing (capped at 5 minutes, never below the interval), and a provider's Retry-After
    as a floor."""
    n = int(rec.get("consecutive_failures", 0))
    base = float(interval_s)
    # a definitive failure (404/410 endpoint missing, rejected credentials, no configuration) will not fix itself in
    # minutes: back off up to an hour instead of re-asking every 5 minutes
    cap = DEFINITIVE_BACKOFF_S if rec.get("last_error_category") in SLOW_RETRY_CATEGORIES else MAX_BACKOFF_S
    if n >= 2:
        base = max(base, min(cap, interval_s * (2 ** (n - 1))))
    delay = base * (1 + rng.uniform(-JITTER, JITTER))
    until = rec.get("retry_after_until")
    if until:
        try:
            wait = (datetime.fromisoformat(until) - datetime.now(timezone.utc)).total_seconds()
            delay = max(delay, wait)
        except ValueError:
            pass
    return max(1.0, delay)


# --------------------------------------------------------------------------- #
# Settings
# --------------------------------------------------------------------------- #
class MonitorError(ValueError):
    """A rejected request (bad model, interval or setting)."""


class AlreadyRunning(Exception):
    """A check for this model is already in flight."""


class ManualRateLimited(Exception):
    def __init__(self, retry_in_s: float):
        super().__init__(f"manual checks are rate limited; try again in {retry_in_s:.0f} s")
        self.retry_in_s = retry_in_s


def monitorable(spec: registry.ModelSpec) -> bool:
    return not spec.retired and not spec.routing_blockers


def resolved_settings(mon: Optional[Dict[str, Any]], cfg_models: Dict[str, Any]) -> Dict[str, Any]:
    """Effective settings: global enable and default interval, and per model enable and interval. A model is
    monitored by default when it is active (not experimental, retired or blocked) and switched on."""
    mon = mon or {}
    default_interval = mon.get("default_interval_s", DEFAULT_INTERVAL_S)
    models: Dict[str, Dict[str, Any]] = {}
    for spec in registry.all_models():
        if not monitorable(spec):
            continue
        own = (mon.get("models") or {}).get(spec.key, {})
        default_on = (not spec.experimental) and cfg_models.get(spec.key, {}).get("enabled", spec.enabled)
        models[spec.key] = {"enabled": bool(own.get("enabled", default_on)),
                            "interval_s": int(own.get("interval_s", default_interval)),
                            "customised": bool(own)}
    return {"enabled": bool(mon.get("enabled", True)), "default_interval_s": int(default_interval), "models": models,
            "scheduler_enabled": mon.get("scheduler_enabled") is True}


async def update_settings(*, global_patch: Optional[Dict[str, Any]] = None, model: Optional[str] = None,
                          model_patch: Optional[Dict[str, Any]] = None, actor: str = "system",
                          expected_version: Optional[int] = None) -> Dict[str, Any]:
    """Validate and store a settings change. Raises MonitorError."""
    cfg = await state_store.load_config()
    if global_patch is not None:
        patch: Dict[str, Any] = {}
        if "enabled" in global_patch:
            patch["enabled"] = bool(global_patch["enabled"])
        if "scheduler_enabled" in global_patch:
            if not isinstance(global_patch["scheduler_enabled"], bool):
                raise MonitorError("scheduler_enabled must be true or false")
            patch["scheduler_enabled"] = global_patch["scheduler_enabled"]
        if "default_interval_s" in global_patch:
            if global_patch["default_interval_s"] not in INTERVALS:
                raise MonitorError(f"interval must be one of {list(INTERVALS)} seconds")
            patch["default_interval_s"] = int(global_patch["default_interval_s"])
        await state_store.set_monitor_settings(patch, actor=actor, expected_version=expected_version)
    if model is not None:
        spec = registry.get_model(model)
        if not spec:
            raise MonitorError("unknown model")
        if not monitorable(spec):
            raise MonitorError("this model is retired or blocked and is not monitored")
        patch = {}
        mp = model_patch or {}
        if "enabled" in mp:
            patch["enabled"] = bool(mp["enabled"])
        if "interval_s" in mp:
            if mp["interval_s"] not in INTERVALS:
                raise MonitorError(f"interval must be one of {list(INTERVALS)} seconds")
            patch["interval_s"] = int(mp["interval_s"])
        current = resolved_settings(cfg.get("monitor"), cfg.get("models", {}))
        after = dict(current["models"])
        after[model] = {**after[model], **patch}
        fast = [k for k, v in after.items() if v["enabled"] and v["interval_s"] == 30]
        if len(fast) > MAX_FAST_MODELS:
            raise MonitorError(f"30-second monitoring is limited to {MAX_FAST_MODELS} models at a time "
                               f"(already: {', '.join(sorted(k for k in fast if k != model))})")
        await state_store.set_monitor_settings(patch, model=model, actor=actor, expected_version=expected_version)
    cfg = await state_store.load_config()
    return resolved_settings(cfg.get("monitor"), cfg.get("models", {}))


# --------------------------------------------------------------------------- #
# Checks and scheduler
# --------------------------------------------------------------------------- #
class Monitor:
    def __init__(self) -> None:
        self._inflight: Set[str] = set()
        self._state_lock = asyncio.Lock()
        self._task: Optional[asyncio.Task] = None
        self._stop: Optional[asyncio.Event] = None
        self._lock_fh = None
        self._provider_sems: Dict[str, asyncio.Semaphore] = {}
        self._global_sem = asyncio.Semaphore(4)
        self._manual_last: Dict[str, float] = {}
        self._manual_times: Deque[float] = deque()
        self._last_prune = 0.0
        self.running = False
        self.active = False                   # this process is the leader and the Auto-Pinger is switched on
        self.lock_held = False
        self.refused_reason: Optional[str] = None
        self.started_at: Optional[str] = None

    # ----- one check (scheduled or manual) ----------------------------------
    async def check_model(self, key: str, source: str = "scheduled") -> Dict[str, Any]:
        spec = registry.get_model(key)
        if not spec or not monitorable(spec):
            raise MonitorError("unknown, retired or blocked model")
        if key in self._inflight:
            raise AlreadyRunning(key)
        self._inflight.add(key)
        try:
            cfg = await state_store.load_config()
            try:
                # the probe's own reservation against the monitor budget; a spent budget pauses, never a call
                reservation = await budget.reserve(MONITOR_TASK, PROBE_RESERVE_TOKENS, timeout_s=probe_timeout_s(),
                                                   default=default_daily_tokens())
            except errors.BudgetExceeded:
                return await self._record_skip(spec, source)
            res = await run_probe(spec)
            ts = utc_now()
            total = int((res.tokens or {}).get("total") or 0)
            await usage.record(task=MONITOR_TASK, provider=spec.provider, model=spec.key, success=res.ok,
                               latency_ms=res.latency_ms, error_code=res.category, usage=res.raw_usage,
                               tokens=res.tokens, http_status=res.http_status if not res.ok else 200,
                               served_model=res.served_model, reservation=reservation)
            async with self._state_lock:
                state = await state_store.load_monitor_state()
                models = state.setdefault("models", {})
                rec = transition(models.get(spec.key), res, ts)
                mon = resolved_settings(cfg.get("monitor"), cfg.get("models", {}))
                interval = mon["models"].get(spec.key, {}).get("interval_s", DEFAULT_INTERVAL_S)
                rec["next_due_ts"] = time.time() + next_delay(interval, rec)
                rec["tokens_last"] = {"total": total, "estimated": bool((res.tokens or {}).get("estimated"))}
                models[spec.key] = rec
                await state_store.save_monitor_records({spec.key: rec})     # this model only: no lost updates
            await state_store.append_health({
                "ts": ts, "model": spec.key, "provider": spec.provider, "status": rec["status"], "ok": res.ok,
                "latency_ms": res.latency_ms, "http_status": rec["last_http_status"], "error_category": res.category,
                "error": res.error, "consecutive_failures": rec["consecutive_failures"], "method": res.method,
                "tokens_total": total, "tokens_estimated": bool((res.tokens or {}).get("estimated")),
                "source": source})
            return rec
        finally:
            self._inflight.discard(key)

    async def _record_skip(self, spec: registry.ModelSpec, source: str) -> Dict[str, Any]:
        """Budget spent: no provider call, no status change, one history line saying why."""
        ts = utc_now()
        async with self._state_lock:
            state = await state_store.load_monitor_state()
            rec = dict(state.setdefault("models", {}).get(spec.key) or {"status": HealthStatus.UNKNOWN})
            rec["paused_reason"] = "monitoring token budget used up for today (resets 00:00 UTC)"
            rec["next_due_ts"] = time.time() + 300
            state["models"][spec.key] = rec
            await state_store.save_monitor_records({spec.key: rec})
        await state_store.append_health({"ts": ts, "model": spec.key, "provider": spec.provider,
                                         "status": rec.get("status"), "ok": None, "skipped": "budget_exhausted",
                                         "source": source, "method": "none", "tokens_total": 0})
        return rec

    # ----- manual -----------------------------------------------------------
    def _check_manual_allowed(self, key: str) -> None:
        now = time.monotonic()
        while self._manual_times and now - self._manual_times[0] > 60:
            self._manual_times.popleft()
        last = self._manual_last.get(key)
        if last is not None and now - last < 5:
            raise ManualRateLimited(5 - (now - last))
        if len(self._manual_times) >= 20:
            raise ManualRateLimited(60 - (now - self._manual_times[0]))
        self._manual_last[key] = now
        self._manual_times.append(now)

    async def manual_check(self, key: str) -> Dict[str, Any]:
        """The admin's "Check now": runs through the backend, rate limited (5 s per model, 20 per minute)."""
        if not registry.get_model(key):
            raise MonitorError("unknown model")
        self._check_manual_allowed(key)
        return await self.check_model(key, source="manual")

    # ----- scheduler --------------------------------------------------------
    def _acquire_file_lock(self) -> bool:
        try:
            import fcntl
        except ImportError:                       # Windows: no cross-process lock; single process only
            self.lock_held = True
            return True
        try:
            fh = open(state_store.monitor_lock_path(), "a+")
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            self.lock_held = False
            return False
        self._lock_fh = fh
        self.lock_held = True
        return True

    def _release_file_lock(self) -> None:
        if self._lock_fh is not None:
            try:
                self._lock_fh.close()
            except OSError:
                pass
        self._lock_fh = None
        self.lock_held = False

    async def _scheduled(self, key: str, provider: str) -> None:
        sem = self._provider_sems.setdefault(provider, asyncio.Semaphore(2))
        async with self._global_sem, sem:
            try:
                await self.check_model(key, "scheduled")
            except (AlreadyRunning, MonitorError):
                pass
            except Exception as e:  # noqa: BLE001 - one model's failure never stops the loop
                log.warning("model health check crashed: model=%s error=%s", key, type(e).__name__)

    async def tick(self) -> List[str]:
        """One scheduling pass: start a check for every model that is due. Returns the keys started."""
        cfg = await state_store.load_config()
        mon = resolved_settings(cfg.get("monitor"), cfg.get("models", {}))
        if not mon["enabled"]:
            return []
        started: List[str] = []
        now = time.time()
        dirty: Dict[str, Dict[str, Any]] = {}
        async with self._state_lock:
            state = await state_store.load_monitor_state()
            models = state.setdefault("models", {})
            for key, s in mon["models"].items():
                if not s["enabled"] or key in self._inflight:
                    continue
                rec = models.setdefault(key, {"status": HealthStatus.UNKNOWN})
                due = rec.get("next_due_ts")
                if due is None:
                    # first sight (or first start): spread the first checks over one interval instead of a burst
                    rec["next_due_ts"] = now + random.uniform(0, min(s["interval_s"], 30))
                    dirty[key] = rec
                elif now >= due:
                    started.append(key)
            if dirty:
                await state_store.save_monitor_records(dirty)              # only the records this pass changed
        for key in started:
            asyncio.create_task(self._scheduled(key, registry.get_model(key).provider))
        if time.monotonic() - self._last_prune > 3600:
            self._last_prune = time.monotonic()
            cutoff = (datetime.now(timezone.utc) - timedelta(days=retention_days())).isoformat()
            await state_store.prune_health(keep_per_model(), cutoff)
            await state_store.prune_monitor_usage(cutoff)
        return started

    async def run(self, tick_s: float = 5.0) -> None:
        self._stop = asyncio.Event()
        self.running = True
        self.started_at = utc_now()
        try:
            while not self._stop.is_set():
                wait = tick_s
                try:
                    if not await self._switched_on():
                        # the Auto-Pinger is off: probe nothing, hold no lease, re-read the switch now and then
                        self.active = False
                        await self._give_up_lease()
                        wait = max(tick_s, IDLE_TICK_S)
                    elif await self._hold_lease():
                        self.active = True
                        await self.tick()
                    else:
                        self.active = False             # another instance is the leader
                except Exception as e:  # noqa: BLE001
                    self.active = False
                    log.warning("model health scheduler pass failed: %s", type(e).__name__)
                try:
                    await asyncio.wait_for(self._stop.wait(), timeout=wait)
                except asyncio.TimeoutError:
                    pass
        finally:
            self.running = False
            self.active = False

    async def _switched_on(self) -> bool:
        if scheduler_policy() == "on":
            return True
        cfg = await state_store.load_config()
        if cfg.get("_stale"):
            return False                            # never act on a stale copy of the switch during an outage
        return scheduler_enabled(cfg.get("monitor"))

    async def _give_up_lease(self) -> None:
        if state_backend.mode() == "database" and self.lock_held:
            try:
                await (await state_backend.ensure()).lease_release(SCHEDULER_LEASE, state_backend.instance_id())
            except Exception:  # noqa: BLE001 - the lease then expires after its TTL
                pass
        if state_backend.mode() == "database":
            self.lock_held = False

    def start(self) -> bool:
        """Start the scheduler loop in this process. Returns whether it started.

        Environment "on": as before (local mode takes the file lock). Environment unset ("admin"): database mode
        only; the loop starts but probes nothing until an admin switches the Auto-Pinger on, and only the holder of
        the PostgreSQL lease probes. Environment "off": never."""
        policy = scheduler_policy()
        if policy == "off":
            self.refused_reason = "AI_MONITOR_SCHEDULER is set to off on this server"
            return False
        if policy == "admin" and state_backend.mode() != "database":
            return False
        topo = deployment.assess()
        if not topo["scheduler_allowed"]:
            self.refused_reason = topo["scheduler_refusal"]
            # an error only when the environment asked for the scheduler; with the admin switch (default off) the
            # refusal is reported in GET /admin/ai/monitor and logged once at info level
            (log.error if policy == "on" else log.info)(
                "AI model monitor scheduler NOT started: %s (docs/ai/MONITORING.md)", self.refused_reason)
            return False
        self.refused_reason = None
        if self._task is not None and not self._task.done():
            return True
        if state_backend.mode() == "unavailable":
            self.refused_reason = "AI operational state unavailable"
            log.error("AI model monitor scheduler NOT started: the AI state database is unavailable")
            return False
        if state_backend.mode() == "local" and not self._acquire_file_lock():
            log.warning("AI model monitor not started: another process holds the scheduler lock")
            return False
        self._task = asyncio.create_task(self.run())
        log.info("AI model monitor scheduler started")
        return True

    async def stop(self) -> None:
        if self._stop is not None:
            self._stop.set()
        if self._task is not None:
            try:
                await asyncio.wait_for(self._task, timeout=10)
            except (asyncio.TimeoutError, Exception):  # noqa: BLE001
                self._task.cancel()
        self._task = None
        if state_backend.mode() == "database" and self.lock_held:
            try:
                await (await state_backend.ensure()).lease_release(SCHEDULER_LEASE, state_backend.instance_id())
            except Exception:  # noqa: BLE001 - the lease then simply expires after its TTL
                pass
            self.lock_held = False
        self._release_file_lock()

    async def _hold_lease(self) -> bool:
        """Database mode: only the holder of the 'monitor-scheduler' lease probes (a real cross-instance lock with a
        60 s expiry: a crashed holder loses it, another instance takes over). Local mode: the file lock decides."""
        if state_backend.mode() != "database":
            return True
        try:
            db = await state_backend.ensure()
            self.lock_held = await db.lease_acquire(SCHEDULER_LEASE, state_backend.instance_id(), LEASE_TTL_S)
        except state_backend.StateUnavailable:
            self.lock_held = False
        return self.lock_held

    def scheduler_view(self) -> Dict[str, Any]:
        return {"requested_by_environment": scheduler_requested(), "policy": scheduler_policy(),
                "loop_running": self.running, "active": self.active,
                "running": self.running and self.active, "lock_held": self.lock_held,
                "this_instance": state_backend.instance_id(),
                "started_at": self.started_at, "refused_reason": self.refused_reason, "in_flight": sorted(self._inflight),
                "deployment": deployment.assess(),
                "state_backend": state_backend.mode(),
                "scope": ("one scheduler across instances (database lease)" if state_backend.mode() == "database" else
                          "this instance only: exactly one instance may run the scheduler (docs/ai/MONITORING.md)")}


monitor = Monitor()


async def overview() -> Dict[str, Any]:
    """Everything the admin panel shows: settings, scheduler, and one row per monitored model."""
    cfg = await state_store.load_config()
    mon = resolved_settings(cfg.get("monitor"), cfg.get("models", {}))
    state = (await state_store.load_monitor_state()).get("models", {})
    rows = []
    for spec in registry.all_models():
        if not monitorable(spec):
            continue
        s = mon["models"][spec.key]
        r = state.get(spec.key, {})
        rows.append({
            "model": spec.key, "display_name": spec.display_name, "provider": spec.provider, "model_id": spec.model_id,
            "lifecycle": spec.lifecycle, "monitoring_enabled": s["enabled"], "interval_s": s["interval_s"],
            "status": r.get("status", HealthStatus.UNKNOWN), "status_since": r.get("status_since"),
            "last_checked": r.get("last_checked"), "last_success": r.get("last_success"),
            "last_failure": r.get("last_failure"), "latency_ms": r.get("last_latency_ms"),
            "http_status": r.get("last_http_status"), "consecutive_failures": r.get("consecutive_failures", 0),
            "error_category": r.get("last_error_category"), "error": r.get("last_error", ""),
            "method": r.get("method"), "checks_total": r.get("checks_total", 0), "paused_reason": r.get("paused_reason"),
            "next_check_in_s": (max(0, round(r["next_due_ts"] - time.time())) if r.get("next_due_ts") and s["enabled"]
                                and mon["enabled"] else None),
            "checking": spec.key in monitor._inflight})
    sched = monitor.scheduler_view()
    sched["enabled"] = scheduler_enabled(cfg.get("monitor"))
    sched["leader"] = None
    if state_backend.mode() == "database":
        try:
            lease = await (await state_backend.ensure()).lease_get(SCHEDULER_LEASE)
        except state_backend.StateUnavailable:
            lease = None
        try:
            if lease and lease.get("now") and datetime.fromisoformat(str(lease["expires_at"])) < \
                    datetime.fromisoformat(str(lease["now"])):
                lease = None                        # expired: nobody leads right now
        except (KeyError, ValueError, TypeError):
            pass
        if lease:
            sched["leader"] = {"holder": lease.get("holder"), "expires_at": lease.get("expires_at"),
                               "is_this_instance": lease.get("holder") == state_backend.instance_id()}
    sched["explanation"] = scheduler_explanation(sched, mon)
    return {"settings": {"enabled": mon["enabled"], "default_interval_s": mon["default_interval_s"],
                         "scheduler_enabled": mon["scheduler_enabled"], "scheduler_policy": scheduler_policy(),
                         "intervals": list(INTERVALS), "max_fast_models": MAX_FAST_MODELS},
            "scheduler": sched, "statuses": list(ALL_STATUSES),
            "retention": {"days": retention_days(), "keep_per_model": keep_per_model()},
            "token_budget": {"task": MONITOR_TASK, "default_daily_tokens": default_daily_tokens()},
            "models": rows}


def scheduler_explanation(sched: Dict[str, Any], mon: Dict[str, Any]) -> str:
    """One sentence: why automatic checks are or are not happening (no guessing about other instances)."""
    policy = sched.get("policy")
    leader = sched.get("leader") or {}
    if policy == "off":
        return "Automatic checks are disabled by the server setting AI_MONITOR_SCHEDULER=0; only manual checks run."
    if not sched.get("enabled"):
        return ("Automatic checks are off (the default). Switch the Auto-Pinger on to let one server instance check "
                "the monitored models on their intervals." if policy == "admin" else
                "Automatic checks are off.")
    if sched.get("refused_reason"):
        return f"Automatic checks cannot run on this deployment: {sched['refused_reason']}."
    if not mon.get("enabled"):
        return "The Auto-Pinger is on, but all checks are paused (Pause all checks)."
    if sched.get("active"):
        return "Automatic checks are running on this instance (it holds the scheduler lease)."
    if leader.get("holder") and not leader.get("is_this_instance"):
        return f"Automatic checks are running on another instance ({leader['holder']}); this one is on standby."
    if not sched.get("loop_running"):
        return ("The Auto-Pinger is switched on, but the scheduler loop is not running on this instance (it starts "
                "with the server in database mode; restart the service if it stays like this).")
    return "The Auto-Pinger is switched on; the scheduler takes the lease within a few seconds."


def start_background() -> bool:
    return monitor.start()


async def stop_background() -> None:
    await monitor.stop()
