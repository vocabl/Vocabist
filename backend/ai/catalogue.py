"""Provider catalogue discovery, classification and registry synchronisation (PX 3.1, Phase 10).

Why this module exists
----------------------
`ai/registry.py` is the *curated* list: models Vocabist has deliberately registered, with verified
metadata. It is hand-maintained. This module is the *discovered* list: what the provider actually
serves to this account right now. Keeping the two apart is the point — a model appearing in the
provider catalogue is not a Vocabist model until a human approves it.

The two are compared by `sync_report()`, which answers three questions without changing anything:

  * which discovered models are new (candidates for evaluation),
  * which registered models the provider no longer lists (deprecation candidates),
  * which registered models are confirmed still listed.

Honesty rules this module enforces
----------------------------------
* `endpoint_type` from a heuristic is always returned together with `classification = "inferred"`.
  It only becomes `"confirmed"` when a real probe result is merged in via `apply_probe()`.
* A catalogue listing is NOT callability. `listed_in_catalogue` and `api_callable` are separate
  fields and the second is None until something actually called the endpoint.
* "Free Endpoint badge" is a property of NVIDIA's web catalogue UI, not of the REST API. The API
  does not expose it, so `free_endpoint_badge` is None unless a caller supplies observed evidence.
  It is never guessed from the fact that a call succeeded.
* Nothing here performs a network call. The caller injects a fetcher, so tests run offline.

No credential is read, stored, logged or returned by this module. The caller's fetcher owns auth.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence

from .schemas import Capability, Modality

# --------------------------------------------------------------------------- #
# Endpoint types. One per wire protocol, because each needs a different adapter.
# --------------------------------------------------------------------------- #
CHAT_COMPLETIONS = "chat_completions"
EMBEDDINGS = "embeddings"
RERANK = "rerank"
NVCF_GRPC_TTS = "nvcf_grpc_tts"
DECISIONS = "decisions"
COMPLETIONS = "completions"
VIDEO_ANALYSIS = "video_analysis"
UNKNOWN_ENDPOINT = "unknown"

ENDPOINT_TYPES = (
    CHAT_COMPLETIONS, EMBEDDINGS, RERANK, NVCF_GRPC_TTS, DECISIONS,
    COMPLETIONS, VIDEO_ANALYSIS, UNKNOWN_ENDPOINT,
)

#: Wire path for each endpoint type, relative to the OpenAI-compatible base URL.
#: RERANK and NVCF_GRPC_TTS live on different hosts and are handled by the provider adapter.
ENDPOINT_PATHS: Dict[str, Optional[str]] = {
    CHAT_COMPLETIONS: "/chat/completions",
    COMPLETIONS: "/completions",
    EMBEDDINGS: "/embeddings",
    DECISIONS: "/decisions",
    RERANK: None,
    NVCF_GRPC_TTS: None,
    VIDEO_ANALYSIS: None,
    UNKNOWN_ENDPOINT: None,
}

CLASSIFICATION_INFERRED = "inferred"
CLASSIFICATION_DECLARED = "declared"      # the provider's own /models metadata said so
CLASSIFICATION_CONFIRMED = "confirmed"    # a real call confirmed it

# --------------------------------------------------------------------------- #
# Vocabist task categories a model may be *considered* for. Suitability is decided
# by the benchmark, never by this table; this only narrows what is worth testing.
# --------------------------------------------------------------------------- #
TASK_CATEGORIES_BY_ENDPOINT: Dict[str, List[str]] = {
    CHAT_COMPLETIONS: ["vocabulary_generation", "vocabulary_enrichment", "grammar",
                       "exam_preparation", "translation", "raman_tutoring", "safety",
                       "vision_documents"],
    COMPLETIONS: ["code_completion"],
    EMBEDDINGS: ["embeddings"],
    RERANK: ["reranking"],
    NVCF_GRPC_TTS: ["speech"],
    DECISIONS: ["routing_decision"],
    VIDEO_ANALYSIS: ["video_classification"],
    UNKNOWN_ENDPOINT: [],
}

# --------------------------------------------------------------------------- #
# Classification heuristics.
#
# Ordered, first match wins. Each rule is (compiled pattern, endpoint_type, modality, capabilities).
# These are *inferences from the model id*, which is why every result they produce is tagged
# `inferred` and must be confirmed by a probe before anything relies on it.
# --------------------------------------------------------------------------- #
_RULES: Sequence[tuple] = (
    # Retrieval family: embeddings. "embed", "embedqa", "nemoretriever ... embed", "nvclip".
    (re.compile(r"(^|/)nvclip$"), EMBEDDINGS, Modality.EMBEDDING, [Capability.EMBEDDING, Capability.VISION]),
    (re.compile(r"vlm-embed|nemoretriever.*embed"), EMBEDDINGS, Modality.EMBEDDING,
     [Capability.EMBEDDING, Capability.VISION]),
    (re.compile(r"embed|embedqa|arctic-embed"), EMBEDDINGS, Modality.EMBEDDING, [Capability.EMBEDDING]),
    # Reranking.
    (re.compile(r"rerank"), RERANK, Modality.TEXT, [Capability.RERANK]),
    # Routing/decision endpoints (the provider declares these explicitly).
    (re.compile(r"decision|decider"), DECISIONS, Modality.TEXT, []),
    # Video.
    (re.compile(r"video-detector|video_detector"), VIDEO_ANALYSIS, Modality.MULTIMODAL, [Capability.VISION]),
    # Safety / moderation classifiers answer on chat/completions but are not general chat models.
    (re.compile(r"safety-guard|nemoguard|content-safety|guard"), CHAT_COMPLETIONS, Modality.TEXT,
     [Capability.MODERATION]),
    (re.compile(r"gliner|(^|/)[a-z0-9.\-]*pii$"), CHAT_COMPLETIONS, Modality.TEXT, [Capability.MODERATION]),
    # Translation.
    (re.compile(r"riva-translate|translate"), CHAT_COMPLETIONS, Modality.TRANSLATION, [Capability.TRANSLATION]),
    # Code models use the legacy completions endpoint.
    (re.compile(r"starcoder|laguna|codestral|code-"), COMPLETIONS, Modality.TEXT, []),
    # Vision-language chat.
    (re.compile(r"-vl-|vl-\d|cosmos-reason|omni|nvila|vila"), CHAT_COMPLETIONS, Modality.MULTIMODAL,
     [Capability.CHAT, Capability.VISION]),
)

_DEFAULT_RULE = (CHAT_COMPLETIONS, Modality.TEXT, [Capability.CHAT])

#: Provider-declared `supported_endpoints` values mapped onto our endpoint types.
_DECLARED_ENDPOINTS: Dict[str, str] = {
    "/v1/chat/completions": CHAT_COMPLETIONS,
    "/v1/completions": COMPLETIONS,
    "/v1/embeddings": EMBEDDINGS,
    "/v1/decisions": DECISIONS,
    "/v1/systemone": DECISIONS,
    "/v1/ranking": RERANK,
    "/v1/reranking": RERANK,
}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def classify(model_id: str, meta: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Best guess at how to call `model_id`, with the basis for the guess attached.

    Returns `endpoint_type`, `modality`, `capabilities`, `classification` and `classification_basis`.
    `classification` is `declared` when the provider's own metadata decided it and `inferred` when
    only the model id did. It is never `confirmed` here: only a real call can do that.
    """
    meta = meta or {}
    mid = (model_id or "").lower()

    declared_eps = [e for e in (meta.get("supported_endpoints") or []) if isinstance(e, str)]
    declared_type: Optional[str] = None
    for ep in declared_eps:
        mapped = _DECLARED_ENDPOINTS.get(ep.strip().lower())
        if mapped:
            declared_type = mapped
            break

    rule_type, modality, caps = _DEFAULT_RULE
    basis = "default (assumed OpenAI-compatible chat)"
    for pattern, etype, mod, capabilities in _RULES:
        if pattern.search(mid):
            rule_type, modality, caps = etype, mod, list(capabilities)
            basis = f"model id matched /{pattern.pattern}/"
            break

    model_type = str(meta.get("model_type") or "").lower()
    if model_type == "vlm":
        modality = Modality.MULTIMODAL
        if Capability.VISION not in caps:
            caps = caps + [Capability.VISION]
        if rule_type == CHAT_COMPLETIONS and Capability.CHAT not in caps:
            caps = caps + [Capability.CHAT]

    if meta.get("supports_tools"):
        caps = caps + [Capability.TOOL_CALLING]
    if meta.get("supports_structured_output"):
        caps = caps + [Capability.STRUCTURED_OUTPUT]
    if meta.get("supports_thinking"):
        caps = caps + [Capability.REASONING]
    ctx = meta.get("context_window")
    if isinstance(ctx, int) and ctx >= 128_000:
        caps = caps + [Capability.LONG_CONTEXT]

    if declared_type:
        endpoint_type = declared_type
        classification = CLASSIFICATION_DECLARED
        basis = f"provider declared supported_endpoints={declared_eps}"
        if declared_type in (DECISIONS, EMBEDDINGS, RERANK, COMPLETIONS):
            caps = [c for c in caps if c != Capability.CHAT]
    else:
        endpoint_type = rule_type
        classification = CLASSIFICATION_INFERRED

    # Deduplicate, keep declaration order stable for reproducible reports.
    seen: Dict[str, None] = {}
    for c in caps:
        seen.setdefault(c, None)

    return {
        "endpoint_type": endpoint_type,
        "modality": modality,
        "capabilities": list(seen),
        "classification": classification,
        "classification_basis": basis,
        "context_tokens": ctx if isinstance(ctx, int) else None,
    }


