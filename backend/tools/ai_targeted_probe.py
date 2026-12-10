"""Phase 1 closure: targeted live probes (LIVE; NVIDIA API Catalog).

    python tools/ai_targeted_probe.py --out OUT_DIR [--max-rpm 20] [--max-calls 160]

Resolves the uncertainties left by the full run (48598650133) with a small, bounded set of
calls instead of repeating the 94-minute benchmark:

  1. Reasoning models (Inkling 2 Mini / Small, Step 5 Preview): were they failing because the
     request let reasoning consume the output budget?  Each model gets a short ladder of
     DOCUMENTED controls (reasoning_effort, a larger max_tokens) and at most one run per
     configuration. A configuration that produced nothing usable is not retried.
  2. Third-party models (MiniMax M3.1 Flash, GLM-5.3-Flash, Kimi K3.1 Pro): several controlled
     attempts at different times, each classified as timeout, rate limit, authorization,
     provider error, bad request or malformed output. One failure never ranks a model.
  3. GLiNER2 PII: the documented extraction request shapes, tried once each and stopped at the
     first that works. Parse and Transcribe are NOT called: no documented hosted request
     format / no hosted endpoint (see docs/product/AI_MODEL_AUDIT_PHASE1.md).

Same safety rules as the full benchmark: only NVIDIA_API_KEY, no database, nothing written
outside OUT_DIR, every outbound call through one rate limiter and logged (model, status,
latency), requests pinned to exactly one model, and the key is only ever sent in an
Authorization header.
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
from typing import Any, Dict, List, Optional, Tuple

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

import ai_model_benchmark as B  # noqa: E402  (the Phase 1 harness: limiter, pinning, scoring)

# --------------------------------------------------------------------------- #
# Plan: documented controls only
# --------------------------------------------------------------------------- #
# Sources of the controls (vendor documentation; NVIDIA's own reference pages refuse
# automated fetching, so whether the NVIDIA-hosted endpoint accepts a field is exactly what
# these probes establish; a rejected field is recorded as bad_request, not worked around):
#   Inkling 2: reasoning_effort none|minimal|low|medium|high|xhigh|max or 0-0.99
#              (Thinking Machines docs; "none" still thinks briefly)
#   Step 5 Preview: reasoning_effort low|medium|high (StepFun docs); cannot be switched off
#   GLM-5.3-Flash: thinking is forced on; reasoning_effort low|high|max (Z.ai docs)
#   MiniMax M3.1 Flash: reasoning_effort low|medium|high|xhigh|max, default max, "none" rejected
#   Kimi K3.1 Pro: thinking always on; reasoning_effort low|high|max, default max (Moonshot docs)
# (name, extra request params, max_tokens override or None for the production budget)
Config = Tuple[str, Dict[str, Any], Optional[int]]

LADDERS: Dict[str, List[Config]] = {
    "thinkingmachines/inkling-2-mini": [
        ("effort-none", {"reasoning_effort": "none"}, None),
        ("effort-low", {"reasoning_effort": "low"}, None),
        ("effort-low-cap6000", {"reasoning_effort": "low"}, 6000),
    ],
    "stepfun-ai/step-5-preview": [
        ("effort-low", {"reasoning_effort": "low"}, None),
        ("effort-low-cap6000", {"reasoning_effort": "low"}, 6000),
    ],
    "thinkingmachines/inkling-2-small": [
        ("effort-low", {"reasoning_effort": "low"}, None),
    ],
    "minimaxai/minimax-m3.1-flash": [("effort-low", {"reasoning_effort": "low"}, 6000)],
    "z-ai/glm-5.3-flash": [("effort-low", {"reasoning_effort": "low"}, 6000)],
    "moonshotai/kimi-k3.1-pro": [("effort-low", {"reasoning_effort": "low"}, 6000)],
}
LABELS = {
    "thinkingmachines/inkling-2-mini": "Inkling 2 Mini", "thinkingmachines/inkling-2-small": "Inkling 2 Small",
    "stepfun-ai/step-5-preview": "Step 5 Preview", "minimaxai/minimax-m3.1-flash": "MiniMax M3.1 Flash",
    "z-ai/glm-5.3-flash": "GLM-5.3-Flash", "moonshotai/kimi-k3.1-pro": "Kimi K3.1 Pro",
}
THIRD_PARTY = ["minimaxai/minimax-m3.1-flash", "z-ai/glm-5.3-flash", "moonshotai/kimi-k3.1-pro"]
# Samples per configuration: the same configurations as the full benchmark's plan, so the
# scores are comparable (A1 ielts noun / B1 gre adjective / C1 gmat mixed / A2 toefl verb).
SAMPLE_IDX_FULL = [0, 2, 4, 1]
SAMPLE_IDX_SMALL = [0, 2]
TINY_TIMEOUT_S = 90.0
VOCAB_TIMEOUT_S = 150.0
TIMEOUT_ERRORS = {"ReadTimeout", "ConnectTimeout", "WriteTimeout", "PoolTimeout", "TimeoutException"}

DIAG_PROMPT = (
    'Return ONLY JSON of the form {"entries":[{"headword":"","part_of_speech":"","cefr":"",'
    '"simple_definition":"","example":""}]} with exactly 10 different CEFR A2 English verbs for a '
    "learner dictionary. Definitions are one plain sentence; examples use the headword."
)


# --------------------------------------------------------------------------- #
# Classification (pure; unit-tested)
# --------------------------------------------------------------------------- #
def classify_probe(status: Optional[int], error: Optional[str], body: Any) -> Dict[str, Any]:
    """Map one raw chat response onto a failure class so a timeout, a rate limit, an
    authorization failure, a provider error and malformed output are never conflated."""
    detail = ""
    usage: Dict[str, Any] = {}
    if status is None:
        if error in TIMEOUT_ERRORS:
            return {"class": "timeout", "http": None, "detail": error or ""}
        return {"class": "connection_error", "http": None, "detail": error or ""}
    if status != 200:
        if isinstance(body, dict):
            detail = json.dumps(body, ensure_ascii=False)[:240]
        cls = ("rate_limit" if status == 429 else "authorization" if status in (401, 403)
               else "not_found" if status == 404 else "retired" if status == 410
               else "bad_request" if status in (400, 422) else "provider_error" if status >= 500
               else "http_error")
        return {"class": cls, "http": status, "detail": detail}
    try:
        choice = body["choices"][0]
        msg = choice.get("message") or {}
    except (KeyError, IndexError, TypeError):
        return {"class": "malformed_output", "http": 200, "detail": "no choices in response"}
    usage = body.get("usage") or {}
    content = (msg.get("content") or "").strip()
    reasoning_tokens = ((usage.get("completion_tokens_details") or {}).get("reasoning_tokens"))
    out = {"http": 200, "finish_reason": choice.get("finish_reason"),
           "completion_tokens": usage.get("completion_tokens"), "reasoning_tokens": reasoning_tokens,
           "content_chars": len(content),
           "reasoning_fields": sorted(k for k in ("reasoning", "reasoning_content") if msg.get(k))}
    if choice.get("finish_reason") == "length":
        out["class"] = "truncated_reasoning" if not content else "truncated"
    elif not content:
        out["class"] = "empty_content"
    else:
        out["class"] = "ok"
    return out


def json_validity(text: str) -> Dict[str, Any]:
    """Does the content parse as the entries schema we asked for?"""
    t = (text or "").strip()
    if t.startswith("```"):
        t = t.strip("`")
        t = t[t.find("{"):] if "{" in t else t
    try:
        d = json.loads(t)
    except ValueError:
        return {"json": False, "entries": 0}
    entries = d.get("entries") if isinstance(d, dict) else None
    good = [e for e in (entries or []) if isinstance(e, dict) and e.get("headword") and e.get("simple_definition")]
    return {"json": True, "entries": len(good)}


def summarise_attempts(attempts: List[Dict[str, Any]]) -> str:
    """One word for several attempts. Never rank on a single failure."""
    classes = [a["class"] for a in attempts]
    if not classes:
        return "NOT_TESTED"
    ok = classes.count("ok")
    if ok == len(classes):
        return "RELIABLE"
    if ok:
        return "INTERMITTENT"
    if len(classes) < 3:
        return "INCONCLUSIVE"
    distinct = set(classes)
    return "FAILED_" + (distinct.pop().upper() if len(distinct) == 1 else "MIXED")


# --------------------------------------------------------------------------- #
# Live pieces
# --------------------------------------------------------------------------- #
TOKEN_CAP = None


def install_token_cap_hook():
    """Let one configuration raise max_tokens (the vocabulary task fixes its own budget)."""
    import contextvars
    from ai.providers import nvidia as nv
    global TOKEN_CAP
    TOKEN_CAP = contextvars.ContextVar("targeted_token_cap", default=None)
    orig = nv.NvidiaProvider.chat

    async def chat(self, spec, messages, **kw):
        cap = TOKEN_CAP.get()
        if cap:
            kw["max_tokens"] = cap
        return await orig(self, spec, messages, **kw)

    nv.NvidiaProvider.chat = chat


def register(model_id: str, name: str, params: Dict[str, Any]) -> str:
    """A process-local registry entry (never persisted). Capabilities deliberately exclude
    'reasoning': the provider adds a Nemotron-only 'detailed thinking off' system message to
    JSON requests for models that declare it, which the Phase 1 run applied to every candidate."""
    from ai import registry
    key = f"targeted:{model_id}:{name}"
    registry._MODELS[key] = registry.ModelSpec(
        key, "nvidia", model_id, LABELS.get(model_id, model_id), ["chat", "structured_output"], "text",
        default_temperature=0.4, request_params=params, timeout_s=VOCAB_TIMEOUT_S,
        notes="Phase 1 closure probe only")
    return key


async def raw_chat(model_id: str, params: Dict[str, Any], prompt: str, max_tokens: int, tag: str,
                   timeout: float, extra: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    body = {"model": model_id, "messages": [{"role": "user", "content": prompt}], "max_tokens": max_tokens,
            "temperature": 0.2, "stream": False, **params, **(extra or {})}
    r = await B.http("POST", f"{B.BASE}/chat/completions", json_body=body, model=model_id, tag=tag,
                     timeout=timeout)
    res = classify_probe(r["status"], r.get("error"), r["body"])
    res["ms"] = r["ms"]
    if r["status"] == 200 and res["class"] in ("ok", "truncated"):
        try:
            res.update(json_validity(r["body"]["choices"][0]["message"].get("content") or ""))
        except (KeyError, IndexError, TypeError):
            pass
    if r.get("retry_after"):
        res["retry_after"] = r["retry_after"]
    return res


async def run_config(model_id: str, cfg: Config, bank: List[Dict[str, Any]], bank_keys: set,
                     idx: List[int]) -> Dict[str, Any]:
    name, params, cap = cfg
    key = register(model_id, name, params)
    out: Dict[str, Any] = {"config": name, "params": params, "max_tokens_override": cap}
    # 1 raw diagnostic call: where do the output tokens go, and is the JSON usable?
    out["diagnostic"] = await raw_chat(model_id, params, DIAG_PROMPT, cap or 1900, f"diag:{model_id}:{name}",
                                       VOCAB_TIMEOUT_S)
    samples = []
    for i in idx:
        cefr, exam, pos = B.SAMPLE_PLAN[i]
        tok = TOKEN_CAP.set(cap) if cap else None
        try:
            s = await B.vocab_sample(key, cefr, exam, pos, B.avoid_for(bank, cefr, pos))
        except B.Budget as e:
            s = {"ok": False, "ms": 0, "error": "BUDGET", "detail": str(e), "entries": [], "raw_count": 0}
        finally:
            if tok is not None:
                TOKEN_CAP.reset(tok)
        s.update({"cefr": cefr, "exam": exam, "pos": pos})
        samples.append(s)
    out["samples"] = samples
    out["score"] = B.score_vocab(samples, bank_keys)
    out["errors"] = sorted({s.get("detail") or s.get("error") for s in samples if not s["ok"]} - {None})[:4]
    return out


async def third_party_probe(model_id: str, label: str, attempt: int) -> Dict[str, Any]:
    """A tiny request with the documented low reasoning effort. The earlier probe used the model's
    default effort (max for MiniMax and Kimi) and a 16-token budget."""
    params = {"reasoning_effort": "low"}
    res = await raw_chat(model_id, params, "Reply with the single word: ok", 512,
                         f"probe{attempt}:{model_id}", TINY_TIMEOUT_S)
    res["attempt"] = attempt
    res["at"] = time.strftime("%H:%M:%SZ", time.gmtime())
    return res


PII_SHAPES = [
    ("messages-only", lambda text: {"messages": [{"role": "user", "content": text}]}),
    ("schema-entities-list", lambda text: {"messages": [{"role": "user", "content": text}],
                                           "schema": {"entities": ["person", "email", "phone number",
                                                                   "address", "date of birth"]}}),
    ("schema-entities-dict", lambda text: {"messages": [{"role": "user", "content": text}],
                                           "schema": {"entities": {"person": "a person's name",
                                                                   "email": "an email address",
                                                                   "phone number": "a phone number",
                                                                   "address": "a street address",
                                                                   "date of birth": "a birth date"}}}),
]


# The Phase 1 closure run's three shapes all returned HTTP 422 "invalid extraction request; check
# model, messages, labels and parameters". The message names `labels`, so the follow-up tries the one
# documented-by-the-error shape that was not covered: labels as a top-level request field.
PII_SHAPES_FOLLOWUP = [
    ("labels-toplevel", lambda text: {"messages": [{"role": "user", "content": text}],
                                      "labels": ["person", "email", "phone number", "address", "date of birth"]}),
]


async def pii_probe(shapes=None) -> Dict[str, Any]:
    """Documented Fastino chat-completions shapes. The Phase 1 request sent max_tokens, which an
    extraction endpoint may reject; these omit it. Stops at the first shape that answers 200."""
    model_id = "fastino/gliner2-pii"
    text, spans = B.PII_SET[0]
    tried, winner = [], None
    for name, make in (shapes or PII_SHAPES):
        r = await B.http("POST", f"{B.BASE}/chat/completions", json_body={"model": model_id, **make(text)},
                         model=model_id, tag="pii-targeted", timeout=60)
        rec = {"shape": name, "http": r["status"], "ms": r["ms"],
               "detail": "" if r["status"] == 200 else B.short_body(r["body"])[:200]}
        tried.append(rec)
        if r["status"] == 200:
            winner = (name, make, r["body"])
            break
    out: Dict[str, Any] = {"model_id": model_id, "tried": tried, "working_shape": winner[0] if winner else None}
    if winner:
        name, make, first = winner
        rows = []
        for t, sp in B.PII_SET:
            if t == text:
                body = first
            else:
                resp = await B.http("POST", f"{B.BASE}/chat/completions",
                                    json_body={"model": model_id, **make(t)}, model=model_id,
                                    tag="pii-targeted", timeout=60)
                body = resp["body"]
            dump = json.dumps(body, ensure_ascii=False).lower()
            rows.append({"spans": sp, "found": [s for s in sp if s.lower() in dump]})
        total = sum(len(r["spans"]) for r in rows)
        out["recall"] = round(sum(len(r["found"]) for r in rows) / max(1, total), 2)
        out["rows"] = rows
        out["sample_response"] = json.dumps(first, ensure_ascii=False)[:600]
    return out


async def json_mode_probe(model_id: str, params: Dict[str, Any]) -> Dict[str, Any]:
    """`response_format: {"type": "json_object"}` accepted? Result of one call."""
    res = await raw_chat(model_id, params, DIAG_PROMPT, 3000, f"jsonmode:{model_id}", VOCAB_TIMEOUT_S,
                         extra={"response_format": {"type": "json_object"}})
    return res


def best_config(runs: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    scored = [r for r in runs if r["score"]["calls_ok"] > 0]
    return max(scored, key=lambda r: r["score"]["score"]) if scored else None


async def baseline_probe(model_id: str, cap: int, bank, bank_keys) -> Dict[str, Any]:
    """Default request (NO reasoning control) with a given output budget: one raw diagnostic call for the
    reasoning/content token split and two real vocabulary samples. Shows what the controls changed."""
    key = register(model_id, f"default-cap{cap}", {})
    out: Dict[str, Any] = {"config": f"default-effort-cap{cap}", "params": {}, "max_tokens_override": cap}
    out["diagnostic"] = await raw_chat(model_id, {}, DIAG_PROMPT, cap, f"baseline-diag:{model_id}:{cap}",
                                       VOCAB_TIMEOUT_S)
    samples = []
    for i in SAMPLE_IDX_SMALL:
        cefr, exam, pos = B.SAMPLE_PLAN[i]
        tok = TOKEN_CAP.set(cap)
        try:
            s = await B.vocab_sample(key, cefr, exam, pos, B.avoid_for(bank, cefr, pos))
        except B.Budget as e:
            s = {"ok": False, "ms": 0, "error": "BUDGET", "detail": str(e), "entries": [], "raw_count": 0}
        finally:
            TOKEN_CAP.reset(tok)
        s.update({"cefr": cefr, "exam": exam, "pos": pos})
        samples.append(s)
    out["samples"] = samples
    out["score"] = B.score_vocab(samples, bank_keys)
    out["completion_tokens_per_ok_call"] = [
        (c.get("usage") or {}).get("completion") for s in samples for c in (s.get("calls") or []) if c.get("ok")]
    return out


async def followup_async(a, only) -> Dict[str, Any]:
    B.LIMITER = B.Limiter(a.max_rpm, a.max_calls)
    B.install_gateway_hooks()
    install_token_cap_hook()
    bank = B.load_bank()
    bank_keys = {w["headword"] for w in bank}
    R: Dict[str, Any] = {"started": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "base_url": B.BASE,
                         "config": {"max_rpm": a.max_rpm, "max_calls": a.max_calls, "only": sorted(only)}}
    if "baseline" in only:
        R["baseline"] = {}
        for mid in ("thinkingmachines/inkling-2-mini", "stepfun-ai/step-5-preview"):
            try:
                R["baseline"][mid] = await baseline_probe(mid, 6000, bank, bank_keys)
            except B.Budget:
                break
    if "stage1" in only:
        mid = "thinkingmachines/inkling-2-mini"
        cfg = LADDERS[mid][2]                        # effort-low-cap6000, the configuration that worked
        try:
            R["stage1"] = {mid: await run_config(mid, cfg, bank, bank_keys, list(range(12)))}
        except B.Budget:
            pass
    if "pii2" in only:
        R["pii"] = await pii_probe(PII_SHAPES_FOLLOWUP)
    R["calls"] = {"total": B.LIMITER.calls, "by_status": B._count(B.LOG, "status"), "log_entries": len(B.LOG)}
    R["finished"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    return R


async def main_async(a) -> Dict[str, Any]:
    B.LIMITER = B.Limiter(a.max_rpm, a.max_calls)
    B.install_gateway_hooks()
    install_token_cap_hook()
    bank = B.load_bank()
    bank_keys = {w["headword"] for w in bank}
    R: Dict[str, Any] = {"started": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "base_url": B.BASE,
                         "config": {"max_rpm": a.max_rpm, "max_calls": a.max_calls},
                         "ladders": {m: [c[0] for c in l] for m, l in LADDERS.items()}}

    async def reasoning_model(model_id: str) -> Dict[str, Any]:
        runs: List[Dict[str, Any]] = []
        idx = SAMPLE_IDX_SMALL if model_id in THIRD_PARTY or model_id.endswith("small") else SAMPLE_IDX_FULL
        for cfg in LADDERS[model_id]:
            try:
                runs.append(await run_config(model_id, cfg, bank, bank_keys, idx))
            except B.Budget:
                break
            # stop climbing once a configuration is clearly working: no point spending more calls
            if runs[-1]["score"]["calls_ok"] == len(idx) and runs[-1]["score"]["score"] >= 60:
                break
        best = best_config(runs)
        entry: Dict[str, Any] = {"label": LABELS[model_id], "runs": runs,
                                 "best": best["config"] if best else None}
        if best:
            try:
                entry["json_mode"] = await json_mode_probe(model_id, best["params"])
            except B.Budget:
                pass
        return entry

    async def third_party(model_id: str) -> Dict[str, Any]:
        attempts = []
        for n in (1, 2):                              # back to back: separates a blip from a pattern
            attempts.append(await third_party_probe(model_id, LABELS[model_id], n))
        return {"label": LABELS[model_id], "attempts": attempts}

    # Phase A: all models in parallel (the shared limiter paces them); third-party raw probes first.
    tp = await asyncio.gather(*[third_party(m) for m in THIRD_PARTY], return_exceptions=True)
    R["third_party"] = {m: (r if not isinstance(r, Exception) else {"error": type(r).__name__})
                        for m, r in zip(THIRD_PARTY, tp)}
    models = list(LADDERS)
    rm = await asyncio.gather(*[reasoning_model(m) for m in models], return_exceptions=True)
    R["reasoning"] = {m: (r if not isinstance(r, Exception) else {"error": f"{type(r).__name__}: {r}"[:200]})
                      for m, r in zip(models, rm)}
    # Phase B: a later third-party attempt, after the load from phase A (time-separated).
    for m in THIRD_PARTY:
        try:
            R["third_party"][m].setdefault("attempts", []).append(await third_party_probe(m, LABELS[m], 3))
        except (B.Budget, AttributeError):
            pass
    for m, v in R["third_party"].items():
        v["verdict"] = summarise_attempts(v.get("attempts", []))
    R["pii"] = await pii_probe()
    R["calls"] = {"total": B.LIMITER.calls, "by_status": B._count(B.LOG, "status"), "log_entries": len(B.LOG)}
    R["finished"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    return R


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--max-rpm", type=float, default=20.0)
    ap.add_argument("--max-calls", type=int, default=160)
    ap.add_argument("--only", default="", help="comma list of follow-up parts: baseline,stage1,pii2 "
                                               "(default: the full closure run)")
    a = ap.parse_args(argv)
    if not os.environ.get("NVIDIA_API_KEY"):
        print("NVIDIA_API_KEY is not set: nothing was called (no live results).")
        return 2
    state = tempfile.mkdtemp(prefix="vocabist-targeted-state-")
    os.environ["VOCABIST_AI_STATE_DIR"] = state
    from ai import state_store
    state_store.configure(state)                   # never the production state directory
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    only = {x.strip() for x in a.only.split(",") if x.strip()}
    unknown = only - {"baseline", "stage1", "pii2"}
    if unknown:
        print(f"unknown --only parts: {sorted(unknown)}")
        return 2
    if only:
        R = asyncio.run(followup_async(a, only))
        suffix = "_followup"
    else:
        R = asyncio.run(main_async(a))
        suffix = ""
    (out / f"results_targeted{suffix}.json").write_text(json.dumps(R, ensure_ascii=False, indent=1, default=str))
    (out / f"calls_targeted{suffix}.json").write_text(json.dumps(B.LOG, ensure_ascii=False, indent=0, default=str))
    print(f"done: {R['calls']['total']} calls -> {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
