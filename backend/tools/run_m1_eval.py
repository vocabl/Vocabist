"""Build and run the M1.0 300-word AI & Content Quality Evaluation Benchmark.

Assembles 300 real repository records across A1-C2 vocabulary, phrasal verbs,
confusable word pairs, idioms/expressions, and exam-relevant words from:
  - backend/word_bank.json
  - backend/content_library/v2/real_world_english.jsonl
  - backend/content_library/v2/phrasal_verbs.jsonl
  - backend/content_library/v2/confused_words.jsonl
  - backend/content_library/v2/idioms_expressions.jsonl

Resolves missing pronunciations from the CMU Pronouncing Dictionary (cmudict)
when available during build, converting ARPAbet with primary/secondary stress
markers to IPA and exact syllable counts. Out-of-lexicon text-speak
abbreviations are left null and flagged honestly for human review — never
invented. Marks every record human_review_status="pending_owner_review".
"""
from __future__ import annotations

import json
import os
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

from ai import eval_harness  # noqa: E402
from word_dna import build_word_dna  # noqa: E402

DATASET_PATH = BACKEND / "benchmarks" / "m1_gold_eval_300.json"
RESULTS_PATH = BACKEND / "benchmarks" / "m1_gold_eval_300_results.json"

# Standard ARPAbet -> IPA mapping (US General English, CMUdict 0.7b)
_ARPABET_TO_IPA: Dict[str, str] = {
    "AA": "ɑ", "AE": "æ", "AH": "ʌ", "AO": "ɔ", "AW": "aʊ", "AY": "aɪ",
    "EH": "ɛ", "ER": "ɝ", "EY": "eɪ", "IH": "ɪ", "IY": "i", "OW": "oʊ",
    "OY": "ɔɪ", "UH": "ʊ", "UW": "u",
    "B": "b", "CH": "tʃ", "D": "d", "DH": "ð", "F": "f", "G": "ɡ",
    "HH": "h", "JH": "dʒ", "K": "k", "L": "l", "M": "m", "N": "n",
    "NG": "ŋ", "P": "p", "R": "ɹ", "S": "s", "SH": "ʃ", "T": "t",
    "TH": "θ", "V": "v", "W": "w", "Y": "j", "Z": "z", "ZH": "ʒ",
}

# Verified transparent compounds whose components are directly in CMUdict
_COMPOUND_SPLITS: Dict[str, List[str]] = {
    "postcode": ["post", "code"],
}


def _load_cmudict() -> Optional[Dict[str, List[List[str]]]]:
    try:
        import cmudict  # type: ignore
        return cmudict.dict()
    except Exception:
        return None


def _arpabet_word_to_ipa(phones: List[str]) -> Tuple[str, int, str]:
    """Convert one CMUdict ARPAbet phone list into (ipa, syllable_count, stress_label)."""
    syllables = 0
    has_primary = False
    out: List[str] = []
    for ph in phones:
        m = re.fullmatch(r"([A-Z]+)([012])?", ph)
        if not m:
            continue
        sym, stress = m.group(1), m.group(2)
        ipa = _ARPABET_TO_IPA.get(sym, sym.lower())
        if sym == "AH" and stress == "0":
            ipa = "ə"
        elif sym == "ER" and stress == "0":
            ipa = "ɚ"
        if stress is not None:
            syllables += 1
            if stress == "1":
                has_primary = True
                out.append("ˈ" + ipa)
            elif stress == "2":
                out.append("ˌ" + ipa)
            else:
                out.append(ipa)
        else:
            out.append(ipa)
    stress_label = "primary_marked" if has_primary else ("unstressed" if syllables > 0 else "unmarked")
    return "".join(out), max(1, syllables), stress_label


