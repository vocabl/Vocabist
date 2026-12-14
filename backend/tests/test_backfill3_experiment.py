"""Tests for tools/backfill3_experiment.py (docs/ai/BACKFILL3_FULL_INDEX_EXPERIMENT.md). Mocked: no network, no key,
no database. The collection runs through the real hybrid_search, ingestion and gateway with fake embeddings."""
import argparse
import asyncio
import copy
import importlib
import json
import os
import sys
import zlib

BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BACKEND)
sys.path.insert(0, os.path.join(BACKEND, "tools"))

import pytest  # noqa: E402

import backfill3_experiment as X  # noqa: E402
import similarity_floor_study as S  # noqa: E402
import retrieval_quality_experiment as RQE  # noqa: E402

RAW_DIR = os.path.join(BACKEND, "benchmarks", "backfill3", "raw")
RESULTS = os.path.join(BACKEND, "benchmarks", "backfill3", "results")


def test_corpus_is_every_entry_in_the_repository():
    c = X.load_full_corpus()
    assert len(c) == 293 and len({w["id"] for w in c}) == 293
    assert {"turn on", "by the way"} <= {w["canonical_key"] for w in c}


def test_queries_are_fresh_grouped_and_leak_free():
    c = X.load_full_corpus()
    qs = X.load_queries(c)
    assert len(qs) == 240 and len({q["target"] for q in qs}) == 60
    splits = {}
    for q in qs:
        assert splits.setdefault(q["group"], q["split"]) == q["split"]       # no target in two splits
    assert {s for s in splits.values()} == {"dev", "test"}
    old = {q["relevant"][0] for q in json.load(open(os.path.join(BACKEND, "benchmarks", "retrieval",
                                                                  "description_queries.json")))["queries"]}
    assert not (old & {q["target"] for q in qs})                            # fresh targets
    modes = {(q["style"], S.DEDUP.search_mode(q["query"])) for q in qs}
    assert modes == {("headword_cue", "headword"), ("description", "description"), ("sentence", "sentence")}


def test_queries_validation_refuses_leaks_and_split_leakage(tmp_path):
    c = X.load_full_corpus()
    doc = json.load(open(X.QUERIES))
    bad = copy.deepcopy(doc)
    bad["queries"][0]["query"] = bad["queries"][0]["target"]
    p = tmp_path / "q.json"
    p.write_text(json.dumps(bad))
    with pytest.raises(X.Invalid, match="repeats"):
        X.load_queries(c, str(p))
    bad = copy.deepcopy(doc)
    bad["queries"][1]["split"] = "test" if bad["queries"][1]["split"] == "dev" else "dev"
    p.write_text(json.dumps(bad))
    with pytest.raises(X.Invalid, match="more than one split"):
        X.load_queries(c, str(p))


def bow(text):
    from answer_leak import tokens
    v = [0.0] * 2048
    v[0] = 3.0
    for t in tokens(text):
        v[1 + zlib.crc32(t.encode()) % 2047] += 1.0
    return v


@pytest.fixture
def mocked(monkeypatch, tmp_path):
    pytest.importorskip("pydantic")
    from ai import budget, health, state_backend, state_store
    from ai.providers import nvidia
    for v in ("AI_STATE_BACKEND", "RENDER", "K_SERVICE"):
        monkeypatch.delenv(v, raising=False)
    monkeypatch.setenv("NVIDIA_API_KEY", "test-key-not-real")
    RQE.isolate_ai_state(str(tmp_path / "state"))
    health.reset_shared_cache()
    monkeypatch.setattr(importlib.import_module("ai.gateway"), "RETRY_BACKOFF_S", 0.0)

    async def post(self, url, payload, timeout):
        assert url.endswith("/embeddings")
        return {"data": [{"embedding": bow(x)} for x in payload["input"]], "usage": {"total_tokens": 1}}
    monkeypatch.setattr(nvidia.NvidiaProvider, "_post_url", post)
    yield
    state_store.configure()
    state_backend.reset()
    budget.reset()


def _collect(corpus, queries):
    args = argparse.Namespace(corpus=corpus, queries=queries, max_calls=2000, rpm=0)
    meter = RQE.Meter(2000, 0)
    try:
        return asyncio.run(X.collect(args, RQE.MemoryStore(), meter=meter))
    finally:
        meter.restore()


def test_mocked_collection_is_reproduced_offline_and_backfill_semantics(mocked):
    corpus = X.load_full_corpus()
    qs = X.load_queries(corpus)[:24]
    raw = _collect(corpus, qs)
    assert raw["stopped"] is None and len(raw["rows"]) == 24
    assert raw["calls"]["total"] == 10 + 2 * 24                 # 293 passages in batches of 32, 2 query embeddings
    rows, hw = S.prepare(raw)
    assert S.check_simulation(rows, hw)["limit_20"]["identical"] == 24
    R = X.analyze(raw, check_inputs=False)
    for e in R["per_query"]:
        if e["A_results"] >= 3:
            assert e["B_results"] == e["A_results"] and e["B_rank"] == e["A_rank"]   # backfill never fires
        else:
            assert e["B_results"] >= 3 or e["B_results"] == e["A_results"]
    assert R["latency_ms"]["A_end_to_end"]["n"] == 24 and "test-key-not-real" not in json.dumps(raw)


def test_validation_refuses_bad_raw_data(mocked):
    corpus = X.load_full_corpus()
    raw = _collect(corpus, X.load_queries(corpus)[:8])
    X.validate(raw, check_inputs=False)
    for mutate, match in ((lambda r: r["rows"].append(copy.deepcopy(r["rows"][0])), "duplicate"),
                          (lambda r: r["rows"][0]["sims"].pop(), "incomplete"),
                          (lambda r: r.__setitem__("stopped", "cap"), "stopped"),
                          (lambda r: r["production_floors"].__setitem__("description", 0.2), "floors")):
        r = copy.deepcopy(raw)
        mutate(r)
        with pytest.raises(X.Invalid, match=match):
            X.validate(r, check_inputs=False)


def _committed():
    fs = sorted(f for f in os.listdir(RAW_DIR) if f.endswith(".json")) if os.path.isdir(RAW_DIR) else []
    return os.path.join(RAW_DIR, fs[-1]) if fs else None


@pytest.mark.skipif(_committed() is None, reason="no committed raw collection yet")
def test_committed_outputs_are_reproduced():
    assert X.main(["analyze", _committed(), "--out", RESULTS, "--check"]) == 0
