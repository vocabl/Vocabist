"""Admin review of the Track B content: listening exercises, Listen and Repeat drills, and the three
word collections (Real-world English, Idioms and expressions, Phrasal verbs).

    GET  /api/admin/content/{kind}                      kind: listening | drills | words
         ?status=&level=&q=&group=&collection=&flag=&offset=&limit=
    GET  /api/admin/content/{kind}/{item_id}            draft, stored row, publish checks, metadata, audit
    POST /api/admin/content/{kind}/{item_id}/publish    {"reviewed": true}  (listening, drills)
    POST /api/admin/content/{kind}/{item_id}/reject     {"reason": "..."}   (listening, drills)
    POST /api/admin/content/{kind}/{item_id}/reopen     {"reason": "..."}   (listening, drills: ARCHIVED -> REVIEW)
    POST /api/admin/content/{kind}/bulk-status          {"ids", "action", "reason" | "reviewed", "confirm"}

The list joins the committed datasets (backend/content_library/v2, so drafts are visible before the
production import) with the stored rows, like /api/admin/library. Words are published and rejected
through the existing vocabulary routes (/api/admin/vocabulary/...), which apply the word publish gate;
this module only lists and previews them, with their collection and generation metadata.

Nothing here publishes without a person's "reviewed": true, and only a row awaiting review (REVIEW)
can be published. Rejecting archives the row (status ARCHIVED, with the reason in the audit log); an
archived row is never published directly: it must be reopened (ARCHIVED -> REVIEW, with a reason, audited)
and reviewed again. PUBLISHED rows are never touched by the bulk route. Every status change is a
compare-and-swap against the status the reviewer saw, so a concurrent reviewer's change is a 409.
"""
from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional

from fastapi import Body, Depends, HTTPException

KINDS = ("listening", "drills", "words")
CATEGORY = {"listening": ("listening",), "drills": ("listen_repeat",),
            "words": ("real_world_english", "idioms_expressions", "phrasal_verbs")}
GROUP_FIELD = {"listening": "genre", "drills": "focus", "words": "entry_type"}
STATUSES = ("NOT_IMPORTED", "DRAFT", "REVIEW", "PUBLISHED", "ARCHIVED")
BULK_MAX = 100
SAME_ID_FLAG = "same_id_existing_word"
ARCHIVED_NOT_PUBLISHABLE = "This item was rejected (archived). Reopen it for review before it can be published."


def _flags(kind: str, row: Dict[str, Any], meta: Dict[str, Any]) -> List[str]:
    """Generation-time flags, plus review checks computed now (listening: options whose length gives the answer away)."""
    from content_pipeline import records as R
    flags = list((meta.get("validation") or {}).get("flags") or [])
    if kind == "listening" and R.answer_length_cues(row.get("questions")) and "answer_length_cue" not in flags:
        flags.append("answer_length_cue")
    return flags


