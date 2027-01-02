"""Asynchronous AI vocabulary generation jobs.

The generation loop lives in vocab_generation.GenerationEngine (pure, unit-tested). This
module wires it to a durable job store and the AI gateway, and adds the admin operations:
create, cancel, resume, legacy import and recovery.

Job store (generation_job_store):
  * PostgreSQL (`ai_generation_jobs`, proposed migration 027) when it is installed:
    survives restarts and deployments; several API instances share it safely (atomic
    claims, worker leases, versioned compare-and-swap writes).
  * otherwise the previous JSON files on the instance (ai/state/jobs), now with an OS file
    lock and versions. AI_JOB_STORE=file|database forces one; the default "auto" uses the
    database as soon as migration 027 is applied.

Recovery: at startup and every VOCAB_GEN_SWEEP_S seconds each instance looks for QUEUED /
RUNNING jobs whose worker lease expired (the instance that ran them restarted, crashed or
was replaced by a deployment) and resumes them: the engine's claim is atomic, so only one
instance wins. After VOCAB_GEN_MAX_AUTO_RECOVERIES automatic takeovers a job is marked
PARTIAL/FAILED "interrupted" for an admin to resume. On a graceful shutdown the instance
releases its leases so another instance continues at once.

Generated words ALWAYS flow through content_ingest.ingest_word (provenance AI_GENERATED,
insert-only) and land in REVIEW. They are never auto-published.
"""
from __future__ import annotations

import asyncio
import logging
import os
import time
import uuid
import weakref
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

import generation_job_store as gjs
import vocab_generation as vg

from . import state_store
from .tasks import vocabulary

log = logging.getLogger("vocabist.ai.jobs")

# Strong references to running jobs: asyncio keeps only weak references to tasks, so a
# fire-and-forget task can be garbage-collected mid-run. Also tells recovery which jobs
# are alive in this process.
_ACTIVE: Dict[str, asyncio.Task] = {}
_ENGINES: Dict[str, vg.GenerationEngine] = {}
_create_locks: "weakref.WeakKeyDictionary" = weakref.WeakKeyDictionary()
_background: Dict[str, Any] = {"task": None}
_store_cache: Dict[str, Any] = {"store": None, "kind": None, "reason": "", "checked": 0.0, "repo": None}
_STORE_RECHECK_S = 300.0

class DuplicateActiveJob(Exception):
    """A QUEUED/RUNNING job with the same settings exists; running both would make them
    compete for the same words."""

    def __init__(self, job: Dict[str, Any]):
        super().__init__(f"job {job.get('id')} with the same settings is already {job.get('status')}")
        self.job = job


class JobNotResumable(Exception):
    pass


class JobStoreUnavailable(Exception):
    pass


def _create_lock() -> asyncio.Lock:
    loop = asyncio.get_running_loop()
    lock = _create_locks.get(loop)
    if lock is None:
        lock = asyncio.Lock()
        _create_locks[loop] = lock
    return lock


def _config() -> vg.GenerationConfig:
    return vg.GenerationConfig.from_env()


def _file_dir() -> str:
    from . import state_store
    return state_store._JOBS_DIR


def _signature(params: Dict[str, Any]) -> str:
    def s(k):
        return str(params.get(k) or "").strip().lower()
    return "|".join((s("cefr"), s("topic"), vg._pos_filter(params), s("exam"), s("vocabulary_type")))


# --------------------------------------------------------------------------- #
# Store selection
# --------------------------------------------------------------------------- #
def reset_store_cache() -> None:
    _store_cache.update({"store": None, "kind": None, "reason": "", "checked": 0.0, "repo": None})


async def get_store(repo) -> gjs.CasJobStore:
    """The job store for this process. 'auto': PostgreSQL when migration 027 is installed
    (probed with a cheap read; re-probed every 5 min while on the fallback), else files."""
    mode = (os.environ.get("AI_JOB_STORE") or "auto").strip().lower()
    c = _store_cache
    now = time.monotonic()
    same_dir = c["kind"] != "file" or getattr(c["store"].backend, "dir", None) == _file_dir()
    if c["store"] is not None and c["repo"] is repo and same_dir and (
            c["kind"] == "database" or mode == "file" or now - c["checked"] < _STORE_RECHECK_S):
        return c["store"]
    if mode != "file" and repo is not None and hasattr(repo, "ai_job_list"):
        db = gjs.CasJobStore(gjs.PostgresJobBackend(repo), name="database")
        try:
            await db.list(1)
            c.update({"store": db, "kind": "database", "reason": "", "checked": now, "repo": repo})
            return db
        except gjs.JobStoreUnavailable as e:
            if mode == "database":
                raise JobStoreUnavailable(str(e))
            c["reason"] = "migration 027 (ai_generation_jobs) is not applied"
        # any other error (database unreachable) propagates: never silently split jobs
        # between the database and local files
    elif mode == "database":
        raise JobStoreUnavailable("this repository has no job store")
    else:
        c["reason"] = "AI_JOB_STORE=file" if mode == "file" else "repository without a job table"
    fs = gjs.CasJobStore(gjs.FileJobBackend(_file_dir()), name="file")
    if c["kind"] != "file":
        log.warning("AI generation jobs use instance-local files (%s); they do not survive "
                    "a redeploy on an ephemeral disk", c["reason"])
    c.update({"store": fs, "kind": "file", "checked": now, "repo": repo})
    return fs


