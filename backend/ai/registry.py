"""Centralized model registry.

Each model declares provider, model_id, capabilities, modality, default params
and a human display name. Enable/disable + live availability status are layered
on top from the persistent config store (state_store).

Model availability is NEVER faked: a model's runtime status starts UNKNOWN (or
DISABLED if its provider has no API key) and only moves to AVAILABLE/UNAVAILABLE
after a real provider call or explicit ping updates it.
"""
from __future__ import annotations

import os
from typing import Any, Dict, List, Optional, Tuple

from . import benchmark_summary
from .schemas import Capability, Modality, ModelStatus, Lifecycle

# What is known about NVIDIA's hosted free endpoints' limits. NVIDIA does not publish per-model
# limits; the figure below is the commonly quoted per-key ceiling and is NOT a contract.
NVIDIA_RATE_LIMIT: Dict[str, Any] = {
    "scope": "per API key",
    "documented_requests_per_minute": 40,
    "per_model_limits_published": False,
    "verified": False,
    "note": "Free-endpoint quota, not per-token billing. Limits vary by model and are not published by "
            "NVIDIA; the gateway honours Retry-After and stops using a provider after repeated 429s.",
}
NVIDIA_BASE_DEFAULT = "https://integrate.api.nvidia.com/v1"


class ModelSpec:
    def __init__(
        self,
        key: str,
        provider: str,
        model_id: str,
        display_name: str,
        capabilities: List[str],
        modality: str,
        *,
        enabled: bool = True,
        default_temperature: Optional[float] = None,
        context: Optional[str] = None,
        notes: str = "",
        request_params: Optional[Dict[str, Any]] = None,
        retired: Optional[str] = None,
        timeout_s: float = 120.0,
        # --- authoritative metadata (Phase 2). None / "" means "not verified", never a guess. ---
        family: str = "",
        endpoint_type: str = "chat_completions",   # chat_completions | embeddings | rerank | nvcf_grpc_tts
        api_compat: str = "openai",                 # openai | nvidia_retrieval | nvcf_grpc
        experimental: bool = False,                 # hosted endpoint verified, but off by default and in no default route
        routing_blockers: Optional[List[str]] = None,  # reasons this model must not be routed even if enabled
        free_tier: Optional[bool] = None,
        context_tokens: Optional[int] = None,       # only when verified
        max_output_tokens: Optional[int] = None,    # only when verified
        min_output_tokens: Optional[int] = None,    # floor for max_tokens: reasoning models need headroom
        json_mode: Optional[bool] = None,           # response_format json_object accepted (None = untested)
        embedding_dims: Optional[int] = None,
        rate_limit: Optional[Dict[str, Any]] = None,
        fallback_eligible: bool = True,
        system_thinking_off: bool = False,          # legacy: prepend "detailed thinking off" to JSON requests
        verified_on: Optional[str] = None,          # date the hosted endpoint was last seen answering
    ):
        self.key = key
        self.provider = provider
        self.model_id = model_id
        self.display_name = display_name
        self.capabilities = capabilities
        self.modality = modality
        self.enabled = enabled
        self.default_temperature = default_temperature
        self.context = context
        self.notes = notes
        # Extra provider request fields for this model (e.g. chat_template_kwargs).
        self.request_params = dict(request_params or {})
        # Set when the provider has permanently withdrawn the model (e.g. HTTP 410).
        # A retired model is never routable and cannot be re-enabled by admin state;
        # it stays registered so historical usage and stored data still resolve.
        self.retired = retired
        # Per-request timeout for this model (seconds).
        self.timeout_s = float(timeout_s)
        self.family = family
        self.endpoint_type = endpoint_type
        self.api_compat = api_compat
        self.experimental = experimental
        self.routing_blockers = list(routing_blockers or [])
        self.free_tier = free_tier
        self.context_tokens = context_tokens
        self.max_output_tokens = max_output_tokens
        self.min_output_tokens = min_output_tokens
        self.json_mode = json_mode
        self.embedding_dims = embedding_dims
        self.rate_limit = rate_limit
        self.fallback_eligible = fallback_eligible
        self.system_thinking_off = system_thinking_off
        self.verified_on = verified_on

    def has(self, cap: str) -> bool:
        return cap in self.capabilities

    @property
    def routable(self) -> bool:
        """May this model appear in a routing chain at all? (Enabled is a separate, admin-controlled switch.)"""
        return not self.retired and not self.routing_blockers

    @property
    def lifecycle(self) -> str:
        if self.retired:
            return Lifecycle.RETIRED
        if self.experimental:
            return Lifecycle.EXPERIMENTAL
        return Lifecycle.ACTIVE if self.enabled else Lifecycle.INACTIVE

    def to_public(self) -> Dict[str, Any]:
        ev = benchmark_summary.effective(self.model_id, self.key)
        return {
            # --- existing fields (unchanged) ---
            "key": self.key,
            "provider": self.provider,
            "model_id": self.model_id,
            "display_name": self.display_name,
            "capabilities": self.capabilities,
            "modality": self.modality,
            "enabled": self.enabled,
            "default_temperature": self.default_temperature,
            "context": self.context,
            "notes": self.notes,
            "retired": self.retired,
            "timeout_s": self.timeout_s,
            # --- Phase 2 metadata ---
            "family": self.family,
            "lifecycle": self.lifecycle,
            "endpoint_type": self.endpoint_type,
            "api_compat": self.api_compat,
            "routable": self.routable,
            "routing_blockers": self.routing_blockers,
            "free_tier": self.free_tier,
            "context_tokens": self.context_tokens,
            "max_output_tokens": self.max_output_tokens,
            "min_output_tokens": self.min_output_tokens,
            "structured_output": self.has(Capability.STRUCTURED_OUTPUT),
            "json_mode": self.json_mode,
            "tool_calling": self.has(Capability.TOOL_CALLING),
            "vision": self.has(Capability.VISION),
            "audio_output": self.has(Capability.SPEECH),
            "audio_input": False,
            "embedding_dims": self.embedding_dims,
            "rate_limit": self.rate_limit,
            "fallback_eligible": self.fallback_eligible and self.routable,
            "verified_on": self.verified_on,
            "benchmark": ev,
            "benchmark_score": (ev or {}).get("headline"),
            "benchmark_date": benchmark_summary.evidence_date(ev),
            "latency_ms": (ev or {}).get("latency_ms"),
            "reliability": ({**((ev or {}).get("http_reliability") or {}), **((ev or {}).get("output_reliability") or {})}
                            or None),
        }


