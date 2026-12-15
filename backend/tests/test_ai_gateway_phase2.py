"""Phase 2 gateway: circuit breaker, bounded jittered backoff, Retry-After, token budgets, usage
accounting (reported vs estimated), fallback visibility, embedding-dimension guard, reranking and the
NVIDIA provider adapter.

MOCKED: the provider is replaced by an in-process fake; usage and config go to a temporary state
directory. No network, no API key, no database. Nothing here is a live result.
"""
import asyncio
import importlib
import logging
import os
import sys

BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BACKEND)

import pytest  # noqa: E402

from ai import budget, health, pricing, policy, registry, router, state_store, usage  # noqa: E402
from ai import errors  # noqa: E402
from ai.providers import nvidia as nv  # noqa: E402
from ai.schemas import ALL_TASKS, Task  # noqa: E402

gw = importlib.import_module("ai.gateway")
UNIT = [0.01] * 2048


# --------------------------------------------------------------------------- #
# harness
# --------------------------------------------------------------------------- #
@pytest.fixture
def env(monkeypatch, tmp_path):
    state_store.configure(str(tmp_path / "state"))
    monkeypatch.setenv("NVIDIA_API_KEY", "test-key-not-real")
    for var in ("AI_CIRCUIT_THRESHOLD", "AI_CIRCUIT_COOLDOWN_S", "AI_CIRCUIT_BREAKER"):
        monkeypatch.delenv(var, raising=False)
    sleeps = []

    async def fake_sleep(s, *a, **k):
        sleeps.append(s)

    monkeypatch.setattr(gw.asyncio, "sleep", fake_sleep)
    monkeypatch.setattr(gw, "RETRY_BACKOFF_S", 1.0)
    health.breaker.reset()
    budget.reset()
    yield {"sleeps": sleeps, "monkeypatch": monkeypatch}
    state_store.configure()


class FakeProvider:
    """chat/embed/rerank/speech driven by a behaviour(spec, n) callable; n counts calls per model."""

    def __init__(self, behaviour):
        self.behaviour = behaviour
        self.calls = []

    def _go(self, spec):
        self.calls.append(spec.key)
        return self.behaviour(spec, self.calls.count(spec.key))

    async def chat(self, spec, messages, **kw):
        return self._go(spec)

    async def embed(self, spec, inputs, input_type="passage"):
        return self._go(spec)

    async def rerank(self, spec, query, passages):
        return self._go(spec)


def install(env, behaviour, task=Task.CLASSIFICATION, chain=("nemotron-bolt", "nemotron-lightning")):
    provider = FakeProvider(behaviour)
    env["monkeypatch"].setattr(gw, "get_provider", lambda name: provider)
    asyncio.run(state_store.set_routing(task, list(chain)))
    return provider


def ok(text="ok", usage_=None, served=None):
    out = {"text": text, "usage": usage_ if usage_ is not None else {}}
    if served:
        out["served_model"] = served
    return out


def run(coro):
    return asyncio.run(coro)


def chat(task=Task.CLASSIFICATION, **kw):
    return gw.gateway.run_chat(task, [{"role": "user", "content": "hello there"}], **kw)


def events():
    return run(state_store.read_usage())


# --------------------------------------------------------------------------- #
# circuit breaker (unit, fake clock)
# --------------------------------------------------------------------------- #
class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def test_breaker_opens_after_consecutive_endpoint_failures_and_recovers_through_one_probe():
    clock = Clock()
    b = health.CircuitBreaker(threshold=3, cooldown_s=60, clock=clock, enabled=True)
    for _ in range(2):
        b.record_failure("m", errors.TimeoutError_())
    assert b.status("m") == health.CLOSED and b.allow("m")
    b.record_failure("m", errors.ProviderServerError())
    assert b.status("m") == health.OPEN and not b.allow("m")
    assert b.snapshot()[0]["retry_in_s"] == 60.0
    clock.t += 59
    assert not b.allow("m")
    clock.t += 2                                   # cool-down over: half-open
    assert b.status("m") == health.HALF_OPEN
    assert b.allow("m") is True                    # exactly one probe
    assert b.allow("m") is False
    b.record_failure("m", errors.TimeoutError_())  # the probe failed: open again, cool-down restarts
    assert b.status("m") == health.OPEN
    clock.t += 61
    assert b.allow("m") is True
    b.record_success("m")                          # the probe worked: closed, counters cleared
    assert b.status("m") == health.CLOSED and b.snapshot()[0]["consecutive_failures"] == 0


