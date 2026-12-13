"""Tests for the Similarity Floor Recalibration Study (tools/similarity_floor_study.py,
docs/ai/SIMILARITY_FLOOR_RECALIBRATION.md).

1. Production is unchanged: the v2 floors are exactly 0.30 / 0.25 / 0.14, hybrid_search passes exactly that floor and
   the requested limit to the repository, and nothing in the study can change what a normal search request does.
2. The study's simulation of the pipeline equals the real code (merge, RPC semantics), checked on a mocked collection
   through the real hybrid_search.
3. Validation refuses missing, incomplete, duplicated or inconsistent raw data; metrics and statistics are right;
   the analysis is deterministic; the committed outputs are reproduced from the committed raw file.
No network, no credentials, no database."""
import asyncio
import copy
import importlib
import inspect
import json
import os
import random
import sys
import zlib

BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BACKEND)
sys.path.insert(0, os.path.join(BACKEND, "tools"))

import pytest  # noqa: E402

import similarity_floor_study as S  # noqa: E402
import retrieval_quality_experiment as RQE  # noqa: E402
from ai import budget, dedup, health, state_backend, state_store  # noqa: E402
from ai.providers import nvidia  # noqa: E402
from ai.tasks import semantic_search  # noqa: E402
from answer_leak import tokens  # noqa: E402

RAW_DIR = os.path.join(BACKEND, "benchmarks", "similarity_floor", "raw")
RESULTS = os.path.join(BACKEND, "benchmarks", "similarity_floor", "results")
PR11 = os.path.join(BACKEND, "benchmarks", "retrieval", "results", "run3-49140698109.json")
SAMPLE = ["airport", "bank", "coffee", "bus", "week", "luggage", "journey", "weather", "water", "breakfast", "shop",
          "computer", "tired", "polite", "boring", "easy"]


@pytest.fixture(autouse=True)
def clean(tmp_path, monkeypatch):
    for v in ("AI_STATE_BACKEND", "RENDER", "K_SERVICE", "AI_MONITOR_SCHEDULER"):
        monkeypatch.delenv(v, raising=False)
    monkeypatch.setenv("NVIDIA_API_KEY", "test-key-not-real")
    RQE.isolate_ai_state(str(tmp_path / "state"))
    health.reset_shared_cache()
    monkeypatch.setattr(importlib.import_module("ai.gateway"), "RETRY_BACKOFF_S", 0.0)
    yield
    state_store.configure()
    state_backend.reset()
    budget.reset()


def run(c):
    return asyncio.run(c)


# --------------------------------------------------------------------------- 1. production unchanged
def test_production_floors_are_unchanged():
    f = dedup.SEARCH_FLOORS[("nvidia/nemotron-3.5-embed-1b", "v2")]
    assert (f.headword, f.description, f.sentence) == (0.30, 0.25, 0.14)
    m, v = "nvidia/nemotron-3.5-embed-1b", "v2"
    assert dedup.search_floor(m, v, "bank") == 0.30
    assert dedup.search_floor(m, v, "where I keep my money") == 0.25
    assert dedup.search_floor(m, v, "a long sentence with at least nine words in it here") == 0.14
    assert S.production_floors() == {"headword": 0.30, "description": 0.25, "sentence": 0.14}


def bow(text):
    v = [0.0] * 2048
    v[0] = 10.0
    for t in tokens(text):
        v[1 + zlib.crc32(t.encode()) % 2047] += 1.0
    return v


def fake_embeddings(monkeypatch):
    calls = []

    async def post(self, url, payload, timeout):
        calls.append(url)
        assert url.endswith("/embeddings"), "the study and the production search never rerank"
        return {"data": [{"embedding": bow(x)} for x in payload["input"]],
                "usage": {"prompt_tokens": 1, "total_tokens": 1}}
    monkeypatch.setattr(nvidia.NvidiaProvider, "_post_url", post)
    return calls


@pytest.mark.parametrize("query,floor", [("where I keep my money", 0.25),
                                         ("a long sentence with at least nine words in it here", 0.14),
                                         ("bank", 0.30)])
