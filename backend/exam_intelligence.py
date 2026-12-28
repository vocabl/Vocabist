"""Exam Vocabulary Intelligence & Adaptive Exam Preparation (M1.4).

Pure Python, deterministic, zero AI calls, zero I/O. Reuses existing authoritative
Vocabist modules:
  - adaptive_intelligence (M1.1-M1.3 weakness model, confusion pairs, error taxonomy)
  - smart_review (FSRS-6 scheduling authority, OVERDUE_AFTER)
  - progress_insights (WINDOW_DAYS, MIN_ANSWERS_FOR_RATE)

Core guarantees:
  - Word DNA (`public.words`) remains the single authoritative vocabulary record.
  - FSRS-6 remains the sole authority for review scheduling and MASTERED promotion.
  - Unverified / AI-generated content is NEVER labelled as official or auto-published.
  - Estimated exam relevance is explicitly distinguished from verified exam tags.
  - Observed learner performance is strictly separated from estimated readiness.
"""
from __future__ import annotations

import hashlib
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

import adaptive_intelligence as ai
import progress_insights as pi
import smart_review as sr

# Honest support tiers — never claim `fully_supported` on small/partial sets.
SUPPORT_TIERS = ("fully_supported", "partially_supported", "research_in_progress")

VERIFICATION_STATUSES = ("verified", "review", "estimated", "unverified")

ALLOWED_ASSESSMENT_FORMATS = (
    "definition_selection",
    "synonym_identification",
    "antonym_identification",
    "contextual_usage",
    "sentence_completion",
    "collocation_selection",
    "meaning_discrimination",
    "word_family_recognition",
)

