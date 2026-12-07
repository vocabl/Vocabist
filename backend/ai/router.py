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
    Task.VOCABULARY_GENERATION: ["nemotron-lightning", "nemotron-super-vl", "nemotron-bolt"],
    Task.VOCABULARY_ENRICHMENT: ["nemotron-lightning", "nemotron-bolt", "nemotron-super-vl"],
    Task.ADVANCED_VOCABULARY_ANALYSIS: ["nemotron-super-vl", "nemotron-bolt"],
    Task.PRACTICE_GENERATION: ["nemotron-lightning", "nemotron-super-vl", "nemotron-bolt"],
    Task.CLASSIFICATION: ["nemotron-bolt", "nemotron-lightning"],
    # Single-model chain on purpose: embedding vectors are only comparable within
    # one identity, so there is no fallback (the gateway also enforces this).
    # Must equal registry.ACTIVE_EMBEDDING_KEY; v1 ("nemotron-embed") is retired.
    Task.SEMANTIC_EMBEDDING: ["nemotron-embed-v2"],
    # Riva primary (0.5-3 s healthy, 5 s timeout for latency spikes); Nemotron chat
    # models translate correctly as fallbacks. Output language is verified in
    # gateway.run_translation, so a wrong-language answer also falls through.
    Task.TRANSLATION: ["riva-translate", "nemotron-super-vl", "nemotron-bolt"],
    # Visual Capture. Super VL is the only NVIDIA vision model that passed the
    # 2026-12-02 evaluation (Kimi K3.1 Pro timed out, Nano Omni returned no words),
    # so this route has no fallback by design.
    Task.MULTIMODAL_LEARNING: ["nemotron-super-vl"],
    Task.LONG_DOCUMENT_ANALYSIS: ["nemotron-super-vl", "nemotron-lightning"],
    Task.ADVANCED_AGENTIC_TASK: ["nemotron-super-vl", "nemotron-bolt"],
    Task.AI_COACH_ADVANCED: ["nemotron-super-vl", "nemotron-lightning"],
    # Student word coach: Super VL passed the coach + reasoning checks; Lightning and
    # Bolt are verified fallbacks.
    Task.AI_COACH: ["nemotron-super-vl", "nemotron-lightning", "nemotron-bolt"],
    # Generated pronunciation audio. /words/{id}/audio prefers dictionary recordings;
    # the app falls back to on-device speech when this route fails.
    Task.SPEECH_SYNTHESIS: ["magpie-tts"],
    # Editorial pre-review (admin): the strongest reasoning model first. Results are
    # suggestions for a person; they never change or publish content.
    Task.CONTENT_REVIEW: ["nemotron-super-vl", "nemotron-lightning", "nemotron-bolt"],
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