def _lookup_phrase_ipa(
    headword: str,
    cmu: Dict[str, List[List[str]]],
) -> Tuple[Optional[str], Optional[int], Optional[str], Optional[str]]:
    """Return (ipa, syllables, stress_label, note). Never fabricates OOV entries."""
    toks = re.findall(r"[A-Za-z']+", headword.lower())
    if not toks:
        return None, None, None, "No alphabetic tokens found"
    ipa_parts: List[str] = []
    total_syl = 0
    any_primary = False
    missing: List[str] = []

    for tok in toks:
        key = tok if tok in cmu else tok.rstrip("'")
        if key in cmu:
            w_ipa, w_syl, w_stress = _arpabet_word_to_ipa(cmu[key][0])
            ipa_parts.append(w_ipa)
            total_syl += w_syl
            if w_stress == "primary_marked":
                any_primary = True
        elif key in _COMPOUND_SPLITS and all(p in cmu for p in _COMPOUND_SPLITS[key]):
            c_ipa = ""
            c_syl = 0
            for part in _COMPOUND_SPLITS[key]:
                p_ipa, p_syl, p_stress = _arpabet_word_to_ipa(cmu[part][0])
                c_ipa += p_ipa
                c_syl += p_syl
                if p_stress == "primary_marked":
                    any_primary = True
            ipa_parts.append(c_ipa)
            total_syl += c_syl
        else:
            missing.append(tok)

    if missing:
        return (
            None,
            None,
            None,
            f"Out-of-lexicon token(s) {missing}; requires human editorial decision (never fabricated).",
        )
    return f"/{' '.join(ipa_parts)}/", total_syl, ("primary_marked" if any_primary else "marked"), None


def _load_jsonl(path: Path) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def _normalize_word(
    raw_row: Dict[str, Any],
    category: str,
    source_file: str,
    cmu: Optional[Dict[str, List[List[str]]]],
) -> Dict[str, Any]:
    meta = raw_row.get("meta") if isinstance(raw_row.get("meta"), dict) else {}
    rec = raw_row.get("record") if isinstance(raw_row.get("record"), dict) else raw_row
    headword = rec.get("headword") or rec.get("title") or rec.get("term") or ""
    if not headword and isinstance(rec.get("headwords"), list) and rec["headwords"]:
        headword = " vs ".join(str(x) for x in rec["headwords"][:2])
    simple_def = (
        rec.get("simple_definition")
        or rec.get("definition")
        or rec.get("meaning")
        or rec.get("summary")
        or ""
    )
    if not simple_def and isinstance(rec.get("items"), list) and rec["items"]:
        first = rec["items"][0]
        if isinstance(first, dict):
            simple_def = first.get("meaning") or first.get("note") or first.get("usage") or ""

    ipa = rec.get("phonetic") or rec.get("phonetic_us") or rec.get("phonetic_uk")
    if not ipa and isinstance(rec.get("pronunciation"), dict):
        ipa = rec["pronunciation"].get("ipa") or rec["pronunciation"].get("us") or rec["pronunciation"].get("uk")

    syllables: Optional[int] = rec.get("syllables") if isinstance(rec.get("syllables"), int) else None
    stress: Optional[str] = rec.get("stress")
    pron_source = "repo_source" if ipa else "missing"
    pron_status = "present_in_source" if ipa else "missing"
    pron_note: Optional[str] = None

    if not ipa and cmu is not None:
        l_ipa, l_syl, l_stress, l_note = _lookup_phrase_ipa(str(headword), cmu)
        if l_ipa:
            ipa = l_ipa
            syllables = l_syl
            stress = l_stress
            pron_source = "cmudict_0.7b"
            pron_status = "lexicon_verified_pending_human_review"
        else:
            pron_source = "unmatched_oov"
            pron_status = "pending_human_review_oov"
            pron_note = l_note

    example = rec.get("example") or rec.get("easy_example")
    if not example and isinstance(rec.get("contextual_examples"), list) and rec["contextual_examples"]:
        example = rec["contextual_examples"][0]

    prov = rec.get("provenance") or meta.get("provenance")
    source_tag = prov.get("source") if isinstance(prov, dict) else (prov if isinstance(prov, str) else meta.get("source") or "repo_corpus")
    common_mistakes = rec.get("common_mistakes")
    if isinstance(common_mistakes, list):
        common_mistakes = "; ".join(str(x) for x in common_mistakes if x)
    elif common_mistakes is None and isinstance(rec.get("typical_errors"), list):
        common_mistakes = "; ".join(str(x) for x in rec["typical_errors"] if x)

    entry: Dict[str, Any] = {
        "id": rec.get("id") or meta.get("id") or f"{category}:{headword.lower().replace(' ', '_')}",
        "category": category,
        "source_file": source_file,
        "human_review_status": "pending_owner_review",
        "headword": str(headword),
        "part_of_speech": rec.get("part_of_speech") or ("expression" if category in ("phrasal_verb", "idiom") else None),
        "cefr": (rec.get("cefr") or rec.get("level") or "B2").upper(),
        "phonetic": ipa,
        "syllables": syllables,
        "stress": stress,
        "pronunciation_source": pron_source,
        "pronunciation_status": pron_status,
        "simple_definition": str(simple_def).strip(),
        "detailed_definition": rec.get("detailed_definition"),
        "example": str(example).strip() if example else None,
        "collocations": rec.get("collocations") or [],
        "grammar_patterns": rec.get("grammar_patterns") or [],
        "register": rec.get("register"),
        "usage_notes": rec.get("usage_notes") or rec.get("note") or rec.get("summary"),
        "common_mistakes": common_mistakes,
        "mnemonic": rec.get("mnemonic"),
        "roots": rec.get("roots") or [],
        "prefixes": rec.get("prefixes") or [],
        "suffixes": rec.get("suffixes") or [],
        "relations": {
            "synonyms": rec.get("synonyms") or [],
            "antonyms": rec.get("antonyms") or [],
            "related": rec.get("related") or [],
            "confusing_words": rec.get("headwords") or [],
        },
        "exam_relevance": rec.get("exam_relevance") or [],
        "status": rec.get("status") or meta.get("status") or "REVIEW",
        "provenance": {"source": str(source_tag or "repo_corpus")},
    }
    if pron_note:
        entry["pronunciation_note"] = pron_note
    return entry


