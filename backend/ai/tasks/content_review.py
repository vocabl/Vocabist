"""Editorial pre-review of content through the AI Gateway (task CONTENT_REVIEW, NVIDIA).

A pre-review is advice for the person who reviews the content. It never edits, approves or
publishes anything: results are stored apart from the content (public.content_prereviews,
migration 024, or a local JSON file for repository batches) and an administrator compares
the original with each suggestion before accepting it through the audited edit path.

Only the content fields needed for the check are sent to the provider (no learner data,
no ids of people, no progress). The model is told not to invent IPA, pronunciation,
etymology, citations or regional facts, and to answer "uncertain" when it cannot verify.

Workflow (no new content status):
    provenance AI_GENERATED, status REVIEW
      -> pre-reviewed  (a stored pre-review for the current content hash)
      -> human review  (status stays REVIEW until an editor ticks "I reviewed this")
      -> PUBLISHED     (publish gate with reviewed=true; reviewed_by / reviewed_at recorded)
"""
from __future__ import annotations

import difflib
import hashlib
import json
import re
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Optional, Tuple

from ..errors import MalformedOutput
from ..schemas import Task

PROMPT_VERSION = "cr-1"
KINDS = ("word", "article", "scenario", "comparison")

# The fifteen editorial checks. Some are decided by rules here (deterministic), the rest by
# the model; "applies" says which kinds of item a check is asked for.
CHECKS: Dict[str, Dict[str, Any]] = {
    "definition_accuracy": {"label": "Definition is accurate and clear", "applies": {"word", "comparison"}},
    "cefr_suitability": {"label": "Level (CEFR) suits the content", "applies": set(KINDS)},
    "example_naturalness": {"label": "Example sentences sound natural", "applies": {"word", "comparison"}},
    "grammar_pos": {"label": "Grammar and part of speech are correct", "applies": {"word", "comparison"}},
    "example_shows_meaning": {"label": "Examples show the intended meaning", "applies": {"word", "comparison"}},
    "duplicates": {"label": "No duplicate or near-duplicate content", "applies": set(KINDS), "rules": True},
    "synonyms_antonyms": {"label": "Synonyms and antonyms are correct", "applies": {"word"}},
    "circular_relations": {"label": "No self-referential or circular relations", "applies": {"word"}, "rules": True},
    "regional_claims": {"label": "Regional spelling and vocabulary claims", "applies": set(KINDS)},
    "register_usage": {"label": "Register and usage labels", "applies": {"word", "comparison"}},
    "collocation_naturalness": {"label": "Collocations are natural", "applies": {"word"}},
    "phrasal_grammar": {"label": "Phrasal verb separability and object", "applies": {"phrasal_verb"}},
    "idiom_meaning": {"label": "Idiom explanation gives its real meaning", "applies": {"idiom", "expression"}},
    "questions_answerable": {"label": "Questions are answerable from the text", "applies": {"article", "comparison", "scenario"}},
    "scenario_realism": {"label": "Scenario, questions and reply tasks are realistic", "applies": {"scenario"}},
}
CHECK_STATUSES = ("pass", "fail", "uncertain", "not_applicable")
OUTCOMES = ("ready_for_human_review", "needs_correction", "uncertain", "blocked")
SEVERITIES = ("high", "medium", "low")

# Fields an accepted suggestion may change on a word (all are also EDITABLE_WORD_FIELDS).
# Everything else (pronunciation, relations, status, provenance ...) is never changed from a
# suggestion; other kinds of content show suggestions for manual editing only.
WORD_SUGGESTABLE = ("simple_definition", "example", "easy_example", "common_mistakes", "usage_notes",
                    "literal_meaning")
_FORBIDDEN_FIELD = re.compile(r"ipa|phonetic|pronunc|etymolog|citation|source|status|provenance|reviewed", re.I)
_MAX_TEXT = 600


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _s(v: Any, n: int = 400) -> Optional[str]:
    if v is None:
        return None
    t = " ".join(str(v).split())
    return t[:n] if t else None


def _strs(v: Any, n: int = 12, each: int = 120) -> List[str]:
    if not isinstance(v, list):
        return []
    out = []
    for i in v[:n]:
        t = _s(i, each) if isinstance(i, (str, int, float)) else None
        if t:
            out.append(t)
    return out


