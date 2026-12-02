"""Offline tests for the final AI-infrastructure cleanup (no network).

Covers: the httpx Emergent provider (status mapping, headers, image format,
MP3-only speech), gateway speech routing and per-provider auth fallback, the
shared generate_rows helper used by the content scripts, the TTS cache key, and
the configurable runtime-state directory.
"""
import asyncio
import importlib
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("NVIDIA_API_KEY", "test-key-not-real")

import httpx  # noqa: E402
import pytest  # noqa: E402

from ai import registry, router, state_store  # noqa: E402
from ai.errors import (  # noqa: E402
    AuthError, BadRequest, ConfigurationError, ModelUnavailable, NoModelAvailable, ProviderServerError,
)
from ai.providers import emergent as em  # noqa: E402
from ai.schemas import Task  # noqa: E402
from ai.tasks import vocabulary as t_vocab  # noqa: E402

gw_mod = importlib.import_module("ai.gateway")
BACKEND = Path(__file__).resolve().parents[1]
_REAL_ASYNC_CLIENT = httpx.AsyncClient
MP3 = b"ID3\x04\x00\x00\x00\x00\x00\x00" + b"\x00" * 64


# --------------------------------------------------------------------------- #
# EmergentProvider over httpx
# --------------------------------------------------------------------------- #
def _mock_transport(monkeypatch, handler):
    seen = []

    def wrapped(request):
        seen.append(request)
        return handler(request)

    def factory(*a, **k):
        k["transport"] = httpx.MockTransport(wrapped)
        return _REAL_ASYNC_CLIENT(*a, **k)

    monkeypatch.setattr(em.httpx, "AsyncClient", factory)
    return seen


@pytest.fixture
def emergent_env(monkeypatch):
    monkeypatch.setenv("EMERGENT_LLM_KEY", "sk-emergent-test")
    monkeypatch.setenv("APP_URL", "https://app.example.test")
    monkeypatch.delenv("INTEGRATION_PROXY_URL", raising=False)


def test_emergent_chat_request_shape(monkeypatch, emergent_env):
    seen = _mock_transport(monkeypatch, lambda r: httpx.Response(200, json={
        "choices": [{"message": {"content": " hi "}, "finish_reason": "stop"}], "usage": {"total_tokens": 5}}))
    spec = registry.get_model("emergent-luna")
    out = asyncio.run(em.EmergentProvider().chat(
        spec, [{"role": "user", "content": "look"}], images=["data:image/png;base64,AAAA"], max_tokens=99))
    assert out["text"] == "hi" and out["usage"] == {"total_tokens": 5}
    req = seen[0]
    assert str(req.url) == "https://integrations.emergentagent.com/llm/chat/completions"
    assert req.headers["Authorization"] == "Bearer sk-emergent-test"
    assert req.headers["X-App-ID"] == "https://app.example.test"
    body = json.loads(req.content)
    assert body["model"] == spec.model_id and "max_tokens" not in body and "temperature" not in body
    content = body["messages"][-1]["content"]
    assert content[0] == {"type": "text", "text": "look"}
    assert content[1] == {"type": "image_url", "image_url": {"url": "data:image/png;base64,AAAA"}}


@pytest.mark.parametrize("status,body,exc", [
    (403, {"code": "FREE_USER_EXTERNAL_ACCESS_DENIED"}, AuthError),
    (401, {"error": "bad key"}, AuthError),
    (410, {"error": "gone"}, ModelUnavailable),
    (400, {"error": "bad"}, BadRequest),
    (502, {"error": "upstream"}, ProviderServerError),
])
def test_emergent_status_mapping(monkeypatch, emergent_env, status, body, exc):
    _mock_transport(monkeypatch, lambda r: httpx.Response(status, json=body))
    with pytest.raises(exc) as ei:
        asyncio.run(em.EmergentProvider().chat(registry.get_model("emergent-luna"), [{"role": "user", "content": "x"}]))
    assert "sk-emergent-test" not in str(ei.value) and "sk-emergent-test" not in str(ei.value.detail)


def test_emergent_missing_key_is_configuration_error(monkeypatch):
    monkeypatch.delenv("EMERGENT_LLM_KEY", raising=False)
    with pytest.raises(ConfigurationError):
        asyncio.run(em.EmergentProvider().speech(registry.get_model("emergent-tts"), "hello"))


def test_emergent_speech_returns_only_mp3(monkeypatch, emergent_env):
    seen = _mock_transport(monkeypatch, lambda r: httpx.Response(200, content=MP3,
                                                                 headers={"content-type": "audio/mpeg"}))
    spec = registry.get_model("emergent-tts")
    out = asyncio.run(em.EmergentProvider().speech(spec, "hello", voice="alloy"))
    assert out["audio"] == MP3 and out["content_type"] == "audio/mpeg"
    assert str(seen[0].url).endswith("/llm/audio/speech")
    assert json.loads(seen[0].content) == {"model": "tts-1", "input": "hello", "voice": "alloy"}

    _mock_transport(monkeypatch, lambda r: httpx.Response(200, json={"error": "not audio"}))
    with pytest.raises(ProviderServerError):
        asyncio.run(em.EmergentProvider().speech(spec, "hello"))
    with pytest.raises(BadRequest):
        asyncio.run(em.EmergentProvider().speech(spec, "   "))


