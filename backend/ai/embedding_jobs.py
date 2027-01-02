"""Durable database-backed embedding generation jobs (JOB-01).

The database (`public.embedding_jobs` with migration 048 RPCs) is the sole source
of truth for job state, worker leases, retries, cursor progress, and crash recovery.
In-process asyncio tasks are strictly optional latency kicks — never a durability
mechanism. If a worker process crashes or restarts, any expired-lease RUNNING job
or due QUEUED job is atomically re-claimed and resumed from `cursor_offset`.
"""
from __future__ import annotations

import asyncio
import logging
import os
import re
import socket
import time
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from . import registry
from .tasks.semantic_search import generate_embeddings_for_words

log = logging.getLogger("vocabist.embedding_jobs")

# Optional in-process wake-up tasks only (NOT durability).
_LOCAL_KICKS: set[asyncio.Task] = set()

DEFAULT_LEASE_SECONDS = 120
DEFAULT_MAX_ATTEMPTS = 3
DEFAULT_MAX_RETRY_AGE_S = 86400
DEFAULT_BATCH_SIZE = 20
MAX_ERROR_LEN = 400

_SECRET_RE = re.compile(
    r"(?i)(bearer\s+|(?:api[_-]?key|token|secret|password|authorization|dsn)\s*[=:]\s*|postgres(?:ql)?://)\S+"
)

# Columns guaranteed to exist on public.embedding_jobs (migration 009 + 048).
_DB_COLUMNS = frozenset({
    "id", "task", "status", "mode", "word_ids", "idempotency_key",
    "total_words", "processed", "successful", "failed", "skipped",
    "embedding_model", "embedding_version", "admin_id", "error",
    "worker_id", "claimed_at", "lease_expires_at",
    "attempt_count", "max_attempts", "next_attempt_at", "max_retry_age_s",
    "last_error_code", "last_error_retryable", "last_error_at",
    "recovery_count", "cursor_offset", "version", "metadata",
    "started_at", "completed_at", "created_at", "updated_at", "duration_ms",
})

# Legacy migration 009 columns for read/insert fallback checks.
_LEGACY_DB_COLUMNS = frozenset({
    "id", "status", "total_words", "processed", "successful", "failed", "skipped",
    "embedding_model", "embedding_version", "admin_id", "error",
    "started_at", "completed_at", "created_at", "duration_ms",
})

TERMINAL_STATUSES = frozenset({"COMPLETED", "PARTIAL", "FAILED", "CANCELLED"})


def _db_job_row(job: Dict[str, Any], *, legacy: bool = False) -> Dict[str, Any]:
    """Filter job dict to known database columns."""
    allowed = _LEGACY_DB_COLUMNS if legacy else _DB_COLUMNS
    return {k: v for k, v in job.items() if k in allowed}


def _now_dt(now: Optional[datetime] = None) -> datetime:
    if now is None:
        return datetime.now(timezone.utc)
    if now.tzinfo is None:
        return now.replace(tzinfo=timezone.utc)
    return now.astimezone(timezone.utc)


def _now_iso(now: Optional[datetime] = None) -> str:
    return _now_dt(now).isoformat()


def default_worker_id() -> str:
    return f"{socket.gethostname()[:24]}:{os.getpid()}:{uuid.uuid4().hex[:8]}"


def redact_error(text: Any, max_len: int = MAX_ERROR_LEN) -> str:
    raw = str(text or "").strip()
    if not raw:
        return ""
    cleaned = _SECRET_RE.sub(r"\1=[REDACTED]", raw)
    return cleaned[:max_len]


def backoff_seconds(attempt: int, *, base: float = 5.0, cap: float = 300.0) -> float:
    """Bounded exponential backoff for retryable failures (attempt is 1-based)."""
    exp = max(0, int(attempt) - 1)
    return min(cap, base * (2 ** exp))


