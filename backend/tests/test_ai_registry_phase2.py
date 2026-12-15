"""Phase 2 model registry: authoritative metadata, lifecycle, routing guards and benchmark evidence.

OFFLINE / MOCKED: no network, no API key, no database. The evidence tests compare the registry's
benchmark figures with the committed Phase 1 artifacts, so a number cannot be typed into the
registry or the admin API without being in a run's output.
"""
import json
import os
import sys

BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BACKEND)
sys.path.insert(0, os.path.join(BACKEND, "tools"))

import pytest  # noqa: E402

from ai import benchmark_summary, registry, router  # noqa: E402
from ai.schemas import ALL_TASKS, Capability, Lifecycle, Task, TASK_REQUIRED_CAPABILITY  # noqa: E402

PHASE1 = os.path.join(BACKEND, "benchmarks", "phase1")

# the registry keys that existed before Phase 2, with the provider ids they must keep (existing
# database rows, usage records and admin overrides refer to them)
PRE_PHASE2 = {
    "nemotron-lightning": "nvidia/nemotron-3.5-lightning-30b-a3b",
    "nemotron-bolt": "nvidia/nemotron-3.5-bolt-e4b",
    "nemotron-super-vl": "nvidia/nemotron-3.5-super-vl-120b-a12b",
    "nemotron-embed-v2": "nvidia/nemotron-3.5-embed-1b",
    "nemotron-embed": "nvidia/nemotron-3-embed-1b",
    "riva-translate": "nvidia/riva-translate-4b-instruct-v2",
    "magpie-tts": "877104f7-e885-42b9-8de8-f6e4c6303969",
    "kimi-k3": "moonshotai/kimi-k3",
    "gpt-oss-20b": "openai/gpt-oss-20b",
    "nemotron-super": "nvidia/nemotron-3-super-120b-a12b",
    "muse-glimmer": "meta/muse-glimmer-30b",
}
EXPERIMENTAL = {"nemotron-ultra", "nemotron-nano-omni", "nemotron-embed-8b", "nemotron-rerank-1b",
                "nemotron-rerank-8b", "nemotron-content-safety"}


def _specs():
    return registry.all_models()


def test_existing_keys_and_provider_ids_are_preserved():
    for key, model_id in PRE_PHASE2.items():
        spec = registry.get_model(key)
        assert spec is not None and spec.model_id == model_id, key


def test_there_is_one_definition_per_model_id():
    ids = [s.model_id for s in _specs()]
    assert len(ids) == len(set(ids)), "a provider model id is registered twice"
    keys = [s.key for s in _specs()]
    assert len(keys) == len(set(keys))


def test_every_model_states_its_family_lifecycle_and_endpoint():
    for s in _specs():
        assert s.family, s.key
        assert s.endpoint_type in ("chat_completions", "embeddings", "rerank", "nvcf_grpc_tts"), s.key
        assert s.api_compat in ("openai", "nvidia_retrieval", "nvcf_grpc"), s.key
        assert s.lifecycle in (Lifecycle.ACTIVE, Lifecycle.INACTIVE, Lifecycle.EXPERIMENTAL, Lifecycle.RETIRED), s.key
        pub = s.to_public()
        for field in ("family", "lifecycle", "endpoint_type", "api_compat", "routable", "structured_output",
                      "json_mode", "tool_calling", "vision", "audio_input", "audio_output", "embedding_dims",
                      "rate_limit", "fallback_eligible", "benchmark_score", "benchmark_date", "latency_ms",
                      "reliability", "free_tier", "context_tokens", "max_output_tokens"):
            assert field in pub, (s.key, field)
        json.dumps(pub)                      # the admin API serialises it


def test_retired_models_stay_registered_and_unroutable():
    retired = {k for k in PRE_PHASE2 if registry.get_model(k).retired}
    assert retired == {"kimi-k3", "gpt-oss-20b", "nemotron-super", "muse-glimmer", "nemotron-embed"}
    for k in retired:
        s = registry.get_model(k)
        assert s.lifecycle == Lifecycle.RETIRED and not s.routable and not s.fallback_eligible
        assert registry.merge_state(s, {k: {"enabled": True}})["enabled"] is False


