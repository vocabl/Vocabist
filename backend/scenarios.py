"""Contextual English scenarios (pure): content model, publish gate, learner view, scoring.

A scenario is a realistic situation (context + short dialogue) with interactive questions
that only make sense inside that situation: the most natural expression, completing the
conversation, replacing an awkward word, correcting an inappropriate expression, formal vs
informal, the right collocation, meaning in context. Optional writing task: the learner
writes their own sentence (checked by the existing sentence-feedback endpoint).

Lifecycle and storage: table ``scenarios`` (migration 022), same statuses and audit trail as
articles. New rows start in REVIEW; only PUBLISHED rows reach learners; AI-generated rows
need an explicit human review to publish.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

CATEGORIES = {
    "everyday": "Everyday conversation", "meeting_people": "Meeting people", "workplace": "Workplace", "meetings": "Meetings",
    "presentations": "Presentations", "travel": "Travel", "shopping": "Shopping", "social": "Social life",
    "education": "Education", "reading_writing": "Reading and writing", "correspondence": "Emails and messages",
    "problem_solving": "Solving problems", "technology": "Technology",
    # Library categories (content_batches/rwe_*.py). Stored rows need proposed migration 026,
    # which widens the table's category CHECK; until then their import reports needs_migration.
    "dining": "Restaurants and food", "hotels": "Hotels", "transport": "Public transport",
    "health": "Healthcare", "job_interviews": "Job interviews", "telephone": "Telephone calls",
    "directions": "Asking for directions", "requests": "Making requests",
    "disagreements": "Apologies and disagreements", "emergencies": "Emergencies",
    "services": "Banking and everyday services", "online": "Online communication",
}
# Categories the table accepts without migration 026 (migration 023's CHECK).
STORED_CATEGORIES = frozenset({
    "everyday", "meeting_people", "workplace", "meetings", "presentations", "travel", "shopping", "social",
    "education", "reading_writing", "correspondence", "problem_solving", "technology",
})
QUESTION_TYPES = {
    "natural_expression": "Choose the most natural expression",
    "complete_conversation": "Complete the conversation",
    "replace_word": "Replace the awkward word",
    "correct_expression": "Fix the inappropriate expression",
    "formal_informal": "Formal or informal?",
    "collocation": "Choose the right word partner",
    "meaning_in_context": "What does it mean here?",
}
LEVELS = ("A1", "A2", "B1", "B2", "C1", "C2")
VARIANTS = ("american", "british", "canadian", "australian", "international")
MIN_QUESTIONS = 4
MIN_QUESTION_TYPES = 3
LATIN = re.compile(r"^[\sA-Za-z0-9_.,;:!?'’‘“”\"()\-–—/&%£$€@#+*=…]*$")


def _text(s: Dict[str, Any]) -> str:
    parts = [s.get("context") or ""] + [str((d or {}).get("text") or "") for d in s.get("dialogue") or []]
    return " ".join(parts).lower()


def readiness(s: Dict[str, Any], *, reviewed: bool = False) -> Dict[str, Any]:
    """Publish gate. Blocking problems stop publishing; warnings are shown to the editor."""
    block: List[Dict[str, str]] = []
    warn: List[Dict[str, str]] = []

    def b(code, msg):
        block.append({"code": code, "message": msg})

    def w(code, msg):
        warn.append({"code": code, "message": msg})

    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{2,79}", str(s.get("id") or "")):
        b("INVALID_ID", "id must be 3-80 lowercase letters, digits or hyphens")
    if s.get("category") not in CATEGORIES:
        b("INVALID_CATEGORY", f"category must be one of {sorted(CATEGORIES)}")
    if s.get("level") not in LEVELS:
        b("INVALID_LEVEL", "level must be A1-C2")
    for f, lo, hi in (("title", 3, 120), ("objective", 10, 300), ("context", 40, 1200)):
        v = s.get(f)
        if not isinstance(v, str) or not (lo <= len(v.strip()) <= hi):
            b("MISSING_" + f.upper(), f"{f} must be {lo}-{hi} characters")
    dlg = s.get("dialogue")
    if not isinstance(dlg, list) or not (2 <= len(dlg) <= 14) or any(
            not isinstance(d, dict) or not str(d.get("speaker") or "").strip() or not str(d.get("text") or "").strip()
            for d in dlg):
        b("MALFORMED_DIALOGUE", "dialogue needs 2-14 lines, each with a speaker and text")
    qs = s.get("questions")
    if not isinstance(qs, list) or len(qs) < MIN_QUESTIONS:
        b("FEW_QUESTIONS", f"at least {MIN_QUESTIONS} questions")
        qs = qs if isinstance(qs, list) else []
    types = set()
    for i, q in enumerate(qs):
        opts = q.get("options") if isinstance(q, dict) else None
        ok = (isinstance(q, dict) and q.get("type") in QUESTION_TYPES and isinstance(q.get("prompt"), str)
              and q["prompt"].strip() and isinstance(opts, list) and 2 <= len(opts) <= 4
              and all(isinstance(o, str) and o.strip() for o in opts)
              and len({o.strip().lower() for o in opts}) == len(opts)
              and isinstance(q.get("answer"), int) and not isinstance(q.get("answer"), bool)
              and 0 <= q["answer"] < len(opts)
              and isinstance(q.get("explanation"), str) and q["explanation"].strip())
        if not ok:
            b("MALFORMED_QUESTION", f"question {i + 1}: type, prompt, 2-4 different options, a valid answer "
                                    "index and an explanation are required")
        else:
            types.add(q["type"])
    if qs and len(types) < MIN_QUESTION_TYPES:
        b("FEW_QUESTION_TYPES", f"use at least {MIN_QUESTION_TYPES} different question types")
    text = _text(s)
    for v in s.get("vocabulary") or []:
        hw = (v or {}).get("headword") if isinstance(v, dict) else None
        if not isinstance(hw, str) or not hw.strip() or not str((v or {}).get("note") or "").strip():
            b("MALFORMED_VOCABULARY", "vocabulary entries need a headword and a note")
        elif hw.lower() not in text:
            b("VOCABULARY_NOT_IN_TEXT", f"'{hw}' does not appear in the context or dialogue")
    for e in s.get("key_expressions") or []:
        if not isinstance(e, str) or e.lower() not in text:
            b("EXPRESSION_NOT_IN_TEXT", f"key expression '{e}' does not appear in the text")
    for r in s.get("regional_notes") or []:
        if not isinstance(r, dict) or r.get("variant") not in VARIANTS or not str(r.get("note") or "").strip():
            b("MALFORMED_REGIONAL_NOTE", "regional notes need a variant (american, british, ...) and a note")
    wt = s.get("writing_task")
    if wt is not None and (not isinstance(wt, dict) or not str(wt.get("prompt") or "").strip()):
        b("MALFORMED_WRITING_TASK", "writing_task needs a prompt")
    for i, rt in enumerate(s.get("response_tasks") or []):
        if not isinstance(rt, dict) or not str(rt.get("prompt") or "").strip() or not str(rt.get("turn") or "").strip() \
                or not str(rt.get("target") or "").strip() or not str(rt.get("model_answer") or "").strip():
            b("MALFORMED_RESPONSE_TASK", f"reply task {i + 1}: turn, prompt, target expression and a model answer")
        else:
            from content_quality import uses_word
            if not uses_word(rt["model_answer"], rt["target"]):
                b("MALFORMED_RESPONSE_TASK", f"reply task {i + 1}: the model answer must use '{rt['target']}'")
    blob = " ".join([s.get("title") or "", s.get("objective") or "", text] +
                    [str((q or {}).get("prompt") or "") + " " + " ".join((q or {}).get("options") or [])
                     for q in qs if isinstance(q, dict)])
    if not LATIN.fullmatch(blob):
        b("NON_ENGLISH_TEXT", "the scenario contains characters that are not used in English text")
    if s.get("provenance") == "AI_GENERATED" and not reviewed:
        b("AI_NOT_REVIEWED", "AI-generated scenarios need a person's review before publishing")
    if not s.get("vocabulary"):
        w("NO_VOCABULARY", "no vocabulary notes")
    if not s.get("writing_task"):
        w("NO_WRITING_TASK", "no task where the learner writes their own sentence")
    return {"ready": not block, "blocking": block, "warnings": warn}


def public_view(s: Dict[str, Any], word_id_by_key: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
    """What a learner may see before answering: no answers, no explanations, no editorial fields."""
    keys = word_id_by_key or {}
    wt = s.get("writing_task") if isinstance(s.get("writing_task"), dict) else None
    return {
        "id": s.get("id"), "title": s.get("title"), "category": s.get("category"),
        "category_label": CATEGORIES.get(s.get("category"), s.get("category")),
        "level": s.get("level"), "objective": s.get("objective"), "context": s.get("context"),
        "dialogue": [{"speaker": d.get("speaker"), "text": d.get("text")} for d in s.get("dialogue") or []
                     if isinstance(d, dict)],
        "questions": [{"type": q.get("type"), "type_label": QUESTION_TYPES.get(q.get("type")),
                       "prompt": q.get("prompt"), "options": q.get("options")}
                      for q in s.get("questions") or [] if isinstance(q, dict)],
        "vocabulary": [{"headword": v.get("headword"), "note": v.get("note"),
                        "word_id": keys.get(str(v.get("headword") or "").strip().lower())}
                       for v in s.get("vocabulary") or [] if isinstance(v, dict)],
        "key_expressions": [e for e in s.get("key_expressions") or [] if isinstance(e, str)],
        "regional_notes": [{"variant": r.get("variant"), "note": r.get("note")}
                           for r in s.get("regional_notes") or [] if isinstance(r, dict)],
        "response_tasks": [{"turn": rt.get("turn"), "prompt": rt.get("prompt"), "target": rt.get("target"),
                            "word_id": keys.get(str(rt.get("target") or "").strip().lower())}
                           for rt in s.get("response_tasks") or [] if isinstance(rt, dict)],
        "writing_task": {"prompt": wt.get("prompt"),
                         "word_id": keys.get(str(wt.get("headword") or "").strip().lower()),
                         "headword": wt.get("headword")} if wt else None,
    }


def summary(s: Dict[str, Any]) -> Dict[str, Any]:
    return {"id": s.get("id"), "title": s.get("title"), "category": s.get("category"),
            "category_label": CATEGORIES.get(s.get("category"), s.get("category")), "level": s.get("level"),
            "objective": s.get("objective"), "questions": len(s.get("questions") or [])}


def score(s: Dict[str, Any], answers: List[int]) -> Dict[str, Any]:
    qs = [q for q in s.get("questions") or [] if isinstance(q, dict)]
    if len(answers) != len(qs):
        raise ValueError(f"Send one answer per question ({len(qs)})")
    results = [{"correct": a == q.get("answer"), "answer": q.get("answer"), "explanation": q.get("explanation")}
               for a, q in zip(answers, qs)]
    return {"results": results, "correct": sum(r["correct"] for r in results), "total": len(qs)}


def recommend(scenarios: List[Dict[str, Any]], level: Optional[str], categories: List[str],
              done: set) -> List[Dict[str, Any]]:
    """Published scenarios ordered for this learner: goal categories, not done, closest level."""
    lv = LEVELS.index(level) if level in LEVELS else None

    def key(s):
        sl = LEVELS.index(s["level"]) if s.get("level") in LEVELS else 9
        dist = 0 if lv is None else (abs(sl - lv) if sl <= lv else max(0, sl - lv - 1))
        return (s.get("id") in done, s.get("category") not in categories, dist, s.get("id") or "")
    return sorted(scenarios, key=key)


def response_checks(task: Dict[str, Any], text: str) -> List[Dict[str, Any]]:
    """Checks the server can verify on a learner's reply: the target expression is used
    (any form), the reply is a sentence of at least 4 words, and it is not just the model
    answer copied. Reuses sentence_feedback for capitals and punctuation."""
    import sentence_feedback as sf
    from content_quality import uses_word
    target = str(task.get("target") or "")
    uses = uses_word(text, target)
    cats = sf.verified_categories(text, {"headword": target, "example": task.get("model_answer")}, uses)
    return cats
