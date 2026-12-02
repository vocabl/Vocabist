"""Offline tests for the production v2 embedding integration (no network, no DB).

Covers: embedding identity + routing, version isolation (no fallback across
embedding models), repository filters, hybrid-search floors per query mode,
Visual Capture semantic hints (never duplicates), and backfill validity /
idempotency.
"""
import asyncio
import importlib
import inspect
import math
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("NVIDIA_API_KEY", "test-key-not-real")

import pytest  # noqa: E402

from ai import registry, router  # noqa: E402
from ai.dedup import V1, V2, SEARCH_FLOORS, search_floor, search_mode  # noqa: E402
from ai.errors import ModelUnavailable, NoModelAvailable  # noqa: E402
from ai.schemas import Task  # noqa: E402
from ai.tasks import multimodal  # noqa: E402
from ai.tasks import semantic_search as ss  # noqa: E402

gw_mod = importlib.import_module("ai.gateway")
V2_MODEL, V2_VERSION = "nvidia/nemotron-3.5-embed-1b", "v2"
UNIT = [1.0 / math.sqrt(2048)] * 2048


def result(key, vectors):
    return gw_mod.GatewayResult(ok=True, task=Task.SEMANTIC_EMBEDDING, data=vectors, model_key=key)


# --------------------------------------------------------------------------- #
# Identity + routing
# --------------------------------------------------------------------------- #
def test_active_identity_is_v2():
    assert registry.ACTIVE_EMBEDDING_KEY == "nemotron-embed-v2"
    assert registry.active_embedding_identity() == ("nemotron-embed-v2", V2_MODEL, V2_VERSION, 2048)
    assert registry.get_model("nemotron-embed-v2").model_id == V2_MODEL


def test_identity_mapping_round_trips_and_rejects_unknown():
    for key, (m, v, _) in registry.EMBEDDING_IDENTITIES.items():
        assert registry.embedding_key_for(m, v) == key
    assert registry.embedding_identity("nemotron-embed") == ("nemotron-embed", "v1", 2048)
    with pytest.raises(KeyError):
        registry.embedding_identity("gpt-oss-20b")
    with pytest.raises(KeyError):
        registry.embedding_key_for(V2_MODEL, "v1")      # model/version must match together


def test_semantic_embedding_route_is_single_active_model():
    assert router.DEFAULT_ROUTING[Task.SEMANTIC_EMBEDDING] == [registry.ACTIVE_EMBEDDING_KEY]


def test_v1_rows_keep_their_own_identity():
    # the retired model stays registered so the 767 v1 rows remain addressable
    assert registry.get_model("nemotron-embed").model_id == "nvidia/nemotron-3-embed-1b"
    assert (V1.model, V1.version) == ("nemotron-embed", "v1")


# --------------------------------------------------------------------------- #
# Version isolation: an embedding request never falls back to another model
# --------------------------------------------------------------------------- #
def _patch_gateway(monkeypatch, routing_chain, behaviour):
    from ai import state_store, usage
    calls = []

    async def cfg():
        return {"models": {}, "routing": {Task.SEMANTIC_EMBEDDING: {"chain": routing_chain, "enabled": True}}}

    async def noop(*a, **k):
        return None

    class Provider:
        async def embed(self, spec, inputs, input_type="passage"):
            calls.append((spec.key, input_type))
            return behaviour(spec, inputs)

    monkeypatch.setattr(state_store, "load_config", cfg)
    monkeypatch.setattr(state_store, "update_model_state", noop)
    monkeypatch.setattr(usage, "record", noop)
    monkeypatch.setattr(gw_mod, "get_provider", lambda name: Provider())
    return calls


def test_embedding_failure_does_not_fall_back(monkeypatch):
    def fail(spec, inputs):
        raise ModelUnavailable("down")
    calls = _patch_gateway(monkeypatch, ["nemotron-embed-v2", "nemotron-embed"], fail)
    with pytest.raises(NoModelAvailable):
        asyncio.run(gw_mod.gateway.run_embedding(["x"], input_type="query"))
    assert calls == [("nemotron-embed-v2", "query")]


def test_prefer_model_is_the_only_model_attempted(monkeypatch):
    calls = _patch_gateway(monkeypatch, ["nemotron-embed", "nemotron-embed-v2"],
                           lambda spec, inputs: {"vectors": [UNIT for _ in inputs], "usage": {}})
    res = asyncio.run(gw_mod.gateway.run_embedding(["x"], input_type="passage", prefer_model="nemotron-embed-v2"))
    assert res.model_key == "nemotron-embed-v2" and calls == [("nemotron-embed-v2", "passage")]


