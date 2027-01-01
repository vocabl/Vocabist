"""Learning accuracy benchmark (labelled, deterministic, no AI, no database).

History: 27 validator cases (9 categories x 3), then 10 polysemy cases after historical video 2
(37). This version keeps all 37 unchanged and adds cases and three more evaluators, and reports
every group separately with its own scoring criterion:

  group                      evaluator                          a case passes when
  -------------------------  ---------------------------------  -----------------------------------------
  polysemous_contextual      raman.validate_exercise            ok / issue / kind / indices all as labelled
                             + polysemy.disambiguate (held-out   sense = label (or, when the label is null,
                               sentences, 3 splits)               no confident single sense); gate: no
                                                                  confidently wrong sense, accuracy >= 0.75
  single_answer_mcq          raman.validate_exercise            as above
  multiple_answer            validate_exercise + validate_       as above; answers: correct only when the
                             exercise_answer                      picked set equals the key set
  fill_in_blank_alternatives raman.validate_exercise            as above
  sentence_correctness       sentence_feedback (word page) and  verdict type and corrected sentence as
                             raman.evaluate_sentence_           labelled, and both surfaces agree
                             deterministic (Sentence Coach)
  answer_key_correctness     validate_exercise +                validator as above; scorer: correct flag
                             practice_engine.score_answer        as labelled (e.g. develop vs developer)
  cefr_appropriateness       raman.validate_exercise            as above
  explanation_accuracy       raman.validate_exercise            as above
  inflected_words            raman.validate_exercise            as above

Run: python tests/test_raman_validation_benchmark.py [--json out.json] [--markdown out.md]
The numbers describe this labelled dataset only; they are not a claim about other content.
"""

from __future__ import annotations

import json
import os
import sys
from typing import Any, Dict, List

os.environ.setdefault("DB_BACKEND", "mongo")
os.environ.setdefault("VOCABIST_ALLOW_LEGACY_DB", "1")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import polysemy  # noqa: E402
import raman  # noqa: E402
import sentence_feedback as sf  # noqa: E402
from practice_engine import build_question, score_answer  # noqa: E402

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



# Report group for each original category (the 37 original cases are unchanged).
CATEGORY_GROUP = {
    "multi_valid_sentences": "multiple_answer",
    "synonym_overlap": "single_answer_mcq",
    "context_dependent": "polysemous_contextual",
    "fill_in_blank_alternatives": "fill_in_blank_alternatives",
    "incorrect_answer_key": "answer_key_correctness",
    "incorrect_explanation": "explanation_accuracy",
    "cefr_mismatch": "cefr_appropriateness",
    "inflected_words": "inflected_words",
    "ambiguous_distractors": "single_answer_mcq",
    "polysemous_meaning": "polysemous_contextual",
}
CASE_GROUP = {"polysemy_novel_explanation_mismatch": "explanation_accuracy"}


def _mcq(prompt, options, answer_index, explanation, **extra):
    return {"kind": "mcq", "prompt": prompt, "options": options, "answer_index": answer_index,
            "explanation": explanation, **extra}


def _case(cid, group, ok, issue, kind, exercise, indices=None):
    c = {"id": cid, "category": group, "group": group, "expected_ok": ok, "expected_issue": issue,
         "expected_kind": kind, "exercise": exercise}
    if indices is not None:
        c["expected_indices"] = indices
    return c