def entry_kind(kind: str, item: Dict[str, Any]) -> str:
    """'word' items split by entry type for check selection."""
    if kind != "word":
        return kind
    et = item.get("entry_type") or "word"
    return et if et in ("phrasal_verb", "idiom", "expression") else "word"


def applicable_checks(kind: str, item: Dict[str, Any]) -> List[str]:
    ek = entry_kind(kind, item)
    out = []
    for code, c in CHECKS.items():
        ap = c["applies"]
        if kind in ap or ek in ap:
            out.append(code)
    if ek in ("idiom", "expression"):
        out = [c for c in out if c not in ("synonyms_antonyms", "collocation_naturalness")] + \
              (["synonyms_antonyms"] if item.get("antonyms") or item.get("synonyms") else [])
    return out


# --------------------------------------------------------------------------- payloads
def review_payload(kind: str, item: Dict[str, Any]) -> Dict[str, Any]:
    """The minimum content needed for the review. Nothing about learners is included."""
    if kind not in KINDS:
        raise ValueError(f"unknown kind {kind}")
    if kind == "word":
        p = {
            "headword": _s(item.get("headword"), 80), "entry_type": item.get("entry_type") or "word",
            "part_of_speech": _s(item.get("part_of_speech"), 40), "cefr": item.get("cefr"),
            "simple_definition": _s(item.get("simple_definition")), "example": _s(item.get("example")),
            "easy_example": _s(item.get("easy_example")),
            "senses": [{"part_of_speech": _s(m.get("part_of_speech"), 40), "definition": _s(m.get("definition")),
                        "example": _s(m.get("example"))} for m in (item.get("meanings") or [])[:6] if isinstance(m, dict)],
            "collocations": _strs(item.get("collocations")), "grammar_patterns": _strs(item.get("grammar_patterns")),
            "register": item.get("register"), "synonyms": _strs(item.get("synonyms")),
            "antonyms": _strs(item.get("antonyms")), "confusing_words": _strs(item.get("confusing_words")),
            "common_mistakes": _s(item.get("common_mistakes")), "usage_notes": _s(item.get("usage_notes")),
            "regional_notes": [{"variant": _s(r.get("variant"), 30), "note": _s(r.get("note"))}
                               for r in (item.get("regional_notes") or [])[:6] if isinstance(r, dict)],
        }
        if p["entry_type"] == "phrasal_verb":
            p["phrasal"] = {k: (item.get("phrasal") or {}).get(k) for k in ("verb", "particles", "transitivity", "separable")}
        if p["entry_type"] in ("idiom", "expression"):
            p["literal_meaning"] = _s(item.get("literal_meaning"))
            p["dialogue"] = [{"speaker": _s(d.get("speaker"), 40), "text": _s(d.get("text"), 200)}
                             for d in (item.get("dialogue") or [])[:6] if isinstance(d, dict)]
        return {k: v for k, v in p.items() if v not in (None, [], {})}
    if kind == "article":
        return {"title": _s(item.get("title"), 120), "level": item.get("level"), "topic": item.get("topic"),
                "body": _s(item.get("body"), 4000),
                "questions": [{"question": _s(q.get("question")), "options": _strs(q.get("options"), 5),
                               "answer_index": q.get("answer"), "explanation": _s(q.get("explanation"))}
                              for q in (item.get("questions") or [])[:10] if isinstance(q, dict)],
                "vocabulary": [{"headword": _s(v.get("headword"), 60), "note": _s(v.get("note"), 200)}
                               for v in (item.get("vocabulary") or [])[:12] if isinstance(v, dict)]}
    if kind == "scenario":
        return {"title": _s(item.get("title"), 120), "level": item.get("level"), "category": item.get("category"),
                "objective": _s(item.get("objective")), "context": _s(item.get("context")),
                "dialogue": [{"speaker": _s(d.get("speaker"), 40), "text": _s(d.get("text"), 300)}
                             for d in (item.get("dialogue") or [])[:16] if isinstance(d, dict)],
                "questions": [{"prompt": _s(q.get("prompt")), "options": _strs(q.get("options"), 5),
                               "answer_index": q.get("answer"), "explanation": _s(q.get("explanation"))}
                              for q in (item.get("questions") or [])[:10] if isinstance(q, dict)],
                "response_tasks": [{k: _s(t.get(k)) for k in ("turn", "prompt", "target", "model_answer")}
                                   for t in (item.get("response_tasks") or [])[:6] if isinstance(t, dict)],
                "regional_notes": item.get("regional_notes") or []}
    return {"title": _s(item.get("title"), 120), "level": item.get("level"), "summary": _s(item.get("summary")),
            "items": [{k: _s(i.get(k)) for k in ("headword", "meaning", "grammar", "example")}
                      for i in (item.get("items") or [])[:4] if isinstance(i, dict)],
            "typical_errors": [{k: _s(e.get(k)) for k in ("wrong", "right")}
                               for e in (item.get("typical_errors") or [])[:6] if isinstance(e, dict)],
            "questions": [{"prompt": _s(q.get("prompt")), "options": _strs(q.get("options"), 5),
                           "answer_index": q.get("answer"), "explanation": _s(q.get("explanation"))}
                          for q in (item.get("questions") or [])[:10] if isinstance(q, dict)],
            "regional_notes": item.get("regional_notes") or []}


