"""Offline tests for the NVIDIA-only gateway: speech, translation, helpers (no network).

Covers: Magpie TTS provider (request shape, WAV wrapping, silent/empty rejection,
gRPC error mapping), gateway speech routing, translation with output-language
verification / fallback / caching / source detection, deterministic language
identification, the generate_rows helper, the TTS cache key, the Google sign-in
verifier, and the configurable runtime-state directory.
"""
import asyncio
import importlib
import json
import os
import struct
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("NVIDIA_API_KEY", "test-key-not-real")

import pytest  # noqa: E402

from ai import audio, language, registry, router, state_store  # noqa: E402
from ai.errors import (  # noqa: E402
    AuthError, BadRequest, ConnectionError_, MalformedOutput, NoModelAvailable, ProviderServerError,
    RateLimited, TimeoutError_,
)
from ai.providers import nvidia as nv  # noqa: E402
from ai.schemas import Task  # noqa: E402
from ai.tasks import vocabulary as t_vocab  # noqa: E402

gw_mod = importlib.import_module("ai.gateway")
BACKEND = Path(__file__).resolve().parents[1]
SPEECH_PCM = struct.pack("<" + "h" * 2000, *([0, 4000, -4000, 8000] * 500))
SILENT_PCM = b"\x00\x00" * 2000


# --------------------------------------------------------------------------- #
# Magpie TTS provider
# --------------------------------------------------------------------------- #
def test_speech_provider_wraps_pcm_as_wav(monkeypatch):
    seen = {}

    def fake(function_id, text, voice, lang, rate, timeout):
        seen.update(function_id=function_id, text=text, voice=voice, lang=lang, rate=rate, timeout=timeout)
        return SPEECH_PCM

    monkeypatch.setattr(nv, "_riva_synthesize", fake)
    spec = registry.get_model("magpie-tts")
    out = asyncio.run(nv.NvidiaProvider().speech(spec, "  meticulous "))
    assert audio.is_wav(out["audio"]) and out["content_type"] == "audio/wav"
    assert audio.audio_media_type(out["audio"]) == "audio/wav"
    assert seen == {"function_id": spec.model_id, "text": "meticulous",
                    "voice": "Magpie-Multilingual.EN-US.Sofia", "lang": "en-US",
                    "rate": 22050, "timeout": spec.timeout_s}


@pytest.mark.parametrize("pcm", [b"", SILENT_PCM])
def test_speech_provider_rejects_empty_or_silent_audio(monkeypatch, pcm):
    monkeypatch.setattr(nv, "_riva_synthesize", lambda *a: pcm)
    with pytest.raises(ProviderServerError):
        asyncio.run(nv.NvidiaProvider().speech(registry.get_model("magpie-tts"), "word"))


def test_speech_provider_input_validation(monkeypatch):
    spec = registry.get_model("magpie-tts")
    with pytest.raises(BadRequest):
        asyncio.run(nv.NvidiaProvider().speech(spec, "   "))
    with pytest.raises(BadRequest):
        asyncio.run(nv.NvidiaProvider().speech(spec, "x" * 601))
    with pytest.raises(BadRequest):
        asyncio.run(nv.NvidiaProvider().speech(spec, "word", response_format="mp3"))


class _FakeRpcError(Exception):
    def __init__(self, name):
        self._name = name

    def code(self):
        class C:
            pass
        c = C()
        c.name = self._name
        return c

    def details(self):
        return "detail"


@pytest.mark.parametrize("name,exc", [
    ("UNAUTHENTICATED", AuthError), ("PERMISSION_DENIED", AuthError),
    ("DEADLINE_EXCEEDED", TimeoutError_), ("RESOURCE_EXHAUSTED", RateLimited),
    ("INVALID_ARGUMENT", BadRequest), ("UNAVAILABLE", ConnectionError_),
    ("INTERNAL", ProviderServerError),
])
def test_grpc_error_mapping(name, exc):
    assert isinstance(nv._map_grpc_error(_FakeRpcError(name)), exc)


def test_magpie_registry_entry():
    spec = registry.get_model("magpie-tts")
    assert spec.provider == "nvidia" and spec.has("speech") and not spec.retired
    assert router.DEFAULT_ROUTING[Task.SPEECH_SYNTHESIS] == ["magpie-tts"]


