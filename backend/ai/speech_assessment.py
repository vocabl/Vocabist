"""Pronunciation assessment (speaking practice): a specialised speech service next to the AI
Gateway, not a second gateway. Chat, translation, embeddings and TTS stay on the gateway's
NVIDIA routes; NVIDIA's hosted models offer speech recognition but no pronunciation scoring,
so this task needs a provider that scores pronunciation against a reference text.

Provider: Azure AI Speech, "speech to text REST API for short audio" with the
Pronunciation-Assessment header (official docs: learn.microsoft.com/azure/ai-services/
speech-service/how-to-pronunciation-assessment and rest-speech-to-text-short):
  - audio up to 30 seconds; WAV (PCM 16 kHz mono) or OGG/Opus
  - scores per utterance: AccuracyScore, FluencyScore, CompletenessScore, PronScore
  - per word: AccuracyScore and ErrorType (None, Mispronunciation, Omission, Insertion, ...)
  - real-time requests are processed in memory and not stored by the service

Configuration (backend only, never in the app): AZURE_SPEECH_KEY, AZURE_SPEECH_REGION.
Without them `available()` is False and the API reports speaking assessment as unavailable.
Audio and transcripts are never logged or stored here; usage rows record only task,
provider, success, latency and the user id (ai/usage.py).
"""
from __future__ import annotations

import asyncio
import base64
import json
import os
import shutil
import subprocess
import time
from typing import Any, Dict, Optional

import httpx

TASK = "pronunciation_assessment"
PROVIDER = "azure-speech"
MAX_SECONDS = 30
MAX_AUDIO_BYTES = 1_500_000              # ~30 s of 16 kHz mono PCM is 960 kB
TIMEOUT_S = 15.0
LANGUAGES = {"american": "en-US", "british": "en-GB", "canadian": "en-CA", "australian": "en-AU"}
DEFAULT_LANGUAGE = "en-US"               # used for International English; shown to the learner
WAV_CT = "audio/wav; codecs=audio/pcm; samplerate=16000"
OGG_CT = "audio/ogg; codecs=opus"


class SpeechError(Exception):
    """code: unavailable | bad_audio | too_long | provider_error | timeout | no_speech"""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def available() -> bool:
    return bool(os.environ.get("AZURE_SPEECH_KEY") and os.environ.get("AZURE_SPEECH_REGION"))


def language_for(variant: Optional[str]) -> Dict[str, Any]:
    """Assessment language for the learner's English variant. International English has no
    assessment model of its own, so US English is used and the app says so."""
    lang = LANGUAGES.get(variant or "")
    return {"language": lang or DEFAULT_LANGUAGE, "default_used": lang is None}


# --------------------------------------------------------------------------- audio
def _is_wav_pcm16_mono_16k(b: bytes) -> bool:
    if len(b) < 44 or b[:4] != b"RIFF" or b[8:12] != b"WAVE":
        return False
    try:
        i = 12
        while i + 8 <= len(b):
            cid, size = b[i:i + 4], int.from_bytes(b[i + 4:i + 8], "little")
            if cid == b"fmt ":
                fmt, ch = int.from_bytes(b[i + 8:i + 10], "little"), int.from_bytes(b[i + 10:i + 12], "little")
                rate = int.from_bytes(b[i + 12:i + 16], "little")
                bits = int.from_bytes(b[i + 22:i + 24], "little")
                return fmt == 1 and ch == 1 and rate == 16000 and bits == 16
            i += 8 + size + (size & 1)
    except (ValueError, IndexError):
        return False
    return False


def wav_seconds(b: bytes) -> float:
    """Duration of a PCM 16 kHz mono 16-bit WAV (header-independent estimate)."""
    return max(0.0, (len(b) - 44) / (16000 * 2))


def accepts_compressed() -> bool:
    """True when this server can convert compressed recordings (Android records AAC in MP4).
    Without ffmpeg only WAV PCM 16 kHz mono (iOS) and OGG/Opus can be assessed."""
    return shutil.which("ffmpeg") is not None


def prepare_audio(data: bytes, mime: str) -> Dict[str, Any]:
    """Return {"bytes", "content_type"} the provider accepts. WAV PCM 16 kHz mono and OGG/Opus
    pass through; anything else (Android records AAC in MP4) is converted in memory with
    ffmpeg. Nothing is written to disk."""
    if not data:
        raise SpeechError("bad_audio", "No audio was received.")
    if len(data) > MAX_AUDIO_BYTES:
        raise SpeechError("too_long", "The recording is too long. Keep it under 30 seconds.")
    if _is_wav_pcm16_mono_16k(data):
        if wav_seconds(data) > MAX_SECONDS + 0.5:
            raise SpeechError("too_long", "The recording is too long. Keep it under 30 seconds.")
        return {"bytes": data, "content_type": WAV_CT}
    if data[:4] == b"OggS" and b"OpusHead" in data[:200]:
        return {"bytes": data, "content_type": OGG_CT}
    ff = shutil.which("ffmpeg")
    if not ff:
        raise SpeechError("bad_audio", "This audio format can't be checked on this server.")
    try:
        p = subprocess.run([ff, "-hide_banner", "-loglevel", "error", "-i", "pipe:0", "-t", str(MAX_SECONDS),
                            "-ac", "1", "-ar", "16000", "-f", "wav", "-acodec", "pcm_s16le", "pipe:1"],
                           input=data, capture_output=True, timeout=20, check=False)
    except (OSError, subprocess.TimeoutExpired):
        raise SpeechError("bad_audio", "The recording could not be read.")
    if p.returncode != 0 or not _is_wav_pcm16_mono_16k(p.stdout):
        raise SpeechError("bad_audio", "The recording could not be read.")
    return {"bytes": p.stdout, "content_type": WAV_CT}


