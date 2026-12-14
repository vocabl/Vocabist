"""Deterministic normalisation for duplicate detection and hashing.

Nothing here calls a model: the same text always gives the same key, so a re-run never
accepts a record that an earlier run rejected as a duplicate (and vice versa).
"""
from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from typing import Any, FrozenSet, Iterable, Set

_QUOTES = str.maketrans({"’": "'", "‘": "'", "“": '"', "”": '"', "–": "-", "—": "-"})
_NON_WORD = re.compile(r"[^a-z0-9' ]+")
_SPACE = re.compile(r"\s+")
# function words that carry no topic: dropped from title keys so "At the pharmacy" and
# "Going to the pharmacy" compare on what they are about
STOP = frozenset("""a an the at in on to for of and or with your you my our from by into about as is are be
it this that these those up out how what when where can could would should will i we they he she
""".split())


def norm_text(text: Any) -> str:
    t = unicodedata.normalize("NFKD", str(text or "")).translate(_QUOTES)
    t = "".join(ch for ch in t if not unicodedata.combining(ch)).lower()
    t = _NON_WORD.sub(" ", t)
    return _SPACE.sub(" ", t).strip()


def headword_key(text: Any) -> str:
    """The same normalisation as words.canonical_key (lower-cased, whitespace collapsed),
    plus quote folding, so "it's up to you" and "It’s up to you" collide."""
    return _SPACE.sub(" ", unicodedata.normalize("NFKC", str(text or "")).translate(_QUOTES).strip().lower())


def tokens(text: Any) -> list:
    return norm_text(text).split()


def topic_tokens(text: Any) -> FrozenSet[str]:
    return frozenset(_stem(t) for t in tokens(text) if t not in STOP and len(t) > 1)


def _stem(t: str) -> str:
    """A tiny, deterministic stemmer: enough to match booking/booked/books."""
    for suf in ("ing", "ed", "es", "s"):
        if len(t) > len(suf) + 2 and t.endswith(suf):
            return t[: -len(suf)]
    return t


def shingles(text: Any, n: int = 3) -> Set[str]:
    """Word n-grams over the normalised text (whole text for shorter strings)."""
    w = tokens(text)
    if len(w) < n:
        return {" ".join(w)} if w else set()
    return {" ".join(w[i:i + n]) for i in range(len(w) - n + 1)}


def jaccard(a: Iterable[str], b: Iterable[str]) -> float:
    a, b = set(a), set(b)
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def content_hash(record: Any) -> str:
    """SHA-256 of the record without pipeline metadata (keys starting with "_")."""
    if isinstance(record, dict):
        record = {k: v for k, v in record.items() if not str(k).startswith("_")}
    return hashlib.sha256(json.dumps(record, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def slug(text: Any, max_len: int = 70) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", norm_text(text).replace("'", "")).strip("-")
    return s[:max_len].rstrip("-") or "item"
