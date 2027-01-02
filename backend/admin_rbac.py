"""Admin 2.0 roles and permissions (docs/ADMIN_2_0_AUDIT_AND_BLUEPRINT.md, D-03, D-08).

Administrator access has three layers, all evaluated on the server for every request:

1. ``is_admin_user`` (admin_routes.py): the account's email is in ``ADMIN_EMAILS`` (and, when set, its
   user id is in ``ADMIN_USER_IDS``). Unchanged from before Admin 2.0.
2. ``ADMIN_ROLES``: an explicit role assignment per user id, for example
   ``ADMIN_ROLES="user_3f2a9c1b7d0e:super_admin,user_77aa00bb11cc:content_publisher+analyst"``.
3. Each admin route declares one permission (``ROUTE_PERMISSIONS``). The caller must hold it.

Fail closed: when ``ADMIN_ROLES`` is unset, empty or unparsable, nobody holds any permission. An entry with
an unknown role or a malformed user id grants nothing and is reported by ``diagnostics()``; the other valid
entries still apply. No role is ever assigned implicitly and there is no automatic super_admin. The first
super_admin is configured with the bootstrap procedure in the blueprint (section 8.1.1).

Optional in-app layer (SC-08, migration 047, ADMIN_IN_APP_ROLES=true): a super_admin may add non-super_admin
roles to allowlisted administrators from the console. See ``context_for_async``.
"""
from __future__ import annotations

import hashlib
import os
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Dict, FrozenSet, List, Optional, Tuple

# --------------------------------------------------------------------------------------------- permissions
PERMISSIONS: Dict[str, str] = {
    "dashboard.read": "Open the admin dashboard and its aggregate figures",
    "content.read": "Read content, review queues, readiness and content audit history",
    "content.edit": "Edit content fields and request regenerated field proposals",
    "content.publish": "Publish, archive, reject and reopen individual content items",
    "content.bulk": "Bulk publish or reject (at most 100 items, typed count)",
    "content.import": "Import curated batches and library records (imports land in review)",
    "content.prereview.run": "Run the NVIDIA editorial pre-review (advice only, never publishes)",
    "exams.review": "Validate exam content and use the exam review tools",
    "ai.read": "Read AI providers, models, routing, usage, budgets, health and settings audit",
    "ai.configure": "Change AI routing, budgets and monitor settings for non-protected models",
    "ai.protected": "Change protected models (Nemotron Lightning and Bolt): disable, remove, demote",
    "ai.jobs.run": "Start, cancel and resume generation, embedding and extraction jobs; ping models",
    "users.read": "Search users and read account summaries (email masked)",
    "users.pii": "See full email addresses and profile details",
    "support.sessions": "Sign a user out of every device",
    "support.verification": "Resend a user's email verification",
    "support.reset": "Send a user a password reset email",
    "support.cases": "Open, note, resolve and escalate support cases",
    "billing.read_limited": "Read redacted billing-event metadata (support)",
    "billing.read": "Read full billing events and entitlement history",
    "entitlements.grant": "Grant Pro through admin_grant_entitlement",
    "entitlements.revoke": "Revoke admin-granted Pro through admin_revoke_entitlement",
    "moderation.act": "Read and resolve social moderation reports",
    "games.read": "Read the game catalogue, Guess the Image catalogue and game statistics",
    "games.preview": "Preview a Daily Treasure Hunt, including its answers (writes nothing)",
    "raman.read": "Read aggregate Raman counts (never conversations, messages or comments)",
    "analytics.read": "Read platform analytics (aggregates only)",
    "flags.read": "Read feature flags and their history",
    "flags.manage": "Change non-privileged feature flags",
    "flags.manage_privileged": "Change privileged feature flags",
    "announcements.read": "Read and preview announcements",
    "announcements.draft": "Create and edit announcement drafts",
    "announcements.schedule": "Schedule an announcement",
    "announcements.publish": "Publish, unpublish and archive announcements",
    "audit.read": "Read the unified audit log (limited to the role's domains)",
    "admins.read": "Read the effective role map, role diagnostics and role-change history",
    "admins.manage": "Assign and remove in-app roles for allowlisted administrators (never super_admin; "
                     "needs ADMIN_IN_APP_ROLES=true and migration 047)",
}