ADDED_EXERCISE_CASES: List[Dict[str, Any]] = [
    # --- polysemous / contextual (the 20 words of the follow-up; valid, defective and ambiguous)
    _case("poly_bank_river_valid", "polysemous_contextual", True, None, "mcq", _mcq(
        "What does 'bank' mean in this sentence? “We had a picnic on the bank of the river.”",
        ["the land along the side of a river", "an organisation that keeps and lends money", "a loud noise", "a cold drink"],
        0, "Here bank is the grassy land beside the river.")),
    _case("poly_bank_key_contradicts", "polysemous_contextual", False, "context_contradicts_answer_key", "mcq", _mcq(
        "What does 'bank' mean in this sentence? “She opened an account at the bank.”",
        ["the land along the side of a river", "an organisation that keeps and lends money", "a loud noise", "a cold drink"],
        0, "Bank is the land beside a river.")),
    _case("poly_light_weight_valid", "polysemous_contextual", True, None, "mcq", _mcq(
        "What does 'light' mean in this sentence? “This bag is very light, so I can carry it easily.”",
        ["not heavy; easy to lift or carry", "the brightness from the sun or a lamp", "a wild animal", "a kind of soup"],
        0, "Here light describes the bag: it is not heavy.")),
    _case("poly_light_no_context_two_meanings", "polysemous_contextual", False, "ambiguous_polysemous_meaning",
          "multi_select", _mcq("What does 'light' mean?",
                               ["not heavy; easy to lift or carry", "the brightness from the sun or a lamp",
                                "a wild animal", "a kind of soup"], 0, "Light can mean not heavy."), [0, 1]),
    _case("poly_right_direction_valid", "polysemous_contextual", True, None, "mcq", _mcq(
        "What does 'right' mean in this sentence? “Turn right at the next corner.”",
        ["the side opposite to left", "correct or true", "a green vegetable", "a small boat"],
        0, "Here right is a direction, the opposite of left.")),
    _case("poly_right_entitlement_key_wrong", "polysemous_contextual", False, "context_contradicts_answer_key", "mcq", _mcq(
        "What does 'right' mean in this sentence? “Every citizen has the right to vote.”",
        ["correct or true", "something you are morally or legally allowed to have or do", "a green vegetable", "a small boat"],
        0, "Right means correct.")),
    _case("poly_spring_season_valid", "polysemous_contextual", True, None, "mcq", _mcq(
        "What does 'spring' mean in this sentence? “The flowers bloom in spring.”",
        ["the season after winter and before summer", "a piece of curved metal that goes back to its shape",
         "a fast train", "a kind of bread"], 0, "Here spring is the season when flowers bloom.")),
    _case("poly_mean_unkind_valid", "polysemous_contextual", True, None, "mcq", _mcq(
        "What does 'mean' mean in this sentence? “Why are you so mean to your little brother?”",
        ["unkind or cruel to other people", "the average of a set of numbers", "a tall building", "a sweet fruit"],
        0, "Here mean describes unkind behaviour towards the brother.")),
    _case("poly_issue_edition_valid", "polysemous_contextual", True, None, "mcq", _mcq(
        "What does 'issue' mean in this sentence? “The latest issue of the magazine comes out on Friday.”",
        ["one edition of a magazine or newspaper", "a subject or problem that people are worried about",
         "a kind of fish", "a farm tool"], 0, "Here issue is one edition of the magazine.")),
    _case("poly_scale_weigh_valid", "polysemous_contextual", True, None, "mcq", _mcq(
        "What does 'scale' mean in this sentence? “She stepped on the bathroom scale to check her weight.”",
        ["a machine for weighing people or things", "the size or level of something", "a musical instrument", "a river boat"],
        0, "Here scale is the machine for weighing.")),
    _case("poly_match_fire_valid", "polysemous_contextual", True, None, "mcq", _mcq(
        "What does 'match' mean in this sentence? “He struck a match to light the candle.”",
        ["a small stick that produces a flame when you rub it", "a sports game between two teams",
         "a cold drink", "a winter coat"], 0, "Here a match is the small stick that makes a flame.")),
    _case("poly_charge_explanation_mismatch", "explanation_accuracy", False, "explanation_sense_mismatch", "mcq", _mcq(
        "What does 'charge' mean in this sentence? “Delivery is free of charge for orders over 50 euros.”",
        ["the amount of money you pay for something", "a large bird", "a kind of shoe", "a summer holiday"],
        0, "A charge is a formal statement that someone has committed a crime.")),
    _case("poly_fine_penalty_valid", "polysemous_contextual", True, None, "mcq", _mcq(
        "What does 'fine' mean in this sentence? “She had to pay a parking fine of 40 euros.”",
        ["money that you pay as a punishment", "good, healthy or acceptable", "a quiet song", "a long road"],
        0, "Here a fine is money paid as a punishment for parking wrongly.")),
    _case("poly_object_oppose_valid", "polysemous_contextual", True, None, "mcq", _mcq(
        "What does 'object' mean in this sentence? “Many residents objected to the new road.”",
        ["to say that you do not agree with or do not like something", "a thing that you can see or touch",
         "to sing loudly", "to cook slowly"], 0, "Here to object is to say you do not agree with the plan.")),
    _case("poly_subject_topic_valid", "polysemous_contextual", True, None, "mcq", _mcq(
        "What does 'subject' mean in this sentence? “Let's change the subject; this is boring.”",
        ["the thing that people are talking or writing about", "an area of knowledge that you study at school",
         "a large animal", "a kind of weather"], 0, "Here the subject is what people are talking about.")),
    _case("poly_record_best_valid", "polysemous_contextual", True, None, "mcq", _mcq(
        "What does 'record' mean in this sentence? “She broke the world record for the 100 metres.”",
        ["the best or fastest result that anyone has achieved", "written information that is kept about something",
         "a kitchen tool", "a garden plant"], 0, "Here the record is the fastest result ever achieved.")),
    _case("poly_address_speech_valid", "polysemous_contextual", True, None, "mcq", _mcq(
        "What does 'address' mean in this sentence? “The president gave an address to the nation.”",
        ["a formal speech to a group of people", "the details of where someone lives", "a kind of fruit", "a river boat"],
        0, "Here an address is the president's formal speech.")),
    _case("poly_run_manage_valid", "polysemous_contextual", True, None, "mcq", _mcq(
        "What does 'run' mean in this sentence? “She runs a small bakery in the town centre.”",
        ["to be in charge of a business or organisation", "to move fast on your legs", "to sleep deeply", "to cook rice"],
        0, "Here to run a bakery is to be in charge of it.")),
    _case("poly_run_move_distractor_other_sense_ok", "polysemous_contextual", True, None, "mcq", _mcq(
        "What does 'run' mean in this sentence? “She ran to catch the bus.”",
        ["to move fast on your legs", "to be in charge of a business or organisation", "to sleep deeply", "to cook rice"],
        0, "Here she moved fast on her legs to catch the bus.")),
    _case("poly_current_ambiguous_accepts_both", "polysemous_contextual", False, "ambiguous_polysemous_context",
          "multi_select", _mcq("What does 'current' mean in this sentence? “The current is strong today.”",
                               ["a steady flow of water or air in one direction", "a flow of electricity",
                                "a small dog", "a long road"], 0, "A current is a flow of water."), [0, 1]),
    # --- single-answer MCQs
    _case("single_clean_definition", "single_answer_mcq", True, None, "mcq", _mcq(
        "Which word means 'to become less strong'?", ["abate", "gather", "borrow", "whisper"],
        0, "'Abate' means to become less strong.")),
    _case("single_duplicate_case_insensitive", "single_answer_mcq", False, "duplicate_options", "mcq", _mcq(
        "Which word means 'very happy'?", ["Elated", "elated", "tired", "angry"], 0, "'Elated' means very happy.")),
    _case("single_near_dup_synonym", "single_answer_mcq", False, "ambiguous_distractor_near_duplicate", "mcq", _mcq(
        "Which word is closest in meaning to 'quick'?", ["rapid", "rapids", "slow", "heavy"], 0,
        "'Rapid' is closest in meaning to quick.")),
    # --- multiple-answer exercises
    _case("multi_select_valid_control", "multiple_answer", True, None, "multi_select", {
        "kind": "multi_select", "prompt": "Select all the sentences that use 'grow' correctly.",
        "options": ["The farmer grows corn.", "Corn grows fast.", "Corn growed fast."], "answer_indices": [0, 1],
        "explanation": "'Grow' can be transitive and intransitive; 'growed' is not a word."}, [0, 1]),
    _case("multi_select_out_of_range", "multiple_answer", False, "invalid_answer_indices", "multi_select", {
        "kind": "multi_select", "prompt": "Select all correct sentences.", "options": ["A.", "B."],
        "answer_indices": [5], "explanation": "None."}),
    # --- fill-in-the-blank
    _case("blank_alt_saw", "fill_in_blank_alternatives", False, "ambiguous_fill_blank_alternatives", "multi_select",
          _mcq("Fill in the blank: I ____ a bird in the garden.", ["saw", "spotted", "ate", "drove"], 0,
               "'Saw' fits."), [0, 1]),
    # --- CEFR
    _case("cefr_a2_vs_c1", "cefr_appropriateness", False, "cefr_level_mismatch", "mcq", _mcq(
        "Which word means 'to make something less severe'?", ["mitigate", "gather", "borrow", "whisper"], 0,
        "'Mitigate' means to make less severe.", cefr="C1", learner_cefr="A2")),
    # --- inflected words
    _case("inflect_run_irregular", "inflected_words", False, "ambiguous_multiple_valid_answers", "multi_select", _mcq(
        "Choose the correct sentence using 'run':", ["She ran to the shop yesterday.", "He runs every morning.",
                                                      "They runned to school."], 0,
        "'Ran' is the past of run."), [0, 1]),
]

