"""Pure, offline helpers for embedding-threshold calibration.

No network, no database, no third-party imports. Everything here is deterministic
so the calibration can be reproduced from the recorded fixtures.

  select_sample()      deterministic, stratified sample of the published bank
  derive_thresholds()  documented rule that turns scored rows into thresholds
  summarize()          score-distribution summary
"""
from __future__ import annotations

import hashlib
from typing import Any, Dict, List, Optional, Sequence, Tuple

SEED = "vocabist-embed-v2-calibration-1"
STRATIFIED_N = 220      # stratified base sample size
PARTNER_N = 66          # related-word partners added so related-but-distinct pairs exist

# Threshold-derivation constraints (see derive_thresholds).
DUP_FP_MAX = 0.01       # at most 1% of non-duplicates may be flagged duplicate
NEW_FP_MAX = 0.10       # at most 10% of genuinely new words may be flagged similar
GRID_STEP = 0.01


def stable_hash(seed: str, key: str) -> str:
    return hashlib.sha256(f"{seed}|{key}".encode("utf-8")).hexdigest()


def pos_group(pos: Optional[str]) -> str:
    return pos if pos in ("noun", "verb", "adjective") else "other"


# --------------------------------------------------------------------------- #
# Sampling
# --------------------------------------------------------------------------- #
def _quotas(sizes: Dict[Any, int], total_n: int, min_q: int = 2) -> Dict[Any, int]:
    """Proportional allocation with a per-stratum minimum, adjusted to hit total_n."""
    total = sum(sizes.values())
    raw = {k: total_n * v / total for k, v in sizes.items()}
    q = {k: min(sizes[k], max(min_q, int(raw[k]))) for k in sizes}
    guard = 0
    while sum(q.values()) < total_n and guard < 10000:
        cands = [k for k in sizes if q[k] < sizes[k]]
        if not cands:
            break
        k = max(cands, key=lambda c: (raw[c] - q[c], str(c)))
        q[k] += 1
        guard += 1
    while sum(q.values()) > total_n and guard < 20000:
        cands = [k for k in sizes if q[k] > min(min_q, sizes[k])]
        if not cands:
            break
        k = min(cands, key=lambda c: (raw[c] - q[c], str(c)))
        q[k] -= 1
        guard += 1
    return q


def select_sample(
    population: Sequence[Dict[str, Any]],
    *,
    forced: Sequence[str] = (),
    stratified_n: int = STRATIFIED_N,
    partner_n: int = PARTNER_N,
    seed: str = SEED,
) -> Tuple[List[str], Dict[str, str]]:
    """Deterministic sample.

    population items: {id, cefr, pos, topic, length, partners: [ids]}.

    1. Stratified base: strata = (CEFR level x part-of-speech group), proportional
       quotas (min 2), members chosen by smallest sha256(seed|id).
    2. Forced words (pilot words + earlier Visual Capture examples) are added.
    3. Partners: for sampled words (in hash order) that have an in-bank related
       word (synonym/antonym/confusing/related) not yet sampled, add the partner
       with the smallest hash, until partner_n partners are added.

    Returns (sorted ids, {id: provenance}).
    """
    pop = sorted(population, key=lambda w: w["id"])
    byid = {w["id"]: w for w in pop}
    strata: Dict[Tuple[str, str], List[Dict[str, Any]]] = {}
    for w in pop:
        strata.setdefault((w["cefr"], pos_group(w["pos"])), []).append(w)
    quotas = _quotas({k: len(v) for k, v in strata.items()}, stratified_n)

    prov: Dict[str, str] = {}
    for k in sorted(strata, key=str):
        members = sorted(strata[k], key=lambda w: stable_hash(seed, w["id"]))
        for w in members[: quotas[k]]:
            prov[w["id"]] = "stratified"
    for fid in forced:
        if fid in byid and fid not in prov:
            prov[fid] = "forced"

    added = 0
    for wid in sorted(list(prov), key=lambda i: stable_hash(seed + "|partner-order", i)):
        if added >= partner_n:
            break
        free = [p for p in byid[wid].get("partners", []) if p in byid and p not in prov]
        if not free:
            continue
        pick = min(free, key=lambda p: stable_hash(seed + "|partner-pick", p))
        prov[pick] = "partner"
        added += 1
    return sorted(prov), prov