# Extensible multi-exam catalog metadata (International + Indian competitive).
# Does NOT fabricate official syllabus claims or PYQs.
EXAM_CATALOG_META: Dict[str, Dict[str, Any]] = {
    "ielts": {
        "slug": "ielts",
        "name": "IELTS",
        "category": "international_english",
        "authority": "British Council / IDP / Cambridge",
        "level": "undergraduate_and_graduate",
        "language": "en",
        "target_cefr": ["B2", "C1"],
        "domains": ["academic", "everyday", "workplace", "environment", "society"],
        "objectives": ["Academic reading comprehension", "Precise essay collocations", "Nuanced meaning distinction"],
        "assessment_formats": ["definition_selection", "synonym_identification", "contextual_usage", "sentence_completion"],
        "provenance": "Vocabist curated exam_relevance tags (partial coverage; not an official syllabus list)",
        "verification_status": "review",
        "default_support_tier": "partially_supported",
        "last_verified": "2026-12-27",
    },
    "toefl": {
        "slug": "toefl",
        "name": "TOEFL",
        "category": "international_english",
        "authority": "ETS",
        "level": "undergraduate_and_graduate",
        "language": "en",
        "target_cefr": ["B2", "C1"],
        "domains": ["academic", "science", "history", "campus_life"],
        "objectives": ["Academic lecture & passage vocabulary", "Contextual synonym choice", "Discourse cohesion"],
        "assessment_formats": ["definition_selection", "synonym_identification", "contextual_usage"],
        "provenance": "Vocabist curated exam_relevance tags (partial coverage; not an official syllabus list)",
        "verification_status": "review",
        "default_support_tier": "partially_supported",
        "last_verified": "2026-12-27",
    },
    "gre": {
        "slug": "gre",
        "name": "GRE",
        "category": "international_english",
        "authority": "ETS",
        "level": "graduate",
        "language": "en",
        "target_cefr": ["C1", "C2"],
        "domains": ["academic", "rhetoric", "philosophy", "science", "economics"],
        "objectives": ["High-register nuance & tone", "Antonym/synonym precision", "Sentence equivalence context"],
        "assessment_formats": ["definition_selection", "synonym_identification", "antonym_identification", "meaning_discrimination", "sentence_completion"],
        "provenance": "Vocabist curated exam_relevance tags (partial coverage; not an official ETS word list)",
        "verification_status": "review",
        "default_support_tier": "partially_supported",
        "last_verified": "2026-12-27",
    },
    "sat": {
        "slug": "sat",
        "name": "SAT",
        "category": "international_english",
        "authority": "College Board",
        "level": "undergraduate",
        "language": "en",
        "target_cefr": ["B2", "C1"],
        "domains": ["academic", "literature", "science", "social_studies"],
        "objectives": ["Words in context", "Analytical reading vocabulary", "Concise usage"],
        "assessment_formats": ["contextual_usage", "sentence_completion", "definition_selection", "synonym_identification"],
        "provenance": "Vocabist curated exam_relevance tags (partial coverage; not an official College Board list)",
        "verification_status": "review",
        "default_support_tier": "partially_supported",
        "last_verified": "2026-12-27",
    },
    "gmat": {
        "slug": "gmat",
        "name": "GMAT",
        "category": "international_english",
        "authority": "GMAC",
        "level": "graduate_business",
        "language": "en",
        "target_cefr": ["B2", "C1"],
        "domains": ["business", "economics", "logic", "academic"],
        "objectives": ["Critical reasoning vocabulary", "Business & policy nuance", "Precision in argument"],
        "assessment_formats": ["contextual_usage", "meaning_discrimination", "definition_selection"],
        "provenance": "Vocabist curated exam_relevance tags (partial coverage; not an official GMAC list)",
        "verification_status": "review",
        "default_support_tier": "partially_supported",
        "last_verified": "2026-12-27",
    },
    "ssc_cgl": {
        "slug": "ssc_cgl",
        "name": "SSC CGL",
        "category": "indian_competitive",
        "authority": "Staff Selection Commission (India)",
        "level": "graduate_competitive",
        "language": "en",
        "target_cefr": ["B1", "B2", "C1"],
        "domains": ["general_english", "comprehension", "usage", "idioms"],
        "objectives": ["Synonyms & antonyms", "One-word meaning precision", "Contextual fill-in-the-blanks"],
        "assessment_formats": ["synonym_identification", "antonym_identification", "definition_selection", "contextual_usage"],
        "provenance": "Content preparation in progress; no official SSC PYQ bank imported",
        "verification_status": "unverified",
        "default_support_tier": "research_in_progress",
        "last_verified": None,
    },
    "banking": {
        "slug": "banking",
        "name": "Banking Exams (IBPS / SBI)",
        "category": "indian_competitive",
        "authority": "IBPS / SBI (India)",
        "level": "graduate_competitive",
        "language": "en",
        "target_cefr": ["B1", "B2", "C1"],
        "domains": ["business", "economics", "finance", "reading_comprehension"],
        "objectives": ["Financial & formal English", "Cloze-test context", "Confusable word accuracy"],
        "assessment_formats": ["contextual_usage", "sentence_completion", "synonym_identification"],
        "provenance": "Content preparation in progress; no official banking PYQ bank imported",
        "verification_status": "unverified",
        "default_support_tier": "research_in_progress",
        "last_verified": None,
    },
    "upsc": {
        "slug": "upsc",
        "name": "UPSC CSE",
        "category": "indian_competitive",
        "authority": "Union Public Service Commission (India)",
        "level": "graduate_competitive",
        "language": "en",
        "target_cefr": ["B2", "C1", "C2"],
        "domains": ["polity", "ethics", "economics", "society", "essay"],
        "objectives": ["Formal analytical writing", "Reading comprehension", "Policy & governance register"],
        "assessment_formats": ["contextual_usage", "meaning_discrimination", "definition_selection"],
        "provenance": "Content preparation in progress; no official UPSC PYQ bank imported",
        "verification_status": "unverified",
        "default_support_tier": "research_in_progress",
        "last_verified": None,
    },
    "rpsc": {
        "slug": "rpsc",
        "name": "RPSC Exams",
        "category": "indian_competitive",
        "authority": "Rajasthan Public Service Commission (India)",
        "level": "state_competitive",
        "language": "en",
        "target_cefr": ["B1", "B2", "C1"],
        "domains": ["general_english", "administration", "comprehension"],
        "objectives": ["General English vocabulary", "Usage accuracy", "Comprehension"],
        "assessment_formats": ["definition_selection", "synonym_identification", "contextual_usage"],
        "provenance": "Content preparation in progress; no official RPSC PYQ bank imported",
        "verification_status": "unverified",
        "default_support_tier": "research_in_progress",
        "last_verified": None,
    },
    "rspcb_jee": {
        "slug": "rspcb_jee",
        "name": "RSPCB JEE",
        "category": "technical_professional",
        "vocabulary_kind": "technical_terminology",
        "authority": "Rajasthan State Pollution Control Board",
        "level": "technical_engineering",
        "language": "en",
        "target_cefr": ["B2", "C1"],
        "domains": ["environmental_engineering", "pollution_control", "ecology"],
        "objectives": ["Subject-specific environmental engineering terminology (not general English)"],
        "assessment_formats": ["definition_selection", "contextual_usage"],
        "provenance": "Official portal verified; syllabus PDF and terminology curation in research",
        "verification_status": "unverified",
        "default_support_tier": "research_in_progress",
        "last_verified": None,
    },
    "rpsc_ae_chemical": {
        "slug": "rpsc_ae_chemical",
        "name": "RPSC AE (Chemical)",
        "category": "technical_professional",
        "vocabulary_kind": "technical_terminology",
        "authority": "Rajasthan Public Service Commission (India)",
        "level": "technical_engineering",
        "language": "en",
        "target_cefr": ["B2", "C1"],
        "domains": ["chemical_engineering", "process_design", "thermodynamics"],
        "objectives": ["Subject-specific chemical engineering terminology (not general English)"],
        "assessment_formats": ["definition_selection", "contextual_usage"],
        "provenance": "Official portal verified; syllabus PDF and terminology curation in research",
        "verification_status": "unverified",
        "default_support_tier": "research_in_progress",
        "last_verified": None,
    },
    "ssc_je": {
        "slug": "ssc_je",
        "name": "SSC JE",
        "category": "technical_professional",
        "vocabulary_kind": "technical_terminology",
        "authority": "Staff Selection Commission (India)",
        "level": "technical_engineering",
        "language": "en",
        "target_cefr": ["B1", "B2", "C1"],
        "domains": ["engineering", "civil", "electrical", "mechanical"],
        "objectives": ["Subject-specific engineering terminology (not general English)"],
        "assessment_formats": ["definition_selection", "contextual_usage"],
        "provenance": "Official portal verified; syllabus PDF and terminology curation in research",
        "verification_status": "unverified",
        "default_support_tier": "research_in_progress",
        "last_verified": None,
    },
    "scientific_assistant": {
        "slug": "scientific_assistant",
        "name": "Scientific Assistant",
        "category": "technical_professional",
        "vocabulary_kind": "technical_terminology",
        "authority": "Staff Selection Commission (India)",
        "level": "technical_scientific",
        "language": "en",
        "target_cefr": ["B2", "C1"],
        "domains": ["science", "physics", "instrumentation", "meteorology"],
        "objectives": ["Subject-specific scientific terminology (not general English)"],
        "assessment_formats": ["definition_selection", "contextual_usage"],
        "provenance": "Official portal verified; syllabus PDF and terminology curation in research",
        "verification_status": "unverified",
        "default_support_tier": "research_in_progress",
        "last_verified": None,
    },
}