# --------------------------------------------------------------------------- #
# Gateway plumbing helpers
# --------------------------------------------------------------------------- #
def _gateway_env(monkeypatch, routing, provider):
    from ai import usage
    events = []

    async def cfg():
        return {"models": {}, "routing": {t: {"chain": c, "enabled": True} for t, c in routing.items()}}

    async def rec(**k):
        events.append((k["model"], k["success"], k.get("error_code")))

    async def noop(*a, **k):
        return None

    monkeypatch.setattr(state_store, "load_config", cfg)
    monkeypatch.setattr(state_store, "update_model_state", noop)
    monkeypatch.setattr(usage, "record", rec)
    monkeypatch.setattr(gw_mod, "get_provider", lambda name: provider)
    monkeypatch.setattr(gw_mod.asyncio, "sleep", noop)
    gw_mod._translation_cache.clear()
    return events


class _Prov:
    def __init__(self, chat=None, speech=None):
        self.calls = []
        self._chat, self._speech = chat, speech

    async def chat(self, spec, messages, **kw):
        self.calls.append((spec.key, messages, kw))
        return self._chat(spec)

    async def speech(self, spec, text, **kw):
        self.calls.append((spec.key, text, kw))
        return self._speech(spec)


def _raise(exc):
    def f(spec):
        raise exc
    return f


def test_run_speech_success_and_failure(monkeypatch):
    wav = audio.pcm16_to_wav(SPEECH_PCM, 22050)
    events = _gateway_env(monkeypatch, {}, _Prov(speech=lambda s: {"audio": wav, "content_type": "audio/wav"}))
    res = asyncio.run(gw_mod.gateway.run_speech("hello"))
    assert res.data == wav and res.model_key == "magpie-tts"
    assert events == [("magpie-tts", True, None)]

    events = _gateway_env(monkeypatch, {}, _Prov(speech=_raise(TimeoutError_("slow"))))
    with pytest.raises(NoModelAvailable):
        asyncio.run(gw_mod.gateway.run_speech("hello"))
    assert events == [("magpie-tts", False, "timeout")]


# --------------------------------------------------------------------------- #
# Translation: verification, fallback, cache, detection
# --------------------------------------------------------------------------- #
def test_wrong_language_answer_falls_through_to_next_model(monkeypatch):
    answers = {"riva-translate": "Været er dejligt i dag, og børnene er glade.",
               "nemotron-super-vl": "Le temps est beau aujourd'hui et les enfants sont heureux."}
    prov = _Prov(chat=lambda s: {"text": answers[s.key], "usage": {}})
    events = _gateway_env(monkeypatch, {Task.TRANSLATION: ["riva-translate", "nemotron-super-vl"]}, prov)
    res = asyncio.run(gw_mod.gateway.run_translation(
        "The weather is lovely today and the children are happy.", source_language="en", target_language="fr"))
    assert res.model_key == "nemotron-super-vl" and res.fallback_used
    assert res.text.startswith("Le temps")
    assert ("riva-translate", False, "malformed_output") in events
    # the instruction is in the user turn and temperature is 0
    key, messages, kw = prov.calls[0]
    assert [m["role"] for m in messages] == ["user"] and kw["temperature"] == 0.0


def test_untranslated_echo_is_rejected(monkeypatch):
    text = "The weather is lovely today and the children are happy."
    prov = _Prov(chat=lambda s: {"text": text, "usage": {}})
    _gateway_env(monkeypatch, {Task.TRANSLATION: ["riva-translate"]}, prov)
    with pytest.raises(NoModelAvailable):
        asyncio.run(gw_mod.gateway.run_translation(text, source_language="en", target_language="de"))


def test_translation_cache_and_same_language_shortcut(monkeypatch):
    prov = _Prov(chat=lambda s: {"text": "आज मौसम बहुत सुहाना है।", "usage": {}})
    _gateway_env(monkeypatch, {Task.TRANSLATION: ["riva-translate"]}, prov)
    a = asyncio.run(gw_mod.gateway.run_translation("The weather is lovely today.", target_language="hi"))
    b = asyncio.run(gw_mod.gateway.run_translation("  the weather is   lovely today. ", target_language="hi"))
    assert a.text == b.text and len(prov.calls) == 1
    assert a.data["cached"] is False and b.data["cached"] is True
    assert a.data["detected_source_language"] == "en"
    # English -> English never calls a model
    same = asyncio.run(gw_mod.gateway.run_translation("The weather is lovely today.", target_language="en"))
    assert same.text == "The weather is lovely today." and same.model_key is None and len(prov.calls) == 1