# Permissions that also need a fresh step-up re-authentication for the same session (D-04, OI-02).
STEP_UP_PERMISSIONS: FrozenSet[str] = frozenset({
    "entitlements.grant", "entitlements.revoke", "support.reset", "admins.manage",
    "ai.protected", "flags.manage_privileged",
})

_ALL = frozenset(PERMISSIONS)

ROLES: Dict[str, FrozenSet[str]] = {
    "super_admin": _ALL,
    "platform_ops": frozenset({
        "dashboard.read", "content.read", "ai.read", "ai.configure", "ai.jobs.run", "games.read",
        "raman.read", "analytics.read", "flags.read", "flags.manage", "announcements.read", "audit.read",
    }),
    "content_publisher": frozenset({
        "dashboard.read", "content.read", "content.edit", "content.publish", "content.bulk", "content.import",
        "content.prereview.run", "exams.review", "ai.read", "ai.jobs.run", "games.read", "games.preview",
        "raman.read", "analytics.read", "flags.read", "announcements.read", "announcements.draft",
        "announcements.schedule", "announcements.publish", "audit.read",
    }),
    "content_editor": frozenset({
        "dashboard.read", "content.read", "content.edit", "content.prereview.run", "ai.read", "games.read",
        "announcements.read", "announcements.draft",
    }),
    "support": frozenset({
        "dashboard.read", "users.read", "users.pii", "support.sessions", "support.verification",
        "support.reset", "support.cases", "billing.read_limited", "audit.read",
    }),
    "billing_admin": frozenset({
        "dashboard.read", "users.read", "users.pii", "billing.read", "billing.read_limited",
        "entitlements.grant", "entitlements.revoke", "analytics.read", "audit.read",
    }),
    "moderator": frozenset({"dashboard.read", "users.read", "moderation.act", "audit.read"}),
    "analyst": frozenset({"dashboard.read", "content.read", "ai.read", "games.read", "raman.read",
                          "analytics.read"}),
}

# Which audit sources each role may read through GET /api/admin/audit (super_admin: all).
AUDIT_DOMAINS: Dict[str, FrozenSet[str]] = {
    "platform_ops": frozenset({"ai", "admin"}),
    "content_publisher": frozenset({"content"}),
    "support": frozenset({"support"}),
    "billing_admin": frozenset({"billing"}),
    "moderator": frozenset({"moderation"}),
}
AUDIT_SOURCES = ("admin", "content", "billing", "ai", "moderation", "support")

