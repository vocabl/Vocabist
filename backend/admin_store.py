"""Admin 2.0 storage: the append-only admin action log and step-up grants (proposed migration 045).

Two implementations with one interface:

* ``SupabaseAdminStore``: PostgreSQL tables ``admin_action_log`` and ``admin_step_up_grants`` through the
  service-role client the API already uses. Until migration 045 is applied, every call raises
  ``AdminStoreUnavailable`` (HTTP 503 for actions that need it; see ``audit()`` for the fallback rules).
* ``MemoryAdminStore``: the same behaviour in process memory, for the test suite and local development with a
  non-PostgreSQL repository. It is never chosen for a SupabaseRepository.

Audit failure behaviour (D-10, blueprint section 8.2):
* ``required=True`` (sensitive actions: entitlements, step-up, support actions, flags, announcements, role
  snapshots): the audit row is written *before* the action, with result ``requested``. If that write fails the
  action is refused with 503, so a sensitive action never happens unaudited. The outcome row follows.
* ``required=False`` (existing content and AI operations that already have their own audit stores): the row is
  written after the action; if the store is unavailable the same facts go to the ``vocabist.admin`` log, so
  existing production behaviour keeps working before migration 045 is applied.
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
import threading
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

log = logging.getLogger("vocabist.admin")

ACTION_RE = re.compile(r"^[a-z][a-z0-9_.]{2,59}$")
RESULTS = ("requested", "succeeded", "refused", "failed", "observed")
SOURCES = ("api", "environment", "system")
MAX_JSON = 8192
_SECRET_KEYS = re.compile(r"(?i)(password|token|secret|hash|authorization|cookie|api[_-]?key|id_token|nonce)")


class AdminStoreUnavailable(Exception):
    def __init__(self, reason: str = "unavailable"):
        super().__init__(reason)
        self.reason = reason


class RoleConflict(Exception):
    """The in-app role assignment changed meanwhile (expected_version did not match)."""

    def __init__(self, version: int):
        super().__init__(f"version {version}")
        self.version = version


def _now() -> datetime:
    return datetime.now(timezone.utc)


def scrub(value: Any, depth: int = 0) -> Any:
    """Remove secret-looking keys and cap the size, so no credential or token can reach the audit log."""
    if depth > 6:
        return "…"
    if isinstance(value, dict):
        return {str(k)[:80]: ("[redacted]" if _SECRET_KEYS.search(str(k)) else scrub(v, depth + 1))
                for k, v in list(value.items())[:100]}
    if isinstance(value, (list, tuple)):
        return [scrub(v, depth + 1) for v in list(value)[:100]]
    if isinstance(value, str):
        return value[:1000]
    if isinstance(value, (int, float, bool)) or value is None:
        return value
    return str(value)[:200]


def _capped(value: Any) -> Any:
    if value is None:
        return None
    clean = scrub(value)
    text = json.dumps(clean, default=str, sort_keys=True)
    return clean if len(text) <= MAX_JSON else {"truncated": True, "size": len(text)}


def content_hash(row: Dict[str, Any]) -> str:
    """SHA-256 over the row's content fields: a later change of a stored row is detectable by recomputing it."""
    keys = ("at", "actor_user_id", "actor_roles", "action", "subject_type", "subject_id", "result", "reason",
            "source", "before", "after", "details", "request_id", "role_map_version")
    canon = json.dumps({k: row.get(k) for k in keys}, default=str, sort_keys=True, separators=(",", ":"))
    return "ah1:" + hashlib.sha256(canon.encode("utf-8")).hexdigest()


def build_row(*, actor_user_id: str, actor_roles: List[str], action: str, subject_type: str,
              subject_id: Optional[str], result: str, reason: Optional[str] = None, source: str = "api",
              before: Any = None, after: Any = None, details: Any = None, request_id: Optional[str] = None,
              role_map_version: Optional[str] = None) -> Dict[str, Any]:
    if not ACTION_RE.match(action or ""):
        raise ValueError(f"invalid audit action {action!r}")
    if result not in RESULTS:
        raise ValueError(f"invalid audit result {result!r}")
    if source not in SOURCES:
        raise ValueError(f"invalid audit source {source!r}")
    row = {
        "at": _now().isoformat(),
        "actor_user_id": str(actor_user_id or "unknown")[:128],
        "actor_roles": sorted({str(r)[:40] for r in (actor_roles or [])})[:16],
        "action": action,
        "subject_type": str(subject_type or "none")[:40],
        "subject_id": None if subject_id is None else str(subject_id)[:200],
        "result": result,
        "reason": None if not reason else str(reason)[:500],
        "source": source,
        "before": _capped(before),
        "after": _capped(after),
        "details": _capped(details) or {},
        "request_id": (request_id or uuid.uuid4().hex)[:64],
        "role_map_version": (role_map_version or "")[:64] or None,
    }
    row["content_hash"] = content_hash(row)
    return row


