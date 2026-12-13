"""Similarity Floor Recalibration Study (Phase 1). docs/ai/SIMILARITY_FLOOR_RECALIBRATION.md.

Two modes:

  collect   LIVE, bounded, CI only (.github/workflows/similarity-floor-collect.yml). Reuses the isolated set-up of the
            Retrieval Quality Experiment (tools/retrieval_quality_experiment.py, PR #11): the 271-word curated corpus
            embedded by the production ingestion function into a throwaway local PostgreSQL + pgvector, the same 124
            queries, a temporary local AI state, the CI NVIDIA key, a hard call cap. For every query it records
              * the production result of `hybrid_search(repo, q, limit=20)` and `limit=25` (the app asks for 25),
              * the cosine similarity of the query to EVERY corpus word, from the production SQL function
                public.match_word_embeddings called with match_threshold = -1 and a limit above the corpus size,
              * the exact/text-stage ids (`list_words`, up to 50),
            and nothing else. No reranker, no production system, no customer data.

  analyze   OFFLINE. Needs no credentials, no network and no database. Reads the committed raw file, validates it
            (checksums, counts, duplicates, consistency with the corpus and the query fixtures, and that its
            simulation of the production pipeline reproduces the recorded production results exactly), then
            evaluates every floor policy with the production merge logic and writes the derived numbers, tables,
            charts and the human-review sample. Same inputs, same outputs, byte for byte.

    python tools/similarity_floor_study.py analyze \
        benchmarks/similarity_floor/raw/collect-<run>.json \
        --pr11 benchmarks/retrieval/results/run3-49140698109.json \
        --out benchmarks/similarity_floor/results

Experimental floors exist only inside this module, as arguments of pure functions. Nothing here is imported by the
application, and nothing here changes ai.dedup (tests/test_similarity_floor_study.py checks both).
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import importlib.util
import json
import math
import os
import random
import statistics
import sys
import tempfile
import time
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BACKEND)
sys.path.insert(0, os.path.join(BACKEND, "tools"))

import retrieval_quality_experiment as RQE  # noqa: E402  (stdlib-only at import time)

ANALYSIS_VERSION = "1.0.0"
RAW_SCHEMA = 1
SEED = 7
RESAMPLES = 10000
LIMIT = 20                       # primary comparison: hybrid_search's default limit
APP_LIMIT = 25                   # frontend/app/(tabs)/discover.tsx PAGE_SIZE: what the app actually requests
KS = (1, 5, 10, 20)
EXPECTED = {"corpus": 271, "queries": 124, "description": 64, "cloze": 60}
EXACT_RECORDED = 50              # the API's maximum limit (server.py: limit <= 50)


# --------------------------------------------------------------------------- production rules, loaded verbatim
def _load_dedup():
    """ai/dedup.py itself (stdlib only), loaded by path so the offline analysis needs no AI dependencies. The
    floors and the query-mode rule are therefore exactly the production ones, not a copy."""
    path = os.path.join(BACKEND, "ai", "dedup.py")
    spec = importlib.util.spec_from_file_location("_vocabist_dedup_readonly", path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod                   # dataclasses resolve their module through sys.modules
    spec.loader.exec_module(mod)
    return mod


DEDUP = _load_dedup()
PROD_IDENTITY = ("nvidia/nemotron-3.5-embed-1b", "v2")


def production_floors() -> Dict[str, float]:
    f = DEDUP.SEARCH_FLOORS[PROD_IDENTITY]
    return {"headword": f.headword, "description": f.description, "sentence": f.sentence}


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_json(obj: Any) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
                          .encode("utf-8")).hexdigest()


def build_queries(corpus) -> List[Dict[str, Any]]:
    """Exactly the PR #11 query sets (same functions, same seeds)."""
    return RQE.description_queries(corpus) + RQE.cloze_queries(corpus, 60)["queries"]


# --------------------------------------------------------------------------- the production pipeline, simulated
def semantic_stage(sims: Sequence[float], ids: Sequence[str], floor: float, limit: int) -> List[Tuple[str, float]]:
    """public.match_word_embeddings: similarity > match_threshold (strict), ORDER BY distance, LIMIT match_count;
    SupabaseRepository.semantic_search then sorts by similarity (descending). Every corpus word is PUBLISHED."""
    hits = [(ids[i], s) for i, s in enumerate(sims) if s > floor]
    hits.sort(key=lambda t: -t[1])
    return hits[:limit]


def merge_like_production(exact_ids: Sequence[str], semantic: Sequence[Tuple[str, float]], query: str,
                          headword_of: Dict[str, str], limit: int) -> List[str]:
    """ai.tasks.semantic_search._merge_results, on ids. Exact stage: 1.0 exact headword, 0.9 prefix, 0.7 text;
    a semantic hit already found by the exact stage is not added again (a prefix/text match gets +0.1, capped at
    1.0); a new semantic hit scores 0.3 + 0.35 x similarity; stable sort by score; first `limit`."""
    q = query.lower().strip()
    seen, result = set(), []
    for wid in exact_ids:
        if wid in seen:
            continue
        seen.add(wid)
        hw = (headword_of.get(wid) or "").lower()
        if hw == q:
            score, mt = 1.0, "exact"
        elif hw.startswith(q):
            score, mt = 0.9, "prefix"
        else:
            score, mt = 0.7, "text"
        result.append([wid, score, mt])
    for wid, sim in semantic:
        if wid in seen:
            for r in result:
                if r[0] == wid and r[2] != "exact":
                    r[1] = min(1.0, r[1] + 0.1)
                    r[2] = r[2] + "+semantic"
            continue
        seen.add(wid)
        result.append([wid, 0.3 + sim * 0.35, "semantic"])
    result.sort(key=lambda r: -r[1])
    return [r[0] for r in result[:limit]]


class Policy:
    """A floor policy: how the semantic stage selects candidates for one query. Production = Policy.production()."""

    def __init__(self, key: str, label: str, family: str, select: Callable[[Dict[str, Any], int], List[Tuple[str, float]]],
                 params: Optional[Dict[str, Any]] = None):
        self.key, self.label, self.family, self.select, self.params = key, label, family, select, params or {}


def make_floor_policy(key, label, family, floors: Dict[str, Optional[float]]) -> Policy:
    """Per query-mode floors (None = no floor)."""
    def select(row, limit):
        f = floors[row["mode"]]
        return semantic_stage(row["sims"], row["_ids"], -2.0 if f is None else f, limit)
    return Policy(key, label, family, select, {"floors": floors})


def make_backfill_policy(key, label, floors, k: int) -> Policy:
    """Production floor; when fewer than k semantic hits pass, return the top k regardless of the floor."""
    def select(row, limit):
        got = semantic_stage(row["sims"], row["_ids"], floors[row["mode"]], limit)
        if len(got) >= min(k, limit):
            return got
        return semantic_stage(row["sims"], row["_ids"], -2.0, min(k, limit))
    return Policy(key, label, "adaptive", select, {"floors": floors, "min_results": k})


def make_relative_policy(key, label, floors, margin: float) -> Policy:
    """Confidence-relative floor: keep sim > min(production floor, top-1 sim - margin). Lowers the floor only for
    queries whose best match is itself weak; never raises it."""
    def select(row, limit):
        top = max(row["sims"])
        f = min(floors[row["mode"]], top - margin)
        return semantic_stage(row["sims"], row["_ids"], f, limit)
    return Policy(key, label, "adaptive", select, {"floors": floors, "margin": margin})


def run_policy(policy: Policy, rows, headword_of, limit: int) -> List[List[str]]:
    return [merge_like_production(r["exact_ids"][:limit], policy.select(r, limit), r["query"], headword_of, limit)
            for r in rows]


