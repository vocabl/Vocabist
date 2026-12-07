"""Personal vocabulary knowledge graph (pure, deterministic).

Connects the editorial word relationships (the canonical ``relations`` block and word
families) with the learner's own state. Learner state is derived only from existing data:
``user_word_progress`` (status, recent results, FSRS due date), saved words and word views.
There is no second mastery system.

Every edge has a type and a source:
  editorial  stored on the word by its author or reviewer (synonyms, antonyms, often
             confused, related, word family)
  topic      both words carry the same topic label
Targets are resolved against PUBLISHED words only; anything else is dropped (counted as
``unresolved``), so unpublished vocabulary is never exposed. Nothing is inferred or invented.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

from vocab_schema import normalize_headword

# --------------------------------------------------------------------------- learner state
STATES = ("new", "discovered", "saved", "learning", "struggling", "approaching_mastery",
          "mastered", "maintenance")
STATE_LABELS = {
    "new": "Not met yet",
    "discovered": "Looked at",
    "saved": "Saved",
    "learning": "Learning",
    "struggling": "Needs work",
    "approaching_mastery": "Almost mastered",
    "mastered": "Mastered",
    "maintenance": "Mastered, review due",
}


def _aware(v: Any) -> Optional[datetime]:
    if isinstance(v, datetime):
        return v if v.tzinfo else v.replace(tzinfo=timezone.utc)
    if isinstance(v, str) and v:
        try:
            d = datetime.fromisoformat(v.replace("Z", "+00:00"))
            return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
        except ValueError:
            return None
    return None


def learner_state(progress: Optional[Dict[str, Any]], saved: bool, viewed: bool, now: datetime) -> str:
    """One state per word from existing progress (status, recent answers, FSRS due date)."""
    if progress and int(progress.get("times_seen") or 0) > 0:
        status = progress.get("status")
        recent = list(progress.get("recent_results") or [])
        if status == "MASTERED":
            nr = _aware(progress.get("next_review_at"))
            return "maintenance" if nr and nr <= now else "mastered"
        if recent[-3:].count(0) >= 2 or (recent[-1:] == [0] and int(progress.get("times_wrong") or 0) >= 2):
            return "struggling"
        if status == "RECALLING":
            return "approaching_mastery"
        return "learning"
    if saved:
        return "saved"
    return "discovered" if viewed else "new"


# --------------------------------------------------------------------------- relationships
# Order = display order and conflict priority. A word listed as both similar and opposite
# is a data error: it is dropped from both and reported, not guessed.
EDITORIAL_TYPES = ("synonyms", "antonyms", "confusing_words", "related", "word_family")
TYPE_LABELS = {
    "synonyms": "Similar meaning",
    "antonyms": "Opposite meaning",
    "confusing_words": "Often confused",
    "related": "Related ideas",
    "word_family": "Same word family",
    "topic": "Same topic",
}
TYPE_REASON = {
    "synonyms": "“{a}” and “{b}” have a similar meaning.",
    "near_synonym": "“{b}” is close in meaning to “{a}” but not always interchangeable.",
    "antonyms": "“{b}” means the opposite of “{a}”.",
    "confusing_words": "Learners often mix up “{a}” and “{b}”; compare them before you practise.",
    "related": "“{b}” is connected to the meaning of “{a}”.",
    "word_family": "“{b}” is built from the same root as “{a}”.",
    "topic": "Both words are in the {topic} topic.",
}
TOPIC_LIMIT = 6


def _entries(word: Dict[str, Any], field: str) -> List[Tuple[Optional[str], str]]:
    """(ref, headword) pairs from the canonical relations block, else the legacy list."""
    return [(ref, hw) for ref, hw, _ in _entries_full(word, field)]


def _entries_full(word: Dict[str, Any], field: str) -> List[Tuple[Optional[str], str, bool]]:
    """(ref, headword, approximate). `approximate` marks a reviewed near-synonym."""
    out: List[Tuple[Optional[str], str, bool]] = []
    rels = word.get("relations") if isinstance(word.get("relations"), dict) else {}
    raw = rels.get(field) if field in rels else word.get(field)
    for e in raw or []:
        if isinstance(e, dict):
            hw, ref, approx = e.get("headword"), e.get("ref"), e.get("approximate") is True
        else:
            hw, ref, approx = e, None, False
        if isinstance(hw, str) and hw.strip():
            out.append((ref if isinstance(ref, str) else None, hw.strip(), approx))
    return out


def resolve_edges(word: Dict[str, Any], published_by_id: Dict[str, Dict[str, Any]],
                  published_by_key: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    """Validated editorial edges of one word.

    Returns {"edges": {type: [target word]}, "issues": {code: count}} where issues are
    self_reference, duplicate, unresolved (target missing or unpublished) and
    conflicting_type (same target under two incompatible types)."""
    self_id = word.get("id")
    self_key = normalize_headword(word.get("headword"))
    issues = {"self_reference": 0, "duplicate": 0, "unresolved": 0, "conflicting_type": 0}
    found: Dict[str, List[str]] = {t: [] for t in EDITORIAL_TYPES}
    first_type: Dict[str, str] = {}
    targets: Dict[str, Dict[str, Any]] = {}
    near: Set[str] = set()
    for t in EDITORIAL_TYPES:
        for ref, hw, approx in _entries_full(word, t):
            key = normalize_headword(hw)
            if not key or key == self_key or (ref and ref == self_id):
                issues["self_reference"] += 1
                continue
            target = (published_by_id.get(ref) if ref else None) or published_by_key.get(key)
            if not target:
                issues["unresolved"] += 1
                continue
            tid = target["id"]
            if tid == self_id:
                issues["self_reference"] += 1
                continue
            if tid in found[t]:
                issues["duplicate"] += 1
                continue
            if tid in first_type:
                pair = {first_type[tid], t}
                if pair == {"synonyms", "antonyms"}:
                    issues["conflicting_type"] += 1
                    found[first_type[tid]] = [x for x in found[first_type[tid]] if x != tid]
                    first_type[tid] = "conflict"
                    continue
                issues["duplicate"] += 1          # keep the stronger (earlier) type only
                continue
            first_type[tid] = t
            targets[tid] = target
            found[t].append(tid)
            if approx and t == "synonyms":
                near.add(tid)
    edges = {t: [targets[i] for i in ids] for t, ids in found.items() if ids}
    return {"edges": edges, "issues": issues, "near_synonyms": near}


def graph_integrity(words: Iterable[Dict[str, Any]]) -> Dict[str, Any]:
    """Issue counts over a set of published words (for admin and tests), plus asymmetric
    antonym pairs (A lists B as opposite but B lists A as similar)."""
    words = [w for w in words if w.get("id")]
    by_id = {w["id"]: w for w in words}
    by_key = {normalize_headword(w.get("headword")): w for w in words}
    total = {"self_reference": 0, "duplicate": 0, "unresolved": 0, "conflicting_type": 0}
    edges_by_word: Dict[str, Dict[str, List[str]]] = {}
    for w in words:
        r = resolve_edges(w, by_id, by_key)
        for k, v in r["issues"].items():
            total[k] += v
        edges_by_word[w["id"]] = {t: [x["id"] for x in xs] for t, xs in r["edges"].items()}
    contradictions = 0
    for a, e in edges_by_word.items():
        for b in e.get("antonyms", []):
            if a in edges_by_word.get(b, {}).get("synonyms", []):
                contradictions += 1
    family_self = sum(1 for w in words
                      if normalize_headword(w.get("headword")) in {normalize_headword(f) for f in (w.get("word_family") or [])
                                                                   if isinstance(f, str)})
    return {**total, "contradicting_pairs": contradictions, "family_includes_word": family_self,
            "words": len(words), "edges": sum(len(v) for e in edges_by_word.values() for v in e.values())}


# --------------------------------------------------------------------------- per-word view
def _node(w: Dict[str, Any], state: str) -> Dict[str, Any]:
    return {"id": w["id"], "headword": w.get("headword"), "cefr": w.get("cefr"),
            "part_of_speech": w.get("part_of_speech"), "simple_definition": w.get("simple_definition"),
            "state": state, "state_label": STATE_LABELS[state]}


def word_connections(word: Dict[str, Any], published: Iterable[Dict[str, Any]],
                     progress_by_id: Dict[str, Dict[str, Any]], saved_ids: Set[str],
                     viewed_ids: Set[str], now: datetime,
                     topic_names: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
    """Everything the connections screen shows for one word and one learner."""
    published = [w for w in published if w.get("id")]
    by_id = {w["id"]: w for w in published}
    by_key = {normalize_headword(w.get("headword")): w for w in published}

    def state(wid: str) -> str:
        return learner_state(progress_by_id.get(wid), wid in saved_ids, wid in viewed_ids, now)

    r = resolve_edges(word, by_id, by_key)
    a = word.get("headword") or ""
    groups: List[Dict[str, Any]] = []
    shown: Set[str] = {word.get("id")}
    for t in EDITORIAL_TYPES:
        items = []
        for target in r["edges"].get(t, []):
            n = _node(target, state(target["id"]))
            near = t == "synonyms" and target["id"] in r["near_synonyms"]
            n["reason"] = TYPE_REASON["near_synonym" if near else t].format(a=a, b=target.get("headword"))
            if near:
                n["near_synonym"] = True
            items.append(n)
            shown.add(target["id"])
        if items:
            groups.append({"type": t, "label": TYPE_LABELS[t], "source": "editorial", "items": items})

    topic = word.get("topic")
    if topic:
        name = (topic_names or {}).get(topic, topic)
        same = [w for w in published if w.get("topic") == topic and w["id"] not in shown]
        # most useful first: words being learned or struggled with, then new ones, then mastered
        order = {"struggling": 0, "learning": 1, "approaching_mastery": 2, "saved": 3, "discovered": 4,
                 "new": 5, "maintenance": 6, "mastered": 7}
        same.sort(key=lambda w: (order[state(w["id"])], w.get("cefr") or "Z", w.get("headword") or ""))
        items = []
        for w in same[:TOPIC_LIMIT]:
            n = _node(w, state(w["id"]))
            n["reason"] = TYPE_REASON["topic"].format(topic=name)
            items.append(n)
        if items:
            groups.append({"type": "topic", "label": f"{TYPE_LABELS['topic']}: {name}", "source": "topic",
                           "items": items})

    colls = [c for c in (word.get("collocations") or []) if isinstance(c, str) and c.strip()][:6]
    counts: Dict[str, int] = {s: 0 for s in STATES}
    for g in groups:
        for it in g["items"]:
            counts[it["state"]] += 1
    nxt = next((it for g in groups for it in g["items"] if it["state"] in ("new", "discovered", "saved")), None)
    return {
        "word": {**_node(word, state(word["id"])), "topic": topic},
        "groups": groups,
        "collocations": colls,
        "state_counts": counts,
        "suggested_next": nxt,
        "unresolved": r["issues"]["unresolved"],
    }
