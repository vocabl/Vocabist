"""Multimodal (text + image) vocabulary extraction — Muse Glimmer primary.

The backend handles the model call; NVIDIA is never exposed to the client.
Extracted vocabulary is returned as raw canonical-shaped dicts for the EXISTING
review/validation pipeline — it is NOT auto-published.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from .. import prompts, registry
from ..dedup import profile_for
from ..gateway import gateway
from ..schemas import Task
from .semantic_search import valid_vector

_ALLOWED = {
    "headword", "cefr", "simple_definition", "example", "part_of_speech",
    "detected_context", "confidence", "reason", "surface_form", "is_proper_noun",
}


def _is_true(v: Any) -> bool:
    return v is True or (isinstance(v, str) and v.strip().lower() in {"true", "yes", "1"})


def _clean(raw: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    if not isinstance(raw, dict):
        return None
    hw = str(raw.get("headword", "") or raw.get("surface_form", "")).strip().lower()
    if not hw or len(hw) < 2:
        return None
    # Proper nouns (names, places, brands) are not study vocabulary.
    if _is_true(raw.get("is_proper_noun")):
        return None
    # Filter out non-vocabulary items
    if any(c.isdigit() for c in hw) and not hw.isalpha():
        return None
    out = {k: v for k, v in raw.items() if k in _ALLOWED and v is not None}
    out["headword"] = hw
    out["is_proper_noun"] = False
    out["exam_relevance"] = []
    return out


# Each extracted word costs ~110-140 output tokens with every schema field filled
# (observed: 15 words overflowed a flat 2000-token cap, finish_reason=length).
TOKENS_PER_WORD = 180
TOKEN_OVERHEAD = 400
MAX_EXTRACTION_TOKENS = 6000


def extraction_token_budget(max_words: int) -> int:
    """Output-token budget large enough for `max_words` complete JSON entries."""
    return min(MAX_EXTRACTION_TOKENS, TOKEN_OVERHEAD + TOKENS_PER_WORD * max(1, int(max_words)))


async def extract_from_image(
    image_data_url: str, *, max_words: int = 15, instruction: str = "",
    prefer_model: Optional[str] = None, admin_id: Optional[str] = None,
    user_id: Optional[str] = None,
) -> Dict[str, Any]:
    user_text = prompts.multimodal_extract_prompt(max_words)
    if instruction:
        user_text = f"{instruction}\n\n{user_text}"
    messages = [
        {"role": "system", "content": prompts.multimodal_extract_system()},
        {"role": "user", "content": user_text},
    ]
    res = await gateway.run_json(
        Task.MULTIMODAL_LEARNING, messages, images=[image_data_url],
        max_tokens=extraction_token_budget(max_words),
        prefer_model=prefer_model, admin_id=admin_id, user_id=user_id,
    )
    data = res.data
    rows = data.get("words") if isinstance(data, dict) else (data if isinstance(data, list) else [])
    entries: List[Dict[str, Any]] = []
    for r in (rows or []):
        c = _clean(r)
        if c:
            entries.append(c)
    return {
        "entries": entries,
        "model_key": res.model_key,
        "provider": res.provider,
        "fallback_used": res.fallback_used,
    }


async def apply_semantic_hints(
    repo, candidates: List[Dict[str, Any]], indices: List[int], *, user_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Semantic phase of Visual Capture duplicate checking.

    Runs only for candidates that exact/canonical matching did NOT find. It can
    only ADD a ``similar_word`` hint; it never sets ``already_exists`` and never
    rejects a candidate — exact and canonical matching are authoritative for
    duplicates. Query vectors are matched only against stored vectors of the
    identity that produced them, using that identity's calibrated profile.
    """
    if not indices:
        return {"checked": 0, "hinted": 0, "available": True}
    res = await gateway.run_embedding(
        [candidates[i]["headword"] for i in indices], input_type="query", user_id=user_id,
    )
    model, version, dims = registry.embedding_identity(res.model_key)
    prof = profile_for(model, version)
    vectors = res.data or []
    hinted = 0
    for j, idx in enumerate(indices):
        vec = vectors[j] if j < len(vectors) else None
        if not valid_vector(vec, dims):
            continue
        top = await repo.semantic_search(
            vec, threshold=prof.rpc_floor, limit=1, model=model, version=version,
        )
        if not top:
            continue
        sim = float(top[0].get("similarity") or 0.0)
        if sim > prof.similar:
            candidates[idx]["similar_word"] = {
                "id": top[0].get("id"),
                "headword": (top[0].get("headword") or "").lower(),
                "similarity": round(sim, 2),
            }
            hinted += 1
    return {"model": model, "version": version, "checked": len(indices),
            "hinted": hinted, "available": True}