# --------------------------------------------------------------------------- metrics
def query_metrics(ranked: Sequence[str], relevant: Sequence[str]) -> Dict[str, Any]:
    """Binary relevance (one judged-relevant word per query; every other returned word counts as non-relevant)."""
    rel = set(relevant)
    pos = [i for i, x in enumerate(ranked) if x in rel]
    m: Dict[str, Any] = {"rank": pos[0] if pos else None, "rr": 1.0 / (pos[0] + 1) if pos else 0.0,
                         "results": len(ranked), "nonrel": sum(1 for x in ranked if x not in rel),
                         "empty": 0 if ranked else 1, "hit": 1 if pos else 0}
    for k in KS:
        hit = sum(1 for i in pos if i < k)
        m[f"recall@{k}"] = hit / len(rel) if rel else 0.0
        m[f"precision@{k}"] = hit / k
        dcg = math.fsum(1.0 / math.log2(i + 2) for i in pos if i < k)
        idcg = math.fsum(1.0 / math.log2(i + 2) for i in range(min(k, len(rel))))
        m[f"ndcg@{k}"] = dcg / idcg if idcg else 0.0
    m["nonrel@5"] = sum(1 for x in ranked[:5] if x not in rel)
    m["nonrel@10"] = sum(1 for x in ranked[:10] if x not in rel)
    # precision over what was actually shown (one relevant word: at most 1 / results)
    m["precision_shown"] = (len(pos) / len(ranked)) if ranked else 0.0
    return m


METRICS = ["recall@1", "recall@5", "recall@10", "recall@20", "rr", "ndcg@5", "ndcg@10", "ndcg@20",
           "precision@5", "precision@10", "precision@20", "precision_shown", "results", "nonrel", "nonrel@5",
           "nonrel@10", "empty", "hit"]


def mean(xs):
    """math.fsum: correctly rounded, so results do not depend on the Python version (sum() of floats changed
    in 3.12) or on summation order."""
    xs = list(xs)
    return math.fsum(xs) / len(xs) if xs else 0.0


_RESAMPLE_CACHE: Dict[Tuple[int, int, int], List[Any]] = {}


def _resamples(n: int, seed: int, resamples: int):
    """The bootstrap index draws for n queries: random.Random(seed), n x randrange(n) per resample. Cached, so
    every comparison of the same n uses the same draws (paired across metrics and policies)."""
    import array
    k = (n, seed, resamples)
    if k not in _RESAMPLE_CACHE:
        rng = random.Random(seed)
        code = "B" if n <= 256 else "H"
        _RESAMPLE_CACHE[k] = [array.array(code, (rng.randrange(n) for _ in range(n))) for _ in range(resamples)]
    return _RESAMPLE_CACHE[k]


def paired(a: Sequence[float], b: Sequence[float], seed: int = SEED, resamples: Optional[int] = None) -> Dict[str, Any]:
    """b - a: mean, paired percentile bootstrap 95% CI (deterministic), wins / ties / losses."""
    resamples = resamples or RESAMPLES
    d = [y - x for x, y in zip(a, b)]
    n = len(d)
    if not n:
        return {"n": 0}
    if all(abs(x) <= 1e-12 for x in d):
        ms = [0.0] * resamples
    else:
        ms = sorted(math.fsum(d[i] for i in s) / n for s in _resamples(n, seed, resamples))
    lo, hi = ms[int(0.025 * resamples)], ms[int(0.975 * resamples) - 1]
    return {"n": n, "mean": round(math.fsum(d) / n, 4), "ci95": [round(lo, 4), round(hi, 4)],
            "excludes_zero": bool(lo > 0 or hi < 0),
            "wins": sum(1 for x in d if x > 1e-12), "ties": sum(1 for x in d if abs(x) <= 1e-12),
            "losses": sum(1 for x in d if x < -1e-12)}


