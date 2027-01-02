"""Admin 2.0 persisted exam review (SC-07, proposed migration 047).

The review works on the versioned exam dataset that ships with the backend (data/indian_exam_content_v1.json,
indian_exam_content.py). The server is the only source of an item's content, source, source type and licence:
a request names an item by its fingerprint and asks for a status; anything else it sends (item fields, source,
licence, "approved" flags) is ignored.

* Every decision needs ``exams.review``, a reason, and the item's current ``expected_version``.
* Approval also needs: rights that permit approval (public_domain, government_open, owned, licensed), a source
  type other than AI practice or an unverified research lead, a source that exists in the server's registry,
  an official claim only when the source really is official (validated domain), no official-PYQ claim on a
  non-official paper, and a canonical word id for vocabulary. The database repeats the rights and source-type
  rules as CHECK constraints (047), so a bypass of this code still cannot store such an approval.
* Each decision is bound to the item's content hash. If the dataset item changes, its decision no longer applies
  and the item shows as pending review again (``stale``).
* A required admin_action_log row (045) is written before the decision (503 if it cannot be); the decision and
  an append-only exam_review_events row (047) follow.

Learner-facing exam content does not change: learners still see only items the versioned dataset itself marks
approved. Publishing persisted approvals to learners is a separate owner decision (D-15).
"""
from __future__ import annotations

import hashlib
import json
import threading
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from fastapi import Body, Depends, HTTPException, Query, Request

from admin_store import AdminStoreUnavailable

REVIEW_FIELDS = ("review_status", "reviewer_id", "reviewed_at", "audit_history", "fingerprint", "metadata_only",
                 "version")
OFFICIAL_TYPES = ("official_syllabus", "official_historical_paper")
LEARNER_NOTE = ("Learner-facing exam content is unchanged: learners see only items the versioned dataset marks "
                "approved. Publishing persisted approvals to learners needs a separate owner decision (D-15).")


class ReviewConflict(Exception):
    def __init__(self, version: int):
        super().__init__(f"version {version}")
        self.version = version


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def content_hash(item: Dict[str, Any]) -> str:
    """eh1:<sha256> over the item's content (review bookkeeping excluded)."""
    body = {k: v for k, v in item.items() if k not in REVIEW_FIELDS}
    canon = json.dumps(body, sort_keys=True, separators=(",", ":"), default=str, ensure_ascii=False)
    return "eh1:" + hashlib.sha256(canon.encode("utf-8")).hexdigest()


def dataset() -> Tuple[str, Dict[str, Dict[str, Any]], Dict[str, Dict[str, Any]]]:
    """(dataset id, items by fingerprint, sources by id) from the server's own files only."""
    import indian_exam_content as iec
    data = iec.load_populated_dataset()
    items = {}
    for it in iec.get_all_populated_items():
        fp = iec.content_fingerprint(it)
        items[fp] = {**it, "fingerprint": fp}
    sources = {s["source_id"]: dict(s) for s in iec.OFFICIAL_SOURCE_REGISTRY}
    sources.update({s["source_id"]: dict(s) for s in data.get("sources") or [] if s.get("source_id")})
    return str(data.get("dataset_id") or "indian_exam_content"), items, sources


def approval_blockers(item: Dict[str, Any], source: Optional[Dict[str, Any]]) -> List[str]:
    """Why the server would refuse to approve this item (empty: approval is allowed)."""
    import indian_exam_content as iec
    out: List[str] = []
    lic = str(item.get("license_status") or "").lower()
    stype = str(item.get("source_type") or "").lower()
    if lic not in iec.ALLOWED_RIGHTS_FOR_APPROVAL:
        out.append("rights_do_not_permit_approval")
    if stype in ("ai_generated_practice", "unverified_research_lead"):
        out.append("source_type_cannot_be_approved_as_verified")
    if stype not in iec.SOURCE_TYPES:
        out.append("invalid_source_type")
    if not item.get("source_id"):
        out.append("missing_source_provenance")
    elif source is None:
        out.append("source_not_in_registry")
    if item.get("is_official_pyq") is True and stype != "official_historical_paper":
        out.append("invalid_official_pyq_claim")
    if stype in OFFICIAL_TYPES:
        if source is None or str(source.get("source_type") or "").lower() != stype:
            out.append("official_claim_not_backed_by_source")
        elif not iec.validate_source_record(source)["is_official_domain"]:
            out.append("source_not_on_official_domain")
    if item.get("record_kind") == "vocab" and not str(item.get("word_id") or "").strip():
        out.append("missing_canonical_word_id")
    return out


