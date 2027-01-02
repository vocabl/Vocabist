"""Regression tests for Operational Excellence & AI Platform Remediation (P0/P1)."""
from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))


def test_cr01_imported_cannot_bypass_warnings_or_quality_gates():
    import content_ingest as ci

    # Warnings must downgrade IMPORTED -> REVIEW
    res_warn = SimpleNamespace(warnings=["MISSING_COLLOCATIONS"])
    assert ci.resolve_status("IMPORTED", res_warn, "PUBLISHED") == "REVIEW"

    # Blocking publish_readiness rule (missing example) must downgrade IMPORTED -> REVIEW
    res_clean = SimpleNamespace(warnings=[])
    bad_imported = {
        "headword": "lucid",
        "canonical_key": "lucid",
        "part_of_speech": "adjective",
        "cefr": "B2",
        "meanings": [{"definition": "clear and easy to understand"}],
        "examples": [],
        "provenance": "IMPORTED",
    }
    assert ci.resolve_status("IMPORTED", res_clean, "PUBLISHED", record=bad_imported) == "REVIEW"

    # Explicit DRAFT request must remain DRAFT
    assert ci.resolve_status("IMPORTED", res_clean, "DRAFT") == "DRAFT"

    # AI_GENERATED still never auto-publishes
    assert ci.resolve_status("AI_GENERATED", res_clean, "PUBLISHED") == "REVIEW"


def test_aud02_protected_ai_routes_use_audit_required_503():
    src = (BACKEND / "admin_routes.py").read_text(encoding="utf-8")
    # Only _audit_required itself and try/except-wrapped step_up.granted call _admin_audit(..., required=True)
    assert src.count("_admin_audit(request, required=True") == 2
    for action in ("ai.protected.disable", "ai.protected.routing", "ai.protected.monitor"):
        assert f'await _audit_required(request, action="{action}"' in src


def test_aud01_and_aud03_truthful_outcome_audits_in_admin_platform():
    src = (BACKEND / "admin_platform.py").read_text(encoding="utf-8")
    # AUD-01: add_note must call store.add_note BEFORE recording succeeded
    add_note_block = src[src.index("async def add_note("):src.index("async def case_status(")]
    assert add_note_block.index('result="requested"') < add_note_block.index("await store.add_note(")
    assert add_note_block.index("await store.add_note(") < add_note_block.index('result="succeeded"')
    assert 'result="failed"' in add_note_block

    # AUD-03: all 5 platform mutations record succeeded + failed outcomes
    for fn_start, fn_end in [
        ("async def open_case(", "async def case_detail("),
        ("async def case_status(", "async def list_flags("),
        ("async def put_flag(", "def _ann_fields("),
        ("async def create_announcement(", "async def _ann("),
        ("async def _transition(", "async def get_announcement("),
    ]:
        blk = src[src.index(fn_start):src.index(fn_end)]
        assert 'result="succeeded"' in blk, f"missing succeeded audit in {fn_start}"
        assert 'result="failed"' in blk, f"missing failed audit in {fn_start}"


def test_ai02_circuit_breaker_checked_in_speech_embedding_rerank():
    src = (BACKEND / "ai" / "gateway.py").read_text(encoding="utf-8")
    for fn_start, fn_end in [
        ("async def run_speech(", "async def run_json("),
        ("async def run_embedding(", "async def run_rerank("),
        ("async def run_rerank(", "async def run_translation("),
    ]:
        blk = src[src.index(fn_start):src.index(fn_end)]
        assert "health.allow_async(spec.key)" in blk, f"missing circuit breaker guard in {fn_start}"


def test_job05_no_silent_pass_in_lifecycle_handlers():
    src = (BACKEND / "ai" / "jobs.py").read_text(encoding="utf-8")
    stop_blk = src[src.index("async def stop_background("):src.index("def _budgets_from(")]
    list_blk = src[src.index("async def list_job_views("):src.index("async def get_job_view(")]
    assert "log.warning(" in stop_blk
    assert "log.warning(" in list_blk


def test_admin_web_ai04_dynamic_protected_and_ai05_badge_tones():
    settings_src = (ROOT / "apps" / "admin-web" / "app" / "(admin)" / "settings" / "page.tsx").read_text(encoding="utf-8")
    assert "typeof m.protected === 'boolean'" in settings_src
    ai_src = (ROOT / "apps" / "admin-web" / "app" / "(admin)" / "ai" / "page.tsx").read_text(encoding="utf-8")
    assert "m.status === 'DEGRADED'" in ai_src
    assert "m.status === 'RATE_LIMITED'" in ai_src