def content_hash(kind: str, item: Dict[str, Any]) -> str:
    """Stable hash of what is reviewed: an edit to the content makes an old review stale."""
    blob = json.dumps({"kind": kind, "payload": review_payload(kind, item)}, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def item_key(kind: str, item: Dict[str, Any]) -> str:
    """Stable identifier: ids for articles/scenarios/comparisons, the canonical headword for words."""
    if kind == "word":
        from vocab_schema import normalize_headword
        return normalize_headword(item.get("headword"))
    return str(item.get("id") or "")


# --------------------------------------------------------------------------- rules
def _norm(t: Optional[str]) -> str:
    return re.sub(r"[^a-z0-9 ]+", "", (t or "").lower()).strip()


def rule_checks(kind: str, item: Dict[str, Any], pool: Iterable[Tuple[str, Dict[str, Any]]] = ()) -> Dict[str, Dict[str, Any]]:
    """Deterministic checks: duplicates / near-duplicates against `pool` ((key, item) pairs of
    the same kind) and self-referential relations."""
    out: Dict[str, Dict[str, Any]] = {}
    key = item_key(kind, item)
    mine = _norm(item.get("simple_definition") if kind == "word" else item.get("title"))
    my_ex = _norm(item.get("example")) if kind == "word" else ""
    dups = []
    for k, other in pool:
        if not k or k == key:
            continue
        theirs = _norm(other.get("simple_definition") if kind == "word" else other.get("title"))
        if mine and theirs and (mine == theirs or (len(mine) > 25 and difflib.SequenceMatcher(None, mine, theirs).quick_ratio() > 0.92
                                                   and difflib.SequenceMatcher(None, mine, theirs).ratio() > 0.92)):
            dups.append(f"definition/title nearly the same as {k}")
        if my_ex and my_ex == _norm(other.get("example")):
            dups.append(f"same example sentence as {k}")
        if len(dups) >= 5:
            break
    out["duplicates"] = {"status": "fail" if dups else "pass", "source": "rules",
                         "note": "; ".join(dups) if dups else "no duplicate found in the compared content"}
    if kind == "word":
        hw = _norm(item.get("headword"))
        selfs = [f for f in ("synonyms", "antonyms", "confusing_words", "related", "word_family")
                 if hw and hw in {_norm(x if isinstance(x, str) else (x or {}).get("headword")) for x in (item.get(f) or [])}]
        both = {_norm(x) for x in item.get("synonyms") or [] if isinstance(x, str)} & \
               {_norm(x) for x in item.get("antonyms") or [] if isinstance(x, str)}
        problems = [f"lists itself in {f}" for f in selfs] + ([f"{sorted(both)} listed as similar and opposite"] if both else [])
        out["circular_relations"] = {"status": "fail" if problems else "pass", "source": "rules",
                                     "note": "; ".join(problems) if problems else "no self-reference found"}
    return out


# --------------------------------------------------------------------------- prompt
SYSTEM = (
    "You are a careful editor of English-learning materials (International English by default). "
    "You review content written by another AI. Report problems and suggest fixes; do not rewrite "
    "content that is fine. Never invent IPA, pronunciations, etymologies, citations, statistics or "
    "regional (US/UK/other) facts. If you cannot verify a claim, mark the check \"uncertain\" and say "
    "what a person should check. Return strict JSON only."
)


def build_messages(kind: str, item: Dict[str, Any]) -> List[Dict[str, str]]:
    checks = [c for c in applicable_checks(kind, item) if not CHECKS[c].get("rules")]
    spec = {c: CHECKS[c]["label"] for c in checks}
    shape = {
        "overall": "pass | needs_correction | uncertain",
        "checks": [{"code": "<one of the check codes>", "status": "pass | fail | uncertain | not_applicable",
                    "note": "short reason"}],
        "issues": [{"field": "<field name>", "problem": "what is wrong", "severity": "high | medium | low"}],
        "suggestions": [{"field": "<field name>", "suggested": "replacement text", "reason": "why"}],
        "confidence": "number 0-1: how sure you are of this review",
        "uncertainties": ["claims a person must verify"],
        "human_verification_important": "true if a person must look closely",
    }
    user = (f"Content type: {entry_kind(kind, item)}\n"
            f"Checks to report (use exactly these codes): {json.dumps(spec)}\n"
            f"Content:\n{json.dumps(review_payload(kind, item), ensure_ascii=False)}\n\n"
            "Rules: suggestions only for text fields that need a change; keep the level; examples must use "
            "the headword in the intended meaning; for phrasal verbs check whether the object can go between "
            "verb and particle and whether an object is needed; for idioms check the explanation gives the "
            "real figurative meaning; for questions check the right option is supported by the text and the "
            "other options are clearly wrong. Do not add pronunciation or etymology.\n"
            f"Return JSON with this shape: {json.dumps(shape)}")
    return [{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}]


# --------------------------------------------------------------------------- parsing
def _current_value(item: Dict[str, Any], field: str) -> Optional[str]:
    v = item.get(field)
    return _s(v, _MAX_TEXT) if isinstance(v, str) else None


def parse_result(kind: str, item: Dict[str, Any], data: Any) -> Dict[str, Any]:
    """Validate and normalise the model's JSON. Raises MalformedOutput when unusable, so the
    gateway tries the next model. Unknown codes are dropped; missing checks become
    'uncertain' (not assessed) rather than 'pass'."""
    if not isinstance(data, dict):
        raise MalformedOutput("content review: expected a JSON object")
    wanted = [c for c in applicable_checks(kind, item) if not CHECKS[c].get("rules")]
    raw_checks = data.get("checks")
    if not isinstance(raw_checks, list) or not raw_checks:
        raise MalformedOutput("content review: no checks returned")
    got: Dict[str, Dict[str, Any]] = {}
    for c in raw_checks:
        if not isinstance(c, dict):
            continue
        code, st = str(c.get("code") or "").strip(), str(c.get("status") or "").strip().lower()
        if code in wanted and st in CHECK_STATUSES and code not in got:
            got[code] = {"status": st, "note": _s(c.get("note"), 300) or "", "source": "model"}
    if not got:
        raise MalformedOutput("content review: none of the requested checks were answered")
    for code in wanted:
        got.setdefault(code, {"status": "uncertain", "note": "not assessed by the model", "source": "model"})

    issues = []
    for i in (data.get("issues") or [])[:20] if isinstance(data.get("issues"), list) else []:
        if isinstance(i, dict) and _s(i.get("problem")):
            sev = str(i.get("severity") or "medium").lower()
            issues.append({"field": _s(i.get("field"), 60) or "", "problem": _s(i.get("problem"), 300),
                           "severity": sev if sev in SEVERITIES else "medium"})
    suggestions = []
    for g in (data.get("suggestions") or [])[:12] if isinstance(data.get("suggestions"), list) else []:
        if not isinstance(g, dict):
            continue
        field, text = _s(g.get("field"), 60), _s(g.get("suggested"), _MAX_TEXT)
        if not field or not text or _FORBIDDEN_FIELD.search(field):
            continue                                     # never pronunciation, sources, status ...
        original = _current_value(item, field) if kind == "word" else None
        if original is not None and _norm(original) == _norm(text):
            continue                                     # not a change
        suggestions.append({"field": field, "original": original, "suggested": text,
                            "reason": _s(g.get("reason"), 300) or "",
                            "acceptable": kind == "word" and field in WORD_SUGGESTABLE})
    try:
        confidence = max(0.0, min(1.0, float(data.get("confidence"))))
    except (TypeError, ValueError):
        confidence = None
    uncertainties = _strs(data.get("uncertainties"), 10, 300)
    return {"checks": got, "issues": issues, "suggestions": suggestions, "confidence": confidence,
            "uncertainties": uncertainties,
            "model_overall": str(data.get("overall") or "").lower()[:30],
            "model_flags_human_check": data.get("human_verification_important") is True}


def decide(checks: Dict[str, Dict[str, Any]], issues: List[Dict[str, Any]], gate_blocking: List[str],
           uncertainties: List[str], confidence: Optional[float]) -> str:
    """Outcome from the checks (rules and model) and the publish gate's own blocking codes.
    AI_NOT_REVIEWED is expected for AI content and is not a quality block."""
    if [c for c in gate_blocking if c != "AI_NOT_REVIEWED"]:
        return "blocked"
    if any(v["status"] == "fail" for v in checks.values()) or any(i["severity"] == "high" for i in issues):
        return "needs_correction"
    if any(v["status"] == "uncertain" for v in checks.values()) or uncertainties or \
            (confidence is not None and confidence < 0.6):
        return "uncertain"
    return "ready_for_human_review"


def gate_blocking(kind: str, item: Dict[str, Any]) -> List[str]:
    """The publish gate's blocking codes for the item as if reviewed (so only real problems)."""
    from content_quality import article_readiness, publish_readiness
    if kind == "word":
        r = publish_readiness(item)
    elif kind == "article":
        from seed_data import TOPICS
        r = article_readiness(item, topics={t["slug"] for t in TOPICS})
    elif kind == "scenario":
        import scenarios as sc
        r = sc.readiness(item)
    else:
        import expressions as ex
        r = ex.comparison_readiness(item)
    return sorted({b["code"] for b in r.get("blocking", [])})


async def review_item(gateway, kind: str, item: Dict[str, Any], *, pool: Iterable[Tuple[str, Dict[str, Any]]] = (),
                      admin_id: Optional[str] = None, max_tokens: int = 1800) -> Dict[str, Any]:
    """Run one pre-review. Raises AIError (from the gateway) when no model gave a usable
    answer; nothing is stored by this function."""
    res = await gateway.run_json(Task.CONTENT_REVIEW, build_messages(kind, item), max_tokens=max_tokens,
                                 temperature=0.1, admin_id=admin_id)
    parsed = parse_result(kind, item, res.data)
    checks = {**parsed["checks"], **rule_checks(kind, item, pool)}
    blocking = gate_blocking(kind, item)
    outcome = decide(checks, parsed["issues"], blocking, parsed["uncertainties"], parsed["confidence"])
    ek = entry_kind(kind, item)
    human_important = (parsed["model_flags_human_check"] or outcome != "ready_for_human_review"
                       or bool(item.get("regional_notes")) or ek in ("idiom", "expression"))
    return {
        "item_id": item_key(kind, item), "kind": kind, "entry_kind": ek, "outcome": outcome,
        "checks": [{"code": c, "label": CHECKS[c]["label"], **checks[c]} for c in CHECKS if c in checks],
        "issues": parsed["issues"], "suggestions": parsed["suggestions"], "confidence": parsed["confidence"],
        "uncertainties": parsed["uncertainties"], "human_verification_important": human_important,
        "gate_blocking": blocking, "human_review_required": True,
        "content_hash": content_hash(kind, item), "prompt_version": PROMPT_VERSION,
        "provider": res.provider, "model": res.model_key, "model_id": res.model_id,
        "fallback_used": bool(res.fallback_used), "reviewed_at": _now(),
    }
