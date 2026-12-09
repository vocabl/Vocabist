"""Phase 7 (Speaking and Listening): the listening_sentence question. The learner hears one of
the word's stored example sentences and chooses the word they heard. Pure functions only (no
FastAPI, no database, no audio): the sentence comes from stored content, never generated text."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import practice_engine as pe  # noqa: E402
import smart_review  # noqa: E402
from word_lesson import word_examples  # noqa: E402


def _w(i, hw, d, ex=None, easy=None, pos="verb", cefr="B1"):
    return {"id": i, "headword": hw, "canonical_key": hw, "simple_definition": d, "part_of_speech": pos,
            "cefr": cefr, "topic": "everyday", "status": "PUBLISHED", "example": ex or f"We {hw} every day.",
            "easy_example": easy, "relations": {}}


POOL = [
    _w("abate", "abate", "to become less strong", ex="The storm began to abate by morning."),
    _w("storm", "storm", "very bad weather", pos="noun"),
    _w("morning", "morning", "the early part of the day", pos="noun"),
    _w("gather", "gather", "to bring together"),
    _w("wander", "wander", "to walk without a clear direction"),
    _w("argue", "argue", "to disagree angrily"),
    _w("borrow", "borrow", "to take and return later"),
    _w("vanish", "vanish", "to disappear suddenly"),
]


def _by(i):
    return next(w for w in POOL if w["id"] == i)


def test_builds_from_a_stored_sentence_with_one_answer_that_can_be_heard():
    q = pe.build_question(_by("abate"), "listening_sentence", POOL)
    assert q and q["mode"] == "listening_sentence" and q["answer"] == "abate"
    assert q["audio"] is True and q["audio_kind"] == "sentence"
    assert q["sentence"] == "The storm began to abate by morning." and q["example"] == q["sentence"]
    assert word_examples(_by("abate"))[q["example_index"]] == q["sentence"]   # same list as /example-audio
    assert len(q["options"]) == 4 and "abate" in q["options"] and len(set(q["options"])) == 4
    others = [o for o in q["options"] if o != "abate"]
    assert "storm" not in others and "morning" not in others                 # both are in the sentence
    assert all(n == "This word was not in the sentence." for n in q["metadata"]["option_notes"].values())
    assert pe.validate_question(q)


def test_same_word_rebuilds_the_same_question_for_server_scoring():
    a = pe.build_question(_by("abate"), "listening_sentence", POOL)
    b = pe.rebuild_question(_by("abate"), "listening_sentence", POOL)
    assert a["options"] == b["options"] and a["answer"] == b["answer"]
    assert pe.score_answer(b, "abate")["correct"] is True
    assert pe.score_answer(b, next(o for o in b["options"] if o != "abate"))["correct"] is False


def test_inflected_distractors_in_the_sentence_are_left_out():
    w = _w("cook", "cook", "to make food", ex="She cooks while we gather and wander around.")
    pool = POOL + [w]
    q = pe.build_question(w, "listening_sentence", pool)
    assert q is None or not ({"gather", "wander"} & set(q["options"]))
    # exact form only: "cooks" is not "cook", so no stored sentence qualifies
    assert pe.listening_sentence_source(w) is None


def test_uses_the_easy_example_and_its_index_when_the_main_example_lacks_the_word():
    w = _w("vanish", "vanish", "to disappear", ex="The magician made the coin disappear.",
           easy="Things vanish when you look away.")
    idx, sentence = pe.listening_sentence_source(w)
    assert sentence == "Things vanish when you look away." and idx == 1
    assert word_examples(w)[idx] == sentence


def test_no_question_without_a_short_stored_sentence():
    long = "We " + " ".join(["really"] * 30) + " wander."
    assert pe.build_question(_w("wander", "wander", "walk", ex=long), "listening_sentence", POOL) is None
    assert pe.build_question({**_w("x", "x", "y"), "example": None, "easy_example": None}, "listening_sentence", POOL) is None


def test_listening_sentence_is_an_audio_recognition_mode():
    assert "listening_sentence" in pe.MODES and "listening_sentence" in pe.OPTION_MODES
    assert "listening_sentence" in pe.AUDIO_MODES
    assert smart_review.skill_of("listening_sentence") == "recognition"
    assert "listening_sentence" in smart_review.LISTENING_MODES
    # without sound on the device it is never chosen
    q = pe.generate_question(_by("abate"), POOL, None, requested_mode="listening_sentence", allow_audio=False)
    assert q is None or q["mode"] not in pe.AUDIO_MODES
