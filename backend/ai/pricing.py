"""Verified pricing metadata, kept apart from usage measurements.

Usage records say how many tokens were used and whether the count came from the provider or from an
estimate. Pricing says what a token costs. The two are never mixed in storage, and a cost is only ever
reported when BOTH a verified price and reported (not estimated) token counts exist.

Vocabist calls NVIDIA's hosted API Catalog endpoints with one build.nvidia.com key. Those endpoints are
rate limited, not billed per token, and NVIDIA does not publish a per-token price for them, so there
is NO price entry below and every cost is "unavailable". Do not add an entry from a blog post or a
guess: an entry needs `source` (an official page) and `verified_on`.

Three different things are kept separate on purpose:
  * free-endpoint quota  - requests per minute / credits, a limit and not a price;
  * paid API pricing     - a price per million tokens from the provider, if a paid plan is used;
  * estimated cost       - price x tokens, only when both are known, always labelled an estimate;
  * actual billed cost   - only from the provider's invoice. Nothing in this system produces one.
"""
from __future__ import annotations

from typing import Any, Dict, Optional

# model registry key -> {"currency", "input_per_million", "output_per_million", "source", "verified_on"}
PRICES: Dict[str, Dict[str, Any]] = {}


def has_verified_price(model_key: str) -> bool:
    p = PRICES.get(model_key)
    return bool(p and p.get("source") and p.get("verified_on")
                and p.get("input_per_million") is not None and p.get("output_per_million") is not None)


def estimate_cost(model_key: str, prompt_tokens: Optional[int], completion_tokens: Optional[int],
                  *, tokens_estimated: bool) -> Dict[str, Any]:
    """Cost estimate for one call or an aggregate, or an explicit 'unavailable' with the reason."""
    if not has_verified_price(model_key):
        return {"status": "unavailable", "reason": "no verified price for this model "
                "(free-endpoint quota, not per-token billing)"}
    if tokens_estimated or prompt_tokens is None or completion_tokens is None:
        return {"status": "unavailable", "reason": "token counts are estimates, not provider-reported"}
    p = PRICES[model_key]
    amount = (prompt_tokens * p["input_per_million"] + completion_tokens * p["output_per_million"]) / 1_000_000
    return {"status": "estimated", "currency": p["currency"], "amount": round(amount, 6),
            "basis": "price x provider-reported tokens; not a bill", "price_source": p["source"],
            "price_verified_on": p["verified_on"]}


def pricing_summary() -> Dict[str, Any]:
    return {
        "billing_model": "NVIDIA API Catalog free endpoints: rate limited, no published per-token price",
        "priced_models": sorted(k for k in PRICES if has_verified_price(k)),
        "actual_billed_cost": "unavailable: no billing data is collected",
        "estimated_cost": "unavailable" if not any(has_verified_price(k) for k in PRICES) else "partial",
    }
