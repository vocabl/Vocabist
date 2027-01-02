"""Verified Indian Exam Content & Syllabus Intelligence (M1.5).

Pure Python, deterministic, zero AI calls, zero network I/O.
Builds on M1.4 (`exam_intelligence.py`) and preserves:
  - Word DNA (`public.words`) as the canonical vocabulary record.
  - FSRS-6 as the sole authority for review scheduling and MASTERED promotion.
  - Strict separation between official sources, licensed material, editorial
    practice, AI-generated practice, and unverified research leads.
  - Honest coverage labels — never fabricating official PYQs or percentages.
"""
from __future__ import annotations

import hashlib
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Optional, Set
from urllib.parse import urlparse

SOURCE_TYPES = (
    "official_syllabus",
    "official_historical_paper",
    "licensed_material",
    "editorial_practice",
    "ai_generated_practice",
    "unverified_research_lead",
)

REVIEW_STATUSES = (
    "research",
    "pending_review",
    "approved",
    "rejected",
    "needs_correction",
    "archived",
)

ALLOWED_RIGHTS_FOR_APPROVAL = frozenset({"public_domain", "government_open", "owned", "licensed"})
ALLOWED_RIGHTS_ALL = ALLOWED_RIGHTS_FOR_APPROVAL | frozenset({"reference_only", "restricted", "unclear"})

# Allowed status transitions for human review workflow
ALLOWED_TRANSITIONS: Dict[str, Set[str]] = {
    "research": {"pending_review", "rejected", "archived"},
    "pending_review": {"approved", "rejected", "needs_correction", "archived"},
    "needs_correction": {"pending_review", "rejected", "archived"},
    "approved": {"needs_correction", "archived"},
    "rejected": {"research", "archived"},
    "archived": {"research"},
}

COVERAGE_LABELS = (
    "verified",
    "partially_verified",
    "under_research",
    "awaiting_review",
    "not_yet_supported",
)

STALE_SOURCE_DAYS = 180

# Known issuing-authority domains (third-party prep sites are NEVER official).
OFFICIAL_DOMAINS: Dict[str, Set[str]] = {
    "ssc_cgl": {"ssc.gov.in"},
    "ssc_je": {"ssc.gov.in"},
    "scientific_assistant": {"ssc.gov.in"},
    "banking": {"ibps.in", "ibpsreg.ibps.in", "sbi.bank.in", "sbi.co.in"},
    "upsc": {"upsc.gov.in", "upsconline.gov.in"},
    "rpsc": {"rpsc.rajasthan.gov.in"},
    "rpsc_ae_chemical": {"rpsc.rajasthan.gov.in"},
    "rspcb_jee": {"environment.rajasthan.gov.in"},
}