@pytest.mark.parametrize("limit", [20, 25])
def test_hybrid_search_uses_the_original_floor_and_limit(monkeypatch, query, floor, limit):
    fake_embeddings(monkeypatch)
    seen = {}

    class Repo:
        async def list_words(self, *a):
            seen["list_words"] = a
            return 0, []

        async def semantic_search(self, vec, *, threshold, limit, cefr, model, version):
            seen.update(threshold=threshold, limit=limit, model=model, version=version)
            return []
    run(semantic_search.hybrid_search(Repo(), query, limit=limit))
    assert seen["threshold"] == floor and seen["limit"] == limit
    assert (seen["model"], seen["version"]) == ("nvidia/nemotron-3.5-embed-1b", "v2")
    assert seen["list_words"] == (query, None, None, None, 0, limit)


def test_the_study_cannot_affect_normal_search(monkeypatch, tmp_path):
    before = copy.deepcopy(dedup.SEARCH_FLOORS)
    # run every experimental policy on a small dataset
    raw = mocked_raw(monkeypatch, tmp_path)
    patch_expected(monkeypatch, raw)
    S.analyze(raw, check_corpus=False)
    assert dedup.SEARCH_FLOORS == before
    assert dedup.search_floor("nvidia/nemotron-3.5-embed-1b", "v2", "where I keep my money") == 0.25
    # the study module is a separate copy of ai/dedup.py, loaded read-only, not the module the app uses
    assert S.DEDUP is not dedup
    # no application module imports the study, and no environment variable switches it on
    for path in ("server.py", "ai/tasks/semantic_search.py", "ai/dedup.py", "db/supabase_repo.py"):
        src = open(os.path.join(BACKEND, path), encoding="utf-8").read()
        assert "similarity_floor_study" not in src
    assert "os.environ" not in inspect.getsource(S.make_floor_policy)
    src = inspect.getsource(semantic_search.hybrid_search)
    assert "threshold=search_floor(model, version, query)" in src


# --------------------------------------------------------------------------- 2. simulation fidelity
def test_merge_matches_production_merge_results():
    corpus = RQE.load_corpus()
    hw = {w["id"]: w["headword"] for w in corpus}
    rng = random.Random(3)
    ids = list(hw)
    for trial in range(400):
        q = rng.choice([hw[rng.choice(ids)], hw[rng.choice(ids)][:3], "a b c", "the"])
        exact = rng.sample(ids, rng.randint(0, 6))
        sem = [(w, rng.uniform(-0.2, 0.9)) for w in rng.sample(ids, rng.randint(0, 25))]
        sem.sort(key=lambda t: -t[1])
        if rng.random() < 0.5 and exact:
            sem.insert(0, (exact[0], 0.8))                # a word found by both stages
        limit = rng.choice([5, 10, 20, 25])
        want = semantic_search._merge_results([{"id": w, "headword": hw[w]} for w in exact],
                                              [{"id": w, "headword": hw[w], "similarity": s} for w, s in sem], q, limit)
        assert S.merge_like_production(exact, sem, q, hw, limit) == [w["id"] for w in want], trial


def test_semantic_stage_matches_the_rpc_contract():
    store = RQE.MemoryStore()
    words = [{"id": f"w{i}", "headword": f"w{i}", "status": "PUBLISHED"} for i in range(30)]
    store.seed(words)
    rng = random.Random(5)
    vecs = {w["id"]: [rng.uniform(-1, 1) for _ in range(8)] for w in words}
    for wid, v in vecs.items():
        store.upsert_embedding(wid, "[" + ",".join(map(str, v)) + "]", "m", "v", "h")
    q = [rng.uniform(-1, 1) for _ in range(8)]
    full = store.match("[" + ",".join(map(str, q)) + "]", -1.0, 1000, "m", "v")
    ids = [w["id"] for w in words]
    sims = [next(h["similarity"] for h in full if h["word_id"] == i) for i in ids]
    for floor in (-1.0, 0.0, 0.1, 0.3):
        for limit in (3, 20):
            want = [(h["word_id"], h["similarity"]) for h in store.match("[" + ",".join(map(str, q)) + "]",
                                                                          floor, limit, "m", "v")]
            assert S.semantic_stage(sims, ids, floor, limit) == want
    # strict: a word exactly at the floor is excluded, as in `similarity > match_threshold`
    assert S.semantic_stage([0.25, 0.2500001], ["a", "b"], 0.25, 20) == [("b", 0.2500001)]


