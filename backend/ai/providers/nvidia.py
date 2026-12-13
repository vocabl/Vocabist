"""NVIDIA hosted API provider (OpenAI-compatible).

Base URL : https://integrate.api.nvidia.com/v1
Chat     : POST /chat/completions
Embeddings: POST /embeddings  (input_type: passage | query)
Speech   : Riva gRPC SpeechSynthesis on grpc.nvcf.nvidia.com:443 (NVCF hosted
           Magpie TTS; metadata function-id + Bearer NVIDIA_API_KEY)

The NVIDIA_API_KEY is backend-only and is never returned to callers or logged.
"""
from __future__ import annotations

import asyncio
import os
import re
import threading
from typing import Any, Dict, List, Optional

import httpx

from .base import BaseProvider
from ..audio import pcm16_peak, pcm16_to_wav
from ..registry import ModelSpec
from ..errors import (
    ConfigurationError, AuthError, ModelDegraded, ModelUnavailable, RateLimited,
    ProviderServerError, TimeoutError_, ConnectionError_, BadRequest, MalformedOutput,
)

_NVCF_GRPC_URI = "grpc.nvcf.nvidia.com:443"
_tts_services: Dict[str, Any] = {}
_tts_lock = threading.Lock()


def _tts_service(function_id: str):
    """One gRPC channel per NVCF function, reused across requests."""
    try:
        import riva.client as rc
    except ImportError:
        raise ConfigurationError("nvidia-riva-client is not installed")
    with _tts_lock:
        svc = _tts_services.get(function_id)
        if svc is None:
            auth = rc.Auth(None, True, os.environ.get("NVIDIA_NVCF_GRPC_URI", _NVCF_GRPC_URI),
                           [["function-id", function_id], ["authorization", "Bearer " + _api_key()]])
            svc = (rc, auth, rc.SpeechSynthesisService(auth))
            _tts_services[function_id] = svc
        return svc


def _map_grpc_error(e: Exception) -> Exception:
    code = getattr(e, "code", None)
    name = code().name if callable(code) else ""
    detail = (getattr(e, "details", lambda: "")() or "")[:200] if callable(getattr(e, "details", None)) else ""
    if name in ("UNAUTHENTICATED", "PERMISSION_DENIED"):
        return AuthError("NVIDIA speech auth failed", detail=detail)
    if name == "DEADLINE_EXCEEDED":
        return TimeoutError_("NVIDIA speech timed out")
    if name == "RESOURCE_EXHAUSTED":
        return RateLimited("NVIDIA speech rate limited", detail=detail)
    if name == "INVALID_ARGUMENT":
        return BadRequest("bad speech request", detail=detail)
    if name == "NOT_FOUND":
        return ModelUnavailable("NVIDIA speech function not found", detail=detail)
    if name == "UNAVAILABLE":
        return ConnectionError_("NVIDIA speech endpoint unavailable")
    return ProviderServerError(f"NVIDIA speech error {name or type(e).__name__}", detail=detail)


def _riva_synthesize(function_id: str, text: str, voice: str, lang: str, rate: int, timeout: float) -> bytes:
    rc, auth, svc = _tts_service(function_id)
    req = rc.proto.riva_tts_pb2.SynthesizeSpeechRequest(
        text=text, language_code=lang, sample_rate_hz=rate,
        encoding=rc.AudioEncoding.LINEAR_PCM, voice_name=voice,
    )
    try:
        resp = svc.stub.Synthesize(req, metadata=auth.get_auth_metadata(), timeout=timeout)
    except Exception as e:  # grpc.RpcError
        if isinstance(e, (AuthError, ConfigurationError)):
            raise
        raise _map_grpc_error(e)
    return bytes(resp.audio or b"")

_THINK_RE = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)


def _base_url() -> str:
    return os.environ.get("NVIDIA_API_BASE_URL", "https://integrate.api.nvidia.com/v1").rstrip("/")


def _api_key() -> str:
    return os.environ.get("NVIDIA_API_KEY", "")


def _strip_reasoning(text: str) -> str:
    if not text:
        return ""
    return _THINK_RE.sub("", text).strip()


RETRY_AFTER_MAX_S = 3600.0


def parse_retry_after(value: Optional[str], now: Optional[float] = None) -> Optional[float]:
    """HTTP Retry-After: delta-seconds or an HTTP-date. None when absent/unparseable.
    Clamped to [0, RETRY_AFTER_MAX_S]; callers cap it further."""
    if value is None:
        return None
    v = str(value).strip()
    if not v:
        return None
    try:
        secs = float(v)
    except ValueError:
        from email.utils import parsedate_to_datetime
        try:
            when = parsedate_to_datetime(v)
        except (TypeError, ValueError, IndexError):
            return None
        if when is None:
            return None
        import time as _t
        secs = when.timestamp() - (_t.time() if now is None else now)
    if secs != secs:          # NaN
        return None
    return max(0.0, min(RETRY_AFTER_MAX_S, secs))


_SECRET_SHAPES = re.compile(r"(nvapi-[A-Za-z0-9_\-]{8,}|Bearer\s+[A-Za-z0-9._~+/=\-]{8,})")