def classify_error(exc: BaseException) -> Tuple[str, bool]:
    """Return (error_code, retryable) so permanent failures never loop endlessly."""
    name = type(exc).__name__
    msg = str(exc).lower()
    http_status = getattr(exc, "http_status", None) or getattr(exc, "status_code", None)
    if isinstance(http_status, int):
        if http_status in (408, 429, 500, 502, 503, 504):
            return f"HTTP_{http_status}", True
        if 400 <= http_status < 500:
            return f"HTTP_{http_status}", False

    if isinstance(exc, (TimeoutError, asyncio.TimeoutError, ConnectionError, OSError)):
        return name.upper(), True
    if isinstance(exc, (ValueError, KeyError, TypeError, PermissionError)):
        return name.upper(), False
    if any(k in msg for k in ("rate limit", "429", "timeout", "temporarily unavailable", "503", "502", "504", "connection reset")):
        return "TRANSIENT_PROVIDER_ERROR", True
    if any(k in msg for k in ("invalid api key", "unauthorized", "forbidden", "unknown embedding", "invalid mode", "401", "403", "400", "404")):
        return "PERMANENT_ERROR", False
    return f"ERROR_{name.upper()[:40]}", True


async def create_embedding_job(
    repo,
    *,
    mode: str = "missing",  # missing | stale | all | selected
    word_ids: Optional[List[str]] = None,
    model: Optional[str] = None,
    version: Optional[str] = None,
    admin_id: str,
    idempotency_key: Optional[str] = None,
    max_attempts: int = DEFAULT_MAX_ATTEMPTS,
    max_retry_age_s: int = DEFAULT_MAX_RETRY_AGE_S,
    kick_worker: bool = True,
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    """Persist a durable QUEUED embedding generation job in the database.

    The job is durable as soon as this function returns. ``kick_worker=True``
    schedules an optional in-process worker pass for low latency, but correctness
    and recovery never depend on that task surviving process restarts.
    """
    if mode not in ("missing", "stale", "all", "selected"):
        raise ValueError(f"Invalid embedding job mode: {mode!r}")
    if model is None or version is None:
        _, model, version, _ = registry.active_embedding_identity()
    registry.embedding_key_for(model, version)  # reject unknown identities up front

    ts = _now_dt(now)
    job_id = "emb_" + uuid.uuid4().hex[:12]
    clean_ids = list(dict.fromkeys(str(w) for w in (word_ids or []) if w)) or None
    job: Dict[str, Any] = {
        "id": job_id,
        "task": "embedding_generation",
        "status": "QUEUED",
        "mode": mode,
        "word_ids": clean_ids,
        "idempotency_key": idempotency_key.strip()[:128] if idempotency_key else None,
        "embedding_model": model,
        "embedding_version": version,
        "total_words": 0,
        "processed": 0,
        "successful": 0,
        "failed": 0,
        "skipped": 0,
        "admin_id": admin_id,
        "error": None,
        "worker_id": None,
        "claimed_at": None,
        "lease_expires_at": None,
        "attempt_count": 0,
        "max_attempts": max(1, min(20, int(max_attempts))),
        "next_attempt_at": ts.isoformat(),
        "max_retry_age_s": max(60, int(max_retry_age_s)),
        "last_error_code": None,
        "last_error_retryable": None,
        "last_error_at": None,
        "recovery_count": 0,
        "cursor_offset": 0,
        "version": 1,
        "metadata": {},
        "created_at": ts.isoformat(),
        "updated_at": ts.isoformat(),
        "started_at": None,
        "completed_at": None,
        "duration_ms": None,
    }

    # Database is the sole source of truth. Never silently discard insert failures.
    created_row, created, durable = await _persist_new_job(repo, job)
    created_row["durable"] = durable
    if not durable:
        created_row["durability_warning"] = "legacy_schema_no_048"
    log.info(
        "embedding_job.create id=%s created=%s durable=%s mode=%s model=%s version=%s idempotent=%s",
        created_row.get("id"), created, durable, mode, model, version, bool(job["idempotency_key"]),
    )

    if kick_worker and durable and created and created_row.get("status") == "QUEUED":
        try:
            task = asyncio.create_task(run_once(repo, job_id=created_row["id"]))
            _LOCAL_KICKS.add(task)
            task.add_done_callback(_LOCAL_KICKS.discard)
        except RuntimeError:
            # No running loop (e.g. called from sync harness); durable worker will claim it.
            pass
    return created_row


async def _persist_new_job(repo, job: Dict[str, Any]) -> Tuple[Dict[str, Any], bool, bool]:
    if hasattr(repo, "create_durable_embedding_job"):
        try:
            row, created = await repo.create_durable_embedding_job(_db_job_row(job))
            return row, created, True
        except NotImplementedError:
            pass
    # Legacy fallback (repo before migration 048 RPC): still fail closed on DB error,
    # and explicitly report durable=False so callers never assume crash-recovery durability.
    log.warning("embedding_job.legacy_fallback id=%s reason=migration_048_unavailable", job.get("id"))
    await repo.create_embedding_job(_db_job_row(job, legacy=True))
    return job, True, False


async def recover_expired_jobs(repo, *, now: Optional[datetime] = None) -> int:
    """Recover expired-lease RUNNING jobs or fail exhausted ones."""
    ts = _now_dt(now)
    if not hasattr(repo, "recover_expired_embedding_jobs"):
        return 0
    try:
        count = int(await repo.recover_expired_embedding_jobs(now=ts))
    except NotImplementedError:
        return 0
    if count:
        log.warning("embedding_job.recovered count=%d at=%s", count, ts.isoformat())
    return count


async def run_once(
    repo,
    *,
    worker_id: Optional[str] = None,
    job_id: Optional[str] = None,
    lease_seconds: int = DEFAULT_LEASE_SECONDS,
    batch_size: int = DEFAULT_BATCH_SIZE,
    now: Optional[datetime] = None,
) -> Optional[Dict[str, Any]]:
    """Atomically claim and execute at most one due/expired-lease embedding job.

    Returns the final job state patch dict (or None if no job was claimable or
    if a stale worker lost its lease/version fence).
    """
    wid = worker_id or default_worker_id()
    ts = _now_dt(now)
    start_time = time.monotonic()

    try:
        claimed = await _claim_job(repo, wid, lease_seconds=lease_seconds, now=ts, job_id=job_id)
    except NotImplementedError:
        log.warning("embedding_job.not_durable_no_048 worker=%s", wid)
        return None
    if not claimed:
        return None

    jid = claimed["id"]
    version = int(claimed.get("version") or 1)
    mode = claimed.get("mode") or "missing"
    word_ids = claimed.get("word_ids")
    model = claimed.get("embedding_model") or "nemotron-embed"
    version_str = claimed.get("embedding_version") or "v1"
    admin_id = claimed.get("admin_id") or ""
    attempt = int(claimed.get("attempt_count") or 1)
    max_attempts = int(claimed.get("max_attempts") or DEFAULT_MAX_ATTEMPTS)
    max_retry_age_s = int(claimed.get("max_retry_age_s") or DEFAULT_MAX_RETRY_AGE_S)
    cursor_offset = int(claimed.get("cursor_offset") or 0)
    processed = int(claimed.get("processed") or 0)
    successful = int(claimed.get("successful") or 0)
    failed = int(claimed.get("failed") or 0)
    skipped = int(claimed.get("skipped") or 0)
    created_at = _parse_dt(claimed.get("created_at")) or ts

    log.info(
        "embedding_job.claim id=%s worker=%s attempt=%d/%d recovery=%d cursor=%d version=%d",
        jid, wid, attempt, max_attempts, int(claimed.get("recovery_count") or 0), cursor_offset, version,
    )

    try:
        words = await _load_target_words(repo, mode=mode, word_ids=word_ids, model=model, version=version_str)
        total = len(words)

        ok, new_ver = await _heartbeat(repo, jid, wid, version, lease_seconds, {"total_words": total}, now=ts)
        if not ok:
            log.warning("embedding_job.fence_lost id=%s worker=%s version=%d phase=init", jid, wid, version)
            return None
        version = new_ver

        if total == 0 or cursor_offset >= total:
            duration = int((time.monotonic() - start_time) * 1000)
            patch = {
                "total_words": total,
                "processed": processed,
                "successful": successful,
                "failed": failed,
                "skipped": skipped,
                "cursor_offset": total,
                "duration_ms": duration,
                "completed_at": _now_iso(now),
            }
            fin_status = "COMPLETED" if failed == 0 else ("PARTIAL" if successful > 0 else "FAILED")
            ok, _ = await _finish(repo, jid, wid, version, fin_status, patch, now=ts)
            if not ok:
                log.warning("embedding_job.fence_lost id=%s worker=%s version=%d phase=empty_finish", jid, wid, version)
                return None
            return {**claimed, **patch, "status": fin_status}

        for i in range(cursor_offset, total, batch_size):
            batch = words[i:i + batch_size]
            result = await generate_embeddings_for_words(
                repo, batch,
                model=model, version=version_str,
                admin_id=admin_id, batch_size=batch_size,
            )
            processed += int(result.get("processed", 0))
            successful += int(result.get("successful", 0))
            failed += int(result.get("failed", 0))
            skipped += int(result.get("skipped", 0))
            next_cursor = min(total, i + len(batch))

            hb_patch = {
                "total_words": total,
                "processed": processed,
                "successful": successful,
                "failed": failed,
                "skipped": skipped,
                "cursor_offset": next_cursor,
            }
            ok, new_ver = await _heartbeat(repo, jid, wid, version, lease_seconds, hb_patch, now=_now_dt(now))
            if not ok:
                log.warning(
                    "embedding_job.fence_lost id=%s worker=%s version=%d cursor=%d",
                    jid, wid, version, next_cursor,
                )
                return None
            version = new_ver
            cursor_offset = next_cursor

        duration = int((time.monotonic() - start_time) * 1000)
        final_status = "COMPLETED" if failed == 0 else ("PARTIAL" if successful > 0 else "FAILED")
        fin_patch = {
            "total_words": total,
            "processed": processed,
            "successful": successful,
            "failed": failed,
            "skipped": skipped,
            "cursor_offset": cursor_offset,
            "duration_ms": duration,
            "completed_at": _now_iso(now),
        }
        ok, new_ver = await _finish(repo, jid, wid, version, final_status, fin_patch, now=_now_dt(now))
        if not ok:
            log.warning("embedding_job.fence_lost id=%s worker=%s version=%d phase=finish", jid, wid, version)
            return None
        log.info(
            "embedding_job.finish id=%s status=%s processed=%d successful=%d failed=%d skipped=%d duration_ms=%d",
            jid, final_status, processed, successful, failed, skipped, duration,
        )
        return {**claimed, **fin_patch, "status": final_status, "version": new_ver}

    except Exception as exc:
        err_code, retryable = classify_error(exc)
        err_msg = redact_error(f"{type(exc).__name__}: {exc}")
        err_ts = _now_dt(now)
        age_s = (err_ts - created_at).total_seconds()
        can_retry = retryable and (attempt < max_attempts) and (age_s < max_retry_age_s)
        duration = int((time.monotonic() - start_time) * 1000)

        if can_retry:
            delay = backoff_seconds(attempt)
            next_at = err_ts + timedelta(seconds=delay)
            retry_patch = {
                "processed": processed,
                "successful": successful,
                "failed": failed,
                "skipped": skipped,
                "cursor_offset": cursor_offset,
                "duration_ms": duration,
                "error": err_msg,
                "last_error_code": err_code,
                "last_error_retryable": True,
                "last_error_at": err_ts.isoformat(),
                "next_attempt_at": next_at.isoformat(),
            }
            ok, new_ver = await _finish(repo, jid, wid, version, "QUEUED", retry_patch, now=err_ts)
            if not ok:
                log.warning("embedding_job.fence_lost id=%s worker=%s version=%d phase=retry", jid, wid, version)
                return None
            log.warning(
                "embedding_job.retry id=%s attempt=%d/%d code=%s delay_s=%.1f err=%s",
                jid, attempt, max_attempts, err_code, delay, err_msg,
            )
            return {**claimed, **retry_patch, "status": "QUEUED", "version": new_ver}

        fail_patch = {
            "processed": processed,
            "successful": successful,
            "failed": failed,
            "skipped": skipped,
            "cursor_offset": cursor_offset,
            "duration_ms": duration,
            "completed_at": err_ts.isoformat(),
            "error": err_msg,
            "last_error_code": err_code if not retryable else (
                "MAX_RETRY_AGE_EXCEEDED" if age_s >= max_retry_age_s else "MAX_ATTEMPTS_EXCEEDED"
            ),
            "last_error_retryable": False,
            "last_error_at": err_ts.isoformat(),
        }
        ok, new_ver = await _finish(repo, jid, wid, version, "FAILED", fail_patch, now=err_ts)
        if not ok:
            log.warning("embedding_job.fence_lost id=%s worker=%s version=%d phase=fail", jid, wid, version)
            return None
        log.error(
            "embedding_job.failed id=%s attempt=%d/%d code=%s err=%s",
            jid, attempt, max_attempts, fail_patch["last_error_code"], err_msg,
        )
        return {**claimed, **fail_patch, "status": "FAILED", "version": new_ver}


async def _claim_job(repo, worker_id: str, *, lease_seconds: int, now: datetime, job_id: Optional[str]):
    return await repo.claim_embedding_job(
        worker_id=worker_id, lease_seconds=lease_seconds, now=now, job_id=job_id
    )


async def _heartbeat(repo, job_id: str, worker_id: str, expected_version: int, lease_seconds: int,
                     patch: Dict[str, Any], *, now: datetime) -> Tuple[bool, int]:
    ok, new_ver = await repo.heartbeat_embedding_job(
        job_id=job_id, worker_id=worker_id, expected_version=expected_version,
        lease_seconds=lease_seconds, patch=patch, now=now,
    )
    return bool(ok), int(new_ver if new_ver is not None else expected_version)


async def _finish(repo, job_id: str, worker_id: str, expected_version: int, status: str,
                  patch: Dict[str, Any], *, now: datetime) -> Tuple[bool, int]:
    ok, new_ver = await repo.finish_embedding_job(
        job_id=job_id, worker_id=worker_id, expected_version=expected_version,
        status=status, patch=patch, now=now,
    )
    return bool(ok), int(new_ver if new_ver is not None else expected_version)


async def _load_target_words(repo, *, mode: str, word_ids: Optional[List[str]], model: str, version: str) -> List[Dict[str, Any]]:
    if mode == "selected" and word_ids:
        return await repo.find_words_by_ids(word_ids)
    if mode == "all":
        return await repo.find_published_words()
    if mode == "stale":
        return await _get_stale_words(repo, model, version)
    return await _get_words_missing_embeddings(repo, model, version)


def _parse_dt(val: Any) -> Optional[datetime]:
    if isinstance(val, datetime):
        return val if val.tzinfo else val.replace(tzinfo=timezone.utc)
    if isinstance(val, str) and val.strip():
        try:
            dt = datetime.fromisoformat(val.replace("Z", "+00:00"))
            return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        except ValueError:
            return None
    return None


async def _get_words_missing_embeddings(repo, model: str, version: str) -> List[Dict[str, Any]]:
    """Get published words that don't have embeddings yet."""
    all_published = await repo.find_published_words()
    embedded_ids = await repo.get_embedded_word_ids(model, version)
    return [w for w in all_published if w["id"] not in embedded_ids]


async def _get_stale_words(repo, model: str, version: str) -> List[Dict[str, Any]]:
    """Get words whose embedding content_hash doesn't match current content."""
    from .tasks.semantic_search import build_embedding_text, content_hash
    all_published = await repo.find_published_words()
    embeddings = await repo.get_all_embedding_hashes(model, version)
    hash_map = {e["word_id"]: e.get("content_hash", "") for e in embeddings}

    stale = []
    for w in all_published:
        current_hash = content_hash(build_embedding_text(w))
        stored_hash = hash_map.get(w["id"], "")
        if stored_hash and stored_hash != current_hash:
            stale.append(w)
    return stale
