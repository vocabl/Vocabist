"""Pronunciation assessment service (ai/speech_assessment.py): only provider-measured metrics,
audio limits, no double charge on retries, failures reported cleanly, nothing logged.
The provider is replaced by httpx.MockTransport; no network, no real key."""
import asyncio
import base64
import json
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import httpx  # noqa: E402
import pytest  # noqa: E402

from ai import speech_assessment as spa  # noqa: E402


def wav(seconds=1.0, rate=16000, channels=1):
    n = int(seconds * rate) * channels
    data = b"\x00\x00" * n
    fmt = struct.pack("<HHIIHH", 1, channels, rate, rate * channels * 2, channels * 2, 16)
    return (b"RIFF" + struct.pack("<I", 36 + len(data)) + b"WAVE" + b"fmt " + struct.pack("<I", 16) + fmt
            + b"data" + struct.pack("<I", len(data)) + data)


AZURE_OK = {"RecognitionStatus": "Success", "DisplayText": "Put it off.",
            "NBest": [{"AccuracyScore": 91.4, "FluencyScore": 80.0, "CompletenessScore": 100.0, "PronScore": 87.6,
                       "Words": [{"Word": "put", "AccuracyScore": 95.0, "ErrorType": "None"},
                                 {"Word": "it", "AccuracyScore": 40.0, "ErrorType": "Mispronunciation"},
                                 {"Word": "off", "AccuracyScore": 0.0, "ErrorType": "Omission"}]}]}


@pytest.fixture
def configured(monkeypatch):
    monkeypatch.setenv("AZURE_SPEECH_KEY", "test-key-not-real")
    monkeypatch.setenv("AZURE_SPEECH_REGION", "westeurope")
    recorded = []

    async def fake_record(**kw):
        recorded.append(kw)
    monkeypatch.setattr("ai.usage.record", fake_record)
    return recorded


def run(handler, audio=None, ref="Put it off."):
    calls = []

    def h(req):
        calls.append(req)
        return handler(req, len(calls))
    client = httpx.AsyncClient(transport=httpx.MockTransport(h))
    audio = audio or {"bytes": wav(), "content_type": spa.WAV_CT}
    try:
        return asyncio.run(spa.assess(audio, ref, "en-GB", user_id="u1", client=client)), calls
    finally:
        asyncio.run(client.aclose())


def test_unavailable_without_backend_credentials(monkeypatch):
    monkeypatch.delenv("AZURE_SPEECH_KEY", raising=False)
    assert spa.available() is False
    with pytest.raises(spa.SpeechError) as e:
        asyncio.run(spa.assess({"bytes": wav(), "content_type": spa.WAV_CT}, "x", "en-US"))
    assert e.value.code == "unavailable"


def test_request_shape_and_only_measured_metrics(configured):
    out, calls = run(lambda req, n: httpx.Response(200, json=AZURE_OK))
    req = calls[0]
    assert req.url.host == "westeurope.stt.speech.microsoft.com" and req.url.params["language"] == "en-GB"
    cfg = json.loads(base64.b64decode(req.headers["Pronunciation-Assessment"]))
    assert cfg["ReferenceText"] == "Put it off." and cfg["GradingSystem"] == "HundredMark"
    assert req.headers["Content-Type"].startswith("audio/wav")
    assert out["scores"] == {"pronunciation": 88, "accuracy": 91, "fluency": 80, "completeness": 100}
    assert out["words"][1] == {"word": "it", "accuracy": 40, "issue": "mispronounced"}
    assert out["words"][2]["issue"] == "missed" and out["recognized_text"] == "Put it off."
    partial = {**AZURE_OK, "NBest": [{"AccuracyScore": 70.0, "Words": []}]}
    out2, _ = run(lambda req, n: httpx.Response(200, json=partial))
    assert out2["scores"] == {"accuracy": 70}                     # nothing invented for missing metrics
    rec = configured[0]
    assert rec["task"] == spa.TASK and rec["success"] is True and "audio" not in json.dumps(rec, default=str)


def test_failures_no_speech_timeout_and_single_retry(configured):
    with pytest.raises(spa.SpeechError) as e:
        run(lambda req, n: httpx.Response(200, json={"RecognitionStatus": "NoMatch"}))
    assert e.value.code == "no_speech"

    def slow(req, n):
        raise httpx.ReadTimeout("slow", request=req)
    with pytest.raises(spa.SpeechError) as e:
        _, calls = run(slow)
    assert e.value.code == "timeout"
    busy = []

    def busy_then_ok(req, n):
        busy.append(n)
        return httpx.Response(429) if n == 1 else httpx.Response(200, json=AZURE_OK)
    out, calls = run(busy_then_ok)
    assert len(calls) == 2 and out["scores"]["pronunciation"] == 88      # rejected before processing: one retry
    with pytest.raises(spa.SpeechError):
        run(lambda req, n: httpx.Response(401))
    assert configured[-1]["success"] is False and configured[-1]["error_code"] == "http_401"


def test_timeout_is_not_retried(configured):
    calls = []

    def slow(req, n):
        calls.append(n)
        raise httpx.ReadTimeout("slow", request=req)
    with pytest.raises(spa.SpeechError):
        run(slow)
    assert calls == [1]                                           # the audio may have been processed: no 2nd charge


def test_audio_limits_and_formats(monkeypatch):
    ok = spa.prepare_audio(wav(2), "audio/wav")
    assert ok["content_type"] == spa.WAV_CT
    with pytest.raises(spa.SpeechError) as e:
        spa.prepare_audio(wav(31), "audio/wav")
    assert e.value.code == "too_long"
    with pytest.raises(spa.SpeechError):
        spa.prepare_audio(b"", "audio/wav")
    ogg = b"OggS" + b"\x00" * 24 + b"OpusHead" + b"\x00" * 50
    assert spa.prepare_audio(ogg, "audio/ogg")["content_type"] == spa.OGG_CT
    monkeypatch.setattr(spa.shutil, "which", lambda name: None)
    with pytest.raises(spa.SpeechError) as e:
        spa.prepare_audio(b"\x00\x00\x00\x18ftypM4A " + b"\x00" * 100, "audio/mp4")   # AAC without ffmpeg
    assert e.value.code == "bad_audio"
    with pytest.raises(spa.SpeechError):
        spa.decode_data_url("data:image/png;base64,AAAA")
    big = "data:audio/wav;base64," + "A" * (spa.MAX_AUDIO_BYTES * 2)
    with pytest.raises(spa.SpeechError) as e:
        spa.decode_data_url(big)
    assert e.value.code == "too_long"
    assert spa.decode_data_url("data:audio/wav;base64," + base64.b64encode(wav(0.1)).decode())["mime"] == "audio/wav"


def test_language_follows_the_learner_variant_never_the_country():
    assert spa.language_for("british") == {"language": "en-GB", "default_used": False}
    assert spa.language_for("australian")["language"] == "en-AU"
    assert spa.language_for("international") == {"language": "en-US", "default_used": True}
    assert spa.language_for(None)["default_used"] is True
