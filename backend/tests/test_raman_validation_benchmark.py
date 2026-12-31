"""Labeled validation benchmark for backend/raman.py validate_exercise().

Methodology:
- Deterministic, curated dataset of 27 labeled cases across 9 required categories
  (3 cases per category: mix of defective and valid controls), plus 10 polysemy cases
  (capital, current, novel, present, fair) added after historical video 2.
- For each case, checks:
  1. `expected_ok` (pass/reject decision)
  2. `expected_issue` (specific defect flag when defective, None when valid control)
  3. `expected_kind` (single-answer `mcq` vs converted `multi_select`)
  4. `expected_valid_indices` (when multi_select conversion is expected)
- Reports per-category pass counts and overall benchmark score without inventing
  generalisation claims beyond this labeled dataset.
"""

from __future__ import annotations

import os
import sys
from typing import Any, Dict, List

os.environ.setdefault("DB_BACKEND", "mongo")
os.environ.setdefault("VOCABIST_ALLOW_LEGACY_DB", "1")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import raman

BENCHMARK_CASES: List[Dict[str, Any]] = [
    # 1. Multiple grammatically correct MCQ options (ergative / ambitransitive verbs)
    {
        "id": "multi_valid_grow",
        "category": "multi_valid_sentences",
        "expected_ok": False,
        "expected_issue": "ambiguous_multiple_valid_answers",
        "expected_kind": "multi_select",
        "expected_indices": [0, 1],
        "exercise": {
            "kind": "mcq",
            "prompt": "Choose the correct sentence using 'grow':",
            "options": [
                "The farmer grows corn every summer.",
                "Corn grows faster when it gets enough sunlight.",
                "Corn growed very fast last summer.",
            ],
            "answer_index": 1,
            "explanation": "'Grow' works both transitively and intransitively.",
        },
    },
    {
        "id": "multi_valid_open",
        "category": "multi_valid_sentences",
        "expected_ok": False,
        "expected_issue": "ambiguous_multiple_valid_answers",
        "expected_kind": "multi_select",
        "expected_indices": [0, 1],
        "exercise": {
            "kind": "mcq",
            "prompt": "Which sentence is grammatically correct using 'open'?",
            "options": [
                "The clerk opens the bookshop every morning.",
                "The bookshop opens early on weekdays.",
                "The clerk will opens the bookshop tomorrow.",
            ],
            "answer_index": 0,
            "explanation": "'Open' is valid in both transitive and intransitive frames.",
        },
    },
    {
        "id": "single_valid_boil_control",
        "category": "multi_valid_sentences",
        "expected_ok": True,
        "expected_issue": None,
        "expected_kind": "mcq",
        "exercise": {
            "kind": "mcq",
            "prompt": "Choose the correct sentence using 'boil':",
            "options": [
                "Water boils at 100 degrees Celsius.",
                "She will boils the water soon.",
                "They boils water every morning.",
            ],
            "answer_index": 0,
            "explanation": "Only option A has correct modal and subject-verb agreement.",
        },
    },

    # 2. Synonyms with overlapping meanings
    {
        "id": "syn_overlap_happy",
        "category": "synonym_overlap",
        "expected_ok": False,
        "expected_issue": "ambiguous_synonym_overlap",
        "expected_kind": "multi_select",
        "expected_indices": [0, 1],
        "exercise": {
            "kind": "mcq",
            "prompt": "Pick the synonym for 'happy':",
            "options": ["joyful", "glad", "angry", "cold"],
            "answer_index": 0,
            "explanation": "'Joyful' and 'glad' both mean happy.",
        },
    },
    {
        "id": "syn_overlap_brief",
        "category": "synonym_overlap",
        "expected_ok": False,
        "expected_issue": "ambiguous_synonym_overlap",
        "expected_kind": "multi_select",
        "expected_indices": [0, 2],
        "exercise": {
            "kind": "mcq",
            "prompt": "Which word is closest in meaning to 'brief'?",
            "options": ["short", "lengthy", "concise", "noisy"],
            "answer_index": 0,
            "explanation": "Both 'short' and 'concise' are valid synonyms.",
        },
    },
    {
        "id": "syn_clean_control",
        "category": "synonym_overlap",
        "expected_ok": True,
        "expected_issue": None,
        "expected_kind": "mcq",
        "exercise": {
            "kind": "mcq",
            "prompt": "Pick the synonym for 'brief':",
            "options": ["concise", "noisy", "heavy", "ancient"],
            "answer_index": 0,
            "explanation": "'Concise' means brief and clear.",
        },
    },

    # 3. Context-dependent vocabulary (confusion pairs)
    {
        "id": "context_affect_effect",
        "category": "context_dependent",
        "expected_ok": True,
        "expected_issue": None,
        "expected_kind": "mcq",
        "exercise": raman.CLASSIC_CONFUSION_PAIRS["affect vs effect"]["exercise"],
    },
    {
        "id": "context_elicit_illicit",
        "category": "context_dependent",
        "expected_ok": True,
        "expected_issue": None,
        "expected_kind": "mcq",
        "exercise": raman.CLASSIC_CONFUSION_PAIRS["elicit vs illicit"]["exercise"],
    },
    {
        "id": "context_imply_infer",
        "category": "context_dependent",
        "expected_ok": True,
        "expected_issue": None,
        "expected_kind": "mcq",
        "exercise": raman.CLASSIC_CONFUSION_PAIRS["imply vs infer"]["exercise"],
    },

    # 4. Valid alternative fill-in-the-blank answers
    {
        "id": "blank_alt_motion",
        "category": "fill_in_blank_alternatives",
        "expected_ok": False,
        "expected_issue": "ambiguous_fill_blank_alternatives",
        "expected_kind": "multi_select",
        "expected_indices": [0, 1, 2],
        "exercise": {
            "kind": "mcq",
            "prompt": "Fill in the blank: 'She ____ to the station.'",
            "options": ["went", "walked", "ran", "table"],
            "answer_index": 0,
            "explanation": "Multiple motion verbs fit this sentence naturally.",
        },
    },
    {
        "id": "blank_alt_speech",
        "category": "fill_in_blank_alternatives",
        "expected_ok": False,
        "expected_issue": "ambiguous_fill_blank_alternatives",
        "expected_kind": "multi_select",
        "expected_indices": [0, 1],
        "exercise": {
            "kind": "mcq",
            "prompt": "Choose the word: 'He ____ that the plan was ready.'",
            "options": ["said", "stated", "banana", "blue"],
            "answer_index": 0,
            "explanation": "Both reporting verbs fit grammatically.",
        },
    },
    {
        "id": "blank_clean_control",
        "category": "fill_in_blank_alternatives",
        "expected_ok": True,
        "expected_issue": None,
        "expected_kind": "mcq",
        "exercise": {
            "kind": "mcq",
            "prompt": "Choose the word: 'She ____ the broken bike yesterday.'",
            "options": ["repaired", "sang", "slept", "laughed"],
            "answer_index": 0,
            "explanation": "Only 'repaired' fits semantically with 'broken bike'.",
        },
    },

    # 5. Incorrect answer keys
    {
        "id": "bad_key_oob",
        "category": "incorrect_answer_key",
        "expected_ok": False,
        "expected_issue": "invalid_answer_index",
        "expected_kind": "mcq",
        "exercise": {
            "kind": "mcq",
            "prompt": "Pick the synonym for 'brave':",
            "options": ["bold", "timid", "cold"],
            "answer_index": 5,
            "explanation": "'Bold' means brave.",
        },
    },
    {
        "id": "bad_key_bool",
        "category": "incorrect_answer_key",
        "expected_ok": False,
        "expected_issue": "invalid_answer_index",
        "expected_kind": "mcq",
        "exercise": {
            "kind": "mcq",
            "prompt": "Pick the synonym for 'brave':",
            "options": ["bold", "timid"],
            "answer_index": True,
            "explanation": "'Bold' means brave.",
        },
    },
    {
        "id": "bad_key_multi_empty",
        "category": "incorrect_answer_key",
        "expected_ok": False,
        "expected_issue": "invalid_answer_indices",
        "expected_kind": "multi_select",
        "exercise": {
            "kind": "multi_select",
            "prompt": "Select all correct sentences:",
            "options": ["The farmer grows corn.", "Corn grows quickly."],
            "answer_indices": [],
            "explanation": "Both are valid.",
        },
    },

    # 6. Incorrect / contradictory explanations
    {
        "id": "exp_contradicts_key",
        "category": "incorrect_explanation",
        "expected_ok": False,
        "expected_issue": "explanation_contradicts_answer_key",
        "expected_kind": "mcq",
        "exercise": {
            "kind": "mcq",
            "prompt": "Choose the word: 'Her question tried to ____ an answer.'",
            "options": ["illicit", "elicit", "explicit"],
            "answer_index": 1,
            "explanation": "'illicit' is correct because it means to draw out.",
        },
    },
    {
        "id": "exp_missing",
        "category": "incorrect_explanation",
        "expected_ok": False,
        "expected_issue": "missing_explanation",
        "expected_kind": "mcq",
        "exercise": {
            "kind": "mcq",
            "prompt": "Pick the synonym for 'honest':",
            "options": ["sincere", "cruel", "noisy"],
            "answer_index": 0,
            "explanation": "",
        },
    },
    {
        "id": "exp_consistent_control",
        "category": "incorrect_explanation",
        "expected_ok": True,
        "expected_issue": None,
        "expected_kind": "mcq",
        "exercise": {
            "kind": "mcq",
            "prompt": "Pick the word: 'Her question tried to ____ an answer.'",
            "options": ["illicit", "elicit", "explicit"],
            "answer_index": 1,
            "explanation": "'elicit' is the correct answer; 'illicit' is wrong because it means illegal.",
        },
    },

    # 7. CEFR level mismatches
    {
        "id": "cefr_a1_vs_c2",
        "category": "cefr_mismatch",
        "expected_ok": False,
        "expected_issue": "cefr_level_mismatch",
        "expected_kind": "mcq",
        "exercise": {
            "kind": "mcq",
            "prompt": "Pick the synonym for 'perspicacious':",
            "options": ["sharp", "loud", "wet"],
            "answer_index": 0,
            "cefr": "C2",
            "learner_cefr": "A1",
            "explanation": "'Sharp' matches insightful judgment.",
        },
    },
    {
        "id": "cefr_b1_vs_c2",
        "category": "cefr_mismatch",
        "expected_ok": False,
        "expected_issue": "cefr_level_mismatch",
        "expected_kind": "mcq",
        "exercise": {
            "kind": "mcq",
            "prompt": "Pick the synonym for 'obfuscate':",
            "options": ["confuse", "brighten", "eat"],
            "answer_index": 0,
            "cefr": "C2",
            "learner_cefr": "B1",
            "explanation": "'Obfuscate' means to make unclear.",
        },
    },
    {
        "id": "cefr_adjacent_ok",
        "category": "cefr_mismatch",
        "expected_ok": True,
        "expected_issue": None,
        "expected_kind": "mcq",
        "exercise": {
            "kind": "mcq",
            "prompt": "Pick the synonym for 'navigate':",
            "options": ["steer", "sleep", "melt"],
            "answer_index": 0,
            "cefr": "B2",
            "learner_cefr": "B1",
            "explanation": "'Steer' matches guiding a course.",
        },
    },

    # 8. Inflected words
    {
        "id": "inflect_study_valid",
        "category": "inflected_words",
        "expected_ok": False,
        "expected_issue": "ambiguous_multiple_valid_answers",
        "expected_kind": "multi_select",
        "expected_indices": [0, 1],
        "exercise": {
            "kind": "mcq",
            "prompt": "Choose the correct sentence using 'study':",
            "options": [
                "She studies vocabulary every morning before work.",
                "They studied hard for the final exam.",
                "She did studied all evening yesterday.",
            ],
            "answer_index": 0,
            "explanation": "Both A and B use 'study' grammatically.",
        },
    },
    {
        "id": "inflect_good_irregular",
        "category": "inflected_words",
        "expected_ok": False,
        "expected_issue": "ambiguous_multiple_valid_answers",
        "expected_kind": "multi_select",
        "expected_indices": [0, 1],
        "exercise": {
            "kind": "mcq",
            "prompt": "Choose the correct sentence using 'good':",
            "options": [
                "Her recall is better after regular practice.",
                "That is the best explanation in the chapter.",
                "This method is gooder than the old one.",
            ],
            "answer_index": 0,
            "explanation": "'Better' and 'best' are the valid irregular forms of 'good'.",
        },
    },
    {
        "id": "inflect_navigate_single_valid",
        "category": "inflected_words",
        "expected_ok": True,
        "expected_issue": None,
        "expected_kind": "mcq",
        "exercise": {
            "kind": "mcq",
            "prompt": "Choose the correct sentence using 'navigate':",
            "options": [
                "The crew navigated safely through thick fog.",
                "The crew will navigates safely through fog.",
                "The crew did navigated safely last night.",
            ],
            "answer_index": 0,
            "explanation": "Only A uses the past tense correctly without an auxiliary clash.",
        },
    },

    # 9. Ambiguous distractors (exact & near-duplicate)
    {
        "id": "distractor_exact_dup",
        "category": "ambiguous_distractors",
        "expected_ok": False,
        "expected_issue": "duplicate_options",
        "expected_kind": "mcq",
        "exercise": {
            "kind": "mcq",
            "prompt": "Pick the synonym for 'calm':",
            "options": ["peaceful", "Peaceful!", "loud"],
            "answer_index": 0,
            "explanation": "'Peaceful' means calm.",
        },
    },
    {
        "id": "distractor_near_dup_plural",
        "category": "ambiguous_distractors",
        "expected_ok": False,
        "expected_issue": "ambiguous_distractor_near_duplicate",
        "expected_kind": "mcq",
        "exercise": {
            "kind": "mcq",
            "prompt": "Pick the synonym for 'problem':",
            "options": ["issue", "issues", "victory"],
            "answer_index": 0,
            "explanation": "'Issue' means problem.",
        },
    },
    {
        "id": "distractor_clean_control",
        "category": "ambiguous_distractors",
        "expected_ok": True,
        "expected_issue": None,
        "expected_kind": "mcq",
        "exercise": {
            "kind": "mcq",
            "prompt": "Pick the synonym for 'problem':",
            "options": ["dilemma", "meadow", "lantern"],
            "answer_index": 0,
            "explanation": "'Dilemma' describes a difficult problem or choice.",
        },
    },
    # 10. Polysemous words: the meaning asked about must be identified by a sentence
    {
        "id": "polysemy_capital_no_context",
        "category": "polysemous_meaning",
        "expected_ok": False,
        "expected_issue": "polysemous_word_without_context",
        "expected_kind": "mcq",
        "exercise": {
            "kind": "mcq",
            "prompt": "What does 'capital' mean?",
            "options": ["money used to start or grow a business", "a fast river", "a loud noise", "a small dog"],
            "answer_index": 0,
            "explanation": "Capital is money used to start or grow a business.",
        },
    },
    {
        "id": "polysemy_capital_in_context_valid",
        "category": "polysemous_meaning",
        "expected_ok": True,
        "expected_issue": None,
        "expected_kind": "mcq",
        "exercise": {
            "kind": "mcq",
            "prompt": "What does 'capital' mean in this sentence? “The company raised enough capital to open two new stores.”",
            "options": ["money used to start or grow a business", "the city where a government is based",
                        "an uppercase letter", "a large building"],
            "answer_index": 0,
            "explanation": "Here capital means money for the business: the company raised it to open stores.",
        },
    },
    {
        "id": "polysemy_capital_two_meanings_without_context",
        "category": "polysemous_meaning",
        "expected_ok": False,
        "expected_issue": "ambiguous_polysemous_meaning",
        "expected_kind": "multi_select",
        "expected_indices": [0, 1],
        "exercise": {
            "kind": "mcq",
            "prompt": "What does 'capital' mean?",
            "options": ["money used to start or grow a business", "the city where a country's government is based",
                        "a loud noise", "a small dog"],
            "answer_index": 0,
            "explanation": "Capital is money used in business.",
        },
    },
    {
        "id": "polysemy_current_context_contradicts_key",
        "category": "polysemous_meaning",
        "expected_ok": False,
        "expected_issue": "context_contradicts_answer_key",
        "expected_kind": "mcq",
        "exercise": {
            "kind": "mcq",
            "prompt": "What does 'current' mean in this sentence? “The current was too strong for the swimmers in the river.”",
            "options": ["happening or existing now", "a steady flow of water in one direction", "a kind of fruit", "a tool"],
            "answer_index": 0,
            "explanation": "Current means happening now.",
        },
    },
    {
        "id": "polysemy_current_in_context_valid",
        "category": "polysemous_meaning",
        "expected_ok": True,
        "expected_issue": None,
        "expected_kind": "mcq",
        "exercise": {
            "kind": "mcq",
            "prompt": "What does 'current' mean in this sentence? “The current was too strong for the swimmers in the river.”",
            "options": ["happening or existing now", "a steady flow of water in one direction", "a kind of fruit", "a tool"],
            "answer_index": 1,
            "explanation": "Here current is the moving water of the river.",
        },
    },
    {
        "id": "polysemy_novel_explanation_mismatch",
        "category": "polysemous_meaning",
        "expected_ok": False,
        "expected_issue": "explanation_sense_mismatch",
        "expected_kind": "mcq",
        "exercise": {
            "kind": "mcq",
            "prompt": "What does 'novel' mean in this sentence? “She has just published her first novel.”",
            "options": ["a long written story about imaginary people", "a kitchen tool", "a type of tree", "a quick meal"],
            "answer_index": 0,
            "explanation": "Novel means new, unusual and original.",
        },
    },
    {
        "id": "polysemy_novel_adjective_valid",
        "category": "polysemous_meaning",
        "expected_ok": True,
        "expected_issue": None,
        "expected_kind": "mcq",
        "exercise": {
            "kind": "mcq",
            "prompt": "What does 'novel' mean in this sentence? “The team found a novel solution to the traffic problem.”",
            "options": ["new and unusual", "a long written story", "very old", "dangerous"],
            "answer_index": 0,
            "explanation": "Here novel describes the solution: it is new and unusual.",
        },
    },
    {
        "id": "polysemy_present_gift_valid",
        "category": "polysemous_meaning",
        "expected_ok": True,
        "expected_issue": None,
        "expected_kind": "mcq",
        "exercise": {
            "kind": "mcq",
            "prompt": "What does 'present' mean in this sentence? “He wrapped her birthday present in blue paper.”",
            "options": ["a gift for a special occasion", "the time happening now", "a large animal", "a kind of weather"],
            "answer_index": 0,
            "explanation": "Here present is a birthday gift.",
        },
    },
    {
        "id": "polysemy_present_ambiguous_context",
        "category": "polysemous_meaning",
        "expected_ok": False,
        "expected_issue": "ambiguous_polysemous_context",
        "expected_kind": "multi_select",
        "expected_indices": [0, 1],
        "exercise": {
            "kind": "mcq",
            "prompt": "What does 'present' mean in this sentence? “I could not stop thinking about the present.”",
            "options": ["a gift for a special occasion", "the period of time happening now", "a loud noise", "a garden tool"],
            "answer_index": 0,
            "explanation": "A present can be a gift.",
        },
    },
    {
        "id": "polysemy_fair_in_context_valid",
        "category": "polysemous_meaning",
        "expected_ok": True,
        "expected_issue": None,
        "expected_kind": "mcq",
        "exercise": {
            "kind": "mcq",
            "prompt": "What does 'fair' mean in this sentence? “The referee made a fair decision, and everyone accepted it.”",
            "options": ["treating people equally and reasonably", "an outdoor event with rides and games",
                        "light in colour", "very fast"],
            "answer_index": 0,
            "explanation": "Here fair describes the decision: it treated both teams equally.",
        },
    },
]


