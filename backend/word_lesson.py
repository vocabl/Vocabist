"""Presentation helpers for the Word Detail lesson. Read-only: they only select and
order data that is already stored on the word; nothing is generated or written."""
from __future__ import annotations

from typing import Any, Dict, Iterable, List

MAX_EXAMPLES = 4
MAX_FAMILY = 8


def _norm(s: Any) -> str:
    return " ".join(str(s or "").split())


def word_examples(w: Dict[str, Any]) -> List[str]:
    """Stored example sentences, de-duplicated, in a stable order:
    the main example, the easy example, then examples from each meaning."""
    out: List[str] = []
    seen = set()

    def add(s: Any):
        t = _norm(s)
        if t and t.lower() not in seen:
            seen.add(t.lower())
            out.append(t)

    add(w.get("example"))
    add(w.get("easy_example"))
    for m in w.get("meanings") or []:
        if isinstance(m, dict):
            for ex in m.get("examples") or []:
                add(ex)
    return out[:MAX_EXAMPLES]


def family_headwords(w: Dict[str, Any]) -> List[str]:
    """Stored word-family members other than the word itself (no forms are derived)."""
    rel = w.get("relations") if isinstance(w.get("relations"), dict) else {}
    raw = w.get("word_family") or rel.get("word_family") or []
    self_key = _norm(w.get("headword")).lower()
    out: List[str] = []
    seen = {self_key}
    for h in raw:
        t = _norm(h)
        if t and t.lower() not in seen:
            seen.add(t.lower())
            out.append(t)
    return out[:MAX_FAMILY]


def resolve_family(headwords: Iterable[str], found: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Attach id / part of speech / definition only from real PUBLISHED words;
    unknown members are returned with nulls (never a guessed part of speech)."""
    by_key = {}
    for f in found:
        if f.get("status", "PUBLISHED") == "PUBLISHED" and f.get("headword"):
            by_key.setdefault(_norm(f["headword"]).lower(), f)
    res = []
    for h in headwords:
        f = by_key.get(h.lower())
        res.append({
            "headword": h,
            "id": f.get("id") if f else None,
            "part_of_speech": f.get("part_of_speech") if f else None,
            "simple_definition": f.get("simple_definition") if f else None,
            "cefr": f.get("cefr") if f else None,
        })
    return res
