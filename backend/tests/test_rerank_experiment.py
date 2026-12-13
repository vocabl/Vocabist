"""Regression tests for the experimental reranking prototype (ai/tasks/rerank.py; docs/ai/RETRIEVAL_QUALITY_EXPERIMENT.md).

The real gateway, registry, budget ledger (local mode), breaker and NVIDIA adapter, with a fake HTTP layer. Covers
candidate ordering, empty input, malformed provider responses, timeouts, provider errors and the fallback to the
embedding-only order, the default-off flag, and that the production search path never calls a reranker."""
import asyncio
import importlib
import inspect
import os
import sys

BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BACKEND)

import pytest  # noqa: E402

from ai import budget, errors, health, registry, router, state_backend, state_store  # noqa: E402
from ai.providers import nvidia  # noqa: E402
from ai.tasks import rerank, semantic_search  # noqa: E402

R1, R8 = "nemotron-rerank-1b", "nemotron-rerank-8b"
CANDS = [{"id": f"w{i}", "headword": f"word{i}", "simple_definition": f"meaning {i}"} for i in range(5)]


def run(c):
    return asyncio.run(c)


def text_of(w):
    return semantic_search.build_embedding_text(w)


@pytest.fixture(autouse=True)
def clean(tmp_path, monkeypatch):
    for v in ("AI_STATE_BACKEND", "RENDER", "K_SERVICE", "AI_MONITOR_SCHEDULER", rerank.FLAG_ENV):
        monkeypatch.delenv(v, raising=False)
    monkeypatch.setenv("NVIDIA_API_KEY", "test-key-not-real")
    state_store.configure(str(tmp_path / "state"))
    state_backend.reset()
    state_store.invalidate_cache()
    budget.reset()
    health.breaker.reset()
    health.reset_shared_cache()
    monkeypatch.setattr(importlib.import_module("ai.gateway"), "RETRY_BACKOFF_S", 0.0)
    yield
    state_store.configure()


def enable(*keys):
    async def go():
        for k in keys:
            await state_store.set_model_enabled(k, True)
        state_store.invalidate_cache()
    run(go())


class Http:
    """Fake NVIDIA HTTP: `reply(url, payload)` returns a body, a (status, body) tuple, or raises."""

    def __init__(self, reply):
        self.reply, self.calls = reply, []

    async def __call__(self, provider_self, url, payload, timeout):
        self.calls.append((url, payload))
        out = self.reply(url, payload)
        if inspect.isawaitable(out):
            out = await out
        if isinstance(out, tuple):
            nvidia._raise_for_status(out[0], out[1], {})
        return out


def patch_http(monkeypatch, reply):
    h = Http(reply)

    async def post(provider_self, url, payload, timeout):
        return await h(provider_self, url, payload, timeout)
    monkeypatch.setattr(nvidia.NvidiaProvider, "_post_url", post)
    return h


def ids(items):
    return [w["id"] for w in items]


# --------------------------------------------------------------------------- flag and empty input
def test_disabled_by_default_makes_no_call(monkeypatch):
    enable(R1)
    h = patch_http(monkeypatch, lambda u, p: pytest.fail("no provider call when the flag is off"))
    out = run(rerank.rerank_candidates("a query", CANDS, model_key=R1, text_of=text_of))
    assert out.skipped == "disabled" and not out.reranked and out.error is None
    assert ids(out.items) == ids(CANDS) and h.calls == []
    assert rerank.experiment_enabled() is False


def test_flag_env_enables(monkeypatch):
    enable(R1)
    monkeypatch.setenv(rerank.FLAG_ENV, "true")
    patch_http(monkeypatch, lambda u, p: {"rankings": [{"index": 4, "logit": 2.0}, {"index": 0, "logit": 1.0}]})
    out = run(rerank.rerank_candidates("a query", CANDS, model_key=R1, text_of=text_of))
    assert out.reranked and ids(out.items)[:2] == ["w4", "w0"]


@pytest.mark.parametrize("query,cands", [("a query", []), ("   ", CANDS), ("", CANDS)])
def test_empty_candidates_or_blank_query_make_no_call(monkeypatch, query, cands):
    enable(R1)
    h = patch_http(monkeypatch, lambda u, p: pytest.fail("no provider call for empty input"))
    out = run(rerank.rerank_candidates(query, cands, model_key=R1, text_of=text_of, enabled=True))
    assert out.skipped == "empty" and ids(out.items) == ids(cands) and h.calls == []


# --------------------------------------------------------------------------- ordering
def test_reorders_by_logit_and_sends_the_embedded_passages(monkeypatch):
    enable(R8)
    h = patch_http(monkeypatch, lambda u, p: {"rankings": [
        {"index": 0, "logit": -1.0}, {"index": 3, "logit": 4.5}, {"index": 1, "logit": 0.5},
        {"index": 4, "logit": 4.5}, {"index": 2, "logit": -3.0}], "usage": {"prompt_tokens": 50, "total_tokens": 50}})
    out = run(rerank.rerank_candidates("q", CANDS, model_key=R8, text_of=text_of, enabled=True))
    assert out.reranked and out.error is None
    assert ids(out.items) == ["w3", "w4", "w1", "w0", "w2"]            # ties keep the provider's order
    assert out.logits == [4.5, 4.5, 0.5, -1.0, -3.0]
    url, payload = h.calls[0]
    assert url.endswith("/retrieval/nvidia/nemotron-3.5-rerank-8b/reranking")
    assert payload["query"] == {"text": "q"} and payload["truncate"] == "END"
    assert [x["text"] for x in payload["passages"]] == [semantic_search.build_embedding_text(w) for w in CANDS]
    assert out.usage.get("total_tokens") == 50


