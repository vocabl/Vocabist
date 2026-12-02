"""Offline tests for Visual Capture routing + NVIDIA vision payload (no network).

Covers: Nemotron 3.5 Super VL registration and routing, retired-model exclusion,
OpenAI-compatible multimodal message format, 410/404/429 error mapping,
gateway fallback on retired model, and candidate cleaning.
"""
import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("NVIDIA_API_KEY", "test-key-not-real")

import pytest  # noqa: E402

from ai import registry, router  # noqa: E402
from ai.schemas import Task, Capability  # noqa: E402
from ai.errors import ModelUnavailable, RateLimited, BadRequest, AIError  # noqa: E402
from ai.providers import nvidia as nv  # noqa: E402
from ai.tasks import multimodal  # noqa: E402

VL = "nvidia/nemotron-3.5-super-vl-120b-a12b"
IMG = "data:image/png;base64,iVBORw0KGgo="


def test_vl_model_registered_with_vision():
    spec = registry.get_model("nemotron-super-vl")
    assert spec and spec.model_id == VL and spec.provider == "nvidia"
    assert Capability.VISION in spec.capabilities
    assert spec.request_params["chat_template_kwargs"] == {"enable_thinking": False}


def test_multimodal_chain_primary_vl_and_no_retired_or_kimi():
    chain = router.configured_chain(Task.MULTIMODAL_LEARNING, {"models": {}, "routing": {}})
    assert chain[0] == "nemotron-super-vl"
    assert "muse-glimmer" not in chain and "kimi-k3" not in chain
    assert chain[-1] == "emergent-luna"


def test_kimi_k3_removed_from_every_chain():
    # Kimi K3 was later verified retired (HTTP 410, end of life 2026-10-15).
    for t, chain in router.DEFAULT_ROUTING.items():
        assert "kimi-k3" not in chain, t


@pytest.mark.parametrize("status,exc", [(410, ModelUnavailable), (404, ModelUnavailable),
                                        (429, RateLimited), (400, BadRequest)])
def test_status_mapping(status, exc):
    with pytest.raises(exc):
        nv._raise_for_status(status, "x")


def test_nvidia_payload_uses_openai_multimodal_format(monkeypatch):
    captured = {}

    async def fake_post(self, path, payload, timeout):
        captured["path"], captured["payload"] = path, payload
        return {"choices": [{"message": {"content": '{"words":[]}'}}], "usage": {}}

    monkeypatch.setattr(nv.NvidiaProvider, "_post", fake_post)
    spec = registry.get_model("nemotron-super-vl")
    msgs = [{"role": "system", "content": "sys"}, {"role": "user", "content": "extract"}]
    asyncio.run(nv.NvidiaProvider().chat(spec, msgs, expect_json=True, images=[IMG]))

    p = captured["payload"]
    assert captured["path"] == "/chat/completions" and p["model"] == VL
    user = p["messages"][-1]["content"]
    assert user[0] == {"type": "text", "text": "extract"}
    assert user[1] == {"type": "image_url", "image_url": {"url": IMG}}
    assert p["chat_template_kwargs"] == {"enable_thinking": False}
    assert "detailed thinking off" not in str(p["messages"][0]["content"])
    assert msgs[-1]["content"] == "extract"  # caller's messages not mutated


def test_images_never_sent_to_text_only_model():
    spec = registry.get_model("gpt-oss-20b")
    with pytest.raises(BadRequest):
        asyncio.run(nv.NvidiaProvider().chat(spec, [{"role": "user", "content": "x"}], images=[IMG]))