# --- answer-key correctness through the server scorer (practice_engine.score_answer)
DEVELOP = {"id": "develop", "headword": "develop", "simple_definition": "to grow, change, or become better over time",
           "part_of_speech": "verb", "cefr": "B1", "topic": "work", "relations": {}}
SCORING_CASES = [("develop", True), (" develop ", True), ("Develop", True), ("DEVELOP", True), ("develop.", True),
                 ("Develop!", True), ("developer", False), ("developing", False), ("develo", False),
                 ("develops", False), ("de velop", False), ("devlop", False)]

# --- sentence correctness: (sentence, target word, expected verdict, expected corrected sentence)
SENTENCE_CASES = [
    ("I want to achieve big.", "achieve", "unnatural", "I want to achieve big things."),
    ("I want to achieve big", "achieve", "unnatural", "I want to achieve big things."),
    ("I want to achieve big things.", "achieve", "acceptable", None),
    ("Does she want to come?", "want", "acceptable", None),
    ("If I were you, I would wait.", "wait", "acceptable", None),
    ("I waited an hour.", "wait", "acceptable", None),
    ("I ain't going there.", "go", "acceptable", None),
    ("The data are correct.", "correct", "acceptable", None),
    ("The data is correct.", "correct", "acceptable", None),
    ("She has went there.", "go", "grammar_error", "She has gone there."),
    ("She are very kind to us.", "kind", "grammar_error", "She is very kind to us."),
    ("I didn't went to school.", "go", "grammar_error", "I didn't go to school."),
    ("We discussed about the plan.", "discuss", "word_usage", "We discussed the plan."),
    ("I did a mistake yesterday.", "mistake", "word_usage", "I made a mistake yesterday."),
    ("i waited an hour", "wait", "style", None),
    ("He always thinks big.", "think", "acceptable", None),
]
HELDOUT_PATH = os.path.join(os.path.dirname(__file__), "fixtures", "polysemy", "heldout_sentences.json")
DISAMBIGUATION_MIN_ACCURACY = 0.75