class MemoryAdminStore:
    """Process-memory store with the same semantics as the PostgreSQL tables (tests and local development)."""

    kind = "memory"

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.audit_rows: List[Dict[str, Any]] = []
        self.grants: Dict[str, Dict[str, Any]] = {}
        self.fail_writes = False          # tests: simulate an unavailable store
        self.role_rows: Dict[str, Dict[str, Any]] = {}
        self.fail_role_reads = False      # tests: simulate an unreadable role store

    async def insert_audit(self, row: Dict[str, Any]) -> Dict[str, Any]:
        if self.fail_writes:
            raise AdminStoreUnavailable("simulated")
        with self._lock:
            stored = {**row, "id": len(self.audit_rows) + 1}
            self.audit_rows.append(stored)
            return dict(stored)

    async def list_audit(self, *, sources: Optional[List[str]] = None, actor: Optional[str] = None,
                         action: Optional[str] = None, subject_type: Optional[str] = None,
                         subject_id: Optional[str] = None, since: Optional[str] = None, until: Optional[str] = None,
                         before_id: Optional[int] = None, limit: int = 50) -> List[Dict[str, Any]]:
        rows = list(reversed(self.audit_rows))
        out = []
        for r in rows:
            if before_id is not None and r["id"] >= before_id:
                continue
            if actor and r["actor_user_id"] != actor:
                continue
            if action and not r["action"].startswith(action):
                continue
            if subject_type and r["subject_type"] != subject_type:
                continue
            if subject_id and r.get("subject_id") != subject_id:
                continue
            if since and r["at"] < since:
                continue
            if until and r["at"] > until:
                continue
            out.append(dict(r))
            if len(out) >= limit:
                break
        return out

    async def last_role_snapshot(self) -> Optional[Dict[str, Any]]:
        for r in reversed(self.audit_rows):
            if r["action"] == "roles.snapshot":
                return dict(r)
        return None

    async def put_grant(self, grant: Dict[str, Any]) -> None:
        if self.fail_writes:
            raise AdminStoreUnavailable("simulated")
        with self._lock:
            self.grants[grant["session_token"]] = dict(grant)

    async def get_grant(self, session_token: str) -> Optional[Dict[str, Any]]:
        g = self.grants.get(session_token)
        return dict(g) if g else None

    async def delete_grant(self, session_token: str) -> None:
        self.grants.pop(session_token, None)

    async def delete_user_grants(self, user_id: str) -> int:
        with self._lock:
            keys = [k for k, g in self.grants.items() if g.get("user_id") == user_id]
            for k in keys:
                self.grants.pop(k, None)
            return len(keys)

    # in-app role assignments (migration 047)
    async def list_role_assignments(self) -> Dict[str, Dict[str, Any]]:
        if self.fail_role_reads:
            raise AdminStoreUnavailable("simulated")
        return {k: dict(v) for k, v in self.role_rows.items()}

    async def put_role_assignment(self, user_id: str, roles: List[str], actor: str, reason: str,
                                  expected_version: int) -> Dict[str, Any]:
        if self.fail_writes:
            raise AdminStoreUnavailable("simulated")
        with self._lock:
            rows = self.role_rows
            cur = rows.get(user_id)
            version = int((cur or {}).get("version") or 0)
            if expected_version != version:
                raise RoleConflict(version)
            row = {"user_id": user_id, "roles": sorted(roles), "version": version + 1, "assigned_by": actor,
                   "reason": reason, "updated_at": _now().isoformat()}
            rows[user_id] = row
            return dict(row)

    async def delete_role_assignment(self, user_id: str, expected_version: int) -> None:
        if self.fail_writes:
            raise AdminStoreUnavailable("simulated")
        with self._lock:
            rows = self.role_rows
            cur = rows.get(user_id)
            version = int((cur or {}).get("version") or 0)
            if cur is None or expected_version != version:
                raise RoleConflict(version)
            rows.pop(user_id, None)