def test_experimental_models_are_off_by_default_and_in_no_default_route():
    assert {s.key for s in _specs() if s.experimental} == EXPERIMENTAL
    in_routes = {k for chain in router.DEFAULT_ROUTING.values() for k in chain}
    for key in EXPERIMENTAL:
        s = registry.get_model(key)
        assert s.enabled is False and s.lifecycle == Lifecycle.EXPERIMENTAL, key
        assert key not in in_routes, f"{key} must not be in a default route"
        assert registry.is_enabled(s, {}) is False


def test_embed_8b_is_blocked_because_its_vectors_do_not_fit_the_stored_column():
    s = registry.get_model("nemotron-embed-8b")
    assert s.embedding_dims == 4096 and s.routing_blockers and not s.routable
    # even if an admin config says enabled, the registry refuses
    assert registry.is_enabled(s, {"nemotron-embed-8b": {"enabled": True}}) is False
    assert registry.merge_state(s, {"nemotron-embed-8b": {"enabled": True}})["enabled"] is False
    problems = router.validate_chain(Task.SEMANTIC_EMBEDDING, ["nemotron-embed-8b"])
    assert problems and any("4096" in p for p in problems)
    # and the active production embedding identity is untouched
    assert registry.ACTIVE_EMBEDDING_KEY == "nemotron-embed-v2"
    assert registry.get_model("nemotron-embed-v2").embedding_dims == 2048


def test_embedding_dimensions_agree_with_the_stored_identities():
    for key, (_model, _version, dims) in registry.EMBEDDING_IDENTITIES.items():
        assert registry.get_model(key).embedding_dims == dims, key


def test_no_unverified_specification_is_claimed():
    """context window, max output and JSON-mode are only set with a verification date; the models whose
    hosted endpoint could not be verified are not registered at all."""
    for s in _specs():
        if any(v is not None for v in (s.context_tokens, s.max_output_tokens, s.json_mode)):
            assert s.verified_on, s.key
    registered = {s.model_id for s in _specs()}
    for model_id in ("nvidia/nemotron-3.5-parse", "nvidia/nemotron-transcribe", "fastino/gliner2-pii"):
        assert model_id not in registered, model_id


def test_public_views_contain_no_credentials(monkeypatch):
    monkeypatch.setenv("NVIDIA_API_KEY", "nvapi-test-secret-value")
    blob = json.dumps([registry.merge_state(s, {}) for s in _specs()])
    assert "nvapi-test-secret-value" not in blob and "Bearer" not in blob


def test_provider_endpoints_never_carry_credentials(monkeypatch):
    pw, qv = "hunt" + "er2", "abc" + "123"                  # synthetic, assembled at run time
    monkeypatch.setenv("NVIDIA_API_BASE_URL", f"https://user:{pw}@example.com:8443/v1?api_key={qv}")
    blob = json.dumps(registry.provider_endpoints("nvidia"))
    assert pw not in blob and qv not in blob and "user" not in blob.replace("example", "")
    assert "example.com:8443/v1" in blob
    assert registry.provider_endpoints("other") == []


# --------------------------------------------------------------------------- #
# Routing validation
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("task,chain,needle", [
    ("nope", ["nemotron-bolt"], "unknown task"),
    (Task.CLASSIFICATION, [], "empty"),
    (Task.CLASSIFICATION, ["nemotron-bolt", "nemotron-bolt"], "more than once"),
    (Task.CLASSIFICATION, ["not-a-model"], "not a registered model"),
    (Task.CLASSIFICATION, ["gpt-oss-20b"], "retired"),
    (Task.CLASSIFICATION, ["nemotron-rerank-8b"], "capability"),
    (Task.TRANSLATION, ["nemotron-embed-v2"], "capability"),
    (Task.SEMANTIC_EMBEDDING, ["nemotron-embed-v2", "nemotron-embed"], "retired"),
    (Task.CLASSIFICATION, ["nemotron-bolt"] * 7, "at most"),
])
def test_validate_chain_rejects(task, chain, needle):
    problems = router.validate_chain(task, chain)
    assert problems and any(needle in p for p in problems), problems


