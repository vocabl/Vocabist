"""Offline reliability tests for the AI Gateway, registry and routing (no network).

Covers: no retired model in any route, retired models cannot be resurrected by
persisted admin state, admin status reporting, capability-compatible fallbacks,
bounded transient-error retry, per-model timeouts, Nemotron 3.5 thinking switch,
and the dictionary fallback routed through the gateway.
"""
import asyncio
import importlib
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("NVIDIA_API_KEY", "test-key-not-real")

import pytest  # noqa: E402

from ai import registry, router  # noqa: E402
from ai.errors import (  # noqa: E402
    MalformedOutput, ModelUnavailable, NoModelAvailable, ProviderServerError, RateLimited, TimeoutError_,
)
from ai.providers import nvidia as nv  # noqa: E402
from ai.schemas import ALL_TASKS, TASK_REQUIRED_CAPABILITY, ModelStatus, Task  # noqa: E402

gw_mod = importlib.import_module("ai.gateway")
RETIRED = {"kimi-k3", "gpt-oss-20b", "nemotron-super", "muse-glimmer", "nemotron-embed"}
UNIT = [1.0 / 2048 ** 0.5] * 2048


# --------------------------------------------------------------------------- #
# Routing hygiene
# --------------------------------------------------------------------------- #
def test_verified_retirements_are_flagged():
    for key in RETIRED:
        assert registry.get_model(key).retired, key
    live = {s.key for s in registry.all_models() if not s.retired}
    assert {"nemotron-lightning", "nemotron-bolt", "nemotron-super-vl",
            "nemotron-embed-v2", "riva-translate", "magpie-tts"} <= live


@pytest.mark.parametrize("task", ALL_TASKS)
def test_default_chains_contain_only_live_capable_models(task):
    chain = router.DEFAULT_ROUTING[task]
    assert chain, task
    for key in chain:
        spec = registry.get_model(key)
        assert spec is not None, (task, key)
        assert not spec.retired, (task, key)
        assert spec.has(TASK_REQUIRED_CAPABILITY[task]), (task, key)


@pytest.mark.parametrize("task", ALL_TASKS)
def test_every_route_is_nvidia_only(task):
    # NVIDIA-hosted inference is the only provider; no route may reference another.
    assert all(registry.get_model(k).provider == "nvidia" for k in router.DEFAULT_ROUTING[task]), task


def test_embedding_route_is_single_v2_model():
    assert router.DEFAULT_ROUTING[Task.SEMANTIC_EMBEDDING] == [registry.ACTIVE_EMBEDDING_KEY] == ["nemotron-embed-v2"]


def test_retired_model_cannot_be_resurrected_by_persisted_state():
    cfg = {"models": {"muse-glimmer": {"enabled": True}, "kimi-k3": {"enabled": True}},
           "routing": {Task.MULTIMODAL_LEARNING: {"chain": ["muse-glimmer", "kimi-k3", "nemotron-super-vl"],
                                                  "enabled": True}}}
    keys = [s.key for s in router.resolve_chain(Task.MULTIMODAL_LEARNING, cfg)]
    assert keys == ["nemotron-super-vl"]
    assert not registry.is_enabled(registry.get_model("muse-glimmer"), cfg["models"])
    # prefer_model cannot force a retired model either
    keys = [s.key for s in router.resolve_chain(Task.VOCABULARY_GENERATION, {}, prefer_model="gpt-oss-20b")]
    assert "gpt-oss-20b" not in keys


def test_admin_view_reports_retirement():
    view = registry.merge_state(registry.get_model("kimi-k3"), {"kimi-k3": {"enabled": True, "status": "AVAILABLE"}})
    assert view["status"] == ModelStatus.UNAVAILABLE and view["enabled"] is False
    assert "retired by provider" in view["status_reason"] and view["retired"]
    rv = {r["task"]: r for r in router.routing_view(
        {"routing": {Task.CLASSIFICATION: {"chain": ["gpt-oss-20b", "nemotron-bolt"], "enabled": True}}})}
    assert rv[Task.CLASSIFICATION]["retired_models"] == ["gpt-oss-20b"]
    assert "gpt-oss-20b" in rv[Task.CLASSIFICATION]["invalid_models"]


def test_admin_routes_reject_retired_models():
    src = (Path(__file__).resolve().parents[1] / "admin_routes.py").read_text(encoding="utf-8")
    assert "ai_router.is_retired(k)" in src and "status_code=409" in src


