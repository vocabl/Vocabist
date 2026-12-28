"""FastAPI router for Offline Learning & Cross-Device Synchronisation (`/api/sync/*`)."""
from __future__ import annotations

import logging
from typing import Any, Callable, Dict, List, Optional

from fastapi import APIRouter, Body, Depends, HTTPException, Query

import offline_sync as osync
import personal_vocab as pv

log = logging.getLogger("vocabist.sync.api")


def build_offline_sync_router(
    *,
    get_current_user: Callable,
    get_repo: Callable,
    get_sync_repo: Callable,
    get_pv_repo: Callable,
    get_games_repo: Callable,
) -> APIRouter:
    router = APIRouter(prefix="/sync", tags=["offline-sync"])

    async def _require_active_device(uid: str, device_id: str) -> Dict[str, Any]:
        srepo = get_sync_repo()
        try:
            dev = await srepo.get_device(uid, device_id)
        except osync.SyncPersistenceError as exc:
            raise HTTPException(status_code=503, detail=str(exc))
        if dev and dev.get("status") == "revoked":
            raise HTTPException(status_code=403, detail="This device has been revoked. Sign in again to re-register a new device.")
        if not dev:
            now = osync._now_iso()
            try:
                dev = await srepo.upsert_device({
                    "id": osync.new_sync_id("ud"),
                    "user_id": uid,
                    "device_id": device_id,
                    "device_name": "Vocabist Device",
                    "platform": "unknown",
                    "app_version": None,
                    "status": "active",
                    "last_seen_at": now,
                    "last_sync_at": None,
                    "last_sync_cursor": None,
                    "revoked_at": None,
                    "created_at": now,
                })
            except osync.SyncPersistenceError as exc:
                raise HTTPException(status_code=503, detail=str(exc))
        return dev

    # --- Devices ---
    @router.post("/devices/register")
    async def sync_register_device(body: Dict[str, Any] = Body(...), user: dict = Depends(get_current_user)):
        device_id = str(body.get("device_id") or "").strip()
        if len(device_id) < 8 or len(device_id) > 128:
            raise HTTPException(status_code=422, detail="device_id must be 8-128 characters")
        platform = str(body.get("platform") or "unknown").strip().lower()
        if platform not in osync.ALLOWED_PLATFORMS:
            platform = "unknown"
        name = str(body.get("device_name") or "Vocabist Device").strip()[:80] or "Vocabist Device"
        app_ver = str(body.get("app_version") or "").strip()[:32] or None
        now = osync._now_iso()
        try:
            dev = await get_sync_repo().upsert_device({
                "id": osync.new_sync_id("ud"),
                "user_id": user["user_id"],
                "device_id": device_id,
                "device_name": name,
                "platform": platform,
                "app_version": app_ver,
                "status": "active",
                "last_seen_at": now,
                "last_sync_at": None,
                "last_sync_cursor": None,
                "revoked_at": None,
                "created_at": now,
            })
        except osync.SyncPersistenceError as exc:
            raise HTTPException(status_code=503, detail=str(exc))
        if dev.get("status") == "revoked":
            raise HTTPException(status_code=403, detail="Device is revoked and cannot be re-enabled automatically.")
        return {
            "protocol_version": osync.SYNC_PROTOCOL_VERSION,
            "device": {k: v for k, v in dev.items() if k != "user_id"},
        }

    @router.get("/devices")
    async def sync_list_devices(user: dict = Depends(get_current_user)):
        try:
            devs = await get_sync_repo().list_devices(user["user_id"])
        except osync.SyncPersistenceError as exc:
            raise HTTPException(status_code=503, detail=str(exc))
        return {"devices": [{k: v for k, v in d.items() if k != "user_id"} for d in devs]}

    @router.delete("/devices/{device_id}")
    async def sync_revoke_device(device_id: str, user: dict = Depends(get_current_user)):
        try:
            revoked = await get_sync_repo().revoke_device(user["user_id"], device_id)
        except osync.SyncPersistenceError as exc:
            raise HTTPException(status_code=503, detail=str(exc))
        if not revoked:
            raise HTTPException(status_code=404, detail="Device not found")
        return {"revoked": True, "device_id": device_id}

    # --- Downloadable Offline Vocabulary Packs ---
    @router.get("/packs")
    async def sync_list_packs(user: dict = Depends(get_current_user)):
        uid = user["user_id"]
        repo = get_repo()
        try:
            published = await repo.find_published_words()
        except Exception:
            published = []
        packs: List[Dict[str, Any]] = []
        if published:
            sanitized = [osync.sanitize_offline_word(w) for w in published if w.get("id") and w.get("headword")]
            packs.append({
                "pack_id": "core_canonical",
                "name": "Core Vocabulary Pack",
                "kind": "curated",
                "word_count": len(sanitized),
                "version": 1,
                "size_bytes": len(str(sanitized).encode("utf-8")),
                "integrity_hash": osync.compute_pack_hash(sanitized),
                "review_status": "approved",
            })
        try:
            cols = await get_pv_repo().list_collections(uid)
            for c in cols:
                if c.get("is_archived"):
                    continue
                items = await get_pv_repo().list_collection_items(uid, c["id"])
                packs.append({
                    "pack_id": f"collection:{c['id']}",
                    "name": c["name"],
                    "kind": "personal_collection",
                    "word_count": len(items),
                    "version": 1,
                    "size_bytes": max(256, len(items) * 320),
                    "integrity_hash": None,
                    "review_status": "personal",
                    "updated_at": c.get("updated_at"),
                })
        except pv.PersonalVocabPersistenceError:
            pass
        return {"protocol_version": osync.SYNC_PROTOCOL_VERSION, "packs": packs}

    @router.get("/packs/{pack_id}")
    async def sync_download_pack(pack_id: str, user: dict = Depends(get_current_user)):
        uid = user["user_id"]
        repo = get_repo()
        try:
            published = await repo.find_published_words()
        except Exception:
            published = []
        by_id = {str(w.get("id")): w for w in published if w.get("id")}

        if pack_id == "core_canonical":
            words = [osync.sanitize_offline_word(w) for w in published if w.get("id") and w.get("headword")]
            return {
                "pack_id": pack_id,
                "name": "Core Vocabulary Pack",
                "kind": "curated",
                "version": 1,
                "word_count": len(words),
                "integrity_hash": osync.compute_pack_hash(words),
                "downloaded_at": osync._now_iso(),
                "words": words,
            }

        if pack_id.startswith("collection:"):
            cid = pack_id.split(":", 1)[1]
            pv_repo = get_pv_repo()
            try:
                col = await pv_repo.get_collection(uid, cid)
                if not col or col.get("is_archived"):
                    raise HTTPException(status_code=404, detail="Collection pack not found")
                items = await pv_repo.list_collection_items(uid, cid)
                entries = await pv_repo.list_entries(uid)
            except pv.PersonalVocabPersistenceError as exc:
                raise HTTPException(status_code=503, detail=str(exc))
            e_map = {e["id"]: e for e in entries}
            words = []
            for it in items:
                e = e_map.get(it["entry_id"])
                if not e:
                    continue
                canon = by_id.get(str(e.get("word_id") or ""))
                base = osync.sanitize_offline_word(canon) if canon else {
                    "id": e["id"],
                    "headword": e["headword"],
                    "simple_definition": e.get("personal_meaning"),
                    "provenance": "personal_private",
                    "review_status": "personal",
                }
                base["personal_entry_id"] = e["id"]
                base["personal_notes"] = e.get("personal_notes")
                base["personal_meaning"] = e.get("personal_meaning")
                base["personal_example"] = e.get("personal_example")
                base["mnemonic"] = e.get("mnemonic")
                words.append(base)
            return {
                "pack_id": pack_id,
                "name": col["name"],
                "kind": "personal_collection",
                "version": 1,
                "word_count": len(words),
                "integrity_hash": osync.compute_pack_hash(words),
                "downloaded_at": osync._now_iso(),
                "words": words,
            }

        raise HTTPException(status_code=404, detail="Pack not found")

    # --- Push Local Operations (bounded, idempotent, conflict-preserving) ---
    @router.post("/push")
    async def sync_push(body: Dict[str, Any] = Body(...), user: dict = Depends(get_current_user)):
        uid = user["user_id"]
        device_id = str(body.get("device_id") or "").strip()
        if len(device_id) < 8 or len(device_id) > 128:
            raise HTTPException(status_code=422, detail="device_id must be 8-128 characters")
        await _require_active_device(uid, device_id)

        ops = body.get("operations")
        if not isinstance(ops, list):
            raise HTTPException(status_code=422, detail="operations must be a list")
        if len(ops) > osync.MAX_PUSH_BATCH:
            raise HTTPException(status_code=422, detail=f"Batch exceeds max size of {osync.MAX_PUSH_BATCH}")

        srepo = get_sync_repo()
        pv_repo = get_pv_repo()
        acks: List[Dict[str, Any]] = []
        conflicts_out: List[Dict[str, Any]] = []

        for op in ops:
            if not isinstance(op, dict):
                acks.append({"operation_id": None, "status": "rejected", "error": "invalid_operation_shape"})
                continue
            op_id = str(op.get("operation_id") or "").strip()
            idem_key = str(op.get("idempotency_key") or "").strip()
            op_type = str(op.get("op_type") or "").strip().lower()
            raw_payload = op.get("payload") if isinstance(op.get("payload"), dict) else {}
            clean_payload, ignored_fields = osync.strip_forbidden_fsrs_fields(raw_payload)

            if not op_id or len(idem_key) < 8 or len(idem_key) > 160 or op_type not in osync.ALLOWED_OP_TYPES:
                acks.append({"operation_id": op_id or None, "status": "rejected", "error": "invalid_operation_fields"})
                continue

            try:
                existing = await srepo.find_operation_by_key(uid, idem_key)
                if existing:
                    ex_ack = existing.get("ack_payload") if isinstance(existing.get("ack_payload"), dict) else {}
                    dup_ack: Dict[str, Any] = {
                        "operation_id": op_id,
                        "idempotency_key": idem_key,
                        "status": "duplicate",
                        "server_seq": existing.get("server_seq"),
                        "ignored_fields": ignored_fields,
                        "fsrs_authoritative": True,
                    }
                    if "fsrs_reconciliation" in ex_ack:
                        dup_ack["fsrs_reconciliation"] = ex_ack["fsrs_reconciliation"]
                    acks.append(dup_ack)
                    continue

                ack_status = "applied"
                ack_detail: Dict[str, Any] = {"ignored_fields": ignored_fields, "fsrs_authoritative": True}
                entity_id = str(op.get("entity_id") or "") or None

                if op_type == "review_event":
                    wid = str(clean_payload.get("word_id") or "").strip()
                    raw_rating = clean_payload.get("rating")
                    raw_resp_ms = clean_payload.get("response_ms")
                    raw_seq = clean_payload.get("client_seq")
                    if not wid:
                        ack_status = "rejected"
                        ack_detail["error"] = "missing_word_id"
                    elif raw_rating is not None and (isinstance(raw_rating, bool) or not isinstance(raw_rating, int) or not (1 <= raw_rating <= 4)):
                        ack_status = "rejected"
                        ack_detail["error"] = "invalid_rating"
                    else:
                        numeric_ok = True
                        safe_resp_ms = 0
                        safe_seq = 0
                        try:
                            if raw_resp_ms is not None:
                                if isinstance(raw_resp_ms, bool):
                                    raise ValueError("bool")
                                safe_resp_ms = int(raw_resp_ms)
                                if safe_resp_ms < 0:
                                    raise ValueError("negative")
                            if raw_seq is not None:
                                if isinstance(raw_seq, bool):
                                    raise ValueError("bool")
                                safe_seq = int(raw_seq)
                                if safe_seq < 0:
                                    raise ValueError("negative")
                        except (TypeError, ValueError):
                            numeric_ok = False
                        if not numeric_ok:
                            ack_status = "rejected"
                            ack_detail["error"] = "invalid_numeric_field"
                        else:
                            rev_existing = await srepo.find_review_event_by_key(uid, idem_key)
                            if rev_existing:
                                ack_status = "duplicate"
                                ledger = await srepo.list_review_events_for_word(uid, wid)
                                ack_detail["fsrs_reconciliation"] = osync.reconcile_offline_reviews(uid, wid, ledger)
                            else:
                                raw_ts = clean_payload.get("client_ts") or op.get("client_ts")
                                client_ts, clock_clamped = osync.clamp_client_timestamp(raw_ts)
                                prior = await srepo.list_review_events_for_word(uid, wid)
                                out_of_order = bool(prior and str(client_ts) < str(prior[-1].get("client_ts") or ""))
                                safe_rating = int(raw_rating) if raw_rating is not None else None
                                event_type = str(clean_payload.get("event_type") or "review")
                                if event_type not in ("review", "practice_answer", "mistake"):
                                    event_type = "review"
                                ev_rec = await srepo.record_review_event({
                                    "id": osync.new_sync_id("ore"),
                                    "user_id": uid,
                                    "word_id": wid,
                                    "device_id": device_id,
                                    "session_id": str(clean_payload.get("session_id") or "")[:80] or None,
                                    "event_type": event_type,
                                    "rating": safe_rating,
                                    "correct": clean_payload.get("correct") if isinstance(clean_payload.get("correct"), bool) else None,
                                    "response_ms": safe_resp_ms,
                                    "client_seq": safe_seq,
                                    "client_ts": client_ts,
                                    "idempotency_key": idem_key,
                                    "reconciliation_status": "deferred_out_of_order" if out_of_order else "accepted",
                                })
                                ledger = await srepo.list_review_events_for_word(uid, wid)
                                if not any(r.get("idempotency_key") == idem_key for r in ledger):
                                    ledger = [*ledger, ev_rec]
                                reconciliation = osync.reconcile_offline_reviews(uid, wid, ledger)
                                entity_id = wid
                                ack_detail["reconciliation_status"] = "deferred_out_of_order" if out_of_order else "accepted"
                                ack_detail["clock_skew_clamped"] = clock_clamped
                                ack_detail["out_of_order_replayed"] = out_of_order
                                ack_detail["fsrs_reconciliation"] = reconciliation
                                ack_detail["xp_status"] = "deferred_owner_rpc_pending"

                elif op_type == "game_attempt":
                    # Never trust client-submitted scores or XP; record idempotent evidence.
                    ack_detail["score_authoritative"] = "server_only"
                    ack_detail["xp_awarded"] = 0
                    ack_detail["xp_status"] = "deferred_owner_rpc_pending"
                    ack_detail["fsrs_mastery_modified"] = False

                elif op_type == "personal_vocab_upsert":
                    hw = str(clean_payload.get("headword") or "").strip()[:120]
                    if not hw:
                        ack_status = "rejected"
                        ack_detail["error"] = "missing_headword"
                    else:
                        norm = pv.normalize_key(hw)
                        cur = await pv_repo.find_entry_by_norm(uid, norm)
                        if cur and osync.is_note_conflict(cur, clean_payload, op.get("base_updated_at")):
                            conflict = await srepo.create_conflict({
                                "id": osync.new_sync_id("sc"),
                                "user_id": uid,
                                "entity_type": "personal_vocab_entry",
                                "entity_id": cur["id"],
                                "operation_id": op_id,
                                "device_id": device_id,
                                "reason": "concurrent_personal_note_edit",
                                "local_payload": clean_payload,
                                "server_payload": {k: cur.get(k) for k in ("id", "headword", "personal_meaning", "personal_notes", "personal_example", "mnemonic", "updated_at")},
                                "status": "open",
                                "created_at": osync._now_iso(),
                                "resolved_at": None,
                            })
                            ack_status = "conflict"
                            ack_detail["conflict_id"] = conflict["id"]
                            conflicts_out.append({k: v for k, v in conflict.items() if k != "user_id"})
                        elif cur:
                            updates: Dict[str, Any] = {"updated_at": osync._now_iso()}
                            for f in ("personal_meaning", "personal_notes", "personal_example", "mnemonic"):
                                if f in clean_payload:
                                    updates[f] = pv._clean_text(clean_payload.get(f), 2000 if f == "personal_notes" else 1000)
                            if "is_favourite" in clean_payload:
                                updates["is_favourite"] = bool(clean_payload["is_favourite"])
                            await pv_repo.update_entry(uid, cur["id"], updates)
                            entity_id = cur["id"]
                        else:
                            now = osync._now_iso()
                            created = await pv_repo.create_entry({
                                "id": pv.new_id("pve"),
                                "user_id": uid,
                                "word_id": None,
                                "headword": hw,
                                "normalized_key": norm,
                                "source": "manual",
                                "personal_meaning": pv._clean_text(clean_payload.get("personal_meaning"), 1000),
                                "personal_notes": pv._clean_text(clean_payload.get("personal_notes"), 2000),
                                "personal_example": pv._clean_text(clean_payload.get("personal_example"), 1000),
                                "mnemonic": pv._clean_text(clean_payload.get("mnemonic"), 500),
                                "is_favourite": bool(clean_payload.get("is_favourite", False)),
                                "is_archived": False,
                                "last_accessed_at": None,
                                "created_at": now,
                                "updated_at": now,
                            })
                            entity_id = created["id"]

                elif op_type == "collection_upsert":
                    cid = str(clean_payload.get("id") or entity_id or "").strip()
                    if cid:
                        cur_col = await pv_repo.get_collection(uid, cid)
                        if cur_col and cur_col.get("is_archived"):
                            # Never resurrect archived collections via stale offline op
                            ack_status = "conflict"
                            ack_detail["error"] = "collection_archived"
                        elif cur_col:
                            updates = {"updated_at": osync._now_iso()}
                            if "name" in clean_payload and str(clean_payload["name"]).strip():
                                updates["name"] = str(clean_payload["name"]).strip()[:80]
                            if "description" in clean_payload:
                                updates["description"] = str(clean_payload["description"] or "")[:500]
                            await pv_repo.update_collection(uid, cid, updates)
                            entity_id = cid
                        else:
                            ack_status = "conflict"
                            ack_detail["error"] = "collection_deleted_or_missing"

                rec = await srepo.record_operation({
                    "id": osync.new_sync_id("sop"),
                    "user_id": uid,
                    "device_id": device_id,
                    "operation_id": op_id,
                    "idempotency_key": idem_key,
                    "op_type": op_type,
                    "entity_id": entity_id,
                    "payload_version": max(1, int(op.get("payload_version") or 1)),
                    "status": ack_status,
                    "client_ts": op.get("client_ts"),
                    "ack_payload": ack_detail,
                })
                acks.append({
                    "operation_id": op_id,
                    "idempotency_key": idem_key,
                    "status": ack_status,
                    "entity_id": entity_id,
                    "server_seq": rec.get("server_seq"),
                    **ack_detail,
                })
            except (osync.SyncPersistenceError, pv.PersonalVocabPersistenceError) as exc:
                raise HTTPException(status_code=503, detail=str(exc))

        await srepo.touch_device(uid, device_id)
        return {
            "protocol_version": osync.SYNC_PROTOCOL_VERSION,
            "acks": acks,
            "conflicts": conflicts_out,
            "server_time": osync._now_iso(),
            "fsrs_authoritative": True,
        }

    # --- Incremental Cursor Pull ---
    @router.get("/pull")
    async def sync_pull(
        device_id: str = Query(..., min_length=8, max_length=128),
        cursor: int = Query(0, ge=0),
        limit: int = Query(50, ge=1, le=osync.MAX_PULL_LIMIT),
        user: dict = Depends(get_current_user),
    ):
        uid = user["user_id"]
        await _require_active_device(uid, device_id)
        srepo = get_sync_repo()
        try:
            ops = await srepo.list_operations_since(uid, cursor, limit=limit)
            open_conflicts = await srepo.list_conflicts(uid, status="open")
        except osync.SyncPersistenceError as exc:
            raise HTTPException(status_code=503, detail=str(exc))
        next_cursor = max((int(o.get("server_seq") or 0) for o in ops), default=cursor)
        await srepo.touch_device(uid, device_id, cursor=str(next_cursor))
        return {
            "protocol_version": osync.SYNC_PROTOCOL_VERSION,
            "cursor": cursor,
            "next_cursor": next_cursor,
            "has_more": len(ops) == limit,
            "operations": [{k: v for k, v in o.items() if k != "user_id"} for o in ops],
            "open_conflicts_count": len(open_conflicts),
            "server_time": osync._now_iso(),
            "fsrs_authoritative": True,
        }

    # --- Conflicts ---
    @router.get("/conflicts")
    async def sync_list_conflicts(status: Optional[str] = "open", user: dict = Depends(get_current_user)):
        try:
            rows = await get_sync_repo().list_conflicts(user["user_id"], status=status)
        except osync.SyncPersistenceError as exc:
            raise HTTPException(status_code=503, detail=str(exc))
        return {"total": len(rows), "conflicts": [{k: v for k, v in r.items() if k != "user_id"} for r in rows]}

    @router.post("/conflicts/{conflict_id}/resolve")
    async def sync_resolve_conflict(conflict_id: str, body: Dict[str, Any] = Body(...), user: dict = Depends(get_current_user)):
        uid = user["user_id"]
        resolution = str(body.get("resolution") or "").strip().lower()
        if resolution not in osync.ALLOWED_CONFLICT_RESOLUTIONS:
            raise HTTPException(status_code=422, detail="resolution must be keep_server, keep_local, or merge")
        srepo = get_sync_repo()
        pv_repo = get_pv_repo()
        try:
            conflict = await srepo.get_conflict(uid, conflict_id)
            if not conflict:
                raise HTTPException(status_code=404, detail="Conflict not found")
            if conflict.get("entity_type") == "personal_vocab_entry" and resolution in ("keep_local", "merge"):
                lp = conflict.get("local_payload") or {}
                sp = conflict.get("server_payload") or {}
                updates: Dict[str, Any] = {"updated_at": osync._now_iso()}
                if resolution == "keep_local":
                    for f in ("personal_meaning", "personal_notes", "personal_example", "mnemonic"):
                        if f in lp:
                            updates[f] = pv._clean_text(lp.get(f), 2000 if f == "personal_notes" else 1000)
                else:
                    s_note = str(sp.get("personal_notes") or "").strip()
                    l_note = str(lp.get("personal_notes") or "").strip()
                    if l_note and l_note != s_note:
                        merged = f"{s_note}\n---\n{l_note}" if s_note else l_note
                        updates["personal_notes"] = pv._clean_text(merged, 2000)
                await pv_repo.update_entry(uid, conflict["entity_id"], updates)
            status_map = {"keep_server": "resolved_server", "keep_local": "resolved_local", "merge": "resolved_merged"}
            updated = await srepo.update_conflict(uid, conflict_id, {
                "status": status_map[resolution],
                "resolved_at": osync._now_iso(),
            })
        except (osync.SyncPersistenceError, pv.PersonalVocabPersistenceError) as exc:
            raise HTTPException(status_code=503, detail=str(exc))
        return {"conflict": {k: v for k, v in (updated or {}).items() if k != "user_id"}}

    @router.get("/status")
    async def sync_status(user: dict = Depends(get_current_user)):
        uid = user["user_id"]
        srepo = get_sync_repo()
        try:
            devs = await srepo.list_devices(uid)
            conflicts = await srepo.list_conflicts(uid, status="open")
        except osync.SyncPersistenceError as exc:
            raise HTTPException(status_code=503, detail=str(exc))
        return {
            "protocol_version": osync.SYNC_PROTOCOL_VERSION,
            "persistence_mode": srepo.persistence_mode,
            "active_devices": sum(1 for d in devs if d.get("status") == "active"),
            "revoked_devices": sum(1 for d in devs if d.get("status") == "revoked"),
            "open_conflicts": len(conflicts),
            "fsrs_authoritative": True,
            "xp_status": "deferred_owner_rpc_pending",
        }

    return router
