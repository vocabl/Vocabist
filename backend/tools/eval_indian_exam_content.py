"""Reproducible M1.5 Verified Indian Exam Content evaluation harness.

Tests:
  - All OFFICIAL_SOURCE_REGISTRY entries pass issuing-authority domain validation
  - Technical exams separated from general English vocabulary
  - Third-party URLs rejected when claiming official status
  - Ingestion deduplication & rights enforcement (metadata_only on restricted/reference_only)
  - Review state machine blocks AI/unverified auto-approval and enforces audit entries
  - Freshness checker flags stale sources (>180d) and outdated exam years
  - Coverage calculator never fabricates verified counts
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime, timezone
from typing import Any, Dict, List

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

import exam_intelligence as ei  # noqa: E402
import indian_exam_content as iec  # noqa: E402


def run_indian_exam_evaluation() -> Dict[str, Any]:
    t0 = time.perf_counter()
    now = datetime(2026, 12, 27, 12, 0, tzinfo=timezone.utc)
    checks: List[Dict[str, Any]] = []

    def chk(name: str, passed: bool, detail: str = "") -> None:
        checks.append({"check": name, "passed": bool(passed), "detail": detail})

    # 1. Every registry entry passes validation against official domains
    for src in iec.OFFICIAL_SOURCE_REGISTRY:
        v = iec.validate_source_record(src)
        chk(f"registry_valid:{src['source_id']}", v["ok"] and v["is_official_domain"], str(v))

    # 2. Third-party URL claiming official source is rejected
    bad_src = dict(iec.OFFICIAL_SOURCE_REGISTRY[0], source_url="https://random-prep-blog.example/ssc")
    v_bad = iec.validate_source_record(bad_src)
    chk("third_party_blocked_as_official", not v_bad["ok"] and "third_party_url_cannot_claim_official_source" in v_bad["issues"], str(v_bad))

    # 3. Technical exams marked technical_terminology
    for slug in ("rspcb_jee", "rpsc_ae_chemical", "ssc_je", "scientific_assistant"):
        m = ei.get_exam_metadata(slug, word_count=0)
        chk(f"technical_kind:{slug}", m.get("vocabulary_kind") == "technical_terminology" and m.get("support_tier") == "research_in_progress", str(m))

    # 4. Ingestion dedupe, rights enforcement & AI-PYQ blocking (SYNTHETIC test records)
    batch = iec.ingest_exam_content_batch([
        {"exam_slug": "ssc_cgl", "source_id": "src_ssc_gov_portal", "source_type": "official_historical_paper", "license_status": "restricted", "record_kind": "pyq", "prompt": "SYNTHETIC_PROTECTED_TEXT", "section": "english", "year": 2025},
        {"exam_slug": "ssc_cgl", "source_id": "src_ssc_gov_portal", "source_type": "official_historical_paper", "license_status": "restricted", "record_kind": "pyq", "prompt": "SYNTHETIC_PROTECTED_TEXT", "section": "english", "year": 2025},
        {"exam_slug": "upsc", "source_id": "src_upsc_portal", "source_type": "ai_generated_practice", "license_status": "owned", "is_official_pyq": True, "record_kind": "practice"},
    ])
    chk("ingestion_dedupe", batch["summary"]["duplicate_count"] == 1, str(batch["summary"]))
    chk("ingestion_strips_protected_text", batch["accepted"][0]["metadata_only"] is True and batch["accepted"][0]["prompt"] is None, str(batch["accepted"][0]))
    chk("ingestion_blocks_ai_official_pyq", batch["summary"]["rejected_count"] == 1, str(batch["rejected"]))

    # 5. Review state machine
    ai_item = {"source_id": "s1", "source_type": "ai_generated_practice", "license_status": "owned", "review_status": "pending_review"}
    r_ai = iec.transition_review_status(ai_item, "approved", reviewer_id="admin_1", now=now)
    chk("review_blocks_ai_auto_approve", not r_ai["ok"], str(r_ai))

    valid_item = {"source_id": "src_ssc_gov_portal", "source_type": "editorial_practice", "license_status": "owned", "review_status": "pending_review"}
    r_ok = iec.transition_review_status(valid_item, "approved", reviewer_id="admin_1", reason="Verified source and rights", now=now)
    chk("review_approves_valid_with_audit", r_ok["ok"] and len(r_ok["item"]["audit_history"]) == 1, str(r_ok))

    # 6. Freshness detection
    stale = iec.check_source_freshness({"source_id": "old", "retrieved_at": "2024-01-01", "year": 2023}, now=now)
    chk("stale_source_flagged", stale["needs_reverification"] is True and "source_stale_reverify" in stale["flags"] and "exam_year_outdated" in stale["flags"], str(stale))

    # 7. Coverage honesty
    cov = iec.compute_exam_coverage("upsc", published_word_count=0, now=now)
    chk("coverage_honest_under_research", cov["coverage_label"] == "under_research" and cov["verified_historical_questions"] == 0, str(cov))

    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    passed = sum(1 for c in checks if c["passed"])
    total = len(checks)
    score_pct = round(100.0 * passed / total, 2) if total else 0.0
    return {
        "total_checks": total,
        "passed_checks": passed,
        "score_pct": score_pct,
        "meets_target": score_pct == 100.0,
        "latency_ms": elapsed_ms,
        "checks": checks,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Evaluate M1.5 Verified Indian Exam Content system.")
    ap.add_argument("--json-out", default=None)
    args = ap.parse_args()
    report = run_indian_exam_evaluation()
    if args.json_out:
        os.makedirs(os.path.dirname(os.path.abspath(args.json_out)), exist_ok=True)
        with open(args.json_out, "w", encoding="utf-8") as fh:
            json.dump(report, fh, indent=2)
    print(f"Indian Exam Content Evaluation: {report['passed_checks']}/{report['total_checks']} passed ({report['score_pct']}%, {report['latency_ms']} ms)")
    for c in report["checks"]:
        if not c["passed"]:
            print(f"  [FAIL] {c['check']}: {c['detail']}")
    return 0 if report["meets_target"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
