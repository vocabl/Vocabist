"""Vocabulary content quality audit, invariants and reproducible benchmark.

Pure offline verification (no database, no network, no mutation of source data).
Audits every bundled vocabulary source in the repository against objective
structural, pedagogical and safety criteria, and computes a transparent 8-point
rubric score per dataset.
"""
from __future__ import annotations

import json
import os
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List

BACKEND = Path(__file__).resolve().parent.parent
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))
if str(BACKEND / "tools") not in sys.path:
    sys.path.insert(0, str(BACKEND / "tools"))

import content_audit_rules as R  # noqa: E402
from content_quality import ipa_problems, publish_readiness, uses_word  # noqa: E402
from seed_data import WORDS as SEED_WORDS  # noqa: E402

VALID_CEFR = {"A1", "A2", "B1", "B2", "C1", "C2"}
VALID_POS = {
    "noun", "verb", "adjective", "adverb", "preposition",
    "conjunction", "pronoun", "determiner", "interjection",
    "phrasal_verb", "phrasal verb", "idiom", "expression",
}
REQUIRED_CRITERIA = (
    "headword_present",
    "valid_pos",
    "valid_cefr",
    "clear_definition",
    "example_uses_headword",
    "has_ipa",
    "has_distinct_easy_example",
    "clean_relations",
)


def _norm_pos(pos: Any) -> str:
    return re.sub(r"\s+", " ", str(pos or "").strip().lower()).replace("-", "_")


def load_all_vocabulary_datasets() -> Dict[str, List[Dict[str, Any]]]:
    """Load all bundled vocabulary datasets in their normalized record shapes."""
    datasets: Dict[str, List[Dict[str, Any]]] = {}

    datasets["seed_words"] = [dict(w) for w in SEED_WORDS]

    word_bank_path = BACKEND / "word_bank.json"
    datasets["word_bank"] = json.loads(word_bank_path.read_text(encoding="utf-8"))

    # content_batches words + expressions
    from content_batches import words_a1_a2, words_b1, words_b2_c2, expressions_p7  # noqa: E402

    for mod, key in (
        (words_a1_a2, "batch_words_a1_a2"),
        (words_b1, "batch_words_b1"),
        (words_b2_c2, "batch_words_b2_c2"),
    ):
        seen_hw: set[str] = set()
        recs: List[Dict[str, Any]] = []
        for attr in dir(mod):
            if attr.startswith("_"):
                continue
            val = getattr(mod, attr)
            if isinstance(val, list) and val and isinstance(val[0], dict) and "headword" in val[0]:
                for item in val:
                    hw = str(item.get("headword") or "").strip().lower()
                    if hw and hw not in seen_hw:
                        seen_hw.add(hw)
                        recs.append(item)
        datasets[key] = recs

    seen_expr: set[str] = set()
    expr_recs: List[Dict[str, Any]] = []
    for attr in dir(expressions_p7):
        if attr.startswith("_"):
            continue
        val = getattr(expressions_p7, attr)
        if isinstance(val, list) and val and isinstance(val[0], dict) and "headword" in val[0]:
            for item in val:
                hw = str(item.get("headword") or "").strip().lower()
                if hw and hw not in seen_expr:
                    seen_expr.add(hw)
                    expr_recs.append(item)
    datasets["batch_expressions_p7"] = expr_recs

    for name in ("phrasal_verbs", "idioms_expressions", "real_world_english"):
        p = BACKEND / "content_library" / "v2" / f"{name}.jsonl"
        rows: List[Dict[str, Any]] = []
        for line in p.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            obj = json.loads(line)
            rec = dict(obj.get("record") or {})
            rec["_meta"] = obj.get("meta") or {}
            rows.append(rec)
        datasets[f"v2_{name}"] = rows

    return datasets


def score_record(rec: Dict[str, Any]) -> Dict[str, Any]:
    """Score one vocabulary record on an explicit 8-point deterministic rubric."""
    hw = str(rec.get("headword") or "").strip()
    defn = str(rec.get("simple_definition") or rec.get("definition") or "").strip()
    ex = str(rec.get("example") or "").strip()
    easy = str(rec.get("easy_example") or "").strip()
    cefr = str(rec.get("cefr") or "").strip().upper()
    pos = _norm_pos(rec.get("part_of_speech"))
    findings = {f["code"] for f in R.entry_findings("benchmark", rec)}

    ipa_ok = any(
        bool(str(rec.get(k) or "").strip()) and ipa_problems(rec.get(k)) is None
        for k in ("phonetic_us", "phonetic_uk", "phonetic")
    )
    rel_codes = {"SELF_RELATION", "DUPLICATE_RELATION", "SYNONYM_ALSO_ANTONYM"}
    has_any_relation = any(bool(rec.get(k)) for k in ("synonyms", "antonyms", "related", "word_family"))

    checks = {
        "headword_present": bool(hw),
        "valid_pos": pos in VALID_POS or pos.replace("_", " ") in VALID_POS,
        "valid_cefr": cefr in VALID_CEFR,
        "clear_definition": len(defn.split()) >= 2 and "CIRCULAR_DEFINITION" not in findings,
        "example_uses_headword": bool(ex) and uses_word(ex, hw),
        "has_ipa": ipa_ok,
        "has_distinct_easy_example": bool(easy) and easy.casefold() != ex.casefold() and uses_word(easy, hw),
        "clean_relations": has_any_relation and not (findings & rel_codes),
    }
    return {
        "headword": hw,
        "cefr": cefr,
        "score": sum(1 for v in checks.values() if v),
        "max_score": len(REQUIRED_CRITERIA),
        "checks": checks,
        "findings": sorted(findings),
    }


