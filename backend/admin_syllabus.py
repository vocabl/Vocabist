"""Admin 2.0 syllabus management (PHASE 5): dashboard, browsing and human review of syllabus topics.

Two versioned repository datasets describe exam syllabi, and this module is a read-and-review surface over
both of them. It never generates content and never publishes anything to learners.

* ``exam_syllabus_library`` (data/global_exam_syllabus_v1.json): 54 exams, 112 topics, 12 vocabulary sets.
* ``indian_exam_content`` (data/indian_exam_content_v1.json): the 8 Indian exam slugs of M1.5.

What the numbers mean
---------------------
Every dashboard figure is taken from one of those two datasets and is labelled with the dataset it came from
(``by_source``). Nothing is combined silently, and a figure a dataset does not provide is reported as
``{"available": false, "reason": ...}`` instead of a zero.

There is NO syllabus generation pipeline in this backend. ``ai.jobs`` / ``generation_job_store``
(``ai_generation_jobs``, proposed migration 027) and ``POST /api/admin/vocabulary/bulk-generate`` generate
*word* records, never syllabus topics, and both dataset modules already say so themselves
(``indian_exam_content.syllabus_generation_status()["generation_jobs"]["available"] is False`` and the same in
``exam_syllabus_library.library_status()``). So this module exposes the honest state through
``GET /api/admin/syllabus/generation`` and the dashboard's ``generation`` block; it offers no trigger, and
generation failures and last-generation timestamps are reported as unavailable, with the reason, never as 0.

Review and persistence (the decision taken here)
-----------------------------------------------
Syllabus review decisions have **no database table in this branch**. The ``exam_review_decisions`` table of
proposed migration 047 does not fit them: its primary key must match ``^[0-9a-f]{16,64}$`` (a topic id is
``tp_ielts_academic__listening``), its ``content_hash`` must match ``^eh1:[0-9a-f]{64}$``, and its
``source_type`` / ``license_status`` CHECKs accept only the ``indian_exam_content`` source vocabulary, which a
syllabus topic does not have (a topic carries ``provenance_class``). Forcing a topic into those columns would
mean inventing a source type and a licence for it, so this module does **not** reuse that table.

Therefore, following ``admin_exam_review``'s precedent for a store that is not available:

* With the PostgreSQL admin stores (``repo.ADMIN_V2_SQL``) there is no table at all, so every review call
  returns 503 ``{"code": "store_unavailable", ... "Nothing changed."}`` and the admin page disables the
  review buttons with that reason.
* Otherwise (tests, local development) decisions go to a process-memory store, exactly as
  ``admin_exam_review.MemoryExamReviewStore`` does for a non-PostgreSQL repository.

Because neither path is durable, every review response carries ``"persisted": false`` together with the store
kind and the reason. The durable record of a decision is its ``admin_action_log`` row (migration 045), which
``audit_required`` writes *before* the decision; the outcome row follows.

Approval gate
-------------
An ``approved`` transition goes through ``approval_blockers``, the syllabus-shaped counterpart of
``admin_exam_review.approval_blockers``: content whose ``provenance_class`` is
``ai_generated_draft_pending_review`` can never be approved as verified, an official claim must be backed by a
verified source on the issuing authority's own domain, and every source reference and vocabulary set must
exist in the library. A blocked approval returns 422 ``{"code": "approval_blocked", "blockers": [...]}``.

The state machine is ``indian_exam_content.ALLOWED_TRANSITIONS`` (an illegal transition is refused with 422
``{"code": "transition_refused"}``). ``indian_exam_content.transition_review_status`` itself is not called:
its approval branch checks ``license_status``, ``source_type`` and ``source_id``, fields a syllabus record
does not have, and mapping ``provenance_class`` onto a source type would fabricate a claim. The statuses, the
transition table and the reason rule are its own; only the rights check is replaced by ``approval_blockers``.

Learner-facing content does not change from here: learners see only what a dataset itself marks approved, and
no record in either dataset is approved.
"""
from __future__ import annotations

import hashlib
import json
import threading
from collections import Counter
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from fastapi import Body, Depends, HTTPException, Query, Request

from admin_store import AdminStoreUnavailable

#: Topic fields that are review bookkeeping, not content: a decision is bound to the content only.
REVIEW_FIELDS = ("review_status", "reviewer_id", "reviewed_at", "audit_history", "version")

#: Provenance labels that claim a published official document.
OFFICIAL_PROVENANCE = ("official_published_syllabus", "official_format_description")

#: At most this many topic ids in one bulk review request (as for POST /api/admin/vocabulary/bulk-approve).
BULK_MAX = 100

LEARNER_NOTE = ("Learner-facing content does not change from here: learners see only what the versioned dataset "
                "itself marks approved, and no record in either dataset is approved. Publishing reviewed syllabus "
                "content to learners is a separate owner decision.")

GENERATION_UNAVAILABLE: Dict[str, Any] = {
    "available": False,
    "reason": "There is no syllabus generation pipeline in this backend, so syllabus generation cannot be started "
              "from here and no job, failure or last-run timestamp can be reported.",
    "checked": [
        "ai.jobs / generation_job_store (ai_generation_jobs, proposed migration 027) holds vocabulary word "
        "generation jobs only; it has no syllabus job kind.",
        "POST /api/admin/vocabulary/bulk-generate generates word records through content_ingest.ingest_word; it "
        "never writes a syllabus topic.",
        "indian_exam_content.syllabus_generation_status() and exam_syllabus_library.library_status() both report "
        "generation_jobs.available = false for the same reason.",
    ],
    "what_exists_instead": "Syllabi ship as versioned repository datasets (data/global_exam_syllabus_v1.json, "
                           "data/indian_exam_content_v1.json). A syllabus changes by changing the dataset in the "
                           "repository; this admin surface reads it and records human review decisions.",
    "wired_to_vocabulary_jobs": False,
}


