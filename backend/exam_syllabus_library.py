"""Global English Exam Syllabus Library & Content Architecture (M3/M4).

Pure Python, deterministic, zero AI calls, zero network I/O. The only I/O is one cached read of
the versioned dataset `data/global_exam_syllabus_v1.json`, exactly as `indian_exam_content.py`
reads its own dataset.

Builds on M1.4 (`exam_intelligence.py`) and M1.5 (`indian_exam_content.py`) and preserves:
  - Word DNA (`public.words`) as the canonical vocabulary record. This module never stores a word;
    a vocabulary set holds lemma strings and `word_exam_links` maps a lemma to an exam and topic,
    so a word is never duplicated per exam.
  - FSRS-6 as the sole authority for review scheduling and MASTERED promotion.
  - The review statuses and rights vocabulary of `indian_exam_content` (imported, never redefined).
  - Honest provenance: nothing in the dataset is `approved`, no generated wordlist is ever labelled
    an official exam wordlist, and a source that could not be fetched is recorded as unverified
    rather than omitted or silently replaced with a third-party URL.
"""
from __future__ import annotations

import json
import os
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set
from urllib.parse import urlparse

from indian_exam_content import (
    REVIEW_STATUSES,
    validate_source_record,
)

DATASET_FILENAME = "global_exam_syllabus_v1.json"
SOURCES_LOG_FILENAME = "global_exam_syllabus_v1.sources.log.json"

#: The only provenance labels this library accepts. Ordered from strongest to weakest claim.
PROVENANCE_CLASSES = (
    "official_published_syllabus",
    "official_format_description",
    "expert_curated_exam_aligned",
    "ai_generated_draft_pending_review",
)

#: Provenance labels that may never be presented to a learner as official exam content.
NON_OFFICIAL_PROVENANCE = frozenset({"expert_curated_exam_aligned", "ai_generated_draft_pending_review"})

#: Required keys on every exam record. A record missing any of these is a structural defect.
REQUIRED_EXAM_FIELDS = (
    "exam_id",
    "official_name",
    "country_region",
    "exam_category",
    "exam_authority",
    "official_source_url",
    "source_verification_date",
    "source_http_status",
    "source_verified",
    "syllabus_version",
    "sections",
    "vocabulary_topics",
    "grammar_topics",
    "reading_skills",
    "question_types",
    "difficulty_levels",
    "cefr_mapping",
    "preparation_objectives",
    "word_categories",
    "provenance_class",
    "review_status",
    "last_verified",
    "notes",
)

REQUIRED_TOPIC_FIELDS = (
    "topic_id",
    "exam_id",
    "section",
    "skill",
    "title",
    "description",
    "parent_topic_id",
    "difficulty",
    "learning_objectives",
    "question_types",
    "vocabulary_set_ids",
    "source_references",
    "provenance_class",
    "review_status",
)

REQUIRED_VOCAB_SET_FIELDS = (
    "set_id",
    "title",
    "description",
    "cefr_level",
    "word_categories",
    "provenance_class",
    "review_status",
    "word_refs",
)