def register_content_v2_routes(router, repo, get_current_admin: Callable) -> None:
    import content_v2 as cv
    import content_v2_plan as P
    from content_pipeline import dataset

    def _kind(kind: str) -> str:
        if kind not in KINDS:
            raise HTTPException(status_code=422, detail=f"kind must be one of {list(KINDS)}")
        return kind

    _drafts_cache: Dict[str, List[Dict[str, Any]]] = {}

    def drafts(kind: str) -> List[Dict[str, Any]]:
        """Dataset entries as (record in stored-row shape, meta, category), cached per process."""
        if kind not in _drafts_cache:
            out = []
            for cat in CATEGORY[kind]:
                for e in dataset.load(cat):
                    rec, meta = e["record"], e.get("meta") or {}
                    if kind == "listening":
                        row = P.listening_row(rec, meta)
                    elif kind == "drills":
                        row = P.drill_row(rec)
                    else:
                        from vocab_schema import canonical_id
                        row = {**rec, "id": canonical_id(rec.get("headword")), "content_collection": cat}
                    out.append({"row": row, "meta": meta, "category": cat})
            _drafts_cache[kind] = out
        return _drafts_cache[kind]

    async def stored(kind: str, ids: List[str]) -> Dict[str, Dict[str, Any]]:
        try:
            if kind == "words":
                rows = await repo.find_words_by_ids(ids) if ids else []
            elif getattr(repo, "CONTENT_V2_SQL", False):
                rows = await repo.list_content_v2(kind, None)
            else:
                rows = []
        except Exception:
            return {}
        return {r["id"]: r for r in rows if r.get("id")}

    def readiness(kind: str, row: Dict[str, Any], reviewed: bool = False) -> Dict[str, Any]:
        if kind == "listening":
            return cv.listening_readiness(row, reviewed=reviewed)
        if kind == "drills":
            return cv.drill_readiness(row, reviewed=reviewed)
        import content_quality as cq
        return cq.publish_readiness(row, reviewed=reviewed)

    def item(kind: str, d: Dict[str, Any], st: Optional[Dict[str, Any]]) -> Dict[str, Any]:
        row, meta = d["row"], d["meta"]
        status = (st or {}).get("status") or "NOT_IMPORTED"
        title = row.get("title") or row.get("text") or row.get("headword")
        out = {"id": row.get("id"), "title": title, "level": row.get("level") or row.get("cefr"),
               "group": row.get(GROUP_FIELD[kind]), "collection": d["category"] if kind == "words" else None,
               "status": status, "edition": "v2", "flags": _flags(kind, row, meta),
               "precheck": (meta.get("precheck") or {}).get("outcome"),
               "meta": {k: meta.get(k) for k in ("sub", "model", "provider", "generated_at", "prompt_version",
                                                 "dataset_version", "run_id", "content_hash")},
               "reviewed_by": (st or {}).get("reviewed_by"), "reviewed_at": (st or {}).get("reviewed_at"),
               "audio": {"stored": False, "generated_on_demand": kind != "words"}}
        if st and kind != "words":
            out["edited_since_import"] = any(st.get(k) != row.get(k) for k in P.COLUMNS[kind] if k in st and k != "id")
        if st and kind == "words" and st.get("content_collection") != d["category"]:
            # the stored row under this id is not this draft (an earlier word with the same id, which the
            # import never overwrites: TRACK_B reconciliation, 9 words): review the STORED word, not the draft
            out["flags"] = out["flags"] + [SAME_ID_FLAG]
            out["stored_differs"] = True
        return out

    @router.get("/content/{kind}")
    async def content_list(kind: str, status: Optional[str] = None, level: Optional[str] = None, q: Optional[str] = None,
                           group: Optional[str] = None, collection: Optional[str] = None, flag: Optional[str] = None,
                           offset: int = 0, limit: int = 20, admin: dict = Depends(get_current_admin)):
        import content_listing as cl
        from content_pipeline import normalize as nz
        kind = _kind(kind)
        st = (status or "").upper() or None
        if st and st not in STATUSES:
            raise HTTPException(status_code=422, detail=f"status must be one of {list(STATUSES)}")
        if collection and (kind != "words" or collection not in CATEGORY["words"]):
            raise HTTPException(status_code=422, detail="collection applies to words only")
        ds = drafts(kind)
        rows = await stored(kind, [d["row"]["id"] for d in ds])
        items = [item(kind, d, rows.get(d["row"]["id"])) for d in ds]
        all_items = items
        terms = nz.norm_text(q).split() if q else []
        lv = (level or "").upper()
        items = [i for i in items if (not st or i["status"] == st) and (not lv or i["level"] == lv)
                 and (not group or i["group"] == group) and (not collection or i["collection"] == collection)
                 and (not flag or flag in i["flags"])
                 and (not terms or all(t in nz.norm_text(i["title"]) for t in terms)
                      or (q or "").strip().lower() == str(i["id"]).lower())]
        pg = cl.clamp_page(offset, limit, default_limit=20)
        page = cl.paginate(items, pg["offset"], pg["limit"])
        flags: Dict[str, int] = {}
        for i in all_items:
            for f in i["flags"]:
                flags[f] = flags.get(f, 0) + 1
        return {"kind": kind, "storage": kind == "words" or getattr(repo, "CONTENT_V2_SQL", False),
                "items": page["items"], "total": page["total"], "offset": page["offset"], "limit": page["limit"],
                "has_more": page["has_more"], "library_total": len(all_items),
                "by_status": cl.facet(all_items, lambda i: i["status"]),
                "by_group": cl.facet(all_items, lambda i: i["group"]), "by_level": cl.level_facet(all_items),
                "by_collection": cl.facet(all_items, lambda i: i["collection"]) if kind == "words" else {},
                "by_flag": dict(sorted(flags.items())),
                "group_names": cv.GENRES if kind == "listening" else cv.FOCUS if kind == "drills" else
                {"phrasal_verb": "Phrasal verb", "idiom": "Idiom", "expression": "Expression"}}

    @router.get("/content/{kind}/{item_id}")
    async def content_one(kind: str, item_id: str, admin: dict = Depends(get_current_admin)):
        kind = _kind(kind)
        d = next((x for x in drafts(kind) if x["row"]["id"] == item_id), None)
        st = (await stored(kind, [item_id])).get(item_id)
        if not d and not st:
            raise HTTPException(status_code=404, detail="Not found")
        current = st or d["row"]
        subject = (P.SUBJECT[kind] if kind != "words" else "") + item_id
        audit = await repo.get_content_audit(subject) if st else []
        prev = cv.listening_view(current, False) | {"transcript": cv.transcript(current)} if kind == "listening" else \
            cv.drill_view(current, False) if kind == "drills" else None
        validation = None
        if kind == "words":
            ready, validation = await word_checks(item_id, {**current, "provenance": (st or {}).get("provenance", "AI_GENERATED")})
        else:
            ready = readiness(kind, {**current, "provenance": (st or {}).get("provenance", "AI_GENERATED")})
        return {"item": item(kind, d, st) if d else {"id": item_id, "status": st.get("status"), "edition": "stored"},
                "draft": d["row"] if d else None, "stored": st, "learner_preview": prev,
                "readiness": ready, "validation": validation, "audit": audit}

    async def word_checks(item_id: str, row: Dict[str, Any]):
        """The checks the word publish route runs (relations resolved against the library, broken references)."""
        import content_quality as cq
        from content_validation import validate_word
        from vocab_schema import normalize_headword
        id_by_key: Dict[str, str] = {}
        try:
            for x in await repo.load_all_words_minimal():
                k = normalize_headword(x.get("headword", ""))
                if k and k not in id_by_key:
                    id_by_key[k] = x["id"]
            exam_slugs = await repo.get_exam_slugs()
        except Exception:
            return cq.publish_readiness(row), None
        res = validate_word(row, id_by_key=id_by_key, known_word_ids=set(id_by_key.values()),
                            known_exam_slugs=exam_slugs, existing_id=item_id).to_dict()
        return cq.publish_readiness(row, known_headwords=set(id_by_key)), {
            "valid": res.get("valid"), "errors": res.get("errors") or [], "warnings": res.get("warnings") or []}

    def _v2_on(kind: str) -> None:
        if kind == "words":
            raise HTTPException(status_code=409, detail="Words are reviewed through /api/admin/vocabulary/{id}/publish and /reject")
        if not getattr(repo, "CONTENT_V2_SQL", False):
            raise HTTPException(status_code=503, detail="Needs migration 030 (PostgreSQL)")

    async def _status(kind: str, item_id: str, to: str, admin: dict, reason: Optional[str], details: Dict[str, Any],
                      expected: Optional[str]) -> Dict[str, Any]:
        r = await repo.set_content_v2_status(kind, item_id, to, admin["user_id"], reason, details, expected)
        s = (r or {}).get("status")
        if s == "not_found":
            raise HTTPException(status_code=404, detail="Not found")
        if s == "conflict":
            raise HTTPException(status_code=409, detail="The record changed status meanwhile. Reload and try again.")
        if s not in ("changed", "unchanged"):
            raise HTTPException(status_code=503, detail="The status could not be changed. Please try again.")
        return r

    @router.post("/content/{kind}/{item_id}/publish")
    async def content_publish(kind: str, item_id: str, body: Optional[Dict[str, Any]] = Body(default=None),
                              admin: dict = Depends(get_current_admin)):
        kind = _kind(kind)
        _v2_on(kind)
        reviewed = isinstance(body, dict) and body.get("reviewed") is True
        row = await repo.get_content_v2(kind, item_id)
        if not row:
            raise HTTPException(status_code=404, detail="Not found")
        if row.get("status") == "PUBLISHED":
            return {"status": "unchanged"}
        if row.get("status") == "ARCHIVED":
            raise HTTPException(status_code=409, detail=ARCHIVED_NOT_PUBLISHABLE)
        if row.get("status") != "REVIEW":
            raise HTTPException(status_code=409, detail=f"Only a record awaiting review can be published (it is {row.get('status')})")
        gate = readiness(kind, row, reviewed)
        if not gate["ready"]:
            raise HTTPException(status_code=400, detail={"message": "Publish checks failed", "readiness": gate})
        return await _status(kind, item_id, "PUBLISHED", admin, (body or {}).get("reason"), {"reviewed": True},
                             row.get("status"))

    @router.post("/content/{kind}/{item_id}/reject")
    async def content_reject(kind: str, item_id: str, body: Dict[str, Any] = Body(...), admin: dict = Depends(get_current_admin)):
        kind = _kind(kind)
        _v2_on(kind)
        reason = str((body or {}).get("reason") or "").strip()[:500]
        if len(reason) < 3:
            raise HTTPException(status_code=422, detail="A reason (at least 3 characters) is required to reject")
        row = await repo.get_content_v2(kind, item_id)
        if not row:
            raise HTTPException(status_code=404, detail="Not found")
        return await _status(kind, item_id, "ARCHIVED", admin, "rejected: " + reason, {"rejected": True}, row.get("status"))

    @router.post("/content/{kind}/{item_id}/reopen")
    async def content_reopen(kind: str, item_id: str, body: Dict[str, Any] = Body(...), admin: dict = Depends(get_current_admin)):
        """ARCHIVED -> REVIEW with a reason (audited). The record then needs a fresh review before publishing."""
        kind = _kind(kind)
        _v2_on(kind)
        reason = str((body or {}).get("reason") or "").strip()[:500]
        if len(reason) < 3:
            raise HTTPException(status_code=422, detail="A reason (at least 3 characters) is required to reopen")
        row = await repo.get_content_v2(kind, item_id)
        if not row:
            raise HTTPException(status_code=404, detail="Not found")
        if row.get("status") != "ARCHIVED":
            raise HTTPException(status_code=409, detail="Only an archived (rejected) record can be reopened for review")
        return await _status(kind, item_id, "REVIEW", admin, "reopened: " + reason, {"reopened": True}, "ARCHIVED")

    @router.post("/content/{kind}/bulk-status")
    async def content_bulk(kind: str, body: Dict[str, Any] = Body(...), admin: dict = Depends(get_current_admin)):
        """Same contract as /api/admin/library/bulk-status: pending rows only, typed count, reason or review."""
        kind = _kind(kind)
        _v2_on(kind)
        b = body if isinstance(body, dict) else {}
        ids = list(dict.fromkeys(str(i) for i in b.get("ids") or [] if isinstance(i, str) and i))
        action = b.get("action")
        if action not in ("reject", "publish"):
            raise HTTPException(status_code=422, detail="action must be reject or publish")
        if not ids or len(ids) > BULK_MAX:
            raise HTTPException(status_code=422, detail=f"ids must hold 1 to {BULK_MAX} record ids")
        if b.get("confirm") != len(ids):
            raise HTTPException(status_code=422, detail="confirm must equal the number of selected records")
        reason = str(b.get("reason") or "").strip()[:500]
        if action == "reject" and len(reason) < 3:
            raise HTTPException(status_code=422, detail="A reason (at least 3 characters) is required to reject")
        if action == "publish" and b.get("reviewed") is not True:
            raise HTTPException(status_code=422, detail="Confirm you reviewed every selected record (reviewed: true)")
        out: Dict[str, Any] = {"kind": kind, "action": action, "changed": [], "skipped": [], "blocked": [], "conflict": [],
                               "not_found": []}
        for rid in ids:
            row = await repo.get_content_v2(kind, rid)
            if not row:
                out["not_found"].append(rid)
                continue
            if row.get("status") != "REVIEW":
                out["skipped"].append({"id": rid, "status": row.get("status")})
                continue
            details: Dict[str, Any] = {"bulk": True, "count": len(ids)}
            if action == "publish":
                gate = readiness(kind, row, True)
                if not gate["ready"]:
                    out["blocked"].append({"id": rid, "blocking": [x["code"] for x in gate["blocking"]]})
                    continue
                details["reviewed"] = True
            try:
                await _status(kind, rid, "PUBLISHED" if action == "publish" else "ARCHIVED", admin,
                              ("rejected: " + reason) if action == "reject" else (reason or None), details, "REVIEW")
            except HTTPException as e:
                if e.status_code == 409:
                    out["conflict"].append(rid)
                elif e.status_code == 404:
                    out["not_found"].append(rid)
                else:
                    out["blocked"].append({"id": rid, "blocking": ["STATUS_CHANGE_FAILED"]})
                continue
            out["changed"].append(rid)
        return out
