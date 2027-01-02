"""Admin 2.0 platform routes: dashboard metrics, users and support, billing visibility, feature flags,
announcements, games, the unified audit log, the role map and aggregate Raman figures.

Registered on the admin router by admin_routes.build_admin_router, so every route goes through
get_current_admin (administrator identity, 12-hour admin session, route permission, step-up where needed).

Invariants kept here: nothing writes XP, FSRS state, entitlements or users.tier; games stay at 0 XP; no Raman
conversation, message or feedback comment is read; announcements are plain text and no notification is sent.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import Body, Depends, HTTPException, Query, Request

import admin_rbac
from admin_platform_store import (ConflictError, event_ref, mask_email, new_id, platform_store_for)
from admin_store import AdminStoreUnavailable

log = logging.getLogger("vocabist.admin")

# --------------------------------------------------------------------------------------------- flags
# Only catalogued flags exist. Each one is read by real code; protected areas can never become flags
# (the 046 CHECK constraint refuses their names as well).
FLAG_CATALOGUE: Dict[str, Dict[str, Any]] = {
    "learner_announcements": {
        "description": "Show published announcements to learners (GET /api/announcements/active). Off: none are shown.",
        "default": False, "privileged": False, "scope": "learner", "learner_visible": True,
    },
    "admin_readonly_mode": {
        "description": "Incident control: refuse every admin change except feature flags and re-authentication. "
                       "Reads keep working.",
        "default": False, "privileged": True, "scope": "admin", "learner_visible": False,
    },
}
PROTECTED_FLAG_RE = re.compile(r"(fsrs|xp|srs|entitle|subscription|billing|tier|tts|audio|nemotron|lightning|bolt|"
                               r"routing|budget|role|permission)")
assert not any(PROTECTED_FLAG_RE.search(k) for k in FLAG_CATALOGUE), "a protected area must never be a flag"

_FLAG_CACHE: Dict[int, Any] = {}

ROUTES = {
    ("GET", "/api/admin/metrics"): "dashboard.read",
    ("GET", "/api/admin/users"): "users.read",
    ("GET", "/api/admin/users/{user_id}"): "users.read",
    ("GET", "/api/admin/users/{user_id}/billing-events"): "billing.read_limited",
    ("POST", "/api/admin/users/{user_id}/sessions/revoke"): "support.sessions",
    ("POST", "/api/admin/users/{user_id}/verification/resend"): "support.verification",
    ("POST", "/api/admin/users/{user_id}/password-reset"): "support.reset",
    ("GET", "/api/admin/support/cases"): "support.cases",
    ("POST", "/api/admin/support/cases"): "support.cases",
    ("GET", "/api/admin/support/cases/{case_id}"): "support.cases",
    ("POST", "/api/admin/support/cases/{case_id}/notes"): "support.cases",
    ("POST", "/api/admin/support/cases/{case_id}/status"): "support.cases",
    ("GET", "/api/admin/flags"): "flags.read",
    ("PUT", "/api/admin/flags/{key}"): "flags.manage",
    ("GET", "/api/admin/announcements"): "announcements.read",
    ("POST", "/api/admin/announcements"): "announcements.draft",
    ("GET", "/api/admin/announcements/{ann_id}"): "announcements.read",
    ("PATCH", "/api/admin/announcements/{ann_id}"): "announcements.draft",
    ("POST", "/api/admin/announcements/{ann_id}/schedule"): "announcements.schedule",
    ("POST", "/api/admin/announcements/{ann_id}/publish"): "announcements.publish",
    ("POST", "/api/admin/announcements/{ann_id}/unpublish"): "announcements.publish",
    ("GET", "/api/admin/games/catalogue"): "games.read",
    ("GET", "/api/admin/games/guess-image"): "games.read",
    ("GET", "/api/admin/games/health"): "games.read",
    ("GET", "/api/admin/games/daily-treasure-hunt/preview"): "games.preview",
    ("GET", "/api/admin/audit"): "audit.read",
    ("GET", "/api/admin/admins"): "admins.read",
    ("PUT", "/api/admin/admins/{user_id}/roles"): "admins.manage",
    ("GET", "/api/admin/admins/permissions"): "dashboard.read",
    ("GET", "/api/admin/raman/metrics"): "raman.read",
}
admin_rbac.register_routes(ROUTES)

# admin_readonly_mode leaves these writes open (to switch it off, and to re-authenticate for that)
READONLY_EXEMPT = {("PUT", "/api/admin/flags/{key}"), ("POST", "/api/admin/step-up")}

ACTION_DOMAIN = (("entitlements.", "billing"), ("billing.", "billing"), ("support.", "support"),
                 ("users.", "support"), ("ai.", "ai"), ("announcements.", "content"), ("content.", "content"),
                 ("moderation.", "moderation"))


def _domain_of_admin_action(action: str) -> str:
    for prefix, dom in ACTION_DOMAIN:
        if action.startswith(prefix):
            return dom
    return "admin"


def flag_value(rows: Dict[str, Dict[str, Any]], key: str) -> Dict[str, Any]:
    spec = FLAG_CATALOGUE[key]
    row = rows.get(key) or {}
    return {"key": key, "enabled": bool(row.get("enabled", spec["default"])),
            "rollout_percent": int(row.get("rollout_percent", 100)), "platforms": list(row.get("platforms") or []),
            "version": int(row.get("version") or 0), "updated_by": row.get("updated_by"),
            "updated_at": row.get("updated_at"), "stored": bool(row), **{k: spec[k] for k in
                                                                         ("description", "default", "privileged", "scope")}}


async def cached_flags(store) -> Dict[str, Dict[str, Any]]:
    """Flag rows, cached 5 s per process. An unavailable store (046 not applied) means every code default."""
    import time
    hit = _FLAG_CACHE.get(id(store))
    if hit and time.monotonic() - hit[0] < 5:
        return hit[1]
    try:
        rows = await store.list_flags()
    except AdminStoreUnavailable:
        rows = {}
    _FLAG_CACHE[id(store)] = (time.monotonic(), rows)
    return rows


def learner_flag_on(rows: Dict[str, Dict[str, Any]], key: str, user_id: str, platform: Optional[str]) -> bool:
    v = flag_value(rows, key)
    if not v["enabled"] or not FLAG_CATALOGUE[key]["learner_visible"]:
        return False
    if v["platforms"] and platform not in v["platforms"]:
        return False
    bucket = int(hashlib.sha256(f"{key}:{user_id}".encode()).hexdigest()[:8], 16) % 100
    return bucket < v["rollout_percent"]


def small_count(n: int) -> Any:
    """Raman small-count rule (D-06): 1-9 show as "<10"; 0 and 10+ show as they are."""
    return "<10" if 1 <= int(n) <= 9 else int(n)


def suppress_partition(total: int, parts: Dict[str, int]) -> "tuple[Any, Dict[str, Any]]":
    """Small-count suppression for a total and its parts, with complementary suppression: if exactly one part
    is hidden while the total is exact, the smallest other non-zero part is withheld too, so the hidden part
    cannot be recovered as total minus the others."""
    out: Dict[str, Any] = {k: small_count(v) for k, v in parts.items()}
    shown_total = small_count(total)
    hidden = [k for k, v in parts.items() if 1 <= int(v) <= 9]
    if len(hidden) == 1 and shown_total != "<10":
        others = sorted((int(v), k) for k, v in parts.items() if k not in hidden and int(v) > 0)
        if others:
            out[others[0][1]] = "withheld"
        else:
            shown_total = "withheld"
    return shown_total, out


def _reason(body: Dict[str, Any], what: str) -> str:
    text = str((body or {}).get("reason") or "").strip()
    if not 3 <= len(text) <= 500:
        raise HTTPException(status_code=422, detail={"code": "reason_required",
                                                     "message": f"A reason (3-500 characters) is required to {what}."})
    return text


def _unavailable(what: str) -> HTTPException:
    return HTTPException(status_code=503, detail={
        "code": "store_unavailable",
        "message": f"{what} needs the Admin 2.0 tables (migration 046), which are not available. Nothing changed."})


def _plain(text: Any, lo: int, hi: int, field: str) -> str:
    s = str(text or "").strip()
    s = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", s)
    if not lo <= len(s) <= hi:
        raise HTTPException(status_code=422, detail=f"{field} must be {lo}-{hi} characters")
    if re.search(r"<\s*/?\s*[a-zA-Z]", s):
        raise HTTPException(status_code=422, detail=f"{field} must be plain text (no HTML)")
    return s


def register_platform_routes(router, repo, deps: Dict[str, Any]) -> None:
    import rate_limit

    get_current_admin = deps["get_current_admin"]
    audit = deps["audit"]
    audit_required = deps["audit_required"]
    require_extra = deps["require_extra_permission"]
    admin_store = deps["store"]
    store = platform_store_for(repo)
    router.admin_deps["platform_store"] = store

    def ctx(request: Request):
        return getattr(request.state, "admin_ctx", None)

    async def readonly_guard(request: Request, key) -> None:
        if key in READONLY_EXEMPT:
            return
        rows = await cached_flags(store)
        if flag_value(rows, "admin_readonly_mode")["enabled"]:
            raise HTTPException(status_code=423, detail={
                "code": "admin_readonly_mode",
                "message": "Admin read-only mode is on (feature flag admin_readonly_mode). Changes are paused."})
    deps["mutation_guards"].append(readonly_guard)

    # ===================================================================== dashboard metrics
    @router.get("/metrics")
    async def metrics(date_from: Optional[date] = Query(None, alias="from"), date_to: Optional[date] = Query(None, alias="to"),
                      admin: dict = Depends(get_current_admin)):
        """Aggregate platform figures (public.admin_metrics, migration 046). Counts only, UTC days, at most 366."""
        to = date_to or datetime.now(timezone.utc).date()
        frm = date_from or (to - timedelta(days=29))
        if frm > to or (to - frm).days > 366:
            raise HTTPException(status_code=422, detail="from must be before to, and the range at most 366 days")
        try:
            out = await store.metrics(frm, to)
        except AdminStoreUnavailable:
            raise _unavailable("Platform analytics")
        return {**out, "source": store.kind}

    # ===================================================================== users
    def _public_user(u: dict, full_email: bool) -> dict:
        from entitlements import effective_tier
        return {"user_id": u.get("user_id"), "email": u.get("email") if full_email else mask_email(u.get("email")),
                "name": u.get("name") if full_email else None, "created_at": u.get("created_at"),
                "tier": effective_tier(u, datetime.now(timezone.utc)), "pro_until": u.get("pro_until"),
                "email_verified": u.get("email_verified"), "onboarded": u.get("onboarded"),
                "auth_methods": (["password"] if u.get("password_hash") else []) or ["google"]}

    @router.get("/users")
    async def users(request: Request, q: Optional[str] = Query(None, max_length=100),
                    offset: int = Query(0, ge=0, le=100_000), limit: int = Query(25, ge=1, le=100),
                    admin: dict = Depends(get_current_admin)):
        """Search by exact user id, email prefix or name (at least 3 characters). Email masked without users.pii."""
        q = (q or "").strip() or None
        if q and len(q) < 3:
            raise HTTPException(status_code=422, detail="Search needs at least 3 characters")
        try:
            total, rows = await store.search_users(q, offset, limit)
        except AdminStoreUnavailable:
            raise HTTPException(status_code=503, detail="User search is unavailable right now")
        full = ctx(request).has("users.pii")
        if q:
            await audit(request, required=False, action="users.searched", subject_type="user", subject_id=None,
                        result="succeeded", details={"query_kind": "id" if q.startswith("user_") else "text",
                                                     "results": len(rows)})
        return {"total": total, "users": [_public_user(u, full) for u in rows], "email_masked": not full}

    @router.get("/users/{user_id}")
    async def user_detail(request: Request, user_id: str, admin: dict = Depends(get_current_admin)):
        """Support view of one account: profile, status, learning summary (read-only), support history.
        Never a password, a hash, a token or any Raman conversation."""
        u = await repo.get_user_by_id(user_id)
        if not u:
            raise HTTPException(status_code=404, detail="User not found")
        c = ctx(request)
        full = c.has("users.pii")
        try:
            activity = await store.user_activity(user_id)
        except AdminStoreUnavailable:
            activity = None
        cases = None
        if c.has("support.cases"):
            try:
                cases = await store.list_cases(None, user_id, 20)
            except AdminStoreUnavailable:
                cases = None
        prof = {}
        try:
            prof = await repo.get_profile(user_id) or {}
        except Exception:  # noqa: BLE001
            prof = {}
        await audit(request, required=False, action="users.viewed", subject_type="user", subject_id=user_id,
                    result="succeeded", details={"pii": full})
        return {"user": _public_user(u, full), "email_masked": not full,
                "learning": {"xp": int(prof.get("xp", u.get("xp", 0)) or 0), "streak": int(prof.get("streak", u.get("streak", 0)) or 0),
                             "read_only": True},
                "activity": activity, "support_cases": cases,
                "can": {k: c.has(p) for k, p in (("revoke_sessions", "support.sessions"),
                                                 ("resend_verification", "support.verification"),
                                                 ("password_reset", "support.reset"), ("billing", "billing.read_limited"),
                                                 ("grant_pro", "entitlements.grant"), ("cases", "support.cases"))}}

    @router.get("/users/{user_id}/billing-events")
    async def billing_events(request: Request, user_id: str, admin: dict = Depends(get_current_admin)):
        """Billing events (016) for one account. support (billing.read_limited) sees provider, type, outcome,
        time and a hashed reference; billing_admin and super_admin (billing.read) see the event id."""
        full = ctx(request).has("billing.read")
        try:
            rows = await store.billing_events(user_id)
        except AdminStoreUnavailable:
            raise HTTPException(status_code=503, detail="Billing events are unavailable right now")
        out = [{"provider": r.get("provider"), "event_type": r.get("event_type"), "outcome": r.get("outcome"),
                "received_at": r.get("received_at"), "reference": event_ref(r.get("event_id", "")),
                **({"event_id": r.get("event_id")} if full else {})} for r in rows]
        await audit(request, required=False, action="billing.viewed", subject_type="user", subject_id=user_id,
                    result="succeeded", details={"view": "billing_events", "redacted": not full, "count": len(out)})
        return {"user_id": user_id, "events": out, "redacted": not full,
                "note": "Payment credentials are never stored by Vocabist; purchases are held by the store provider."}

    async def _target(user_id: str) -> dict:
        u = await repo.get_user_by_id(user_id)
        if not u:
            raise HTTPException(status_code=404, detail="User not found")
        return u

    @router.post("/users/{user_id}/sessions/revoke")
    async def revoke_sessions(request: Request, user_id: str, body: Dict[str, Any] = Body(...),
                              admin: dict = Depends(get_current_admin)):
        reason = _reason(body, "sign a user out everywhere")
        await _target(user_id)
        await rate_limit.consume(repo, "admin_support_action", admin["user_id"])
        await audit_required(request, action="support.sessions.revoke", subject_type="user", subject_id=user_id,
                             result="requested", reason=reason)
        await repo.delete_user_sessions(user_id)
        try:
            await admin_store.delete_user_grants(user_id)
        except AdminStoreUnavailable:
            pass
        await audit(request, required=False, action="support.sessions.revoke", subject_type="user",
                    subject_id=user_id, result="succeeded", reason=reason)
        return {"user_id": user_id, "signed_out": True}

    @router.post("/users/{user_id}/verification/resend")
    async def resend_verification(request: Request, user_id: str, body: Dict[str, Any] = Body(default={}),
                                  admin: dict = Depends(get_current_admin)):
        import email_verification as ev
        import password_reset as pr
        u = await _target(user_id)
        await rate_limit.consume(repo, "admin_support_action", admin["user_id"])
        await rate_limit.consume(repo, "verify_resend_user", user_id)
        await audit_required(request, action="support.verification.resend", subject_type="user", subject_id=user_id,
                             result="requested")
        outcome = await ev.issue_verification(repo, u, pr.public_base_url(request))
        await audit(request, required=False, action="support.verification.resend", subject_type="user",
                    subject_id=user_id, result="succeeded" if outcome in ("sent", "already_verified") else "failed",
                    details={"outcome": outcome})
        return {"user_id": user_id, "outcome": outcome}

    @router.post("/users/{user_id}/password-reset")
    async def send_password_reset(request: Request, user_id: str, body: Dict[str, Any] = Body(...),
                                  admin: dict = Depends(get_current_admin)):
        """Sends the normal reset email to the account's own address (step-up required). The link is never
        returned, shown or logged: only the outcome (sent, not_configured, google_account, ...)."""
        import password_reset as pr
        reason = _reason(body, "send a password reset")
        u = await _target(user_id)
        await rate_limit.consume(repo, "admin_support_action", admin["user_id"])
        await audit_required(request, action="support.password_reset", subject_type="user", subject_id=user_id,
                             result="requested", reason=reason)
        outcome = await pr.issue_reset(repo, u["email"], pr.public_base_url(request))
        await audit(request, required=False, action="support.password_reset", subject_type="user",
                    subject_id=user_id, result="succeeded" if outcome in ("sent", "google_account") else "failed",
                    reason=reason, details={"outcome": outcome})
        return {"user_id": user_id, "outcome": outcome}

    # ===================================================================== support cases
    CATEGORIES = ("account", "sign_in", "billing", "learning", "content", "technical", "other")

    @router.get("/support/cases")
    async def list_cases(status: Optional[str] = Query(None, pattern="^(open|escalated|resolved)$"),
                         user_id: Optional[str] = Query(None, max_length=128), admin: dict = Depends(get_current_admin)):
        try:
            return {"cases": await store.list_cases(status, user_id, 200)}
        except AdminStoreUnavailable:
            raise _unavailable("Support cases")

    @router.post("/support/cases")
    async def open_case(request: Request, body: Dict[str, Any] = Body(...), admin: dict = Depends(get_current_admin)):
        uid = str(body.get("user_id") or "")
        await _target(uid)
        category = body.get("category") or "other"
        if category not in CATEGORIES:
            raise HTTPException(status_code=422, detail=f"category must be one of {list(CATEGORIES)}")
        priority = body.get("priority") or "normal"
        if priority not in ("low", "normal", "high"):
            raise HTTPException(status_code=422, detail="priority must be low, normal or high")
        subject = _plain(body.get("subject"), 3, 120, "subject")
        note = _plain(body.get("note"), 1, 2000, "note") if body.get("note") else None
        now = datetime.now(timezone.utc).isoformat()
        row = {"id": new_id("case"), "user_id": uid, "subject": subject, "category": category, "priority": priority,
               "status": "open", "opened_by": admin["user_id"], "assigned_to": admin["user_id"], "resolution": None,
               "version": 1, "created_at": now, "updated_at": now, "resolved_at": None}
        await audit_required(request, action="support.case.open", subject_type="support_case", subject_id=row["id"],
                             result="requested", details={"user_id": uid, "category": category})
        try:
            saved = await store.insert_case(row)
            if note:
                await store.add_note(row["id"], admin["user_id"], note)
        except AdminStoreUnavailable:
            await audit(request, required=False, action="support.case.open", subject_type="support_case",
                        subject_id=row["id"], result="failed", details={"user_id": uid, "category": category, "error": "store_unavailable"})
            raise _unavailable("Support cases")
        await audit(request, required=False, action="support.case.open", subject_type="support_case",
                    subject_id=row["id"], result="succeeded", details={"user_id": uid, "category": category})
        return {"case": saved}

    @router.get("/support/cases/{case_id}")
    async def case_detail(case_id: str, admin: dict = Depends(get_current_admin)):
        try:
            c = await store.get_case(case_id)
            if not c:
                raise HTTPException(status_code=404, detail="Case not found")
            return {"case": c, "notes": await store.list_notes(case_id)}
        except AdminStoreUnavailable:
            raise _unavailable("Support cases")

    @router.post("/support/cases/{case_id}/notes")
    async def add_note(request: Request, case_id: str, body: Dict[str, Any] = Body(...),
                       admin: dict = Depends(get_current_admin)):
        text = _plain(body.get("body"), 1, 2000, "body")
        try:
            if not await store.get_case(case_id):
                raise HTTPException(status_code=404, detail="Case not found")
            await audit_required(request, action="support.case.note", subject_type="support_case", subject_id=case_id,
                                 result="requested", details={"length": len(text)})
            try:
                saved_note = await store.add_note(case_id, admin["user_id"], text)
            except AdminStoreUnavailable:
                await audit(request, required=False, action="support.case.note", subject_type="support_case",
                            subject_id=case_id, result="failed", details={"length": len(text), "error": "store_unavailable"})
                raise
            await audit(request, required=False, action="support.case.note", subject_type="support_case",
                        subject_id=case_id, result="succeeded", details={"length": len(text)})
            return {"note": saved_note}
        except AdminStoreUnavailable:
            raise _unavailable("Support cases")

    @router.post("/support/cases/{case_id}/status")
    async def case_status(request: Request, case_id: str, body: Dict[str, Any] = Body(...),
                          admin: dict = Depends(get_current_admin)):
        to = body.get("status")
        if to not in ("open", "escalated", "resolved"):
            raise HTTPException(status_code=422, detail="status must be open, escalated or resolved")
        expected = body.get("expected_version")
        if not isinstance(expected, int):
            raise HTTPException(status_code=422, detail="expected_version is required")
        resolution = _plain(body.get("resolution"), 3, 500, "resolution") if to == "resolved" else None
        try:
            cur = await store.get_case(case_id)
            if not cur:
                raise HTTPException(status_code=404, detail="Case not found")
            await audit_required(request, action=f"support.case.{to}", subject_type="support_case", subject_id=case_id,
                                 result="requested", before={"status": cur["status"]}, after={"status": to},
                                 reason=resolution)
            patch = {"status": to, "resolution": resolution,
                     "resolved_at": datetime.now(timezone.utc).isoformat() if to == "resolved" else None}
            updated = await store.update_case(case_id, patch, expected)
            await audit(request, required=False, action=f"support.case.{to}", subject_type="support_case",
                        subject_id=case_id, result="succeeded", before={"status": cur["status"]},
                        after={"status": to}, reason=resolution)
            return {"case": updated}
        except ConflictError:
            await audit(request, required=False, action=f"support.case.{to}", subject_type="support_case",
                        subject_id=case_id, result="failed", details={"error": "version_conflict"})
            raise HTTPException(status_code=409, detail="The case changed meanwhile. Reload and try again.")
        except AdminStoreUnavailable:
            await audit(request, required=False, action=f"support.case.{to}", subject_type="support_case",
                        subject_id=case_id, result="failed", details={"error": "store_unavailable"})
            raise _unavailable("Support cases")

    # ===================================================================== feature flags
    @router.get("/flags")
    async def list_flags(admin: dict = Depends(get_current_admin)):
        try:
            rows = await store.list_flags()
            available = True
        except AdminStoreUnavailable:
            rows, available = {}, False
        return {"flags": [flag_value(rows, k) for k in FLAG_CATALOGUE], "store_available": available,
                "note": "Only flags in the code catalogue exist. XP, FSRS, entitlements, TTS, protected models and "
                        "admin roles are never flags."}

    @router.put("/flags/{key}")
    async def put_flag(request: Request, key: str, body: Dict[str, Any] = Body(...), admin: dict = Depends(get_current_admin)):
        if key not in FLAG_CATALOGUE or PROTECTED_FLAG_RE.search(key):
            raise HTTPException(status_code=404, detail="Unknown flag")
        spec = FLAG_CATALOGUE[key]
        if spec["privileged"]:
            await require_extra(request, "flags.manage_privileged")
        reason = _reason(body, f"change the flag {key}")
        enabled = body.get("enabled")
        if not isinstance(enabled, bool):
            raise HTTPException(status_code=422, detail="enabled must be true or false")
        rollout = body.get("rollout_percent", 100)
        if not isinstance(rollout, int) or isinstance(rollout, bool) or not 0 <= rollout <= 100:
            raise HTTPException(status_code=422, detail="rollout_percent must be 0-100")
        platforms = body.get("platforms") or []
        if not isinstance(platforms, list) or any(p not in ("ios", "android", "web") for p in platforms):
            raise HTTPException(status_code=422, detail="platforms may contain ios, android, web")
        expected = body.get("expected_version")
        if expected is not None and (not isinstance(expected, int) or isinstance(expected, bool)):
            raise HTTPException(status_code=422, detail="expected_version must be an integer")
        try:
            before = flag_value(await store.list_flags(), key)
            await audit_required(request, action="flags.update", subject_type="flag", subject_id=key, result="requested",
                                 reason=reason, before={k: before[k] for k in ("enabled", "rollout_percent", "platforms")},
                                 after={"enabled": enabled, "rollout_percent": rollout, "platforms": platforms})
            await store.put_flag(key, {"enabled": enabled, "rollout_percent": rollout, "platforms": platforms},
                                 admin["user_id"], expected)
        except ConflictError:
            await audit(request, required=False, action="flags.update", subject_type="flag",
                        subject_id=key, result="failed", details={"error": "version_conflict"})
            raise HTTPException(status_code=409, detail="This flag changed meanwhile. Reload and try again.")
        except AdminStoreUnavailable:
            await audit(request, required=False, action="flags.update", subject_type="flag",
                        subject_id=key, result="failed", details={"error": "store_unavailable"})
            raise _unavailable("Feature flags")
        await audit(request, required=False, action="flags.update", subject_type="flag", subject_id=key,
                    result="succeeded", reason=reason,
                    before={k: before[k] for k in ("enabled", "rollout_percent", "platforms")},
                    after={"enabled": enabled, "rollout_percent": rollout, "platforms": platforms})
        _FLAG_CACHE.pop(id(store), None)
        return flag_value(await store.list_flags(), key)

    # ===================================================================== announcements
    def _ann_fields(body: Dict[str, Any]) -> Dict[str, Any]:
        out: Dict[str, Any] = {}
        if "title" in body:
            out["title"] = _plain(body["title"], 3, 80, "title")
        if "body" in body:
            out["body"] = _plain(body["body"], 3, 500, "body")
        if "audience" in body:
            if body["audience"] not in ("all", "free", "pro"):
                raise HTTPException(status_code=422, detail="audience must be all, free or pro")
            out["audience"] = body["audience"]
        if "platforms" in body:
            p = body["platforms"] or []
            if not isinstance(p, list) or any(x not in ("ios", "android", "web") for x in p):
                raise HTTPException(status_code=422, detail="platforms may contain ios, android, web")
            out["platforms"] = p
        for f in ("starts_at", "ends_at"):
            if f in body:
                v = body[f]
                if v in (None, ""):
                    out[f] = None
                else:
                    try:
                        dt = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
                    except ValueError:
                        raise HTTPException(status_code=422, detail=f"{f} must be an ISO date-time")
                    out[f] = (dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)).isoformat()
        return out

    def _window_ok(a: Dict[str, Any]) -> None:
        s, e = a.get("starts_at"), a.get("ends_at")
        if s and e and datetime.fromisoformat(e) <= datetime.fromisoformat(s):
            raise HTTPException(status_code=422, detail="ends_at must be after starts_at")

    @router.get("/announcements")
    async def list_announcements(status: Optional[str] = Query(None, pattern="^(DRAFT|SCHEDULED|PUBLISHED|ARCHIVED)$"),
                                 admin: dict = Depends(get_current_admin)):
        try:
            return {"announcements": await store.list_announcements(status)}
        except AdminStoreUnavailable:
            raise _unavailable("Announcements")

    @router.post("/announcements")
    async def create_announcement(request: Request, body: Dict[str, Any] = Body(...), admin: dict = Depends(get_current_admin)):
        f = _ann_fields(body)
        if "title" not in f or "body" not in f:
            raise HTTPException(status_code=422, detail="title and body are required")
        now = datetime.now(timezone.utc).isoformat()
        row = {"id": new_id("ann"), "audience": "all", "platforms": [], "starts_at": None, "ends_at": None, **f,
               "status": "DRAFT", "version": 1, "created_by": admin["user_id"], "updated_by": admin["user_id"],
               "scheduled_by": None, "published_by": None, "created_at": now, "updated_at": now}
        _window_ok(row)
        await audit_required(request, action="announcements.create", subject_type="announcement", subject_id=row["id"],
                             result="requested", after={k: row[k] for k in ("title", "body", "audience", "platforms")})
        try:
            saved_ann = await store.insert_announcement(row)
        except AdminStoreUnavailable:
            await audit(request, required=False, action="announcements.create", subject_type="announcement",
                        subject_id=row["id"], result="failed", details={"error": "store_unavailable"})
            raise _unavailable("Announcements")
        await audit(request, required=False, action="announcements.create", subject_type="announcement",
                    subject_id=row["id"], result="succeeded",
                    after={k: row[k] for k in ("title", "body", "audience", "platforms")})
        return {"announcement": saved_ann}

    async def _ann(ann_id: str) -> Dict[str, Any]:
        try:
            a = await store.get_announcement(ann_id)
        except AdminStoreUnavailable:
            raise _unavailable("Announcements")
        if not a:
            raise HTTPException(status_code=404, detail="Announcement not found")
        return a

    def _version(body: Dict[str, Any]) -> int:
        v = (body or {}).get("expected_version")
        if not isinstance(v, int) or isinstance(v, bool):
            raise HTTPException(status_code=422, detail="expected_version is required")
        return v

    async def _transition(request, a, patch, action, expected, reason=None):
        await audit_required(request, action=action, subject_type="announcement", subject_id=a["id"],
                             result="requested", reason=reason, before={"status": a["status"]},
                             after={"status": patch.get("status", a["status"]),
                                    **{k: v for k, v in patch.items() if k in ("title", "body", "audience", "starts_at", "ends_at")}})
        try:
            saved_ann = await store.update_announcement(a["id"], patch, expected)
        except ConflictError:
            await audit(request, required=False, action=action, subject_type="announcement",
                        subject_id=a["id"], result="failed", details={"error": "version_conflict"})
            raise HTTPException(status_code=409, detail="The announcement changed meanwhile. Reload and try again.")
        except AdminStoreUnavailable:
            await audit(request, required=False, action=action, subject_type="announcement",
                        subject_id=a["id"], result="failed", details={"error": "store_unavailable"})
            raise _unavailable("Announcements")
        await audit(request, required=False, action=action, subject_type="announcement",
                    subject_id=a["id"], result="succeeded", reason=reason,
                    before={"status": a["status"]},
                    after={"status": patch.get("status", a["status"])})
        return {"announcement": saved_ann}

    @router.get("/announcements/{ann_id}")
    async def get_announcement(ann_id: str, admin: dict = Depends(get_current_admin)):
        a = await _ann(ann_id)
        return {"announcement": a, "preview": {"title": a["title"], "body": a["body"],
                                               "shown_to": a["audience"], "platforms": a["platforms"] or ["ios", "android", "web"]}}

    @router.patch("/announcements/{ann_id}")
    async def edit_announcement(request: Request, ann_id: str, body: Dict[str, Any] = Body(...),
                                admin: dict = Depends(get_current_admin)):
        a = await _ann(ann_id)
        if a["status"] != "DRAFT":
            raise HTTPException(status_code=409, detail="Only a draft can be edited. Unpublish it first.")
        f = _ann_fields(body)
        if not f:
            raise HTTPException(status_code=422, detail="Nothing to change")
        _window_ok({**a, **f})
        return await _transition(request, a, {**f, "updated_by": admin["user_id"]}, "announcements.edit", _version(body))

    @router.post("/announcements/{ann_id}/schedule")
    async def schedule_announcement(request: Request, ann_id: str, body: Dict[str, Any] = Body(...),
                                    admin: dict = Depends(get_current_admin)):
        a = await _ann(ann_id)
        if a["status"] != "DRAFT":
            raise HTTPException(status_code=409, detail="Only a draft can be scheduled")
        f = _ann_fields({k: body[k] for k in ("starts_at", "ends_at") if k in body})
        merged = {**a, **f}
        if not merged.get("starts_at") or datetime.fromisoformat(merged["starts_at"]) <= datetime.now(timezone.utc):
            raise HTTPException(status_code=422, detail="A schedule needs a starts_at in the future")
        _window_ok(merged)
        return await _transition(request, a, {**f, "status": "SCHEDULED", "scheduled_by": admin["user_id"],
                                              "updated_by": admin["user_id"]}, "announcements.schedule", _version(body),
                                 _reason(body, "schedule an announcement"))

    @router.post("/announcements/{ann_id}/publish")
    async def publish_announcement(request: Request, ann_id: str, body: Dict[str, Any] = Body(...),
                                   admin: dict = Depends(get_current_admin)):
        a = await _ann(ann_id)
        if a["status"] not in ("DRAFT", "SCHEDULED"):
            raise HTTPException(status_code=409, detail="Only a draft or a scheduled announcement can be published")
        return await _transition(request, a, {"status": "PUBLISHED", "published_by": admin["user_id"],
                                              "updated_by": admin["user_id"]}, "announcements.publish",
                                 _version(body), _reason(body, "publish an announcement"))

    @router.post("/announcements/{ann_id}/unpublish")
    async def unpublish_announcement(request: Request, ann_id: str, body: Dict[str, Any] = Body(...),
                                     admin: dict = Depends(get_current_admin)):
        a = await _ann(ann_id)
        to = body.get("to", "ARCHIVED")
        if to not in ("ARCHIVED", "DRAFT") or a["status"] not in ("SCHEDULED", "PUBLISHED"):
            raise HTTPException(status_code=409, detail="Only a scheduled or published announcement can be taken down")
        patch = {"status": to, "updated_by": admin["user_id"]}
        if to == "DRAFT":
            patch.update(scheduled_by=None, published_by=None)
        return await _transition(request, a, patch, "announcements.unpublish", _version(body),
                                 _reason(body, "take down an announcement"))

    # ===================================================================== games (read-only)
    @router.get("/games/catalogue")
    async def games_catalogue(admin: dict = Depends(get_current_admin)):
        import games as g
        return {"games": [{"id": gid, **{k: spec.get(k) for k in ("name", "tagline", "category", "availability",
                                                                   "difficulty_levels", "question_types",
                                                                   "estimated_minutes", "config", "scoring")}}
                          for gid, spec in g.GAME_REGISTRY.items()],
                "backlog": g.FUTURE_GAME_BACKLOG,
                "xp_policy": {"xp_awarded": 0, "fsrs_mastery_modified": False,
                              "note": "Games are practice: they award no XP and never change review scheduling "
                                      "(docs/GAMES_XP_POLICY_DECISION.md). Game scores are not XP."},
                "editable": False}

    @router.get("/games/guess-image")
    async def guess_image(issues_only: bool = False, admin: dict = Depends(get_current_admin)):
        import games as g
        path = Path(g.__file__).resolve().parent / "data" / "guess_image_catalogue.json"
        raw = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {"assets": []}
        root = Path(g.__file__).resolve().parent.parent
        known = ("CC BY", "CC BY-SA", "CC0", "Public domain", "public domain")
        out = []
        for a in raw.get("assets") or []:
            issues = []
            for f in ("licence", "attribution", "source_url", "creator", "sha256"):
                if not a.get(f):
                    issues.append(f"missing_{f}")
            if a.get("licence") and not str(a["licence"]).startswith(known):
                issues.append("unrecognised_licence")
            local = a.get("local_asset_path")
            file_state = "unknown"
            if local and (root / "frontend").exists():
                file_state = "present" if (root / local).exists() else "missing"
                if file_state == "missing":
                    issues.append("file_missing")
            if issues_only and not issues:
                continue
            out.append({k: a.get(k) for k in ("asset_id", "headword", "cefr", "category", "source", "source_url",
                                              "creator", "licence", "licence_url", "attribution", "retrieved_date")}
                       | {"issues": issues, "file": file_state})
        return {"version": raw.get("version"), "asset_count": len(raw.get("assets") or []), "assets": out,
                "with_issues": sum(1 for a in out if a["issues"])}

    async def _published_words():
        try:
            return await repo.find_published_words()
        except Exception:  # noqa: BLE001
            return []

    @router.get("/games/health")
    async def games_health(admin: dict = Depends(get_current_admin)):
        """Builds one validated payload per game from the published words, in memory. Writes nothing."""
        import games as g
        words = await _published_words()
        source = "published_words" if words else "fallback_word_bank"
        rows = []
        for gid in g.GAME_REGISTRY:
            try:
                payload, key = g.generate_validated_game_payload(gid, raw_words=words or None, seed=7)
                items = next((len(v) for v in payload.values() if isinstance(v, list)), None)
                rows.append({"game_id": gid, "ok": True, "items": items})
            except Exception as e:  # noqa: BLE001
                rows.append({"game_id": gid, "ok": False, "error": type(e).__name__})
        return {"word_source": source, "games": rows}

    @router.get("/games/daily-treasure-hunt/preview")
    async def dth_preview(request: Request, day: date = Query(..., alias="date"),
                          difficulty: str = Query("medium", pattern="^(easy|medium|hard)$"),
                          admin: dict = Depends(get_current_admin)):
        """The Daily Treasure Hunt for a UTC day, with its answers (games.preview). In memory only: no session,
        no challenge row, no XP."""
        import games as g
        today = datetime.now(timezone.utc).date()
        if abs((day - today).days) > 30:
            raise HTTPException(status_code=422, detail="Preview a day within 30 days of today")
        words = await _published_words()
        at = datetime(day.year, day.month, day.day, 12, tzinfo=timezone.utc)
        payload, key = g.generate_validated_game_payload("daily_treasure_hunt", difficulty=difficulty,
                                                         raw_words=words or None, now=at)
        await audit(request, required=False, action="games.preview", subject_type="game", subject_id="daily_treasure_hunt",
                    result="succeeded", details={"date": day.isoformat(), "difficulty": difficulty})
        return {"date": day.isoformat(), "difficulty": difficulty, "payload": payload, "answer_key": key,
                "writes": "none"}

    # ===================================================================== audit
    @router.get("/audit")
    async def audit_log(request: Request, source: Optional[str] = Query(None, pattern="^(admin|content|billing|ai|moderation|support)$"),
                        actor: Optional[str] = Query(None, max_length=128),
                        action: Optional[str] = Query(None, max_length=60, pattern=r"^[a-z0-9_.]+$"),
                        subject_type: Optional[str] = Query(None, max_length=40),
                        subject_id: Optional[str] = Query(None, max_length=200),
                        since: Optional[datetime] = None, until: Optional[datetime] = None,
                        offset: int = Query(0, ge=0, le=100_000), limit: int = Query(50, ge=1, le=200),
                        admin: dict = Depends(get_current_admin)):
        """The unified history (admin_audit_unified, migration 045), limited to the role's domains. Rows exist
        only for actions that were recorded: nothing is reconstructed."""
        c = ctx(request)
        domains = set(c.audit_domains())
        if source and source not in domains:
            raise HTTPException(status_code=403, detail={"code": "permission_required", "permission": "audit.read",
                                                         "message": "Your role cannot read this audit source."})
        super_admin = "super_admin" in c.roles
        wanted = [source] if source else sorted(domains | ({"admin"} if not super_admin else set()))
        if store.kind == "database":
            try:
                if super_admin:
                    rows = await store.list_audit(sources=wanted, actor=actor, action=action, subject_type=subject_type,
                                                  subject_id=subject_id, since=since.isoformat() if since else None,
                                                  until=until.isoformat() if until else None, offset=offset, limit=limit)
                else:
                    # Collect authorized rows before slicing so non-super_admin pages never shrink due to post-filtering.
                    collected: List[Dict[str, Any]] = []
                    need = offset + limit
                    cursor = 0
                    batch_size = min(200, max(limit * 2, 50))
                    max_scan = need + 2000
                    while len(collected) < need and cursor < max_scan:
                        batch = await store.list_audit(sources=wanted, actor=actor, action=action, subject_type=subject_type,
                                                       subject_id=subject_id, since=since.isoformat() if since else None,
                                                       until=until.isoformat() if until else None, offset=cursor, limit=batch_size)
                        if not batch:
                            break
                        for r in batch:
                            if r["source"] != "admin" or _domain_of_admin_action(r["action"]) in domains:
                                collected.append(r)
                        cursor += len(batch)
                        if len(batch) < batch_size:
                            break
                    rows = collected[offset:offset + limit]
            except AdminStoreUnavailable:
                raise HTTPException(status_code=503, detail="The audit log is unavailable (migration 045)")
        else:
            raw = await admin_store.list_audit(actor=actor, action=action, subject_type=subject_type,
                                               subject_id=subject_id, since=since.isoformat() if since else None,
                                               until=until.isoformat() if until else None, limit=max(offset + limit * 4, 200))
            mapped = [{"source": "admin", "source_id": str(r["id"]), "at": r["at"], "actor": r["actor_user_id"],
                       "action": r["action"], "subject_type": r["subject_type"], "subject_id": r.get("subject_id"),
                       "result": r["result"], "reason": r.get("reason"), "details": r.get("details")}
                      for r in raw]
            if not super_admin:
                mapped = [r for r in mapped if _domain_of_admin_action(r["action"]) in domains]
            rows = mapped[offset:offset + limit]
        return {"entries": rows, "offset": offset, "limit": limit, "sources": wanted,
                "note": "Only recorded actions appear. History before migration 045, or kept only in server logs, "
                        "is not shown."}

    # ===================================================================== admins and roles
    from admin_routes import is_admin_user
    from admin_store import RoleConflict

    async def _candidates() -> Dict[str, Optional[dict]]:
        """Every account that is, or could be, an administrator: ADMIN_ROLES and in-app entries, ADMIN_USER_IDS,
        and the accounts of ADMIN_EMAILS (at most 100 lookups)."""
        cfg = admin_rbac.role_config()
        ids = set(cfg.assignments)
        ids |= {e.strip() for e in os.environ.get("ADMIN_USER_IDS", "").split(",") if e.strip()}
        try:
            ids |= set(await admin_store.list_role_assignments()) if admin_rbac.in_app_roles_enabled() else set()
        except AdminStoreUnavailable:
            pass
        out: Dict[str, Optional[dict]] = {}
        for uid in sorted(ids)[:100]:
            out[uid] = await repo.get_user_by_id(uid)
        for email in sorted({e.strip().lower() for e in os.environ.get("ADMIN_EMAILS", "").split(",") if e.strip()})[:100]:
            u = await repo.get_user_by_email(email)
            if u and u.get("user_id") not in out:
                out[u["user_id"]] = u
        return out

    def _manage_block(c, uid: str, u: Optional[dict], env_roles) -> Optional[str]:
        """Why this administrator's in-app roles cannot be changed by the caller (None: they can)."""
        if not admin_rbac.in_app_roles_enabled():
            return "in_app_roles_disabled"
        if not c.has("admins.manage") or "super_admin" not in c.roles:
            return "permission_required"
        if uid == c.user_id:
            return "self_change_refused"
        if not u:
            return "no_account"
        if not is_admin_user(u):
            return "not_allowlisted"
        if "super_admin" in env_roles:
            return "managed_in_environment"
        return None

    @router.get("/admins")
    async def admins(request: Request, admin: dict = Depends(get_current_admin)):
        c = ctx(request)
        cfg = admin_rbac.role_config()
        app_state = "off"
        rows: Dict[str, Dict[str, Any]] = {}
        if admin_rbac.in_app_roles_enabled():
            try:
                rows = await admin_store.list_role_assignments()
                app_state = "ok"
            except AdminStoreUnavailable:
                app_state = "unavailable"
        app = admin_rbac.clean_app_assignments(rows)
        out = []
        for uid, u in (await _candidates()).items():
            env_roles = sorted(cfg.assignments.get(uid, frozenset()))
            app_roles = sorted(app.get(uid, frozenset()))
            row = rows.get(uid) or {}
            block = _manage_block(c, uid, u, env_roles)
            allowed = bool(u) and is_admin_user(u)
            out.append({"user_id": uid, "email": mask_email((u or {}).get("email")), "account_exists": bool(u),
                        "allowlisted": allowed, "environment_roles": env_roles, "app_roles": app_roles,
                        "roles": sorted(set(env_roles) | set(app_roles)) if allowed else [],
                        "app_version": int(row.get("version") or 0), "app_assigned_by": row.get("assigned_by"),
                        "app_updated_at": row.get("updated_at"), "manageable": block is None, "manage_block": block,
                        "source": "+".join(s for s, r in (("environment", env_roles), ("app", app_roles)) if r) or "none"})
        try:
            history = sorted(await admin_store.list_audit(action="roles.", limit=100)
                             + await admin_store.list_audit(action="admins.roles.", limit=100),
                             key=lambda r: r["at"], reverse=True)[:100]
        except AdminStoreUnavailable:
            history = []
        return {"admins": out, "diagnostics": {**admin_rbac.diagnostics(), "in_app_roles": app_state},
                "history": history,
                "management": {"enabled": admin_rbac.in_app_roles_enabled(), "store": app_state,
                               "can_manage": c.has("admins.manage") and "super_admin" in c.roles,
                               "assignable_roles": list(admin_rbac.APP_ASSIGNABLE_ROLES)},
                "managed_in": "environment+app" if admin_rbac.in_app_roles_enabled() else "environment",
                "note": "super_admin and every ADMIN_ROLES entry are set in the hosting environment and cannot be "
                        "changed here. In-app roles (ADMIN_IN_APP_ROLES=true, migration 047) add non-super_admin "
                        "roles to allowlisted administrators; each change is audited with actor, reason, before and "
                        "after. Environment changes are recorded when the backend observes them."}

    @router.put("/admins/{user_id}/roles")
    async def set_app_roles(request: Request, user_id: str, body: Dict[str, Any] = Body(...),
                            admin: dict = Depends(get_current_admin)):
        """Set the in-app roles of one allowlisted administrator (an empty list removes them). super_admin only,
        step-up (admins.manage), a reason, expected_version; never super_admin, never the caller's own roles."""
        c = ctx(request)
        if not admin_rbac.in_app_roles_enabled():
            raise HTTPException(status_code=409, detail={
                "code": "in_app_roles_disabled",
                "message": "In-app role management is off (ADMIN_IN_APP_ROLES). Roles are set in the environment."})
        if "super_admin" not in c.roles:
            raise HTTPException(status_code=403, detail={"code": "permission_required", "permission": "admins.manage",
                                                         "message": "Only a super_admin can change roles."})
        if user_id == c.user_id:
            raise HTTPException(status_code=403, detail={"code": "self_change_refused",
                                                         "message": "You cannot change your own roles."})
        roles = body.get("roles")
        if not isinstance(roles, list) or not all(isinstance(r, str) for r in roles) or len(set(roles)) != len(roles):
            raise HTTPException(status_code=422, detail="roles must be a list of distinct role names")
        if "super_admin" in roles:
            raise HTTPException(status_code=422, detail={
                "code": "super_admin_not_assignable",
                "message": "super_admin is assigned only in the hosting environment (ADMIN_ROLES)."})
        unknown = sorted(set(roles) - set(admin_rbac.APP_ASSIGNABLE_ROLES))
        if unknown:
            raise HTTPException(status_code=422, detail=f"unknown role(s): {unknown}")
        reason = _reason(body, "change an administrator's roles")
        expected = body.get("expected_version")
        if not isinstance(expected, int) or isinstance(expected, bool) or expected < 0:
            raise HTTPException(status_code=422, detail="expected_version is required (0 when there is no assignment)")
        target = await repo.get_user_by_id(user_id)
        env_roles = sorted(admin_rbac.role_config().assignments.get(user_id, frozenset()))
        block = _manage_block(c, user_id, target, env_roles)
        if block in ("no_account",):
            raise HTTPException(status_code=404, detail="User not found")
        if block == "not_allowlisted":
            raise HTTPException(status_code=422, detail={
                "code": "not_allowlisted",
                "message": "Only an allowlisted administrator (ADMIN_EMAILS / ADMIN_USER_IDS) can hold roles."})
        if block == "managed_in_environment":
            raise HTTPException(status_code=409, detail={
                "code": "managed_in_environment", "message": "A super_admin's roles are managed in the environment."})
        if block is not None:
            raise HTTPException(status_code=403, detail={"code": block, "message": "Role change refused."})
        try:
            cur = (await admin_store.list_role_assignments()).get(user_id) or {}
        except AdminStoreUnavailable:
            raise HTTPException(status_code=503, detail={
                "code": "store_unavailable",
                "message": "In-app roles need migration 047, which is not available. Nothing changed."})
        before = sorted(cur.get("roles") or [])
        if int(cur.get("version") or 0) != expected:
            raise HTTPException(status_code=409, detail="The roles changed meanwhile. Reload and try again.")
        new = sorted(roles)
        if new == before:
            return {"user_id": user_id, "app_roles": before, "version": expected, "changed": False}
        audit_fields = dict(action="admins.roles.update", subject_type="admin", subject_id=user_id, reason=reason,
                            before={"app_roles": before, "environment_roles": env_roles},
                            after={"app_roles": new, "environment_roles": env_roles})
        await audit_required(request, result="requested", **audit_fields)
        try:
            if new:
                saved = await admin_store.put_role_assignment(user_id, new, c.user_id, reason, expected)
                version = int(saved.get("version") or expected + 1)
            else:
                await admin_store.delete_role_assignment(user_id, expected)
                version = 0
        except RoleConflict:
            await audit(request, required=False, result="failed", details={"error": "conflict"}, **audit_fields)
            raise HTTPException(status_code=409, detail="The roles changed meanwhile. Reload and try again.")
        except AdminStoreUnavailable:
            await audit(request, required=False, result="failed", details={"error": "store_unavailable"}, **audit_fields)
            raise HTTPException(status_code=503, detail={"code": "store_unavailable",
                                                         "message": "The role store is unavailable. Nothing changed."})
        try:
            await admin_store.delete_user_grants(user_id)      # the role-map version changes for everyone as well
        except AdminStoreUnavailable:
            pass
        await audit(request, required=False, result="succeeded", **audit_fields)
        return {"user_id": user_id, "app_roles": new, "version": version, "changed": True,
                "note": "Every step-up grant ended with this change; re-authenticate before the next sensitive action."}

    @router.get("/admins/permissions")
    async def permissions(admin: dict = Depends(get_current_admin)):
        return {"permissions": admin_rbac.PERMISSIONS, "step_up": sorted(admin_rbac.STEP_UP_PERMISSIONS),
                "roles": {r: sorted(p) for r, p in admin_rbac.ROLES.items()}}

    # ===================================================================== Raman (aggregates only)
    @router.get("/raman/metrics")
    async def raman_metrics(admin: dict = Depends(get_current_admin)):
        import raman as _raman
        s = _raman.raman_store.list_feedback_summary()
        conv = _raman.raman_store.aggregate_conversation_counts()
        fb_total, fb_parts = suppress_partition(s["total"], {"helpful": s["helpful"], "not_helpful": s["not_helpful"]})
        cv_total, cv_modes = suppress_partition(conv["conversations"], conv["by_mode"])
        return {"feedback": {"total": fb_total, **fb_parts},
                "conversations": {"total": cv_total, "by_mode": cv_modes,
                                  "learners": small_count(conv["learners"])},
                "suppression": "Counts from 1 to 9 show as <10. When one count of a group is hidden, a second one is "
                               "withheld as well, so the hidden value cannot be worked out by subtraction.",
                "scope": "This server instance since its last start (Raman feedback is kept in memory).",
                "privacy": "Counts only. Conversations, messages and feedback comments are never available to "
                           "administrators (D-06).",
                "turn_metrics": {"available": False,
                                 "reason": "Per-turn aggregate events are not recorded until the Raman privacy review "
                                           "approves them (D-12)."}}
