"""Phrasal verbs, idioms, expressions and confused-word comparisons (pure).

Expressions are rows in ``words`` with ``entry_type`` (migration 023), so they share the
word lifecycle, FSRS-6 progress, the knowledge graph, reading matches and paths. This module
holds their extra validation (called from content_quality.publish_readiness, so every
publish route, bulk approve and maintenance script applies it) and the comparison model.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

ENTRY_TYPES = ("word", "phrasal_verb", "idiom", "expression")
EXPRESSION_TYPES = ("phrasal_verb", "idiom", "expression")
TRANSITIVITY = ("transitive", "intransitive", "both")
PARTICLES = {"up", "down", "in", "out", "on", "off", "over", "away", "back", "through", "around", "about",
             "along", "across", "after", "into", "for", "to", "with", "by", "forward", "apart", "together", "ahead"}
VARIANTS = ("american", "british", "canadian", "australian", "international")
BLANK = "____"
CEFR = ("A1", "A2", "B1", "B2", "C1", "C2")


def _item_ok(item: Any, *, needs_blank: bool) -> bool:
    if not isinstance(item, dict):
        return False
    opts = item.get("options")
    ans = item.get("answer")
    if not (isinstance(opts, list) and 2 <= len(opts) <= 4 and all(isinstance(o, str) and o.strip() for o in opts)
            and len({o.strip().lower() for o in opts}) == len(opts)):
        return False
    if not (isinstance(ans, int) and not isinstance(ans, bool) and 0 <= ans < len(opts)):
        return False
    if not (isinstance(item.get("explanation"), str) and item["explanation"].strip()):
        return False
    if needs_blank and not (isinstance(item.get("sentence"), str) and item["sentence"].count(BLANK) == 1):
        return False
    return True


def expression_problems(word: Dict[str, Any]) -> List[Dict[str, str]]:
    """Blocking problems in the expression fields (empty for plain words without them)."""
    out: List[Dict[str, str]] = []

    def bad(code, fld, msg):
        out.append({"code": code, "field": fld, "message": msg})

    et = word.get("entry_type") or "word"
    if et not in ENTRY_TYPES:
        bad("INVALID_ENTRY_TYPE", "entry_type", f"entry_type must be one of {ENTRY_TYPES}")
        return out
    hw = " ".join(str(word.get("headword") or "").lower().split())
    ph = word.get("phrasal")
    if et == "phrasal_verb":
        if not isinstance(ph, dict):
            bad("MALFORMED_PHRASAL", "phrasal", "a phrasal verb needs verb, particles, transitivity and separable")
        else:
            parts = [ph.get("verb")] + list(ph.get("particles") or [])
            if not all(isinstance(p, str) and p for p in parts) or " ".join(parts).lower() != hw:
                bad("MALFORMED_PHRASAL", "phrasal", "verb + particles must spell the headword")
            elif not set(p.lower() for p in ph.get("particles") or []) <= PARTICLES:
                bad("MALFORMED_PHRASAL", "phrasal", "unknown particle")
            if ph.get("transitivity") not in TRANSITIVITY:
                bad("MALFORMED_PHRASAL", "phrasal.transitivity", f"transitivity must be one of {TRANSITIVITY}")
            sep = ph.get("separable")
            if ph.get("transitivity") == "intransitive" and sep is not None:
                bad("MALFORMED_PHRASAL", "phrasal.separable", "an intransitive phrasal verb has no object to separate")
            if ph.get("transitivity") in ("transitive", "both") and not isinstance(sep, bool):
                bad("MALFORMED_PHRASAL", "phrasal.separable", "say whether the object can go between verb and particle")
        if len(hw.split()) < 2:
            bad("MALFORMED_PHRASAL", "headword", "a phrasal verb has a verb and at least one particle")
    elif ph is not None:
        bad("MALFORMED_PHRASAL", "phrasal", "only phrasal verbs have phrasal grammar")
    items = word.get("practice_items") or {}
    if not isinstance(items, dict) or set(items) - {"particle", "order", "context"}:
        bad("MALFORMED_PRACTICE_ITEM", "practice_items", "practice_items may contain particle, order and context")
    else:
        for k, it in items.items():
            if not _item_ok(it, needs_blank=k in ("particle", "context")):
                bad("MALFORMED_PRACTICE_ITEM", f"practice_items.{k}",
                    "2-4 different options, a valid answer, an explanation and one ____ blank are required")
        if "particle" in items and et != "phrasal_verb":
            bad("MALFORMED_PRACTICE_ITEM", "practice_items.particle", "particle questions are for phrasal verbs")
        ctx = items.get("context")
        if isinstance(ctx, dict) and _item_ok(ctx, needs_blank=True) and et in EXPRESSION_TYPES:
            right = " ".join(ctx["options"][ctx["answer"]].lower().split())
            if right != hw and (not right or not hw or right.split()[-1] != hw.split()[-1]):
                bad("MALFORMED_PRACTICE_ITEM", "practice_items.context", "the right option must be this expression")
    for i, r in enumerate(word.get("regional_notes") or []):
        if not isinstance(r, dict) or r.get("variant") not in VARIANTS or not str(r.get("note") or "").strip():
            bad("MALFORMED_REGIONAL_NOTE", f"regional_notes[{i}]", "a regional note needs a known variant and a note")
    for i, d in enumerate(word.get("dialogue") or []):
        if not isinstance(d, dict) or not str(d.get("speaker") or "").strip() or not str(d.get("text") or "").strip():
            bad("MALFORMED_DIALOGUE", f"dialogue[{i}]", "each dialogue line needs a speaker and text")
    if et in ("idiom", "expression") and (word.get("antonyms") or []):
        bad("FORCED_ANTONYM", "antonyms", "idioms and expressions do not have antonyms")
    return out


def phrasal_summary(word: Dict[str, Any]) -> Optional[str]:
    """One learner-facing line about the grammar, e.g. 'Separable: put it off'."""
    ph = word.get("phrasal")
    if not isinstance(ph, dict):
        return None
    verb, parts = ph.get("verb"), " ".join(ph.get("particles") or [])
    t = ph.get("transitivity")
    if t == "intransitive":
        return "No object: you can't put a noun between the verb and the particle."
    if ph.get("separable") is True:
        return f"Separable: “{verb} it {parts}” or “{verb} {parts} the …”. A pronoun always goes in the middle."
    if ph.get("separable") is False:
        return f"Not separable: the object always comes after “{parts}” (“{verb} {parts} it”)."
    return None


# --------------------------------------------------------------------------- comparisons
def comparison_readiness(c: Dict[str, Any], *, reviewed: bool = False) -> Dict[str, Any]:
    block: List[Dict[str, str]] = []
    warn: List[Dict[str, str]] = []

    def b(code, msg):
        block.append({"code": code, "message": msg})

    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{2,79}", str(c.get("id") or "")):
        b("INVALID_ID", "id must be 3-80 lowercase letters, digits or hyphens")
    if c.get("level") not in CEFR:
        b("INVALID_LEVEL", "level must be A1-C2")
    hws = c.get("headwords")
    if not isinstance(hws, list) or not (2 <= len(hws) <= 4) or len({str(h).lower() for h in hws}) != len(hws):
        b("MALFORMED_HEADWORDS", "2-4 different headwords")
        hws = []
    if not isinstance(c.get("summary"), str) or len(c["summary"].strip()) < 10:
        b("MISSING_SUMMARY", "a short summary of the difference is required")
    items = c.get("items") if isinstance(c.get("items"), list) else []
    if {str(i.get("headword", "")).lower() for i in items if isinstance(i, dict)} != {str(h).lower() for h in hws} or any(
            not isinstance(i, dict) or not all(str(i.get(k) or "").strip() for k in ("meaning", "grammar", "example"))
            for i in items):
        b("MALFORMED_ITEMS", "one item per headword with meaning, grammar and example")
    from content_quality import uses_word
    for i in items:
        if isinstance(i, dict) and i.get("headword") and i.get("example") and \
                not uses_word(str(i["example"]), str(i["headword"]), pos=i.get("part_of_speech")):
            b("EXAMPLE_LACKS_WORD", f"the example for '{i['headword']}' does not use it")
    qs = c.get("questions") if isinstance(c.get("questions"), list) else []
    if len(qs) < 3:
        b("FEW_QUESTIONS", "at least 3 questions")
    for n, q in enumerate(qs):
        if not (isinstance(q, dict) and isinstance(q.get("prompt"), str) and q["prompt"].strip() and _item_ok(q, needs_blank=False)):
            b("MALFORMED_QUESTION", f"question {n + 1}: prompt, 2-4 options, answer and explanation")
    for e in c.get("typical_errors") or []:
        if not isinstance(e, dict) or not e.get("wrong") or not e.get("right") or e.get("wrong") == e.get("right"):
            b("MALFORMED_ERROR", "typical errors need a different wrong and right version")
    for r in c.get("regional_notes") or []:
        if not isinstance(r, dict) or r.get("variant") not in VARIANTS or not str(r.get("note") or "").strip():
            b("MALFORMED_REGIONAL_NOTE", "regional notes need a known variant and a note")
    if c.get("provenance") == "AI_GENERATED" and not reviewed:
        b("AI_NOT_REVIEWED", "AI-generated comparisons need a person's review before publishing")
    if not c.get("typical_errors"):
        warn.append({"code": "NO_TYPICAL_ERRORS", "message": "no typical errors listed"})
    return {"ready": not block, "blocking": block, "warnings": warn}


def comparison_view(c: Dict[str, Any], word_id_by_key: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
    """Learner view: no answers or explanations; headwords linked to published words."""
    keys = word_id_by_key or {}
    return {
        "id": c.get("id"), "title": c.get("title"), "level": c.get("level"), "summary": c.get("summary"),
        "items": [{**{k: i.get(k) for k in ("headword", "meaning", "grammar", "example")},
                   # library records (content_batches/library.py) add these; older rows have none
                   **{k: i[k] for k in ("part_of_speech", "use", "examples", "confusion") if i.get(k)},
                   "word_id": keys.get(str(i.get("headword") or "").lower())}
                  for i in c.get("items") or [] if isinstance(i, dict)],
        "typical_errors": [{"wrong": e.get("wrong"), "right": e.get("right")} for e in c.get("typical_errors") or []
                           if isinstance(e, dict)],
        "questions": [{"prompt": q.get("prompt"), "options": q.get("options")} for q in c.get("questions") or []
                      if isinstance(q, dict)],
        "regional_notes": [{"variant": r.get("variant"), "note": r.get("note")} for r in c.get("regional_notes") or []
                           if isinstance(r, dict)],
    }


def comparison_summary(c: Dict[str, Any]) -> Dict[str, Any]:
    return {"id": c.get("id"), "title": c.get("title"), "level": c.get("level"), "headwords": c.get("headwords"),
            "summary": c.get("summary")}


def score_comparison(c: Dict[str, Any], answers: List[int]) -> Dict[str, Any]:
    qs = [q for q in c.get("questions") or [] if isinstance(q, dict)]
    if len(answers) != len(qs):
        raise ValueError(f"Send one answer per question ({len(qs)})")
    for idx, (a, q) in enumerate(zip(answers, qs)):
        opts = q.get("options") or []
        if isinstance(a, bool) or not isinstance(a, int) or a < 0 or (opts and a >= len(opts)):
            raise ValueError(f"Answer {idx + 1} is out of range")
    res = [{"correct": a == q.get("answer"), "answer": q.get("answer"), "explanation": q.get("explanation")}
           for a, q in zip(answers, qs)]
    return {"results": res, "correct": sum(r["correct"] for r in res), "total": len(qs)}


def comparisons_for(headword: str, comparisons: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    k = " ".join(str(headword or "").lower().split())
    return [comparison_summary(c) for c in comparisons if k in {str(h).lower() for h in c.get("headwords") or []}]