#: Issuing-authority domains per exam. A prep or coaching site is NEVER an official source, so a
#: record whose `official_source_url` is not on its authority's domain is a structural defect.
#: This mirrors `indian_exam_content.OFFICIAL_DOMAINS`, which only covers the eight Indian exam
#: slugs of M1.5 and therefore cannot judge the exams registered here.
OFFICIAL_AUTHORITY_DOMAINS: Dict[str, Set[str]] = {
    "ielts_academic": {"ielts.org"},
    "ielts_general_training": {"ielts.org"},
    "toefl_ibt": {"ets.org"},
    "pte_academic": {"pearsonpte.com"},
    "pte_core": {"pearsonpte.com"},
    "duolingo_english_test": {"duolingo.com"},
    "toeic_listening_reading": {"ets.org"},
    "toeic_speaking_writing": {"ets.org"},
    "cambridge_a2_key": {"cambridgeenglish.org"},
    "cambridge_b1_preliminary": {"cambridgeenglish.org"},
    "cambridge_b2_first": {"cambridgeenglish.org"},
    "cambridge_c1_advanced": {"cambridgeenglish.org"},
    "cambridge_c2_proficiency": {"cambridgeenglish.org"},
    "cambridge_b2_business_vantage": {"cambridgeenglish.org"},
    "linguaskill": {"cambridgeenglish.org"},
    "celpip_general": {"celpip.ca"},
    "oet": {"oet.com"},
    "languagecert_international_esol": {"languagecert.org"},
    "trinity_ise": {"trinitycollege.com"},
    "eiken": {"eiken.or.jp"},
    "michigan_ecpe": {"michiganassessment.org"},
    "michigan_met": {"michiganassessment.org"},
    "emsat_english": {"moe.gov.ae"},
    "aptis_esol": {"britishcouncil.org"},
    "itep_academic": {"itep-exam.com", "itepexam.com"},
    "gre_verbal_reasoning": {"ets.org"},
    "gmat_verbal_reasoning": {"mba.com"},
    "sat_reading_writing": {"collegeboard.org"},
    "act_english_reading": {"act.org"},
    "lsat_reading_comprehension": {"lsac.org"},
    "ssc_cgl": {"ssc.gov.in"},
    "ssc_chsl": {"ssc.gov.in"},
    "ssc_cpo": {"ssc.gov.in"},
    "ssc_mts": {"ssc.gov.in"},
    "ibps_po": {"ibps.in"},
    "ibps_clerk": {"ibps.in"},
    "ibps_rrb_officer_scale_1": {"ibps.in"},
    "sbi_po": {"sbi.bank.in", "sbi.co.in"},
    "sbi_clerk": {"sbi.bank.in", "sbi.co.in"},
    "upsc_cds": {"upsc.gov.in"},
    "upsc_nda": {"upsc.gov.in"},
    "upsc_capf": {"upsc.gov.in"},
    "afcat": {"cdac.in"},
    "cat_varc": {"iimcat.ac.in"},
    "xat_verbal_ability": {"xatonline.in"},
    "cuet_ug_english": {"nta.nic.in", "nta.ac.in"},
    "clat_english": {"consortiumofnlus.ac.in"},
    "snap_english": {"snaptest.org"},
    "rpsc_ras": {"rpsc.rajasthan.gov.in"},
    "ctet_english": {"ctet.nic.in"},
    "uppsc_english": {"uppsc.up.nic.in"},
    "bpsc_english": {"bpsc.bihar.gov.in"},
    "rbi_grade_b": {"rbi.org.in"},
    "lic_aao": {"licindia.in"},
}

_EMPTY_LIBRARY: Dict[str, Any] = {
    "schema_version": 0,
    "dataset_id": None,
    "retrieved_at": None,
    "editorial_notice": "",
    "provenance_classes": list(PROVENANCE_CLASSES),
    "sources": [],
    "exams": [],
    "topics": [],
    "vocabulary_sets": [],
    "word_exam_links": [],
}

_LIBRARY_CACHE: Optional[Dict[str, Any]] = None


# --------------------------------------------------------------------------- loading


def reset_cache() -> None:
    """Clear the cached dataset (for tests)."""
    global _LIBRARY_CACHE
    _LIBRARY_CACHE = None


def _dataset_path() -> str:
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", DATASET_FILENAME)


def load_library() -> Dict[str, Any]:
    """Load the versioned global exam syllabus dataset (read-only, cached, no network).

    Returns an empty library shape if the dataset cannot be read, so callers never crash on a
    missing file and never see half-loaded content.
    """
    global _LIBRARY_CACHE
    if _LIBRARY_CACHE is not None:
        return _LIBRARY_CACHE
    try:
        with open(_dataset_path(), "r", encoding="utf-8") as fh:
            data = json.load(fh)
        if not isinstance(data, dict):
            raise ValueError("dataset root is not an object")
        _LIBRARY_CACHE = data
    except Exception:
        _LIBRARY_CACHE = dict(_EMPTY_LIBRARY)
    return _LIBRARY_CACHE


def _norm(value: Any) -> str:
    return str(value or "").strip().lower()


