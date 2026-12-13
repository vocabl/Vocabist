"""AI platform operational state: one facade, two implementations.

* Database mode (production; ai/state_backend.py, migration 029): settings, usage, model runtime, monitor state and
  history in PostgreSQL. Settings are read through a 5 s cache; on a database outage the last good settings are
  served for at most 10 minutes (marked "_stale") and every write fails with StateUnavailable. Nothing is ever
  written to the files below in this mode, and a code default never overwrites a saved setting.
* Local mode (tests and local development only; refused on Render and Cloud Run): the original files

    <VOCABIST_AI_STATE_DIR>/
        config.json          model toggles + runtime status + routing, budget and monitor settings (+ "_meta" versions)
        settings_audit.jsonl one line per settings change
        usage.jsonl          application usage events; usage_monitor.jsonl: model-health probes
        monitor_state.json, health.jsonl, monitor.lock
        jobs/<job_id>.json   embedding-job fallback (local only)

Every settings write is a compare-and-swap on a per-key version and is audited, in both modes. The audit actor is
the authenticated admin id passed by the admin routes, never a value from a request body.
"""
from __future__ import annotations

import os
import json
import asyncio
import copy
import logging
import time
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, List, Optional, Tuple

from . import state_backend as _sb
from .state_backend import StateConflict, StateInvalid, StateUnavailable  # noqa: F401  (re-exported for callers)

_DEFAULT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "state")
_DIR = _JOBS_DIR = _CONFIG_PATH = _USAGE_PATH = _MONITOR_USAGE_PATH = ""
# usage events of the model-health monitor (ai/monitor.py) live in their own file: at 60 s per model they would
# otherwise be most of usage.jsonl and push application traffic out of every bounded read
MONITOR_TASK = "model_health_check"


def configure(base_dir: Optional[str] = None) -> str:
    """Point the store at a directory (default: $VOCABIST_AI_STATE_DIR or ai/state).

    The files are mutable runtime data and are not tracked in Git; see
    state/config.example.json for the shape of config.json.
    """
    global _DIR, _JOBS_DIR, _CONFIG_PATH, _USAGE_PATH, _MONITOR_USAGE_PATH
    _DIR = base_dir or os.environ.get("VOCABIST_AI_STATE_DIR") or _DEFAULT_DIR
    _JOBS_DIR = os.path.join(_DIR, "jobs")
    _CONFIG_PATH = os.path.join(_DIR, "config.json")
    _USAGE_PATH = os.path.join(_DIR, "usage.jsonl")
    _MONITOR_USAGE_PATH = os.path.join(_DIR, "usage_monitor.jsonl")
    os.makedirs(_JOBS_DIR, exist_ok=True)
    return _DIR


configure()

_lock = asyncio.Lock()


def _read_json(path: str, default: Any) -> Any:
    if not os.path.exists(path):
        return default
    try:
        with open(path, "r") as f:
            return json.load(f)
    except Exception:
        return default


def _write_json(path: str, data: Any) -> None:
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(data, f, default=str)
    os.replace(tmp, path)


# ----------------------------- config ------------------------------------- #
async def _file_load_config() -> Dict[str, Any]:
    async with _lock:
        return _read_json_strict(_CONFIG_PATH)


async def _file_save_config(cfg: Dict[str, Any]) -> None:
    async with _lock:
        _write_json(_CONFIG_PATH, cfg)


async def _file_update_model_state(model_key: str, patch: Dict[str, Any]) -> Dict[str, Any]:
    async with _lock:
        cfg = _read_json_strict(_CONFIG_PATH)
        models = cfg.setdefault("models", {})
        cur = models.setdefault(model_key, {})
        cur.update(patch)
        _write_json(_CONFIG_PATH, cfg)
        return cur




# ----------------------------- model health monitor ------------------------ #
async def _file_get_monitor_settings() -> Dict[str, Any]:
    async with _lock:
        return dict(_read_json(_CONFIG_PATH, {}).get("monitor") or {})



def monitor_state_path() -> str:
    return os.path.join(_DIR, "monitor_state.json")


def monitor_lock_path() -> str:
    return os.path.join(_DIR, "monitor.lock")