# --------------------------------------------------------------------------- #
# Canonical registry (defaults). Overrides merged from state_store at runtime.
# --------------------------------------------------------------------------- #
_MODELS: Dict[str, ModelSpec] = {
    "nemotron-lightning": ModelSpec(
        "nemotron-lightning", "nvidia", "nvidia/nemotron-3.5-lightning-30b-a3b",
        "Nemotron 3.5 Lightning 30B A3B",
        [Capability.CHAT, Capability.REASONING, Capability.STRUCTURED_OUTPUT],
        Modality.TEXT, default_temperature=0.4, context="long",
        notes="Fast / high-volume bulk generation & enrichment.",
        # Nemotron 3.5 reasoning is a chat-template switch. Without it the model
        # thinks out loud: JSON calls truncate (verified 2026-12-02: coach/classify
        # hit max_tokens) and plain-text calls leak "Here's a thinking process".
        request_params={"chat_template_kwargs": {"enable_thinking": False}},
        timeout_s=90.0,
    ),
    "nemotron-bolt": ModelSpec(
        "nemotron-bolt", "nvidia", "nvidia/nemotron-3.5-bolt-e4b", "Nemotron 3.5 Bolt E4B",
        [Capability.CHAT, Capability.REASONING, Capability.STRUCTURED_OUTPUT,
         Capability.TRANSLATION],
        Modality.TEXT, default_temperature=0.3,
        notes="Small, fast text model. Replaces retired GPT-OSS-20B for light tasks "
              "(classification, short enrichment) and as a general fallback.",
        request_params={"chat_template_kwargs": {"enable_thinking": False}},
        timeout_s=60.0,
    ),
    "kimi-k3": ModelSpec(
        "kimi-k3", "nvidia", "moonshotai/kimi-k3", "Kimi K3 (retired)",
        [Capability.CHAT, Capability.REASONING, Capability.VISION,
         Capability.TOOL_CALLING, Capability.LONG_CONTEXT, Capability.STRUCTURED_OUTPUT],
        Modality.MULTIMODAL, default_temperature=0.6, context="long",
        notes="Advanced / agentic / complex reasoning & multimodal.",
        retired="HTTP 410, end of life 2026-10-15",
    ),
    "gpt-oss-20b": ModelSpec(
        "gpt-oss-20b", "nvidia", "openai/gpt-oss-20b", "GPT-OSS-20B (retired)",
        [Capability.CHAT, Capability.REASONING, Capability.TOOL_CALLING,
         Capability.STRUCTURED_OUTPUT],
        Modality.TEXT, default_temperature=0.3,
        notes="Lightweight reasoning / classification / inexpensive fallback. Text-only.",
        retired="HTTP 410, end of life 2026-11-18",
    ),
    # v1 embedding identity (embedding_model='nemotron-embed', version 'v1').
    # NVIDIA end-of-life 2026-11-23 (HTTP 410). Kept: the 767 stored v1 vectors
    # and historical usage reference this key.
    "nemotron-embed": ModelSpec(
        "nemotron-embed", "nvidia", "nvidia/nemotron-3-embed-1b", "Nemotron 3 Embed 1B (retired)",
        [Capability.EMBEDDING], Modality.EMBEDDING,
        notes="RETIRED by NVIDIA (HTTP 410). Embeddings only — semantic search / similarity / RAG.",
        retired="HTTP 410, end of life 2026-11-23",
    ),
    # v2 embedding identity (embedding_model='nvidia/nemotron-3.5-embed-1b', version 'v2').
    # Verified served ID; 2048-d float vectors; asymmetric query/passage input_type.
    # Active production embedding model (see ACTIVE_EMBEDDING_KEY).
    "nemotron-embed-v2": ModelSpec(
        "nemotron-embed-v2", "nvidia", "nvidia/nemotron-3.5-embed-1b", "Nemotron 3.5 Embed 1B",
        [Capability.EMBEDDING], Modality.EMBEDDING,
        notes="Production embedding model (v2). Never mix with v1 vectors.",
        timeout_s=30.0,   # observed 0.4-1.5 s per call; interactive search must not hang
    ),
    "riva-translate": ModelSpec(
        "riva-translate", "nvidia", "nvidia/riva-translate-4b-instruct-v2",
        "Riva Translate 4B Instruct v2",
        [Capability.TRANSLATION], Modality.TRANSLATION,
        notes="Dedicated translation capability. Instructions must be in the user turn: "
              "with the documented system-prompt form it answered in Norwegian/Danish "
              "for every target (verified 2026-12-02).",
        # Hosted latency is bursty, independent of request parameters (2026-12-02:
        # 24 direct calls at 0.5-3.0 s, one 16.5 s outlier; one cold start of 96 s;
        # a ~1 min window where every call exceeded 8 s). Healthy calls finish well
        # under 5 s, so fail over to Super VL (~0.9 s) after 5 s instead of holding
        # the learner's request.
        timeout_s=5.0,
    ),
    "nemotron-super": ModelSpec(
        "nemotron-super", "nvidia", "nvidia/nemotron-3-super-120b-a12b",
        "Nemotron 3 Super 120B A12B (retired)",
        [Capability.CHAT, Capability.REASONING, Capability.LONG_CONTEXT,
         Capability.TOOL_CALLING, Capability.STRUCTURED_OUTPUT],
        Modality.TEXT, default_temperature=0.5, context="long",
        notes="High-quality / advanced reasoning & final content evaluation.",
        retired="HTTP 410 (Gone), observed 2026-12-02",
    ),
    "nemotron-super-vl": ModelSpec(
        "nemotron-super-vl", "nvidia", "nvidia/nemotron-3.5-super-vl-120b-a12b",
        "Nemotron 3.5 Super VL 120B A12B",
        [Capability.CHAT, Capability.VISION, Capability.REASONING,
         Capability.STRUCTURED_OUTPUT, Capability.TRANSLATION],
        Modality.MULTIMODAL, default_temperature=0.2,
        notes="Vision-language model. Primary for Visual Capture (image → vocabulary).",
        # Reasoning mode is a chat-template switch on this model; keep JSON output clean.
        request_params={"chat_template_kwargs": {"enable_thinking": False}},
    ),
    # Third-party model on NVIDIA's hosted catalogue. Phase 1 scored it 0.0 because the request let reasoning
    # consume the whole output budget; the closure runs (48623499103, 48628250880) found the two settings it
    # needs. With reasoning_effort=low and a 6,000-token output floor: 12 of 12 valid calls, 104 of 120 new
    # unique words, median call 13 s. At default effort it used all 6,000 tokens on reasoning (2 of 2 calls).
    "inkling-2-mini": ModelSpec(
        "inkling-2-mini", "nvidia", "thinkingmachines/inkling-2-mini", "Inkling 2 Mini",
        [Capability.CHAT, Capability.STRUCTURED_OUTPUT],
        Modality.TEXT, default_temperature=0.4,
        notes="Third-party finalist (Thinking Machines). Fallback for bulk vocabulary generation behind Super VL "
              "and Bolt. Needs reasoning_effort=low and a 6,000-token output floor (both applied by the registry); "
              "uses about twice the tokens per new word of the Nemotron models.",
        request_params={"reasoning_effort": "low"}, min_output_tokens=6000, timeout_s=60.0,
    ),
    # Retired by NVIDIA (HTTP 410 Gone, observed 2026-12-01). Kept registered so
    # historical usage/insights still resolve; removed from all routing chains.
    "muse-glimmer": ModelSpec(
        "muse-glimmer", "nvidia", "meta/muse-glimmer-30b", "Muse Glimmer 30B (retired)",
        [Capability.CHAT, Capability.VISION, Capability.REASONING,
         Capability.TOOL_CALLING, Capability.STRUCTURED_OUTPUT],
        Modality.MULTIMODAL, default_temperature=0.5, enabled=False,
        notes="RETIRED by NVIDIA (HTTP 410). Replaced by nemotron-super-vl.",
        retired="HTTP 410, end of life 2026-11-24",
    ),
    # NVIDIA-hosted Magpie TTS Multilingual (NVCF gRPC, grpc.nvcf.nvidia.com:443,
    # same NVIDIA_API_KEY). Verified 2026-12-02: real 22.05 kHz PCM speech for single
    # words (~1 s audio, 0.3-2.4 s latency) and sentences. The model_id is the NVCF
    # function id; the provider wraps PCM in WAV, which iOS and Android both play.
    "magpie-tts": ModelSpec(
        "magpie-tts", "nvidia", "877104f7-e885-42b9-8de8-f6e4c6303969",
        "Magpie TTS Multilingual",
        [Capability.SPEECH], Modality.AUDIO,
        notes="Pronunciation + example-sentence audio. Voices Magpie-Multilingual.EN-US.*.",
        request_params={"voice": "Magpie-Multilingual.EN-US.Sofia", "language_code": "en-US",
                        "sample_rate_hz": 22050},
        timeout_s=20.0,
    ),
}