class ReviewConflict(Exception):
    def __init__(self, version: int):
        super().__init__(f"version {version}")
        self.version = version


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _norm(value: Any) -> str:
    return str(value or "").strip().lower()


# ------------------------------------------------------------------------------------------ dataset reads
def library_snapshot() -> Dict[str, Any]:
    """The global syllabus library as id-keyed copies, from the server's own dataset only."""
    import exam_syllabus_library as esl

    lib = esl.load_library()
    return {
        "dataset_id": str(lib.get("dataset_id") or "global_exam_syllabus"),
        "retrieved_at": lib.get("retrieved_at"),
        "exams": {str(e.get("exam_id")): dict(e) for e in (lib.get("exams") or []) if e.get("exam_id")},
        "topics": {str(t.get("topic_id")): dict(t) for t in (lib.get("topics") or []) if t.get("topic_id")},
        "vocabulary_sets": {str(s.get("set_id")): dict(s) for s in (lib.get("vocabulary_sets") or [])
                            if s.get("set_id")},
        "sources": {str(s.get("source_id")): dict(s) for s in (lib.get("sources") or []) if s.get("source_id")},
        "links": [dict(l) for l in (lib.get("word_exam_links") or [])],
    }


def content_hash(topic: Dict[str, Any]) -> str:
    """sy1:<sha256> over a topic's content (review bookkeeping excluded)."""
    body = {k: v for k, v in topic.items() if k not in REVIEW_FIELDS}
    canon = json.dumps(body, sort_keys=True, separators=(",", ":"), default=str, ensure_ascii=False)
    return "sy1:" + hashlib.sha256(canon.encode("utf-8")).hexdigest()