def entry_from_catalogue(row: Dict[str, Any], *, discovered_at: Optional[str] = None) -> Dict[str, Any]:
    """One catalogue row (an item of `GET /v1/models` `data`) as a Vocabist catalogue entry.

    Every "has this been established?" field starts at None, not at a default that looks like an
    answer. `api_callable` in particular stays None until a probe sets it.
    """
    model_id = str(row.get("id") or "").strip()
    cls = classify(model_id, row)
    return {
        "model_id": model_id,
        "display_name": display_name_for(model_id),
        "publisher": str(row.get("owned_by") or (model_id.split("/", 1)[0] if "/" in model_id else "")),
        "endpoint_type": cls["endpoint_type"],
        "modality": cls["modality"],
        "capabilities": cls["capabilities"],
        "classification": cls["classification"],
        "classification_basis": cls["classification_basis"],
        "context_tokens": cls["context_tokens"],
        "provider_metadata": {k: v for k, v in row.items() if k not in ("object", "created")},
        # --- status fields: listing, badge and callability are three different facts ---
        "listed_in_catalogue": True,
        "api_discoverable": True,
        "free_endpoint_badge": None,      # not exposed by the REST API; never inferred
        "api_callable": None,             # set only by apply_probe()
        "benchmarked": False,
        "task_categories": list(TASK_CATEGORIES_BY_ENDPOINT.get(cls["endpoint_type"], [])),
        "registry_key": None,
        "registered": False,
        "last_tested": None,
        "discovered_at": discovered_at or _now(),
        "probe": None,
    }


