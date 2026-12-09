"""Phase 6: pure reading helpers (reading_tools.py): tapped-word normalisation and base forms,
choosing the meaning that fits the sentence, and vocabulary extraction from pasted text."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import reading_tools as rt  # noqa: E402

BRIGHT_SENSES = [{"part_of_speech": "adjective", "definition": "giving out a lot of light", "example": "a bright lamp"},
                 {"part_of_speech": "adjective", "definition": "intelligent and quick to learn",
                  "example": "a bright student who learns fast"}]


def test_tapped_tokens_keep_apostrophes_hyphens_and_accents():
    assert rt.normalize_lookup("Studies,") == "studies"
    assert rt.normalize_lookup("“well-known”") == "well-known"
    assert rt.normalize_lookup("o’clock") == "o'clock"
    assert rt.normalize_lookup("Café!") == "café"
    assert rt.normalize_lookup("—") is None and rt.normalize_lookup("42") is None and rt.normalize_lookup(None) is None
    assert rt.lookup_candidates("studies")[:2] == ["studies", "study"]
    assert "stop" in rt.lookup_candidates("stopped") and "use" in rt.lookup_candidates("using")
    assert rt.lookup_candidates("children's")[:2] == ["children's", "children"]
    assert all(not c.endswith("'") for c in rt.lookup_candidates("dogs'"))


def test_the_meaning_that_fits_the_sentence_comes_first():
    senses = BRIGHT_SENSES
    assert rt.pick_sense(senses, "She is a bright student who learns quickly.", "bright")[0] == 1
    assert rt.pick_sense(senses, "", "bright") == (0, 0)                       # no context: main meaning
    assert rt.pick_sense(senses, "It was bright.", "bright") == (0, 0)         # nothing shared: main meaning
    assert rt.pick_sense([], "anything", "x") == (0, 0)


def test_extraction_keeps_context_and_skips_grammar_names_and_repeated_forms():
    text = ("Maria walked to the station. Later she was walking again because walking helps. "
            "We met Ravi at UNESCO. Ravi didn't mind; the commute was long. Don't worry.")
    ex = rt.extract_candidates(text, {"because", "again"})
    assert "ravi" in ex["skipped_names"] and "unesco" in ex["skipped_names"]
    assert "ravi" not in ex["words"] and "didn't" not in ex["words"] and "don't" not in ex["words"]
    assert ex["words"].count("walked") == 1 and "walking" not in ex["words"]   # one entry per word
    assert ex["contexts"]["commute"] == "Ravi didn't mind; the commute was long."
    long = " ".join(f"word{chr(97 + i % 26)}{chr(97 + i // 26 % 26)}ly" for i in range(200))
    out = rt.extract_candidates(long, limit=60)
    assert len(out["words"]) == 60 and out["truncated"]
    assert rt.extract_candidates("") == {"words": [], "contexts": {}, "skipped_names": [], "truncated": False}


def test_strict_merging_never_merges_different_words():
    words = rt.extract_candidates("The seed grew. They feed birds. Seeds and feeds.")["words"]
    assert "seed" in words and "feed" in words and "seeds" not in words