class SupabaseAdminStore:
    """PostgreSQL store (migration 045). Every failure, including a missing table, is AdminStoreUnavailable."""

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
        except Exception as e:  # noqa: BLE001 - PostgREST errors, a missing table (045 not applied), timeouts
            raise AdminStoreUnavailable(type(e).__name__)

    async def insert_audit(self, row: Dict[str, Any]) -> Dict[str, Any]:
        sb = await self._sb()
        r = await self._run(sb.table("admin_action_log").insert(json.loads(json.dumps(row, default=str))))
        data = (r.data or [None])[0] if r is not None else None
        return data or row

    async def list_audit(self, *, sources=None, actor=None, action=None, subject_type=None, subject_id=None,
                         since=None, until=None, before_id=None, limit: int = 50) -> List[Dict[str, Any]]:
        sb = await self._sb()
        q = sb.table("admin_action_log").select("*")
        if actor:
            q = q.eq("actor_user_id", actor)
        if action:
            q = q.like("action", f"{action}%")
        if subject_type:
            q = q.eq("subject_type", subject_type)
        if subject_id:
            q = q.eq("subject_id", subject_id)
        if since:
            q = q.gte("at", since)
        if until:
            q = q.lte("at", until)
        if before_id is not None:
            q = q.lt("id", int(before_id))
        r = await self._run(q.order("id", desc=True).limit(max(1, min(int(limit), 200))))
        return list(r.data or [])

    async def last_role_snapshot(self) -> Optional[Dict[str, Any]]:
        sb = await self._sb()
        r = await self._run(sb.table("admin_action_log").select("*").eq("action", "roles.snapshot")
                            .order("id", desc=True).limit(1))
        rows = r.data or []
        return rows[0] if rows else None

    async def put_grant(self, grant: Dict[str, Any]) -> None:
        sb = await self._sb()
        await self._run(sb.table("admin_step_up_grants").upsert(json.loads(json.dumps(grant, default=str)),
                                                               on_conflict="session_token"))

    async def get_grant(self, session_token: str) -> Optional[Dict[str, Any]]:
        sb = await self._sb()
        r = await self._run(sb.table("admin_step_up_grants").select("*").eq("session_token", session_token).limit(1))
        rows = r.data or []
        return rows[0] if rows else None

    async def delete_grant(self, session_token: str) -> None:
        sb = await self._sb()
        await self._run(sb.table("admin_step_up_grants").delete().eq("session_token", session_token))

    async def delete_user_grants(self, user_id: str) -> int:
        sb = await self._sb()
        r = await self._run(sb.table("admin_step_up_grants").delete().eq("user_id", user_id))
        return len(r.data or [])

    # in-app role assignments (migration 047); optimistic concurrency on version
    async def list_role_assignments(self) -> Dict[str, Dict[str, Any]]:
        sb = await self._sb()
        r = await self._run(sb.table("admin_role_assignments").select("*").limit(500))
        return {row["user_id"]: row for row in (r.data or [])}

    async def put_role_assignment(self, user_id: str, roles: List[str], actor: str, reason: str,
                                  expected_version: int) -> Dict[str, Any]:
        sb = await self._sb()
        row = {"user_id": user_id, "roles": sorted(roles), "version": expected_version + 1, "assigned_by": actor,
               "reason": reason, "updated_at": _now().isoformat()}
        if expected_version == 0:
            try:
                r = await sb.table("admin_role_assignments").insert(row).execute()
            except Exception as e:  # noqa: BLE001 - a duplicate key means someone else assigned first
                if "duplicate" in str(e).lower() or "23505" in str(e):
                    raise RoleConflict(-1)
                raise AdminStoreUnavailable(type(e).__name__)
        else:
            r = await self._run(sb.table("admin_role_assignments").update(row).eq("user_id", user_id)
                                .eq("version", expected_version))
        if not r.data:
            raise RoleConflict(-1)
        return r.data[0]

    async def delete_role_assignment(self, user_id: str, expected_version: int) -> None:
        sb = await self._sb()
        r = await self._run(sb.table("admin_role_assignments").delete().eq("user_id", user_id)
                            .eq("version", expected_version))
        if not r.data:
            raise RoleConflict(-1)


_STORES: Dict[int, Any] = {}


def store_for(repo) -> Any:
    """The store for this repository: PostgreSQL for the Supabase repository, memory otherwise."""
    key = id(repo)
    st = _STORES.get(key)
    if st is None or getattr(st, "repo", repo) is not repo:
        st = SupabaseAdminStore(repo) if getattr(repo, "ADMIN_V2_SQL", False) else MemoryAdminStore()
        if isinstance(st, MemoryAdminStore):
            st.repo = repo
        _STORES[key] = st
    return st


async def audit(store, *, required: bool, **fields) -> Optional[Dict[str, Any]]:
    """Write one audit row. required=True raises AdminStoreUnavailable; otherwise falls back to the log."""
    row = build_row(**fields)
    try:
        return await store.insert_audit(row)
    except AdminStoreUnavailable as e:
        if required:
            log.error("admin audit write failed (action refused): action=%s subject=%s:%s reason=%s",
                      row["action"], row["subject_type"], row["subject_id"], e.reason)
            raise
        log.warning("admin audit store unavailable, logged only: %s", json.dumps(
            {k: row[k] for k in ("at", "actor_user_id", "action", "subject_type", "subject_id", "result",
                                 "reason", "source", "request_id", "content_hash")}, default=str))
        return None