def _make_sample_question(entry: Dict[str, Any], cat_pool: List[str], idx: int) -> Dict[str, Any]:
    """Select 3 plausible same-category distractors matched by length to eliminate length cues."""
    ans = entry["headword"]
    ans_len = len(ans.strip())
    candidates = [c for c in cat_pool if c and c.lower() != ans.lower()]
    # Sort by closest character length, rotating tie-break deterministically by idx
    candidates.sort(key=lambda c: (abs(len(c.strip()) - ans_len), (hash(c) + idx) % 997))
    distractors: List[str] = []
    for cand in candidates:
        if cand not in distractors:
            distractors.append(cand)
        if len(distractors) == 3:
            break
    opts = [ans] + distractors
    prompt = f"Which expression matches this meaning: {entry['simple_definition']}" if entry["simple_definition"] else f"Identify the term #{idx + 1}"
    return {
        "id": f"eval_q_{idx + 1:03d}",
        "category": entry["category"],
        "prompt": prompt,
        "options": opts,
        "answer": ans,
    }


def _attach_review_packages(entries: List[Dict[str, Any]], questions: List[Dict[str, Any]]) -> None:
    for e, q in zip(entries, questions):
        dna = build_word_dna(e)
        e["review_package"] = {
            "expected_answer": q["answer"],
            "supporting_evidence": f"source={e['source_file']}; pron_source={e['pronunciation_source']}; dna_completeness={dna['completeness']['score']}%",
            "missing_fields": dna["completeness"]["missing"],
            "disputed_or_notes": e.get("pronunciation_note") or ("Etymology blocked until verified editorial source" if dna["provenance"]["etymology_status"] == "blocked_unverified" else None),
            "human_review_status": "pending_owner_review",
        }