def install_fake(monkeypatch):
    return fake_embeddings(monkeypatch)


def mocked_raw(monkeypatch, tmp_path):
    """A mocked collection through the REAL hybrid_search, ingestion and gateway (fake embeddings)."""
    corpus = [w for w in RQE.load_corpus() if w["canonical_key"] in SAMPLE]
    qs = [q for q in S.build_queries(RQE.load_corpus()) if q["relevant"][0] in {w["id"] for w in corpus}]
    install_fake(monkeypatch)
    import argparse
    args = argparse.Namespace(corpus=corpus, queries=qs, max_calls=500, rpm=0)
    meter = RQE.Meter(500, 0)
    try:
        raw = run(S.collect(args, RQE.MemoryStore(), meter=meter))
    finally:
        meter.restore()
    return raw


def patch_expected(monkeypatch, raw):
    monkeypatch.setattr(S, "EXPECTED", {"corpus": raw["corpus"]["n"], "queries": len(raw["rows"]),
                                        "description": sum(r["set"] == "description" for r in raw["rows"]),
                                        "cloze": sum(r["set"] == "cloze" for r in raw["rows"])})


def test_mocked_collection_is_reproduced_by_the_offline_simulation(monkeypatch, tmp_path):
    raw = mocked_raw(monkeypatch, tmp_path)
    assert raw["stopped"] is None and raw["rows"]
    n = raw["corpus"]["n"]
    for r in raw["rows"]:
        assert len(r["sims"]) == n and r["semantic_ok"] and r["vector_repeat_identical"]
        assert isinstance(r["production_20"]["ids"], list) and isinstance(r["production_25"]["ids"], list)
    # 1 passage batch + 2 query embeddings per query (limit 20 and 25), nothing else
    assert raw["calls"]["total"] == 1 + 2 * len(raw["rows"])
    patch_expected(monkeypatch, raw)
    rows, hw = S.prepare(raw)
    chk = S.check_simulation(rows, hw)                      # raises if the simulation differs from hybrid_search
    assert chk["limit_20"]["identical"] == len(rows)
    out = json.dumps(raw)
    assert "test-key-not-real" not in out


# --------------------------------------------------------------------------- 3. validation, metrics, determinism
def test_validation_refuses_bad_raw_data(monkeypatch, tmp_path):
    raw = mocked_raw(monkeypatch, tmp_path)
    patch_expected(monkeypatch, raw)
    S.validate(raw, check_corpus=False)

    def bad(mutate, match):
        r = copy.deepcopy(raw)
        mutate(r)
        with pytest.raises(S.Invalid, match=match):
            S.validate(r, check_corpus=False)
    bad(lambda r: r["rows"].pop(), "rows")
    bad(lambda r: r["rows"].append(copy.deepcopy(r["rows"][0])), "unique")
    bad(lambda r: r["rows"][0]["sims"].pop(), "similarities")
    bad(lambda r: r["rows"][0]["sims"].__setitem__(0, float("nan")), "finite")
    bad(lambda r: r["rows"][0].__setitem__("relevant", ["nope"]), "relevant")
    bad(lambda r: r["production_floors"].__setitem__("description", 0.2), "floors")
    bad(lambda r: r["embedding_identity"].__setitem__("dims", 4096), "identity")
    bad(lambda r: r.__setitem__("fixture_sha256", "0" * 64), "description_queries")
    bad(lambda r: r["corpus"]["ids"].__setitem__(1, r["corpus"]["ids"][0]), "corpus ids")
    bad(lambda r: r["rows"][0].__setitem__("floor", 0.2), "floor")
    bad(lambda r: r.pop("rows"), "no 'rows'")
    bad(lambda r: r["rows"][0].__setitem__("semantic_ok", False), "semantic stage")
    with pytest.raises(S.Invalid, match="missing"):
        S.load_raw(str(tmp_path / "missing.json"))
    rows, hw = S.prepare(raw)
    rows[0]["production_20"] = {"ids": list(reversed(rows[0]["production_20"]["ids"])) + ["extra"]}
    with pytest.raises(S.Invalid, match="does not reproduce"):
        S.check_simulation(rows, hw)


