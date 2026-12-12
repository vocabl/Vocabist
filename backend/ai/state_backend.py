"""Durable AI operational state (H-1): backend selection and the PostgreSQL adapter.

Production (Supabase, migration 029) is the authoritative store for AI settings, the usage log, the daily budget
ledger, model runtime state and the circuit breaker, the model-health monitor's state and history, and scheduler
leases. Every operation is one call to a SECURITY DEFINER function (one transaction); see
backend/migrations/proposed/029_ai_operational_state.sql and docs/ai/DURABLE_OPERATIONAL_STATE_DESIGN.md.

Modes (`mode()`):
  "database"    PostgreSQL through the repository (`repo.ai_state_rpc`). Production.
  "local"       the file and in-process implementation in ai/state_store.py and ai/budget.py: tests and local
                development only.
  "unavailable" the deployment needs the database but it cannot be used (no PostgreSQL repository, migration 029
                missing, or AI_STATE_BACKEND=file on a production host). AI operations raise StateUnavailable;
                nothing is written to files, and non-AI features keep working.

Selection (`configure(repo)`): AI_STATE_BACKEND=auto (default) | database | file. "auto" picks the database when
the repository supports it; on a production host (Render sets RENDER, Cloud Run sets K_SERVICE) without it the
mode is "unavailable", never "local".

A database error never switches a running process to files: an outage raises StateUnavailable (HTTP 503 on admin
routes, AI calls refused). Short read caches live in the callers (settings 5 s, breaker 5 s); budget decisions are
never cached.
"""
from __future__ import annotations

import asyncio
import logging
import os
import re
import socket
import time
from datetime import date, datetime
from typing import Any, Awaitable, Callable, Dict, List, Optional, Protocol

log = logging.getLogger("vocabist.ai.state")

SCHEMA_VERSION = 29
RPC_TIMEOUT_S = 10.0
REPROBE_S = 30.0


class StateUnavailable(Exception):
    """The durable AI state store cannot be used. Fail closed: no AI call, no file fallback."""
    code = "ai_state_unavailable"

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


class StateConflict(Exception):
    """A compare-and-swap write lost (the setting changed since it was read) or an id was reused."""
    code = "ai_state_conflict"


class StateInvalid(ValueError):
    """The database refused the input (validation in the SQL function)."""
    code = "ai_state_invalid"


def classify(e: BaseException) -> BaseException:
    """Map a PostgREST / database error onto the three AI state errors. Messages never carry connection details."""
    code = str(getattr(e, "code", "") or "")
    text = str(getattr(e, "message", "") or e)
    if code == "VS409" or "VOCABIST_SETTING_CONFLICT" in text or "VOCABIST_RESERVATION_CONFLICT" in text:
        return StateConflict(_clip(text))
    if code == "22023" or "VOCABIST_AI_STATE_INVALID" in text:
        return StateInvalid(_clip(text))
    if code in ("PGRST202", "PGRST205", "42883", "42P01") or ("ai_" in text and "not find" in text):
        return StateUnavailable("migration 029 (AI operational state) is not applied")
    return StateUnavailable(f"AI state database error ({type(e).__name__})")


# The same pattern as ai__looks_secret in migration 029: text the database would refuse as credential-like.
_SECRET_RE = re.compile(r"(nvapi-|sk-[a-z0-9]{10}|bearer [a-z0-9._-]{8}|eyj[a-z0-9_-]{10,}\.|postgres(ql)?://|service_role)",
                        re.IGNORECASE)


def looks_secret(text: Any) -> bool:
    return bool(text) and bool(_SECRET_RE.search(str(text)))


def redact(text: Optional[str]) -> Optional[str]:
    """Free text from a provider (an error message) before it is stored: a credential-like value is replaced, so the
    database never receives it and never refuses the whole write because of it."""
    if text is None:
        return None
    return "[redacted: credential-like text]" if looks_secret(text) else text


def _clip(text: str) -> str:
    text = re.sub(r"\s+", " ", text)
    m = re.search(r"VOCABIST_[A-Z_]+:?[^\n]*", text)
    return (m.group(0) if m else text)[:200]


def instance_id() -> str:
    host = re.sub(r"[^A-Za-z0-9_.-]", "-", socket.gethostname() or "host")[:48]
    return f"{host}-{os.getpid()}"


# --------------------------------------------------------------------------- #
# Interfaces (implemented by PostgresBackend; the local mode keeps the same contract in state_store / budget)
# --------------------------------------------------------------------------- #
class SettingsStore(Protocol):
    async def settings_list(self, prefix: str = "") -> List[Dict[str, Any]]: ...
    async def setting_put(self, key: str, value: Dict[str, Any], expected_version: int, actor: str,
                          reason: Optional[str] = None) -> int: ...
    async def setting_delete(self, key: str, expected_version: int, actor: str, reason: Optional[str] = None) -> int: ...
    async def settings_audit(self, key: Optional[str] = None, limit: int = 100) -> List[Dict[str, Any]]: ...