def summarize(ms: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    n = len(ms)
    out = {"n": n}
    for k in METRICS:
        out["mrr" if k == "rr" else k] = round(mean(m[k] for m in ms), 4)
    out["queries_no_relevant"] = sum(1 for m in ms if not m["hit"])
    out["nonrel_total"] = sum(m["nonrel"] for m in ms)
    out["correct_total"] = sum(m["hit"] for m in ms)
    out["results_p50"] = statistics.median([m["results"] for m in ms]) if ms else 0
    out["results_max"] = max((m["results"] for m in ms), default=0)
    return out


# --------------------------------------------------------------------------- validation
class Invalid(Exception):
    pass


def load_raw(path: str) -> Dict[str, Any]:
    if not os.path.isfile(path):
        raise Invalid(f"raw file missing: {path}")
    try:
        return json.load(open(path, encoding="utf-8"))
    except ValueError as e:
        raise Invalid(f"raw file is not valid JSON: {e}")


def validate(raw: Dict[str, Any], *, check_corpus: bool = True) -> Dict[str, Any]:
    """Fails (Invalid) on anything missing, incomplete, duplicated or inconsistent with the declared dataset."""
    problems: List[str] = []
    for k in ("schema", "corpus", "rows", "production_floors", "embedding_identity", "fixture_sha256"):
        if k not in raw:
            raise Invalid(f"raw file has no '{k}'")
    if raw["schema"] != RAW_SCHEMA:
        raise Invalid(f"raw schema {raw['schema']} != {RAW_SCHEMA}")
    ids = raw["corpus"].get("ids") or []
    if len(raw["corpus"].get("headwords") or []) != len(ids):
        problems.append("corpus headwords do not match the corpus ids")
    if len(ids) != EXPECTED["corpus"] or len(set(ids)) != len(ids):
        problems.append(f"corpus ids: {len(ids)} ({len(set(ids))} unique), expected {EXPECTED['corpus']} unique")
    ident = raw["embedding_identity"]
    if (ident.get("model"), ident.get("version"), ident.get("dims")) != PROD_IDENTITY + (2048,):
        problems.append(f"embedding identity {ident} is not the production identity")
    if raw["production_floors"] != production_floors():
        problems.append(f"recorded floors {raw['production_floors']} != ai/dedup.py {production_floors()}")
    rows = raw["rows"]
    qids = [r.get("id") for r in rows]
    if len(rows) != EXPECTED["queries"] or len(set(qids)) != len(qids):
        problems.append(f"rows: {len(rows)} ({len(set(qids))} unique), expected {EXPECTED['queries']} unique")
    for s in ("description", "cloze"):
        n = sum(1 for r in rows if r.get("set") == s)
        if n != EXPECTED[s]:
            problems.append(f"{s} rows: {n}, expected {EXPECTED[s]}")
    idset = set(ids)
    for r in rows:
        sims = r.get("sims")
        if not isinstance(sims, list) or len(sims) != len(ids):
            problems.append(f"{r.get('id')}: {len(sims) if isinstance(sims, list) else 'no'} similarities, "
                            f"expected {len(ids)}")
            continue
        if any((not isinstance(s, (int, float))) or isinstance(s, bool) or not math.isfinite(s) or abs(s) > 1.0001
               for s in sims):
            problems.append(f"{r['id']}: a similarity is not a finite number in [-1, 1]")
        if len(r.get("relevant") or []) != 1 or r["relevant"][0] not in idset:
            problems.append(f"{r['id']}: relevant {r.get('relevant')} is not exactly one corpus word")
        for k in ("production_20", "production_25"):
            if not isinstance((r.get(k) or {}).get("ids"), list):
                problems.append(f"{r['id']}: no {k}")
        if not r.get("semantic_ok"):
            problems.append(f"{r['id']}: the semantic stage did not run in the collection")
        if r.get("mode") != DEDUP.search_mode(r.get("query", "")):
            problems.append(f"{r['id']}: recorded mode {r.get('mode')} != search_mode()")
        if r.get("floor") != production_floors()[DEDUP.search_mode(r.get("query", ""))]:
            problems.append(f"{r['id']}: recorded floor {r.get('floor')} is not the production floor")
        if len(set(r.get("exact_ids") or [])) != len(r.get("exact_ids") or []):
            problems.append(f"{r['id']}: duplicate exact-stage ids")
    fx = os.path.join(BACKEND, "benchmarks", "retrieval", "description_queries.json")
    if raw["fixture_sha256"] != sha256_file(fx):
        problems.append("description_queries.json changed since the collection (sha256 mismatch)")
    if check_corpus:
        corpus = RQE.load_corpus()
        if [w["id"] for w in corpus] != ids:
            problems.append("corpus ids/order differ from load_corpus()")
        if sha256_json(corpus) != raw["corpus"].get("sha256"):
            problems.append("corpus content changed since the collection (sha256 mismatch)")
        want = build_queries(corpus)
        got = [(r["id"], r["set"], r["query"], r["relevant"]) for r in rows]
        if [(q["id"], q["set"], q["query"], q["relevant"]) for q in want] != got:
            problems.append("queries/judgements differ from the PR #11 fixtures (description_queries + cloze seed 5)")
    if problems:
        raise Invalid("; ".join(problems[:20]) + (f" (+{len(problems) - 20} more)" if len(problems) > 20 else ""))
    return {"corpus": len(ids), "queries": len(rows)}


def prepare(raw) -> Tuple[List[Dict[str, Any]], Dict[str, str]]:
    ids = raw["corpus"]["ids"]
    headword_of = dict(zip(ids, raw["corpus"]["headwords"]))
    rows = []
    for r in raw["rows"]:
        r = dict(r)
        r["_ids"] = ids
        r["_target_ix"] = ids.index(r["relevant"][0])
        rows.append(r)
    return rows, headword_of


def check_simulation(rows, headword_of) -> Dict[str, Any]:
    """The simulated production pipeline must reproduce the recorded production results exactly."""
    prod = make_floor_policy("A", "", "", production_floors())
    out = {}
    for limit in (LIMIT, APP_LIMIT):
        sim = run_policy(prod, rows, headword_of, limit)
        bad = [r["id"] for r, s in zip(rows, sim) if s != r[f"production_{limit}"]["ids"]]
        if bad:
            raise Invalid(f"simulation does not reproduce production hybrid_search at limit {limit}: {bad[:5]}")
        out[f"limit_{limit}"] = {"queries": len(rows), "identical": len(rows)}
    return out


def check_pr11(rows, pr11: Dict[str, Any]) -> Dict[str, Any]:
    """Cross-check against PR #11 run 3: same production lists (A) and the same unfloored top 20 (A20)."""
    o = {r["id"]: r for r in pr11["rows"]}
    if set(o) != {r["id"] for r in rows}:
        raise Invalid("PR #11 run 3 has a different query set")
    a_same = sum(1 for r in rows if o[r["id"]]["A"]["ids"] == r["production_20"]["ids"])
    a20_same = sum(1 for r in rows if o[r["id"]]["A20"]["ids"] ==
                   [w for w, _ in semantic_stage(r["sims"], r["_ids"], -2.0, LIMIT)])
    lost = sum(1 for r in rows if o[r["id"]]["A"]["rank"] is None and o[r["id"]]["A20"]["rank"] is not None)
    d = paired([o[r["id"]]["A"]["rr"] for r in rows], [o[r["id"]]["A20"]["rr"] for r in rows])
    return {"production_lists_identical": a_same, "unfloored_top20_identical": a20_same, "queries": len(rows),
            "pr11_lost_by_floor": lost, "pr11_a20_minus_a_mrr": d}


# --------------------------------------------------------------------------- score distributions
def quantile(v: Sequence[float], p: float) -> float:
    s = sorted(v)
    if not s:
        return float("nan")
    k = (len(s) - 1) * p
    f = math.floor(k)
    c = min(f + 1, len(s) - 1)
    return s[f] + (s[c] - s[f]) * (k - f)


def distribution(rows) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    groups = {"all": rows,
              **{f"mode:{m}": [r for r in rows if r["mode"] == m] for m in sorted({r["mode"] for r in rows})},
              **{f"set:{s}": [r for r in rows if r["set"] == s] for s in ("description", "cloze")}}
    for name, rs in groups.items():
        if not rs:
            continue
        tgt = [r["sims"][r["_target_ix"]] for r in rs]
        non = [s for r in rs for i, s in enumerate(r["sims"]) if i != r["_target_ix"]]
        top1 = [max(r["sims"]) for r in rs]
        non_top20 = []
        for r in rs:
            order = sorted(range(len(r["sims"])), key=lambda i: -r["sims"][i])[:LIMIT]
            non_top20 += [r["sims"][i] for i in order if i != r["_target_ix"]]
        # P(target sim > non-relevant sim), within the same query (rank-based AUC); ties count half
        auc = []
        for r in rs:
            t = r["sims"][r["_target_ix"]]
            others = [s for i, s in enumerate(r["sims"]) if i != r["_target_ix"]]
            auc.append((sum(1 for s in others if s < t) + 0.5 * sum(1 for s in others if s == t)) / len(others))
        ranks = [sorted(r["sims"], reverse=True).index(r["sims"][r["_target_ix"]]) for r in rs]

        def q(v):
            return {p: round(quantile(v, p / 100), 4) for p in (0, 5, 10, 25, 50, 75, 90, 95, 100)} if v else {}
        out[name] = {"n_queries": len(rs), "relevant": q(tgt), "nonrelevant_all": q(non),
                     "nonrelevant_top20": q(non_top20), "top1": q(top1),
                     "within_query_auc_mean": round(mean(auc), 4),
                     "target_rank_unfloored": {"top1": sum(1 for x in ranks if x == 0),
                                               "top5": sum(1 for x in ranks if x < 5),
                                               "top20": sum(1 for x in ranks if x < 20), "n": len(ranks)},
                     "nonrelevant_above_median_relevant": round(
                         mean(1.0 if s > quantile(tgt, 0.5) else 0.0 for s in non), 4) if tgt else None}
    return out


def histogram(values: Sequence[float], lo: float, hi: float, step: float) -> List[Dict[str, Any]]:
    n = int(round((hi - lo) / step))
    counts = [0] * n
    for v in values:
        i = min(n - 1, max(0, int(math.floor((v - lo) / step))))
        counts[i] += 1
    return [{"from": round(lo + i * step, 3), "to": round(lo + (i + 1) * step, 3), "count": c}
            for i, c in enumerate(counts)]


def threshold_curve(rows, thresholds: Sequence[float], mode: Optional[str] = None) -> List[Dict[str, Any]]:
    """Semantic stage only, per tested threshold: relevant targets kept / removed (anywhere above the floor, and
    within the top 20), non-relevant words admitted above the floor (all, and within the top 20), and the
    pair-level precision/recall operating point."""
    rs = [r for r in rows if mode is None or r["mode"] == mode]
    out = []
    for t in thresholds:
        kept = sum(1 for r in rs if r["sims"][r["_target_ix"]] > t)
        top20 = [semantic_stage(r["sims"], r["_ids"], t, LIMIT) for r in rs]
        kept20 = sum(1 for r, h in zip(rs, top20) if r["relevant"][0] in {w for w, _ in h})
        admitted = sum(1 for r in rs for i, s in enumerate(r["sims"]) if i != r["_target_ix"] and s > t)
        admitted20 = sum(sum(1 for w, _ in h if w != r["relevant"][0]) for r, h in zip(rs, top20))
        empty20 = sum(1 for h in top20 if not h)
        out.append({"threshold": round(t, 4), "queries": len(rs), "relevant_kept": kept,
                    "relevant_removed": len(rs) - kept, "relevant_kept_top20": kept20,
                    "nonrelevant_admitted": admitted, "nonrelevant_admitted_top20": admitted20,
                    "empty_top20": empty20,
                    "pair_precision": round(kept / (kept + admitted), 4) if kept + admitted else None,
                    "pair_recall": round(kept / len(rs), 4) if rs else None,
                    "top20_precision": round(kept20 / (kept20 + admitted20), 4) if kept20 + admitted20 else None,
                    "top20_recall": round(kept20 / len(rs), 4) if rs else None})
    return out


def derive_thresholds(rows) -> Dict[str, Any]:
    """Candidate floors derived from the observed scores (documented in the report), plus the production floors
    exactly. For each mode: the floors that keep 100 / 97.5 / 95 / 90 / 80 % of the judged-relevant words above
    the floor (just below the matching quantile of relevant scores), and a 0.025 grid from 0.05 below the lowest
    derived floor to 0.075 above the production floor."""
    prod = production_floors()
    out: Dict[str, Any] = {}
    for mode in sorted({r["mode"] for r in rows}):
        tgt = sorted(r["sims"][r["_target_ix"]] for r in rows if r["mode"] == mode)
        derived = {}
        for keep in (1.0, 0.975, 0.95, 0.90, 0.80):
            k = max(0, min(len(tgt) - 1, int(math.floor((1 - keep) * len(tgt) + 1e-9))))   # lowest k are lost
            derived[f"keep_{int(keep * 1000) / 10:g}pct"] = math.floor((tgt[k] - 1e-9) * 1000) / 1000
        lo = math.floor((min(derived.values()) - 0.05) * 40) / 40
        hi = prod[mode] + 0.075
        grid, x = [], lo
        while x <= hi + 1e-9:
            grid.append(round(x, 3))
            x += 0.025
        out[mode] = {"production": prod[mode], "derived": derived, "grid": grid,
                     "tested": sorted(set(grid) | set(derived.values()) | {prod[mode]}),
                     "relevant_n": len(tgt)}
    return out


# --------------------------------------------------------------------------- the study
def build_policies(rows, thr) -> List[Policy]:
    prod = production_floors()
    P = [make_floor_policy("A", "A: production floors (headword 0.30, description 0.25, sentence 0.14)",
                           "production", dict(prod)),
         make_floor_policy("B", "B: no floor", "no_floor", {m: None for m in prod})]
    # C / D: the same shift applied to every mode (lower / higher). Shifts derived from the description-mode
    # operating points (the mode that holds 109 of the 124 queries), plus a regular grid.
    d = thr.get("description", {})
    shifts = {-0.025, -0.05, -0.075, -0.10, +0.025, +0.05}
    for v in (d.get("derived") or {}).values():
        s = round(v - prod["description"], 3)
        if -0.2 <= s < 0:
            shifts.add(s)
    for s in sorted(shifts):
        fam = "lower" if s < 0 else "higher"
        floors = {m: round(prod[m] + s, 4) for m in prod}
        P.append(make_floor_policy(f"{'C' if s < 0 else 'D'}{s:+.3f}",
                                   f"{'C' if s < 0 else 'D'}: all floors {s:+.3f} "
                                   f"(description {floors['description']:.3f}, sentence {floors['sentence']:.3f})",
                                   fam, floors))
    # E: adaptive. Backfill to k results when the floor leaves fewer; confidence-relative floor with margins from
    # the observed gap between the top score and the relevant word's score.
    for k in (1, 3, 5):
        P.append(make_backfill_policy(f"E-backfill{k}", f"E: production floors, at least {k} semantic result(s)",
                                      dict(prod), k))
    gaps = sorted(max(r["sims"]) - r["sims"][r["_target_ix"]] for r in rows)
    for p in (50, 75, 90):
        m = round(math.ceil(quantile(gaps, p / 100) * 1000) / 1000, 3)
        P.append(make_relative_policy(f"E-relative-p{p}", f"E: floor = min(production, top-1 - {m:.3f}) "
                                      f"(p{p} of top-1 to relevant gap)", dict(prod), m))
    return P


def segments(rows, base_ms) -> Dict[str, List[int]]:
    counts = [m["results"] for m in base_ms]
    lo_cut = quantile(counts, 0.25)
    hi_cut = quantile(counts, 0.90)
    seg = {"all": list(range(len(rows))),
           "description_set": [i for i, r in enumerate(rows) if r["set"] == "description"],
           "cloze_set": [i for i, r in enumerate(rows) if r["set"] == "cloze"],
           "mode_description": [i for i, r in enumerate(rows) if r["mode"] == "description"],
           "mode_sentence": [i for i, r in enumerate(rows) if r["mode"] == "sentence"]}
    unf = [{w for w, _ in semantic_stage(r["sims"], r["_ids"], -2.0, LIMIT)} for r in rows]
    seg["floor_removes_target"] = [i for i, r in enumerate(rows)
                                   if base_ms[i]["rank"] is None and r["relevant"][0] in unf[i]]
    seg["floor_retains_target"] = [i for i in range(len(rows)) if base_ms[i]["rank"] is not None]
    seg["target_beyond_top20_unfloored"] = [i for i, r in enumerate(rows)
                                            if base_ms[i]["rank"] is None and r["relevant"][0] not in unf[i]]
    seg[f"low_count_le_{lo_cut:g}"] = [i for i in range(len(rows)) if counts[i] <= lo_cut]
    seg[f"high_count_ge_{hi_cut:g}"] = [i for i in range(len(rows)) if counts[i] >= hi_cut]
    return seg


def analyze(raw: Dict[str, Any], *, pr11: Optional[Dict[str, Any]] = None, raw_sha: str = "",
            pr11_sha: str = "", check_corpus: bool = True) -> Dict[str, Any]:
    counts = validate(raw, check_corpus=check_corpus)
    rows, headword_of = prepare(raw)
    R: Dict[str, Any] = {
        "analysis_version": ANALYSIS_VERSION, "seed": SEED, "resamples": RESAMPLES, "primary_limit": LIMIT,
        "app_limit": APP_LIMIT,
        "inputs": {"raw_sha256": raw_sha, "pr11_run3_sha256": pr11_sha, "corpus_sha256": raw["corpus"]["sha256"],
                   "fixture_sha256": raw["fixture_sha256"], "raw_collected_at": raw.get("collected_at"),
                   "raw_workflow_run": raw.get("workflow_run"), "raw_git_sha": raw.get("git_sha")},
        "counts": {**counts, "description": EXPECTED["description"], "cloze": EXPECTED["cloze"],
                   "modes": {m: sum(1 for r in rows if r["mode"] == m) for m in sorted({r["mode"] for r in rows})}},
        "production_floors": production_floors(),
        "embedding_identity": raw["embedding_identity"],
    }
    R["simulation_check"] = check_simulation(rows, headword_of)
    if pr11:
        R["pr11_check"] = check_pr11(rows, pr11)
    R["determinism"] = {"query_vectors_identical_across_two_calls": sum(1 for r in rows if r.get("vector_repeat_identical")),
                        "queries": len(rows)}
    thr = derive_thresholds(rows)
    R["thresholds"] = thr
    R["distribution"] = distribution(rows)
    R["histograms"] = {}
    for mode in sorted({r["mode"] for r in rows}):
        rs = [r for r in rows if r["mode"] == mode]
        R["histograms"][mode] = {
            "relevant": histogram([r["sims"][r["_target_ix"]] for r in rs], -0.1, 0.7, 0.025),
            "nonrelevant": histogram([s for r in rs for i, s in enumerate(r["sims"]) if i != r["_target_ix"]],
                                     -0.1, 0.7, 0.025)}
    R["threshold_curves"] = {m: threshold_curve(rows, thr[m]["tested"], m) for m in thr}
    pr_grid = [round(-0.1 + 0.01 * i, 2) for i in range(71)]
    R["pr_curves"] = {m: threshold_curve(rows, pr_grid, m) for m in thr}

    policies = build_policies(rows, thr)
    for limit, key in ((LIMIT, "primary"), (APP_LIMIT, "app_limit_25"), (10, "limit_10"), (5, "limit_5")):
        lists = {p.key: run_policy(p, rows, headword_of, limit) for p in policies}
        ms = {k: [query_metrics(l, r["relevant"]) for l, r in zip(v, rows)] for k, v in lists.items()}
        seg = segments(rows, ms["A"])
        block: Dict[str, Any] = {"limit": limit, "policies": {}, "segments": {k: len(v) for k, v in seg.items()}}
        for p in policies:
            entry: Dict[str, Any] = {"label": p.label, "family": p.family, "params": p.params, "segments": {}}
            for sname, idx in seg.items():
                a = [ms["A"][i] for i in idx]
                b = [ms[p.key][i] for i in idx]
                e = {"summary": summarize(b)}
                if p.key != "A" and idx:
                    e["vs_A"] = {m: paired([x[m] for x in a], [y[m] for y in b])
                                 for m in (("rr", "ndcg@10", "recall@1", "recall@5", "recall@20", "nonrel", "results",
                                            "nonrel@5", "empty") if sname == "all" else ("rr", "nonrel"))}
                    e["changes"] = change_counts([rows[i] for i in idx], a, b,
                                                 [lists["A"][i] for i in idx], [lists[p.key][i] for i in idx])
                entry["segments"][sname] = e
                if key != "primary":
                    break                                   # secondary limits: all queries only
            block["policies"][p.key] = entry
        if key == "primary":
            block["per_query"] = per_query(rows, lists, ms)
            R["human_review"] = human_review_sample(rows, lists, headword_of, raw)
            R["cross_validation"] = cross_validate(rows, headword_of)
        R[key] = block
    return R


def change_counts(rows, a, b, la, lb) -> Dict[str, int]:
    out = {"improved_rank": 0, "degraded_rank": 0, "target_gained": 0, "target_lost": 0,
           "queries_admitting_new_nonrelevant": 0, "new_nonrelevant_total": 0, "removed_nonrelevant_total": 0,
           "large_count_increase_no_gain": 0, "empty_to_nonempty": 0, "nonempty_to_empty": 0}
    for r, x, y, l1, l2 in zip(rows, a, b, la, lb):
        rel = r["relevant"][0]
        if y["rr"] > x["rr"] + 1e-12:
            out["improved_rank"] += 1
        elif y["rr"] < x["rr"] - 1e-12:
            out["degraded_rank"] += 1
        out["target_gained"] += int(not x["hit"] and y["hit"])
        out["target_lost"] += int(x["hit"] and not y["hit"])
        new_nr = [w for w in l2 if w not in set(l1) and w != rel]
        out["new_nonrelevant_total"] += len(new_nr)
        out["removed_nonrelevant_total"] += len([w for w in l1 if w not in set(l2) and w != rel])
        out["queries_admitting_new_nonrelevant"] += int(bool(new_nr))
        out["large_count_increase_no_gain"] += int(len(l2) - len(l1) >= 10 and y["rr"] <= x["rr"] + 1e-12)
        out["empty_to_nonempty"] += int(not l1 and bool(l2))
        out["nonempty_to_empty"] += int(bool(l1) and not l2)
    return out


def per_query(rows, lists, ms) -> List[Dict[str, Any]]:
    keys = ["A", "B"] + [k for k in lists if k not in ("A", "B")]
    out = []
    for i, r in enumerate(rows):
        out.append({"id": r["id"], "set": r["set"], "mode": r["mode"], "query": r["query"],
                    "relevant": r["relevant"][0], "relevant_sim": round(r["sims"][r["_target_ix"]], 4),
                    "top1_sim": round(max(r["sims"]), 4), "floor": r["floor"],
                    **{k: {"rank": ms[k][i]["rank"], "results": ms[k][i]["results"]} for k in keys}})
    return out


def cross_validate(rows, headword_of, folds: int = 5) -> Dict[str, Any]:
    """Selection bias check for the calibration rule production used ("highest floor keeping >= X% of relevant
    words"): choose the description-mode floor on 4/5 of the queries, measure recall and non-relevant results on
    the held-out 1/5 (deterministic folds). Sentence floor kept at production."""
    rng = random.Random(SEED)
    order = list(range(len(rows)))
    rng.shuffle(order)
    fold_of = {q: i % folds for i, q in enumerate(order)}
    prod = production_floors()
    out = {}
    for keep in (0.95, 0.90):
        held = []
        chosen = []
        for f in range(folds):
            train = [rows[i] for i in range(len(rows)) if fold_of[i] != f and rows[i]["mode"] == "description"]
            tgt = sorted(r["sims"][r["_target_ix"]] for r in train)
            if not tgt:
                chosen.append(prod["description"])
                continue
            k = max(0, min(len(tgt) - 1, int(math.floor((1 - keep) * len(tgt) + 1e-9))))
            floor = math.floor((tgt[k] - 1e-9) * 1000) / 1000
            chosen.append(floor)
            pol = make_floor_policy("cv", "", "", {**prod, "description": floor})
            base = make_floor_policy("A", "", "", prod)
            test = [rows[i] for i in range(len(rows)) if fold_of[i] == f]
            for r, lp, lb in zip(test, run_policy(pol, test, headword_of, LIMIT), run_policy(base, test, headword_of, LIMIT)):
                held.append((query_metrics(lb, r["relevant"]), query_metrics(lp, r["relevant"])))
        out[f"keep_{int(keep * 100)}pct"] = {
            "chosen_floors": chosen,
            "held_out": {"n": len(held), "A": summarize([a for a, _ in held]), "chosen": summarize([b for _, b in held]),
                         "mrr_delta": paired([a["rr"] for a, _ in held], [b["rr"] for _, b in held]),
                         "nonrel_delta": paired([a["nonrel"] for a, _ in held], [b["nonrel"] for _, b in held])}}
    return out


# --------------------------------------------------------------------------- human review sample (no labels)
def human_review_sample(rows, lists, headword_of, raw, per_bucket: int = 40, proposal: str = "C-0.050",
                        adaptive: str = "E-backfill3") -> Dict[str, Any]:
    """A deterministic, blinded sample for human relevance review. Buckets:
       admitted_by_lower   words returned by a single lower floor (`proposal`) but not by production
       admitted_by_adaptive words returned by the adaptive policy (`adaptive`) but not by production
       excluded_by_floor   words above rank 20 without a floor that production drops (incl. judged targets)
       random_production   random words production returns
       random_proposal     random words the proposal returns
    Items are shuffled together and given opaque ids; the key (bucket, config) is kept in a separate file. No
    judgement is made here."""
    rng = random.Random(SEED + 101)
    prop = proposal if proposal in lists else next(k for k in lists if k.startswith("C"))
    ad = adaptive if adaptive in lists else prop
    buckets: Dict[str, List[Tuple[int, str]]] = {"admitted_by_lower": [], "admitted_by_adaptive": [],
                                                 "excluded_by_floor": [], "random_production": [],
                                                 "random_proposal": []}
    for i, r in enumerate(rows):
        a, p, b = lists["A"][i], lists[prop][i], lists["B"][i]
        buckets["admitted_by_lower"] += [(i, w) for w in p if w not in a]
        buckets["admitted_by_adaptive"] += [(i, w) for w in lists[ad][i] if w not in a]
        buckets["excluded_by_floor"] += [(i, w) for w in b if w not in a and w not in p]
        buckets["random_production"] += [(i, w) for w in a]
        buckets["random_proposal"] += [(i, w) for w in p]
    items, key = [], []
    seen = set()
    for name in buckets:
        pool = [x for x in buckets[name] if x not in seen]
        pick = rng.sample(pool, min(per_bucket, len(pool)))
        for i, w in pick:
            seen.add((i, w))
            items.append((i, w, name))
    rng.shuffle(items)
    out_items = []
    for n, (i, w, name) in enumerate(items):
        rid = f"R{n + 1:03d}"
        out_items.append({"item": rid, "query": rows[i]["query"], "word": headword_of[w], "word_id": w})
        key.append({"item": rid, "query_id": rows[i]["id"], "bucket": name,
                    "benchmark_relevant": w == rows[i]["relevant"][0]})
    return {"proposal": prop, "adaptive": ad, "buckets": {k: len(v) for k, v in buckets.items()}, "per_bucket": per_bucket,
            "items": out_items, "key": key}


# --------------------------------------------------------------------------- outputs: tables, charts
KEY_POLICIES = ["A", "B", "C-0.025", "C-0.050", "C-0.100", "D+0.025", "E-backfill1", "E-backfill3", "E-backfill5",
                "E-relative-p50"]


def fmt(x, d=3):
    return "n/a" if x is None else (f"{x:.{d}f}" if isinstance(x, float) else str(x))


def ci(p):
    return f"{p['mean']:+.3f} [{p['ci95'][0]:+.3f}, {p['ci95'][1]:+.3f}]"


def render_tables(R: Dict[str, Any]) -> str:
    L: List[str] = []
    P = R["primary"]["policies"]
    L.append(f"<!-- generated by tools/similarity_floor_study.py analyze {ANALYSIS_VERSION}; do not edit -->")
    L.append("### Primary comparison (limit 20, all 124 queries)\n")
    L.append("| Policy | MRR | R@1 | R@5 | R@10 | R@20 | NDCG@5 | NDCG@10 | NDCG@20 | P@5 | P@10 | P@20 | "
             "results/query | non-relevant/query | non-rel in top 5 | empty | no relevant |")
    L.append("|" + "---|" * 17)
    for k, e in P.items():
        s = e["segments"]["all"]["summary"]
        L.append(f"| {e['label']} | {s['mrr']:.3f} | {s['recall@1']:.3f} | {s['recall@5']:.3f} | {s['recall@10']:.3f} | "
                 f"{s['recall@20']:.3f} | {s['ndcg@5']:.3f} | {s['ndcg@10']:.3f} | {s['ndcg@20']:.3f} | "
                 f"{s['precision@5']:.3f} | {s['precision@10']:.3f} | {s['precision@20']:.3f} | {s['results']:.2f} | "
                 f"{s['nonrel']:.2f} | {s['nonrel@5']:.2f} | {s['empty']:.3f} | {s['queries_no_relevant']} |")
    L.append("\n### Paired differences vs production (limit 20, all queries; bootstrap 95% CI, 10,000 resamples, seed 7)\n")
    L.append("| Policy | ΔMRR | ΔNDCG@10 | ΔR@1 | ΔR@20 | Δnon-relevant/query | Δresults/query | MRR better/same/worse "
             "| targets gained / lost | queries admitting new non-relevant | new non-relevant words | +10 results, no gain |")
    L.append("|" + "---|" * 12)
    for k, e in P.items():
        if k == "A":
            continue
        a = e["segments"]["all"]
        v, c = a["vs_A"], a["changes"]
        L.append(f"| {e['label']} | {ci(v['rr'])} | {ci(v['ndcg@10'])} | {ci(v['recall@1'])} | {ci(v['recall@20'])} | "
                 f"{ci(v['nonrel'])} | {ci(v['results'])} | {v['rr']['wins']}/{v['rr']['ties']}/{v['rr']['losses']} | "
                 f"{c['target_gained']} / {c['target_lost']} | {c['queries_admitting_new_nonrelevant']} | "
                 f"{c['new_nonrelevant_total']} | {c['large_count_increase_no_gain']} |")
    L.append("\n### Key policies by segment (limit 20)\n")
    L.append("Cell: MRR; ΔMRR vs production [95% CI]; non-relevant words per query; share of queries with no result.\n")
    keyp = [k for k in KEY_POLICIES if k in P]
    L.append("| Segment (n) | " + " | ".join(keyp) + " |")
    L.append("|" + "---|" * (len(keyp) + 1))
    for sname, n in R["primary"]["segments"].items():
        cells = []
        for k in keyp:
            e = P[k]["segments"][sname]
            s = e["summary"]
            if not n:
                cells.append("–")
                continue
            d = f" ({ci(e['vs_A']['rr'])})" if "vs_A" in e else ""
            cells.append(f"{s['mrr']:.3f}{d}; {s['nonrel']:.1f}; {s['empty']:.2f}")
        L.append(f"| {sname} ({n}) | " + " | ".join(cells) + " |")
    L.append("\n### Efficiency: judged-relevant words gained per non-relevant word added (limit 20, all queries)\n")
    L.append("| Policy | targets gained | new non-relevant words | targets per 100 new non-relevant | queries with new non-relevant | empty → non-empty |")
    L.append("|---|---|---|---|---|---|")
    for k, e in P.items():
        if k == "A":
            continue
        c = e["segments"]["all"]["changes"]
        eff = 100.0 * c["target_gained"] / c["new_nonrelevant_total"] if c["new_nonrelevant_total"] else None
        L.append(f"| {k} | {c['target_gained']} | {c['new_nonrelevant_total']} | {fmt(eff, 1)} | "
                 f"{c['queries_admitting_new_nonrelevant']} | {c['empty_to_nonempty']} |")
    L.append("\n### By segment (limit 20): MRR, R@20, non-relevant/query, empty rate; ΔMRR vs production [95% CI]\n")
    segs = R["primary"]["segments"]
    show = ["A", "B"] + [k for k in P if k.startswith("C") or k.startswith("D") or k.startswith("E")]
    L.append("| Segment (n) | " + " | ".join(show) + " |")
    L.append("|" + "---|" * (len(show) + 1))
    for sname, n in segs.items():
        cells = []
        for k in show:
            e = P[k]["segments"][sname]
            s = e["summary"]
            if not n:
                cells.append("–")
                continue
            d = f"<br>Δ {ci(e['vs_A']['rr'])}" if "vs_A" in e else ""
            cells.append(f"{s['mrr']:.3f} / {s['recall@20']:.2f} / {s['nonrel']:.1f} / {s['empty']:.2f}{d}")
        L.append(f"| {sname} ({n}) | " + " | ".join(cells) + " |")
    for key in ("app_limit_25", "limit_10", "limit_5"):
        b = R[key]
        L.append(f"\n### Secondary: limit {b['limit']} (all queries)\n")
        L.append("| Policy | MRR | R@1 | R@5 | recall within limit | results/query | non-relevant/query | empty | ΔMRR vs A |")
        L.append("|---|---|---|---|---|---|---|---|---|")
        for k, e in b["policies"].items():
            s = e["segments"]["all"]["summary"]
            d = ci(e["segments"]["all"]["vs_A"]["rr"]) if "vs_A" in e["segments"]["all"] else "–"
            L.append(f"| {k} | {s['mrr']:.3f} | {s['recall@1']:.3f} | {s['recall@5']:.3f} | {s['recall@20']:.3f} | "
                     f"{s['results']:.2f} | {s['nonrel']:.2f} | {s['empty']:.3f} | {d} |")
    L.append("\n### Threshold operating points (semantic stage only, per query mode)\n")
    for mode, curve in R["threshold_curves"].items():
        L.append(f"**{mode}** ({curve[0]['queries']} queries; production floor {R['production_floors'][mode]})\n")
        L.append("| floor | relevant kept (any rank) | relevant removed | relevant in top 20 | non-relevant admitted (all) "
                 "| non-relevant in top 20 | empty top 20 | pair precision | top-20 precision |")
        L.append("|---|---|---|---|---|---|---|---|---|")
        for c in curve:
            mark = " **(production)**" if abs(c["threshold"] - R["production_floors"][mode]) < 1e-9 else ""
            L.append(f"| {c['threshold']:.3f}{mark} | {c['relevant_kept']} | {c['relevant_removed']} | "
                     f"{c['relevant_kept_top20']} | {c['nonrelevant_admitted']} | {c['nonrelevant_admitted_top20']} | "
                     f"{c['empty_top20']} | {fmt(c['pair_precision'], 4)} | {fmt(c['top20_precision'], 4)} |")
        L.append("")
    L.append("### Score distributions (cosine similarity from match_word_embeddings)\n")
    L.append("| Group | queries | relevant p5 / p25 / p50 / p75 / p95 | non-relevant (all words) p50 / p95 / max "
             "| non-relevant in unfloored top 20 p5 / p50 / p95 | top-1 p5 / p50 | within-query AUC | relevant ranked 1 / ≤5 / ≤20 unfloored |")
    L.append("|---|---|---|---|---|---|---|---|")
    for g, d in R["distribution"].items():
        rl, nr, nt, t1, tr = d["relevant"], d["nonrelevant_all"], d["nonrelevant_top20"], d["top1"], d["target_rank_unfloored"]
        L.append(f"| {g} | {d['n_queries']} | {rl[5]:.3f} / {rl[25]:.3f} / {rl[50]:.3f} / {rl[75]:.3f} / {rl[95]:.3f} | "
                 f"{nr[50]:.3f} / {nr[95]:.3f} / {nr[100]:.3f} | {nt[5]:.3f} / {nt[50]:.3f} / {nt[95]:.3f} | "
                 f"{t1[5]:.3f} / {t1[50]:.3f} | {d['within_query_auc_mean']:.3f} | {tr['top1']} / {tr['top5']} / {tr['top20']} |")
    L.append("\n### Derived candidate floors\n")
    L.append("| Mode | relevant n | production | keep 100% | keep 97.5% | keep 95% | keep 90% | keep 80% | grid |")
    L.append("|---|---|---|---|---|---|---|---|---|")
    for m, t in R["thresholds"].items():
        dv = t["derived"]
        L.append(f"| {m} | {t['relevant_n']} | {t['production']} | {dv['keep_100pct']} | {dv['keep_97.5pct']} | "
                 f"{dv['keep_95pct']} | {dv['keep_90pct']} | {dv['keep_80pct']} | {', '.join(f'{x:g}' for x in t['grid'])} |")
    cv = R["cross_validation"]
    L.append("\n### Cross-validated floor selection (description mode, 5 folds, held-out queries)\n")
    L.append("| Rule | floors chosen per fold | held-out MRR A → chosen | ΔMRR [95% CI] | Δnon-relevant/query [95% CI] |")
    L.append("|---|---|---|---|---|")
    for k, v in cv.items():
        h = v["held_out"]
        L.append(f"| {k} | {', '.join(f'{x:g}' for x in v['chosen_floors'])} | {h['A']['mrr']:.3f} → {h['chosen']['mrr']:.3f} | "
                 f"{ci(h['mrr_delta'])} | {ci(h['nonrel_delta'])} |")
    return "\n".join(L) + "\n"


def svg_hist(title, rel, non, floors, width=640, height=260) -> str:
    """Relevant (count) vs non-relevant (share of all non-relevant pairs) histograms with the production floor."""
    n = len(rel)
    pad, w, h = 40, width - 60, height - 70
    rmax = max(1, max(b["count"] for b in rel))
    ntot = max(1, sum(b["count"] for b in non))
    rtot = max(1, sum(b["count"] for b in rel))
    smax = max(max(b["count"] / rtot for b in rel), max(b["count"] / ntot for b in non)) or 1
    bw = w / n
    lo, hi = rel[0]["from"], rel[-1]["to"]
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" font-family="sans-serif" font-size="11">',
           f'<text x="{pad}" y="16" font-size="13">{title}</text>']
    for i, (r, x) in enumerate(zip(rel, non)):
        rh, nh = h * (r["count"] / rtot) / smax, h * (x["count"] / ntot) / smax
        out.append(f'<rect x="{pad + i * bw:.1f}" y="{30 + h - nh:.1f}" width="{bw * 0.9:.1f}" height="{nh:.1f}" fill="#c9c9c9"/>')
        out.append(f'<rect x="{pad + i * bw + bw * 0.25:.1f}" y="{30 + h - rh:.1f}" width="{bw * 0.45:.1f}" height="{rh:.1f}" fill="#2b6cb0"/>')
    for label, f in floors:
        x = pad + (f - lo) / (hi - lo) * w
        out.append(f'<line x1="{x:.1f}" y1="28" x2="{x:.1f}" y2="{30 + h}" stroke="#c53030" stroke-dasharray="4,3"/>')
        out.append(f'<text x="{x + 3:.1f}" y="40" fill="#c53030">{label} {f:g}</text>')
    for t in range(0, 9):
        v = lo + t * (hi - lo) / 8
        x = pad + t * w / 8
        out.append(f'<text x="{x - 10:.1f}" y="{30 + h + 14}">{v:.2f}</text>')
    out.append(f'<text x="{pad}" y="{height - 8}">blue: relevant word (share of queries); grey: non-relevant words '
               f'(share of all non-relevant pairs); x: cosine similarity</text></svg>')
    return "\n".join(out)


