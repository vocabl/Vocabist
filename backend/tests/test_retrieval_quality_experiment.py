"""Mocked tests for tools/retrieval_quality_experiment.py (docs/ai/RETRIEVAL_QUALITY_EXPERIMENT.md).

A fake NVIDIA HTTP layer (deterministic bag-of-words embeddings, word-overlap reranker) behind the real gateway,
ingestion function, hybrid_search and rerank prototype; the in-memory store implements the contract of
public.match_word_embeddings. Not a live result: no network, no credentials, no database."""
import argparse
import asyncio
import importlib
import json
import math
import os
import sys
import zlib

BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BACKEND)
sys.path.insert(0, os.path.join(BACKEND, "tools"))

import pytest  # noqa: E402

import retrieval_quality_experiment as T  # noqa: E402
from ai import budget, health, state_backend, state_store  # noqa: E402
from ai.providers import nvidia  # noqa: E402
from answer_leak import mention, tokens  # noqa: E402

FAKE_KEY = "test-key-not-real-" + "0" * 8
SAMPLE = ["airport", "bank", "coffee", "bus", "week", "luggage", "journey", "weather", "water", "breakfast", "shop",
          "computer", "tired", "polite"]


@pytest.fixture(autouse=True)
def clean(tmp_path, monkeypatch):
    for v in ("AI_STATE_BACKEND", "RENDER", "K_SERVICE", "AI_MONITOR_SCHEDULER"):
        monkeypatch.delenv(v, raising=False)
    monkeypatch.setenv("NVIDIA_API_KEY", FAKE_KEY)
    T.isolate_ai_state(str(tmp_path / "state"))
    health.reset_shared_cache()
    monkeypatch.setattr(importlib.import_module("ai.gateway"), "RETRY_BACKOFF_S", 0.0)
    yield
    state_store.configure()
    state_backend.reset()
    budget.reset()


# --------------------------------------------------------------------------- corpus and query sets
def test_corpus_is_the_curated_library():
    c = T.load_corpus()
    assert len(c) == 271
    assert len({w["id"] for w in c}) == 271 and len({w["canonical_key"] for w in c}) == 271
    assert all(w["status"] == "PUBLISHED" and w.get("simple_definition") for w in c)


@pytest.mark.parametrize("text,hw,want", [
    ("I booked a room for Friday.", "book", "I ___ a room for Friday."),
    ("She was running late.", "run", "She was ___ late."),
    ("Airports are busy. The airport is new.", "airport", "___ are busy. The ___ is new."),
    ("Nothing here.", "airport", None),
    ("What is your address?", "address", "What is your ___?"),
])
def test_blank_headword(text, hw, want):
    assert T.blank_headword(text, hw) == want


def test_cloze_queries_are_deterministic_and_leak_free():
    c = T.load_corpus()
    a, b = T.cloze_queries(c, 60), T.cloze_queries(c, 60)
    assert [q["id"] for q in a["queries"]] == [q["id"] for q in b["queries"]] and len(a["queries"]) == 60
    by = {w["id"]: w for w in c}
    for q in a["queries"]:
        w = by[q["relevant"][0]]
        assert "___" in q["query"] and mention(q["query"], w["headword"]) is None
        assert len(tokens(q["query"])) >= 4
        assert q["query"] != w["example"]                       # the embedded passage contains `example`, not this


def test_description_fixture_is_valid_and_leak_free():
    c = T.load_corpus()
    qs = T.description_queries(c)
    assert len(qs) == 64 and len({q["id"] for q in qs}) == 64
    assert all(len(q["relevant"]) == 1 for q in qs)
    assert len({q["relevant"][0] for q in qs}) == 64
    by = {w["id"]: w for w in c}
    for q in qs:
        assert T.definition_leaks(q["query"], by[q["relevant"][0]]) == []


def test_definition_leaks_are_detected(tmp_path):
    c = T.load_corpus()
    w = next(x for x in c if x["canonical_key"] == "airport")
    assert T.definition_leaks("planes arrive here", w) == ["arrive", "planes"]
    assert T.definition_leaks("the airport", w) == ["<headword>"]
    bad = tmp_path / "q.json"
    bad.write_text(json.dumps({"queries": [{"id": "x", "query": "where planes leave", "relevant": ["airport"]}]}))
    with pytest.raises(ValueError):
        T.description_queries(c, str(bad))


