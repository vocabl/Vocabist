"""Word Detail helpers: only stored data, stable order, no invented forms."""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from word_lesson import family_headwords, resolve_family, word_examples  # noqa: E402

ACHIEVE = {
    "id": "achieve", "headword": "achieve",
    "example": "The country aims to achieve a significant reduction.",
    "easy_example": "She achieved her goal.",
    "meanings": [{"examples": ["The country aims to achieve a significant reduction.", "She achieved her goal.",
                               "  We achieved  more than expected. "]}],
    "word_family": ["achieve", "achievement", "Achievable", "achiever", "achievement"],
}


def test_examples_are_stored_deduped_and_main_example_first():
    ex = word_examples(ACHIEVE)
    assert ex == ["The country aims to achieve a significant reduction.", "She achieved her goal.",
                  "We achieved more than expected."]
    # index 0 stays the stored `example`, so the old example-audio contract is unchanged
    assert ex[0] == ACHIEVE["example"]


def test_no_examples_when_none_stored():
    assert word_examples({"headword": "x"}) == []


def test_family_excludes_self_and_duplicates_and_never_derives_forms():
    assert family_headwords(ACHIEVE) == ["achievement", "Achievable", "achiever"]
    assert family_headwords({"headword": "abate", "relations": {"word_family": ["abatement"]}}) == ["abatement"]
    assert family_headwords({"headword": "zz"}) == []


def test_family_resolution_uses_only_published_words():
    found = [
        {"id": "achievement", "headword": "achievement", "part_of_speech": "noun", "simple_definition": "s", "status": "PUBLISHED", "cefr": "B1"},
        {"id": "achievable", "headword": "achievable", "part_of_speech": "adjective", "status": "DRAFT"},
    ]
    fam = resolve_family(["achievement", "Achievable", "achiever"], found)
    assert fam[0] == {"headword": "achievement", "id": "achievement", "part_of_speech": "noun", "simple_definition": "s", "cefr": "B1"}
    # draft word is not linked and its part of speech is not shown
    assert fam[1] == {"headword": "Achievable", "id": None, "part_of_speech": None, "simple_definition": None, "cefr": None}
    assert fam[2]["id"] is None


def _server_src():
    with open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "server.py"), encoding="utf-8") as f:
        return f.read()


def test_example_audio_only_voices_stored_examples():
    src = _server_src()
    block = src[src.index('@api.get("/words/{word_id}/example-audio")'):src.index("_AUDIO_URL_CHECKS")]
    assert "index: int = Query(0, ge=0, le=10)" in block
    assert "examples = word_examples(w)" in block and "example = examples[index]" in block
    assert not re.search(r"body|text: str", block.split("async def")[1].split(")")[0])


def test_sentence_feedback_never_touches_progress():
    src = _server_src()
    block = src[src.index('@api.post("/words/{word_id}/sentence-feedback")'):src.index("class TranslateRequest")]
    for forbidden in ("upsert_word_progress", "increment_user_xp", "adaptive_update_progress", "complete_practice_session"):
        assert forbidden not in block