def _health_path() -> str:
    return os.path.join(_DIR, "health.jsonl")


async def _file_load_monitor_state() -> Dict[str, Any]:
    async with _lock:
        return _read_json(monitor_state_path(), {})


async def _file_save_monitor_state(state: Dict[str, Any]) -> None:
    async with _lock:
        _write_json(monitor_state_path(), state)


async def _file_append_health(record: Dict[str, Any]) -> None:
    async with _lock:
        try:
            with open(_health_path(), "a") as f:
                f.write(json.dumps(record, default=str) + "\n")
        except Exception:
            pass


async def _file_read_health(model: Optional[str] = None, limit: int = 100) -> List[Dict[str, Any]]:
    """Newest first."""
    async with _lock:
        if not os.path.exists(_health_path()):
            return []
        try:
            with open(_health_path(), "r") as f:
                lines = f.readlines()
        except Exception:
            return []
    out: List[Dict[str, Any]] = []
    for ln in reversed(lines):
        try:
            rec = json.loads(ln)
        except Exception:
            continue
        if model is None or rec.get("model") == model:
            out.append(rec)
            if len(out) >= limit:
                break
    return out


async def _file_prune_health(keep_per_model: int, cutoff_iso: str) -> int:
    """Retention: drop records older than cutoff_iso and all but the newest keep_per_model per model.
    Returns the number of records removed."""
    async with _lock:
        if not os.path.exists(_health_path()):
            return 0
        with open(_health_path(), "r") as f:
            lines = f.readlines()
        kept, seen, removed = [], {}, 0
        for ln in reversed(lines):
            try:
                rec = json.loads(ln)
            except Exception:
                removed += 1
                continue
            m = rec.get("model")
            seen[m] = seen.get(m, 0) + 1
            if str(rec.get("ts", "")) < cutoff_iso or seen[m] > keep_per_model:
                removed += 1
            else:
                kept.append(ln)
        if removed:
            tmp = _health_path() + ".tmp"
            with open(tmp, "w") as f:
                f.writelines(reversed(kept))
            os.replace(tmp, _health_path())
        return removed


# ----------------------------- usage -------------------------------------- #
async def _file_append_usage(record: Dict[str, Any]) -> None:
    path = _MONITOR_USAGE_PATH if record.get("task") == MONITOR_TASK else _USAGE_PATH
    async with _lock:
        try:
            with open(path, "a") as f:
                f.write(json.dumps(record, default=str) + "\n")
        except Exception:
            pass


async def _file_prune_monitor_usage(cutoff_iso: str) -> int:
    """Retention for the probe usage log (same window as the health history). Returns lines removed."""
    async with _lock:
        if not os.path.exists(_MONITOR_USAGE_PATH):
            return 0
        with open(_MONITOR_USAGE_PATH, "r") as f:
            lines = f.readlines()
        keep = []
        for ln in lines:
            try:
                if str(json.loads(ln).get("ts", "")) >= cutoff_iso:
                    keep.append(ln)
            except Exception:
                continue
        if len(keep) != len(lines):
            tmp = _MONITOR_USAGE_PATH + ".tmp"
            with open(tmp, "w") as f:
                f.writelines(keep)
            os.replace(tmp, _MONITOR_USAGE_PATH)
        return len(lines) - len(keep)


async def _file_forget_user_usage(user_id: str) -> int:
    """Account deletion: blank `user_id` on that user's AI usage lines (the
    aggregate token/latency figures stay). Returns the number of lines changed."""
    if not user_id:
        return 0
    async with _lock:
        if not os.path.exists(_USAGE_PATH):
            return 0
        with open(_USAGE_PATH, "r") as f:
            lines = f.readlines()
        changed, out = 0, []
        for line in lines:
            try:
                rec = json.loads(line)
            except Exception:
                out.append(line)
                continue
            if rec.get("user_id") == user_id:
                rec["user_id"] = None
                changed += 1
                out.append(json.dumps(rec, default=str) + "\n")
            else:
                out.append(line)
        if changed:
            tmp = _USAGE_PATH + ".tmp"
            with open(tmp, "w") as f:
                f.writelines(out)
            os.replace(tmp, _USAGE_PATH)
        return changed