def test_breaker_ignores_failures_that_do_not_mean_the_endpoint_is_down():
    b = health.CircuitBreaker(threshold=1, cooldown_s=60, clock=Clock(), enabled=True)
    for err in (errors.RateLimited(), errors.MalformedOutput(), errors.BadRequest(), errors.AuthError(),
                errors.ConfigurationError()):
        b.record_failure("m", err)
    assert b.status("m") == health.CLOSED
    for err in (errors.ConnectionError_(), errors.ModelUnavailable()):
        b.reset()
        b.record_failure("m", err)
        assert b.status("m") == health.OPEN, type(err).__name__


def test_breaker_can_be_disabled_and_reset(monkeypatch):
    monkeypatch.setenv("AI_CIRCUIT_BREAKER", "0")
    b = health.CircuitBreaker(threshold=1, cooldown_s=60, clock=Clock())
    b.record_failure("m", errors.TimeoutError_())
    assert b.enabled is False and b.status("m") == health.CLOSED and b.allow("m")
    monkeypatch.delenv("AI_CIRCUIT_BREAKER")
    monkeypatch.setenv("AI_CIRCUIT_THRESHOLD", "2")
    monkeypatch.setenv("AI_CIRCUIT_COOLDOWN_S", "5")
    b2 = health.CircuitBreaker(clock=Clock())
    assert (b2.threshold, b2.cooldown_s) == (2, 5.0)
    b2.record_failure("a", errors.TimeoutError_())
    b2.record_failure("a", errors.TimeoutError_())
    assert b2.status("a") == health.OPEN
    b2.reset("a")
    assert b2.status("a") == health.CLOSED


# --------------------------------------------------------------------------- #
# circuit breaker inside the gateway
# --------------------------------------------------------------------------- #
def test_an_open_circuit_sends_the_request_straight_to_the_next_model_and_says_so(env, caplog):
    env["monkeypatch"].setenv("AI_CIRCUIT_THRESHOLD", "2")

    def behaviour(spec, n):
        if spec.key == "nemotron-bolt":
            raise errors.TimeoutError_("down")
        return ok("fallback answer")

    provider = install(env, behaviour)
    for _ in range(2):
        r = run(chat())
        assert r.model_key == "nemotron-lightning" and r.fallback_used
    assert provider.calls.count("nemotron-bolt") == 2
    with caplog.at_level(logging.INFO, logger="vocabist.ai.gateway"):
        r = run(chat())
    assert provider.calls.count("nemotron-bolt") == 2            # not called a third time
    assert r.model_key == "nemotron-lightning" and r.fallback_used is True
    assert r.skipped == [{"model": "nemotron-bolt", "reason": "circuit_open"}]
    assert any("circuit open" in m for m in caplog.messages)
    assert any(c["model"] == "nemotron-bolt" and c["state"] == "open" for c in health.breaker.snapshot())


def test_when_every_model_is_open_the_breaker_is_ignored_for_that_request(env):
    env["monkeypatch"].setenv("AI_CIRCUIT_THRESHOLD", "1")

    def behaviour(spec, n):
        raise errors.TimeoutError_("down")

    provider = install(env, behaviour)
    with pytest.raises(errors.NoModelAvailable):
        run(chat())
    first = len(provider.calls)
    assert first == 2 and all(c["state"] == "open" for c in health.breaker.snapshot())
    with pytest.raises(errors.NoModelAvailable):
        run(chat())
    assert len(provider.calls) == first + 2          # tried again: a probe beats certain failure


def test_a_recovered_endpoint_closes_its_circuit_after_the_cooldown(env):
    clock = Clock()
    env["monkeypatch"].setattr(health, "breaker", health.CircuitBreaker(threshold=1, cooldown_s=30, clock=clock,
                                                                      enabled=True))
    env["monkeypatch"].setattr(gw.health, "breaker", health.breaker)
    state = {"down": True}

    def behaviour(spec, n):
        if spec.key == "nemotron-bolt" and state["down"]:
            raise errors.TimeoutError_("down")
        return ok("fine")

    provider = install(env, behaviour)
    run(chat())                                       # bolt fails, lightning answers, bolt's circuit opens
    run(chat())
    assert provider.calls == ["nemotron-bolt", "nemotron-lightning", "nemotron-lightning"]
    state["down"] = False
    clock.t += 31
    r = run(chat())                                   # half-open probe goes to bolt and succeeds
    assert r.model_key == "nemotron-bolt" and r.fallback_used is False
    assert health.breaker.status("nemotron-bolt") == health.CLOSED