# --------------------------------------------------------------------------- #
# Experimental records: hosted endpoint VERIFIED by the Phase 1 benchmark (run 48598650133), but off by
# default and in no default route. An admin can enable one and add it to a chain; nothing here changes
# what production does until that happens. Models whose hosted endpoint could not be verified (Nemotron
# Parse, Nemotron Transcribe, GLiNER2 PII) are deliberately NOT registered: see
# docs/ai/MODEL_REGISTRY.md "Not registered".
# --------------------------------------------------------------------------- #
_MODELS.update({
    "nemotron-ultra": ModelSpec(
        "nemotron-ultra", "nvidia", "nvidia/nemotron-3-ultra-550b-a55b", "Nemotron 3 Ultra 550B A55B",
        [Capability.CHAT, Capability.REASONING, Capability.STRUCTURED_OUTPUT],
        Modality.TEXT, default_temperature=0.4, enabled=False, experimental=True,
        notes="Best vocabulary quality in Phase 1 (stage 2: 91.7, 30 of 30 calls valid, 235 of 300 new unique "
              "words) but a 31 s median and 56 s p95 call. Suited to offline bulk jobs, not interactive requests.",
        request_params={"chat_template_kwargs": {"enable_thinking": False}},
        timeout_s=150.0,
    ),
    "nemotron-nano-omni": ModelSpec(
        "nemotron-nano-omni", "nvidia", "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning",
        "Nemotron 3 Nano Omni 30B A3B",
        [Capability.CHAT, Capability.REASONING, Capability.STRUCTURED_OUTPUT, Capability.VISION],
        Modality.MULTIMODAL, default_temperature=0.3, enabled=False, experimental=True,
        notes="Fast (median call 2.2 s) but unreliable for vocabulary generation (stage 1: 58.4, JSON 0.11). "
              "Transcribed 3 test phrases with 4.8% WER through chat input_audio; there is no gateway "
              "speech-recognition path, so audio input is not wired.",
        request_params={"chat_template_kwargs": {"enable_thinking": False}},
    ),
    "nemotron-embed-8b": ModelSpec(
        "nemotron-embed-8b", "nvidia", "nvidia/nemotron-3.5-embed-8b", "Nemotron 3.5 Embed 8B",
        [Capability.EMBEDDING], Modality.EMBEDDING, enabled=False, experimental=True,
        notes="Better retrieval than Embed 1B in Phase 1 (MRR 0.860 vs 0.807) but returns 4096 dimensions.",
        routing_blockers=["returns 4096 dimensions; word_embeddings is vector(2048) and vectors must never be "
                          "truncated or mixed (see docs/ai/EMBEDDING_STRATEGY.md)"],
        timeout_s=30.0,
    ),
    "nemotron-rerank-1b": ModelSpec(
        "nemotron-rerank-1b", "nvidia", "nvidia/nemotron-3.5-rerank-1b", "Nemotron 3.5 Rerank 1B",
        [Capability.RERANK], Modality.TEXT, enabled=False, experimental=True,
        notes="Fast (median 225 ms) but no meaningful gain over embeddings alone (recall@1 0.700 vs 0.667).",
        timeout_s=30.0,
    ),
    "nemotron-rerank-8b": ModelSpec(
        "nemotron-rerank-8b", "nvidia", "nvidia/nemotron-3.5-rerank-8b", "Nemotron 3.5 Rerank 8B",
        [Capability.RERANK], Modality.TEXT, enabled=False, experimental=True,
        notes="Largest retrieval gain in Phase 1 (recall@1 0.900, MRR 0.944) at about 4 s per query: too slow "
              "for interactive search.",
        timeout_s=60.0,
    ),
    "nemotron-content-safety": ModelSpec(
        "nemotron-content-safety", "nvidia", "nvidia/nemotron-3.5-content-safety", "Nemotron 3.5 Content Safety",
        [Capability.MODERATION], Modality.TEXT, enabled=False, experimental=True,
        notes="Classified 6 of 6 test inputs correctly (reply format 'User Safety: safe|unsafe'). Too small a "
              "sample to rely on; no Vocabist workflow calls it.",
        timeout_s=30.0,
    ),
})