def svg_tradeoff(title, points, width=640, height=300) -> str:
    """x: non-relevant results per query, y: recall@20; one point per policy (limit 20)."""
    pad, w, h = 50, width - 80, height - 80
    xmax = max(p[1] for p in points) * 1.05 or 1
    ymin = min(p[2] for p in points) - 0.05
    ymax = min(1.0, max(p[2] for p in points) + 0.05)
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" font-family="sans-serif" font-size="10">',
           f'<text x="{pad}" y="16" font-size="13">{title}</text>',
           f'<line x1="{pad}" y1="{30 + h}" x2="{pad + w}" y2="{30 + h}" stroke="#333"/>',
           f'<line x1="{pad}" y1="30" x2="{pad}" y2="{30 + h}" stroke="#333"/>']
    for k, x, y in points:
        cx, cy = pad + x / xmax * w, 30 + h - (y - ymin) / (ymax - ymin) * h
        col = "#c53030" if k == "A" else ("#2f855a" if k.startswith("E") else "#2b6cb0")
        out.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="4" fill="{col}"/>')
        out.append(f'<text x="{cx + 5:.1f}" y="{cy - 4:.1f}">{k}</text>')
    for t in range(0, 6):
        out.append(f'<text x="{pad + t * w / 5 - 6:.1f}" y="{30 + h + 14}">{xmax * t / 5:.1f}</text>')
        out.append(f'<text x="4" y="{30 + h - t * h / 5 + 3:.1f}">{ymin + (ymax - ymin) * t / 5:.2f}</text>')
    out.append(f'<text x="{pad}" y="{height - 10}">x: non-relevant words returned per query (benchmark judgements); '
               f'y: recall@20; red = production, green = adaptive</text></svg>')
    return "\n".join(out)