def test_is_mp3():
    assert em.is_mp3(MP3) and em.is_mp3(b"\xff\xfb\x90\x00")
    assert not em.is_mp3(b"") and not em.is_mp3(b'{"error":1}') and not em.is_mp3(b"RIFF....")


def test_nvidia_provider_has_no_speech():
    from ai.providers import get_provider
    with pytest.raises(ModelUnavailable):
        asyncio.run(get_provider("nvidia").speech(registry.get_model("emergent-tts"), "x"))


# --------------------------------------------------------------------------- #
# Gateway: speech route + per-provider auth fallback
# --------------------------------------------------------------------------- #
def _gateway_env(monkeypatch, routing, providers):
    from ai import usage
    events = []

    async def cfg():
        return {"models": {}, "routing": {t: {"chain": c, "enabled": True} for t, c in routing.items()}}

    async def rec(**k):
        events.append((k["model"], k["success"], k.get("error_code"), k.get("fallback")))

    async def noop(*a, **k):
        return None

    monkeypatch.setenv("EMERGENT_LLM_KEY", "sk-emergent-test")
    monkeypatch.setattr(state_store, "load_config", cfg)
    monkeypatch.setattr(state_store, "update_model_state", noop)
    monkeypatch.setattr(usage, "record", rec)
    monkeypatch.setattr(gw_mod, "get_provider", lambda name: providers[name])
    monkeypatch.setattr(gw_mod.asyncio, "sleep", noop)
    return events


class _Prov:
    def __init__(self, chat=None, speech=None):
        self.calls = []
        self._chat, self._speech = chat, speech

    async def chat(self, spec, messages, **kw):
        self.calls.append(spec.key)
        return self._chat(spec)

    async def speech(self, spec, text, **kw):
        self.calls.append(spec.key)
        return self._speech(spec)


def _raise(exc):
    def f(spec):
        raise exc
    return f


def test_emergent_auth_error_falls_back_to_nvidia(monkeypatch):
    emerg = _Prov(chat=_raise(AuthError("denied", detail="FREE_USER_EXTERNAL_ACCESS_DENIED")))
    nvidia = _Prov(chat=lambda s: {"text": "coach reply", "usage": {}})
    events = _gateway_env(monkeypatch, {Task.AI_COACH: ["emergent-luna", "nemotron-super-vl"]},
                          {"emergent": emerg, "nvidia": nvidia})
    res = asyncio.run(gw_mod.gateway.run_chat(Task.AI_COACH, [{"role": "user", "content": "x"}]))
    assert res.model_key == "nemotron-super-vl" and res.fallback_used and res.text == "coach reply"
    assert emerg.calls == ["emergent-luna"]          # not retried with the same rejected key
    assert events[0][:3] == ("emergent-luna", False, "auth_error")
    assert res.attempts[0]["reason"] == "auth_error"


def test_auth_error_skips_rest_of_same_provider(monkeypatch):
    import copy
    emerg = _Prov(chat=_raise(AuthError("denied")))
    nvidia = _Prov(chat=lambda s: {"text": "ok", "usage": {}})
    # a second (hypothetical) chain entry of the blocked provider is skipped
    twin = copy.copy(registry.get_model("emergent-luna"))
    twin.key = "emergent-luna-2"
    monkeypatch.setitem(registry._MODELS, "emergent-luna-2", twin)
    _gateway_env(monkeypatch, {Task.AI_COACH: ["emergent-luna", "emergent-luna-2", "nemotron-lightning"]},
                 {"emergent": emerg, "nvidia": nvidia})
    res = asyncio.run(gw_mod.gateway.run_chat(Task.AI_COACH, [{"role": "user", "content": "x"}]))
    assert emerg.calls == ["emergent-luna"] and res.model_key == "nemotron-lightning"


def test_bad_request_still_stops_the_chain(monkeypatch):
    nvidia = _Prov(chat=_raise(BadRequest("bad")))
    _gateway_env(monkeypatch, {Task.CLASSIFICATION: ["nemotron-bolt", "nemotron-lightning"]},
                 {"nvidia": nvidia, "emergent": _Prov()})
    with pytest.raises(NoModelAvailable):
        asyncio.run(gw_mod.gateway.run_json(Task.CLASSIFICATION, [{"role": "user", "content": "x"}]))
    assert nvidia.calls == ["nemotron-bolt"]


def test_run_speech_success(monkeypatch):
    emerg = _Prov(speech=lambda s: {"audio": MP3, "content_type": "audio/mpeg"})
    events = _gateway_env(monkeypatch, {}, {"emergent": emerg, "nvidia": _Prov()})
    res = asyncio.run(gw_mod.gateway.run_speech("hello"))
    assert res.data == MP3 and res.model_key == "emergent-tts" and res.task == Task.SPEECH_SYNTHESIS
    assert events == [("emergent-tts", True, None, False)]


