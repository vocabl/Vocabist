"""Reproducible M1.6 Indian Exam Content Population evaluation harness.

Validates:
  - Dataset loads cleanly and separates sources, syllabus_topics, vocabulary_items, practice_questions
  - ZERO newly ingested items are auto-approved (all `pending_review` or `research`)
  - ZERO practice questions claim `is_official_pyq=true`
  - Every technical terminology item is tagged `vocabulary_kind=technical_terminology`
  - Every syllabus topic has an explicit `topic_origin`
  - Every vocabulary/question item passes `ingest_exam_content_batch` with zero rejections and zero duplicates
  - Learner API (`get_learner_exam_content`) returns ZERO unapproved items
  - Admin review queue exposes all pending/research items
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from typing import Any, Dict, List

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

import indian_exam_content as iec  # noqa: E402


def run_population_evaluation() -> Dict[str, Any]:
    t0 = time.perf_counter()
    checks: List[Dict[str, Any]] = []

    def chk(name: str, passed: bool, detail: str = "") -> None:
        checks.append({"check": name, "passed": bool(passed), "detail": detail})

    data = iec.load_populated_dataset()
    sources = data.get("sources") or []
    topics = data.get("syllabus_topics") or []
    vocab = data.get("vocabulary_items") or []
    questions = data.get("practice_questions") or []
    all_items = vocab + questions

    chk("sources_nonempty", len(sources) >= 7, f"sources={len(sources)}")
    chk("syllabus_topics_nonempty", len(topics) >= 20, f"topics={len(topics)}")
    chk("vocab_nonempty", len(vocab) >= 10, f"vocab={len(vocab)}")
    chk("questions_nonempty", len(questions) >= 3, f"questions={len(questions)}")

    # Zero auto-approved items
    auto_approved = [i for i in all_items if i.get("review_status") == "approved"]
    chk("zero_auto_approved", len(auto_approved) == 0, f"auto_approved={len(auto_approved)}")

    # Zero fabricated official PYQs
    fake_pyqs = [q for q in questions if q.get("is_official_pyq") is True]
    chk("zero_fake_official_pyqs", len(fake_pyqs) == 0, f"fake_pyqs={len(fake_pyqs)}")

    # Technical items explicitly separated
    tech_exams = {"rspcb_jee", "rpsc_ae_chemical", "ssc_je", "scientific_assistant"}
    tech_bad = [v for v in vocab if v.get("exam_slug") in tech_exams and v.get("vocabulary_kind") != "technical_terminology"]
    chk("technical_vocab_separated", len(tech_bad) == 0, f"misclassified={tech_bad}")

    # Every syllabus topic has explicit topic_origin
    valid_origins = {"explicit_syllabus", "editorial_classification", "inferred_relevance"}
    bad_topics = [t for t in topics if t.get("topic_origin") not in valid_origins]
    chk("syllabus_origins_valid", len(bad_topics) == 0, f"bad_topics={bad_topics}")

    # Full ingestion pipeline: zero rejections, zero duplicates
    batch = iec.ingest_exam_content_batch(all_items)
    chk("ingestion_zero_rejected", batch["summary"]["rejected_count"] == 0, str(batch["rejected"]))
    chk("ingestion_zero_duplicates", batch["summary"]["duplicate_count"] == 0, str(batch["duplicates"]))

    # Learner API strictly excludes unapproved content
    for slug in ("ssc_cgl", "upsc", "banking", "rspcb_jee"):
        lc = iec.get_learner_exam_content(slug)
        chk(f"learner_approved_only:{slug}", len(lc["approved_vocabulary"]) == 0 and len(lc["approved_questions"]) == 0, str(lc))

    # Admin review queue contains all populated items
    queue = iec.get_review_queue()
    chk("review_queue_complete", len(queue) == len(all_items), f"queue={len(queue)}, total={len(all_items)}")

    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    passed = sum(1 for c in checks if c["passed"])
    total = len(checks)
    score_pct = round(100.0 * passed / total, 2) if total else 0.0
    return {
        "sources": len(sources),
        "syllabus_topics": len(topics),
        "vocabulary_items": len(vocab),
        "practice_questions": len(questions),
        "total_checks": total,
        "passed_checks": passed,
        "score_pct": score_pct,
        "meets_target": score_pct == 100.0,
        "latency_ms": elapsed_ms,
        "checks": checks,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Evaluate M1.6 Indian Exam Content Population.")
    ap.add_argument("--json-out", default=None)
    args = ap.parse_args()
    report = run_population_evaluation()
    if args.json_out:
        os.makedirs(os.path.dirname(os.path.abspath(args.json_out)), exist_ok=True)
        with open(args.json_out, "w", encoding="utf-8") as fh:
            json.dump(report, fh, indent=2)
    print(f"Indian Content Population Evaluation: {report['passed_checks']}/{report['total_checks']} passed ({report['score_pct']}%, {report['latency_ms']} ms)")
    for c in report["checks"]:
        if not c["passed"]:
            print(f"  [FAIL] {c['check']}: {c['detail']}")
    return 0 if report["meets_target"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