def get_exam_metadata(slug: str, exam_row: Optional[Dict[str, Any]] = None, word_count: int = 0) -> Dict[str, Any]:
    """Return structured metadata with an honest support tier based on actual word_count."""
    s = str(slug or "").strip().lower()
    base = dict(EXAM_CATALOG_META.get(s) or {
        "slug": s,
        "name": (exam_row or {}).get("name") or s.upper(),
        "category": (exam_row or {}).get("category") or "general",
        "authority": "Unverified",
        "level": "general",
        "language": "en",
        "target_cefr": ["B1", "B2"],
        "domains": [],
        "objectives": [],
        "assessment_formats": ["definition_selection", "contextual_usage"],
        "provenance": "No verified syllabus mapping available.",
        "verification_status": "unverified",
        "default_support_tier": "research_in_progress",
        "last_verified": None,
    })
    if word_count <= 0:
        tier = "research_in_progress"
    elif word_count >= 100 and base["verification_status"] == "verified":
        tier = "fully_supported"
    else:
        tier = "partially_supported"
    base["support_tier"] = tier
    base["word_count"] = int(max(0, word_count))
    return base


def _norm_tags(values: Any) -> Set[str]:
    if not isinstance(values, list):
        return set()
    return {str(v).strip().lower() for v in values if isinstance(v, str) and v.strip()}