# --------------------------------------------------------------------------- metrics
def test_query_metrics():
    m = T.query_metrics(["a", "b", "c", "d"], ["a"])
    assert m["rank"] == 0 and m["rr"] == 1 and m["recall@1"] == 1 and m["ndcg@10"] == 1 and m["precision@5"] == 0.2
    m = T.query_metrics(["x", "y", "a"], ["a"])
    assert m["rank"] == 2 and m["recall@1"] == 0 and m["recall@5"] == 1 and math.isclose(m["rr"], 1 / 3)
    assert math.isclose(m["ndcg@5"], 1 / math.log2(4)) and m["precision@1"] == 0
    m = T.query_metrics(["x"] * 20, ["a"])
    assert m["rank"] is None and m["rr"] == 0 and m["recall@20"] == 0 and m["ndcg@10"] == 0
    m = T.query_metrics([], ["a"])
    assert m["rank"] is None and m["recall@10"] == 0
    m = T.query_metrics([str(i) for i in range(12)] + ["a"], ["a"])
    assert m["recall@10"] == 0 and m["recall@20"] == 1 and math.isclose(m["rr"], 1 / 13)


def test_paired_delta_and_aggregate():
    same = T.paired_delta([0.5, 1, 0], [0.5, 1, 0])
    assert same["mean"] == 0 and same["ties"] == 3 and same["ci95"] == [0, 0]
    up = T.paired_delta([0, 0, 0, 0], [1, 1, 1, 0.5])
    assert up["mean"] == 0.875 and up["wins"] == 4 and up["ci95"][0] > 0 and up["p_not_better"] == 0
    rows = [T.query_metrics(["a"], ["a"]), T.query_metrics(["b"], ["a"])]
    agg = T.aggregate(rows)
    assert agg["n"] == 2 and agg["mrr"]["mean"] == 0.5 and 0 <= agg["mrr"]["ci95"][0] <= agg["mrr"]["ci95"][1] <= 1
    assert T.aggregate([]) == {"n": 0} and T.paired_delta([], []) == {"n": 0}


def test_latency_stats():
    s = T.latency_stats([10, 20, 30, 40, None])
    assert s == {"n": 4, "p50": 20.0, "p90": 40.0, "p95": 40.0, "max": 40.0, "mean": 25.0}
    assert T.latency_stats([]) == {"n": 0}


# --------------------------------------------------------------------------- isolation
@pytest.mark.parametrize("dsn", ["postgresql://u@db.example.com:5432/x", "postgresql://u@10.0.0.5/x",
                                 "mysql://u@localhost/x", "", "postgresql://u@localhost.evil.com/x"])
def test_refuses_non_local_databases(dsn):
    with pytest.raises(T.Refused):
        T.check_local_dsn(dsn)


def test_accepts_local_database():
    assert T.check_local_dsn("postgresql://vocabist@localhost:5432/vocabist_test")
    assert T.check_local_dsn("postgresql://vocabist@127.0.0.1/vocabist_test")


def test_refuses_production_hosts(monkeypatch, tmp_path):
    monkeypatch.setenv("RENDER", "true")
    with pytest.raises(T.Refused):
        T.isolate_ai_state(str(tmp_path / "s2"))
    monkeypatch.delenv("RENDER")
    monkeypatch.setenv("AI_STATE_BACKEND", "database")
    with pytest.raises(T.Refused):
        T.isolate_ai_state(str(tmp_path / "s3"))


def test_main_needs_the_key(monkeypatch, tmp_path):
    monkeypatch.delenv("NVIDIA_API_KEY")
    assert T.main(["--dsn", "postgresql://u@localhost/x_test", "--out", str(tmp_path / "r.json")]) == 2


# --------------------------------------------------------------------------- end to end against a fake provider
def bow(text):
    v = [0.0] * 2048
    v[0] = 10.0                                       # shared component: every similarity clears the floors
    for t in tokens(text):
        v[1 + zlib.crc32(t.encode()) % 2047] += 1.0
    return v