def test_validation_checks_the_real_dataset():
    corpus = RQE.load_corpus()
    raw = {"schema": 1, "corpus": {"ids": [w["id"] for w in corpus], "headwords": [w["headword"] for w in corpus],
                                   "sha256": "x"},
           "rows": [], "production_floors": S.production_floors(), "fixture_sha256": "y",
           "embedding_identity": {"model": "nvidia/nemotron-3.5-embed-1b", "version": "v2", "dims": 2048}}
    with pytest.raises(S.Invalid) as e:
        S.validate(raw)
    msg = str(e.value)
    assert "corpus content changed" in msg and "rows: 0" in msg and "description_queries.json changed" in msg


def test_query_metrics_at_20():
    m = S.query_metrics(["x"] * 14 + ["a"], ["a"])
    assert m["rank"] == 14 and m["recall@10"] == 0 and m["recall@20"] == 1 and m["precision@20"] == 0.05
    assert abs(m["ndcg@20"] - 1 / __import__("math").log2(16)) < 1e-12 and m["nonrel"] == 14
    assert m["results"] == 15 and abs(m["precision_shown"] - 1 / 15) < 1e-12 and m["empty"] == 0
    e = S.query_metrics([], ["a"])
    assert e["empty"] == 1 and e["hit"] == 0 and e["rr"] == 0 and e["nonrel"] == 0 and e["precision_shown"] == 0


def test_paired_is_deterministic_and_correct():
    a = [0, 0.5, 1, 0, 0.2]
    b = [1, 0.5, 0.5, 0.25, 0.2]
    p1, p2 = S.paired(a, b), S.paired(a, b)
    assert p1 == p2 and p1["wins"] == 2 and p1["losses"] == 1 and p1["ties"] == 2 and p1["mean"] == 0.15
    assert S.paired([1, 2], [1, 2])["ci95"] == [0.0, 0.0]


def test_derived_thresholds_keep_the_stated_share():
    rows = [{"mode": "description", "sims": [s, 0.0], "_target_ix": 0} for s in [0.1 * i for i in range(1, 21)]]
    t = S.derive_thresholds(rows)["description"]
    kept = lambda f: sum(1 for r in rows if r["sims"][0] > f)
    assert kept(t["derived"]["keep_100pct"]) == 20 and kept(t["derived"]["keep_95pct"]) >= 19
    assert kept(t["derived"]["keep_80pct"]) >= 16 and 0.25 in t["tested"]


def test_analysis_is_deterministic(monkeypatch, tmp_path):
    raw = mocked_raw(monkeypatch, tmp_path)
    patch_expected(monkeypatch, raw)
    monkeypatch.setattr(S, "RESAMPLES", 500)
    d1, d2 = tmp_path / "o1", tmp_path / "o2"
    for d in (d1, d2):
        R = S.analyze(raw, check_corpus=False, raw_sha="abc")
        S.write_outputs(R, str(d))
    for root, _, files in os.walk(d1):
        for f in files:
            rel = os.path.relpath(os.path.join(root, f), d1)
            assert open(os.path.join(root, f)).read() == open(os.path.join(d2, rel)).read(), rel
    R = json.load(open(d1 / "analysis.json"))
    assert {"A", "B"} <= set(R["primary"]["policies"]) and any(k.startswith("E-") for k in R["primary"]["policies"])
    items = json.load(open(d1 / "human_review" / "items.json"))["items"]
    assert items and all(set(i) == {"item", "query", "word", "word_id"} for i in items)   # blinded: no bucket/config


def committed_raw():
    if not os.path.isdir(RAW_DIR):
        return None
    fs = sorted(f for f in os.listdir(RAW_DIR) if f.endswith(".json"))
    return os.path.join(RAW_DIR, fs[-1]) if fs else None


@pytest.mark.skipif(committed_raw() is None, reason="no committed raw collection yet")
def test_committed_outputs_are_reproduced(tmp_path):
    rc = S.main(["analyze", committed_raw(), "--pr11", PR11, "--out", RESULTS, "--check"])
    assert rc == 0