def is_authority_domain(exam_id: str, url: str) -> bool:
    """True when `url` is on the issuing authority's own domain for `exam_id`."""
    allowed = OFFICIAL_AUTHORITY_DOMAINS.get(_norm(exam_id), set())
    if not allowed:
        return False
    try:
        host = (urlparse(str(url or "")).hostname or "").lower()
    except Exception:
        return False
    if not host:
        return False
    return any(host == d or host.endswith("." + d) for d in allowed)


# --------------------------------------------------------------------------- exams


def list_exams(category: Optional[str] = None, country: Optional[str] = None) -> List[Dict[str, Any]]:
    """Return exam records, optionally filtered by `exam_category` and/or `country_region`."""
    exams = list(load_library().get("exams") or [])
    if category is not None:
        cat = _norm(category)
        exams = [e for e in exams if _norm(e.get("exam_category")) == cat]
    if country is not None:
        ctry = _norm(country)
        exams = [e for e in exams if _norm(e.get("country_region")) == ctry]
    return [dict(e) for e in exams]


def get_exam(exam_id: str) -> Optional[Dict[str, Any]]:
    """Return one exam record by `exam_id`, or None when it is not registered."""
    eid = _norm(exam_id)
    for e in load_library().get("exams") or []:
        if _norm(e.get("exam_id")) == eid:
            return dict(e)
    return None


def get_sections(exam_id: str) -> List[Dict[str, Any]]:
    """Return the published section structure of an exam (empty when the authority published none)."""
    exam = get_exam(exam_id)
    if not exam:
        return []
    return [dict(s) for s in (exam.get("sections") or []) if isinstance(s, dict)]


# --------------------------------------------------------------------------- topics