def score_word_exam_relevance(word_doc: Dict[str, Any], exam_slug: str) -> Dict[str, Any]:
    """Compute explainable, provenance-tagged relevance of one Word DNA record to an exam.

    Never presents inferred/estimated relevance as a verified exam tag.
    """
    slug = str(exam_slug or "").strip().lower()
    meta = EXAM_CATALOG_META.get(slug) or {}
    tags = _norm_tags(word_doc.get("exam_relevance"))
    has_tag = slug in tags
    cefr = str(word_doc.get("cefr") or "").strip().upper()
    target_cefr = {c.upper() for c in (meta.get("target_cefr") or [])}
    topic = str(word_doc.get("topic") or "").strip().lower()
    domains = {d.lower() for d in (meta.get("domains") or [])}
    importance = word_doc.get("academic_importance")
    imp_val = int(importance) if isinstance(importance, (int, float)) and not isinstance(importance, bool) else 0
    imp_val = max(0, min(5, imp_val))

    score = 0
    reasons: List[str] = []
    if has_tag:
        score += 55
        reasons.append(f"Tagged in Word DNA exam_relevance for {meta.get('name') or slug.upper()}")
    if cefr and cefr in target_cefr:
        score += 20
        reasons.append(f"CEFR {cefr} matches target band ({'/'.join(sorted(target_cefr))})")
    if topic and topic in domains:
        score += 10
        reasons.append(f"Topic '{topic}' matches exam domain")
    if imp_val >= 4:
        score += 10
        reasons.append(f"High academic importance ({imp_val}/5)")
    elif imp_val >= 2:
        score += 5
        reasons.append(f"Moderate academic importance ({imp_val}/5)")
    if word_doc.get("collocations"):
        score += 5
        reasons.append("Has collocation usage data")

    score = min(100, score)
    provenance = "verified_tag" if has_tag else "estimated_unverified"
    verification_status = "review" if has_tag else "estimated"
    return {
        "word_id": word_doc.get("id"),
        "exam_slug": slug,
        "relevance_score": score,
        "provenance": provenance,
        "verification_status": verification_status,
        "reasons": reasons or ["No verified exam linkage available; estimated from general metadata."],
    }


def word_exam_context(word_doc: Dict[str, Any]) -> Dict[str, Any]:
    """Return structured exam relevance entries for a Word DNA detail view."""
    tags = sorted(_norm_tags(word_doc.get("exam_relevance")))
    entries = [score_word_exam_relevance(word_doc, slug) for slug in tags]
    for e in entries:
        m = EXAM_CATALOG_META.get(e["exam_slug"]) or {}
        e["exam_name"] = m.get("name") or e["exam_slug"].upper()
        e["topic"] = word_doc.get("topic")
        e["cefr"] = word_doc.get("cefr")
    return {
        "has_verified_tags": bool(entries),
        "exams": entries,
    }