# --------------------------------------------------------------------------- #
# Verified metadata. One table, so a fact about a model is stated once. A value is only here when a
# call, a benchmark or provider documentation established it; anything else stays None / "".
# --------------------------------------------------------------------------- #
_VERIFIED = "2026-12-10"      # Phase 1 live benchmark, run 48598650133
_METADATA: Dict[str, Dict[str, Any]] = {
    "nemotron-lightning": dict(family="Nemotron 3.5", free_tier=True, rate_limit=NVIDIA_RATE_LIMIT, verified_on=_VERIFIED),
    "nemotron-bolt": dict(family="Nemotron 3.5", free_tier=True, rate_limit=NVIDIA_RATE_LIMIT, verified_on=_VERIFIED),
    "nemotron-super-vl": dict(family="Nemotron 3.5", free_tier=True, rate_limit=NVIDIA_RATE_LIMIT, verified_on=_VERIFIED),
    "nemotron-embed-v2": dict(family="Nemotron 3.5", endpoint_type="embeddings", embedding_dims=2048,
                              free_tier=True, rate_limit=NVIDIA_RATE_LIMIT, fallback_eligible=False,
                              verified_on=_VERIFIED),
    "riva-translate": dict(family="Riva Translate", free_tier=True, rate_limit=NVIDIA_RATE_LIMIT,
                           verified_on=_VERIFIED),
    "magpie-tts": dict(family="Magpie TTS", endpoint_type="nvcf_grpc_tts", api_compat="nvcf_grpc", free_tier=True,
                       rate_limit=NVIDIA_RATE_LIMIT, fallback_eligible=False, verified_on=_VERIFIED),
    "inkling-2-mini": dict(family="Inkling 2", free_tier=True, rate_limit=NVIDIA_RATE_LIMIT, json_mode=True,
                           verified_on=_VERIFIED),
    "nemotron-ultra": dict(family="Nemotron 3", free_tier=True, rate_limit=NVIDIA_RATE_LIMIT, verified_on=_VERIFIED),
    "nemotron-nano-omni": dict(family="Nemotron 3", free_tier=True, rate_limit=NVIDIA_RATE_LIMIT, verified_on=_VERIFIED),
    "nemotron-embed-8b": dict(family="Nemotron 3.5", endpoint_type="embeddings", embedding_dims=4096,
                              free_tier=True, rate_limit=NVIDIA_RATE_LIMIT, fallback_eligible=False,
                              verified_on=_VERIFIED),
    "nemotron-rerank-1b": dict(family="Nemotron 3.5", endpoint_type="rerank", api_compat="nvidia_retrieval",
                               free_tier=True, rate_limit=NVIDIA_RATE_LIMIT, fallback_eligible=False,
                               verified_on=_VERIFIED),
    "nemotron-rerank-8b": dict(family="Nemotron 3.5", endpoint_type="rerank", api_compat="nvidia_retrieval",
                               free_tier=True, rate_limit=NVIDIA_RATE_LIMIT, fallback_eligible=False,
                               verified_on=_VERIFIED),
    "nemotron-content-safety": dict(family="Nemotron 3.5", free_tier=True, rate_limit=NVIDIA_RATE_LIMIT,
                                    fallback_eligible=False, verified_on=_VERIFIED),
    # Retired by the provider: HTTP 410 re-confirmed live on 2026-12-10. The legacy "detailed thinking off"
    # system-prompt switch is kept for them only because that is how they were called when they worked.
    "kimi-k3": dict(family="Kimi", system_thinking_off=True, fallback_eligible=False),
    "gpt-oss-20b": dict(family="GPT-OSS", system_thinking_off=True, fallback_eligible=False),
    "nemotron-super": dict(family="Nemotron 3", system_thinking_off=True, fallback_eligible=False),
    "nemotron-embed": dict(family="Nemotron 3", endpoint_type="embeddings", embedding_dims=2048,
                           fallback_eligible=False),
    "muse-glimmer": dict(family="Muse", fallback_eligible=False),
}