# ---------------------------------------------------------------------------------- route -> permission map
# Every route of the admin router must be listed here. admin_routes.get_current_admin looks the current route
# up at request time and refuses (403) a route that is missing: an unmapped route is never open.
ROUTE_PERMISSIONS: Dict[Tuple[str, str], str] = {
    ("POST", "/api/admin/entitlements/grant"): "entitlements.grant",
    ("POST", "/api/admin/entitlements/revoke"): "entitlements.revoke",
    ("GET", "/api/admin/entitlements/{user_id}"): "billing.read_limited",
    ("GET", "/api/admin/dashboard"): "dashboard.read",
    ("GET", "/api/admin/ai/providers"): "ai.read",
    ("GET", "/api/admin/providers/readiness"): "dashboard.read",
    ("GET", "/api/admin/ai/models"): "ai.read",
    ("POST", "/api/admin/ai/models/{key}/toggle"): "ai.configure",
    ("POST", "/api/admin/ai/models/{key}/ping"): "ai.jobs.run",
    ("GET", "/api/admin/ai/routing"): "ai.read",
    ("PUT", "/api/admin/ai/routing"): "ai.configure",
    ("GET", "/api/admin/ai/usage"): "ai.read",
    ("GET", "/api/admin/ai/benchmark"): "ai.read",
    ("GET", "/api/admin/ai/health"): "ai.read",
    ("GET", "/api/admin/ai/budgets"): "ai.read",
    ("PUT", "/api/admin/ai/budgets"): "ai.configure",
    ("GET", "/api/admin/ai/settings/audit"): "ai.read",
    ("POST", "/api/admin/ai/state/import-legacy"): "ai.configure",
    ("GET", "/api/admin/ai/monitor"): "ai.read",
    ("GET", "/api/admin/ai/monitor/history"): "ai.read",
    ("POST", "/api/admin/ai/monitor/{key}/check"): "ai.jobs.run",
    ("PUT", "/api/admin/ai/monitor/settings"): "ai.configure",
    ("PUT", "/api/admin/ai/monitor/{key}"): "ai.configure",
    ("GET", "/api/admin/ai/jobs"): "ai.read",
    ("POST", "/api/admin/ai/jobs"): "ai.jobs.run",
    ("POST", "/api/admin/ai/jobs/import-legacy"): "ai.jobs.run",
    ("GET", "/api/admin/ai/jobs/{job_id}"): "ai.read",
    ("POST", "/api/admin/ai/jobs/{job_id}/cancel"): "ai.jobs.run",
    ("POST", "/api/admin/ai/jobs/{job_id}/resume"): "ai.jobs.run",
    ("GET", "/api/admin/vocabulary/review"): "content.read",
    ("GET", "/api/admin/vocabulary/all"): "content.read",
    ("GET", "/api/admin/vocabulary/{word_id}"): "content.read",
    ("PATCH", "/api/admin/vocabulary/{word_id}"): "content.edit",
    ("GET", "/api/admin/prereview/status"): "content.read",
    ("POST", "/api/admin/prereview/run"): "content.prereview.run",
    ("GET", "/api/admin/prereview"): "content.read",
    ("GET", "/api/admin/prereview/{kind}/{item_id}"): "content.read",
    ("POST", "/api/admin/prereview/word/{word_id}/accept"): "content.edit",
    ("GET", "/api/admin/content/{kind}"): "content.read",
    ("GET", "/api/admin/content/{kind}/{item_id}"): "content.read",
    ("POST", "/api/admin/content/{kind}/{item_id}/publish"): "content.publish",
    ("POST", "/api/admin/content/{kind}/{item_id}/reject"): "content.publish",
    ("POST", "/api/admin/content/{kind}/{item_id}/reopen"): "content.publish",
    ("POST", "/api/admin/content/{kind}/bulk-status"): "content.bulk",
    ("GET", "/api/admin/articles"): "content.read",
    ("GET", "/api/admin/articles/{article_id}"): "content.read",
    ("PATCH", "/api/admin/articles/{article_id}"): "content.edit",
    ("POST", "/api/admin/articles/{article_id}/publish"): "content.publish",
    ("POST", "/api/admin/articles/{article_id}/archive"): "content.publish",
    ("GET", "/api/admin/scenarios"): "content.read",
    ("GET", "/api/admin/scenarios/{scenario_id}"): "content.read",
    ("POST", "/api/admin/scenarios/import-curated"): "content.import",
    ("POST", "/api/admin/scenarios/{scenario_id}/publish"): "content.publish",
    ("POST", "/api/admin/scenarios/{scenario_id}/archive"): "content.publish",
    ("POST", "/api/admin/vocabulary/import-expressions"): "content.import",
    ("GET", "/api/admin/content-batches"): "content.read",
    ("GET", "/api/admin/library"): "content.read",
    ("GET", "/api/admin/library/{kind}/{record_id}"): "content.read",
    ("POST", "/api/admin/library/import"): "content.import",
    ("POST", "/api/admin/library/bulk-status"): "content.bulk",
    ("POST", "/api/admin/vocabulary/import-batch"): "content.import",
    ("POST", "/api/admin/articles/import-batch"): "content.import",
    ("POST", "/api/admin/scenarios/import-batch"): "content.import",
    ("GET", "/api/admin/comparisons"): "content.read",
    ("GET", "/api/admin/comparisons/{comparison_id}"): "content.read",
    ("POST", "/api/admin/comparisons/import-curated"): "content.import",
    ("PATCH", "/api/admin/comparisons/{comparison_id}"): "content.edit",
    ("POST", "/api/admin/comparisons/{comparison_id}/publish"): "content.publish",
    ("POST", "/api/admin/comparisons/{comparison_id}/archive"): "content.publish",
    ("PATCH", "/api/admin/scenarios/{scenario_id}"): "content.edit",
    ("GET", "/api/admin/vocabulary/{word_id}/readiness"): "content.read",
    ("GET", "/api/admin/vocabulary/{word_id}/audit"): "content.read",
    ("POST", "/api/admin/vocabulary/{word_id}/regenerate"): "content.edit",
    ("POST", "/api/admin/vocabulary/{word_id}/approve"): "content.publish",
    ("POST", "/api/admin/vocabulary/{word_id}/publish"): "content.publish",
    ("POST", "/api/admin/vocabulary/{word_id}/reject"): "content.publish",
    ("POST", "/api/admin/vocabulary/{word_id}/archive"): "content.publish",
    ("POST", "/api/admin/vocabulary/{word_id}/reopen"): "content.publish",
    ("POST", "/api/admin/ai/translate"): "ai.jobs.run",
    ("POST", "/api/admin/ai/embed"): "ai.jobs.run",
    ("POST", "/api/admin/ai/multimodal/extract"): "ai.jobs.run",
    ("GET", "/api/admin/embeddings/status"): "ai.read",
    ("POST", "/api/admin/embeddings/jobs"): "ai.jobs.run",
    ("GET", "/api/admin/embeddings/jobs"): "ai.read",
    ("GET", "/api/admin/ai/insights"): "ai.read",
    ("POST", "/api/admin/vocabulary/bulk-generate"): "ai.jobs.run",
    ("POST", "/api/admin/vocabulary/bulk-approve"): "content.bulk",
    ("POST", "/api/admin/vocabulary/bulk-reject"): "content.bulk",
    ("GET", "/api/admin/exams/sources"): "content.read",
    ("POST", "/api/admin/exams/content/validate"): "exams.review",
    ("POST", "/api/admin/exams/content/review"): "exams.review",
    ("GET", "/api/admin/exams/review-queue"): "content.read",
    ("GET", "/api/admin/exams/coverage"): "content.read",
    ("GET", "/api/admin/raman/feedback"): "raman.read",
}

