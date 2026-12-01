"""Offline, reproducible checks for the v2 embedding dedup / search thresholds.

Fixtures were produced by backend/tools/calibrate_embeddings.py with real v2
vectors scored through the production match_word_embeddings RPC:

  embedding_calibration_v2/       query set vs. the 295-word SAMPLE index (Phase 2A)
  embedding_calibration_v2_full/  same query set vs. the FULL 767-word index (Phase 2B)

The production profile in ai/dedup.py must match what the FULL-index data
supports. No network or database is needed.
"""
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest  # noqa: E402

from ai import calibration as cal  # noqa: E402
from ai.dedup import SEARCH_FLOORS, V1, V2, classify, profile_for, search_mode  # noqa: E402

BASE = Path(__file__).parent / "fixtures"
SAMPLE_DIR = BASE / "embedding_calibration_v2"
FULL_DIR = BASE / "embedding_calibration_v2_full"
POS_CATS = {"exact", "canonical_variant", "inflection"}
DUP_EVAL = POS_CATS | {"synonym", "derivation", "antonym", "loo", "ood", "pilot_probe"}


def load(d):
    return json.loads((d / "scores.json").read_text(encoding="utf-8"))


SAMPLE = load(SAMPLE_DIR)
FULL = load(FULL_DIR)
FULL_REPORT = json.loads((FULL_DIR / "report.json").read_text(encoding="utf-8"))
ROWS = FULL["rows"]


def threshold_rows(rows):
    """Exactly the rows the calibration tool feeds to derive_thresholds."""
    return [dict(cat=r["cat"], exp=r["exp"], sim=r["sim1"])
            for r in rows
            if r["form"] == "A" and r["cat"] in DUP_EVAL and r["exp"]
            and r["cat"] not in ("exact", "canonical_variant")]


def verdict(r, p=V2):
    return classify(r["sim1"], duplicate=p.duplicate, similar=p.similar,
                    top_headword=r["id1"], candidate=r["q"].strip().lower())


def by_cat(cat, form="A", rows=ROWS):
    return [r for r in rows if r["cat"] == cat and r["form"] == form]


# --------------------------------------------------------------------------- #
# Reproducibility
# --------------------------------------------------------------------------- #
def test_fixture_identities_are_v2():
    for s in (SAMPLE, FULL):
        assert (s["model"], s["version"]) == (V2.model, V2.version) == ("nvidia/nemotron-3.5-embed-1b", "v2")
    assert FULL_REPORT["index"] == "full" and FULL_REPORT["index_rows"] == 767


def test_sample_selection_is_deterministic():
    population = json.loads((SAMPLE_DIR / "population.json").read_text(encoding="utf-8"))
    recorded = json.loads((SAMPLE_DIR / "sample.json").read_text(encoding="utf-8"))
    ids, prov = cal.select_sample(population, forced=recorded["forced"],
                                  stratified_n=recorded["stratified_n"],
                                  partner_n=recorded["partner_n"], seed=recorded["seed"])
    assert ids == recorded["ids"] and prov == recorded["provenance"] and len(ids) == 295
    # the full-index run used the same deterministic query sample
    assert json.loads((FULL_DIR / "sample.json").read_text(encoding="utf-8"))["ids"] == ids


def test_derivation_rule_reproduces_both_runs():
    s = cal.derive_thresholds(threshold_rows(SAMPLE["rows"]))
    f = cal.derive_thresholds(threshold_rows(ROWS))
    assert (s["duplicate"], s["similar"]) == pytest.approx((0.52, 0.28))     # sample index
    assert (f["duplicate"], f["similar"]) == pytest.approx((0.52, 0.30))     # full index
    assert f["dup_fp_rate"] <= cal.DUP_FP_MAX and f["new_fp_rate_at_similar"] <= cal.NEW_FP_MAX


def test_new_word_scores_rise_with_index_size():
    """Why the sample-index threshold must not be reused for the full index."""
    def p95(rows):
        return cal.percentile(sorted(r["sim1"] for r in rows if r["cat"] == "loo" and r["exp"] == "new"), 95)
    assert p95(ROWS) > p95(SAMPLE["rows"])


# --------------------------------------------------------------------------- #
# Why the profile looks the way it does (full index)
# --------------------------------------------------------------------------- #
def test_profile_similar_threshold_matches_full_index_calibration():
    assert V2.similar == cal.derive_thresholds(threshold_rows(ROWS))["similar"]
    assert V2.rpc_floor <= V2.similar  # the RPC must return everything we classify


def test_semantic_duplicate_threshold_is_not_supported_by_data():
    """The best duplicate threshold the rule can find barely catches inflections,
    so the v2 profile must not let embeddings alone declare duplicates."""
    t = cal.derive_thresholds(threshold_rows(ROWS))["duplicate"]
    infl = [r["sim1"] for r in by_cat("inflection")]
    assert cal.rate_above(infl, t) < 0.05
    deriv = [r["sim1"] for r in by_cat("derivation")]
    assert cal.percentile(sorted(deriv), 75) > cal.percentile(sorted(infl), 25)
    assert V2.duplicate is None


