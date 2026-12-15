"""Regression tests for the AI model compatibility audit (docs/ai/AI_MODEL_PRODUCTION_COMPATIBILITY_AUDIT.md).

Fake NVIDIA HTTP layer (request shapes asserted); the real provider adapter, gateway, budget ledger (local mode),
circuit breaker, monitor and registry. No network, no credentials, no database.

The live evidence (2026-12-13, run 49132043792): Bolt E4B answered every request, including the minimal one and one
without chat_template_kwargs, with HTTP 400 "Function id '...': DEGRADED function cannot be invoked"; both
rerankers answered on /v1/retrieval/<model>/reranking with valid, ordered rankings; Embed 1B returned 2048 and
Embed 8B 4096 dimensions (2048 with "dimensions": 2048)."""
import asyncio
import json
import os
import random
import sys

BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BACKEND)

import pytest  # noqa: E402

from ai import budget, diagnostics, errors, health, monitor, registry, router, state_backend, state_store  # noqa: E402
from ai.providers import nvidia  # noqa: E402
from ai.schemas import ModelStatus, Task  # noqa: E402

DEGRADED_BODY = ('{"status":400,"title":"Bad Request","detail":"Function id \'9fd8dea3-511e-4771-bafb-e6f207d11cc8\': '
                 'DEGRADED function cannot be invoked"}')
WORDS = {"words": [{"headword": w, "part_of_speech": "adjective", "cefr": "B1", "simple_definition": f"{w}: a meaning",
                    "example": f"The {w} one.", "synonyms": [], "antonyms": []} for w in ("fragile", "sturdy")]}


def run(c):
    return asyncio.run(c)


@pytest.fixture(autouse=True)
def clean(tmp_path, monkeypatch):
    for v in ("AI_STATE_BACKEND", "RENDER", "K_SERVICE", "AI_MONITOR_SCHEDULER", "AI_CIRCUIT_THRESHOLD"):
        monkeypatch.delenv(v, raising=False)
    monkeypatch.setenv("NVIDIA_API_KEY", "test-key-not-real")
    state_store.configure(str(tmp_path / "state"))
    state_backend.reset()
    state_store.invalidate_cache()
    budget.reset()
    health.breaker.reset()
    health.reset_shared_cache()
    import importlib
    monkeypatch.setattr(importlib.import_module("ai.gateway"), "RETRY_BACKOFF_S", 0.0)
    yield
    state_store.configure()


class Http:
    def __init__(self, plan):
        self.plan, self.calls = plan, []

    async def __call__(self, url, payload):
        self.calls.append((url, payload))
        model = payload.get("model", "")
        step = self.plan.get(model)
        if callable(step):
            step = step(url, payload)
        if isinstance(step, tuple):
            nvidia._raise_for_status(step[0], step[1], {})
        if step is None:
            raise AssertionError(f"unexpected call {url} {model}")
        return step


def patch(monkeypatch, plan):
    h = Http(plan)

    async def post(self, url, payload, timeout):
        return await h(url, payload)
    monkeypatch.setattr(nvidia.NvidiaProvider, "_post_url", post)
    return h


def chat_ok(text="ok", usage=None):
    return {"choices": [{"message": {"content": text}, "finish_reason": "stop"}],
            "usage": usage or {"prompt_tokens": 11, "completion_tokens": 7, "total_tokens": 18}}


BOLT, SVL, LIGHT = "nvidia/nemotron-3.5-bolt-e4b", registry.get_model("nemotron-super-vl").model_id, \
    registry.get_model("nemotron-lightning").model_id
INK = registry.get_model("inkling-2-mini").model_id


