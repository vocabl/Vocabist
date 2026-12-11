"""Durable, versioned storage for AI vocabulary generation jobs.

Every write is a compare-and-swap on a per-job version number:

    read (job, version) -> apply a pure edit -> write only if the version is unchanged

so two API instances (or two workers in one instance) can never overwrite each other's
state. The engine's guards (claim only a QUEUED job or one whose lease expired, write
only while holding the claim, never change a COMPLETED/CANCELLED status) run inside
that edit, which makes them atomic across instances. A conflicting write is retried on
the fresh state a bounded number of times.

Backends:
    PostgresJobBackend (via repo.ai_job_* -> Supabase RPC, proposed migration 027):
        production; durable across restarts, deployments and instances.
    FileJobBackend: JSON files + an OS file lock; local development and the fallback
        until migration 027 is applied (single host only).
    MemoryJobBackend: tests.

Invariants every backend enforces itself (not only the engine):
    * at most one QUEUED/RUNNING job per settings signature (DuplicateActive);
    * (admin_id, idempotency_key) creates at most one job;
    * valid_count never exceeds requested_count.
"""
from __future__ import annotations

import asyncio
import copy
import json
import os
from typing import Any, Callable, Dict, List, Optional, Tuple

try:  # POSIX only; Windows CI never uses the file store across processes
    import fcntl
except ImportError:  # pragma: no cover
    fcntl = None  # type: ignore

ACTIVE = ("QUEUED", "RUNNING")
LIST_HIDDEN = ("seen_keys",)


class DuplicateActive(Exception):
    """Another QUEUED/RUNNING job already has these settings."""

    def __init__(self, job: Optional[Dict[str, Any]] = None):
        super().__init__("an active job with the same settings exists")
        self.job = job or {}


class JobStoreConflict(Exception):
    """The job kept changing under us; the edit was not applied."""


class JobStoreUnavailable(Exception):
    """The durable store is not installed (migration missing) or not reachable."""


class InvariantViolation(Exception):
    pass


def _check_invariants(job: Dict[str, Any]) -> None:
    req = int(job.get("requested_count") or 0)
    if int(job.get("valid_count") or 0) > req:
        raise InvariantViolation("valid_count exceeds requested_count")


def _public(job: Dict[str, Any]) -> Dict[str, Any]:
    out = dict(job)
    out.pop("_version", None)
    return out


class CasJobStore:
    """The store the engine and the admin API use (get / status / mutate / create / list)."""

    def __init__(self, backend, max_attempts: int = 12, name: str = ""):
        self.backend = backend
        self.max_attempts = max_attempts
        self.name = name or type(backend).__name__

    async def get(self, job_id: str) -> Optional[Dict[str, Any]]:
        r = await self.backend.get(job_id)
        return r[0] if r else None

    async def status(self, job_id: str) -> Optional[Dict[str, Any]]:
        """{status, worker_id, version} without the full record (cheap, for frequent checks)."""
        return await self.backend.get_status(job_id)

    async def mutate(self, job_id: str, fn: Callable[[Dict[str, Any]], Optional[Dict[str, Any]]]
                     ) -> Optional[Dict[str, Any]]:
        """Apply `fn` (edits the job in place and returns it, or None to skip) atomically.
        `fn` may run more than once (on a version conflict), so it must be pure."""
        for _ in range(self.max_attempts):
            r = await self.backend.get(job_id)
            if not r:
                return None
            job, version = r
            out = fn(copy.deepcopy(job))
            if out is None:
                return None
            _check_invariants(out)
            res = await self.backend.cas(job_id, version, out)
            if res is not None:
                return res[0]
            await asyncio.sleep(0)              # someone else wrote first: retry on fresh state
        raise JobStoreConflict(f"job {job_id} kept changing; edit not applied")

    async def create(self, job: Dict[str, Any]) -> Tuple[Dict[str, Any], bool]:
        """Insert a new job. Returns (job, True), or (existing job, False) when the same
        admin already created one with this idempotency key. Raises DuplicateActive."""
        _check_invariants(job)
        job_out, _version, created = await self.backend.create(job)
        return job_out, created

    async def list(self, limit: int = 100, active_only: bool = False) -> List[Dict[str, Any]]:
        return await self.backend.list(limit, active_only)

    async def import_record(self, job: Dict[str, Any]) -> bool:
        """Insert a legacy record unless its id exists (never overwrites). True if inserted."""
        return await self.backend.import_record(job)