def test_partial_rankings_put_ranked_first_and_keep_the_rest_in_original_order(monkeypatch):
    enable(R1)
    patch_http(monkeypatch, lambda u, p: {"rankings": [{"index": 3, "logit": 1.0}, {"index": 1, "logit": 0.2}]})
    out = run(rerank.rerank_candidates("q", CANDS, model_key=R1, text_of=text_of, enabled=True))
    assert out.reranked and ids(out.items) == ["w3", "w1", "w0", "w2", "w4"]
    assert out.logits == [1.0, 0.2, None, None, None]


def test_nothing_added_nothing_dropped(monkeypatch):
    enable(R1)
    patch_http(monkeypatch, lambda u, p: {"rankings": [{"index": i, "logit": float(i)} for i in range(5)]})
    out = run(rerank.rerank_candidates("q", CANDS, model_key=R1, text_of=text_of, enabled=True))
    assert sorted(ids(out.items)) == sorted(ids(CANDS)) and len(out.items) == len(CANDS)
    assert ids(out.items) == ["w4", "w3", "w2", "w1", "w0"]


# --------------------------------------------------------------------------- malformed responses
@pytest.mark.parametrize("body", [
    {"rankings": [{"index": 7, "logit": 1.0}]},                       # out of range
    {"rankings": [{"index": -1, "logit": 1.0}]},                      # negative
    {"rankings": [{"index": 1, "logit": 1.0}, {"index": 1, "logit": 0.5}]},   # duplicate
    {"rankings": []},                                                 # nothing ranked
    {"rankings": "oops"},                                             # not a list (adapter refuses)
    {"no_rankings": True},                                            # missing (adapter refuses)
    {"rankings": [{"index": "x", "logit": 1.0}]},                     # adapter cannot parse the index
])
def test_malformed_responses_keep_the_embedding_order(monkeypatch, body):
    enable(R1)
    patch_http(monkeypatch, lambda u, p: body)
    out = run(rerank.rerank_candidates("q", CANDS, model_key=R1, text_of=text_of, enabled=True))
    assert not out.reranked and ids(out.items) == ids(CANDS)
    assert out.error in ("malformed_rankings", "malformed_output", "unexpected_error")


@pytest.mark.parametrize("rankings", [
    "x", [1, 2], [{"index": True}], [{"index": 1.0}], [{"index": 0, "logit": float("nan")}],
    [{"index": 0, "logit": "high"}], [{"logit": 1.0}], [{"index": 5}], [{"index": 0}, {"index": 0}],
])
def test_apply_rankings_refuses_malformed(rankings):
    with pytest.raises(rerank.MalformedRankings):
        rerank.apply_rankings(5, rankings)


def test_apply_rankings_without_logits_keeps_the_given_order():
    assert rerank.apply_rankings(3, [{"index": 2}, {"index": 0}]) == [(2, None), (0, None)]


class FakeGw:
    def __init__(self, data=None, exc=None, delay=0.0):
        self.data, self.exc, self.delay, self.calls = data, exc, delay, 0

    async def run_rerank(self, query, passages, *, model_key):
        self.calls += 1
        if self.delay:
            await asyncio.sleep(self.delay)
        if self.exc:
            raise self.exc
        return type("R", (), {"data": self.data, "usage": {}})()


@pytest.mark.parametrize("data", [None, {"index": 0}, [{"index": 9, "logit": 1}], [{"index": 0, "logit": None}, 3]])
def test_malformed_gateway_data_keeps_the_embedding_order(data):
    out = run(rerank.rerank_candidates("q", CANDS, model_key=R1, text_of=text_of, enabled=True, gw=FakeGw(data)))
    assert not out.reranked and out.error == "malformed_rankings" and ids(out.items) == ids(CANDS)


# --------------------------------------------------------------------------- timeouts and provider errors
def test_timeout_falls_back_to_the_embedding_order(monkeypatch):
    enable(R8)

    async def slow(u, p):
        await asyncio.sleep(2.0)
        return {"rankings": [{"index": 4, "logit": 9.0}]}
    patch_http(monkeypatch, slow)
    out = run(rerank.rerank_candidates("q", CANDS, model_key=R8, text_of=text_of, enabled=True, timeout_s=0.05))
    assert out.error == "timeout" and not out.reranked and ids(out.items) == ids(CANDS)
    assert out.latency_ms is not None and out.latency_ms < 1500