# =========================================================================== Bolt E4B
def test_bolt_minimal_and_vocabulary_requests_have_the_documented_shape(monkeypatch):
    from ai.tasks import vocabulary
    h = patch(monkeypatch, {BOLT: lambda u, p: chat_ok(json.dumps(WORDS)) if p["max_tokens"] > 100 else chat_ok(),
                            INK: chat_ok(json.dumps(WORDS))})
    spec = registry.get_model("nemotron-bolt")
    kind, send, _ = monitor.probe_request(spec)
    assert kind == "chat" and run(send())["text"] == "ok"
    url, p = h.calls[-1]
    assert url == "https://integrate.api.nvidia.com/v1/chat/completions"
    assert p == {"model": BOLT, "messages": [{"role": "user", "content": "Reply with: ok"}], "max_tokens": 24,
                 "temperature": 0.0, "stream": False, "chat_template_kwargs": {"enable_thinking": False}}
    # The vocabulary request shape, sent to the provider directly: Bolt is quarantined for vocabulary_generation
    # (router.TASK_QUARANTINE), so the gateway never routes this task to it, even with prefer_model.
    from ai import prompts
    msgs = [{"role": "system", "content": prompts.vocab_generation_system()},
            {"role": "user", "content": prompts.vocab_generation_prompt(2, cefr="B1")}]
    out = run(nvidia.NvidiaProvider().chat(spec, msgs, temperature=vocabulary.GENERATION_TEMPERATURE,
                                           max_tokens=vocabulary.generation_token_budget(2, "standard"),
                                           expect_json=True))
    url, p = h.calls[-1]
    assert p["max_tokens"] == vocabulary.generation_token_budget(2, "standard") and p["temperature"] == 0.7
    assert [m["role"] for m in p["messages"]] == ["system", "user"]
    # Bolt declares no JSON mode: no response_format / guided decoding is sent; JSON is requested by the prompt
    assert "response_format" not in p and "tools" not in p and "max_completion_tokens" not in p
    assert out["usage"]["total_tokens"] == 18                                   # provider-reported usage
    n = len(h.calls)
    res = run(vocabulary.generate(2, cefr="B1", prefer_model="nemotron-bolt"))
    # the default primary serves it (Inkling 2 Mini since PR #13); Bolt is never called
    assert res["model_key"] == "inkling-2-mini" and len(res["entries"]) == 2
    assert [p["model"] for _, p in h.calls[n:]] == [INK]


def test_the_degraded_function_400_is_a_provider_outage_that_falls_back(monkeypatch):
    """The production failure: before the fix it was BadRequest, which stopped the whole chain at Bolt."""
    from ai.gateway import gateway
    h = patch(monkeypatch, {BOLT: (400, DEGRADED_BODY), SVL: chat_ok('{"ok": true}')})
    run(state_store.set_routing(Task.VOCABULARY_ENRICHMENT, ["nemotron-bolt", "nemotron-super-vl"], True))
    res = run(gateway.run_json(Task.VOCABULARY_ENRICHMENT, [{"role": "user", "content": "x"}], max_tokens=600))
    assert res.model_key == "nemotron-super-vl" and res.fallback_used
    assert res.attempts[0]["reason"] == "model_degraded"
    assert [p["model"] for _, p in h.calls] == [BOLT, SVL]                    # one Bolt call: not retried
    with pytest.raises(errors.ModelDegraded) as ei:
        nvidia._raise_for_status(400, DEGRADED_BODY, {})
    e = ei.value
    assert e.fallbackable and e.http_status == 400 and isinstance(e, errors.ModelUnavailable)
    assert health.counts_toward_circuit(e)
    assert budget.decide(False, e.code, None)["outcome"] == "release"          # nothing was processed
    cat, definitive = monitor.classify(e)
    assert cat == "provider_degraded" and definitive is None
    rng = random.Random(1)
    assert monitor.next_delay(60, {"consecutive_failures": 8, "last_error_category": cat}, rng) > monitor.MAX_BACKOFF_S
    line = diagnostics.error_text(e)
    assert line.startswith("model_degraded HTTP 400: NVIDIA hosted function for this model is degraded")
    avail, reason, rec = diagnostics.classify(*diagnostics.parse_error(line)[:2])
    assert avail == diagnostics.UNAVAILABLE and "provider outage" in reason and "fall back" in rec


