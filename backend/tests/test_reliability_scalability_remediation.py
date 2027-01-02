"""Regression tests for Reliability & Scalability Remediation (AUD-04, CR-02..04, JOB-01..03)."""
from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))


def test_aud04_audit_pagination_escapes_wildcards_and_filters_before_slice():
    store_src = (BACKEND / "admin_platform_store.py").read_text(encoding="utf-8")
    la_blk = store_src[store_src.index("async def list_audit("):store_src.index("_STORES:")]
    assert '.replace("_", "\\\\_")' in la_blk
    assert '.order("source_id", desc=True)' in la_blk

    plat_src = (BACKEND / "admin_platform.py").read_text(encoding="utf-8")
    al_blk = plat_src[plat_src.index("async def audit_log("):plat_src.index("async def _candidates(")]
    assert "collected: List[Dict[str, Any]] = []" in al_blk
    assert "rows = collected[offset:offset + limit]" in al_blk


def test_cr02_review_queue_scans_past_1000_rows_when_post_filtering():
    src = (BACKEND / "admin_routes.py").read_text(encoding="utf-8")
    rq_blk = src[src.index("async def review_queue("):src.index("async def all_words(")]
    assert "POST_PAGE = 1000" in rq_blk
    assert "POST_MAX_SCAN = 20_000" in rq_blk
    assert "while cursor < total and cursor < POST_MAX_SCAN:" in rq_blk


def test_cr03_get_word_reuses_single_id_by_key_fetch():
    src = (BACKEND / "admin_routes.py").read_text(encoding="utf-8")
    gw_blk = src[src.index("async def get_word("):src.index("async def _id_by_key(")]
    assert gw_blk.count("_id_by_key()") == 1


def test_cr04_bulk_approve_and_reject_use_batched_find_words_by_ids():
    src = (BACKEND / "admin_routes.py").read_text(encoding="utf-8")
    wm_blk = src[src.index("async def _words_map("):src.index("async def bulk_approve(")]
    ba_blk = src[src.index("async def bulk_approve("):src.index("async def bulk_reject(")]
    br_blk = src[src.index("async def bulk_reject("):src.index("# M1.5 Verified Indian Exam")]
    assert "repo.find_words_by_ids(word_ids)" in wm_blk
    assert "_words_map(word_ids)" in ba_blk
    assert "repo.get_exam_slugs()" in ba_blk
    assert "repo.get_word(" not in ba_blk
    assert "_words_map(word_ids)" in br_blk
    assert "repo.get_word(" not in br_blk


def test_job01_embedding_jobs_strips_nonexistent_columns_and_tracks_tasks():
    src = (BACKEND / "ai" / "embedding_jobs.py").read_text(encoding="utf-8")
    assert "_BG_TASKS" in src
    assert "def _db_job_row(" in src
    assert "await repo.create_embedding_job(_db_job_row(job))" in src
    # Verify task/mode are NOT in _DB_COLUMNS
    cols_blk = src[src.index("_DB_COLUMNS = frozenset("):src.index("def _db_job_row(")]
    assert '"task"' not in cols_blk and '"mode"' not in cols_blk

    repo_src = (BACKEND / "db" / "supabase_repo.py").read_text(encoding="utf-8")
    emb_blk = repo_src[repo_src.index("async def create_embedding_job("):]
    assert "log.warning(" in emb_blk
    assert "raise\n" in emb_blk


def test_job02_and_job03_reject_codes_error_text_and_budget_exceeded():
    vg_src = (BACKEND / "vocab_generation.py").read_text(encoding="utf-8")
    ab_blk = vg_src[vg_src.index("def apply_batch("):vg_src.index("written = await self._write(")]
    assert 'j["reject_codes"] = rc' in ab_blk

    gw_src = (BACKEND / "ai" / "gateway.py").read_text(encoding="utf-8")
    assert "e.attempts = attempts" in gw_src
    assert "e.calls = calls" in gw_src

    # Verify error_text formats http_status and safe detail cleanly
    import vocab_generation as vg

    exc = SimpleNamespace(
        code="no_model_available",
        message="all models failed",
        detail="provider quota",
        attempts=[{"model": "nemotron-bolt", "reason": "model_degraded", "http_status": 400}],
    )
    txt = vg.error_text(exc)
    assert "no_model_available" in txt
    assert "nemotron-bolt:model_degraded(400)" in txt
    assert "provider quota" in txt