# --------------------------------------------------------------------------- #
# Provider: thinking switch + per-model timeout
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("key", ["nemotron-lightning", "nemotron-bolt", "nemotron-super-vl"])
def test_nemotron_35_text_models_disable_thinking(monkeypatch, key):
    seen = {}

    async def fake_post(self, path, payload, timeout):
        seen.update(payload=payload, timeout=timeout)
        return {"choices": [{"message": {"content": '{"a":1}'}, "finish_reason": "stop"}], "usage": {}}

    monkeypatch.setattr(nv.NvidiaProvider, "_post", fake_post)
    spec = registry.get_model(key)
    asyncio.run(nv.NvidiaProvider().chat(spec, [{"role": "user", "content": "x"}], expect_json=True))
    assert seen["payload"]["chat_template_kwargs"] == {"enable_thinking": False}
    # the legacy system-prompt hack is NOT used when the template switch exists
    assert all("detailed thinking off" not in str(m.get("content")) for m in seen["payload"]["messages"])
    assert seen["timeout"] == spec.timeout_s


def test_embedding_timeout_is_model_specific(monkeypatch):
    seen = {}

    async def fake_post(self, path, payload, timeout):
        seen["timeout"] = timeout
        return {"data": [{"embedding": UNIT}], "usage": {}}

    monkeypatch.setattr(nv.NvidiaProvider, "_post", fake_post)
    asyncio.run(nv.NvidiaProvider().embed(registry.get_model("nemotron-embed-v2"), ["x"], input_type="query"))
    assert seen["timeout"] == 30.0


# --------------------------------------------------------------------------- #
# Gateway retry / fallback behaviour
# --------------------------------------------------------------------------- #
def _patch(monkeypatch, chain_task, chain, behaviour):
    from ai import state_store, usage
    events, calls = [], []

    async def cfg():
        return {"models": {}, "routing": {chain_task: {"chain": chain, "enabled": True}}}

    async def rec(**k):
        events.append((k["model"], k["success"], k.get("error_code")))

    async def noop(*a, **k):
        return None

    async def no_sleep(*a, **k):
        return None

    class P:
        async def chat(self, spec, messages, **kw):
            calls.append(spec.key)
            return behaviour(spec, len([c for c in calls if c == spec.key]))

        async def embed(self, spec, inputs, input_type="passage"):
            calls.append(spec.key)
            return behaviour(spec, len([c for c in calls if c == spec.key]))

    monkeypatch.setattr(state_store, "load_config", cfg)
    monkeypatch.setattr(state_store, "update_model_state", noop)
    monkeypatch.setattr(usage, "record", rec)
    monkeypatch.setattr(gw_mod, "get_provider", lambda name: P())
    monkeypatch.setattr(gw_mod.asyncio, "sleep", no_sleep)
    return events, calls


def test_rate_limit_is_retried_on_same_model_then_succeeds(monkeypatch):
    def b(spec, n):
        if n == 1:
            raise RateLimited("429")
        return {"text": '{"ok":true}', "usage": {}}
    events, calls = _patch(monkeypatch, Task.CLASSIFICATION, ["nemotron-bolt", "nemotron-lightning"], b)
    res = asyncio.run(gw_mod.gateway.run_json(Task.CLASSIFICATION, [{"role": "user", "content": "x"}]))
    assert calls == ["nemotron-bolt", "nemotron-bolt"] and res.model_key == "nemotron-bolt"
    assert res.fallback_used is False
    assert ("nemotron-bolt", False, "rate_limited") in events and ("nemotron-bolt", True, None) in events


def test_persistent_5xx_falls_back_after_bounded_retries(monkeypatch):
    def b(spec, n):
        if spec.key == "nemotron-bolt":
            raise ProviderServerError("503")
        return {"text": '{"ok":true}', "usage": {}}
    events, calls = _patch(monkeypatch, Task.CLASSIFICATION, ["nemotron-bolt", "nemotron-lightning"], b)
    res = asyncio.run(gw_mod.gateway.run_json(Task.CLASSIFICATION, [{"role": "user", "content": "x"}]))
    assert calls.count("nemotron-bolt") == 1 + gw_mod.CHAT_RETRIES
    assert res.model_key == "nemotron-lightning" and res.fallback_used is True


@pytest.mark.parametrize("exc", [TimeoutError_("t"), MalformedOutput("m"), ModelUnavailable("410")])
def test_non_transient_errors_are_not_retried(monkeypatch, exc):
    def b(spec, n):
        if spec.key == "nemotron-bolt":
            raise exc
        return {"text": '{"ok":true}', "usage": {}}
    _, calls = _patch(monkeypatch, Task.CLASSIFICATION, ["nemotron-bolt", "nemotron-lightning"], b)
    res = asyncio.run(gw_mod.gateway.run_json(Task.CLASSIFICATION, [{"role": "user", "content": "x"}]))
    assert calls == ["nemotron-bolt", "nemotron-lightning"] and res.model_key == "nemotron-lightning"


def test_embedding_retries_transient_errors_without_fallback(monkeypatch):
    def b(spec, n):
        if n <= 2:
            raise RateLimited("429")
        return {"vectors": [UNIT], "usage": {}}
    _, calls = _patch(monkeypatch, Task.SEMANTIC_EMBEDDING, ["nemotron-embed-v2"], b)
    res = asyncio.run(gw_mod.gateway.run_embedding(["x"], input_type="query"))
    assert calls == ["nemotron-embed-v2"] * 3 and res.model_key == "nemotron-embed-v2"


