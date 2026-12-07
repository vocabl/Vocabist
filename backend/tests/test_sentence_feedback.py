"""Sentence feedback categories (sentence_feedback.py): what the server verifies itself
and what is labelled as AI opinion. Pure."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import sentence_feedback as sf  # noqa: E402

WORD = {"headword": "resilient", "example": "Children are often remarkably resilient.",
        "easy_example": "He stayed resilient after the setback."}


def status(cats):
    return {c["category"]: (c["source"], c["status"]) for c in cats}


def test_a_good_sentence_passes_every_verified_check_and_asks_the_ai():
    cats = sf.verified_categories("My grandmother is resilient and calm.", WORD, True)
    assert status(cats) == {"target_word": ("verified", "ok"), "length": ("verified", "ok"),
                            "originality": ("verified", "ok"), "mechanics": ("verified", "ok")}
    assert sf.should_ask_ai(cats)


def test_verified_issues_and_no_ai_for_them():
    assert status(sf.verified_categories("so resilient", WORD, True))["length"] == ("verified", "issue")
    copied = sf.verified_categories("children are often remarkably resilient", WORD, True)
    assert status(copied)["originality"] == ("verified", "issue") and not sf.should_ask_ai(copied)
    missing = sf.verified_categories("My dog is very brave today.", WORD, False)
    assert status(missing)["target_word"] == ("verified", "issue") and not sf.should_ask_ai(missing)
    mech = sf.verified_categories("my sister is resilient at work", WORD, True)
    assert status(mech)["mechanics"] == ("verified", "issue") and sf.should_ask_ai(mech)   # style only
    msg = next(c["message"] for c in mech if c["category"] == "mechanics")
    assert "capital" in msg and "full stop" in msg


def test_ai_categories_are_labelled_and_unknown_without_ai():
    assert status(sf.ai_categories(None)) == {"meaning": ("ai", "unknown"), "grammar": ("ai", "unknown")}
    c = sf.ai_categories({"meaning_fits": True, "grammar_ok": False, "feedback": "f", "suggestion": "Better."})
    assert status(c) == {"meaning": ("ai", "ok"), "grammar": ("ai", "issue")}
    assert next(x for x in c if x["category"] == "grammar")["message"] == "Better."


GOOD = "My grandmother is resilient and calm."


def test_parse_keeps_one_improvement_and_drops_an_unchanged_rewrite():
    ai = sf.parse_ai_feedback({"meaning_fits": True, "grammar_ok": True, "did_well": "Clear, personal example.",
                               "improvement": "", "natural_version": "my grandmother is resilient and calm",
                               "why": "It already sounds natural."}, GOOD)
    assert ai["natural_version"] is None and ai["improvement"] is None and ai["why"] is None
    assert ai["feedback"] == "Clear, personal example."                     # legacy key for old app builds
    assert sf.parse_ai_feedback({"meaning_fits": True}, GOOD) is None        # nothing usable
    assert sf.parse_ai_feedback("not json", GOOD) is None
    long = sf.parse_ai_feedback({"did_well": "x" * 1000}, GOOD)
    assert len(long["did_well"]) == sf.AI_TEXT_MAX


def test_legacy_model_output_still_maps_onto_the_new_parts():
    ai = sf.parse_ai_feedback({"meaning_fits": True, "grammar_ok": False, "feedback": "Use 'is', not 'are'.",
                               "suggestion": "She is resilient."}, "She are resilient.")
    assert ai["improvement"] == "Use 'is', not 'are'." and ai["natural_version"] == "She is resilient."


def test_structured_feedback_has_the_six_parts_with_sources():
    s = "She are very resilient after the storm."
    cats = sf.verified_categories(s, WORD, True)
    ai = sf.parse_ai_feedback({"meaning_fits": True, "grammar_ok": False, "did_well": "Good use of the word.",
                               "improvement": "Use 'is' with 'she'.",
                               "natural_version": "She is very resilient after the storm.",
                               "why": "'She' takes the singular verb 'is'."}, s)
    fb = sf.structured_feedback(s, WORD, cats, ai)
    assert fb["your_sentence"] == s
    assert fb["did_well"] == {"text": "Good use of the word.", "source": "ai"}
    assert fb["improvement"] == {"text": "Use 'is' with 'she'.", "source": "ai"}
    assert fb["natural_version"]["source"] == "ai" and fb["why"]["source"] == "ai"
    assert fb["try_again"]["prompt"].startswith("Rewrite")


def test_a_verified_problem_is_the_improvement_and_without_ai_nothing_is_made_up():
    s = "my grandmother is resilient and calm"
    fb = sf.structured_feedback(s, WORD, sf.verified_categories(s, WORD, True), None)
    assert fb["improvement"]["source"] == "verified" and "capital letter" in fb["improvement"]["text"]
    assert fb["did_well"] == {"text": "You used “resilient” in a sentence of your own.", "source": "verified"}
    assert fb["natural_version"] is None and fb["why"] is None
    missing = sf.structured_feedback("My dog is brave.", WORD, sf.verified_categories("My dog is brave.", WORD, False), None)
    assert missing["did_well"] is None and missing["improvement"]["text"].startswith("Use 'resilient'")
    clean = sf.structured_feedback(GOOD, WORD, sf.verified_categories(GOOD, WORD, True), None)
    assert clean["improvement"] is None and "different situation" in clean["try_again"]["prompt"]