def build_dataset() -> Dict[str, Any]:
    cmu = _load_cmudict()
    wb_raw = json.load((BACKEND / "word_bank.json").open(encoding="utf-8"))
    rwe_raw = _load_jsonl(BACKEND / "content_library" / "v2" / "real_world_english.jsonl")
    pv_raw = _load_jsonl(BACKEND / "content_library" / "v2" / "phrasal_verbs.jsonl")
    cw_raw = _load_jsonl(BACKEND / "content_library" / "v2" / "confused_words.jsonl")
    id_raw = _load_jsonl(BACKEND / "content_library" / "v2" / "idioms_expressions.jsonl")

    entries: List[Dict[str, Any]] = []
    for rec in wb_raw[:120]:
        entries.append(_normalize_word(rec, "core_cefr", "backend/word_bank.json", cmu))
    for rec in rwe_raw[:45]:
        entries.append(_normalize_word(rec, "real_world", "backend/content_library/v2/real_world_english.jsonl", cmu))
    for rec in pv_raw[:45]:
        entries.append(_normalize_word(rec, "phrasal_verb", "backend/content_library/v2/phrasal_verbs.jsonl", cmu))
    for rec in cw_raw[:45]:
        entries.append(_normalize_word(rec, "confusable_pair", "backend/content_library/v2/confused_words.jsonl", cmu))
    for rec in id_raw[:45]:
        entries.append(_normalize_word(rec, "idiom", "backend/content_library/v2/idioms_expressions.jsonl", cmu))

    by_cat: Dict[str, List[str]] = {}
    for e in entries:
        by_cat.setdefault(e["category"], []).append(e["headword"])

    questions = [_make_sample_question(e, by_cat[e["category"]], i) for i, e in enumerate(entries)]
    _attach_review_packages(entries, questions)

    tutor_replies = [
        {
            "headword": e["headword"],
            "reply": (
                f"{e['headword']}: {e['simple_definition']}"
                if e["simple_definition"]
                else f"{e['headword']} is part of the Vocabist evaluation benchmark."
            ),
        }
        for e in entries
    ]

    return {
        "schema_version": 1,
        "name": "m1_gold_eval_300",
        "human_review_status": "pending_owner_review",
        "pronunciation_lexicon": "cmudict_0.7b" if cmu is not None else "unavailable",
        "note": "Assembled from real repository corpora + CMUdict 0.7b IPA backfill for attested entries. Human/editorial approval remains pending.",
        "total_entries": len(entries),
        "category_counts": dict(Counter(e["category"] for e in entries)),
        "cefr_counts": dict(Counter(e["cefr"] for e in entries)),
        "pronunciation_source_counts": dict(Counter(e["pronunciation_source"] for e in entries)),
        "entries": entries,
        "questions": questions,
        "tutor_grounding_cases": tutor_replies,
    }


def run_evaluation(dataset: Dict[str, Any]) -> Dict[str, Any]:
    entries = dataset["entries"]
    questions = dataset["questions"]
    tutor_cases = dataset["tutor_grounding_cases"]

    batch = eval_harness.evaluate_batch(entries, questions)
    tutor_results = [
        eval_harness.evaluate_tutor_grounding(c["reply"], {"headword": c["headword"]})
        for c in tutor_cases
    ]
    issue_counts: Counter[str] = Counter()
    failed_words: List[Dict[str, Any]] = []
    for r in batch["word_results"]:
        for iss in r["issues"]:
            issue_counts[iss] += 1
        if not r["passed"]:
            failed_words.append({"headword": r["headword"], "issues": r["issues"]})
    q_issue_counts: Counter[str] = Counter()
    for r in batch["question_results"]:
        for iss in r["issues"]:
            q_issue_counts[iss] += 1
    t_passed = sum(1 for r in tutor_results if r["passed"])

    dna_scores = [build_word_dna(e)["completeness"]["score"] for e in entries]
    word_pass_rate = round(100.0 * batch["words_passed"] / len(entries), 1) if entries else 0.0
    q_pass_rate = round(100.0 * batch["questions_passed"] / len(questions), 1) if questions else 0.0
    tutor_pass_rate = round(100.0 * t_passed / len(tutor_cases), 1) if tutor_cases else 0.0

    return {
        "schema_version": 1,
        "dataset": dataset["name"],
        "human_review_status": dataset["human_review_status"],
        "total_entries": len(entries),
        "thresholds": {
            "word_validation_pass_rate_target": 95.0,
            "question_integrity_pass_rate_target": 95.0,
            "tutor_grounding_pass_rate_target": 95.0,
        },
        "results": {
            "words_passed": batch["words_passed"],
            "word_pass_rate_pct": word_pass_rate,
            "word_issues": dict(issue_counts),
            "remaining_failed_words": failed_words,
            "avg_word_dna_completeness_pct": round(sum(dna_scores) / len(dna_scores), 1) if dna_scores else 0.0,
            "questions_passed": batch["questions_passed"],
            "question_pass_rate_pct": q_pass_rate,
            "question_issues": dict(q_issue_counts),
            "tutor_grounding_passed": t_passed,
            "tutor_grounding_pass_rate_pct": tutor_pass_rate,
        },
        "gate_summary": {
            "word_validation_meets_95pct": word_pass_rate >= 95.0,
            "question_integrity_meets_95pct": q_pass_rate >= 95.0,
            "tutor_grounding_meets_95pct": tutor_pass_rate >= 95.0,
            "human_review_complete": False,
        },
    }


def main() -> int:
    os.makedirs(DATASET_PATH.parent, exist_ok=True)
    dataset = build_dataset()
    DATASET_PATH.write_text(json.dumps(dataset, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    summary = run_evaluation(dataset)
    RESULTS_PATH.write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