_ACRONYMS = {"ai", "vl", "tts", "pii", "qa", "glm", "nv", "vlm", "api", "llm", "ocr", "mt"}


def display_name_for(model_id: str) -> str:
    """A readable name derived from the id. The provider does not serve one."""
    tail = (model_id or "").split("/")[-1]
    words = []
    for part in re.split(r"[-_]", tail):
        if not part:
            continue
        if part.lower() in _ACRONYMS:
            words.append(part.upper())
        elif re.fullmatch(r"[\d.]+[a-z]?", part.lower()):
            words.append(part.upper() if part[-1].isalpha() else part)
        else:
            words.append(part[:1].upper() + part[1:])
    return " ".join(words) or model_id


def discover(fetch_models: Callable[[], Iterable[Dict[str, Any]]], *,
             extra_ids: Optional[Iterable[str]] = None) -> Dict[str, Any]:
    """Build the discovered catalogue.

    `fetch_models` returns the provider's `data` array; the caller owns the HTTP call and the
    credential. `extra_ids` are model ids known to be served on a *different* base URL than the
    OpenAI-compatible one (NVIDIA's rerank endpoints, the NVCF TTS function), which therefore never
    appear in `GET /v1/models`. They are recorded with `listed_in_catalogue = False` so a report can
    never pass them off as catalogue listings.
    """
    at = _now()
    entries: Dict[str, Dict[str, Any]] = {}
    for row in fetch_models() or []:
        if not isinstance(row, dict) or not row.get("id"):
            continue
        e = entry_from_catalogue(row, discovered_at=at)
        entries[e["model_id"]] = e

    for mid in extra_ids or ():
        mid = str(mid).strip()
        if not mid or mid in entries:
            continue
        e = entry_from_catalogue({"id": mid}, discovered_at=at)
        e["listed_in_catalogue"] = False
        e["api_discoverable"] = False
        e["classification_basis"] += " (not listed by GET /v1/models; known alternate-host endpoint)"
        entries[mid] = e

    return {"discovered_at": at, "count": len(entries), "models": entries}


