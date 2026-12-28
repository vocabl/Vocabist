"""FastAPI router for the Vocabist Personal Vocabulary Ecosystem (`/api/library/*`)."""
from __future__ import annotations

import logging
import re
from typing import Any, Callable, Dict, List, Optional

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request, Response
from fastapi.responses import PlainTextResponse

import personal_vocab as pv

log = logging.getLogger("vocabist.personal_vocab.api")


def build_personal_vocab_router(
    *,
    get_current_user: Callable,
    get_repo: Callable,
    get_pv_repo: Callable,
    get_games_repo: Callable,
) -> APIRouter:
    router = APIRouter(prefix="/library", tags=["personal-vocabulary"])

    async def _load_context(uid: str, *, sync_bookmarks: bool = False):
        repo = get_repo()
        pv_repo = get_pv_repo()
        try:
            entries = await pv_repo.list_entries(uid)
            collections = await pv_repo.list_collections(uid)
            c_items = await pv_repo.list_collection_items(uid)
            tags = await pv_repo.list_tags(uid)
            e_tags = await pv_repo.list_entry_tags(uid)
        except pv.PersonalVocabPersistenceError as exc:
            raise HTTPException(status_code=503, detail=str(exc))

        try:
            published = await repo.find_published_words()
        except Exception:
            published = []
        canonical_by_id = {str(w.get("id")): w for w in published if w.get("id")}
        canonical_by_norm = {pv.normalize_key(str(w.get("headword") or "")): w for w in published if w.get("headword")}

        # Lazily reflect existing /api/saved bookmarks into personal_vocab_entries once
        if sync_bookmarks:
            try:
                saved_ids = await repo.get_saved_words_sorted(uid)
            except Exception:
                saved_ids = []
            existing_wids = {e.get("word_id") for e in entries if e.get("word_id")}
            existing_norms = {e.get("normalized_key") for e in entries}
            for wid in saved_ids:
                if wid in existing_wids:
                    continue
                w = canonical_by_id.get(wid)
                if not w:
                    continue
                hw = str(w.get("headword") or wid).strip()
                norm = pv.normalize_key(hw)
                if norm in existing_norms:
                    continue
                now = pv._now_iso()
                row = {
                    "id": pv.new_id("pve"),
                    "user_id": uid,
                    "word_id": wid,
                    "headword": hw[:120],
                    "normalized_key": norm,
                    "source": "canonical_save",
                    "personal_meaning": None,
                    "personal_notes": None,
                    "personal_example": None,
                    "mnemonic": None,
                    "is_favourite": False,
                    "is_archived": False,
                    "last_accessed_at": None,
                    "created_at": now,
                    "updated_at": now,
                }
                try:
                    created = await pv_repo.create_entry(row)
                    entries.insert(0, created)
                    existing_wids.add(wid)
                    existing_norms.add(norm)
                except pv.PersonalVocabPersistenceError:
                    break

        try:
            progress_rows = await repo.get_all_progress(uid)
        except Exception:
            progress_rows = []
        progress_by_word = {str(p.get("word_id")): p for p in progress_rows if p.get("word_id")}

        weak_ids: set[str] = set()
        confusion_pairs: List[Dict[str, Any]] = []
        try:
            import adaptive_intelligence as _ai
            events = await repo.get_answer_events_since(uid, pv._now_dt() - pv.timedelta(days=30))
            insights = _ai.build_adaptive_insights(progress_rows, events or [], canonical_by_id, pv._now_dt())
            weak_ids = {str(w.get("word_id")) for w in (insights.get("weak_words") or []) if w.get("word_id")}
            confusion_pairs = list(insights.get("confusion_pairs") or [])
        except Exception:
            weak_ids = set()
            confusion_pairs = []

        tag_by_id = {t["id"]: t for t in tags}
        tags_by_entry: Dict[str, List[Dict[str, Any]]] = {}
        tag_counts: Dict[str, int] = {}
        for et in e_tags:
            t = tag_by_id.get(et["tag_id"])
            if not t:
                continue
            tags_by_entry.setdefault(et["entry_id"], []).append(t)
            tag_counts[t["id"]] = tag_counts.get(t["id"], 0) + 1

        col_by_id = {c["id"]: c for c in collections}
        collections_by_entry: Dict[str, List[Dict[str, Any]]] = {}
        entries_by_col: Dict[str, List[str]] = {}
        for ci in c_items:
            c = col_by_id.get(ci["collection_id"])
            if not c:
                continue
            collections_by_entry.setdefault(ci["entry_id"], []).append({"id": c["id"], "name": c["name"], "kind": c.get("kind", "collection")})
            entries_by_col.setdefault(c["id"], []).append(ci["entry_id"])

        enriched = [
            pv.enrich_entry(
                e,
                canonical_by_id=canonical_by_id,
                progress_by_word=progress_by_word,
                tags_by_entry=tags_by_entry,
                collections_by_entry=collections_by_entry,
                weak_word_ids=weak_ids,
            )
            for e in entries
        ]
        enriched_by_id = {e["id"]: e for e in enriched}

        col_views: List[Dict[str, Any]] = []
        for c in collections:
            member_ids = [eid for eid in entries_by_col.get(c["id"], []) if eid in enriched_by_id]
            members = [enriched_by_id[eid] for eid in member_ids]
            col_views.append({
                **{k: v for k, v in c.items() if k != "user_id"},
                "word_count": len(members),
                "mastered_count": sum(1 for m in members if m["learning_status"] == "mastered"),
                "due_count": sum(1 for m in members if m["learning_status"] == "due"),
                "weak_count": sum(1 for m in members if m["is_weak"]),
                "recently_added": sorted(members, key=lambda m: str(m.get("created_at") or ""), reverse=True)[:4],
            })

        tag_views = [{**{k: v for k, v in t.items() if k != "user_id"}, "word_count": tag_counts.get(t["id"], 0)} for t in tags]

        return {
            "entries": entries,
            "enriched": enriched,
            "enriched_by_id": enriched_by_id,
            "collections": col_views,
            "raw_collections": collections,
            "c_items": c_items,
            "tags": tag_views,
            "canonical_by_id": canonical_by_id,
            "canonical_by_norm": canonical_by_norm,
            "published": published,
            "weak_ids": weak_ids,
            "confusion_pairs": confusion_pairs,
            "progress_by_word": progress_by_word,
        }

    # --- Overview & Analytics ---
    @router.get("/overview")
    async def library_overview(user: dict = Depends(get_current_user)):
        ctx = await _load_context(user["user_id"], sync_bookmarks=True)
        out = pv.build_overview_and_analytics(
            ctx["enriched"],
            ctx["collections"],
            ctx["tags"],
            confusion_pairs=ctx["confusion_pairs"],
        )
        out["persistence_mode"] = get_pv_repo().persistence_mode
        return out

    # --- Saved Words / Personal Library ---
    @router.get("/words")
    async def library_list_words(
        q: Optional[str] = None,
        collection_id: Optional[str] = None,
        tag_id: Optional[str] = None,
        smart_folder: Optional[str] = None,
        status: Optional[str] = None,
        level: Optional[str] = None,
        exam: Optional[str] = None,
        source: Optional[str] = None,
        archived: bool = False,
        sort: str = "updated_desc",
        limit: int = Query(50, ge=1, le=200),
        offset: int = Query(0, ge=0),
        user: dict = Depends(get_current_user),
    ):
        ctx = await _load_context(user["user_id"], sync_bookmarks=True)
        items = [e for e in ctx["enriched"] if bool(e.get("is_archived")) == archived]

        if smart_folder:
            items = pv.filter_by_smart_folder(items, smart_folder)
        if collection_id:
            items = [e for e in items if any(c["id"] == collection_id for c in e["collections"])]
        if tag_id:
            items = [e for e in items if any(t["id"] == tag_id for t in e["tags"])]
        if status:
            st_norm = status.strip().lower()
            items = [e for e in items if e["learning_status"] == st_norm]
        if level:
            lv_norm = level.strip().upper()
            items = [e for e in items if str((e.get("canonical") or {}).get("cefr") or "").upper() == lv_norm]
        if exam:
            ex_norm = exam.strip().lower()
            items = [e for e in items if any(ex_norm in str(x).lower() for x in ((e.get("canonical") or {}).get("exam_tags") or []))]
        if source:
            items = [e for e in items if e.get("source") == source.strip().lower()]
        if q and q.strip():
            needle = pv.normalize_key(q)
            def _matches(e: Dict[str, Any]) -> bool:
                c = e.get("canonical") or {}
                hay = " ".join([
                    e.get("headword") or "",
                    e.get("personal_meaning") or "",
                    e.get("personal_notes") or "",
                    e.get("personal_example") or "",
                    str(c.get("simple_definition") or ""),
                    " ".join(str(s) for s in (c.get("synonyms") or [])),
                    " ".join(t.get("name", "") for t in (e.get("tags") or [])),
                    " ".join(co.get("name", "") for co in (e.get("collections") or [])),
                ])
                return needle in pv.normalize_key(hay)
            items = [e for e in items if _matches(e)]

        if sort == "alpha_asc":
            items.sort(key=lambda e: e["headword"].lower())
        elif sort == "alpha_desc":
            items.sort(key=lambda e: e["headword"].lower(), reverse=True)
        elif sort == "created_desc":
            items.sort(key=lambda e: str(e.get("created_at") or ""), reverse=True)
        elif sort == "due_first":
            rank = {"due": 0, "relearning": 1, "learning": 2, "recalling": 3, "not_started": 4, "mastered": 5}
            items.sort(key=lambda e: (rank.get(e["learning_status"], 9), e["headword"].lower()))
        else:
            items.sort(key=lambda e: str(e.get("updated_at") or ""), reverse=True)

        total = len(items)
        page = items[offset: offset + limit]
        return {"total": total, "limit": limit, "offset": offset, "words": page}

    @router.post("/words")
    async def library_save_word(body: Dict[str, Any] = Body(...), user: dict = Depends(get_current_user)):
        uid = user["user_id"]
        pv_repo = get_pv_repo()
        repo = get_repo()

        raw_wid = pv._clean_text(body.get("word_id"), 120)
        raw_hw = pv._clean_text(body.get("headword"), 120)
        source = str(body.get("source") or ("canonical_save" if raw_wid else "manual")).strip().lower()
        if source not in pv.ALLOWED_SOURCES:
            source = "manual"

        canon = None
        if raw_wid:
            try:
                canon = await repo.get_word(raw_wid)
            except Exception:
                canon = None
            if canon and not raw_hw:
                raw_hw = pv._clean_text(canon.get("headword"), 120)
        if not raw_hw:
            raise HTTPException(status_code=422, detail="headword or valid word_id is required")

        norm = pv.normalize_key(raw_hw)
        if not canon:
            try:
                published = await repo.find_published_words()
                for w in published:
                    if pv.normalize_key(str(w.get("headword") or "")) == norm:
                        canon = w
                        raw_wid = str(w.get("id"))
                        break
            except Exception:
                pass

        try:
            existing = await pv_repo.find_entry_by_norm(uid, norm)
        except pv.PersonalVocabPersistenceError as exc:
            raise HTTPException(status_code=503, detail=str(exc))

        if existing:
            return {"duplicate": True, "entry": {k: v for k, v in existing.items() if k != "user_id"}}

        now = pv._now_iso()
        row = {
            "id": pv.new_id("pve"),
            "user_id": uid,
            "word_id": raw_wid if canon else None,
            "headword": raw_hw,
            "normalized_key": norm,
            "source": source,
            "personal_meaning": pv._clean_text(body.get("personal_meaning"), 1000),
            "personal_notes": pv._clean_text(body.get("personal_notes"), 2000),
            "personal_example": pv._clean_text(body.get("personal_example"), 1000),
            "mnemonic": pv._clean_text(body.get("mnemonic"), 500),
            "is_favourite": bool(body.get("is_favourite", False)),
            "is_archived": False,
            "last_accessed_at": now,
            "created_at": now,
            "updated_at": now,
        }
        try:
            created = await pv_repo.create_entry(row)
        except pv.PersonalVocabPersistenceError as exc:
            raise HTTPException(status_code=503, detail=str(exc))

        if row["word_id"]:
            try:
                await repo.save_word(uid, row["word_id"])
            except Exception:
                pass

        collection_id = pv._clean_text(body.get("collection_id"), 120)
        if collection_id:
            try:
                col = await pv_repo.get_collection(uid, collection_id)
                if col:
                    cur_items = await pv_repo.list_collection_items(uid, collection_id)
                    await pv_repo.add_collection_item({
                        "collection_id": collection_id,
                        "entry_id": created["id"],
                        "user_id": uid,
                        "position": len(cur_items),
                        "added_at": now,
                    })
                    await pv_repo.update_collection(uid, collection_id, {"updated_at": now})
            except pv.PersonalVocabPersistenceError:
                pass

        return {"duplicate": False, "entry": {k: v for k, v in created.items() if k != "user_id"}}

    @router.get("/words/{entry_id}")
    async def library_get_word(entry_id: str, user: dict = Depends(get_current_user)):
        uid = user["user_id"]
        ctx = await _load_context(uid, sync_bookmarks=True)
        entry = ctx["enriched_by_id"].get(entry_id)
        if not entry:
            entry = next((e for e in ctx["enriched"] if e.get("word_id") == entry_id), None)
        if not entry:
            raise HTTPException(status_code=404, detail="Personal vocabulary entry not found")
        try:
            await get_pv_repo().update_entry(uid, entry["id"], {"last_accessed_at": pv._now_iso()})
        except pv.PersonalVocabPersistenceError:
            pass
        return {"entry": entry}

    @router.patch("/words/{entry_id}")
    async def library_update_word(entry_id: str, body: Dict[str, Any] = Body(...), user: dict = Depends(get_current_user)):
        uid = user["user_id"]
        pv_repo = get_pv_repo()
        updates: Dict[str, Any] = {"updated_at": pv._now_iso()}
        if "personal_meaning" in body:
            updates["personal_meaning"] = pv._clean_text(body.get("personal_meaning"), 1000)
        if "personal_notes" in body:
            updates["personal_notes"] = pv._clean_text(body.get("personal_notes"), 2000)
        if "personal_example" in body:
            updates["personal_example"] = pv._clean_text(body.get("personal_example"), 1000)
        if "mnemonic" in body:
            updates["mnemonic"] = pv._clean_text(body.get("mnemonic"), 500)
        if "is_favourite" in body:
            updates["is_favourite"] = bool(body.get("is_favourite"))
        if "is_archived" in body:
            updates["is_archived"] = bool(body.get("is_archived"))
        try:
            updated = await pv_repo.update_entry(uid, entry_id, updates)
        except pv.PersonalVocabPersistenceError as exc:
            raise HTTPException(status_code=503, detail=str(exc))
        if not updated:
            raise HTTPException(status_code=404, detail="Personal vocabulary entry not found")
        return {"entry": {k: v for k, v in updated.items() if k != "user_id"}}

    @router.delete("/words/{entry_id}")
    async def library_delete_word(entry_id: str, user: dict = Depends(get_current_user)):
        uid = user["user_id"]
        pv_repo = get_pv_repo()
        try:
            existing = await pv_repo.get_entry(uid, entry_id)
            if not existing:
                raise HTTPException(status_code=404, detail="Personal vocabulary entry not found")
            await pv_repo.delete_entry(uid, entry_id)
        except pv.PersonalVocabPersistenceError as exc:
            raise HTTPException(status_code=503, detail=str(exc))
        if existing.get("word_id"):
            try:
                await get_repo().unsave_word(uid, existing["word_id"])
            except Exception:
                pass
        return {"deleted": True, "id": entry_id}

    @router.post("/words/{entry_id}/tags")
    async def library_attach_tag(entry_id: str, body: Dict[str, Any] = Body(...), user: dict = Depends(get_current_user)):
        uid = user["user_id"]
        pv_repo = get_pv_repo()
        tag_id = pv._clean_text(body.get("tag_id"), 120)
        if not tag_id:
            raise HTTPException(status_code=422, detail="tag_id is required")
        try:
            if not await pv_repo.get_entry(uid, entry_id):
                raise HTTPException(status_code=404, detail="Entry not found")
            if not await pv_repo.get_tag(uid, tag_id):
                raise HTTPException(status_code=404, detail="Tag not found")
            await pv_repo.add_entry_tag({"entry_id": entry_id, "tag_id": tag_id, "user_id": uid, "created_at": pv._now_iso()})
        except pv.PersonalVocabPersistenceError as exc:
            raise HTTPException(status_code=503, detail=str(exc))
        return {"attached": True}

    @router.delete("/words/{entry_id}/tags/{tag_id}")
    async def library_detach_tag(entry_id: str, tag_id: str, user: dict = Depends(get_current_user)):
        try:
            await get_pv_repo().remove_entry_tag(user["user_id"], entry_id, tag_id)
        except pv.PersonalVocabPersistenceError as exc:
            raise HTTPException(status_code=503, detail=str(exc))
        return {"detached": True}

    # --- Collections & Custom Lists ---
    @router.get("/collections")
    async def library_list_collections(
        kind: Optional[str] = None,
        include_archived: bool = False,
        q: Optional[str] = None,
        user: dict = Depends(get_current_user),
    ):
        ctx = await _load_context(user["user_id"])
        cols = ctx["collections"]
        if not include_archived:
            cols = [c for c in cols if not c.get("is_archived")]
        if kind and kind in pv.ALLOWED_COLLECTION_KINDS:
            cols = [c for c in cols if c.get("kind") == kind]
        if q and q.strip():
            needle = pv.normalize_key(q)
            cols = [c for c in cols if needle in pv.normalize_key(f"{c.get('name','')} {c.get('description','')}")]
        return {"total": len(cols), "collections": cols}

    @router.post("/collections")
    async def library_create_collection(body: Dict[str, Any] = Body(...), user: dict = Depends(get_current_user)):
        name = pv._clean_text(body.get("name"), 80)
        if not name:
            raise HTTPException(status_code=422, detail="Collection name is required")
        kind = str(body.get("kind") or "collection").strip().lower()
        if kind not in pv.ALLOWED_COLLECTION_KINDS:
            raise HTTPException(status_code=422, detail="Invalid kind (expected collection or list)")
        now = pv._now_iso()
        row = {
            "id": pv.new_id("pvc"),
            "user_id": user["user_id"],
            "name": name,
            "description": pv._clean_text(body.get("description"), 500) or "",
            "kind": kind,
            "icon": pv._clean_text(body.get("icon"), 48) or "bookmark-outline",
            "color": pv._clean_text(body.get("color"), 24) or "#B8974B",
            "is_archived": False,
            "is_private": True,
            "share_token": None,
            "share_include_notes": False,
            "created_at": now,
            "updated_at": now,
        }
        try:
            created = await get_pv_repo().create_collection(row)
        except pv.PersonalVocabPersistenceError as exc:
            raise HTTPException(status_code=503, detail=str(exc))
        return {"collection": {k: v for k, v in created.items() if k != "user_id"}}

    @router.get("/collections/{cid}")
    async def library_get_collection(cid: str, user: dict = Depends(get_current_user)):
        ctx = await _load_context(user["user_id"])
        col = next((c for c in ctx["collections"] if c["id"] == cid), None)
        if not col:
            raise HTTPException(status_code=404, detail="Collection not found")
        member_rows = [ci for ci in ctx["c_items"] if ci["collection_id"] == cid]
        member_rows.sort(key=lambda r: int(r.get("position") or 0))
        members = [ctx["enriched_by_id"][r["entry_id"]] for r in member_rows if r["entry_id"] in ctx["enriched_by_id"]]
        game_eligibility = [
            pv.build_collection_game_words(members, ctx["canonical_by_id"], gid)[1]
            for gid in pv.GAME_MIN_WORDS
        ]
        return {"collection": col, "words": members, "game_eligibility": game_eligibility}

    @router.patch("/collections/{cid}")
    async def library_update_collection(cid: str, body: Dict[str, Any] = Body(...), user: dict = Depends(get_current_user)):
        updates: Dict[str, Any] = {"updated_at": pv._now_iso()}
        if "name" in body:
            name = pv._clean_text(body.get("name"), 80)
            if not name:
                raise HTTPException(status_code=422, detail="Collection name cannot be empty")
            updates["name"] = name
        if "description" in body:
            updates["description"] = pv._clean_text(body.get("description"), 500) or ""
        if "icon" in body:
            updates["icon"] = pv._clean_text(body.get("icon"), 48) or "bookmark-outline"
        if "color" in body:
            updates["color"] = pv._clean_text(body.get("color"), 24) or "#B8974B"
        if "is_archived" in body:
            archiving = bool(body.get("is_archived"))
            updates["is_archived"] = archiving
            if archiving:
                updates["is_private"] = True
                updates["share_token"] = None
                updates["share_include_notes"] = False
        if "kind" in body:
            kind = str(body.get("kind")).strip().lower()
            if kind in pv.ALLOWED_COLLECTION_KINDS:
                updates["kind"] = kind
        try:
            updated = await get_pv_repo().update_collection(user["user_id"], cid, updates)
        except pv.PersonalVocabPersistenceError as exc:
            raise HTTPException(status_code=503, detail=str(exc))
        if not updated:
            raise HTTPException(status_code=404, detail="Collection not found")
        return {"collection": {k: v for k, v in updated.items() if k != "user_id"}}

    @router.delete("/collections/{cid}")
    async def library_delete_collection(cid: str, user: dict = Depends(get_current_user)):
        try:
            deleted = await get_pv_repo().delete_collection(user["user_id"], cid)
        except pv.PersonalVocabPersistenceError as exc:
            raise HTTPException(status_code=503, detail=str(exc))
        if not deleted:
            raise HTTPException(status_code=404, detail="Collection not found")
        return {"deleted": True, "id": cid}

    @router.post("/collections/{cid}/duplicate")
    async def library_duplicate_collection(cid: str, user: dict = Depends(get_current_user)):
        uid = user["user_id"]
        pv_repo = get_pv_repo()
        try:
            orig = await pv_repo.get_collection(uid, cid)
            if not orig:
                raise HTTPException(status_code=404, detail="Collection not found")
            now = pv._now_iso()
            copy_row = {
                "id": pv.new_id("pvc"),
                "user_id": uid,
                "name": f"{orig['name'][:70]} (Copy)",
                "description": orig.get("description") or "",
                "kind": orig.get("kind") or "collection",
                "icon": orig.get("icon") or "bookmark-outline",
                "color": orig.get("color") or "#B8974B",
                "is_archived": False,
                "is_private": True,
                "share_token": None,
                "share_include_notes": False,
                "created_at": now,
                "updated_at": now,
            }
            created = await pv_repo.create_collection(copy_row)
            items = await pv_repo.list_collection_items(uid, cid)
            for idx, it in enumerate(items):
                await pv_repo.add_collection_item({
                    "collection_id": created["id"],
                    "entry_id": it["entry_id"],
                    "user_id": uid,
                    "position": idx,
                    "added_at": now,
                })
        except pv.PersonalVocabPersistenceError as exc:
            raise HTTPException(status_code=503, detail=str(exc))
        return {"collection": {k: v for k, v in created.items() if k != "user_id"}}

    @router.post("/collections/{cid}/items")
    async def library_add_collection_item(cid: str, body: Dict[str, Any] = Body(...), user: dict = Depends(get_current_user)):
        uid = user["user_id"]
        pv_repo = get_pv_repo()
        entry_id = pv._clean_text(body.get("entry_id"), 120)
        if not entry_id:
            raise HTTPException(status_code=422, detail="entry_id is required")
        try:
            if not await pv_repo.get_collection(uid, cid):
                raise HTTPException(status_code=404, detail="Collection not found")
            if not await pv_repo.get_entry(uid, entry_id):
                raise HTTPException(status_code=404, detail="Entry not found")
            cur = await pv_repo.list_collection_items(uid, cid)
            now = pv._now_iso()
            await pv_repo.add_collection_item({
                "collection_id": cid,
                "entry_id": entry_id,
                "user_id": uid,
                "position": len(cur),
                "added_at": now,
            })
            await pv_repo.update_collection(uid, cid, {"updated_at": now})
        except pv.PersonalVocabPersistenceError as exc:
            raise HTTPException(status_code=503, detail=str(exc))
        return {"added": True}

    @router.delete("/collections/{cid}/items/{entry_id}")
    async def library_remove_collection_item(cid: str, entry_id: str, user: dict = Depends(get_current_user)):
        uid = user["user_id"]
        pv_repo = get_pv_repo()
        try:
            await pv_repo.remove_collection_item(uid, cid, entry_id)
            await pv_repo.update_collection(uid, cid, {"updated_at": pv._now_iso()})
        except pv.PersonalVocabPersistenceError as exc:
            raise HTTPException(status_code=503, detail=str(exc))
        return {"removed": True}

    @router.put("/collections/{cid}/reorder")
    async def library_reorder_collection(cid: str, body: Dict[str, Any] = Body(...), user: dict = Depends(get_current_user)):
        ordered = body.get("ordered_entry_ids")
        if not isinstance(ordered, list) or len(ordered) > 1000:
            raise HTTPException(status_code=422, detail="ordered_entry_ids must be a list")
        uid = user["user_id"]
        pv_repo = get_pv_repo()
        try:
            if not await pv_repo.get_collection(uid, cid):
                raise HTTPException(status_code=404, detail="Collection not found")
            await pv_repo.reorder_collection_items(uid, cid, [str(x) for x in ordered])
            await pv_repo.update_collection(uid, cid, {"updated_at": pv._now_iso()})
        except pv.PersonalVocabPersistenceError as exc:
            raise HTTPException(status_code=503, detail=str(exc))
        return {"reordered": True}

    # --- Controlled Read-Only Sharing ---
    _share_token_re = re.compile(r"^pv_[A-Za-z0-9_-]{16,64}$")

    @router.post("/collections/{cid}/share")
    async def library_enable_share(cid: str, body: Dict[str, Any] = Body(default={}), user: dict = Depends(get_current_user)):
        uid = user["user_id"]
        pv_repo = get_pv_repo()
        try:
            existing = await pv_repo.get_collection(uid, cid)
        except pv.PersonalVocabPersistenceError as exc:
            raise HTTPException(status_code=503, detail=str(exc))
        if not existing:
            raise HTTPException(status_code=404, detail="Collection not found")
        if existing.get("is_archived"):
            raise HTTPException(status_code=422, detail="Restore archived collection before sharing")
        include_notes = bool((body or {}).get("include_notes", False))
        token = pv.new_share_token()
        try:
            updated = await pv_repo.update_collection(uid, cid, {
                "is_private": False,
                "share_token": token,
                "share_include_notes": include_notes,
                "updated_at": pv._now_iso(),
            })
        except pv.PersonalVocabPersistenceError as exc:
            raise HTTPException(status_code=503, detail=str(exc))
        if not updated:
            raise HTTPException(status_code=404, detail="Collection not found")
        return {"shared": True, "share_token": token, "include_notes": include_notes}

    @router.delete("/collections/{cid}/share")
    async def library_revoke_share(cid: str, user: dict = Depends(get_current_user)):
        try:
            updated = await get_pv_repo().update_collection(user["user_id"], cid, {
                "is_private": True,
                "share_token": None,
                "share_include_notes": False,
                "updated_at": pv._now_iso(),
            })
        except pv.PersonalVocabPersistenceError as exc:
            raise HTTPException(status_code=503, detail=str(exc))
        if not updated:
            raise HTTPException(status_code=404, detail="Collection not found")
        return {"shared": False}

    @router.get("/shared/{token}")
    async def library_view_shared(token: str, request: Request, response: Response):
        import rate_limit
        sec_headers = {"X-Robots-Tag": "noindex, nofollow", "Cache-Control": "no-store"}
        response.headers.update(sec_headers)
        try:
            await rate_limit.consume(
                get_repo(),
                "library_share_ip",
                rate_limit.client_ip(request),
                message="Rate limit exceeded for shared links. Please wait a moment.",
            )
        except HTTPException as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.detail, headers={**(exc.headers or {}), **sec_headers})
        if not _share_token_re.match(token or ""):
            raise HTTPException(status_code=404, detail="Shared collection not found or revoked", headers=sec_headers)
        pv_repo = get_pv_repo()
        try:
            col = await pv_repo.get_collection_by_share_token(token)
            if not col:
                raise HTTPException(status_code=404, detail="Shared collection not found or revoked", headers=sec_headers)
            owner_uid = col["user_id"]
            c_items = await pv_repo.list_collection_items(owner_uid, col["id"])
            entries = await pv_repo.list_entries(owner_uid)
        except pv.PersonalVocabPersistenceError as exc:
            raise HTTPException(status_code=503, detail=str(exc), headers=sec_headers)
        e_map = {e["id"]: e for e in entries}
        include_notes = bool(col.get("share_include_notes", False))
        words_out = []
        for ci in sorted(c_items, key=lambda r: int(r.get("position") or 0)):
            e = e_map.get(ci["entry_id"])
            if not e:
                continue
            item: Dict[str, Any] = {
                "headword": e["headword"],
                "word_id": e.get("word_id"),
                "personal_meaning": e.get("personal_meaning") if include_notes else None,
            }
            if include_notes and e.get("personal_notes"):
                item["personal_notes"] = e["personal_notes"]
            words_out.append(item)
        # Never expose user_id, FSRS progress, or private analytics.
        return {
            "collection": {
                "name": col["name"],
                "description": col.get("description") or "",
                "kind": col.get("kind") or "collection",
                "word_count": len(words_out),
                "include_notes": include_notes,
            },
            "words": words_out,
        }

    # --- Tags ---
    @router.get("/tags")
    async def library_list_tags(user: dict = Depends(get_current_user)):
        ctx = await _load_context(user["user_id"])
        return {"total": len(ctx["tags"]), "tags": ctx["tags"]}

    @router.post("/tags")
    async def library_create_tag(body: Dict[str, Any] = Body(...), user: dict = Depends(get_current_user)):
        name = pv._clean_text(body.get("name"), 40)
        if not name:
            raise HTTPException(status_code=422, detail="Tag name is required")
        norm = pv.normalize_key(name)[:40]
        pv_repo = get_pv_repo()
        try:
            existing = await pv_repo.list_tags(user["user_id"])
            for t in existing:
                if t.get("normalized_name") == norm:
                    return {"duplicate": True, "tag": {k: v for k, v in t.items() if k != "user_id"}}
            created = await pv_repo.create_tag({
                "id": pv.new_id("pvt"),
                "user_id": user["user_id"],
                "name": name,
                "normalized_name": norm,
                "color": pv._clean_text(body.get("color"), 24) or "#B8974B",
                "icon": pv._clean_text(body.get("icon"), 48) or "tag-outline",
                "created_at": pv._now_iso(),
            })
        except pv.PersonalVocabPersistenceError as exc:
            raise HTTPException(status_code=503, detail=str(exc))
        return {"duplicate": False, "tag": {k: v for k, v in created.items() if k != "user_id"}}

    @router.patch("/tags/{tid}")
    async def library_update_tag(tid: str, body: Dict[str, Any] = Body(...), user: dict = Depends(get_current_user)):
        updates: Dict[str, Any] = {}
        if "name" in body:
            name = pv._clean_text(body.get("name"), 40)
            if not name:
                raise HTTPException(status_code=422, detail="Tag name cannot be empty")
            updates["name"] = name
            updates["normalized_name"] = pv.normalize_key(name)[:40]
        if "color" in body:
            updates["color"] = pv._clean_text(body.get("color"), 24) or "#B8974B"
        if "icon" in body:
            updates["icon"] = pv._clean_text(body.get("icon"), 48) or "tag-outline"
        if not updates:
            raise HTTPException(status_code=422, detail="No valid fields provided")
        try:
            updated = await get_pv_repo().update_tag(user["user_id"], tid, updates)
        except pv.PersonalVocabPersistenceError as exc:
            raise HTTPException(status_code=503, detail=str(exc))
        if not updated:
            raise HTTPException(status_code=404, detail="Tag not found")
        return {"tag": {k: v for k, v in updated.items() if k != "user_id"}}

    @router.delete("/tags/{tid}")
    async def library_delete_tag(tid: str, user: dict = Depends(get_current_user)):
        try:
            deleted = await get_pv_repo().delete_tag(user["user_id"], tid)
        except pv.PersonalVocabPersistenceError as exc:
            raise HTTPException(status_code=503, detail=str(exc))
        if not deleted:
            raise HTTPException(status_code=404, detail="Tag not found")
        return {"deleted": True, "id": tid}

    # --- Discovery ---
    @router.get("/discover")
    async def library_discover(
        exam: Optional[str] = None,
        limit: int = Query(12, ge=1, le=50),
        user: dict = Depends(get_current_user),
    ):
        ctx = await _load_context(user["user_id"], sync_bookmarks=True)
        exams = [exam] if exam else []
        recs = pv.recommend_discoveries(
            ctx["enriched"],
            ctx["published"],
            weak_word_ids=ctx["weak_ids"],
            exam_slugs=exams,
            limit=limit,
        )
        return {"total": len(recs), "recommendations": recs}

    # --- Import Preview / Confirm & Safe CSV Export ---
    @router.post("/import/preview")
    async def library_import_preview(body: Dict[str, Any] = Body(...), user: dict = Depends(get_current_user)):
        source_type = str(body.get("source_type") or "text").strip().lower()
        if source_type not in ("text", "csv"):
            raise HTTPException(status_code=422, detail="source_type must be 'text' or 'csv'")
        content = str(body.get("content") or "")
        if not content.strip():
            raise HTTPException(status_code=422, detail="Import content is empty")
        try:
            if source_type == "csv":
                raw_candidates, invalid_rows = pv.parse_csv_import(content)
                invalid_count = len(invalid_rows)
            else:
                raw_candidates, invalid_count = pv.extract_text_candidates(content)
                invalid_rows = []
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))

        ctx = await _load_context(user["user_id"])
        existing_norms = {e["normalized_key"] for e in ctx["entries"]}
        candidates = []
        dup_count = 0
        for c in raw_candidates:
            is_dup = c["normalized_key"] in existing_norms
            if is_dup:
                dup_count += 1
            canon = ctx["canonical_by_norm"].get(c["normalized_key"])
            candidates.append({
                **c,
                "is_duplicate": is_dup,
                "is_canonical": canon is not None,
                "canonical_word_id": canon.get("id") if canon else None,
                "canonical_definition": (canon.get("simple_definition") or canon.get("definition")) if canon else None,
            })

        job_row = {
            "id": pv.new_id("pvj"),
            "user_id": user["user_id"],
            "source_type": source_type,
            "status": "previewed",
            "total_candidates": len(candidates),
            "duplicate_count": dup_count,
            "invalid_count": invalid_count,
            "imported_count": 0,
            "summary": {"candidates": candidates, "invalid_rows": invalid_rows[:25]},
            "created_at": pv._now_iso(),
            "confirmed_at": None,
        }
        try:
            job = await get_pv_repo().create_import_job(job_row)
        except pv.PersonalVocabPersistenceError as exc:
            raise HTTPException(status_code=503, detail=str(exc))
        return {
            "job_id": job["id"],
            "source_type": source_type,
            "total_candidates": len(candidates),
            "duplicate_count": dup_count,
            "invalid_count": invalid_count,
            "invalid_rows": invalid_rows[:25],
            "candidates": candidates,
        }

    @router.post("/import/confirm")
    async def library_import_confirm(body: Dict[str, Any] = Body(...), user: dict = Depends(get_current_user)):
        uid = user["user_id"]
        pv_repo = get_pv_repo()
        job_id = pv._clean_text(body.get("job_id"), 120)
        selected_keys = body.get("selected_keys")
        collection_id = pv._clean_text(body.get("collection_id"), 120)
        if not job_id:
            raise HTTPException(status_code=422, detail="job_id is required")
        try:
            claimed = await pv_repo.claim_import_job(uid, job_id)
        except pv.PersonalVocabPersistenceError as exc:
            raise HTTPException(status_code=503, detail=str(exc))
        if not claimed:
            try:
                job = await pv_repo.get_import_job(uid, job_id)
            except pv.PersonalVocabPersistenceError as exc:
                raise HTTPException(status_code=503, detail=str(exc))
            if not job:
                raise HTTPException(status_code=404, detail="Import job not found")
            if job.get("status") == "confirmed":
                return {"job_id": job_id, "already_confirmed": True, "imported_count": job.get("imported_count", 0)}
            raise HTTPException(status_code=409, detail=f"Import job cannot be confirmed (status={job.get('status')})")

        job = claimed
        candidates = list((job.get("summary") or {}).get("candidates") or [])
        allow_set = {pv.normalize_key(str(k)) for k in selected_keys} if isinstance(selected_keys, list) else None
        now = pv._now_iso()
        imported = 0
        skipped_dups = 0
        col_ok = False
        col_pos = 0
        if collection_id:
            try:
                if await pv_repo.get_collection(uid, collection_id):
                    col_ok = True
                    col_pos = len(await pv_repo.list_collection_items(uid, collection_id))
            except pv.PersonalVocabPersistenceError:
                col_ok = False

        for c in candidates:
            norm = c.get("normalized_key")
            if not norm:
                continue
            if allow_set is not None and norm not in allow_set:
                continue
            try:
                if await pv_repo.find_entry_by_norm(uid, norm):
                    skipped_dups += 1
                    continue
                row = {
                    "id": pv.new_id("pve"),
                    "user_id": uid,
                    "word_id": c.get("canonical_word_id"),
                    "headword": str(c["headword"])[:120],
                    "normalized_key": norm,
                    "source": f"import_{job['source_type']}",
                    "personal_meaning": pv._clean_text(c.get("personal_meaning"), 1000),
                    "personal_notes": pv._clean_text(c.get("personal_notes"), 2000),
                    "personal_example": pv._clean_text(c.get("personal_example"), 1000),
                    "mnemonic": pv._clean_text(c.get("mnemonic"), 500),
                    "is_favourite": False,
                    "is_archived": False,
                    "last_accessed_at": None,
                    "created_at": now,
                    "updated_at": now,
                }
                created = await pv_repo.create_entry(row)
                imported += 1
                if col_ok and collection_id:
                    await pv_repo.add_collection_item({
                        "collection_id": collection_id,
                        "entry_id": created["id"],
                        "user_id": uid,
                        "position": col_pos,
                        "added_at": now,
                    })
                    col_pos += 1
            except pv.PersonalVocabPersistenceError as exc:
                try:
                    await pv_repo.update_import_job(uid, job_id, {
                        "status": "failed",
                        "imported_count": imported,
                    })
                except pv.PersonalVocabPersistenceError:
                    pass
                raise HTTPException(status_code=503, detail=str(exc))

        if col_ok and collection_id and imported > 0:
            try:
                await pv_repo.update_collection(uid, collection_id, {"updated_at": now})
            except pv.PersonalVocabPersistenceError:
                pass

        try:
            await pv_repo.update_import_job(uid, job_id, {
                "status": "confirmed",
                "imported_count": imported,
                "confirmed_at": now,
            })
        except pv.PersonalVocabPersistenceError as exc:
            raise HTTPException(status_code=503, detail=str(exc))
        return {"job_id": job_id, "already_confirmed": False, "imported_count": imported, "skipped_duplicates": skipped_dups}

    @router.get("/export")
    async def library_export_csv(
        collection_id: Optional[str] = None,
        user: dict = Depends(get_current_user),
    ):
        ctx = await _load_context(user["user_id"], sync_bookmarks=True)
        items = [e for e in ctx["enriched"] if not e.get("is_archived")]
        if collection_id:
            items = [e for e in items if any(c["id"] == collection_id for c in e["collections"])]
        csv_text = pv.export_csv(items)
        return PlainTextResponse(
            content=csv_text,
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="vocabist-personal-library.csv"'},
        )

    # --- Collection-Based Game Initiation ---
    @router.post("/collections/{cid}/game")
    async def library_start_collection_game(cid: str, body: Dict[str, Any] = Body(...), user: dict = Depends(get_current_user)):
        import games as _games
        import games_repo as _gr
        uid = user["user_id"]
        game_id = str(body.get("game_id") or "").strip().lower()
        if game_id not in _games.GAME_REGISTRY:
            raise HTTPException(status_code=422, detail="Invalid game_id")
        difficulty = body.get("difficulty")
        if difficulty is not None:
            difficulty = str(difficulty).strip().lower()
            if difficulty not in _games.DIFFICULTIES:
                raise HTTPException(status_code=422, detail="Invalid difficulty")
        relaxed = bool(body.get("relaxed", False))

        ctx = await _load_context(uid)
        col = next((c for c in ctx["collections"] if c["id"] == cid), None)
        if not col:
            raise HTTPException(status_code=404, detail="Collection not found")
        member_rows = [ci for ci in ctx["c_items"] if ci["collection_id"] == cid]
        members = [ctx["enriched_by_id"][r["entry_id"]] for r in member_rows if r["entry_id"] in ctx["enriched_by_id"]]
        eligible, meta = pv.build_collection_game_words(members, ctx["canonical_by_id"], game_id)
        if not meta["ready"]:
            raise HTTPException(
                status_code=422,
                detail=f"Collection needs at least {meta['min_required']} canonical words with definitions for {game_id} (has {meta['eligible_count']}).",
            )
        try:
            progress_rows = await get_repo().get_all_progress(uid)
        except Exception:
            progress_rows = []
        try:
            session = await get_games_repo().create_session(
                uid,
                game_id,
                difficulty=difficulty,
                relaxed=relaxed,
                raw_words=eligible,
                progress_rows=progress_rows,
            )
            session["collection_id"] = cid
            session["collection_eligibility"] = meta
            return session
        except _gr.GamePersistenceError as exc:
            raise HTTPException(status_code=503, detail=str(exc))
        except RuntimeError:
            raise HTTPException(status_code=429, detail="Rate limit exceeded for games. Please wait a moment.")
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))

    return router
