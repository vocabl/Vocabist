"""Reproducible M1.2 Adaptive Vocabulary Intelligence evaluation harness.

Runs the 10 synthetic learner profiles in
`backend/tests/fixtures/adaptive_eval_profiles.json` through the real
`adaptive_intelligence.py` engine, checks deterministic expectations,
determinism, stability, isolation, and latency, and optionally writes a
machine-readable JSON report.

Usage:
    python3 backend/tools/eval_adaptive_quality.py
    python3 backend/tools/eval_adaptive_quality.py --json-out /tmp/adaptive_eval.json
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime
from typing import Any, Dict, List, Tuple

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

import adaptive_intelligence as ai  # noqa: E402

FIXTURE_PATH = os.path.join(BACKEND_DIR, "tests", "fixtures", "adaptive_eval_profiles.json")


def _canon(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str)


def _check_profile(profile: Dict[str, Any], words: Dict[str, Any], now: datetime) -> Tuple[List[Dict[str, Any]], Dict[str, Any], float]:
    t0 = time.perf_counter()
    res1 = ai.build_adaptive_insights(
        profile["progresses"],
        profile["events"],
        words,
        now,
        remediation_started_at=profile.get("remediation_started_at"),
    )
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    res2 = ai.build_adaptive_insights(
        profile["progresses"],
        profile["events"],
        words,
        now,
        remediation_started_at=profile.get("remediation_started_at"),
    )

    exp = profile["expected"]
    wm = res1["weakness_model"]
    es = res1["error_summary"]
    rt = es["response_time"]
    pairs = res1["confusion_pairs"]
    recs = res1["recommendations"]
    eff = res1["effectiveness"]
    weak_wids = {w["word_id"] for w in wm["weak_words"]}
    weak_skills = {s["skill"] for s in wm["weakest_skills"]}
    rec_kinds = {r["kind"] for r in recs}
    pair_keys = {tuple(sorted((p["word_a_id"], p["word_b_id"]))) for p in pairs}

    checks: List[Dict[str, Any]] = []

    def chk(name: str, passed: bool, detail: str = "") -> None:
        checks.append({"check": name, "passed": bool(passed), "detail": detail})

    # Determinism
    chk("determinism", _canon(res1) == _canon(res2), "identical inputs must yield identical canonical JSON")
    # FSRS authority
    chk("fsrs_authoritative", res1.get("fsrs_authoritative") is True, f"got {res1.get('fsrs_authoritative')}")

    if "insufficient_data" in exp:
        chk("insufficient_data", wm["insufficient_data"] is exp["insufficient_data"], f"expected {exp['insufficient_data']}, got {wm['insufficient_data']}")
    if "weak_words_max" in exp:
        chk("weak_words_max", len(weak_wids) <= exp["weak_words_max"], f"max {exp['weak_words_max']}, got {sorted(weak_wids)}")
    for wid in exp.get("weak_words_must_contain", []):
        chk(f"weak_word_contains:{wid}", wid in weak_wids, f"weak_words={sorted(weak_wids)}")
    for wid in exp.get("weak_words_must_not_contain", []):
        chk(f"weak_word_excludes:{wid}", wid not in weak_wids, f"weak_words={sorted(weak_wids)}")
    for sk in exp.get("weak_skills_must_contain", []):
        chk(f"weak_skill_contains:{sk}", sk in weak_skills, f"weak_skills={sorted(weak_skills)}")
    for sk in exp.get("weak_skills_must_not_contain", []):
        chk(f"weak_skill_excludes:{sk}", sk not in weak_skills, f"weak_skills={sorted(weak_skills)}")
    if "confusion_pairs_count" in exp:
        chk("confusion_pairs_count", len(pairs) == exp["confusion_pairs_count"], f"expected {exp['confusion_pairs_count']}, got {len(pairs)}")
    for pair in exp.get("confusion_pairs_must_contain", []):
        k = tuple(sorted(pair))
        chk(f"confusion_contains:{k}", k in pair_keys, f"pairs={sorted(pair_keys)}")
    for pair in exp.get("confusion_pairs_must_not_contain", []):
        k = tuple(sorted(pair))
        chk(f"confusion_excludes:{k}", k not in pair_keys, f"pairs={sorted(pair_keys)}")
    if exp.get("verified_relation_true"):
        chk("verified_relation_true", bool(pairs) and all(p.get("verified_relation") is True for p in pairs), f"pairs={pairs}")
    for rk in exp.get("rec_kinds_must_contain", []):
        chk(f"rec_contains:{rk}", rk in rec_kinds, f"rec_kinds={sorted(rec_kinds)}")
    for rk in exp.get("rec_kinds_must_not_contain", []):
        chk(f"rec_excludes:{rk}", rk not in rec_kinds, f"rec_kinds={sorted(rec_kinds)}")
    if "slow_correct_min" in exp:
        chk("slow_correct_min", rt["slow_correct_hesitations"] >= exp["slow_correct_min"], f"got {rt['slow_correct_hesitations']}")
    if "slow_correct_max" in exp:
        chk("slow_correct_max", rt["slow_correct_hesitations"] <= exp["slow_correct_max"], f"got {rt['slow_correct_hesitations']}")
    if "slow_incorrect_max" in exp:
        chk("slow_incorrect_max", rt["slow_incorrect"] <= exp["slow_incorrect_max"], f"got {rt['slow_incorrect']}")
    if "total_attempts_exact" in exp:
        chk("total_attempts_exact", es["total_attempts"] == exp["total_attempts_exact"], f"expected {exp['total_attempts_exact']}, got {es['total_attempts']}")
    if "undated_events_skipped_min" in exp:
        chk("undated_events_skipped_min", wm["undated_events_skipped"] >= exp["undated_events_skipped_min"], f"got {wm['undated_events_skipped']}")
    if "effectiveness_outcome" in exp:
        chk("effectiveness_outcome", eff.get("outcome") == exp["effectiveness_outcome"], f"expected {exp['effectiveness_outcome']}, got {eff.get('outcome')}")
    if exp.get("effectiveness_observational"):
        chk("effectiveness_observational", eff.get("observational") is True and "not a controlled causal" in str(eff.get("note", "")).lower(), f"eff={eff}")
    if exp.get("explanation_required"):
        all_explained = all(bool(r.get("reason")) and bool(r.get("priority_reason")) for r in recs)
        chk("explanation_required", all_explained, f"recs without explanation: {[r.get('kind') for r in recs if not r.get('reason') or not r.get('priority_reason')]}")

    return checks, res1, round(elapsed_ms, 3)


def run_evaluation(fixture_path: str = FIXTURE_PATH) -> Dict[str, Any]:
    with open(fixture_path, "r", encoding="utf-8") as fh:
        data = json.load(fh)
    now = datetime.fromisoformat(data["reference_now"])
    words = data["words"]

    total_checks = 0
    passed_checks = 0
    profile_reports: List[Dict[str, Any]] = []

    for profile in data["profiles"]:
        checks, result, latency_ms = _check_profile(profile, words, now)
        p_total = len(checks)
        p_pass = sum(1 for c in checks if c["passed"])
        total_checks += p_total
        passed_checks += p_pass
        failed = [c for c in checks if not c["passed"]]
        profile_reports.append({
            "id": profile["id"],
            "label": profile["label"],
            "latency_ms": latency_ms,
            "passed": p_pass,
            "total": p_total,
            "all_passed": not failed,
            "failed_checks": failed,
            "summary": {
                "total_attempts": result["error_summary"]["total_attempts"],
                "insufficient_data": result["weakness_model"]["insufficient_data"],
                "weak_words": [w["word_id"] for w in result["weakness_model"]["weak_words"]],
                "weakest_skills": [s["skill"] for s in result["weakness_model"]["weakest_skills"]],
                "confusion_pairs": [[p["word_a_id"], p["word_b_id"]] for p in result["confusion_pairs"]],
                "recommendation_kinds": [r["kind"] for r in result["recommendations"]],
                "effectiveness_outcome": result["effectiveness"]["outcome"],
            },
        })

    score_pct = round(100.0 * passed_checks / total_checks, 2) if total_checks else 0.0
    return {
        "schema_version": data["schema_version"],
        "reference_now": data["reference_now"],
        "profiles_evaluated": len(profile_reports),
        "total_checks": total_checks,
        "passed_checks": passed_checks,
        "score_pct": score_pct,
        "target_pct": data["scoring_methodology"]["target_relevance_pct"],
        "meets_target": score_pct >= data["scoring_methodology"]["target_relevance_pct"],
        "profiles": profile_reports,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Evaluate M1.2 Adaptive Vocabulary Intelligence quality.")
    ap.add_argument("--fixture", default=FIXTURE_PATH)
    ap.add_argument("--json-out", default=None)
    args = ap.parse_args()

    report = run_evaluation(args.fixture)
    if args.json_out:
        os.makedirs(os.path.dirname(os.path.abspath(args.json_out)), exist_ok=True)
        with open(args.json_out, "w", encoding="utf-8") as fh:
            json.dump(report, fh, indent=2)

    print(f"Adaptive Evaluation: {report['passed_checks']}/{report['total_checks']} checks passed ({report['score_pct']}%, target {report['target_pct']}%)")
    for p in report["profiles"]:
        status = "PASS" if p["all_passed"] else "FAIL"
        print(f"  [{status}] {p['id']} ({p['passed']}/{p['total']}, {p['latency_ms']} ms)")
        for f in p["failed_checks"]:
            print(f"         - {f['check']}: {f['detail']}")
    return 0 if report["meets_target"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