def _apply_metadata() -> None:
    for key, fields in _METADATA.items():
        spec = _MODELS[key]
        for name, value in fields.items():
            setattr(spec, name, value)


_apply_metadata()


# --------------------------------------------------------------------------- #
# Embedding identities
# --------------------------------------------------------------------------- #
# registry key -> (stored embedding_model, embedding_version, dimensions).
# Vectors from different identities live in different spaces and must never be
# compared, so every read/write of word_embeddings goes through this mapping.
EMBEDDING_IDENTITIES: Dict[str, Tuple[str, str, int]] = {
    "nemotron-embed": ("nemotron-embed", "v1", 2048),                    # retired (410)
    "nemotron-embed-v2": ("nvidia/nemotron-3.5-embed-1b", "v2", 2048),
}
# The identity production search, Visual Capture and embedding jobs use.
ACTIVE_EMBEDDING_KEY = "nemotron-embed-v2"


def embedding_identity(key: str) -> Tuple[str, str, int]:
    """(embedding_model, embedding_version, dims) for a registry key. KeyError if unknown."""
    try:
        return EMBEDDING_IDENTITIES[key]
    except KeyError:
        raise KeyError(f"'{key}' is not a registered embedding identity")


def embedding_key_for(model: str, version: str) -> str:
    """Registry key whose stored identity is (model, version). KeyError if none."""
    for key, (m, v, _) in EMBEDDING_IDENTITIES.items():
        if m == model and v == version:
            return key
    raise KeyError(f"no registered embedding model for identity {model}/{version}")