def validate_exam_content_item(item: Any) -> Dict[str, Any]:
    """Strictly validate an imported or generated exam content record.

    Blocks unverified content or missing provenance from publishing or
    masquerading as an official PYQ.
    """
    issues: List[str] = []
    if not isinstance(item, dict):
        return {"ok": False, "publish_allowed": False, "issues": ["item_not_a_dict"]}

    for field in ("source_name", "source_ref", "retrieved_at", "exam_slug", "verification_status", "license_status"):
        val = item.get(field)
        if not isinstance(val, str) or not val.strip():
            issues.append(f"missing_{field}")

    status = str(item.get("verification_status") or "").strip().lower()
    if status and status not in VERIFICATION_STATUSES:
        issues.append("invalid_verification_status")

    if item.get("is_official_pyq") is True and status != "verified":
        issues.append("unverified_content_cannot_claim_official_pyq")

    if item.get("is_ai_generated") is True and item.get("is_official_pyq") is True:
        issues.append("ai_generated_cannot_be_official_pyq")

    if item.get("is_ai_generated") is True and status == "verified":
        issues.append("ai_generated_requires_human_editorial_review")

    publish_allowed = (
        not issues
        and status == "verified"
        and item.get("license_status") not in ("restricted", "unknown", "")
        and item.get("is_ai_generated") is not True
    )
    return {"ok": not issues, "publish_allowed": publish_allowed, "issues": issues}


def validate_assessment_item(item: Any) -> Dict[str, Any]:
    """Deterministically validate one exam-style assessment item."""
    issues: List[str] = []
    if not isinstance(item, dict):
        return {"ok": False, "issues": ["item_not_a_dict"]}

    prompt = str(item.get("prompt") or "").strip()
    if len(prompt) < 10:
        issues.append("prompt_too_short")

    options = item.get("options")
    if not isinstance(options, list) or len(options) < 3:
        issues.append("insufficient_options")
        return {"ok": False, "issues": issues}

    cleaned = [str(o or "").strip() for o in options]
    if any(not o for o in cleaned):
        issues.append("blank_option")
    if len({o.lower() for o in cleaned}) != len(cleaned):
        issues.append("duplicate_options")

    ans_idx = item.get("answer_index")
    if isinstance(ans_idx, bool) or not isinstance(ans_idx, int) or ans_idx < 0 or ans_idx >= len(cleaned):
        issues.append("invalid_answer_index")

    if item.get("is_official_pyq") is True and item.get("verification_status") != "verified":
        issues.append("unverified_official_pyq_claim")

    if not str(item.get("explanation") or "").strip():
        issues.append("missing_explanation")

    if not str(item.get("source") or "").strip():
        issues.append("missing_source")

    return {"ok": not issues, "issues": issues}


def _deterministic_pick(seed: str, items: List[Any], k: int) -> List[Any]:
    ranked = sorted(items, key=lambda x: hashlib.sha256(f"{seed}:{x}".encode("utf-8")).hexdigest())
    return ranked[:k]


