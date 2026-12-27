"""Build and run the M1.0 300-word AI & Content Quality Evaluation Benchmark.

Assembles 300 real repository records across A1-C2 vocabulary, phrasal verbs,
confusable word pairs, idioms/expressions, and exam-relevant words from:
  - backend/word_bank.json
  - backend/content_library/v2/real_world_english.jsonl
  - backend/content_library/v2/phrasal_verbs.jsonl
  - backend/content_library/v2/confused_words.jsonl
  - backend/content_library/v2/idioms_expressions.jsonl

Marks every record honestly with human_review_status="pending_owner_review" —
never fabricates human approval or third-party dictionary verification.
"""
from __future__ import annotations

import json
import os
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

from ai import eval_harness  # noqa: E402
from word_dna import build_word_dna  # noqa: E402

DATASET_PATH = BACKEND / "benchmarks" / "m1_gold_eval_300.json"
RESULTS_PATH = BACKEND / "benchmarks" / "m1_gold_eval_300_results.json"


def _load_jsonl(path: Path) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def _normalize_word(raw_row: Dict[str, Any], category: str, source_file: str) -> Dict[str, Any]:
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
    return {
        "id": rec.get("id") or meta.get("id") or f"{category}:{headword.lower().replace(' ', '_')}",
        "category": category,
        "source_file": source_file,
        "human_review_status": "pending_owner_review",
        "headword": str(headword),
        "part_of_speech": rec.get("part_of_speech") or ("expression" if category in ("phrasal_verb", "idiom") else None),
        "cefr": (rec.get("cefr") or rec.get("level") or "B2").upper(),
        "phonetic": ipa,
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


def _make_sample_question(entry: Dict[str, Any], pool: List[str], idx: int) -> Dict[str, Any]:
    ans = entry["headword"]
    distractors: List[str] = []
    step = max(1, len(pool) // 7)
    cur = (idx * 3 + 1) % len(pool)
    while len(distractors) < 3:
        cand = pool[cur]
        if cand and cand.lower() != ans.lower() and cand not in distractors:
            distractors.append(cand)
        cur = (cur + step) % len(pool)
    opts = [ans] + distractors
    prompt = f"Which word matches this meaning: {entry['simple_definition']}" if entry["simple_definition"] else f"Identify the term #{idx + 1}"
    return {
        "id": f"eval_q_{idx + 1:03d}",
        "prompt": prompt,
        "options": opts,
        "answer": ans,
    }


def build_dataset() -> Dict[str, Any]:
    wb_raw = json.load((BACKEND / "word_bank.json").open(encoding="utf-8"))
    rwe_raw = _load_jsonl(BACKEND / "content_library" / "v2" / "real_world_english.jsonl")
    pv_raw = _load_jsonl(BACKEND / "content_library" / "v2" / "phrasal_verbs.jsonl")
    cw_raw = _load_jsonl(BACKEND / "content_library" / "v2" / "confused_words.jsonl")
    id_raw = _load_jsonl(BACKEND / "content_library" / "v2" / "idioms_expressions.jsonl")

    entries: List[Dict[str, Any]] = []
    # Balanced 300-entry target:
    # 120 core A1-C2 (word_bank), 45 real-world, 45 phrasal verbs, 45 confusable pairs, 45 idioms
    for rec in wb_raw[:120]:
        entries.append(_normalize_word(rec, "core_cefr", "backend/word_bank.json"))
    for rec in rwe_raw[:45]:
        entries.append(_normalize_word(rec, "real_world", "backend/content_library/v2/real_world_english.jsonl"))
    for rec in pv_raw[:45]:
        entries.append(_normalize_word(rec, "phrasal_verb", "backend/content_library/v2/phrasal_verbs.jsonl"))
    for rec in cw_raw[:45]:
        entries.append(_normalize_word(rec, "confusable_pair", "backend/content_library/v2/confused_words.jsonl"))
    for rec in id_raw[:45]:
        entries.append(_normalize_word(rec, "idiom", "backend/content_library/v2/idioms_expressions.jsonl"))

    pool = [e["headword"] for e in entries if e["headword"]]
    questions = [_make_sample_question(e, pool, i) for i, e in enumerate(entries)]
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

    dataset = {
        "schema_version": 1,
        "name": "m1_gold_eval_300",
        "human_review_status": "pending_owner_review",
        "note": "Assembled from real repository corpora. Requires human/editorial review before claiming gold-standard approval.",
        "total_entries": len(entries),
        "category_counts": dict(Counter(e["category"] for e in entries)),
        "cefr_counts": dict(Counter(e["cefr"] for e in entries)),
        "entries": entries,
        "questions": questions,
        "tutor_grounding_cases": tutor_replies,
    }
    return dataset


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
    for r in batch["word_results"]:
        for iss in r["issues"]:
            issue_counts[iss] += 1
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