def test_v1_thresholds_would_disable_v2_semantic_matching():
    sims = [r["sim1"] for r in ROWS if r["form"] == "A"]
    assert max(sims) < V1.rpc_floor and max(sims) < V1.similar


# --------------------------------------------------------------------------- #
# Behaviour on the full-index data at the chosen profile
# --------------------------------------------------------------------------- #
def test_no_semantic_false_duplicates():
    for r in ROWS:
        if r["form"] == "A" and r["cat"] in DUP_EVAL and r["cat"] not in POS_CATS:
            assert verdict(r) != "duplicate", r


def test_hybrid_precision_and_recall_on_fixture():
    tp = fp = fn = 0
    for r in ROWS:
        if r["form"] != "A" or r["cat"] not in DUP_EVAL:
            continue
        pred = r["ex"] or r["cn"] or verdict(r) == "duplicate"
        pos = r["cat"] in POS_CATS
        tp += pos and pred
        fp += (not pos) and pred
        fn += pos and not pred
    assert fp == 0
    assert tp / (tp + fn) >= 0.63      # = canonical-layer recall (inflections are not lemmatised)


def test_similar_band_rates():
    def rate(rows, label):
        return sum(1 for r in rows if verdict(r) == label) / len(rows)
    assert rate(by_cat("ood"), "similar") <= 0.05               # unrelated words stay "new"
    assert rate(by_cat("inflection"), "similar") >= 0.95        # inflections surface as similar
    assert rate(by_cat("derivation"), "similar") >= 0.85
    new = [r for r in ROWS if r["form"] == "A" and r["cat"] in ("loo", "ood") and r["exp"] == "new"]
    assert rate(new, "similar") <= cal.NEW_FP_MAX


@pytest.mark.parametrize("word,expected", [
    ("meticulous", "duplicate"), ("correlation", "duplicate"),     # in bank (exact match in prod)
    ("resilient", "duplicate"), ("ubiquitous", "duplicate"),
    ("scrutiny", "similar"),        # nearest: scrutinize
    ("reveal", "similar"),          # nearest: expose
    ("unprecedented", "new"), ("adaptation", "new"),
    ("skeptical", "new"), ("debate", "new"),
])
def test_visual_capture_candidates_from_real_extraction(word, expected):
    r = next(x for x in by_cat("vc") if x["q"] == word)
    assert verdict(r) == expected


# --------------------------------------------------------------------------- #
# Search floors per query mode
# --------------------------------------------------------------------------- #
def test_search_floors_match_full_index_calibration():
    floors = SEARCH_FLOORS[(V2.model, V2.version)]
    rec = FULL_REPORT["search_floors"]
    assert floors.description == pytest.approx(rec["description"]["floor"])
    assert floors.sentence == pytest.approx(rec["sentence"]["floor"])
    assert floors.headword == V2.similar     # see dedup.py for the rationale
    assert len({floors.headword, floors.description, floors.sentence}) == 3   # not one floor for all


def test_headword_floor_keeps_every_exact_target():
    floor = SEARCH_FLOORS[(V2.model, V2.version)].headword
    exact = by_cat("exact")
    assert all(r["rank"] == 1 and r["sim1"] > floor for r in exact)


def test_description_floor_keeps_99_percent_of_hits():
    floor = SEARCH_FLOORS[(V2.model, V2.version)].description
    rows = [r for r in by_cat("q_meaning") if r["rank"]]
    # rank-1 hits carry their target similarity in sim1
    top1 = [r for r in rows if r["rank"] == 1]
    assert sum(1 for r in top1 if r["sim1"] > floor) / len(top1) >= 0.99
    assert FULL_REPORT["search_floors"]["description"]["recall5_at_floor"] >= 0.99


def test_token_rule_detects_headword_and_description_queries():
    assert all(search_mode(r["q"]) == "headword" for r in by_cat("exact"))
    desc = by_cat("q_meaning")
    assert sum(1 for r in desc if search_mode(r["q"]) == "description") / len(desc) >= 0.98


# --------------------------------------------------------------------------- #
# Profile plumbing
# --------------------------------------------------------------------------- #
def test_v1_profile_unchanged():
    assert (V1.duplicate, V1.similar, V1.rpc_floor) == (0.88, 0.72, 0.80)


def test_unknown_identity_is_rejected():
    with pytest.raises(KeyError):
        profile_for("nvidia/some-other-embed", "v9")
    assert profile_for(V2.model, V2.version) is V2


def test_classify_rules():
    assert classify(0.10, duplicate=None, similar=0.30, top_headword="Water", candidate="water") == "duplicate"
    assert classify(0.99, duplicate=None, similar=0.30, top_headword="x", candidate="y") == "similar"
    assert classify(0.30, duplicate=None, similar=0.30) == "new"       # strict >
    assert classify(0.53, duplicate=0.52, similar=0.30) == "duplicate"