# Verified issuing-authority portal registry (retrieved 2026-12-27).
# IMPORTANT: Only portal identity and official domain are verified here.
# Detailed syllabus PDFs and PYQ banks remain in `research` until downloaded,
# rights-checked, and approved by a human reviewer.
OFFICIAL_SOURCE_REGISTRY: List[Dict[str, Any]] = [
    {
        "source_id": "src_ssc_gov_portal",
        "title": "Staff Selection Commission — Official Portal (SSC CGL)",
        "publisher": "Staff Selection Commission (Government of India)",
        "exam_slug": "ssc_cgl",
        "exam_category": "general_competitive",
        "year": 2026,
        "section": "English Language and Comprehension",
        "source_url": "https://ssc.gov.in/",
        "retrieved_at": "2026-12-27",
        "source_type": "official_syllabus",
        "license_status": "reference_only",
        "verification_status": "research",
        "reviewer": None,
        "version": 1,
        "notes": "Official issuing authority portal verified. Detailed notification PDF ingestion and rights review pending.",
    },
    {
        "source_id": "src_ibps_portal",
        "title": "IBPS — Official Recruitment & Examination Portal",
        "publisher": "Institute of Banking Personnel Selection (India)",
        "exam_slug": "banking",
        "exam_category": "general_competitive",
        "year": 2026,
        "section": "English Language",
        "source_url": "https://www.ibps.in/",
        "retrieved_at": "2026-12-27",
        "source_type": "official_syllabus",
        "license_status": "reference_only",
        "verification_status": "research",
        "reviewer": None,
        "version": 1,
        "notes": "Official IBPS portal reference. No protected question text copied.",
    },
    {
        "source_id": "src_sbi_careers_portal",
        "title": "State Bank of India — Official Careers & Openings",
        "publisher": "State Bank of India",
        "exam_slug": "banking",
        "exam_category": "general_competitive",
        "year": 2026,
        "section": "English Language",
        "source_url": "https://sbi.bank.in/web/careers/current-openings",
        "retrieved_at": "2026-12-27",
        "source_type": "official_syllabus",
        "license_status": "reference_only",
        "verification_status": "research",
        "reviewer": None,
        "version": 1,
        "notes": "Official SBI careers portal verified (updated domain sbi.bank.in).",
    },
    {
        "source_id": "src_upsc_portal",
        "title": "UPSC — Official Examination Notifications Portal",
        "publisher": "Union Public Service Commission (India)",
        "exam_slug": "upsc",
        "exam_category": "general_competitive",
        "year": 2026,
        "section": "Compulsory English / Comprehension (CSAT)",
        "source_url": "https://www.upsc.gov.in/exam-notification/",
        "retrieved_at": "2026-12-27",
        "source_type": "official_syllabus",
        "license_status": "reference_only",
        "verification_status": "research",
        "reviewer": None,
        "version": 1,
        "notes": "Official UPSC notification portal verified. UPSC CSE tests reading comprehension & formal writing rather than standalone vocabulary lists.",
    },
    {
        "source_id": "src_rpsc_portal",
        "title": "RPSC — Official Portal (Rajasthan State Exams)",
        "publisher": "Rajasthan Public Service Commission",
        "exam_slug": "rpsc",
        "exam_category": "general_competitive",
        "year": 2026,
        "section": "General English",
        "source_url": "https://rpsc.rajasthan.gov.in/",
        "retrieved_at": "2026-12-27",
        "source_type": "official_syllabus",
        "license_status": "reference_only",
        "verification_status": "research",
        "reviewer": None,
        "version": 1,
        "notes": "Official RPSC portal reference. Syllabus PDF extraction pending human review.",
    },
    {
        "source_id": "src_rspcb_jee_portal",
        "title": "RSPCB — Official Recruitment Portal (Junior Environmental Engineer)",
        "publisher": "Rajasthan State Pollution Control Board",
        "exam_slug": "rspcb_jee",
        "exam_category": "technical_professional",
        "year": 2026,
        "section": "Environmental Engineering Technical Terminology",
        "source_url": "https://environment.rajasthan.gov.in/rpcb",
        "retrieved_at": "2026-12-27",
        "source_type": "official_syllabus",
        "license_status": "reference_only",
        "verification_status": "research",
        "reviewer": None,
        "version": 1,
        "notes": "Subject-specific technical examination; terminology is NOT classified as general English vocabulary.",
    },
    {
        "source_id": "src_rpsc_ae_chem_portal",
        "title": "RPSC — Assistant Engineer (Chemical) Reference Portal",
        "publisher": "Rajasthan Public Service Commission",
        "exam_slug": "rpsc_ae_chemical",
        "exam_category": "technical_professional",
        "year": 2026,
        "section": "Chemical Engineering Technical Terminology",
        "source_url": "https://rpsc.rajasthan.gov.in/",
        "retrieved_at": "2026-12-27",
        "source_type": "official_syllabus",
        "license_status": "reference_only",
        "verification_status": "research",
        "reviewer": None,
        "version": 1,
        "notes": "Subject-specific chemical engineering terminology only; notification verification pending.",
    },
    {
        "source_id": "src_ssc_je_portal",
        "title": "SSC — Junior Engineer (SSC JE) Reference Portal",
        "publisher": "Staff Selection Commission (Government of India)",
        "exam_slug": "ssc_je",
        "exam_category": "technical_professional",
        "year": 2026,
        "section": "Engineering Technical Terminology",
        "source_url": "https://ssc.gov.in/",
        "retrieved_at": "2026-12-27",
        "source_type": "official_syllabus",
        "license_status": "reference_only",
        "verification_status": "research",
        "reviewer": None,
        "version": 1,
        "notes": "Technical exam reference; subject-specific terminology kept separate from general English.",
    },
    {
        "source_id": "src_scientific_assistant_portal",
        "title": "SSC — Scientific Assistant Reference Portal",
        "publisher": "Staff Selection Commission (Government of India)",
        "exam_slug": "scientific_assistant",
        "exam_category": "technical_professional",
        "year": 2026,
        "section": "Scientific & Technical Terminology",
        "source_url": "https://ssc.gov.in/",
        "retrieved_at": "2026-12-27",
        "source_type": "official_syllabus",
        "license_status": "reference_only",
        "verification_status": "research",
        "reviewer": None,
        "version": 1,
        "notes": "Scientific Assistant syllabus verification pending issuing-authority PDF review.",
    },
]