def test_run_speech_auth_failure_is_reported_not_faked(monkeypatch):
    emerg = _Prov(speech=_raise(AuthError("denied", detail="FREE_USER_EXTERNAL_ACCESS_DENIED")))
    events = _gateway_env(monkeypatch, {}, {"emergent": emerg, "nvidia": _Prov()})
    with pytest.raises(NoModelAvailable):
        asyncio.run(gw_mod.gateway.run_speech("hello"))
    assert events == [("emergent-tts", False, "auth_error", False)]


def test_speech_route_has_no_retired_or_incapable_model():
    chain = router.DEFAULT_ROUTING[Task.SPEECH_SYNTHESIS]
    assert chain == ["emergent-tts"]
    spec = registry.get_model("emergent-tts")
    assert spec.model_id == "tts-1" and not spec.retired and spec.has("speech")


# --------------------------------------------------------------------------- #
# generate_rows helper (content scripts)
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("text,expected", [
    ('[{"word":"a"},{"word":"b"}, 3]', ["a", "b"]),
    ('{"words":[{"word":"c"}]}', ["c"]),
    ('{"other":[{"word":"d"}]}', []),
])
def test_generate_rows_accepts_list_or_words_object(monkeypatch, text, expected):
    seen = {}
    nvidia = _Prov(chat=lambda s: {"text": text, "usage": {}})
    orig_chat = nvidia.chat

    async def chat(spec, messages, **kw):
        seen.update(kw, messages=messages)
        return await orig_chat(spec, messages, **kw)

    nvidia.chat = chat
    _gateway_env(monkeypatch, {Task.VOCABULARY_GENERATION: ["nemotron-lightning"]},
                 {"nvidia": nvidia, "emergent": _Prov()})
    out = asyncio.run(t_vocab.generate_rows("SYS", "PROMPT", count=15, admin_id="script:test"))
    assert [r["word"] for r in out["rows"]] == expected
    assert out["model_key"] == "nemotron-lightning" and out["provider"] == "nvidia"
    assert seen["messages"] == [{"role": "system", "content": "SYS"}, {"role": "user", "content": "PROMPT"}]
    assert seen["max_tokens"] == t_vocab.rich_batch_token_budget(15) == 600 + 420 * 15


def test_rich_batch_budget_is_capped():
    assert t_vocab.rich_batch_token_budget(0) == 1020
    assert t_vocab.rich_batch_token_budget(100) == 8000


# --------------------------------------------------------------------------- #
# Scripts + server: no direct SDK, gateway-only, cache key unchanged
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("name,admin_id", [
    ("generate_words.py", "script:generate_words"),
    ("expand_vocabulary.py", "script:expand_vocabulary"),
])
def test_content_scripts_use_the_gateway(name, admin_id):
    src = (BACKEND / name).read_text(encoding="utf-8")
    assert "generate_rows(" in src and admin_id in src
    for banned in ("emergentintegrations", "LlmChat", "EMERGENT_LLM_KEY", "openai", "litellm"):
        assert banned not in src, (name, banned)


def test_requirements_drop_the_sdk():
    req = (BACKEND / "requirements.txt").read_text(encoding="utf-8").lower()
    assert "emergentintegrations" not in req and "litellm" not in req


def test_tts_cache_key_format_unchanged():
    src = (BACKEND / "server.py").read_text(encoding="utf-8")
    assert 'hashlib.sha256(f"{text}|alloy|1.0|tts-1|mp3".encode()).hexdigest()' in src
    assert "ai_gateway.run_speech(" in src and "is_mp3(audio)" in src


# --------------------------------------------------------------------------- #
# Runtime state location
# --------------------------------------------------------------------------- #
def test_state_store_configure(tmp_path, monkeypatch):
    try:
        d = state_store.configure(str(tmp_path / "a"))
        assert os.path.isdir(os.path.join(d, "jobs"))
        asyncio.run(state_store.set_routing(Task.CLASSIFICATION, ["nemotron-bolt"]))
        assert json.loads((tmp_path / "a" / "config.json").read_text())["routing"][Task.CLASSIFICATION]["chain"] == ["nemotron-bolt"]
        monkeypatch.setenv("VOCABIST_AI_STATE_DIR", str(tmp_path / "b"))
        assert state_store.configure() == str(tmp_path / "b")
        assert asyncio.run(state_store.load_config()) == {"models": {}, "routing": {}}
    finally:
        monkeypatch.delenv("VOCABIST_AI_STATE_DIR", raising=False)
        state_store.configure()


def test_state_files_are_ignored_and_template_exists():
    root = BACKEND.parent
    gi = (root / ".gitignore").read_text(encoding="utf-8")
    for rule in ("backend/ai/state/config.json", "backend/ai/state/usage.jsonl", "backend/ai/state/jobs/"):
        assert rule in gi, rule
    example = json.loads((BACKEND / "ai" / "state" / "config.example.json").read_text(encoding="utf-8"))
    assert set(example) >= {"models", "routing"}