def svg_pr(title, curves: Dict[str, List[Dict[str, Any]]], prod: Dict[str, float], width=640, height=300) -> str:
    """Top-20 constrained precision/recall as the floor moves, per mode; production marked."""
    pad, w, h = 50, width - 80, height - 80
    cols = {"description": "#2b6cb0", "sentence": "#dd6b20", "headword": "#2f855a"}
    pts = [c for cs in curves.values() for c in cs if c["top20_precision"] is not None]
    pmax = max(c["top20_precision"] for c in pts) * 1.1 or 1
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" font-family="sans-serif" font-size="10">',
           f'<text x="{pad}" y="16" font-size="13">{title}</text>',
           f'<line x1="{pad}" y1="{30 + h}" x2="{pad + w}" y2="{30 + h}" stroke="#333"/>',
           f'<line x1="{pad}" y1="30" x2="{pad}" y2="{30 + h}" stroke="#333"/>']
    for mode, cs in curves.items():
        line = [(pad + c["top20_recall"] * w, 30 + h - c["top20_precision"] / pmax * h) for c in cs if c["top20_precision"] is not None]
        if line:
            out.append(f'<polyline fill="none" stroke="{cols.get(mode, "#555")}" stroke-width="1.5" points="'
                       + " ".join(f"{x:.1f},{y:.1f}" for x, y in line) + '"/>')
        for c in cs:
            if abs(c["threshold"] - prod[mode]) < 0.005 and c["top20_precision"] is not None:
                x, y = pad + c["top20_recall"] * w, 30 + h - c["top20_precision"] / pmax * h
                out.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="5" fill="none" stroke="#c53030" stroke-width="2"/>')
                out.append(f'<text x="{x + 6:.1f}" y="{y - 6:.1f}" fill="#c53030">{mode} production {prod[mode]:g}</text>')
        out.append(f'<text x="{pad + w - 120}" y="{40 + 12 * list(curves).index(mode)}" fill="{cols.get(mode, "#555")}">{mode}</text>')
    for t in range(0, 6):
        out.append(f'<text x="{pad + t * w / 5 - 6:.1f}" y="{30 + h + 14}">{t / 5:.1f}</text>')
        out.append(f'<text x="4" y="{30 + h - t * h / 5 + 3:.1f}">{pmax * t / 5:.3f}</text>')
    out.append(f'<text x="{pad}" y="{height - 10}">x: share of queries whose relevant word is in the top 20 above the floor; '
               f'y: relevant / (relevant + non-relevant) among those results</text></svg>')
    return "\n".join(out)