def build_exam_assessment(
    exam_slug: str,
    exam_words: List[Dict[str, Any]],
    *,
    limit: int = 5,
    include_answers: bool = False,
) -> Dict[str, Any]:
    """Build deterministic practice assessment items strictly from published Word DNA.

    Always labelled `is_official_pyq=False` and `source='vocabist_practice_generated'`.
    Never exposes `answer_index` unless `include_answers=True` (server-side grading).
    """
    slug = str(exam_slug or "").strip().lower()
    safe_limit = max(1, min(20, int(limit)))
    eligible = [
        w for w in exam_words
        if isinstance(w, dict)
        and isinstance(w.get("id"), str)
        and isinstance(w.get("headword"), str)
        and isinstance(w.get("simple_definition"), str)
        and w.get("simple_definition").strip()
    ]
    if len(eligible) < 4:
        return {
            "exam_slug": slug,
            "items": [],
            "insufficient_content": True,
            "is_official_pyq": False,
            "note": "Needs at least 4 published exam words with definitions to build practice questions.",
        }

    eligible_sorted = sorted(eligible, key=lambda w: w["id"])
    all_defs = {w["id"]: w["simple_definition"].strip() for w in eligible_sorted}
    items: List[Dict[str, Any]] = []

    for w in eligible_sorted:
        if len(items) >= safe_limit:
            break
        wid = w["id"]
        hw = w["headword"].strip()
        correct_def = all_defs[wid]
        distractor_ids = _deterministic_pick(
            f"{slug}:{wid}",
            [ow["id"] for ow in eligible_sorted if ow["id"] != wid and all_defs[ow["id"]].lower() != correct_def.lower()],
            3,
        )
        if len(distractor_ids) < 3:
            continue
        option_defs = [correct_def] + [all_defs[did] for did in distractor_ids]
        order = sorted(range(len(option_defs)), key=lambda i: hashlib.sha256(f"ord:{slug}:{wid}:{i}".encode()).hexdigest())
        shuffled = [option_defs[i] for i in order]
        answer_index = order.index(0)

        item = {
            "item_id": f"exq_{slug}_{wid}_def",
            "exam_slug": slug,
            "word_id": wid,
            "format": "definition_selection",
            "difficulty": w.get("cefr") or "B2",
            "prompt": f"Which definition best matches the word “{hw}”?",
            "options": shuffled,
            "answer_index": answer_index,
            "explanation": f"“{hw}” means: {correct_def}",
            "source": "vocabist_practice_generated",
            "is_official_pyq": False,
            "verification_status": "review",
            "review_status": "REVIEW",
        }
        v = validate_assessment_item(item)
        if not v["ok"]:
            continue
        if not include_answers:
            item = {k: val for k, val in item.items() if k != "answer_index"}
        items.append(item)

    return {
        "exam_slug": slug,
        "items": items,
        "insufficient_content": not items,
        "is_official_pyq": False,
        "note": "Practice questions generated from Vocabist Word DNA — not official examination PYQs.",
    }


