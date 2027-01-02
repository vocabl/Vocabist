"""Protected AI models (Admin 2.0 D-11, SEC-08).

Nemotron Lightning and Nemotron Bolt are protected in code. AI_PROTECTED_MODELS can add registry keys to the list;
it cannot remove these two, so an unset, empty or edited value never lifts their protection. This module only
*checks* changes: it changes no registry entry, default routing, saved setting or model state.

A protected-model change is: disabling the model, removing it from a task's routing chain, moving it to a later
position in a chain, or turning off its health monitor. The admin routes require the ai.protected permission
(with step-up) and a reason for it, and refuse it when a task would be left without a usable model.
"""
from __future__ import annotations

import os
from typing import Any, Dict, Iterable, List, Optional, Set

from ai import registry

BUILTIN_PROTECTED = ("nemotron-lightning", "nemotron-bolt")


def protected_set() -> Set[str]:
    extra = {k.strip() for k in os.environ.get("AI_PROTECTED_MODELS", "").split(",") if k.strip()}
    return set(BUILTIN_PROTECTED) | {k for k in extra if registry.get_model(k)}


def is_protected(key: str) -> bool:
    return key in protected_set()


def routing_change_touches_protected(current: Iterable[str], new: Iterable[str]) -> List[str]:
    """Protected models the new chain removes or demotes (moves to a later position) compared with the current."""
    cur, nxt = list(current or []), list(new or [])
    touched = []
    for k in protected_set():
        if k not in cur:
            continue
        if k not in nxt or nxt.index(k) > cur.index(k):
            touched.append(k)
    return sorted(touched)


def _usable(task: str, key: str, cfg_models: Dict[str, Any], disabled: Set[str]) -> bool:
    from ai import router as ai_router
    spec = registry.get_model(key)
    if spec is None or key in disabled or spec.retired or not spec.routable:
        return False
    if not ai_router.capability_valid(task, key) or ai_router.quarantined(task, key):
        return False
    return bool(registry.merge_state(spec, cfg_models).get("enabled", True))


def tasks_without_fallback(cfg: Dict[str, Any], *, disabled: Optional[Set[str]] = None,
                           chains: Optional[Dict[str, List[str]]] = None) -> List[str]:
    """Tasks that would have no usable model (enabled, not retired, routable, capable, not quarantined) if the
    models in `disabled` were off and the chains in `chains` replaced the configured ones."""
    from ai import router as ai_router
    disabled = set(disabled or ())
    cfg_models = (cfg or {}).get("models", {})
    out = []
    for row in ai_router.routing_view(cfg):
        task = row["task"]
        if row.get("enabled") is False:
            continue
        chain = (chains or {}).get(task, row.get("chain") or [])
        had = any(_usable(task, k, cfg_models, set()) for k in (row.get("chain") or []))
        if had and not any(_usable(task, k, cfg_models, disabled) for k in chain):
            out.append(task)
    return sorted(out)