def store_info() -> Dict[str, Any]:
    durable = _store_cache["kind"] == "database"
    return {"kind": _store_cache["kind"], "durable": durable,
            "note": "" if durable else (_store_cache["reason"] or "")}


# --------------------------------------------------------------------------- #
# Workers
# --------------------------------------------------------------------------- #
async def _generate(count: int, avoid: List[str], params: Dict[str, Any], job: Dict[str, Any]) -> Dict[str, Any]:
    return await vocabulary.generate(
        count,
        cefr=params.get("cefr"),
        topic=params.get("topic"),
        part_of_speech=params.get("part_of_speech"),
        exam=params.get("exam"),
        vocabulary_type=params.get("vocabulary_type"),
        enrichment_level=params.get("enrichment_level", "standard"),
        avoid=avoid,
        initial_letters=params.get("initial_letters"),
        initial_prefixes=params.get("initial_prefixes"),
        exclude_models=params.get("exclude_models"),
        prefer_model=params.get("model"),
        admin_id=job.get("admin_id"),
        job_id=job.get("id"),
    )


async def _run_job(repo, job_id: str) -> None:
    store = await get_store(repo)
    engine = vg.GenerationEngine(store=store, repo=repo, generate_fn=_generate, config=_config())
    _ENGINES[job_id] = engine
    try:
        await engine.run(job_id)
    finally:
        if _ENGINES.get(job_id) is engine:
            _ENGINES.pop(job_id, None)


def _start(repo, job_id: str) -> None:
    old = _ACTIVE.get(job_id)
    if old is not None and not old.done():
        return                                   # already running here
    task = asyncio.create_task(_run_job(repo, job_id))
    _ACTIVE[job_id] = task

    def _done(t, job_id=job_id):
        if _ACTIVE.get(job_id) is t:
            _ACTIVE.pop(job_id, None)
        if not t.cancelled() and t.exception() is not None:
            log.error("generation job %s worker crashed: %r", job_id, t.exception())

    task.add_done_callback(_done)


def _local_active() -> set:
    return {k for k, t in _ACTIVE.items() if not t.done()}


async def recovery_sweep(repo, now: Optional[float] = None) -> Dict[str, int]:
    """Resume or mark interrupted every QUEUED/RUNNING job no live worker owns."""
    store = await get_store(repo)
    cfg = _config()
    now = time.time() if now is None else now
    active = _local_active()
    resumed = marked = 0
    for j in await store.list(500, active_only=True):
        jid = j.get("id")
        if not jid or jid in active:
            continue
        if not vg.lease_expired(j, now, cfg.stale_after_s):
            continue                              # a live worker (here or on another instance) holds it
        if int(j.get("recoveries") or 0) < cfg.max_auto_recoveries or j.get("released"):
            _start(repo, jid)                     # the engine's claim decides atomically
            resumed += 1
        else:
            out = await store.mutate(jid, lambda job: job if vg.stale_recovery_patch(job, now, cfg.stale_after_s, active)
                                     else None)
            marked += 1 if out else 0
    return {"resumed": resumed, "marked_interrupted": marked}


async def _background_loop(repo) -> None:
    interval = max(15.0, float(os.environ.get("VOCAB_GEN_SWEEP_S", "60") or 60))
    await asyncio.sleep(min(10.0, interval))       # let startup finish first
    last_prune = 0.0
    while True:
        try:
            await recovery_sweep(repo)
        except asyncio.CancelledError:
            raise
        except Exception as e:  # noqa: BLE001 - keep sweeping; the next run retries
            log.warning("generation job recovery sweep failed: %s", type(e).__name__)
        try:
            # AI operational state upkeep (H-1): charge abandoned budget reservations; hourly retention
            from . import budget as _budget, monitor as _monitor
            await _budget.expire_abandoned()
            if time.monotonic() - last_prune > 3600:
                last_prune = time.monotonic()
                await state_store.prune_usage()
                cutoff = (datetime.now(timezone.utc) - timedelta(days=_monitor.retention_days())).isoformat()
                await state_store.prune_health(_monitor.keep_per_model(), cutoff)
        except asyncio.CancelledError:
            raise
        except Exception as e:  # noqa: BLE001
            log.warning("AI state upkeep failed: %s", type(e).__name__)
        await asyncio.sleep(interval)


