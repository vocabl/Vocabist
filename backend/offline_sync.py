"""Offline Learning & Cross-Device Synchronisation — domain logic & repository.

Design rules:
  - Server remains authoritative for canonical Word DNA, FSRS-6 scheduling, MASTERED
    status, permissions, XP, and shared resources.
  - Client-supplied `user_id`, FSRS intervals, `stability`, `difficulty`, or `MASTERED`
    flags are strictly ignored/rejected.
  - Operations are deduplicated deterministically by `(user_id, idempotency_key)`.
  - Concurrent personal note edits are preserved in `sync_conflicts` rather than
    silently overwritten (no simplistic blind last-write-wins).
  - Archived/deleted collections cannot be resurrected by stale offline operations.
  - `SupabaseSyncRepository` is default (raises HTTP 503 on DB outage — NO silent
    memory fallback). `InMemorySyncRepository` requires `SYNC_PERSISTENCE_BACKEND=memory`.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Sequence, Tuple

log = logging.getLogger("vocabist.sync")

SYNC_PROTOCOL_VERSION = 1
MAX_PUSH_BATCH = 50
MAX_PULL_LIMIT = 100

ALLOWED_OP_TYPES = frozenset({
    "review_event",
    "game_attempt",
    "personal_vocab_upsert",
    "personal_vocab_delete",
    "collection_upsert",
    "collection_item_add",
    "collection_item_remove",
    "tag_upsert",
    "tag_assign",
    "tag_remove",
    "raman_feedback",
})
ALLOWED_PLATFORMS = frozenset({"ios", "android", "web", "unknown"})
ALLOWED_CONFLICT_RESOLUTIONS = frozenset({"keep_server", "keep_local", "merge"})

# Fields a client is NEVER allowed to assert authoritatively during offline sync.
FORBIDDEN_FSRS_CLIENT_FIELDS = frozenset({
    "next_review_at", "srs_stability", "srs_difficulty", "interval",
    "retrievability", "mastered", "fsrs_state", "xp", "xp_awarded",
})


class SyncPersistenceError(RuntimeError):
    """Raised when the durable sync repository fails or is unavailable."""


def _now_dt() -> datetime:
    return datetime.now(timezone.utc)


def _now_iso() -> str:
    return _now_dt().isoformat()


def _parse_iso(value: Any) -> Optional[datetime]:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        dt = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def new_sync_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:16]}"


def compute_pack_hash(words: Sequence[Dict[str, Any]]) -> str:
    """Deterministic SHA-256 digest of a vocabulary pack's approved payload."""
    canonical = json.dumps(list(words), sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def strip_forbidden_fsrs_fields(payload: Dict[str, Any]) -> Tuple[Dict[str, Any], List[str]]:
    """Strip any client-supplied FSRS/MASTERED/XP claims and report which were ignored."""
    if not isinstance(payload, dict):
        return {}, []
    cleaned: Dict[str, Any] = {}
    ignored: List[str] = []
    for k, v in payload.items():
        lk = str(k).lower()
        if lk in FORBIDDEN_FSRS_CLIENT_FIELDS:
            ignored.append(str(k))
            continue
        if lk == "status" and str(v or "").strip().upper() == "MASTERED":
            ignored.append("status:MASTERED")
            continue
        if lk == "user_id":
            ignored.append("user_id")
            continue
        cleaned[k] = v
    return cleaned, ignored


def sanitize_offline_word(raw: Dict[str, Any]) -> Dict[str, Any]:
    """Extract only approved, read-only Word DNA fields suitable for offline packs."""
    return {
        "id": str(raw.get("id") or ""),
        "headword": str(raw.get("headword") or ""),
        "simple_definition": raw.get("simple_definition") or raw.get("definition"),
        "ipa": raw.get("ipa") or raw.get("pronunciation_ipa"),
        "pronunciation": raw.get("pronunciation"),
        "part_of_speech": raw.get("part_of_speech"),
        "cefr": raw.get("cefr") or raw.get("difficulty"),
        "synonyms": list(raw.get("synonyms") or [])[:12],
        "antonyms": list(raw.get("antonyms") or [])[:12],
        "collocations": list(raw.get("collocations") or [])[:12],
        "example_sentences": list(raw.get("example_sentences") or [])[:6],
        "exam_tags": list(raw.get("exam_tags") or raw.get("exams") or [])[:8],
        "provenance": str(raw.get("provenance") or "vocabist_canonical"),
        "review_status": "approved",
        "audio_url": raw.get("audio_url"),
    }


def is_note_conflict(server_entry: Dict[str, Any], local_payload: Dict[str, Any], base_updated_at: Optional[str]) -> bool:
    """Detect concurrent conflicting edits to a personal vocabulary entry."""
    if not server_entry:
        return False
    srv_dt = _parse_iso(server_entry.get("updated_at"))
    base_dt = _parse_iso(base_updated_at)
    if srv_dt is None or base_dt is None:
        return False
    if srv_dt <= base_dt:
        return False
    for field in ("personal_notes", "personal_meaning", "personal_example", "mnemonic"):
        if field in local_payload and local_payload[field] != server_entry.get(field):
            return True
    return False


MAX_FUTURE_CLOCK_SKEW_SECONDS = 300  # 5 minutes

_FSRS_STATE_NAMES = {
    1: "learning",
    2: "review",
    3: "relearning",
}


def clamp_client_timestamp(raw_ts: Any, now_dt: Optional[datetime] = None) -> Tuple[str, bool]:
    """Validate and clamp a client event timestamp.

    Rejects unparseable timestamps by falling back to server `now_dt` and flagging
    `clamped=True`. Clamps future-skewed timestamps (>5 min ahead of server time)
    to prevent clients from manipulating FSRS intervals by spoofing future clocks.
    """
    ref = now_dt or _now_dt()
    parsed = _parse_iso(raw_ts)
    if parsed is None:
        return ref.isoformat(), True
    if (parsed - ref).total_seconds() > MAX_FUTURE_CLOCK_SKEW_SECONDS:
        return ref.isoformat(), True
    return parsed.isoformat(), False


def reconcile_offline_reviews(
    user_id: str,
    word_id: str,
    events: Sequence[Dict[str, Any]],
    *,
    now_dt: Optional[datetime] = None,
) -> Dict[str, Any]:
    """Deterministically replay offline review events through the authoritative FSRS-6 scheduler.

    Policy:
      - Events are ordered deterministically by `(client_ts ASC, client_seq ASC, idempotency_key ASC)`.
      - Only events with a valid integer `rating` in 1..4 are fed to `Scheduler.review_card`.
      - Each review uses a deterministic `fuzz_key` derived from `(user_id, word_id, client_ts, idempotency_key)`
        so two devices syncing the same set of reviews in any arrival order produce the exact same
        FSRS-6 schedule (`state`, `step`, `stability`, `difficulty`, `due`, `last_review`).
      - Client-supplied intervals, due dates, stability, difficulty, or `MASTERED` status are NEVER used.
    """
    from fsrs_scheduler import Card, Rating, Scheduler

    ref = now_dt or _now_dt()
    sortable: List[Tuple[datetime, int, str, Dict[str, Any]]] = []
    skipped = 0
    for ev in events:
        if not isinstance(ev, dict):
            skipped += 1
            continue
        rating = ev.get("rating")
        if not isinstance(rating, int) or isinstance(rating, bool) or not (1 <= rating <= 4):
            skipped += 1
            continue
        ev_dt = _parse_iso(ev.get("client_ts"))
        if ev_dt is None:
            skipped += 1
            continue
        seq = max(0, int(ev.get("client_seq") or 0))
        idem = str(ev.get("idempotency_key") or ev.get("id") or "")
        sortable.append((ev_dt, seq, idem, ev))

    sortable.sort(key=lambda item: (item[0], item[1], item[2]))
    if not sortable:
        return {
            "policy": "fsrs6_deterministic_event_replay_v1",
            "word_id": word_id,
            "replayed_event_count": 0,
            "skipped_event_count": skipped,
            "scheduled": False,
            "mastered_claimed": False,
            "fsrs_authoritative": True,
        }

    scheduler = Scheduler(enable_fuzzing=True)
    card = Card()
    applied_order: List[str] = []
    for ev_dt, _seq, idem, ev in sortable:
        rating = Rating(int(ev["rating"]))
        fuzz_key = f"{user_id}:{word_id}:{ev_dt.isoformat()}:{idem}"
        card = scheduler.review_card(card, rating, ev_dt, fuzz_key=fuzz_key)
        applied_order.append(idem)

    next_interval_days = scheduler.next_interval_days(card.stability) if card.stability is not None else None
    retrievability = round(scheduler.retrievability(card, ref), 6) if card.last_review is not None else 0.0

    return {
        "policy": "fsrs6_deterministic_event_replay_v1",
        "word_id": word_id,
        "replayed_event_count": len(sortable),
        "skipped_event_count": skipped,
        "scheduled": True,
        "card_state": _FSRS_STATE_NAMES.get(int(card.state), str(card.state)),
        "step": card.step,
        "stability": round(float(card.stability), 6) if card.stability is not None else None,
        "difficulty": round(float(card.difficulty), 6) if card.difficulty is not None else None,
        "due": card.due.isoformat() if card.due is not None else None,
        "last_review": card.last_review.isoformat() if card.last_review is not None else None,
        "next_interval_days": next_interval_days,
        "retrievability": retrievability,
        "event_order": applied_order[-20:],
        "mastered_claimed": False,
        "fsrs_authoritative": True,
    }


# ---------------------------------------------------------------------------
# Repository Interface
# ---------------------------------------------------------------------------


class BaseSyncRepository:
    persistence_mode: str = "supabase"

    async def upsert_device(self, row: Dict[str, Any]) -> Dict[str, Any]: raise NotImplementedError
    async def get_device(self, uid: str, device_id: str) -> Optional[Dict[str, Any]]: raise NotImplementedError
    async def list_devices(self, uid: str) -> List[Dict[str, Any]]: raise NotImplementedError
    async def revoke_device(self, uid: str, device_id: str) -> Optional[Dict[str, Any]]: raise NotImplementedError
    async def touch_device(self, uid: str, device_id: str, cursor: Optional[str] = None) -> None: raise NotImplementedError

    async def find_operation_by_key(self, uid: str, idempotency_key: str) -> Optional[Dict[str, Any]]: raise NotImplementedError
    async def record_operation(self, row: Dict[str, Any]) -> Dict[str, Any]: raise NotImplementedError
    async def list_operations_since(self, uid: str, since_seq: int, limit: int = 100) -> List[Dict[str, Any]]: raise NotImplementedError

    async def find_review_event_by_key(self, uid: str, idempotency_key: str) -> Optional[Dict[str, Any]]: raise NotImplementedError
    async def record_review_event(self, row: Dict[str, Any]) -> Dict[str, Any]: raise NotImplementedError
    async def list_review_events_for_word(self, uid: str, word_id: str) -> List[Dict[str, Any]]: raise NotImplementedError

    async def create_conflict(self, row: Dict[str, Any]) -> Dict[str, Any]: raise NotImplementedError
    async def get_conflict(self, uid: str, conflict_id: str) -> Optional[Dict[str, Any]]: raise NotImplementedError
    async def list_conflicts(self, uid: str, status: Optional[str] = None) -> List[Dict[str, Any]]: raise NotImplementedError
    async def update_conflict(self, uid: str, conflict_id: str, updates: Dict[str, Any]) -> Optional[Dict[str, Any]]: raise NotImplementedError


class InMemorySyncRepository(BaseSyncRepository):
    """Explicit test/dev adapter ONLY — activated by SYNC_PERSISTENCE_BACKEND=memory."""
    persistence_mode = "memory"

    def __init__(self) -> None:
        self.devices: Dict[Tuple[str, str], Dict[str, Any]] = {}
        self.operations: Dict[Tuple[str, str], Dict[str, Any]] = {}
        self.review_events: Dict[Tuple[str, str], Dict[str, Any]] = {}
        self.conflicts: Dict[str, Dict[str, Any]] = {}
        self._seq = 0

    async def upsert_device(self, row: Dict[str, Any]) -> Dict[str, Any]:
        key = (row["user_id"], row["device_id"])
        existing = self.devices.get(key)
        if existing:
            # Never silently un-revoke a revoked device via re-register
            if existing.get("status") == "revoked":
                return dict(existing)
            existing.update({
                "device_name": row.get("device_name", existing["device_name"]),
                "platform": row.get("platform", existing["platform"]),
                "app_version": row.get("app_version", existing.get("app_version")),
                "last_seen_at": _now_iso(),
            })
            return dict(existing)
        self.devices[key] = dict(row)
        return dict(row)

    async def get_device(self, uid: str, device_id: str) -> Optional[Dict[str, Any]]:
        r = self.devices.get((uid, device_id))
        return dict(r) if r else None

    async def list_devices(self, uid: str) -> List[Dict[str, Any]]:
        return [dict(r) for (u, _), r in self.devices.items() if u == uid]

    async def revoke_device(self, uid: str, device_id: str) -> Optional[Dict[str, Any]]:
        r = self.devices.get((uid, device_id))
        if not r:
            return None
        r["status"] = "revoked"
        r["revoked_at"] = _now_iso()
        return dict(r)

    async def touch_device(self, uid: str, device_id: str, cursor: Optional[str] = None) -> None:
        r = self.devices.get((uid, device_id))
        if r:
            r["last_seen_at"] = _now_iso()
            r["last_sync_at"] = _now_iso()
            if cursor is not None:
                r["last_sync_cursor"] = cursor

    async def find_operation_by_key(self, uid: str, idempotency_key: str) -> Optional[Dict[str, Any]]:
        r = self.operations.get((uid, idempotency_key))
        return dict(r) if r else None

    async def record_operation(self, row: Dict[str, Any]) -> Dict[str, Any]:
        key = (row["user_id"], row["idempotency_key"])
        if key in self.operations:
            return dict(self.operations[key])
        self._seq += 1
        rec = {**row, "server_seq": self._seq, "server_ts": row.get("server_ts") or _now_iso()}
        self.operations[key] = rec
        return dict(rec)

    async def list_operations_since(self, uid: str, since_seq: int, limit: int = 100) -> List[Dict[str, Any]]:
        rows = [dict(r) for (u, _), r in self.operations.items() if u == uid and int(r["server_seq"]) > since_seq]
        rows.sort(key=lambda r: int(r["server_seq"]))
        return rows[:limit]

    async def find_review_event_by_key(self, uid: str, idempotency_key: str) -> Optional[Dict[str, Any]]:
        r = self.review_events.get((uid, idempotency_key))
        return dict(r) if r else None

    async def record_review_event(self, row: Dict[str, Any]) -> Dict[str, Any]:
        key = (row["user_id"], row["idempotency_key"])
        if key in self.review_events:
            return dict(self.review_events[key])
        rec = {**row, "server_ts": row.get("server_ts") or _now_iso()}
        self.review_events[key] = rec
        return dict(rec)

    async def list_review_events_for_word(self, uid: str, word_id: str) -> List[Dict[str, Any]]:
        rows = [dict(r) for (u, _), r in self.review_events.items() if u == uid and r.get("word_id") == word_id]
        rows.sort(key=lambda r: str(r.get("client_ts") or ""))
        return rows

    async def create_conflict(self, row: Dict[str, Any]) -> Dict[str, Any]:
        self.conflicts[row["id"]] = dict(row)
        return dict(row)

    async def get_conflict(self, uid: str, conflict_id: str) -> Optional[Dict[str, Any]]:
        r = self.conflicts.get(conflict_id)
        return dict(r) if r and r["user_id"] == uid else None

    async def list_conflicts(self, uid: str, status: Optional[str] = None) -> List[Dict[str, Any]]:
        rows = [dict(r) for r in self.conflicts.values() if r["user_id"] == uid and (status is None or r.get("status") == status)]
        rows.sort(key=lambda r: str(r.get("created_at") or ""), reverse=True)
        return rows

    async def update_conflict(self, uid: str, conflict_id: str, updates: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        r = self.conflicts.get(conflict_id)
        if not r or r["user_id"] != uid:
            return None
        r.update(updates)
        return dict(r)


class SupabaseSyncRepository(BaseSyncRepository):
    """Durable Supabase/PostgreSQL repository targeting proposed Migration 040."""
    persistence_mode = "supabase"

    def __init__(self, get_client) -> None:
        self._get_client = get_client

    async def _sb(self):
        try:
            return await self._get_client()
        except Exception as exc:
            log.error("sync_client_unavailable: %s", type(exc).__name__)
            raise SyncPersistenceError("Synchronisation storage is unavailable.") from exc

    async def _exec(self, label: str, op):
        try:
            res = await op()
            return getattr(res, "data", None)
        except SyncPersistenceError:
            raise
        except Exception as exc:
            log.error("sync_%s_failed: %s", label, type(exc).__name__)
            raise SyncPersistenceError(f"Synchronisation operation failed ({label}).") from exc

    async def upsert_device(self, row: Dict[str, Any]) -> Dict[str, Any]:
        existing = await self.get_device(row["user_id"], row["device_id"])
        sb = await self._sb()
        if existing:
            if existing.get("status") == "revoked":
                return existing
            updates = {
                "device_name": row.get("device_name", existing["device_name"]),
                "platform": row.get("platform", existing["platform"]),
                "app_version": row.get("app_version", existing.get("app_version")),
                "last_seen_at": _now_iso(),
            }
            data = await self._exec("update_device", lambda: sb.table("user_devices").update(updates).eq("user_id", row["user_id"]).eq("device_id", row["device_id"]).execute())
            return data[0] if data else existing
        data = await self._exec("insert_device", lambda: sb.table("user_devices").insert(row).execute())
        return data[0] if data else dict(row)

    async def get_device(self, uid: str, device_id: str) -> Optional[Dict[str, Any]]:
        sb = await self._sb()
        data = await self._exec("get_device", lambda: sb.table("user_devices").select("*").eq("user_id", uid).eq("device_id", device_id).limit(1).execute())
        return data[0] if data else None

    async def list_devices(self, uid: str) -> List[Dict[str, Any]]:
        sb = await self._sb()
        data = await self._exec("list_devices", lambda: sb.table("user_devices").select("*").eq("user_id", uid).order("last_seen_at", desc=True).limit(50).execute())
        return list(data or [])

    async def revoke_device(self, uid: str, device_id: str) -> Optional[Dict[str, Any]]:
        sb = await self._sb()
        data = await self._exec("revoke_device", lambda: sb.table("user_devices").update({"status": "revoked", "revoked_at": _now_iso()}).eq("user_id", uid).eq("device_id", device_id).execute())
        return data[0] if data else None

    async def touch_device(self, uid: str, device_id: str, cursor: Optional[str] = None) -> None:
        sb = await self._sb()
        updates: Dict[str, Any] = {"last_seen_at": _now_iso(), "last_sync_at": _now_iso()}
        if cursor is not None:
            updates["last_sync_cursor"] = cursor
        await self._exec("touch_device", lambda: sb.table("user_devices").update(updates).eq("user_id", uid).eq("device_id", device_id).execute())

    async def find_operation_by_key(self, uid: str, idempotency_key: str) -> Optional[Dict[str, Any]]:
        sb = await self._sb()
        data = await self._exec("find_op", lambda: sb.table("sync_operations").select("*").eq("user_id", uid).eq("idempotency_key", idempotency_key).limit(1).execute())
        return data[0] if data else None

    async def record_operation(self, row: Dict[str, Any]) -> Dict[str, Any]:
        sb = await self._sb()
        data = await self._exec("record_op", lambda: sb.table("sync_operations").insert(row).execute())
        return data[0] if data else dict(row)

    async def list_operations_since(self, uid: str, since_seq: int, limit: int = 100) -> List[Dict[str, Any]]:
        sb = await self._sb()
        data = await self._exec("list_ops", lambda: sb.table("sync_operations").select("*").eq("user_id", uid).gt("server_seq", since_seq).order("server_seq", desc=False).limit(limit).execute())
        return list(data or [])

    async def find_review_event_by_key(self, uid: str, idempotency_key: str) -> Optional[Dict[str, Any]]:
        sb = await self._sb()
        data = await self._exec("find_rev_ev", lambda: sb.table("offline_review_events").select("*").eq("user_id", uid).eq("idempotency_key", idempotency_key).limit(1).execute())
        return data[0] if data else None

    async def record_review_event(self, row: Dict[str, Any]) -> Dict[str, Any]:
        sb = await self._sb()
        data = await self._exec("record_rev_ev", lambda: sb.table("offline_review_events").insert(row).execute())
        return data[0] if data else dict(row)

    async def list_review_events_for_word(self, uid: str, word_id: str) -> List[Dict[str, Any]]:
        sb = await self._sb()
        data = await self._exec("list_rev_ev", lambda: sb.table("offline_review_events").select("*").eq("user_id", uid).eq("word_id", word_id).order("client_ts", desc=False).limit(200).execute())
        return list(data or [])

    async def create_conflict(self, row: Dict[str, Any]) -> Dict[str, Any]:
        sb = await self._sb()
        data = await self._exec("create_conflict", lambda: sb.table("sync_conflicts").insert(row).execute())
        return data[0] if data else dict(row)

    async def get_conflict(self, uid: str, conflict_id: str) -> Optional[Dict[str, Any]]:
        sb = await self._sb()
        data = await self._exec("get_conflict", lambda: sb.table("sync_conflicts").select("*").eq("user_id", uid).eq("id", conflict_id).limit(1).execute())
        return data[0] if data else None

    async def list_conflicts(self, uid: str, status: Optional[str] = None) -> List[Dict[str, Any]]:
        sb = await self._sb()
        def _q():
            q = sb.table("sync_conflicts").select("*").eq("user_id", uid)
            if status is not None:
                q = q.eq("status", status)
            return q.order("created_at", desc=True).limit(100).execute()
        data = await self._exec("list_conflicts", _q)
        return list(data or [])

    async def update_conflict(self, uid: str, conflict_id: str, updates: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        sb = await self._sb()
        data = await self._exec("update_conflict", lambda: sb.table("sync_conflicts").update(updates).eq("user_id", uid).eq("id", conflict_id).execute())
        return data[0] if data else None


def resolve_sync_repository(repo: Any) -> BaseSyncRepository:
    mode = os.environ.get("SYNC_PERSISTENCE_BACKEND", "").strip().lower()
    if mode == "memory":
        return InMemorySyncRepository()
    client_fn = getattr(repo, "_client", None)
    if callable(client_fn):
        return SupabaseSyncRepository(client_fn)
    raise SyncPersistenceError("Synchronisation storage is not configured.")
