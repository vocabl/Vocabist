"""Audit of meaning questions for the 20 polysemous words named in the Video 2 follow-up
(pure, no database, no AI).

For every word and every one of its senses, a word record is built whose stored meaning is that
sense, with a misleading stored example of another sense first, and a distractor pool that
contains the word's OTHER meanings (as definitions of other words) plus unrelated words. Then
for multiple_choice and context_choice:

  * the prompt shows a sentence, and that sentence is read as the asked sense with high
    confidence (examples demonstrate the intended meaning),
  * the misleading example of another sense is never used,
  * every wrong option is wrong in that sentence (no option describes a sense the sentence
    allows other than the answer),
  * the explanation describes the asked sense,
  * the question passes raman.validate_exercise and is scored right/wrong by the server scorer,
  * rebuilding the question (server-side scoring) gives the same prompt and answer.
"""
import os
import sys

import pytest

os.environ.setdefault("DB_BACKEND", "mongo")
os.environ.setdefault("VOCABIST_ALLOW_LEGACY_DB", "1")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import polysemy  # noqa: E402
import raman  # noqa: E402
from practice_engine import build_question, rebuild_question, score_answer  # noqa: E402

WORDS = ["capital", "bank", "current", "novel", "present", "fair", "light", "right", "spring", "mean", "issue",
         "scale", "match", "charge", "fine", "object", "subject", "record", "address", "run"]
UNRELATED = ["a big cat", "to run fast across a field", "a tall tree", "a bright star", "a cold wind",
             "a small dog", "a loud noise", "a calm sea", "a warm fire", "a long road", "a deep hole",
             "to sing a song", "a green leaf", "to open a door"]
POS = {"noun": "noun", "verb": "verb", "adjective": "adjective", "adverb": "adverb"}


def _record(hw, sense, other):
    pos = sorted(sense["pos"])[0] if sense["pos"] else "noun"
    return {"id": hw, "headword": hw, "canonical_key": hw, "simple_definition": sense["definition"],
            "part_of_speech": pos, "cefr": "B1", "topic": "general",
            # misleading: the first stored example shows another meaning
            "example": other["examples"][0], "easy_example": sense["examples"][0],
            "meanings": [{"part_of_speech": pos, "definition": sense["definition"], "examples": [sense["examples"][0]]},
                         {"part_of_speech": sorted(other["pos"])[0] if other["pos"] else "noun",
                          "definition": other["definition"], "examples": [other["examples"][0]]}],
            "relations": {}}


def _pool(target, hw, senses):
    pool = [target]
    for i, s in enumerate(senses):
        if s["definition"] != target["simple_definition"]:
            pool.append({"id": f"other{i}", "headword": f"syn{i}", "simple_definition": s["definition"],
                         "part_of_speech": target["part_of_speech"], "cefr": "B1", "topic": "general", "relations": {}})
    for i, d in enumerate(UNRELATED):
        pool.append({"id": f"u{i}", "headword": f"filler{i}", "simple_definition": d,
                     "part_of_speech": target["part_of_speech"], "cefr": "B1", "topic": "general", "relations": {}})
    return pool


CASES = []
for _hw in WORDS:
    _senses = polysemy.senses_for(_hw)
    for _i, _s in enumerate(_senses):
        CASES.append((_hw, _s["id"], _senses[(_i + 1) % len(_senses)]["id"]))


def test_all_twenty_words_have_structured_senses():
    for hw in WORDS:
        senses = polysemy.senses_for(hw)
        assert len(senses) >= 2, hw
        for s in senses:
            assert s["pos"] and s["definition"] and len(s["examples"]) >= 2 and s["patterns"] and s["cues"], (hw, s["id"])


@pytest.mark.parametrize("hw,sid,other_id", CASES)
@pytest.mark.parametrize("mode", ["multiple_choice", "context_choice"])
def test_meaning_question_is_defensible_in_context(hw, sid, other_id, mode):
    senses = polysemy.senses_for(hw)
    sense = next(s for s in senses if s["id"] == sid)
    other = next(s for s in senses if s["id"] == other_id)
    word = _record(hw, sense, other)
    pool = _pool(word, hw, senses)
    q = build_question(word, mode, pool)
    if q is None:
        return                                   # not built = safe (the engine uses another mode)
    sentence = q["metadata"]["sentence"]
    assert sentence and sentence in q["prompt"]
    wsenses = polysemy.senses_for(hw, word)
    # the sense actually asked: usually `sid`; another stored meaning when the first stored
    # definition names the word itself and cannot be shown (answer_leak), e.g. "mean" -> "meaning"
    asked = polysemy.sense_of_definition(hw, q["answer"], wsenses)
    assert asked in (sid, other_id), (q["answer"], asked)
    sid = asked
    other_examples = {e for s in wsenses if s["id"] != sid for e in s["examples"]}
    assert sentence not in other_examples, "an example of another meaning was used"
    d = polysemy.disambiguate(hw, sentence, wsenses)
    assert d["confidence"] == "high" and d["best"] == sid, (sentence, d["scores"])
    for o in q["options"]:
        if o == q["answer"]:
            continue
        os_ = polysemy.sense_of_definition(hw, o, wsenses)
        assert os_ != sid, f"distractor {o!r} describes the asked meaning"
    exp_sense = polysemy.sense_of_definition(hw, q["explanation"].split(". \u201c")[0], wsenses)
    assert exp_sense in (None, sid), q["explanation"]
    v = raman.validate_exercise({"kind": "mcq", "headword": hw, "prompt": q["prompt"], "options": q["options"],
                                 "answer_index": q["options"].index(q["answer"]), "explanation": q["explanation"],
                                 "context_sentence": sentence, "word": word, "sense_id": sid})
    assert v["ok"], v["issues"]
    assert score_answer(q, q["answer"])["correct"] is True
    assert all(not score_answer(q, o)["correct"] for o in q["options"] if o != q["answer"])
    r = rebuild_question(word, mode, pool)
    assert r["prompt"] == q["prompt"] and r["answer"] == q["answer"]


def test_coverage_most_senses_get_a_contextual_question():
    built = total = 0
    for hw, sid, other_id in CASES:
        senses = polysemy.senses_for(hw)
        sense = next(s for s in senses if s["id"] == sid)
        other = next(s for s in senses if s["id"] == other_id)
        word = _record(hw, sense, other)
        total += 1
        built += build_question(word, "multiple_choice", _pool(word, hw, senses)) is not None
    assert built / total >= 0.9, f"{built}/{total}"


def test_no_context_meaning_question_is_never_built_for_these_words():
    for hw in WORDS:
        s = polysemy.senses_for(hw)[0]
        word = {"id": hw, "headword": hw, "simple_definition": s["definition"], "part_of_speech": sorted(s["pos"])[0],
                "cefr": "B1", "topic": "general", "relations": {}}
        q = build_question(word, "multiple_choice", _pool(word, hw, polysemy.senses_for(hw)))
        assert q is None or q["metadata"].get("sentence"), hw
