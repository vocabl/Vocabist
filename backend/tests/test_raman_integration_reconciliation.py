"""Sentence Coach after combining PR #46/#51 (shared verdicts with the word page) and the main-branch
Dec 31 QA (mandatory vs optional split, derivative rejection, extra grammar patterns).

The two must agree: `is_grammatically_valid` / `mandatory_issues` (main) and `verdict` / `required`
(PR #46) describe the same sentence, and the extra patterns never mark a valid sentence wrong.
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import raman  # noqa: E402

VALID_SENTENCES = [
    ("Did she go to school today?", "go"),           # question inversion, not "she go"
    ("Let it grow for another week.", "grow"),       # object pronoun after "let"
    ("Can he run faster than his brother?", "run"),
    ("I didn't need any help yesterday.", "need"),   # base verb ending in -ed
    ("Bread and milk are cheap here.", "milk"),      # compound subject takes "are"
    ("She is married with two children.", "marry"),  # standard English
    ("She went home early.", "go"),
    ("I want to achieve great things in my career.", "achieve"),
]


@pytest.mark.parametrize("sentence,target", VALID_SENTENCES)
def test_valid_sentences_are_not_marked_wrong(sentence, target):
    r = raman.evaluate_sentence_deterministic(sentence, target)
    assert r["uses_target_word"] is True, r
    assert r["mandatory_issues"] == [], r
    assert r["is_grammatically_valid"] is True
    assert r["verdict"] in ("acceptable", "style") and r["required"] is False, r


def test_derivative_is_a_required_word_usage_correction():
    r = raman.evaluate_sentence_deterministic("She is a developer of modern apps.", "develop")
    assert r["uses_target_word"] is False
    assert r["word_form_check"]["status"] == "wrong_derivative"
    assert r["verdict"] == "word_usage" and r["required"] is True
    assert r["is_grammatically_valid"] is False
    reply = raman.build_deterministic_reply(mode="sentence_coach", user_message=r["sentence"],
                                            grounding={"found": False}, sentence_check=r)
    assert "'developer' is a noun" in reply


def test_extra_pattern_sets_the_verdict_and_is_not_reported_twice():
    r = raman.evaluate_sentence_deterministic("They goes home after class.", "go")
    assert r["verdict"] == "grammar_error" and r["required"] is True
    assert r["is_grammatically_valid"] is False
    assert len(r["mandatory_issues"]) == 1
    # a mistake the shared rules already report is not repeated by the extra patterns
    r = raman.evaluate_sentence_deterministic("She go to the library every morning.", "go")
    assert r["verdict"] == "grammar_error"
    assert len(r["mandatory_issues"]) == 1, r["mandatory_issues"]


def test_capitals_and_end_punctuation_are_optional_polish():
    r = raman.evaluate_sentence_deterministic("i want to develop a new app", "develop")
    assert r["verdict"] == "style" and r["required"] is False
    assert r["is_grammatically_valid"] is True and r["mandatory_issues"] == []
    assert any("capital letter" in o["message"] for o in r["optional_suggestions"])
    reply = raman.build_deterministic_reply(mode="sentence_coach", user_message=r["sentence"],
                                            grounding={"found": False}, sentence_check=r)
    assert "Grammar correction" not in reply


def test_validity_and_verdict_agree_when_the_target_is_used():
    sentences = VALID_SENTENCES + [("They goes home after class.", "go"), ("He didn't went to the meeting.", "go"),
                                   ("I ate a apple before work.", "apple"), ("Students depend of reliable sources.", "depend"),
                                   ("I want to achieve big", "achieve")]
    for sentence, target in sentences:
        r = raman.evaluate_sentence_deterministic(sentence, target)
        assert r["is_grammatically_valid"] is (not r["required"]), (sentence, r)


def test_reply_keeps_original_sentence_and_labels_style_suggestions():
    r = raman.evaluate_sentence_deterministic("She reads books every evening in order to learn.", "read")
    reply = raman.build_deterministic_reply(mode="sentence_coach", user_message=r["sentence"],
                                            grounding={"found": False}, sentence_check=r)
    assert '**Original sentence:** "She reads books every evening in order to learn."' in reply
    assert "**Optional style suggestions (not errors):**" in reply
    assert "Grammar correction" not in reply