def apply_probe(entry: Dict[str, Any], probe: Dict[str, Any]) -> Dict[str, Any]:
    """Merge a probe result into a catalogue entry (returns a new dict).

    A probe is the single source of truth for callability. When it confirms a working endpoint the
    entry's `endpoint_type` is promoted to `confirmed`; when it fails, the reason is kept verbatim so
    the report can explain *why* a Free-Endpoint-badged model was not usable by this account.
    """
    out = dict(entry)
    ok = bool(probe.get("ok"))
    out["api_callable"] = ok
    out["last_tested"] = probe.get("tested_at") or _now()
    out["probe"] = probe
    used = probe.get("endpoint_type")
    if ok and used:
        out["endpoint_type"] = used
        out["classification"] = CLASSIFICATION_CONFIRMED
        out["classification_basis"] = f"confirmed by live call to {probe.get('url_path') or used}"
        out["task_categories"] = list(TASK_CATEGORIES_BY_ENDPOINT.get(used, out.get("task_categories") or []))
    return out


def sync_report(discovered: Dict[str, Any], registry_specs: Iterable[Any]) -> Dict[str, Any]:
    """Compare the discovered catalogue with the curated registry. Changes nothing.

    `registry_specs` is an iterable of `registry.ModelSpec`. Matching is on `model_id`, the only
    identifier both sides share.

    `deprecation_candidates` means "registered but not listed by the provider any more". For a model
    the registry already marks retired that is expected and recorded as `expected_retired`; for an
    active one it is a real signal a human must look at. Models served on an alternate host are
    excluded, because `GET /v1/models` was never going to list them.
    """
    models: Dict[str, Dict[str, Any]] = dict(discovered.get("models") or {})
    by_model_id: Dict[str, List[Any]] = {}
    for spec in registry_specs:
        by_model_id.setdefault(spec.model_id, []).append(spec)

    matched, new_models, deprecation_candidates, expected_retired = [], [], [], []

    for model_id, entry in sorted(models.items()):
        specs = by_model_id.get(model_id) or []
        if specs:
            entry["registered"] = True
            entry["registry_key"] = specs[0].key
            entry["registry_keys"] = [s.key for s in specs]
            matched.append({"model_id": model_id, "registry_keys": entry["registry_keys"],
                            "registry_endpoint_type": specs[0].endpoint_type,
                            "discovered_endpoint_type": entry["endpoint_type"],
                            "endpoint_type_agrees": specs[0].endpoint_type == entry["endpoint_type"],
                            "retired_in_registry": bool(specs[0].retired)})
        else:
            new_models.append({"model_id": model_id, "publisher": entry["publisher"],
                               "endpoint_type": entry["endpoint_type"],
                               "classification": entry["classification"],
                               "modality": entry["modality"]})

    for model_id, specs in sorted(by_model_id.items()):
        if model_id in models:
            continue
        for spec in specs:
            row = {"model_id": model_id, "registry_key": spec.key,
                   "retired_in_registry": spec.retired or None,
                   "endpoint_type": spec.endpoint_type}
            if spec.retired:
                expected_retired.append(row)
            elif spec.endpoint_type in (RERANK, NVCF_GRPC_TTS):
                row["note"] = ("served on an alternate host; GET /v1/models does not list it, so absence "
                               "is not evidence of removal")
                expected_retired.append(row)
            else:
                deprecation_candidates.append(row)

    return {
        "generated_at": _now(),
        "discovered_count": len(models),
        "registered_count": len(by_model_id),
        "matched": matched,
        "new_models": new_models,
        "deprecation_candidates": deprecation_candidates,
        "expected_absent": expected_retired,
        "endpoint_type_disagreements": [m for m in matched if not m["endpoint_type_agrees"]],
        "routing_change_required": False,
        "note": ("Discovery and comparison only. No model is enabled, registered or routed by this report: "
                 "activating a discovered model needs an explicit owner decision."),
    }


def testable_task_categories(entry: Dict[str, Any]) -> List[str]:
    """Task categories it is *valid* to score this model on.

    A text-only model is never given a vision task, so it can never be marked as failing one. The
    filter is on declared/confirmed capability, not on hope.
    """
    caps = set(entry.get("capabilities") or ())
    cats = list(entry.get("task_categories") or ())
    if "vision_documents" in cats and Capability.VISION not in caps:
        cats.remove("vision_documents")
    if "translation" in cats and entry.get("modality") == Modality.TRANSLATION:
        cats = ["translation"]
    if Capability.MODERATION in caps and entry.get("endpoint_type") == CHAT_COMPLETIONS:
        # A safety classifier answers with a verdict, not with prose: only the safety scorecard applies.
        cats = ["safety"]
    return cats