def start_background(repo) -> None:
    """Called from the API lifespan. VOCAB_GEN_RECOVERY=0 disables automatic recovery."""
    if os.environ.get("VOCAB_GEN_RECOVERY", "1") == "0":
        return
    t = _background.get("task")
    if t is not None and not t.done():
        return
    _background["task"] = asyncio.create_task(_background_loop(repo))


async def stop_background(timeout: float = 10.0) -> None:
    """Graceful shutdown: stop the sweep, stop local workers and release their leases."""
    t = _background.get("task")
    if t is not None:
        t.cancel()
        _background["task"] = None
    engines = dict(_ENGINES)
    tasks = [task for task in _ACTIVE.values() if not task.done()]
    for task in tasks:
        task.cancel()
    if tasks:
        await asyncio.wait(tasks, timeout=timeout)
    for job_id, engine in engines.items():
        try:
            await asyncio.wait_for(engine.release(job_id), timeout=timeout)
        except Exception as exc:  # noqa: BLE001 - lease then expires on its own
            log.warning("generation job lease release failed during shutdown: job=%s err=%s", job_id, type(exc).__name__)


# --------------------------------------------------------------------------- #
# Admin operations
# --------------------------------------------------------------------------- #
def _budgets_from(params: Dict[str, Any]) -> Dict[str, Any]:
    return {"tokens": params.get("token_budget"), "cost": params.get("cost_budget")}


async def _active_with_signature(store, sig: str, exclude: Optional[str] = None) -> Optional[Dict[str, Any]]:
    for j in await store.list(500, active_only=True):
        if j.get("id") == exclude:
            continue
        # legacy records have no stored signature: derive it from their settings
        if (j.get("settings_signature") or _signature(j.get("params") or {})) == sig:
            return j
    return None


async def create_generation_job(repo, params: Dict[str, Any], admin_id: str,
                                idempotency_key: Optional[str] = None) -> Dict[str, Any]:
    store = await get_store(repo)
    sig = _signature(params)
    async with _create_lock():
        dup = await _active_with_signature(store, sig)     # also catches legacy records without a signature
        if dup:
            if idempotency_key and dup.get("idempotency_key") == idempotency_key and dup.get("admin_id") == admin_id:
                return vg.job_view(dup)                     # a retried request: the job it already created
            raise DuplicateActiveJob(dup)
        job = vg.new_job_record("job_" + uuid.uuid4().hex[:12], params, admin_id, time.time(),
                                signature=sig, idempotency_key=(idempotency_key or None))
        job["budgets"] = _budgets_from(params)
        try:
            saved, created = await store.create(job)
        except gjs.DuplicateActive as e:
            raise DuplicateActiveJob(e.job or await _active_with_signature(store, sig) or {})
        if created:
            _start(repo, saved["id"])
    return vg.job_view(saved)


async def cancel_job(repo, job_id: str) -> Optional[Dict[str, Any]]:
    """QUEUED/RUNNING -> CANCELLED. The worker notices within seconds (between word saves
    and during waits); words it already saved stay in REVIEW and keep being counted."""
    store = await get_store(repo)
    now = time.time()

    def fn(job):
        if job.get("status") not in vg.ACTIVE_STATUSES:
            return None
        job["status"] = vg.CANCELLED
        job["stop_reason"] = vg.R_CANCELLED
        job["stop_detail"] = "Cancelled by an administrator."
        job["completed_at"] = vg.iso(now)
        job["updated_at"] = vg.iso(now)
        return job

    out = await store.mutate(job_id, fn)
    if out is None:
        out = await store.get(job_id)
    return vg.job_view(out) if out else None


async def resume_job(repo, job_id: str, budgets: Optional[Dict[str, Any]] = None) -> Optional[Dict[str, Any]]:
    """PARTIAL/FAILED -> QUEUED for the remaining words, same job id and settings.
    Raises JobNotResumable / DuplicateActiveJob; returns None if the job is unknown."""
    store = await get_store(repo)
    async with _create_lock():
        job = await store.get(job_id)
        if not job:
            return None
        sig = job.get("settings_signature") or _signature(job.get("params") or {})
        dup = await _active_with_signature(store, sig, exclude=job_id)
        if dup:
            raise DuplicateActiveJob(dup)
        err: List[str] = []

        def fn(j):
            e = vg.prepare_resume(j, time.time(), _config().max_resumes, budgets=budgets)
            if e:
                err.clear()
                err.append(e)
                return None
            j["settings_signature"] = j.get("settings_signature") or sig
            return j

        try:
            out = await store.mutate(job_id, fn)
        except gjs.DuplicateActive as e:
            raise DuplicateActiveJob(e.job or {})
        if out is None:
            raise JobNotResumable(err[0] if err else "job cannot be resumed")
        _start(repo, job_id)
    return vg.job_view(out)


