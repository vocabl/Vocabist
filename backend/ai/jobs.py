"""Asynchronous AI vocabulary generation jobs.

Jobs are persisted as JSON files (state_store) and executed as asyncio background
tasks in the single API process. The generation loop itself lives in
vocab_generation.GenerationEngine (pure and unit-tested); this module wires it to the
file job store and the AI gateway, and adds the admin operations: create, cancel,
resume, and recovery of jobs orphaned by a restart.

Generated words ALWAYS flow through the existing content pipeline
(content_ingest.ingest_word, provenance=AI_GENERATED) and land in REVIEW. They are
never auto-published.
"""
from __future__ import annotations

import asyncio
import time
import uuid
import weakref
from typing import Any, Dict, List, Optional

import vocab_generation as vg

from .tasks import vocabulary

# Strong references to running jobs: asyncio keeps only weak references to tasks, so a
# fire-and-forget task can be garbage-collected mid-run. Also tells recovery which
# jobs are alive in this process.
_ACTIVE: Dict[str, asyncio.Task] = {}
_create_locks: "weakref.WeakKeyDictionary" = weakref.WeakKeyDictionary()


class DuplicateActiveJob(Exception):
    """A QUEUED/RUNNING job with the same settings exists; running both would make them
    compete for the same words."""

    def __init__(self, job: Dict[str, Any]):
        super().__init__(f"job {job.get('id')} with the same settings is already {job.get('status')}")
        self.job = job


class JobNotResumable(Exception):
    pass


def _create_lock() -> asyncio.Lock:
    loop = asyncio.get_running_loop()
    lock = _create_locks.get(loop)
    if lock is None:
        lock = asyncio.Lock()
        _create_locks[loop] = lock
    return lock


class _FileStore:
    async def get(self, job_id: str) -> Optional[Dict[str, Any]]:
        from . import state_store
        return await state_store.get_job(job_id)

    async def mutate(self, job_id: str, fn) -> Optional[Dict[str, Any]]:
        from . import state_store
        return await state_store.mutate_job(job_id, fn)


def _config() -> vg.GenerationConfig:
    return vg.GenerationConfig.from_env()


def _signature(params: Dict[str, Any]) -> tuple:
    def s(k):
        return str(params.get(k) or "").strip().lower()
    return (s("cefr"), s("topic"), vg._pos_filter(params), s("exam"), s("vocabulary_type"))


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
        prefer_model=params.get("model"),
        admin_id=job.get("admin_id"),
        job_id=job.get("id"),
    )


async def _run_job(repo, job_id: str) -> None:
    engine = vg.GenerationEngine(store=_FileStore(), repo=repo, generate_fn=_generate, config=_config())
    await engine.run(job_id)


def _start(repo, job_id: str) -> None:
    task = asyncio.create_task(_run_job(repo, job_id))
    _ACTIVE[job_id] = task

    def _done(t, job_id=job_id):
        if _ACTIVE.get(job_id) is t:
            _ACTIVE.pop(job_id, None)

    task.add_done_callback(_done)


async def _active_with_same_settings(params: Dict[str, Any], exclude: Optional[str] = None) -> Optional[Dict[str, Any]]:
    from . import state_store
    sig = _signature(params)
    for j in await state_store.list_jobs(limit=200):
        if (j.get("id") != exclude and j.get("status") in vg.ACTIVE_STATUSES
                and _signature(j.get("params") or {}) == sig):
            return j
    return None


async def create_generation_job(repo, params: Dict[str, Any], admin_id: str) -> Dict[str, Any]:
    from . import state_store
    await recover_stale_jobs()
    async with _create_lock():
        dup = await _active_with_same_settings(params)
        if dup:
            raise DuplicateActiveJob(dup)
        job = vg.new_job_record("job_" + uuid.uuid4().hex[:12], params, admin_id, time.time())
        await state_store.save_job(job)
        _start(repo, job["id"])
    return vg.job_view(job)


async def cancel_job(job_id: str) -> Optional[Dict[str, Any]]:
    """QUEUED/RUNNING -> CANCELLED. The worker notices before its next batch; words it
    already saved stay in REVIEW and keep being counted."""
    from . import state_store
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

    out = await state_store.mutate_job(job_id, fn)
    if out is None:
        out = await state_store.get_job(job_id)
    return vg.job_view(out) if out else None


async def resume_job(repo, job_id: str) -> Optional[Dict[str, Any]]:
    """PARTIAL/FAILED -> QUEUED for the remaining words, same job id and settings.
    Raises JobNotResumable / DuplicateActiveJob; returns None if the job is unknown."""
    from . import state_store
    await recover_stale_jobs()
    async with _create_lock():
        job = await state_store.get_job(job_id)
        if not job:
            return None
        dup = await _active_with_same_settings(job.get("params") or {}, exclude=job_id)
        if dup:
            raise DuplicateActiveJob(dup)
        err: List[str] = []

        def fn(j):
            e = vg.prepare_resume(j, time.time(), _config().max_resumes)
            if e:
                err.append(e)
                return None
            return j

        out = await state_store.mutate_job(job_id, fn)
        if out is None:
            raise JobNotResumable(err[0] if err else "job cannot be resumed")
        _start(repo, job_id)
    return vg.job_view(out)


async def recover_stale_jobs() -> int:
    """Mark QUEUED/RUNNING jobs that no live worker owns (the process restarted) as
    interrupted, so they never sit in RUNNING forever. Returns how many changed."""
    from . import state_store
    now = time.time()
    stale_after = _config().stale_after_s
    active = {k for k, t in _ACTIVE.items() if not t.done()}
    changed = 0
    for j in await state_store.list_jobs(limit=200):
        if j.get("status") not in vg.ACTIVE_STATUSES or j.get("id") in active:
            continue
        out = await state_store.mutate_job(
            j["id"], lambda job: job if vg.stale_recovery_patch(job, now, stale_after, active) else None)
        changed += 1 if out else 0
    return changed


async def list_job_views(limit: int = 100) -> List[Dict[str, Any]]:
    from . import state_store
    await recover_stale_jobs()
    return [vg.job_view(j) for j in await state_store.list_jobs(limit=limit)]


async def get_job_view(job_id: str) -> Optional[Dict[str, Any]]:
    from . import state_store
    job = await state_store.get_job(job_id)
    if job and job.get("status") in vg.ACTIVE_STATUSES:
        await recover_stale_jobs()
        job = await state_store.get_job(job_id)
    return vg.job_view(job) if job else None
