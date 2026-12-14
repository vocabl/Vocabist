"""Task-based model routing + capability-validated fallback chains.

Routing is configurable (persisted overrides in state_store). Feature routes
never hard-code model choices — they ask the gateway for a task.
"""
from __future__ import annotations

from typing import Any, Dict, Iterable, List, Optional

from . import registry, policy
from .schemas import Task, TASK_REQUIRED_CAPABILITY, ALL_TASKS

MAX_CHAIN_LENGTH = 6

# Default routing: ordered list of model keys (primary -> fallbacks).
#
# Phase 1 evidence (live benchmark run 48598650133 + closure run; backend/benchmarks/phase1/ and
# docs/product/AI_MODEL_AUDIT_PHASE1.md) decides the structured-generation routes:
#
#   nemotron-super-vl  vocabulary stage 1 97.8 / stage 2 88.6; the only model that completed the
#                      100-word engine run (100/100); translation chrF 95.1; vision recall 1.0
#   nemotron-bolt      vocabulary stage 1 92.9 / stage 2 88.3; 12/12 and 30/30 calls valid; median
#                      call 9 s; saturates sooner (64/100 words in the engine run) so it is a fallback
#   inkling-2-mini    closure run, with reasoning_effort=low and a 6,000-token floor (both set in the registry):
#                      12/12 valid calls, 104/120 new unique words, median call 13 s. Third in line:
#                      it has no 30-sample or engine run yet, and costs about 2x the tokens per new word
#   nemotron-lightning vocabulary 68.0: 6 of 12 calls returned unusable JSON; engine run 45/100,
#                      stopped as provider_unavailable. Kept as the LAST fallback, not removed:
#                      it still answers, and a working fallback beats an empty chain
#
# Models NOT in a default chain, deliberately: nemotron-ultra (best quality, 31 s median call: offline
# jobs only, enable and route it in the admin panel); Step 5 Preview, Inkling 2 Small, GLM-5.3-Flash,
# MiniMax M3.1 Flash (80-140 s per call) and Kimi K3.1 Pro (HTTP 503 Overloaded) are not registered:
# see docs/ai/MODEL_SELECTION.md for the measured reasons.
#
# Retired models (HTTP 410: kimi-k3, gpt-oss-20b, nemotron-super, muse-glimmer, nemotron-embed) appear
# in no chain; the router also drops any model marked `retired` in the registry.
# Per-task model quarantine: a model that must not serve one task, whatever the configured chain, an admin
# override or a prefer_model says. Unrelated tasks keep the model. resolve_chain drops it, validate_chain refuses
# it, routing_view reports it. Lifting a quarantine is a reviewed code change (docs/ai/VOCABULARY_GENERATION_REGRESSION.md
# "Reactivating Bolt"), never a setting: the provider endpoint must be healthy, structured generation must
# succeed, several consecutive health and generation tests must pass, and the decision must be documented.
TASK_QUARANTINE: Dict[str, Dict[str, str]] = {
    Task.VOCABULARY_GENERATION: {
        "nemotron-bolt": (
            "quarantined for vocabulary_generation since 2026-12-13: NVIDIA's hosted Bolt E4B function answers "
            "HTTP 400 'DEGRADED function cannot be invoked' (compatibility probe run 49132043792, 3 of 3 calls), "
            "and failed every recorded generation call (5 of 5 in a 50-word job, 1 of 1 in a 100-word job, where "
            "its 400 ended the job as provider_configuration). Restore only after the documented reactivation "
            "checks pass."),
    },
}


def quarantined(task: str, model_key: str) -> Optional[str]:
    """The quarantine reason when `model_key` must not serve `task`, else None."""
    return TASK_QUARANTINE.get(task, {}).get(model_key)


