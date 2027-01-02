"""Internal Admin API — server-side protected control center for the AI platform.

Every endpoint requires an admin session. Admin identity is a server-side email
allowlist (ADMIN_EMAILS) layered on the EXISTING custom auth system — no new
auth system, no client-only checks, no hard-coded password.

Mounted by server.py via build_admin_router(repo, get_current_user).
"""
from __future__ import annotations

import logging
import os
from datetime import datetime, timezone
import re
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Body, Depends, Header, HTTPException, Query, Request

# Refusal for publishing a rejected (archived) item: it returns to the queue only through an audited reopen.
ARCHIVED_NOT_PUBLISHABLE = "This item was rejected (archived). Reopen it for review before it can be published."

from ai import registry, router as ai_router, usage as ai_usage, state_store, jobs
from ai import budget as ai_budget, health as ai_health, benchmark_summary as ai_benchmark
from ai import monitor as ai_monitor, deployment as ai_deployment, state_backend as ai_state
from ai.gateway import gateway
from ai import protected_models
from ai.schemas import (
    RoutingUpdateBody, ModelToggleBody, BudgetUpdateBody, GenerateBody, RegenerateFieldBody,
    TranslateBody, RejectBody, ALL_TASKS, ModelStatus, MonitorSettingsBody, MonitorModelBody,
)
from ai.tasks import translation as t_translation
from ai.tasks import embeddings as t_embeddings
from ai.tasks import multimodal as t_multimodal
from ai.tasks import semantic_search as t_semantic
from ai import embedding_jobs
from ai import insights as ai_insights
from ai.errors import AIError
from content_validation import validate_word
from content_quality import publish_readiness, article_readiness, model_field_problems
from content_ingest import bulk_ingest
from vocab_schema import normalize_headword


def _admin_emails() -> set:
    raw = os.environ.get("ADMIN_EMAILS", "")
    return {e.strip().lower() for e in raw.split(",") if e.strip()}


def _admin_user_ids() -> set:
    """Optional second allowlist. Email ownership is not verified at sign-up, so a listed
    address that was never registered could be claimed by anyone; when ADMIN_USER_IDS
    is set, an administrator must match both lists."""
    raw = os.environ.get("ADMIN_USER_IDS", "")
    return {e.strip() for e in raw.split(",") if e.strip()}


def is_admin_user(user: dict) -> bool:
    email = (user.get("email") or "").strip().lower()
    if not email or email not in _admin_emails():
        return False
    ids = _admin_user_ids()
    if ids:
        if user.get("user_id") not in ids:
            logging.getLogger("vocabist").warning(
                "admin check denied: user_id %s not in ADMIN_USER_IDS allowlist",
                user.get("user_id"),
            )
            return False
        return True
    # When ADMIN_USER_IDS is unset, an explicitly unverified password account must not claim admin.
    if user.get("email_verified") is False and user.get("password_hash"):
        logging.getLogger("vocabist").warning(
            "admin check denied: email-listed account %s is not email_verified and ADMIN_USER_IDS is unset",
            user.get("user_id"),
        )
        return False
    return True


INSTANCE_SCOPE_NOTE = (
    "Per instance. The circuit breaker, the token-budget counters, the usage log and the model-health state of "
    "this response describe only the instance that served it; they are not shared between instances. "
    "Run a single backend instance for exact budgets and a single monitor scheduler (docs/ai/MONITORING.md).")
SHARED_SCOPE_NOTE = (
    "Shared. Settings, budgets (atomic reservations), usage, model runtime state, the circuit breaker and the "
    "model-health state are stored in PostgreSQL (migration 029) and are the same on every instance; settings "
    "reads are cached for up to 5 s.")


def scope_note() -> str:
    return SHARED_SCOPE_NOTE if ai_state.mode() == "database" else INSTANCE_SCOPE_NOTE


def admin_actor(admin: dict) -> str:
    """The audit actor of an admin change: the authenticated admin's user id from the session (get_current_admin),
    never a value supplied in a request body."""
    raw = str((admin or {}).get("user_id") or "")
    actor = re.sub(r"[^A-Za-z0-9_.:@+-]", "_", raw)[:128]
    return actor or "admin-unknown"


def install_ai_state_handlers(app) -> None:
    """HTTP mapping of the AI state errors: unavailable -> 503 (fail closed), conflict -> 409, invalid -> 400."""
    from fastapi.responses import JSONResponse

    async def unavailable(_request, exc: ai_state.StateUnavailable):
        return JSONResponse(status_code=503, content={"detail": {
            "message": "AI settings and budgets are unavailable right now, so AI features are paused. Try again shortly.",
            "code": "ai_state_unavailable", "reason": exc.reason}})

    async def conflict(_request, exc: ai_state.StateConflict):
        return JSONResponse(status_code=409, content={"detail": {
            "message": "This setting was changed meanwhile. Reload and try again.", "code": "ai_state_conflict",
            "reason": str(exc)[:200]}})

    async def invalid(_request, exc: ai_state.StateInvalid):
        return JSONResponse(status_code=400, content={"detail": {"message": str(exc)[:200], "code": "ai_state_invalid"}})

    app.add_exception_handler(ai_state.StateUnavailable, unavailable)
    app.add_exception_handler(ai_state.StateConflict, conflict)
    app.add_exception_handler(ai_state.StateInvalid, invalid)


def validate_import_setting(key: str, value: Dict[str, Any]) -> Optional[str]:
    """Why an imported setting is refused (None = acceptable): the rules of the admin write routes (PUT routing,
    POST model toggle, PUT budgets, PUT monitor settings), applied to captured values before they are saved."""
    kind, _, name = key.partition(":")
    if not re.fullmatch(r"[a-z0-9][a-z0-9._:-]{0,95}", name or ""):
        return "invalid name"
    if kind == "routing":
        if name not in ALL_TASKS:
            return "unknown task"
        chain = value.get("chain")
        if not isinstance(chain, list) or len(chain) > 12 or not all(isinstance(k, str) for k in chain):
            return "chain must be a list of at most 12 model keys"
        if [k for k in chain if not ai_router.capability_valid(name, k)]:
            return "a model lacks the required capability (or is unknown)"
        if [k for k in chain if ai_router.is_retired(k)]:
            return "a model is retired by its provider"
        problems = ai_router.validate_chain(name, chain) if (chain or value.get("enabled", True)) else []
        return "; ".join(problems)[:200] if problems else None
    if kind == "model":
        spec = registry.get_model(name)
        if not spec:
            return "unknown model"
        if value.get("enabled") is True and (spec.retired or spec.routing_blockers):
            return "model is retired or blocked and cannot be enabled"
        return None
    if kind == "budget":
        if name not in ALL_TASKS:
            return "unknown task"
        n = value.get("daily_tokens")
        if not isinstance(n, int) or isinstance(n, bool) or not 1 <= n <= ai_budget.MAX_DAILY_TOKENS:
            return f"daily_tokens must be an integer from 1 to {ai_budget.MAX_DAILY_TOKENS}"
        return None
    if kind == "monitor":
        allowed = ("enabled", "default_interval_s") if name == "global" else ("enabled", "interval_s")
        if name != "global":
            mk = name[6:] if name.startswith("model:") else ""
            spec = registry.get_model(mk)
            if not spec:
                return "unknown model"
            if not ai_monitor.monitorable(spec):
                return "this model is retired or blocked and is not monitored"
        if not value or set(value) - set(allowed):
            return f"only {', '.join(allowed)} may be set"
        if "enabled" in value and not isinstance(value["enabled"], bool):
            return "enabled must be true or false"
        for f in ("default_interval_s", "interval_s"):
            if f in value and value[f] not in ai_monitor.INTERVALS:
                return f"interval must be one of {list(ai_monitor.INTERVALS)} seconds"
        return None
    return "unknown setting kind"


def _with_versions(rows, cfg, prefix: str, field: str = "task"):
    meta = (cfg or {}).get("_meta") or {}
    for r in rows:
        m = meta.get(f"{prefix}:{r.get(field)}") or {}
        r["version"] = int(m.get("version") or 0)
        r["updated_by"] = m.get("updated_by")
        r["updated_at"] = m.get("updated_at")
    return rows


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _next_utc_midnight() -> str:
    from datetime import timedelta
    now = datetime.now(timezone.utc)
    return (now.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)).isoformat()


async def _budget_rows(cfg):
    """Every admin-settable task, plus the model-health monitor's own budget (read-only here: environment
    MONITOR_DEFAULT_DAILY_TOKENS / AI_TOKEN_BUDGET_MODEL_HEALTH_CHECK or its built-in default)."""
    rows = await ai_budget.status(cfg, list(ALL_TASKS) + [ai_monitor.MONITOR_TASK],
                                  defaults={ai_monitor.MONITOR_TASK: ai_monitor.default_daily_tokens()})
    for r in rows:
        r["editable"] = r["task"] in ALL_TASKS
        if not r.get("source") and r.get("daily_limit") is None:
            r["source"] = "none"
    return rows


HUMAN_REVIEWED_REFUSED = ("human_reviewed is set only by a person publishing with reviewed: true "
                          "(POST .../publish); it cannot be edited directly (SEC-06)")
BULK_MAX = 100


def _audit_log_line(action: str, admin: dict, subject: Optional[str], **details) -> None:
    """SEC-07: a structured log line for admin actions that have no audit table of their own yet."""
    import json as _json
    logging.getLogger("vocabist.admin").info("admin action %s", _json.dumps(
        {"action": action, "actor": (admin or {}).get("user_id"), "subject": subject,
         "details": {k: v for k, v in details.items() if v is not None}}, default=str, sort_keys=True))


def _public_validation(v: Dict[str, Any]) -> Dict[str, Any]:
    """Validation result for an error response: codes and messages only. normalized_data is
    the whole record (with datetimes, so not JSON-serialisable) and is never needed there."""
    return {k: val for k, val in (v or {}).items() if k != "normalized_data"}


def _forbidden(code: str, message: str, **extra) -> HTTPException:
    return HTTPException(status_code=403, detail={"code": code, "message": message, **extra})


_OBSERVED_ROLE_MAPS: set = set()


async def observe_role_map(store, ctx_version: str) -> None:
    """D-10: compare the effective role map with the last persisted snapshot and record each difference.

    Runs once per process for each role-map version. It records what the backend can observe: previous and new
    roles per administrator, the detection time, source "environment", the deployment revision when the platform
    provides one, and actor "unknown (environment)". It cannot see who edited ADMIN_ROLES, misses a change that
    is reverted between two observations, and records detection time, not change time (blueprint D-10).
    Best effort: an unavailable store is logged, and the next process tries again."""
    import admin_rbac
    import admin_store
    if ctx_version in _OBSERVED_ROLE_MAPS:
        return
    # claimed before the first await: concurrent first requests of a process must not each record the change
    _OBSERVED_ROLE_MAPS.add(ctx_version)
    cfg = admin_rbac.role_config()
    current = {u: sorted(r) for u, r in cfg.assignments.items()}
    try:
        last = await store.last_role_snapshot()
    except admin_store.AdminStoreUnavailable:
        logging.getLogger("vocabist.admin").warning(
            "role map observed without a persisted snapshot (admin store unavailable): version=%s admins=%s",
            cfg.fingerprint, len(current))
        _OBSERVED_ROLE_MAPS.add(ctx_version)
        return
    previous = ((last or {}).get("after") or {}).get("assignments") if last else None
    if last and (last.get("details") or {}).get("role_map_version") == cfg.fingerprint:
        _OBSERVED_ROLE_MAPS.add(ctx_version)
        return
    revision = os.environ.get("K_REVISION") or os.environ.get("RENDER_GIT_COMMIT") or None
    common = dict(actor_user_id="unknown (environment)", actor_roles=[], source="environment",
                  role_map_version=cfg.fingerprint)
    details = {"role_map_version": cfg.fingerprint, "previous_role_map_version":
               (last or {}).get("details", {}).get("role_map_version") if last else None,
               "deployment_revision": revision, "complete_history": False,
               "note": "Detected at startup; intermediate changes between observations cannot be reconstructed."}
    try:
        prev = previous or {}
        for uid in sorted(set(prev) | set(current)):
            if prev.get(uid) != current.get(uid):
                await admin_store.audit(store, required=False, action="roles.changed", subject_type="admin",
                                        subject_id=uid, result="observed", before={"roles": prev.get(uid) or []},
                                        after={"roles": current.get(uid) or []}, details=details, **common)
        await admin_store.audit(store, required=False, action="roles.snapshot", subject_type="role_map",
                                subject_id=cfg.fingerprint, result="observed",
                                before={"assignments": previous} if previous is not None else None,
                                after={"assignments": current}, details={**details, "problems": list(cfg.problems)},
                                **common)
    finally:
        _OBSERVED_ROLE_MAPS.add(ctx_version)