# --------------------------------------------------------------------------- #
# In-memory (tests)
# --------------------------------------------------------------------------- #
class MemoryJobBackend:
    def __init__(self):
        self.rows: Dict[str, Tuple[Dict[str, Any], int]] = {}
        self._lock = asyncio.Lock()

    def _active_conflict(self, job: Dict[str, Any], exclude: str) -> Optional[Dict[str, Any]]:
        sig = job.get("settings_signature")
        if not sig or job.get("status") not in ACTIVE:
            return None
        for jid, (j, _v) in self.rows.items():
            if jid != exclude and j.get("status") in ACTIVE and j.get("settings_signature") == sig:
                return j
        return None

    async def get(self, job_id):
        r = self.rows.get(job_id)
        return (copy.deepcopy(r[0]), r[1]) if r else None

    async def get_status(self, job_id):
        r = self.rows.get(job_id)
        return {"status": r[0].get("status"), "worker_id": r[0].get("worker_id"), "version": r[1]} if r else None

    async def cas(self, job_id, version, job):
        async with self._lock:
            r = self.rows.get(job_id)
            if r is None or r[1] != version:
                return None
            if r[0].get("status") in ("COMPLETED", "CANCELLED") and job.get("status") != r[0].get("status"):
                return None                        # terminal statuses never change
            dup = self._active_conflict(job, job_id)
            if dup:
                raise DuplicateActive(copy.deepcopy(dup))
            self.rows[job_id] = (copy.deepcopy(job), version + 1)
            return copy.deepcopy(job), version + 1

    async def create(self, job):
        async with self._lock:
            key = job.get("idempotency_key")
            if key:
                for j, v in self.rows.values():
                    if j.get("idempotency_key") == key and j.get("admin_id") == job.get("admin_id"):
                        return copy.deepcopy(j), v, False
            if job["id"] in self.rows:
                j, v = self.rows[job["id"]]
                return copy.deepcopy(j), v, False
            dup = self._active_conflict(job, job["id"])
            if dup:
                raise DuplicateActive(copy.deepcopy(dup))
            self.rows[job["id"]] = (copy.deepcopy(job), 1)
            return copy.deepcopy(job), 1, True

    async def list(self, limit, active_only):
        js = [copy.deepcopy(j) for j, _ in self.rows.values() if not active_only or j.get("status") in ACTIVE]
        js.sort(key=lambda j: j.get("created_at") or "", reverse=True)
        return js[:limit]

    async def import_record(self, job):
        async with self._lock:
            if job["id"] in self.rows:
                return False
            self.rows[job["id"]] = (copy.deepcopy(job), 1)
            return True


