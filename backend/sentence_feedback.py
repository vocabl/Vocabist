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


def should_ask_ai(categories: List[Dict[str, Any]], allow_missing_target: bool = False) -> bool:
    """AI feedback is spent only on a sentence that is long enough and not the copied
    example. By default the target word is also required; scenario replies opt into
    evaluating natural paraphrases that omit the exact target expression."""
    blocked = {"length", "originality"} if allow_missing_target else {"target_word", "length", "originality"}
    bad = {c["category"] for c in categories if c["status"] == "issue"}
    return not bad & blocked


# --------------------------------------------------------------------------- #
# Teacher-style feedback: Your sentence / What you did well / One improvement /
# A more natural version / Why / Try again. Each part says where it came from.
AI_TEXT_MAX = 300
_VERIFIED_ORDER = ("target_word", "length", "originality", "mechanics")


def _text(v: Any) -> Optional[str]:
    if not isinstance(v, str):
        return None
    v = " ".join(v.split())
    return v[:AI_TEXT_MAX] or None


def parse_ai_feedback(d: Any, sentence: str) -> Optional[Dict[str, Any]]:
    """Normalise the model's JSON. Returns None when there is nothing usable.
    A "natural version" identical to the learner's sentence is dropped (nothing to change).
    Legacy keys feedback/suggestion are kept for older app builds."""
    if not isinstance(d, dict):
        return None
    did_well = _text(d.get("did_well"))
    improvement = _text(d.get("improvement"))
    natural = _text(d.get("natural_version")) or _text(d.get("suggestion"))
    why = _text(d.get("why"))
    legacy = _text(d.get("feedback"))
    if natural and _norm(natural) == _norm(sentence):
        natural = None
    if not (did_well or improvement or legacy):
        return None
    meaning, grammar = bool(d.get("meaning_fits")), bool(d.get("grammar_ok"))
    if not improvement and legacy and not (meaning and grammar):
        improvement = legacy
    return {
        "meaning_fits": meaning, "grammar_ok": grammar,
        "did_well": did_well, "improvement": improvement, "natural_version": natural,
        "why": why if (improvement or natural) else None,
        "feedback": legacy or improvement or did_well,
        "suggestion": natural,
    }


def structured_feedback(sentence: str, word: Dict[str, Any], verified: List[Dict[str, Any]],
                        ai: Optional[Dict[str, Any]], allow_paraphrase: bool = False) -> Dict[str, Any]:
    """Assemble the six parts. A server-verified problem always comes first as the one
    improvement (it is certain); otherwise the AI's suggestion is used, labelled "ai".
    When allow_paraphrase=True and the AI confirms a reply without the exact target word
    fits naturally and is grammatical, do not report the missing target word as an error."""
    hw = word.get("headword") or "the word"
    issues = {c["category"]: c for c in verified if c["status"] == "issue" and c.get("message")}
    uses = "target_word" not in issues
    paraphrase_ok = bool(
        allow_paraphrase and not uses and ai
        and ai.get("meaning_fits") and ai.get("grammar_ok")
        and not ({"length", "originality"} & set(issues))
    )

    def part(text, source):
        return {"text": text, "source": source} if text else None

    did_well = part(ai and ai.get("did_well"), "ai") or (
        part(f"You used “{hw}” in a sentence of your own.", "verified")
        if uses and "originality" not in issues else None)
    if paraphrase_ok:
        did_well = did_well or part("Your reply fits the situation naturally.", "ai")
        non_target_issues = [issues[c] for c in _VERIFIED_ORDER if c != "target_word" and c in issues]
        first = non_target_issues[0] if non_target_issues else None
        improvement = part(first["message"], "verified") if first else part(ai and ai.get("improvement"), "ai")
    else:
        first = next((issues[c] for c in _VERIFIED_ORDER if c in issues), None)
        improvement = part(first["message"], "verified") if first else part(ai and ai.get("improvement"), "ai")
    natural = part(ai and ai.get("natural_version"), "ai") if ai else None
    why = part(ai.get("why"), "ai") if ai and (ai.get("improvement") or ai.get("natural_version")) else None
    if paraphrase_ok and not (improvement or natural):
        prompt = f"Optional: try replying again using “{hw}”."
    elif improvement or natural:
        prompt = "Rewrite your sentence with the improvement, in your own words."
    else:
        prompt = f"Write a new sentence with “{hw}” about a different situation."
    return {"your_sentence": sentence, "did_well": did_well, "improvement": improvement,
            "natural_version": natural, "why": why, "try_again": {"prompt": prompt}}