# --------------------------------------------------------------------------- #
# Statistics
# --------------------------------------------------------------------------- #
def percentile(sorted_vals: Sequence[float], p: float) -> float:
    if not sorted_vals:
        return float("nan")
    if len(sorted_vals) == 1:
        return float(sorted_vals[0])
    pos = (len(sorted_vals) - 1) * p / 100.0
    lo = int(pos)
    hi = min(lo + 1, len(sorted_vals) - 1)
    return float(sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * (pos - lo))


def summarize(vals: Sequence[float]) -> Dict[str, Any]:
    s = sorted(float(v) for v in vals)
    if not s:
        return {"n": 0}
    return {
        "n": len(s), "min": round(s[0], 3), "p5": round(percentile(s, 5), 3),
        "p25": round(percentile(s, 25), 3), "p50": round(percentile(s, 50), 3),
        "p75": round(percentile(s, 75), 3), "p95": round(percentile(s, 95), 3),
        "max": round(s[-1], 3), "mean": round(sum(s) / len(s), 3),
    }


def rate_above(vals: Sequence[float], t: float) -> float:
    """Fraction of values strictly greater than t (matches the production `>` rule)."""
    return (sum(1 for v in vals if v > t) / len(vals)) if vals else 0.0


# --------------------------------------------------------------------------- #
# Threshold derivation
# --------------------------------------------------------------------------- #
def _grid(step: float = GRID_STEP) -> List[float]:
    return [round(i * step, 4) for i in range(int(0.05 / step), int(1.0 / step))]


def derive_thresholds(
    rows: Sequence[Dict[str, Any]],
    *,
    dup_fp_max: float = DUP_FP_MAX,
    new_fp_max: float = NEW_FP_MAX,
    step: float = GRID_STEP,
) -> Dict[str, Any]:
    """Derive (duplicate, similar) thresholds from scored rows.

    rows: {"cat": str, "exp": "duplicate"|"similar"|"distinct"|"new", "sim": float}
          where sim is the top-1 similarity the production RPC returns.

    Rule (documented so the fixture-based test can re-derive it):
      duplicate = smallest grid value t such that at most `dup_fp_max` of all
                  NON-duplicate rows have sim > t.
      similar   = grid value t < duplicate that maximises F1 for detecting
                  expected-"similar" rows against expected-"new" rows, subject to
                  at most `new_fp_max` of the "new" rows having sim > t.
    Decisions use strict `>` exactly like the production code.
    """
    non_dup = [r["sim"] for r in rows if r["exp"] != "duplicate"]
    sim_pos = [r["sim"] for r in rows if r["exp"] == "similar"]
    new_neg = [r["sim"] for r in rows if r["exp"] == "new"]
    grid = _grid(step)

    t_dup = next((t for t in grid if rate_above(non_dup, t) <= dup_fp_max), grid[-1])

    best: Optional[Tuple[float, float]] = None   # (f1, t)
    for t in grid:
        if t >= t_dup:
            break
        if rate_above(new_neg, t) > new_fp_max:
            continue
        tp = sum(1 for v in sim_pos if v > t)
        fp = sum(1 for v in new_neg if v > t)
        fn = len(sim_pos) - tp
        prec = tp / (tp + fp) if (tp + fp) else 0.0
        rec = tp / (tp + fn) if (tp + fn) else 0.0
        f1 = 2 * prec * rec / (prec + rec) if (prec + rec) else 0.0
        if best is None or f1 > best[0] + 1e-12:
            best = (f1, t)
    t_sim = best[1] if best else grid[0]
    return {
        "duplicate": t_dup,
        "similar": t_sim,
        "similar_f1": round(best[0], 4) if best else 0.0,
        "dup_fp_rate": round(rate_above(non_dup, t_dup), 4),
        "new_fp_rate_at_similar": round(rate_above(new_neg, t_sim), 4),
        "n_non_duplicate": len(non_dup), "n_similar": len(sim_pos), "n_new": len(new_neg),
    }