def test_validate_chain_accepts_good_chains_including_an_enabled_experimental_chat_model():
    assert router.validate_chain(Task.CLASSIFICATION, ["nemotron-bolt", "nemotron-lightning"]) == []
    assert router.validate_chain(Task.VOCABULARY_GENERATION, ["nemotron-ultra", "nemotron-lightning"]) == []
    assert router.validate_chain(Task.VOCABULARY_ENRICHMENT, ["nemotron-ultra", "nemotron-bolt"]) == []
    assert router.validate_chain(Task.SEMANTIC_EMBEDDING, ["nemotron-embed-v2"]) == []


def test_embedding_routes_take_exactly_one_known_identity():
    extra = registry.ModelSpec("test-embed-x", "nvidia", "test/embed-x", "Test embed", [Capability.EMBEDDING],
                               registry.Modality.EMBEDDING, family="Test")
    registry._MODELS[extra.key] = extra
    try:
        # two embedding models in one route would mix vector spaces
        assert any("exactly one" in p for p in router.validate_chain(
            Task.SEMANTIC_EMBEDDING, ["nemotron-embed-v2", "test-embed-x"]))
        # a model with no stored identity cannot become the active embedding model
        assert any("no stored embedding identity" in p for p in router.validate_chain(
            Task.SEMANTIC_EMBEDDING, ["test-embed-x"]))
    finally:
        registry._MODELS.pop(extra.key, None)
    assert router.validate_chain(Task.SEMANTIC_EMBEDDING, ["nemotron-embed-v2"]) == []


def test_supported_tasks_follow_capabilities():
    assert Task.SEMANTIC_EMBEDDING in router.supported_tasks("nemotron-embed-v2")
    assert Task.CLASSIFICATION not in router.supported_tasks("nemotron-embed-v2")
    assert router.supported_tasks("kimi-k3") == []                      # retired
    assert router.supported_tasks("nemotron-embed-8b") == []            # blocked
    assert router.supported_tasks("nemotron-rerank-1b") == []           # no task needs reranking
    for t in router.supported_tasks("nemotron-ultra"):
        assert registry.get_model("nemotron-ultra").has(TASK_REQUIRED_CAPABILITY[t])


def test_routing_view_reports_policy_timeouts_and_roles():
    rows = {r["task"]: r for r in router.routing_view({})}
    assert set(rows) == set(ALL_TASKS)
    gen = rows[Task.VOCABULARY_GENERATION]
    assert [c["key"] for c in gen["chain_detail"]] == ["inkling-2-mini", "nemotron-lightning", "nemotron-super-vl"]
    assert gen["chain_detail"][0]["role"] == "primary" and gen["chain_detail"][1]["role"] == "fallback"
    assert all(c["timeout_s"] for c in gen["chain_detail"])
    assert gen["policy"]["output_validation"] == "json" and gen["default_chain"] == gen["chain"]
    emb = rows[Task.SEMANTIC_EMBEDDING]["policy"]
    assert emb["fallback"] is False and emb["output_validation"] == "vector"