def effective(topic: Dict[str, Any], decision: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """The status that applies now: a decision applies only to the exact topic content it was made for."""
    h = content_hash(topic)
    base = _norm(topic.get("review_status")) or "research"
    if not decision:
        return {"status": base, "version": 0, "stale": False, "content_hash": h}
    if decision.get("content_hash") != h:
        return {"status": base, "version": int(decision.get("version") or 0), "stale": True, "content_hash": h}
    return {"status": _norm(decision.get("review_status")) or base, "version": int(decision.get("version") or 0),
            "stale": False, "content_hash": h}


def approval_blockers(topic: Dict[str, Any], snapshot: Dict[str, Any]) -> List[str]:
    """Why the server would refuse to approve this topic (empty: approval is allowed)."""
    import exam_syllabus_library as esl

    out: List[str] = []
    prov = _norm(topic.get("provenance_class"))
    exam_id = str(topic.get("exam_id") or "")
    exam = snapshot["exams"].get(exam_id)

    if prov == "ai_generated_draft_pending_review":
        out.append("ai_generated_draft_cannot_be_approved_as_verified")
    if prov not in esl.PROVENANCE_CLASSES:
        out.append("invalid_provenance_class")
    if not exam:
        out.append("exam_not_registered")
    refs = [str(r) for r in (topic.get("source_references") or [])]
    if not refs:
        out.append("missing_source_provenance")
    elif any(r not in snapshot["sources"] for r in refs):
        out.append("source_not_in_registry")
    if prov in OFFICIAL_PROVENANCE and exam:
        if not exam.get("source_verified"):
            out.append("official_claim_not_backed_by_a_verified_source")
        if not esl.is_authority_domain(exam_id, str(exam.get("official_source_url") or "")):
            out.append("source_not_on_official_domain")
    for sid in topic.get("vocabulary_set_ids") or []:
        vset = snapshot["vocabulary_sets"].get(str(sid))
        if vset is None:
            out.append("vocabulary_set_not_in_library")
        elif _norm(vset.get("provenance_class")) == "ai_generated_draft_pending_review":
            out.append("vocabulary_set_is_an_ai_generated_draft")
    if not str(topic.get("title") or "").strip() or not str(topic.get("description") or "").strip():
        out.append("incomplete_topic_record")
    return sorted(set(out))


def topic_depth(topic: Dict[str, Any], topics: Dict[str, Dict[str, Any]]) -> int:
    """How deep the topic sits in the parent chain (0 for a top-level topic). Cycle-safe."""
    depth, seen, cur = 0, {str(topic.get("topic_id"))}, topic
    while cur.get("parent_topic_id"):
        pid = str(cur["parent_topic_id"])
        if pid in seen or pid not in topics:
            break
        seen.add(pid)
        cur = topics[pid]
        depth += 1
    return depth


def topic_summary(topic: Dict[str, Any], snapshot: Dict[str, Any], decision: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    eff = effective(topic, decision)
    exam = snapshot["exams"].get(str(topic.get("exam_id") or ""))
    return {
        "topic_id": str(topic.get("topic_id")),
        "exam_id": topic.get("exam_id"),
        "exam_name": (exam or {}).get("official_name"),
        "section": topic.get("section"),
        "skill": topic.get("skill"),
        "title": topic.get("title"),
        "parent_topic_id": topic.get("parent_topic_id"),
        "depth": topic_depth(topic, snapshot["topics"]),
        "difficulty": topic.get("difficulty"),
        "vocabulary_set_ids": list(topic.get("vocabulary_set_ids") or []),
        "source_references": list(topic.get("source_references") or []),
        "provenance_class": topic.get("provenance_class"),
        "dataset_status": topic.get("review_status"),
        "status": eff["status"],
        "version": eff["version"],
        "stale": eff["stale"],
        "content_hash": eff["content_hash"],
        "approval_blockers": approval_blockers(topic, snapshot),
    }


def syllabus_state(exam: Dict[str, Any]) -> str:
    """with_syllabus / incomplete_syllabus / without_syllabus, by the library's own rule (no second rule here)."""
    import exam_syllabus_library as esl

    return esl._syllabus_completeness(exam)  # noqa: SLF001 - one classification rule, shared on purpose


def exam_rows(snapshot: Dict[str, Any]) -> List[Dict[str, Any]]:
    """One row per registered exam with its topic, section and vocabulary counts (dataset figures only)."""
    topics_by_exam: Dict[str, List[Dict[str, Any]]] = {}
    for t in snapshot["topics"].values():
        topics_by_exam.setdefault(str(t.get("exam_id") or ""), []).append(t)
    lemmas_by_exam: Dict[str, set] = {}
    for link in snapshot["links"]:
        lemma = str(link.get("lemma") or "").strip()
        if lemma:
            lemmas_by_exam.setdefault(str(link.get("exam_id") or ""), set()).add(lemma.lower())

    rows: List[Dict[str, Any]] = []
    for exam_id, exam in snapshot["exams"].items():
        topics = topics_by_exam.get(exam_id, [])
        sets = {str(s) for t in topics for s in (t.get("vocabulary_set_ids") or [])}
        rows.append({
            "exam_id": exam_id,
            "official_name": exam.get("official_name"),
            "exam_category": exam.get("exam_category"),
            "country_region": exam.get("country_region"),
            "exam_authority": exam.get("exam_authority"),
            "official_source_url": exam.get("official_source_url"),
            "provenance_class": exam.get("provenance_class"),
            "review_status": exam.get("review_status"),
            "source_verified": bool(exam.get("source_verified")),
            "source_http_status": exam.get("source_http_status"),
            "syllabus_state": syllabus_state(exam),
            "sections": len(exam.get("sections") or []),
            "topics": len(topics),
            "vocabulary_sets": len(sets),
            "linked_lemmas": len(lemmas_by_exam.get(exam_id, set())),
        })
    rows.sort(key=lambda r: r["exam_id"])
    return rows


def gap_report(snapshot: Dict[str, Any]) -> Dict[str, Any]:
    """Missing syllabus structure: registered exams with no topic, and topics with no vocabulary set."""
    topics_by_exam: Dict[str, List[Dict[str, Any]]] = {}
    for t in snapshot["topics"].values():
        topics_by_exam.setdefault(str(t.get("exam_id") or ""), []).append(t)

    exams_without_topics = [{"exam_id": eid, "official_name": e.get("official_name"),
                             "exam_category": e.get("exam_category"), "country_region": e.get("country_region"),
                             "sections": len(e.get("sections") or []), "syllabus_state": syllabus_state(e)}
                            for eid, e in sorted(snapshot["exams"].items()) if not topics_by_exam.get(eid)]
    topics_without_vocabulary = [{"topic_id": str(t.get("topic_id")), "exam_id": t.get("exam_id"),
                                  "section": t.get("section"), "title": t.get("title"),
                                  "provenance_class": t.get("provenance_class")}
                                 for t in sorted(snapshot["topics"].values(), key=lambda x: str(x.get("topic_id")))
                                 if not (t.get("vocabulary_set_ids") or [])]
    linked_sets = {str(s) for t in snapshot["topics"].values() for s in (t.get("vocabulary_set_ids") or [])}
    unlinked_sets = [{"set_id": sid, "title": s.get("title"), "cefr_level": s.get("cefr_level"),
                      "words": len(s.get("word_refs") or [])}
                     for sid, s in sorted(snapshot["vocabulary_sets"].items()) if sid not in linked_sets]
    sections_without_topics: List[Dict[str, Any]] = []
    for eid, exam in sorted(snapshot["exams"].items()):
        covered = {_norm(t.get("section")) for t in topics_by_exam.get(eid, [])}
        for section in exam.get("sections") or []:
            if isinstance(section, dict) and _norm(section.get("name")) not in covered:
                sections_without_topics.append({"exam_id": eid, "section_id": section.get("section_id"),
                                                "name": section.get("name")})
    return {
        "exams_without_topics": exams_without_topics,
        "topics_without_vocabulary_set": topics_without_vocabulary,
        "vocabulary_sets_not_linked_to_a_topic": unlinked_sets,
        "published_sections_without_a_topic": sections_without_topics,
        "counts": {"exams_without_topics": len(exams_without_topics),
                   "topics_without_vocabulary_set": len(topics_without_vocabulary),
                   "vocabulary_sets_not_linked_to_a_topic": len(unlinked_sets),
                   "published_sections_without_a_topic": len(sections_without_topics)},
        "note": "Counted from the shipped dataset. A gap means the dataset says nothing here, not that generation "
                "failed: no generation pipeline exists.",
    }


# --------------------------------------------------------------------------------------------- dashboard
GLOBAL_SOURCE = "global_exam_syllabus_v1"
INDIAN_SOURCE = "indian_exam_content_v1"


def _metric(label: str, global_value: Optional[int], indian_value: Optional[int],
            missing_reason: str = "") -> Dict[str, Any]:
    """One dashboard figure with the dataset each part came from. A part a dataset does not report stays None."""
    parts = {GLOBAL_SOURCE: global_value, INDIAN_SOURCE: indian_value}
    known = [v for v in parts.values() if isinstance(v, int)]
    out: Dict[str, Any] = {"label": label, "total": sum(known) if known else None,
                           "by_source": parts, "complete": all(isinstance(v, int) for v in parts.values())}
    if not out["complete"] and missing_reason:
        out["incomplete_reason"] = missing_reason
    return out


def dashboard_metrics() -> Dict[str, Any]:
    """Every figure the syllabus dashboard shows, with its dataset, plus what is explicitly unavailable."""
    import exam_syllabus_library as esl
    import indian_exam_content as iec

    lib = esl.library_status()
    ind = iec.syllabus_generation_status()
    ind_topics = list(iec.load_populated_dataset().get("syllabus_topics") or [])
    ind_by_status = Counter(_norm(t.get("review_status")) or "research" for t in ind_topics)
    lib_by_status = dict(lib.get("topics_by_review_status") or {})

    no_completeness = ("indian_exam_content.syllabus_generation_status() classifies an exam only as having topics "
                       "or not having them; it reports no completeness grade, so no figure is shown for it here.")
    metrics = {
        "exams_registered": _metric("Registered exams", lib["exams_registered"], ind["exams_registered"]),
        "exams_with_syllabus": _metric("Exams with syllabus data", lib["exams_with_syllabus"],
                                       ind["exams_with_topics"]),
        "exams_with_incomplete_syllabus": _metric("Exams with an incomplete syllabus",
                                                  lib["exams_with_incomplete_syllabus"], None, no_completeness),
        "exams_without_syllabus": _metric("Exams without a syllabus", lib["exams_without_syllabus"],
                                          ind["exams_not_generated"]),
        "topics_total": _metric("Topics", lib["topics_total"], ind["topics_total"]),
        "topics_pending_review": _metric("Topics pending review", lib_by_status.get("pending_review", 0),
                                         ind["topics_pending_review"]),
        "topics_approved": _metric("Approved topics", lib_by_status.get("approved", 0), ind["topics_approved"]),
        "topics_rejected": _metric("Rejected topics", lib_by_status.get("rejected", 0),
                                   int(ind_by_status.get("rejected", 0))),
        "topics_research": _metric("Research topics", lib_by_status.get("research", 0), ind["topics_research"]),
        "vocabulary_sets_total": _metric("Vocabulary sets", lib["vocabulary_sets_total"], None,
                                         "The Indian exam dataset has no vocabulary-set records."),
        "approved_records_total": _metric("Approved records of any kind", lib["approved_total"], None,
                                          "The Indian exam dataset is counted per topic above."),
    }
    return {
        "metrics": metrics,
        "sources": {
            GLOBAL_SOURCE: {"module": "exam_syllabus_library", "dataset_id": lib.get("dataset_id"),
                            "schema_version": lib.get("schema_version"),
                            "dataset_retrieved_at": lib.get("retrieved_at"),
                            "live_database_queried": False, "source": lib.get("source"),
                            "sources_verified": lib.get("sources_verified"),
                            "sources_unverified": lib.get("sources_unverified")},
            INDIAN_SOURCE: {"module": "indian_exam_content", "dataset_id": ind.get("dataset_id"),
                            "dataset_retrieved_at": ind.get("retrieved_at"),
                            "live_database_queried": False, "source": ind.get("source")},
        },
        "generation": {
            **GENERATION_UNAVAILABLE,
            "generation_failures": {"available": False, "reason": GENERATION_UNAVAILABLE["reason"]},
            "last_generation_timestamps": {
                "available": False,
                "reason": "No generation run exists to timestamp. The dataset retrieval dates under `sources` "
                          "(dataset_retrieved_at) are when the source documents were fetched for the repository "
                          "dataset, not when a syllabus was generated.",
            },
            "source_statements": {GLOBAL_SOURCE: lib.get("generation_jobs"), INDIAN_SOURCE: ind.get("generation_jobs")},
        },
        "review_status_vocabulary": list(iec.REVIEW_STATUSES),
        "note": LEARNER_NOTE,
    }


# ------------------------------------------------------------------------------------------------ stores
class MemorySyllabusReviewStore:
    """Process-memory decisions, as admin_exam_review does for a non-PostgreSQL repository. Not durable."""

    kind = "memory"
    available = True
    durable = False
    reason = ("Decisions are held in this API instance's memory: no migration in this branch creates a syllabus "
              "review table, so they are lost on restart and are not shared between instances. The durable record "
              "of a decision is its admin_action_log row (migration 045).")

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.decisions: Dict[str, Dict[str, Any]] = {}
        self.events: List[Dict[str, Any]] = []
        self.fail = False

    def _check(self) -> None:
        if self.fail:
            raise AdminStoreUnavailable("simulated")

    async def list_decisions(self) -> Dict[str, Dict[str, Any]]:
        self._check()
        return {k: dict(v) for k, v in self.decisions.items()}

    async def put_decision(self, row: Dict[str, Any], expected_version: int) -> Dict[str, Any]:
        self._check()
        with self._lock:
            cur = self.decisions.get(row["topic_id"])
            version = int((cur or {}).get("version") or 0)
            if version != expected_version:
                raise ReviewConflict(version)
            saved = {**row, "version": version + 1}
            self.decisions[row["topic_id"]] = saved
            return dict(saved)

    async def add_event(self, row: Dict[str, Any]) -> Dict[str, Any]:
        self._check()
        with self._lock:
            saved = {**row, "id": len(self.events) + 1}
            self.events.append(saved)
            return dict(saved)

    async def list_events(self, topic_id: str) -> List[Dict[str, Any]]:
        self._check()
        return [dict(e) for e in reversed(self.events) if e["topic_id"] == topic_id]


class UnavailableSyllabusReviewStore:
    """No store at all: there is no syllabus review table, so every review call fails closed with 503."""

    kind = "unavailable"
    available = False
    durable = False
    reason = ("Syllabus review decisions cannot be recorded: this deployment uses the PostgreSQL admin stores and "
              "no migration in this branch creates a syllabus review table. The exam_review_decisions table of "
              "migration 047 does not fit a syllabus topic (hex fingerprint, eh1 content hash, and source_type / "
              "license_status CHECKs a topic has no values for), so it is deliberately not reused.")

    def __init__(self, repo=None) -> None:
        self.repo = repo

    async def list_decisions(self) -> Dict[str, Dict[str, Any]]:
        raise AdminStoreUnavailable("no_syllabus_review_table")

    async def put_decision(self, row: Dict[str, Any], expected_version: int) -> Dict[str, Any]:
        raise AdminStoreUnavailable("no_syllabus_review_table")

    async def add_event(self, row: Dict[str, Any]) -> Dict[str, Any]:
        raise AdminStoreUnavailable("no_syllabus_review_table")

    async def list_events(self, topic_id: str) -> List[Dict[str, Any]]:
        raise AdminStoreUnavailable("no_syllabus_review_table")


_STORES: Dict[int, Any] = {}


def syllabus_store_for(repo):
    st = _STORES.get(id(repo))
    if st is None or getattr(st, "repo", repo) is not repo:
        st = UnavailableSyllabusReviewStore(repo) if getattr(repo, "ADMIN_V2_SQL", False) \
            else MemorySyllabusReviewStore()
        st.repo = repo
        _STORES[id(repo)] = st
    return st


def storage_state(store) -> Dict[str, Any]:
    return {"available": bool(getattr(store, "available", False)), "durable": bool(getattr(store, "durable", False)),
            "kind": store.kind, "reason": store.reason}


# ------------------------------------------------------------------------------------------------ routes
ROUTES = {
    ("GET", "/api/admin/syllabus/dashboard"): "content.read",
    ("GET", "/api/admin/syllabus/generation"): "content.read",
    ("GET", "/api/admin/syllabus/exams"): "content.read",
    ("GET", "/api/admin/syllabus/exams/{exam_id}"): "content.read",
    ("GET", "/api/admin/syllabus/topics"): "content.read",
    ("GET", "/api/admin/syllabus/topics/{topic_id}"): "content.read",
    ("GET", "/api/admin/syllabus/gaps"): "content.read",
    ("POST", "/api/admin/syllabus/topics/{topic_id}/review"): "exams.review",
    ("POST", "/api/admin/syllabus/review/bulk"): "exams.review",
}

STATUS_PATTERN = "^(research|pending_review|approved|rejected|needs_correction|archived)$"


def register_syllabus_routes(router, repo, deps: Dict[str, Any]) -> None:
    import admin_rbac
    import exam_syllabus_library as esl
    import indian_exam_content as iec

    admin_rbac.register_routes(ROUTES)
    get_current_admin = deps["get_current_admin"]
    audit = deps["audit"]
    audit_required = deps["audit_required"]
    store = syllabus_store_for(repo)
    router.admin_deps["syllabus_review_store"] = store

    async def _decisions() -> Tuple[Dict[str, Dict[str, Any]], bool]:
        try:
            return await store.list_decisions(), True
        except AdminStoreUnavailable:
            return {}, False

    def _reason(body: Dict[str, Any]) -> str:
        text = str((body or {}).get("reason") or "").strip()
        if not 3 <= len(text) <= 500:
            raise HTTPException(status_code=422, detail={"code": "reason_required",
                                                         "message": "A reason (3-500 characters) is required."})
        return text

    def _target(body: Dict[str, Any]) -> str:
        to_status = _norm((body or {}).get("to_status"))
        if to_status not in iec.REVIEW_STATUSES:
            raise HTTPException(status_code=422, detail={
                "code": "transition_refused",
                "message": f"invalid_target_status:{to_status or 'missing'}"})
        return to_status

    def _check_transition(from_status: str, to_status: str) -> None:
        if to_status not in iec.ALLOWED_TRANSITIONS.get(from_status, set()):
            raise HTTPException(status_code=422, detail={
                "code": "transition_refused",
                "message": f"transition_not_allowed:{from_status}->{to_status}",
                "allowed_transitions": sorted(iec.ALLOWED_TRANSITIONS.get(from_status, set()))})

    def _decision_row(topic: Dict[str, Any], eff: Dict[str, Any], to_status: str, actor: str,
                      reason: str, dataset_id: str) -> Dict[str, Any]:
        return {"topic_id": str(topic.get("topic_id")), "dataset_id": dataset_id,
                "content_hash": eff["content_hash"], "exam_id": topic.get("exam_id"),
                "provenance_class": topic.get("provenance_class"), "review_status": to_status,
                "reviewed_by": actor, "reviewed_at": _now(), "reason": reason}

    # ------------------------------------------------------------------ dashboard and inventory
    @router.get("/syllabus/dashboard")
    async def syllabus_dashboard(admin: dict = Depends(get_current_admin)):
        """Dataset inventory only. Starts nothing, approves nothing, publishes nothing."""
        snapshot = library_snapshot()
        return {**dashboard_metrics(), "gaps": gap_report(snapshot)["counts"],
                "library_validation": {k: v for k, v in esl.validate_library().items() if k != "source_validation"},
                "review_storage": storage_state(store)}

    @router.get("/syllabus/generation")
    async def syllabus_generation(admin: dict = Depends(get_current_admin)):
        """The honest state of syllabus generation: it does not exist. No trigger is offered here."""
        return {**GENERATION_UNAVAILABLE,
                "source_statements": {GLOBAL_SOURCE: esl.library_status().get("generation_jobs"),
                                      INDIAN_SOURCE: iec.syllabus_generation_status().get("generation_jobs")}}

    @router.get("/syllabus/exams")
    async def syllabus_exams(category: Optional[str] = Query(None, max_length=60),
                             country: Optional[str] = Query(None, max_length=60),
                             review_status: Optional[str] = Query(None, pattern=STATUS_PATTERN),
                             has_syllabus: Optional[bool] = Query(None),
                             q: Optional[str] = Query(None, max_length=80),
                             offset: int = Query(0, ge=0, le=100_000), limit: int = Query(25, ge=1, le=100),
                             admin: dict = Depends(get_current_admin)):
        snapshot = library_snapshot()
        rows = exam_rows(snapshot)
        if category:
            rows = [r for r in rows if _norm(r["exam_category"]) == _norm(category)]
        if country:
            rows = [r for r in rows if _norm(r["country_region"]) == _norm(country)]
        if review_status:
            rows = [r for r in rows if _norm(r["review_status"]) == _norm(review_status)]
        if has_syllabus is not None:
            rows = [r for r in rows if (r["syllabus_state"] != "without_syllabus") is has_syllabus]
        if q:
            needle = q.strip().lower()
            rows = [r for r in rows if needle in f"{r['exam_id']} {r['official_name']} {r['exam_authority']}".lower()]
        all_rows = exam_rows(snapshot)
        return {
            "dataset_id": snapshot["dataset_id"], "total": len(rows), "offset": offset, "limit": limit,
            "exams": rows[offset:offset + limit],
            "facets": {"categories": sorted({r["exam_category"] for r in all_rows if r["exam_category"]}),
                       "countries": sorted({r["country_region"] for r in all_rows if r["country_region"]}),
                       "review_statuses": list(iec.REVIEW_STATUSES)},
            "state_counts": dict(Counter(r["syllabus_state"] for r in all_rows)),
            "source": GLOBAL_SOURCE,
            "note": "Counts come from the shipped dataset; no live database is queried.",
        }

    @router.get("/syllabus/exams/{exam_id}")
    async def syllabus_exam(exam_id: str, admin: dict = Depends(get_current_admin)):
        snapshot = library_snapshot()
        exam = snapshot["exams"].get(exam_id)
        if not exam:
            raise HTTPException(status_code=404, detail="Exam not registered in the syllabus library")
        decisions, available = await _decisions()
        topics = [t for t in snapshot["topics"].values() if str(t.get("exam_id") or "") == exam_id]
        summaries = [topic_summary(t, snapshot, decisions.get(str(t.get("topic_id")))) for t in topics]
        summaries.sort(key=lambda s: (s["depth"], str(s["section"] or ""), str(s["title"] or "")))
        set_ids = {str(s) for t in topics for s in (t.get("vocabulary_set_ids") or [])}
        row = next((r for r in exam_rows(snapshot) if r["exam_id"] == exam_id), None)
        return {
            "exam": {k: v for k, v in exam.items() if k != "sections"},
            "summary": row,
            "sections": esl.get_sections(exam_id),
            "topics": summaries,
            "topic_hierarchy": [{"topic_id": s["topic_id"], "title": s["title"], "depth": s["depth"],
                                 "parent_topic_id": s["parent_topic_id"], "status": s["status"]} for s in summaries],
            "vocabulary_sets": [{**snapshot["vocabulary_sets"][sid], "words": len(
                snapshot["vocabulary_sets"][sid].get("word_refs") or [])}
                for sid in sorted(set_ids) if sid in snapshot["vocabulary_sets"]],
            "linked_lemmas": esl.words_for_exam(exam_id),
            "gaps": {"topics_without_vocabulary_set": [s["topic_id"] for s in summaries
                                                       if not s["vocabulary_set_ids"]],
                     "has_no_topics": not summaries},
            "persisted": available and store.durable, "review_storage": storage_state(store),
            "source": GLOBAL_SOURCE, "note": LEARNER_NOTE,
        }

    @router.get("/syllabus/topics")
    async def syllabus_topics(exam_id: Optional[str] = Query(None, max_length=60),
                              section: Optional[str] = Query(None, max_length=80),
                              status: Optional[str] = Query(None, pattern=STATUS_PATTERN),
                              provenance_class: Optional[str] = Query(None, max_length=60),
                              has_vocabulary: Optional[bool] = Query(None),
                              q: Optional[str] = Query(None, max_length=80),
                              offset: int = Query(0, ge=0, le=100_000), limit: int = Query(25, ge=1, le=100),
                              admin: dict = Depends(get_current_admin)):
        snapshot = library_snapshot()
        decisions, available = await _decisions()
        rows = [topic_summary(t, snapshot, decisions.get(str(t.get("topic_id"))))
                for t in snapshot["topics"].values()]
        counts = dict(Counter(r["status"] for r in rows))
        if exam_id:
            rows = [r for r in rows if _norm(r["exam_id"]) == _norm(exam_id)]
        if section:
            rows = [r for r in rows if _norm(r["section"]) == _norm(section)]
        if status:
            rows = [r for r in rows if r["status"] == _norm(status)]
        if provenance_class:
            rows = [r for r in rows if _norm(r["provenance_class"]) == _norm(provenance_class)]
        if has_vocabulary is not None:
            rows = [r for r in rows if bool(r["vocabulary_set_ids"]) is has_vocabulary]
        if q:
            needle = q.strip().lower()
            rows = [r for r in rows
                    if needle in f"{r['topic_id']} {r['title']} {r['section']} {r['exam_id']}".lower()]
        rows.sort(key=lambda r: (str(r["exam_id"] or ""), r["depth"], str(r["title"] or "")))
        return {"dataset_id": snapshot["dataset_id"], "total": len(rows), "offset": offset, "limit": limit,
                "topics": rows[offset:offset + limit], "status_counts": counts,
                "provenance_classes": list(esl.PROVENANCE_CLASSES),
                "persisted": available and store.durable, "review_storage": storage_state(store),
                "source": GLOBAL_SOURCE, "note": LEARNER_NOTE}

    @router.get("/syllabus/topics/{topic_id}")
    async def syllabus_topic(topic_id: str, admin: dict = Depends(get_current_admin)):
        snapshot = library_snapshot()
        topic = snapshot["topics"].get(topic_id)
        if not topic:
            raise HTTPException(status_code=404, detail="Syllabus topic not found")
        decisions, available = await _decisions()
        events: List[Dict[str, Any]] = []
        if available:
            try:
                events = await store.list_events(topic_id)
            except AdminStoreUnavailable:
                available = False
        summary = topic_summary(topic, snapshot, decisions.get(topic_id))
        children = [topic_summary(t, snapshot, decisions.get(str(t.get("topic_id"))))
                    for t in snapshot["topics"].values()
                    if str(t.get("parent_topic_id") or "") == topic_id]
        parent = snapshot["topics"].get(str(topic.get("parent_topic_id") or ""))
        return {
            "topic": summary,
            "content": {k: v for k, v in topic.items() if k not in REVIEW_FIELDS},
            "exam": snapshot["exams"].get(str(topic.get("exam_id") or "")),
            "parent": parent and topic_summary(parent, snapshot, decisions.get(str(parent.get("topic_id")))),
            "children": sorted(children, key=lambda s: str(s["title"] or "")),
            "vocabulary_sets": [{**snapshot["vocabulary_sets"][str(sid)],
                                 "words": len(snapshot["vocabulary_sets"][str(sid)].get("word_refs") or [])}
                                for sid in (topic.get("vocabulary_set_ids") or [])
                                if str(sid) in snapshot["vocabulary_sets"]],
            "sources": [snapshot["sources"][str(r)] for r in (topic.get("source_references") or [])
                        if str(r) in snapshot["sources"]],
            "decision": decisions.get(topic_id),
            "events": events,
            "allowed_transitions": sorted(iec.ALLOWED_TRANSITIONS.get(summary["status"], set())),
            "persisted": available and store.durable, "review_storage": storage_state(store),
            "source": GLOBAL_SOURCE, "note": LEARNER_NOTE,
        }

    @router.get("/syllabus/gaps")
    async def syllabus_gaps(limit: int = Query(50, ge=1, le=100), admin: dict = Depends(get_current_admin)):
        snapshot = library_snapshot()
        report = gap_report(snapshot)
        listed = {k: v[:limit] for k, v in report.items() if isinstance(v, list)}
        return {**report, **listed, "limit": limit, "source": GLOBAL_SOURCE}

    # ------------------------------------------------------------------ review
    @router.post("/syllabus/topics/{topic_id}/review")
    async def review_topic(request: Request, topic_id: str, body: Dict[str, Any] = Body(...),
                           admin: dict = Depends(get_current_admin)):
        snapshot = library_snapshot()
        topic = snapshot["topics"].get(topic_id)
        if not topic:
            raise HTTPException(status_code=404, detail="Syllabus topic not found")
        to_status = _target(body)
        reason = _reason(body)
        expected = (body or {}).get("expected_version")
        if not isinstance(expected, int) or isinstance(expected, bool) or expected < 0:
            raise HTTPException(status_code=422, detail={
                "code": "expected_version_required",
                "message": "expected_version is required (0 before the first decision)."})
        try:
            decisions = await store.list_decisions()
        except AdminStoreUnavailable:
            raise HTTPException(status_code=503, detail={"code": "store_unavailable", "message":
                                                         f"{store.reason} Nothing changed."})
        eff = effective(topic, decisions.get(topic_id))
        if eff["version"] != expected:
            raise HTTPException(status_code=409, detail="This topic was reviewed meanwhile. Reload and try again.")
        _check_transition(eff["status"], to_status)
        blockers = approval_blockers(topic, snapshot)
        if to_status == "approved" and blockers:
            raise HTTPException(status_code=422, detail={
                "code": "approval_blocked", "blockers": blockers,
                "message": "The server's own record of this topic does not permit approval: " + ", ".join(blockers)})

        audit_fields = dict(action="content.syllabus.decide", subject_type="syllabus_topic", subject_id=topic_id,
                            reason=reason, before={"status": eff["status"], "stale": eff["stale"]},
                            after={"status": to_status},
                            details={"dataset_id": snapshot["dataset_id"], "content_hash": eff["content_hash"],
                                     "exam_id": topic.get("exam_id"),
                                     "provenance_class": topic.get("provenance_class"),
                                     "store": store.kind, "durable": store.durable})
        await audit_required(request, result="requested", **audit_fields)
        row = _decision_row(topic, eff, to_status, admin["user_id"], reason, snapshot["dataset_id"])
        try:
            saved = await store.put_decision(row, expected)
        except ReviewConflict:
            await audit(request, required=False, result="failed",
                        **{**audit_fields, "details": {**audit_fields["details"], "error": "conflict"}})
            raise HTTPException(status_code=409, detail="This topic was reviewed meanwhile. Reload and try again.")
        except AdminStoreUnavailable:
            await audit(request, required=False, result="failed",
                        **{**audit_fields, "details": {**audit_fields["details"], "error": "store_unavailable"}})
            raise HTTPException(status_code=503, detail={"code": "store_unavailable",
                                                         "message": f"{store.reason} Nothing changed."})
        history_ok = True
        try:
            await store.add_event({"topic_id": topic_id, "content_hash": eff["content_hash"],
                                   "from_status": eff["status"], "to_status": to_status,
                                   "reviewer_id": admin["user_id"], "reason": reason,
                                   "decided_at": row["reviewed_at"]})
        except AdminStoreUnavailable:
            history_ok = False          # the admin_action_log row above still records the decision
        await audit(request, required=False, result="succeeded", **audit_fields)
        return {"topic": topic_summary(topic, snapshot, saved), "decision": saved,
                "persisted": bool(store.durable), "review_storage": storage_state(store),
                "history_recorded": history_ok, "note": LEARNER_NOTE}

    @router.post("/syllabus/review/bulk")
    async def review_bulk(request: Request, body: Dict[str, Any] = Body(...),
                          admin: dict = Depends(get_current_admin)):
        """1 to 100 distinct topic ids with a typed `confirm` count, so a stale selection cannot act."""
        raw = (body or {}).get("topic_ids")
        if not isinstance(raw, list) or not raw:
            raise HTTPException(status_code=422, detail={"code": "no_topics", "message": "No topic ids provided."})
        ids = list(dict.fromkeys(str(i) for i in raw if isinstance(i, str) and i.strip()))
        if not ids:
            raise HTTPException(status_code=422, detail={"code": "no_topics", "message": "No topic ids provided."})
        if len(ids) > BULK_MAX:
            raise HTTPException(status_code=422, detail={
                "code": "too_many_topics", "message": f"At most {BULK_MAX} topics per request.", "max": BULK_MAX})
        if (body or {}).get("confirm") != len(ids):
            raise HTTPException(status_code=422, detail={
                "code": "confirm_required",
                "message": f"confirm must equal the number of selected topics ({len(ids)}).", "expected": len(ids)})
        to_status = _target(body)
        reason = _reason(body)
        snapshot = library_snapshot()
        try:
            decisions = await store.list_decisions()
        except AdminStoreUnavailable:
            raise HTTPException(status_code=503, detail={"code": "store_unavailable",
                                                         "message": f"{store.reason} Nothing changed."})

        audit_fields = dict(action="content.syllabus.bulk_decide", subject_type="syllabus_topic",
                            subject_id=f"{len(ids)} topics", reason=reason, before=None,
                            after={"status": to_status},
                            details={"dataset_id": snapshot["dataset_id"], "topic_ids": ids[:BULK_MAX],
                                     "store": store.kind, "durable": store.durable})
        await audit_required(request, result="requested", **audit_fields)

        results: Dict[str, Any] = {"succeeded": [], "failed": 0, "skipped": [], "errors": []}
        for tid in ids:
            topic = snapshot["topics"].get(tid)
            if not topic:
                results["failed"] += 1
                results["errors"].append({"topic_id": tid, "code": "not_found"})
                continue
            eff = effective(topic, decisions.get(tid))
            if eff["status"] == to_status:
                results["skipped"].append({"topic_id": tid, "code": "already_in_status", "status": eff["status"]})
                continue
            if to_status not in iec.ALLOWED_TRANSITIONS.get(eff["status"], set()):
                results["failed"] += 1
                results["errors"].append({"topic_id": tid, "code": "transition_refused",
                                          "message": f"transition_not_allowed:{eff['status']}->{to_status}"})
                continue
            blockers = approval_blockers(topic, snapshot)
            if to_status == "approved" and blockers:
                results["failed"] += 1
                results["errors"].append({"topic_id": tid, "code": "approval_blocked", "blockers": blockers})
                continue
            row = _decision_row(topic, eff, to_status, admin["user_id"], reason, snapshot["dataset_id"])
            try:
                saved = await store.put_decision(row, eff["version"])
                await store.add_event({"topic_id": tid, "content_hash": eff["content_hash"],
                                       "from_status": eff["status"], "to_status": to_status,
                                       "reviewer_id": admin["user_id"], "reason": reason,
                                       "decided_at": row["reviewed_at"]})
                results["succeeded"].append({"topic_id": tid, "version": saved.get("version")})
            except ReviewConflict:
                results["failed"] += 1
                results["errors"].append({"topic_id": tid, "code": "conflict"})
            except AdminStoreUnavailable:
                results["failed"] += 1
                results["errors"].append({"topic_id": tid, "code": "store_unavailable"})

        counts = {"requested": len(ids), "succeeded": len(results["succeeded"]), "failed": results["failed"],
                  "skipped": len(results["skipped"])}
        await audit(request, required=False, result="succeeded" if counts["succeeded"] else "failed",
                    **{**audit_fields, "details": {**audit_fields["details"], **counts}})
        return {**results, "counts": counts, "to_status": to_status, "persisted": bool(store.durable),
                "review_storage": storage_state(store), "note": LEARNER_NOTE}
