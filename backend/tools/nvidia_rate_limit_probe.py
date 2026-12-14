"""Bounded NVIDIA rate-limit probe for the vocabulary-generation models (docs/ai/PR13_FINAL_RELEASE_READINESS.md).

Records, for every HTTP response, the status, latency, ALL response headers (Set-Cookie dropped) and, for errors, the
redacted body. The requests are the real ones: the provider adapter builds them from the registry (model id,
request parameters, output floor) exactly as the gateway would; no gateway retry, no fallback, no budget ledger.

  minimal     the monitor's probe request, 5 rounds over the three models, ~5 s apart (each model ~15 s apart)
  generation  the real 20-word vocabulary request (standard enrichment), 4 rounds over the three models
  burst       4 minimal Super VL requests back to back (does a burst trigger 429 that spacing does not?)

Hard cap: --max-calls (default 40). Only the CI key from the environment; it is sent only in the Authorization
header by the adapter and never recorded. No database, no Vocabist state, no customer data.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
from typing import Any, Dict, List

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

MODELS = ["nemotron-super-vl", "inkling-2-mini", "nemotron-lightning"]
LOG: List[Dict[str, Any]] = []
T0 = time.monotonic()


class Cap(Exception):
    pass


def install(max_calls: int):
    import httpx
    from ai.providers import nvidia
    orig = httpx.AsyncClient.post
    state = {"n": 0, "tag": ""}

    async def post(self, url, *a, **kw):
        if state["n"] >= max_calls:
            raise Cap(f"hard cap of {max_calls} calls")
        state["n"] += 1
        body = kw.get("json") or {}
        t = time.monotonic()
        resp = await orig(self, url, *a, **kw)
        ms = round((time.monotonic() - t) * 1000)
        h = {k.lower(): v for k, v in resp.headers.items() if k.lower() != "set-cookie"}
        e = {"n": state["n"], "tag": state["tag"], "t_s": round(t - T0, 1), "model_id": body.get("model"),
             "max_tokens": body.get("max_tokens"), "status": resp.status_code, "ms": ms, "headers": h}
        if resp.status_code >= 400:
            e["body"] = nvidia._redact((resp.text or "")[:600])
        else:
            try:
                e["usage"] = resp.json().get("usage")
                e["finish_reason"] = ((resp.json().get("choices") or [{}])[0]).get("finish_reason")
            except Exception:  # noqa: BLE001
                e["usage"] = None
        LOG.append(e)
        return resp

    httpx.AsyncClient.post = post
    return state


async def one(state, key: str, kind: str, tag: str):
    from ai import monitor, prompts, registry
    from ai.providers import nvidia
    from ai.tasks import vocabulary
    spec = registry.get_model(key)
    state["tag"] = f"{tag}:{key}"
    try:
        if kind == "minimal":
            _, send, _ = monitor.probe_request(spec)
            await send()
        else:
            msgs = [{"role": "system", "content": prompts.vocab_generation_system()},
                    {"role": "user", "content": prompts.vocab_generation_prompt(20, cefr="B1", part_of_speech="mixed")}]
            await nvidia.NvidiaProvider().chat(spec, msgs, temperature=vocabulary.GENERATION_TEMPERATURE,
                                               max_tokens=vocabulary.generation_token_budget(20, "standard"),
                                               expect_json=True)
        return "ok"
    except Cap:
        raise
    except Exception as e:  # noqa: BLE001
        return getattr(e, "code", type(e).__name__)


async def main_async(a) -> Dict[str, Any]:
    state = install(a.max_calls)
    outcomes: List[Dict[str, Any]] = []
    try:
        for r in range(5):
            for k in MODELS:
                outcomes.append({"phase": "minimal", "round": r, "model": k, "outcome": await one(state, k, "minimal", "minimal")})
                await asyncio.sleep(a.spacing)
        for r in range(4):
            for k in MODELS:
                outcomes.append({"phase": "generation", "round": r, "model": k,
                                 "outcome": await one(state, k, "generation", "generation")})
                await asyncio.sleep(a.spacing * 2)
        for r in range(4):
            outcomes.append({"phase": "burst", "round": r, "model": MODELS[0],
                             "outcome": await one(state, MODELS[0], "minimal", "burst")})
    except Cap as e:
        outcomes.append({"stopped": str(e)})
    summary: Dict[str, Any] = {}
    for e in LOG:
        tag = e["tag"]
        s = summary.setdefault(tag, {"calls": 0, "status": {}, "ms": []})
        s["calls"] += 1
        s["status"][str(e["status"])] = s["status"].get(str(e["status"]), 0) + 1
        s["ms"].append(e["ms"])
    headers_429 = sorted({k for e in LOG if e["status"] == 429 for k in e["headers"]})
    headers_200 = sorted({k for e in LOG if e["status"] == 200 for k in e["headers"]})
    return {"started": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "spacing_s": a.spacing,
            "outcomes": outcomes, "summary": summary, "header_names_on_429": headers_429,
            "header_names_on_200": headers_200,
            "rate_limit_headers_seen": sorted(h for h in set(headers_429) | set(headers_200)
                                              if "rate" in h or "limit" in h or "retry" in h or "quota" in h),
            "log": LOG}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--max-calls", type=int, default=40)
    ap.add_argument("--spacing", type=float, default=5.0)
    a = ap.parse_args(argv)
    if not os.environ.get("NVIDIA_API_KEY"):
        print("NVIDIA_API_KEY not set", file=sys.stderr)
        return 2
    R = asyncio.run(main_async(a))
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(R, f, indent=1, sort_keys=True, default=str)
    print(json.dumps({k: R[k] for k in ("summary", "header_names_on_429", "rate_limit_headers_seen")}, indent=1)[:5000])
    return 0


if __name__ == "__main__":
    sys.exit(main())