def compute_exam_readiness(
    exam_slug: str,
    exam_words: List[Dict[str, Any]],
    progresses: Iterable[Dict[str, Any]],
    events: Iterable[Dict[str, Any]],
    now: datetime,
) -> Dict[str, Any]:
    """Transparent, evidence-based exam vocabulary readiness model.

    Strictly separates observed learner performance from estimated readiness
    and keeps FSRS-6 as the sole authority for review status and MASTERED.
    """
    now_aware = ai._aware(now) or datetime.now(timezone.utc)
    word_map = {w["id"]: w for w in exam_words if isinstance(w, dict) and isinstance(w.get("id"), str)}
    exam_ids = set(word_map.keys())
    prog_list = [p for p in progresses if isinstance(p, dict) and p.get("word_id") in exam_ids]
    prog_by_word = {p["word_id"]: p for p in prog_list}
    ev_list = [e for e in events if isinstance(e, dict) and ai._safe_props(e).get("word_id") in exam_ids]

    total = len(word_map)
    encountered = sum(1 for p in prog_list if int(p.get("times_seen") or 0) > 0)
    mastered = sum(1 for p in prog_list if str(p.get("status") or "").upper() == "MASTERED")
    learning = sum(1 for p in prog_list if str(p.get("status") or "").upper() in ("SEEN", "LEARNING", "RECALLING"))
    due_count = 0
    overdue_count = 0
    for p in prog_list:
        due = ai._aware(p.get("next_review_at"))
        if due and due <= now_aware:
            due_count += 1
            if now_aware - due >= sr.OVERDUE_AFTER:
                overdue_count += 1

    coverage_pct = round(100 * (encountered / total)) if total else 0
    mastery_pct = round(100 * (mastered / total)) if total else 0

    weakness_model = ai.build_weakness_model(prog_list, ev_list, word_map, now_aware)
    confusion_pairs = ai.detect_confusion_pairs(ev_list, word_map, now=now_aware)
    error_report = ai.classify_learner_events(ev_list, prog_by_word, now=now_aware)

    # Observed assessment performance across exam words (strictly >= MIN_ANSWERS_FOR_RATE)
    attempts = error_report["total_attempts"]
    correct = 0
    for e in ai._dedupe_safe(ev_list):
        ts = ai._aware(e.get("created_at"))
        c = ai._parse_correct(ai._safe_props(e).get("correct"))
        if ts is not None and (now_aware - timedelta(days=pi.WINDOW_DAYS)) <= ts <= now_aware and c is True:
            correct += 1
    perf_sufficient = attempts >= pi.MIN_ANSWERS_FOR_RATE
    accuracy_pct = round(100 * correct / attempts) if perf_sufficient else None

    if total == 0 or not perf_sufficient:
        readiness_status = "insufficient_data"
    elif mastery_pct >= 75 and (accuracy_pct or 0) >= 80 and overdue_count == 0 and not weakness_model["weak_words"]:
        readiness_status = "strong_progress"
    elif coverage_pct >= 40 and (accuracy_pct or 0) >= 65:
        readiness_status = "building"
    else:
        readiness_status = "early"

    return {
        "exam_slug": str(exam_slug or "").strip().lower(),
        "fsrs_authoritative": True,
        "readiness_status": readiness_status,
        "readiness_formula": "Separated components: coverage_pct = encountered/total, mastery_pct = mastered/total, observed accuracy_pct requires >=5 in-window attempts. Never claims exam-ready from definitions alone.",
        "coverage": {
            "total_words": total,
            "encountered": encountered,
            "learning": learning,
            "mastered": mastered,
            "remaining": max(0, total - encountered),
            "coverage_pct": coverage_pct,
            "mastery_pct": mastery_pct,
        },
        "retention": {
            "due_words": due_count,
            "overdue_words": overdue_count,
            "mastered_words": mastered,
        },
        "assessment_performance": {
            "attempts_in_window": attempts,
            "accuracy_pct": accuracy_pct,
            "evidence_status": "sufficient" if perf_sufficient else "insufficient_data",
        },
        "skill_readiness": weakness_model["skills"],
        "adaptive_remediation": {
            "weak_words_count": len(weakness_model["weak_words"]),
            "weak_words": weakness_model["weak_words"][:5],
            "confusion_pairs": confusion_pairs[:5],
            "weakest_skills": weakness_model["weakest_skills"],
        },
        "limitations": [
            "Observational readiness estimate based only on Vocabist published words for this exam.",
            "Does not predict official examination scores or guarantee exam outcomes.",
        ],
    }


