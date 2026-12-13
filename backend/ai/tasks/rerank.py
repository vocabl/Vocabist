"""Experimental reranking of semantic-search candidates (Retrieval Quality Experiment, Phase 1).

docs/ai/RETRIEVAL_QUALITY_EXPERIMENT.md. NOTHING in the application calls this module: `hybrid_search` is unchanged
and the production search path is Embed 1B (+ exact text match) only. The function exists so the experiment measures
the integration exactly as it would run (same gateway, same rerank-capable registry models, same passages as the
embedded ones) and so the fallback rules below are tested before any production use is proposed.

Rules (each one tested in tests/test_rerank_experiment.py):
  * Off by default. Reranking happens only when the caller passes enabled=True, or enabled is None and the
    environment variable AI_SEARCH_RERANK_EXPERIMENT is "1"/"true"/"yes"/"on". Off returns the input order.
  * No candidates (or a blank query) means no provider call.
  * The reranker can only REORDER the candidates it was given: nothing is added, nothing is dropped.
  * Any failure returns the original order unchanged plus an error code: provider errors (AIError, including
    budget, disabled model, degraded model), a timeout (asyncio.wait_for), a malformed response (not a list,
    an entry without an integer index, an index out of range, a duplicate index, a non-finite logit), a candidate
    whose text cannot be built, or any unexpected exception. A reranker failure can never break the
    embedding-only result.
  * A valid response that ranks only some candidates puts those first (provider order: best first) and keeps the
    remaining ones after them in their original order.
"""
from __future__ import annotations

import asyncio
import math
import os
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Sequence

from ..errors import AIError

FLAG_ENV = "AI_SEARCH_RERANK_EXPERIMENT"
DEFAULT_TIMEOUT_S = 2.0
_TRUE = {"1", "true", "yes", "on"}


def experiment_enabled() -> bool:
    """The experimental flag; off unless explicitly set."""
    return (os.environ.get(FLAG_ENV) or "").strip().lower() in _TRUE


@dataclass
class RerankOutcome:
    items: List[Any]                                # always every input candidate, exactly once
    reranked: bool                                  # True only when the provider order was applied
    model_key: Optional[str] = None
    skipped: Optional[str] = None                   # "disabled" | "empty" (no provider call was made)
    error: Optional[str] = None                     # error code when the original order was kept after a failure
    latency_ms: Optional[int] = None                # wall time of the rerank call (None when no call was made)
    logits: List[Optional[float]] = field(default_factory=list)   # per returned item, None for unranked tail
    usage: Dict[str, Any] = field(default_factory=dict)


class MalformedRankings(ValueError):
    pass


def apply_rankings(n: int, rankings: Any) -> List[tuple]:
    """Validate provider rankings for n candidates. Returns [(index, logit)] best first.
    Raises MalformedRankings for anything that is not a list of {index: int in range, logit: finite number}
    with unique indexes."""
    if not isinstance(rankings, list):
        raise MalformedRankings("rankings is not a list")
    seen, out = set(), []
    for r in rankings:
        if not isinstance(r, dict):
            raise MalformedRankings("ranking entry is not an object")
        idx = r.get("index")
        if isinstance(idx, bool) or not isinstance(idx, int):
            raise MalformedRankings("ranking index is not an integer")
        if idx < 0 or idx >= n:
            raise MalformedRankings(f"ranking index {idx} out of range for {n} candidates")
        if idx in seen:
            raise MalformedRankings(f"duplicate ranking index {idx}")
        logit = r.get("logit")
        if logit is not None:
            if isinstance(logit, bool) or not isinstance(logit, (int, float)) or not math.isfinite(float(logit)):
                raise MalformedRankings("ranking logit is not a finite number")
            logit = float(logit)
        seen.add(idx)
        out.append((idx, logit))
    # best first: by logit when every entry has one (stable, so ties keep the provider's order), else as given
    if out and all(lg is not None for _, lg in out):
        out.sort(key=lambda t: -t[1])
    return out


async def rerank_candidates(
    query: str,
    candidates: Sequence[Any],
    *,
    model_key: str,
    text_of: Callable[[Any], str],
    enabled: Optional[bool] = None,
    timeout_s: float = DEFAULT_TIMEOUT_S,
    gw: Any = None,
) -> RerankOutcome:
    """Reorder `candidates` (e.g. the top 20 semantic results) with the named rerank model. Never raises for a
    provider, timeout or response problem: the original order is returned with `error` set."""
    items = list(candidates)
    if enabled is None:
        enabled = experiment_enabled()
    if not enabled:
        return RerankOutcome(items=items, reranked=False, model_key=model_key, skipped="disabled")
    if not items or not (query or "").strip():
        return RerankOutcome(items=items, reranked=False, model_key=model_key, skipped="empty")
    try:
        passages = [str(text_of(c) or "") for c in items]
    except Exception:
        return RerankOutcome(items=items, reranked=False, model_key=model_key, error="bad_candidate")
    if gw is None:
        from ..gateway import gateway as gw
    start = time.monotonic()

    def done(**kw) -> RerankOutcome:
        return RerankOutcome(items=items, reranked=False, model_key=model_key,
                             latency_ms=int((time.monotonic() - start) * 1000), **kw)
    try:
        res = await asyncio.wait_for(gw.run_rerank(query, passages, model_key=model_key), timeout=timeout_s)
    except asyncio.TimeoutError:
        return done(error="timeout")
    except AIError as e:
        return done(error=e.code or "ai_error")
    except Exception:                                   # never let the experiment break the embedding-only result
        return done(error="unexpected_error")
    latency = int((time.monotonic() - start) * 1000)
    try:
        ranked = apply_rankings(len(items), getattr(res, "data", None))
    except MalformedRankings:
        return RerankOutcome(items=items, reranked=False, model_key=model_key, latency_ms=latency,
                             error="malformed_rankings")
    if not ranked:
        return RerankOutcome(items=items, reranked=False, model_key=model_key, latency_ms=latency,
                             error="malformed_rankings")
    used = {i for i, _ in ranked}
    order = [i for i, _ in ranked] + [i for i in range(len(items)) if i not in used]
    logits = [lg for _, lg in ranked] + [None] * (len(items) - len(ranked))
    return RerankOutcome(items=[items[i] for i in order], reranked=True, model_key=model_key, latency_ms=latency,
                         logits=logits, usage=dict(getattr(res, "usage", None) or {}))
