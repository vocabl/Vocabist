"""Recompute benchmark latency from the original per-call log (no network, no API key).

    python tools/ai_latency_recompute.py benchmarks/phase1/calls.json benchmarks/phase1/results.json \
        --out benchmarks/phase1/latency_corrected.json

Run 48598650133 used harness timers that included the rate limiter's pacing sleep. The per-call
`ms` in calls.json is measured inside the provider call, after the limiter granted its slot, so
it is the network time of that request. This module derives every corrected figure from
calls.json (and, for the vocabulary score effect, from the published stage scores in
results.json) with plain arithmetic, so the committed latency_corrected.json can be checked
against the committed calls.json by a test (tests/test_ai_benchmark_latency.py).

Pure functions only: standard library, deterministic output.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import statistics
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

NOTE = (
    "Recomputed from calls.json of run 48598650133 (commit edb93d9). The harness timers in that run "
    "wrapped the rate limiter's sleep, so any latency it reported for short calls (translation, "
    "embeddings, coach, quiz, reasoning, vision) included about 3 s of pacing at 20 requests/min. The "
    "per-call 'ms' in calls.json is measured inside the provider call after the slot was granted and "
    "is not affected. Successful HTTP calls only; gRPC TTS calls are listed in results.json. "
    "Vocabulary scores were checked the same way: recomputed latency changes any score by at most "
    "0.1 point. Every number in this file is produced by tools/ai_latency_recompute.py from the "
    "committed calls.json and results.json; tests/test_ai_benchmark_latency.py fails if they differ."
)


def pct(xs: List[float], q: float) -> Optional[float]:
    """Nearest-rank percentile, identical to the benchmark's own pct()."""
    if not xs:
        return None
    xs = sorted(xs)
    i = min(len(xs) - 1, max(0, int(round(q * (len(xs) - 1)))))
    return xs[i]


MAIN_KINDS = ("http",)
# the closure probes also make raw direct requests (diagnostics, reasoning-effort probes); their
# latency is a network time too, so those are counted for the closure runs
CLOSURE_KINDS = ("http", "http-direct")


def _ok_http(call: Dict[str, Any], kinds: Tuple[str, ...] = MAIN_KINDS) -> bool:
    return (call.get("kind") in kinds and call.get("status") == 200
            and bool(call.get("model")) and isinstance(call.get("ms"), int))


def per_model(calls: List[Dict[str, Any]], kinds: Tuple[str, ...] = MAIN_KINDS) -> Dict[str, Dict[str, Any]]:
    groups: Dict[str, List[int]] = {}
    for c in calls:
        if _ok_http(c, kinds):
            groups.setdefault(c["model"], []).append(c["ms"])
    return {m: {"calls": len(v), "median": statistics.median(v), "p95": pct(v, 0.95)}
            for m, v in sorted(groups.items())}


def per_workload(calls: List[Dict[str, Any]], kinds: Tuple[str, ...] = MAIN_KINDS) -> Dict[str, Dict[str, Any]]:
    groups: Dict[str, List[int]] = {}
    for c in calls:
        tag = c.get("tag") or ""
        if _ok_http(c, kinds) and ":" in tag:
            groups.setdefault(tag, []).append(c["ms"])
    return {t: {"calls": len(v), "median": statistics.median(v), "max": max(v)}
            for t, v in sorted(groups.items())}


def vocabulary_effect(calls: List[Dict[str, Any]], results: Dict[str, Any]) -> Dict[str, Any]:
    """Published vs recomputed vocabulary score. The latency component of the score is
    ok_rate * clamp((60 - median_call_seconds) / 50, 0, 1); only that part changes."""
    out: Dict[str, Any] = {"format": "[published score, recomputed score]"}
    for key, v in sorted((results.get("vocabulary") or {}).items()):
        st = v.get("stage2") or v.get("stage1")
        if not st or not st.get("samples"):
            continue
        secs = [c["ms"] / 1000 for c in calls if _ok_http(c) and (c.get("tag") or "") == f"vocab:{key}"]
        if not secs:
            out[key] = [st["score"], st["score"]]
            continue
        med = statistics.median(secs)
        ok_rate = st["calls_ok"] / st["samples"]
        new_lat = ok_rate * max(0.0, min(1.0, (60 - med) / 50))
        old_lat = st["parts"]["latency"]
        out[key] = [st["score"], round(st["score"] + 10 * (new_lat - old_lat), 1)]
    return out


def build(calls_bytes: bytes, results_bytes: bytes,
          closure: Optional[Dict[str, bytes]] = None) -> Dict[str, Any]:
    """closure: {name: calls json bytes} for the Phase 1 closure runs (calls_targeted*.json)."""
    calls = json.loads(calls_bytes)
    results = json.loads(results_bytes)
    doc: Dict[str, Any] = {
        "note": NOTE,
        # results.json also carries later closure data; only the run's own vocabulary section is
        # an input here, so that is what is fingerprinted.
        "source": {"calls_json_sha256": hashlib.sha256(calls_bytes).hexdigest(),
                   "results_vocabulary_sha256": hashlib.sha256(
                       json.dumps(results.get("vocabulary"), sort_keys=True).encode()).hexdigest(),
                   "calls": len(calls)},
        "per_model_ms": per_model(calls),
        "per_workload_model_ms": per_workload(calls),
        "vocabulary_score_effect": vocabulary_effect(calls, results),
    }
    if closure:
        doc["closure_runs"] = {}
        for name in sorted(closure):
            cc = json.loads(closure[name])
            doc["closure_runs"][name] = {
                "source": {"calls_json_sha256": hashlib.sha256(closure[name]).hexdigest(), "calls": len(cc)},
                "note": "Network time of successful calls (gateway and direct), measured after the rate-limit "
                        "slot was granted; the closure harness uses the same limiter-excluding timers.",
                "per_model_ms": per_model(cc, CLOSURE_KINDS),
            }
    return doc


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("calls")
    ap.add_argument("results")
    ap.add_argument("--out", required=True)
    ap.add_argument("--closure", action="append", default=[], metavar="NAME=PATH",
                    help="a closure run's call log, e.g. targeted=benchmarks/phase1/calls_targeted.json")
    a = ap.parse_args(argv)
    closure = {}
    for item in a.closure:
        name, _, path = item.partition("=")
        closure[name] = Path(path).read_bytes()
    doc = build(Path(a.calls).read_bytes(), Path(a.results).read_bytes(), closure or None)
    Path(a.out).write_text(json.dumps(doc, indent=1, sort_keys=True) + "\n")
    print(f"wrote {a.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