# Routes that need an administrator (is_admin_user) but no particular permission: /me and the step-up
# routes, so an admin without roles can see why access is refused and can re-authenticate.
ADMIN_ONLY_ROUTES = frozenset({
    ("GET", "/api/admin/me"),
    ("GET", "/api/admin/step-up/nonce"),
    ("POST", "/api/admin/step-up"),
})


def register_routes(mapping: Dict[Tuple[str, str], str]) -> None:
    """Admin 2.0 modules declare their own route permissions here (unknown permissions are refused)."""
    for key, perm in mapping.items():
        if perm not in PERMISSIONS:
            raise ValueError(f"unknown permission {perm!r} for {key}")
        ROUTE_PERMISSIONS[key] = perm


# ----------------------------------------------------------------------------------- role configuration
_USER_ID_RE = re.compile(r"^[A-Za-z0-9_.:@+-]{1,128}$")
MAX_ENTRIES = 200


@dataclass(frozen=True)
class RoleConfig:
    raw_present: bool
    assignments: Dict[str, FrozenSet[str]]
    problems: Tuple[str, ...]
    fingerprint: str

    @property
    def super_admins(self) -> List[str]:
        return sorted(u for u, r in self.assignments.items() if "super_admin" in r)


def parse_role_config(raw: Optional[str]) -> RoleConfig:
    """Parse ADMIN_ROLES. Malformed entries grant nothing; problems are described without values that matter."""
    text = (raw or "").strip()
    problems: List[str] = []
    assignments: Dict[str, FrozenSet[str]] = {}
    if not text:
        problems.append("ADMIN_ROLES is not set: no administrator holds any permission (fail closed)")
        return RoleConfig(False, {}, tuple(problems), _fingerprint({}))
    entries = [e.strip() for e in re.split(r"[,\n;]", text) if e.strip()]
    if len(entries) > MAX_ENTRIES:
        problems.append(f"ADMIN_ROLES has more than {MAX_ENTRIES} entries; the configuration is refused")
        return RoleConfig(True, {}, tuple(problems), _fingerprint({}))
    for i, entry in enumerate(entries, 1):
        uid, sep, roles_txt = entry.partition(":")
        uid = uid.strip()
        if not sep or not uid or not roles_txt.strip():
            problems.append(f"entry {i}: expected user_id:role[+role]")
            continue
        if not _USER_ID_RE.match(uid):
            problems.append(f"entry {i}: malformed user id")
            continue
        names = [r.strip() for r in roles_txt.split("+") if r.strip()]
        unknown = [r for r in names if r not in ROLES]
        if unknown or not names:
            problems.append(f"entry {i} ({uid}): unknown role(s) {sorted(unknown)}; the entry grants nothing")
            continue
        if uid in assignments:
            problems.append(f"entry {i} ({uid}): duplicate user id; only the first entry applies")
            continue
        assignments[uid] = frozenset(names)
    if assignments and not any("super_admin" in r for r in assignments.values()):
        problems.append("no super_admin is configured (see the bootstrap procedure, blueprint section 8.1.1)")
    if not assignments:
        problems.append("ADMIN_ROLES has no valid entry: no administrator holds any permission (fail closed)")
    return RoleConfig(True, assignments, tuple(problems), _fingerprint(assignments))