def test_timeout_with_fake_gateway():
    gw = FakeGw([{"index": 1, "logit": 1.0}], delay=1.0)
    out = run(rerank.rerank_candidates("q", CANDS, model_key=R1, text_of=text_of, enabled=True, timeout_s=0.02, gw=gw))
    assert out.error == "timeout" and ids(out.items) == ids(CANDS) and gw.calls == 1


@pytest.mark.parametrize("status,body,code", [
    (500, "boom", "provider_server_error"),
    (429, "slow down", "rate_limited"),
    (401, "no", "auth_error"),
    (404, "not found", "model_unavailable"),
    (400, "Function id 'x': DEGRADED function cannot be invoked", "model_degraded"),
    (400, "bad", "bad_request"),
])
def test_provider_errors_fall_back(monkeypatch, status, body, code):
    enable(R1)
    h = patch_http(monkeypatch, lambda u, p: (status, body))
    out = run(rerank.rerank_candidates("q", CANDS, model_key=R1, text_of=text_of, enabled=True))
    assert out.error == code and not out.reranked and ids(out.items) == ids(CANDS)
    assert 1 <= len(h.calls) <= 2                                     # one attempt, one retry for transient errors


def test_model_not_enabled_falls_back_without_a_call(monkeypatch):
    h = patch_http(monkeypatch, lambda u, p: pytest.fail("a disabled model is never called"))
    out = run(rerank.rerank_candidates("q", CANDS, model_key=R1, text_of=text_of, enabled=True))
    assert out.error == "no_model_available" and ids(out.items) == ids(CANDS) and h.calls == []


def test_not_a_rerank_model_falls_back(monkeypatch):
    h = patch_http(monkeypatch, lambda u, p: pytest.fail("no call"))
    out = run(rerank.rerank_candidates("q", CANDS, model_key="nemotron-embed-v2", text_of=text_of, enabled=True))
    assert out.error == "bad_request" and ids(out.items) == ids(CANDS) and h.calls == []


def test_budget_exhausted_falls_back(monkeypatch):
    enable(R1)
    monkeypatch.setenv("AI_TOKEN_BUDGET_RERANK", "1")
    h = patch_http(monkeypatch, lambda u, p: pytest.fail("no call over budget"))
    out = run(rerank.rerank_candidates("q", CANDS, model_key=R1, text_of=text_of, enabled=True))
    assert out.error == "token_budget_exhausted" and ids(out.items) == ids(CANDS) and h.calls == []


def test_unexpected_exceptions_fall_back():
    out = run(rerank.rerank_candidates("q", CANDS, model_key=R1, text_of=text_of, enabled=True,
                                       gw=FakeGw(exc=RuntimeError("bug")), timeout_s=1))
    assert out.error == "unexpected_error" and ids(out.items) == ids(CANDS)

    def bad_text(w):
        raise KeyError("headword")
    gw = FakeGw([{"index": 0, "logit": 1}])
    out = run(rerank.rerank_candidates("q", CANDS, model_key=R1, text_of=bad_text, enabled=True, gw=gw))
    assert out.error == "bad_candidate" and ids(out.items) == ids(CANDS) and gw.calls == 0


def test_input_list_is_not_mutated(monkeypatch):
    enable(R1)
    patch_http(monkeypatch, lambda u, p: {"rankings": [{"index": 4, "logit": 1.0}]})
    cands = list(CANDS)
    run(rerank.rerank_candidates("q", cands, model_key=R1, text_of=text_of, enabled=True))
    assert ids(cands) == ids(CANDS)


# --------------------------------------------------------------------------- the production path is unchanged
def test_production_search_never_reranks(monkeypatch):
    """hybrid_search embeds with Embed 1B and searches; it makes no rerank call even with the flag on."""
    monkeypatch.setenv(rerank.FLAG_ENV, "1")
    enable(R1, R8)
    calls = []

    def reply(u, p):
        calls.append(u)
        if "/reranking" in u:
            pytest.fail("hybrid_search must not call a reranker")
        return {"data": [{"embedding": [0.1] * 2048}], "usage": {"prompt_tokens": 3, "total_tokens": 3}}
    patch_http(monkeypatch, reply)

    class Repo:
        async def list_words(self, *a):
            return 0, []

        async def semantic_search(self, vec, *, threshold, limit, cefr, model, version):
            assert (model, version) == ("nvidia/nemotron-3.5-embed-1b", "v2") and limit == 20
            return [{"id": "w1", "headword": "one", "similarity": 0.5}]

    async def boom(*a, **k):
        pytest.fail("rerank_candidates must not be called by hybrid_search")
    monkeypatch.setattr(rerank, "rerank_candidates", boom)
    res = run(semantic_search.hybrid_search(Repo(), "a long description of something"))
    assert res["semantic_available"] and [w["id"] for w in res["words"]] == ["w1"]
    assert len(calls) == 1 and calls[0].endswith("/embeddings")
    src = inspect.getsource(semantic_search)
    assert "rerank" not in src.lower()


def test_rerank_models_stay_disabled_and_unrouted():
    for k in (R1, R8):
        spec = registry.get_model(k)
        assert spec.enabled is False and spec.experimental is True
    src = inspect.getsource(router)
    assert R1 not in src and R8 not in src
