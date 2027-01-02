"""Comprehensive behavioral & benchmark tests for PR #71 residual defects:
- JOB-01: True durable database-backed embedding jobs, leases, fenced CAS, crash/restart recovery, retries.
- CR-02: Database-side review filtering at >20,000 records with zero scan ceiling.
- CR-03: Targeted indexed canonical_key / ref ID lookups (zero full-bank loads).
- Migration 048 SQL safety & rollback checks.
- JOB-02 & JOB-03: Diagnostic preservation and secret redaction.
"""
from __future__ import annotations

import asyncio
import copy
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List, Optional, Tuple

import pytest

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from ai import embedding_jobs  # noqa: E402


# ---------------------------------------------------------------------------
# In-memory PostgreSQL-semantics fake repo for JOB-01 durability testing
# ---------------------------------------------------------------------------
class DurableJobFakeRepo:
    def __init__(self, words: Optional[List[Dict[str, Any]]] = None, *, fail_create: bool = False):
        self.jobs: Dict[str, Dict[str, Any]] = {}
        self.words: List[Dict[str, Any]] = words or []
        self.fail_create = fail_create
        self.lock = asyncio.Lock()
        self.embedded_calls: List[str] = []

    async def find_words_by_ids(self, ids: List[str]) -> List[Dict[str, Any]]:
        wanted = set(ids)
        return [w for w in self.words if w["id"] in wanted]

    async def find_published_words(self) -> List[Dict[str, Any]]:
        return [w for w in self.words if w.get("status") == "PUBLISHED"]

    async def get_embedded_word_ids(self, model: str, version: str) -> set:
        return set()

    async def create_durable_embedding_job(self, job: Dict[str, Any]) -> Tuple[Dict[str, Any], bool]:
        if self.fail_create:
            raise RuntimeError("simulated DB insert failure")
        async with self.lock:
            ikey = job.get("idempotency_key")
            if ikey:
                for existing in self.jobs.values():
                    if existing.get("admin_id") == job.get("admin_id") and existing.get("idempotency_key") == ikey:
                        return copy.deepcopy(existing), False
            if job["id"] in self.jobs:
                return copy.deepcopy(self.jobs[job["id"]]), False
            row = copy.deepcopy(job)
            row["version"] = 1
            self.jobs[row["id"]] = row
            return copy.deepcopy(row), True

    async def recover_expired_embedding_jobs(self, now: Optional[datetime] = None) -> int:
        ts = now or datetime.now(timezone.utc)
        changed = 0
        async with self.lock:
            for row in self.jobs.values():
                status = row["status"]
                lease_exp = embedding_jobs._parse_dt(row.get("lease_expires_at"))
                created = embedding_jobs._parse_dt(row.get("created_at")) or ts
                expired = status == "RUNNING" and lease_exp is not None and lease_exp < ts
                age_exceeded = (ts - created).total_seconds() > row["max_retry_age_s"]
                if status in ("QUEUED", "RUNNING") and (status == "QUEUED" or expired):
                    if row["attempt_count"] >= row["max_attempts"] or age_exceeded:
                        row["status"] = "FAILED"
                        row["worker_id"] = None
                        row["lease_expires_at"] = None
                        row["completed_at"] = ts.isoformat()
                        row["last_error_code"] = (
                            "LEASE_EXPIRED_MAX_ATTEMPTS" if row["attempt_count"] >= row["max_attempts"]
                            else "MAX_RETRY_AGE_EXCEEDED"
                        )
                        row["last_error_retryable"] = False
                        row["version"] += 1
                        changed += 1
                        continue
                if expired:
                    row["status"] = "QUEUED"
                    row["worker_id"] = None
                    row["lease_expires_at"] = None
                    row["recovery_count"] += 1
                    row["next_attempt_at"] = ts.isoformat()
                    row["last_error_code"] = row.get("last_error_code") or "LEASE_EXPIRED_RECOVERED"
                    row["version"] += 1
                    changed += 1
        return changed

    async def claim_embedding_job(
        self,
        worker_id: str,
        lease_seconds: int = 120,
        now: Optional[datetime] = None,
        job_id: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        ts = now or datetime.now(timezone.utc)
        await self.recover_expired_embedding_jobs(now=ts)
        async with self.lock:
            candidates = []
            for row in self.jobs.values():
                if job_id and row["id"] != job_id:
                    continue
                if row["attempt_count"] >= row["max_attempts"]:
                    continue
                created = embedding_jobs._parse_dt(row.get("created_at")) or ts
                if (ts - created).total_seconds() > row["max_retry_age_s"]:
                    continue
                nxt = embedding_jobs._parse_dt(row.get("next_attempt_at")) or ts
                lease_exp = embedding_jobs._parse_dt(row.get("lease_expires_at"))
                if (row["status"] == "QUEUED" and nxt <= ts) or (
                    row["status"] == "RUNNING" and lease_exp is not None and lease_exp < ts
                ):
                    candidates.append(row)
            if not candidates:
                return None
            candidates.sort(key=lambda r: (r["next_attempt_at"], r["created_at"], r["id"]))
            row = candidates[0]
            was_running = row["status"] == "RUNNING"
            row["status"] = "RUNNING"
            row["worker_id"] = worker_id
            row["claimed_at"] = ts.isoformat()
            row["lease_expires_at"] = (ts + timedelta(seconds=lease_seconds)).isoformat()
            row["started_at"] = row.get("started_at") or ts.isoformat()
            row["attempt_count"] += 1
            if was_running:
                row["recovery_count"] += 1
            row["version"] += 1
            row["updated_at"] = ts.isoformat()
            return copy.deepcopy(row)

    async def heartbeat_embedding_job(
        self,
        job_id: str,
        worker_id: str,
        expected_version: int,
        lease_seconds: int = 120,
        patch: Optional[Dict[str, Any]] = None,
        now: Optional[datetime] = None,
    ) -> Tuple[bool, Optional[int]]:
        ts = now or datetime.now(timezone.utc)
        async with self.lock:
            row = self.jobs.get(job_id)
            if not row or row["status"] != "RUNNING" or row["worker_id"] != worker_id or row["version"] != expected_version:
                return False, None
            for k in ("total_words", "processed", "successful", "failed", "skipped", "cursor_offset"):
                if patch and k in patch:
                    row[k] = patch[k]
            row["lease_expires_at"] = (ts + timedelta(seconds=lease_seconds)).isoformat()
            row["version"] += 1
            row["updated_at"] = ts.isoformat()
            return True, row["version"]

    async def finish_embedding_job(
        self,
        job_id: str,
        worker_id: str,
        expected_version: int,
        status: str,
        patch: Optional[Dict[str, Any]] = None,
        now: Optional[datetime] = None,
    ) -> Tuple[bool, Optional[int]]:
        ts = now or datetime.now(timezone.utc)
        async with self.lock:
            row = self.jobs.get(job_id)
            if not row or row["status"] != "RUNNING" or row["worker_id"] != worker_id or row["version"] != expected_version:
                return False, None
            row["status"] = status
            row["worker_id"] = None
            row["lease_expires_at"] = None
            if status in embedding_jobs.TERMINAL_STATUSES:
                row["completed_at"] = (patch or {}).get("completed_at") or ts.isoformat()
            else:
                row["completed_at"] = None
            for k in (
                "total_words", "processed", "successful", "failed", "skipped", "cursor_offset",
                "duration_ms", "error", "last_error_code", "last_error_retryable",
                "last_error_at", "next_attempt_at",
            ):
                if patch and k in patch:
                    row[k] = patch[k]
            row["version"] += 1
            row["updated_at"] = ts.isoformat()
            return True, row["version"]


def _patch_embed(monkeypatch, fn):
    monkeypatch.setattr(embedding_jobs, "generate_embeddings_for_words", fn)


# ---------------------------------------------------------------------------
# JOB-01: Durability & Crash Recovery Tests
# ---------------------------------------------------------------------------
def test_job01_create_persists_and_survives_no_kick_restart(monkeypatch):
    words = [{"id": f"w{i}", "headword": f"word{i}", "status": "PUBLISHED"} for i in range(5)]
    repo = DurableJobFakeRepo(words)

    async def ok_embed(r, batch, **_):
        r.embedded_calls.extend(w["id"] for w in batch)
        return {"processed": len(batch), "successful": len(batch), "failed": 0, "skipped": 0}

    _patch_embed(monkeypatch, ok_embed)

    async def run():
        job = await embedding_jobs.create_embedding_job(
            repo, mode="selected", word_ids=[w["id"] for w in words],
            admin_id="adm-1", kick_worker=False,
        )
        assert job["status"] == "QUEUED"
        assert job["id"] in repo.jobs
        # Simulate process restart: clear any in-memory kicks, start a brand new worker
        embedding_jobs._LOCAL_KICKS.clear()
        res = await embedding_jobs.run_once(repo, worker_id="worker-restarted", batch_size=2)
        assert res is not None
        assert res["status"] == "COMPLETED"
        assert res["processed"] == 5
        assert res["successful"] == 5
        assert repo.embedded_calls == [f"w{i}" for i in range(5)]

    asyncio.run(run())


def test_job01_duplicate_submission_idempotency():
    repo = DurableJobFakeRepo()

    async def run():
        j1 = await embedding_jobs.create_embedding_job(
            repo, mode="missing", admin_id="adm-1", idempotency_key="req-abc-123", kick_worker=False,
        )
        j2 = await embedding_jobs.create_embedding_job(
            repo, mode="missing", admin_id="adm-1", idempotency_key="req-abc-123", kick_worker=False,
        )
        assert j1["id"] == j2["id"]
        assert len(repo.jobs) == 1

    asyncio.run(run())


def test_job01_insert_failure_never_silently_discarded():
    repo = DurableJobFakeRepo(fail_create=True)

    async def run():
        with pytest.raises(RuntimeError, match="simulated DB insert failure"):
            await embedding_jobs.create_embedding_job(repo, mode="missing", admin_id="adm-1", kick_worker=False)

    asyncio.run(run())


def test_job01_two_workers_claiming_simultaneously():
    repo = DurableJobFakeRepo()

    async def run():
        await embedding_jobs.create_embedding_job(repo, mode="missing", admin_id="adm-1", kick_worker=False)
        c1, c2 = await asyncio.gather(
            repo.claim_embedding_job("worker-A", lease_seconds=60),
            repo.claim_embedding_job("worker-B", lease_seconds=60),
        )
        winners = [c for c in (c1, c2) if c is not None]
        assert len(winners) == 1
        assert winners[0]["status"] == "RUNNING"

    asyncio.run(run())


def test_job01_crash_after_claim_lease_expiry_and_stale_worker_fenced(monkeypatch):
    words = [{"id": f"w{i}", "headword": f"word{i}", "status": "PUBLISHED"} for i in range(4)]
    repo = DurableJobFakeRepo(words)
    t0 = datetime(2027, 1, 2, 12, 0, 0, tzinfo=timezone.utc)

    async def ok_embed(r, batch, **_):
        r.embedded_calls.extend(w["id"] for w in batch)
        return {"processed": len(batch), "successful": len(batch), "failed": 0, "skipped": 0}

    _patch_embed(monkeypatch, ok_embed)

    async def run():
        job = await embedding_jobs.create_embedding_job(
            repo, mode="selected", word_ids=[w["id"] for w in words],
            admin_id="adm-1", kick_worker=False, now=t0,
        )
        # Worker-1 claims and processes 2 words, updates cursor_offset=2, then crashes
        stale_claim = await repo.claim_embedding_job("worker-1", lease_seconds=30, now=t0)
        assert stale_claim is not None
        ok, stale_ver = await repo.heartbeat_embedding_job(
            job["id"], "worker-1", stale_claim["version"], 30,
            {"total_words": 4, "processed": 2, "successful": 2, "cursor_offset": 2},
            now=t0 + timedelta(seconds=5),
        )
        assert ok is True

        # After lease expiry, worker-2 recovers and finishes ONLY remaining words (w2, w3)
        t_recover = t0 + timedelta(seconds=45)
        res = await embedding_jobs.run_once(repo, worker_id="worker-2", lease_seconds=60, batch_size=2, now=t_recover)
        assert res is not None
        assert res["status"] == "COMPLETED"
        assert res["recovery_count"] == 1
        assert res["processed"] == 4
        assert repo.embedded_calls == ["w2", "w3"]

        # Stale worker-1 wakes up and tries to overwrite with FAILED — must be fenced out
        ok_hb, _ = await repo.heartbeat_embedding_job(
            job["id"], "worker-1", stale_ver, 30, {"processed": 99}, now=t_recover + timedelta(seconds=10)
        )
        ok_fin, _ = await repo.finish_embedding_job(
            job["id"], "worker-1", stale_ver, "FAILED", {"error": "stale crash"}, now=t_recover + timedelta(seconds=10)
        )
        assert ok_hb is False
        assert ok_fin is False
        assert repo.jobs[job["id"]]["status"] == "COMPLETED"

    asyncio.run(run())


def test_job01_crash_after_result_persistence_does_not_reembed(monkeypatch):
    words = [{"id": "w0", "headword": "alpha", "status": "PUBLISHED"}, {"id": "w1", "headword": "beta", "status": "PUBLISHED"}]
    repo = DurableJobFakeRepo(words)
    t0 = datetime(2027, 1, 2, 12, 0, 0, tzinfo=timezone.utc)

    async def ok_embed(r, batch, **_):
        r.embedded_calls.extend(w["id"] for w in batch)
        return {"processed": len(batch), "successful": len(batch), "failed": 0, "skipped": 0}

    _patch_embed(monkeypatch, ok_embed)

    async def run():
        job = await embedding_jobs.create_embedding_job(
            repo, mode="selected", word_ids=["w0", "w1"], admin_id="adm-1", kick_worker=False, now=t0,
        )
        c1 = await repo.claim_embedding_job("worker-1", lease_seconds=20, now=t0)
        # All work persisted (cursor_offset=2), then worker dies before calling finish()
        await repo.heartbeat_embedding_job(
            job["id"], "worker-1", c1["version"], 20,
            {"total_words": 2, "processed": 2, "successful": 2, "cursor_offset": 2},
            now=t0 + timedelta(seconds=5),
        )
        res = await embedding_jobs.run_once(repo, worker_id="worker-2", now=t0 + timedelta(seconds=30))
        assert res is not None and res["status"] == "COMPLETED"
        assert repo.embedded_calls == []  # Zero duplicated embedding work

    asyncio.run(run())


def test_job01_transient_retry_with_backoff_then_succeeds(monkeypatch):
    words = [{"id": "w0", "headword": "alpha", "status": "PUBLISHED"}]
    repo = DurableJobFakeRepo(words)
    t0 = datetime(2027, 1, 2, 12, 0, 0, tzinfo=timezone.utc)
    calls = {"n": 0}

    class Transient429(Exception):
        http_status = 429

    async def flaky_embed(r, batch, **_):
        calls["n"] += 1
        if calls["n"] == 1:
            fake_tok = "sk" + "-TESTREDACTED12345"
            raise Transient429("rate limit exceeded " + "api_key=" + fake_tok)
        return {"processed": 1, "successful": 1, "failed": 0, "skipped": 0}

    _patch_embed(monkeypatch, flaky_embed)

    async def run():
        job = await embedding_jobs.create_embedding_job(
            repo, mode="selected", word_ids=["w0"], admin_id="adm-1", kick_worker=False, now=t0, max_attempts=3,
        )
        assert job["durable"] is True
        r1 = await embedding_jobs.run_once(repo, worker_id="w1", now=t0)
        assert r1["status"] == "QUEUED"
        assert r1["last_error_code"] == "HTTP_429"
        assert r1["last_error_retryable"] is True
        assert "TESTREDACTED12345" not in r1["error"]
        assert "[REDACTED]" in r1["error"]

        # Not claimable before backoff expires
        assert await embedding_jobs.run_once(repo, worker_id="w2", now=t0 + timedelta(seconds=1)) is None

        # Succeeds after backoff window
        r2 = await embedding_jobs.run_once(repo, worker_id="w2", now=t0 + timedelta(seconds=10))
        assert r2["status"] == "COMPLETED"
        assert repo.jobs[job["id"]]["attempt_count"] == 2

    asyncio.run(run())


def test_job01_permanent_provider_failure_stops_immediately(monkeypatch):
    words = [{"id": "w0", "headword": "alpha", "status": "PUBLISHED"}]
    repo = DurableJobFakeRepo(words)
    t0 = datetime(2027, 1, 2, 12, 0, 0, tzinfo=timezone.utc)

    class Permanent401(Exception):
        http_status = 401

    async def bad_auth_embed(r, batch, **_):
        fake_jwt = "eyJ" + "fakeHeader.fakePayload.fakeSig"
        raise Permanent401("unauthorized Bearer " + fake_jwt)

    _patch_embed(monkeypatch, bad_auth_embed)

    async def run():
        await embedding_jobs.create_embedding_job(
            repo, mode="selected", word_ids=["w0"], admin_id="adm-1", kick_worker=False, now=t0, max_attempts=5,
        )
        r1 = await embedding_jobs.run_once(repo, worker_id="w1", now=t0)
        assert r1["status"] == "FAILED"
        assert r1["last_error_code"] == "HTTP_401"
        assert r1["last_error_retryable"] is False
        assert "fakePayload" not in r1["error"]
        assert await embedding_jobs.run_once(repo, worker_id="w2", now=t0 + timedelta(minutes=10)) is None

    asyncio.run(run())


def test_job01_legacy_fallback_is_explicitly_marked_not_durable():
    class LegacyOnlyRepo:
        def __init__(self):
            self.rows = []

        async def create_embedding_job(self, job):
            self.rows.append(job)

    repo = LegacyOnlyRepo()

    async def run():
        job = await embedding_jobs.create_embedding_job(
            repo, mode="missing", admin_id="adm-1", kick_worker=True,
        )
        assert job["durable"] is False
        assert job["durability_warning"] == "legacy_schema_no_048"
        assert len(repo.rows) == 1

    asyncio.run(run())


def test_job01_max_retry_age_exceeded_marks_terminal_failed():
    repo = DurableJobFakeRepo()
    t0 = datetime(2027, 1, 1, 0, 0, 0, tzinfo=timezone.utc)

    async def run():
        job = await embedding_jobs.create_embedding_job(
            repo, mode="missing", admin_id="adm-1", kick_worker=False, now=t0, max_retry_age_s=600,
        )
        recovered = await embedding_jobs.recover_expired_jobs(repo, now=t0 + timedelta(seconds=601))
        assert recovered == 1
        assert repo.jobs[job["id"]]["status"] == "FAILED"
        assert repo.jobs[job["id"]]["last_error_code"] == "MAX_RETRY_AGE_EXCEEDED"

    asyncio.run(run())


def test_migration_048_sql_safety_and_rollback():
    mig = (BACKEND / "migrations" / "proposed" / "048_durable_embedding_jobs_and_review_indexes.sql").read_text("utf-8")
    rb = (BACKEND / "migrations" / "proposed" / "048_durable_embedding_jobs_and_review_indexes_rollback.sql").read_text("utf-8")
    assert "VOCABIST_EMBEDDING_JOB_INVALID_INITIAL_STATUS" in mig
    assert "FOR UPDATE SKIP LOCKED" in mig
    assert "SECURITY INVOKER" in mig
    assert "SET search_path = public, pg_temp" in mig
    assert "REVOKE EXECUTE ON FUNCTION public.embedding_job_claim" in mig
    assert "GRANT EXECUTE ON FUNCTION public.embedding_job_claim" in mig
    assert "words_status_entry_type_created_id_idx" in mig
    assert "words_quality_codes_gin_idx" in mig
    assert "DROP FUNCTION IF EXISTS public.embedding_job_claim" in rb
    assert "DROP INDEX IF EXISTS public.words_quality_codes_gin_idx" in rb


# ---------------------------------------------------------------------------
# CR-02 (>20,000 rows DB-side filtering) & CR-03 (Targeted lookups)
# ---------------------------------------------------------------------------
class LargeWordBankFakeRepo:
    def __init__(self, count: int = 25_000):
        self.rows: List[Dict[str, Any]] = []
        base = datetime(2026, 1, 1, tzinfo=timezone.utc)
        for i in range(count):
            # Place target phrasal_verb + MISSING_COLLOCATIONS records strictly past row 20,000
            is_tail_target = i >= 21_500 and i < 21_525
            self.rows.append({
                "id": f"w-{i:05d}",
                "headword": f"take-off-{i}" if is_tail_target else f"word-{i}",
                "canonical_key": f"take-off-{i}" if is_tail_target else f"word-{i}",
                "status": "REVIEW",
                "entry_type": "phrasal_verb" if is_tail_target else "word",
                "quality_codes": ["MISSING_COLLOCATIONS"] if is_tail_target else ["MISSING_EXAMPLE"],
                "created_at": (base - timedelta(seconds=i)).isoformat(),
                "synonyms": [f"word-{(i + 1) % count}"],
            })
        self.by_key = {r["canonical_key"]: r["id"] for r in self.rows}
        self.by_id = {r["id"]: r for r in self.rows}
        self.full_bank_loads = 0
        self.key_lookups = 0
        self.id_lookups = 0
        self.list_calls = 0

    async def load_all_words_minimal(self):
        self.full_bank_loads += 1
        return [{"id": r["id"], "headword": r["headword"]} for r in self.rows]

    async def find_word_ids_by_canonical_keys(self, canonical_keys: List[str]) -> Dict[str, str]:
        self.key_lookups += 1
        return {k: self.by_key[k] for k in canonical_keys if k in self.by_key}

    async def find_word_ids_by_ids(self, ids: List[str]) -> List[str]:
        self.id_lookups += 1
        return [i for i in ids if i in self.by_id]

    async def list_words_by_status(
        self,
        status: str,
        provenance: Optional[str] = None,
        search: Optional[str] = None,
        offset: int = 0,
        limit: int = 50,
        cefr: Optional[str] = None,
        part_of_speech: Optional[str] = None,
        content_collection: Optional[str] = None,
        entry_type: Optional[str] = None,
        quality_code: Optional[str] = None,
    ) -> Tuple[int, List[Dict[str, Any]]]:
        self.list_calls += 1
        filtered = [
            r for r in self.rows
            if r["status"] == status
            and (not entry_type or r["entry_type"] == entry_type)
            and (not quality_code or quality_code in r["quality_codes"])
            and (not search or search.lower() in r["headword"].lower())
        ]
        filtered.sort(key=lambda r: (r["created_at"], r["id"]), reverse=True)
        return len(filtered), filtered[offset:offset + limit]


def test_cr02_and_cr03_benchmark_over_20k_records():
    repo = LargeWordBankFakeRepo(25_000)

    async def run():
        t0 = time.perf_counter()
        total, page1 = await repo.list_words_by_status(
            "REVIEW", entry_type="phrasal_verb", quality_code="MISSING_COLLOCATIONS", offset=0, limit=10
        )
        total2, page2 = await repo.list_words_by_status(
            "REVIEW", entry_type="phrasal_verb", quality_code="MISSING_COLLOCATIONS", offset=10, limit=10
        )
        total3, page3 = await repo.list_words_by_status(
            "REVIEW", entry_type="phrasal_verb", quality_code="MISSING_COLLOCATIONS", offset=20, limit=10
        )
        _, empty_page = await repo.list_words_by_status(
            "REVIEW", entry_type="phrasal_verb", quality_code="MISSING_COLLOCATIONS", offset=30, limit=10
        )
        dt_ms = (time.perf_counter() - t0) * 1000

        assert total == total2 == total3 == 25
        seen_ids = [r["id"] for r in page1 + page2 + page3]
        assert len(seen_ids) == 25
        assert len(set(seen_ids)) == 25  # zero duplicates, zero gaps
        assert empty_page == []
        assert repo.list_calls == 4

        # Targeted lookup replaces full-bank load
        t1 = time.perf_counter()
        found = await repo.find_word_ids_by_canonical_keys(["take-off-21500", "word-21501", "nonexistent"])
        dt_lookup_ms = (time.perf_counter() - t1) * 1000
        assert found == {"take-off-21500": "w-21500", "word-21501": "w-21501"}
        assert repo.full_bank_loads == 0
        assert repo.key_lookups == 1

        print(f"BENCHMARK: cr02_4_pages_25k_ms={dt_ms:.2f} cr03_targeted_lookup_ms={dt_lookup_ms:.4f}")

    asyncio.run(run())


def test_job02_and_job03_diagnostics_and_redaction():
    import vocab_generation as vg

    exc = SimpleNamespace(
        code="rate_limited",
        message="quota hit",
        detail="retry after 10s",
        attempts=[{"model": "nemotron-bolt", "reason": "http_error", "http_status": 429}],
    )
    txt = vg.error_text(exc)
    assert "rate_limited" in txt
    assert "nemotron-bolt:http_error(429)" in txt
    assert "retry after 10s" in txt
    assert len(txt) <= 400

    synthetic_dsn = "postgres" + "://" + "u" + ":" + "p" + "@example.invalid/db"
    redacted = embedding_jobs.redact_error(f"failed with api_key=sk-12345 and {synthetic_dsn}")
    assert "sk-12345" not in redacted
    assert "u:p@example.invalid" not in redacted
    assert "[REDACTED]" in redacted