def test_translation_requires_text_and_supported_languages(monkeypatch):
    prov = _Prov(chat=lambda s: {"text": "你好", "usage": {}})
    _gateway_env(monkeypatch, {Task.TRANSLATION: ["riva-translate"]}, prov)
    for kwargs in ({"text": "   ", "target_language": "fr"},
                   {"text": "hello", "target_language": "auto"},
                   {"text": "hello", "target_language": "xx-invalid"},       # regression: was translated to Chinese
                   {"text": "hello", "target_language": "fr", "source_language": "klingon"}):
        text = kwargs.pop("text")
        with pytest.raises(BadRequest):
            asyncio.run(gw_mod.gateway.run_translation(text, **kwargs))
    assert prov.calls == []   # rejected before any model call


@pytest.mark.parametrize("text,code", [
    ("The weather is lovely today and the children are happy.", "en"),
    ("Le temps est beau aujourd'hui et les enfants sont heureux.", "fr"),
    ("El tiempo está precioso hoy y los niños están contentos.", "es"),
    ("Das Wetter ist heute schön, und die Kinder sind glücklich.", "de"),
    ("आज मौसम बहुत सुहाना है और बच्चे खुश हैं।", "hi"),
    ("今日は天気が良いので子どもたちはとても嬉しそうです。", "ja"),
    ("今天天气很好,孩子们很高兴。", "zh"),
])
def test_language_detection(text, code):
    assert language.detect(text) == code


@pytest.mark.parametrize("text,target,ok", [
    ("Le temps est beau aujourd'hui et les enfants sont heureux.", "fr", True),
    ("Været er dejligt i dag, og børnene er glade.", "fr", False),
    ("Været er dejligt i dag, og børnene er glade.", "es-ES", False),
    ("The weather is lovely today and the children are happy.", "de", False),
    ("आज मौसम बहुत सुहाना है।", "hi", True),
    ("Le temps est beau.", "hi", False),
    ("今天天气很好", "zh-CN", True),
    ("今日は天気が良い", "ja", True),
    ("Das Wetter ist heute schön.", "German", True),
])
def test_output_language_verification(text, target, ok):
    assert language.output_matches(text, target) is ok


def test_language_code_normalization():
    assert language.normalize_code("es-ES") == "es"
    assert language.normalize_code("zh-CN") == "zh"
    assert language.normalize_code("French") == "fr"
    assert language.normalize_code("auto") is None


# --------------------------------------------------------------------------- #
# generate_rows helper (content scripts)
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("text,expected", [
    ('[{"word":"a"},{"word":"b"}, 3]', ["a", "b"]),
    ('{"words":[{"word":"c"}]}', ["c"]),
    ('{"other":[{"word":"d"}]}', []),
])
def test_generate_rows_accepts_list_or_words_object(monkeypatch, text, expected):
    prov = _Prov(chat=lambda s: {"text": text, "usage": {}})
    _gateway_env(monkeypatch, {Task.VOCABULARY_GENERATION: ["nemotron-lightning"]}, prov)
    out = asyncio.run(t_vocab.generate_rows("SYS", "PROMPT", count=15, admin_id="script:test"))
    assert [r["word"] for r in out["rows"]] == expected
    assert out["model_key"] == "nemotron-lightning" and out["provider"] == "nvidia"
    _, messages, kw = prov.calls[0]
    assert messages == [{"role": "system", "content": "SYS"}, {"role": "user", "content": "PROMPT"}]
    assert kw["max_tokens"] == t_vocab.rich_batch_token_budget(15) == 600 + 420 * 15


def test_rich_batch_budget_is_capped():
    assert t_vocab.rich_batch_token_budget(0) == 1020
    assert t_vocab.rich_batch_token_budget(100) == 8000


@pytest.mark.parametrize("name,admin_id", [
    ("generate_words.py", "script:generate_words"),
    ("expand_vocabulary.py", "script:expand_vocabulary"),
])
def test_content_scripts_use_the_gateway(name, admin_id):
    src = (BACKEND / name).read_text(encoding="utf-8")
    assert "generate_rows(" in src and admin_id in src
    for banned in ("emergentintegrations", "LlmChat", "EMERGENT_LLM_KEY", "openai", "litellm"):
        assert banned not in src, (name, banned)


