"""Personalised reading (pure, deterministic).

Ranks published articles for one learner and separates an article's vocabulary into words
they know, are learning, and have not met. Inputs are existing data only: the learner's CEFR
level, learning goals, word progress, saved words and finished articles (article_completed).
Words found in an article are matched only to PUBLISHED dictionary words; nothing is added
to the dictionary and nothing changes progress.
"""
from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List, Optional, Set

from content_quality import uses_word
from practice_engine import word_forms
from vocab_schema import normalize_headword

CEFR = ["A1", "A2", "B1", "B2", "C1", "C2"]
KNOWN = {"RECALLING", "MASTERED"}
MAX_NEW_COMFORTABLE = 6          # more unknown words than this makes a text hard going
TOKEN = re.compile(r"[a-z]+(?:'[a-z]+)?")


def _lvl(v: Any) -> Optional[int]:
    return CEFR.index(v) if isinstance(v, str) and v in CEFR else None


def word_status(p: Optional[Dict[str, Any]]) -> str:
    if not p or int(p.get("times_seen") or 0) <= 0:
        return "new"
    return "known" if p.get("status") in KNOWN else "learning"


def article_words(article: Dict[str, Any], published: Iterable[Dict[str, Any]],
                  prog_by_id: Dict[str, Dict[str, Any]], saved_ids: Set[str]) -> Dict[str, Any]:
    """Published words that occur in the article (vocabulary notes first, then the text),
    grouped by the learner's status. Each word appears once."""
    published = [w for w in published if w.get("id") and w.get("headword")]
    by_key = {normalize_headword(w["headword"]): w for w in published}
    notes = {normalize_headword(v.get("headword")): v.get("note") for v in article.get("vocabulary") or []
             if isinstance(v, dict) and v.get("headword")}
    text = " ".join([article.get("title") or "", article.get("body") or ""]).lower()
    tokens = set(TOKEN.findall(text))
    found: List[Dict[str, Any]] = []
    seen: Set[str] = set()

    def add(w, source):
        if w["id"] in seen:
            return
        seen.add(w["id"])
        st = word_status(prog_by_id.get(w["id"]))
        found.append({"id": w["id"], "headword": w["headword"], "cefr": w.get("cefr"),
                      "entry_type": w.get("entry_type") or "word",
                      "simple_definition": w.get("simple_definition"), "status": st,
                      "saved": w["id"] in saved_ids, "source": source,
                      "note": notes.get(normalize_headword(w["headword"]))})

    for key in notes:
        if key in by_key:
            add(by_key[key], "note")
    for w in published:
        hw = w["headword"].lower()
        if " " in hw:
            if uses_word(text, hw):       # also "gave it up", "looking forward to"
                add(w, "text")
        elif any(f in tokens for f in word_forms(hw)):
            add(w, "text")
    groups = {s: [x for x in found if x["status"] == s] for s in ("new", "learning", "known")}
    groups["expressions"] = [x for x in found if x["entry_type"] != "word"]
    practise = [x["id"] for x in groups["new"] + groups["learning"]][:8]
    return {**groups, "practice_ids": practise,
            "practice_href": f"/session?source=list&ref={','.join(practise)}" if practise else None,
            "unlinked_notes": [{"headword": v.get("headword"), "note": v.get("note")}
                               for v in article.get("vocabulary") or []
                               if isinstance(v, dict) and normalize_headword(v.get("headword")) not in by_key]}


def recommend_articles(articles: Iterable[Dict[str, Any]], published: Iterable[Dict[str, Any]],
                       prog_by_id: Dict[str, Dict[str, Any]], level: Optional[str],
                       goal_topics: List[str], read_ids: Set[str], limit: int = 3) -> List[Dict[str, Any]]:
    """Unread published articles, best first, each with the reasons it was chosen."""
    lv = _lvl(level)
    published = list(published)
    out = []
    for a in articles:
        if (a.get("status") or "PUBLISHED") != "PUBLISHED" or a.get("id") in read_ids:
            continue
        al = _lvl(a.get("level"))
        words = article_words(a, published, prog_by_id, set())
        n_new, n_learning = len(words["new"]), len(words["learning"])
        reasons: List[str] = []
        if lv is None or al is None:
            fit = 1
        elif al == lv:
            fit = 0
            reasons.append(f"At your level ({level})")
        elif al == lv + 1:
            fit = 0
            reasons.append(f"One step above your level ({a.get('level')}): a good stretch")
        elif al == lv - 1:
            fit = 1
            reasons.append(f"Slightly easier ({a.get('level')}): comfortable reading practice")
        else:
            fit = 3 + abs(al - lv)
        topic = a.get("topic") in goal_topics
        if topic:
            reasons.append("Matches your learning goals")
        if n_learning:
            reasons.append(f"Uses {n_learning} {'word' if n_learning == 1 else 'words'} you are learning")
        if n_new:
            reasons.append(f"{n_new} new {'word' if n_new == 1 else 'words'} to discover")
        overload = max(0, n_new - MAX_NEW_COMFORTABLE)
        score = (fit, overload, not topic, -n_learning, a.get("id") or "")
        out.append((score, {"id": a.get("id"), "title": a.get("title"), "level": a.get("level"),
                            "topic": a.get("topic"), "minutes": a.get("minutes"), "excerpt": a.get("excerpt"),
                            "reasons": reasons or ["A new article for you"],
                            "new_words": n_new, "learning_words": n_learning}))
    out.sort(key=lambda x: x[0])
    return [x[1] for x in out[:limit]]