class BudgetLedger(Protocol):
    async def budget_reserve(self, rid: str, task: str, tokens: int, fallback_limit: Optional[int],
                             fallback_source: Optional[str], ttl_s: int, request_id: str,
                             day: Optional[str] = None) -> Dict[str, Any]: ...
    async def budget_finalize(self, rid: str, outcome: str, actual: Optional[int], estimated: Optional[bool],
                              event: Optional[Dict[str, Any]]) -> Dict[str, Any]: ...
    async def budget_expire(self, limit: int = 500) -> int: ...
    async def budget_status(self, day: Optional[str] = None) -> List[Dict[str, Any]]: ...


class UsageStore(Protocol):
    async def usage_record(self, event: Dict[str, Any]) -> bool: ...
    async def usage_summary(self, scope: str, since: datetime) -> List[Dict[str, Any]]: ...
    async def usage_recent(self, scope: str, since: datetime, limit: int) -> List[Dict[str, Any]]: ...
    async def usage_forget_user(self, user_id: str) -> int: ...
    async def usage_prune(self, app_days: int, monitor_days: int) -> int: ...


class ModelRuntimeStore(Protocol):
    async def model_record(self, model: str, success: bool, latency_ms: int, error: Optional[str],
                           error_code: Optional[str], counts_toward_circuit: bool, threshold: int) -> Dict[str, Any]: ...
    async def circuit_try_probe(self, model: str, holder: str, cooldown_s: int) -> bool: ...
    async def model_runtime_list(self) -> List[Dict[str, Any]]: ...
    async def circuit_reset(self, model: Optional[str] = None) -> int: ...


class MonitorStore(Protocol):
    async def monitor_state_list(self) -> Dict[str, Dict[str, Any]]: ...
    async def monitor_state_save(self, records: Dict[str, Dict[str, Any]]) -> int: ...
    async def monitor_history_add(self, row: Dict[str, Any]) -> None: ...
    async def monitor_history_list(self, model: Optional[str], limit: int) -> List[Dict[str, Any]]: ...
    async def monitor_prune(self, days: int, keep_per_model: int) -> int: ...


class LeaseStore(Protocol):
    async def lease_acquire(self, name: str, holder: str, ttl_s: int) -> bool: ...
    async def lease_release(self, name: str, holder: str) -> bool: ...
    async def lease_get(self, name: str) -> Optional[Dict[str, Any]]: ...


# --------------------------------------------------------------------------- #
# PostgreSQL
# --------------------------------------------------------------------------- #
def _iso(v: Any) -> Any:
    return v.isoformat() if isinstance(v, (datetime, date)) else v


def _strip(row: Dict[str, Any]) -> Dict[str, Any]:
    return {(k[2:] if k.startswith("o_") else k): _iso(v) for k, v in row.items()}