def _redact(text: str) -> str:
    """Defence in depth: a provider error body is stored in job logs and shown to admins. It should never
    contain a credential, but if one is ever echoed back it is removed here, before it can be stored."""
    return _SECRET_SHAPES.sub("[redacted]", text or "")


# NVCF function states that make a hosted model refuse every request (provider side)
_FUNCTION_NOT_INVOKABLE = re.compile(r"function cannot be invoked|function is not (?:active|ready|deployed)|"
                                     r"\b(?:DEGRADED|INACTIVE|DEPLOYING|ERROR) function\b", re.IGNORECASE)


def _raise_for_status(status: int, body: str, headers: Optional[Dict[str, str]] = None) -> None:
    snippet = _redact((body or "")[:300])
    retry_after = parse_retry_after((headers or {}).get("retry-after") or (headers or {}).get("Retry-After"))
    if status in (401, 403):
        raise AuthError("NVIDIA auth failed", detail=snippet, http_status=status)
    if status == 404:
        raise ModelUnavailable("model not found on endpoint", detail=snippet, http_status=status)
    if status == 410:
        raise ModelUnavailable("NVIDIA model retired (HTTP 410)", detail=snippet, http_status=status)
    if status == 429:
        raise RateLimited("NVIDIA rate limited", detail=snippet, retry_after=retry_after, http_status=status)
    if status == 400 and _FUNCTION_NOT_INVOKABLE.search(body or ""):
        # NVCF reports a hosted model whose deployment is unhealthy as a 400 (verified 2026-12-13 for Bolt E4B:
        # "Function id '...': DEGRADED function cannot be invoked"). It says nothing about our request.
        raise ModelDegraded("NVIDIA hosted function for this model is degraded and cannot be invoked",
                            detail=snippet, http_status=status)
    if status == 400:
        raise BadRequest("bad request to NVIDIA", detail=snippet, http_status=status)
    if status >= 500:
        raise ProviderServerError(f"NVIDIA server error {status}", detail=snippet,
                                  retry_after=retry_after if status == 503 else None, http_status=status)
    if status >= 400:
        raise ModelUnavailable(f"NVIDIA error {status}", detail=snippet, http_status=status)


