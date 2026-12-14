"""Duplicate detection: exact keys first, then near-duplicates.

Per kind the *identity key* is what makes two records the same learning item:

    scenario    normalised title (and the id)
    comparison  the sorted set of normalised headwords
    word        words.canonical_key of the headword (phrasal verbs, idioms, expressions)
    drill       focus kind + normalised target text (+ the pair, for minimal pairs)
    listening   normalised title

Near-duplicates are flagged when the topic words of the title overlap strongly (Jaccard on
stemmed content words) or the body text shares many word 3-grams. A near-duplicate of an
*existing* record (v1 library, older curated content, earlier accepted batches) is rejected; the
thresholds are deliberately conservative so that "Returning shoes" and "Returning a jacket"
both survive (different practice), while "Checking in at a hotel" and "Hotel check-in" do not.

An optional semantic pass (embedding cosine, the existing semantic_embedding route) can be
added by the runner; this module stays deterministic.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

from content_pipeline import normalize as nz

TITLE_NEAR = 0.8          # topic-word Jaccard of titles
BODY_NEAR = 0.55          # 3-gram Jaccard of the main text


def identity(kind: str, r: Dict[str, Any]) -> str:
    if kind == "scenario":
        return "t:" + nz.norm_text(r.get("title"))
    if kind == "listening":
        return "t:" + nz.norm_text(r.get("title"))
    if kind == "comparison":
        return "h:" + "|".join(sorted(nz.headword_key(h) for h in r.get("headwords") or []))
    if kind == "word":
        # punctuation does not make a different entry ("What's up?" = "what's up"): the words id is a
        # slug of the headword, so these would also collide in the table
        return "w:" + nz.slug(nz.headword_key(r.get("headword")), 100)
    if kind == "drill":
        extra = "|".join(nz.norm_text(p) for p in (r.get("pair") or []))
        return f"d:{r.get('focus')}:{nz.norm_text(r.get('text'))}:{extra}"
    raise ValueError(kind)


def body(kind: str, r: Dict[str, Any]) -> str:
    if kind == "scenario":
        return " ".join([r.get("context") or ""] + [d.get("text", "") for d in r.get("dialogue") or []])
    if kind == "listening":
        return " ".join(t.get("text", "") for t in r.get("transcript") or [])
    if kind == "comparison":
        return r.get("summary") or ""
    if kind == "word":
        return " ".join([r.get("simple_definition") or "", r.get("example") or ""])
    if kind == "drill":
        return r.get("text") or ""
    return ""


def title_of(kind: str, r: Dict[str, Any]) -> str:
    return str(r.get("title") or r.get("headword") or r.get("text") or "")


@dataclass
class Index:
    kind: str
    keys: Dict[str, str] = field(default_factory=dict)            # identity -> record id / label
    ids: Set[str] = field(default_factory=set)
    titles: List[Tuple[frozenset, str]] = field(default_factory=list)
    bodies: List[Tuple[Set[str], str]] = field(default_factory=list)

    def add(self, r: Dict[str, Any], label: Optional[str] = None) -> None:
        label = label or str(r.get("id") or title_of(self.kind, r))
        self.keys[identity(self.kind, r)] = label
        if r.get("id"):
            self.ids.add(str(r["id"]))
        if self.kind in ("scenario", "listening"):
            self.titles.append((nz.topic_tokens(r.get("title")), label))
        b = nz.shingles(body(self.kind, r))
        if len(b) >= 8:
            self.bodies.append((b, label))

    def check(self, r: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """None if new; otherwise {reason, match, score}."""
        if r.get("id") and str(r["id"]) in self.ids:
            return {"reason": "same_id", "match": str(r["id"]), "score": 1.0}
        key = identity(self.kind, r)
        if key in self.keys:
            return {"reason": "same_identity", "match": self.keys[key], "score": 1.0}
        if self.kind in ("scenario", "listening"):
            t = nz.topic_tokens(r.get("title"))
            if len(t) >= 2:
                for other, label in self.titles:
                    s = nz.jaccard(t, other)
                    if s >= TITLE_NEAR:
                        return {"reason": "near_title", "match": label, "score": round(s, 3)}
        b = nz.shingles(body(self.kind, r))
        if len(b) >= 8:
            for other, label in self.bodies:
                s = nz.jaccard(b, other)
                if s >= BODY_NEAR:
                    return {"reason": "near_text", "match": label, "score": round(s, 3)}
        return None


def build(kind: str, records: Iterable[Dict[str, Any]]) -> Index:
    ix = Index(kind)
    for r in records:
        ix.add(r)
    return ix


def brief_key(kind: str, brief: Dict[str, Any]) -> str:
    """Identity of a brainstormed brief, before any record exists."""
    if kind in ("scenario", "listening"):
        return "t:" + nz.norm_text(brief.get("title"))
    if kind == "comparison":
        return "h:" + "|".join(sorted(nz.headword_key(h) for h in brief.get("headwords") or []))
    if kind == "word":
        return "w:" + nz.slug(nz.headword_key(brief.get("headword")), 100)
    if kind == "drill":
        extra = "|".join(nz.norm_text(p) for p in (brief.get("pair") or []))
        return f"d:{brief.get('focus')}:{nz.norm_text(brief.get('text'))}:{extra}"
    raise ValueError(kind)