def test_default_vocabulary_route_follows_the_routing_experiment():
    ev = {k: benchmark_summary.effective(registry.get_model(k).model_id, k) for k in
          ("nemotron-super-vl", "nemotron-bolt", "inkling-2-mini", "nemotron-lightning")}
    order = router.DEFAULT_ROUTING[Task.VOCABULARY_GENERATION]
    # Bolt (second until 2026-12-13) is quarantined for this task: its hosted function is degraded.
    # Inkling first and Super VL last since the routing experiment of 2026-12-14 (run 49270403542; configuration B
    # against the old Super VL-first order A and A with a 429 cooldown, C; docs/ai/PR13_FINAL_RELEASE_READINESS.md).
    assert order == ["inkling-2-mini", "nemotron-lightning", "nemotron-super-vl"]
    assert router.quarantined(Task.VOCABULARY_GENERATION, "nemotron-bolt")
    # the primary has a valid-output rate at least as good as the model it replaced (judge-independent measure)
    rate = {k: v["output_reliability"]["valid_output"] / v["output_reliability"]["valid_output_of"] for k, v in ev.items()}
    assert rate["inkling-2-mini"] >= rate["nemotron-super-vl"]
    # Lightning has the worst valid-output rate of the chain and is never the primary
    assert ev["nemotron-lightning"]["output_reliability"]["valid_output"] == 6
    assert all(rate[k] > rate["nemotron-lightning"] for k in ("nemotron-super-vl", "nemotron-bolt", "inkling-2-mini"))
    assert order[0] != "nemotron-lightning"


def test_inkling_record_carries_the_two_settings_the_closure_runs_found_and_both_reach_the_request():
    s = registry.get_model("inkling-2-mini")
    assert s.model_id == "thinkingmachines/inkling-2-mini" and s.lifecycle == Lifecycle.ACTIVE and s.routable
    assert s.request_params == {"reasoning_effort": "low"} and s.min_output_tokens == 6000
    assert s.system_thinking_off is False and "reasoning" not in s.capabilities       # no Nemotron-only prompt
    assert s.json_mode is True and s.verified_on == "2026-12-10"
    pub = s.to_public()
    assert pub["benchmark_score"]["value"] == 93.4 and pub["benchmark_date"] == "2026-12-10"
    assert pub["benchmark"]["evidence_source"].startswith("closure run")
    # the full run measured it under the faulty configuration: that result is kept, not hidden
    assert pub["benchmark"]["full_run_vocabulary"]["score"] == 0.0
    assert pub["reliability"]["valid_output"] == 12 and pub["reliability"]["valid_output_of"] == 12
    assert 5000 < pub["latency_ms"]["median"] < 20000


def test_inkling_evidence_equals_the_committed_closure_artifacts():
    with open(os.path.join(PHASE1, "results_targeted_followup.json")) as f:
        followup = json.load(f)
    with open(os.path.join(PHASE1, "results_targeted.json")) as f:
        targeted = json.load(f)
    mini = "thinkingmachines/inkling-2-mini"
    stage = followup["stage1"][mini]["score"]
    ev = benchmark_summary.effective(mini, "inkling-2-mini")
    assert ev["vocabulary"]["score"] == stage["score"] == 93.4
    assert (ev["vocabulary"]["new_unique"], ev["vocabulary"]["expected"]) == (stage["new_unique"], stage["expected"])
    # default effort used the whole budget on reasoning: the evidence for adding reasoning_effort
    base = followup["baseline"][mini]
    assert base["params"] == {} and base["score"]["calls_ok"] == 0
    assert all(c["usage"]["completion"] == 6000 for smp in base["samples"] for c in smp["calls"])
    closure = benchmark_summary.closure_for(mini)
    assert closure["default_effort"]["calls_ok"] == 0 and closure["stage1_12"]["calls_ok"] == 12
    assert {r["config"] for r in targeted["reasoning"][mini]["runs"]} == {"effort-none", "effort-low", "effort-low-cap6000"}


def test_models_that_were_rejected_are_documented_but_not_registered():
    registered = {s.model_id for s in _specs()}
    for model_id in ("stepfun-ai/step-5-preview", "thinkingmachines/inkling-2-small", "z-ai/glm-5.3-flash",
                     "minimaxai/minimax-m3.1-flash", "moonshotai/kimi-k3.1-pro"):
        assert model_id not in registered, model_id
        verdict = benchmark_summary.closure_for(model_id)
        assert verdict is not None, model_id                              # but the evidence for the decision is kept
    assert benchmark_summary.closure_for("minimaxai/minimax-m3.1-flash")["third_party"]["verdict"] == "FAILED_TIMEOUT"
    assert benchmark_summary.closure_for("moonshotai/kimi-k3.1-pro")["third_party"]["verdict"] == "INTERMITTENT"