def active_embedding_identity() -> Tuple[str, str, str, int]:
    """(registry key, embedding_model, embedding_version, dims) used in production."""
    m, v, d = embedding_identity(ACTIVE_EMBEDDING_KEY)
    return ACTIVE_EMBEDDING_KEY, m, v, d


def all_models() -> List[ModelSpec]:
    return list(_MODELS.values())


def get_model(key: str) -> Optional[ModelSpec]:
    return _MODELS.get(key)


def _public_url(url: str) -> str:
    """scheme://host[:port]/path with any userinfo and query string removed, so an endpoint shown to an
    admin can never carry a credential even if one was put in an environment variable by mistake."""
    from urllib.parse import urlparse
    u = urlparse(url)
    host = u.hostname or ""
    if u.port:
        host += f":{u.port}"
    return f"{u.scheme}://{host}{u.path}" if u.scheme else host


def provider_endpoints(provider: str) -> List[Dict[str, str]]:
    """Public endpoint hosts a provider is called on (never a credential or a query string)."""
    if provider == "nvidia":
        return [
            {"purpose": "chat, embeddings", "host": _public_url(os.environ.get("NVIDIA_API_BASE_URL", NVIDIA_BASE_DEFAULT))},
            {"purpose": "reranking", "host": _public_url(os.environ.get("NVIDIA_RETRIEVAL_BASE_URL",
                                                                      "https://ai.api.nvidia.com/v1"))},
            {"purpose": "text-to-speech (gRPC)", "host": "grpc.nvcf.nvidia.com:443"},
        ]
    return []