async def _file_read_usage(limit: int = 5000, *, monitor: bool = False) -> List[Dict[str, Any]]:
    """The newest `limit` usage events: application traffic, or (monitor=True) the model-health probes."""
    path = _MONITOR_USAGE_PATH if monitor else _USAGE_PATH
    async with _lock:
        if not os.path.exists(path):
            return []
        try:
            with open(path, "r") as f:
                lines = f.readlines()[-limit:]
        except Exception:
            return []
    out: List[Dict[str, Any]] = []
    for ln in lines:
        ln = ln.strip()
        if not ln:
            continue
        try:
            out.append(json.loads(ln))
        except Exception:
            continue
    return out


# ----------------------------- jobs --------------------------------------- #
def _job_path(job_id: str) -> str:
    return os.path.join(_JOBS_DIR, f"{job_id}.json")


async def save_job(job: Dict[str, Any]) -> None:
    async with _lock:
        _write_json(_job_path(job["id"]), job)


async def get_job(job_id: str) -> Optional[Dict[str, Any]]:
    async with _lock:
        return _read_json(_job_path(job_id), None)


async def update_job(job_id: str, patch: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    async with _lock:
        job = _read_json(_job_path(job_id), None)
        if job is None:
            return None
        job.update(patch)
        _write_json(_job_path(job_id), job)
        return job


async def mutate_job(job_id: str, fn) -> Optional[Dict[str, Any]]:
    """Atomic read-modify-write: `fn(job)` edits the job in place and returns it to save,
    or returns None to leave the file unchanged. Returns the saved job, or None when
    nothing was written (missing job, or fn declined). Used for job claims and for
    writes that must only happen while a worker still holds the claim."""
    async with _lock:
        job = _read_json(_job_path(job_id), None)
        if job is None:
            return None
        out = fn(job)
        if out is None:
            return None
        _write_json(_job_path(job_id), out)
        return out


async def list_jobs(limit: int = 100) -> List[Dict[str, Any]]:
    async with _lock:
        files = [f for f in os.listdir(_JOBS_DIR) if f.endswith(".json")]
        jobs = [_read_json(os.path.join(_JOBS_DIR, f), None) for f in files]
    jobs = [j for j in jobs if j]
    jobs.sort(key=lambda j: j.get("created_at", ""), reverse=True)
    return jobs[:limit]


# =========================================================================== #
# Public facade (dispatches on the state backend mode)
# =========================================================================== #
log = logging.getLogger("vocabist.ai.state")
SETTINGS_TTL_S = 5.0
STALE_MAX_S = 600.0
APP_USAGE_DAYS = 90
_cache: Dict[str, Any] = {"cfg": None, "at": 0.0}
SYSTEM_ACTOR = "system"


def invalidate_cache() -> None:
    _cache.update({"cfg": None, "at": 0.0})


def _blank_cfg() -> Dict[str, Any]:
    return {"models": {}, "routing": {}, "budgets": {}, "monitor": {}, "_meta": {}}


def _cfg_from_rows(rows: List[Dict[str, Any]], runtime: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Build the configuration dict callers already use from the settings rows. A row whose value has an unexpected
    shape is skipped (the code default applies) and logged; nothing is written back."""
    cfg = _blank_cfg()
    for r in rows:
        key, v = r.get("key") or "", r.get("value")
        kind, _, name = key.partition(":")
        ok = isinstance(v, dict) and bool(name)
        if ok and kind == "routing":
            ok = isinstance(v.get("chain"), list) and all(isinstance(x, str) for x in v["chain"]) \
                and isinstance(v.get("enabled", True), bool)
            if ok:
                cfg["routing"][name] = {"chain": list(v["chain"]), "enabled": bool(v.get("enabled", True))}
        elif ok and kind == "model":
            ok = isinstance(v.get("enabled"), bool)
            if ok:
                cfg["models"].setdefault(name, {})["enabled"] = v["enabled"]
        elif ok and kind == "budget":
            ok = isinstance(v.get("daily_tokens"), int) and isinstance(v.get("enabled", True), bool)
            if ok:
                cfg["budgets"][name] = {"daily_tokens": int(v["daily_tokens"]), "enabled": bool(v.get("enabled", True))}
        elif ok and kind == "monitor" and name == "global":
            cfg["monitor"].update({k: v[k] for k in ("enabled", "default_interval_s", "scheduler_enabled") if k in v})
        elif ok and kind == "monitor" and name.startswith("model:"):
            cfg["monitor"].setdefault("models", {})[name[6:]] = {k: v[k] for k in ("enabled", "interval_s") if k in v}
        else:
            ok = False
        if ok:
            cfg["_meta"][key] = {"version": int(r.get("version") or 0), "updated_at": r.get("updated_at"),
                                 "updated_by": r.get("updated_by")}
        else:
            log.warning("AI setting %s has an unexpected shape and is ignored (code default applies)", key[:120])
    for r in runtime:
        m = cfg["models"].setdefault(r["model"], {})
        m.update({"status": r.get("status"), "last_success": r.get("last_success"), "last_error": r.get("last_error") or "",
                  "failure_count": int(r.get("failure_count") or 0), "last_latency_ms": r.get("last_latency_ms")})
    return cfg


async def load_config() -> Dict[str, Any]:
    if _sb.mode() == "local":
        return await _file_load_config()
    now = time.monotonic()
    c = _cache
    if c["cfg"] is not None and now - c["at"] < SETTINGS_TTL_S:
        return copy.deepcopy(c["cfg"])
    try:
        db = await _sb.ensure()
        cfg = _cfg_from_rows(await db.settings_list(""), await db.model_runtime_list())
    except StateUnavailable:
        if c["cfg"] is not None and now - c["at"] < STALE_MAX_S:
            out = copy.deepcopy(c["cfg"])
            out["_stale"] = True
            return out
        raise
    c.update({"cfg": cfg, "at": now})
    return copy.deepcopy(cfg)


async def save_config(cfg: Dict[str, Any]) -> None:
    if _sb.mode() != "local":
        raise StateUnavailable("save_config is a local-mode helper; database settings are written per key")
    await _file_save_config(cfg)


async def _db_version(db, key: str) -> int:
    for r in await db.settings_list(key):
        if r.get("key") == key:
            return int(r.get("version") or 0)
    return 0


async def _db_value(db, key: str):
    for r in await db.settings_list(key):
        if r.get("key") == key:
            return r.get("value") if isinstance(r.get("value"), dict) else {}, int(r.get("version") or 0)
    return {}, 0


# ----- local versioning and audit (same contract as the database functions)
def _audit_path() -> str:
    return os.path.join(_DIR, "settings_audit.jsonl")


def _local_cas(cfg: Dict[str, Any], key: str, expected_version: Optional[int]) -> int:
    meta = cfg.setdefault("_meta", {})
    cur = int((meta.get(key) or {}).get("version") or 0)
    if expected_version is not None and int(expected_version) != cur:
        raise StateConflict(f"VOCABIST_SETTING_CONFLICT: {key} is at version {cur}, not {expected_version}")
    return cur


def _local_audit(cfg: Dict[str, Any], key: str, cur: int, old: Any, new: Any, actor: str,
                 reason: Optional[str] = None) -> int:
    meta = cfg.setdefault("_meta", {})
    if new is None:
        meta.pop(key, None)
        newv = None
    else:
        newv = cur + 1
        meta[key] = {"version": newv, "updated_at": datetime.now(timezone.utc).isoformat(), "updated_by": actor}
    try:
        with open(_audit_path(), "a") as f:
            f.write(json.dumps({"key": key, "action": "delete" if new is None else ("create" if cur == 0 else "update"),
                                "old_value": old, "new_value": new, "old_version": cur or None, "new_version": newv,
                                "actor": actor, "reason": reason,
                                "changed_at": datetime.now(timezone.utc).isoformat()}, default=str) + "\n")
    except OSError:
        pass
    return newv or 0


def _check_actor(actor: str) -> str:
    import re as _re
    if not isinstance(actor, str) or not _re.fullmatch(r"[A-Za-z0-9_.:@+-]{1,128}", actor):
        raise ValueError("invalid audit actor")
    return actor


# ----- settings writes
async def set_routing(task: str, chain: List[str], enabled: bool = True, *, actor: str = SYSTEM_ACTOR,
                      expected_version: Optional[int] = None) -> int:
    """Save (or, with an empty disabled chain, clear) a routing override. Returns the new version (0 = cleared)."""
    _check_actor(actor)
    key = f"routing:{task}"
    clear = not chain and not enabled
    db = await _sb.ensure()
    if db is not None:
        ver = await _db_version(db, key) if expected_version is None else int(expected_version)
        out = (await db.setting_delete(key, ver, actor) and 0) if clear else \
            await db.setting_put(key, {"chain": list(chain), "enabled": bool(enabled)}, ver, actor)
        invalidate_cache()
        return out
    async with _lock:
        cfg = _read_json_strict(_CONFIG_PATH)
        cur = _local_cas(cfg, key, expected_version)
        old = (cfg.get("routing") or {}).get(task)
        if clear:
            (cfg.setdefault("routing", {})).pop(task, None)
            v = _local_audit(cfg, key, cur, old, None, actor)
        else:
            cfg.setdefault("routing", {})[task] = {"chain": list(chain), "enabled": bool(enabled)}
            v = _local_audit(cfg, key, cur, old, cfg["routing"][task], actor)
        _write_json(_CONFIG_PATH, cfg)
        return v


async def set_budget(task: str, daily_tokens: int, enabled: bool = True, *, actor: str = SYSTEM_ACTOR,
                     expected_version: Optional[int] = None) -> int:
    """Per-task daily token budget (ai/budget.py). daily_tokens=0 removes the saved budget."""
    _check_actor(actor)
    key = f"budget:{task}"
    db = await _sb.ensure()
    if db is not None:
        ver = await _db_version(db, key) if expected_version is None else int(expected_version)
        if daily_tokens <= 0:
            out = 0
            await db.setting_delete(key, ver, actor)
        else:
            out = await db.setting_put(key, {"daily_tokens": int(daily_tokens), "enabled": bool(enabled)}, ver, actor)
        invalidate_cache()
        return out
    async with _lock:
        cfg = _read_json_strict(_CONFIG_PATH)
        cur = _local_cas(cfg, key, expected_version)
        budgets = cfg.setdefault("budgets", {})
        old = budgets.get(task)
        if daily_tokens <= 0:
            budgets.pop(task, None)
            v = _local_audit(cfg, key, cur, old, None, actor)
        else:
            budgets[task] = {"daily_tokens": int(daily_tokens), "enabled": bool(enabled)}
            v = _local_audit(cfg, key, cur, old, budgets[task], actor)
        _write_json(_CONFIG_PATH, cfg)
        return v


async def set_model_enabled(model_key: str, enabled: bool, *, actor: str = SYSTEM_ACTOR,
                            expected_version: Optional[int] = None) -> int:
    _check_actor(actor)
    key = f"model:{model_key}"
    db = await _sb.ensure()
    if db is not None:
        ver = await _db_version(db, key) if expected_version is None else int(expected_version)
        out = await db.setting_put(key, {"enabled": bool(enabled)}, ver, actor)
        invalidate_cache()
        return out
    async with _lock:
        cfg = _read_json_strict(_CONFIG_PATH)
        cur = _local_cas(cfg, key, expected_version)
        m = cfg.setdefault("models", {}).setdefault(model_key, {})
        old = {"enabled": m["enabled"]} if "enabled" in m else None
        m["enabled"] = bool(enabled)
        v = _local_audit(cfg, key, cur, old, {"enabled": bool(enabled)}, actor)
        _write_json(_CONFIG_PATH, cfg)
        return v


async def update_model_state(model_key: str, patch: Dict[str, Any]) -> Dict[str, Any]:
    """Local mode: model toggle and runtime status in config.json. Database mode: the runtime status is written by
    the gateway through ai_model_record, so only an `enabled` change is applied (as the system actor)."""
    if _sb.mode() == "local":
        return await _file_update_model_state(model_key, patch)
    if "enabled" in patch:
        await set_model_enabled(model_key, bool(patch["enabled"]))
    return dict(patch)


async def get_monitor_settings() -> Dict[str, Any]:
    if _sb.mode() == "local":
        return await _file_get_monitor_settings()
    return dict((await load_config()).get("monitor") or {})


async def set_monitor_settings(patch: Dict[str, Any], model: Optional[str] = None, *, actor: str = SYSTEM_ACTOR,
                               expected_version: Optional[int] = None) -> Dict[str, Any]:
    _check_actor(actor)
    key = f"monitor:model:{model}" if model else "monitor:global"
    db = await _sb.ensure()
    if db is not None:
        value, ver = await _db_value(db, key)
        if expected_version is not None:
            ver = int(expected_version)
        await db.setting_put(key, {**value, **patch}, ver, actor)
        invalidate_cache()
        return dict((await load_config()).get("monitor") or {})
    async with _lock:
        cfg = _read_json_strict(_CONFIG_PATH)
        cur = _local_cas(cfg, key, expected_version)
        mon = cfg.setdefault("monitor", {})
        target = mon.setdefault("models", {}).setdefault(model, {}) if model else mon
        old = {k: v for k, v in target.items() if k != "models"}
        target.update(patch)
        _local_audit(cfg, key, cur, old, {k: v for k, v in target.items() if k != "models"}, actor)
        _write_json(_CONFIG_PATH, cfg)
        return dict(mon)


async def settings_audit(key: Optional[str] = None, limit: int = 100) -> List[Dict[str, Any]]:
    limit = max(1, min(500, int(limit)))
    db = await _sb.ensure()
    if db is not None:
        return await db.settings_audit(key, limit)
    if not os.path.exists(_audit_path()):
        return []
    out = []
    with open(_audit_path()) as f:
        for ln in reversed(f.readlines()):
            try:
                rec = json.loads(ln)
            except ValueError:
                continue
            if key is None or rec.get("key") == key:
                out.append(rec)
                if len(out) >= limit:
                    break
    return out


IMPORT_MAX_ITEMS = 500


def legacy_candidates(legacy: Any) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    """Settings in the legacy config.json shape -> ({setting key: value}, [items that could not be read]).

    Shape (what the pre-H-1 API kept in config.json, and what the runbook's capture produces):
      {"routing": {task: {"chain": [...], "enabled": bool}}, "models": {key: {"enabled": bool}},
       "budgets": {task: {"daily_tokens": int, "enabled": bool}},
       "monitor": {"enabled": bool, "default_interval_s": int, "models": {key: {"enabled": bool, "interval_s": int}}}}
    Runtime fields (status, last_success, ...) are ignored: they are not settings. Nothing here is trusted: every
    value is validated again by the caller with the rules of the admin write routes."""
    out: Dict[str, Any] = {}
    bad: List[Dict[str, Any]] = []
    if not isinstance(legacy, dict):
        return out, [{"key": "(document)", "action": "invalid", "reason": "not an object"}]

    def section(name):
        v = legacy.get(name)
        if v is None:
            return {}
        if not isinstance(v, dict):
            bad.append({"key": name, "action": "invalid", "reason": "section is not an object"})
            return {}
        return v

    for task, v in section("routing").items():
        if isinstance(v, dict) and isinstance(v.get("chain"), list) and isinstance(v.get("enabled", True), bool):
            if v["chain"] or v.get("enabled", True):          # an empty disabled chain means "no override"
                out[f"routing:{task}"] = {"chain": list(v["chain"]), "enabled": bool(v.get("enabled", True))}
        else:
            bad.append({"key": f"routing:{str(task)[:64]}", "action": "invalid", "reason": "chain/enabled malformed"})
    for mk, v in section("models").items():
        if isinstance(v, dict) and "enabled" in v:
            if isinstance(v["enabled"], bool):
                out[f"model:{mk}"] = {"enabled": v["enabled"]}
            else:
                bad.append({"key": f"model:{str(mk)[:64]}", "action": "invalid", "reason": "enabled is not a boolean"})
    for task, v in section("budgets").items():
        if (isinstance(v, dict) and isinstance(v.get("daily_tokens"), int) and not isinstance(v["daily_tokens"], bool)
                and isinstance(v.get("enabled", True), bool)):
            if v["daily_tokens"] > 0:                          # 0 means "no saved budget"
                out[f"budget:{task}"] = {"daily_tokens": int(v["daily_tokens"]), "enabled": bool(v.get("enabled", True))}
        else:
            bad.append({"key": f"budget:{str(task)[:64]}", "action": "invalid", "reason": "daily_tokens/enabled malformed"})
    mon = section("monitor")
    glob = {k: mon[k] for k in ("enabled", "default_interval_s") if k in mon}
    if glob:
        out["monitor:global"] = glob
    mm = mon.get("models") or {}
    if isinstance(mm, dict):
        for mk, v in mm.items():
            if isinstance(v, dict):
                sub = {k: v[k] for k in ("enabled", "interval_s") if k in v}
                if sub:
                    out[f"monitor:model:{mk}"] = sub
            else:
                bad.append({"key": f"monitor:model:{str(mk)[:64]}", "action": "invalid", "reason": "not an object"})
    else:
        bad.append({"key": "monitor.models", "action": "invalid", "reason": "not an object"})
    return out, bad


async def import_legacy_settings(actor: str, dry_run: bool = True, *, source: Optional[Dict[str, Any]] = None,
                                 validate: Optional[Callable[[str, Dict[str, Any]], Optional[str]]] = None
                                 ) -> Dict[str, Any]:
    """Database mode: copy admin settings into the database, INSERT-ONLY.

    source   the settings in the legacy config.json shape (the runbook's capture of the running production API), or
             None to read config.json from the state directory (useful on a host that keeps it; on Render /tmp is
             empty after a deploy, so the runbook sends the capture).
    validate (key, value) -> None or the reason it is refused: the same rules as the admin write routes.

    A key that already has a saved row is never touched (reported "already_saved" or "already_saved_differs", with
    both values, for the operator to resolve by hand). Each insert expects version 0, so a repeated or partially
    failed import can simply be run again: nothing is duplicated or overwritten. Usage is never imported (the legacy
    usage log is per instance and was erased by every deploy; see the runbook's release-day budget step)."""
    _check_actor(actor)
    db = await _sb.ensure()
    if db is None:
        raise StateUnavailable("legacy settings import needs the database state backend")
    if source is not None:
        origin, legacy = "request", source
    elif os.path.exists(_CONFIG_PATH):
        origin = "file"
        try:
            legacy = _read_json_strict(_CONFIG_PATH)
        except StateUnavailable as e:                 # an unreadable file is reported, never treated as "empty"
            raise StateInvalid(f"VOCABIST_AI_STATE_INVALID: {e.reason}")
    else:
        origin, legacy = "none", {}
    wanted, items = legacy_candidates(legacy)
    if len(wanted) > IMPORT_MAX_ITEMS:
        raise StateInvalid(f"VOCABIST_AI_STATE_INVALID: more than {IMPORT_MAX_ITEMS} settings in one import")
    existing = {r["key"]: r for r in await db.settings_list("")}
    report: Dict[str, Any] = {"dry_run": dry_run, "source": origin, "found": len(wanted), "already_saved": 0,
                              "differs": 0, "invalid": len(items), "imported": 0, "would_import": 0}
    for key, value in sorted(wanted.items()):
        reason = validate(key, value) if validate is not None else None
        if reason:
            items.append({"key": key, "action": "invalid", "reason": reason[:200]})
            report["invalid"] += 1
            continue
        saved = existing.get(key)
        if saved is not None:
            same = saved.get("value") == value
            items.append({"key": key, "action": "already_saved" if same else "already_saved_differs",
                          "saved": saved.get("value"), "saved_version": int(saved.get("version") or 0),
                          "proposed": value})
            report["already_saved" if same else "differs"] += 1
        elif dry_run:
            items.append({"key": key, "action": "would_import", "proposed": value})
            report["would_import"] += 1
        else:
            try:
                await db.setting_put(key, value, 0, actor, "import of captured pre-H-1 settings")
                items.append({"key": key, "action": "imported", "proposed": value})
                report["imported"] += 1
            except StateConflict:                     # saved meanwhile (another admin, or a concurrent import)
                items.append({"key": key, "action": "already_saved_differs", "proposed": value,
                              "reason": "saved concurrently; re-run the dry run to compare"})
                report["differs"] += 1
    if not dry_run:
        invalidate_cache()
    report["items"] = items
    return report


def _read_json_strict(path: str) -> Dict[str, Any]:
    """Local writes refuse to build on an unreadable config.json (the old reader returned an empty default and the
    next write then erased every setting)."""
    if not os.path.exists(path):
        return {"models": {}, "routing": {}}
    try:
        with open(path, "r") as f:
            data = json.load(f)
    except (OSError, ValueError):
        raise StateUnavailable(f"{os.path.basename(path)} is unreadable; it is left untouched for inspection")
    if not isinstance(data, dict):
        raise StateUnavailable(f"{os.path.basename(path)} does not hold an object")
    return data


# ----- monitor state and history
async def load_monitor_state() -> Dict[str, Any]:
    db = await _sb.ensure()
    if db is None:
        return await _file_load_monitor_state()
    return {"models": await db.monitor_state_list()}


async def save_monitor_state(state: Dict[str, Any]) -> None:
    db = await _sb.ensure()
    if db is None:
        return await _file_save_monitor_state(state)
    await db.monitor_state_save(dict(state.get("models") or {}))


async def save_monitor_records(records: Dict[str, Dict[str, Any]]) -> None:
    """Save only the given models' monitor records. In database mode each record is one upsert, so two instances
    (the scheduler on one, an admin's manual check on another) never overwrite each other's models with a stale
    snapshot; locally the file is read, updated for these models only, and written."""
    if not records:
        return
    db = await _sb.ensure()
    if db is not None:
        await db.monitor_state_save(dict(records))
        return
    state = await _file_load_monitor_state()
    state.setdefault("models", {}).update(records)
    await _file_save_monitor_state(state)


async def append_health(record: Dict[str, Any]) -> None:
    db = await _sb.ensure()
    if db is None:
        return await _file_append_health(record)
    await db.monitor_history_add(record)


async def read_health(model: Optional[str] = None, limit: int = 100) -> List[Dict[str, Any]]:
    db = await _sb.ensure()
    if db is None:
        return await _file_read_health(model, limit)
    return await db.monitor_history_list(model, limit)


def _days_since(cutoff_iso: str, default: int) -> int:
    try:
        cut = datetime.fromisoformat(str(cutoff_iso).replace("Z", "+00:00"))
        return max(1, int(round((datetime.now(timezone.utc) - cut).total_seconds() / 86400)))
    except ValueError:
        return default


async def prune_health(keep_per_model: int, cutoff_iso: str) -> int:
    db = await _sb.ensure()
    if db is None:
        return await _file_prune_health(keep_per_model, cutoff_iso)
    return await db.monitor_prune(_days_since(cutoff_iso, 7), max(10, int(keep_per_model)))


# ----- usage
async def append_usage(record: Dict[str, Any]) -> None:
    db = await _sb.ensure()
    if db is None:
        return await _file_append_usage(record)
    await db.usage_record(record)


async def read_usage(limit: int = 5000, *, monitor: bool = False) -> List[Dict[str, Any]]:
    db = await _sb.ensure()
    if db is None:
        return await _file_read_usage(limit, monitor=monitor)
    since = datetime.now(timezone.utc) - timedelta(days=APP_USAGE_DAYS)
    return await db.usage_recent("monitor" if monitor else "app", since, limit)


async def prune_monitor_usage(cutoff_iso: str) -> int:
    db = await _sb.ensure()
    if db is None:
        return await _file_prune_monitor_usage(cutoff_iso)
    return await db.usage_prune(APP_USAGE_DAYS, _days_since(cutoff_iso, 7))


async def prune_usage(app_days: int = APP_USAGE_DAYS, monitor_days: int = 7) -> int:
    """Retention for the recovery loop: application usage 90 days, probe usage 7 days."""
    db = await _sb.ensure()
    if db is None:
        cutoff = (datetime.now(timezone.utc) - timedelta(days=monitor_days)).isoformat()
        return await _file_prune_monitor_usage(cutoff)
    return await db.usage_prune(app_days, monitor_days)


async def forget_user_usage(user_id: str) -> int:
    if not user_id:
        return 0
    db = await _sb.ensure()
    if db is None:
        return await _file_forget_user_usage(user_id)
    return await db.usage_forget_user(user_id)


def new_event_id() -> str:
    return str(uuid.uuid4())