def test_retired_v1_embedding_model_can_never_be_called(monkeypatch):
    calls = _patch_gateway(monkeypatch, ["nemotron-embed", "nemotron-embed-v2"],
                           lambda spec, inputs: {"vectors": [UNIT for _ in inputs], "usage": {}})
    with pytest.raises(NoModelAvailable):
        asyncio.run(gw_mod.gateway.run_embedding(["x"], prefer_model="nemotron-embed"))
    assert calls == []                      # no substitute, no call to the retired model


def test_unrouted_prefer_model_gets_no_substitute(monkeypatch):
    calls = _patch_gateway(monkeypatch, ["nemotron-embed-v2"],
                           lambda spec, inputs: {"vectors": [UNIT], "usage": {}})
    with pytest.raises(NoModelAvailable):
        asyncio.run(gw_mod.gateway.run_embedding(["x"], prefer_model="gpt-oss-20b"))
    assert calls == []


# --------------------------------------------------------------------------- #
# Repository filter
# --------------------------------------------------------------------------- #
def test_semantic_search_requires_identity():
    from db.supabase_repo import SupabaseRepository
    sig = inspect.signature(SupabaseRepository.semantic_search)
    for p in ("model", "version"):
        assert sig.parameters[p].default is inspect.Parameter.empty
    with pytest.raises(ValueError):
        asyncio.run(SupabaseRepository.semantic_search(object(), [0.1], model="", version="v2"))


# --------------------------------------------------------------------------- #
# Hybrid search floors per query mode
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("q,mode", [
    ("anxious", "headword"), ("Resilient", "headword"),
    ("feeling worried", "description"),
    ("a plan for how much money to spend", "description"),            # 8 tokens
    ("a plan for how much money you will spend", "sentence"),         # 9 tokens = boundary
    ("She did a very careful job of checking every small detail today", "sentence"),
])
def test_search_mode(q, mode):
    assert search_mode(q) == mode


def test_every_identity_has_floors_for_every_mode():
    for floors in SEARCH_FLOORS.values():
        for m in ("headword", "description", "sentence"):
            assert 0.0 <= getattr(floors, m) < 1.0
    with pytest.raises(KeyError):
        search_floor("unknown-model", "v9", "x")


class FakeRepo:
    def __init__(self, top=None):
        self.calls = []
        self.top = top or []
        self.upserts = []

    async def list_words(self, *a, **k):
        return 0, []

    async def semantic_search(self, vec, *, threshold, limit, cefr=None, model, version):
        self.calls.append(dict(threshold=threshold, limit=limit, model=model, version=version))
        return list(self.top)

    async def upsert_word_embedding(self, wid, vec, model, version, h):
        self.upserts.append((wid, model, version, h, len(vec)))

    async def get_word_embedding(self, wid, model, version):
        return None


@pytest.mark.parametrize("q", ["anxious", "feeling very worried", "the children were happy and excited after the long trip"])
def test_hybrid_search_uses_v2_identity_and_mode_floor(monkeypatch, q):
    async def fake(inputs, **kw):
        assert kw["input_type"] == "query"
        return result("nemotron-embed-v2", [UNIT])
    monkeypatch.setattr(ss.gateway, "run_embedding", fake)
    repo = FakeRepo(top=[{"id": "anxious", "headword": "anxious", "similarity": 0.5}])
    out = asyncio.run(ss.hybrid_search(repo, q, limit=10))
    assert repo.calls == [dict(threshold=search_floor(V2_MODEL, V2_VERSION, q), limit=10,
                               model=V2_MODEL, version=V2_VERSION)]
    assert out["semantic_available"] is True and out["query_mode"] == search_mode(q)


def test_hybrid_search_skips_invalid_query_vector(monkeypatch):
    async def fake(inputs, **kw):
        return result("nemotron-embed-v2", [[0.1] * 1024])      # wrong dimensions
    monkeypatch.setattr(ss.gateway, "run_embedding", fake)
    repo = FakeRepo()
    out = asyncio.run(ss.hybrid_search(repo, "anxious", limit=5))
    assert repo.calls == [] and out["semantic_available"] is False


# --------------------------------------------------------------------------- #
# Visual Capture semantic hints: never a duplicate
# --------------------------------------------------------------------------- #
def _vc(monkeypatch, key, top, headwords=("worried",)):
    async def fake(inputs, **kw):
        assert kw["input_type"] == "query"
        return result(key, [UNIT for _ in inputs])
    monkeypatch.setattr(multimodal.gateway, "run_embedding", fake)
    repo = FakeRepo(top=top)
    cands = [{"headword": h, "already_exists": False} for h in headwords]
    info = asyncio.run(multimodal.apply_semantic_hints(repo, cands, list(range(len(cands)))))
    return repo, cands, info


