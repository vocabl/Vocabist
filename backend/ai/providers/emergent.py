"""Emergent Universal LLM provider (GPT-5.6 Luna chat + OpenAI TTS).

Talks to the Emergent integration proxy directly over its OpenAI-compatible
HTTP API — the same endpoints the `emergentintegrations` SDK reaches through
LiteLLM (base `${INTEGRATION_PROXY_URL}/llm`, Bearer EMERGENT_LLM_KEY, optional
X-App-ID header). Calling it directly removes the SDK/LiteLLM dependency (which
has no build for every Python version) and gives the gateway real HTTP status
codes for its fallback decisions.

    chat   : POST {base}/chat/completions   model e.g. "gpt-5.6-luna"
    speech : POST {base}/audio/speech       model e.g. "tts-1", voice "alloy"

Free-tier Emergent keys only work from inside the Emergent platform; elsewhere
the proxy answers 403 FREE_USER_EXTERNAL_ACCESS_DENIED (mapped to AuthError, so
the gateway skips to another provider instead of retrying with the same key).
The key is never logged or returned.
"""
from __future__ import annotations

import os
from typing import Any, Dict, List, Optional

import httpx

from .base import BaseProvider
from ..registry import ModelSpec
from ..errors import (
    AuthError, BadRequest, ConfigurationError, ConnectionError_, ModelUnavailable,
    ProviderServerError, RateLimited, TimeoutError_,
)

_MP3_FORMATS = {"mp3"}


def _key() -> str:
    return os.environ.get("EMERGENT_LLM_KEY", "")


def _base_url() -> str:
    proxy = (os.environ.get("INTEGRATION_PROXY_URL") or os.environ.get("integration_proxy_url")
             or "https://integrations.emergentagent.com")
    return proxy.rstrip("/") + "/llm"


def _headers() -> Dict[str, str]:
    h = {"Authorization": f"Bearer {_key()}", "Content-Type": "application/json"}
    # Same app identification the SDK sends (APP_URL on preview, backend URL when deployed).
    app = os.environ.get("APP_URL") or os.environ.get("REACT_APP_BACKEND_URL")
    if app:
        h["X-App-ID"] = app
    return h


def _raise_for_status(resp: httpx.Response) -> None:
    status = resp.status_code
    snippet = (resp.text or "")[:300]
    code = ""
    try:
        code = str((resp.json() or {}).get("code") or "")
    except Exception:
        pass
    if status in (401, 403):
        if code == "FREE_USER_EXTERNAL_ACCESS_DENIED":
            raise AuthError("Emergent key only usable inside the Emergent platform", detail=code)
        raise AuthError("Emergent auth failed", detail=snippet)
    if status == 404 or status == 410:
        raise ModelUnavailable(f"Emergent model unavailable (HTTP {status})", detail=snippet)
    if status == 429:
        raise RateLimited("Emergent rate limited", detail=snippet)
    if status == 400 or status == 422:
        raise BadRequest("bad request to Emergent", detail=snippet)
    if status >= 500:
        raise ProviderServerError(f"Emergent server error {status}", detail=snippet)
    if status >= 400:
        raise ModelUnavailable(f"Emergent error {status}", detail=snippet)


class EmergentProvider(BaseProvider):
    name = "emergent"

    async def _post(self, path: str, payload: Dict[str, Any], timeout: float) -> httpx.Response:
        if not _key():
            raise ConfigurationError("EMERGENT_LLM_KEY is not configured")
        try:
            async with httpx.AsyncClient(timeout=timeout) as client:
                resp = await client.post(f"{_base_url()}{path}", headers=_headers(), json=payload)
        except httpx.TimeoutException:
            raise TimeoutError_("Emergent request timed out")
        except httpx.HTTPError as e:
            raise ConnectionError_(f"Emergent connection error: {type(e).__name__}")
        if resp.status_code >= 400:
            _raise_for_status(resp)
        return resp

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
        if images:
            if "vision" not in spec.capabilities:
                raise BadRequest(f"model '{spec.key}' does not accept image input")
            # OpenAI vision format; never drop the image silently.
            last_user = next((m for m in reversed(msgs) if m.get("role") == "user"), None)
            if last_user is None:
                last_user = {"role": "user", "content": ""}
                msgs.append(last_user)
            content = [{"type": "text", "text": str(last_user.get("content", ""))}]
            for img in images:
                content.append({"type": "image_url", "image_url": {"url": img}})
            last_user["content"] = content
        # Like the previous SDK path, no max_tokens/temperature are sent: GPT-5.x
        # models reject legacy sampling parameters.
        payload: Dict[str, Any] = {"model": spec.model_id, "messages": msgs, "stream": False}
        resp = await self._post("/chat/completions", payload, timeout=spec.timeout_s)
        try:
            data = resp.json()
        except Exception:
            raise ProviderServerError("Emergent returned non-JSON response")
        choices = data.get("choices") or []
        if not choices:
            raise ProviderServerError("Emergent chat returned no choices")
        text = (choices[0].get("message") or {}).get("content") or ""
        return {"text": str(text).strip(), "usage": data.get("usage") or {},
                "raw": {"finish_reason": choices[0].get("finish_reason")}}

    async def embed(self, spec: ModelSpec, inputs: List[str], input_type: str = "passage") -> Dict[str, Any]:
        raise ModelUnavailable("Emergent provider does not support embeddings")

    async def speech(
        self, spec: ModelSpec, text: str, *, voice: str = "alloy", response_format: str = "mp3",
    ) -> Dict[str, Any]:
        text = (text or "").strip()
        if not text:
            raise BadRequest("speech text is empty")
        if len(text) > 4096:
            raise BadRequest("speech text exceeds 4096 characters")
        payload: Dict[str, Any] = {"model": spec.model_id, "input": text, "voice": voice}
        if response_format != "mp3":
            payload["response_format"] = response_format
        resp = await self._post("/audio/speech", payload, timeout=spec.timeout_s)
        audio = resp.content or b""
        ctype = resp.headers.get("content-type", "")
        if response_format in _MP3_FORMATS and not is_mp3(audio):
            # A JSON error body with HTTP 200, or an empty stream: never cache it as audio.
            raise ProviderServerError(f"Emergent speech returned non-audio content ({ctype or 'unknown'})")
        return {"audio": audio, "content_type": ctype or "audio/mpeg"}


def is_mp3(data: bytes) -> bool:
    """MP3 container check: ID3 tag or an MPEG frame-sync header."""
    if not data or len(data) < 4:
        return False
    return data[:3] == b"ID3" or (data[0] == 0xFF and (data[1] & 0xE0) == 0xE0)