DEFAULT_ROUTING: Dict[str, List[str]] = {
    # nemotron-bolt was the first fallback here; it is quarantined for this task (TASK_QUARANTINE above).
    # Inkling 2 Mini first, Super VL last since 2026-12-14 (docs/ai/PR13_FINAL_RELEASE_READINESS.md): on the CI key
    # Super VL answered 429 to 176 of its 216 generation attempts with the old order (routing experiment run
    # 49270403542, 2 repetitions x 50/100/250/500 words); Inkling answered 0 of 308 attempts with 429, and the
    # Inkling-first order needed 120 provider calls for the same 1,800 words instead of 328, in 2,173 s instead of 3,014 s.
    Task.VOCABULARY_GENERATION: ["inkling-2-mini", "nemotron-lightning", "nemotron-super-vl"],
    Task.VOCABULARY_ENRICHMENT: ["nemotron-bolt", "nemotron-super-vl", "nemotron-lightning"],
    Task.ADVANCED_VOCABULARY_ANALYSIS: ["nemotron-super-vl", "nemotron-bolt"],
    Task.PRACTICE_GENERATION: ["nemotron-super-vl", "nemotron-bolt", "nemotron-lightning"],
    Task.CLASSIFICATION: ["nemotron-bolt", "nemotron-lightning"],
    # Single-model chain on purpose: embedding vectors are only comparable within
    # one identity, so there is no fallback (the gateway also enforces this).
    # Must equal registry.ACTIVE_EMBEDDING_KEY; v1 ("nemotron-embed") is retired.
    # Embed 8B (better retrieval) returns 4096 dimensions and is blocked until a migration exists.
    Task.SEMANTIC_EMBEDDING: ["nemotron-embed-v2"],
    # Riva primary (0.5-3 s healthy, 5 s timeout for latency spikes); Nemotron chat
    # models translate correctly as fallbacks. Output language is verified in
    # gateway.run_translation, so a wrong-language answer also falls through. Phase 1 chrF: Riva 91.5,
    # Bolt 92.5, Super VL 95.1: too close on one reference per sentence to displace the baseline.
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
    exclude: Optional[Iterable[str]] = None,
) -> List[registry.ModelSpec]:
    """Return the ordered, capability-valid, enabled ModelSpec chain for a task.

    - A forced ``prefer_model`` is moved to the front (if capable).
    - Models lacking the task's required capability are dropped.
    - Disabled models / providers without keys are dropped.
    - Models quarantined for this task (TASK_QUARANTINE) are dropped, even when forced.
    - ``exclude`` (model keys) are dropped: a caller's per-request exclusions (e.g. a generation job
      skipping a model that rejected its request or is degraded in this run).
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
        if quarantined(task, k) or (exclude and k in exclude):
            continue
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


def validate_chain(task: str, chain: List[str]) -> List[str]:
    """Reasons a proposed routing override is not acceptable ([] = fine). Used by the admin API, so a
    bad override is refused at write time instead of being silently dropped at read time."""
    problems: List[str] = []
    if task not in ALL_TASKS:
        return ["unknown task"]
    if not chain:
        return ["the chain is empty; disable the route instead"]
    if len(chain) > MAX_CHAIN_LENGTH:
        problems.append(f"at most {MAX_CHAIN_LENGTH} models per chain")
    if len(set(chain)) != len(chain):
        problems.append("a model appears more than once")
    for k in chain:
        spec = registry.get_model(k)
        if spec is None:
            problems.append(f"'{k}' is not a registered model")
        elif spec.retired:
            problems.append(f"'{k}' is retired by its provider")
        elif spec.routing_blockers:
            problems.append(f"'{k}' cannot be routed: " + "; ".join(spec.routing_blockers))
        elif quarantined(task, k):
            problems.append(f"'{k}' is quarantined for {task}: {quarantined(task, k)}")
        elif not spec.has(TASK_REQUIRED_CAPABILITY.get(task, "chat")):
            problems.append(f"'{k}' lacks the '{TASK_REQUIRED_CAPABILITY.get(task, 'chat')}' capability required for {task}")
    if task == Task.SEMANTIC_EMBEDDING and not problems:
        # vectors from different models must never be mixed in one index
        if len(chain) != 1:
            problems.append("embedding routes take exactly one model: vectors from different models are not comparable")
        elif chain[0] not in registry.EMBEDDING_IDENTITIES:
            problems.append(f"'{chain[0]}' has no stored embedding identity; add one with a migration plan first")
    return problems


def supported_tasks(model_key: str) -> List[str]:
    """Tasks this model could serve (capability-valid), whether or not it is in their chains."""
    spec = registry.get_model(model_key)
    if not spec or not spec.routable:
        return []
    return [t for t in ALL_TASKS if spec.has(TASK_REQUIRED_CAPABILITY.get(t, "chat"))]


def _chain_detail(task: str, chain: List[str]) -> List[Dict[str, Any]]:
    out = []
    for i, k in enumerate(chain):
        spec = registry.get_model(k)
        out.append({"key": k, "role": "primary" if i == 0 else "fallback",
                    "model_id": spec.model_id if spec else None,
                    "display_name": spec.display_name if spec else None,
                    "provider": spec.provider if spec else None,
                    "timeout_s": spec.timeout_s if spec else None,
                    "lifecycle": spec.lifecycle if spec else None,
                    "fallback_eligible": bool(spec and spec.fallback_eligible and spec.routable)})
    return out


def routing_view(cfg: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Admin view of all task routes (effective chain + validity)."""
    out: List[Dict[str, Any]] = []
    for task in ALL_TASKS:
        chain = configured_chain(task, cfg)
        routing = (cfg or {}).get("routing", {})
        entry = routing.get(task, {})
        retired = [k for k in chain if is_retired(k)]
        unusable = [k for k in chain if not registry.get_model(k) or not registry.get_model(k).routable
                    or not capability_valid(task, k)]
        warnings: List[str] = []
        if retired:
            # a saved override written before the model was retired: it is kept (and audited) as saved, but those
            # models are skipped at run time (registry.is_enabled), never called
            warnings.append(f"retired model(s) {', '.join(retired)} in this chain are skipped; edit the chain to remove them")
        held = [k for k in chain if quarantined(task, k)]
        if held:
            warnings.append(f"quarantined model(s) {', '.join(held)} in this chain are never called for this task")
        if chain and len(unusable) == len(chain):
            warnings.append("no model in this chain can serve the task: requests fail until the chain is changed "
                            "(there is no silent switch to another model)")
        out.append({
            "task": task,
            "required_capability": TASK_REQUIRED_CAPABILITY.get(task),
            "chain": chain,
            "enabled": entry.get("enabled", True),
            "is_override": bool(entry.get("chain")),
            "invalid_models": [k for k in chain if not capability_valid(task, k) or is_retired(k)],
            "retired_models": retired,
            "unusable_models": unusable,
            "quarantined_models": {k: v for k, v in TASK_QUARANTINE.get(task, {}).items()},
            "warnings": warnings,
            # --- Phase 2 ---
            "chain_detail": _chain_detail(task, chain),
            "default_chain": list(DEFAULT_ROUTING.get(task, [])),
            "policy": policy.policy_for(task).to_public(),
        })
    return out