def test_a_degraded_bolt_shows_unavailable_with_the_provider_reason_not_refused_as_invalid():
    e = errors.ModelDegraded("NVIDIA hosted function for this model is degraded and cannot be invoked",
                             http_status=400, detail=DEGRADED_BODY)
    m = registry.merge_state(registry.get_model("nemotron-bolt"),
                             {"nemotron-bolt": {"enabled": True, "status": "UNAVAILABLE", "failure_count": 6,
                                                "last_error": diagnostics.error_text(e)}})
    assert m["status"] == ModelStatus.UNAVAILABLE and m["diagnosis"]["available"] == diagnostics.UNAVAILABLE
    assert "provider outage" in m["diagnosis"]["reason"] and m["diagnosis"]["last_error_code"] == "model_degraded"


def test_a_genuinely_invalid_request_is_still_a_bad_request_that_stops_the_chain(monkeypatch):
    from ai.gateway import gateway
    h = patch(monkeypatch, {BOLT: (400, '{"detail":"Unsupported parameter: top_k"}'), SVL: chat_ok('{"ok": true}')})
    run(state_store.set_routing(Task.CLASSIFICATION, ["nemotron-bolt", "nemotron-super-vl"], True))
    with pytest.raises(errors.NoModelAvailable) as ei:
        run(gateway.run_json(Task.CLASSIFICATION, [{"role": "user", "content": "x"}], max_tokens=50))
    assert ei.value.attempts[0]["reason"] == "bad_request" and [p["model"] for _, p in h.calls] == [BOLT]
    assert not health.counts_toward_circuit(errors.BadRequest("x", http_status=400))


def test_bolt_429_and_5xx_fall_back_and_only_5xx_counts_toward_the_circuit(monkeypatch):
    from ai.gateway import gateway
    run(state_store.set_routing(Task.CLASSIFICATION, ["nemotron-bolt", "nemotron-lightning"], True))
    for status, body, reason in ((429, "Too Many Requests", "rate_limited"), (502, "bad gateway", "provider_server_error")):
        health.breaker.reset()
        h = patch(monkeypatch, {BOLT: (status, body), LIGHT: chat_ok('{"ok": true}')})
        res = run(gateway.run_json(Task.CLASSIFICATION, [{"role": "user", "content": "x"}], max_tokens=50))
        assert res.model_key == "nemotron-lightning" and res.attempts[-1]["reason"] == reason
        assert h.calls[0][1]["model"] == BOLT
    assert not health.counts_toward_circuit(errors.RateLimited("x", http_status=429))
    assert health.counts_toward_circuit(errors.ProviderServerError("x", http_status=502))


def test_bolt_output_validation_failure_is_degraded_not_an_outage(monkeypatch):
    from ai.gateway import gateway
    patch(monkeypatch, {BOLT: chat_ok("this is not json"), SVL: chat_ok('{"ok": true}')})
    run(state_store.set_routing(Task.VOCABULARY_ENRICHMENT, ["nemotron-bolt", "nemotron-super-vl"], True))
    res = run(gateway.run_json(Task.VOCABULARY_ENRICHMENT, [{"role": "user", "content": "x"}], max_tokens=600))
    assert res.model_key == "nemotron-super-vl" and res.attempts[0]["reason"] == "malformed_output"
    cfg = run(state_store.load_config())
    m = registry.merge_state(registry.get_model("nemotron-bolt"), cfg["models"])
    assert m["status"] == ModelStatus.DEGRADED and m["diagnosis"]["available"] == diagnostics.OUTPUT


def test_repeated_degraded_answers_open_the_circuit_so_bolt_is_skipped(monkeypatch):
    from ai.gateway import gateway
    monkeypatch.setenv("AI_CIRCUIT_THRESHOLD", "3")
    h = patch(monkeypatch, {BOLT: (400, DEGRADED_BODY), SVL: chat_ok('{"ok": true}')})
    run(state_store.set_routing(Task.VOCABULARY_ENRICHMENT, ["nemotron-bolt", "nemotron-super-vl"], True))
    for _ in range(4):
        run(gateway.run_json(Task.VOCABULARY_ENRICHMENT, [{"role": "user", "content": "x"}], max_tokens=600))
    bolt_calls = sum(1 for _, p in h.calls if p["model"] == BOLT)
    assert bolt_calls == 3                                                     # the 4th request skipped Bolt