def test_embedding_gives_up_after_retry_budget(monkeypatch):
    def b(spec, n):
        raise ProviderServerError("503")
    _, calls = _patch(monkeypatch, Task.SEMANTIC_EMBEDDING, ["nemotron-embed-v2", "nemotron-embed"], b)
    with pytest.raises(NoModelAvailable):
        asyncio.run(gw_mod.gateway.run_embedding(["x"], input_type="query"))
    assert calls == ["nemotron-embed-v2"] * (1 + gw_mod.EMBED_RETRIES)   # never the v1 model


def test_malformed_json_falls_back_to_next_model(monkeypatch):
    def b(spec, n):
        if spec.key == "nemotron-lightning":
            return {"text": "Here's a thinking process: ...", "usage": {}}
        return {"text": '{"words":[]}', "usage": {}}
    events, calls = _patch(monkeypatch, Task.VOCABULARY_GENERATION, ["nemotron-lightning", "nemotron-super-vl"], b)
    res = asyncio.run(gw_mod.gateway.run_json(Task.VOCABULARY_GENERATION, [{"role": "user", "content": "x"}]))
    assert res.model_key == "nemotron-super-vl" and ("nemotron-lightning", False, "malformed_output") in events


# --------------------------------------------------------------------------- #
# Direct provider calls outside the gateway
# --------------------------------------------------------------------------- #
def test_server_ai_paths_use_the_gateway():
    src = (Path(__file__).resolve().parents[1] / "server.py").read_text(encoding="utf-8")
    body = src[src.index("async def ai_define"):src.index("async def dictionary_lookup")]
    assert "ai_gateway.run_json" in body and "LlmChat" not in body
    tts = src[src.index("async def make_tts"):src.index('@api.get("/tts/{key}.{ext}")')]
    assert "ai_gateway.run_speech" in tts and "is_wav" in tts


def test_no_direct_provider_sdk_anywhere_in_backend():
    """Every chat / embedding / speech call goes through ai.gateway, and no
    Emergent integration remains anywhere in backend code or dependencies."""
    root = Path(__file__).resolve().parents[1]
    offenders = []
    for p in root.rglob("*.py"):
        if "tests" in p.parts or "__pycache__" in p.parts:
            continue
        txt = p.read_text(encoding="utf-8", errors="replace")
        for needle in ("from emergentintegrations", "import emergentintegrations", "LlmChat(",
                       "OpenAITextToSpeech", "import litellm", "from litellm", "from openai import",
                       "EMERGENT_LLM_KEY", "emergentagent.com", "providers.emergent"):
            if needle in txt:
                offenders.append(f"{p.relative_to(root)}: {needle}")
    assert offenders == []
    for req_file in ("requirements.txt", "requirements-dev.txt"):
        req = (root / req_file).read_text(encoding="utf-8").lower()
        assert "emergent" not in req and "litellm" not in req, req_file
    assert {s.provider for s in registry.all_models()} == {"nvidia"}


# --------------------------------------------------------------------------- #
# Translation prompt shape (Riva ignores system-message instructions)
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("src,tgt,names", [("en", "fr", ("English", "French")),
                                           ("en", "hi", ("English", "Hindi")),
                                           ("English", "German", ("English", "German"))])
def test_translation_instruction_is_in_user_turn(monkeypatch, src, tgt, names):
    seen = {}

    async def fake_run_chat(task, messages, **kw):
        seen.update(task=task, messages=messages)
        return gw_mod.GatewayResult(ok=True, task=task, text="ok", model_key="riva-translate")

    monkeypatch.setattr(gw_mod.gateway, "run_chat", fake_run_chat)
    asyncio.run(gw_mod.gateway.run_translation("Hello there.", source_language=src, target_language=tgt))
    msgs = seen["messages"]
    assert seen["task"] == Task.TRANSLATION
    assert [m["role"] for m in msgs] == ["user"]            # no system message
    assert f"from {names[0]} to {names[1]}" in msgs[0]["content"] and msgs[0]["content"].endswith("Hello there.")


def test_translation_chain_has_capable_fallbacks():
    chain = router.resolve_chain(Task.TRANSLATION, {"models": {}, "routing": {}})
    keys = [s.key for s in chain]
    assert keys[0] == "riva-translate" and len(keys) >= 2
    assert all(registry.get_model(k).has("translation") for k in keys)


def test_interactive_models_have_bounded_timeouts():
    # a Riva cold start took 96 s; interactive routes must fail over instead of hanging
    assert registry.get_model("riva-translate").timeout_s <= 30
    assert registry.get_model("nemotron-embed-v2").timeout_s <= 30
    for key in ("nemotron-lightning", "nemotron-bolt", "nemotron-super-vl"):
        assert registry.get_model(key).timeout_s <= 120
