"""Sentence feedback categories (pure, deterministic).

The learner writes a sentence with a target word. The server can verify some things
itself; others only a language model can judge. Each category says which it is, so
the app never presents an AI opinion as a checked fact:

  verified by the server: target_word, length, originality, mechanics
  AI judgement (labelled): meaning, grammar
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

MIN_WORDS = 4
WORD_RE = re.compile(r"[A-Za-z]+(?:['’-][A-Za-z]+)*")


def _norm(s: Optional[str]) -> str:
    return " ".join(re.findall(r"[a-z0-9']+", (s or "").lower()))


def verified_categories(sentence: str, word: Dict[str, Any], uses_word: bool) -> List[Dict[str, Any]]:
    s = " ".join((sentence or "").split())
    n = len(WORD_RE.findall(s))
    copied = _norm(s) in {_norm(word.get("example")), _norm(word.get("easy_example"))} - {""}
    issues_mech = []
    if s and not s[0].isupper() and not s[0].isdigit():
        issues_mech.append("Start the sentence with a capital letter.")
    if s and s[-1] not in ".!?\"'”’":
        issues_mech.append("End the sentence with a full stop, question mark or exclamation mark.")
    hw = word.get("headword") or "the word"
    return [
        {"category": "target_word", "source": "verified", "status": "ok" if uses_word else "issue",
         "message": None if uses_word else f"Use '{hw}' (or a form of it) in your sentence."},
        {"category": "length", "source": "verified", "status": "ok" if n >= MIN_WORDS else "issue",
         "message": None if n >= MIN_WORDS else f"Write a full sentence of at least {MIN_WORDS} words."},
        {"category": "originality", "source": "verified", "status": "issue" if copied else "ok",
         "message": "This is the example from the word page. Try your own sentence." if copied else None},
        {"category": "mechanics", "source": "verified", "status": "issue" if issues_mech else "ok",
         "message": " ".join(issues_mech) or None},
    ]


def ai_categories(ai: Optional[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """meaning / grammar from the AI result; status 'unknown' when there is none."""
    if not ai:
        return [{"category": c, "source": "ai", "status": "unknown", "message": None} for c in ("meaning", "grammar")]
    return [
        {"category": "meaning", "source": "ai", "status": "ok" if ai.get("meaning_fits") else "issue",
         "message": None if ai.get("meaning_fits") else ai.get("feedback")},
        {"category": "grammar", "source": "ai", "status": "ok" if ai.get("grammar_ok") else "issue",
         "message": None if ai.get("grammar_ok") else (ai.get("suggestion") or ai.get("feedback"))},
    ]


def should_ask_ai(categories: List[Dict[str, Any]]) -> bool:
    """AI feedback is spent only on a sentence that uses the word, is long enough and is
    not the copied example."""
    bad = {c["category"] for c in categories if c["status"] == "issue"}
    return not bad & {"target_word", "length", "originality"}