class FakeNvidia:
    def __init__(self, broken=None):
        self.calls, self.broken = [], broken or {}

    async def __call__(self, provider_self, url, payload, timeout):
        self.calls.append(url)
        if url.endswith("/embeddings"):
            assert payload["model"] == T.EMBED_MODEL_ID
            return {"data": [{"embedding": bow(x)} for x in payload["input"]],
                    "usage": {"prompt_tokens": 7 * len(payload["input"]), "total_tokens": 7 * len(payload["input"])}}
        assert "/reranking" in url
        q = payload["query"]["text"]
        how = self.broken.get((payload["model"], q))
        if how == "malformed":
            return {"rankings": [{"index": 99, "logit": 1.0}]}
        if how == "500":
            nvidia._raise_for_status(500, "boom", {})
        if how == "slow":
            await asyncio.sleep(2.0)
        qt = set(tokens(q))
        scores = [len(qt & set(tokens(p["text"]))) for p in payload["passages"]]
        return {"rankings": [{"index": i, "logit": float(s)} for i, s in enumerate(scores)]}


def install(monkeypatch, fake):
    async def post(provider_self, url, payload, timeout):
        return await fake(provider_self, url, payload, timeout)
    monkeypatch.setattr(nvidia.NvidiaProvider, "_post_url", post)


def make_args(tmp_path, corpus, **kw):
    fx = json.load(open(T.FIXTURE))
    keys = {w["canonical_key"] for w in corpus}
    path = tmp_path / "fixture.json"
    path.write_text(json.dumps({"queries": [q for q in fx["queries"] if q["relevant"][0] in keys]}))
    a = dict(corpus=corpus, fixture=str(path), cloze_queries=3, max_queries=0, repeat=2, passage_batch=32,
             rerank_timeout=5.0, max_calls=200, rpm=0, floorless=False)
    a.update(kw)
    return argparse.Namespace(**a)


def subset():
    return [w for w in T.load_corpus() if w["canonical_key"] in SAMPLE]


def test_end_to_end_mocked(monkeypatch, tmp_path):
    corpus = subset()
    fake = FakeNvidia()
    install(monkeypatch, fake)
    args = make_args(tmp_path, corpus)
    meter = T.Meter(args.max_calls, 0)
    try:
        R = asyncio.run(T.run(args, store=T.MemoryStore(), meter=meter))
    finally:
        meter.restore()
    nq = R["query_sets"]["description"] + R["query_sets"]["cloze"]
    assert R["stopped"] is None and len(R["rows"]) == nq and nq >= 10
    assert R["ingestion"]["successful"] == len(corpus) and R["ingestion"]["stored_vectors"] == len(corpus)
    for row in R["rows"]:
        a = row["A"]
        assert a["semantic_available"] and len(a["ids"]) == len(corpus)          # every word clears the fake floor
        for cfg in ("B", "C"):
            assert sorted(row[cfg]["ids"]) == sorted(a["ids"])                  # same candidates, reordered
            assert row[cfg]["reranked"] and row[cfg]["error"] is None
            assert row[cfg]["ms_end_to_end"] >= a["ms_total"]
    # one passage batch, one query embedding per query, one call per reranker per query, the repeat pass
    calls = R["calls"]["by_tag"]
    assert calls["embed:passage"]["calls"] == 1 and calls["embed:query"]["calls"] == nq
    assert calls["rerank:B"]["calls"] == nq and calls["rerank:C"]["calls"] == nq
    assert calls["repeat:B"]["calls"] == 2 and calls["repeat:C"]["calls"] == 2
    assert R["calls"]["total"] == len(fake.calls) == 1 + 3 * nq + 4
    assert R["repeatability"]["B"]["identical_order"] == 2                      # deterministic fake
    s = R["summary"]["all"]
    assert s["n"] == nq and set(s) >= {"A", "B", "C", "B-A", "C-A", "C-B"}
    assert R["summary"]["errors"]["B"]["fallback_to_A"] == 0
    assert all(v["status"] == "unavailable" for v in R["cost"].values())
    out = json.dumps(R, default=list)
    assert FAKE_KEY not in out and "Bearer" not in out
    assert T.render_summary(R)


