"""Vocabist AI Gateway — the single entry point for all AI operations.

    run_chat / run_json / run_embedding / run_translation

Responsibilities:
  - resolve the capability-valid, enabled model chain for a task
  - attempt models in order with intelligent fallback (timeout/429/5xx/conn/
    unavailable/malformed) — never blind fallback on auth/bad-request
  - parse + optionally validate structured JSON output
  - record centralized usage and update live model status (no faked health)
"""
from __future__ import annotations

import asyncio
import logging
import os
import random
import re
import json
import time
import uuid
from dataclasses import dataclass, field
from collections import OrderedDict
from typing import Any, Callable, Dict, List, Optional, Tuple

from . import registry, router, usage, state_store, budget, health, policy, state_backend, diagnostics
from .providers import get_provider
from .errors import (
    AIError, NoModelAvailable, MalformedOutput, ConfigurationError, AuthError,
    RateLimited, ProviderServerError, ConnectionError_, BadRequest as BadRequestError,
    UnsupportedOperation, BudgetExceeded,
)
from .schemas import ModelStatus, Task, Capability

log = logging.getLogger("vocabist.ai.gateway")


@dataclass
class GatewayResult:
    ok: bool
    task: str
    text: str = ""
    data: Any = None
    model_key: Optional[str] = None
    provider: Optional[str] = None
    model_id: Optional[str] = None
    fallback_used: bool = False
    attempts: List[Dict[str, Any]] = field(default_factory=list)
    usage: Dict[str, Any] = field(default_factory=dict)
    request_id: str = ""
    # every model call made for this request, failed and successful, in order, each with
    # {model, provider, ok, reason, usage{prompt,completion,total,estimated}}; plus the
    # same-model retries (rate limit / 5xx waits)
    calls: List[Dict[str, Any]] = field(default_factory=list)
    retries: List[Dict[str, Any]] = field(default_factory=list)
    # the model id the provider says actually answered (may differ from model_id, e.g. an alias)
    served_model: Optional[str] = None
    # chain members passed over without a call: {model, reason} (open circuit, rate-limited provider)
    skipped: List[Dict[str, Any]] = field(default_factory=list)


_FENCE_RE = re.compile(r"^```(?:json)?|```$", re.MULTILINE)


def extract_json(text: str) -> Any:
    """Best-effort structured-output extraction. Raises MalformedOutput on failure."""
    if not text:
        raise MalformedOutput("empty model output")
    cleaned = _FENCE_RE.sub("", text).strip()
    # try whole string first
    try:
        return json.loads(cleaned)
    except Exception:
        pass
    # find the widest {...} or [...] span
    for open_c, close_c in (("{", "}"), ("[", "]")):
        s, e = cleaned.find(open_c), cleaned.rfind(close_c)
        if s != -1 and e != -1 and e > s:
            try:
                return json.loads(cleaned[s:e + 1])
            except Exception:
                continue
    raise MalformedOutput("could not parse JSON from model output")


# Transient provider errors are retried on the SAME model (bounded, exponential
# backoff) before the chain moves on. Embeddings get more retries because they
# deliberately have no fallback model. Timeouts / malformed output / unavailable
# models are not retried here: they fall through to the next model immediately.
TRANSIENT_ERRORS = (RateLimited, ProviderServerError, ConnectionError_)
CHAT_RETRIES = 1
EMBED_RETRIES = 2
RETRY_BACKOFF_S = 0.8


# In-process translation cache (per instance, bounded, TTL). Avoids repeat
# inference for the same word/sentence; no database table is needed.
TRANSLATION_CACHE_MAX = 4000
TRANSLATION_CACHE_TTL_S = 7 * 24 * 3600
_translation_cache: "OrderedDict[Tuple[str, str, str], Tuple[float, Dict[str, Any]]]" = OrderedDict()


def _translation_cache_get(key: Tuple[str, str, str]) -> Optional[Dict[str, Any]]:
    item = _translation_cache.get(key)
    if not item:
        return None
    ts, value = item
    if time.monotonic() - ts > TRANSLATION_CACHE_TTL_S:
        _translation_cache.pop(key, None)
        return None
    _translation_cache.move_to_end(key)
    return value


def _translation_cache_put(key: Tuple[str, str, str], value: Dict[str, Any]) -> None:
    _translation_cache[key] = (time.monotonic(), value)
    _translation_cache.move_to_end(key)
    while len(_translation_cache) > TRANSLATION_CACHE_MAX:
        _translation_cache.popitem(last=False)