def run_benchmark() -> Dict[str, Any]:
    datasets = load_all_vocabulary_datasets()
    report: Dict[str, Any] = {"datasets": {}, "totals": {"entries": 0, "score": 0, "max_score": 0}}
    for name, rows in datasets.items():
        scored = [score_record(r) for r in rows]
        total_score = sum(s["score"] for s in scored)
        max_score = sum(s["max_score"] for s in scored)
        finding_counts = Counter(code for s in scored for code in s["findings"])
        criteria_pass = {
            k: sum(1 for s in scored if s["checks"][k])
            for k in REQUIRED_CRITERIA
        }
        cefr_counts = Counter(s["cefr"] for s in scored)
        report["datasets"][name] = {
            "count": len(rows),
            "avg_score": round(total_score / len(rows), 3) if rows else 0.0,
            "pct": round(100.0 * total_score / max_score, 1) if max_score else 0.0,
            "criteria_pass": criteria_pass,
            "cefr": dict(sorted(cefr_counts.items())),
            "findings": dict(sorted(finding_counts.items())),
        }
        report["totals"]["entries"] += len(rows)
        report["totals"]["score"] += total_score
        report["totals"]["max_score"] += max_score
    report["totals"]["pct"] = round(
        100.0 * report["totals"]["score"] / report["totals"]["max_score"], 1
    )
    return report


# --------------------------------------------------------------------------- pytest invariants
def test_seed_and_word_bank_meet_structural_invariants():
    datasets = load_all_vocabulary_datasets()
    for name in ("seed_words", "word_bank"):
        rows = datasets[name]
        assert len(rows) > 0
        for rec in rows:
            hw = rec["headword"]
            assert str(rec.get("simple_definition") or "").strip(), (name, hw)
            assert str(rec.get("cefr") or "").upper() in VALID_CEFR, (name, hw)
            assert _norm_pos(rec.get("part_of_speech")) in VALID_POS, (name, hw)
            for k in ("phonetic", "phonetic_us", "phonetic_uk"):
                if rec.get(k):
                    assert ipa_problems(rec[k]) is None, (name, hw, k, rec[k])
            codes = {f["code"] for f in R.entry_findings(name, rec)}
            blocking = {
                "MISSING_HEADWORD", "MISSING_DEFINITION", "CIRCULAR_DEFINITION",
                "INVALID_CEFR", "MISSING_CEFR", "INVALID_POS",
                "EXAMPLE_LACKS_WORD", "SELF_RELATION", "DUPLICATE_RELATION", "SYNONYM_ALSO_ANTONYM",
            }
            assert not (codes & blocking), (name, hw, sorted(codes & blocking))
        if name == "seed_words":
            for rec in rows:
                r = publish_readiness(rec)
                assert r["ready"], (rec["headword"], r["blocking"])


def test_content_batches_and_v2_vocab_have_zero_blocking_relation_or_label_defects():
    datasets = load_all_vocabulary_datasets()
    v2_and_batch_keys = (
        "batch_words_a1_a2", "batch_words_b1", "batch_words_b2_c2",
        "batch_expressions_p7",
        "v2_phrasal_verbs", "v2_idioms_expressions", "v2_real_world_english",
    )
    for name in v2_and_batch_keys:
        rows = datasets[name]
        assert len(rows) > 0, name
        for rec in rows:
            hw = rec["headword"]
            codes = {f["code"] for f in R.entry_findings(name, rec)}
            strict = {
                "MISSING_HEADWORD", "MISSING_DEFINITION",
                "INVALID_CEFR", "MISSING_CEFR", "INVALID_POS",
                "SELF_RELATION", "DUPLICATE_RELATION", "SYNONYM_ALSO_ANTONYM",
            }
            assert not (codes & strict), (name, hw, sorted(codes & strict))
            assert uses_word(rec.get("example") or "", hw) or len(hw.split()) >= 3, (name, hw, rec.get("example"))


def test_pending_review_indian_exam_vocabulary_stays_unpublished():
    p = BACKEND / "data" / "indian_exam_content_v1.json"
    data = json.loads(p.read_text(encoding="utf-8"))
    items = data.get("vocabulary_items") or []
    assert len(items) == 84
    for item in items:
        assert item.get("review_status") == "pending_review", item.get("term")
        assert str(item.get("term") or "").strip()
        assert str(item.get("definition") or "").strip(), item.get("term")
        assert str(item.get("example") or "").strip(), item.get("term")
        assert _norm_pos(item.get("pos")) in VALID_POS or "phrase" in _norm_pos(item.get("pos")), item.get("term")


def test_reproducible_benchmark_covers_all_curated_and_v2_entries():
    rep = run_benchmark()
    assert rep["totals"]["entries"] == 1655
    assert set(rep["datasets"]) == {
        "seed_words", "word_bank",
        "batch_words_a1_a2", "batch_words_b1", "batch_words_b2_c2", "batch_expressions_p7",
        "v2_phrasal_verbs", "v2_idioms_expressions", "v2_real_world_english",
    }
    assert rep["datasets"]["seed_words"]["pct"] == 100.0
    assert rep["datasets"]["v2_real_world_english"]["findings"].get("DUPLICATE_RELATION", 0) == 0


if __name__ == "__main__":
    print(json.dumps(run_benchmark(), indent=2))