def effective(item: Dict[str, Any], decision: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """The status that applies now: a decision applies only to the exact content it was made for."""
    h = content_hash(item)
    base = str(item.get("review_status") or "research").lower()
    if not decision:
        return {"status": base, "version": 0, "stale": False, "content_hash": h}
    if decision.get("content_hash") != h:
        # the item changed after the decision: the decision no longer applies, the dataset status does
        return {"status": base, "version": int(decision.get("version") or 0), "stale": True, "content_hash": h}
    return {"status": decision["review_status"], "version": int(decision.get("version") or 0), "stale": False,
            "content_hash": h}


# ------------------------------------------------------------------------------------------------ stores
class MemoryExamReviewStore:
    kind = "memory"

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.decisions: Dict[str, Dict[str, Any]] = {}
        self.events: List[Dict[str, Any]] = []
        self.fail = False

    def _check(self):
        if self.fail:
            raise AdminStoreUnavailable("simulated")

    async def list_decisions(self) -> Dict[str, Dict[str, Any]]:
        self._check()
        return {k: dict(v) for k, v in self.decisions.items()}

    async def put_decision(self, row: Dict[str, Any], expected_version: int) -> Dict[str, Any]:
        self._check()
        with self._lock:
            cur = self.decisions.get(row["fingerprint"])
            version = int((cur or {}).get("version") or 0)
            if version != expected_version:
                raise ReviewConflict(version)
            saved = {**row, "version": version + 1}
            self.decisions[row["fingerprint"]] = saved
            return dict(saved)

    async def add_event(self, row: Dict[str, Any]) -> Dict[str, Any]:
        self._check()
        with self._lock:
            saved = {**row, "id": len(self.events) + 1}
            self.events.append(saved)
            return dict(saved)

    async def list_events(self, fingerprint: str) -> List[Dict[str, Any]]:
        self._check()
        return [dict(e) for e in reversed(self.events) if e["fingerprint"] == fingerprint]


class SupabaseExamReviewStore:
    kind = "database"

    def __init__(self, repo) -> None:
        self.repo = repo

    async def _sb(self):
        try:
            return await self.repo._client()
        except Exception as e:  # noqa: BLE001
            raise AdminStoreUnavailable(type(e).__name__)

    async def _run(self, q):
        try:
            return await q.execute()
        except Exception as e:  # noqa: BLE001 - includes a missing table before migration 047
            raise AdminStoreUnavailable(type(e).__name__)

    async def list_decisions(self):
        sb = await self._sb()
        r = await self._run(sb.table("exam_review_decisions").select("*").limit(5000))
        return {row["fingerprint"]: row for row in (r.data or [])}

    async def put_decision(self, row, expected_version):
        sb = await self._sb()
        data = json.loads(json.dumps({**row, "version": expected_version + 1}, default=str))
        if expected_version == 0:
            try:
                r = await sb.table("exam_review_decisions").insert(data).execute()
            except Exception as e:  # noqa: BLE001
                if "duplicate" in str(e).lower() or "23505" in str(e):
                    raise ReviewConflict(-1)
                raise AdminStoreUnavailable(type(e).__name__)
        else:
            r = await self._run(sb.table("exam_review_decisions").update(data)
                                .eq("fingerprint", row["fingerprint"]).eq("version", expected_version))
        if not r.data:
            raise ReviewConflict(-1)
        return r.data[0]

    async def add_event(self, row):
        sb = await self._sb()
        r = await self._run(sb.table("exam_review_events").insert(json.loads(json.dumps(row, default=str))))
        return (r.data or [row])[0]

    async def list_events(self, fingerprint):
        sb = await self._sb()
        r = await self._run(sb.table("exam_review_events").select("*").eq("fingerprint", fingerprint)
                            .order("id", desc=True).limit(100))
        return list(r.data or [])


_STORES: Dict[int, Any] = {}


def exam_store_for(repo):
    st = _STORES.get(id(repo))
    if st is None or getattr(st, "repo", repo) is not repo:
        st = SupabaseExamReviewStore(repo) if getattr(repo, "ADMIN_V2_SQL", False) else MemoryExamReviewStore()
        st.repo = repo
        _STORES[id(repo)] = st
    return st


# ------------------------------------------------------------------------------------------------ routes
ROUTES = {
    ("GET", "/api/admin/exams/syllabus/status"): "content.read",
    ("GET", "/api/admin/exams/review/items"): "content.read",
    ("GET", "/api/admin/exams/review/items/{fingerprint}"): "content.read",
    ("POST", "/api/admin/exams/review/items/{fingerprint}/decision"): "exams.review",
}


def register_exam_review_routes(router, repo, deps: Dict[str, Any]) -> None:
    import admin_rbac
    import indian_exam_content as iec

    admin_rbac.register_routes(ROUTES)
    get_current_admin = deps["get_current_admin"]
    audit = deps["audit"]
    audit_required = deps["audit_required"]
    store = exam_store_for(repo)
    router.admin_deps["exam_review_store"] = store

    def _summary(item: Dict[str, Any], eff: Dict[str, Any], sources: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
        src = sources.get(item.get("source_id") or "")
        return {"fingerprint": item["fingerprint"], "exam_slug": item.get("exam_slug"),
                "record_kind": item.get("record_kind"), "section": item.get("section"),
                "label": item.get("term") or (str(item.get("prompt") or "")[:120]) or item["fingerprint"],
                "source_id": item.get("source_id"), "source_title": (src or {}).get("title"),
                "source_type": item.get("source_type"), "license_status": item.get("license_status"),
                "dataset_status": item.get("review_status"), "status": eff["status"], "version": eff["version"],
                "stale": eff["stale"], "approval_blockers": approval_blockers(item, src)}

    async def _decisions() -> Tuple[Dict[str, Dict[str, Any]], bool]:
        try:
            return await store.list_decisions(), True
        except AdminStoreUnavailable:
            return {}, False

    @router.get("/exams/syllabus/status")
    async def syllabus_status(admin: dict = Depends(get_current_admin)):
        """Dataset inventory only. Does not generate, approve or publish a syllabus."""
        return iec.syllabus_generation_status()

    @router.get("/exams/review/items")
    async def review_items(exam_slug: Optional[str] = Query(None, max_length=60),
                           status: Optional[str] = Query(None, pattern="^(research|pending_review|approved|rejected|"
                                                                      "needs_correction|archived)$"),
                           q: Optional[str] = Query(None, max_length=80),
                           offset: int = Query(0, ge=0, le=100_000), limit: int = Query(25, ge=1, le=100),
                           admin: dict = Depends(get_current_admin)):
        dataset_id, items, sources = dataset()
        decisions, available = await _decisions()
        rows = []
        for fp, it in items.items():
            if exam_slug and it.get("exam_slug") != exam_slug:
                continue
            eff = effective(it, decisions.get(fp))
            if status and eff["status"] != status:
                continue
            row = _summary(it, eff, sources)
            if q and q.strip().lower() not in f"{row['label']} {row['section'] or ''} {fp}".lower():
                continue
            rows.append(row)
        rows.sort(key=lambda r: (r["exam_slug"] or "", r["record_kind"] or "", r["label"].lower()))
        counts: Dict[str, int] = {}
        for fp, it in items.items():
            s = effective(it, decisions.get(fp))["status"]
            counts[s] = counts.get(s, 0) + 1
        return {"dataset_id": dataset_id, "total": len(rows), "offset": offset, "limit": limit,
                "items": rows[offset:offset + limit], "status_counts": counts,
                "exams": sorted({it.get("exam_slug") for it in items.values() if it.get("exam_slug")}),
                "persisted": available, "store": store.kind,
                "note": LEARNER_NOTE if available else
                "Review decisions need migration 047, which is not available: statuses shown are the dataset's own."}

    @router.get("/exams/review/items/{fingerprint}")
    async def review_item(fingerprint: str, admin: dict = Depends(get_current_admin)):
        dataset_id, items, sources = dataset()
        it = items.get(fingerprint)
        if not it:
            raise HTTPException(status_code=404, detail="Exam item not found")
        decisions, available = await _decisions()
        eff = effective(it, decisions.get(fingerprint))
        events: List[Dict[str, Any]] = []
        if available:
            try:
                events = await store.list_events(fingerprint)
            except AdminStoreUnavailable:
                available = False
        src = sources.get(it.get("source_id") or "")
        content = {k: v for k, v in it.items() if k not in REVIEW_FIELDS and k != "answer_index"}
        return {"item": _summary(it, eff, sources), "content": content, "answer_index": it.get("answer_index"),
                "source": src and {**{k: src.get(k) for k in ("source_id", "title", "publisher", "source_url",
                                                            "source_type", "license_status", "retrieved_at",
                                                            "verification_status", "notes")},
                                   "validation": iec.validate_source_record(src),
                                   "freshness": iec.check_source_freshness(src)},
                "decision": decisions.get(fingerprint), "events": events,
                "allowed_transitions": sorted(iec.ALLOWED_TRANSITIONS.get(eff["status"], set())),
                "persisted": available, "learner_visibility": LEARNER_NOTE}

    @router.post("/exams/review/items/{fingerprint}/decision")
    async def decide(request: Request, fingerprint: str, body: Dict[str, Any] = Body(...),
                     admin: dict = Depends(get_current_admin)):
        dataset_id, items, sources = dataset()
        it = items.get(fingerprint)
        if not it:
            raise HTTPException(status_code=404, detail="Exam item not found")
        to_status = str((body or {}).get("to_status") or "").strip().lower()
        reason = str((body or {}).get("reason") or "").strip()
        if not 3 <= len(reason) <= 500:
            raise HTTPException(status_code=422, detail={"code": "reason_required",
                                                         "message": "A reason (3-500 characters) is required."})
        expected = (body or {}).get("expected_version")
        if not isinstance(expected, int) or isinstance(expected, bool) or expected < 0:
            raise HTTPException(status_code=422, detail="expected_version is required (0 before the first decision)")
        try:
            decisions = await store.list_decisions()
        except AdminStoreUnavailable:
            raise HTTPException(status_code=503, detail={
                "code": "store_unavailable",
                "message": "Exam review decisions need migration 047, which is not available. Nothing changed."})
        eff = effective(it, decisions.get(fingerprint))
        if eff["version"] != expected:
            raise HTTPException(status_code=409, detail="This item was reviewed meanwhile. Reload and try again.")
        src = sources.get(it.get("source_id") or "")
        if to_status == "approved":
            blockers = approval_blockers(it, src)
            if blockers:
                raise HTTPException(status_code=422, detail={
                    "code": "approval_blocked", "blockers": blockers,
                    "message": "The server's own record of this item does not permit approval: " + ", ".join(blockers)})
        # the server's item, with the status that applies now; never the request's item
        result = iec.transition_review_status({**it, "review_status": eff["status"]}, to_status,
                                              reviewer_id=admin["user_id"], reason=reason)
        if not result["ok"]:
            raise HTTPException(status_code=422, detail={"code": "transition_refused", "message": result["error"]})
        audit_fields = dict(action="content.exam_review.decide", subject_type="exam_item", subject_id=fingerprint,
                            reason=reason, before={"status": eff["status"], "stale": eff["stale"]},
                            after={"status": to_status},
                            details={"dataset_id": dataset_id, "content_hash": eff["content_hash"],
                                     "source_id": it.get("source_id"), "license_status": it.get("license_status"),
                                     "source_type": it.get("source_type")})
        await audit_required(request, result="requested", **audit_fields)
        row = {"fingerprint": fingerprint, "dataset_id": dataset_id, "content_hash": eff["content_hash"],
               "exam_slug": it.get("exam_slug"), "source_id": it.get("source_id"),
               "source_type": it.get("source_type"), "license_status": it.get("license_status"),
               "review_status": to_status, "reviewed_by": admin["user_id"], "reviewed_at": _now(), "reason": reason}
        try:
            saved = await store.put_decision(row, expected)
        except ReviewConflict:
            await audit(request, required=False, result="failed", **{**audit_fields, "details": {
                **audit_fields["details"], "error": "conflict"}})
            raise HTTPException(status_code=409, detail="This item was reviewed meanwhile. Reload and try again.")
        except AdminStoreUnavailable:
            await audit(request, required=False, result="failed", **{**audit_fields, "details": {
                **audit_fields["details"], "error": "store_unavailable"}})
            raise HTTPException(status_code=503, detail={"code": "store_unavailable",
                                                         "message": "The exam review store is unavailable."})
        history_ok = True
        try:
            await store.add_event({"fingerprint": fingerprint, "content_hash": eff["content_hash"],
                                   "from_status": eff["status"], "to_status": to_status,
                                   "reviewer_id": admin["user_id"], "reason": reason, "decided_at": row["reviewed_at"]})
        except AdminStoreUnavailable:
            history_ok = False         # the admin_action_log row above still records the decision
        await audit(request, required=False, result="succeeded", **audit_fields)
        return {"item": _summary(it, effective(it, saved), sources), "decision": saved, "persisted": True,
                "history_recorded": history_ok, "learner_visibility": LEARNER_NOTE}