# A provider's Retry-After up to this many seconds is honoured inline (same model, bounded
# retries). A longer one is not slept on inside a request: the error is raised with
# `retry_after` so the caller decides (generation jobs wait with heartbeats and
# cancellation checks; interactive features fail fast).
RETRY_AFTER_INLINE_MAX_S = 5.0


def rate_limit_skip_after(provider: str) -> int:
    """How many 429s from one provider in one request before its remaining models are
    skipped (another call on the same exhausted key would only be refused too).

    AI_RATE_LIMIT_SCOPE_<PROVIDER> / AI_RATE_LIMIT_SCOPE:
      'provider' - one key-wide limit: skip after the first 429;
      'model'    - per-model limits: never skip, fall back as usual;
      'auto'     - default: skip after two 429s from the same provider. NVIDIA's hosted
                   limits depend on the model, so one 429 does not prove the key is
                   exhausted, but two in one request is strong evidence that it is.
    """
    v = (os.environ.get(f"AI_RATE_LIMIT_SCOPE_{provider.upper()}")
         or os.environ.get("AI_RATE_LIMIT_SCOPE") or "auto").strip().lower()
    return {"provider": 1, "model": 10 ** 6}.get(v, 2)


def estimate_tokens(text: str) -> int:
    """Rough token count (~4 characters per token) for when a provider reports no usage."""
    return (len(text or "") + 3) // 4


def _prompt_chars(messages: List[Dict[str, Any]]) -> int:
    n = 0
    for m in messages or []:
        c = m.get("content", "")
        n += len(c) if isinstance(c, str) else len(json.dumps(c, default=str))
    return n


def call_usage(reported: Optional[Dict[str, Any]], *, messages: List[Dict[str, Any]],
               output: Optional[str] = None, prompt_processed: bool = True) -> Dict[str, Any]:
    """Token usage of one model call: the provider's numbers when it reported them,
    otherwise an estimate flagged `estimated: True`. A call rejected before inference
    (429, auth, bad request, connection failure) costs nothing: prompt_processed=False."""
    if reported and any(isinstance(reported.get(k), (int, float)) and reported.get(k)
                        for k in ("prompt_tokens", "completion_tokens", "total_tokens")):
        p = int(reported.get("prompt_tokens") or 0)
        c = int(reported.get("completion_tokens") or 0)
        t = int(reported.get("total_tokens") or (p + c))
        return {"prompt": p, "completion": c, "total": t, "estimated": False}
    if not prompt_processed:
        return {"prompt": 0, "completion": 0, "total": 0, "estimated": False}
    p = (_prompt_chars(messages) + 3) // 4
    c = estimate_tokens(output or "")
    return {"prompt": p, "completion": c, "total": p + c, "estimated": True}


# Failures after which the model did run on the prompt (and may have produced output).
_PROCESSED_FAILURES = {"malformed_output", "timeout"}


def backoff_seconds(task: str, n: int, retry_after: Optional[float] = None) -> float:
    """Wait before same-model retry number n+1: exponential, capped, with +/- jitter so concurrent
    jobs hitting the same limit do not retry in lockstep (a retry storm). A provider's Retry-After
    is a floor. RETRY_BACKOFF_S is read at call time so a test can set it to 0."""
    pol = policy.policy_for(task)
    base = RETRY_BACKOFF_S if pol.backoff_base_s is None else pol.backoff_base_s
    wait = min(pol.backoff_max_s, base * (2 ** n))
    if pol.jitter and wait > 0:
        wait *= 1 + random.uniform(-pol.jitter, pol.jitter)
    return max(wait, retry_after or 0.0)