# --------------------------------------------------------------------------- #
# retry, backoff, Retry-After
# --------------------------------------------------------------------------- #
def test_backoff_is_exponential_capped_and_jittered(env):
    waits = [gw.backoff_seconds(Task.CLASSIFICATION, 0) for _ in range(200)]
    assert min(waits) >= 0.75 - 1e-9 and max(waits) <= 1.25 + 1e-9 and len(set(waits)) > 20   # jitter
    assert all(gw.backoff_seconds(Task.CLASSIFICATION, 20) <= 8.0 * 1.25 + 1e-9 for _ in range(50))   # capped
    assert gw.backoff_seconds(Task.CLASSIFICATION, 0, retry_after=4.0) >= 4.0           # Retry-After is a floor
    env["monkeypatch"].setattr(gw, "RETRY_BACKOFF_S", 0)
    assert gw.backoff_seconds(Task.CLASSIFICATION, 3) == 0
    assert gw.backoff_seconds(Task.CLASSIFICATION, 3, retry_after=2.5) == 2.5


def test_retry_after_is_honoured_inline_when_short(env):
    def behaviour(spec, n):
        if n == 1:
            raise errors.RateLimited("slow down", retry_after=3.0, http_status=429)
        return ok("done")

    install(env, behaviour)
    r = run(chat())
    assert r.model_key == "nemotron-bolt" and not r.fallback_used
    assert env["sleeps"] and env["sleeps"][0] >= 3.0
    assert r.retries and r.retries[0]["retry_after"] == 3.0


def test_a_long_retry_after_is_not_slept_on_inside_a_request(env):
    def behaviour(spec, n):
        raise errors.RateLimited("slow down", retry_after=120.0, http_status=429)

    install(env, behaviour, chain=("nemotron-bolt",))
    with pytest.raises(errors.NoModelAvailable) as e:
        run(chat())
    assert e.value.retry_after == 120.0 and env["sleeps"] == []


def test_retries_are_bounded_so_a_failing_model_cannot_cause_a_retry_storm(env):
    def behaviour(spec, n):
        raise errors.ProviderServerError("boom", http_status=500)

    provider = install(env, behaviour, chain=("nemotron-bolt", "nemotron-lightning"))
    with pytest.raises(errors.NoModelAvailable):
        run(chat())
    assert provider.calls.count("nemotron-bolt") == 1 + gw.CHAT_RETRIES
    assert provider.calls.count("nemotron-lightning") == 1 + gw.CHAT_RETRIES
    assert len(env["sleeps"]) == 2 * gw.CHAT_RETRIES


def test_permanent_errors_are_not_retried_and_do_not_fall_back(env):
    def behaviour(spec, n):
        raise errors.BadRequest("bad", http_status=400)

    provider = install(env, behaviour)
    with pytest.raises(errors.NoModelAvailable):
        run(chat())
    assert provider.calls == ["nemotron-bolt"] and env["sleeps"] == []


def test_every_task_has_a_policy_and_embeddings_never_fall_back():
    assert set(policy.TASK_POLICIES) == set(ALL_TASKS)
    assert policy.policy_for(Task.SEMANTIC_EMBEDDING).fallback is False
    assert policy.policy_for("unknown").output_validation == "text"
    assert policy.policy_for(Task.SPEECH_SYNTHESIS).output_validation == "audio"