def test_floorless_supplementary_arm(monkeypatch, tmp_path):
    corpus = subset()
    fake = FakeNvidia()
    install(monkeypatch, fake)
    args = make_args(tmp_path, corpus, floorless=True, cloze_queries=0, repeat=0)
    meter = T.Meter(args.max_calls, 0)
    try:
        R = asyncio.run(T.run(args, store=T.MemoryStore(), meter=meter))
    finally:
        meter.restore()
    nq = len(R["rows"])
    assert R["stopped"] is None and nq == R["query_sets"]["description"]
    for row in R["rows"]:
        assert len(row["A20"]["ids"]) == len(corpus)                         # no floor: every word, top 20 max
        for cfg in ("B20", "C20"):
            assert sorted(row[cfg]["ids"]) == sorted(row["A20"]["ids"]) and row[cfg]["passages"] == len(corpus)
    # no extra embedding call: the supplementary arm reuses the query vector
    assert R["calls"]["by_tag"]["embed:query"]["calls"] == nq
    assert R["calls"]["total"] == 1 + 5 * nq
    s = R["summary"]["all"]
    assert {"A20", "B20", "C20", "C20-A20", "C20-A", "B20-A"} <= set(s)
    assert set(R["summary"]["candidates"]) == {"A", "A20"}
    assert T.render_summary(R)


def test_reranker_failures_fall_back_to_the_embedding_order(monkeypatch, tmp_path):
    corpus = subset()
    args = make_args(tmp_path, corpus, cloze_queries=0, repeat=0)
    fx = T.description_queries(corpus, args.fixture)
    q0, q1 = fx[0]["query"], fx[1]["query"]
    fake = FakeNvidia({("nvidia/nemotron-3.5-rerank-1b", q0): "malformed", ("nvidia/nemotron-3.5-rerank-8b", q1): "500"})
    install(monkeypatch, fake)
    meter = T.Meter(args.max_calls, 0)
    try:
        R = asyncio.run(T.run(args, store=T.MemoryStore(), meter=meter))
    finally:
        meter.restore()
    r0, r1 = R["rows"][0], R["rows"][1]
    assert r0["B"]["error"] == "malformed_rankings" and r0["B"]["ids"] == r0["A"]["ids"] and r0["C"]["reranked"]
    assert r1["C"]["error"] == "provider_server_error" and r1["C"]["ids"] == r1["A"]["ids"] and r1["B"]["reranked"]
    e = R["summary"]["errors"]
    assert e["B"]["fallback_to_A"] == 1 and e["C"]["fallback_to_A"] == 1 and e["C"]["by_code"] == {"provider_server_error": 1}
    assert R["calls"]["by_tag"]["rerank:C"]["errors"] == {"provider_server_error:500": 2}   # one retry


def test_a_reranker_timeout_during_the_run_falls_back(monkeypatch, tmp_path):
    corpus = subset()
    args = make_args(tmp_path, corpus, cloze_queries=0, repeat=0, rerank_timeout=0.2)
    q0 = T.description_queries(corpus, args.fixture)[0]["query"]
    fake = FakeNvidia({("nvidia/nemotron-3.5-rerank-8b", q0): "slow"})
    install(monkeypatch, fake)
    meter = T.Meter(args.max_calls, 0)
    try:
        R = asyncio.run(T.run(args, store=T.MemoryStore(), meter=meter))
    finally:
        meter.restore()
    assert R["stopped"] is None and len(R["rows"]) == R["query_sets"]["description"]
    r0 = R["rows"][0]
    assert r0["C"]["error"] == "timeout" and r0["C"]["ids"] == r0["A"]["ids"] and r0["B"]["reranked"]
    assert R["summary"]["errors"]["C"]["timeouts"] == 1
    assert R["calls"]["by_tag"]["rerank:C"]["errors"] == {"cancelled:None": 1}


