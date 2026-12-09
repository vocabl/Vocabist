"""Reviewable vocabulary corrections (pure; no I/O).

A correction changes one field of one entry, identified by its canonical key (the stable
identity; ids are never changed). Operations:

    remove_items  {"field", "items": [...]}             drop these values from a list field
    set           {"field", "before", "after"}          replace a value, only if it still equals "before"
    add_note      {"field": "regional_notes", "note": {"variant", "note"}}   append if not present

``plan`` never changes anything: it says, for each correction, whether it would apply, is
already applied, or is skipped because the entry changed since the correction was written
("conflict"). ``apply`` returns a changed copy. Nothing here deletes an entry, changes an id,
or touches learner data.
"""
from __future__ import annotations

import copy
from typing import Any, Dict, List, Optional, Tuple

from vocab_schema import normalize_headword

OPS = ("remove_items", "set", "add_note")
# Fields a correction may change. Identity, status, provenance and review flags are never edited.
EDITABLE_FIELDS = {"synonyms", "antonyms", "related", "confusing_words", "word_family", "exam_relevance",
                   "simple_definition", "common_mistakes", "regional_notes", "headword", "full_name"}


def _norm_list(v: Any) -> List[str]:
    return [x.get("headword") if isinstance(x, dict) else x for x in (v or [])]


def check(c: Dict[str, Any]) -> Optional[str]:
    """None if the correction is well formed, else why not."""
    if c.get("op") not in OPS:
        return f"unknown op {c.get('op')!r}"
    if c.get("field") not in EDITABLE_FIELDS:
        return f"field {c.get('field')!r} may not be corrected"
    if not c.get("canonical_key"):
        return "no canonical_key"
    if c["op"] == "remove_items" and not c.get("items"):
        return "remove_items needs items"
    if c["op"] == "set" and ("before" not in c or "after" not in c):
        return "set needs before and after"
    if c["op"] == "add_note" and not isinstance(c.get("note"), dict):
        return "add_note needs a note"
    if c["field"] == "headword" and normalize_headword(c.get("after")) != normalize_headword(c.get("before")):
        return "a headword correction may only change letter case or spacing (the identity must stay)"
    return None


def outcome(entry: Dict[str, Any], c: Dict[str, Any]) -> str:
    """'apply', 'done' (already applied) or 'conflict' (the entry no longer matches)."""
    f = c["field"]
    if c["op"] == "remove_items":
        cur = [normalize_headword(x) for x in _norm_list(entry.get(f))]
        want = [normalize_headword(x) for x in c["items"]]
        return "apply" if any(w in cur for w in want) else "done"
    if c["op"] == "set":
        cur = entry.get(f)
        if cur == c["after"]:
            return "done"
        return "apply" if cur == c["before"] else "conflict"
    notes = entry.get(f) or []
    return "done" if c["note"] in notes else "apply"


def apply_one(entry: Dict[str, Any], c: Dict[str, Any]) -> Dict[str, Any]:
    out = copy.deepcopy(entry)
    f = c["field"]
    if c["op"] == "remove_items":
        drop = {normalize_headword(x) for x in c["items"]}
        out[f] = [x for x in (out.get(f) or [])
                  if normalize_headword(x.get("headword") if isinstance(x, dict) else x) not in drop]
    elif c["op"] == "set":
        out[f] = copy.deepcopy(c["after"])
    else:
        out[f] = list(out.get(f) or []) + [copy.deepcopy(c["note"])]
    return out


def plan(entries: Dict[str, Dict[str, Any]], corrections: List[Dict[str, Any]]) -> List[Tuple[Dict[str, Any], str]]:
    """entries: canonical_key -> entry. Returns (correction, 'apply'|'done'|'conflict'|'missing'|'invalid: ...')."""
    out = []
    for c in corrections:
        bad = check(c)
        if bad:
            out.append((c, f"invalid: {bad}"))
            continue
        e = entries.get(c["canonical_key"])
        out.append((c, outcome(e, c) if e is not None else "missing"))
    return out


def apply(entries: Dict[str, Dict[str, Any]], corrections: List[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """A copy of entries with every applicable correction applied (conflicts are skipped)."""
    out = dict(entries)
    for c, state in plan(entries, corrections):
        if state == "apply":
            k = c["canonical_key"]
            out[k] = apply_one(out[k], c)
    return out
