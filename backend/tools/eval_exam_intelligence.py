"""Reproducible M1.4 Exam Vocabulary Intelligence evaluation harness.

Runs deterministic checks across:
  - Exam catalog metadata & honest support tiers (International + Indian competitive)
  - Explainable word-to-exam relevance scoring (verified_tag vs estimated_unverified)
  - Content ingestion provenance & official-PYQ gating
  - Assessment integrity (answer key, distractors, non-official labelling)
  - Readiness separation (observed vs estimated, FSRS authority)
  - Execution latency
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

import exam_intelligence as ei  # noqa: E402
import seed_data  # noqa: E402


def run_exam_evaluation() -> Dict[str, Any]:
    t0 = time.perf_counter()
    now = datetime(2026, 12, 27, 12, 0, tzinfo=timezone.utc)
    checks: List[Dict[str, Any]] = []

    def chk(name: str, passed: bool, detail: str = "") -> None:
        checks.append({"check": name, "passed": bool(passed), "detail": detail})

    # Load actual seed words (authoritative repo sample)
    words = []
    for i, w in enumerate(seed_data.WORDS):
        wd = dict(w)
        wd.setdefault("id", f"seed_{i}")
        words.append(wd)

    # 1. Multi-exam metadata includes international and Indian competitive exams
    intl = [s for s, m in ei.EXAM_CATALOG_META.items() if m["category"] == "international_english"]
    ind = [s for s, m in ei.EXAM_CATALOG_META.items() if m["category"] == "indian_competitive"]
    chk("intl_exams_present", {"ielts", "toefl", "gre", "sat"}.issubset(set(intl)), str(intl))
    chk("indian_exams_present", {"ssc_cgl", "banking", "upsc", "rpsc"}.issubset(set(ind)), str(ind))

    # 2. Honest support tier: never claims fully_supported for empty or unverified exam
    empty_meta = ei.get_exam_metadata("upsc", word_count=0)
    chk("empty_exam_research_in_progress", empty_meta["support_tier"] == "research_in_progress", str(empty_meta["support_tier"]))
    partial_meta = ei.get_exam_metadata("ielts", word_count=len(words))
    chk("partial_exam_not_fully_supported", partial_meta["support_tier"] == "partially_supported", str(partial_meta["support_tier"]))

    # 3. Explainable relevance & provenance separation
    tagged = next(w for w in words if "ielts" in (w.get("exam_relevance") or []))
    untagged = next(w for w in words if "upsc" not in (w.get("exam_relevance") or []))
    r_tag = ei.score_word_exam_relevance(tagged, "ielts")
    r_est = ei.score_word_exam_relevance(untagged, "upsc")
    chk("verified_tag_provenance", r_tag["provenance"] == "verified_tag" and r_tag["relevance_score"] >= 55, str(r_tag))
    chk("estimated_provenance_honest", r_est["provenance"] == "estimated_unverified" and r_est["verification_status"] == "estimated", str(r_est))

    # 4. Content ingestion blocks unverified official PYQ claims & AI auto-publish
    bad_pyq = ei.validate_exam_content_item({
        "source_name": "Unknown Blog",
        "source_ref": "https://example.invalid",
        "retrieved_at": "2026-12-27",
        "exam_slug": "ielts",
        "verification_status": "unverified",
        "license_status": "unknown",
        "is_official_pyq": True,
    })
    chk("blocks_unverified_official_pyq", not bad_pyq["ok"] and not bad_pyq["publish_allowed"], str(bad_pyq))
    ai_item = ei.validate_exam_content_item({
        "source_name": "Vocabist AI",
        "source_ref": "internal://gen",
        "retrieved_at": "2026-12-27",
        "exam_slug": "ielts",
        "verification_status": "verified",
        "license_status": "owned",
        "is_ai_generated": True,
        "is_official_pyq": True,
    })
    chk("blocks_ai_official_pyq_and_autopublish", not ai_item["ok"] and not ai_item["publish_allowed"], str(ai_item))

    # 5. Per-exam assessment integrity (IELTS & GRE from real seed words)
    per_exam: Dict[str, Any] = {}
    for slug in ("ielts", "gre", "toefl", "sat"):
        ew = [w for w in words if slug in (w.get("exam_relevance") or [])]
        ass = ei.build_exam_assessment(slug, ew, limit=5, include_answers=True)
        ass_pub = ei.build_exam_assessment(slug, ew, limit=5, include_answers=False)
        items_ok = all(ei.validate_assessment_item(it)["ok"] for it in ass["items"])
        no_keys_leaked = all("answer_index" not in it for it in ass_pub["items"])
        none_official = all(it["is_official_pyq"] is False for it in ass_pub["items"])
        chk(f"assessment_integrity:{slug}", items_ok and no_keys_leaked and none_official and len(ass["items"]) > 0, f"n={len(ass['items'])}")
        readiness = ei.compute_exam_readiness(slug, ew, [], [], now)
        chk(f"readiness_honest_cold_start:{slug}", readiness["readiness_status"] == "insufficient_data" and readiness["fsrs_authoritative"] is True, str(readiness["readiness_status"]))
        per_exam[slug] = {"word_count": len(ew), "assessment_items": len(ass["items"]), "readiness_status": readiness["readiness_status"]}

    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    passed = sum(1 for c in checks if c["passed"])
    total = len(checks)
    score_pct = round(100.0 * passed / total, 2) if total else 0.0
    return {
        "dataset_size": len(words),
        "total_checks": total,
        "passed_checks": passed,
        "score_pct": score_pct,
        "meets_target": score_pct >= 95.0,
        "latency_ms": elapsed_ms,
        "per_exam": per_exam,
        "checks": checks,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Evaluate M1.4 Exam Vocabulary Intelligence.")
    ap.add_argument("--json-out", default=None)
    args = ap.parse_args()
    report = run_exam_evaluation()
    if args.json_out:
        os.makedirs(os.path.dirname(os.path.abspath(args.json_out)), exist_ok=True)
        with open(args.json_out, "w", encoding="utf-8") as fh:
            json.dump(report, fh, indent=2)
    print(f"Exam Intelligence Evaluation: {report['passed_checks']}/{report['total_checks']} passed ({report['score_pct']}%, {report['latency_ms']} ms)")
    for c in report["checks"]:
        if not c["passed"]:
            print(f"  [FAIL] {c['check']}: {c['detail']}")
    return 0 if report["meets_target"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
