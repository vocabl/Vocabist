"""Evidence-based practice recommendations (pure, deterministic).

Every recommendation names the evidence it comes from, so nothing sounds personal without
being personal. Inputs are existing data only: user_word_progress (status, recent results,
Smart Review skill counters, FSRS due dates), the learner's answer events (correct, mode,
skill, confused_with) and their active learning path. It chooses *what* to practise and
*which existing question mode* measures the missing skill; FSRS-6 still schedules reviews
and the answer endpoint still decides correctness, progress and XP.

  kind            evidence                                          exercise (existing mode)
  review          FSRS due / overdue reviews                         Smart Review session
  struggling      2 misses in the last 3 answers                     weak-words session
  confusion       chose word B for word A at least twice (30 days)   meaning discrimination (multiple_choice)
  recall_gap      recognised 2+ times, never recalled                independent recall (spelling)
  context_gap     recalled, never used in context                    contextual use (fill_blank)
  use_it          recalled/mastered, never wrote a sentence          sentence writing (word page)
  listening_gap   listening accuracy below 60 % (5+ answers)         listening session
  grammar_gap     2+ wrong particle / word-order answers on a        word order (word_order)
                  phrasal verb (30 days)
  path            current stage of the active learning path          that stage
"""
from __future__ import annotations

import math
from collections import Counter
from datetime import datetime
from typing import Any, Dict, Iterable, List, Optional, Set

import smart_review

ITEMS_PER_MINUTE = smart_review.ITEMS_PER_MINUTE
CONFUSION_MIN = 2
LISTENING_MIN_ANSWERS = 5
LISTENING_WEAK = 0.6
MAX_WORDS = 8
LISTENING_MODES = {"listening_choice", "listening_spelling", "listening_sentence"}


def _skills(p: Dict[str, Any]) -> Dict[str, Any]:
    s = p.get("skills")
    return s if isinstance(s, dict) else {}


def _mins(n: int) -> int:
    return max(1, math.ceil(n / ITEMS_PER_MINUTE)) if n else 0


def _list_href(ids: List[str], mode: str) -> str:
    return f"/session?source=list&ref={','.join(ids)}&mode={mode}"


def _names(ids: List[str], words: Dict[str, Dict[str, Any]], n: int = 3) -> str:
    hws = [f"“{words[i]['headword']}”" for i in ids[:n] if i in words]
    more = len(ids) - len(hws)
    return ", ".join(hws) + (f" and {more} more" if more > 0 else "")