def _fingerprint(assignments: Dict[str, FrozenSet[str]]) -> str:
    canon = ";".join(f"{u}={'+'.join(sorted(r))}" for u, r in sorted(assignments.items()))
    return "rm1:" + hashlib.sha256(canon.encode("utf-8")).hexdigest()[:32]


_CACHE: Dict[str, RoleConfig] = {}


def role_config() -> RoleConfig:
    raw = os.environ.get("ADMIN_ROLES", "")
    cfg = _CACHE.get(raw)
    if cfg is None:
        _CACHE.clear()
        cfg = _CACHE[raw] = parse_role_config(raw)
    return cfg


# ------------------------------------------------------------------------------------------ admin context
@dataclass
class AdminContext:
    user: dict
    roles: FrozenSet[str]
    permissions: FrozenSet[str]
    role_map_version: str
    session: Optional[dict] = None
    step_up_until: Optional[str] = None
    extra: dict = field(default_factory=dict)

    @property
    def user_id(self) -> str:
        return str(self.user.get("user_id") or "")

    def has(self, perm: str) -> bool:
        return perm in self.permissions

    def audit_domains(self) -> FrozenSet[str]:
        if "super_admin" in self.roles:
            return frozenset(AUDIT_SOURCES)
        out: set = set()
        for r in self.roles:
            out |= AUDIT_DOMAINS.get(r, frozenset())
        return frozenset(out)


def roles_for(user: dict, cfg: Optional[RoleConfig] = None) -> FrozenSet[str]:
    cfg = cfg or role_config()
    return cfg.assignments.get(str(user.get("user_id") or ""), frozenset())


def permissions_for_roles(roles: FrozenSet[str]) -> FrozenSet[str]:
    out: set = set()
    for r in roles:
        out |= ROLES.get(r, frozenset())
    return frozenset(out)


def context_for(user: dict) -> AdminContext:
    """Environment roles only (ADMIN_ROLES). Used where no in-app layer applies; see context_for_async."""
    cfg = role_config()
    roles = roles_for(user, cfg)
    return AdminContext(user=user, roles=roles, permissions=permissions_for_roles(roles),
                        role_map_version=cfg.fingerprint, extra={"env_roles": sorted(roles), "app_roles": []})


# ---------------------------------------------------------------------------------- in-app roles (SC-08)
# A second, optional layer on top of ADMIN_ROLES, stored in admin_role_assignments (migration 047):
# * off unless ADMIN_IN_APP_ROLES=true; off, or an unavailable store, means only ADMIN_ROLES applies
#   (fail closed for app-assigned roles, the environment keeps working for bootstrap and recovery);
# * super_admin can never be assigned in the app (it exists only in ADMIN_ROLES), and a stored row naming an
#   unknown role or super_admin grants nothing;
# * it adds roles, never identity: the account still has to pass is_admin_user (ADMIN_EMAILS/ADMIN_USER_IDS);
# * the role-map version covers both layers, so any change ends every step-up grant (D-09).
APP_ASSIGNABLE_ROLES: Tuple[str, ...] = tuple(r for r in ROLES if r != "super_admin")


def in_app_roles_enabled() -> bool:
    return os.environ.get("ADMIN_IN_APP_ROLES", "").strip().lower() in ("1", "true", "yes", "on")


def clean_app_assignments(rows: Dict[str, dict]) -> Dict[str, FrozenSet[str]]:
    out: Dict[str, FrozenSet[str]] = {}
    for uid, row in (rows or {}).items():
        names = frozenset(r for r in (row or {}).get("roles") or [] if r in APP_ASSIGNABLE_ROLES)
        if names and _USER_ID_RE.match(str(uid)):
            out[str(uid)] = names
    return out


def combined_fingerprint(env_cfg: RoleConfig, app: Dict[str, FrozenSet[str]]) -> str:
    """Equal to the ADMIN_ROLES fingerprint when no in-app role is in effect."""
    if not app:
        return env_cfg.fingerprint
    canon = env_cfg.fingerprint + "|app|" + ";".join(f"{u}={'+'.join(sorted(r))}" for u, r in sorted(app.items()))
    return "rm1:" + hashlib.sha256(canon.encode("utf-8")).hexdigest()[:32]


