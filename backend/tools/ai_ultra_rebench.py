"""Nemotron 3 Ultra re-benchmark against the Phase 1 finalists (LIVE; NVIDIA API Catalog).

    python tools/ai_ultra_rebench.py --out OUT_DIR [--max-rpm 20] [--max-calls 700] [--only a,b,c,d]

Compares nemotron-ultra, nemotron-super-vl, nemotron-bolt, inkling-2-mini and nemotron-lightning with the
Phase 1 methodology (tools/ai_model_benchmark.py is imported, not copied): identical prompts, the same
SAMPLE_PLAN, the same scorer (deterministic checks carry at least half of every quality weight; an LLM
judge from another model is a secondary signal only) and the same gateway code the app uses, with each
request pinned to the model under test and sent with that model's registry request parameters.

  a  Endpoint verification: model id, authentication, request format, reasoning parameters, output limits,
     latency, and the failure class when it does not work (auth / retired / 429 / overload / unsupported).
  b  Controlled quality: the first 12 SAMPLE_PLAN configurations (every CEFR level, exam and part of speech).
  c  The production generation engine (vocab_generation.GenerationEngine) asked for 100 NEW words against an
     isolated in-memory copy of the curated library: duplicates must not count, retry and fallback behave as in
     production, new words are REVIEW / AI_GENERATED, and no curated word is changed. Never a database.
  d  Reliability and repeatability: all 30 SAMPLE_PLAN configurations plus a repeat of the first 4; success,
     timeout, 429, 5xx and valid-JSON rates, median and p95 latency, retries and yield.

Safety: only NVIDIA_API_KEY (read from the environment, sent only in an Authorization header); no database,
no Supabase, no production state directory; every outbound call passes one rate limiter and is logged by model,
status and latency; artifacts contain no request headers and no key. Ultra is NOT promoted by this tool and no
routing is changed.
"""
from __future__ import annotations

import argparse
import asyncio
import contextvars
import copy
import hashlib
import json
import os
import re
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

import ai_model_benchmark as B  # noqa: E402  (Phase 1 harness: limiter, pinning, scoring, bank, repo)

MODELS = ["nemotron-ultra", "nemotron-super-vl", "nemotron-bolt", "inkling-2-mini", "nemotron-lightning"]
JUDGE_FOR = {"nemotron-ultra": "nemotron-super-vl"}      # Phase 1: Ultra judged the others, Super VL judged Ultra
DEFAULT_JUDGE = "nemotron-ultra"
ENGINE_PARAMS = {"cefr": "A1", "exam": "ielts", "part_of_speech": "noun", "enrichment_level": "standard"}  # as Phase 1


def _plan(part: int) -> List[Any]:
    """30 (CEFR, exam, part of speech) configurations that are not in the Phase 1 plan; part 0 and part 1 never overlap."""
    import itertools
    import random
    pool = sorted(c for c in itertools.product(B.LEVELS, B.EXAMS, B.POS) if c not in set(B.SAMPLE_PLAN))
    random.Random(11).shuffle(pool)
    return pool[30 * part:30 * part + 30]


# Independent fixtures: fixture 1 is the Phase 1 plan and engine fixture (comparable with every earlier number);
# 2 and 3 use other configurations for the samples AND another level / exam / part of speech for the 100-word run.
FIXTURES: Dict[int, Dict[str, Any]] = {
    1: {"plan": list(B.SAMPLE_PLAN), "engine": ENGINE_PARAMS},
    2: {"plan": _plan(0), "engine": {"cefr": "B2", "exam": "toefl", "part_of_speech": "verb", "enrichment_level": "standard"}},
    3: {"plan": _plan(1), "engine": {"cefr": "C1", "exam": "gre", "part_of_speech": "adjective", "enrichment_level": "standard"}},
}
REPEAT_N = 4
CHAIN: contextvars.ContextVar = contextvars.ContextVar("rebench_chain", default=None)
PARTS = ("a", "b", "c", "d")


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def failure_class(code: Optional[str], http: Optional[int]) -> str:
    """One class per failure so an auth problem, a retired model, a rate limit, an overload and an unsupported
    request are never conflated."""
    if http == 429 or code == "rate_limited":
        return "rate_limited"
    if http in (401, 403) or code == "auth_error":
        return "auth_error"
    if http == 410:
        return "retired"
    if http in (404,) or code == "model_unavailable":
        return "not_found"
    if http in (400, 422) or code in ("bad_request", "unsupported_operation"):
        return "unsupported_request"
    if http == 503:
        return "overloaded"
    if http and http >= 500 or code == "provider_server_error":
        return "server_error"
    if code == "timeout":
        return "timeout"
    if code in ("connection_error", "connection"):
        return "connection"
    if code == "malformed_output":
        return "malformed_output"
    return code or "unknown"