async def recover_stale_jobs(repo=None) -> int:
    """Admin-visible recovery (list/get): resume or mark orphaned jobs. Returns how many changed."""
    r = await recovery_sweep(repo)
    return r["resumed"] + r["marked_interrupted"]


async def list_job_views(repo, limit: int = 100) -> List[Dict[str, Any]]:
    store = await get_store(repo)
    try:
        await recovery_sweep(repo)
    except Exception as exc:  # noqa: BLE001 - listing must work even if a recovery step fails
        log.warning("generation job recovery sweep failed during listing: err=%s", type(exc).__name__)
    now = time.time()
    stale = _config().stale_after_s
    return [vg.job_view(j, now, stale) for j in await store.list(limit)]


async def get_job_view(repo, job_id: str) -> Optional[Dict[str, Any]]:
    store = await get_store(repo)
    job = await store.get(job_id)
    return vg.job_view(job, time.time(), _config().stale_after_s) if job else None


# --------------------------------------------------------------------------- #
# Legacy JSON job files -> database (idempotent; never overwrites, never deletes files)
# --------------------------------------------------------------------------- #
def legacy_files() -> List[Tuple[str, Optional[Dict[str, Any]], str]]:
    """(file name, record or None, problem) for every legacy job file on this instance."""
    import json
    out = []
    d = _file_dir()
    if not os.path.isdir(d):
        return out
    for name in sorted(os.listdir(d)):
        if not name.endswith(".json"):
            continue
        try:
            with open(os.path.join(d, name), "r", encoding="utf-8") as f:
                rec = json.load(f)
        except (OSError, ValueError) as e:
            out.append((name, None, f"unreadable: {type(e).__name__}"))
            continue
        if not isinstance(rec, dict) or not rec.get("id") or name[:-5] != rec.get("id"):
            out.append((name, None, "not a job record"))
            continue
        out.append((name, rec, ""))
    return out


def _legacy_to_record(rec: Dict[str, Any], now: float, stale_after_s: float) -> Dict[str, Any]:
    job = dict(rec)
    job.pop("_version", None)
    job.setdefault("task", "vocabulary_generation")
    params = job.get("params") or {}
    job.setdefault("settings_signature", _signature(params))
    job["requested_count"] = int(job.get("requested_count") or params.get("count") or 0)
    job["valid_count"] = min(int(job.get("valid_count") or 0), job["requested_count"])
    job.setdefault("budgets", {"tokens": None, "cost": None})
    if job.get("status") not in ("QUEUED", "RUNNING", "COMPLETED", "PARTIAL", "FAILED", "CANCELLED"):
        job["status"] = "FAILED"
        job["stop_reason"] = job.get("stop_reason") or "internal_error"
    if job["status"] in vg.ACTIVE_STATUSES:
        # its process is gone: import it as interrupted (resumable), never auto-run it
        job["lease_expires_ts"] = 0
        vg.stale_recovery_patch(job, now, stale_after_s, set())
    job["legacy_import"] = {"imported_at": vg.iso(now), "source": "ai/state/jobs"}
    return job


async def import_legacy_jobs(repo, dry_run: bool = True) -> Dict[str, Any]:
    """Copy legacy job files into the database store. Dry run by default. Inserts only
    (an id that already exists is skipped), never changes or deletes a file."""
    store = await get_store(repo)
    if store.name != "database":
        raise JobStoreUnavailable("the database job store is not active (apply migration 027 first)")
    now = time.time()
    stale = _config().stale_after_s
    report = {"dry_run": dry_run, "files": 0, "would_import": 0, "imported": 0, "already_present": 0,
              "unreadable": 0, "failed": 0, "problems": []}
    for name, rec, problem in legacy_files():
        report["files"] += 1
        if rec is None:
            report["unreadable"] += 1
            report["problems"].append({"file": name, "problem": problem})
            continue
        if await store.get(rec["id"]):
            report["already_present"] += 1
            continue
        if dry_run:
            report["would_import"] += 1
            continue
        try:
            ok = await store.import_record(_legacy_to_record(rec, now, stale))
        except Exception as e:  # noqa: BLE001 - report and continue; nothing is lost (the file stays)
            report["failed"] += 1
            report["problems"].append({"file": name, "problem": f"{type(e).__name__}"})
            continue
        report["imported" if ok else "already_present"] += 1
    return report


async def legacy_pending_count(repo) -> int:
    """Legacy job files on this instance that are not in the database store yet."""
    store = await get_store(repo)
    if store.name != "database":
        return 0
    n = 0
    for _name, rec, _p in legacy_files():
        if rec is not None and not await store.get(rec["id"]):
            n += 1
    return n
