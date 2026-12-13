"""Bounded, isolated compatibility probe for three model questions (docs/ai/AI_MODEL_PRODUCTION_COMPATIBILITY_AUDIT.md).

  bolt     at most 3 calls: the exact Ping/monitor request; a normal vocabulary-generation request exactly as an admin
           generation job builds it (same messages, max_tokens, temperature, validation), and either the largest
           production batch (20 rich words) or, when a call was refused, the refused payload without
           chat_template_kwargs (one change, to identify the parameter).
  rerank   per model: one query with three passages on the documented hosted endpoint; one call to the underscore
           URL form only when the first answers 404 (to tell a wrong URL from a missing model).
  embed    dimensions of Embed 1B and 8B (one call each), Embed 8B with "dimensions": 2048 (one call), and an
           isolated retrieval comparison on the curated library in this repository (the Phase 1 set: 271
           definitions, 60 blanked example sentences), identical queries and judgements for every configuration.

Isolation: the provider adapter is called directly (no gateway, no database, no Vocabist state, no budget ledger),
nothing is stored, no customer data is used. Only NVIDIA_API_KEY from the environment, sent only in the
Authorization header by the adapter. Every outbound call is counted against --max-calls and logged with its
sanitised payload (message text shortened), HTTP status, latency, the provider's redacted error snippet and the
reported token usage.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import math
import os
import random
import re
import statistics
import sys
import time
from typing import Any, Dict, List, Optional

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from ai import errors, registry  # noqa: E402
from ai.providers import nvidia  # noqa: E402

LOG: List[Dict[str, Any]] = []


class CapReached(Exception):
    pass


class Recorder:
    """Wraps NvidiaProvider._post_url: counts, times and records every outbound request."""

    def __init__(self, max_calls: int):
        self.max_calls, self.calls = max_calls, 0
        self._orig = nvidia.NvidiaProvider._post_url
        rec = self

        async def post(provider_self, url, payload, timeout):
            if rec.calls >= rec.max_calls:
                raise CapReached(f"hard cap of {rec.max_calls} calls reached")
            rec.calls += 1
            entry = {"n": rec.calls, "url": url, "payload": shorten(payload), "tag": CURRENT.get("tag")}
            t0 = time.monotonic()
            try:
                data = await rec._orig(provider_self, url, payload, timeout)
                entry.update(http=200, ms=round((time.monotonic() - t0) * 1000), usage=(data or {}).get("usage"))
                return data
            except errors.AIError as e:
                entry.update(http=getattr(e, "http_status", None), ms=round((time.monotonic() - t0) * 1000),
                             error=e.code, message=e.message, detail=str(e.detail or "")[:300])
                raise
            finally:
                LOG.append(entry)

        nvidia.NvidiaProvider._post_url = post

    def restore(self):
        nvidia.NvidiaProvider._post_url = self._orig


CURRENT: Dict[str, Any] = {}


def shorten(payload: Any) -> Any:
    """The request as sent, with long text shortened (no secret is ever in a payload: the key is a header)."""
    p = json.loads(json.dumps(payload))
    for m in p.get("messages") or []:
        if isinstance(m.get("content"), str) and len(m["content"]) > 160:
            m["content"] = m["content"][:160] + f"... ({len(m['content'])} chars)"
    if isinstance(p.get("input"), list):
        p["input"] = [s[:40] for s in p["input"][:3]] + ([f"... ({len(p['input'])} inputs)"] if len(p["input"]) > 3 else [])
    if isinstance(p.get("passages"), list):
        p["passages"] = [{"text": str(x.get("text", ""))[:60]} for x in p["passages"]]
    return p


def provider():
    return nvidia.NvidiaProvider()


# --------------------------------------------------------------------------- Bolt
async def bolt(out: Dict[str, Any]) -> None:
    from ai import monitor
    from ai.tasks import vocabulary
    from ai import prompts
    from ai.gateway import extract_json
    spec = registry.get_model("nemotron-bolt")
    res: List[Dict[str, Any]] = []

    async def attempt(label: str, fn):
        CURRENT["tag"] = f"bolt:{label}"
        t0 = time.monotonic()
        try:
            o = await fn()
            r = {"label": label, "ok": True, "ms": round((time.monotonic() - t0) * 1000),
                 "usage": o.get("usage"), "finish_reason": (o.get("raw") or {}).get("finish_reason"),
                 "text_chars": len(o.get("text") or "")}
            r["_text"] = o.get("text") or ""
        except CapReached:
            raise
        except errors.AIError as e:
            r = {"label": label, "ok": False, "error": e.code, "http": getattr(e, "http_status", None),
                 "message": e.message, "detail": str(e.detail or "")[:300], "usage": e.usage}
        res.append(r)
        return r

    kind, send, _msgs = monitor.probe_request(spec)
    await attempt("minimal (Ping/monitor request)", send)

    def gen_messages(count, level):
        return [{"role": "system", "content": prompts.vocab_generation_system()},
                {"role": "user", "content": prompts.vocab_generation_prompt(count, cefr="B1", enrichment_level=level)}]

    count, level = 10, "standard"
    mt = vocabulary.generation_token_budget(count, level)
    r2 = await attempt(f"vocabulary generation ({count} words, {level}, max_tokens={mt})",
                       lambda: provider().chat(spec, gen_messages(count, level), temperature=vocabulary.GENERATION_TEMPERATURE,
                                               max_tokens=mt, expect_json=True))
    if r2["ok"]:
        try:
            data = extract_json(r2["_text"])
            vocabulary._require_usable_rows(r2["_text"])
            rows = vocabulary._rows_of(data)
            clean = [c for c in (vocabulary._clean_entry(x, None) for x in rows) if c]
            r2["validation"] = {"ok": True, "rows": len(rows), "valid_entries": len(clean)}
        except errors.AIError as e:
            r2["validation"] = {"ok": False, "error": e.code, "message": e.message}

    refused = next((r for r in res if not r["ok"] and r.get("http") and 400 <= r["http"] < 500), None)
    if refused is not None:
        bare = registry.ModelSpec(spec.key, spec.provider, spec.model_id, spec.display_name, spec.capabilities,
                                  spec.modality, default_temperature=spec.default_temperature, timeout_s=spec.timeout_s)
        if refused is res[0]:
            fn = lambda: provider().chat(bare, [{"role": "user", "content": "Reply with: ok"}], temperature=0.0, max_tokens=24)  # noqa: E731
        else:
            fn = lambda: provider().chat(bare, gen_messages(count, level), temperature=vocabulary.GENERATION_TEMPERATURE,  # noqa: E731
                                         max_tokens=mt, expect_json=True)
        await attempt("the refused request without chat_template_kwargs", fn)
    else:
        count3, level3 = 20, "rich"
        mt3 = vocabulary.generation_token_budget(count3, level3)
        r3 = await attempt(f"largest production batch ({count3} words, {level3}, max_tokens={mt3})",
                           lambda: provider().chat(spec, gen_messages(count3, level3),
                                                   temperature=vocabulary.GENERATION_TEMPERATURE, max_tokens=mt3,
                                                   expect_json=True))
        if r3["ok"]:
            try:
                vocabulary._require_usable_rows(r3["_text"])
                r3["validation"] = {"ok": True, "rows": len(vocabulary._rows_of(extract_json(r3["_text"])))}
            except errors.AIError as e:
                r3["validation"] = {"ok": False, "error": e.code, "message": e.message}
    for r in res:
        r.pop("_text", None)
    out["bolt"] = res


# --------------------------------------------------------------------------- rerank
RERANK_QUERY = "what does fragile mean"
RERANK_PASSAGES = ["very large in size", "easily broken or damaged", "happening very quickly"]
RERANK_EXPECT_TOP = 1


async def rerank(out: Dict[str, Any]) -> None:
    res = {}
    for key in ("nemotron-rerank-1b", "nemotron-rerank-8b"):
        spec = registry.get_model(key)
        CURRENT["tag"] = f"rerank:{key}"
        r: Dict[str, Any] = {"model_id": spec.model_id}
        try:
            o = await provider().rerank(spec, RERANK_QUERY, RERANK_PASSAGES)
            ranks = o.get("rankings") or []
            idx = [x.get("index") for x in ranks]
            logits = [x.get("logit") for x in ranks]
            r.update(ok=True, rankings=ranks, valid_indices=sorted(idx) == list(range(len(RERANK_PASSAGES))),
                     sorted_by_logit=all(a >= b for a, b in zip(logits, logits[1:])),
                     top_is_expected=bool(idx) and idx[0] == RERANK_EXPECT_TOP)
        except CapReached:
            raise
        except errors.AIError as e:
            r.update(ok=False, error=e.code, http=getattr(e, "http_status", None), detail=str(e.detail or "")[:200])
            if r["http"] == 404:
                base = os.environ.get("NVIDIA_RETRIEVAL_BASE_URL", "https://ai.api.nvidia.com/v1").rstrip("/")
                alt = f"{base}/retrieval/{spec.model_id.replace('.', '_')}/reranking"
                CURRENT["tag"] = f"rerank:{key}:underscore-url"
                try:
                    await provider()._post_url(alt, {"model": spec.model_id, "query": {"text": RERANK_QUERY},
                                                     "passages": [{"text": p} for p in RERANK_PASSAGES],
                                                     "truncate": "END"}, spec.timeout_s)
                    r["underscore_url"] = {"url": alt, "http": 200}
                except errors.AIError as e2:
                    r["underscore_url"] = {"url": alt, "http": getattr(e2, "http_status", None)}
        res[key] = r
    out["rerank"] = res


# --------------------------------------------------------------------------- embeddings
def retrieval_set(n_queries: int = 60):
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import ai_model_benchmark as bench
    from answer_leak import mention
    bank = bench.load_bank()
    docs = [f"{w['headword']}: {w['simple_definition']}" for w in bank]
    qs, gold = [], []
    for i, w in enumerate(bank):
        m = mention(w["example"], w["headword"])
        if m:
            qs.append(re.sub(re.escape(m), "___", w["example"], flags=re.I))
            gold.append(i)
    rng = random.Random(7)
    pick = sorted(rng.sample(range(len(qs)), min(n_queries, len(qs))))
    return docs, [qs[i] for i in pick], [gold[i] for i in pick]


def metrics(ranks: List[Optional[int]]) -> Dict[str, float]:
    n = len(ranks) or 1
    return {"recall@1": round(sum(r == 0 for r in ranks) / n, 3),
            "recall@5": round(sum(r is not None and r < 5 for r in ranks) / n, 3),
            "recall@10": round(sum(r is not None and r < 10 for r in ranks) / n, 3),
            "mrr": round(sum(1 / (r + 1) for r in ranks if r is not None) / n, 3),
            "ndcg@10": round(sum(1 / math.log2(r + 2) for r in ranks if r is not None and r < 10) / n, 3)}


def rank_of(q: List[float], docs: List[List[float]], gold: int) -> int:
    def norm(v):
        s = math.sqrt(sum(x * x for x in v)) or 1.0
        return [x / s for x in v]
    qn = norm(q)
    sims = [sum(a * b for a, b in zip(qn, norm(d))) for d in docs]
    order = sorted(range(len(docs)), key=lambda i: -sims[i])
    return order.index(gold)


async def embed_batch(spec, texts, input_type, dims: Optional[int] = None):
    if dims is None:
        o = await provider().embed(spec, texts, input_type=input_type)
        return o["vectors"]
    data = await provider()._post("/embeddings", {"model": spec.model_id, "input": texts, "input_type": input_type,
                                                  "encoding_format": "float", "dimensions": dims}, spec.timeout_s)
    return [r.get("embedding") for r in data.get("data") or []]


async def embeddings(out: Dict[str, Any], batch: int) -> None:
    e1, e8 = registry.get_model("nemotron-embed-v2"), registry.get_model("nemotron-embed-8b")
    dims: Dict[str, Any] = {}
    configs = [("embed-1b", e1, None), ("embed-8b", e8, None), ("embed-8b@2048", e8, 2048)]
    usable = []
    for name, spec, d in configs:
        CURRENT["tag"] = f"embed-dims:{name}"
        try:
            v = await embed_batch(spec, ["fragile: easily broken", "The glass vase is ___."], "passage", d)
            dims[name] = {"model_id": spec.model_id, "requested_dimensions": d, "dims": sorted({len(x) for x in v}),
                          "registry_dims": spec.embedding_dims}
            usable.append((name, spec, d))
        except CapReached:
            raise
        except errors.AIError as e:
            dims[name] = {"model_id": spec.model_id, "requested_dimensions": d, "error": e.code,
                          "http": getattr(e, "http_status", None), "detail": str(e.detail or "")[:200]}
    out["embedding_dims"] = dims
    docs, qs, gold = retrieval_set()
    out["retrieval_set"] = {"documents": len(docs), "queries": len(qs),
                            "task": "find the word whose definition fits an example sentence with the word blanked"}
    comp = {}
    for name, spec, d in usable:
        CURRENT["tag"] = f"retrieval:{name}"
        lat_doc, lat_q, dv, qv = [], [], [], []
        try:
            for i in range(0, len(docs), batch):
                t0 = time.monotonic()
                dv += await embed_batch(spec, docs[i:i + batch], "passage", d)
                lat_doc.append((time.monotonic() - t0) * 1000)
            for i in range(0, len(qs), batch):
                t0 = time.monotonic()
                qv += await embed_batch(spec, qs[i:i + batch], "query", d)
                lat_q.append((time.monotonic() - t0) * 1000)
        except CapReached:
            raise
        except errors.AIError as e:
            comp[name] = {"error": e.code, "http": getattr(e, "http_status", None)}
            continue
        dim = len(dv[0])
        comp[name] = {**metrics([rank_of(q, dv, g) for q, g in zip(qv, gold)]), "dims": dim,
                      "doc_batch_median_ms": round(statistics.median(lat_doc)),
                      "query_batch_median_ms": round(statistics.median(lat_q)),
                      "bytes_per_vector_float32": 4 * dim + 8,
                      "storage_mb_per_10k_words": round((4 * dim + 8) * 10_000 / 1_048_576, 1)}
    out["retrieval_comparison"] = comp


async def main_async(a) -> Dict[str, Any]:
    if not os.environ.get("NVIDIA_API_KEY"):
        raise SystemExit("NVIDIA_API_KEY is not set")
    out: Dict[str, Any] = {"started": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "max_calls": a.max_calls}
    rec = Recorder(a.max_calls)
    try:
        for part in a.parts.split(","):
            try:
                if part == "bolt":
                    await bolt(out)
                elif part == "rerank":
                    await rerank(out)
                elif part == "embed":
                    await embeddings(out, a.batch)
            except CapReached as e:
                out.setdefault("notes", []).append(f"{part}: {e}")
    finally:
        rec.restore()
    out["calls"] = {"total": rec.calls, "log": LOG,
                    "reported_tokens": sum(int((x.get("usage") or {}).get("total_tokens") or 0) for x in LOG)}
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--parts", default="bolt,rerank,embed")
    ap.add_argument("--max-calls", type=int, default=48)
    ap.add_argument("--batch", type=int, default=32)
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    out = asyncio.run(main_async(a))
    text = json.dumps(out, indent=2, default=str)
    key = os.environ.get("NVIDIA_API_KEY") or ""
    if key and key in text:
        raise SystemExit("refusing to write: the output contains the API key")
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    with open(a.out, "w") as f:
        f.write(text)
    print(json.dumps({k: v for k, v in out.items() if k != "calls"}, indent=2, default=str))
    print(f"calls: {out['calls']['total']} of {a.max_calls}; reported tokens: {out['calls']['reported_tokens']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