def decode_data_url(value: str) -> Dict[str, Any]:
    """'data:audio/<type>;base64,<data>' -> {"bytes", "mime"}; size checked before decoding."""
    if not isinstance(value, str) or not value.startswith("data:audio/") or ";base64," not in value:
        raise SpeechError("bad_audio", "Audio must be sent as a data:audio/...;base64 URL.")
    head, b64 = value.split(";base64,", 1)
    if len(b64) > MAX_AUDIO_BYTES * 4 // 3 + 8:
        raise SpeechError("too_long", "The recording is too long. Keep it under 30 seconds.")
    try:
        raw = base64.b64decode(b64, validate=True)
    except (ValueError, TypeError):
        raise SpeechError("bad_audio", "The audio data is not valid.")
    return {"bytes": raw, "mime": head[5:]}


# --------------------------------------------------------------------------- provider
def assessment_header(reference_text: str) -> str:
    cfg = {"ReferenceText": reference_text, "GradingSystem": "HundredMark", "Granularity": "Word",
           "Dimension": "Comprehensive", "EnableMiscue": True}
    return base64.b64encode(json.dumps(cfg, separators=(",", ":")).encode()).decode()


ERROR_TYPES = {"None": None, "Mispronunciation": "mispronounced", "Omission": "missed",
               "Insertion": "extra", "UnexpectedBreak": "unexpected_pause", "MissingBreak": "missing_pause",
               "Monotone": "monotone"}


def parse_result(body: Dict[str, Any]) -> Dict[str, Any]:
    """Keep only what the provider actually returned. No score is invented or rescaled."""
    status = body.get("RecognitionStatus")
    if status in ("NoMatch", "InitialSilenceTimeout", "BabbleTimeout"):
        raise SpeechError("no_speech", "We couldn't hear any speech. Try again a little closer to the microphone.")
    if status != "Success":
        raise SpeechError("provider_error", "Speech could not be checked right now.")
    best = (body.get("NBest") or [{}])[0]
    pa = best.get("PronunciationAssessment") if isinstance(best.get("PronunciationAssessment"), dict) else best
    scores = {}
    for key, name in (("PronScore", "pronunciation"), ("AccuracyScore", "accuracy"),
                      ("FluencyScore", "fluency"), ("CompletenessScore", "completeness")):
        v = pa.get(key)
        if isinstance(v, (int, float)):
            scores[name] = round(float(v))
    words = []
    for w in best.get("Words") or []:
        wpa = w.get("PronunciationAssessment") if isinstance(w.get("PronunciationAssessment"), dict) else w
        acc = wpa.get("AccuracyScore")
        words.append({"word": w.get("Word"), "accuracy": round(float(acc)) if isinstance(acc, (int, float)) else None,
                      "issue": ERROR_TYPES.get(wpa.get("ErrorType"), None)})
    if not scores:
        raise SpeechError("provider_error", "Speech could not be checked right now.")
    return {"recognized_text": (body.get("DisplayText") or best.get("Display") or "").strip()[:400],
            "scores": scores, "words": words[:60]}


async def assess(audio: Dict[str, Any], reference_text: str, language: str, *, user_id: Optional[str] = None,
                 client: Optional[httpx.AsyncClient] = None) -> Dict[str, Any]:
    """One provider call (no automatic retry after the audio was sent, so a slow request is
    never charged twice). A 429 / 503 before processing is retried once after a short wait."""
    from ai import usage
    if not available():
        raise SpeechError("unavailable", "Speaking feedback is not available yet.")
    region = os.environ["AZURE_SPEECH_REGION"].strip()
    url = (f"https://{region}.stt.speech.microsoft.com/speech/recognition/conversation/cognitiveservices/v1"
           f"?language={language}&format=detailed")
    headers = {"Ocp-Apim-Subscription-Key": os.environ["AZURE_SPEECH_KEY"], "Content-Type": audio["content_type"],
               "Accept": "application/json", "Pronunciation-Assessment": assessment_header(reference_text)}
    started = time.monotonic()
    own = client is None
    client = client or httpx.AsyncClient(timeout=TIMEOUT_S)
    ok, code = False, None
    try:
        for attempt in range(2):
            try:
                r = await client.post(url, headers=headers, content=audio["bytes"])
            except httpx.TimeoutException:
                code = "timeout"
                raise SpeechError("timeout", "Speech checking took too long. Please try again.")
            except httpx.HTTPError:
                code = "network"
                raise SpeechError("provider_error", "Speech could not be checked right now.")
            if r.status_code in (429, 503) and attempt == 0:
                await asyncio.sleep(1.0)
                continue
            if r.status_code != 200:
                code = f"http_{r.status_code}"
                raise SpeechError("provider_error", "Speech could not be checked right now.")
            out = parse_result(r.json())
            ok = True
            return out
        code = "rate_limited"
        raise SpeechError("provider_error", "Speech checking is busy. Please try again in a minute.")
    except SpeechError as e:
        code = code or e.code
        raise
    finally:
        if own:
            await client.aclose()
        try:
            await usage.record(task=TASK, provider=PROVIDER, model=f"pronunciation-{language}", success=ok,
                               latency_ms=int((time.monotonic() - started) * 1000), error_code=code, user_id=user_id)
        except Exception:
            pass