def build_exam_pathway(
    exam_slug: str,
    exam_words: List[Dict[str, Any]],
    progresses: Iterable[Dict[str, Any]],
    events: Iterable[Dict[str, Any]],
    now: datetime,
    *,
    daily_minutes: int = 10,
) -> Dict[str, Any]:
    """Build deterministic, explainable exam pathway recommendations.

    Priority order:
      1. FSRS-6 due/overdue exam reviews (sole scheduling authority)
      2. Active exam confusion pairs
      3. Weak exam words
      4. Highest-relevance unstarted exam words
    """
    now_aware = ai._aware(now) or datetime.now(timezone.utc)
    slug = str(exam_slug or "").strip().lower()
    word_map = {w["id"]: w for w in exam_words if isinstance(w, dict) and isinstance(w.get("id"), str)}
    prog_list = [p for p in progresses if isinstance(p, dict) and p.get("word_id") in word_map]
    prog_by_word = {p["word_id"]: p for p in prog_list}
    ev_list = [e for e in events if isinstance(e, dict) and ai._safe_props(e).get("word_id") in word_map]

    due_ids = sorted(
        wid for wid, p in prog_by_word.items()
        if (d := ai._aware(p.get("next_review_at"))) is not None and d <= now_aware
    )
    weakness_model = ai.build_weakness_model(prog_list, ev_list, word_map, now_aware)
    confusion_pairs = ai.detect_confusion_pairs(ev_list, word_map, now=now_aware)

    steps: List[Dict[str, Any]] = []
    if due_ids:
        steps.append({
            "kind": "exam_fsrs_review",
            "category": "scheduled_review",
            "priority": 0,
            "title": f"Review {len(due_ids)} due exam {'word' if len(due_ids) == 1 else 'words'}",
            "reason": "Scheduled by FSRS-6; exam relevance never overrides due reviews.",
            "word_ids": due_ids[:10],
            "href": f"/session?source=exam&ref={slug}",
            "mode": "mixed_adaptive",
        })
    if confusion_pairs:
        top = confusion_pairs[0]
        steps.append({
            "kind": "exam_confusion_remediation",
            "category": "supplementary_practice",
            "priority": 1,
            "title": f"Distinguish “{top['word_a']}” vs “{top['word_b']}”",
            "reason": top["reason"],
            "word_ids": [top["word_a_id"], top["word_b_id"]],
            "href": top["href"],
            "mode": top["mode"],
        })
    if weakness_model["weak_words"]:
        wids = [w["word_id"] for w in weakness_model["weak_words"][:5]]
        steps.append({
            "kind": "exam_weak_remediation",
            "category": "supplementary_practice",
            "priority": 2,
            "title": f"Reinforce {len(wids)} weak exam {'word' if len(wids) == 1 else 'words'}",
            "reason": "Repeated recent mistakes or overdue status on exam vocabulary.",
            "word_ids": wids,
            "href": f"/session?source=list&ref={','.join(wids)}&mode=mixed_adaptive",
            "mode": "mixed_adaptive",
        })

    # Highest-relevance unstarted words
    unstarted = [
        (score_word_exam_relevance(w, slug)["relevance_score"], wid)
        for wid, w in word_map.items()
        if int((prog_by_word.get(wid) or {}).get("times_seen") or 0) == 0
    ]
    unstarted.sort(key=lambda t: (-t[0], t[1]))
    if unstarted:
        new_ids = [wid for _, wid in unstarted[:5]]
        steps.append({
            "kind": "exam_new_vocabulary",
            "category": "supplementary_practice",
            "priority": 3,
            "title": f"Learn {len(new_ids)} high-relevance new words",
            "reason": "Prioritised by exam relevance score and CEFR fit.",
            "word_ids": new_ids,
            "href": f"/session?source=list&ref={','.join(new_ids)}&mode=multiple_choice",
            "mode": "multiple_choice",
        })

    return {
        "exam_slug": slug,
        "fsrs_authoritative": True,
        "steps": steps,
    }


def build_exam_study_plan(
    exam_slug: str,
    total_words: int,
    encountered: int,
    due_words: int,
    *,
    daily_minutes: int = 10,
    exam_date: Optional[str] = None,
    today: Optional[date] = None,
) -> Dict[str, Any]:
    """Non-authoritative exam study pacing plan (never modifies FSRS intervals)."""
    ref_today = today or date.today()
    safe_minutes = max(5, min(60, int(daily_minutes or 10)))
    remaining = max(0, int(total_words) - int(encountered))
    days_left: Optional[int] = None
    if exam_date:
        try:
            ed = date.fromisoformat(str(exam_date).strip())
            days_left = (ed - ref_today).days
        except ValueError:
            days_left = None
    base_pace = max(5, round(safe_minutes * 1.2))
    recommended_new_per_day = (
        max(1, min(30, round(remaining / days_left))) if (days_left is not None and days_left > 0 and remaining > 0)
        else (0 if remaining == 0 else base_pace)
    )
    return {
        "exam_slug": str(exam_slug or "").strip().lower(),
        "fsrs_authoritative": True,
        "days_left": days_left,
        "remaining_new_words": remaining,
        "daily_minutes": safe_minutes,
        "due_review_load": int(max(0, due_words)),
        "recommended_new_words_per_day": recommended_new_per_day,
        "note": "Daily pacing target only; FSRS-6 remains authoritative for all review due dates and intervals.",
    }