GROUPS = ["polysemous_contextual", "single_answer_mcq", "multiple_answer", "fill_in_blank_alternatives",
          "sentence_correctness", "answer_key_correctness", "cefr_appropriateness", "explanation_accuracy",
          "inflected_words"]
CRITERIA = {
    "polysemous_contextual": "validator decision, issue, kind and indices as labelled; held-out sentences: sense as "
                             "labelled, zero confidently wrong senses, accuracy >= 0.75 per split",
    "single_answer_mcq": "validator decision, issue and kind as labelled (exactly one defensible option)",
    "multiple_answer": "validator as labelled; scoring: correct only when every key option and nothing else is picked",
    "fill_in_blank_alternatives": "interchangeable blank options converted to multi_select with the right indices",
    "sentence_correctness": "verdict type and corrected sentence as labelled; word page and Sentence Coach agree",
    "answer_key_correctness": "validator rejects bad keys; server scorer marks each typed answer as labelled",
    "cefr_appropriateness": "a 2+ level gap between item and learner is flagged; adjacent levels pass",
    "explanation_accuracy": "a missing explanation, or one that contradicts the key or describes another sense, is flagged",
    "inflected_words": "inflected / irregular forms recognised when deciding which sentences are valid",
}


def _exercise_result(case: Dict[str, Any]) -> Dict[str, Any]:
    res = raman.validate_exercise(case["exercise"])
    checks = {
        "ok": res["ok"] is case["expected_ok"],
        "issue": case["expected_issue"] is None or case["expected_issue"] in res["issues"],
        "kind": res["recommended_kind"] == case["expected_kind"],
        "indices": "expected_indices" not in case
                   or res["sanitized_exercise"].get("answer_indices") == case["expected_indices"],
    }
    return {"id": case["id"], "passed": all(checks.values()),
            "detail": f"ok={res['ok']} (exp {case['expected_ok']}), issues={res['issues']} "
                      f"(exp {case['expected_issue']}), kind={res['recommended_kind']} (exp {case['expected_kind']}), "
                      f"indices={res['sanitized_exercise'].get('answer_indices')} (exp {case.get('expected_indices')})"}