class Gateway:
    async def _with_retry(self, call, *, retries: int, spec, task: str, attempt: int,
                          request_id: str, reserve_tokens: int = 1, user_id=None, admin_id=None, job_id=None,
                          retry_log: Optional[List[Dict[str, Any]]] = None, budget_default: Optional[int] = None):
        """Run one model's attempts. Every provider call gets its own budget reservation (ai/budget.py) BEFORE it
        is made; a transient failure that is retried finalizes its reservation here, the final outcome is
        finalized by the caller. Returns (output, reservation); a raised error carries `.reservation`."""
        for n in range(retries + 1):
            res = await budget.reserve(task, reserve_tokens, request_id=request_id, timeout_s=spec.timeout_s,
                                       default=budget_default)     # BudgetExceeded: no provider is called
            try:
                return await call(), res
            except TRANSIENT_ERRORS as e:
                ra = getattr(e, "retry_after", None)
                if n >= retries or (ra is not None and ra > RETRY_AFTER_INLINE_MAX_S):
                    e.reservation = res
                    raise
                # keep the transient failure visible in usage analytics; its reservation is finished here
                await usage.record(
                    task=task, provider=spec.provider, model=spec.key, success=False,
                    latency_ms=0, fallback=(attempt > 0), attempt=attempt, error_code=e.code,
                    http_status=getattr(e, "http_status", None), retries=n,
                    user_id=user_id, admin_id=admin_id, job_id=job_id, request_id=request_id, reservation=res,
                )
                wait = backoff_seconds(task, n, ra)
                if retry_log is not None:
                    retry_log.append({"model": spec.key, "provider": spec.provider, "reason": e.code,
                                      "retry_after": ra, "wait_s": round(wait, 2),
                                      "usage": {"prompt": 0, "completion": 0, "total": 0, "estimated": False}})
                await asyncio.sleep(wait)
            except Exception as e:
                try:
                    e.reservation = res
                except AttributeError:
                    pass
                raise

    async def _record(self, spec, *, success: bool, latency_ms: int, err: Optional[BaseException] = None) -> None:
        """Model runtime status and the circuit breaker after one attempt (one database update in database mode)."""
        # one sanitised line "<code> HTTP <status>: <message> (<provider detail>)" (ai/diagnostics.py), so the admin
        # panel can say exactly why a model failed instead of a generic "unavailable"
        text = diagnostics.error_text(err) if err is not None else ""
        if state_backend.mode() == "local":
            await self._update_status(spec, success=success, latency_ms=latency_ms, error=text)
            if success:
                health.breaker.record_success(spec.key)
            elif err is not None:
                health.breaker.record_failure(spec.key, err)
            return
        await health.record_async(spec.key, success=success, latency_ms=latency_ms, err=err, message=text)

    @staticmethod
    def _chat_tokens(spec, messages, max_tokens: int, images=None) -> int:
        """Reservation for one chat attempt: the prompt estimate plus every output token the request allows."""
        out = max(int(max_tokens or 0), int(getattr(spec, "min_output_tokens", None) or 0))
        return (_prompt_chars(messages) + 3) // 4 + out + 2000 * len(images or [])

    async def _update_status(self, spec, *, success: bool, latency_ms: int, error: str = "") -> None:
        patch: Dict[str, Any] = {"last_latency_ms": latency_ms}
        if success:
            patch["status"] = ModelStatus.AVAILABLE
            patch["last_success"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
            patch["last_error"] = ""
            patch["failure_count"] = 0
        else:
            patch["status"] = ModelStatus.UNAVAILABLE
            patch["last_error"] = error[:200]
            cfg = await state_store.load_config()
            cur = cfg.get("models", {}).get(spec.key, {})
            patch["failure_count"] = int(cur.get("failure_count", 0)) + 1
        await state_store.update_model_state(spec.key, patch)

    # ------------------------------------------------------------------ #
    # CHAT (optionally expecting JSON)
    # ------------------------------------------------------------------ #
    async def run_chat(
        self,
        task: str,
        messages: List[Dict[str, Any]],
        *,
        expect_json: bool = False,
        temperature: Optional[float] = None,
        max_tokens: int = 1500,
        images: Optional[List[str]] = None,
        prefer_model: Optional[str] = None,
        user_id: Optional[str] = None,
        admin_id: Optional[str] = None,
        job_id: Optional[str] = None,
        validate_text: Optional[Callable[[str], None]] = None,
        exclude_models: Optional[List[str]] = None,
    ) -> GatewayResult:
        """validate_text(text) may raise MalformedOutput to reject one model's answer
        (e.g. a translation in the wrong language); the chain then moves on. exclude_models: keys skipped for
        this request (a generation job's models that rejected its request or are degraded in this run)."""
        cfg = await state_store.load_config()
        chain = router.resolve_chain(task, cfg, prefer_model)
        if exclude_models:
            # filtered here, not in resolve_chain, so tools that replace resolve_chain (benchmark pinning) still work
            chain = [s for s in chain if s.key not in set(exclude_models)]
        request_id = uuid.uuid4().hex
        attempts: List[Dict[str, Any]] = []

        if not chain:
            raise NoModelAvailable(f"no enabled/capable model for task '{task}'")

        # Providers whose credentials failed in this request (auth/config). Their
        # other models are skipped, but models of OTHER providers are still tried:
        # each provider has its own key.
        blocked: set = set()
        rate_limited: set = set()      # providers treated as exhausted for this request
        limited_count: Dict[str, int] = {}
        calls: List[Dict[str, Any]] = []
        retries: List[Dict[str, Any]] = []
        skipped: List[str] = []
        skipped_info: List[Dict[str, Any]] = []
        task_policy = policy.policy_for(task)
        chat_retries = task_policy.retries if task_policy.retries is not None else CHAT_RETRIES
        # The breaker never removes the last way to serve a request: if every model in the chain is
        # open, ignore it for this request and try them in order.
        all_open = bool(chain) and not any([await health.would_allow_async(s.key) for s in chain])
        for i, spec in enumerate(chain):
            if spec.provider in blocked:
                continue
            if spec.provider in rate_limited:
                skipped.append(spec.key)     # same key, same limit: another call would only be refused
                skipped_info.append({"model": spec.key, "reason": "provider_rate_limited"})
                continue
            if not all_open and not await health.allow_async(spec.key):
                skipped.append(spec.key)
                skipped_info.append({"model": spec.key, "reason": "circuit_open"})
                log.warning("ai fallback: task=%s model=%s skipped (circuit open)", task, spec.key)
                continue
            # vision guard: only route images to vision-capable models
            use_images = images if (images and "vision" in spec.capabilities) else None
            provider = get_provider(spec.provider)
            start = time.monotonic()
            out: Optional[Dict[str, Any]] = None
            res = None
            retries_before = len(retries)
            try:
                out, res = await self._with_retry(
                    lambda: provider.chat(
                        spec, messages, temperature=temperature, max_tokens=max_tokens,
                        expect_json=expect_json, images=use_images,
                    ),
                    retries=chat_retries, spec=spec, task=task, attempt=i, request_id=request_id,
                    reserve_tokens=self._chat_tokens(spec, messages, max_tokens, use_images),
                    user_id=user_id, admin_id=admin_id, job_id=job_id, retry_log=retries,
                )
                data = None
                if expect_json:
                    data = extract_json(out["text"])  # may raise MalformedOutput → fallback
                if validate_text is not None:
                    validate_text(out["text"])        # may raise MalformedOutput → fallback
                latency = int((time.monotonic() - start) * 1000)
                await self._record(spec, success=True, latency_ms=latency)
                u = call_usage(out.get("usage"), messages=messages, output=out.get("text"))
                await usage.record(
                    task=task, provider=spec.provider, model=spec.key, success=True,
                    latency_ms=latency, fallback=(i > 0), attempt=i, usage=out.get("usage"), tokens=u,
                    http_status=200, retries=len(retries) - retries_before, served_model=out.get("served_model"),
                    user_id=user_id, admin_id=admin_id, job_id=job_id, request_id=request_id, reservation=res,
                )
                calls.append({"model": spec.key, "provider": spec.provider, "ok": True, "reason": None,
                              "attempt": i, "latency_ms": latency, "usage": u})
                if i > 0:
                    log.info("ai fallback: task=%s served by %s after %s", task, spec.key,
                             ", ".join(f"{a['model']}:{a['reason']}" for a in attempts) or "skipped models")
                return GatewayResult(
                    ok=True, task=task, text=out["text"], data=data, model_key=spec.key,
                    provider=spec.provider, model_id=spec.model_id, fallback_used=(i > 0),
                    attempts=attempts, usage=out.get("usage") or {}, request_id=request_id,
                    calls=calls, retries=retries, served_model=out.get("served_model"),
                    skipped=skipped_info,
                )
            except AIError as e:
                if isinstance(e, BudgetExceeded):
                    e.attempts = attempts
                    e.calls = calls
                    e.retries = retries
                    e.skipped = skipped
                    e.skipped_info = skipped_info
                    raise                          # the task's budget cannot cover another attempt: stop here
                res = getattr(e, "reservation", None) or res
                latency = int((time.monotonic() - start) * 1000)
                await self._record(spec, success=False, latency_ms=latency, err=e)
                reported = e.usage or (out or {}).get("usage")
                u = call_usage(reported, messages=messages, output=(out or {}).get("text"),
                               prompt_processed=e.code in _PROCESSED_FAILURES)
                await usage.record(
                    task=task, provider=spec.provider, model=spec.key, success=False,
                    latency_ms=latency, fallback=(i > 0), attempt=i, error_code=e.code,
                    usage=reported, tokens=u, http_status=getattr(e, "http_status", None),
                    retries=len(retries) - retries_before,
                    user_id=user_id, admin_id=admin_id, job_id=job_id, request_id=request_id, reservation=res,
                )
                attempts.append({
                    "model": spec.key, "provider": spec.provider, "reason": e.code,
                    "detail": e.detail, "attempt": i, "usage": u,
                    "retry_after": getattr(e, "retry_after", None),
                })
                calls.append({"model": spec.key, "provider": spec.provider, "ok": False, "reason": e.code,
                              "attempt": i, "latency_ms": latency, "usage": u})
                if isinstance(e, RateLimited):
                    limited_count[spec.provider] = limited_count.get(spec.provider, 0) + 1
                    if limited_count[spec.provider] >= rate_limit_skip_after(spec.provider):
                        rate_limited.add(spec.provider)
                if not e.fallbackable:
                    if isinstance(e, (ConfigurationError, AuthError)):
                        # this provider's key is unusable; other providers may still work
                        blocked.add(spec.provider)
                        continue
                    break  # bad request: another model would fail the same way
                continue

        err = NoModelAvailable(
            f"all models failed for task '{task}'",
            detail=", ".join(f"{a['model']}:{a['reason']}" for a in attempts),
        )
        err.attempts = attempts   # callers (generation jobs) classify the failure from these
        err.calls = calls
        err.retries = retries
        err.skipped = skipped
        err.skipped_info = skipped_info
        waits = [a["retry_after"] for a in attempts if a.get("retry_after") is not None]
        err.retry_after = max(waits) if waits else None
        raise err

    # ------------------------------------------------------------------ #
    # SPEECH (text-to-speech)
    # ------------------------------------------------------------------ #
    async def run_speech(
        self, text: str, *, voice: Optional[str] = None, response_format: str = "wav",
        language_code: Optional[str] = None,
        user_id: Optional[str] = None, admin_id: Optional[str] = None,
    ) -> GatewayResult:
        """Synthesize speech through the speech_synthesis route.

        GatewayResult.data holds the audio bytes; .text holds the content type.
        """
        task = Task.SPEECH_SYNTHESIS
        cfg = await state_store.load_config()
        chain = router.resolve_chain(task, cfg)
        request_id = uuid.uuid4().hex
        attempts: List[Dict[str, Any]] = []
        if not chain:
            raise NoModelAvailable("no enabled speech model")
        blocked: set = set()
        task_policy = policy.policy_for(task)
        speech_retries = task_policy.retries if task_policy.retries is not None else CHAT_RETRIES
        for i, spec in enumerate(chain):
            if spec.provider in blocked:
                continue
            if not await health.allow_async(spec.key):
                attempts.append({"model": spec.key, "reason": "circuit_open", "attempt": i})
                log.warning("ai fallback: task=%s model=%s skipped (circuit open)", task, spec.key)
                continue
            provider = get_provider(spec.provider)
            start = time.monotonic()
            res = None
            speech_tokens = len(text or "") // 4 + 1       # speech reports no token usage: the input estimate
            try:
                out, res = await self._with_retry(
                    lambda: provider.speech(spec, text, voice=voice, response_format=response_format,
                                            language_code=language_code),
                    retries=speech_retries, spec=spec, task=task, attempt=i, request_id=request_id,
                    reserve_tokens=speech_tokens,
                    user_id=user_id, admin_id=admin_id,
                )
                latency = int((time.monotonic() - start) * 1000)
                await self._record(spec, success=True, latency_ms=latency)
                # settled at the estimate (flagged estimated): a successful synthesis is never charged 0, so a speech
                # budget is enforceable
                await usage.record(
                    task=task, provider=spec.provider, model=spec.key, success=True,
                    latency_ms=latency, fallback=(i > 0), attempt=i, http_status=200,
                    tokens={"prompt": speech_tokens, "completion": 0, "total": speech_tokens, "estimated": True},
                    user_id=user_id, admin_id=admin_id, request_id=request_id, reservation=res,
                )
                return GatewayResult(
                    ok=True, task=task, text=out.get("content_type", ""), data=out["audio"],
                    model_key=spec.key, provider=spec.provider, model_id=spec.model_id,
                    fallback_used=(i > 0), attempts=attempts, request_id=request_id,
                )
            except AIError as e:
                if isinstance(e, BudgetExceeded):
                    raise                          # the task's budget cannot cover another attempt: stop here
                res = getattr(e, "reservation", None) or res
                latency = int((time.monotonic() - start) * 1000)
                await self._record(spec, success=False, latency_ms=latency, err=e)
                await usage.record(
                    task=task, provider=spec.provider, model=spec.key, success=False,
                    latency_ms=latency, fallback=(i > 0), attempt=i, error_code=e.code,
                    http_status=getattr(e, "http_status", None),
                    user_id=user_id, admin_id=admin_id, request_id=request_id, reservation=res,
                )
                attempts.append({"model": spec.key, "reason": e.code, "attempt": i})
                if not e.fallbackable:
                    if isinstance(e, (ConfigurationError, AuthError)):
                        blocked.add(spec.provider)
                        continue
                    break
        raise NoModelAvailable("all speech models failed")

    async def run_json(self, task: str, messages: List[Dict[str, Any]], **kw) -> GatewayResult:
        return await self.run_chat(task, messages, expect_json=True, **kw)

    # ------------------------------------------------------------------ #
    # EMBEDDINGS
    # ------------------------------------------------------------------ #
    async def run_embedding(
        self, inputs: List[str], *, input_type: str = "passage",
        prefer_model: Optional[str] = None, user_id: Optional[str] = None,
        admin_id: Optional[str] = None,
    ) -> GatewayResult:
        task = Task.SEMANTIC_EMBEDDING
        cfg = await state_store.load_config()
        chain = router.resolve_chain(task, cfg, prefer_model)
        if prefer_model:
            chain = [s for s in chain if s.key == prefer_model]
        # Vectors from different embedding models live in different spaces, so an
        # embedding request NEVER falls back to another model: exactly one model is
        # attempted (the explicitly requested one, else the routed primary). A
        # failure surfaces as an error instead of returning incompatible vectors.
        chain = chain[:1]
        request_id = uuid.uuid4().hex
        attempts: List[Dict[str, Any]] = []
        if not chain:
            raise NoModelAvailable("no enabled embedding model")
        embed_policy = policy.policy_for(task)
        embed_retries = embed_policy.retries if embed_policy.retries is not None else EMBED_RETRIES
        for i, spec in enumerate(chain):
            if not await health.allow_async(spec.key):
                attempts.append({"model": spec.key, "reason": "circuit_open", "attempt": i})
                log.warning("ai fallback: task=%s model=%s skipped (circuit open)", task, spec.key)
                continue
            provider = get_provider(spec.provider)
            start = time.monotonic()
            res = None
            try:
                out, res = await self._with_retry(
                    lambda: provider.embed(spec, inputs, input_type=input_type),
                    retries=embed_retries, spec=spec, task=task, attempt=i, request_id=request_id,
                    reserve_tokens=sum(len(t or "") for t in inputs) // 4 + 16 * max(1, len(inputs)),
                    user_id=user_id, admin_id=admin_id,
                )
                # Never return vectors that do not match the registered dimensions: they would be
                # stored in a column of another width, or compared across embedding spaces. No
                # truncation, no padding, no fallback.
                dims = spec.embedding_dims
                if dims:
                    bad = [len(v) if isinstance(v, list) else None for v in out["vectors"]
                           if not isinstance(v, list) or len(v) != dims]
                    if bad:
                        raise MalformedOutput(
                            f"embedding has {bad[0]} dimensions, expected {dims}; vectors are never "
                            f"truncated or padded", detail=f"model={spec.key}")
                latency = int((time.monotonic() - start) * 1000)
                await self._record(spec, success=True, latency_ms=latency)
                u = call_usage(out.get("usage"), messages=[{"content": t} for t in inputs])
                await usage.record(
                    task=task, provider=spec.provider, model=spec.key, success=True,
                    latency_ms=latency, fallback=(i > 0), attempt=i, usage=out.get("usage"), tokens=u,
                    http_status=200, served_model=out.get("served_model"),
                    user_id=user_id, admin_id=admin_id, request_id=request_id, reservation=res,
                )
                return GatewayResult(
                    ok=True, task=task, data=out["vectors"], model_key=spec.key,
                    provider=spec.provider, model_id=spec.model_id, fallback_used=(i > 0),
                    attempts=attempts, usage=out.get("usage") or {}, request_id=request_id,
                    served_model=out.get("served_model"),
                )
            except AIError as e:
                if isinstance(e, BudgetExceeded):
                    raise                          # the task's budget cannot cover another attempt: stop here
                res = getattr(e, "reservation", None) or res
                latency = int((time.monotonic() - start) * 1000)
                await self._record(spec, success=False, latency_ms=latency, err=e)
                await usage.record(
                    task=task, provider=spec.provider, model=spec.key, success=False,
                    latency_ms=latency, fallback=(i > 0), attempt=i, error_code=e.code,
                    http_status=getattr(e, "http_status", None),
                    user_id=user_id, admin_id=admin_id, request_id=request_id, reservation=res,
                )
                attempts.append({"model": spec.key, "reason": e.code, "attempt": i})
                if not e.fallbackable and not isinstance(e, ConfigurationError):
                    break
                continue
        raise NoModelAvailable("all embedding models failed")

    # ------------------------------------------------------------------ #
    # RERANK (provider capability; no task routes to it)
    # ------------------------------------------------------------------ #
    async def run_rerank(
        self, query: str, passages: List[str], *, model_key: str,
        user_id: Optional[str] = None, admin_id: Optional[str] = None,
    ) -> GatewayResult:
        """Rerank passages with one NAMED model. There is no default chain: no Vocabist workflow
        needs reranking (Phase 1: Rerank 8B improved recall@1 from 0.667 to 0.900 but costs about 4 s
        per query), so the capability exists and is tested, and nothing calls it. The model must be
        registered, rerank-capable, not retired and enabled by an admin; one attempt, no fallback."""
        spec = registry.get_model(model_key)
        if not spec or not spec.has(Capability.RERANK):
            raise BadRequestError(f"'{model_key}' is not a rerank model")
        cfg = await state_store.load_config()
        if not registry.is_enabled(spec, cfg.get("models", {})):
            raise NoModelAvailable(f"rerank model '{model_key}' is not enabled")
        if not await health.allow_async(spec.key):
            log.warning("ai fallback: task=rerank model=%s skipped (circuit open)", spec.key)
            raise NoModelAvailable(f"rerank model '{model_key}' temporarily unavailable (circuit open)")
        task = "rerank"
        request_id = uuid.uuid4().hex
        provider = get_provider(spec.provider)
        start = time.monotonic()
        try:
            out, res = await self._with_retry(
                lambda: provider.rerank(spec, query, passages),
                retries=CHAT_RETRIES, spec=spec, task=task, attempt=0, request_id=request_id,
                reserve_tokens=(len(query or "") + sum(len(x or "") for x in passages)) // 4 + 16,
                user_id=user_id, admin_id=admin_id,
            )
        except AIError as e:
            if isinstance(e, BudgetExceeded):
                raise
            latency = int((time.monotonic() - start) * 1000)
            await self._record(spec, success=False, latency_ms=latency, err=e)
            await usage.record(task=task, provider=spec.provider, model=spec.key, success=False,
                               latency_ms=latency, error_code=e.code, http_status=getattr(e, "http_status", None),
                               user_id=user_id, admin_id=admin_id, request_id=request_id,
                               reservation=getattr(e, "reservation", None))
            raise
        latency = int((time.monotonic() - start) * 1000)
        await self._record(spec, success=True, latency_ms=latency)
        u = call_usage(out.get("usage"), messages=[{"content": query}] + [{"content": x} for x in passages])
        await usage.record(task=task, provider=spec.provider, model=spec.key, success=True, latency_ms=latency,
                           usage=out.get("usage"), tokens=u, http_status=200, user_id=user_id, admin_id=admin_id,
                           request_id=request_id, reservation=res)
        return GatewayResult(ok=True, task=task, data=out["rankings"], model_key=spec.key,
                             provider=spec.provider, model_id=spec.model_id, usage=out.get("usage") or {},
                             request_id=request_id)

    # ------------------------------------------------------------------ #
    # TRANSLATION
    # ------------------------------------------------------------------ #
    async def run_translation(
        self, text: str, *, source_language: str = "auto", target_language: str,
        prefer_model: Optional[str] = None, user_id: Optional[str] = None,
        admin_id: Optional[str] = None,
    ) -> GatewayResult:
        """Translate with source detection, output-language verification and caching.

        GatewayResult.data = {source_language, detected_source_language,
        target_language, cached}. A model whose answer is not in the target language
        (or is the untranslated input) counts as a failed attempt.
        """
        from . import prompts, language
        text = (text or "").strip()
        if not text:
            raise BadRequestError("text is empty")
        tgt = language.normalize_code(target_language)
        if not tgt:
            raise BadRequestError("target_language is required")
        if not language.is_supported(tgt):
            raise BadRequestError(f"unsupported target_language '{target_language}'")
        src = language.normalize_code(source_language)
        if src and not language.is_supported(src):
            raise BadRequestError(f"unsupported source_language '{source_language}'")
        detected = language.detect(text)
        # Short phrases often carry no detectable stopwords. Without a named source,
        # Riva was observed translating the instruction text itself, so Latin-script
        # input of unknown language is treated as English (the app teaches English).
        effective_src = src or detected or ("en" if language.mostly_latin(text) else None)
        meta = {"source_language": effective_src, "detected_source_language": detected,
                "target_language": tgt, "cached": False}
        if effective_src and effective_src == tgt:
            return GatewayResult(ok=True, task=Task.TRANSLATION, text=text, data=meta,
                                 model_key=None, provider=None)

        cache_key = (" ".join(text.split()).lower(), effective_src or "auto", tgt)
        if prefer_model is None:
            hit = _translation_cache_get(cache_key)
            if hit is not None:
                return GatewayResult(ok=True, task=Task.TRANSLATION, text=hit["text"],
                                     data={**meta, "cached": True}, model_key=hit["model_key"],
                                     provider=hit["provider"], model_id=hit["model_id"])

        def check(out: str) -> None:
            cleaned = (out or "").strip()
            if not cleaned:
                raise MalformedOutput("empty translation")
            if not language.output_matches(cleaned, tgt):
                raise MalformedOutput(f"translation is not in {tgt}", detail=cleaned[:80])
            if (" ".join(cleaned.split()).lower() == cache_key[0] and len(text.split()) > 2
                    and effective_src and effective_src != tgt):
                raise MalformedOutput("model returned the untranslated input")

        # Instruction in the USER turn: Riva ignores system-message instructions.
        messages = [
            {"role": "user", "content": prompts.translate_user(effective_src or "auto", tgt, text)},
        ]
        res = await self.run_chat(
            Task.TRANSLATION, messages, expect_json=False,
            max_tokens=min(1200, 64 + 4 * len(text)), temperature=0.0,
            prefer_model=prefer_model, user_id=user_id, admin_id=admin_id,
            validate_text=check,
        )
        res.text = (res.text or "").strip()
        res.data = meta
        _translation_cache_put(cache_key, {"text": res.text, "model_key": res.model_key,
                                           "provider": res.provider, "model_id": res.model_id})
        return res

    # ------------------------------------------------------------------ #
    # PING — real availability probe (updates live status, never faked)
    # ------------------------------------------------------------------ #
    async def ping(self, model_key: str) -> Dict[str, Any]:
        """Admin "ping": one minimal provider call, accounted like a model-health probe (task model_health_check,
        its own daily budget, never part of application usage)."""
        from .monitor import MONITOR_TASK, PROBE_MAX_TOKENS, default_daily_tokens, probe_request
        spec = registry.get_model(model_key)
        if not spec:
            return {"model": model_key, "status": "UNKNOWN", "error": "unknown model"}
        if spec.retired:
            # never call a retired model: the provider has ended it (HTTP 410) and a failed ping would only add noise
            return {"model": model_key, "status": ModelStatus.UNAVAILABLE, "error": "retired",
                    "detail": f"retired by provider: {spec.retired}", "called_provider": False}
        request_id = uuid.uuid4().hex
        kind, send, msgs = probe_request(spec)          # the endpoint that matches the capability (rerank: /reranking)
        res = await budget.reserve(MONITOR_TASK, self._chat_tokens(spec, msgs, PROBE_MAX_TOKENS), request_id=request_id,
                                   timeout_s=spec.timeout_s, default=default_daily_tokens())
        start = time.monotonic()
        try:
            out = await send()
            latency = int((time.monotonic() - start) * 1000)
            await self._record(spec, success=True, latency_ms=latency)
            u = call_usage((out or {}).get("usage") if isinstance(out, dict) else None, messages=msgs,
                           output=(out or {}).get("text") if isinstance(out, dict) else None)
            await usage.record(task=MONITOR_TASK, provider=spec.provider, model=spec.key, success=True,
                               latency_ms=latency, tokens=u, http_status=200, request_id=request_id, reservation=res)
            result: Dict[str, Any] = {"model": model_key, "status": ModelStatus.AVAILABLE, "latency_ms": latency,
                                      "method": kind}
            if kind == "embedding":
                vecs = (out or {}).get("vectors") or []
                dims = len(vecs[0]) if vecs and isinstance(vecs[0], list) else None
                store_dims = registry.active_embedding_identity()[3]
                result["dims"] = dims
                result["store_dims"] = store_dims
                result["compatible_with_store"] = bool(dims == store_dims and spec.key in registry.EMBEDDING_IDENTITIES)
                if not result["compatible_with_store"]:
                    result["note"] = (f"the endpoint answers ({dims} dimensions), but the stored vectors are {store_dims}-"
                                      f"dimensional from another model: not usable without a re-embedding migration")
            return result
        except AIError as e:
            latency = int((time.monotonic() - start) * 1000)
            await self._record(spec, success=False, latency_ms=latency, err=e)
            await usage.record(task=MONITOR_TASK, provider=spec.provider, model=spec.key, success=False,
                               latency_ms=latency, error_code=e.code, http_status=getattr(e, "http_status", None),
                               usage=getattr(e, "usage", None), request_id=request_id, reservation=res)
            code, http, _ = diagnostics.parse_error(diagnostics.error_text(e))
            availability, reason, rec = diagnostics.classify(code, http)
            return {"model": model_key, "status": (ModelStatus.DEGRADED if e.code in diagnostics.NOT_AVAILABILITY
                                                   else ModelStatus.UNAVAILABLE),
                    "error": e.code, "http_status": getattr(e, "http_status", None), "method": kind,
                    "detail": diagnostics.error_text(e), "availability": availability, "reason": reason,
                    "recommendation": rec}


gateway = Gateway()
