"""Discover overview: CEFR level counts, per-topic progress and a short list of
recommended words, all derived from published vocabulary and the student's
existing progress. No new recommendation model: words are ranked with the same
rule the daily mission uses (academic importance, then frequency).
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Optional

CEFR_LEVELS = ["A1", "A2", "B1", "B2", "C1", "C2"]
LEVEL_NAMES = {
    "A1": "Beginner", "A2": "Elementary", "B1": "Intermediate",
    "B2": "Upper intermediate", "C1": "Advanced", "C2": "Proficient",
}
RECOMMEND_LIMIT = 6


def _ts(v: Any) -> float:
    if isinstance(v, datetime):
        return (v if v.tzinfo else v.replace(tzinfo=timezone.utc)).timestamp()
    if isinstance(v, str):
        try:
            return datetime.fromisoformat(v.replace("Z", "+00:00")).timestamp()
        except ValueError:
            return 0.0
    return 0.0


def _rank(w: Dict[str, Any]):
    return (-(w.get("academic_importance") or 0), -(w.get("frequency") or 0), w.get("headword") or "")


def _card(w: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "id": w["id"], "headword": w.get("headword"), "cefr": w.get("cefr"),
        "part_of_speech": w.get("part_of_speech"), "simple_definition": w.get("simple_definition"),
        "topic": w.get("topic"),
        "phonetic": w.get("phonetic"),
        "phonetic_us": w.get("phonetic_us"),
        "phonetic_uk": w.get("phonetic_uk"),
    }


def build_discover_overview(
    profile: Dict[str, Any],
    published: Iterable[Dict[str, Any]],
    progresses: Iterable[Dict[str, Any]],
    topics: Iterable[Dict[str, Any]],
    exams: Iterable[Dict[str, Any]],
    saved_ids: Optional[Iterable[str]] = None,
) -> Dict[str, Any]:
    published = [w for w in published if w.get("id")]
    by_id = {w["id"]: w for w in published}
    progresses = [p for p in progresses if p.get("word_id")]
    seen = {p["word_id"] for p in progresses}
    saved = set(saved_ids or [])

    # --- levels: real published counts ------------------------------------
    counts = {lvl: 0 for lvl in CEFR_LEVELS}
    for w in published:
        c = (w.get("cefr") or "").upper()
        if c in counts:
            counts[c] += 1
    student_level = (profile.get("level") or "").upper() or None
    if student_level not in counts:
        student_level = None
    levels = [{"cefr": l, "name": LEVEL_NAMES[l], "word_count": counts[l], "is_student_level": l == student_level}
              for l in CEFR_LEVELS]

    # --- per-topic progress (only for topics the student has started) -------
    topic_names = {t.get("slug"): t.get("name") for t in topics}
    tp: Dict[str, Dict[str, Any]] = {}
    for p in progresses:
        w = by_id.get(p["word_id"])
        t = w.get("topic") if w else None
        if not t:
            continue
        e = tp.setdefault(t, {"practised": 0, "mastered": 0, "last": 0.0})
        e["practised"] += 1
        if p.get("status") == "MASTERED":
            e["mastered"] += 1
        e["last"] = max(e["last"], _ts(p.get("last_reviewed_at")) or _ts(p.get("updated_at")))
    topic_totals: Dict[str, int] = {}
    for w in published:
        if w.get("topic"):
            topic_totals[w["topic"]] = topic_totals.get(w["topic"], 0) + 1
    topic_progress = {t: {"practised": e["practised"], "mastered": e["mastered"]} for t, e in tp.items()}

    # Most recently studied topic that still has unseen published words.
    continue_topic = None
    for t, e in sorted(tp.items(), key=lambda kv: -kv[1]["last"]):
        total = topic_totals.get(t, 0)
        if t in topic_names and total > e["practised"]:
            continue_topic = {"slug": t, "name": topic_names[t], "practised": e["practised"], "total": total}
            break

    # --- exams: only the student's own exam is featured ----------------------
    exam_slug = profile.get("exam_slug")
    active_exam = None
    for ex in exams:
        if ex.get("slug") == exam_slug:
            words = [w for w in published if exam_slug in (w.get("exam_relevance") or [])]
            active_exam = {
                "slug": exam_slug, "name": ex.get("name"),
                "word_count": len(words),
                "practised": sum(1 for w in words if w["id"] in seen),
            }
            break

    # --- recommended words ---------------------------------------------------
    unseen = [w for w in published if w["id"] not in seen and w["id"] not in saved]
    reason = None
    picks: List[Dict[str, Any]] = []
    if active_exam:
        pool = [w for w in unseen if exam_slug in (w.get("exam_relevance") or [])]
        if student_level:
            at_level = [w for w in pool if (w.get("cefr") or "").upper() == student_level]
            pool = at_level or pool
        picks = sorted(pool, key=_rank)[:RECOMMEND_LIMIT]
        if picks:
            reason = f"For your {active_exam['name']} preparation"
    if not picks and student_level:
        picks = sorted([w for w in unseen if (w.get("cefr") or "").upper() == student_level], key=_rank)[:RECOMMEND_LIMIT]
        if picks:
            reason = f"New words at your level ({student_level})"
    if not picks and continue_topic:
        picks = sorted([w for w in unseen if w.get("topic") == continue_topic["slug"]], key=_rank)[:RECOMMEND_LIMIT]
        if picks:
            reason = f"More from {continue_topic['name']}"

    return {
        "levels": levels,
        "student_level": student_level,
        "topic_progress": topic_progress,
        "continue_topic": continue_topic,
        "active_exam": active_exam,
        "recommended": {"reason": reason, "words": [_card(w) for w in picks]},
        "published_total": len(published),
    }


# --------------------------------------------------------------------------- #
# Personal suggestions: every word comes with the reason it was picked.
SUGGEST_LIMIT = 8
_ANCHORS = 6           # recent words whose relations are explored
_PER_SOURCE = {"connected": 4, "reading": 3}
_RELATION_REASON = {
    "synonyms": "Similar in meaning to “{hw}”",
    "antonyms": "The opposite of “{hw}”",
    "confusing_words": "Often confused with “{hw}”",
    "related": "Connected to “{hw}”",
}


def _key(h: Any) -> str:
    return " ".join(str(h or "").lower().split())


def _relation_entries(w: Dict[str, Any], field: str) -> List[Dict[str, Any]]:
    rels = w.get("relations") if isinstance(w.get("relations"), dict) else {}
    out = []
    for e in rels.get(field) or []:
        if isinstance(e, dict) and (e.get("ref") or e.get("headword")):
            out.append(e)
        elif isinstance(e, str) and e.strip():
            out.append({"headword": e})
    return out


def build_suggestions(
    profile: Dict[str, Any],
    published: Iterable[Dict[str, Any]],
    progresses: Iterable[Dict[str, Any]],
    saved_ids_recent_first: Optional[Iterable[str]] = None,
    read_articles: Optional[Iterable[Dict[str, Any]]] = None,
    limit: int = SUGGEST_LIMIT,
) -> List[Dict[str, Any]]:
    """New published words for this student, each with a `reason`:
    1. connected: synonyms/opposites/confusables of words they recently practised or saved;
    2. reading: vocabulary notes of articles they finished (most recent first);
    3. level: unseen words at their CEFR level.
    Words already practised or saved are never suggested. Pure and deterministic."""
    published = [w for w in published if w.get("id")]
    by_id = {w["id"]: w for w in published}
    by_key = {_key(w.get("headword")): w for w in published}
    progresses = [p for p in progresses if p.get("word_id")]
    saved = list(dict.fromkeys(saved_ids_recent_first or []))
    known = {p["word_id"] for p in progresses} | set(saved)
    out: List[Dict[str, Any]] = []
    taken = set()

    def add(w: Optional[Dict[str, Any]], source: str, reason: str, via: Optional[Dict[str, Any]] = None) -> bool:
        if not w or w["id"] in known or w["id"] in taken or len(out) >= limit:
            return False
        taken.add(w["id"])
        item = {**_card(w), "source": source, "reason": reason}
        if via:
            item["via"] = via
        out.append(item)
        return True

    # 1. connected words: anchors = recently practised (newest first), then saved
    recent = sorted(progresses, key=lambda p: -(_ts(p.get("last_reviewed_at")) or _ts(p.get("updated_at"))))
    anchors: List[tuple] = []
    for p in recent:
        if p["word_id"] in by_id:
            anchors.append((by_id[p["word_id"]], "practised"))
    for sid in saved:
        if sid in by_id and all(a[0]["id"] != sid for a in anchors):
            anchors.append((by_id[sid], "saved"))
    n = 0
    for anchor, how in anchors[:_ANCHORS]:
        for field in ("antonyms", "synonyms", "confusing_words", "related"):
            for e in _relation_entries(anchor, field):
                target = by_id.get(e.get("ref")) or by_key.get(_key(e.get("headword")))
                if target and target["id"] == anchor["id"]:
                    continue
                reason = _RELATION_REASON[field].format(hw=anchor.get("headword")) + \
                    (", which you practised" if how == "practised" else ", which you saved")
                if add(target, "connected", reason, {"id": anchor["id"], "headword": anchor.get("headword"),
                                                     "relation": field}):
                    n += 1
                if n >= _PER_SOURCE["connected"]:
                    break
            if n >= _PER_SOURCE["connected"]:
                break
        if n >= _PER_SOURCE["connected"]:
            break

    # 2. vocabulary from finished articles
    n = 0
    for art in read_articles or []:
        for v in art.get("vocabulary") or []:
            if n >= _PER_SOURCE["reading"]:
                break
            if isinstance(v, dict) and add(by_key.get(_key(v.get("headword"))), "reading",
                                           f"From “{art.get('title')}”, which you read",
                                           {"article_id": art.get("id"), "title": art.get("title")}):
                n += 1

    # 3. fill with unseen words at the student's level
    level = (profile.get("level") or "").upper()
    if level in CEFR_LEVELS:
        for w in sorted((w for w in published if (w.get("cefr") or "").upper() == level), key=_rank):
            add(w, "level", f"New at your level ({level})")
    return out
