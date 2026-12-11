"""Build backend/ai/benchmark_summary.json from the committed Phase 1 artifacts.

    python tools/ai_benchmark_summary.py            # rewrite ai/benchmark_summary.json
    python tools/ai_benchmark_summary.py --check    # exit 1 if the committed file is out of date

The registry and the admin API show benchmark evidence per model. That evidence must be a
function of the committed run artifacts (results.json, calls.json, and the closure run's
results_targeted.json / calls_targeted.json), never typed by hand: this tool is the only writer of
the summary, and tests/test_ai_benchmark_summary.py fails when the file differs from what this
tool derives. Standard library only; deterministic output.

Latency is the network time of successful HTTP calls from the per-call log (the harness timers of
run 48598650133 included rate-limiter waits; see latency_corrected.json).
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

HERE = Path(__file__).resolve().parent
BACKEND = HERE.parent
PHASE1 = BACKEND / "benchmarks" / "phase1"
OUT = BACKEND / "ai" / "benchmark_summary.json"

MAIN_RUN = {"id": "48598650133", "workflow": "AI model benchmark (Phase 1, live)",
            "url": "https://github.com/vocabl/Vocabist/actions/runs/48598650133",
            "commit": "edb93d997d9b57110f0236927af88610ecd6274c"}
# set once the closure run's artifacts are committed (benchmarks/phase1/results_targeted.json)
CLOSURE_RUN_FILE = PHASE1 / "closure_run.json"


def _pct(xs: List[float], q: float) -> Optional[float]:
    if not xs:
        return None
    xs = sorted(xs)
    return xs[min(len(xs) - 1, max(0, int(round(q * (len(xs) - 1)))))]


def _latency(calls: List[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    g: Dict[str, List[int]] = {}
    for c in calls:
        if c.get("kind") == "http" and c.get("status") == 200 and c.get("model") and isinstance(c.get("ms"), int):
            g.setdefault(c["model"], []).append(c["ms"])
    return {m: {"calls": len(v), "median": statistics.median(v), "p95": _pct(v, 0.95)} for m, v in g.items()}


def _http_reliability(calls: List[Dict[str, Any]]) -> Dict[str, Dict[str, int]]:
    g: Dict[str, Dict[str, int]] = {}
    for c in calls:
        m = c.get("model")
        if c.get("kind") not in ("http", "http-direct") or not m:
            continue
        d = g.setdefault(m, {"http_calls": 0, "http_ok": 0})
        d["http_calls"] += 1
        d["http_ok"] += 1 if c.get("status") == 200 else 0
    return g


def _model_id_of(key: str, key_to_id: Dict[str, str]) -> Optional[str]:
    if key.startswith("bench:"):
        return key[len("bench:"):]
    return key_to_id.get(key)


def build_main(results: Dict[str, Any], calls: List[Dict[str, Any]]) -> Dict[str, Any]:
    inv = results.get("inventory") or []
    key_to_id = {r["registry_key"]: r["model_id"] for r in inv if r.get("registry_key")}
    lat, rel = _latency(calls), _http_reliability(calls)
    models: Dict[str, Dict[str, Any]] = {}

    def slot(mid: str) -> Dict[str, Any]:
        return models.setdefault(mid, {})

    for r in inv:
        s = slot(r["model_id"])
        p = r.get("probe") or {}
        s["label"] = r.get("label")
        s["group"] = r.get("group")
        s["kind"] = r.get("kind")
        s["listed_in_v1_models"] = bool(r.get("listed_in_v1_models"))
        s["availability"] = {"status": p.get("status"), "http": p.get("http"), "probe_ms": p.get("ms")}
    for key, v in (results.get("vocabulary") or {}).items():
        mid = _model_id_of(key, key_to_id)
        if not mid:
            continue
        st = v.get("stage2") or v.get("stage1") or {}
        slot(mid)["vocabulary"] = {
            "stage": "stage2" if v.get("stage2") else "stage1", "samples": st.get("samples"),
            "score": st.get("score"), "parts": st.get("parts"), "calls_ok": st.get("calls_ok"),
            "new_unique": st.get("new_unique"), "expected": st.get("expected"),
            "self_duplicates": st.get("self_duplicates"), "bank_duplicates": st.get("bank_duplicates"),
            "median_call_s": st.get("median_s"), "p95_call_s": st.get("p95_s"),
            "tokens_per_new_word": st.get("tokens_per_new_word"),
            "stage1_score": (v.get("stage1") or {}).get("score")}
    for key, v in (results.get("engine_runs") or {}).items():
        mid = _model_id_of(key, key_to_id)
        if mid:
            slot(mid)["engine_100"] = {k: v.get(k) for k in (
                "status", "stop_reason", "requested_count", "valid_count", "generated_count", "duplicate_count",
                "batches", "failed_batches", "seconds")} | {"tokens_total": (v.get("tokens") or {}).get("total")}
    for key, v in (results.get("workloads") or {}).items():
        mid = _model_id_of(key, key_to_id)
        if mid:
            slot(mid)["workloads"] = {
                "coach": (v.get("coach") or {}).get("score"), "quiz": (v.get("quiz") or {}).get("score"),
                "reasoning": (v.get("reasoning") or {}).get("score"),
                "flashcards": (v.get("flashcards") or {}).get("score"),
                "vision_recall": (v.get("vision_extract") or v.get("vision") or {}).get("recall")}
    for key, v in (results.get("translation") or {}).items():
        mid = _model_id_of(key, key_to_id)
        if mid:
            slot(mid)["translation"] = {"chrf": v.get("chrf"), "target_language_ok": v.get("lang_ok")}
    for mid, v in (results.get("embeddings") or {}).items():
        slot(mid)["embedding"] = {k: v.get(k) for k in ("dims", "recall@1", "recall@5", "mrr")}
    for mid, v in (results.get("reranking") or {}).items():
        if mid.startswith("nvidia/"):
            slot(mid)["rerank"] = {k: v.get(k) for k in ("recall@1", "recall@5", "mrr")}
    sp = results.get("specialists") or {}
    for mid, v in sp.items():
        if mid.startswith("nvidia/") or mid.startswith("fastino/"):
            slot(mid)["specialist"] = {k: v.get(k) for k in ("task", "accuracy", "recall", "cer") if k in v}
    tts = (sp.get("magpie-tts") or {}).get("rows") or []
    if tts:
        valid = sum(1 for r in tts if r.get("valid"))
        t = slot("nvidia/magpie-tts-multilingual")
        t["tts"] = {"valid_audio": valid, "samples": len(tts)}
        # served over NVCF gRPC, so it has no /v1/models entry or HTTP probe: its audio test is the probe
        t["availability"] = {"status": "AVAILABLE" if valid == len(tts) else "DEGRADED", "http": None,
                             "probe_ms": None, "via": "nvcf-grpc audio test"}
    for mid, v in lat.items():
        slot(mid)["latency_ms"] = v
    for mid, v in rel.items():
        slot(mid)["http_reliability"] = v
    for s in models.values():
        v = s.get("vocabulary")
        if v and v.get("samples"):
            # HTTP success says the endpoint answered; this says the answer was usable JSON in the schema
            s["output_reliability"] = {"valid_output": v.get("calls_ok"), "valid_output_of": v.get("samples")}
        s["headline"] = headline(s)
    return {"models": {k: models[k] for k in sorted(models)},
            "registry_keys": {k: key_to_id[k] for k in sorted(key_to_id)}}


def headline(s: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """The single number a registry row shows for a model, with what it measures."""
    if s.get("vocabulary") and s["vocabulary"].get("score") is not None:
        v = s["vocabulary"]
        return {"metric": "vocabulary_generation_score", "value": v["score"], "scale": "0-100",
                "basis": f"{v['samples']} samples, {v['stage']}"}
    if s.get("embedding"):
        return {"metric": "retrieval_mrr", "value": s["embedding"].get("mrr"), "scale": "0-1",
                "basis": "60 queries over 271 definitions"}
    if s.get("translation"):
        return {"metric": "translation_chrf", "value": s["translation"].get("chrf"), "scale": "0-100",
                "basis": "18 sentences, fr/es/de"}
    if s.get("rerank"):
        return {"metric": "rerank_mrr", "value": s["rerank"].get("mrr"), "scale": "0-1",
                "basis": "top 20 of embed-1b, 60 queries"}
    if s.get("tts"):
        return {"metric": "valid_audio_rate", "value": round(s["tts"]["valid_audio"] / s["tts"]["samples"], 2),
                "scale": "0-1", "basis": f"{s['tts']['samples']} sentences"}
    if s.get("specialist") and s["specialist"].get("accuracy") is not None:
        return {"metric": "accuracy", "value": s["specialist"]["accuracy"], "scale": "0-1", "basis": "6 inputs"}
    return None


def _run_row(r: Dict[str, Any]) -> Dict[str, Any]:
    d = r.get("diagnostic") or {}
    sc = r.get("score") or {}
    return {"config": r["config"], "params": r.get("params"), "max_tokens_override": r.get("max_tokens_override"),
            "diagnostic": {k: d.get(k) for k in ("class", "http", "finish_reason", "completion_tokens",
                                                 "reasoning_tokens", "content_chars", "json", "entries", "ms")},
            "samples": sc.get("samples"), "calls_ok": sc.get("calls_ok"), "score": sc.get("score"),
            "parts": sc.get("parts"), "new_unique": sc.get("new_unique"), "expected": sc.get("expected"),
            "median_call_s": sc.get("median_s"), "p95_call_s": sc.get("p95_s"),
            "tokens_per_new_word": sc.get("tokens_per_new_word"),
            "completion_tokens_per_call": [(c.get("usage") or {}).get("completion")
                                           for smp in (r.get("samples") or []) for c in (smp.get("calls") or [])]}


def build_closure(targeted: Dict[str, Any], calls: List[Dict[str, Any]],
                  followup: Optional[Dict[str, Any]] = None,
                  followup_calls: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
    """Per-model closure findings: reasoning controls, third-party attempts, PII shapes, and the
    follow-up's default-effort baseline and 12-sample stage."""
    out: Dict[str, Any] = {"models": {}, "pii": None}
    for mid, v in (targeted.get("reasoning") or {}).items():
        if "runs" not in v:
            out["models"][mid] = {"error": v.get("error")}
            continue
        out["models"][mid] = {
            "label": v.get("label"), "best": v.get("best"), "runs": [_run_row(r) for r in v["runs"]],
            "json_mode": v.get("json_mode") and {k: v["json_mode"].get(k) for k in
                                                 ("class", "http", "json", "entries", "ms")}}
    for mid, v in (targeted.get("third_party") or {}).items():
        out["models"].setdefault(mid, {})["third_party"] = {
            "verdict": v.get("verdict"),
            "attempts": [{k: a.get(k) for k in ("attempt", "class", "http", "ms", "finish_reason",
                                                "reasoning_tokens", "completion_tokens", "detail")}
                         for a in v.get("attempts", [])]}
    pii = targeted.get("pii")
    tried = list((pii or {}).get("tried") or [])
    if followup:
        for mid, b in (followup.get("baseline") or {}).items():
            out["models"].setdefault(mid, {})["default_effort"] = _run_row(b)
        for mid, r in (followup.get("stage1") or {}).items():
            out["models"].setdefault(mid, {})["stage1_12"] = {**_run_row(r), "run": "followup"}
        tried += list((followup.get("pii") or {}).get("tried") or [])
    if pii or tried:
        out["pii"] = {"working_shape": (pii or {}).get("working_shape"), "recall": (pii or {}).get("recall"),
                      "tried": tried}
    # network latency of successful calls in both closure runs (gateway and direct)
    g: Dict[str, List[int]] = {}
    for c in list(calls) + list(followup_calls or []):
        if c.get("kind") in ("http", "http-direct") and c.get("status") == 200 and c.get("model") \
                and isinstance(c.get("ms"), int):
            g.setdefault(c["model"], []).append(c["ms"])
    for mid, v in g.items():
        out["models"].setdefault(mid, {})["latency_ms"] = {"calls": len(v), "median": statistics.median(v),
                                                           "p95": _pct(v, 0.95)}
    out["calls"] = {"total": (targeted.get("calls") or {}).get("total"),
                    "followup_total": ((followup or {}).get("calls") or {}).get("total"),
                    "logged": len(calls) + len(followup_calls or [])}
    return out