def _group_of(case: Dict[str, Any]) -> str:
    return case.get("group") or CASE_GROUP.get(case["id"]) or CATEGORY_GROUP[case["category"]]


def run_full_benchmark() -> Dict[str, Any]:
    groups: Dict[str, Dict[str, Any]] = {g: {"cases": 0, "passed": 0, "failures": [], "criteria": CRITERIA[g]}
                                         for g in GROUPS}

    def add(g: str, cid: str, ok: bool, detail: str = "") -> None:
        groups[g]["cases"] += 1
        groups[g]["passed"] += int(ok)
        if not ok:
            groups[g]["failures"].append(f"{cid}: {detail}")

    for case in BENCHMARK_CASES + ADDED_EXERCISE_CASES:
        r = _exercise_result(case)
        add(_group_of(case), r["id"], r["passed"], r["detail"])

    # multiple-answer scoring: all key options and nothing else
    multi = {"kind": "multi_select", "options": ["A", "B", "C"], "answer_indices": [0, 1], "explanation": "x"}
    for picked, exp in (([0, 1], True), ([1, 0], True), ([0], False), ([0, 1, 2], False), ([], False)):
        got = raman.validate_exercise_answer(multi, selected_indices=picked)["correct"]
        add("multiple_answer", f"score_multi_{picked}", got is exp, f"picked {picked}: correct={got} (exp {exp})")

    # answer key through the server scorer
    q = build_question(DEVELOP, "spelling", [DEVELOP])
    for typed, exp in SCORING_CASES:
        got = score_answer(q, typed)["correct"]
        add("answer_key_correctness", f"spelling_develop_{typed!r}", got is exp, f"{typed!r}: correct={got} (exp {exp})")

    # sentence correctness on both surfaces
    for sentence, hw, verdict, corrected in SENTENCE_CASES:
        word = {"headword": hw}
        fb = sf.structured_feedback(sentence, word, sf.verified_categories(sentence, word, sf.uses_word(sentence, hw)), None)
        coach = raman.evaluate_sentence_deterministic(sentence, target_word=hw)
        page_v = (fb.get("verdict") or {}).get("type")
        page_c = (fb.get("natural_version") or {}).get("text")
        ok = page_v == verdict and coach["verdict"] == verdict and page_c == corrected and coach["corrected"] == corrected
        add("sentence_correctness", f"sentence_{sentence!r}", ok,
            f"page={page_v}/{page_c!r} coach={coach['verdict']}/{coach['corrected']!r} (exp {verdict}/{corrected!r})")

    # held-out disambiguation, per split
    disamb: Dict[str, Any] = {}
    with open(HELDOUT_PATH, encoding="utf-8") as f:
        held = json.load(f)
    for split in ("dev", "test", "test2"):
        rows = held[split]
        correct = confidently_wrong = uncertain = 0
        for hw, sentence, exp in rows:
            d = polysemy.disambiguate(hw, sentence)
            good = (d["confidence"] != "high") if exp is None else d["best"] == exp
            if good:
                correct += 1
            elif d["confidence"] == "high":
                confidently_wrong += 1
            else:
                uncertain += 1
        acc = correct / len(rows)
        disamb[split] = {"sentences": len(rows), "correct": correct, "confidently_wrong": confidently_wrong,
                         "uncertain": uncertain, "accuracy": round(acc, 3)}
        add("polysemous_contextual", f"heldout_{split}", confidently_wrong == 0 and acc >= DISAMBIGUATION_MIN_ACCURACY,
            json.dumps(disamb[split]))

    total = sum(g["cases"] for g in groups.values())
    passed = sum(g["passed"] for g in groups.values())
    return {"total": total, "passed": passed, "failed": total - passed, "groups": groups, "disambiguation": disamb,
            "original_cases": len(BENCHMARK_CASES)}