def write_outputs(R: Dict[str, Any], out_dir: str) -> List[str]:
    os.makedirs(os.path.join(out_dir, "charts"), exist_ok=True)
    files = {}
    hr = R.pop("human_review")
    files["analysis.json"] = json.dumps(R, indent=1, sort_keys=True) + "\n"
    files["tables.md"] = render_tables(R)
    files["human_review/items.json"] = json.dumps({"instructions": "Blinded: judge each word against its query with "
                                                   "the rubric in docs/ai/SIMILARITY_FLOOR_RECALIBRATION.md. Do not "
                                                   "open unblinding.json until all reviews are recorded.",
                                                   "items": hr["items"]}, indent=1, sort_keys=True) + "\n"
    files["human_review/unblinding.json"] = json.dumps({"proposal": hr["proposal"], "adaptive": hr["adaptive"],
                                                 "buckets_available": hr["buckets"],
                                                 "per_bucket": hr["per_bucket"], "key": hr["key"]},
                                                indent=1, sort_keys=True) + "\n"
    files["human_review/reviews_template.csv"] = "item,reviewer,label,notes\n" + "".join(
        f"{it['item']},,,\n" for it in hr["items"])
    R["human_review"] = {k: v for k, v in hr.items() if k not in ("items", "key")}
    for mode, hh in R["histograms"].items():
        files[f"charts/scores_{mode}.svg"] = svg_hist(
            f"{mode} queries: relevant vs non-relevant similarity", hh["relevant"], hh["nonrelevant"],
            [("production", R["production_floors"][mode])])
    pts = [(k, e["segments"]["all"]["summary"]["nonrel"], e["segments"]["all"]["summary"]["recall@20"])
           for k, e in R["primary"]["policies"].items()]
    files["charts/tradeoff_limit20.svg"] = svg_tradeoff("Recall@20 vs non-relevant results per query (limit 20)", pts)
    files["charts/precision_recall.svg"] = svg_pr("Floor sweep: top-20 precision vs recall (semantic stage)",
                                                  R["pr_curves"], R["production_floors"])
    written = []
    for rel, text in sorted(files.items()):
        p = os.path.join(out_dir, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        written.append(rel)
    manifest = {"analysis_version": ANALYSIS_VERSION, "inputs": R["inputs"],
                "outputs": {rel: hashlib.sha256(files[rel].encode("utf-8")).hexdigest() for rel in sorted(files)}}
    with open(os.path.join(out_dir, "MANIFEST.json"), "w", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(manifest, indent=1, sort_keys=True) + "\n")
    return written + ["MANIFEST.json"]


# --------------------------------------------------------------------------- collect (live, CI only)
async def collect(args, store, meter=None) -> Dict[str, Any]:
    from ai import registry
    from ai.tasks.semantic_search import build_embedding_text, generate_embeddings_for_words, hybrid_search

    corpus = RQE.load_corpus() if getattr(args, "corpus", None) is None else args.corpus
    queries = build_queries(corpus) if getattr(args, "queries", None) is None else args.queries
    ids = [w["id"] for w in corpus]
    ix = {w: i for i, w in enumerate(ids)}
    key, model, version, dims = registry.active_embedding_identity()
    fx = os.path.join(BACKEND, "benchmarks", "retrieval", "description_queries.json")
    R: Dict[str, Any] = {
        "schema": RAW_SCHEMA, "study": "similarity-floor-phase1",
        "collected_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "workflow_run": os.environ.get("GITHUB_RUN_ID"), "git_sha": os.environ.get("GITHUB_SHA"),
        "embedding_identity": {"registry_key": key, "model": model, "version": version, "dims": dims},
        "production_floors": production_floors(),
        "corpus": {"n": len(corpus), "ids": ids, "headwords": [w["headword"] for w in corpus],
                   "sha256": sha256_json(corpus),
                   "passages_sha256": sha256_json([build_embedding_text(w) for w in corpus])},
        "fixture_sha256": sha256_file(fx), "max_calls": args.max_calls, "rpm": args.rpm, "stopped": None,
    }
    own = meter is None
    meter = meter or RQE.Meter(args.max_calls, args.rpm)
    rows: List[Dict[str, Any]] = []
    try:
        store.seed(corpus)
        repo = RQE.ExperimentRepo(store, corpus)
        meter.tag = "embed:passage"
        ing = await generate_embeddings_for_words(repo, corpus, batch_size=32)
        R["ingestion"] = {**ing, "stored_vectors": store.embedding_count(model, version)}
        if ing["successful"] != len(corpus):
            R["stopped"] = "passage embedding incomplete"
            return R
        for qi, q in enumerate(queries):
            row = {"id": q["id"], "set": q["set"], "query": q["query"], "relevant": q["relevant"],
                   "mode": DEDUP.search_mode(q["query"]), "floor": production_floors()[DEDUP.search_mode(q["query"])]}
            hashes, vec = {}, None
            for limit in (LIMIT, APP_LIMIT):
                repo.last_vector = None
                meter.tag = f"embed:query:{limit}"
                res = await hybrid_search(repo, q["query"], limit=limit)
                if meter.capped:
                    break
                row[f"production_{limit}"] = {"ids": [w["id"] for w in res["words"]],
                                              "semantic_available": res["semantic_available"],
                                              "search_types": res["search_types"]}
                if repo.last_vector:
                    vec = repo.last_vector
                    hashes[limit] = sha256_json(vec)
            if meter.capped:
                R["stopped"] = f"hard cap of {meter.max_calls} provider calls reached at query {qi}"
                break
            row["semantic_ok"] = bool(vec) and all(row[f"production_{l}"]["semantic_available"] for l in (LIMIT, APP_LIMIT))
            row["vector_repeat_identical"] = len(hashes) == 2 and hashes[LIMIT] == hashes[APP_LIMIT]
            row["vector_sha256"] = hashes.get(LIMIT)
            if vec:
                hits = store.match("[" + ",".join(str(v) for v in vec) + "]", -1.0, len(corpus) + 10, model, version)
                if len(hits) != len(corpus):
                    raise RuntimeError(f"full-corpus match returned {len(hits)} rows, expected {len(corpus)}")
                sims = [None] * len(corpus)
                for h in hits:
                    sims[ix[h["word_id"]]] = h["similarity"]
                row["sims"] = sims
            _, exact = await repo.list_words(q["query"], None, None, None, 0, EXACT_RECORDED)
            row["exact_ids"] = [w["id"] for w in exact]
            rows.append(row)
    except RQE.CapReached as e:
        R["stopped"] = str(e)
    finally:
        if own:
            meter.restore()
    R["rows"] = rows
    R["calls"] = RQE.summarize_calls(meter.log)
    R["finished_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    return R


# --------------------------------------------------------------------------- CLI
def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    ap = argparse.ArgumentParser(prog="similarity_floor_study.py")
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("collect", help="LIVE (CI only): record raw scores")
    c.add_argument("--dsn", default=os.environ.get("VOCABIST_PG_TEST_DSN", ""))
    c.add_argument("--out", required=True)
    c.add_argument("--max-calls", type=int, default=int(os.environ.get("MAX_CALLS", "300")))
    c.add_argument("--rpm", type=float, default=float(os.environ.get("RPM", "36")))
    a = sub.add_parser("analyze", help="OFFLINE: validate the raw file and derive every reported number")
    a.add_argument("raw")
    a.add_argument("--pr11", help="PR #11 run 3 results (cross-check)")
    a.add_argument("--out", required=True)
    a.add_argument("--check", action="store_true", help="fail if the outputs differ from the files in --out")
    args = ap.parse_args(argv)
    if args.cmd == "collect":
        if not os.environ.get("NVIDIA_API_KEY"):
            print("NVIDIA_API_KEY is not set: collection cannot run", file=sys.stderr)
            return 2
        store = RQE.PgStore(args.dsn)
        with tempfile.TemporaryDirectory(prefix="vocabist-sfs-") as d:
            RQE.isolate_ai_state(d)
            R = asyncio.run(collect(args, store))
        os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
        with open(args.out, "w", encoding="utf-8") as f:
            json.dump(R, f, sort_keys=True)
        print(json.dumps({k: R.get(k) for k in ("collected_at", "stopped", "ingestion")}, default=str))
        print(f"rows={len(R['rows'])} calls={R['calls']['total']}")
        return 0 if not R.get("stopped") else 1
    try:
        raw = load_raw(args.raw)
        pr11 = load_raw(args.pr11) if args.pr11 else None
        R = analyze(raw, pr11=pr11, raw_sha=sha256_file(args.raw), pr11_sha=sha256_file(args.pr11) if args.pr11 else "")
    except Invalid as e:
        print(f"INVALID: {e}", file=sys.stderr)
        return 3
    if args.check:
        with tempfile.TemporaryDirectory() as d:
            write_outputs(R, d)
            diffs = []
            for root, _, fs in os.walk(d):
                for f in fs:
                    rel = os.path.relpath(os.path.join(root, f), d)
                    mine = open(os.path.join(root, f), encoding="utf-8").read()
                    p = os.path.join(args.out, rel)
                    if not os.path.isfile(p) or open(p, encoding="utf-8").read() != mine:
                        diffs.append(rel)
        if diffs:
            print("outputs differ from the committed files: " + ", ".join(sorted(diffs)), file=sys.stderr)
            return 4
        print("committed outputs reproduced exactly")
        return 0
    written = write_outputs(R, args.out)
    print("wrote " + ", ".join(written))
    return 0


if __name__ == "__main__":
    sys.exit(main())