def _parse_date(value: Any) -> Optional[datetime]:
    if not isinstance(value, str) or not value.strip():
        return None
    raw = value.strip()
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _is_official_domain(exam_slug: str, url: str) -> bool:
    try:
        host = (urlparse(url).hostname or "").lower().lstrip("www.")
    except Exception:
        return False
    if not host:
        return False
    allowed = OFFICIAL_DOMAINS.get(str(exam_slug or "").lower(), set())
    return any(host == d or host.endswith("." + d) for d in allowed)


def content_fingerprint(record: Dict[str, Any]) -> str:
    """Deterministic SHA-256 fingerprint for deduplicating exam content records."""
    parts = [
        str(record.get("exam_slug") or "").strip().lower(),
        str(record.get("section") or "").strip().lower(),
        str(record.get("year") or "").strip(),
        str(record.get("record_kind") or "vocab").strip().lower(),
        str(record.get("word_id") or record.get("term") or record.get("prompt") or "").strip().lower(),
    ]
    return hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()[:24]


def validate_source_record(src: Any) -> Dict[str, Any]:
    """Validate an exam source registry entry (rejects third-party sites claiming official status)."""
    issues: List[str] = []
    if not isinstance(src, dict):
        return {"ok": False, "issues": ["source_not_a_dict"], "is_official_domain": False}

    for field in ("source_id", "title", "publisher", "exam_slug", "source_url", "retrieved_at", "source_type", "license_status", "verification_status"):
        val = src.get(field)
        if not isinstance(val, str) or not val.strip():
            issues.append(f"missing_{field}")

    stype = str(src.get("source_type") or "").strip().lower()
    if stype and stype not in SOURCE_TYPES:
        issues.append("invalid_source_type")

    lic = str(src.get("license_status") or "").strip().lower()
    if lic and lic not in ALLOWED_RIGHTS_ALL:
        issues.append("invalid_license_status")

    rstatus = str(src.get("verification_status") or "").strip().lower()
    if rstatus and rstatus not in REVIEW_STATUSES:
        issues.append("invalid_verification_status")

    url = str(src.get("source_url") or "").strip()
    is_official = _is_official_domain(str(src.get("exam_slug") or ""), url) if url else False
    if stype in ("official_syllabus", "official_historical_paper") and url and not is_official:
        issues.append("third_party_url_cannot_claim_official_source")

    if url and urlparse(url).scheme not in ("https", "http"):
        issues.append("invalid_source_url_scheme")

    if src.get("retrieved_at") and _parse_date(src.get("retrieved_at")) is None:
        issues.append("invalid_retrieved_at")

    return {"ok": not issues, "issues": issues, "is_official_domain": is_official}


