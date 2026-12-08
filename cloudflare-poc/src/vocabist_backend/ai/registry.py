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

from .schemas import Capability, Modality, ModelStatus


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

    def has(self, cap: str) -> bool:
        return cap in self.capabilities

    def to_public(self) -> Dict[str, Any]:
        return {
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
    enabled = st.get("enabled", spec.enabled) and not spec.retired
    base["enabled"] = enabled
    if spec.retired:
        base["status"] = ModelStatus.UNAVAILABLE
        base["status_reason"] = f"retired by provider: {spec.retired}"
    elif not provider_has_key(spec.provider):
        base["status"] = ModelStatus.UNAVAILABLE
        base["status_reason"] = "provider API key not configured"
    elif not enabled:
        base["status"] = ModelStatus.DISABLED
        base["status_reason"] = "disabled by admin"
    else:
        base["status"] = st.get("status", ModelStatus.UNKNOWN)
        base["status_reason"] = st.get("last_error", "")
    base["last_success"] = st.get("last_success")
    base["failure_count"] = st.get("failure_count", 0)
    base["last_latency_ms"] = st.get("last_latency_ms")
    return base


def is_enabled(spec: ModelSpec, cfg_models: Dict[str, Any]) -> bool:
    if spec.retired:
        return False          # persisted admin state cannot resurrect a retired model
    if not provider_has_key(spec.provider):
        return False
    st = cfg_models.get(spec.key, {}) if cfg_models else {}
    return st.get("enabled", spec.enabled)
