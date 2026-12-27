"""Structured Word DNA builder for Vocabist M1.0.

Separates verified linguistic facts, usage intelligence, relations, morphology,
exam relevance, field-level provenance, deterministic validation, and learner
FSRS context. Never invents definitions, IPA, collocations, or etymologies.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

_ETYMOLOGY_CLAIM_RE = re.compile(
    r"\b(derived from|comes from (the )?(latin|greek|french|old english|sanskrit|german)|etymology|originat(es|ed) from)\b",
    re.IGNORECASE,
)


def _non_empty_list(value: Any) -> List[Any]:
    if not isinstance(value, list):
        return []
    return [x for x in value if x not in (None, "", {})]


def _str_or_none(value: Any) -> Optional[str]:
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def _syllable_estimate(headword: Optional[str]) -> Optional[int]:
    if not headword:
        return None
    parts = [p for p in re.split(r"[\s\-]+", headword.strip().lower()) if p]
    if not parts:
        return None
    total = 0
    for p in parts:
        groups = re.findall(r"[aeiouy]+", p)
        n = max(1, len(groups))
        if p.endswith("e") and n > 1:
            n -= 1
        total += n
    return max(1, total)


def _extract_stress_hint(ipa: Optional[str]) -> Optional[str]:
    if not ipa:
        return None
    if "ˈ" in ipa:
        return "marked_in_ipa"
    return "unmarked"


def _field_prov(present: bool, source: str, status: str, *, blocked: bool = False) -> Dict[str, Any]:
    if blocked:
        v_status = "blocked_unverified"
    elif not present:
        v_status = "missing"
    elif source in ("curated", "editorial", "human_reviewed", "ai_verified") and status == "PUBLISHED":
        v_status = "verified"
    elif source in ("curated", "editorial", "human_reviewed", "ai_verified"):
        v_status = "pending_publish_review"
    else:
        v_status = "unverified"
    return {
        "source": source if present else "none",
        "verification_status": v_status,
        "version": 1,
    }


def _build_learning_stages(
    *,
    has_meaning: bool,
    has_examples: bool,
    has_nuance: bool,
    progress: Optional[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """Deterministic 8-stage progression map anchored in existing FSRS/skills data."""
    p = progress or {}
    skills = p.get("skills") if isinstance(p.get("skills"), dict) else {}
    status = str(p.get("status") or "NEW").upper()
    stability = float(p.get("srs_stability") or 0.0)
    recognition_hits = int(skills.get("recognition") or 0)
    recall_hits = int(skills.get("recall") or 0)
    context_hits = int(skills.get("context") or 0)
    listening_hits = int(skills.get("listening") or 0)

    seen_or_more = status in ("SEEN", "LEARNING", "RECALLING", "MASTERED")
    rec_done = recognition_hits > 0 or status in ("LEARNING", "RECALLING", "MASTERED")
    ctx_done = context_hits > 0 or status in ("RECALLING", "MASTERED")
    recall_done = recall_hits > 0 or status in ("RECALLING", "MASTERED")
    mastered = status == "MASTERED" or stability >= 21.0

    return [
        {"key": "recognition", "label": "Recognition", "state": "done" if rec_done else "ready", "action": "practice"},
        {"key": "meaning", "label": "Meaning", "state": "done" if (seen_or_more and has_meaning) else ("ready" if has_meaning else "locked"), "action": "meaning"},
        {"key": "context", "label": "Context", "state": "done" if ctx_done else ("ready" if has_examples else "locked"), "action": "examples"},
        {"key": "nuance", "label": "Nuance", "state": "done" if (ctx_done and has_nuance) else ("ready" if has_nuance else "locked"), "action": "nuance"},
        {"key": "recall", "label": "Recall", "state": "done" if recall_done else "ready", "action": "practice"},
        {"key": "sentence_construction", "label": "Sentence", "state": "done" if context_hits >= 2 else "ready", "action": "use_it"},
        {"key": "independent_usage", "label": "Usage", "state": "done" if (context_hits >= 2 and recall_hits >= 1 and listening_hits >= 0 and status in ("RECALLING", "MASTERED")) else "ready", "action": "use_it"},
        {"key": "long_term_retention", "label": "Retention", "state": "done" if mastered else ("ready" if recall_done else "locked"), "action": "review"},
    ]


def build_word_dna(
    word: Dict[str, Any],
    *,
    graph: Optional[Dict[str, Any]] = None,
    exams: Optional[List[Dict[str, Any]]] = None,
    comparisons: Optional[List[Dict[str, Any]]] = None,
    examples: Optional[List[Dict[str, Any]]] = None,
    family: Optional[List[Dict[str, Any]]] = None,
    progress: Optional[Dict[str, Any]] = None,
    saved: bool = False,
) -> Dict[str, Any]:
    """Return a deterministic, provenance-tagged Word DNA profile with validation & learner context."""
    w = word or {}
    rel = w.get("relations") if isinstance(w.get("relations"), dict) else {}
    pron = w.get("pronunciation") if isinstance(w.get("pronunciation"), dict) else {}

    headword = _str_or_none(w.get("headword"))
    ipa = _str_or_none(w.get("phonetic")) or _str_or_none(pron.get("ipa"))
    ipa_us = _str_or_none(w.get("phonetic_us")) or _str_or_none(pron.get("us"))
    ipa_uk = _str_or_none(w.get("phonetic_uk")) or _str_or_none(pron.get("uk"))
    syllables = w.get("syllables") if isinstance(w.get("syllables"), int) else _syllable_estimate(headword)
    stress = _str_or_none(w.get("stress")) or _extract_stress_hint(ipa or ipa_us or ipa_uk)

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

    status = str(w.get("status") or "PUBLISHED").upper()
    # Etymology is intentionally blocked from unverified AI generation (content_pipeline/records.py).
    raw_etymology = _str_or_none(w.get("etymology"))
    etymology_allowed = source in ("curated", "editorial", "human_reviewed")
    etymology_verified = raw_etymology if etymology_allowed else None

    # Deterministic publish-safety validation
    issues: List[str] = []
    if not (simple_def or detailed_def):
        issues.append("missing_definition")
    if not (ipa or ipa_us or ipa_uk):
        issues.append("missing_pronunciation")
    text_blob = " ".join(str(w.get(k) or "") for k in ("usage_notes", "detailed_definition", "mnemonic"))
    if not etymology_allowed and (_ETYMOLOGY_CLAIM_RE.search(text_blob) or raw_etymology):
        issues.append("unverified_etymology_claim")

    publish_allowed = len(issues) == 0 and source in ("curated", "editorial", "human_reviewed", "ai_verified")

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

    has_meaning = bool(simple_def or detailed_def)
    has_examples = bool(example_items or _str_or_none(w.get("example")))
    has_nuance = bool(usage_notes or confusing or comparison_items or register)

    p = progress or {}
    learner_context = {
        "saved": bool(saved),
        "status": str(p.get("status") or "NEW").upper(),
        "mastery_score": int(p.get("mastery_score") or 0) if progress else None,
        "srs_stability": p.get("srs_stability"),
        "srs_difficulty": p.get("srs_difficulty"),
        "srs_state": p.get("srs_state"),
        "next_review_at": p.get("next_review_at"),
        "skills": p.get("skills") if isinstance(p.get("skills"), dict) else None,
    }

    return {
        "version": 1,
        "word_id": w.get("id"),
        "headword": headword,
        "provenance": {
            "source": source,
            "status": status,
            "etymology_status": "verified" if etymology_verified else "blocked_unverified",
            "fields": {
                "identity": _field_prov(bool(ipa or ipa_us or ipa_uk or _str_or_none(w.get("part_of_speech"))), source, status),
                "meaning": _field_prov(has_meaning, source, status),
                "usage": _field_prov(bool(collocations or grammar_patterns or register or usage_notes), source, status),
                "relations": _field_prov(bool(synonyms or antonyms or confusing or comparison_items), source, status),
                "morphology": _field_prov(bool(roots or prefixes or suffixes or fam_items), source, status),
                "etymology": _field_prov(bool(etymology_verified), source, status, blocked=bool(raw_etymology and not etymology_allowed)),
                "exams": _field_prov(bool(exam_items), source, status),
            },
        },
        "validation": {
            "ok": len(issues) == 0,
            "publish_allowed": publish_allowed,
            "issues": issues,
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
                "syllables": syllables,
                "stress": stress,
            },
            "meaning": {
                "simple_definition": simple_def,
                "detailed_definition": detailed_def,
                "sense_count": len(meanings) if meanings else (1 if has_meaning else 0),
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
        "learner_context": learner_context,
        "learning_stages": _build_learning_stages(
            has_meaning=has_meaning,
            has_examples=has_examples,
            has_nuance=has_nuance,
            progress=progress,
        ),
    }
