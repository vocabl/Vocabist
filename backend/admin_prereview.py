"""Admin routes for the NVIDIA editorial pre-review (ai/tasks/content_review.py).

Every route needs an administrator (checked on the server). A pre-review is stored apart
from the content (migration 024) and never changes status, provenance, human_reviewed,
learner progress or XP. Accepting a suggestion goes through the normal audited word edit.

    GET  /api/admin/prereview/status
    POST /api/admin/prereview/run                  {"kind", "ids"?, "limit"?}
    GET  /api/admin/prereview?kind=&outcome=
    GET  /api/admin/prereview/{kind}/{item_id}
    POST /api/admin/prereview/word/{word_id}/accept {"fields": [...], "content_hash"}
"""
from __future__ import annotations

import asyncio
import os
import time
from typing import Any, Callable, Dict, List, Optional, Tuple

from fastapi import Body, Depends, HTTPException, Query

from ai import registry
from ai.errors import AIError
from ai.tasks import content_review as cr

MAX_PER_RUN = 10
ITEM_TIMEOUT_S = float(os.environ.get("PREREVIEW_ITEM_TIMEOUT_S", "150"))
RUN_BUDGET_S = float(os.environ.get("PREREVIEW_RUN_BUDGET_S", "240"))
STOP_AFTER_FAILURES = 2          # consecutive provider failures: stop and let the editor retry later


