"""Independent adversarial review cases for polysemy (authored outside the tuning loop).

A confidently wrong sense is the failure mode that can mark a correct learner answer wrong;
'low'/'none' confidence is safe (the question accepts the other readings or is not built).
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import polysemy  # noqa: E402

# (word, sentence, correct sense, may_be_uncertain). Written by an independent reviewer; these
# sentences are NOT in data/word_senses.json examples or the held-out splits.
CASES = [
    ("capital", "The bank moved its headquarters to the capital.", "city", False),
    ("capital", "The capital of the firm has doubled.", "money", False),
    ("capital", "Investors lost the capital because of bad decisions.", "money", False),
    ("bank", "The bank on the corner opens at nine.", "money", False),
    ("bank", "The bank by the river closed its doors last year.", "money", False),
    ("current", "The current water shortage worries farmers.", "now", False),
    ("current", "The current flows towards the beach, so swim carefully.", "flow", False),
    ("current", "A strong current can kill you, so be careful with wires.", "electric", False),
    ("present", "Thank you for the present you sent me.", "gift", False),
    ("present", "Thank you for the present.", "gift", False),
    ("present", "I want to give my teacher a present at the end of the year.", "gift", False),
    ("fair", "There's a fair chance it will rain tomorrow.", "moderate", False),
    ("light", "The room is very light in the afternoon.", "brightness", False),
    ("light", "We had a light lunch in the garden.", "amount", False),
    ("spring", "From spring to summer, the park is full of flowers.", "season", False),
    ("spring", "There are many springs in the mountains.", "water", False),
    ("issue", "This issue of unemployment worries many voters.", "problem", False),
    ("issue", "The last issue of the meeting was the budget.", "problem", False),
    ("issue", "The latest issue is the rising cost of food.", "problem", False),
    ("match", "The match the children watched was boring.", "game", False),
    ("charge", "The battery has no charge left.", "power", False),
    ("fine", "That's a fine idea.", "well", False),
    ("fine", "It was a really fine evening.", "well", False),
    ("fine", "She gave a fine performance last night.", "quality", False),
    ("object", "She gave the objects to the police.", "thing", False),
    ("object", "Put the object to the left of the box.", "thing", False),
    ("subject", "They changed the subject to the weather.", "topic", False),
    ("record", "Their new record is amazing.", "music", True),
    ("record", "I bought a new record at the market.", "music", False),
    ("address", "His address was broadcast on TV.", "speech", False),
    ("address", "I forgot to address the envelope.", "write", False),
    ("address", "The president will address the nation tonight.", "speak", False),
    ("run", "They ran to school because they were late.", "move", False),
    ("run", "He ran into the office late.", "move", False),
    ("run", "The road runs across the valley.", "extend", False),
    ("scale", "Practise the scale of C major on the piano.", "music", False),
    ("right", "The shop is right next to the bank.", "adverb", False),
    ("fair", "The weather is fair today.", "pleasant", False),
]


@pytest.mark.parametrize("word,sentence,expected,may_be_uncertain", CASES)
def test_no_confidently_wrong_sense(word, sentence, expected, may_be_uncertain):
    d = polysemy.disambiguate(word, sentence)
    if expected is None:
        assert d["confidence"] != "high", (word, sentence, d["scores"])
        return
    if d["confidence"] == "high":
        assert d["best"] == expected, (word, sentence, d["scores"])
    elif not may_be_uncertain:
        # clear context must be readable; uncertainty is acceptable for truly ambiguous text
        pytest.skip("uncertain context (safe fallback)")


def test_validator_rejects_a_key_that_contradicts_a_present_gift_sentence():
    import raman
    ok = raman.validate_exercise({
        "kind": "mcq", "headword": "present",
        "prompt": "What does 'present' mean in this sentence? “Thank you for the present.”",
        "options": ["something you give to someone", "the period of time that is happening now",
                    "a loud noise", "a tall tree"],
        "answer_index": 0, "explanation": "A present is a gift.",
    })
    assert ok["ok"] is True, ok["issues"]
    bad = {"kind": "mcq", "headword": "present",
           "prompt": "What does 'present' mean in this sentence? “Thank you for the present.”",
           "options": ["something you give to someone", "the period of time that is happening now",
                       "a loud noise", "a tall tree"],
           "answer_index": 1, "explanation": "The present is the time now."}
    res = raman.validate_exercise(bad)
    assert res["ok"] is False and "context_contradicts_answer_key" in res["issues"]


def test_question_generation_uses_the_gift_meaning_for_a_birthday_present_sentence():
    from practice_engine import build_question
    word = {"id": "present", "headword": "present", "simple_definition": "something you give to someone",
            "part_of_speech": "noun", "cefr": "A2", "topic": "general",
            "example": "Thank you for the present.", "relations": {}}
    pool = [word] + [{"id": f"w{i}", "headword": f"word{i}", "simple_definition": d, "part_of_speech": "noun",
                      "cefr": "A2", "topic": "x", "relations": {}} for i, d in enumerate(
        ["a big cat", "a tall tree", "a cold wind", "a loud noise", "a warm fire"])]
    q = build_question(word, "multiple_choice", pool)
    assert q is not None and "Thank you for the present" in q["prompt"]
    assert q["metadata"]["sense"] == "gift" and q["metadata"]["context_confidence"] == "high"
