"""Compact builder for word entries (same fields as word_bank.json and seed_data.WORDS)."""
from __future__ import annotations

from typing import Iterable, Optional, Sequence, Tuple


def W(headword: str, pos: str, cefr: str, topic: str, domains: Sequence[str], definition: str, example: str,
      easy: str, collocations: Iterable[str] = (), *, register: str = "neutral", grammar: Iterable[str] = (),
      mistakes: Optional[str] = None, senses: Iterable[Tuple[str, str, str]] = (),
      regional: Iterable[Tuple[str, str]] = (), synonyms: Iterable[str] = (), antonyms: Iterable[str] = (),
      confusing: Iterable[str] = (), usage: Optional[str] = None):
    """senses: extra meanings as (part_of_speech, definition, example)."""
    meanings = [{"part_of_speech": pos, "definition": definition, "example": example}]
    meanings += [{"part_of_speech": p, "definition": d, "example": e} for p, d, e in senses]
    return {
        "headword": headword, "entry_type": "word", "part_of_speech": pos, "cefr": cefr, "topic": topic,
        "domains": list(domains), "simple_definition": definition, "example": example, "easy_example": easy,
        "meanings": meanings, "collocations": list(collocations), "register": register,
        "grammar_patterns": list(grammar), "common_mistakes": mistakes, "usage_notes": usage,
        "regional_notes": [{"variant": v, "note": n} for v, n in regional],
        "synonyms": list(synonyms), "antonyms": list(antonyms), "confusing_words": list(confusing),
        "related": [], "word_family": [],
    }
