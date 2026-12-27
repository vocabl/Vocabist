"""Structured Word DNA builder for Vocabist M1.0.

Separates verified linguistic facts, usage intelligence, relations, morphology,
and exam relevance with explicit provenance and completeness metadata. Never
invents definitions, IPA, collocations, or etymologies.
"""
from __future__ import annotations

from typing import Any, Dict, List


def _non_empty_list(value: Any) -> List[Any]:
    if not isinstance(value, list):
        return []
    return [x for x in value if x not in (None, "", {})]


def _str_or_none(value: Any) -> str | None:
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def build_word_dna(
    word: Dict[str, Any],
    *,
    graph: Dict[str, Any] | None = None,
    exams: List[Dict[str, Any]] | None = None,
    comparisons: List[Dict[str, Any]] | None = None,
    examples: List[Dict[str, Any]] | None = None,
    family: List[Dict[str, Any]] | None = None,
) -> Dict[str, Any]:
    """Return a deterministic, provenance-tagged Word DNA profile."""
    w = word or {}
    rel = w.get("relations") if isinstance(w.get("relations"), dict) else {}
    pron = w.get("pronunciation") if isinstance(w.get("pronunciation"), dict) else {}

    ipa = _str_or_none(w.get("phonetic")) or _str_or_none(pron.get("ipa"))
    ipa_us = _str_or_none(w.get("phonetic_us")) or _str_or_none(pron.get("us"))
    ipa_uk = _str_or_none(w.get("phonetic_uk")) or _str_or_none(pron.get("uk"))

    simple_def = _str_or_none(w.get("simple_definition"))
    detailed_def = _str_or_none(w.get("detailed_definition"))
    meanings = _non_empty_list(w.get("meanings"))

    collocations = _non_empty_list(w.get("collocations"))
    grammar_patterns = _non_empty_list(w.get("grammar_patterns"))
    register = _str_or_none(w.get("register"))
    usage_notes = _str_or_none(w.get("usage_notes"))
    common_mistakes = _str_or_none(w.get("common_mistakes"))
    mnemonic = _str_or_none(w.get("mnemonic"))

    synonyms = _non_empty_list((graph or {}).get("synonyms") or rel.get("synonyms"))
    antonyms = _non_empty_list((graph or {}).get("antonyms") or rel.get("antonyms"))
    confusing = _non_empty_list((graph or {}).get("confusing_words") or rel.get("confusing_words"))
    roots = _non_empty_list(w.get("roots"))
    prefixes = _non_empty_list(w.get("prefixes"))
    suffixes = _non_empty_list(w.get("suffixes"))
    fam_items = _non_empty_list(family) or _non_empty_list(w.get("word_family"))

    exam_items = _non_empty_list(exams) or _non_empty_list(w.get("exam_relevance"))
    example_items = _non_empty_list(examples) or _non_empty_list(w.get("contextual_examples"))
    comparison_items = _non_empty_list(comparisons)

    prov_raw = w.get("provenance")
    if isinstance(prov_raw, dict):
        source = _str_or_none(prov_raw.get("source")) or "editorial"
    elif isinstance(prov_raw, str) and prov_raw.strip():
        source = prov_raw.strip()
    else:
        source = "unknown"

    # Etymology is intentionally blocked from unverified AI generation (content_pipeline/records.py).
    etymology_verified = _str_or_none(w.get("etymology")) if source in ("curated", "editorial") else None

    checks = {
        "definition": bool(simple_def or detailed_def),
        "pronunciation": bool(ipa or ipa_us or ipa_uk),
        "examples": bool(example_items or _str_or_none(w.get("example"))),
        "collocations": bool(collocations),
        "grammar_patterns": bool(grammar_patterns),
        "register": bool(register),
        "usage_notes": bool(usage_notes),
        "synonyms_or_antonyms": bool(synonyms or antonyms),
        "confusing_or_comparisons": bool(confusing or comparison_items),
        "morphology": bool(roots or prefixes or suffixes or fam_items),
        "exam_relevance": bool(exam_items),
        "memory_hook": bool(mnemonic or common_mistakes),
    }
    populated = sum(1 for v in checks.values() if v)
    total = len(checks)
    missing = [k for k, v in checks.items() if not v]

    return {
        "version": 1,
        "word_id": w.get("id"),
        "headword": w.get("headword"),
        "provenance": {
            "source": source,
            "status": w.get("status") or "PUBLISHED",
            "etymology_status": "verified" if etymology_verified else "blocked_unverified",
        },
        "completeness": {
            "score": round(100 * populated / total) if total else 0,
            "populated": populated,
            "total": total,
            "missing": missing,
        },
        "layers": {
            "identity": {
                "part_of_speech": _str_or_none(w.get("part_of_speech")),
                "cefr": _str_or_none(w.get("cefr")),
                "ipa": ipa,
                "ipa_us": ipa_us,
                "ipa_uk": ipa_uk,
            },
            "meaning": {
                "simple_definition": simple_def,
                "detailed_definition": detailed_def,
                "sense_count": len(meanings) if meanings else (1 if (simple_def or detailed_def) else 0),
            },
            "usage": {
                "collocations_count": len(collocations),
                "grammar_patterns_count": len(grammar_patterns),
                "register": register,
                "has_usage_notes": bool(usage_notes),
                "has_common_mistakes": bool(common_mistakes),
                "examples_count": len(example_items) + (1 if _str_or_none(w.get("example")) and not example_items else 0),
            },
            "relations": {
                "synonyms_count": len(synonyms),
                "antonyms_count": len(antonyms),
                "confusing_count": len(confusing),
                "comparisons_count": len(comparison_items),
            },
            "morphology": {
                "roots": roots,
                "prefixes": prefixes,
                "suffixes": suffixes,
                "family_count": len(fam_items),
                "etymology": etymology_verified,
            },
            "exams": {
                "count": len(exam_items),
            },
        },
    }
