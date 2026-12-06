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