# --------------------------------------------------------------------------- #
# usage accounting
# --------------------------------------------------------------------------- #
def test_provider_reported_tokens_are_stored_as_reported(env):
    install(env, lambda s, n: ok("x", {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
                                 served="nvidia/nemotron-3.5-bolt-e4b"))
    r = run(chat())
    assert r.served_model == "nvidia/nemotron-3.5-bolt-e4b"
    (e,) = events()
    assert (e["prompt_tokens"], e["completion_tokens"], e["total_tokens"]) == (10, 5, 15)
    assert e["tokens_estimated"] is False and e["est_total_tokens"] is None and e["tokens_used"] == 15
    assert e["served_model"] == "nvidia/nemotron-3.5-bolt-e4b" and e["http_status"] == 200
    assert e["model"] == "nemotron-bolt" and e["provider"] == "nvidia" and e["task"] == Task.CLASSIFICATION


def test_missing_provider_usage_is_estimated_and_labelled_never_passed_off_as_reported(env):
    install(env, lambda s, n: ok("a reply of some length"))
    run(chat())
    (e,) = events()
    assert e["tokens_estimated"] is True and e["total_tokens"] is None and e["prompt_tokens"] is None
    assert e["est_total_tokens"] > 0 and e["tokens_used"] == e["est_total_tokens"]


def test_failures_record_status_retries_rate_limit_flag_and_the_fallback(env, caplog):
    def behaviour(spec, n):
        if spec.key == "nemotron-bolt":
            raise errors.RateLimited("429", http_status=429)
        return ok("from the fallback", {"prompt_tokens": 4, "completion_tokens": 2, "total_tokens": 6})

    install(env, behaviour)
    with caplog.at_level(logging.INFO, logger="vocabist.ai.gateway"):
        r = run(chat())
    assert r.model_key == "nemotron-lightning" and r.fallback_used and r.attempts[0]["reason"] == "rate_limited"
    evs = events()
    failed = [e for e in evs if not e["success"]]
    assert failed and all(e["rate_limited"] and e["http_status"] == 429 and e["error_code"] == "rate_limited"
                          for e in failed)
    served = [e for e in evs if e["success"]][0]
    assert served["model"] == "nemotron-lightning" and served["fallback"] is True and served["attempt"] == 1
    assert any("ai fallback" in m and "nemotron-lightning" in m for m in caplog.messages)
    # a call refused before inference (429) costs no tokens
    assert all(not e["tokens_used"] for e in failed)


def test_aggregate_keeps_reported_and_estimated_tokens_apart(env):
    toggles = {"n": 0}

    def behaviour(spec, n):
        toggles["n"] += 1
        if toggles["n"] % 2:
            return ok("with usage", {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15})
        return ok("without usage")

    install(env, behaviour)
    for _ in range(2):
        run(chat())
    agg = run(usage.aggregate())
    assert agg["total_tokens"] == 15                                   # unchanged meaning: reported only
    assert agg["tokens"]["reported"]["total"] == 15 and agg["tokens"]["reported"]["calls"] == 1
    assert agg["tokens"]["estimated"]["total"] > 0 and agg["tokens"]["estimated"]["calls"] == 1
    assert agg["tokens"]["estimated_call_share_pct"] == 50.0
    d = agg["by_model_detail"]["nemotron-bolt"]
    assert d["calls"] == 2 and d["success"] == 2 and d["total_tokens_reported"] == 15 and d["calls_estimated"] == 1
    assert agg["by_provider_detail"]["nvidia"]["calls"] == 2
    assert agg["by_task_detail"][Task.CLASSIFICATION]["success_rate"] == 100.0
    assert agg["estimated_cost"] == "Unavailable" and agg["pricing"]["actual_billed_cost"].startswith("unavailable")


def test_usage_records_hold_no_secrets_or_message_text(env):
    install(env, lambda s, n: ok("a private answer", {"total_tokens": 3}))
    run(gw.gateway.run_chat(Task.CLASSIFICATION, [{"role": "user", "content": "my secret prompt text"}]))
    blob = open(os.path.join(state_store._DIR, "usage.jsonl")).read()
    assert "secret prompt" not in blob and "private answer" not in blob and "test-key-not-real" not in blob


def test_cost_is_only_estimated_with_a_verified_price_and_reported_tokens(monkeypatch):
    assert pricing.estimate_cost("nemotron-bolt", 10, 5, tokens_estimated=False)["status"] == "unavailable"
    assert pricing.pricing_summary()["priced_models"] == []
    monkeypatch.setitem(pricing.PRICES, "x", {"currency": "USD", "input_per_million": 1.0,
                                              "output_per_million": 2.0})
    assert pricing.has_verified_price("x") is False                       # no source / verification date
    monkeypatch.setitem(pricing.PRICES, "x", {"currency": "USD", "input_per_million": 1.0, "output_per_million": 2.0,
                                              "source": "https://example.com/pricing", "verified_on": "2026-12-10"})
    est = pricing.estimate_cost("x", 1_000_000, 500_000, tokens_estimated=False)
    assert est["status"] == "estimated" and est["amount"] == 2.0 and "not a bill" in est["basis"]
    assert pricing.estimate_cost("x", 10, 5, tokens_estimated=True)["status"] == "unavailable"
    assert pricing.estimate_cost("x", None, None, tokens_estimated=False)["status"] == "unavailable"


# --------------------------------------------------------------------------- #
# token budgets
# --------------------------------------------------------------------------- #
def test_an_exhausted_budget_stops_before_any_provider_call(env):
    # H-1 atomic reservations: an attempt reserves its prompt estimate + max_tokens (here 1,503) and runs only if
    # that fits; the unused part is released, so 150 are charged and the second request (1,503 more) cannot fit
    asyncio.run(state_store.set_budget(Task.CLASSIFICATION, 1600))
    provider = install(env, lambda s, n: ok("x", {"prompt_tokens": 100, "completion_tokens": 50, "total_tokens": 150}))
    run(chat())
    assert len(provider.calls) == 1
    with pytest.raises(errors.BudgetExceeded) as e:
        run(chat())
    assert len(provider.calls) == 1                        # no second provider call
    assert e.value.code == "token_budget_exhausted" and isinstance(e.value, errors.NoModelAvailable)
    assert "resets at 00:00 UTC" in e.value.detail


def test_budget_survives_a_restart_because_it_is_seeded_from_the_usage_log(env):
    asyncio.run(state_store.set_budget(Task.CLASSIFICATION, 1600))
    provider = install(env, lambda s, n: ok("x", {"total_tokens": 150}))
    run(chat())
    budget.reset()                                         # simulate a process restart
    with pytest.raises(errors.BudgetExceeded):
        run(chat())
    assert len(provider.calls) == 1


def test_budgets_can_come_from_the_environment_and_be_removed(env):
    env["monkeypatch"].setenv("AI_TOKEN_BUDGET_CLASSIFICATION", "1520")     # 1,503 fits once, not after 50 more
    provider = install(env, lambda s, n: ok("x", {"total_tokens": 50}))
    run(chat())
    with pytest.raises(errors.BudgetExceeded):
        run(chat())
    env["monkeypatch"].delenv("AI_TOKEN_BUDGET_CLASSIFICATION")
    run(chat())                                            # no limit configured: allowed again
    assert len(provider.calls) == 2


def test_a_budget_for_one_task_does_not_limit_another(env):
    asyncio.run(state_store.set_budget(Task.TRANSLATION, 1))
    provider = install(env, lambda s, n: ok("x", {"total_tokens": 999}))
    run(chat())
    run(chat())
    assert len(provider.calls) == 2


def test_budget_status_reports_usage_and_source(env):
    asyncio.run(state_store.set_budget(Task.CLASSIFICATION, 2000))
    install(env, lambda s, n: ok("x", {"total_tokens": 40}))
    run(chat())
    cfg = run(state_store.load_config())
    rows = {r["task"]: r for r in run(budget.status(cfg, ALL_TASKS))}
    row = rows[Task.CLASSIFICATION]
    assert {k: row[k] for k in ("task", "daily_limit", "used_today", "remaining", "exhausted", "source")} == {
        "task": Task.CLASSIFICATION, "daily_limit": 2000, "used_today": 40, "remaining": 1960, "exhausted": False,
        "source": "admin"}
    assert row["reserved_now"] == 0 and row["version"] == 1
    assert rows[Task.TRANSLATION]["daily_limit"] is None and rows[Task.TRANSLATION]["source"] is None
    asyncio.run(state_store.set_budget(Task.CLASSIFICATION, 0))
    assert "budgets" in run(state_store.load_config()) and Task.CLASSIFICATION not in run(state_store.load_config())["budgets"]


def test_the_generation_engine_stops_instead_of_retrying_when_the_budget_is_spent():
    import vocab_generation
    kind, code = vocab_generation.classify_error(errors.BudgetExceeded("spent"))
    assert (kind, code) == ("fatal", "token_budget_exhausted")


# --------------------------------------------------------------------------- #
# embeddings: dimensions are never adjusted
# --------------------------------------------------------------------------- #
def test_embedding_of_the_wrong_width_is_rejected_not_truncated(env):
    provider = install(env, lambda s, n: {"vectors": [[0.1] * 1024], "usage": {}}, task=Task.SEMANTIC_EMBEDDING,
                       chain=("nemotron-embed-v2",))
    with pytest.raises(errors.NoModelAvailable):
        run(gw.gateway.run_embedding(["x"], input_type="query"))
    assert len(provider.calls) == 1
    assert events()[-1]["success"] is False and events()[-1]["error_code"] == "malformed_output"


def test_embedding_of_the_registered_width_passes_and_records_usage(env):
    install(env, lambda s, n: {"vectors": [UNIT, UNIT], "usage": {"prompt_tokens": 7, "total_tokens": 7},
                               "served_model": "nvidia/nemotron-3.5-embed-1b"},
            task=Task.SEMANTIC_EMBEDDING, chain=("nemotron-embed-v2",))
    r = run(gw.gateway.run_embedding(["a", "b"], input_type="passage"))
    assert len(r.data) == 2 and r.model_key == "nemotron-embed-v2" and not r.fallback_used
    assert events()[-1]["total_tokens"] == 7 and events()[-1]["served_model"] == "nvidia/nemotron-3.5-embed-1b"


def test_embedding_never_falls_back_to_another_model(env):
    def behaviour(spec, n):
        raise errors.TimeoutError_("slow")

    provider = install(env, behaviour, task=Task.SEMANTIC_EMBEDDING, chain=("nemotron-embed-v2",))
    with pytest.raises(errors.NoModelAvailable):
        run(gw.gateway.run_embedding(["x"], input_type="query", prefer_model="nemotron-embed-v2"))
    assert set(provider.calls) == {"nemotron-embed-v2"}


# --------------------------------------------------------------------------- #
# reranking: a provider capability that no task routes to
# --------------------------------------------------------------------------- #
def test_rerank_needs_a_named_rerank_model_that_an_admin_enabled(env):
    rankings = [{"index": 1, "logit": 2.0}, {"index": 0, "logit": -1.0}]
    provider = install(env, lambda s, n: {"rankings": rankings, "usage": {"total_tokens": 9}})
    with pytest.raises(errors.NoModelAvailable):                      # experimental: off by default
        run(gw.gateway.run_rerank("q", ["a", "b"], model_key="nemotron-rerank-1b"))
    with pytest.raises(errors.BadRequest):                            # not a rerank model
        run(gw.gateway.run_rerank("q", ["a", "b"], model_key="nemotron-bolt"))
    assert provider.calls == []
    run(state_store.update_model_state("nemotron-rerank-1b", {"enabled": True}))
    r = run(gw.gateway.run_rerank("q", ["a", "b"], model_key="nemotron-rerank-1b"))
    assert r.data == rankings and r.model_key == "nemotron-rerank-1b" and not r.fallback_used
    assert events()[-1]["task"] == "rerank" and events()[-1]["total_tokens"] == 9


def test_no_task_requires_reranking_so_the_router_never_picks_a_reranker():
    for t in ALL_TASKS:
        assert "rerank" != router.TASK_REQUIRED_CAPABILITY[t]
    for chain in router.DEFAULT_ROUTING.values():
        assert not any(registry.get_model(k).has("rerank") for k in chain)


# --------------------------------------------------------------------------- #
# NVIDIA provider adapter
# --------------------------------------------------------------------------- #
def _spec(**kw):
    base = dict(key="t", provider="nvidia", model_id="vendor/model", display_name="T",
                capabilities=["chat", "structured_output", "reasoning"], modality="text")
    base.update(kw)
    return registry.ModelSpec(base.pop("key"), base.pop("provider"), base.pop("model_id"), base.pop("display_name"),
                              base.pop("capabilities"), base.pop("modality"), **base)


def _capture_chat(monkeypatch, content='{"a":1}', model="vendor/model-served"):
    seen = {}

    async def fake_post(self, path, payload, timeout):
        seen.update(path=path, payload=payload, timeout=timeout)
        return {"model": model, "choices": [{"message": {"content": content}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 3, "completion_tokens": 2, "total_tokens": 5}}

    monkeypatch.setattr(nv.NvidiaProvider, "_post", fake_post)
    return seen


def test_provider_reports_the_model_that_actually_answered(monkeypatch):
    _capture_chat(monkeypatch)
    out = run(nv.NvidiaProvider().chat(_spec(), [{"role": "user", "content": "x"}]))
    assert out["served_model"] == "vendor/model-served" and out["usage"]["total_tokens"] == 5


def test_output_floor_gives_reasoning_models_headroom_without_lowering_larger_requests(monkeypatch):
    seen = _capture_chat(monkeypatch)
    spec = _spec(min_output_tokens=6000)
    run(nv.NvidiaProvider().chat(spec, [{"role": "user", "content": "x"}], max_tokens=1900))
    assert seen["payload"]["max_tokens"] == 6000
    run(nv.NvidiaProvider().chat(spec, [{"role": "user", "content": "x"}], max_tokens=8000))
    assert seen["payload"]["max_tokens"] == 8000
    run(nv.NvidiaProvider().chat(_spec(), [{"role": "user", "content": "x"}], max_tokens=1900))
    assert seen["payload"]["max_tokens"] == 1900


def test_the_nemotron_thinking_prompt_is_no_longer_sent_to_models_that_merely_have_the_reasoning_capability(monkeypatch):
    """Phase 1 sent 'detailed thinking off' to every JSON request of a model with the reasoning capability,
    including Inkling, Step and GLM. Now it needs the explicit per-model flag."""
    seen = _capture_chat(monkeypatch)
    msgs = [{"role": "user", "content": "x"}]
    run(nv.NvidiaProvider().chat(_spec(), msgs, expect_json=True))
    assert all("detailed thinking" not in str(m["content"]) for m in seen["payload"]["messages"])
    run(nv.NvidiaProvider().chat(_spec(system_thinking_off=True), msgs, expect_json=True))
    assert seen["payload"]["messages"][0] == {"role": "system", "content": "detailed thinking off"}
    run(nv.NvidiaProvider().chat(_spec(system_thinking_off=True), msgs, expect_json=False))
    assert all("detailed thinking" not in str(m["content"]) for m in seen["payload"]["messages"])


def test_request_params_such_as_reasoning_effort_reach_the_request(monkeypatch):
    seen = _capture_chat(monkeypatch)
    run(nv.NvidiaProvider().chat(_spec(request_params={"reasoning_effort": "low"}),
                                 [{"role": "user", "content": "x"}]))
    assert seen["payload"]["reasoning_effort"] == "low" and seen["payload"]["model"] == "vendor/model"


def test_provider_errors_carry_the_http_status_and_retry_after():
    with pytest.raises(errors.RateLimited) as e:
        nv._raise_for_status(429, "slow", {"retry-after": "7"})
    assert e.value.http_status == 429 and e.value.retry_after == 7.0
    with pytest.raises(errors.ProviderServerError) as e:
        nv._raise_for_status(503, "overloaded", {"Retry-After": "3"})
    assert e.value.http_status == 503 and e.value.retry_after == 3.0
    with pytest.raises(errors.AuthError) as e:
        nv._raise_for_status(401, "no")
    assert e.value.http_status == 401 and not e.value.fallbackable
    with pytest.raises(errors.ModelUnavailable) as e:
        nv._raise_for_status(410, "gone")
    assert e.value.http_status == 410 and e.value.fallbackable


def test_rerank_adapter_uses_the_verified_endpoint_and_sorts_best_first(monkeypatch):
    seen = {}

    async def fake_post_url(self, url, payload, timeout):
        seen.update(url=url, payload=payload, timeout=timeout)
        return {"rankings": [{"index": 1, "logit": -2.0}, {"index": 0, "logit": 3.5}, {"index": 2, "logit": 0.1}],
                "usage": {"total_tokens": 12}}

    monkeypatch.setattr(nv.NvidiaProvider, "_post_url", fake_post_url)
    spec = registry.get_model("nemotron-rerank-8b")
    out = run(nv.NvidiaProvider().rerank(spec, "what does fragile mean", ["a", "b", "c"]))
    assert seen["url"] == "https://ai.api.nvidia.com/v1/retrieval/nvidia/nemotron-3.5-rerank-8b/reranking"
    assert seen["payload"]["query"] == {"text": "what does fragile mean"}
    assert [p["text"] for p in seen["payload"]["passages"]] == ["a", "b", "c"]
    assert [r["index"] for r in out["rankings"]] == [0, 2, 1] and out["usage"] == {"total_tokens": 12}
    assert run(nv.NvidiaProvider().rerank(spec, "q", [])) == {"rankings": [], "usage": {}}


def test_rerank_response_without_rankings_is_malformed(monkeypatch):
    async def bad(self, url, payload, timeout):
        return {"oops": True}

    monkeypatch.setattr(nv.NvidiaProvider, "_post_url", bad)
    with pytest.raises(errors.MalformedOutput):
        run(nv.NvidiaProvider().rerank(registry.get_model("nemotron-rerank-1b"), "q", ["a"]))


def test_a_provider_without_rerank_says_so_instead_of_pretending():
    from ai.providers.base import BaseProvider
    with pytest.raises(errors.UnsupportedOperation):
        run(BaseProvider().rerank(registry.get_model("nemotron-rerank-1b"), "q", ["a"]))


def test_missing_key_is_a_configuration_error_and_the_key_never_appears_in_it(monkeypatch):
    monkeypatch.delenv("NVIDIA_API_KEY", raising=False)
    with pytest.raises(errors.ConfigurationError) as e:
        run(nv.NvidiaProvider()._post_url("https://example.com/x", {}, 5))
    assert "NVIDIA_API_KEY" in str(e.value)
    monkeypatch.setenv("NVIDIA_API_KEY", "nvapi-abcdef")
    with pytest.raises(errors.AIError) as e2:
        run(nv.NvidiaProvider()._post_url("http://127.0.0.1:9/x", {}, 1))      # refused connection
    assert "nvapi-abcdef" not in str(e2.value) and "nvapi-abcdef" not in repr(e2.value.detail)


# --------------------------------------------------------------------------- #
# Inkling 2 Mini through the real registry record and the real default chain
# --------------------------------------------------------------------------- #
def test_inkling_request_carries_reasoning_effort_and_the_output_floor(monkeypatch):
    seen = _capture_chat(monkeypatch, content='{"entries": []}')
    spec = registry.get_model("inkling-2-mini")
    run(nv.NvidiaProvider().chat(spec, [{"role": "user", "content": "x"}], expect_json=True, max_tokens=1900))
    p = seen["payload"]
    assert p["model"] == "thinkingmachines/inkling-2-mini" and p["reasoning_effort"] == "low"
    assert p["max_tokens"] == 6000 and seen["timeout"] == 60.0
    assert all("detailed thinking" not in str(m["content"]) for m in p["messages"])
    assert "chat_template_kwargs" not in p                       # that switch belongs to Nemotron models


def test_when_inkling_fails_vocabulary_generation_falls_back_down_the_chain_and_it_is_recorded(env, caplog):
    # Default order since 2026-12-14: Inkling 2 Mini -> Lightning -> Super VL (docs/ai/PR13_FINAL_RELEASE_READINESS.md).
    # Bolt is quarantined for vocabulary_generation (router.TASK_QUARANTINE) and is never called.
    def behaviour(spec, n):
        if spec.key in ("inkling-2-mini", "nemotron-lightning", "nemotron-bolt"):
            raise errors.TimeoutError_("slow")
        return ok('{"entries": []}', {"prompt_tokens": 400, "completion_tokens": 2600, "total_tokens": 3000},
                  served="nvidia/nemotron-3.5-super-vl-120b-a12b")

    provider = FakeProvider(behaviour)
    env["monkeypatch"].setattr(gw, "get_provider", lambda name: provider)        # default routing, no override
    with caplog.at_level(logging.INFO, logger="vocabist.ai.gateway"):
        r = run(gw.gateway.run_chat(Task.VOCABULARY_GENERATION, [{"role": "user", "content": "x"}], expect_json=True))
    assert provider.calls == ["inkling-2-mini", "nemotron-lightning", "nemotron-super-vl"]
    assert r.model_key == "nemotron-super-vl" and r.fallback_used is True
    assert [a["reason"] for a in r.attempts] == ["timeout", "timeout"]
    assert r.served_model == "nvidia/nemotron-3.5-super-vl-120b-a12b"
    served = [e for e in events() if e["success"]][0]
    assert served["model"] == "nemotron-super-vl" and served["fallback"] is True and served["attempt"] == 2
    assert served["total_tokens"] == 3000
    assert any("ai fallback" in m and "nemotron-super-vl" in m for m in caplog.messages)


# --------------------------------------------------------------------------- #
# Safe logging and error handling
# --------------------------------------------------------------------------- #
def test_a_key_echoed_in_a_provider_error_body_is_redacted_before_it_is_stored():
    fake = "nvapi-" + "A1b2C3d4E5f6G7h8I9j0"                  # synthetic, assembled at run time
    with pytest.raises(errors.AuthError) as e:
        nv._raise_for_status(401, f'invalid key {fake} / header Authorization: Bearer abcdef0123456789xyz', {})
    assert fake not in e.value.detail and "abcdef0123456789xyz" not in e.value.detail
    assert "[redacted]" in e.value.detail


def test_no_logging_call_in_the_ai_package_or_admin_routes_can_emit_a_credential_or_a_prompt():
    """Static check: every logger call in backend/ai and admin_routes.py avoids headers, payloads, messages and key
    material in its arguments."""
    import ast
    banned = ("headers", "authorization", "payload", "messages", "api_key", "apikey", "password", "secret", "bearer")
    files = []
    for dirpath, _dirs, names in os.walk(os.path.join(BACKEND, "ai")):
        files += [os.path.join(dirpath, n) for n in names if n.endswith(".py")]
    files.append(os.path.join(BACKEND, "admin_routes.py"))
    checked = 0
    for path in files:
        src = open(path, encoding="utf-8").read()
        for node in ast.walk(ast.parse(src)):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                    and node.func.attr in ("debug", "info", "warning", "error", "exception", "critical")
                    and isinstance(node.func.value, (ast.Name, ast.Call, ast.Attribute))
                    and "log" in ast.get_source_segment(src, node.func.value).lower()):
                text = (ast.get_source_segment(src, node) or "").lower()
                checked += 1
                for word in banned:
                    assert word not in text, f"{os.path.relpath(path, BACKEND)}:{node.lineno} logs '{word}'"
    assert checked >= 5          # the gateway and the admin routes do log; the check is not vacuous