def test_unexpected_failures_keep_partial_results(monkeypatch, tmp_path):
    corpus = subset()
    fake = FakeNvidia()
    install(monkeypatch, fake)
    args = make_args(tmp_path, corpus, cloze_queries=0, repeat=0)
    calls = {"n": 0}
    orig = T.query_metrics

    def flaky(ids, rel):
        calls["n"] += 1
        if calls["n"] > 7:                                                      # fails during the third query
            raise RuntimeError("boom")
        return orig(ids, rel)
    monkeypatch.setattr(T, "query_metrics", flaky)
    meter = T.Meter(args.max_calls, 0)
    try:
        R = asyncio.run(T.run(args, store=T.MemoryStore(), meter=meter))
    finally:
        meter.restore()
    assert R["stopped"].startswith("unexpected RuntimeError") and len(R["rows"]) == 2
    monkeypatch.setattr(T, "query_metrics", orig)
    assert T.render_summary(R)


def test_hard_cap_stops_cleanly(monkeypatch, tmp_path):
    corpus = subset()
    fake = FakeNvidia()
    install(monkeypatch, fake)
    args = make_args(tmp_path, corpus, max_calls=6)
    meter = T.Meter(args.max_calls, 0)
    try:
        R = asyncio.run(T.run(args, store=T.MemoryStore(), meter=meter))
    finally:
        meter.restore()
    assert "hard cap of 6" in R["stopped"]
    assert len(fake.calls) == 6 and R["calls"]["total"] == 6
    assert len(R["rows"]) == 1                                                  # 1 passage call + 3 per query
    assert T.render_summary(R)


def test_cap_during_ingestion(monkeypatch, tmp_path):
    corpus = subset()
    fake = FakeNvidia()
    install(monkeypatch, fake)
    args = make_args(tmp_path, corpus, max_calls=0)
    meter = T.Meter(0, 0)
    try:
        R = asyncio.run(T.run(args, store=T.MemoryStore(), meter=meter))
    finally:
        meter.restore()
    assert "hard cap" in R["stopped"] and fake.calls == [] and R["rows"] == []


def test_meter_paces_requests(monkeypatch):
    t = {"now": 0.0}
    slept = []

    async def sleep(s):
        slept.append(round(s, 3))
        t["now"] += s

    async def orig(self, url, payload, timeout):
        return {"ok": True}
    monkeypatch.setattr(nvidia.NvidiaProvider, "_post_url", orig)
    m = T.Meter(10, 60, sleep=sleep, clock=lambda: t["now"])
    try:
        p = nvidia.NvidiaProvider()
        for _ in range(3):
            asyncio.run(p._post_url("https://x/v1/embeddings", {"model": "m", "input": ["a"]}, 1))
    finally:
        m.restore()
    assert slept == [1.0, 1.0] and m.calls == 3 and m.paced_ms == 2000.0 and [e["inputs"] for e in m.log] == [1, 1, 1]
    assert all("payload" not in e for e in m.log)


# --------------------------------------------------------------------------- offline analysis
def _row(i, a_rr, c_rr, ms, reranked=True, error=None):
    return {"id": f"q{i}", "set": "description", "mode": "description",
            "A": {"rr": a_rr, "ms_total": 100.0, "ids": ["x"], "rank": 0 if a_rr else None},
            "B": {"rr": a_rr, "reranked": True, "error": None, "ms_rerank": 50.0, "ms_end_to_end": 150.0,
                  "ids": ["x"], "rank": 0 if a_rr else None},
            "C": {"rr": c_rr, "reranked": reranked, "error": error, "ms_rerank": ms, "ms_end_to_end": 100.0 + ms,
                  "ids": ["x"], "rank": 0 if c_rr else None}}


def test_timeout_budget_falls_back_to_the_production_order():
    rows = [_row(0, 0.5, 1.0, 400.0), _row(1, 0.5, 1.0, 2500.0), _row(2, 1.0, 1.0, 15000.0, False, "timeout")]
    e = T.with_budget(rows, "C", 1000)
    assert e["rr"] == [1.0, 0.5, 1.0] and e["fallbacks"] == 2
    assert e["latency"] == [500.0, 1100.0, 1100.0]
    e = T.with_budget(rows, "C", None)
    assert e["rr"] == [1.0, 1.0, 1.0] and e["fallbacks"] == 1 and e["latency"][2] == 15100.0
    res = T.analyze({"rows": rows}, {"rows": rows})
    assert res["budgets"]["all"]["C@1000"]["fallbacks"] == 2
    assert res["run_to_run"]["C"]["identical_lists"] == 3
    assert T.render_analysis(res)