def markdown(report: Dict[str, Any]) -> str:
    lines = ["| Group | Cases | Passed | Failed | Scoring criterion |", "|---|---:|---:|---:|---|"]
    for g in GROUPS:
        r = report["groups"][g]
        lines.append(f"| {g} | {r['cases']} | {r['passed']} | {r['cases'] - r['passed']} | {r['criteria']} |")
    lines.append(f"| **total** | **{report['total']}** | **{report['passed']}** | **{report['failed']}** | |")
    lines += ["", "Held-out disambiguation (polysemy.disambiguate; each split is one gate case in polysemous_contextual):", "",
              "| Split | Sentences | Correct | Confidently wrong | Uncertain (safe: multi-select / fallback) | Accuracy |",
              "|---|---:|---:|---:|---:|---:|"]
    for split, d in report["disambiguation"].items():
        lines.append(f"| {split} | {d['sentences']} | {d['correct']} | {d['confidently_wrong']} | {d['uncertain']} | "
                     f"{d['accuracy']:.3f} |")
    fails = [f for g in GROUPS for f in report["groups"][g]["failures"]]
    if fails:
        lines += ["", "Failures:"] + [f"- {f}" for f in fails]
    return "\n".join(lines)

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
    """The original 37 validator cases, unchanged."""
    report = run_benchmark()
    assert not report["failures"], "\n".join(report["failures"])
    assert report["passed"] == report["total"] == 37


def test_learning_accuracy_benchmark_all_groups():
    report = run_full_benchmark()
    fails = [f for g in GROUPS for f in report["groups"][g]["failures"]]
    assert not fails, "\n".join(fails)
    assert all(report["groups"][g]["cases"] >= 3 for g in GROUPS)
    assert report["passed"] == report["total"]


if __name__ == "__main__":
    args = sys.argv[1:]
    full = run_full_benchmark()
    md = markdown(full)
    print(md)
    if "--json" in args:
        with open(args[args.index("--json") + 1], "w", encoding="utf-8") as f:
            json.dump(full, f, indent=1)
    if "--markdown" in args:
        with open(args[args.index("--markdown") + 1], "w", encoding="utf-8") as f:
            f.write(md + "\n")
    sys.exit(1 if full["failed"] else 0)
