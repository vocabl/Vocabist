"""Backfill-3 full-index experiment: production similarity floors (A) vs Backfill-3 (B).

docs/ai/BACKFILL3_FULL_INDEX_EXPERIMENT.md. Backfill-3 is the policy of the Similarity Floor Study (PR #12,
tools/similarity_floor_study.make_backfill_policy, unchanged): keep the production floors (headword 0.30,
description 0.25, sentence 0.14); when fewer than 3 semantic results pass the floor, return the top 3 by cosine
similarity instead. Exact/prefix/text matches and the merge are the production ones.

  collect   LIVE, bounded, CI only (.github/workflows/backfill3-collect.yml). The complete corpus available in the
            repository (curated words + phrase/expression entries) is embedded by the production ingestion function
            into a throwaway local PostgreSQL + pgvector. For each query of benchmarks/backfill3/queries.json it
            records: the production hybrid_search result (limit 20 and 25) with wall-clock timings, the query's
            cosine similarity to every corpus word from public.match_word_embeddings, the exact-stage ids, and the
            time of the extra no-floor RPC Backfill-3 would add (limit 3). Embedding calls only; no production system,
            no customer data. CI NVIDIA key, hard call cap.

  analyze   OFFLINE. No credentials, network or database. Validates the raw file, checks that the simulated
            pipeline reproduces the recorded production results exactly, and evaluates A and B.

Nothing here is imported by the application; production search is unchanged.
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import math
import os
import statistics
import sys
import tempfile
import time
from typing import Any, Dict, List, Optional

BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BACKEND)
sys.path.insert(0, os.path.join(BACKEND, "tools"))

import retrieval_quality_experiment as RQE  # noqa: E402
import similarity_floor_study as S  # noqa: E402

VERSION = "1.0.0"
RAW_SCHEMA = 1
QUERIES = os.path.join(BACKEND, "benchmarks", "backfill3", "queries.json")
LIMIT, APP_LIMIT = 20, 25


class Invalid(Exception):
    pass


# --------------------------------------------------------------------------- corpus and queries
def load_full_corpus() -> List[Dict[str, Any]]:
    """Every vocabulary entry committed in the repository: the curated words (RQE.load_corpus, 271) plus the
    phrase/expression entries of content_batches.EXPRESSIONS_P7 not already present. Production publishes about 767
    words; the other ~470 exist only in the production database, which this experiment does not read."""
    import content_batches as cb
    from vocab_schema import normalize_headword
    out = RQE.load_corpus()
    keys = {w["canonical_key"] for w in out}
    for w in cb.EXPRESSIONS_P7:
        k = normalize_headword(w.get("headword"))
        if not k or k in keys or not w.get("simple_definition"):
            continue
        keys.add(k)
        d = json.loads(json.dumps(w))
        d.update(id=k.replace(" ", "-"), canonical_key=k, status="PUBLISHED")
        out.append(d)
    return out


def load_queries(corpus, path: str = QUERIES) -> List[Dict[str, Any]]:
    """The fresh query set, validated: known targets, no leak of the target's headword or definition content
    words (function words listed in the file allowed), unique ids, and no target split across dev and test."""
    doc = json.load(open(path, encoding="utf-8"))
    allowed = set(doc.get("function_words_allowed") or [])
    by_id = {w["id"]: w for w in corpus}
    ids, split_of = set(), {}
    out = []
    for q in doc["queries"]:
        if q["id"] in ids:
            raise Invalid(f"duplicate query id {q['id']}")
        ids.add(q["id"])
        if q["target"] not in by_id or q["relevant"] != [q["target"]]:
            raise Invalid(f"{q['id']}: target {q['target']} is not exactly one corpus word")
        leaks = [x for x in RQE.definition_leaks(q["query"], by_id[q["target"]]) if x not in allowed]
        if leaks:
            raise Invalid(f"{q['id']}: repeats {leaks} from the target's headword/definition")
        if split_of.setdefault(q["group"], q["split"]) != q["split"]:
            raise Invalid(f"group {q['group']} appears in more than one split")
        out.append({**q, "set": q["split"]})
    return out


# --------------------------------------------------------------------------- collect (live)
async def collect(args, store, meter=None) -> Dict[str, Any]:
    from ai import registry
    from ai.tasks.semantic_search import build_embedding_text, generate_embeddings_for_words, hybrid_search
    corpus = load_full_corpus() if getattr(args, "corpus", None) is None else args.corpus
    queries = load_queries(corpus) if getattr(args, "queries", None) is None else args.queries
    ids = [w["id"] for w in corpus]
    ix = {w: i for i, w in enumerate(ids)}
    key, model, version, dims = registry.active_embedding_identity()
    R: Dict[str, Any] = {
        "schema": RAW_SCHEMA, "study": "backfill3-full-index",
        "collected_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "workflow_run": os.environ.get("GITHUB_RUN_ID"), "git_sha": os.environ.get("GITHUB_SHA"),
        "embedding_identity": {"registry_key": key, "model": model, "version": version, "dims": dims},
        "production_floors": S.production_floors(),
        "corpus": {"n": len(corpus), "ids": ids, "headwords": [w["headword"] for w in corpus],
                   "sha256": S.sha256_json(corpus),
                   "passages_sha256": S.sha256_json([build_embedding_text(w) for w in corpus])},
        "queries_sha256": S.sha256_file(QUERIES), "max_calls": args.max_calls, "rpm": args.rpm, "stopped": None,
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
            mode = S.DEDUP.search_mode(q["query"])
            row = {"id": q["id"], "set": q["split"], "split": q["split"], "style": q["style"], "group": q["group"],
                   "query": q["query"], "relevant": q["relevant"], "mode": mode,
                   "floor": S.production_floors()[mode]}
            vec = None
            for limit in (LIMIT, APP_LIMIT):
                repo.timings, repo.last_vector = {}, None
                meter.tag = f"embed:query:{limit}"
                n0, paced = len(meter.log), meter.paced_ms
                t0 = time.monotonic()
                res = await hybrid_search(repo, q["query"], limit=limit)
                total = (time.monotonic() - t0) * 1000 - (meter.paced_ms - paced)
                if meter.capped:
                    break
                emb = [e for e in meter.log[n0:] if e["tag"] == f"embed:query:{limit}"]
                row[f"production_{limit}"] = {"ids": [w["id"] for w in res["words"]],
                                              "semantic_available": res["semantic_available"]}
                row[f"ms_{limit}"] = {"total": round(total, 2), "embed": round(sum(e.get("ms") or 0 for e in emb), 2),
                                      "rpc": round(repo.timings.get("rpc_ms", 0.0), 3),
                                      "exact": round(repo.timings.get("exact_ms", 0.0), 3)}
                if repo.last_vector:
                    vec = repo.last_vector
            if meter.capped:
                R["stopped"] = f"hard cap of {meter.max_calls} provider calls reached at query {qi}"
                break
            row["semantic_ok"] = bool(vec) and all(row[f"production_{l}"]["semantic_available"]
                                                   for l in (LIMIT, APP_LIMIT))
            if vec:
                vs = "[" + ",".join(str(v) for v in vec) + "]"
                t1 = time.monotonic()
                store.match(vs, -1.0, 3, model, version)            # the extra call Backfill-3 would make
                row["ms_backfill_rpc"] = round((time.monotonic() - t1) * 1000, 3)
                hits = store.match(vs, -1.0, len(corpus) + 10, model, version)
                if len(hits) != len(corpus):
                    raise RuntimeError(f"full-corpus match returned {len(hits)} rows, expected {len(corpus)}")
                sims = [None] * len(corpus)
                for h in hits:
                    sims[ix[h["word_id"]]] = h["similarity"]
                row["sims"] = sims
            _, exact = await repo.list_words(q["query"], None, None, None, 0, 50)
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


# --------------------------------------------------------------------------- validate + analyze (offline)
def validate(raw: Dict[str, Any], *, check_inputs: bool = True) -> None:
    problems = []
    for k in ("schema", "corpus", "rows", "production_floors", "embedding_identity", "queries_sha256"):
        if k not in raw:
            raise Invalid(f"raw file has no '{k}'")
    ids = raw["corpus"]["ids"]
    if len(ids) != len(set(ids)) or len(raw["corpus"]["headwords"]) != len(ids):
        problems.append("corpus ids are duplicated or headwords missing")
    ident = raw["embedding_identity"]
    if (ident.get("model"), ident.get("version"), ident.get("dims")) != S.PROD_IDENTITY + (2048,):
        problems.append(f"embedding identity {ident} is not the production identity")
    if raw["production_floors"] != S.production_floors():
        problems.append("recorded floors differ from ai/dedup.py")
    if raw.get("stopped"):
        problems.append(f"collection stopped early: {raw['stopped']}")
    qids = [r["id"] for r in raw["rows"]]
    if len(qids) != len(set(qids)):
        problems.append("duplicate query rows")
    idset = set(ids)
    for r in raw["rows"]:
        s = r.get("sims")
        if not isinstance(s, list) or len(s) != len(ids) or any(
                not isinstance(x, (int, float)) or isinstance(x, bool) or not math.isfinite(x) for x in s):
            problems.append(f"{r['id']}: similarity vector incomplete or non-finite")
        if len(r.get("relevant") or []) != 1 or r["relevant"][0] not in idset:
            problems.append(f"{r['id']}: relevant is not exactly one corpus word")
        if not r.get("semantic_ok"):
            problems.append(f"{r['id']}: the semantic stage did not run")
        if r.get("mode") != S.DEDUP.search_mode(r.get("query", "")) or r.get("floor") != S.production_floors()[r["mode"]]:
            problems.append(f"{r['id']}: mode/floor inconsistent with production")
    if check_inputs:
        corpus = load_full_corpus()
        if [w["id"] for w in corpus] != ids or S.sha256_json(corpus) != raw["corpus"]["sha256"]:
            problems.append("corpus changed since the collection")
        if S.sha256_file(QUERIES) != raw["queries_sha256"]:
            problems.append("queries.json changed since the collection")
        want = [(q["id"], q["query"], q["relevant"], q["split"]) for q in load_queries(corpus)]
        if [(r["id"], r["query"], r["relevant"], r["split"]) for r in raw["rows"]] != want:
            problems.append("rows differ from queries.json")
    if problems:
        raise Invalid("; ".join(problems[:15]))


def lat(xs) -> Dict[str, Any]:
    v = sorted(x for x in xs if x is not None)
    if not v:
        return {"n": 0}
    q = lambda p: round(v[min(len(v) - 1, max(0, math.ceil(p * len(v)) - 1))], 2)
    return {"n": len(v), "p50": q(0.5), "p95": q(0.95), "max": round(v[-1], 2), "mean": round(statistics.mean(v), 2)}


METRICS = ("rr", "recall@1", "recall@5", "recall@10", "recall@20", "ndcg@10", "results", "nonrel", "empty")


def analyze(raw: Dict[str, Any], *, raw_sha: str = "", check_inputs: bool = True) -> Dict[str, Any]:
    validate(raw, check_inputs=check_inputs)
    rows, hw = S.prepare(raw)
    sim = S.check_simulation(rows, hw)
    prod = S.production_floors()
    A = S.make_floor_policy("A", "A: production floors", "production", dict(prod))
    B = S.make_backfill_policy("B", "B: Backfill-3", dict(prod), 3)
    out: Dict[str, Any] = {"version": VERSION, "seed": S.SEED, "resamples": S.RESAMPLES,
                           "inputs": {"raw_sha256": raw_sha, "corpus_sha256": raw["corpus"]["sha256"],
                                      "queries_sha256": raw["queries_sha256"], "workflow_run": raw.get("workflow_run"),
                                      "git_sha": raw.get("git_sha"), "collected_at": raw.get("collected_at")},
                           "corpus_words": raw["corpus"]["n"], "queries": len(rows), "simulation_check": sim,
                           "production_floors": prod}
    for limit in (LIMIT, APP_LIMIT):
        la, lb = S.run_policy(A, rows, hw, limit), S.run_policy(B, rows, hw, limit)
        ma = [S.query_metrics(l, r["relevant"]) for l, r in zip(la, rows)]
        mb = [S.query_metrics(l, r["relevant"]) for l, r in zip(lb, rows)]
        segs: Dict[str, List[int]] = {"all": list(range(len(rows)))}
        for split in ("dev", "test"):
            segs[f"split:{split}"] = [i for i, r in enumerate(rows) if r["split"] == split]
            for mode in ("headword", "description", "sentence"):
                segs[f"{split}:mode:{mode}"] = [i for i, r in enumerate(rows) if r["split"] == split and r["mode"] == mode]
        for mode in ("headword", "description", "sentence"):
            segs[f"mode:{mode}"] = [i for i, r in enumerate(rows) if r["mode"] == mode]
        segs["test:backfill_fires"] = [i for i, r in enumerate(rows)
                                       if r["split"] == "test" and len(S.semantic_stage(r["sims"], r["_ids"], r["floor"], limit)) < 3]
        block = {}
        for name, idx in segs.items():
            a, b = [ma[i] for i in idx], [mb[i] for i in idx]
            e = {"n": len(idx), "A": S.summarize(a), "B": S.summarize(b)}
            if idx:
                e["B-A"] = {m: S.paired([x[m] for x in a], [y[m] for y in b]) for m in METRICS}
                e["changes"] = S.change_counts([rows[i] for i in idx], a, b, [la[i] for i in idx], [lb[i] for i in idx])
            block[name] = e
        out[f"limit_{limit}"] = block
        if limit == LIMIT:
            out["per_query"] = [{"id": r["id"], "split": r["split"], "mode": r["mode"], "style": r["style"],
                                 "query": r["query"], "target": r["relevant"][0],
                                 "target_sim": round(r["sims"][r["_target_ix"]], 4), "floor": r["floor"],
                                 "A_rank": x["rank"], "A_results": x["results"],
                                 "B_rank": y["rank"], "B_results": y["results"]}
                                for r, x, y in zip(rows, ma, mb)]
    t = [r["ms_20"] for r in raw["rows"]]
    fires = [len(S.semantic_stage(r["sims"], r["_ids"], r["floor"], LIMIT)) < 3 for r in rows]
    a_tot = [x["total"] for x in t]
    b_tot = [x["total"] + (r["ms_backfill_rpc"] if f else 0.0) for x, r, f in zip(t, raw["rows"], fires)]
    out["latency_ms"] = {"A_end_to_end": lat(a_tot), "B_end_to_end_estimated": lat(b_tot),
                         "query_embedding": lat(x["embed"] for x in t), "rpc": lat(x["rpc"] for x in t),
                         "exact_stage": lat(x["exact"] for x in t),
                         "backfill_extra_rpc_when_fired": lat(r["ms_backfill_rpc"] for r, f in zip(raw["rows"], fires) if f),
                         "backfill_fires": sum(fires)}
    out["calls"] = {k: {"calls": v["calls"], "ok": v["ok"], "errors": v["errors"], "total_tokens": v["total_tokens"]}
                    for k, v in (raw.get("calls") or {}).get("by_tag", {}).items()}
    return out


def ci(p):
    return f"{p['mean']:+.3f} [{p['ci95'][0]:+.3f}, {p['ci95'][1]:+.3f}]"


def render(R: Dict[str, Any]) -> str:
    L = [f"<!-- generated by tools/backfill3_experiment.py analyze {VERSION}; do not edit -->",
         f"corpus words: {R['corpus_words']}; queries: {R['queries']}; simulation check: {json.dumps(R['simulation_check'])}", ""]
    for limit in (LIMIT, APP_LIMIT):
        L += [f"### limit {limit}", "",
              "| Segment | n | MRR A → B | ΔMRR [95% CI] | R@1 A/B | R@5 A/B | R@10 A/B | R@20 A/B | NDCG@10 A/B | empty A/B | results/query A/B | unjudged/query A/B | Δunjudged/query [95% CI] | targets gained / lost | rank better / same / worse |",
              "|" + "---|" * 15]
        for name, e in R[f"limit_{limit}"].items():
            if not e["n"]:
                continue
            a, b = e["A"], e["B"]
            d, c = e["B-A"], e["changes"]
            L.append(f"| {name} | {e['n']} | {a['mrr']:.3f} → {b['mrr']:.3f} | {ci(d['rr'])} | {a['recall@1']:.3f}/{b['recall@1']:.3f} | "
                     f"{a['recall@5']:.3f}/{b['recall@5']:.3f} | {a['recall@10']:.3f}/{b['recall@10']:.3f} | "
                     f"{a['recall@20']:.3f}/{b['recall@20']:.3f} | {a['ndcg@10']:.3f}/{b['ndcg@10']:.3f} | "
                     f"{a['empty']:.3f}/{b['empty']:.3f} | {a['results']:.2f}/{b['results']:.2f} | "
                     f"{a['nonrel']:.2f}/{b['nonrel']:.2f} | {ci(d['nonrel'])} | {c['target_gained']} / {c['target_lost']} | "
                     f"{d['rr']['wins']}/{d['rr']['ties']}/{d['rr']['losses']} |")
        L.append("")
    L += ["### latency (ms, local PostgreSQL on the CI runner; B estimated as A + the extra no-floor RPC when it fires)", "",
          "| Measure | n | p50 | p95 | max |", "|---|---|---|---|---|"]
    for k, v in R["latency_ms"].items():
        if isinstance(v, dict) and v.get("n"):
            L.append(f"| {k} | {v['n']} | {v['p50']} | {v['p95']} | {v['max']} |")
    L.append(f"\nBackfill fires (fewer than 3 semantic results above the floor) in {R['latency_ms']['backfill_fires']} "
             f"of {R['queries']} queries.")
    return "\n".join(L) + "\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="backfill3_experiment.py")
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("collect")
    c.add_argument("--dsn", default=os.environ.get("VOCABIST_PG_TEST_DSN", ""))
    c.add_argument("--out", required=True)
    c.add_argument("--max-calls", type=int, default=int(os.environ.get("MAX_CALLS", "560")))
    c.add_argument("--rpm", type=float, default=float(os.environ.get("RPM", "36")))
    a = sub.add_parser("analyze")
    a.add_argument("raw")
    a.add_argument("--out", required=True)
    a.add_argument("--check", action="store_true")
    args = ap.parse_args(argv)
    if args.cmd == "collect":
        if not os.environ.get("NVIDIA_API_KEY"):
            print("NVIDIA_API_KEY is not set: collection cannot run", file=sys.stderr)
            return 2
        store = RQE.PgStore(args.dsn)
        with tempfile.TemporaryDirectory(prefix="vocabist-bf3-") as d:
            RQE.isolate_ai_state(d)
            R = asyncio.run(collect(args, store))
        os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
        with open(args.out, "w", encoding="utf-8") as f:
            json.dump(R, f, sort_keys=True)
        print(json.dumps({k: R.get(k) for k in ("collected_at", "stopped", "ingestion")}, default=str))
        print(f"rows={len(R['rows'])} calls={R['calls']['total']}")
        return 0 if not R.get("stopped") else 1
    try:
        raw = json.load(open(args.raw, encoding="utf-8"))
        R = analyze(raw, raw_sha=S.sha256_file(args.raw))
    except (Invalid, S.Invalid, OSError, ValueError) as e:
        print(f"INVALID: {e}", file=sys.stderr)
        return 3
    files = {"analysis.json": json.dumps(R, indent=1, sort_keys=True) + "\n", "tables.md": render(R)}
    if args.check:
        diff = [k for k, v in files.items() if not os.path.isfile(os.path.join(args.out, k))
                or open(os.path.join(args.out, k), encoding="utf-8").read() != v]
        if diff:
            print("outputs differ: " + ", ".join(diff), file=sys.stderr)
            return 4
        print("committed outputs reproduced exactly")
        return 0
    os.makedirs(args.out, exist_ok=True)
    for k, v in files.items():
        with open(os.path.join(args.out, k), "w", encoding="utf-8", newline="\n") as f:
            f.write(v)
    print("wrote " + ", ".join(files))
    return 0


if __name__ == "__main__":
    sys.exit(main())