def ingest_exam_content_batch(
    records: Iterable[Dict[str, Any]],
    *,
    existing_fingerprints: Optional[Set[str]] = None,
) -> Dict[str, Any]:
    """Deterministically validate, deduplicate, and rights-gate an ingestion batch.

    Never auto-approves unverified or AI-generated content.
    When rights are `restricted`, `unclear`, or `reference_only`, forces
    `metadata_only=True` and strips protected question text.
    """
    seen: Set[str] = set(existing_fingerprints or set())
    accepted: List[Dict[str, Any]] = []
    duplicates: List[str] = []
    rejected: List[Dict[str, Any]] = []

    for rec in records:
        if not isinstance(rec, dict):
            rejected.append({"record": None, "issues": ["record_not_a_dict"]})
            continue
        issues: List[str] = []
        for field in ("exam_slug", "source_id", "source_type", "license_status"):
            if not isinstance(rec.get(field), str) or not rec.get(field).strip():
                issues.append(f"missing_{field}")

        stype = str(rec.get("source_type") or "").strip().lower()
        if stype and stype not in SOURCE_TYPES:
            issues.append("invalid_source_type")

        lic = str(rec.get("license_status") or "").strip().lower()
        if lic and lic not in ALLOWED_RIGHTS_ALL:
            issues.append("invalid_license_status")

        if rec.get("is_official_pyq") is True and stype != "official_historical_paper":
            issues.append("cannot_label_as_official_pyq")

        if stype == "ai_generated_practice" and rec.get("is_official_pyq") is True:
            issues.append("ai_generated_cannot_be_official_pyq")

        if rec.get("record_kind") == "vocab" and not (isinstance(rec.get("word_id"), str) and rec["word_id"].strip()):
            issues.append("missing_canonical_word_id")

        if issues:
            rejected.append({"exam_slug": rec.get("exam_slug"), "issues": issues})
            continue

        fp = content_fingerprint(rec)
        if fp in seen:
            duplicates.append(fp)
            continue
        seen.add(fp)

        metadata_only = lic in ("restricted", "unclear", "reference_only")
        out = dict(rec)
        out["fingerprint"] = fp
        out["metadata_only"] = metadata_only
        # Unverified/ingested content always enters as `research` or `pending_review` — NEVER `approved`
        out["review_status"] = "pending_review" if stype in ("editorial_practice", "licensed_material") else "research"
        out["version"] = int(rec.get("version") or 1)
        if metadata_only and "prompt" in out:
            out["prompt"] = None
            out["options"] = None
        if stype == "ai_generated_practice":
            out["is_official_pyq"] = False
        accepted.append(out)

    return {
        "accepted": accepted,
        "duplicates": duplicates,
        "rejected": rejected,
        "summary": {
            "accepted_count": len(accepted),
            "duplicate_count": len(duplicates),
            "rejected_count": len(rejected),
        },
    }