class PostgresBackend:
    """Migration 029's functions through an async `rpc(fn, args) -> data` (PostgREST via supabase-py in
    production; psycopg in the PostgreSQL tests). Argument names are the SQL parameter names."""
    name = "database"

    def __init__(self, rpc: Callable[[str, Dict[str, Any]], Awaitable[Any]], timeout_s: float = RPC_TIMEOUT_S):
        self._rpc = rpc
        self.timeout_s = timeout_s
        self.calls = 0
        self.call_ms_total = 0.0

    async def call(self, fn: str, **args: Any) -> Any:
        t0 = time.monotonic()
        try:
            return await asyncio.wait_for(self._rpc(fn, {k: _iso(v) for k, v in args.items()}), timeout=self.timeout_s)
        except (StateUnavailable, StateConflict, StateInvalid):
            raise
        except asyncio.TimeoutError:
            raise StateUnavailable(f"AI state database did not answer within {self.timeout_s:.0f} s")
        except asyncio.CancelledError:
            raise
        except Exception as e:  # noqa: BLE001 - every database error becomes one of the three state errors
            raise classify(e) from None
        finally:
            self.calls += 1
            self.call_ms_total += (time.monotonic() - t0) * 1000

    async def _rows(self, fn: str, **args: Any) -> List[Dict[str, Any]]:
        data = await self.call(fn, **args)
        if data is None:
            return []
        if isinstance(data, dict):
            data = [data]
        return [_strip(r) if isinstance(r, dict) else r for r in data]

    async def _scalar(self, fn: str, **args: Any) -> Any:
        data = await self.call(fn, **args)
        if isinstance(data, list):
            data = data[0] if data else None
        if isinstance(data, dict) and len(data) == 1:
            data = next(iter(data.values()))
        return data

    # ----- probe
    async def probe(self) -> Dict[str, Any]:
        rows = await self._rows("ai_state_probe")
        if not rows or int(rows[0].get("schema_version") or 0) < SCHEMA_VERSION:
            raise StateUnavailable("migration 029 (AI operational state) is not applied")
        return rows[0]

    # ----- settings
    async def settings_list(self, prefix: str = "") -> List[Dict[str, Any]]:
        return await self._rows("ai_settings_list", p_prefix=prefix)

    async def setting_put(self, key, value, expected_version, actor, reason=None) -> int:
        rows = await self._rows("ai_setting_put", p_key=key, p_value=value, p_expected_version=int(expected_version),
                                p_actor=actor, p_reason=reason)
        return int(rows[0]["version"])

    async def setting_delete(self, key, expected_version, actor, reason=None) -> int:
        return int(await self._scalar("ai_setting_delete", p_key=key, p_expected_version=int(expected_version),
                                      p_actor=actor, p_reason=reason) or 0)

    async def settings_audit(self, key=None, limit=100) -> List[Dict[str, Any]]:
        return await self._rows("ai_settings_audit_list", p_key=key, p_limit=int(limit))

    # ----- ledger
    async def budget_reserve(self, rid, task, tokens, fallback_limit, fallback_source, ttl_s, request_id, day=None):
        rows = await self._rows("ai_budget_reserve", p_id=rid, p_task=task, p_tokens=int(tokens),
                                p_fallback_limit=fallback_limit, p_fallback_source=fallback_source,
                                p_ttl_s=int(ttl_s), p_request_id=request_id, p_day=day)
        return rows[0]

    async def budget_finalize(self, rid, outcome, actual, estimated, event):
        rows = await self._rows("ai_budget_finalize", p_id=rid, p_outcome=outcome, p_actual=actual,
                                p_estimated=estimated, p_event=event)
        return rows[0] if rows else {}

    async def budget_expire(self, limit: int = 500) -> int:
        return int(await self._scalar("ai_budget_expire", p_limit=int(limit)) or 0)

    async def budget_status(self, day=None) -> List[Dict[str, Any]]:
        return await self._rows("ai_budget_status", p_day=day)

    # ----- usage
    async def usage_record(self, event) -> bool:
        return bool(await self._scalar("ai_usage_record", p_event=event))

    async def usage_summary(self, scope, since) -> List[Dict[str, Any]]:
        return await self._rows("ai_usage_summary", p_scope=scope, p_since=since)

    async def usage_recent(self, scope, since, limit) -> List[Dict[str, Any]]:
        data = await self.call("ai_usage_recent", p_scope=scope, p_since=since, p_limit=int(limit)) or []
        out = []
        for r in data:
            if isinstance(r, dict) and "ai_usage_recent" in r and len(r) == 1:
                r = r["ai_usage_recent"]
            if isinstance(r, dict):
                out.append(r)
        return out

    async def usage_forget_user(self, user_id) -> int:
        return int(await self._scalar("ai_usage_forget_user", p_user_id=user_id) or 0)

    async def usage_prune(self, app_days, monitor_days) -> int:
        return int(await self._scalar("ai_usage_prune", p_app_days=int(app_days), p_monitor_days=int(monitor_days)) or 0)

    # ----- model runtime and circuit breaker
    async def model_record(self, model, success, latency_ms, error, error_code, counts_toward_circuit, threshold):
        rows = await self._rows("ai_model_record", p_model=model, p_success=bool(success),
                                p_latency_ms=int(latency_ms or 0), p_error=error, p_error_code=error_code,
                                p_counts_toward_circuit=bool(counts_toward_circuit), p_threshold=int(threshold))
        return rows[0] if rows else {}

    async def circuit_try_probe(self, model, holder, cooldown_s) -> bool:
        return bool(await self._scalar("ai_circuit_try_probe", p_model=model, p_holder=holder,
                                       p_cooldown_s=max(1, int(cooldown_s))))

    async def model_runtime_list(self) -> List[Dict[str, Any]]:
        return await self._rows("ai_model_runtime_list")

    async def circuit_reset(self, model=None) -> int:
        return int(await self._scalar("ai_circuit_reset", p_model=model) or 0)

    # ----- monitor
    async def monitor_state_list(self) -> Dict[str, Dict[str, Any]]:
        return {r["model"]: r["record"] for r in await self._rows("ai_monitor_state_list")}

    async def monitor_state_save(self, records) -> int:
        if not records:
            return 0
        return int(await self._scalar("ai_monitor_state_save", p_records=records) or 0)

    async def monitor_history_add(self, row) -> None:
        await self.call("ai_monitor_history_add", p_row=row)

    async def monitor_history_list(self, model, limit) -> List[Dict[str, Any]]:
        data = await self.call("ai_monitor_history_list", p_model=model, p_limit=int(limit)) or []
        out = []
        for r in data:
            if isinstance(r, dict) and "ai_monitor_history_list" in r and len(r) == 1:
                r = r["ai_monitor_history_list"]
            if isinstance(r, dict):
                out.append(r)
        return out

    async def monitor_prune(self, days, keep_per_model) -> int:
        return int(await self._scalar("ai_monitor_prune", p_days=int(days), p_keep_per_model=int(keep_per_model)) or 0)

    # ----- leases
    async def lease_acquire(self, name, holder, ttl_s) -> bool:
        return bool(await self._scalar("ai_lease_acquire", p_name=name, p_holder=holder, p_ttl_s=int(ttl_s)))

    async def lease_release(self, name, holder) -> bool:
        return bool(await self._scalar("ai_lease_release", p_name=name, p_holder=holder))

    async def lease_get(self, name) -> Optional[Dict[str, Any]]:
        rows = await self._rows("ai_lease_get", p_name=name)
        return rows[0] if rows else None


