"""Semantic duplicate decision rules, per embedding identity.

Cosine-similarity scales differ between embedding models, so thresholds are
tied to the (embedding_model, embedding_version) identity that produced the
vectors. Looking up an unknown identity raises instead of silently reusing
another model's thresholds.

Decision (same shape as the original Visual Capture rule):
    duplicate : sim > duplicate  OR  nearest headword == candidate headword
    similar   : sim > similar
    new       : otherwise
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Dict, Optional, Tuple


@dataclass(frozen=True)
class DedupProfile:
    model: str
    version: str
    # sim > duplicate -> existing word (skip). None = the embedding score alone is
    # never allowed to declare a duplicate (only exact/canonical/same-headword can).
    duplicate: Optional[float]
    similar: float        # sim >  similar    -> show "similar word" hint
    rpc_floor: float      # match_threshold passed to match_word_embeddings
    note: str = ""


# v1 values are exactly what server.py uses today (RPC floor 0.80, 0.88 / 0.72).
V1 = DedupProfile(
    "nemotron-embed", "v1", duplicate=0.88, similar=0.72, rpc_floor=0.80,
    note="Retired model; values reproduce the current Visual Capture behaviour.",
)

# v2 values come from `backend/tools/calibrate_embeddings.py --full-index`
# (fixtures: backend/tests/fixtures/embedding_calibration_v2_full), i.e. the
# 2,583-row labelled query set scored against the COMPLETE 767-word v2 index.
#   similar  0.30 : derived by the documented rule (CV folds 0.29 / 0.31). The
#                   295-word sample index gave 0.28; nearest-neighbour scores for
#                   genuinely new words rise as the index grows (p95 0.293 -> 0.320).
#   duplicate None: no threshold separates inflections (dup) from derivations
#                   (distinct words); the best rule caught 2.4% of inflections while
#                   flagging 11 non-duplicates. Exact/canonical matching decides.
#   rpc_floor 0.30: = similar; the v1 floor (0.80) would return no v2 rows at all.
V2 = DedupProfile(
    "nvidia/nemotron-3.5-embed-1b", "v2", duplicate=None, similar=0.30, rpc_floor=0.30,
    note="Calibrated 2026-12-02 against the full 767-word index; bare-headword queries.",
)

PROFILES: Dict[Tuple[str, str], DedupProfile] = {
    (V1.model, V1.version): V1,
    (V2.model, V2.version): V2,
}

# v2 hybrid-search floors, from the same full-index calibration. Rule: highest
# floor keeping >= 99% of correct top-5 hits for that query shape.
#   headword    0.30 : = V2.similar. A one-word query is the same input as a Visual
#                      Capture candidate, so related words surface at the same
#                      calibrated "similar" level; all exact targets score > 0.368.
#                      (The 99% rule alone gives 0.39, which hides related words.)
#   description 0.25 : Recall@5 1.000 -> 0.997, ~3 results in the top 5.
#   sentence    0.14 : Recall@5 is only 0.177 even unfloored; 0.14 keeps all of it.
#                      Example-sentence retrieval is weak for this model.
V2_SEARCH_HEADWORD = V2.similar
V2_SEARCH_DESCRIPTION = 0.25
V2_SEARCH_SENTENCE = 0.14


# --------------------------------------------------------------------------- #
# Hybrid-search similarity floors, per identity AND per query shape
# --------------------------------------------------------------------------- #
# Query shapes score on different scales (a bare headword vs. a description vs.
# a whole sentence), so each shape has its own calibrated floor.
SENTENCE_MIN_TOKENS = 9      # >= this many word tokens -> "sentence" mode
_TOKEN_RE = re.compile(r"[A-Za-z0-9']+|_+")


def search_mode(query: str) -> str:
    """'headword' (1 token) | 'description' (2..8 tokens) | 'sentence' (>= 9 tokens)."""
    n = len(_TOKEN_RE.findall(query or ""))
    if n <= 1:
        return "headword"
    if n >= SENTENCE_MIN_TOKENS:
        return "sentence"
    return "description"


@dataclass(frozen=True)
class SearchFloors:
    headword: float
    description: float
    sentence: float


SEARCH_FLOORS: Dict[Tuple[str, str], SearchFloors] = {
    # v1: the single 0.30 floor hybrid search always used.
    (V1.model, V1.version): SearchFloors(headword=0.30, description=0.30, sentence=0.30),
    (V2.model, V2.version): SearchFloors(headword=V2_SEARCH_HEADWORD, description=V2_SEARCH_DESCRIPTION,
                                         sentence=V2_SEARCH_SENTENCE),
}


def search_floor(model: str, version: str, query: str) -> float:
    try:
        floors = SEARCH_FLOORS[(model, version)]
    except KeyError:
        raise KeyError(f"no calibrated search floors for embedding identity {model}/{version}")
    return getattr(floors, search_mode(query))


def profile_for(model: str, version: str) -> DedupProfile:
    try:
        return PROFILES[(model, version)]
    except KeyError:
        raise KeyError(f"no calibrated dedup profile for embedding identity {model}/{version}")


def classify(
    sim: float,
    *,
    duplicate: Optional[float],
    similar: float,
    top_headword: Optional[str] = None,
    candidate: Optional[str] = None,
) -> str:
    """Return 'duplicate' | 'similar' | 'new' for the nearest stored word."""
    same_word = bool(top_headword) and bool(candidate) and \
        top_headword.strip().lower() == candidate.strip().lower()
    if same_word or (duplicate is not None and sim > duplicate):
        return "duplicate"
    if sim > similar:
        return "similar"
    return "new"