@pytest.mark.parametrize("key,sim", [("nemotron-embed-v2", 0.99), ("nemotron-embed-v2", 0.60),
                                     ("nemotron-embed", 0.99)])
def test_semantic_match_never_marks_duplicate(monkeypatch, key, sim):
    repo, cands, info = _vc(monkeypatch, key, [{"id": "worried", "headword": "Worried", "similarity": sim}])
    c = cands[0]
    assert c["already_exists"] is False
    assert "existing_id" not in c and "match_type" not in c
    assert c["similar_word"]["id"] == "worried"       # surfaced only as a hint


def test_semantic_hint_uses_identity_profile(monkeypatch):
    repo, cands, info = _vc(monkeypatch, "nemotron-embed-v2",
                            [{"id": "anxious", "headword": "anxious", "similarity": V2.similar + 0.01}])
    assert repo.calls == [dict(threshold=V2.rpc_floor, limit=1, model=V2_MODEL, version=V2_VERSION)]
    assert cands[0]["similar_word"]["headword"] == "anxious"
    assert info["model"] == V2_MODEL and info["hinted"] == 1


def test_no_hint_at_or_below_similar_threshold(monkeypatch):
    repo, cands, _ = _vc(monkeypatch, "nemotron-embed-v2",
                         [{"id": "anxious", "headword": "anxious", "similarity": V2.similar}])
    assert "similar_word" not in cands[0]


def test_server_visual_capture_delegates_semantic_phase():
    src = (Path(__file__).resolve().parents[1] / "server.py").read_text(encoding="utf-8")
    body = src[src.index('@api.post("/visual-capture/extract")'):src.index('@api.post("/visual-capture/import")')]
    assert "apply_semantic_hints" in body
    assert "repo.semantic_search" not in body          # no direct, identity-less RPC call
    assert '["match_type"] = "semantic"' not in body     # semantic never sets a duplicate
    assert '["already_exists"] = True' in body             # only exact/canonical do
    for literal in ("0.88", "0.72", "0.80"):
        assert literal not in body


# --------------------------------------------------------------------------- #
# Backfill: validity + idempotency
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("vec,ok", [
    (UNIT, True), ([0.0] * 2048, False), (UNIT[:-1], False),
    (UNIT[:-1] + [float("nan")], False), (UNIT[:-1] + [float("inf")], False),
    (UNIT[:-1] + [True], False), (None, False),
])
def test_valid_vector(vec, ok):
    assert ss.valid_vector(vec, 2048) is ok


def _words(n):
    return [{"id": f"w{i}", "headword": f"w{i}", "simple_definition": f"def {i}"} for i in range(n)]


def test_generate_embeddings_uses_v2_key_and_skips_matching_hashes(monkeypatch):
    seen = []

    async def fake(texts, *, prefer_model=None, admin_id=None):
        seen.append(prefer_model)
        return {"vectors": [UNIT for _ in texts], "model_key": prefer_model}
    monkeypatch.setattr(ss, "embed_passages", fake)
    words = _words(3)
    have = {"w0": ss.content_hash(ss.build_embedding_text(words[0]))}
    repo = FakeRepo()
    res = asyncio.run(ss.generate_embeddings_for_words(repo, words, existing_hashes=have))
    assert seen == ["nemotron-embed-v2"]
    assert res == {"processed": 3, "successful": 2, "failed": 0, "skipped": 1}
    assert {(u[1], u[2], u[4]) for u in repo.upserts} == {(V2_MODEL, V2_VERSION, 2048)}


def test_generate_embeddings_rejects_invalid_or_foreign_vectors(monkeypatch):
    async def bad(texts, **kw):
        return {"vectors": [UNIT[:-1] + [float("nan")], [0.1] * 10], "model_key": "nemotron-embed-v2"}
    monkeypatch.setattr(ss, "embed_passages", bad)
    repo = FakeRepo()
    res = asyncio.run(ss.generate_embeddings_for_words(repo, _words(2), existing_hashes={}))
    assert res["successful"] == 0 and res["failed"] == 2 and repo.upserts == []

    async def foreign(texts, **kw):
        return {"vectors": [UNIT for _ in texts], "model_key": "nemotron-embed"}
    monkeypatch.setattr(ss, "embed_passages", foreign)
    res = asyncio.run(ss.generate_embeddings_for_words(repo, _words(2), existing_hashes={}))
    assert res["failed"] == 2 and repo.upserts == []


def test_embedding_job_rejects_unknown_identity():
    from ai import embedding_jobs
    with pytest.raises(KeyError):
        asyncio.run(embedding_jobs.create_embedding_job(object(), model="x", version="v9", admin_id="a"))