def register_prereview_routes(router, repo, get_current_admin, edit_word: Callable) -> None:

    def _storage_on() -> None:
        if not getattr(repo, "CONTENT_PREREVIEW_SQL", False):
            raise HTTPException(status_code=503, detail="Pre-review storage needs migration 024 (PostgreSQL).")

    def _kind(kind: str) -> str:
        if kind not in cr.KINDS:
            raise HTTPException(status_code=422, detail=f"kind must be one of {list(cr.KINDS)}")
        return kind

    async def _load(kind: str, item_id: str) -> Optional[Dict[str, Any]]:
        if kind == "word":
            return await repo.get_word(item_id)
        if kind == "article":
            return await repo.get_article_by_id(item_id)
        if kind == "scenario":
            return await repo.get_scenario(item_id) if getattr(repo, "SCENARIOS_SQL", False) else None
        return await repo.get_comparison(item_id) if getattr(repo, "COMPARISONS_SQL", False) else None

    async def _in_review(kind: str) -> List[Dict[str, Any]]:
        if kind == "word":
            _, rows = await repo.list_words_by_status("REVIEW", offset=0, limit=1000)
            return rows
        if kind == "article":
            out = []
            for a in await repo.get_articles(None, None):
                if (a.get("status") or "PUBLISHED") == "REVIEW":
                    full = await repo.get_article_by_id(a["id"])
                    if full:
                        out.append(full)
            return out
        if kind == "scenario":
            return await repo.list_scenarios("REVIEW") if getattr(repo, "SCENARIOS_SQL", False) else []
        return await repo.list_comparisons("REVIEW") if getattr(repo, "COMPARISONS_SQL", False) else []

    def _id(kind: str, item: Dict[str, Any]) -> str:
        return str(item.get("id") or "")

    async def _done(kind: str) -> set:
        rows = await repo.list_prereviews(kind=kind, limit=1000)
        return {(r["subject"], r["content_hash"]) for r in rows if r.get("prompt_version") == cr.PROMPT_VERSION}

    async def _pool(kind: str, items: List[Dict[str, Any]]) -> List[Tuple[str, Dict[str, Any]]]:
        others = list(items)
        if kind == "word":
            others += await repo.find_published_words()
        return [(cr.item_key(kind, x), x) for x in others]

    @router.get("/prereview/status")
    async def prereview_status(admin: dict = Depends(get_current_admin)):
        return {"nvidia_configured": registry.provider_has_key("nvidia"),
                "storage_available": bool(getattr(repo, "CONTENT_PREREVIEW_SQL", False)),
                "prompt_version": cr.PROMPT_VERSION, "max_per_run": MAX_PER_RUN,
                "checks": {k: v["label"] for k, v in cr.CHECKS.items()},
                "note": "A pre-review is advice for an editor. It never approves or publishes content."}

    @router.post("/prereview/run")
    async def prereview_run(body: Dict[str, Any] = Body(...), admin: dict = Depends(get_current_admin)):
        """Pre-review up to `limit` items of one kind: the given ids, or items in REVIEW that
        have no pre-review for their current content. Unchanged items are skipped, so a
        repeated call continues where the last one stopped. Provider failures are reported
        and nothing is stored for those items."""
        from ai.gateway import gateway
        _storage_on()
        body = body if isinstance(body, dict) else {}
        kind = _kind(str(body.get("kind") or ""))
        try:
            limit = int(body.get("limit") or 3)
        except (TypeError, ValueError):
            raise HTTPException(status_code=422, detail="limit must be a number")
        limit = max(1, min(limit, MAX_PER_RUN))
        ids = body.get("ids")
        if ids is not None and (not isinstance(ids, list) or len(ids) > MAX_PER_RUN
                                or not all(isinstance(i, str) and 0 < len(i) <= 200 for i in ids)):
            raise HTTPException(status_code=422, detail=f"ids must be a list of at most {MAX_PER_RUN} ids")
        if not registry.provider_has_key("nvidia"):
            raise HTTPException(status_code=503, detail="NVIDIA is not configured, so pre-review is unavailable. "
                                                        "Import and human review still work.")
        if ids:
            items = [x for x in [await _load(kind, i) for i in ids] if x]
            missing = [i for i in ids if i not in {_id(kind, x) for x in items}]
        else:
            items, missing = await _in_review(kind), []
        done = await _done(kind)
        todo, skipped = [], []
        for it in items:
            key = (f"{kind}:{_id(kind, it)}", cr.content_hash(kind, it))
            (skipped if key in done else todo).append(it)
        pool = await _pool(kind, items)
        reviewed, failed, stopped = [], [], None
        start, streak = time.monotonic(), 0
        for it in todo[:limit]:
            if time.monotonic() - start > RUN_BUDGET_S:
                stopped = "time_budget"
                break
            iid = _id(kind, it)
            try:
                res = await asyncio.wait_for(cr.review_item(gateway, kind, it, pool=pool, admin_id=admin["user_id"]),
                                             timeout=ITEM_TIMEOUT_S)
            except (AIError, asyncio.TimeoutError) as e:
                failed.append({"id": iid, "reason": getattr(e, "code", "timeout")})
                streak += 1
                if streak >= STOP_AFTER_FAILURES:
                    stopped = "provider_failures"
                    break
                continue
            streak = 0
            res["item_id"] = iid
            await repo.save_prereview({
                "subject": f"{kind}:{iid}", "content_hash": res["content_hash"], "prompt_version": cr.PROMPT_VERSION,
                "outcome": res["outcome"], "provider": res["provider"] or "nvidia", "model": res["model"] or "unknown",
                "result": res, "created_by": admin["user_id"]})
            reviewed.append({"id": iid, "outcome": res["outcome"], "suggestions": len(res["suggestions"]),
                             "human_verification_important": res["human_verification_important"]})
        remaining = max(0, len(todo) - len(reviewed) - len(failed))
        return {"kind": kind, "reviewed": reviewed, "failed": failed, "skipped_unchanged": [_id(kind, x) for x in skipped],
                "not_found": missing, "remaining": remaining, "stopped": stopped,
                "note": "Nothing was approved, edited or published."}

    @router.get("/prereview")
    async def prereview_list(kind: Optional[str] = None,
                             outcome: Optional[str] = Query(None, pattern="^(ready_for_human_review|needs_correction|uncertain|blocked)$"),
                             limit: int = Query(200, ge=1, le=1000), admin: dict = Depends(get_current_admin)):
        _storage_on()
        if kind:
            _kind(kind)
        rows = await repo.list_prereviews(kind=kind, outcome=outcome, limit=limit)
        seen, out = set(), []
        for r in rows:                                   # newest per subject
            if r["subject"] in seen:
                continue
            seen.add(r["subject"])
            res = r.get("result") or {}
            out.append({"subject": r["subject"], "outcome": r["outcome"], "model": r.get("model"),
                        "created_at": r.get("created_at"), "content_hash": r.get("content_hash"),
                        "issues": len(res.get("issues") or []), "suggestions": len(res.get("suggestions") or []),
                        "uncertainties": len(res.get("uncertainties") or []),
                        "human_verification_important": bool(res.get("human_verification_important"))})
        counts: Dict[str, int] = {}
        for o in out:
            counts[o["outcome"]] = counts.get(o["outcome"], 0) + 1
        return {"items": out, "counts": counts, "total": len(out)}

    @router.get("/prereview/{kind}/{item_id}")
    async def prereview_detail(kind: str, item_id: str, admin: dict = Depends(get_current_admin)):
        """The content as reviewed (original) and its latest pre-review, for comparison."""
        _storage_on()
        _kind(kind)
        it = await _load(kind, item_id)
        if not it:
            raise HTTPException(status_code=404, detail="Item not found")
        h = cr.content_hash(kind, it)
        rows = await repo.get_prereviews(f"{kind}:{item_id}", limit=10)
        current = next((r for r in rows if r.get("content_hash") == h and r.get("prompt_version") == cr.PROMPT_VERSION), None)
        return {"kind": kind, "id": item_id, "status": it.get("status"), "provenance": it.get("provenance"),
                "original": cr.review_payload(kind, it), "content_hash": h,
                "review": current.get("result") if current else None,
                "older_reviews": [{"content_hash": r.get("content_hash"), "outcome": r.get("outcome"),
                                   "created_at": r.get("created_at")} for r in rows if r is not current],
                "human_review_required": True}

    @router.post("/prereview/word/{word_id}/accept")
    async def prereview_accept(word_id: str, body: Dict[str, Any] = Body(...), admin: dict = Depends(get_current_admin)):
        """Apply chosen suggestions to a word in review through the audited edit. Does not
        approve or publish it: the word stays in REVIEW and still needs "I reviewed this"."""
        _storage_on()
        body = body if isinstance(body, dict) else {}
        fields = body.get("fields")
        if not isinstance(fields, list) or not fields or not all(isinstance(f, str) for f in fields):
            raise HTTPException(status_code=422, detail="fields must be a non-empty list")
        w = await repo.get_word(word_id)
        if not w:
            raise HTTPException(status_code=404, detail="Word not found")
        if w.get("status") not in ("REVIEW", "DRAFT"):
            raise HTTPException(status_code=409, detail="Suggestions can be accepted only while the word is in review")
        h = cr.content_hash("word", w)
        if body.get("content_hash") != h:
            raise HTTPException(status_code=409, detail="The word changed since this pre-review. Reload it.")
        rows = await repo.get_prereviews(f"word:{word_id}", limit=10)
        cur = next((r for r in rows if r.get("content_hash") == h and r.get("prompt_version") == cr.PROMPT_VERSION), None)
        if not cur:
            raise HTTPException(status_code=404, detail="No pre-review for the current content")
        sugg = {s["field"]: s for s in (cur.get("result") or {}).get("suggestions") or [] if s.get("acceptable")}
        bad = [f for f in fields if f not in sugg]
        if bad:
            raise HTTPException(status_code=422, detail=f"No acceptable suggestion for: {bad}")
        out = await edit_word(word_id, {f: sugg[f]["suggested"] for f in fields}, admin)
        await repo.add_content_audit(word_id, "prereview_accept", admin["user_id"], None,
                                     {"fields": sorted(fields), "content_hash": h, "model": cur.get("model")})
        return {**out, "note": "Applied as an edit. The word is still in review and needs a person's approval."}