# =========================================================================== reranking
def test_rerank_uses_the_retrieval_endpoint_and_orders_by_logit(monkeypatch):
    unsorted = {"rankings": [{"index": 2, "logit": -3.7}, {"index": 1, "logit": -3.5}, {"index": 0, "logit": -3.6}]}
    for key in ("nemotron-rerank-1b", "nemotron-rerank-8b"):
        spec = registry.get_model(key)
        h = patch(monkeypatch, {spec.model_id: unsorted})
        out = run(nvidia.NvidiaProvider().rerank(spec, "what does fragile mean", ["very large", "easily broken", "quick"]))
        (url, p), = h.calls
        assert url == f"https://ai.api.nvidia.com/v1/retrieval/{spec.model_id}/reranking"
        assert p == {"model": spec.model_id, "query": {"text": "what does fragile mean"},
                     "passages": [{"text": "very large"}, {"text": "easily broken"}, {"text": "quick"}], "truncate": "END"}
        assert [r["index"] for r in out["rankings"]] == [1, 0, 2]


def test_rerank_404_is_endpoint_missing_and_ping_monitor_never_use_chat(monkeypatch):
    from ai.gateway import gateway
    spec = registry.get_model("nemotron-rerank-1b")
    h = patch(monkeypatch, {spec.model_id: (404, "404 page not found")})
    out = run(gateway.ping("nemotron-rerank-1b"))
    assert out["status"] == ModelStatus.UNAVAILABLE and out["http_status"] == 404 and out["method"] == "rerank"
    res = run(monitor.run_probe(spec))
    assert res.category == "endpoint_missing" and res.http_status == 404
    assert all(u.endswith("/reranking") for u, _ in h.calls) and len(h.calls) == 2
    assert monitor.probe_request(spec)[0] == "rerank"


# =========================================================================== embeddings
def test_embedding_dimensions_are_enforced_without_truncation_padding_or_mixing(monkeypatch):
    from ai.gateway import gateway
    e1 = registry.get_model("nemotron-embed-v2")
    patch(monkeypatch, {e1.model_id: {"data": [{"embedding": [0.1] * 4096, "index": 0}]}})
    with pytest.raises(errors.NoModelAvailable):                               # a 4096 answer for the 2048 space
        run(gateway.run_embedding(["fragile"], input_type="query"))
    patch(monkeypatch, {e1.model_id: {"data": [{"embedding": [0.1] * 2000, "index": 0}]}})
    with pytest.raises(errors.NoModelAvailable):                               # never padded
        run(gateway.run_embedding(["fragile"], input_type="query"))
    patch(monkeypatch, {e1.model_id: {"data": [{"embedding": [0.1] * 2048, "index": 0}]}})
    res = run(gateway.run_embedding(["fragile"], input_type="query"))
    assert res.model_key == "nemotron-embed-v2" and len(res.data[0]) == 2048


def test_embed_8b_stays_blocked_and_embed_1b_stays_the_production_identity():
    e8 = registry.get_model("nemotron-embed-8b")
    assert e8.embedding_dims == 4096 and e8.routing_blockers and not registry.is_enabled(e8, {e8.key: {"enabled": True}})
    assert "nemotron-embed-8b" not in registry.EMBEDDING_IDENTITIES
    assert registry.active_embedding_identity() == ("nemotron-embed-v2", "nvidia/nemotron-3.5-embed-1b", "v2", 2048)
    assert router.DEFAULT_ROUTING[Task.SEMANTIC_EMBEDDING] == ["nemotron-embed-v2"]
    assert router.validate_chain(Task.SEMANTIC_EMBEDDING, ["nemotron-embed-8b"])
    assert router.validate_chain(Task.SEMANTIC_EMBEDDING, ["nemotron-embed-v2", "nemotron-embed-8b"])
    cfg = {"models": {"nemotron-embed-8b": {"enabled": True}}, "routing": {Task.SEMANTIC_EMBEDDING: {"chain": ["nemotron-embed-8b"], "enabled": True}}}
    assert router.resolve_chain(Task.SEMANTIC_EMBEDDING, cfg) == []            # never served, no silent switch
