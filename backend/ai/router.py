"""Task-based model routing + capability-validated fallback chains.

Routing is configurable (persisted overrides in state_store). Feature routes
never hard-code model choices — they ask the gateway for a task.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from . import registry
from .schemas import Task, TASK_REQUIRED_CAPABILITY, ALL_TASKS

# Default routing: ordered list of model keys (primary → fallbacks).
# Every NVIDIA model below was verified live on 2026-12-02 against Vocabist's own
# prompts (JSON validity + content rules). Retired models (HTTP 410: kimi-k3,
# gpt-oss-20b, nemotron-super, muse-glimmer, nemotron-embed) appear in no chain;
# the router also drops any model marked `retired` in the registry.
#   nemotron-lightning : best generation latency; failed the affect/effect reasoning check
#   nemotron-super-vl  : passed every text task + vision; strongest reasoning
#   nemotron-bolt      : small/fast, passed every text task (GPT-OSS replacement)
DEFAULT_ROUTING: Dict[str, List[str]] = {
    Task.VOCABULARY_GENERATION: ["nemotron-lightning", "nemotron-super-vl", "nemotron-bolt", "emergent-luna"],
    Task.VOCABULARY_ENRICHMENT: ["nemotron-lightning", "nemotron-bolt", "nemotron-super-vl", "emergent-luna"],
    Task.ADVANCED_VOCABULARY_ANALYSIS: ["nemotron-super-vl", "nemotron-bolt", "emergent-luna"],
    Task.PRACTICE_GENERATION: ["nemotron-lightning", "nemotron-super-vl", "nemotron-bolt", "emergent-luna"],
    Task.CLASSIFICATION: ["nemotron-bolt", "nemotron-lightning", "emergent-luna"],
    # Single-model chain on purpose: embedding vectors are only comparable within
    # one identity, so there is no fallback (the gateway also enforces this).
    # Must equal registry.ACTIVE_EMBEDDING_KEY; v1 ("nemotron-embed") is retired.
    Task.SEMANTIC_EMBEDDING: ["nemotron-embed-v2"],
    # emergent-luna was listed here but lacks the translation capability, so the
    # router silently dropped it (Riva had no fallback). Verified NVIDIA fallbacks:
    Task.TRANSLATION: ["riva-translate", "nemotron-super-vl", "nemotron-bolt"],
    # Visual Capture. Kimi K3.1 Pro was tested 2026-12-02 and timed out (60 s) on
    # every call including vision, so it is not routed; Emergent only if operational.
    Task.MULTIMODAL_LEARNING: ["nemotron-super-vl", "emergent-luna"],
    Task.LONG_DOCUMENT_ANALYSIS: ["nemotron-super-vl", "nemotron-lightning", "emergent-luna"],
    Task.ADVANCED_AGENTIC_TASK: ["nemotron-super-vl", "nemotron-bolt", "emergent-luna"],
    Task.AI_COACH_ADVANCED: ["nemotron-super-vl", "nemotron-lightning", "emergent-luna"],
    # Existing student word coach: Emergent primary to preserve current behavior;
    # NVIDIA fallbacks replace the retired nemotron-super.
    Task.AI_COACH: ["emergent-luna", "nemotron-super-vl", "nemotron-lightning"],
    # Pronunciation audio. The configured NVIDIA endpoint offers no TTS model, so
    # there is no compatible second provider; /words/{id}/audio already prefers
    # Free Dictionary recordings and only falls back to this route.
    Task.SPEECH_SYNTHESIS: ["emergent-tts"],
}


def configured_chain(task: str, cfg: Dict[str, Any]) -> List[str]:
    """Raw configured chain (override → default), before capability/enable filtering."""
    routing = (cfg or {}).get("routing", {})
    entry = routing.get(task)
    if entry and entry.get("enabled", True) and entry.get("chain"):
        return list(entry["chain"])
    return list(DEFAULT_ROUTING.get(task, []))


def resolve_chain(
    task: str,
    cfg: Dict[str, Any],
    prefer_model: Optional[str] = None,
) -> List[registry.ModelSpec]:
    """Return the ordered, capability-valid, enabled ModelSpec chain for a task.

    - A forced ``prefer_model`` is moved to the front (if capable).
    - Models lacking the task's required capability are dropped.
    - Disabled models / providers without keys are dropped.
    """
    required = TASK_REQUIRED_CAPABILITY.get(task, "chat")
    cfg_models = (cfg or {}).get("models", {})
    keys = configured_chain(task, cfg)

    if prefer_model and prefer_model in keys:
        keys = [prefer_model] + [k for k in keys if k != prefer_model]
    elif prefer_model:
        keys = [prefer_model] + keys

    chain: List[registry.ModelSpec] = []
    seen = set()
    for k in keys:
        if k in seen:
            continue
        seen.add(k)
        spec = registry.get_model(k)
        if not spec:
            continue
        if not spec.has(required):
            continue
        if not registry.is_enabled(spec, cfg_models):
            continue
        chain.append(spec)
    return chain


def capability_valid(task: str, model_key: str) -> bool:
    required = TASK_REQUIRED_CAPABILITY.get(task, "chat")
    spec = registry.get_model(model_key)
    return bool(spec and spec.has(required))


def is_retired(model_key: str) -> bool:
    spec = registry.get_model(model_key)
    return bool(spec and spec.retired)


def routing_view(cfg: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Admin view of all task routes (effective chain + validity)."""
    out: List[Dict[str, Any]] = []
    for task in ALL_TASKS:
        chain = configured_chain(task, cfg)
        routing = (cfg or {}).get("routing", {})
        entry = routing.get(task, {})
        out.append({
            "task": task,
            "required_capability": TASK_REQUIRED_CAPABILITY.get(task),
            "chain": chain,
            "enabled": entry.get("enabled", True),
            "is_override": bool(entry.get("chain")),
            "invalid_models": [k for k in chain if not capability_valid(task, k) or is_retired(k)],
            "retired_models": [k for k in chain if is_retired(k)],
        })
    return out