def build_admin_router(repo, get_current_user):
    import admin_rbac
    import admin_store
    import admin_stepup
    import rate_limit

    router = APIRouter(prefix="/api/admin")
    store = admin_store.store_for(repo)

    async def _admin_user(request: Request) -> dict:
        user = await get_current_user(request)
        if not is_admin_user(user):
            raise HTTPException(status_code=403, detail="Admin access required")
        return user

    async def _require_step_up(ctx, session, permission: str) -> None:
        try:
            until = await admin_stepup.grant_valid(store, ctx, session)
        except admin_store.AdminStoreUnavailable:
            raise HTTPException(status_code=503, detail={
                "code": "step_up_unavailable",
                "message": "Re-authentication is unavailable right now (admin store, migration 045). Try again later."})
        if not until:
            raise _forbidden("step_up_required", "Confirm your identity to continue.", permission=permission)
        ctx.step_up_until = until

    async def get_current_admin(request: Request) -> dict:
        """Every admin route: administrator identity, the 12-hour admin session limit, the route's permission
        (admin_rbac.ROUTE_PERMISSIONS, fail closed for an unmapped route) and, where the permission needs it,
        a step-up grant for this session. Enforced for every client: admin web, Expo admin or a direct call."""
        user = await _admin_user(request)
        session = getattr(request.state, "session", None)
        if not admin_rbac.session_age_ok(session):
            raise HTTPException(status_code=401, detail={
                "code": "admin_session_expired",
                "message": "Your admin session has ended. Sign in again to continue."})
        ctx = await admin_rbac.context_for_async(user, store)
        ctx.session = session
        request.state.admin_ctx = ctx
        await observe_role_map(store, ctx.role_map_version)
        route = request.scope.get("route")
        key = (request.method.upper(), getattr(route, "path", None))
        if key in admin_rbac.ADMIN_ONLY_ROUTES:
            return user
        perm = admin_rbac.ROUTE_PERMISSIONS.get(key)
        if perm is None:
            raise _forbidden("route_not_permitted", "This admin route has no permission assigned.")
        if not ctx.has(perm):
            raise _forbidden("permission_required", "Your role does not include this action.", permission=perm)
        if perm in admin_rbac.STEP_UP_PERMISSIONS:
            await _require_step_up(ctx, session, perm)
        if key[0] != "GET":
            for guard in router.admin_deps["mutation_guards"]:
                await guard(request, key)
        return user

    async def require_extra_permission(request: Request, perm: str) -> None:
        """A second permission decided by the request's content (for example a protected model)."""
        ctx = getattr(request.state, "admin_ctx", None)
        if ctx is None or not ctx.has(perm):
            raise _forbidden("permission_required", "Your role does not include this action.", permission=perm)
        if perm in admin_rbac.STEP_UP_PERMISSIONS:
            await _require_step_up(ctx, ctx.session, perm)

    def _ctx(request: Request):
        return getattr(request.state, "admin_ctx", None)

    async def _protected_change(request: Request, reason: Optional[str], what: str) -> str:
        """D-11: a change to a protected model needs ai.protected (with step-up) and a reason."""
        await require_extra_permission(request, "ai.protected")
        text = str(reason or "").strip()
        if not 3 <= len(text) <= 500:
            raise HTTPException(status_code=422, detail={
                "code": "reason_required",
                "message": f"A reason (3-500 characters) is required to {what}: it is a protected model."})
        return text

    async def _admin_audit(request: Request, *, required: bool, **fields):
        ctx = _ctx(request)
        return await admin_store.audit(
            store, required=required, actor_user_id=ctx.user_id if ctx else "unknown",
            actor_roles=sorted(ctx.roles) if ctx else [], role_map_version=ctx.role_map_version if ctx else None,
            request_id=request.headers.get("X-Request-Id"), **fields)

    async def _audit_required(request: Request, **fields):
        try:
            return await _admin_audit(request, required=True, **fields)
        except admin_store.AdminStoreUnavailable:
            raise HTTPException(status_code=503, detail={
                "code": "audit_unavailable",
                "message": "This action needs the admin audit log, which is unavailable (migration 045). Nothing changed."})

    router.admin_deps = {"store": store, "get_current_admin": get_current_admin, "audit": _admin_audit,
                    "audit_required": _audit_required, "require_extra_permission": require_extra_permission,
                    "mutation_guards": []}

    # ------------------------------------------------------------------ #
    # whoami: identity, roles, permissions, admin session and step-up state
    # ------------------------------------------------------------------ #
    @router.get("/me")
    async def admin_me(request: Request, user: dict = Depends(get_current_user)):
        if not is_admin_user(user):
            return {"is_admin": False, "email": user.get("email")}
        session = getattr(request.state, "session", None)
        ctx = await admin_rbac.context_for_async(user, store)
        exp = admin_rbac.admin_session_expires_at(session)
        step_up_until = None
        try:
            step_up_until = await admin_stepup.grant_valid(store, ctx, session) if session else None
        except admin_store.AdminStoreUnavailable:
            step_up_until = None
        diag = admin_rbac.diagnostics()
        return {
            "is_admin": True, "email": user.get("email"), "user_id": user.get("user_id"),
            "roles": sorted(ctx.roles), "permissions": sorted(ctx.permissions),
            "step_up_permissions": sorted(admin_rbac.STEP_UP_PERMISSIONS & ctx.permissions),
            "admin_session_active": admin_rbac.session_age_ok(session),
            "session_expires_at": exp.isoformat() if exp else None,
            "step_up_until": step_up_until,
            "step_up_methods": [m for m, ok in (("password", bool(user.get("password_hash"))),
                                                ("google", bool(admin_stepup.linked_google_subject(
                                                    str(user.get("user_id") or "")) and admin_stepup.google_client_ids())))
                                if ok],
            "role_map_version": ctx.role_map_version,
            "role_sources": {"environment": ctx.extra.get("env_roles", []), "app": ctx.extra.get("app_roles", [])},
            "in_app_roles": ctx.extra.get("in_app_roles", "off"),
            "configuration_problems": (
                (["This administrator has no role in ADMIN_ROLES, so it holds no permission. "
                  "A super_admin adds the role in the hosting environment (blueprint section 8.1.1)."]
                 if not ctx.roles else []) + (diag["problems"] if "super_admin" in ctx.roles else [])),
            "audit_store": store.kind,
        }

    # ------------------------------------------------------------------ #
    # STEP-UP (D-04, D-09, OI-01): re-authenticate for this session
    # ------------------------------------------------------------------ #
    @router.get("/step-up/nonce")
    async def step_up_nonce(request: Request, admin: dict = Depends(get_current_admin)):
        session = getattr(request.state, "session", None) or {}
        return {"nonce": admin_stepup.new_nonce(session.get("session_token", "")),
                "expires_in": admin_stepup.NONCE_MAX_AGE_S}

    @router.post("/step-up")
    async def step_up(request: Request, body: Dict[str, Any] = Body(...), admin: dict = Depends(get_current_admin)):
        ctx = _ctx(request)
        session = getattr(request.state, "session", None)
        if not session or not session.get("session_token"):
            raise HTTPException(status_code=401, detail={"code": "admin_session_expired", "message": "Sign in again."})
        method = str((body or {}).get("method") or "password")
        ip = rate_limit.client_ip(request)
        for name, key in (("admin_step_up_fail", ctx.user_id), ("admin_step_up_fail_ip", ip)):
            retry = await rate_limit.blocked_for(repo, name, key)
            if retry is not None:
                raise HTTPException(status_code=429, headers={"Retry-After": str(retry)},
                                    detail={"code": "step_up_rate_limited",
                                            "message": "Too many attempts. Try again later."})

        async def refuse(code: str, message: str):
            for name, key in (("admin_step_up_fail", ctx.user_id), ("admin_step_up_fail_ip", ip)):
                await rate_limit.record(repo, name, key)
            await _admin_audit(request, required=False, action="step_up.attempt", subject_type="session",
                         subject_id=None, result="refused", details={"method": method, "code": code})
            raise HTTPException(status_code=403,
                                detail={"code": code, "message": message})

        if method == "password":
            pw = (body or {}).get("password")
            if not admin.get("password_hash"):
                await refuse("no_password", "This account has no password. Use Google re-authentication.")
            if not isinstance(pw, str) or not pw or len(pw) > 1024:
                await refuse("wrong_password", "Enter your password.")
            from passwords import verify_password_async
            if not await verify_password_async(pw, admin.get("password_hash")):
                await refuse("wrong_password", "That password is not correct.")
        elif method == "google":
            claims: Dict[str, Any] = {}
            try:
                claims = await admin_stepup.verify_google_token(str((body or {}).get("id_token") or ""), user=admin,
                                                                session_token_hash=session["session_token"])
            except admin_stepup.StepUpError as e:
                await refuse(e.code, e.message)
            try:
                # each step-up nonce works once: a replayed token (same nonce) is refused
                await rate_limit.consume(repo, "admin_step_up_nonce", str(claims.get("nonce") or ""))
            except HTTPException:
                await refuse("google_replayed", "This Google sign-in was already used. Sign in with Google again.")
        else:
            raise HTTPException(status_code=422, detail="method must be password or google")
        grant = admin_stepup.make_grant(ctx, session, method)
        try:
            await store.put_grant(grant)
        except admin_store.AdminStoreUnavailable:
            raise HTTPException(status_code=503, detail={
                "code": "step_up_unavailable",
                "message": "Re-authentication is unavailable right now (admin store, migration 045)."})
        try:
            await _admin_audit(request, required=True, action="step_up.granted", subject_type="session",
                         subject_id=None, result="succeeded",
                         details={"method": method, "expires_at": grant["expires_at"]})
        except admin_store.AdminStoreUnavailable:
            await store.delete_grant(grant["session_token"])
            raise HTTPException(status_code=503, detail={"code": "audit_unavailable",
                                                         "message": "The audit log is unavailable; no grant was issued."})
        return {"step_up_until": grant["expires_at"], "method": method}

    # ------------------------------------------------------------------ #
    # ENTITLEMENTS (migration 016): grants, revocations, history. Admin only;
    # the acting administrator's user id is recorded with every change.
    # ------------------------------------------------------------------ #
    def _entitlements_supported():
        if not getattr(repo, "ENTITLEMENT_GRANTS", False):
            raise HTTPException(status_code=501, detail="Entitlement grants need the PostgreSQL backend")

    async def _target_user(body: dict) -> dict:
        uid = (body.get("user_id") or "").strip()
        email = (body.get("email") or "").strip().lower()
        u = await repo.get_user_by_id(uid) if uid else (await repo.get_user_by_email(email) if email else None)
        if not u:
            raise HTTPException(status_code=404, detail="User not found")
        return u

    @router.post("/entitlements/grant")
    async def grant_entitlement(request: Request, body: dict, admin: dict = Depends(get_current_admin)):
        _entitlements_supported()
        try:
            days = int(body.get("days"))
        except (TypeError, ValueError):
            raise HTTPException(status_code=422, detail="days must be a whole number (1-366)")
        reason = str(body.get("reason") or "").strip()
        if not 1 <= days <= 366:
            raise HTTPException(status_code=422, detail="days must be 1-366")
        if not 3 <= len(reason) <= 500:
            raise HTTPException(status_code=422, detail="A reason (3-500 characters) is required")
        u = await _target_user(body)
        await _audit_required(request, action="entitlements.grant", subject_type="user", subject_id=u["user_id"],
                              result="requested", reason=reason, details={"days": days})
        try:
            r = await repo.admin_grant_entitlement(u["user_id"], admin["user_id"], days, reason)
        except Exception as e:
            await _admin_audit(request, required=False, action="entitlements.grant", subject_type="user",
                         subject_id=u["user_id"], result="failed", reason=reason, details={"error": type(e).__name__})
            raise
        await _admin_audit(request, required=False, action="entitlements.grant", subject_type="user", subject_id=u["user_id"],
                     result="succeeded", reason=reason, after={"days": days, "pro_until": (r or {}).get("pro_until")})
        return {"user_id": u["user_id"], **r}

    @router.post("/entitlements/revoke")
    async def revoke_entitlement(request: Request, body: dict, admin: dict = Depends(get_current_admin)):
        _entitlements_supported()
        reason = str(body.get("reason") or "").strip()
        if not 3 <= len(reason) <= 500:
            raise HTTPException(status_code=422, detail="A reason (3-500 characters) is required")
        u = await _target_user(body)
        await _audit_required(request, action="entitlements.revoke", subject_type="user", subject_id=u["user_id"],
                              result="requested", reason=reason)
        try:
            r = await repo.admin_revoke_entitlement(u["user_id"], admin["user_id"], reason)
        except Exception as e:
            await _admin_audit(request, required=False, action="entitlements.revoke", subject_type="user",
                         subject_id=u["user_id"], result="failed", reason=reason, details={"error": type(e).__name__})
            raise
        await _admin_audit(request, required=False, action="entitlements.revoke", subject_type="user",
                     subject_id=u["user_id"], result="succeeded", reason=reason)
        return {"user_id": u["user_id"], **r}

    @router.get("/entitlements/{user_id}")
    async def entitlement_history(request: Request, user_id: str, admin: dict = Depends(get_current_admin)):
        _entitlements_supported()
        u = await repo.get_user_by_id(user_id)
        if not u:
            raise HTTPException(status_code=404, detail="User not found")
        hist = await repo.get_entitlement_history(user_id)
        ctx = _ctx(request)
        full = bool(ctx and ctx.has("billing.read"))
        if not full:
            # OI-05: support sees what it needs to explain an entitlement, not who granted it or event payloads
            hist = {"grants": [{k: g.get(k) for k in ("created_at", "days", "pro_until", "revoked_at", "reason")}
                               for g in hist.get("grants") or []],
                    "audit": [{"action": a.get("action"), "created_at": a.get("created_at"),
                               "actor_type": "provider" if str(a.get("action", "")).startswith("provider")
                               else ("system" if a.get("action") == "expired" else "admin")}
                              for a in hist.get("audit") or []]}
            await _admin_audit(request, required=False, action="billing.viewed", subject_type="user", subject_id=user_id,
                         result="succeeded", details={"view": "entitlements", "redacted": True})
        from entitlements import effective_tier
        from datetime import datetime as _dt, timezone as _tz
        return {"user_id": user_id, "tier": effective_tier(u, _dt.now(_tz.utc)), "pro_until": u.get("pro_until"),
                "redacted": not full, **hist}

    # ------------------------------------------------------------------ #
    # DASHBOARD
    # ------------------------------------------------------------------ #
    @router.get("/dashboard")
    async def dashboard(admin: dict = Depends(get_current_admin)):
        vocab = {
            "total": await repo.count_collection("words"),
            "published": await repo.count_words_by_status("PUBLISHED"),
            "review": await repo.count_words_by_status("REVIEW"),
            "draft": await repo.count_words_by_status("DRAFT"),
            "archived": await repo.count_words_by_status("ARCHIVED"),
            "ai_generated": await repo.count_words_by_provenance("AI_GENERATED"),
        }
        cfg = await state_store.load_config()
        cfg_models = cfg.get("models", {})
        providers = [registry.merge_state(s, cfg_models) for s in registry.all_models()]
        usage_agg = await ai_usage.aggregate()
        try:
            all_jobs = await jobs.list_job_views(repo, limit=100)
        except Exception:  # noqa: BLE001 - the dashboard must render without the job store
            all_jobs = []
        job_summary = {
            "total": len(all_jobs),
            "running": sum(1 for j in all_jobs if j.get("status") == "RUNNING"),
            "completed": sum(1 for j in all_jobs if j.get("status") == "COMPLETED"),
            "partial": sum(1 for j in all_jobs if j.get("status") == "PARTIAL"),
            "failed": sum(1 for j in all_jobs if j.get("status") == "FAILED"),
        }
        return {
            "vocabulary": vocab,
            "ai": usage_agg,
            "providers": providers,
            "jobs": job_summary,
            "nvidia_configured": registry.provider_has_key("nvidia"),
        }

    # ------------------------------------------------------------------ #
    # AI — PROVIDERS / MODELS
    # ------------------------------------------------------------------ #
    @router.get("/ai/providers")
    async def ai_providers(admin: dict = Depends(get_current_admin)):
        cfg = await state_store.load_config()
        cfg_models = cfg.get("models", {})
        models = [registry.merge_state(s, cfg_models) for s in registry.all_models()]
        by_provider: Dict[str, Dict[str, Any]] = {}
        for m in models:
            p = m["provider"]
            bucket = by_provider.setdefault(p, {
                "provider": p,
                "configured": registry.provider_has_key(p),
                "models": [],
            })
            bucket["models"].append(m)
        for bucket in by_provider.values():
            ms = bucket["models"]
            live = [m for m in ms if m["lifecycle"] != "retired"]
            seen = [m["last_success"] for m in ms if m.get("last_success")]
            bucket.update({
                # host only: never a key, never a path with credentials
                "endpoints": registry.provider_endpoints(bucket["provider"]),
                "capabilities": sorted({c for m in live for c in m["capabilities"]}),
                "status": ("UNAVAILABLE" if not bucket["configured"] else
                           "AVAILABLE" if any(m["status"] == "AVAILABLE" for m in live) else "UNKNOWN"),
                "last_health_check": max(seen) if seen else None,
                "models_active": sum(1 for m in ms if m["lifecycle"] == "active" and m["enabled"]),
                "models_experimental": sum(1 for m in ms if m["lifecycle"] == "experimental"),
                "models_retired": sum(1 for m in ms if m["lifecycle"] == "retired"),
            })
        return {"providers": list(by_provider.values())}

    @router.get("/providers/readiness")
    async def providers_readiness(admin: dict = Depends(get_current_admin)):
        """Which external providers are configured (setting names only, never values)."""
        import provider_readiness
        return provider_readiness.admin_readiness()

    @router.get("/ai/models")
    async def ai_models(admin: dict = Depends(get_current_admin)):
        cfg = await state_store.load_config()
        cfg_models = cfg.get("models", {})
        meta = cfg.get("_meta") or {}
        models = [registry.merge_state(s, cfg_models) for s in registry.all_models()]
        try:
            health_state = (await state_store.load_monitor_state()).get("models", {})
        except ai_state.StateUnavailable:
            health_state = {}
        for m in models:
            m["settings_version"] = int((meta.get(f"model:{m['key']}") or {}).get("version") or 0)
            rec = health_state.get(m["key"]) or {}
            d = m.get("diagnosis") or {}
            # per-task quarantines (router.TASK_QUARANTINE): the model is never routed to these tasks
            m["quarantined_tasks"] = {t: r for t, q in ai_router.TASK_QUARANTINE.items()
                                      for k, r in q.items() if k == m["key"]}
            m["protected"] = protected_models.is_protected(m["key"])
            if rec.get("status") and rec.get("status") != "UNKNOWN" and not d.get("retired"):
                d["monitor_status"] = rec.get("status")
                d["healthy"] = rec.get("status") == "AVAILABLE"
                d["monitor_last_checked"] = rec.get("last_checked")
                d["monitor_error"] = rec.get("last_error") or ""
        return {"models": models, "state_backend": ai_state.info(),
                "counts": {"active": sum(1 for m in models if not m.get("retired")),
                           "retired": sum(1 for m in models if m.get("retired"))}}

    @router.post("/ai/models/{key}/toggle")
    async def toggle_model(request: Request, key: str, body: ModelToggleBody, admin: dict = Depends(get_current_admin)):
        if not registry.get_model(key):
            raise HTTPException(status_code=404, detail="Unknown model")
        if not body.enabled and protected_models.is_protected(key):
            reason = await _protected_change(request, body.reason, f"disable {key}")
            cfg_now = await state_store.load_config()
            unsafe = protected_models.tasks_without_fallback(cfg_now, disabled={key})
            if unsafe:
                raise HTTPException(status_code=409, detail={
                    "code": "no_safe_fallback", "tasks": unsafe,
                    "message": "Disabling this protected model would leave these tasks without an available model."})
            await _audit_required(request, action="ai.protected.disable", subject_type="model", subject_id=key,
                         result="requested", reason=reason)
        if body.enabled and registry.get_model(key).retired:
            raise HTTPException(status_code=409, detail=f"Model '{key}' is retired by its provider")
        if body.enabled and registry.get_model(key).routing_blockers:
            raise HTTPException(status_code=409, detail=f"Model '{key}' cannot be enabled: "
                                + "; ".join(registry.get_model(key).routing_blockers))
        await state_store.set_model_enabled(key, body.enabled, actor=admin_actor(admin),
                                            expected_version=body.expected_version)
        logging.getLogger("vocabist.admin").info("ai model toggled: model=%s enabled=%s by admin=%s",
                                                 key, body.enabled, admin.get("user_id"))
        cfg = await state_store.load_config()
        out = registry.merge_state(registry.get_model(key), cfg.get("models", {}))
        out["settings_version"] = int(((cfg.get("_meta") or {}).get(f"model:{key}") or {}).get("version") or 0)
        return out

    @router.post("/ai/models/{key}/ping")
    async def ping_model(key: str, admin: dict = Depends(get_current_admin)):
        await rate_limit.consume(repo, "admin_ai", admin["user_id"])
        if not registry.get_model(key):
            raise HTTPException(status_code=404, detail="Unknown model")
        return await gateway.ping(key)

    # ------------------------------------------------------------------ #
    # AI — ROUTING
    # ------------------------------------------------------------------ #
    @router.get("/ai/routing")
    async def get_routing(admin: dict = Depends(get_current_admin)):
        cfg = await state_store.load_config()
        return {"routing": _with_versions(ai_router.routing_view(cfg), cfg, "routing"), "tasks": ALL_TASKS,
                "stale": bool(cfg.get("_stale")), "state_backend": ai_state.info()}

    @router.put("/ai/routing")
    async def put_routing(request: Request, body: RoutingUpdateBody, admin: dict = Depends(get_current_admin)):
        if body.task not in ALL_TASKS:
            raise HTTPException(status_code=400, detail="Unknown task")
        invalid = [k for k in body.chain if not ai_router.capability_valid(body.task, k)]
        if invalid:
            raise HTTPException(
                status_code=400,
                detail=f"Models {invalid} lack the required capability for {body.task}",
            )
        retired = [k for k in body.chain if ai_router.is_retired(k)]
        if retired:
            raise HTTPException(status_code=400, detail=f"Models {retired} are retired by their provider")
        # {"chain": [], "enabled": false} clears an override (the task goes back to its default chain);
        # every other write is validated in full, so a bad override is refused now, not dropped at read time
        problems = ai_router.validate_chain(body.task, body.chain) if (body.chain or body.enabled) else []
        if problems:
            raise HTTPException(status_code=400, detail="; ".join(problems))
        cfg_now = await state_store.load_config()
        current_chain = next((r.get("chain") or [] for r in ai_router.routing_view(cfg_now) if r.get("task") == body.task), [])
        # clearing an override ({"chain": []}) returns the task to its default chain
        new_effective = list(body.chain) if body.chain else list(ai_router.DEFAULT_ROUTING.get(body.task, []))
        touched = protected_models.routing_change_touches_protected(current_chain, new_effective)
        if touched:
            reason = await _protected_change(request, body.reason, f"routing {body.task}")
            unsafe = protected_models.tasks_without_fallback(cfg_now, chains={body.task: new_effective})
            if unsafe:
                raise HTTPException(status_code=409, detail={
                    "code": "no_safe_fallback", "tasks": unsafe,
                    "message": "This routing change would leave the task without an available model."})
            await _audit_required(request, action="ai.protected.routing", subject_type="task", subject_id=body.task,
                         result="requested", reason=reason, before={"chain": current_chain}, after={"chain": body.chain},
                         details={"protected": touched})
        await state_store.set_routing(body.task, body.chain, body.enabled, actor=admin_actor(admin),
                                      expected_version=body.expected_version)
        logging.getLogger("vocabist.admin").info(
            "ai routing changed: task=%s chain=%s enabled=%s by admin=%s",
            body.task, body.chain, body.enabled, admin.get("user_id"))
        cfg = await state_store.load_config()
        return {"routing": _with_versions(ai_router.routing_view(cfg), cfg, "routing")}

    # ------------------------------------------------------------------ #
    # AI — USAGE
    # ------------------------------------------------------------------ #
    @router.get("/ai/usage")
    async def ai_usage_view(admin: dict = Depends(get_current_admin)):
        return await ai_usage.aggregate()

    # ------------------------------------------------------------------ #
    # AI — BENCHMARK EVIDENCE, HEALTH, BUDGETS (read-only except budgets)
    # ------------------------------------------------------------------ #
    @router.get("/ai/benchmark")
    async def ai_benchmark_view(admin: dict = Depends(get_current_admin)):
        """The committed Phase 1 benchmark evidence (ai/benchmark_summary.json): run, date and per-model
        results. Read-only; nothing here triggers a benchmark or calls a provider."""
        doc = ai_benchmark.load()
        return {"run": ai_benchmark.run_info(), "models": doc.get("models", {}),
                "registry_keys": doc.get("registry_keys", {}), "closure": doc.get("closure")}

    @router.get("/ai/health")
    async def ai_health_view(admin: dict = Depends(get_current_admin)):
        """Circuit-breaker state per model plus the persisted last status, success and latency."""
        cfg = await state_store.load_config()
        cfg_models = cfg.get("models", {})
        rows = []
        circuits = {c["model"]: c for c in await ai_health.snapshot_async()}
        for spec in registry.all_models():
            if spec.retired:
                continue
            m = registry.merge_state(spec, cfg_models)
            rows.append({"model": spec.key, "display_name": spec.display_name, "status": m["status"],
                         "lifecycle": m["lifecycle"], "last_success": m["last_success"],
                         "last_latency_ms": m["last_latency_ms"], "failure_count": m["failure_count"],
                         "circuit": circuits.get(spec.key, {"state": "closed", "consecutive_failures": 0})})
        return {"scope": scope_note(), "deployment": ai_deployment.assess(), "state_backend": ai_state.info(),
                "breaker": {"enabled": ai_health.breaker.enabled, "threshold": ai_health.breaker.threshold,
                            "cooldown_s": ai_health.breaker.cooldown_s}, "models": rows}

    @router.get("/ai/budgets")
    async def get_budgets(admin: dict = Depends(get_current_admin)):
        cfg = await state_store.load_config()
        return {"budgets": await _budget_rows(cfg), "scope": scope_note(), "shared": ai_state.mode() == "database",
                "resets_at": _next_utc_midnight(), "day": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
                "deployment": ai_deployment.assess(), "state_backend": ai_state.info(),
                "note": "Daily limit per task, UTC day. Every provider attempt reserves its maximum tokens first and "
                        "is refused when the reservation does not fit; unused tokens are released afterwards and "
                        "uncertain outcomes (timeouts) are charged in full. 0 removes the limit."}

    @router.put("/ai/budgets")
    async def put_budget(body: BudgetUpdateBody, admin: dict = Depends(get_current_admin)):
        if body.task not in ALL_TASKS:
            raise HTTPException(status_code=400, detail="Unknown task")
        await state_store.set_budget(body.task, body.daily_tokens, body.enabled, actor=admin_actor(admin),
                                     expected_version=body.expected_version)
        logging.getLogger("vocabist.admin").info(
            "ai budget changed: task=%s daily_tokens=%s enabled=%s by admin=%s",
            body.task, body.daily_tokens, body.enabled, admin.get("user_id"))
        cfg = await state_store.load_config()
        return {"budgets": await _budget_rows(cfg), "scope": scope_note(), "shared": ai_state.mode() == "database",
                "resets_at": _next_utc_midnight()}

    # ------------------------------------------------------------------ #
    # AI — MODEL HEALTH MONITOR (see docs/ai/MONITORING.md)
    # Probes call the provider with a minimal request; they never write vocabulary, never change routing,
    # and never feed the circuit breaker. State and history are per instance.
    # ------------------------------------------------------------------ #
    @router.get("/ai/settings/audit")
    async def ai_settings_audit(key: Optional[str] = Query(default=None, max_length=120),
                                limit: int = Query(default=100, ge=1, le=500),
                                admin: dict = Depends(get_current_admin)):
        """Who changed which AI setting, when, from what to what (admin only; no secrets are ever stored)."""
        if key is not None and not re.fullmatch(r"(routing|model|budget|monitor):[a-z0-9][a-z0-9._:-]{0,95}", key):
            raise HTTPException(status_code=400, detail="Invalid setting key")
        return {"audit": await state_store.settings_audit(key, limit), "state_backend": ai_state.info()}

    @router.post("/ai/state/import-legacy")
    async def ai_state_import_legacy(payload: Optional[Dict[str, Any]] = Body(default=None),
                                     admin: dict = Depends(get_current_admin)):
        """Copy pre-H-1 admin settings into the database. Body: {"dry_run": true|false, "config": {...}} where
        "config" is the captured settings in the legacy config.json shape (runbook step 2; without it, a
        config.json in this host's state directory is read). Dry run unless "dry_run" is exactly false.
        Insert-only: a setting that is already saved is never overwritten; every value is validated with the
        same rules as the admin write routes; the report lists each key and what happened to it."""
        if payload is not None and not isinstance(payload, dict):
            raise HTTPException(status_code=400, detail="Body must be an object")
        payload = payload or {}
        unknown = sorted(set(payload) - {"dry_run", "config"})
        if unknown:
            raise HTTPException(status_code=400, detail=f"Unknown fields: {unknown}")
        if "dry_run" in payload and not isinstance(payload["dry_run"], bool):
            raise HTTPException(status_code=400, detail="dry_run must be true or false")
        source = payload.get("config")
        if source is not None and not isinstance(source, dict):
            raise HTTPException(status_code=400, detail="config must be an object")
        dry_run = payload.get("dry_run") is not False
        out = await state_store.import_legacy_settings(admin_actor(admin), dry_run=dry_run, source=source,
                                                       validate=validate_import_setting)
        logging.getLogger("vocabist.admin").info(
            "ai settings import dry_run=%s source=%s found=%s imported=%s would_import=%s already_saved=%s "
            "differs=%s invalid=%s by admin=%s", dry_run, out["source"], out["found"], out["imported"],
            out["would_import"], out["already_saved"], out["differs"], out["invalid"], admin.get("user_id"))
        return out

    _audit = logging.getLogger("vocabist.admin")

    @router.get("/ai/monitor")
    async def monitor_overview(admin: dict = Depends(get_current_admin)):
        return await ai_monitor.overview()

    @router.get("/ai/monitor/history")
    async def monitor_history(model: Optional[str] = Query(default=None, max_length=64),
                              limit: int = Query(default=100, ge=1, le=500),
                              admin: dict = Depends(get_current_admin)):
        if model is not None and not registry.get_model(model):
            raise HTTPException(status_code=404, detail="Unknown model")
        return {"history": await state_store.read_health(model, limit), "model": model,
                "retention": {"days": ai_monitor.retention_days(), "keep_per_model": ai_monitor.keep_per_model()}}

    @router.post("/ai/monitor/{key}/check")
    async def monitor_check_now(key: str, admin: dict = Depends(get_current_admin)):
        if not registry.get_model(key):
            raise HTTPException(status_code=404, detail="Unknown model")
        try:
            rec = await ai_monitor.monitor.manual_check(key)
        except ai_monitor.ManualRateLimited as e:
            raise HTTPException(status_code=429, detail=str(e),
                                headers={"Retry-After": str(max(1, int(e.retry_in_s + 0.999)))})
        except ai_monitor.AlreadyRunning:
            raise HTTPException(status_code=409, detail="A check for this model is already running")
        except ai_monitor.MonitorError as e:
            raise HTTPException(status_code=400, detail=str(e))
        _audit.info("ai monitor manual check: model=%s status=%s by admin=%s", key, rec.get("status"),
                    admin.get("user_id"))
        return {"model": key, "status": rec.get("status"), "last_checked": rec.get("last_checked"),
                "latency_ms": rec.get("last_latency_ms"), "consecutive_failures": rec.get("consecutive_failures", 0),
                "error_category": rec.get("last_error_category"), "error": rec.get("last_error", ""),
                "paused_reason": rec.get("paused_reason")}

    @router.put("/ai/monitor/settings")
    async def monitor_put_settings(body: MonitorSettingsBody, admin: dict = Depends(get_current_admin)):
        patch = body.model_dump(exclude_none=True)
        if not patch:
            raise HTTPException(status_code=400, detail="Nothing to change")
        try:
            ev = patch.pop("expected_version", None)
            if not patch:
                raise HTTPException(status_code=400, detail="Nothing to change")
            await ai_monitor.update_settings(global_patch=patch, actor=admin_actor(admin), expected_version=ev)
        except ai_monitor.MonitorError as e:
            raise HTTPException(status_code=400, detail=str(e))
        _audit.info("ai monitor settings changed: %s by admin=%s", patch, admin.get("user_id"))
        return await ai_monitor.overview()

    @router.put("/ai/monitor/{key}")
    async def monitor_put_model(request: Request, key: str, body: MonitorModelBody, admin: dict = Depends(get_current_admin)):
        if body.enabled is False and protected_models.is_protected(key):
            reason = await _protected_change(request, getattr(body, "reason", None), f"monitor off {key}")
            await _audit_required(request, action="ai.protected.monitor", subject_type="model", subject_id=key,
                         result="requested", reason=reason)
        patch = body.model_dump(exclude_none=True)
        patch.pop("reason", None)
        if not patch:
            raise HTTPException(status_code=400, detail="Nothing to change")
        if not registry.get_model(key):
            raise HTTPException(status_code=404, detail="Unknown model")
        try:
            ev = patch.pop("expected_version", None)
            if not patch:
                raise HTTPException(status_code=400, detail="Nothing to change")
            await ai_monitor.update_settings(model=key, model_patch=patch, actor=admin_actor(admin), expected_version=ev)
        except ai_monitor.MonitorError as e:
            raise HTTPException(status_code=400, detail=str(e))
        _audit.info("ai monitor model settings changed: model=%s %s by admin=%s", key, patch, admin.get("user_id"))
        return await ai_monitor.overview()

    # ------------------------------------------------------------------ #
    # AI — JOBS
    # ------------------------------------------------------------------ #
    _IDEMPOTENCY_KEY = re.compile(r"^[A-Za-z0-9_.:-]{8,128}$")

    def _job_store_unavailable(e: Exception):
        return HTTPException(status_code=503, detail={
            "message": "The generation job store is unavailable. Try again shortly.",
            "reason": type(e).__name__})

    async def _start_generation_job(params: Dict[str, Any], admin_id: str,
                                    idempotency_key: Optional[str] = None) -> Dict[str, Any]:
        await rate_limit.consume(repo, "admin_ai", admin_id)
        if idempotency_key is not None and not _IDEMPOTENCY_KEY.match(idempotency_key):
            raise HTTPException(status_code=400, detail="Invalid Idempotency-Key (8-128 of A-Z a-z 0-9 _ . : -)")
        try:
            return await jobs.create_generation_job(repo, params, admin_id, idempotency_key=idempotency_key)
        except jobs.DuplicateActiveJob as e:
            raise HTTPException(status_code=409, detail={
                "message": "A generation job with the same settings is already running. "
                           "Wait for it to finish or cancel it first.",
                "job_id": e.job.get("id"), "status": e.job.get("status")})
        except jobs.JobStoreUnavailable as e:
            raise _job_store_unavailable(e)

    @router.get("/ai/jobs")
    async def list_jobs(admin: dict = Depends(get_current_admin)):
        try:
            views = await jobs.list_job_views(repo, limit=100)
            pending = await jobs.legacy_pending_count(repo)
        except jobs.JobStoreUnavailable as e:
            raise _job_store_unavailable(e)
        return {"jobs": views, "job_store": jobs.store_info(), "legacy_pending": pending}

    @router.post("/ai/jobs")
    async def create_job(body: GenerateBody, admin: dict = Depends(get_current_admin),
                         idempotency_key: Optional[str] = Header(None, alias="Idempotency-Key")):
        if body.cefr and body.cefr not in {"A1", "A2", "B1", "B2", "C1", "C2"}:
            raise HTTPException(status_code=400, detail="Invalid CEFR")
        if body.exam:
            slugs = await repo.get_exam_slugs()
            if body.exam not in slugs:
                raise HTTPException(status_code=400, detail=f"Unknown exam '{body.exam}'")
        if body.model and not ai_router.capability_valid("vocabulary_generation", body.model):
            raise HTTPException(status_code=400, detail="Chosen model cannot generate vocabulary")
        if body.model and ai_router.quarantined("vocabulary_generation", body.model):
            # the router would drop it anyway; refusing says so instead of silently using another model
            raise HTTPException(status_code=400, detail=f"'{body.model}' is quarantined for vocabulary generation: "
                                + ai_router.quarantined("vocabulary_generation", body.model))
        return await _start_generation_job(body.model_dump(), admin["user_id"], idempotency_key)

    @router.post("/ai/jobs/import-legacy")
    async def import_legacy_jobs(payload: Optional[Dict[str, Any]] = None,
                                 admin: dict = Depends(get_current_admin)):
        """Copy this instance's legacy job files into the database job store (migration 027).
        Dry run unless {"dry_run": false}. Inserts only; never overwrites a stored job and
        never deletes a file."""
        dry_run = not (isinstance(payload, dict) and payload.get("dry_run") is False)
        try:
            return await jobs.import_legacy_jobs(repo, dry_run=dry_run)
        except jobs.JobStoreUnavailable as e:
            raise HTTPException(status_code=409, detail=str(e))

    @router.get("/ai/jobs/{job_id}")
    async def get_job(job_id: str, admin: dict = Depends(get_current_admin)):
        try:
            job = await jobs.get_job_view(repo, job_id)
        except jobs.JobStoreUnavailable as e:
            raise _job_store_unavailable(e)
        if not job:
            raise HTTPException(status_code=404, detail="Job not found")
        return job

    @router.post("/ai/jobs/{job_id}/cancel")
    async def cancel_job(job_id: str, admin: dict = Depends(get_current_admin)):
        try:
            job = await jobs.cancel_job(repo, job_id)
        except jobs.JobStoreUnavailable as e:
            raise _job_store_unavailable(e)
        if not job:
            raise HTTPException(status_code=404, detail="Job not found")
        _audit_log_line("ai.job.cancel", admin, job_id)
        return job

    @router.post("/ai/jobs/{job_id}/resume")
    async def resume_job(job_id: str, payload: Optional[Dict[str, Any]] = None,
                         admin: dict = Depends(get_current_admin)):
        """Continue a PARTIAL/FAILED job for its remaining words (same id and settings).
        Words already saved are kept and counted; new words still land in REVIEW.
        Optional body {"token_budget": int, "cost_budget": number} raises the job's budgets."""
        budgets = None
        if isinstance(payload, dict) and (payload.get("token_budget") is not None
                                          or payload.get("cost_budget") is not None):
            try:
                tb = payload.get("token_budget")
                cb = payload.get("cost_budget")
                tb = int(tb) if tb is not None else None
                cb = float(cb) if cb is not None else None
            except (TypeError, ValueError):
                raise HTTPException(status_code=400, detail="token_budget / cost_budget must be numbers")
            if (tb is not None and not (1000 <= tb <= 50_000_000)) or (cb is not None and not (0 < cb <= 100_000)):
                raise HTTPException(status_code=400, detail="token_budget 1000-50000000, cost_budget > 0")
            budgets = {"tokens": tb, "cost": cb}
        try:
            job = await jobs.resume_job(repo, job_id, budgets=budgets)
        except jobs.JobNotResumable as e:
            raise HTTPException(status_code=409, detail=str(e))
        except jobs.DuplicateActiveJob as e:
            raise HTTPException(status_code=409, detail={
                "message": "Another job with the same settings is running; resume this one after it finishes.",
                "job_id": e.job.get("id"), "status": e.job.get("status")})
        except jobs.JobStoreUnavailable as e:
            raise _job_store_unavailable(e)
        if not job:
            raise HTTPException(status_code=404, detail="Job not found")
        _audit_log_line("ai.job.resume", admin, job_id, budgets=budgets)
        return job

    # ------------------------------------------------------------------ #
    # VOCABULARY — REVIEW QUEUE
    # ------------------------------------------------------------------ #
    @router.get("/vocabulary/review")
    async def review_queue(
        search: Optional[str] = None, cefr: Optional[str] = None, part_of_speech: Optional[str] = None,
        provenance: Optional[str] = None,
        entry_type: Optional[str] = Query(None, pattern="^(word|phrasal_verb|idiom|expression)$"),
        quality: Optional[str] = Query(None, max_length=60, pattern="^[A-Z_]+$"),
        collection: Optional[str] = Query(None, pattern="^(real_world_english|idioms_expressions|phrasal_verbs)$"),
        offset: int = Query(0, ge=0, le=100_000), limit: int = Query(50, ge=1, le=200),
        admin: dict = Depends(get_current_admin),
    ):
        """Words awaiting review, with each word's automated quality summary (codes only;
        the full report is GET /vocabulary/{id}). entry_type, quality, search, CEFR,
        part_of_speech, provenance, and collection are pushed into the database before
        LIMIT/OFFSET; no arbitrary scan ceiling hides matching rows."""
        cefr = cefr.upper() if cefr else None
        if cefr and cefr not in {"A1", "A2", "B1", "B2", "C1", "C2"}:
            raise HTTPException(status_code=422, detail="Invalid CEFR level")
        prov = provenance.upper() if provenance else None
        db_kwargs: Dict[str, Any] = {}
        if collection:
            db_kwargs["content_collection"] = collection
        if entry_type:
            db_kwargs["entry_type"] = entry_type
        if quality:
            db_kwargs["quality_code"] = quality
        used_db_filter = True
        quality_filter_mode = "db_indexed" if quality else "none"
        entry_type_filter_mode = "db_indexed" if entry_type else "none"
        try:
            total, words = await repo.list_words_by_status(
                "REVIEW", provenance=prov, search=search,
                offset=offset, limit=limit, cefr=cefr, part_of_speech=part_of_speech,
                **db_kwargs,
            )
        except (TypeError, RuntimeError) as exc:
            if isinstance(exc, RuntimeError) and "QUALITY_CODES_COLUMN_MISSING" not in str(exc):
                raise
            # Compatibility fallback when migration 048 quality_codes column is not yet applied
            # (or minimal test repos lacking entry_type/quality_code kwargs).
            # Scans all matching rows via pagination with NO arbitrary 20,000-row ceiling.
            used_db_filter = False
            POST_PAGE = 1000
            if quality:
                quality_filter_mode = "legacy_scan"
            legacy_kwargs: Dict[str, Any] = {}
            if collection:
                legacy_kwargs["content_collection"] = collection
            if entry_type and isinstance(exc, RuntimeError):
                legacy_kwargs["entry_type"] = entry_type
                entry_type_filter_mode = "db_indexed"
            elif entry_type:
                entry_type_filter_mode = "legacy_scan"
            total, words = await repo.list_words_by_status(
                "REVIEW", provenance=prov, search=search,
                offset=0, limit=POST_PAGE, cefr=cefr, part_of_speech=part_of_speech,
                **legacy_kwargs,
            )
            cursor = len(words)
            while cursor < total:
                _, more = await repo.list_words_by_status(
                    "REVIEW", provenance=prov, search=search,
                    offset=cursor, limit=POST_PAGE, cefr=cefr, part_of_speech=part_of_speech,
                    **legacy_kwargs,
                )
                if not more:
                    break
                words.extend(more)
                cursor += len(more)

        id_by_key, _ = await _targeted_id_by_key(words)
        known = set(id_by_key.keys())
        for w in words:
            r = publish_readiness(w, known_headwords=known)
            w["quality"] = {"blocking": [x["code"] for x in r["blocking"]],
                            "warnings": [x["code"] for x in r["warnings"]]}
        if search and used_db_filter and not (entry_type or quality) and offset == 0 and re.fullmatch(r"[a-z0-9][a-z0-9-]{0,99}", search.strip()):
            hit = await repo.get_word(search.strip())
            if hit and hit.get("status") == "REVIEW" and all(w.get("id") != hit["id"] for w in words) \
                    and (not collection or hit.get("content_collection") == collection):
                hit_map, _ = await _targeted_id_by_key([hit])
                r = publish_readiness(hit, known_headwords=set(hit_map.keys()))
                hit["quality"] = {"blocking": [x["code"] for x in r["blocking"]], "warnings": [x["code"] for x in r["warnings"]]}
                words = [hit] + words
                total += 1
        if not used_db_filter:
            scanned = len(words)
            words = [w for w in words
                     if (not entry_type or (w.get("entry_type") or "word") == entry_type)
                     and (not quality or quality in w["quality"]["blocking"] or quality in w["quality"]["warnings"])]
            return {
                "total": len(words),
                "words": words[offset:offset + limit],
                "scanned": scanned,
                "scan_complete": scanned >= total,
                "db_filtered": False,
                "entry_type_filter_mode": entry_type_filter_mode,
                "quality_filter_mode": quality_filter_mode,
            }
        return {
            "total": total,
            "words": words,
            "scanned": len(words),
            "scan_complete": True,
            "db_filtered": True,
            "entry_type_filter_mode": entry_type_filter_mode,
            "quality_filter_mode": quality_filter_mode,
        }

    @router.get("/vocabulary/all")
    async def all_words(
        status: str = Query("PUBLISHED", pattern="^(DRAFT|REVIEW|PUBLISHED|ARCHIVED)$"),
        search: Optional[str] = Query(None, max_length=100),
        offset: int = Query(0, ge=0, le=100_000), limit: int = Query(50, ge=1, le=200),
        admin: dict = Depends(get_current_admin),
    ):
        total, words = await repo.list_words_by_status(
            status, provenance=None, search=search, offset=offset, limit=limit,
        )
        return {"total": total, "words": words}

    @router.get("/vocabulary/{word_id}")
    async def get_word(word_id: str, admin: dict = Depends(get_current_admin)):
        w = await repo.get_word(word_id)
        if not w:
            raise HTTPException(status_code=404, detail="Word not found")
        id_by_key, known_ids = await _targeted_id_by_key([w])
        validation = await _validate(word_id, w, id_by_key, known_word_ids=known_ids)
        readiness = publish_readiness(w, known_headwords=set(id_by_key.keys()))
        return {"word": w, "validation": validation, "readiness": readiness}

    def _collect_lookup_keys_and_refs(words: List[Dict[str, Any]]) -> tuple[List[str], List[str]]:
        from vocab_schema import WORD_RELATION_FIELDS
        keys: List[str] = []
        refs: List[str] = []
        for w in words:
            if not isinstance(w, dict):
                continue
            hw_key = normalize_headword(w.get("headword", ""))
            if hw_key:
                keys.append(hw_key)
            for fld in (*WORD_RELATION_FIELDS, "word_family"):
                entries = w.get(fld)
                if not isinstance(entries, list):
                    continue
                for entry in entries:
                    if isinstance(entry, str):
                        k = normalize_headword(entry)
                        if k:
                            keys.append(k)
                    elif isinstance(entry, dict):
                        hw = entry.get("headword") or entry.get("word") or entry.get("text")
                        k = normalize_headword(hw) if hw else ""
                        if k:
                            keys.append(k)
                        ref = entry.get("ref")
                        if ref:
                            refs.append(str(ref))
        return list(dict.fromkeys(keys)), list(dict.fromkeys(refs))

    async def _targeted_id_by_key(words: List[Dict[str, Any]]) -> tuple[Dict[str, str], set]:
        """Targeted indexed lookup for only the canonical keys and explicit ref IDs
        referenced by ``words`` (uses words_canonical_key_unique and PK indexes).
        Never loads the full vocabulary bank when the repo implements indexed lookups."""
        keys, refs = _collect_lookup_keys_and_refs(words)
        if not keys and not refs:
            return {}, set()
        try:
            id_by_key = await repo.find_word_ids_by_canonical_keys(keys) if keys else {}
            known_ids = set(id_by_key.values())
            if refs:
                found_refs = await repo.find_word_ids_by_ids(refs)
                known_ids.update(found_refs)
            return id_by_key, known_ids
        except (NotImplementedError, AttributeError):
            id_by_key = await _id_by_key()
            return id_by_key, set(id_by_key.values())

    async def _id_by_key() -> Dict[str, str]:
        """Legacy fallback for minimal repos lacking find_word_ids_by_canonical_keys."""
        minimal = await repo.load_all_words_minimal()
        id_by_key: Dict[str, str] = {}
        for x in minimal:
            k = normalize_headword(x.get("headword", ""))
            if k and k not in id_by_key:
                id_by_key[k] = x["id"]
        return id_by_key

    async def _validate(word_id: str, w: Dict[str, Any], id_by_key: Optional[Dict[str, str]] = None,
                        exam_slugs: Optional[set] = None,
                        known_word_ids: Optional[set] = None) -> Dict[str, Any]:
        if id_by_key is None:
            id_by_key, resolved_ids = await _targeted_id_by_key([w])
            known_word_ids = known_word_ids if known_word_ids is not None else resolved_ids
        elif known_word_ids is None:
            known_word_ids = set(id_by_key.values())
        exam_slugs = exam_slugs if exam_slugs is not None else await repo.get_exam_slugs()
        res = validate_word(
            w, id_by_key=id_by_key, known_word_ids=known_word_ids,
            known_exam_slugs=exam_slugs, existing_id=word_id,
        )
        return res.to_dict()

    async def _publish_check(word_id: str, w: Dict[str, Any], reviewed: bool,
                             id_by_key: Optional[Dict[str, str]] = None,
                             exam_slugs: Optional[set] = None,
                             known_word_ids: Optional[set] = None) -> Dict[str, Any]:
        """Structure (content_validation) and teaching quality (content_quality) together.
        Publishing is refused unless both pass; warnings are returned, not blocking."""
        if id_by_key is None:
            id_by_key, resolved_ids = await _targeted_id_by_key([w])
            known_word_ids = known_word_ids if known_word_ids is not None else resolved_ids
        validation = await _validate(word_id, w, id_by_key, exam_slugs=exam_slugs, known_word_ids=known_word_ids)
        readiness = publish_readiness(w, known_headwords=set(id_by_key.keys()), reviewed=reviewed)
        return {"ok": validation["valid"] and readiness["ready"], "validation": validation, "readiness": readiness}

    async def _change_status(word_id: str, to_status: str, admin: dict, reason: Optional[str],
                             details: Dict[str, Any], expected: Optional[str] = None) -> Dict[str, Any]:
        r = await repo.set_word_status(word_id, to_status, admin["user_id"], reason, details, expected)
        st = (r or {}).get("status")
        if st == "not_found":
            raise HTTPException(status_code=404, detail="Word not found")
        if st == "conflict":
            raise HTTPException(status_code=409, detail="The word changed status meanwhile. Reload and try again.")
        if st not in ("changed", "unchanged"):
            raise HTTPException(status_code=503, detail="The status could not be changed. Please try again.")
        return r

    def _required_reason(reason: Any) -> str:
        text = str(reason or "").strip()[:500]
        if len(text) < 3:
            raise HTTPException(status_code=422, detail="A reason (at least 3 characters) is required; it is kept in the audit log")
        return text

    def _publish_details(check: Dict[str, Any], reviewed: bool) -> Dict[str, Any]:
        return {"reviewed": reviewed,
                "warnings": [x["code"] for x in check["readiness"]["warnings"]][:50],
                "validation_warnings": [x["code"] for x in check["validation"]["warnings"]][:50]}

    EDITABLE_WORD_FIELDS = {
        "simple_definition", "easy_meaning", "detailed_definition", "example", "easy_example",
        "contextual_examples", "collocations", "synonyms", "antonyms", "related", "confusing_words",
        "word_family", "common_mistakes", "usage_notes", "part_of_speech", "cefr", "topic",
        "phonetic", "phonetic_us", "phonetic_uk", "register", "grammar_patterns", "domains", "meanings",
        # phrasal verbs, idioms, expressions (migration 023)
        "entry_type", "phrasal", "literal_meaning", "regional_notes", "dialogue", "practice_items",
    }

    @router.patch("/vocabulary/{word_id}")
    async def edit_word(word_id: str, body: Dict[str, Any] = Body(...), admin: dict = Depends(get_current_admin)):
        """Edit a word before (or after) publishing. Only content fields; status changes go
        through publish / reject. The edited word must still be structurally valid; a
        published word must also still pass the publish gate. Audited (field names only)."""
        from vocab_schema import build_relations, WORD_RELATION_FIELDS
        if not isinstance(body, dict) or not body:
            raise HTTPException(status_code=422, detail="Send the fields to change")
        if "human_reviewed" in body:
            raise HTTPException(status_code=422, detail=HUMAN_REVIEWED_REFUSED)
        unknown = sorted(set(body) - EDITABLE_WORD_FIELDS)
        if unknown:
            raise HTTPException(status_code=422, detail=f"These fields cannot be edited here: {unknown}")
        w = await repo.get_word(word_id)
        if not w:
            raise HTTPException(status_code=404, detail="Word not found")
        changes = {k: v for k, v in body.items() if w.get(k) != v}
        if not changes:
            return {"word": w, "changed": []}
        merged = {**w, **changes}
        id_by_key, known_ids = await _targeted_id_by_key([merged])
        if set(changes) & (set(WORD_RELATION_FIELDS) | {"word_family"}):
            merged.pop("relations", None)
            changes["relations"] = merged["relations"] = build_relations(merged, id_by_key)
        problems = model_field_problems(merged)
        validation = await _validate(word_id, merged, id_by_key, known_word_ids=known_ids)
        if not validation["valid"] or problems:
            raise HTTPException(status_code=422, detail={"message": "The edited word is not valid",
                                                         "validation": _public_validation(validation),
                                                         "problems": problems})
        # The editor making this change is a person: for a word that is already published
        # (an editor approved it) the edit counts as reviewed, so AI_NOT_REVIEWED does not
        # make every later correction of an AI-assisted published word impossible.
        readiness = publish_readiness(merged, known_headwords=set(id_by_key.keys()),
                                      reviewed=w.get("status") == "PUBLISHED")
        if w.get("status") == "PUBLISHED" and not readiness["ready"]:
            raise HTTPException(status_code=422, detail={"message": "A published word must keep passing the publish checks",
                                                         "readiness": readiness})
        await repo.update_word(word_id, {**changes, "updated_at": _now_iso()})
        fields = sorted(k for k in changes if k != "relations")
        await repo.add_content_audit(word_id, "edit", admin["user_id"], None, {"fields": fields})
        return {"word": await repo.get_word(word_id), "changed": fields, "readiness": readiness}

    # NVIDIA editorial pre-review (migration 024): advice stored apart from content.
    from admin_prereview import register_prereview_routes
    register_prereview_routes(router, repo, get_current_admin, edit_word)

    # Track B content (listening, drills, word collections; migration 030)
    from admin_content_v2 import register_content_v2_routes
    register_content_v2_routes(router, repo, get_current_admin)

    # Admin 2.0 platform: metrics, users and support, billing, flags, announcements, games, audit, roles
    from admin_platform import register_platform_routes
    register_platform_routes(router, repo, router.admin_deps)
    from admin_exam_review import register_exam_review_routes
    register_exam_review_routes(router, repo, router.admin_deps)
    from admin_syllabus import register_syllabus_routes
    register_syllabus_routes(router, repo, router.admin_deps)

    # ------------------------------------------------------------------ #
    # READING ARTICLES — same review lifecycle as words (migration 021)
    # ------------------------------------------------------------------ #
    async def _topics() -> set:
        from seed_data import TOPICS
        return {t["slug"] for t in TOPICS}

    @router.get("/articles")
    async def admin_articles(status: Optional[str] = None, admin: dict = Depends(get_current_admin)):
        arts = await repo.get_articles(None, None)
        if status:
            arts = [a for a in arts if (a.get("status") or "PUBLISHED") == status.upper()]
        return {"articles": arts, "total": len(arts)}

    @router.get("/articles/{article_id}")
    async def admin_article(article_id: str, admin: dict = Depends(get_current_admin)):
        a = await repo.get_article_by_id(article_id)
        if not a:
            raise HTTPException(status_code=404, detail="Article not found")
        return {"article": a, "readiness": article_readiness(a, topics=await _topics())}

    EDITABLE_ARTICLE_FIELDS = {"title", "level", "topic", "minutes", "excerpt", "body", "questions",
                               "key_expressions", "vocabulary"}

    @router.patch("/articles/{article_id}")
    async def edit_article(article_id: str, body: Dict[str, Any] = Body(...), admin: dict = Depends(get_current_admin)):
        if isinstance(body, dict) and "human_reviewed" in body:
            raise HTTPException(status_code=422, detail=HUMAN_REVIEWED_REFUSED)
        unknown = sorted(set(body or {}) - EDITABLE_ARTICLE_FIELDS)
        if not body or unknown:
            raise HTTPException(status_code=422, detail=f"Editable fields: {sorted(EDITABLE_ARTICLE_FIELDS)}")
        a = await repo.get_article_by_id(article_id)
        if not a:
            raise HTTPException(status_code=404, detail="Article not found")
        merged = {**a, **body}
        readiness = article_readiness(merged, topics=await _topics())
        if (a.get("status") or "PUBLISHED") == "PUBLISHED" and not readiness["ready"]:
            raise HTTPException(status_code=422, detail={"message": "A published article must keep passing the checks",
                                                         "readiness": readiness})
        await repo.update_article(article_id, {**body, "updated_at": _now_iso()})
        await repo.add_content_audit("article:" + article_id, "edit", admin["user_id"], None,
                                     {"fields": sorted(body)})
        return {"article": await repo.get_article_by_id(article_id), "readiness": readiness}

    async def _article_status(article_id: str, to: str, admin: dict, reason: Optional[str],
                              details: Dict[str, Any], expected: Optional[str] = None) -> Dict[str, Any]:
        r = await repo.set_article_status(article_id, to, admin["user_id"], reason, details, expected)
        st = (r or {}).get("status")
        if st == "not_found":
            raise HTTPException(status_code=404, detail="Article not found")
        if st == "conflict":
            raise HTTPException(status_code=409, detail="The article changed status meanwhile. Reload and try again.")
        if st not in ("changed", "unchanged"):
            raise HTTPException(status_code=503, detail="The status could not be changed. Please try again.")
        return r

    @router.post("/articles/{article_id}/publish")
    async def publish_article(article_id: str, body: Optional[Dict[str, Any]] = Body(default=None),
                              admin: dict = Depends(get_current_admin)):
        body = body if isinstance(body, dict) else {}
        reviewed = body.get("reviewed") is True
        a = await repo.get_article_by_id(article_id)
        if not a:
            raise HTTPException(status_code=404, detail="Article not found")
        readiness = article_readiness(a, topics=await _topics(), reviewed=reviewed)
        if not readiness["ready"]:
            raise HTTPException(status_code=400, detail={"message": "This article is not ready to publish",
                                                         "readiness": readiness})
        r = await _article_status(article_id, "PUBLISHED", admin, str(body.get("reason") or "")[:500] or None,
                                  {"reviewed": reviewed, "warnings": [x["code"] for x in readiness["warnings"]]},
                                  expected=a.get("status") or "PUBLISHED")
        return {"article": await repo.get_article_by_id(article_id), "changed": r["status"] == "changed"}

    @router.post("/articles/{article_id}/archive")
    async def archive_article(article_id: str, body: Optional[Dict[str, Any]] = Body(default=None),
                              admin: dict = Depends(get_current_admin)):
        reason = str((body or {}).get("reason") or "")[:500] or None
        await _article_status(article_id, "ARCHIVED", admin, reason, {"action": "archive"})
        return {"article": await repo.get_article_by_id(article_id)}

    # ------------------------------------------------------------------ #
    # SCENARIOS — same review lifecycle as articles (migration 022)
    # ------------------------------------------------------------------ #
    def _scenarios_on() -> None:
        if not getattr(repo, "SCENARIOS_SQL", False):
            raise HTTPException(status_code=503, detail="Scenarios need migration 022 (PostgreSQL).")

    @router.get("/scenarios")
    async def admin_scenarios(status: Optional[str] = None, admin: dict = Depends(get_current_admin)):
        import scenarios as sc
        _scenarios_on()
        rows = await repo.list_scenarios(status.upper() if status else None)
        return {"scenarios": [{**sc.summary(s), "status": s.get("status"), "provenance": s.get("provenance"),
                               "reviewed_by": s.get("reviewed_by"), "reviewed_at": s.get("reviewed_at"),
                               "quality": {k: [x["code"] for x in v] for k, v in sc.readiness(s).items()
                                           if k in ("blocking", "warnings")}} for s in rows],
                "total": len(rows)}

    @router.get("/scenarios/{scenario_id}")
    async def admin_scenario(scenario_id: str, admin: dict = Depends(get_current_admin)):
        import scenarios as sc
        _scenarios_on()
        s = await repo.get_scenario(scenario_id)
        if not s:
            raise HTTPException(status_code=404, detail="Scenario not found")
        return {"scenario": s, "readiness": sc.readiness(s),
                "audit": await repo.get_content_audit("scenario:" + scenario_id)}

    @router.post("/scenarios/import-curated")
    async def import_curated_scenarios(admin: dict = Depends(get_current_admin)):
        """Insert the repository's scenarios that are not in the table yet, as REVIEW with
        provenance AI_GENERATED (they were drafted by an AI assistant; Phase 7.1 correction).
        Never overwrites or publishes; an editor publishes each one after reading it."""
        import scenarios as sc
        from scenario_content import PROVENANCE as SCENARIO_PROVENANCE, SCENARIOS
        _scenarios_on()
        added, skipped = [], []
        for s in SCENARIOS:
            doc = {**s, "status": "REVIEW", "provenance": SCENARIO_PROVENANCE}
            if not sc.readiness(doc, reviewed=True)["ready"]:
                skipped.append(s["id"])
                continue
            if await repo.insert_scenario(doc):
                added.append(s["id"])
                await repo.add_content_audit("scenario:" + s["id"], "import", admin["user_id"], None,
                                             {"provenance": SCENARIO_PROVENANCE, "status": "REVIEW"})
            else:
                skipped.append(s["id"])
        return {"added": added, "skipped": skipped}

    async def _scenario_status(scenario_id: str, to: str, admin: dict, reason: Optional[str],
                               details: Dict[str, Any], expected: Optional[str] = None) -> Dict[str, Any]:
        r = await repo.set_scenario_status(scenario_id, to, admin["user_id"], reason, details, expected)
        st = (r or {}).get("status")
        if st == "not_found":
            raise HTTPException(status_code=404, detail="Scenario not found")
        if st == "conflict":
            raise HTTPException(status_code=409, detail="The scenario changed status meanwhile. Reload and try again.")
        if st not in ("changed", "unchanged"):
            raise HTTPException(status_code=503, detail="The status could not be changed. Please try again.")
        return r

    @router.post("/scenarios/{scenario_id}/publish")
    async def publish_scenario(scenario_id: str, body: Optional[Dict[str, Any]] = Body(default=None),
                               admin: dict = Depends(get_current_admin)):
        import scenarios as sc
        _scenarios_on()
        body = body if isinstance(body, dict) else {}
        reviewed = body.get("reviewed") is True
        s = await repo.get_scenario(scenario_id)
        if not s:
            raise HTTPException(status_code=404, detail="Scenario not found")
        readiness = sc.readiness(s, reviewed=reviewed)
        if not readiness["ready"]:
            raise HTTPException(status_code=400, detail={"message": "This scenario is not ready to publish",
                                                         "readiness": readiness})
        r = await _scenario_status(scenario_id, "PUBLISHED", admin, str(body.get("reason") or "")[:500] or None,
                                   {"reviewed": reviewed, "warnings": [x["code"] for x in readiness["warnings"]]},
                                   expected=s.get("status"))
        return {"scenario": await repo.get_scenario(scenario_id), "changed": r["status"] == "changed"}

    @router.post("/scenarios/{scenario_id}/archive")
    async def archive_scenario(scenario_id: str, body: Optional[Dict[str, Any]] = Body(default=None),
                               admin: dict = Depends(get_current_admin)):
        _scenarios_on()
        reason = str((body or {}).get("reason") or "")[:500] or None
        await _scenario_status(scenario_id, "ARCHIVED", admin, reason, {"action": "archive"})
        return {"scenario": await repo.get_scenario(scenario_id)}

    # ------------------------------------------------------------------ #
    # PHRASAL VERBS, IDIOMS, EXPRESSIONS — rows in words (migration 023)
    # ------------------------------------------------------------------ #
    @router.post("/vocabulary/import-expressions")
    async def import_expressions(admin: dict = Depends(get_current_admin)):
        """Add the repository's phrasal verbs, idioms and expressions as REVIEW, provenance
        AI_GENERATED (drafted by an AI assistant; corrected in Phase 7.1).
        Never overwrites an existing word and never publishes; editors publish each one
        through the normal word publish gate."""
        from content_ingest import ingest_word, _load_context
        from expression_content import EXPRESSIONS, PROVENANCE as EXPR_PROVENANCE
        ctx = await _load_context(repo)
        out = {"created": [], "exists": [], "rejected": []}
        for e in EXPRESSIONS:
            r = await ingest_word(repo, dict(e), provenance=EXPR_PROVENANCE, requested_status="REVIEW", context=ctx)
            out.get(r["action"], out["rejected"]).append(e["headword"])
            if r["action"] == "created":
                await repo.add_content_audit(r["id"], "import", admin["user_id"], None,
                                             {"provenance": EXPR_PROVENANCE, "status": r["status"]})
        return out

    # ------------------------------------------------------------------ #
    # PHASE 7 CONTENT BATCHES — AI-assisted drafts, imported as REVIEW only
    # ------------------------------------------------------------------ #
    @router.get("/content-batches")
    async def content_batches(admin: dict = Depends(get_current_admin)):
        """What each repository batch holds, by CEFR level. Read-only."""
        from content_batches import WORD_BATCHES, PROVENANCE
        from content_batches.articles_p7 import ARTICLES_P7
        from content_batches.scenarios_p7 import SCENARIOS_P7

        def levels(items):
            out: Dict[str, int] = {}
            for i in items:
                lv = i.get("level") or "?"
                out[lv] = out.get(lv, 0) + 1
            return dict(sorted(out.items()))

        batches = [{"name": n, "kind": "words", "count": len(b), "by_level": levels(b)}
                   for n, b in WORD_BATCHES.items()]
        batches.append({"name": "p7-articles", "kind": "articles", "count": len(ARTICLES_P7),
                        "by_level": levels(ARTICLES_P7)})
        batches.append({"name": "p7-scenarios", "kind": "scenarios", "count": len(SCENARIOS_P7),
                        "by_level": levels(SCENARIOS_P7)})
        from content_batches import LIBRARIES, LIBRARY_VERSION
        for kind, named in LIBRARIES.items():
            for name, b in named.items():
                batches.append({"name": name, "kind": kind, "count": len(b), "by_level": levels(b),
                                "version": LIBRARY_VERSION, "import_route": "/api/admin/library/import"})
        return {"provenance": PROVENANCE, "import_status": "REVIEW", "batches": batches}

    # ------------------------------------------------------------------ #
    # REAL-WORLD ENGLISH / EASILY CONFUSED WORDS LIBRARY (content_batches/library.py)
    # Repository drafts, previewed from the files (works before any import or migration),
    # imported as REVIEW + AI_GENERATED, then reviewed and published one by one through the
    # scenario / comparison routes above (publish needs {"reviewed": true}; reject = archive).
    # ------------------------------------------------------------------ #
    LIBRARY_STATUSES = ("NOT_IMPORTED", "DRAFT", "REVIEW", "PUBLISHED", "ARCHIVED")

    def _library_kind(kind: str) -> str:
        if kind not in ("scenarios", "comparisons"):
            raise HTTPException(status_code=422, detail="kind must be scenarios or comparisons")
        return kind

    async def _library_rows(kind: str) -> Dict[str, Any]:
        """Stored rows by id, or {"error": ...} when the table is not available."""
        flag = "SCENARIOS_SQL" if kind == "scenarios" else "COMPARISONS_SQL"
        if not getattr(repo, flag, False):
            return {"rows": {}, "error": "needs migration " + ("022" if kind == "scenarios" else "023")}
        try:
            rows = await (repo.list_scenarios(None) if kind == "scenarios" else repo.list_comparisons(None))
            return {"rows": {r["id"]: r for r in rows if r.get("id")}, "error": None}
        except Exception as e:  # preview still works from the files
            logging.getLogger("vocabist").warning("library rows unavailable: %s", type(e).__name__)
            return {"rows": {}, "error": "the stored rows could not be read"}

    _V2_META: Dict[str, Dict[str, Any]] = {}

    def _v2_meta(kind: str) -> Dict[str, Any]:
        """Generation metadata of second-edition records (model, time, prompt version, validation
        flags) from backend/content_library/v2; read once per process."""
        if kind not in _V2_META:
            from content_batches import v2
            _V2_META[kind] = v2.meta_by_id("scenarios" if kind == "scenarios" else "confused_words")
        return _V2_META[kind]

    def _library_item(kind: str, batch: str, r: Dict[str, Any], row: Optional[Dict[str, Any]]) -> Dict[str, Any]:
        import scenarios as sc
        from content_batches.library import COMPARISON_CATEGORIES, comparison_category
        status = (row or {}).get("status") or "NOT_IMPORTED"
        if kind == "scenarios":
            cat = r.get("category")
            item = {"id": r["id"], "title": r.get("title"), "level": r.get("level"), "category": cat,
                    "category_name": sc.CATEGORIES.get(cat, cat), "objective": r.get("objective"),
                    "needs_migration": cat not in sc.STORED_CATEGORIES and not row}
        else:
            cat = comparison_category(r)
            item = {"id": r["id"], "title": r.get("title"), "level": r.get("level"), "category": cat,
                    "category_name": COMPARISON_CATEGORIES.get(cat, cat), "headwords": r.get("headwords"),
                    "summary": r.get("summary"), "needs_migration": False}
        meta = _v2_meta(kind).get(r["id"])
        item["edition"] = "v2" if batch.startswith("lib-v2-") else "v1"
        if meta:
            item["meta"] = {k: meta.get(k) for k in ("sub", "model", "provider", "generated_at", "prompt_version",
                                                     "dataset_version", "run_id", "content_hash")}
            item["flags"] = (meta.get("validation") or {}).get("flags") or []
        else:
            item["flags"] = []
        return {**item, "batch": batch, "status": status,
                "review_state": {"NOT_IMPORTED": "draft", "DRAFT": "draft", "REVIEW": "pending_review",
                                 "PUBLISHED": "published", "ARCHIVED": "rejected_or_archived"}.get(status, status.lower()),
                "edited_since_import": bool(row) and any(row.get(k) != r.get(k) for k in r if k in row),
                "reviewed_by": (row or {}).get("reviewed_by"), "reviewed_at": (row or {}).get("reviewed_at")}

    @router.get("/library")
    async def library_preview(kind: str = "scenarios", q: Optional[str] = None, category: Optional[str] = None,
                              level: Optional[str] = None, status: Optional[str] = None, batch: Optional[str] = None,
                              edition: Optional[str] = None, flag: Optional[str] = None,
                              offset: int = 0, limit: int = 20, admin: dict = Depends(get_current_admin)):
        """Owner / admin preview of the whole library from the repository files, with the stored
        status of each record (NOT_IMPORTED, REVIEW, PUBLISHED, ARCHIVED) and its quality checks.
        Search, category, level, status, batch, edition (v1 / v2) and review-flag filters (for example
        regional_usage_claim: a usage claim a person should confirm); paginated. Read-only."""
        import content_listing as cl
        import library_quality as lq
        from content_batches import LIBRARIES, LIBRARY_VERSION, PROVENANCE, library_records
        kind = _library_kind(kind)
        if batch and batch not in LIBRARIES[kind]:
            raise HTTPException(status_code=422, detail=f"batch must be one of {sorted(LIBRARIES[kind])}")
        st = (status or "").upper() or None
        if st and st not in LIBRARY_STATUSES:
            raise HTTPException(status_code=422, detail=f"status must be one of {list(LIBRARY_STATUSES)}")
        stored = await _library_rows(kind)
        records = {r["id"]: r for _, r in library_records(kind)}
        items = [_library_item(kind, b, r, stored["rows"].get(r["id"])) for b, r in library_records(kind)]
        text = cl.scenario_text if kind == "scenarios" else cl.comparison_text
        if edition and edition not in ("v1", "v2"):
            raise HTTPException(status_code=422, detail="edition must be v1 or v2")
        all_items = items
        items = [i for i in items if (not batch or i["batch"] == batch) and (not st or i["status"] == st)
                 and (not edition or i["edition"] == edition) and (not flag or flag in i["flags"])]
        cat_of = {i["id"]: i["category"] for i in all_items}
        keep = {r["id"] for r in cl.filter_rows([records[i["id"]] for i in items], text=text,
                                                category_of=lambda r: cat_of[r["id"]], q=q, category=category, level=level)}
        items = [i for i in items if i["id"] in keep]
        pg = cl.clamp_page(offset, limit, default_limit=20)
        page = cl.paginate(items, pg["offset"], pg["limit"])
        check = lq.scenario_problems if kind == "scenarios" else lq.comparison_problems
        return {"kind": kind, "version": LIBRARY_VERSION, "provenance": PROVENANCE, "stored_error": stored["error"],
                "items": [{**i, "problems": check(records[i["id"]])} for i in page["items"]],
                "total": page["total"], "offset": page["offset"], "limit": page["limit"], "has_more": page["has_more"],
                "library_total": len(all_items),
                "by_status": cl.facet(all_items, lambda i: i["status"]),
                "by_category": cl.facet(all_items, lambda i: i["category"]),
                "category_names": {i["category"]: i["category_name"] for i in all_items},
                "by_level": cl.level_facet(all_items),
                "by_edition": cl.facet(all_items, lambda i: i["edition"]),
                "by_flag": {f: sum(1 for i in all_items if f in i["flags"]) for f in sorted({f for i in all_items for f in i["flags"]})},
                "batches": {n: len(b) for n, b in LIBRARIES[kind].items()}}

    @router.get("/library/{kind}/{record_id}")
    async def library_record(kind: str, record_id: str, admin: dict = Depends(get_current_admin)):
        """One library record: the repository draft, the stored row (if imported) and its checks."""
        import expressions as ex
        import library_quality as lq
        import scenarios as sc
        from content_batches import library_records
        kind = _library_kind(kind)
        found = next(((b, r) for b, r in library_records(kind) if r["id"] == record_id), None)
        if not found:
            raise HTTPException(status_code=404, detail="Not in the library")
        stored = await _library_rows(kind)
        row = stored["rows"].get(record_id)
        current = row or found[1]
        gate = sc.readiness(current) if kind == "scenarios" else ex.comparison_readiness(current)
        check = lq.scenario_problems if kind == "scenarios" else lq.comparison_problems
        return {"item": _library_item(kind, found[0], found[1], row), "draft": found[1], "stored": row,
                "readiness": gate, "problems": check(current), "stored_error": stored["error"]}

    @router.post("/library/import")
    async def library_import(body: Dict[str, Any] = Body(...), admin: dict = Depends(get_current_admin)):
        """Insert library records that are not stored yet, as REVIEW with provenance AI_GENERATED.
        Never overwrites or publishes. Situations in categories added by proposed migration 026
        are reported as needs_migration while the table's CHECK rejects them."""
        import expressions as ex
        import scenarios as sc
        from content_batches import LIBRARIES, LIBRARY_VERSION, PROVENANCE
        kind = _library_kind(str((body or {}).get("kind") or ""))
        (_scenarios_on if kind == "scenarios" else _comparisons_on)()
        from content_batches import LIBRARIES_V1
        batch = (body or {}).get("batch")
        if batch is not None and batch not in LIBRARIES[kind]:
            raise HTTPException(status_code=422, detail=f"batch must be one of {sorted(LIBRARIES[kind])}")
        if batch is not None and batch not in LIBRARIES_V1[kind]:
            # the second edition (thousands of records) is written to production only by the gated
            # import workflow (prod-content-write.yml: protected environment, verified backup, project
            # fingerprint, one transaction), never from the app
            raise HTTPException(status_code=409, detail="Second-edition batches are imported by the production "
                                "import workflow (docs/CONTENT_IMPORT_RUNBOOK.md), not from the app.")
        names = [batch] if batch else list(LIBRARIES_V1[kind])
        out: Dict[str, Any] = {"kind": kind, "version": LIBRARY_VERSION, "batches": names, "status": "REVIEW",
                               "added": [], "exists": [], "needs_migration": [], "not_ready": [], "failed": []}
        insert = repo.insert_scenario if kind == "scenarios" else repo.insert_comparison
        subject = "scenario:" if kind == "scenarios" else "comparison:"
        for name in names:
            for r in LIBRARIES[kind][name]:
                doc = {**r, "status": "REVIEW", "provenance": PROVENANCE}
                gate = sc.readiness(doc, reviewed=True) if kind == "scenarios" else \
                    ex.comparison_readiness(doc, reviewed=True)
                if not gate["ready"]:
                    out["not_ready"].append({"id": r["id"], "blocking": [b["code"] for b in gate["blocking"]]})
                    continue
                try:
                    ok = await insert(doc)
                except Exception as e:
                    if kind == "scenarios" and r.get("category") not in sc.STORED_CATEGORIES:
                        out["needs_migration"].append(r["id"])
                    else:
                        logging.getLogger("vocabist").warning("library import %s failed: %s", r["id"], type(e).__name__)
                        out["failed"].append(r["id"])
                    continue
                if not ok:
                    out["exists"].append(r["id"])
                    continue
                out["added"].append(r["id"])
                await repo.add_content_audit(subject + r["id"], "import", admin["user_id"], None,
                                             {"provenance": PROVENANCE, "status": "REVIEW", "batch": name,
                                              "version": LIBRARY_VERSION})
        if out["needs_migration"]:
            out["note"] = ("These situations use categories added by proposed migration 026, which is not "
                           "applied. Nothing else changed; import again after the owner applies it.")
        return out

    BULK_MAX = 100

    @router.post("/library/bulk-status")
    async def library_bulk_status(body: Dict[str, Any] = Body(...), admin: dict = Depends(get_current_admin)):
        """A person's decision on several pending library records at once.

        {"kind": "scenarios"|"comparisons", "ids": [...], "action": "reject"|"publish",
         "reason": "..." (reject: required, 3-500 characters), "reviewed": true (publish: required),
         "confirm": <the number of ids> (required: a typed count, so a stale selection cannot act)}

        Only rows that are still REVIEW change (the status functions compare the expected status, so a
        row someone else changed meanwhile is reported as a conflict and left alone). PUBLISHED rows
        are never touched. Publishing applies the same gate as the single-record route to every row.
        Each change writes its own audit row. Nothing is published without "reviewed": true."""
        import expressions as ex
        import scenarios as sc
        b = body if isinstance(body, dict) else {}
        kind = _library_kind(str(b.get("kind") or ""))
        (_scenarios_on if kind == "scenarios" else _comparisons_on)()
        ids = [str(i) for i in b.get("ids") or [] if isinstance(i, str) and i]
        ids = list(dict.fromkeys(ids))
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
        get = repo.get_scenario if kind == "scenarios" else repo.get_comparison
        setter = _scenario_status if kind == "scenarios" else _comparison_status
        out: Dict[str, Any] = {"kind": kind, "action": action, "changed": [], "skipped": [], "blocked": [],
                               "conflict": [], "not_found": []}
        for rid in ids:
            row = await get(rid)
            if not row:
                out["not_found"].append(rid)
                continue
            if row.get("status") != "REVIEW":
                out["skipped"].append({"id": rid, "status": row.get("status")})
                continue
            details: Dict[str, Any] = {"bulk": True, "count": len(ids)}
            if action == "publish":
                gate = sc.readiness(row, reviewed=True) if kind == "scenarios" else ex.comparison_readiness(row, reviewed=True)
                if not gate["ready"]:
                    out["blocked"].append({"id": rid, "blocking": [x["code"] for x in gate["blocking"]]})
                    continue
                details["reviewed"] = True
            try:
                await setter(rid, "PUBLISHED" if action == "publish" else "ARCHIVED", admin,
                             ("rejected: " + reason) if action == "reject" else (reason or None), details, "REVIEW")
            except HTTPException as e:
                (out["conflict"] if e.status_code == 409 else out["not_found"] if e.status_code == 404 else out["blocked"]).append(
                    rid if e.status_code in (404, 409) else {"id": rid, "blocking": ["STATUS_CHANGE_FAILED"]})
                continue
            out["changed"].append(rid)
        return out

    @router.post("/vocabulary/import-batch")
    async def import_word_batch(body: Dict[str, Any] = Body(...), admin: dict = Depends(get_current_admin)):
        """Add one Phase 7 word or expression batch as REVIEW, provenance AI_GENERATED.
        Existing headwords are never overwritten and nothing is published."""
        from content_ingest import ingest_word, _load_context
        from content_batches import WORD_BATCHES, PROVENANCE
        name = str((body or {}).get("batch") or "")
        if name not in WORD_BATCHES:
            raise HTTPException(status_code=422, detail=f"batch must be one of {sorted(WORD_BATCHES)}")
        ctx = await _load_context(repo)
        out: Dict[str, Any] = {"batch": name, "created": [], "exists": [], "rejected": []}
        for e in WORD_BATCHES[name]:
            r = await ingest_word(repo, dict(e), provenance=PROVENANCE, requested_status="REVIEW", context=ctx)
            out.get(r["action"], out["rejected"]).append(e["headword"])
            if r["action"] == "created":
                await repo.add_content_audit(r["id"], "import", admin["user_id"], None,
                                             {"provenance": PROVENANCE, "status": r["status"], "batch": name})
        return out

    @router.post("/articles/import-batch")
    async def import_article_batch(admin: dict = Depends(get_current_admin)):
        """Insert the Phase 7 articles that are not in the database yet, as REVIEW.
        Existing articles (same id) are left untouched."""
        from content_batches.articles_p7 import ARTICLES_P7
        topics = await _topics()
        added, skipped = [], []
        for a in ARTICLES_P7:
            if await repo.get_article_by_id(a["id"]) or not article_readiness(a, topics=topics, reviewed=True)["ready"]:
                skipped.append(a["id"])
                continue
            await repo.seed_articles([{**a, "status": "REVIEW", "provenance": "AI_GENERATED"}])
            added.append(a["id"])
            await repo.add_content_audit("article:" + a["id"], "import", admin["user_id"], None,
                                         {"provenance": "AI_GENERATED", "status": "REVIEW", "batch": "p7-articles"})
        return {"added": added, "skipped": skipped}

    @router.post("/scenarios/import-batch")
    async def import_scenario_batch(admin: dict = Depends(get_current_admin)):
        """Insert the Phase 7 scenarios that are not in the table yet, as REVIEW."""
        import scenarios as sc
        from content_batches.scenarios_p7 import SCENARIOS_P7
        _scenarios_on()
        added, skipped = [], []
        for s in SCENARIOS_P7:
            if not sc.readiness(s, reviewed=True)["ready"]:
                skipped.append(s["id"])
                continue
            if await repo.insert_scenario({**s, "status": "REVIEW", "provenance": "AI_GENERATED"}):
                added.append(s["id"])
                await repo.add_content_audit("scenario:" + s["id"], "import", admin["user_id"], None,
                                             {"provenance": "AI_GENERATED", "status": "REVIEW",
                                              "batch": "p7-scenarios"})
            else:
                skipped.append(s["id"])
        return {"added": added, "skipped": skipped}

    # ------------------------------------------------------------------ #
    # CONFUSED-WORD COMPARISONS — article lifecycle (migration 023)
    # ------------------------------------------------------------------ #
    def _comparisons_on() -> None:
        if not getattr(repo, "COMPARISONS_SQL", False):
            raise HTTPException(status_code=503, detail="Comparisons need migration 023 (PostgreSQL).")

    @router.get("/comparisons")
    async def admin_comparisons(status: Optional[str] = None, admin: dict = Depends(get_current_admin)):
        import expressions as ex
        _comparisons_on()
        rows = await repo.list_comparisons(status.upper() if status else None)
        return {"comparisons": [{**ex.comparison_summary(c), "status": c.get("status"), "provenance": c.get("provenance"),
                                 "reviewed_by": c.get("reviewed_by"), "reviewed_at": c.get("reviewed_at"),
                                 "quality": {k: [x["code"] for x in v] for k, v in ex.comparison_readiness(c).items()
                                             if k in ("blocking", "warnings")}} for c in rows], "total": len(rows)}

    @router.get("/comparisons/{comparison_id}")
    async def admin_comparison(comparison_id: str, admin: dict = Depends(get_current_admin)):
        import expressions as ex
        _comparisons_on()
        c = await repo.get_comparison(comparison_id)
        if not c:
            raise HTTPException(status_code=404, detail="Comparison not found")
        return {"comparison": c, "readiness": ex.comparison_readiness(c),
                "audit": await repo.get_content_audit("comparison:" + comparison_id)}

    @router.post("/comparisons/import-curated")
    async def import_curated_comparisons(admin: dict = Depends(get_current_admin)):
        import expressions as ex
        from expression_content import COMPARISONS, PROVENANCE as EXPR_PROVENANCE
        _comparisons_on()
        added, skipped = [], []
        for c in COMPARISONS:
            doc = {**c, "status": "REVIEW", "provenance": EXPR_PROVENANCE}
            if not ex.comparison_readiness(doc, reviewed=True)["ready"]:
                skipped.append(c["id"])
                continue
            if await repo.insert_comparison(doc):
                added.append(c["id"])
                await repo.add_content_audit("comparison:" + c["id"], "import", admin["user_id"], None,
                                             {"provenance": EXPR_PROVENANCE, "status": "REVIEW"})
            else:
                skipped.append(c["id"])
        return {"added": added, "skipped": skipped}

    EDITABLE_COMPARISON_FIELDS = {"title", "level", "summary", "items", "typical_errors", "questions", "regional_notes"}

    @router.patch("/comparisons/{comparison_id}")
    async def edit_comparison(comparison_id: str, body: Dict[str, Any] = Body(...),
                              admin: dict = Depends(get_current_admin)):
        import expressions as ex
        _comparisons_on()
        unknown = sorted(set(body or {}) - EDITABLE_COMPARISON_FIELDS)
        if not body or unknown:
            raise HTTPException(status_code=422, detail=f"Editable fields: {sorted(EDITABLE_COMPARISON_FIELDS)}")
        c = await repo.get_comparison(comparison_id)
        if not c:
            raise HTTPException(status_code=404, detail="Comparison not found")
        # A published row was reviewed by a person before publishing, and the editor making this
        # change is a person, so the review requirement (AI_NOT_REVIEWED) counts as met here.
        readiness = ex.comparison_readiness({**c, **body}, reviewed=c.get("status") == "PUBLISHED")
        if c.get("status") == "PUBLISHED" and not readiness["ready"]:
            raise HTTPException(status_code=422, detail={"message": "A published comparison must keep passing the checks",
                                                         "readiness": readiness})
        await repo.update_comparison(comparison_id, {**body, "updated_at": _now_iso()})
        await repo.add_content_audit("comparison:" + comparison_id, "edit", admin["user_id"], None,
                                     {"fields": sorted(body)})
        return {"comparison": await repo.get_comparison(comparison_id), "readiness": readiness}

    async def _comparison_status(cid: str, to: str, admin: dict, reason: Optional[str], details: Dict[str, Any],
                                 expected: Optional[str] = None) -> Dict[str, Any]:
        r = await repo.set_comparison_status(cid, to, admin["user_id"], reason, details, expected)
        st = (r or {}).get("status")
        if st == "not_found":
            raise HTTPException(status_code=404, detail="Comparison not found")
        if st == "conflict":
            raise HTTPException(status_code=409, detail="The comparison changed status meanwhile. Reload and try again.")
        if st not in ("changed", "unchanged"):
            raise HTTPException(status_code=503, detail="The status could not be changed. Please try again.")
        return r

    @router.post("/comparisons/{comparison_id}/publish")
    async def publish_comparison(comparison_id: str, body: Optional[Dict[str, Any]] = Body(default=None),
                                 admin: dict = Depends(get_current_admin)):
        import expressions as ex
        _comparisons_on()
        body = body if isinstance(body, dict) else {}
        reviewed = body.get("reviewed") is True
        c = await repo.get_comparison(comparison_id)
        if not c:
            raise HTTPException(status_code=404, detail="Comparison not found")
        readiness = ex.comparison_readiness(c, reviewed=reviewed)
        if not readiness["ready"]:
            raise HTTPException(status_code=400, detail={"message": "This comparison is not ready to publish",
                                                         "readiness": readiness})
        r = await _comparison_status(comparison_id, "PUBLISHED", admin, str(body.get("reason") or "")[:500] or None,
                                     {"reviewed": reviewed}, expected=c.get("status"))
        return {"comparison": await repo.get_comparison(comparison_id), "changed": r["status"] == "changed"}

    @router.post("/comparisons/{comparison_id}/archive")
    async def archive_comparison(comparison_id: str, body: Optional[Dict[str, Any]] = Body(default=None),
                                 admin: dict = Depends(get_current_admin)):
        _comparisons_on()
        reason = str((body or {}).get("reason") or "")[:500] or None
        await _comparison_status(comparison_id, "ARCHIVED", admin, reason, {"action": "archive"})
        return {"comparison": await repo.get_comparison(comparison_id)}

    EDITABLE_SCENARIO_FIELDS = {"title", "level", "objective", "context", "dialogue", "questions", "vocabulary",
                                "key_expressions", "regional_notes", "writing_task", "response_tasks"}

    @router.patch("/scenarios/{scenario_id}")
    async def edit_scenario(scenario_id: str, body: Dict[str, Any] = Body(...), admin: dict = Depends(get_current_admin)):
        import scenarios as sc
        _scenarios_on()
        unknown = sorted(set(body or {}) - EDITABLE_SCENARIO_FIELDS)
        if not body or unknown:
            raise HTTPException(status_code=422, detail=f"Editable fields: {sorted(EDITABLE_SCENARIO_FIELDS)}")
        s0 = await repo.get_scenario(scenario_id)
        if not s0:
            raise HTTPException(status_code=404, detail="Scenario not found")
        # A published row was reviewed by a person before publishing, and the editor making this
        # change is a person, so the review requirement (AI_NOT_REVIEWED) counts as met here.
        readiness = sc.readiness({**s0, **body}, reviewed=s0.get("status") == "PUBLISHED")
        if s0.get("status") == "PUBLISHED" and not readiness["ready"]:
            raise HTTPException(status_code=422, detail={"message": "A published scenario must keep passing the checks",
                                                         "readiness": readiness})
        await repo.update_scenario(scenario_id, {**body, "updated_at": _now_iso()})
        await repo.add_content_audit("scenario:" + scenario_id, "edit", admin["user_id"], None, {"fields": sorted(body)})
        return {"scenario": await repo.get_scenario(scenario_id), "readiness": readiness}

    @router.get("/vocabulary/{word_id}/readiness")
    async def readiness(word_id: str, admin: dict = Depends(get_current_admin)):
        w = await repo.get_word(word_id)
        if not w:
            raise HTTPException(status_code=404, detail="Word not found")
        return await _publish_check(word_id, w, reviewed=False)

    @router.get("/vocabulary/{word_id}/audit")
    async def content_audit(word_id: str, admin: dict = Depends(get_current_admin)):
        hist = await repo.get_content_audit(word_id)
        return {"word_id": word_id, "available": hist is not None, "entries": hist or []}

    @router.post("/vocabulary/{word_id}/regenerate")
    async def regenerate_field(
        word_id: str, body: RegenerateFieldBody, admin: dict = Depends(get_current_admin),
        proposal: bool = Query(False, description="Return the value without saving it"),
    ):
        """SEC-01: AI output never overwrites published or archived content. For a PUBLISHED or ARCHIVED word the
        value is returned as a proposal (saving it is a normal, validated PATCH by a person); for DRAFT/REVIEW it
        is saved only if the word stays structurally valid, and the change is audited with field and model."""
        from ai.tasks import enrichment
        w = await repo.get_word(word_id)
        if not w:
            raise HTTPException(status_code=404, detail="Word not found")
        await rate_limit.consume(repo, "admin_ai", admin["user_id"])
        try:
            out = await enrichment.regenerate_field(
                w, body.field, prefer_model=body.model, admin_id=admin["user_id"],
            )
        except AIError as e:
            raise HTTPException(status_code=502, detail=f"Regeneration failed: {e.code}")
        base = {"field": out["field"], "value": out["value"], "model": out["model_key"],
                "fallback_used": out["fallback_used"]}
        if proposal or w.get("status") in ("PUBLISHED", "ARCHIVED"):
            return {**base, "saved": False, "proposal": True, "word": w,
                    "note": "Not saved. Review the value and save it with PATCH /vocabulary/{id}."}
        merged = {**w, out["json_key"]: out["value"]}
        validation = await _validate(word_id, merged)
        problems = model_field_problems(merged)
        if not validation["valid"] or problems:
            return {**base, "saved": False, "proposal": True, "word": w,
                    "validation": _public_validation(validation), "problems": problems,
                    "note": "Not saved: the word would no longer be valid with this value."}
        await repo.update_word(word_id, {out["json_key"]: out["value"], "updated_at": _now_iso()})
        await repo.add_content_audit(word_id, "regenerate", admin["user_id"], None,
                                     {"field": out["field"], "model": out["model_key"],
                                      "fallback_used": bool(out["fallback_used"])})
        updated = await repo.get_word(word_id)
        return {**base, "saved": True, "proposal": False, "word": updated}

    async def _publish_one(word_id: str, admin: dict, body: Optional[Dict[str, Any]]) -> Dict[str, Any]:
        body = body if isinstance(body, dict) else {}
        reviewed = body.get("reviewed") is True
        reason = str(body.get("reason") or "").strip()[:500] or None
        w = await repo.get_word(word_id)
        if not w:
            raise HTTPException(status_code=404, detail="Word not found")
        if w.get("status") == "ARCHIVED":
            # a rejected word never becomes publishable silently: reopen it for review first (audited)
            raise HTTPException(status_code=409, detail=ARCHIVED_NOT_PUBLISHABLE)
        check = await _publish_check(word_id, w, reviewed)
        if not check["ok"]:
            raise HTTPException(status_code=400, detail={"message": "This word is not ready to publish",
                                                         "validation": _public_validation(check["validation"]),
                                                         "readiness": check["readiness"]})
        # expected = the status just checked: an edit or status change in between is refused
        r = await _change_status(word_id, "PUBLISHED", admin, reason, _publish_details(check, reviewed),
                                 expected=w.get("status"))
        return {"word": await repo.get_word(word_id), "status": "PUBLISHED", "changed": r["status"] == "changed",
                "warnings": check["readiness"]["warnings"]}

    @router.post("/vocabulary/{word_id}/approve")
    async def approve(word_id: str, body: Optional[Dict[str, Any]] = Body(default=None),
                      admin: dict = Depends(get_current_admin)):
        return await _publish_one(word_id, admin, body)

    @router.post("/vocabulary/{word_id}/publish")
    async def publish(word_id: str, body: Optional[Dict[str, Any]] = Body(default=None),
                      admin: dict = Depends(get_current_admin)):
        """Publish one word. Body (optional): {"reviewed": true} confirms a person checked
        AI-generated content; {"reason": "..."} is kept in the audit log."""
        return await _publish_one(word_id, admin, body)

    async def _archive_word(word_id: str, admin: dict, reason: str, action: str) -> Dict[str, Any]:
        w = await repo.get_word(word_id)
        if not w:
            raise HTTPException(status_code=404, detail="Word not found")
        # expected = the status the reviewer acted on: a concurrent publish or edit is a 409, not overwritten
        r = await _change_status(word_id, "ARCHIVED", admin, reason, {"action": action, "from": w.get("status")},
                                 expected=w.get("status"))
        return {"word": await repo.get_word(word_id), "status": "ARCHIVED", "reason": reason,
                "changed": r["status"] == "changed"}

    @router.post("/vocabulary/{word_id}/reject")
    async def reject(word_id: str, body: RejectBody, admin: dict = Depends(get_current_admin)):
        """Reject (archive) a word. A reason of at least 3 characters is required and kept in the audit log."""
        return await _archive_word(word_id, admin, _required_reason(body.reason), "reject")

    @router.post("/vocabulary/{word_id}/archive")
    async def archive(word_id: str, body: Optional[RejectBody] = Body(default=None), admin: dict = Depends(get_current_admin)):
        """Archive (for a published word: remove it from learners). Same reason rule as reject."""
        return await _archive_word(word_id, admin, _required_reason(body.reason if body else None), "archive")

    @router.post("/vocabulary/{word_id}/reopen")
    async def reopen(word_id: str, body: RejectBody, admin: dict = Depends(get_current_admin)):
        """Return an archived (rejected) word to REVIEW, with a reason. The only way back towards publishing:
        the word then needs a fresh review and passes the full publish gate again."""
        reason = _required_reason(body.reason)
        w = await repo.get_word(word_id)
        if not w:
            raise HTTPException(status_code=404, detail="Word not found")
        if w.get("status") != "ARCHIVED":
            raise HTTPException(status_code=409, detail="Only an archived (rejected) word can be reopened for review")
        await _change_status(word_id, "REVIEW", admin, reason, {"action": "reopen"}, expected="ARCHIVED")
        return {"word": await repo.get_word(word_id), "status": "REVIEW", "reason": reason}

    # ------------------------------------------------------------------ #
    # AI SERVICES — translation / embedding / multimodal (admin-controlled)
    # ------------------------------------------------------------------ #
    @router.post("/ai/translate")
    async def translate(body: TranslateBody, admin: dict = Depends(get_current_admin)):
        await rate_limit.consume(repo, "admin_ai", admin["user_id"])
        _audit_log_line("ai.translate", admin, None, chars=len(body.text or ""))
        try:
            return await t_translation.translate(
                body.text, source_language=body.source_language,
                target_language=body.target_language, prefer_model=body.model,
                admin_id=admin["user_id"],
            )
        except AIError as e:
            raise HTTPException(status_code=502, detail=f"Translation failed: {e.code}")

    @router.post("/ai/embed")
    async def embed(payload: Dict[str, Any], admin: dict = Depends(get_current_admin)):
        text = str(payload.get("text", "")).strip()
        if not text:
            raise HTTPException(status_code=400, detail="text is required")
        if len(text) > 8000:
            raise HTTPException(status_code=422, detail="text is limited to 8000 characters")
        await rate_limit.consume(repo, "admin_ai", admin["user_id"])
        _audit_log_line("ai.embed", admin, None, chars=len(text))
        input_type = payload.get("input_type", "query")
        try:
            if input_type == "passage":
                return await t_embeddings.embed_passages([text], admin_id=admin["user_id"])
            return await t_embeddings.embed_query(text, admin_id=admin["user_id"])
        except AIError as e:
            raise HTTPException(status_code=502, detail=f"Embedding failed: {e.code}")

    @router.post("/ai/multimodal/extract")
    async def multimodal_extract(payload: Dict[str, Any], admin: dict = Depends(get_current_admin)):
        image = str(payload.get("image", "")).strip()  # data URL
        if not image.startswith("data:image"):
            raise HTTPException(status_code=400, detail="image must be a data URL")
        await rate_limit.consume(repo, "admin_ai", admin["user_id"])
        try:
            out = await t_multimodal.extract_from_image(
                image, max_words=int(payload.get("max_words", 15)),
                instruction=str(payload.get("instruction", "")),
                admin_id=admin["user_id"],
            )
        except AIError as e:
            raise HTTPException(status_code=502, detail=f"Extraction failed: {e.code}")
        entries = out.get("entries", [])
        # AI_GENERATED always lands in REVIEW (content_ingest.resolve_status): nothing is published here
        ingest = await bulk_ingest(repo, entries, provenance="AI_GENERATED") if entries else {"created": 0}
        _audit_log_line("ai.multimodal.extract", admin, None, extracted=len(entries),
                        created=(ingest or {}).get("created"), model=out.get("model_key"))
        return {"extracted": len(entries), "ingested": ingest, "model": out.get("model_key")}

    # ------------------------------------------------------------------ #
    # EMBEDDINGS — Admin management
    # ------------------------------------------------------------------ #
    @router.get("/embeddings/status")
    async def embedding_status(admin: dict = Depends(get_current_admin)):
        from ai.registry import active_embedding_identity
        _, emb_model, emb_version, _ = active_embedding_identity()
        stats = await repo.get_embedding_stats(emb_model, emb_version)
        return stats

    @router.post("/embeddings/jobs")
    async def create_embedding_job(
        payload: Dict[str, Any] = {},
        admin: dict = Depends(get_current_admin),
    ):
        mode = payload.get("mode", "missing")
        if mode not in ("missing", "stale", "all", "selected"):
            raise HTTPException(status_code=400, detail="Invalid mode")
        if mode == "all" and payload.get("confirm") != "all":
            raise HTTPException(status_code=422, detail='Re-embedding every word needs {"confirm": "all"}')
        word_ids = payload.get("word_ids")
        if word_ids is not None and (not isinstance(word_ids, list) or len(word_ids) > 500):
            raise HTTPException(status_code=422, detail="word_ids must be a list of at most 500 ids")
        idem_key = payload.get("idempotency_key")
        if idem_key is not None and (not isinstance(idem_key, str) or len(idem_key.strip()) > 128):
            raise HTTPException(status_code=422, detail="idempotency_key must be a string of at most 128 characters")
        await rate_limit.consume(repo, "admin_ai", admin["user_id"])
        _audit_log_line("ai.embeddings.job", admin, None, mode=mode, selected=len(word_ids or []))
        job = await embedding_jobs.create_embedding_job(
            repo,
            mode=mode,
            word_ids=word_ids,
            admin_id=admin["user_id"],
            idempotency_key=idem_key.strip() if idem_key and idem_key.strip() else None,
        )
        return job

    @router.get("/embeddings/jobs")
    async def list_embedding_jobs(admin: dict = Depends(get_current_admin)):
        jobs_list = await repo.list_embedding_jobs(limit=50)
        return {"jobs": jobs_list}

    # ------------------------------------------------------------------ #
    # MODEL INSIGHTS — enhanced analytics
    # ------------------------------------------------------------------ #
    @router.get("/ai/insights")
    async def get_insights(
        model: Optional[str] = None,
        task: Optional[str] = None,
        provider: Optional[str] = None,
        days: int = Query(30, ge=1, le=366),
        admin: dict = Depends(get_current_admin),
    ):
        return await ai_insights.model_insights(
            model_filter=model,
            task_filter=task,
            provider_filter=provider,
            days=days,
        )

    # ------------------------------------------------------------------ #
    # BULK VOCABULARY — enhanced generation with full config
    # ------------------------------------------------------------------ #
    @router.post("/vocabulary/bulk-generate")
    async def bulk_generate(payload: Dict[str, Any], admin: dict = Depends(get_current_admin),
                            idempotency_key: Optional[str] = Header(None, alias="Idempotency-Key")):
        count = int(payload.get("count", 10))
        if count > 500:
            raise HTTPException(status_code=400, detail="Maximum 500 words per job")
        if count > 100:
            # Require confirmation for large jobs
            confirmed = payload.get("confirmed", False)
            if not confirmed:
                return {
                    "requires_confirmation": True,
                    "message": f"You are about to generate {count} vocabulary items. This will consume significant AI resources.",
                    "count": count,
                }
        body = GenerateBody(
            count=count,
            cefr=payload.get("cefr"),
            topic=payload.get("topic"),
            part_of_speech=payload.get("part_of_speech"),
            exam=payload.get("exam"),
            vocabulary_type=payload.get("vocabulary_type"),
            model=payload.get("model"),
            enrichment_level=payload.get("enrichment_level", "standard"),
            token_budget=payload.get("token_budget"),
            cost_budget=payload.get("cost_budget"),
        )
        if body.cefr and body.cefr not in {"A1", "A2", "B1", "B2", "C1", "C2"}:
            raise HTTPException(status_code=400, detail="Invalid CEFR")
        if body.exam:
            slugs = await repo.get_exam_slugs()
            if body.exam not in slugs:
                raise HTTPException(status_code=400, detail=f"Unknown exam '{body.exam}'")
        return await _start_generation_job(body.model_dump(), admin["user_id"], idempotency_key)

    # ------------------------------------------------------------------ #
    # BULK APPROVE / REJECT
    # ------------------------------------------------------------------ #
    def _bulk_ids(payload: Dict[str, Any]) -> List[str]:
        """SEC-05: 1 to 100 distinct ids, and "confirm" equal to their number (a typed count, so a stale or
        accidental selection cannot act)."""
        raw = payload.get("word_ids") if isinstance(payload, dict) else None
        if not isinstance(raw, list) or not raw:
            raise HTTPException(status_code=400, detail="No word IDs provided")
        ids = list(dict.fromkeys(str(i) for i in raw if isinstance(i, str) and i))
        if len(ids) > BULK_MAX:
            raise HTTPException(status_code=422, detail=f"At most {BULK_MAX} words per request")
        if payload.get("confirm") != len(ids):
            raise HTTPException(status_code=422, detail="confirm must equal the number of selected words")
        return ids

    async def _words_map(word_ids: List[str]) -> Dict[str, Dict[str, Any]]:
        try:
            rows = await repo.find_words_by_ids(word_ids)
        except NotImplementedError:
            rows = [w for wid in word_ids if (w := await repo.get_word(wid))]
        return {w["id"]: w for w in rows}

    @router.post("/vocabulary/bulk-approve")
    async def bulk_approve(payload: Dict[str, Any], admin: dict = Depends(get_current_admin)):
        word_ids = _bulk_ids(payload)
        if "reviewed" in payload and payload.get("reviewed") is not True:
            raise HTTPException(
                status_code=422,
                detail="Confirm that you have reviewed these words (reviewed: true) before publishing",
            )
        results = {"published": 0, "failed": 0, "errors": []}
        reviewed = payload.get("reviewed") is True
        exam_slugs = await repo.get_exam_slugs()
        words_by_id = await _words_map(word_ids)
        id_by_key, known_ids = await _targeted_id_by_key(list(words_by_id.values()))
        for wid in word_ids:
            try:
                w = words_by_id.get(wid)
                if not w:
                    results["failed"] += 1
                    results["errors"].append({"id": wid, "error": "Not found"})
                    continue
                if w.get("status") == "ARCHIVED":
                    results["failed"] += 1
                    results["errors"].append({"id": wid, "error": "Archived (rejected): reopen it for review first"})
                    continue
                check = await _publish_check(wid, w, reviewed, id_by_key, exam_slugs=exam_slugs, known_word_ids=known_ids)
                if not check["ok"]:
                    results["failed"] += 1
                    codes = [x["code"] for x in check["validation"]["errors"] + check["readiness"]["blocking"]]
                    results["errors"].append({"id": wid, "error": "Not ready to publish", "codes": codes[:20]})
                    continue
                r = await repo.set_word_status(wid, "PUBLISHED", admin["user_id"], "bulk publish",
                                               _publish_details(check, reviewed), w.get("status"))
                if (r or {}).get("status") in ("changed", "unchanged"):
                    results["published"] += 1
                else:
                    results["failed"] += 1
                    results["errors"].append({"id": wid, "error": (r or {}).get("status") or "not changed"})
            except Exception as e:
                results["failed"] += 1
                results["errors"].append({"id": wid, "error": type(e).__name__})
        return results

    @router.post("/vocabulary/bulk-reject")
    async def bulk_reject(payload: Dict[str, Any], admin: dict = Depends(get_current_admin)):
        word_ids = _bulk_ids(payload)
        reason = _required_reason(payload.get("reason"))
        # rejects words awaiting review (REVIEW / DRAFT) only: a published word is unpublished one at a time,
        # with its own confirmation (POST /vocabulary/{id}/archive); an archived one is left as it is
        results: Dict[str, Any] = {"rejected": 0, "failed": 0, "skipped": []}
        words_by_id = await _words_map(word_ids)
        for wid in word_ids:
            try:
                w = words_by_id.get(wid)
                if not w:
                    results["failed"] += 1
                    results.setdefault("errors", []).append({"id": wid, "error": "Not found"})
                    continue
                if w.get("status") not in ("REVIEW", "DRAFT"):
                    results["skipped"].append({"id": wid, "status": w.get("status")})
                    continue
                r = await repo.set_word_status(wid, "ARCHIVED", admin["user_id"], reason,
                                               {"action": "bulk_reject"}, w.get("status"))
                if (r or {}).get("status") in ("changed", "unchanged"):
                    results["rejected"] += 1
                    results.setdefault("succeeded", []).append(wid)
                else:
                    results["failed"] += 1
                    results.setdefault("errors", []).append({"id": wid, "error": (r or {}).get("status") or "not changed"})
            except Exception as e:
                results["failed"] += 1
                results.setdefault("errors", []).append({"id": wid, "error": type(e).__name__})
        return results

    # -----------------------------------------------------------------------
    # M1.5 Verified Indian Exam Content & Syllabus Review (admin-only)
    # -----------------------------------------------------------------------
    @router.get("/exams/sources")
    async def admin_exam_sources(exam_slug: Optional[str] = None, admin: dict = Depends(get_current_admin)):
        import indian_exam_content as _iec
        sources = _iec.get_sources_for_exam(exam_slug) if exam_slug else list(_iec.OFFICIAL_SOURCE_REGISTRY)
        return {
            "total": len(sources),
            "sources": [{**s, "freshness": _iec.check_source_freshness(s)} for s in sources],
        }

    @router.post("/exams/content/validate")
    async def admin_exam_content_validate(body: Dict[str, Any] = Body(...), admin: dict = Depends(get_current_admin)):
        import indian_exam_content as _iec
        records = body.get("records")
        if not isinstance(records, list):
            raise HTTPException(status_code=422, detail="'records' must be a list")
        existing = set(body.get("existing_fingerprints") or [])
        return _iec.ingest_exam_content_batch(records, existing_fingerprints=existing)

    @router.post("/exams/content/review")
    async def admin_exam_content_review(body: Dict[str, Any] = Body(...), admin: dict = Depends(get_current_admin)):
        import indian_exam_content as _iec
        item = body.get("item")
        to_status = body.get("to_status")
        reason = str(body.get("reason") or "")
        if not isinstance(item, dict) or not isinstance(to_status, str):
            raise HTTPException(status_code=422, detail="'item' (dict) and 'to_status' (str) are required")
        if to_status.strip().lower() == "approved":
            raise HTTPException(status_code=409, detail={
                "code": "approval_requires_persisted_review", "persisted": False,
                "message": "Approve through POST /api/admin/exams/review/items/{fingerprint}/decision (persisted, "
                           "server-validated, migration 047). This endpoint only checks a transition and stores "
                           "nothing, so it never approves."})
        result = _iec.transition_review_status(
            item, to_status, reviewer_id=admin["user_id"], reason=reason,
        )
        if not result["ok"]:
            raise HTTPException(status_code=400, detail=result["error"])
        return {**result, "persisted": False, "simulation": True}

    @router.get("/exams/review-queue")
    async def admin_exam_review_queue(
        exam_slug: Optional[str] = None,
        status: Optional[str] = None,
        admin: dict = Depends(get_current_admin),
    ):
        import indian_exam_content as _iec
        queue = _iec.get_review_queue(exam_slug=exam_slug, status=status)
        summary = _iec.get_review_queue_summary(exam_slug=exam_slug)
        return {"total": len(queue), "summary": summary, "items": queue}

    @router.get("/exams/coverage")
    async def admin_exam_coverage_all(admin: dict = Depends(get_current_admin)):
        import indian_exam_content as _iec
        slugs = sorted(_iec.OFFICIAL_DOMAINS.keys())
        reports = [
            _iec.compute_exam_coverage(slug, content_items=_iec.get_all_populated_items(slug))
            for slug in slugs
        ]
        return {
            "total_exams": len(reports),
            "review_summary": _iec.get_review_queue_summary(),
            "exams": reports,
        }

    @router.get("/raman/feedback")
    async def admin_raman_feedback(admin: dict = Depends(get_current_admin)):
        """Legacy Expo route: the same suppressed counts as GET /api/admin/raman/metrics (D-06)."""
        import raman as _raman
        from admin_platform import suppress_partition
        s = _raman.raman_store.list_feedback_summary()
        total, parts = suppress_partition(s["total"], {"helpful": s["helpful"], "not_helpful": s["not_helpful"]})
        return {"total": total, **parts}

    return router
