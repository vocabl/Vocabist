"""Retrieval Quality Experiment (Phase 1): Embed 1B only vs Embed 1B + Rerank 1B vs Embed 1B + Rerank 8B.

docs/ai/RETRIEVAL_QUALITY_EXPERIMENT.md has the method and the results. In short:

  A  the production search, unchanged: `ai.tasks.semantic_search.hybrid_search(repo, query, limit=20)`, which embeds
     the query with the routed Embed 1B model (`nemotron-embed-v2`, input_type=query) through the real gateway, calls
     the production SQL function `public.match_word_embeddings` (migration 009) with the production floor
     (`ai.dedup.search_floor`) and limit 20, runs the production exact/prefix text stage and merges both exactly as
     the API does. The corpus passages are embedded by the production ingestion function
     `generate_embeddings_for_words` (passage text from `build_embedding_text`, stored identity
     nvidia/nemotron-3.5-embed-1b / v2).
  B  A's 20 results reordered by `ai.tasks.rerank.rerank_candidates(model_key="nemotron-rerank-1b")`.
  C  A's 20 results reordered by `ai.tasks.rerank.rerank_candidates(model_key="nemotron-rerank-8b")`.
     B and C rerank exactly the same candidates A returned, with the same passage text that was embedded.

Isolation: a disposable PostgreSQL + pgvector on localhost only (the DSN is refused otherwise, and the `words` table
must be empty when the run starts); the AI state (config, usage, budgets, breaker) lives in a temporary directory in
local mode, where the two rerank models are enabled for this process only. No production database, no production
AI state, no customer data: the corpus is the curated library committed in this repository. The only credential is
NVIDIA_API_KEY from the environment, sent only in the Authorization header by the provider adapter; it is never
logged or written.

Bounds: every outbound provider request (including gateway retries) passes through a meter that enforces a hard
cap (--max-calls) and a minimum spacing (--rpm). When the cap is reached the run stops and reports what it measured.

Usage (CI, .github/workflows/retrieval-quality.yml):
  python tools/retrieval_quality_experiment.py --dsn "$VOCABIST_PG_TEST_DSN" --out results.json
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
import tempfile
import time
from typing import Any, Callable, Dict, List, Optional, Sequence
from urllib.parse import urlparse

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIXTURE = os.path.join(HERE, "benchmarks", "retrieval", "description_queries.json")
CANDIDATES = 20                       # hybrid_search's default limit and the RPC's default match_count
RERANKERS = {"B": "nemotron-rerank-1b", "C": "nemotron-rerank-8b"}
EMBED_MODEL_ID = "nvidia/nemotron-3.5-embed-1b"
KS = (1, 5, 10)
TIMEOUT_BUDGETS_MS = (500, 1000, 1500, 2000, 3000)
LOCAL_HOSTS = ("localhost", "127.0.0.1", "::1")
STOP = {"a", "an", "the", "and", "or", "of", "to", "in", "on", "for", "with", "from", "by", "at", "as", "is", "are",
        "be", "been", "that", "this", "which", "who", "what", "where", "before", "have", "has", "something",
        "someone", "people", "thing", "things", "very", "more", "less", "your", "you", "it", "its", "their", "them",
        "they", "make", "made", "able", "other", "such", "not", "how", "can", "become", "so"}


class CapReached(Exception):
    pass


class Refused(Exception):
    pass


# --------------------------------------------------------------------------- corpus and queries
def load_corpus() -> List[Dict[str, Any]]:
    """The curated library committed in this repository (content_batches + seed_data), full word dicts, first
    occurrence of each normalised headword. ids as in the Phase 1 benchmark (headword with dashes)."""
    import content_batches as cb
    import seed_data
    from vocab_schema import normalize_headword
    out, seen = [], set()
    for src in (cb.WORDS_A1_A2, cb.WORDS_B1, cb.WORDS_B2, cb.WORDS_C1_C2, seed_data.WORDS):
        for w in src:
            k = normalize_headword(w.get("headword"))
            if not k or k in seen or not w.get("simple_definition"):
                continue
            seen.add(k)
            d = json.loads(json.dumps(w))
            d.update(id=k.replace(" ", "-"), canonical_key=k, status="PUBLISHED")
            out.append(d)
    return out


_WORD = re.compile(r"[A-Za-z][A-Za-z'\-]*")


def blank_headword(text: str, headword: str) -> Optional[str]:
    """`text` with every mention of `headword` (inflections, derivations, phrase forms; answer_leak.mention) replaced
    by '___', or None when it is not mentioned or a mention would remain."""
    from answer_leak import mention, tokens
    spans = list(_WORD.finditer(text or ""))
    n = len(tokens(headword))
    if not spans or not n:
        return None
    out, last, i, hit = [], 0, 0, False
    while i < len(spans):
        end = None
        # the shortest window that starts at token i and mentions the headword (one token for a one-word headword;
        # a phrase may be inflected or split by up to two words, "put it off")
        for j in range(i + n - 1, min(len(spans), i + (n + 2 if n > 1 else 1))):
            seg = text[spans[i].start():spans[j].end()]
            if mention(seg, headword) and (j == i or not mention(text[spans[i + 1].start():spans[j].end()], headword)):
                end = j
                break
        if end is None:
            i += 1
            continue
        out.append(text[last:spans[i].start()])
        out.append("___")
        last, i, hit = spans[end].end(), end + 1, True
    if not hit:
        return None
    blanked = "".join(out) + text[last:]
    return None if mention(blanked, headword) else blanked


def cloze_queries(corpus: Sequence[Dict[str, Any]], n: int, seed: int = 5, min_tokens: int = 4) -> Dict[str, Any]:
    """Set S1: each word's `easy_example` (not part of the embedded passage, which contains `example`) with the
    headword blanked. Only words whose easy_example differs from example and keeps at least `min_tokens` words
    after blanking (most easy_examples are 2-4 words, "I have one ___.", which no ranking can resolve); a
    deterministic sample of n."""
    from answer_leak import tokens
    eligible, dropped, short = [], 0, 0
    for w in corpus:
        ex = (w.get("easy_example") or "").strip()
        if not ex or ex == (w.get("example") or "").strip():
            dropped += 1
            continue
        q = blank_headword(ex, w["headword"])
        if not q:
            dropped += 1
            continue
        if len(tokens(q)) < min_tokens:
            short += 1
            continue
        eligible.append({"id": f"c-{w['id']}", "set": "cloze", "query": q, "relevant": [w["id"]]})
    rng = random.Random(seed)
    pick = sorted(rng.sample(range(len(eligible)), min(n, len(eligible))))
    return {"queries": [eligible[i] for i in pick], "eligible": len(eligible), "dropped": dropped,
            "too_short": short, "min_tokens": min_tokens}


def definition_leaks(query: str, word: Dict[str, Any]) -> List[str]:
    """Words of the query that repeat the headword or a content word of its simple_definition (with inflections)."""
    from answer_leak import mention, tokens
    hits = ["<headword>"] if mention(query, word["headword"]) else []
    for t in sorted(set(tokens(word.get("simple_definition") or ""))):
        if t not in STOP and len(t) >= 3 and mention(query, t):
            hits.append(t)
    return hits


def description_queries(corpus: Sequence[Dict[str, Any]], path: str = FIXTURE) -> List[Dict[str, Any]]:
    """Set S2: the committed hand-written descriptions, validated (known target, no leak, unique ids)."""
    by_hw = {w["canonical_key"]: w for w in corpus}
    data = json.load(open(path, encoding="utf-8"))
    out, ids = [], set()
    for q in data["queries"]:
        if q["id"] in ids:
            raise ValueError(f"duplicate query id {q['id']}")
        ids.add(q["id"])
        rel = [by_hw[h]["id"] for h in q["relevant"]]
        for h in q["relevant"]:
            leaks = definition_leaks(q["query"], by_hw[h])
            if leaks:
                raise ValueError(f"query {q['id']} repeats {leaks} from the target's headword/definition")
        out.append({"id": q["id"], "set": "description", "query": q["query"], "relevant": rel})
    return out


# --------------------------------------------------------------------------- metrics
def query_metrics(ranked_ids: Sequence[str], relevant: Sequence[str]) -> Dict[str, Any]:
    """Binary relevance. rank: 0-based position of the first relevant id (None when absent from the list)."""
    rel = set(relevant)
    pos = [i for i, x in enumerate(ranked_ids) if x in rel]
    m: Dict[str, Any] = {"rank": pos[0] if pos else None, "rr": 1.0 / (pos[0] + 1) if pos else 0.0}
    for k in KS:
        hit = sum(1 for i in pos if i < k)
        m[f"recall@{k}"] = hit / len(rel) if rel else 0.0
        m[f"precision@{k}"] = hit / k
        dcg = sum(1.0 / math.log2(i + 2) for i in pos if i < k)
        idcg = sum(1.0 / math.log2(i + 2) for i in range(min(k, len(rel))))
        m[f"ndcg@{k}"] = dcg / idcg if idcg else 0.0
    m["recall@20"] = (sum(1 for i in pos if i < CANDIDATES) / len(rel)) if rel else 0.0
    return m


METRIC_KEYS = ["recall@1", "recall@5", "recall@10", "recall@20", "precision@1", "precision@5", "precision@10",
               "ndcg@5", "ndcg@10", "rr"]


def aggregate(rows: Sequence[Dict[str, Any]], seed: int = 7, resamples: int = 2000) -> Dict[str, Any]:
    """Mean of each metric with a percentile bootstrap 95% CI."""
    n = len(rows)
    out: Dict[str, Any] = {"n": n}
    if not n:
        return out
    rng = random.Random(seed)
    idx = [[rng.randrange(n) for _ in range(n)] for _ in range(resamples)]
    for k in METRIC_KEYS:
        xs = [r[k] for r in rows]
        means = sorted(sum(xs[i] for i in s) / n for s in idx)
        out["mrr" if k == "rr" else k] = {"mean": round(sum(xs) / n, 4),
                                          "ci95": [round(means[int(0.025 * resamples)], 4),
                                                   round(means[int(0.975 * resamples) - 1], 4)]}
    return out


def paired_delta(a: Sequence[float], b: Sequence[float], seed: int = 7, resamples: int = 10000) -> Dict[str, Any]:
    """Mean of b - a with a paired percentile bootstrap 95% CI, wins/ties/losses and P(delta <= 0) under resampling."""
    d = [y - x for x, y in zip(a, b)]
    n = len(d)
    if not n:
        return {"n": 0}
    rng = random.Random(seed)
    means = sorted(sum(d[rng.randrange(n)] for _ in range(n)) / n for _ in range(resamples))
    return {"n": n, "mean": round(sum(d) / n, 4),
            "ci95": [round(means[int(0.025 * resamples)], 4), round(means[int(0.975 * resamples) - 1], 4)],
            "wins": sum(1 for x in d if x > 1e-12), "ties": sum(1 for x in d if abs(x) <= 1e-12),
            "losses": sum(1 for x in d if x < -1e-12),
            "p_not_better": round(sum(1 for m in means if m <= 0) / resamples, 4)}


def latency_stats(xs: Sequence[Optional[float]]) -> Dict[str, Any]:
    v = sorted(float(x) for x in xs if x is not None)
    if not v:
        return {"n": 0}

    def pct(p):
        return round(v[min(len(v) - 1, max(0, math.ceil(p * len(v)) - 1))], 1)
    return {"n": len(v), "p50": pct(0.5), "p90": pct(0.9), "p95": pct(0.95), "max": round(v[-1], 1),
            "mean": round(statistics.mean(v), 1)}


# --------------------------------------------------------------------------- outbound call meter
class Meter:
    """Wraps NvidiaProvider._post_url: hard cap, minimum spacing, and a sanitised record of every request (URL path,
    model id, number of inputs/passages, HTTP status, latency, error code, provider-reported usage). No text."""

    def __init__(self, max_calls: int, rpm: float, sleep: Callable = asyncio.sleep, clock: Callable = time.monotonic):
        from ai.providers import nvidia
        self._nv, self.max_calls, self.calls, self.log = nvidia, max_calls, 0, []
        self.interval = 60.0 / rpm if rpm and rpm > 0 else 0.0
        self._sleep, self._clock, self._next = sleep, clock, 0.0
        self.tag, self.capped, self.paced_ms = "", False, 0.0
        self._orig = nvidia.NvidiaProvider._post_url
        meter = self

        async def post(provider_self, url, payload, timeout):
            if meter.calls >= meter.max_calls:
                meter.capped = True
                raise CapReached(f"hard cap of {meter.max_calls} provider calls reached")
            wait = meter._next - meter._clock()
            if wait > 0:
                t_wait = meter._clock()
                await meter._sleep(wait)
                meter.paced_ms += (meter._clock() - t_wait) * 1000
            meter._next = meter._clock() + meter.interval
            meter.calls += 1
            p = payload or {}
            entry = {"n": meter.calls, "tag": meter.tag, "path": urlparse(url).path, "model": p.get("model"),
                     "inputs": len(p.get("input") or p.get("passages") or [])}
            t0 = meter._clock()
            try:
                data = await meter._orig(provider_self, url, payload, timeout)
                entry.update(http=200, ms=round((meter._clock() - t0) * 1000, 1), usage=(data or {}).get("usage"))
                return data
            except asyncio.CancelledError:              # the caller's timeout (asyncio.wait_for) cancelled the request
                entry.update(http=None, ms=round((meter._clock() - t0) * 1000, 1), error="cancelled")
                raise
            except Exception as e:
                entry.update(http=getattr(e, "http_status", None), ms=round((meter._clock() - t0) * 1000, 1),
                             error=getattr(e, "code", type(e).__name__))
                raise
            finally:
                meter.log.append(entry)

        nvidia.NvidiaProvider._post_url = post

    def restore(self):
        self._nv.NvidiaProvider._post_url = self._orig


# --------------------------------------------------------------------------- isolated stores
def check_local_dsn(dsn: str) -> str:
    u = urlparse(dsn or "")
    if u.scheme not in ("postgresql", "postgres") or (u.hostname or "") not in LOCAL_HOSTS:
        raise Refused("the experiment only runs against a disposable PostgreSQL on localhost")
    return dsn


class PgStore:
    """public.words / public.word_embeddings / public.match_word_embeddings on a disposable local database."""

    def __init__(self, dsn: str):
        import psycopg2
        self.conn = psycopg2.connect(check_local_dsn(dsn))
        self.conn.autocommit = True
        with self.conn.cursor() as c:
            c.execute("SELECT count(*) FROM public.words")
            if c.fetchone()[0]:
                raise Refused("public.words is not empty: refusing to run on a database that holds data")

    def seed(self, words):
        with self.conn.cursor() as c:
            for w in words:
                c.execute("INSERT INTO public.words (id, headword, canonical_key, part_of_speech, cefr, "
                          "simple_definition, status) VALUES (%s, %s, %s, %s, %s, %s, %s)",
                          (w["id"], w["headword"], w["canonical_key"], w.get("part_of_speech"), w.get("cefr"),
                           w.get("simple_definition"), w.get("status", "PUBLISHED")))

    def get_embedding_hash(self, word_id, model, version):
        with self.conn.cursor() as c:
            c.execute("SELECT content_hash FROM public.word_embeddings WHERE word_id = %s AND embedding_model = %s "
                      "AND embedding_version = %s", (word_id, model, version))
            r = c.fetchone()
            return r[0] if r else None

    def upsert_embedding(self, word_id, vec_str, model, version, h):
        with self.conn.cursor() as c:
            c.execute("INSERT INTO public.word_embeddings (word_id, embedding, embedding_model, embedding_version, "
                      "content_hash) VALUES (%s, %s::vector, %s, %s, %s) ON CONFLICT (word_id, embedding_model, "
                      "embedding_version) DO UPDATE SET embedding = EXCLUDED.embedding, content_hash = "
                      "EXCLUDED.content_hash, updated_at = now()", (word_id, vec_str, model, version, h))

    def match(self, vec_str, threshold, count, model, version):
        with self.conn.cursor() as c:
            c.execute("SELECT word_id, similarity FROM public.match_word_embeddings(%s::vector, %s, %s, %s, %s)",
                      (vec_str, threshold, count, model, version))
            return [{"word_id": a, "similarity": float(b)} for a, b in c.fetchall()]

    def text_search(self, term, cefr, limit):
        pat = f"%{term}%"
        with self.conn.cursor() as c:
            c.execute("SELECT id FROM public.words WHERE status = 'PUBLISHED' AND (headword ILIKE %s OR "
                      "simple_definition ILIKE %s) AND (%s::text IS NULL OR cefr = %s) ORDER BY headword LIMIT %s",
                      (pat, pat, cefr, cefr, limit))
            return [r[0] for r in c.fetchall()]

    def embedding_count(self, model, version):
        with self.conn.cursor() as c:
            c.execute("SELECT count(*) FROM public.word_embeddings WHERE embedding_model = %s AND "
                      "embedding_version = %s", (model, version))
            return c.fetchone()[0]


class MemoryStore:
    """The same contract in memory (mocked tests only): cosine similarity, strict floor, PUBLISHED, limit."""

    def __init__(self):
        self.words, self.emb = {}, {}

    def seed(self, words):
        for w in words:
            self.words[w["id"]] = w

    def get_embedding_hash(self, word_id, model, version):
        e = self.emb.get((word_id, model, version))
        return e[1] if e else None

    def upsert_embedding(self, word_id, vec_str, model, version, h):
        self.emb[(word_id, model, version)] = ([float(x) for x in vec_str.strip("[]").split(",")], h)

    def match(self, vec_str, threshold, count, model, version):
        q = [float(x) for x in vec_str.strip("[]").split(",")]
        qn = math.sqrt(sum(x * x for x in q)) or 1.0
        out = []
        for (wid, m, v), (vec, _) in self.emb.items():
            if m != model or v != version or self.words.get(wid, {}).get("status") != "PUBLISHED":
                continue
            s = sum(a * b for a, b in zip(q, vec)) / (qn * (math.sqrt(sum(x * x for x in vec)) or 1.0))
            if s > threshold:
                out.append({"word_id": wid, "similarity": s})
        out.sort(key=lambda r: -r["similarity"])
        return out[:count]

    def text_search(self, term, cefr, limit):
        t = term.lower()
        hits = [w for w in self.words.values() if w.get("status") == "PUBLISHED"
                and (t in w["headword"].lower() or t in (w.get("simple_definition") or "").lower())
                and (cefr is None or w.get("cefr") == cefr)]
        return [w["id"] for w in sorted(hits, key=lambda w: w["headword"])[:limit]]

    def embedding_count(self, model, version):
        return sum(1 for (_, m, v) in self.emb if m == model and v == version)


class ExperimentRepo:
    """The repository methods the production search and ingestion functions call, mirroring
    db/supabase_repo.SupabaseRepository (semantic_search: RPC, fetch rows, cefr filter, sort by similarity;
    list_words: PUBLISHED, ILIKE on headword or simple_definition with postgrest_search_term, ordered by headword).
    Word content comes from the corpus (the rows that were inserted and embedded). Times each stage."""

    def __init__(self, store, corpus):
        self.store, self.by_id = store, {w["id"]: w for w in corpus}
        self.timings: Dict[str, float] = {}
        self.last_vector: Optional[list] = None

    def _t(self, k, t0):
        self.timings[k] = self.timings.get(k, 0.0) + (time.monotonic() - t0) * 1000

    async def get_word_embedding(self, word_id, model, version):
        h = self.store.get_embedding_hash(word_id, model, version)
        return {"word_id": word_id, "content_hash": h} if h else None

    async def upsert_word_embedding(self, word_id, embedding, model, version, hash_val):
        self.store.upsert_embedding(word_id, "[" + ",".join(str(v) for v in embedding) + "]", model, version, hash_val)

    async def find_words_by_ids(self, ids):
        return [json.loads(json.dumps(self.by_id[i])) for i in ids if i in self.by_id]

    async def semantic_search(self, query_vector, *, threshold=0.3, limit=20, cefr=None, model, version):
        if not model or not version:
            raise ValueError("semantic_search requires the embedding model and version")
        self.last_vector = list(query_vector)
        t0 = time.monotonic()
        rows = self.store.match("[" + ",".join(str(v) for v in query_vector) + "]", threshold, limit, model, version)
        self._t("rpc_ms", t0)
        sims = {r["word_id"]: r["similarity"] for r in rows}
        words = await self.find_words_by_ids([r["word_id"] for r in rows])
        if cefr:
            words = [w for w in words if w.get("cefr") == cefr]
        for w in words:
            w["similarity"] = sims.get(w["id"], 0)
        words.sort(key=lambda w: -w.get("similarity", 0))
        return words

    async def list_words(self, search, topic, cefr, exam, offset, limit):
        from db.supabase_repo import postgrest_search_term
        t0 = time.monotonic()
        term = postgrest_search_term(search)
        ids = self.store.text_search(term, cefr, offset + limit)[offset:] if term else []
        self._t("exact_ms", t0)
        return len(ids), await self.find_words_by_ids(ids)


# --------------------------------------------------------------------------- run
def isolate_ai_state(state_dir: str) -> None:
    from ai import budget, health, state_backend, state_store
    if state_backend.production_host():
        raise Refused("refusing to run on a production host (RENDER / K_SERVICE is set)")
    if (os.environ.get("AI_STATE_BACKEND") or "auto").strip().lower() == "database":
        raise Refused("AI_STATE_BACKEND=database: the experiment only uses a temporary local AI state")
    state_store.configure(state_dir)
    state_backend.reset()                          # local mode: nothing reaches a database
    state_store.invalidate_cache()
    budget.reset()
    health.breaker.reset()


async def enable_rerankers() -> None:
    from ai import state_store
    for key in RERANKERS.values():
        await state_store.set_model_enabled(key, True)
    state_store.invalidate_cache()


def _ids(words):
    return [w["id"] for w in words]


async def run(args, store=None, meter: Optional[Meter] = None) -> Dict[str, Any]:
    from ai import pricing, registry
    from ai.dedup import search_mode
    from ai.tasks.rerank import rerank_candidates
    from ai.tasks.semantic_search import build_embedding_text, generate_embeddings_for_words, hybrid_search

    corpus = load_corpus() if args.corpus is None else args.corpus
    cl = cloze_queries(corpus, args.cloze_queries)
    queries = description_queries(corpus, args.fixture) + cl["queries"]
    if args.max_queries:
        queries = queries[: args.max_queries]
    key, model, version, dims = registry.active_embedding_identity()
    R: Dict[str, Any] = {
        "experiment": "retrieval-quality-phase1", "started_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "configs": {"A": f"{key} only (production hybrid_search)", "B": f"A + {RERANKERS['B']}",
                    "C": f"A + {RERANKERS['C']}"},
        "embedding_identity": {"registry_key": key, "model": model, "version": version, "dims": dims},
        "supplementary": ({"A20": "Embed 1B top 20 from the same SQL function without the similarity floor "
                                  "(semantic stage only)", "B20": f"A20 + {RERANKERS['B']}",
                           "C20": f"A20 + {RERANKERS['C']}"} if args.floorless else None),
        "candidates": CANDIDATES, "rerank_timeout_s": args.rerank_timeout, "max_calls": args.max_calls,
        "rpm": args.rpm,
        "corpus": {"words": len(corpus), "source": "content_batches (A1_A2, B1, B2, C1_C2) + seed_data"},
        "query_sets": {"description": sum(q["set"] == "description" for q in queries),
                       "cloze": sum(q["set"] == "cloze" for q in queries),
                       "cloze_eligible": cl["eligible"], "cloze_dropped": cl["dropped"],
                       "cloze_too_short": cl["too_short"], "cloze_min_tokens": cl["min_tokens"]},
        "stopped": None,
    }
    own_meter = meter is None
    meter = meter or Meter(args.max_calls, args.rpm)
    rows: List[Dict[str, Any]] = []
    try:
        store.seed(corpus)
        repo = ExperimentRepo(store, corpus)
        meter.tag = "embed:passage"
        t0 = time.monotonic()
        ing = await generate_embeddings_for_words(repo, corpus, batch_size=args.passage_batch)
        R["ingestion"] = {**ing, "ms": round((time.monotonic() - t0) * 1000),
                          "stored_vectors": store.embedding_count(model, version)}
        if ing["successful"] != len(corpus):
            R["stopped"] = "passage embedding incomplete: the retrieval comparison was not run"
            return R
        await enable_rerankers()
        for qi, q in enumerate(queries):
            row = {"id": q["id"], "set": q["set"], "query": q["query"], "relevant": q["relevant"]}
            row["mode"] = search_mode(q["query"])
            repo.timings, repo.last_vector = {}, None
            meter.tag = "embed:query"
            n_before, paced = len(meter.log), meter.paced_ms
            t0 = time.monotonic()
            res = await hybrid_search(repo, q["query"], limit=CANDIDATES)
            # wall time minus the meter's own pacing sleep (an artefact of the experiment, not of the search)
            total = (time.monotonic() - t0) * 1000 - (meter.paced_ms - paced)
            emb_calls = [e for e in meter.log[n_before:] if e["tag"] == "embed:query"]
            if meter.capped:                            # hybrid_search swallows the refusal: stop, keep no row
                R["stopped"] = f"hard cap of {meter.max_calls} provider calls reached at query {qi}"
                break
            cands = res["words"]
            row["A"] = {"ids": _ids(cands), "semantic_available": res["semantic_available"],
                        "search_types": res["search_types"], "ms_total": round(total, 1),
                        "ms_query_embed": round(sum(e.get("ms") or 0 for e in emb_calls), 1) if emb_calls else None,
                        "embed_errors": [e.get("error") for e in emb_calls if e.get("error")],
                        "ms_rpc": round(repo.timings.get("rpc_ms", 0.0), 1),
                        "ms_exact": round(repo.timings.get("exact_ms", 0.0), 1),
                        **query_metrics(_ids(cands), q["relevant"])}
            arms = [("B", "C", cands, total)]
            if args.floorless:
                # Supplementary: the same query vector, the same SQL function, no similarity floor (top 20 by
                # cosine, semantic stage only). Shows what a reranker could do with a deeper candidate list.
                vec = repo.last_vector
                deep = []
                if vec:
                    t1 = time.monotonic()
                    hits = store.match("[" + ",".join(str(v) for v in vec) + "]", -1.0, CANDIDATES, model, version)
                    ms_rpc20 = (time.monotonic() - t1) * 1000
                    deep = await repo.find_words_by_ids([h["word_id"] for h in hits])
                    order_ix = {h["word_id"]: i for i, h in enumerate(hits)}
                    deep.sort(key=lambda w: order_ix[w["id"]])
                    row["A20"] = {"ids": _ids(deep), "ms_rpc": round(ms_rpc20, 1),
                                  **query_metrics(_ids(deep), q["relevant"])}
                else:
                    row["A20"] = {"ids": [], "ms_rpc": None, **query_metrics([], q["relevant"])}
                arms.append(("B20", "C20", deep, total - row["A"]["ms_rpc"] + (row["A20"]["ms_rpc"] or 0)))
            for b_cfg, c_cfg, cand_list, base_ms in arms:
                order = [b_cfg, c_cfg] if qi % 2 == 0 else [c_cfg, b_cfg]
                for cfg in order:
                    meter.tag = f"rerank:{cfg}"
                    n_before, paced = len(meter.log), meter.paced_ms
                    out = await rerank_candidates(q["query"], cand_list, model_key=RERANKERS[cfg[0]],
                                                  text_of=build_embedding_text, enabled=True,
                                                  timeout_s=args.rerank_timeout)
                    net = None if out.latency_ms is None else round(out.latency_ms - (meter.paced_ms - paced), 1)
                    http = [e for e in meter.log[n_before:] if e["tag"] == f"rerank:{cfg}"]
                    ids = _ids(out.items)
                    row[cfg] = {"ids": ids, "reranked": out.reranked, "error": out.error, "skipped": out.skipped,
                                "ms_rerank": net, "ms_rerank_http": round(sum(e.get("ms") or 0 for e in http), 1) if http else None,
                                "passages": len(cand_list),
                                "ms_end_to_end": round(base_ms + (net or 0), 1),
                                **query_metrics(ids, q["relevant"])}
            if meter.capped:                            # a reranker was refused by the cap: incomplete row
                R["stopped"] = f"hard cap of {meter.max_calls} provider calls reached at query {qi}"
                break
            rows.append(row)
        # repeatability: the same candidates reranked again
        rep = {}
        for cfg in ("B", "C"):
            agree = []
            for row in rows[: args.repeat]:
                if not row[cfg]["reranked"] or meter.calls >= meter.max_calls:
                    continue
                cands = [repo.by_id[i] for i in row["A"]["ids"]]
                meter.tag = f"repeat:{cfg}"
                paced = meter.paced_ms
                out = await rerank_candidates(row["query"], cands, model_key=RERANKERS[cfg],
                                              text_of=build_embedding_text, enabled=True, timeout_s=args.rerank_timeout)
                if out.latency_ms is not None:
                    out.latency_ms = round(out.latency_ms - (meter.paced_ms - paced), 1)
                if not out.reranked:
                    agree.append({"id": row["id"], "error": out.error})
                    continue
                ids = _ids(out.items)
                agree.append({"id": row["id"], "identical_order": ids == row[cfg]["ids"],
                              "same_top1": ids[:1] == row[cfg]["ids"][:1],
                              "same_top5_set": set(ids[:5]) == set(row[cfg]["ids"][:5]),
                              "rank_first": query_metrics(ids, row["relevant"])["rank"],
                              "rank_second": row[cfg]["rank"], "ms": out.latency_ms})
            ok = [a for a in agree if "error" not in a]
            rep[cfg] = {"pairs": len(ok), "errors": len(agree) - len(ok),
                        "identical_order": sum(a["identical_order"] for a in ok),
                        "same_top1": sum(a["same_top1"] for a in ok),
                        "same_top5_set": sum(a["same_top5_set"] for a in ok),
                        "relevant_rank_changed": sum(a["rank_first"] != a["rank_second"] for a in ok),
                        "latency_ms": latency_stats([a["ms"] for a in ok]), "rows": agree}
        R["repeatability"] = rep
    except CapReached as e:
        R["stopped"] = str(e)
    except Exception as e:                              # keep and report what was measured before the failure
        import traceback
        tb = traceback.extract_tb(e.__traceback__)[-1]
        R["stopped"] = f"unexpected {type(e).__name__} at {os.path.basename(tb.filename)}:{tb.lineno}: {str(e)[:200]}"
    finally:
        if own_meter:
            meter.restore()

    R["rows"] = rows
    R["summary"] = summarize(rows)
    R["calls"] = summarize_calls(meter.log)
    R["cost"] = {m: pricing.estimate_cost(m, None, None, tokens_estimated=True)
                 for m in ("nemotron-embed-v2",) + tuple(RERANKERS.values())}
    R["finished_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    return R


DELTAS = [("B", "A"), ("C", "A"), ("C", "B"), ("B20", "A20"), ("C20", "A20"), ("C20", "B20"), ("B20", "A"),
          ("C20", "A")]


def summarize(rows: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    deep = bool(rows) and all("A20" in r for r in rows)
    cfgs = ["A", "B", "C"] + (["A20", "B20", "C20"] if deep else [])
    rerank_cfgs = [c for c in cfgs if c[0] in RERANKERS]
    sets = {"all": list(rows), "description": [r for r in rows if r["set"] == "description"],
            "cloze": [r for r in rows if r["set"] == "cloze"]}
    for name, rs in sets.items():
        s: Dict[str, Any] = {"n": len(rs)}
        for cfg in cfgs:
            s[cfg] = aggregate([r[cfg] for r in rs])
        for x, base in DELTAS:
            if x in cfgs and base in cfgs:
                s[f"{x}-{base}"] = {m: paired_delta([r[base][m] for r in rs], [r[x][m] for r in rs])
                                    for m in ("rr", "ndcg@10", "recall@1", "recall@5")}
        out[name] = s
    a = [r["A"] for r in rows]
    lat: Dict[str, Any] = {"A": {"query_embed": latency_stats([x["ms_query_embed"] for x in a]),
                                 "rpc": latency_stats([x["ms_rpc"] for x in a]),
                                 "exact": latency_stats([x["ms_exact"] for x in a]),
                                 "end_to_end": latency_stats([x["ms_total"] for x in a])}}
    if deep:
        lat["A20"] = {"rpc": latency_stats([r["A20"]["ms_rpc"] for r in rows])}
    for cfg in rerank_cfgs:
        xs = [r[cfg] for r in rows]
        rer = [x["ms_rerank"] for x in xs if x["reranked"]]
        lat[cfg] = {"rerank": latency_stats(rer),
                    "rerank_http": latency_stats([x["ms_rerank_http"] for x in xs if x["reranked"]]),
                    "end_to_end": latency_stats([x["ms_end_to_end"] for x in xs]),
                    "over_budget": {str(b): sum(1 for v in rer if v > b) for b in TIMEOUT_BUDGETS_MS},
                    "passages": latency_stats([x["passages"] for x in xs if x["reranked"]])}
    out["latency_ms"] = lat
    out["errors"] = {
        "A": {"semantic_unavailable": sum(1 for x in a if not x["semantic_available"]),
              "query_embed_errors": sum(1 for x in a if x["embed_errors"])},
        **{cfg: {"reranked": sum(1 for r in rows if r[cfg]["reranked"]),
                 "fallback_to_A": sum(1 for r in rows if r[cfg]["error"]),
                 "timeouts": sum(1 for r in rows if r[cfg]["error"] == "timeout"),
                 "by_code": _count(r[cfg]["error"] for r in rows if r[cfg]["error"]),
                 "skipped_empty": sum(1 for r in rows if r[cfg]["skipped"] == "empty")} for cfg in rerank_cfgs}}
    out["candidates"] = {c: {"mean": round(statistics.mean([len(r[c]["ids"]) for r in rows]), 2),
                             "empty": sum(1 for r in rows if not r[c]["ids"]),
                             "relevant_in_candidates": sum(1 for r in rows if r[c]["rank"] is not None)}
                         for c in (["A", "A20"] if deep else ["A"])} if rows else {}
    return out


def _count(xs):
    d: Dict[str, int] = {}
    for x in xs:
        d[x] = d.get(x, 0) + 1
    return d


def summarize_calls(log: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    by: Dict[str, Dict[str, Any]] = {}
    for e in log:
        t = by.setdefault(e["tag"] or "untagged", {"calls": 0, "ok": 0, "errors": {}, "models": set(),
                                                   "prompt_tokens": 0, "total_tokens": 0, "usage_reported": 0,
                                                   "ms": []})
        t["calls"] += 1
        t["models"].add(e.get("model"))
        if e.get("http") == 200:
            t["ok"] += 1
            t["ms"].append(e["ms"])
        else:
            k = f"{e.get('error')}:{e.get('http')}"
            t["errors"][k] = t["errors"].get(k, 0) + 1
        u = e.get("usage") or {}
        if u:
            t["usage_reported"] += 1
            t["prompt_tokens"] += int(u.get("prompt_tokens") or 0)
            t["total_tokens"] += int(u.get("total_tokens") or 0)
    for t in by.values():
        t["models"] = sorted(m for m in t["models"] if m)
        t["http_ms"] = latency_stats(t.pop("ms"))
    return {"total": len(log), "by_tag": by}


def render_summary(R: Dict[str, Any]) -> str:
    L = [f"Retrieval Quality Experiment  corpus={R['corpus']['words']}  queries={R['query_sets']}  "
         f"calls={R.get('calls', {}).get('total')}  stopped={R.get('stopped')}"]
    if R.get("ingestion"):
        L.append(f"ingestion: {R['ingestion']}")
    for name, s in (R.get("summary") or {}).items():
        if name in ("latency_ms", "errors", "candidates") or not s.get("n"):
            continue
        L.append(f"\n[{name}] n={s['n']}")
        L.append("cfg  " + "  ".join(f"{k:>12}" for k in ("mrr", "recall@1", "recall@5", "recall@10", "ndcg@10",
                                                          "precision@5", "recall@20")))
        for cfg in ("A", "B", "C", "A20", "B20", "C20"):
            if cfg not in s:
                continue
            L.append(f"{cfg:<4} " + "  ".join(f"{s[cfg][k]['mean']:>12.3f}" for k in (
                "mrr", "recall@1", "recall@5", "recall@10", "ndcg@10", "precision@5", "recall@20")))
        for d in [f"{x}-{y}" for x, y in DELTAS]:
            if d not in s:
                continue
            x = s[d]["rr"]
            L.append(f"{d} MRR delta {x['mean']:+.4f} CI95 {x['ci95']} wins/ties/losses "
                     f"{x['wins']}/{x['ties']}/{x['losses']}")
    S = R.get("summary") or {}
    if S.get("latency_ms"):
        L.append(f"\nlatency_ms: {json.dumps(S['latency_ms'])}")
        L.append(f"errors: {json.dumps(S['errors'])}")
        L.append(f"candidates: {json.dumps(S['candidates'])}")
    for cfg, r in (R.get("repeatability") or {}).items():
        L.append(f"repeat {cfg}: " + json.dumps({k: v for k, v in r.items() if k != "rows"}))
    return "\n".join(L)


# --------------------------------------------------------------------------- offline analysis of a results file
def with_budget(rows: Sequence[Dict[str, Any]], cfg: str, budget_ms: Optional[float]) -> Dict[str, Any]:
    """What a production integration with a rerank timeout of `budget_ms` would have served: the reranked order when
    the rerank call finished within the budget, else the production order (A) after waiting `budget_ms`.
    Returns per-query rr, end-to-end latency and the number of fallbacks."""
    rr, lat, fallbacks = [], [], 0
    for r in rows:
        x = r[cfg]
        if x["reranked"] and (budget_ms is None or (x["ms_rerank"] or 0) <= budget_ms):
            rr.append(x["rr"])
            lat.append(x["ms_end_to_end"])
        else:
            if x["reranked"] or x["error"]:
                fallbacks += 1
            waited = (budget_ms if budget_ms is not None else (x["ms_rerank"] or 0)) if (x["reranked"] or x["error"]) else 0
            rr.append(r["A"]["rr"])
            lat.append(r["A"]["ms_total"] + waited)
    return {"rr": rr, "latency": lat, "fallbacks": fallbacks}


def analyze(R: Dict[str, Any], other: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    rows = R["rows"]
    deep = bool(rows) and all("A20" in r for r in rows)
    out: Dict[str, Any] = {"budgets": {}, "floor": {}, "modes": {}}
    sets = {"all": rows, "description": [r for r in rows if r["set"] == "description"],
            "cloze": [r for r in rows if r["set"] == "cloze"]}
    for name, rs in sets.items():
        if not rs:
            continue
        b: Dict[str, Any] = {}
        for cfg in ["B", "C"] + (["B20", "C20"] if deep else []):
            for budget in (None,) + TIMEOUT_BUDGETS_MS[1:]:
                e = with_budget(rs, cfg, budget)
                d = paired_delta([r["A"]["rr"] for r in rs], e["rr"])
                b[f"{cfg}@{budget or 'none'}"] = {"mrr": round(sum(e["rr"]) / len(rs), 4), "delta_vs_A": d["mean"],
                                                  "ci95": d["ci95"], "fallbacks": e["fallbacks"],
                                                  "latency_ms": latency_stats(e["latency"])}
        out["budgets"][name] = b
        if deep:
            d = paired_delta([r["A"]["rr"] for r in rs], [r["A20"]["rr"] for r in rs])
            out["floor"][name] = {"A20-A_mrr": d, "relevant_cut_by_floor": sum(
                1 for r in rs if r["A"]["rank"] is None and r["A20"]["rank"] is not None)}
    for mode in sorted({r["mode"] for r in rows}):
        rs = [r for r in rows if r["mode"] == mode]
        out["modes"][mode] = {"n": len(rs), **{c: round(sum(r[c]["rr"] for r in rs) / len(rs), 4)
                                               for c in ["A", "B", "C"] + (["A20", "B20", "C20"] if deep else [])}}
    if other:
        o = {r["id"]: r for r in other["rows"]}
        common = [r for r in rows if r["id"] in o]
        out["run_to_run"] = {"queries": len(common), **{
            c: {"identical_lists": sum(1 for r in common if o[r["id"]][c]["ids"] == r[c]["ids"]),
                "same_relevant_rank": sum(1 for r in common if o[r["id"]][c]["rank"] == r[c]["rank"]),
                "mrr_this": round(sum(r[c]["rr"] for r in common) / max(1, len(common)), 4),
                "mrr_other": round(sum(o[r["id"]][c]["rr"] for r in common) / max(1, len(common)), 4)}
            for c in ("A", "B", "C")}}
    return out


def render_analysis(A: Dict[str, Any]) -> str:
    L = []
    for name, b in A["budgets"].items():
        L.append(f"[{name}] rerank timeout budget -> MRR served (fallback to A when the call is slower)")
        for k, v in b.items():
            L.append(f"  {k:<12} MRR {v['mrr']:.3f}  delta {v['delta_vs_A']:+.4f} CI95 {v['ci95']}  fallbacks "
                     f"{v['fallbacks']:>3}  e2e p50 {v['latency_ms'].get('p50')} p95 {v['latency_ms'].get('p95')} ms")
    for name, f in A["floor"].items():
        L.append(f"[{name}] no-floor A20 vs A: MRR delta {f['A20-A_mrr']['mean']:+.4f} CI95 {f['A20-A_mrr']['ci95']}; "
                 f"relevant word removed by the floor in {f['relevant_cut_by_floor']} queries")
    L.append("by query mode (MRR): " + json.dumps(A["modes"]))
    if A.get("run_to_run"):
        L.append("run to run: " + json.dumps(A["run_to_run"]))
    return "\n".join(L)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    if argv is None:
        argv = sys.argv[1:]
    if argv and argv[0] == "analyze":
        an = argparse.ArgumentParser(prog="retrieval_quality_experiment.py analyze")
        an.add_argument("results")
        an.add_argument("--compare", help="an earlier results file (run-to-run repeatability)")
        an.add_argument("--out")
        a = an.parse_args(argv[1:])
        res = analyze(json.load(open(a.results, encoding="utf-8")),
                      json.load(open(a.compare, encoding="utf-8")) if a.compare else None)
        if a.out:
            with open(a.out, "w", encoding="utf-8") as f:
                json.dump(res, f, indent=1)
        print(render_analysis(res))
        return 0
    ap.add_argument("--dsn", default=os.environ.get("VOCABIST_PG_TEST_DSN", ""))
    ap.add_argument("--out", required=True)
    ap.add_argument("--max-calls", type=int, default=int(os.environ.get("MAX_CALLS", "760")))
    ap.add_argument("--rpm", type=float, default=float(os.environ.get("RPM", "36")))
    ap.add_argument("--cloze-queries", type=int, default=60)
    ap.add_argument("--max-queries", type=int, default=0)
    ap.add_argument("--repeat", type=int, default=20)
    ap.add_argument("--passage-batch", type=int, default=32)
    ap.add_argument("--rerank-timeout", type=float, default=15.0,
                    help="generous on purpose: the experiment measures latency; budgets are evaluated afterwards")
    ap.add_argument("--fixture", default=FIXTURE)
    ap.add_argument("--no-floorless", dest="floorless", action="store_false",
                    help="skip the supplementary arm (top 20 without the similarity floor, reranked)")
    args = ap.parse_args(argv)
    args.corpus = None
    if not os.environ.get("NVIDIA_API_KEY"):
        print("NVIDIA_API_KEY is not set: the live experiment cannot run", file=sys.stderr)
        return 2
    store = PgStore(args.dsn)
    with tempfile.TemporaryDirectory(prefix="vocabist-rqe-") as d:
        isolate_ai_state(d)
        R = asyncio.run(run(args, store=store))
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(R, f, indent=1, default=list)
    print(render_summary(R))
    return 0 if not R.get("stopped") else 1


if __name__ == "__main__":
    sys.exit(main())