# --------------------------------------------------------------------------- #
# Files (+ OS lock): local development, and the fallback before migration 027
# --------------------------------------------------------------------------- #
class FileJobBackend:
    """jobs/<id>.json, the version kept in the record as `_version` (legacy files without
    it read as version 0). All operations hold an exclusive flock on jobs/.lock, so
    several processes on ONE host are safe; separate hosts are not (use Postgres)."""

    def __init__(self, directory: str):
        self.dir = directory
        os.makedirs(self.dir, exist_ok=True)
        self._lock_path = os.path.join(self.dir, ".lock")

    # -- sync helpers (run in a thread under the file lock) -------------------- #
    def _path(self, job_id: str) -> str:
        safe = "".join(c for c in job_id if c.isalnum() or c in "_-")
        if not safe or safe != job_id:
            raise ValueError("invalid job id")
        return os.path.join(self.dir, f"{safe}.json")

    def _locked(self, fn):
        with open(self._lock_path, "a+") as lf:
            if fcntl is not None:
                fcntl.flock(lf.fileno(), fcntl.LOCK_EX)
            try:
                return fn()
            finally:
                if fcntl is not None:
                    fcntl.flock(lf.fileno(), fcntl.LOCK_UN)

    def _read(self, job_id: str) -> Optional[Dict[str, Any]]:
        try:
            p = self._path(job_id)
        except ValueError:
            return None
        if not os.path.exists(p):
            return None
        try:
            with open(p, "r", encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            return None

    def _write(self, job: Dict[str, Any]) -> None:
        p = self._path(job["id"])
        tmp = p + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(job, f, default=str, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, p)

    def _all(self) -> List[Dict[str, Any]]:
        out = []
        for name in os.listdir(self.dir):
            if name.endswith(".json"):
                j = self._read(name[:-5])
                if j:
                    out.append(j)
        return out

    def _active_conflict(self, job, exclude):
        sig = job.get("settings_signature")
        if not sig or job.get("status") not in ACTIVE:
            return None
        for j in self._all():
            if j.get("id") != exclude and j.get("status") in ACTIVE and j.get("settings_signature") == sig:
                return _public(j)
        return None

    # -- async API -------------------------------------------------------------- #
    async def get(self, job_id):
        def op():
            j = self._read(job_id)
            return (_public(j), int(j.get("_version") or 0)) if j else None
        return await asyncio.to_thread(self._locked, op)

    async def get_status(self, job_id):
        r = await self.get(job_id)
        return {"status": r[0].get("status"), "worker_id": r[0].get("worker_id"), "version": r[1]} if r else None

    async def cas(self, job_id, version, job):
        def op():
            cur = self._read(job_id)
            if cur is None or int(cur.get("_version") or 0) != version:
                return None
            if cur.get("status") in ("COMPLETED", "CANCELLED") and job.get("status") != cur.get("status"):
                return None
            if job.get("status") in ACTIVE and (cur.get("status") not in ACTIVE
                                                or cur.get("settings_signature") != job.get("settings_signature")):
                dup = self._active_conflict(job, job_id)
                if dup:
                    raise DuplicateActive(dup)
            out = dict(job)
            out["_version"] = version + 1
            self._write(out)
            return _public(out), version + 1
        return await asyncio.to_thread(self._locked, op)

    async def create(self, job):
        def op():
            key = job.get("idempotency_key")
            if key:
                for j in self._all():
                    if j.get("idempotency_key") == key and j.get("admin_id") == job.get("admin_id"):
                        return _public(j), int(j.get("_version") or 0), False
            existing = self._read(job["id"])
            if existing:
                return _public(existing), int(existing.get("_version") or 0), False
            dup = self._active_conflict(job, job["id"])
            if dup:
                raise DuplicateActive(dup)
            out = dict(job)
            out["_version"] = 1
            self._write(out)
            return _public(out), 1, True
        return await asyncio.to_thread(self._locked, op)

    async def list(self, limit, active_only):
        def op():
            js = [_public(j) for j in self._all() if not active_only or j.get("status") in ACTIVE]
            js.sort(key=lambda j: j.get("created_at") or "", reverse=True)
            return js[:limit]
        return await asyncio.to_thread(self._locked, op)

    async def import_record(self, job):
        def op():
            if self._read(job["id"]):
                return False
            out = dict(job)
            out["_version"] = 1
            self._write(out)
            return True
        return await asyncio.to_thread(self._locked, op)


# --------------------------------------------------------------------------- #
# PostgreSQL through the repository (Supabase RPC; proposed migration 027)
# --------------------------------------------------------------------------- #
class PostgresJobBackend:
    """Delegates to repo.ai_job_get / ai_job_status / ai_job_cas / ai_job_create /
    ai_job_list / ai_job_import, which call the SQL functions of migration 027. The same
    functions are exercised against real PostgreSQL in tests/test_pg_generation_jobs.py."""

    def __init__(self, repo):
        self.repo = repo

    async def get(self, job_id):
        return await self.repo.ai_job_get(job_id)

    async def get_status(self, job_id):
        return await self.repo.ai_job_status(job_id)

    async def cas(self, job_id, version, job):
        return await self.repo.ai_job_cas(job_id, version, job)

    async def create(self, job):
        return await self.repo.ai_job_create(job)

    async def list(self, limit, active_only):
        return await self.repo.ai_job_list(limit, active_only)

    async def import_record(self, job):
        return await self.repo.ai_job_import(job)