# --------------------------------------------------------------------------- #
# server.py: TTS cache, audio URLs, Google sign-in, auto-publish guard
# --------------------------------------------------------------------------- #
def _server_src():
    return (BACKEND / "server.py").read_text(encoding="utf-8")


def test_tts_cache_key_and_wav_only():
    src = _server_src()
    assert 'hashlib.sha256(f"{text}|{voice}|{TTS_MODEL_TAG}|wav".encode()).hexdigest()' in src
    assert "ai_gateway.run_speech(" in src and "is_wav(audio)" in src
    # a failed lookup is not persisted (so the app can retry / use device speech)
    assert "if available and any(audio[k] != stored.get(k) for k in AUDIO_KEYS):\n        await repo.update_word" in src


def test_google_sign_in_is_verified_server_side():
    src = _server_src()
    assert "https://oauth2.googleapis.com/tokeninfo" in src
    assert 'claims.get("aud") not in allowed' in src and "email_verified" in src
    assert "emergentagent" not in src and "session-data" not in src


def test_word_bank_is_never_auto_published():
    src = _server_src()
    i = src.index("SEED_WORD_BANK")
    assert '"status": "REVIEW"' in src[i:i + 1600] and '"status": "PUBLISHED"' not in src[i:i + 1600]


def test_audio_helpers():
    wav = audio.pcm16_to_wav(SPEECH_PCM, 22050)
    assert audio.is_wav(wav) and not audio.is_mp3(wav)
    assert audio.is_mp3(b"ID3\x04" + b"\x00" * 20) and audio.audio_media_type(b"{}") is None
    assert audio.pcm16_peak(SILENT_PCM) == 0 and audio.pcm16_peak(SPEECH_PCM) == 8000


# --------------------------------------------------------------------------- #
# Runtime state location
# --------------------------------------------------------------------------- #
def test_state_store_configure(tmp_path, monkeypatch):
    try:
        d = state_store.configure(str(tmp_path / "a"))
        assert os.path.isdir(os.path.join(d, "jobs"))
        asyncio.run(state_store.set_routing(Task.CLASSIFICATION, ["nemotron-bolt"]))
        cfg = json.loads((tmp_path / "a" / "config.json").read_text())
        assert cfg["routing"][Task.CLASSIFICATION]["chain"] == ["nemotron-bolt"]
        monkeypatch.setenv("VOCABIST_AI_STATE_DIR", str(tmp_path / "b"))
        assert state_store.configure() == str(tmp_path / "b")
        assert asyncio.run(state_store.load_config()) == {"models": {}, "routing": {}}
    finally:
        monkeypatch.delenv("VOCABIST_AI_STATE_DIR", raising=False)
        state_store.configure()


def test_deploy_files_exclude_secrets():
    for name in (".dockerignore", ".gcloudignore"):
        rules = (BACKEND / name).read_text(encoding="utf-8").split()
        assert ".env" in rules and "tests/" in rules, name
    docker = (BACKEND / "Dockerfile").read_text(encoding="utf-8")
    assert "USER vocabist" in docker and "${PORT}" in docker and ".env" not in docker


def test_word_audio_validates_dictionary_links():
    """Dead dictionary recordings (404/403 HTML) must never be offered as audio."""
    src = _server_src()
    i = src.index("async def word_audio")
    body = src[i:i + 4000]
    assert "classify_recordings([stored.get(\"us_url\"), stored.get(\"uk_url\"), stored.get(\"url\")])" in body
    assert body.count("audio_url_ok(rec[k])") >= 2   # stored + freshly discovered links
    j = src.index("async def audio_url_ok")
    check = src[j:j + 2500]      # SEC-16: the function grew (redirect hops are validated by hand)
    assert "status_code in (200, 206)" in check and "audio_media_type" in check


def test_short_latin_phrase_defaults_to_english_source(monkeypatch):
    """Regression: 'able to recover quickly' with source=auto produced a prompt with
    no source language, and Riva translated the instruction text instead."""
    prov = _Prov(chat=lambda s: {"text": "जल्दी ठीक होने में सक्षम", "usage": {}})
    _gateway_env(monkeypatch, {Task.TRANSLATION: ["riva-translate"]}, prov)
    res = asyncio.run(gw_mod.gateway.run_translation("able to recover quickly", target_language="hi"))
    _, messages, _ = prov.calls[0]
    assert "from English to Hindi" in messages[0]["content"]
    assert res.data["source_language"] == "en" and res.data["detected_source_language"] is None