def run_benchmark() -> Dict[str, Any]:
    by_cat: Dict[str, Dict[str, int]] = {}
    failures: List[str] = []
    for case in BENCHMARK_CASES:
        cat = case["category"]
        by_cat.setdefault(cat, {"passed": 0, "total": 0})
        by_cat[cat]["total"] += 1
        res = raman.validate_exercise(case["exercise"])
        ok_match = res["ok"] is case["expected_ok"]
        issue_match = (
            case["expected_issue"] is None
            or case["expected_issue"] in res["issues"]
        )
        kind_match = res["recommended_kind"] == case["expected_kind"]
        idx_match = (
            "expected_indices" not in case
            or res["sanitized_exercise"].get("answer_indices") == case["expected_indices"]
        )
        if ok_match and issue_match and kind_match and idx_match:
            by_cat[cat]["passed"] += 1
        else:
            failures.append(
                f"{case['id']}: ok={res['ok']} (exp {case['expected_ok']}), "
                f"issues={res['issues']} (exp {case['expected_issue']}), "
                f"kind={res['recommended_kind']} (exp {case['expected_kind']}), "
                f"indices={res['sanitized_exercise'].get('answer_indices')} (exp {case.get('expected_indices')})"
            )
    total = len(BENCHMARK_CASES)
    passed = sum(v["passed"] for v in by_cat.values())
    return {"passed": passed, "total": total, "by_category": by_cat, "failures": failures}


def test_raman_validation_benchmark():
    report = run_benchmark()
    assert not report["failures"], "\n".join(report["failures"])
    assert report["passed"] == report["total"] == 37


if __name__ == "__main__":
    out = run_benchmark()
    for cat, stats in out["by_category"].items():
        print(f"{cat}: {stats['passed']}/{stats['total']}")
    print(f"TOTAL: {out['passed']}/{out['total']}")
    if out["failures"]:
        print("FAILURES:")
        for f in out["failures"]:
            print(" -", f)
        sys.exit(1)