def percentile(xs: List[float], q: float) -> Optional[float]:
    return B.pct(xs, q)


def install_chain_hook() -> None:
    """Let one engine run use a real fallback chain (ultra -> super-vl -> bolt) instead of a single pinned model."""
    from ai import registry, router
    prev = router.resolve_chain

    def resolve(task, cfg, prefer_model=None):
        keys = CHAIN.get()
        if keys and not B.ONLY_MODEL.get():
            return [s for s in (registry.get_model(k) for k in keys) if s]
        return prev(task, cfg, prefer_model)

    resolve._chain_hook = True
    resolve._bench_hook = True                           # it sits on top of the Phase 1 pinning hook
    if not getattr(prev, "_chain_hook", False):          # idempotent: one layer however many runs share the process
        router.resolve_chain = resolve


def http_rows(model_id: str, tag_prefix: str = "") -> List[Dict[str, Any]]:
    return [c for c in B.LOG if c.get("kind") == "http" and c.get("model") == model_id
            and (not tag_prefix or str(c.get("tag", "")).startswith(tag_prefix))]


def reliability(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Rates over the provider HTTP calls of one model (every retry and fallback attempt counts)."""
    n = len(rows)
    ok = [r for r in rows if r.get("status") == 200]
    timeouts = [r for r in rows if r.get("status") is None and str(r.get("error", "")).lower().find("timeout") >= 0]
    c429 = [r for r in rows if r.get("status") == 429]
    c5xx = [r for r in rows if isinstance(r.get("status"), int) and r["status"] >= 500]
    lat = [r["ms"] / 1000 for r in ok if isinstance(r.get("ms"), (int, float))]
    out = {"calls": n, "ok": len(ok), "success_rate": round(len(ok) / n, 3) if n else None,
           "timeouts": len(timeouts), "http_429": len(c429), "http_5xx": len(c5xx),
           "other_failures": n - len(ok) - len(timeouts) - len(c429) - len(c5xx),
           "median_s": percentile(lat, 0.5), "p95_s": percentile(lat, 0.95)}
    return out


def sample_stats(samples: List[Dict[str, Any]]) -> Dict[str, Any]:
    n = len(samples)
    okc = sum(1 for s in samples if s.get("ok"))
    full = sum(1 for s in samples if s.get("ok") and len(s.get("entries") or []) >= B.WORDS_PER_SAMPLE)
    retries = sum(len(s.get("retries") or []) for s in samples)
    fallbacks = sum(1 for s in samples for c in (s.get("calls") or []) if not c.get("ok"))
    return {"samples": n, "valid_json_samples": okc, "valid_json_rate": round(okc / n, 3) if n else None,
            "full_yield_samples": full, "same_model_retries": retries, "failed_model_calls": fallbacks,
            "error_classes": sorted({str(s.get("error")) for s in samples if not s.get("ok")})}


def repeatability(first: List[Dict[str, Any]], again: List[Dict[str, Any]]) -> Dict[str, Any]:
    from vocab_schema import normalize_headword
    rows = []
    for a, b in zip(first, again):
        wa = {normalize_headword(e.get("headword")) for e in a.get("entries") or []}
        wb = {normalize_headword(e.get("headword")) for e in b.get("entries") or []}
        union = wa | wb
        rows.append({"config": [a.get("cefr"), a.get("exam"), a.get("pos")], "first_ok": bool(a.get("ok")),
                     "again_ok": bool(b.get("ok")), "first_n": len(wa), "again_n": len(wb),
                     "overlap": round(len(wa & wb) / len(union), 3) if union else None})
    both = [r for r in rows if r["first_ok"] and r["again_ok"]]
    return {"pairs": rows, "both_succeeded": len(both),
            "mean_overlap": round(sum(r["overlap"] or 0 for r in both) / len(both), 3) if both else None}


# --------------------------------------------------------------------------- #
# Stage A: endpoint verification
# --------------------------------------------------------------------------- #
async def _one_call(key: str, spec, messages, *, max_tokens: int, expect_json: bool, label: str) -> Dict[str, Any]:
    from ai.providers import get_provider
    t0, w = B.stopwatch()
    tok = B.CALL_TAG.set(f"A:{key}:{label}")
    try:
        out = await get_provider(spec.provider).chat(spec, messages, temperature=0.0, max_tokens=max_tokens,
                                                     expect_json=expect_json)
        text = out.get("text") or ""
        usage = out.get("usage") or {}
        res = {"label": label, "ok": True, "ms": B.elapsed_ms(t0, w), "http": 200, "served_model": out.get("served_model"),
               "usage": usage, "reasoning_tokens": (usage.get("completion_tokens_details") or {}).get("reasoning_tokens"),
               "content_chars": len(text.strip()), "max_tokens": max_tokens}
        if expect_json:
            try:
                json.loads(text)
                res["json_valid"] = True
            except ValueError:
                res["json_valid"] = False
        return res
    except B.Budget:
        raise
    except Exception as e:  # noqa: BLE001
        code, http = getattr(e, "code", type(e).__name__), getattr(e, "http_status", None)
        return {"label": label, "ok": False, "ms": B.elapsed_ms(t0, w), "http": http, "error_code": code,
                "class": failure_class(code, http), "retry_after": getattr(e, "retry_after", None),
                "detail": str(getattr(e, "detail", "") or getattr(e, "message", ""))[:200], "max_tokens": max_tokens}
    finally:
        B.CALL_TAG.reset(tok)


async def stage_a(key: str) -> Dict[str, Any]:
    from ai import registry
    spec = registry.get_model(key)
    if spec is None:
        return {"key": key, "status": "NOT_REGISTERED"}
    floor = spec.min_output_tokens or 0
    probe_spec = copy.copy(spec)
    probe_spec.min_output_tokens = None
    r: Dict[str, Any] = {"key": key, "model_id": spec.model_id, "lifecycle": spec.lifecycle,
                         "request_params": spec.request_params, "min_output_tokens": spec.min_output_tokens,
                         "timeout_s": spec.timeout_s, "json_mode": bool(getattr(spec, "json_mode", False))}
    r["minimal"] = await _one_call(key, probe_spec, [{"role": "user", "content": "Reply with exactly: ok"}],
                                   max_tokens=24, expect_json=False, label="minimal-24")
    r["json_request"] = await _one_call(
        key, spec, [{"role": "user", "content": 'Return ONLY this JSON object with two real English words: '
                                                '{"words":["word1","word2"]}'}],
        max_tokens=max(600, floor), expect_json=True, label="json-registry-params")
    if key == "nemotron-ultra":
        # what does the reasoning control change? same request without the registry request params
        bare = copy.copy(spec)
        bare.request_params = {}
        bare.min_output_tokens = None
        r["without_registry_params"] = await _one_call(
            key, bare, [{"role": "user", "content": "Reply with exactly: ok"}], max_tokens=600, expect_json=False,
            label="ultra-no-request-params")
    ok = r["minimal"]["ok"] and r["json_request"]["ok"]
    r["status"] = "AVAILABLE" if ok else (r["minimal"].get("class") or r["json_request"].get("class") or "FAILED").upper()
    return r


# --------------------------------------------------------------------------- #
# Stage C: the production engine, isolated
# --------------------------------------------------------------------------- #
def _fingerprint(doc: Dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(doc, sort_keys=True, default=str).encode()).hexdigest()


async def engine_check(label: str, bank, requested: int, params: Dict[str, Any], *, pinned_key: Optional[str] = None,
                       chain: Optional[List[str]] = None, config_overrides: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """The real GenerationEngine on an in-memory copy of the curated library, with checks the Phase 1 run
    did not make: curated words untouched, new words REVIEW and AI_GENERATED, duplicates never counted."""
    import generation_job_store as gjs
    import vocab_generation as vg
    from ai import jobs as ai_jobs
    store = gjs.CasJobStore(gjs.MemoryJobBackend())
    repo = B.BankRepo(bank)
    before = {wid: _fingerprint(w) for wid, w in repo.words.items()}
    job = vg.new_job_record(f"rebench_{label}", dict(params, count=requested), "benchmark", time.time())
    await store.create(job)

    async def gen(count, avoid, p, j):
        if pinned_key:
            return await B.pinned(pinned_key, lambda: ai_jobs._generate(count, avoid, p, j), tag=f"C:{label}")
        tok1, tok2 = CHAIN.set(chain), B.CALL_TAG.set(f"C:{label}")
        try:
            return await ai_jobs._generate(count, avoid, p, j)
        finally:
            CHAIN.reset(tok1)
            B.CALL_TAG.reset(tok2)

    calls_before = len(B.LOG)
    t0 = time.monotonic()
    out = await vg.GenerationEngine(store=store, repo=repo, generate_fn=gen, config=vg.GenerationConfig(**(config_overrides or {}))).run(job["id"])
    out = out or await store.get(job["id"])
    seconds = round(time.monotonic() - t0, 1)
    new_ids = [i for i in repo.words if i not in before]
    changed = [i for i in before if _fingerprint(repo.words[i]) != before[i]]
    not_review = [i for i in new_ids if repo.words[i].get("status") != "REVIEW"]
    not_ai = [i for i in new_ids if repo.words[i].get("provenance") != "AI_GENERATED"]
    rows = [c for c in B.LOG[calls_before:] if c.get("kind") == "http" and str(c.get("tag", "")).startswith(f"C:{label}")]
    tokens = out.get("tokens") or {}
    return {
        "label": label, "model": pinned_key, "chain": chain, "requested": requested,
        "status": out.get("status"), "stop_reason": out.get("stop_reason"), "stop_detail": out.get("stop_detail"),
        "seconds": seconds, "valid_count": out.get("valid_count"), "generated_count": out.get("generated_count"),
        "duplicate_count": out.get("duplicate_count"), "duplicate_breakdown": out.get("duplicate_breakdown"),
        "invalid_count": out.get("invalid_count"), "batches": out.get("batches"), "failed_batches": out.get("failed_batches"),
        "retry_count": out.get("retry_count"), "model_calls": out.get("model_calls"), "tokens": tokens,
        "http_calls": len(rows), "http_by_status": {str(k): sum(1 for r in rows if r.get("status") == k)
                                                   for k in sorted({r.get("status") for r in rows}, key=str)},
        "new_words_in_repository": len(new_ids), "count_matches_repository": out.get("valid_count") == len(new_ids),
        "curated_words_changed": len(changed), "new_words_not_in_review": len(not_review),
        "new_words_not_ai_generated": len(not_ai),
        "unique_new_words": len({repo.words[i]["headword"].lower() for i in new_ids}),
        "sample_new_words": [repo.words[i]["headword"] for i in new_ids[:30]],
        "log_tail": (out.get("log") or [])[-12:],
        "reached_requested": (out.get("valid_count") or 0) >= requested,
    }


# --------------------------------------------------------------------------- #
# Orchestration
# --------------------------------------------------------------------------- #
async def main_async(a) -> Dict[str, Any]:
    B.LIMITER = B.Limiter(a.max_rpm, a.max_calls)
    B.install_gateway_hooks()
    install_chain_hook()
    from ai import registry
    fx = FIXTURES[a.fixture]
    plan, eparams = fx["plan"], fx["engine"]
    parts = [p for p in (a.only.split(",") if a.only else PARTS) if p in PARTS]
    keys = [k for k in (a.models.split(",") if a.models else MODELS) if registry.get_model(k)]
    R: Dict[str, Any] = {"started": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "parts": parts, "models": keys,
                         "fixture": a.fixture, "plan": [list(c) for c in plan],
                         "config": {"max_rpm": a.max_rpm, "max_calls": a.max_calls, "engine_words": a.engine_words,
                                    "words_per_sample": B.WORDS_PER_SAMPLE, "engine_params": eparams},
                         "methodology": "Phase 1 harness (tools/ai_model_benchmark.py): same SAMPLE_PLAN, scorer, judge "
                                        "scheme and gateway code; each model pinned with its registry request parameters.",
                         "notes": []}
    bank = B.load_bank()
    bank_keys = {w["headword"] for w in bank}
    R["bank_size"] = len(bank)
    sem = asyncio.Semaphore(a.concurrency)
    # The circuit breaker would skip a slow model after a few failures and turn a measurement of the MODEL into a
    # measurement of the breaker. It is off for parts a, b, d and the pinned engine runs, and on for the
    # fallback-chain engine run, which is where production behaviour is being checked.
    os.environ["AI_CIRCUIT_BREAKER"] = "0"
    R["notes"].append("circuit breaker disabled for parts a, b, d and pinned engine runs; enabled for the fallback-chain run")

    async def guarded(fn):
        async with sem:
            try:
                return await fn()
            except B.Budget as e:
                return {"ok": False, "error": "BUDGET", "detail": str(e), "entries": [], "raw_count": 0}

    # ---- A ------------------------------------------------------------- #
    if "a" in parts:
        R["stage_a"] = {}
        for k in keys:
            try:
                R["stage_a"][k] = await stage_a(k)
            except B.Budget as e:
                R["stage_a"][k] = {"key": k, "status": "NOT_TESTED", "detail": str(e)}
    usable = [k for k in keys if (R.get("stage_a", {}).get(k, {}).get("status", "AVAILABLE") == "AVAILABLE")]
    R["usable_models"] = usable

    # ---- B + D --------------------------------------------------------- #
    vocab: Dict[str, Dict[str, Any]] = {}
    if "b" in parts or "d" in parts:
        async def run_plan(key, plan):
            out = []
            for cefr, exam, pos in plan:
                s = await guarded(lambda: B.vocab_sample(key, cefr, exam, pos, B.avoid_for(bank, cefr, pos)))
                s.update({"cefr": cefr, "exam": exam, "pos": pos})
                out.append(s)
            return out

        want = plan[:12] if "d" not in parts else plan[:30]
        got = await asyncio.gather(*[run_plan(k, want) for k in usable])
        for k, samples in zip(usable, got):
            vocab[k] = {"samples": samples}

        async def judge_model(key):
            jk = JUDGE_FOR.get(key, DEFAULT_JUDGE)
            if jk == key or jk not in usable:
                jk = next((m for m in ("nemotron-super-vl", "nemotron-ultra") if m != key and m in usable), None)
            if jk is None:
                return
            vocab[key]["judge_model"] = jk
            for s in vocab[key]["samples"][:a.judge_samples]:
                if s["entries"]:
                    j = await guarded(lambda: B.judge_entries(jk, s["entries"], s["cefr"]))
                    s["judge"] = j if isinstance(j, list) else None
        await asyncio.gather(*[judge_model(k) for k in vocab])

        for k, v in vocab.items():
            v["stage_b"] = B.score_vocab(v["samples"][:12], bank_keys)
            if "d" in parts:
                v["stage_d"] = B.score_vocab(v["samples"][:30], bank_keys)
                v["samples_stats"] = sample_stats(v["samples"])
        if "d" in parts:
            rep = await asyncio.gather(*[run_plan(k, plan[:REPEAT_N]) for k in vocab])
            for k, again in zip(list(vocab), rep):
                vocab[k]["repeat"] = repeatability(vocab[k]["samples"][:REPEAT_N], again)
                vocab[k]["repeat_samples_stats"] = sample_stats(again)
                vocab[k]["samples_for_repeat"] = again
            for k in vocab:                      # reliability over every sample call, repeats included
                spec = registry.get_model(k)
                vocab[k]["reliability"] = reliability(http_rows(spec.model_id, f"vocab:{k}"))
        out_dir = Path(a.out)
        (out_dir / "samples").mkdir(parents=True, exist_ok=True)
        for k, v in vocab.items():
            (out_dir / "samples" / f"{k}.json").write_text(json.dumps(
                {"model": k, "samples": v["samples"], "repeat": v.get("samples_for_repeat")}, ensure_ascii=False, indent=1,
                default=str))
        R["vocabulary"] = {k: {kk: vv for kk, vv in v.items() if kk not in ("samples", "samples_for_repeat")}
                           for k, v in vocab.items()}

    # ---- C ------------------------------------------------------------- #
    if "c" in parts:
        R["engine_runs"] = {}
        for k in usable:                          # one at a time: its wall time is then not shared with other runs
            try:
                R["engine_runs"][k] = await engine_check(f"pinned-{k}", bank, a.engine_words, eparams, pinned_key=k)
            except B.Budget as e:
                R["engine_runs"][k] = {"status": "NOT_TESTED", "detail": str(e)}
        if "nemotron-ultra" in usable and "nemotron-super-vl" in usable and not a.no_chain:
            chain = ["nemotron-ultra", "nemotron-super-vl", "nemotron-bolt"]
            os.environ["AI_CIRCUIT_BREAKER"] = "1"
            try:
                R["engine_runs"]["chain:ultra>super-vl>bolt"] = await engine_check(
                    "chain-ultra-first", bank, a.engine_words, eparams, chain=chain)
            except B.Budget as e:
                R["engine_runs"]["chain:ultra>super-vl>bolt"] = {"status": "NOT_TESTED", "detail": str(e)}
            if a.fixture >= 2:
                # live fallback and circuit breaker: the first model of this chain is retired by the provider (HTTP 410,
                # re-confirmed in Phase 2), so every call must fall through to Ultra and the breaker must open for it
                try:
                    R["engine_runs"]["chain:retired>ultra>super-vl"] = await engine_check(
                        "chain-retired-first", bank, a.engine_words, eparams,
                        chain=["kimi-k3", "nemotron-ultra", "nemotron-super-vl"])
                    R["engine_runs"]["chain:retired>ultra>super-vl"]["circuit"] = [
                        c for c in __import__("ai.health", fromlist=["breaker"]).breaker.snapshot() if c["model"] == "kimi-k3"]
                except B.Budget as e:
                    R["engine_runs"]["chain:retired>ultra>super-vl"] = {"status": "NOT_TESTED", "detail": str(e)}

    R["calls"] = {"total": len(B.LOG), "by_status": {str(k): sum(1 for c in B.LOG if c.get("status") == k)
                                                    for k in sorted({c.get("status") for c in B.LOG}, key=str)},
                  "limiter_calls": B.LIMITER.calls}
    R["summary"] = summarise(R)
    R["finished"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    return R


# --------------------------------------------------------------------------- #
# Summary (pure: tested)
# --------------------------------------------------------------------------- #
def summarise(R: Dict[str, Any]) -> Dict[str, Any]:
    """One comparison row per model from the raw results. No judgement: numbers only."""
    rows = {}
    for k in R.get("models", []):
        v = (R.get("vocabulary") or {}).get(k) or {}
        e = (R.get("engine_runs") or {}).get(k) or {}
        a = (R.get("stage_a") or {}).get(k) or {}
        d = v.get("stage_d") or {}
        b = v.get("stage_b") or {}
        rel = v.get("reliability") or {}
        rows[k] = {
            "endpoint": a.get("status"),
            "stage_b_score": b.get("score"), "stage_d_score": d.get("score"),
            "new_unique_of_expected": f'{d.get("new_unique")}/{d.get("expected")}' if d else None,
            "median_sample_s": d.get("median_s"), "p95_sample_s": d.get("p95_s"),
            "tokens_per_new_word": d.get("tokens_per_new_word"),
            "valid_json_rate": (v.get("samples_stats") or {}).get("valid_json_rate"),
            "http_success_rate": rel.get("success_rate"), "timeouts": rel.get("timeouts"), "http_429": rel.get("http_429"),
            "http_5xx": rel.get("http_5xx"),
            "repeat_overlap": (v.get("repeat") or {}).get("mean_overlap"),
            "engine_status": e.get("status"), "engine_valid": e.get("valid_count"), "engine_seconds": e.get("seconds"),
            "engine_model_calls": e.get("model_calls"), "engine_failed_batches": e.get("failed_batches"),
            "engine_integrity_ok": (e.get("curated_words_changed") == 0 and e.get("new_words_not_in_review") == 0
                                    and e.get("new_words_not_ai_generated") == 0 and e.get("count_matches_repository"))
            if e and "valid_count" in e else None,
        }
    return rows


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--max-rpm", type=float, default=20.0)
    ap.add_argument("--max-calls", type=int, default=700)
    ap.add_argument("--concurrency", type=int, default=5)
    ap.add_argument("--judge-samples", type=int, default=4)
    ap.add_argument("--engine-words", type=int, default=100)
    ap.add_argument("--only", default="", help="comma list of parts a,b,c,d (default: all)")
    ap.add_argument("--models", default="", help="comma list of registry keys (default: the five finalists)")
    ap.add_argument("--fixture", type=int, default=1, choices=sorted(FIXTURES), help="1 = Phase 1 plan; 2, 3 = independent fixtures")
    ap.add_argument("--no-chain", action="store_true", help="skip the ultra-first fallback-chain engine run")
    a = ap.parse_args(argv)
    if not os.environ.get("NVIDIA_API_KEY"):
        print("NVIDIA_API_KEY is not set: nothing was called (no live results).")
        return 2
    state = tempfile.mkdtemp(prefix="vocabist-rebench-state-")
    os.environ["VOCABIST_AI_STATE_DIR"] = state
    from ai import state_store
    state_store.configure(state)                   # never the production state directory
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    R = asyncio.run(main_async(a))
    (out / "results.json").write_text(json.dumps(R, ensure_ascii=False, indent=1, default=str))
    safe = [{k: v for k, v in c.items() if k != "detail" or len(str(v)) < 300} for c in B.LOG]
    (out / "calls.json").write_text(json.dumps(safe, ensure_ascii=False, indent=0, default=str))
    print(f"done: {R['calls']['total']} calls -> {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