async def app_assignments(store) -> Tuple[Dict[str, FrozenSet[str]], str]:
    """(in-app assignments, state). state: "off", "ok" or "unavailable" (then no in-app role applies)."""
    if not in_app_roles_enabled():
        return {}, "off"
    try:
        rows = await store.list_role_assignments()
    except Exception:  # noqa: BLE001 - AdminStoreUnavailable, or anything else: fail closed
        return {}, "unavailable"
    return clean_app_assignments(rows), "ok"


async def context_for_async(user: dict, store) -> AdminContext:
    """Environment roles plus in-app roles (when enabled and readable). Every admin request uses this."""
    cfg = role_config()
    env_roles = roles_for(user, cfg)
    app, state = await app_assignments(store)
    app_roles = app.get(str(user.get("user_id") or ""), frozenset())
    roles = env_roles | app_roles
    return AdminContext(user=user, roles=roles, permissions=permissions_for_roles(roles),
                        role_map_version=combined_fingerprint(cfg, app),
                        extra={"env_roles": sorted(env_roles), "app_roles": sorted(app_roles),
                               "in_app_roles": state})


# ------------------------------------------------------------------------------------ admin session age
DEFAULT_SESSION_MAX_HOURS = 12


def session_max_hours() -> int:
    """ADMIN_SESSION_MAX_HOURS (1-168). An invalid value falls back to the 12-hour default, never longer."""
    try:
        v = int(os.environ.get("ADMIN_SESSION_MAX_HOURS", DEFAULT_SESSION_MAX_HOURS))
    except (TypeError, ValueError):
        return DEFAULT_SESSION_MAX_HOURS
    return v if 1 <= v <= 168 else DEFAULT_SESSION_MAX_HOURS


def _aware(v) -> Optional[datetime]:
    if v is None:
        return None
    if isinstance(v, str):
        try:
            v = datetime.fromisoformat(v.replace("Z", "+00:00"))
        except ValueError:
            return None
    if not isinstance(v, datetime):
        return None
    return v if v.tzinfo else v.replace(tzinfo=timezone.utc)


def admin_session_expires_at(session: Optional[dict]) -> Optional[datetime]:
    """When admin access with this session ends: the earlier of the session's own expiry and created_at + max."""
    if not session:
        return None
    created = _aware(session.get("created_at"))
    if created is None:
        return None
    limit = created + timedelta(hours=session_max_hours())
    own = _aware(session.get("expires_at"))
    return min(limit, own) if own else limit


def session_age_ok(session: Optional[dict], now: Optional[datetime] = None) -> bool:
    """False for a missing session, a session without created_at, or one past the admin limit (fail closed)."""
    exp = admin_session_expires_at(session)
    return exp is not None and (now or datetime.now(timezone.utc)) < exp


# ------------------------------------------------------------------------------------------- diagnostics
def diagnostics() -> dict:
    """Readiness view of the administrator configuration: counts and problems, no secret values."""
    cfg = role_config()
    emails = [e for e in os.environ.get("ADMIN_EMAILS", "").split(",") if e.strip()]
    ids = [e for e in os.environ.get("ADMIN_USER_IDS", "").split(",") if e.strip()]
    problems = list(cfg.problems)
    if not ids:
        problems.append("ADMIN_USER_IDS is not set: admin identity rests on the email address alone (SEC-04)")
    not_listed = [u for u in cfg.assignments if ids and u not in ids]
    if not_listed:
        problems.append(f"{len(not_listed)} ADMIN_ROLES user id(s) are not in ADMIN_USER_IDS; they hold no permission")
    cors = os.environ.get("CORS_ORIGINS", "*").strip()
    if cors in ("", "*"):
        problems.append("CORS_ORIGINS allows every origin (SEC-12); set explicit origins in production")
    return {
        "admin_emails_configured": len(emails),
        "admin_user_ids_configured": len(ids),
        "roles_configured": bool(cfg.assignments),
        "admins_with_roles": len(cfg.assignments),
        "super_admins": len(cfg.super_admins),
        "role_map_version": cfg.fingerprint,
        "session_max_hours": session_max_hours(),
        "ok": bool(cfg.super_admins) and bool(ids) and not not_listed and not any(
            p.startswith("entry") for p in cfg.problems),
        "problems": problems,
    }