def recommendations(progresses: Iterable[Dict[str, Any]], events: Iterable[Dict[str, Any]],
                    words: Dict[str, Dict[str, Any]], now: datetime, *,
                    sentence_ids: Optional[Set[str]] = None, path: Optional[Dict[str, Any]] = None,
                    minutes: Optional[int] = None, audio: bool = True) -> List[Dict[str, Any]]:
    """Ordered recommendations (most useful first). `words` = published words by id; words
    that are not published are never recommended. `minutes` (time available) caps the
    number of words per activity."""
    sentence_ids = sentence_ids or set()
    cap = max(3, min(MAX_WORDS, math.floor((minutes or 10) * ITEMS_PER_MINUTE))) if minutes else MAX_WORDS
    rows = [p for p in progresses if p.get("word_id") in words and int(p.get("times_seen") or 0) > 0]
    out: List[Dict[str, Any]] = []

    def add(kind, priority, title, reason, ids=None, href=None, evidence=None, mode=None):
        ids = list(ids or [])[:cap]
        out.append({"kind": kind, "priority": priority, "title": title, "reason": reason, "word_ids": ids,
                    "words": [{"id": i, "headword": words[i]["headword"]} for i in ids if i in words],
                    "href": href, "mode": mode, "estimated_minutes": _mins(len(ids)) if ids else None,
                    "evidence": evidence or {}})

    # 1. Smart Review (FSRS) -------------------------------------------------
    bd = smart_review.breakdown(rows, now)
    if bd["due"]:
        overdue = bd["overdue"]
        add("review", 0 if overdue else 3, f"Review {bd['due']} {'word' if bd['due'] == 1 else 'words'}",
            (f"{overdue} of them {'is' if overdue == 1 else 'are'} overdue. " if overdue else "") +
            "Smart Review brings words back when you are likely to start forgetting them.",
            href="/session?source=smart", evidence={"due": bd["due"], "overdue": overdue})

    # 2. Struggling words -----------------------------------------------------
    weak = [p["word_id"] for p in rows if p.get("status") != "MASTERED"
            and list(p.get("recent_results") or [])[-3:].count(0) >= 2]
    if weak:
        add("struggling", 1, "Strengthen words you keep missing",
            f"You missed {_names(weak, words)} in at least 2 of your last 3 answers.",
            weak, "/session?source=weak", {"words": len(weak)})

    # 3. Confusion pairs (answer events: the other word chosen) ---------------
    pairs = Counter()
    for e in events:
        pr = e.get("props") or {}
        a, b = pr.get("word_id"), pr.get("confused_with")
        if a in words and b in words and not pr.get("correct"):
            pairs[tuple(sorted((a, b)))] += 1
    for (a, b), n in pairs.most_common(2):
        if n >= CONFUSION_MIN:
            add("confusion", 1, f"Tell “{words[a]['headword']}” and “{words[b]['headword']}” apart",
                f"You mixed up these two words {n} times in the last 30 days.",
                [a, b], _list_href([a, b], "multiple_choice"), {"times": n}, "multiple_choice")

    # 4. Path -----------------------------------------------------------------
    if path and path.get("status") == "active" and path.get("next_activity"):
        nxt = path["next_activity"]
        st = next((s for s in path.get("stages") or [] if s.get("key") == nxt.get("stage")), {})
        left = (st.get("total_items") or 0) - (st.get("done_items") or 0)
        detail = (f"{left} {'item' if left == 1 else 'items'} left in this stage." if left > 0 else "")
        add("path", 2, f"{path.get('title')}: {nxt.get('title')}",
            f"The next stage of your path. {detail}".strip(), st.get("word_ids") or [], nxt.get("href"),
            {"path_id": path.get("id"), "stage": nxt.get("stage")})

    # 5. Skill gaps (Smart Review skill counters) -----------------------------
    recall_gap = [p["word_id"] for p in rows if p.get("status") != "MASTERED"
                  and int(_skills(p).get("recognition") or 0) >= 2 and int(_skills(p).get("recall") or 0) == 0]
    if recall_gap:
        add("recall_gap", 4, "Recall words you already recognise",
            f"You picked {_names(recall_gap, words)} correctly from options but have not produced "
            f"{'it' if len(recall_gap) == 1 else 'them'} from memory yet.",
            recall_gap, _list_href(recall_gap[:cap], "spelling"), {"words": len(recall_gap)}, "spelling")
    context_gap = [p["word_id"] for p in rows if int(_skills(p).get("recall") or 0) > 0
                   and int(_skills(p).get("context") or 0) == 0 and p["word_id"] not in recall_gap]
    if context_gap:
        add("context_gap", 5, "Use recalled words in context",
            f"You can recall {_names(context_gap, words)}, but have not used "
            f"{'it' if len(context_gap) == 1 else 'them'} in a sentence question yet.",
            context_gap, _list_href(context_gap[:cap], "fill_blank"), {"words": len(context_gap)}, "fill_blank")
    use_it = [p["word_id"] for p in rows if p.get("status") in ("RECALLING", "MASTERED")
              and p["word_id"] not in sentence_ids]
    if use_it:
        w = use_it[0]
        add("use_it", 6, f"Write your own sentence with “{words[w]['headword']}”",
            f"You know “{words[w]['headword']}” well, but you have not written a sentence with it yet.",
            [w], f"/word/{w}", {"words": len(use_it)})

    # 5b. Phrasal-verb grammar (particle / object position) -------------------
    gram = Counter()
    for e in events:
        pr = e.get("props") or {}
        if pr.get("mode") in ("particle_choice", "word_order") and not pr.get("correct") and pr.get("word_id") in words:
            gram[pr["word_id"]] += 1
    weak_pv = [w for w, n in gram.most_common() if n >= CONFUSION_MIN]
    if weak_pv:
        add("grammar_gap", 4, "Practise how these phrasal verbs are built",
            f"You chose the wrong particle or word order for {_names(weak_pv, words)} at least twice recently.",
            weak_pv, _list_href(weak_pv[:cap], "word_order"), {"words": len(weak_pv)}, "word_order")

    # 6. Listening ------------------------------------------------------------
    if audio:
        ls = [e for e in events if (e.get("props") or {}).get("mode") in LISTENING_MODES]
        if len(ls) >= LISTENING_MIN_ANSWERS:
            acc = sum(1 for e in ls if (e.get("props") or {}).get("correct")) / len(ls)
            if acc < LISTENING_WEAK:
                add("listening_gap", 5, "Practise listening",
                    f"You answered {round(acc * 100)}% of your last {len(ls)} listening questions correctly.",
                    href="/session?source=listening", evidence={"answered": len(ls), "accuracy": round(acc, 2)})

    out.sort(key=lambda r: (r["priority"], -len(r["word_ids"])))
    return out


def primary(recs: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    return recs[0] if recs else None


# --------------------------------------------------------------------------- per-question "why"
# practice_engine.select_practice_mode reason codes, most specific first.
WHY = [
    ("repeated_errors", "You missed this word twice recently, so it comes back with a recap and options."),
    ("recent_error", "You missed this last time. Let's check the meaning again."),
    ("confusing_pair", "This word is easy to mix up with a similar one. Compare them carefully."),
    ("long_gap", "It has been a while since you saw this word. A quick check first."),
    ("needs_recall", "You recognise this word. Now recall it without options."),
    ("needs_context_evidence", "You can recall this word. Now show you can use it in context."),
    ("mastery_challenge", "You know this word well. A harder question keeps it strong."),
    ("needs_context", "You can recall this word. Practise it in context."),
    ("weak_recall", "You are still learning this word."),
    ("high_recognition", "A new word: start by recognising it."),
]


def question_why(reason_codes: Iterable[str]) -> Optional[str]:
    """One learner-facing sentence for why this question type was chosen (no scheduler jargon)."""
    codes = set(reason_codes or [])
    return next((text for code, text in WHY if code in codes), None)