def test_gateway_falls_back_after_retired_model(monkeypatch, tmp_path):
    import importlib
    from ai import state_store, usage
    gw_mod = importlib.import_module("ai.gateway")  # module, not the exported instance

    calls = []

    async def fake_cfg():
        # a stale admin override still lists the retired model AND re-enables it
        return {"models": {"muse-glimmer": {"enabled": True}},
                "routing": {"multimodal_learning": {
                    "chain": ["muse-glimmer", "nemotron-super-vl", "emergent-luna"], "enabled": True}}}

    async def noop(*a, **k):
        calls.append(("usage", k.get("model"), k.get("success"), k.get("error_code")))

    async def noop_state(*a, **k):
        return None

    tried = []

    class FakeProvider:
        async def chat(self, spec, messages, **kw):
            tried.append(spec.key)
            if spec.key == "nemotron-super-vl":
                raise ModelUnavailable("NVIDIA model retired (HTTP 410)")
            assert kw["images"] == [IMG]
            return {"text": '{"words":[{"headword":"resilient"}]}', "usage": {}}

    monkeypatch.setenv("EMERGENT_LLM_KEY", "test-not-real")
    monkeypatch.setattr(state_store, "load_config", fake_cfg)
    monkeypatch.setattr(state_store, "update_model_state", noop_state)
    monkeypatch.setattr(usage, "record", noop)
    monkeypatch.setattr(gw_mod, "get_provider", lambda name: FakeProvider())

    res = asyncio.run(gw_mod.gateway.run_json(Task.MULTIMODAL_LEARNING,
                                              [{"role": "user", "content": "x"}], images=[IMG]))
    # the retired model is never attempted, even with a persisted enabled=True override
    assert "muse-glimmer" not in tried
    assert tried == ["nemotron-super-vl", "emergent-luna"]
    assert res.model_key == "emergent-luna" and res.fallback_used is True
    assert ("usage", "nemotron-super-vl", False, "model_unavailable") in calls
    assert ("usage", "emergent-luna", True, None) in calls


def test_clean_keeps_schema_and_drops_proper_nouns():
    ok = multimodal._clean({"surface_form": "Revealed", "headword": "Reveal", "cefr": "B1",
                            "confidence": "high", "is_proper_noun": False, "junk": 1})
    assert ok["headword"] == "reveal" and ok["surface_form"] == "Revealed"
    assert ok["is_proper_noun"] is False and "junk" not in ok
    assert multimodal._clean({"headword": "London", "is_proper_noun": True}) is None
    assert multimodal._clean({"headword": "x"}) is None


@pytest.mark.parametrize("n,budget", [(1, 580), (15, 3100), (20, 4000), (30, 5800), (100, 6000)])
def test_extraction_token_budget_scales_with_max_words(n, budget):
    # a flat 2000-token cap truncated a real 15-word extraction (finish_reason=length)
    assert multimodal.extraction_token_budget(n) == budget
    assert multimodal.extraction_token_budget(15) > 2000


def test_truncated_json_output_is_reported_as_truncation(monkeypatch):
    from ai.errors import MalformedOutput

    async def fake_post(self, path, payload, timeout):
        return {"choices": [{"message": {"content": '{"words":[{"headword":"x"'},
                             "finish_reason": "length"}], "usage": {"completion_tokens": 50}}

    monkeypatch.setattr(nv.NvidiaProvider, "_post", fake_post)
    spec = registry.get_model("nemotron-super-vl")
    with pytest.raises(MalformedOutput) as ei:
        asyncio.run(nv.NvidiaProvider().chat(spec, [{"role": "user", "content": "x"}],
                                             expect_json=True, max_tokens=50, images=[IMG]))
    assert "truncated" in ei.value.message and ei.value.fallbackable is True


def test_extract_from_image_passes_scaled_budget(monkeypatch):
    seen = {}

    async def fake_run_json(task, messages, **kw):
        seen.update(kw)
        from ai.gateway import GatewayResult
        return GatewayResult(ok=True, task=task, data={"words": []}, model_key="nemotron-super-vl",
                             provider="nvidia")

    monkeypatch.setattr(multimodal.gateway, "run_json", fake_run_json)
    asyncio.run(multimodal.extract_from_image(IMG, max_words=20))
    assert seen["max_tokens"] == 4000 and seen["images"] == [IMG]
