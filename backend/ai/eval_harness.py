"""Deterministic AI & Content Quality Evaluation Harness (M1.0).

Checks candidate Word DNA entries, multiple-choice distractors, and grounded
tutor replies without calling external LLMs or inventing verification results.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List

import answer_leak
from word_dna import build_word_dna

_ETYMOLOGY_RE = re.compile(
    r"\b(derived from|comes from (the )?(latin|greek|french|old english|sanskrit|german)|etymology|originat(es|ed) from)\b",
    re.IGNORECASE,
)


def has_answer_length_cue(options: List[str], answer: str) -> bool:
    """True when the correct answer is strictly longer by >= 40% and >= 8 chars vs next longest."""
    if not options or answer not in options or len(options) < 2:
        return False
    ans_len = len(answer.strip())
    others = [len(o.strip()) for o in options if o != answer]
    if not others:
        return False
    max_other = max(others)
    return ans_len - max_other >= 8 and ans_len >= max_other * 1.4


def evaluate_word_entry(word: Dict[str, Any]) -> Dict[str, Any]:
    """Evaluate a Word DNA candidate for completeness, provenance, and safety."""
    dna = build_word_dna(word)
    issues: List[str] = []

    if not dna["layers"]["meaning"]["simple_definition"] and not dna["layers"]["meaning"]["detailed_definition"]:
        issues.append("missing_definition")
    if not dna["layers"]["identity"]["ipa"] and not dna["layers"]["identity"]["ipa_us"] and not dna["layers"]["identity"]["ipa_uk"]:
        issues.append("missing_pronunciation")

    src = dna["provenance"]["source"]
    usage_text = " ".join(
        str(word.get(k) or "") for k in ("usage_notes", "detailed_definition", "mnemonic")
    )
    if src not in ("curated", "editorial") and _ETYMOLOGY_RE.search(usage_text):
        issues.append("unverified_etymology_claim")

    return {
        "headword": word.get("headword"),
        "completeness_score": dna["completeness"]["score"],
        "issues": issues,
        "passed": len(issues) == 0,
    }


def evaluate_question_item(item: Dict[str, Any]) -> Dict[str, Any]:
    """Evaluate a practice/listening question for answer leaks and length cues."""
    issues: List[str] = []
    leak = answer_leak.check_question(item)
    if leak:
        issues.append(f"answer_leak:{leak}")
    options = item.get("options") or []
    answer = item.get("answer") or ""
    if isinstance(options, list) and isinstance(answer, str) and has_answer_length_cue(options, answer):
        issues.append("answer_length_cue")
    return {
        "id": item.get("id"),
        "issues": issues,
        "passed": len(issues) == 0,
    }


def evaluate_tutor_grounding(
    reply: str,
    word: Dict[str, Any],
    *,
    allow_etymology: bool = False,
) -> Dict[str, Any]:
    """Check that a grounded tutor reply references the target word and avoids unverified etymology."""
    issues: List[str] = []
    headword = str(word.get("headword") or "").strip()
    if headword and headword.lower() not in (reply or "").lower():
        issues.append("missing_target_headword")
    if not allow_etymology and _ETYMOLOGY_RE.search(reply or ""):
        issues.append("unverified_etymology_claim")
    return {
        "headword": headword,
        "issues": issues,
        "passed": len(issues) == 0,
    }


def evaluate_batch(words: List[Dict[str, Any]], questions: List[Dict[str, Any]] | None = None) -> Dict[str, Any]:
    """Run deterministic evaluation over a batch of words and optional questions."""
    word_results = [evaluate_word_entry(w) for w in words]
    q_results = [evaluate_question_item(q) for q in (questions or [])]
    avg_completeness = (
        round(sum(r["completeness_score"] for r in word_results) / len(word_results), 1)
        if word_results
        else 0.0
    )
    return {
        "words_evaluated": len(word_results),
        "words_passed": sum(1 for r in word_results if r["passed"]),
        "avg_word_dna_completeness": avg_completeness,
        "questions_evaluated": len(q_results),
        "questions_passed": sum(1 for r in q_results if r["passed"]),
        "word_results": word_results,
        "question_results": q_results,
    }
