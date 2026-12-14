"""Real-world English and Easily Confused Words library (first edition, AI-assisted drafts).

Every record here is a draft for editorial review. Imported records start in REVIEW with
provenance AI_GENERATED and reach learners only after an administrator reviews and publishes
them (admin_routes: /api/admin/library/*, the scenario and comparison publish gates). No record
claims editor verification, dictionary citations or recordings.

Records are plain dicts in the shapes the API already stores (tables ``scenarios`` and
``word_comparisons``, migrations 022/023). The compact builders below only save typing:

    S(id, title, category, level, objective, context, dialogue, questions, vocabulary,
      expressions, reply, regional=(), writing=None)
    C(id, level, items, summary, errors, questions, regional=())

Questions are written with the right option first; ``_rotate`` then moves it to a position that
depends on the record id and question number, so answers are spread across positions
(deterministic: the same content always gives the same order).
"""
from __future__ import annotations

from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

# the first edition (the 249 records imported in run 49227503197) carried "library-2026-12-v1" in
# its audit rows; the registry now holds the second edition too, so new imports say v2
LIBRARY_VERSION_V1 = "library-2026-12-v1"
LIBRARY_VERSION = "library-2026-12-v2"
PROVENANCE = "AI_GENERATED"


def _rotate(record_id: str, questions: List[Dict[str, Any]], step: int) -> List[Dict[str, Any]]:
    out = []
    for i, q in enumerate(questions):
        opts = list(q["options"])
        n = len(opts)
        k = (sum(ord(c) for c in record_id) + step * i) % n
        rotated = opts[k:] + opts[:k]
        out.append({**q, "options": rotated, "answer": rotated.index(opts[0])})
    return out


def _dialogue(text: str) -> List[Dict[str, str]]:
    lines = []
    for raw in text.strip().splitlines():
        raw = raw.strip()
        if not raw:
            continue
        speaker, _, said = raw.partition(":")
        lines.append({"speaker": speaker.strip(), "text": said.strip()})
    return lines


def S(sid: str, title: str, category: str, level: str, objective: str, context: str, dialogue: str,
      questions: Sequence[Tuple[str, str, Sequence[str], str]], vocabulary: Sequence[Tuple[str, str]],
      expressions: Sequence[str], reply: Tuple[str, str, str, str],
      regional: Iterable[Tuple[str, str]] = (), writing: Optional[str] = None) -> Dict[str, Any]:
    """A situation. questions: (type, prompt, [right, wrong...], explanation).
    reply: (turn the learner answers, task prompt, target expression, model answer)."""
    qs = [{"type": t, "prompt": p, "options": list(o), "explanation": e} for t, p, o, e in questions]
    turn, prompt, target, model = reply
    return {
        "id": sid, "title": title, "category": category, "level": level, "objective": objective, "context": context,
        "dialogue": _dialogue(dialogue), "questions": _rotate(sid, qs, 7),
        "vocabulary": [{"headword": h, "note": n} for h, n in vocabulary],
        "key_expressions": [e.lower() for e in expressions],
        "regional_notes": [{"variant": v, "note": n} for v, n in regional],
        "writing_task": {"prompt": writing or f"In two or three sentences, write what you would say in this situation. Use “{target}”."},
        "response_tasks": [{"turn": turn, "prompt": prompt, "target": target, "model_answer": model}],
    }


def I(headword: str, pos: str, meaning: str, use: str, grammar: str, examples: Sequence[str],
      kind: Optional[str] = None) -> Dict[str, Any]:
    """One word in a comparison. kind="spelling" marks a spelling/sound confusion."""
    item = {"headword": headword, "part_of_speech": pos, "meaning": meaning, "use": use, "grammar": grammar,
            "example": examples[0], "examples": list(examples)}
    if kind:
        item["confusion"] = kind
    return item


def _title(heads: Sequence[str]) -> str:
    q = [f"“{h}”" for h in heads]
    return (", ".join(q[:-1]) + " or " + q[-1] + "?") if len(q) > 1 else q[0] + "?"


def C(cid: str, level: str, items: Sequence[Dict[str, Any]], summary: str,
      errors: Sequence[Tuple[str, str]], questions: Sequence[Tuple[str, Sequence[str], str]],
      regional: Iterable[Tuple[str, str]] = (), title: Optional[str] = None) -> Dict[str, Any]:
    """A comparison set. questions: (prompt with ____, [right, wrong...], explanation)."""
    heads = [i["headword"] for i in items]
    qs = [{"prompt": p, "options": list(o), "explanation": e} for p, o, e in questions]
    return {
        "id": cid, "title": title or _title(heads), "level": level, "headwords": heads,
        "summary": summary, "items": list(items),
        "typical_errors": [{"wrong": w, "right": r} for w, r in errors],
        "questions": _rotate(cid, qs, 3),
        "regional_notes": [{"variant": v, "note": n} for v, n in regional],
    }


COMPARISON_CATEGORIES = {
    "verbs": "Verbs", "nouns": "Nouns", "adjectives": "Adjectives", "adverbs": "Adverbs",
    "prepositions": "Prepositions", "expressions": "Similar expressions", "spelling_usage": "Spelling and usage",
}
_POS_CATEGORY = {"verb": "verbs", "noun": "nouns", "adjective": "adjectives", "adverb": "adverbs",
                 "preposition": "prepositions", "expression": "expressions", "phrasal verb": "expressions"}


def comparison_category(c: Dict[str, Any]) -> str:
    """Category from the items: a spelling/sound confusion, else the shared part of speech, else
    spelling and usage (different parts of speech, such as affect / effect)."""
    items = [i for i in c.get("items") or [] if isinstance(i, dict)]
    if any(i.get("confusion") == "spelling" for i in items):
        return "spelling_usage"
    cats = {_POS_CATEGORY.get(str(i.get("part_of_speech") or "").lower()) for i in items}
    cats.discard(None)
    if len(cats) == 1:
        return cats.pop()
    if not cats:
        # older records have no part of speech: read it from the grammar line
        g = " ".join(str(i.get("grammar") or "") for i in items).lower()
        if any(w in g for w in ("someone", "something", "verb")):
            return "verbs"
    return "spelling_usage"