class NvidiaProvider(BaseProvider):
    name = "nvidia"

    async def _post(self, path: str, payload: Dict[str, Any], timeout: float) -> Dict[str, Any]:
        return await self._post_url(f"{_base_url()}{path}", payload, timeout)

    async def _post_url(self, url: str, payload: Dict[str, Any], timeout: float) -> Dict[str, Any]:
        key = _api_key()
        if not key:
            raise ConfigurationError("NVIDIA_API_KEY is not configured")
        headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
        try:
            async with httpx.AsyncClient(timeout=timeout) as client:
                resp = await client.post(url, headers=headers, json=payload)
        except httpx.TimeoutException:
            raise TimeoutError_("NVIDIA request timed out")
        except httpx.HTTPError as e:
            raise ConnectionError_(f"NVIDIA connection error: {type(e).__name__}")
        if resp.status_code >= 400:
            _raise_for_status(resp.status_code, resp.text, {k.lower(): v for k, v in resp.headers.items()})
        try:
            return resp.json()
        except Exception:
            raise ProviderServerError("NVIDIA returned non-JSON response")

    async def chat(
        self,
        spec: ModelSpec,
        messages: List[Dict[str, Any]],
        *,
        temperature: Optional[float] = None,
        max_tokens: int = 1500,
        expect_json: bool = False,
        images: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        msgs = [dict(m) for m in messages]

        # Legacy switch for models that read "detailed thinking off" from the system prompt. It is an
        # explicit per-model flag (ModelSpec.system_thinking_off). It used to be inferred from the
        # 'reasoning' capability, which also sent a Nemotron-only instruction to every other model
        # (Phase 1 applied it to Inkling, Step and GLM). Models with a request-level control
        # (chat_template_kwargs, reasoning_effort) never get it.
        if expect_json and spec.system_thinking_off:
            if not msgs or msgs[0].get("role") != "system":
                msgs.insert(0, {"role": "system", "content": "detailed thinking off"})
            else:
                msgs[0]["content"] = "detailed thinking off\n" + str(msgs[0]["content"])

        # Multimodal: attach images to the last user message (OpenAI vision format).
        # Never send image data to a model that is not declared vision-capable.
        if images and "vision" not in spec.capabilities:
            raise BadRequest(f"model '{spec.key}' does not accept image input")
        if images:
            last_user = next((m for m in reversed(msgs) if m.get("role") == "user"), None)
            if last_user is not None:
                content = [{"type": "text", "text": str(last_user.get("content", ""))}]
                for img in images:
                    content.append({"type": "image_url", "image_url": {"url": img}})
                last_user["content"] = content

        # Reasoning models spend part of the output budget on reasoning tokens. Phase 1: Inkling 2 Mini
        # returned truncated, unusable JSON at the 1,900-token generation budget and valid JSON on 4 of 4
        # calls at 6,000. A model that needs headroom declares a floor (ModelSpec.min_output_tokens).
        if spec.min_output_tokens:
            max_tokens = max(max_tokens, spec.min_output_tokens)
        payload: Dict[str, Any] = {
            "model": spec.model_id,
            "messages": msgs,
            "max_tokens": max_tokens,
            "temperature": spec.default_temperature if temperature is None else temperature,
            "stream": False,
        }
        for k, v in spec.request_params.items():
            payload.setdefault(k, v)
        data = await self._post("/chat/completions", payload, timeout=spec.timeout_s)
        choices = data.get("choices") or []
        if not choices:
            raise ProviderServerError("NVIDIA chat returned no choices")
        message = choices[0].get("message", {}) or {}
        text = message.get("content") or ""
        text = _strip_reasoning(text)
        if not text and message.get("reasoning_content"):
            text = _strip_reasoning(message["reasoning_content"])
        if expect_json and choices[0].get("finish_reason") == "length":
            # Cut off at max_tokens: the JSON is incomplete. Say so explicitly
            # (fallbackable) instead of surfacing a generic parse failure.
            raise MalformedOutput(
                f"model output truncated at max_tokens={max_tokens}",
                detail=f"completion_tokens={(data.get('usage') or {}).get('completion_tokens')}",
                usage=data.get("usage") or None,     # a cut-off answer is still billed
            )
        return {
            "text": text,
            "usage": data.get("usage") or {},
            "served_model": data.get("model"),
            "raw": {"finish_reason": choices[0].get("finish_reason")},
        }

    async def speech(
        self, spec: ModelSpec, text: str, *, voice: Optional[str] = None,
        response_format: str = "wav", language_code: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Magpie TTS on NVIDIA's hosted NVCF gRPC endpoint → WAV bytes.

        spec.model_id is the NVCF function id. The Riva client is synchronous, so
        the call runs in a worker thread with a gRPC deadline of spec.timeout_s.
        Silent or empty PCM is rejected: the caller must never cache fake audio.
        """
        text = (text or "").strip()
        if not text:
            raise BadRequest("speech text is empty")
        if len(text) > 600:
            raise BadRequest("speech text exceeds 600 characters")
        if response_format != "wav":
            raise BadRequest("only wav output is supported by the NVIDIA speech provider")
        if not _api_key():
            raise ConfigurationError("NVIDIA_API_KEY is not configured")
        params = spec.request_params
        voice = voice or params.get("voice", "Magpie-Multilingual.EN-US.Sofia")
        lang = language_code or params.get("language_code", "en-US")
        rate = int(params.get("sample_rate_hz", 22050))
        pcm = await asyncio.to_thread(_riva_synthesize, spec.model_id, text, voice, lang, rate, spec.timeout_s)
        if not pcm or pcm16_peak(pcm) < 200:
            raise ProviderServerError("NVIDIA speech returned empty or silent audio")
        return {"audio": pcm16_to_wav(pcm, rate), "content_type": "audio/wav",
                "voice": voice, "sample_rate_hz": rate}

    async def embed(
        self, spec: ModelSpec, inputs: List[str], input_type: str = "passage",
    ) -> Dict[str, Any]:
        payload = {
            "model": spec.model_id,
            "input": inputs,
            "input_type": "query" if input_type == "query" else "passage",
            "encoding_format": "float",
        }
        data = await self._post("/embeddings", payload, timeout=spec.timeout_s)
        rows = data.get("data") or []
        vectors = [r.get("embedding") for r in rows]
        return {"vectors": vectors, "usage": data.get("usage") or {}, "served_model": data.get("model")}

    async def rerank(
        self, spec: ModelSpec, query: str, passages: List[str],
    ) -> Dict[str, Any]:
        """Score passages against a query on NVIDIA's hosted retrieval endpoint.

        URL verified in Phase 1 (HTTP 200 for both rerankers):
            https://ai.api.nvidia.com/v1/retrieval/<model id>/reranking
        The underscore form (nemotron-3_5-rerank-...) answers 404. Returns
        {rankings: [{index, logit}] best first, usage}. Not routed by any task: reranking is a
        capability of the provider layer, available to a caller that names the model.
        """
        if not passages:
            return {"rankings": [], "usage": {}}
        base = os.environ.get("NVIDIA_RETRIEVAL_BASE_URL", "https://ai.api.nvidia.com/v1").rstrip("/")
        payload = {"model": spec.model_id, "query": {"text": query},
                   "passages": [{"text": p} for p in passages], "truncate": "END"}
        data = await self._post_url(f"{base}/retrieval/{spec.model_id}/reranking", payload, spec.timeout_s)
        rows = data.get("rankings")
        if not isinstance(rows, list):
            raise MalformedOutput("rerank response has no rankings")
        ranked = sorted(({"index": int(r["index"]), "logit": float(r.get("logit", 0.0))} for r in rows
                         if isinstance(r, dict) and "index" in r), key=lambda r: -r["logit"])
        return {"rankings": ranked, "usage": data.get("usage") or {}}
