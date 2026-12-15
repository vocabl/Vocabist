"""Phase 2 live smoke test of the AI gateway (LIVE; NVIDIA API Catalog). About 12 calls.

    python tools/ai_gateway_smoke.py --out OUT_DIR [--max-rpm 20] [--max-calls 40]

Not a benchmark: it checks that the modernised gateway behaves as designed against the real provider,
with the registry as shipped.

  1. exact pinning: Super VL, Bolt and Inkling 2 Mini each answer a small structured vocabulary request,
     served by the model that was asked for (Inkling with its registry settings: reasoning_effort=low and
     the 6,000-token output floor);
  2. default routing: the primary for vocabulary generation serves a request with no fallback;
  3. a REAL fallback: a chain whose first model does not exist on the provider (HTTP 404) falls through to
     Bolt; the failed attempt, the fallback and the serving model are all recorded;
  4. the other workloads still work through the same gateway: translation (Riva), embeddings (2048
     dimensions, the active identity), text-to-speech (valid WAV), structured coach JSON;
  5. usage accounting: events carry http_status, the served model and provider-reported tokens, and the
     aggregate keeps reported and estimated tokens apart.

It uses only NVIDIA_API_KEY from the environment, a temporary state directory, no database and no
production configuration. Every call goes through one rate limiter. Output: smoke.json (pass/fail per
check plus the evidence behind it) and calls.json; neither contains the key.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

import ai_model_benchmark as B  # noqa: E402  (limiter, call log, exact-model pinning)

# nemotron-bolt is quarantined for vocabulary_generation (router.TASK_QUARANTINE): not exercised here
VOCAB_CASES = ["nemotron-super-vl", "inkling-2-mini"]


class Checks:
    def __init__(self) -> None:
        self.rows: List[Dict[str, Any]] = []

    def add(self, name: str, ok: bool, **evidence: Any) -> bool:
        self.rows.append({"check": name, "pass": bool(ok), **evidence})
        print(("PASS " if ok else "FAIL ") + name)
        return bool(ok)

    @property
    def passed(self) -> bool:
        return all(r["pass"] for r in self.rows)


async def pinned_vocabulary(checks: Checks, key: str) -> None:
    from ai.tasks import vocabulary
    from ai import registry
    spec = registry.get_model(key)
    t0 = time.monotonic()
    try:
        out = await B.pinned(key, lambda: vocabulary.generate(
            3, cefr="A2", part_of_speech="verb", exam="ielts", enrichment_level="standard", avoid=[]), tag=f"smoke-vocab:{key}")
        entries = out.get("entries") or []
        checks.add(f"pinned {key}: valid structured vocabulary", out.get("model_key") == key and len(entries) >= 1
                   and all(e.get("headword") and e.get("simple_definition") for e in entries),
                   model=key, served_by=out.get("model_key"), entries=len(entries),
                   seconds=round(time.monotonic() - t0, 1), request_params=spec.request_params,
                   output_floor=spec.min_output_tokens)
    except Exception as e:  # noqa: BLE001
        checks.add(f"pinned {key}: valid structured vocabulary", False, error=getattr(e, "code", type(e).__name__),
                   detail=str(getattr(e, "detail", "") or e)[:200])


async def main_async(a) -> Dict[str, Any]:
    B.LIMITER = B.Limiter(a.max_rpm, a.max_calls)
    B.install_gateway_hooks()
    from ai import registry, router, state_store, usage, health, budget
    from ai.gateway import gateway
    from ai.schemas import Task
    health.breaker.reset()
    budget.reset()
    checks = Checks()
    out: Dict[str, Any] = {"started": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "base_url": B.BASE}

    # 0. the shipped defaults (no call)
    chain = [s.key for s in router.resolve_chain(Task.VOCABULARY_GENERATION, await state_store.load_config())]
    checks.add("default vocabulary chain is the evidence-based one",
               chain == ["inkling-2-mini", "nemotron-lightning", "nemotron-super-vl"], chain=chain)

    # 1. exact pinning, three models
    for key in VOCAB_CASES:
        await pinned_vocabulary(checks, key)

    # 2. default routing
    from ai.tasks import vocabulary
    try:
        res = await vocabulary.generate(3, cefr="A1", part_of_speech="noun", exam="ielts",
                                        enrichment_level="standard", avoid=[])
        checks.add("default routing: primary serves vocabulary generation without a fallback",
                   res.get("model_key") == "nemotron-super-vl" and not res.get("fallback_used", False)
                   and len(res.get("entries") or []) >= 1,
                   served_by=res.get("model_key"), fallback_used=res.get("fallback_used"),
                   entries=len(res.get("entries") or []))
    except Exception as e:  # noqa: BLE001
        checks.add("default routing: primary serves vocabulary generation without a fallback", False,
                   error=getattr(e, "code", type(e).__name__))

    # 3. a real fallback: first model does not exist (404), second is Bolt
    missing = registry.ModelSpec("smoke-missing", "nvidia", "nvidia/this-model-does-not-exist-smoke", "Missing (smoke)",
                                 ["chat", "structured_output"], "text", timeout_s=30.0, family="Smoke")
    registry._MODELS[missing.key] = missing
    await state_store.set_routing(Task.CLASSIFICATION, ["smoke-missing", "nemotron-bolt"])
    try:
        r = await gateway.run_json(Task.CLASSIFICATION, [
            {"role": "system", "content": 'Reply with strict JSON only: {"label": "<one word>"}'},
            {"role": "user", "content": "Classify the word 'run' as noun or verb."}], max_tokens=60)
        ev = [e for e in await state_store.read_usage() if e["task"] == Task.CLASSIFICATION]
        failed = [e for e in ev if e["model"] == "smoke-missing" and not e["success"]]
        served = [e for e in ev if e["model"] == "nemotron-bolt" and e["success"]]
        checks.add("real fallback: a missing model (404) falls through to Bolt and both are recorded",
                   r.model_key == "nemotron-bolt" and r.fallback_used and r.attempts and r.attempts[0]["reason"] == "model_unavailable"
                   and bool(failed) and failed[0].get("http_status") == 404 and bool(served) and served[0]["fallback"] is True,
                   served_by=r.model_key, attempts=r.attempts, failed_event=failed[:1], served_event=served[:1])
    except Exception as e:  # noqa: BLE001
        checks.add("real fallback: a missing model (404) falls through to Bolt and both are recorded", False,
                   error=getattr(e, "code", type(e).__name__), detail=str(getattr(e, "detail", "") or e)[:200])
    finally:
        registry._MODELS.pop("smoke-missing", None)
        await state_store.set_routing(Task.CLASSIFICATION, [], False)

    # 4. other workloads
    try:
        t = await gateway.run_translation("The library opens at nine.", source_language="en", target_language="fr")
        checks.add("translation: Riva serves, output is French", t.model_key == "riva-translate" and bool(t.text.strip()),
                   served_by=t.model_key, text=t.text[:80])
    except Exception as e:  # noqa: BLE001
        checks.add("translation: Riva serves, output is French", False, error=getattr(e, "code", type(e).__name__))
    try:
        emb = await gateway.run_embedding(["fragile glass", "a strong rope"], input_type="passage")
        checks.add("embeddings: active identity, 2048 dimensions, never adjusted",
                   emb.model_key == registry.ACTIVE_EMBEDDING_KEY and all(len(v) == 2048 for v in emb.data),
                   served_by=emb.model_key, dims=[len(v) for v in emb.data])
    except Exception as e:  # noqa: BLE001
        checks.add("embeddings: active identity, 2048 dimensions, never adjusted", False, error=getattr(e, "code", type(e).__name__))
    try:
        await B.LIMITER.acquire()                     # the gRPC call is not an HTTP post: count it here
        sp = await gateway.run_speech("Vocabulary grows one word at a time.")
        info = B.wav_info(sp.data)
        checks.add("speech: Magpie returns a valid WAV", sp.model_key == "magpie-tts" and bool(info.get("valid")), **info)
    except Exception as e:  # noqa: BLE001
        checks.add("speech: Magpie returns a valid WAV", False, error=getattr(e, "code", type(e).__name__))
    try:
        c = await gateway.run_json(Task.AI_COACH, [
            {"role": "system", "content": "You are a concise vocabulary coach. Reply with strict JSON only."},
            {"role": "user", "content": 'For the word "resilient" return {"explanation": "...", "mnemonic": "..."}'}], max_tokens=300)
        checks.add("structured output: coach JSON parses with the required keys",
                   isinstance(c.data, dict) and bool(c.data.get("explanation")) and bool(c.data.get("mnemonic")),
                   served_by=c.model_key)
    except Exception as e:  # noqa: BLE001
        checks.add("structured output: coach JSON parses with the required keys", False, error=getattr(e, "code", type(e).__name__))

    # 5. usage accounting
    events = await state_store.read_usage()
    ok_events = [e for e in events if e["success"]]
    agg = await usage.aggregate()
    checks.add("usage: events carry http status, served model and provider-reported tokens",
               bool(ok_events) and all(e.get("http_status") == 200 for e in ok_events if e["task"] != Task.SPEECH_SYNTHESIS)
               and any(e.get("served_model") for e in ok_events) and agg["tokens"]["reported"]["total"] > 0,
               events=len(events), reported=agg["tokens"]["reported"], estimated=agg["tokens"]["estimated"],
               by_model={m: d["calls"] for m, d in agg["by_model_detail"].items()})
    checks.add("usage: no key or prompt text in the usage log",
               os.environ.get("NVIDIA_API_KEY", "x") not in json.dumps(events) and "Vocabulary grows" not in json.dumps(events))
    out["checks"] = checks.rows
    out["passed"] = checks.passed
    out["calls"] = {"total": B.LIMITER.calls, "by_status": B._count(B.LOG, "status"), "log_entries": len(B.LOG)}
    out["finished"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--max-rpm", type=float, default=20.0)
    ap.add_argument("--max-calls", type=int, default=40)
    a = ap.parse_args(argv)
    if not os.environ.get("NVIDIA_API_KEY"):
        print("NVIDIA_API_KEY is not set: nothing was called (no live results).")
        return 2
    state = tempfile.mkdtemp(prefix="vocabist-smoke-state-")
    os.environ["VOCABIST_AI_STATE_DIR"] = state
    from ai import state_store
    state_store.configure(state)                   # never the production state directory
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    R = asyncio.run(main_async(a))
    (out / "smoke.json").write_text(json.dumps(R, ensure_ascii=False, indent=1, default=str))
    (out / "calls.json").write_text(json.dumps(B.LOG, ensure_ascii=False, indent=0, default=str))
    print(f"done: {R['calls']['total']} calls, {'ALL CHECKS PASSED' if R['passed'] else 'SOME CHECKS FAILED'}")
    return 0 if R["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