def get_topics(
    exam_id: str,
    section: Optional[str] = None,
    parent_topic_id: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Return topics for an exam.

    `section` filters to one section. `parent_topic_id` filters to the children of one topic;
    pass the sentinel string ``"__root__"`` to get only top-level topics (those with a null parent).
    """
    eid = _norm(exam_id)
    topics = [t for t in (load_library().get("topics") or []) if _norm(t.get("exam_id")) == eid]
    if section is not None:
        sec = _norm(section)
        topics = [t for t in topics if _norm(t.get("section")) == sec]
    if parent_topic_id is not None:
        if parent_topic_id == "__root__":
            topics = [t for t in topics if t.get("parent_topic_id") in (None, "")]
        else:
            pid = _norm(parent_topic_id)
            topics = [t for t in topics if _norm(t.get("parent_topic_id")) == pid]
    return [dict(t) for t in topics]


def get_topic(topic_id: str) -> Optional[Dict[str, Any]]:
    """Return one topic by `topic_id`, or None when it does not exist."""
    tid = _norm(topic_id)
    for t in load_library().get("topics") or []:
        if _norm(t.get("topic_id")) == tid:
            return dict(t)
    return None


# --------------------------------------------------------------------------- vocabulary


def get_vocabulary_sets(exam_id: str) -> List[Dict[str, Any]]:
    """Return the vocabulary sets reachable from an exam's topics, de-duplicated and in dataset order."""
    wanted: Set[str] = set()
    for topic in get_topics(exam_id):
        for sid in topic.get("vocabulary_set_ids") or []:
            wanted.add(_norm(sid))
    if not wanted:
        return []
    return [
        dict(s)
        for s in (load_library().get("vocabulary_sets") or [])
        if _norm(s.get("set_id")) in wanted
    ]


def get_vocabulary_set(set_id: str) -> Optional[Dict[str, Any]]:
    """Return one vocabulary set by `set_id`, or None when it does not exist."""
    sid = _norm(set_id)
    for s in load_library().get("vocabulary_sets") or []:
        if _norm(s.get("set_id")) == sid:
            return dict(s)
    return None


def words_for_exam(exam_id: str) -> List[str]:
    """Return the de-duplicated lemmas linked to an exam, sorted.

    Lemmas come from `word_exam_links`: the word-to-exam relationship is a link, never a copy of a
    word record. The canonical word record stays in Word DNA (`public.words`).
    """
    eid = _norm(exam_id)
    lemmas: Set[str] = {
        str(link.get("lemma") or "").strip()
        for link in (load_library().get("word_exam_links") or [])
        if _norm(link.get("exam_id")) == eid and str(link.get("lemma") or "").strip()
    }
    return sorted(lemmas)


def exams_for_word(lemma: str) -> List[str]:
    """Return the exam ids linked to a lemma, sorted. The inverse of `words_for_exam`."""
    want = str(lemma or "").strip().lower()
    return sorted({
        str(link.get("exam_id") or "").strip()
        for link in (load_library().get("word_exam_links") or [])
        if str(link.get("lemma") or "").strip().lower() == want and link.get("exam_id")
    })


# --------------------------------------------------------------------------- reporting


def approved_only(items: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Filter any iterable of dataset records down to `review_status == 'approved'`.

    This returns an empty list for everything currently shipped, which is correct: human editorial
    review has not happened, so no record is approved and none may be shown to learners as verified.
    """
    return [dict(i) for i in items if isinstance(i, dict) and _norm(i.get("review_status")) == "approved"]


def coverage_report() -> List[Dict[str, Any]]:
    """Per-exam counts by `provenance_class` and `review_status`, across exams, topics and sets."""
    lib = load_library()
    topics_by_exam: Dict[str, List[Dict[str, Any]]] = {}
    for t in lib.get("topics") or []:
        topics_by_exam.setdefault(_norm(t.get("exam_id")), []).append(t)

    rows: List[Dict[str, Any]] = []
    for exam in lib.get("exams") or []:
        eid = _norm(exam.get("exam_id"))
        topics = topics_by_exam.get(eid, [])
        vsets = get_vocabulary_sets(eid)
        by_prov: Dict[str, int] = {pc: 0 for pc in PROVENANCE_CLASSES}
        by_review: Dict[str, int] = {rs: 0 for rs in REVIEW_STATUSES}
        for record in [exam, *topics, *vsets]:
            pc = _norm(record.get("provenance_class"))
            if pc in by_prov:
                by_prov[pc] += 1
            rs = _norm(record.get("review_status"))
            if rs in by_review:
                by_review[rs] += 1
        rows.append({
            "exam_id": exam.get("exam_id"),
            "official_name": exam.get("official_name"),
            "exam_category": exam.get("exam_category"),
            "country_region": exam.get("country_region"),
            "provenance_class": exam.get("provenance_class"),
            "review_status": exam.get("review_status"),
            "source_verified": bool(exam.get("source_verified")),
            "source_http_status": exam.get("source_http_status"),
            "sections": len(exam.get("sections") or []),
            "topics": len(topics),
            "vocabulary_sets": len(vsets),
            "linked_lemmas": len(words_for_exam(eid)),
            "counts_by_provenance_class": by_prov,
            "counts_by_review_status": by_review,
        })
    return rows


def _syllabus_completeness(exam: Dict[str, Any]) -> str:
    """Classify an exam as having a complete, incomplete or absent syllabus record."""
    sections = exam.get("sections") or []
    if not sections:
        return "without_syllabus"
    detail_fields = ("vocabulary_topics", "grammar_topics", "reading_skills", "question_types")
    if all(exam.get(f) for f in detail_fields):
        return "with_syllabus"
    return "incomplete_syllabus"


def library_status() -> Dict[str, Any]:
    """Truthful inventory of the shipped dataset.

    This does not query a live database and does not start or inspect any generation job. A topic
    exists only when it is in the dataset, and review status is the dataset's own field, not a
    persisted admin decision. Mirrors the honesty contract of
    `indian_exam_content.syllabus_generation_status()`.
    """
    lib = load_library()
    exams = list(lib.get("exams") or [])
    topics = list(lib.get("topics") or [])
    vsets = list(lib.get("vocabulary_sets") or [])
    links = list(lib.get("word_exam_links") or [])

    completeness = {"with_syllabus": 0, "incomplete_syllabus": 0, "without_syllabus": 0}
    for exam in exams:
        completeness[_syllabus_completeness(exam)] += 1

    exams_by_review: Dict[str, int] = {rs: 0 for rs in REVIEW_STATUSES}
    topics_by_review: Dict[str, int] = {rs: 0 for rs in REVIEW_STATUSES}
    exams_by_provenance: Dict[str, int] = {pc: 0 for pc in PROVENANCE_CLASSES}
    for exam in exams:
        exams_by_review[_norm(exam.get("review_status"))] = exams_by_review.get(
            _norm(exam.get("review_status")), 0) + 1
        exams_by_provenance[_norm(exam.get("provenance_class"))] = exams_by_provenance.get(
            _norm(exam.get("provenance_class")), 0) + 1
    for topic in topics:
        topics_by_review[_norm(topic.get("review_status"))] = topics_by_review.get(
            _norm(topic.get("review_status")), 0) + 1

    unique_lemmas = {str(l.get("lemma") or "").strip() for l in links if l.get("lemma")}

    return {
        "dataset_id": lib.get("dataset_id"),
        "schema_version": lib.get("schema_version"),
        "retrieved_at": lib.get("retrieved_at"),
        "source": "repository dataset (not a live database, not a generation job)",
        "live_database_queried": False,
        "exams_registered": len(exams),
        "exams_with_syllabus": completeness["with_syllabus"],
        "exams_with_incomplete_syllabus": completeness["incomplete_syllabus"],
        "exams_without_syllabus": completeness["without_syllabus"],
        "exams_by_provenance_class": exams_by_provenance,
        "exams_by_review_status": exams_by_review,
        "topics_total": len(topics),
        "topics_by_review_status": topics_by_review,
        "vocabulary_sets_total": len(vsets),
        "word_exam_links_total": len(links),
        "unique_lemmas_total": len(unique_lemmas),
        "approved_total": len(approved_only([*exams, *topics, *vsets])),
        "sources_verified": sum(1 for e in exams if e.get("source_verified")),
        "sources_unverified": sum(1 for e in exams if not e.get("source_verified")),
        "generation_jobs": {
            "available": False,
            "reason": "This library ships a versioned repository dataset. There is no syllabus "
                      "generation-job table to count jobs or failures from, so no job counts are reported.",
        },
        "sources_log": SOURCES_LOG_FILENAME,
        "note": "Nothing here is published to learners unless the dataset itself marks it approved. Human "
                "review stays mandatory, and no record in this dataset is approved.",
    }


# --------------------------------------------------------------------------- validation


def _source_records_for_validation() -> List[Dict[str, Any]]:
    """Adapt exam records to the `indian_exam_content.validate_source_record` shape.

    Only exams whose provenance claims an official document are adapted; the validator's purpose is
    to reject a third-party URL dressed up as an official source, and that check only applies where
    an official claim is actually being made.
    """
    out: List[Dict[str, Any]] = []
    for exam in load_library().get("exams") or []:
        if _norm(exam.get("provenance_class")) not in (
            "official_published_syllabus",
            "official_format_description",
        ):
            continue
        out.append({
            "source_id": "src_" + str(exam.get("exam_id") or ""),
            "title": str(exam.get("official_name") or ""),
            "publisher": str(exam.get("exam_authority") or ""),
            "exam_slug": str(exam.get("exam_id") or ""),
            "source_url": str(exam.get("official_source_url") or ""),
            "retrieved_at": str(exam.get("source_verification_date") or ""),
            "source_type": "official_syllabus",
            "license_status": "reference_only",
            "verification_status": str(exam.get("review_status") or ""),
        })
    return out


def validate_library() -> Dict[str, Any]:
    """Return structural issues in the shipped dataset. An empty `issues` list means it is sound.

    Checks identity and referential integrity (topic parents, vocabulary set ids, source references,
    link targets), the provenance and review vocabularies, the rule that nothing is approved, the
    rule that a verified source must carry a real recorded HTTP status, and word de-duplication.
    Reuses `indian_exam_content.validate_source_record` for exams that claim an official source.
    """
    lib = load_library()
    exams = list(lib.get("exams") or [])
    topics = list(lib.get("topics") or [])
    vsets = list(lib.get("vocabulary_sets") or [])
    links = list(lib.get("word_exam_links") or [])
    sources = list(lib.get("sources") or [])

    issues: List[str] = []
    exam_ids: Set[str] = set()
    topic_ids: Set[str] = set()
    set_ids: Set[str] = set()
    source_ids = {str(s.get("source_id") or "") for s in sources}

    for exam in exams:
        eid = str(exam.get("exam_id") or "")
        if not eid:
            issues.append("exam_missing_exam_id")
            continue
        if eid in exam_ids:
            issues.append(f"duplicate_exam_id:{eid}")
        exam_ids.add(eid)
        for field in REQUIRED_EXAM_FIELDS:
            if field not in exam:
                issues.append(f"exam_missing_field:{eid}:{field}")
        if _norm(exam.get("provenance_class")) not in PROVENANCE_CLASSES:
            issues.append(f"exam_invalid_provenance_class:{eid}")
        if _norm(exam.get("review_status")) not in REVIEW_STATUSES:
            issues.append(f"exam_invalid_review_status:{eid}")
        if _norm(exam.get("review_status")) == "approved":
            issues.append(f"exam_approved_without_human_review:{eid}")
        status = exam.get("source_http_status")
        if exam.get("source_verified") and not (isinstance(status, int) and 200 <= status < 400):
            issues.append(f"exam_claims_verification_without_status:{eid}")
        if not exam.get("source_verified") and not str(exam.get("notes") or "").strip():
            issues.append(f"exam_unverified_without_explanation:{eid}")
        url = str(exam.get("official_source_url") or "")
        if not url.startswith(("http://", "https://")):
            issues.append(f"exam_invalid_source_url:{eid}")
        for entry in exam.get("vocabulary_topics") or []:
            if not isinstance(entry, dict):
                issues.append(f"exam_vocabulary_topic_not_labelled:{eid}")
            elif _norm(entry.get("provenance_class")) != "expert_curated_exam_aligned":
                issues.append(f"exam_vocabulary_topic_claims_official_list:{eid}")

    for vset in vsets:
        sid = str(vset.get("set_id") or "")
        if not sid:
            issues.append("vocabulary_set_missing_set_id")
            continue
        if sid in set_ids:
            issues.append(f"duplicate_set_id:{sid}")
        set_ids.add(sid)
        for field in REQUIRED_VOCAB_SET_FIELDS:
            if field not in vset:
                issues.append(f"vocabulary_set_missing_field:{sid}:{field}")
        if _norm(vset.get("provenance_class")) not in PROVENANCE_CLASSES:
            issues.append(f"vocabulary_set_invalid_provenance_class:{sid}")
        if _norm(vset.get("review_status")) not in REVIEW_STATUSES:
            issues.append(f"vocabulary_set_invalid_review_status:{sid}")
        if _norm(vset.get("review_status")) == "approved":
            issues.append(f"vocabulary_set_approved_without_human_review:{sid}")
        for lemma in vset.get("word_refs") or []:
            if not isinstance(lemma, str) or not lemma.strip():
                issues.append(f"vocabulary_set_invalid_word_ref:{sid}")

    for topic in topics:
        tid = str(topic.get("topic_id") or "")
        if not tid:
            issues.append("topic_missing_topic_id")
            continue
        if tid in topic_ids:
            issues.append(f"duplicate_topic_id:{tid}")
        topic_ids.add(tid)
        for field in REQUIRED_TOPIC_FIELDS:
            if field not in topic:
                issues.append(f"topic_missing_field:{tid}:{field}")
        if _norm(topic.get("provenance_class")) not in PROVENANCE_CLASSES:
            issues.append(f"topic_invalid_provenance_class:{tid}")
        if _norm(topic.get("review_status")) not in REVIEW_STATUSES:
            issues.append(f"topic_invalid_review_status:{tid}")
        if _norm(topic.get("review_status")) == "approved":
            issues.append(f"topic_approved_without_human_review:{tid}")
        if str(topic.get("exam_id") or "") not in exam_ids:
            issues.append(f"topic_unknown_exam_id:{tid}")
        for sid in topic.get("vocabulary_set_ids") or []:
            if str(sid) not in set_ids:
                issues.append(f"topic_unknown_vocabulary_set:{tid}:{sid}")
        for ref in topic.get("source_references") or []:
            if str(ref) not in source_ids:
                issues.append(f"topic_unknown_source_reference:{tid}:{ref}")

    # parent resolution needs the full id set, so it runs after the first pass
    for topic in topics:
        parent = topic.get("parent_topic_id")
        if parent in (None, ""):
            continue
        if str(parent) not in topic_ids:
            issues.append(f"topic_unresolved_parent:{topic.get('topic_id')}:{parent}")
        elif str(parent) == str(topic.get("topic_id")):
            issues.append(f"topic_is_its_own_parent:{topic.get('topic_id')}")

    # de-duplication: a lemma belongs to exactly one vocabulary set; exam relevance is a link
    lemma_owner: Dict[str, str] = {}
    for vset in vsets:
        for lemma in vset.get("word_refs") or []:
            key = str(lemma).strip().lower()
            if key in lemma_owner:
                issues.append(f"duplicate_word_record:{key}:{lemma_owner[key]}:{vset.get('set_id')}")
            else:
                lemma_owner[key] = str(vset.get("set_id"))

    seen_links: Set[tuple] = set()
    for link in links:
        lemma = str(link.get("lemma") or "").strip()
        eid = str(link.get("exam_id") or "")
        tid = str(link.get("topic_id") or "")
        if not lemma or lemma.lower() not in lemma_owner:
            issues.append(f"link_unknown_lemma:{lemma}")
        if eid not in exam_ids:
            issues.append(f"link_unknown_exam_id:{eid}")
        if tid not in topic_ids:
            issues.append(f"link_unknown_topic_id:{tid}")
        if not str(link.get("relevance_basis") or "").strip():
            issues.append(f"link_missing_relevance_basis:{lemma}:{eid}")
        key = (lemma.lower(), eid, tid)
        if key in seen_links:
            issues.append(f"duplicate_word_exam_link:{lemma}:{eid}:{tid}")
        seen_links.add(key)

    # Reuse indian_exam_content.validate_source_record for field, type, rights, status and URL
    # checks. Its official-domain rule is evaluated against OFFICIAL_DOMAINS, which only knows the
    # eight Indian slugs of M1.5, so that one issue is re-decided here against this module's own
    # authority registry instead of being inherited blindly.
    source_validation: List[Dict[str, Any]] = []
    for rec in _source_records_for_validation():
        result = validate_source_record(rec)
        on_authority = is_authority_domain(rec["exam_slug"], rec["source_url"])
        inherited = [i for i in result["issues"] if i != "third_party_url_cannot_claim_official_source"]
        if not on_authority:
            inherited.append("source_url_not_on_issuing_authority_domain")
        source_validation.append({
            "source_id": rec["source_id"],
            "ok": not inherited,
            "issues": inherited,
            "is_official_domain": on_authority,
        })
        issues.extend(f"source_invalid:{rec['source_id']}:{i}" for i in inherited)

    return {
        "ok": not issues,
        "issues": issues,
        "counts": {
            "exams": len(exams),
            "topics": len(topics),
            "vocabulary_sets": len(vsets),
            "word_exam_links": len(links),
            "unique_lemmas": len(lemma_owner),
        },
        "source_validation": source_validation,
        "note": "validate_source_record is applied only to exams that claim an official source; its "
                "third-party-domain rule is re-decided against OFFICIAL_AUTHORITY_DOMAINS because "
                "indian_exam_content.OFFICIAL_DOMAINS does not cover these exam ids.",
    }


__all__: Sequence[str] = (
    "DATASET_FILENAME",
    "SOURCES_LOG_FILENAME",
    "PROVENANCE_CLASSES",
    "NON_OFFICIAL_PROVENANCE",
    "OFFICIAL_AUTHORITY_DOMAINS",
    "is_authority_domain",
    "REQUIRED_EXAM_FIELDS",
    "REQUIRED_TOPIC_FIELDS",
    "REQUIRED_VOCAB_SET_FIELDS",
    "load_library",
    "reset_cache",
    "list_exams",
    "get_exam",
    "get_sections",
    "get_topics",
    "get_topic",
    "get_vocabulary_sets",
    "get_vocabulary_set",
    "words_for_exam",
    "exams_for_word",
    "approved_only",
    "coverage_report",
    "library_status",
    "validate_library",
)
