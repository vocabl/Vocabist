"""Aggregate the Ultra re-benchmark fixtures (pure; no network).

    python tools/ai_rebench_aggregate.py [--write]      # prints, or writes benchmarks/phase2/rebench_aggregate.json

Reads fixture 1 (benchmarks/phase2/rebench/results.json) and fixtures 2 and 3 (benchmarks/phase2/rebench_fixtures/fixtureN/).
Sums counts across fixtures (so the ratios are weighted by samples) and averages the scores; the engine rows list every
100-word run. Numbers only: the reading of them is in docs/product/AI_FINALIZATION_AND_MIGRATION_READINESS.md.
"""
from __future__ import annotations

import json
import statistics
import sys
from pathlib import Path
from typing import Any, Dict, List

BASE = Path(__file__).resolve().parent.parent / "benchmarks" / "phase2"
SOURCES = {1: BASE / "rebench" / "results.json", 2: BASE / "rebench_fixtures" / "fixture2" / "results.json",
           3: BASE / "rebench_fixtures" / "fixture3" / "results.json"}


def aggregate(results: Dict[int, Dict[str, Any]]) -> Dict[str, Any]:
    models = results[min(results)]["models"]
    out: Dict[str, Any] = {"fixtures": sorted(results), "models": {}}
    for k in models:
        rows = []
        for fx, R in sorted(results.items()):
            v, e = R["vocabulary"][k], (R.get("engine_runs") or {}).get(k) or {}
            d = v["stage_d"]
            rows.append({"fixture": fx, "score": d["score"], "new_unique": d["new_unique"], "expected": d["expected"],
                         "valid_samples": v["samples_stats"]["valid_json_samples"], "samples": v["samples_stats"]["samples"],
                         "median_s": d["median_s"], "p95_s": d["p95_s"], "tokens_per_new_word": d["tokens_per_new_word"],
                         "http_calls": v["reliability"]["calls"], "http_ok": v["reliability"]["ok"],
                         "timeouts": v["reliability"]["timeouts"], "http_429": v["reliability"]["http_429"],
                         "http_5xx": v["reliability"]["http_5xx"], "same_model_retries": v["samples_stats"]["same_model_retries"],
                         "engine_status": e.get("status"), "engine_valid": e.get("valid_count"),
                         "engine_failed_batches": e.get("failed_batches"), "engine_seconds": e.get("seconds"),
                         "engine_integrity_ok": (e.get("curated_words_changed") == 0 and e.get("new_words_not_in_review") == 0
                                                 and e.get("new_words_not_ai_generated") == 0 and bool(e.get("count_matches_repository")))})
        n = len(rows)
        out["models"][k] = {
            "per_fixture": rows,
            "mean_score": round(statistics.mean(r["score"] for r in rows), 1),
            "new_unique": sum(r["new_unique"] for r in rows), "expected": sum(r["expected"] for r in rows),
            "unique_rate": round(sum(r["new_unique"] for r in rows) / sum(r["expected"] for r in rows), 3),
            "valid_samples": sum(r["valid_samples"] for r in rows), "samples": sum(r["samples"] for r in rows),
            "valid_json_rate": round(sum(r["valid_samples"] for r in rows) / sum(r["samples"] for r in rows), 3),
            "http_success_rate": round(sum(r["http_ok"] for r in rows) / sum(r["http_calls"] for r in rows), 3),
            "timeouts": sum(r["timeouts"] for r in rows), "http_429": sum(r["http_429"] for r in rows),
            "http_5xx": sum(r["http_5xx"] for r in rows),
            "median_s": [r["median_s"] for r in rows], "worst_p95_s": max(r["p95_s"] for r in rows),
            "tokens_per_new_word": round(statistics.mean(r["tokens_per_new_word"] for r in rows), 1),
            "engine_completed": sum(1 for r in rows if r["engine_status"] == "COMPLETED"), "engine_runs": n,
            "engine_failed_batches": sum(r["engine_failed_batches"] or 0 for r in rows),
            "engine_integrity_ok": all(r["engine_integrity_ok"] for r in rows),
        }
    chains: List[Dict[str, Any]] = []
    for fx, R in sorted(results.items()):
        for name, e in (R.get("engine_runs") or {}).items():
            if name.startswith("chain:"):
                chains.append({"fixture": fx, "chain": name, "status": e.get("status"), "stop_reason": e.get("stop_reason"),
                               "valid": e.get("valid_count"), "failed_batches": e.get("failed_batches"),
                               "model_calls": e.get("model_calls"), "http_by_status": e.get("http_by_status"),
                               "circuit": e.get("circuit")})
    out["chain_runs"] = chains
    return out


def load() -> Dict[int, Dict[str, Any]]:
    return {fx: json.loads(p.read_text()) for fx, p in SOURCES.items()}


if __name__ == "__main__":
    agg = aggregate(load())
    if "--write" in sys.argv:
        (BASE / "rebench_aggregate.json").write_text(json.dumps(agg, indent=1))
    print(json.dumps(agg, indent=1))