def build(results: Dict[str, Any], calls: List[Dict[str, Any]],
          targeted: Optional[Dict[str, Any]] = None, targeted_calls: Optional[List[Dict[str, Any]]] = None,
          closure_run: Optional[Dict[str, Any]] = None, followup: Optional[Dict[str, Any]] = None,
          followup_calls: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
    doc: Dict[str, Any] = {
        "schema": 1,
        "main_run": {**MAIN_RUN, "date": str(results.get("started", ""))[:10], "started": results.get("started"),
                     "finished": results.get("finished"), "calls": (results.get("calls") or {}).get("total"),
                     "max_rpm": (results.get("config") or {}).get("max_rpm")},
        "notes": ["Latency is network time of successful HTTP calls from the per-call log.",
                  "Scores are Phase 1 measurements on Vocabist's own prompts; they are evidence, not guarantees.",
                  "A model absent from a section was not tested on that workload."],
    }
    doc.update(build_main(results, calls))
    if targeted is not None:
        doc["closure_run"] = closure_run or {}
        doc["closure"] = build_closure(targeted, targeted_calls or [], followup, followup_calls)
    return doc


def load_inputs():
    results = json.loads((PHASE1 / "results.json").read_text())
    calls = json.loads((PHASE1 / "calls.json").read_text())
    targeted = targeted_calls = closure_run = followup = followup_calls = None
    if (PHASE1 / "results_targeted.json").exists():
        targeted = json.loads((PHASE1 / "results_targeted.json").read_text())
        targeted_calls = json.loads((PHASE1 / "calls_targeted.json").read_text())
        closure_run = json.loads(CLOSURE_RUN_FILE.read_text()) if CLOSURE_RUN_FILE.exists() else {}
    if (PHASE1 / "results_targeted_followup.json").exists():
        followup = json.loads((PHASE1 / "results_targeted_followup.json").read_text())
        followup_calls = json.loads((PHASE1 / "calls_targeted_followup.json").read_text())
    return results, calls, targeted, targeted_calls, closure_run, followup, followup_calls


def render() -> str:
    return json.dumps(build(*load_inputs()), indent=1, sort_keys=True, ensure_ascii=False) + "\n"


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args(argv)
    text = render()
    if a.check:
        if not OUT.exists() or OUT.read_text() != text:
            print("ai/benchmark_summary.json is out of date: run python tools/ai_benchmark_summary.py")
            return 1
        print("ai/benchmark_summary.json is up to date")
        return 0
    OUT.write_text(text)
    print(f"wrote {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