def transition_review_status(
    item: Dict[str, Any],
    to_status: str,
    *,
    reviewer_id: str,
    reason: str = "",
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    """Enforce the human editorial review state machine with immutable audit entry."""
    ts = (now or datetime.now(timezone.utc)).isoformat()
    current = str(item.get("review_status") or "research").strip().lower()
    target = str(to_status or "").strip().lower()

    if target not in REVIEW_STATUSES:
        return {"ok": False, "error": "invalid_target_status"}
    if not isinstance(reviewer_id, str) or not reviewer_id.strip():
        return {"ok": False, "error": "missing_reviewer_id"}
    if target not in ALLOWED_TRANSITIONS.get(current, set()):
        return {"ok": False, "error": f"transition_not_allowed:{current}->{target}"}
    if target in ("rejected", "needs_correction") and len(str(reason or "").strip()) < 3:
        return {"ok": False, "error": "reason_required"}

    if target == "approved":
        lic = str(item.get("license_status") or "").strip().lower()
        stype = str(item.get("source_type") or "").strip().lower()
        if lic not in ALLOWED_RIGHTS_FOR_APPROVAL:
            return {"ok": False, "error": "rights_do_not_permit_approval"}
        if stype in ("ai_generated_practice", "unverified_research_lead"):
            return {"ok": False, "error": "source_type_cannot_be_approved_as_verified"}
        if not item.get("source_id"):
            return {"ok": False, "error": "missing_source_provenance"}
        if item.get("is_official_pyq") is True and stype != "official_historical_paper":
            return {"ok": False, "error": "invalid_official_pyq_claim"}

    audit = {
        "from_status": current,
        "to_status": target,
        "reviewer_id": reviewer_id.strip(),
        "reason": str(reason or "").strip(),
        "decided_at": ts,
    }
    updated = dict(item)
    updated["review_status"] = target
    updated["reviewer_id"] = reviewer_id.strip()
    updated["reviewed_at"] = ts
    history = list(updated.get("audit_history") or [])
    history.append(audit)
    updated["audit_history"] = history
    return {"ok": True, "item": updated, "audit": audit}


def check_source_freshness(
    source: Dict[str, Any],
    *,
    now: Optional[datetime] = None,
    current_year: Optional[int] = None,
) -> Dict[str, Any]:
    """Flag stale sources (>180 days since retrieval) or year mismatches without overwriting content."""
    now_dt = now or datetime.now(timezone.utc)
    if now_dt.tzinfo is None:
        now_dt = now_dt.replace(tzinfo=timezone.utc)
    ref_year = current_year or now_dt.year
    retrieved = _parse_date(source.get("retrieved_at"))
    flags: List[str] = []
    if retrieved is None:
        flags.append("missing_retrieval_date")
    elif (now_dt - retrieved) > timedelta(days=STALE_SOURCE_DAYS):
        flags.append("source_stale_reverify")
    year = source.get("year")
    if isinstance(year, int) and year < ref_year - 1:
        flags.append("exam_year_outdated")
    return {
        "source_id": source.get("source_id"),
        "needs_reverification": bool(flags),
        "flags": flags,
    }


def get_sources_for_exam(exam_slug: str) -> List[Dict[str, Any]]:
    slug = str(exam_slug or "").strip().lower()
    return [dict(s) for s in OFFICIAL_SOURCE_REGISTRY if s["exam_slug"] == slug]


EXAMS_WITHOUT_ENGLISH_SECTION = frozenset({"ssc_je", "scientific_assistant"})


def compute_exam_coverage(
    exam_slug: str,
    *,
    sources: Optional[List[Dict[str, Any]]] = None,
    content_items: Optional[List[Dict[str, Any]]] = None,
    published_word_count: int = 0,
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    """Honest, denominator-backed coverage summary for an examination."""
    slug = str(exam_slug or "").strip().lower()
    srcs = sources if sources is not None else get_sources_for_exam(slug)
    pop_srcs = get_populated_sources_for_exam(slug)
    items = content_items or []
    syllabus = get_syllabus_for_exam(slug)
    freshness = [check_source_freshness(s, now=now) for s in srcs]
    stale_count = sum(1 for f in freshness if f["needs_reverification"])

    approved_pyqs = sum(1 for i in items if i.get("record_kind") == "pyq" and i.get("review_status") == "approved")
    approved_vocab = sum(
        1 for i in items
        if i.get("record_kind") == "vocab"
        and i.get("vocabulary_kind") != "technical_terminology"
        and i.get("review_status") == "approved"
    )
    approved_tech = sum(
        1 for i in items
        if i.get("vocabulary_kind") == "technical_terminology"
        and i.get("review_status") == "approved"
    )
    pending_review = sum(1 for i in items if i.get("review_status") == "pending_review")
    research_items = sum(1 for i in items if i.get("review_status") == "research")
    needs_correction = sum(1 for i in items if i.get("review_status") == "needs_correction")
    rejected_count = sum(1 for i in items if i.get("review_status") == "rejected")
    archived_count = sum(1 for i in items if i.get("review_status") == "archived")
    approved_sources = sum(1 for s in srcs if s.get("verification_status") == "approved")

    explicit_topics = sum(1 for t in syllabus if t.get("topic_origin") == "explicit_syllabus")
    editorial_topics = sum(1 for t in syllabus if t.get("topic_origin") == "editorial_classification")
    inferred_topics = sum(1 for t in syllabus if t.get("topic_origin") == "inferred_relevance")

    missing_areas: List[str] = []
    if approved_sources == 0:
        missing_areas.append("official_source_approval")
    if approved_pyqs == 0:
        missing_areas.append("verified_historical_questions")
    if slug not in EXAMS_WITHOUT_ENGLISH_SECTION and approved_vocab == 0:
        missing_areas.append("approved_general_vocabulary")
    if slug in {"rspcb_jee", "rpsc_ae_chemical", "ssc_je", "scientific_assistant"} and approved_tech == 0:
        missing_areas.append("approved_technical_terminology")
    if any(not s.get("downloaded_and_inspected") for s in pop_srcs):
        missing_areas.append("primary_official_pdf_download")

    if approved_sources > 0 and (approved_pyqs > 0 or approved_vocab > 0 or approved_tech > 0):
        label = "verified" if pending_review == 0 else "partially_verified"
    elif approved_vocab > 0 or approved_tech > 0:
        label = "partially_verified"
    elif pending_review > 0:
        label = "awaiting_review"
    elif srcs or research_items > 0 or published_word_count > 0:
        label = "under_research"
    else:
        label = "not_yet_supported"

    return {
        "exam_slug": slug,
        "coverage_label": label,
        "has_english_section": slug not in EXAMS_WITHOUT_ENGLISH_SECTION,
        "syllabus_sources_total": len(srcs),
        "syllabus_sources_approved": approved_sources,
        "official_syllabus_documents_acquired": sum(1 for s in pop_srcs if s.get("downloaded_and_inspected") and s.get("source_type") == "official_syllabus"),
        "source_documents_total": len(pop_srcs),
        "syllabus_topics_extracted": len(syllabus),
        "explicit_syllabus_topics": explicit_topics,
        "editorial_syllabus_topics": editorial_topics,
        "inferred_syllabus_topics": inferred_topics,
        "sources_needing_reverification": stale_count,
        "verified_historical_questions": approved_pyqs,
        "approved_vocabulary": approved_vocab,
        "approved_technical_terminology": approved_tech,
        "curated_practice_questions": sum(1 for i in items if i.get("record_kind") == "practice" and i.get("source_type") == "editorial_practice" and i.get("review_status") == "approved"),
        "ai_generated_practice_questions": sum(1 for i in items if i.get("source_type") == "ai_generated_practice" and i.get("review_status") == "approved"),
        "published_word_dna_count": int(max(0, published_word_count)),
        "pending_review_count": pending_review,
        "research_count": research_items,
        "needs_correction_count": needs_correction,
        "rejected_count": rejected_count,
        "archived_count": archived_count,
        "missing_content_areas": missing_areas,
        "note": "Counts reflect actual verified records only; unverified research leads are never counted as verified coverage.",
    }


_POPULATED_CACHE: Optional[Dict[str, Any]] = None


def reset_dataset_cache() -> None:
    """Clear the cached populated dataset (for tests)."""
    global _POPULATED_CACHE
    _POPULATED_CACHE = None


def load_populated_dataset() -> Dict[str, Any]:
    """Load the versioned Indian exam content dataset (read-only, cached)."""
    global _POPULATED_CACHE
    if _POPULATED_CACHE is not None:
        return _POPULATED_CACHE
    import json
    import os
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "indian_exam_content_v1.json")
    try:
        with open(path, "r", encoding="utf-8") as fh:
            _POPULATED_CACHE = json.load(fh)
    except Exception:
        _POPULATED_CACHE = {"sources": [], "syllabus_topics": [], "vocabulary_items": [], "practice_questions": []}
    return _POPULATED_CACHE


def get_populated_sources_for_exam(exam_slug: Optional[str] = None) -> List[Dict[str, Any]]:
    data = load_populated_dataset()
    srcs = list(data.get("sources") or [])
    if exam_slug is not None:
        slug = str(exam_slug).strip().lower()
        srcs = [s for s in srcs if s.get("exam_slug") == slug]
    return [dict(s) for s in srcs]


def syllabus_generation_status() -> Dict[str, Any]:
    """Truthful syllabus inventory from the versioned dataset shipped with the backend.

    This does not query a live database and does not start generation. A topic exists only when it is
    in the dataset. Review status is the dataset's own field, not a persisted admin decision.
    """
    data = load_populated_dataset()
    topics = list(data.get("syllabus_topics") or [])
    registered = sorted(set(OFFICIAL_DOMAINS) | {str(t.get("exam_slug") or "") for t in topics if t.get("exam_slug")})
    by: Dict[str, Dict[str, int]] = {}
    for slug in registered:
        by[slug] = {"topics": 0, "pending_review": 0, "research": 0, "approved": 0, "other": 0, "explicit_syllabus": 0}
    for t in topics:
        slug = str(t.get("exam_slug") or "")
        if slug not in by:
            by[slug] = {"topics": 0, "pending_review": 0, "research": 0, "approved": 0, "other": 0, "explicit_syllabus": 0}
            registered.append(slug)
        row = by[slug]
        row["topics"] += 1
        st = str(t.get("review_status") or "research").lower()
        if st in ("pending_review", "research", "approved"):
            row[st] += 1
        else:
            row["other"] += 1
        if t.get("topic_origin") == "explicit_syllabus":
            row["explicit_syllabus"] += 1
    exams = []
    for slug in sorted(by):
        row = by[slug]
        if row["topics"] == 0:
            state = "not_generated"
        elif row["approved"] == row["topics"]:
            state = "approved"
        elif row["research"] == row["topics"]:
            state = "research"
        else:
            state = "awaiting_review"
        exams.append({"exam_slug": slug, "state": state, **row, "generated": row["topics"] > 0})
    return {
        "dataset_id": data.get("dataset_id"),
        "retrieved_at": data.get("retrieved_at"),
        "source": "repository dataset (not a live database, not a generation job)",
        "live_database_queried": False,
        "exams_registered": len(exams),
        "exams_with_topics": sum(1 for e in exams if e["generated"]),
        "exams_not_generated": sum(1 for e in exams if not e["generated"]),
        "topics_total": len(topics),
        "topics_pending_review": sum(e["pending_review"] for e in exams),
        "topics_research": sum(e["research"] for e in exams),
        "topics_approved": sum(e["approved"] for e in exams),
        "topics_explicit_syllabus": sum(e["explicit_syllabus"] for e in exams),
        "failed_generation_jobs": None,
        "generation_jobs": {
            "available": False,
            "reason": "This pipeline stores syllabi in the versioned dataset. There is no syllabus generation-job table to count failures from.",
        },
        "note": "Nothing here is published to learners unless the dataset itself marks it approved. Human review stays mandatory.",
        "exams": exams,
    }


def get_syllabus_for_exam(exam_slug: str) -> List[Dict[str, Any]]:
    slug = str(exam_slug or "").strip().lower()
    data = load_populated_dataset()
    return [dict(t) for t in (data.get("syllabus_topics") or []) if t.get("exam_slug") == slug]


def get_all_populated_items(exam_slug: Optional[str] = None) -> List[Dict[str, Any]]:
    data = load_populated_dataset()
    combined = list(data.get("vocabulary_items") or []) + list(data.get("practice_questions") or [])
    if exam_slug is not None:
        slug = str(exam_slug).strip().lower()
        combined = [i for i in combined if i.get("exam_slug") == slug]
    return [dict(i) for i in combined]


def get_review_queue(exam_slug: Optional[str] = None, status: Optional[str] = None) -> List[Dict[str, Any]]:
    """Return items awaiting editorial review with full provenance (admin-only consumer)."""
    items = get_all_populated_items(exam_slug)
    if status:
        st = str(status).strip().lower()
        items = [i for i in items if str(i.get("review_status") or "").lower() == st]
    else:
        items = [i for i in items if str(i.get("review_status") or "").lower() in ("research", "pending_review", "needs_correction")]
    return items


def get_review_queue_summary(exam_slug: Optional[str] = None) -> Dict[str, Any]:
    """Return counts of populated items grouped by review_status and exam_slug."""
    items = get_all_populated_items(exam_slug)
    by_status: Dict[str, int] = {}
    by_exam: Dict[str, int] = {}
    for item in items:
        st = str(item.get("review_status") or "research").lower()
        ex = str(item.get("exam_slug") or "unknown").lower()
        by_status[st] = by_status.get(st, 0) + 1
        by_exam[ex] = by_exam.get(ex, 0) + 1
    return {"total": len(items), "by_status": by_status, "by_exam": by_exam}


def get_learner_exam_content(exam_slug: str) -> Dict[str, Any]:
    """Strictly return ONLY human-approved content to learners.

    Never exposes `research`, `pending_review`, `rejected`, `needs_correction`,
    or `archived` records as verified learner content.
    """
    slug = str(exam_slug or "").strip().lower()
    items = get_all_populated_items(slug)
    approved = [i for i in items if str(i.get("review_status") or "").lower() == "approved"]
    return {
        "exam_slug": slug,
        "has_english_section": slug not in EXAMS_WITHOUT_ENGLISH_SECTION,
        "approved_vocabulary": [
            i for i in approved
            if i.get("record_kind") == "vocab" and i.get("vocabulary_kind") != "technical_terminology"
        ],
        "approved_technical_terminology": [
            i for i in approved
            if i.get("record_kind") == "vocab" and i.get("vocabulary_kind") == "technical_terminology"
        ],
        "approved_questions": [
            {k: v for k, v in i.items() if k != "answer_index"}
            for i in approved
            if i.get("record_kind") in ("pyq", "practice")
        ],
        "pending_review_count": sum(1 for i in items if i.get("review_status") == "pending_review"),
        "research_count": sum(1 for i in items if i.get("review_status") == "research"),
        "candidate_vocabulary_count": sum(1 for i in items if i.get("record_kind") == "vocab"),
        "candidate_questions_count": sum(1 for i in items if i.get("record_kind") in ("pyq", "practice")),
        "note": "Only human-approved records appear in learner-facing verified datasets.",
    }