# --------------------------------------------------------------------------- #
# Selection
# --------------------------------------------------------------------------- #
_S: Dict[str, Any] = {"mode": "local", "backend": None, "reason": "", "verified": False, "checked": 0.0}


def production_host() -> bool:
    return bool(os.environ.get("RENDER") or os.environ.get("K_SERVICE"))


def configure(repo: Any = None, *, backend: Optional[PostgresBackend] = None) -> str:
    """Choose the mode for this process. Called from the API lifespan with the repository; tests pass `backend`."""
    want = (os.environ.get("AI_STATE_BACKEND") or "auto").strip().lower()
    if backend is None and repo is not None and hasattr(repo, "ai_state_rpc"):
        backend = PostgresBackend(repo.ai_state_rpc)
    _S.update({"backend": None, "verified": False, "checked": 0.0, "reason": ""})
    if want not in ("auto", "database", "file"):
        _S.update({"mode": "unavailable", "reason": f"AI_STATE_BACKEND={want!r} is not one of auto, database, file"})
    elif want == "file":
        if production_host():
            _S.update({"mode": "unavailable", "reason": "AI_STATE_BACKEND=file is refused on a production host"})
        else:
            _S.update({"mode": "local"})
    elif backend is not None:
        _S.update({"mode": "database", "backend": backend})
    elif want == "database" or production_host():
        _S.update({"mode": "unavailable",
                   "reason": "no PostgreSQL repository for the AI state (DB_BACKEND=supabase is required)"})
    else:
        _S.update({"mode": "local"})
    if _S["mode"] == "unavailable":
        log.error("AI operational state unavailable: %s. AI features are refused until this is fixed.", _S["reason"])
    return _S["mode"]


def reset() -> None:
    """Back to the local mode (tests)."""
    _S.update({"mode": "local", "backend": None, "reason": "", "verified": False, "checked": 0.0})


def mode() -> str:
    return _S["mode"]


def database() -> Optional[PostgresBackend]:
    """The PostgreSQL backend, or None in local mode. Raises StateUnavailable when the mode is unavailable."""
    if _S["mode"] == "database":
        return _S["backend"]
    if _S["mode"] == "unavailable":
        raise StateUnavailable(_S["reason"])
    return None


async def ensure() -> Optional[PostgresBackend]:
    """database(), with the schema probed once (and re-probed every 30 s after a failure)."""
    db = database()
    if db is None or _S["verified"]:
        return db
    now = time.monotonic()
    if _S["reason"] and now - _S["checked"] < REPROBE_S:
        raise StateUnavailable(_S["reason"])
    _S["checked"] = now
    try:
        await db.probe()
    except StateUnavailable as e:
        _S["reason"] = e.reason
        raise
    _S.update({"verified": True, "reason": ""})
    return db


async def startup_probe() -> Dict[str, Any]:
    try:
        await ensure()
    except StateUnavailable as e:
        log.error("AI operational state unavailable at startup: %s", e.reason)
    return info()


async def ready() -> bool:
    if _S["mode"] == "local":
        return True
    try:
        await ensure()
        return True
    except StateUnavailable:
        return False


def info() -> Dict[str, Any]:
    db = _S["backend"]
    avg = round(db.call_ms_total / db.calls, 1) if db is not None and db.calls else None
    return {"mode": _S["mode"], "durable": _S["mode"] == "database", "verified": bool(_S["verified"]),
            "reason": _S["reason"] or None, "rpc_calls": db.calls if db is not None else 0, "rpc_avg_ms": avg}