def provider_has_key(provider: str) -> bool:
    if provider == "nvidia":
        return bool(os.environ.get("NVIDIA_API_KEY"))
    return False


def default_status(spec: ModelSpec) -> str:
    """Status before any override/call is recorded."""
    if not provider_has_key(spec.provider):
        return ModelStatus.UNAVAILABLE   # provider not configured
    return ModelStatus.UNKNOWN


def merge_state(spec: ModelSpec, cfg_models: Dict[str, Any]) -> Dict[str, Any]:
    """Public model view enriched with persisted enable/disable + live status."""
    base = spec.to_public()
    st = cfg_models.get(spec.key, {}) if cfg_models else {}
    enabled = st.get("enabled", spec.enabled) and spec.routable
    base["enabled"] = enabled
    base["lifecycle"] = (Lifecycle.RETIRED if spec.retired else Lifecycle.EXPERIMENTAL if spec.experimental
                         else Lifecycle.ACTIVE if enabled else Lifecycle.INACTIVE)
    if spec.retired:
        base["status"] = ModelStatus.UNAVAILABLE
        base["status_reason"] = f"retired by provider: {spec.retired}"
    elif spec.routing_blockers:
        base["status"] = ModelStatus.DISABLED
        base["status_reason"] = "not routable: " + "; ".join(spec.routing_blockers)
    elif not provider_has_key(spec.provider):
        base["status"] = ModelStatus.UNAVAILABLE
        base["status_reason"] = "provider API key not configured"
    elif not enabled:
        base["status"] = ModelStatus.DISABLED
        base["status_reason"] = "disabled by admin"
    else:
        base["status"] = st.get("status", ModelStatus.UNKNOWN)
        base["status_reason"] = st.get("last_error", "")
    base["runtime_status"] = st.get("status", ModelStatus.UNKNOWN)
    base["last_success"] = st.get("last_success")
    base["failure_count"] = st.get("failure_count", 0)
    base["last_latency_ms"] = st.get("last_latency_ms")
    base["last_error"] = st.get("last_error", "") or ""
    from . import diagnostics
    code, _http, _msg = diagnostics.parse_error(base["last_error"])
    if (base["status"] == ModelStatus.UNAVAILABLE and not spec.retired and provider_has_key(spec.provider)
            and code in diagnostics.NOT_AVAILABILITY):
        # the provider answered (429, a rejected request, an answer refused by validation): reachable, not down
        base["status"] = ModelStatus.DEGRADED
    base["diagnosis"] = diagnostics.model_diagnosis(base, configured=provider_has_key(spec.provider),
                                                    retired=spec.retired, blockers=spec.routing_blockers)
    return base


def is_enabled(spec: ModelSpec, cfg_models: Dict[str, Any]) -> bool:
    if spec.retired:
        return False          # persisted admin state cannot resurrect a retired model
    if spec.routing_blockers:
        return False          # e.g. an embedding model whose vectors do not fit the stored column
    if not provider_has_key(spec.provider):
        return False
    st = cfg_models.get(spec.key, {}) if cfg_models else {}
    return st.get("enabled", spec.enabled)