# --------------------------------------------------------------------------- #
# Benchmark evidence is derived from the committed run artifacts
# --------------------------------------------------------------------------- #
def test_benchmark_summary_file_is_what_the_generator_derives():
    import ai_benchmark_summary as gen
    assert gen.OUT.read_text() == gen.render(), "run: python tools/ai_benchmark_summary.py"


def test_registry_scores_equal_the_committed_results():
    with open(os.path.join(PHASE1, "results.json")) as f:
        results = json.load(f)
    pub = {k: registry.get_model(k).to_public() for k in ("nemotron-super-vl", "nemotron-bolt", "nemotron-lightning",
                                                          "riva-translate", "nemotron-embed-v2", "nemotron-ultra",
                                                          "nemotron-embed-8b", "nemotron-rerank-8b")}
    v = results["vocabulary"]
    assert pub["nemotron-super-vl"]["benchmark_score"]["value"] == v["nemotron-super-vl"]["stage2"]["score"] == 88.6
    assert pub["nemotron-bolt"]["benchmark_score"]["value"] == v["nemotron-bolt"]["stage2"]["score"] == 88.3
    assert pub["nemotron-lightning"]["benchmark_score"]["value"] == v["nemotron-lightning"]["stage1"]["score"] == 68.0
    ultra = v["bench:nvidia/nemotron-3-ultra-550b-a55b"]["stage2"]["score"]
    assert pub["nemotron-ultra"]["benchmark_score"]["value"] == ultra == 91.7
    assert pub["riva-translate"]["benchmark_score"]["value"] == results["translation"]["riva-translate"]["chrf"]
    assert pub["nemotron-embed-v2"]["benchmark_score"]["value"] == results["embeddings"]["nvidia/nemotron-3.5-embed-1b"]["mrr"]
    assert pub["nemotron-embed-8b"]["benchmark"]["embedding"]["dims"] == 4096
    assert pub["nemotron-rerank-8b"]["benchmark_score"]["value"] == results["reranking"]["nvidia/nemotron-3.5-rerank-8b"]["mrr"]
    assert pub["nemotron-super-vl"]["benchmark_date"] == "2026-12-10"


def test_registry_latency_is_the_corrected_network_latency_not_the_limiter_inflated_one():
    with open(os.path.join(PHASE1, "latency_corrected.json")) as f:
        corrected = json.load(f)["per_model_ms"]
    riva = registry.get_model("riva-translate").to_public()["latency_ms"]
    assert riva["median"] == corrected["nvidia/riva-translate-4b-instruct-v2"]["median"] < 1000
    assert riva["median"] != 3006                       # the published, pacing-inflated figure


def test_reliability_counts_come_from_the_call_log():
    with open(os.path.join(PHASE1, "calls.json")) as f:
        calls = json.load(f)
    bolt = [c for c in calls if c.get("model") == "nvidia/nemotron-3.5-bolt-e4b" and c.get("kind") in ("http", "http-direct")]
    rel = registry.get_model("nemotron-bolt").to_public()["reliability"]
    assert (rel["http_calls"], rel["http_ok"]) == (len(bolt), sum(1 for c in bolt if c.get("status") == 200))
    assert (rel["valid_output"], rel["valid_output_of"]) == (30, 30)          # stage 2: 30 of 30 usable answers


def test_models_without_a_measured_score_report_none_not_zero():
    # muse-glimmer was only probed (HTTP 410): evidence of availability, no score
    pub = registry.get_model("muse-glimmer").to_public()
    assert pub["benchmark_score"] is None
    assert pub["benchmark"]["availability"]["http"] == 410
    assert registry.get_model("nemotron-lightning").to_public()["benchmark_score"]["value"] == 68.0
    assert benchmark_summary.for_model("does/not-exist") is None
    assert benchmark_summary.run_info()["main_run"]["id"] == "48598650133"
