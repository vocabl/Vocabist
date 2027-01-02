"""Admin 2.0 security foundation: fail-closed roles, route permissions, the 12-hour admin session limit, step-up
(password and Google), the admin action log, role-change observation and the Track A fixes (SEC-01..SEC-13).

These tests run with the real rules (no legacy compatibility from conftest). No network, no database."""
import asyncio
import os
import sys
import time
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest  # noqa: E402
from fastapi import FastAPI, HTTPException, Request  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import admin_rbac  # noqa: E402
import admin_routes  # noqa: E402
import admin_stepup  # noqa: E402
import rate_limit  # noqa: E402
from db.base import DatabaseRepository  # noqa: E402
from passwords import hash_password  # noqa: E402

NOW = datetime.now(timezone.utc)
PW = "correct horse battery"
PW_HASH = hash_password(PW)

USERS = {
    "u_owner": {"user_id": "u_owner", "email": "owner@example.test", "password_hash": PW_HASH, "tier": "free"},
    "u_ops": {"user_id": "u_ops", "email": "ops@example.test", "password_hash": PW_HASH, "tier": "free"},
    "u_pub": {"user_id": "u_pub", "email": "pub@example.test", "password_hash": PW_HASH, "tier": "free"},
    "u_ed": {"user_id": "u_ed", "email": "ed@example.test", "password_hash": PW_HASH, "tier": "free"},
    "u_sup": {"user_id": "u_sup", "email": "sup@example.test", "password_hash": PW_HASH, "tier": "free"},
    "u_bil": {"user_id": "u_bil", "email": "bil@example.test", "password_hash": PW_HASH, "tier": "free"},
    "u_an": {"user_id": "u_an", "email": "an@example.test", "password_hash": PW_HASH, "tier": "free"},
    "u_norole": {"user_id": "u_norole", "email": "norole@example.test", "password_hash": PW_HASH, "tier": "free"},
    "u_google": {"user_id": "u_google", "email": "g@example.test", "password_hash": None, "tier": "free"},
    "u_learner": {"user_id": "u_learner", "email": "learner@example.test", "password_hash": PW_HASH, "tier": "free"},
}
ROLES = ("u_owner:super_admin,u_ops:platform_ops,u_pub:content_publisher,u_ed:content_editor,u_sup:support,"
         "u_bil:billing_admin,u_an:analyst,u_google:super_admin")
ADMIN_IDS = [u for u in USERS if u != "u_learner"]


class Repo(DatabaseRepository):
    ENTITLEMENT_GRANTS = True

    def __init__(self):
        self.users = {k: dict(v) for k, v in USERS.items()}
        self.sessions = {}
        self.words = {}
        self.grants = []
        self.events = []

    async def get_user_by_id(self, uid):
        u = self.users.get(uid)
        return dict(u) if u else None

    async def get_user_by_email(self, email):
        return next((dict(u) for u in self.users.values() if u["email"] == email), None)

    async def admin_grant_entitlement(self, user_id, admin_id, days, reason):
        self.grants.append(("grant", user_id, admin_id, days, reason))
        return {"status": "granted", "pro_until": (NOW + timedelta(days=days)).isoformat()}

    async def admin_revoke_entitlement(self, user_id, admin_id, reason):
        self.grants.append(("revoke", user_id, admin_id, reason))
        return {"status": "revoked"}

    async def get_entitlement_history(self, user_id):
        return {"grants": [{"id": 1, "created_at": NOW.isoformat(), "days": 30, "pro_until": NOW.isoformat(),
                            "reason": "goodwill", "admin_id": "u_owner", "revoked_at": None}],
                "audit": [{"action": "admin_grant", "actor": "u_owner", "created_at": NOW.isoformat(),
                           "details": {"secret": "x"}}]}

    async def get_word(self, wid):
        w = self.words.get(wid)
        return dict(w) if w else None

    async def update_word(self, wid, upd):
        self.words[wid].update(upd)

    async def load_all_words_minimal(self):
        return [{"id": w["id"], "headword": w["headword"]} for w in self.words.values()]

    async def get_exam_slugs(self):
        return {"ielts"}

    async def log_event(self, uid, event, props):
        self.events.append((uid, event, props))


def now():
    return datetime.now(timezone.utc)      # at call time: the module is imported minutes before a full run reaches it


def make_session(token, uid, created=None):
    created = created or now()
    return {"session_token": "h1:" + token, "user_id": uid, "created_at": created.isoformat(),
            "expires_at": (created + timedelta(days=7)).isoformat()}


@pytest.fixture
def env(monkeypatch):
    return build_env(monkeypatch)


def build_env(monkeypatch, repo_cls=None):
    monkeypatch.setenv("ADMIN_EMAILS", ",".join(USERS[u]["email"] for u in ADMIN_IDS))
    monkeypatch.setenv("ADMIN_USER_IDS", ",".join(ADMIN_IDS))
    monkeypatch.setenv("ADMIN_ROLES", ROLES)
    monkeypatch.setenv("CORS_ORIGINS", "https://admin.example.test")
    monkeypatch.delenv("AI_PROTECTED_MODELS", raising=False)
    monkeypatch.delenv("ADMIN_SESSION_MAX_HOURS", raising=False)
    rate_limit.reset_local()
    admin_routes._OBSERVED_ROLE_MAPS.clear()
    repo = (repo_cls or Repo)()
    for uid in USERS:
        repo.sessions[f"tok-{uid}"] = make_session(f"tok-{uid}", uid)

    async def get_user(request: Request) -> dict:
        tok = request.headers.get("Authorization", "")[7:]
        s = repo.sessions.get(tok)
        if not s:
            raise HTTPException(status_code=401, detail="Not authenticated")
        request.state.session = dict(s)
        return dict(repo.users[s["user_id"]])

    app = FastAPI()
    router = admin_routes.build_admin_router(repo, get_user)
    app.include_router(router)
    client = TestClient(app)
    return client, repo, router.admin_deps["store"]


def H(uid, token=None):
    return {"Authorization": f"Bearer {token or 'tok-' + uid}"}


def step_up(client, uid, password=PW, token=None):
    return client.post("/api/admin/step-up", json={"method": "password", "password": password}, headers=H(uid, token))


# ================================================================================ D-08 fail-closed roles
def test_missing_role_configuration_grants_nothing():
    cfg = admin_rbac.parse_role_config("")
    assert cfg.assignments == {} and not cfg.raw_present and "fail closed" in cfg.problems[0]
    assert admin_rbac.roles_for({"user_id": "anyone"}, cfg) == frozenset()


@pytest.mark.parametrize("raw,problem", [
    ("u1", "expected user_id:role"),
    ("u1:", "expected user_id:role"),
    (":super_admin", "expected user_id:role"),
    ("bad id!:super_admin", "malformed user id"),
    ("u1:root", "unknown role"),
    ("u1:super_admin+root", "unknown role"),
])
def test_malformed_entries_grant_nothing(raw, problem):
    cfg = admin_rbac.parse_role_config(raw)
    assert cfg.assignments == {} and any(problem in p for p in cfg.problems)
    assert any("fail closed" in p for p in cfg.problems)


def test_valid_entries_apply_next_to_rejected_ones_and_no_super_admin_is_reported():
    cfg = admin_rbac.parse_role_config("u1:analyst, u2:nope, u1:super_admin")
    assert cfg.assignments == {"u1": frozenset({"analyst"})}           # first entry wins, duplicate reported
    assert any("duplicate" in p for p in cfg.problems) and any("unknown role" in p for p in cfg.problems)
    assert any("no super_admin" in p for p in cfg.problems)
    assert admin_rbac.parse_role_config("u1:analyst").fingerprint != admin_rbac.parse_role_config("u1:support").fingerprint


def test_every_role_is_a_subset_of_the_permission_catalogue_and_super_admin_holds_all():
    for role, perms in admin_rbac.ROLES.items():
        assert perms <= set(admin_rbac.PERMISSIONS), role
    assert admin_rbac.ROLES["super_admin"] == frozenset(admin_rbac.PERMISSIONS)
    # support and analysts never publish, grant or manage flags (OI-03, OI-05)
    for role in ("support", "analyst"):
        assert not admin_rbac.ROLES[role] & {"announcements.publish", "announcements.schedule", "entitlements.grant",
                                             "entitlements.revoke", "billing.read", "flags.manage",
                                             "flags.manage_privileged", "content.publish"}


def test_an_admin_without_a_role_can_see_why_but_do_nothing(env):
    client, *_ = env
    me = client.get("/api/admin/me", headers=H("u_norole")).json()
    assert me["is_admin"] is True and me["roles"] == [] and me["permissions"] == []
    assert me["configuration_problems"]                                       # the reason is visible
    r = client.get("/api/admin/dashboard", headers=H("u_norole"))
    assert r.status_code == 403 and r.json()["detail"]["code"] == "permission_required"


def test_unset_admin_roles_locks_every_admin_route(env, monkeypatch):
    client, *_ = env
    monkeypatch.delenv("ADMIN_ROLES")
    for uid in ("u_owner", "u_ops", "u_google"):
        assert client.get("/api/admin/dashboard", headers=H(uid)).status_code == 403
    assert client.get("/api/admin/me", headers=H("u_owner")).json()["roles"] == []


def test_a_role_entry_needs_the_admin_allowlist_as_well(env, monkeypatch):
    client, *_ = env
    monkeypatch.setenv("ADMIN_ROLES", ROLES + ",u_learner:super_admin")       # not in ADMIN_EMAILS / ADMIN_USER_IDS
    assert client.get("/api/admin/dashboard", headers=H("u_learner")).status_code == 403
    assert client.get("/api/admin/me", headers=H("u_learner")).json() == {"is_admin": False, "email": "learner@example.test"}


def test_removing_an_admin_takes_effect_on_the_next_request(env, monkeypatch):
    client, *_ = env
    assert client.get("/api/admin/ai/models", headers=H("u_ops")).status_code == 200
    monkeypatch.setenv("ADMIN_ROLES", ROLES.replace("u_ops:platform_ops,", ""))
    assert client.get("/api/admin/ai/models", headers=H("u_ops")).status_code == 403
    monkeypatch.setenv("ADMIN_ROLES", ROLES)
    monkeypatch.setenv("ADMIN_EMAILS", os.environ["ADMIN_EMAILS"].replace("ops@example.test", "x@example.test"))
    assert client.get("/api/admin/ai/models", headers=H("u_ops")).status_code == 403


# ============================================================================ SEC-13 route manifest
def _admin_router():
    async def u(r):
        return {}
    return admin_routes.build_admin_router(DatabaseRepository(), u)


def test_every_admin_route_declares_a_known_permission():
    missing, unknown = [], []
    for r in _admin_router().routes:
        for m in r.methods:
            key = (m, r.path)
            if key in admin_rbac.ADMIN_ONLY_ROUTES:
                continue
            perm = admin_rbac.ROUTE_PERMISSIONS.get(key)
            if perm is None:
                missing.append(key)
            elif perm not in admin_rbac.PERMISSIONS:
                unknown.append((key, perm))
    assert not missing, f"admin routes without a permission: {missing}"
    assert not unknown


def test_every_admin_route_depends_on_get_current_admin_except_me():
    open_routes = []
    for r in _admin_router().routes:
        deps = {getattr(d.call, "__name__", "") for d in r.dependant.dependencies}
        if "get_current_admin" not in deps and r.path != "/api/admin/me":
            open_routes.append(r.path)
    assert not open_routes


def test_permission_map_has_no_stale_entries():
    live = {(m, r.path) for r in _admin_router().routes for m in r.methods}
    stale = [k for k in admin_rbac.ROUTE_PERMISSIONS if k not in live]
    assert not stale, stale


@pytest.mark.parametrize("uid,method,path,body,status", [
    ("u_an", "post", "/api/admin/vocabulary/w1/publish", {"reviewed": True}, 403),     # analyst: read-only
    ("u_ed", "post", "/api/admin/vocabulary/w1/publish", {"reviewed": True}, 403),     # editor cannot publish
    ("u_sup", "get", "/api/admin/ai/models", None, 403),                               # support: no AI
    ("u_ops", "post", "/api/admin/entitlements/grant", {"user_id": "u_learner", "days": 3, "reason": "x y z"}, 403),
    ("u_pub", "get", "/api/admin/vocabulary/review", None, 200),
    ("u_an", "get", "/api/admin/ai/models", None, 200),
])
def test_role_matrix_is_enforced_by_the_backend(env, uid, method, path, body, status, monkeypatch):
    client, repo, _ = env
    monkeypatch.setattr(repo, "list_words_by_status", lambda *a, **k: _async((0, [])), raising=False)
    r = getattr(client, method)(path, headers=H(uid), **({"json": body} if body is not None else {}))
    assert r.status_code == status, r.text
    if status == 403:
        assert r.json()["detail"]["code"] == "permission_required"


async def _async(v):
    return v


def test_learners_are_refused_everywhere(env):
    client, *_ = env
    assert client.get("/api/admin/dashboard", headers=H("u_learner")).status_code == 403
    assert client.post("/api/admin/step-up", json={"method": "password", "password": PW},
                       headers=H("u_learner")).status_code == 403


# ============================================================================== SEC-03 admin session age
def test_admin_sessions_end_after_twelve_hours_for_admin_routes_only(env):
    client, repo, _ = env
    repo.sessions["tok-old"] = make_session("tok-old", "u_owner", now() - timedelta(hours=12, minutes=1))
    r = client.get("/api/admin/ai/models", headers=H("u_owner", "tok-old"))
    assert r.status_code == 401 and r.json()["detail"]["code"] == "admin_session_expired"
    me = client.get("/api/admin/me", headers=H("u_owner", "tok-old")).json()
    assert me["is_admin"] is True and me["admin_session_active"] is False
    repo.sessions["tok-fresh"] = make_session("tok-fresh", "u_owner", now() - timedelta(hours=11, minutes=59))
    assert client.get("/api/admin/ai/models", headers=H("u_owner", "tok-fresh")).status_code == 200


def test_session_without_created_at_or_missing_session_is_refused():
    assert admin_rbac.session_age_ok(None) is False
    assert admin_rbac.session_age_ok({"session_token": "x", "expires_at": NOW.isoformat()}) is False


@pytest.mark.parametrize("value,hours", [("6", 6), ("0", 12), ("500", 12), ("abc", 12)])
def test_session_limit_setting_is_bounded(monkeypatch, value, hours):
    monkeypatch.setenv("ADMIN_SESSION_MAX_HOURS", value)
    assert admin_rbac.session_max_hours() == hours


# ============================================================================== step-up (password)
def test_pro_grants_need_step_up_then_work_and_are_audited(env):
    client, repo, store = env
    body = {"user_id": "u_learner", "days": 30, "reason": "support goodwill"}
    r = client.post("/api/admin/entitlements/grant", json=body, headers=H("u_bil"))
    assert r.status_code == 403 and r.json()["detail"]["code"] == "step_up_required" and repo.grants == []
    assert step_up(client, "u_bil").status_code == 200
    r = client.post("/api/admin/entitlements/grant", json=body, headers=H("u_bil"))
    assert r.status_code == 200 and repo.grants[-1][:3] == ("grant", "u_learner", "u_bil")
    rows = [(x["action"], x["result"]) for x in store.audit_rows]
    assert ("step_up.granted", "succeeded") in rows
    assert rows[-2:] == [("entitlements.grant", "requested"), ("entitlements.grant", "succeeded")]
    assert PW not in str(store.audit_rows) and PW_HASH not in str(store.audit_rows)


def test_support_can_never_change_entitlements(env):
    client, repo, _ = env
    assert step_up(client, "u_sup").status_code == 200
    for path, body in (("grant", {"user_id": "u_learner", "days": 3, "reason": "x y z"}),
                       ("revoke", {"user_id": "u_learner", "reason": "x y z"})):
        r = client.post(f"/api/admin/entitlements/{path}", json=body, headers=H("u_sup"))
        assert r.status_code == 403 and r.json()["detail"]["code"] == "permission_required"
    assert repo.grants == []


def test_support_sees_redacted_entitlement_history_and_the_view_is_logged(env):
    client, repo, store = env
    r = client.get("/api/admin/entitlements/u_learner", headers=H("u_sup")).json()
    assert r["redacted"] is True and "admin_id" not in r["grants"][0] and "details" not in r["audit"][0]
    assert r["audit"][0]["actor_type"] == "admin" and "actor" not in r["audit"][0]
    assert store.audit_rows[-1]["action"] == "billing.viewed"
    full = client.get("/api/admin/entitlements/u_learner", headers=H("u_bil")).json()
    assert full["redacted"] is False and full["grants"][0]["admin_id"] == "u_owner"


def test_wrong_passwords_are_refused_without_signing_out_and_are_rate_limited(env):
    client, *_ = env
    for _ in range(5):
        r = step_up(client, "u_bil", password="wrong password")
        assert r.status_code == 403 and r.json()["detail"]["code"] == "wrong_password"
    r = step_up(client, "u_bil")
    assert r.status_code == 429                                   # even the right password now waits
    # sign-in counters are separate: the step-up failures do not count as sign-in failures
    assert rate_limit._local_limiter("login_fail_email", None).peek(rate_limit.key_hash("bil@example.test")) is None


def test_a_grant_belongs_to_one_session(env):
    client, repo, _ = env
    repo.sessions["tok-second"] = make_session("tok-second", "u_bil")      # e.g. the Expo admin
    assert step_up(client, "u_bil").status_code == 200
    body = {"user_id": "u_learner", "days": 3, "reason": "goodwill"}
    r = client.post("/api/admin/entitlements/grant", json=body, headers=H("u_bil", "tok-second"))
    assert r.status_code == 403 and r.json()["detail"]["code"] == "step_up_required"


def test_grants_expire_and_end_with_role_changes_and_password_changes(env, monkeypatch):
    client, repo, store = env
    body = {"user_id": "u_learner", "days": 3, "reason": "goodwill"}
    assert step_up(client, "u_bil").status_code == 200
    # expiry
    g = store.grants["h1:tok-u_bil"]
    g["expires_at"] = (datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat()
    assert client.post("/api/admin/entitlements/grant", json=body, headers=H("u_bil")).status_code == 403
    assert "h1:tok-u_bil" not in store.grants                                          # stale grant deleted
    # role-map change
    assert step_up(client, "u_bil").status_code == 200
    monkeypatch.setenv("ADMIN_ROLES", ROLES + ",u_norole:analyst")
    r = client.post("/api/admin/entitlements/grant", json=body, headers=H("u_bil"))
    assert r.status_code == 403 and r.json()["detail"]["code"] == "step_up_required"
    # password change / reset ends every grant of the account
    assert step_up(client, "u_bil").status_code == 200
    assert asyncio.run(store.delete_user_grants("u_bil")) == 1
    assert client.post("/api/admin/entitlements/grant", json=body, headers=H("u_bil")).status_code == 403


def test_grant_never_outlives_the_admin_session(env):
    client, repo, store = env
    repo.sessions["tok-late"] = make_session("tok-late", "u_bil", now() - timedelta(hours=11, minutes=55))
    assert step_up(client, "u_bil", token="tok-late").status_code == 200
    g = store.grants["h1:tok-late"]
    assert datetime.fromisoformat(g["expires_at"]) <= datetime.fromisoformat(repo.sessions["tok-late"]["created_at"]) + timedelta(hours=12)


def test_audit_store_outage_refuses_sensitive_actions(env):
    client, repo, store = env
    assert step_up(client, "u_bil").status_code == 200
    store.fail_writes = True
    r = client.post("/api/admin/entitlements/grant", json={"user_id": "u_learner", "days": 3, "reason": "goodwill"},
                    headers=H("u_bil"))
    assert r.status_code == 503 and r.json()["detail"]["code"] == "audit_unavailable" and repo.grants == []
    assert step_up(client, "u_owner").status_code == 503                               # no unaudited grant either


# ============================================================================== step-up (Google, OI-01)
@pytest.fixture
def google(monkeypatch):
    import jwt
    from cryptography.hazmat.primitives.asymmetric import rsa
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    monkeypatch.setenv("GOOGLE_OAUTH_CLIENT_IDS", "web-client.apps.googleusercontent.com")
    monkeypatch.setenv("ADMIN_GOOGLE_SUBJECTS", "u_google:109876543210")

    async def keys():
        return {"k1": key.public_key()}
    monkeypatch.setattr(admin_stepup, "_google_keys", keys)

    def token(nonce, **over):
        now = int(time.time())
        claims = {"iss": "https://accounts.google.com", "aud": "web-client.apps.googleusercontent.com",
                  "sub": "109876543210", "email": "g@example.test", "email_verified": True, "iat": now,
                  "exp": now + 600, "auth_time": now - 30, "nonce": nonce}
        claims.update(over)
        claims = {k: v for k, v in claims.items() if v is not None}
        signer = over.pop("_key", None) or key
        return jwt.encode(claims, signer, algorithm="RS256", headers={"kid": "k1"})
    return token, other


def _nonce(client, uid="u_google"):
    return client.get("/api/admin/step-up/nonce", headers=H(uid)).json()["nonce"]


def _gstep(client, tok, uid="u_google"):
    return client.post("/api/admin/step-up", json={"method": "google", "id_token": tok}, headers=H(uid))


def test_google_only_admin_steps_up_without_a_password(env, google):
    client, *_ = env
    token, _ = google
    me = client.get("/api/admin/me", headers=H("u_google")).json()
    assert me["step_up_methods"] == ["google"]
    assert step_up(client, "u_google").json()["detail"]["code"] == "no_password"
    r = _gstep(client, token(_nonce(client)))
    assert r.status_code == 200 and r.json()["method"] == "google"


@pytest.mark.parametrize("over,code", [
    ({"aud": "another-app"}, "google_invalid"),
    ({"iss": "https://evil.example"}, "google_invalid"),
    ({"sub": "100000000001"}, "google_wrong_account"),
    ({"email": "other@example.test"}, "google_wrong_account"),
    ({"email_verified": False}, "google_invalid"),
    ({"auth_time": None}, "google_not_fresh"),
    ({"auth_time": int(time.time()) - 11 * 60}, "google_not_fresh"),
    ({"exp": int(time.time()) - 3600, "iat": int(time.time()) - 7200}, "google_invalid"),
])
def test_google_tokens_are_fully_verified(env, google, over, code):
    client, *_ = env
    token, _ = google
    r = _gstep(client, token(_nonce(client), **over))
    assert r.status_code == 403 and r.json()["detail"]["code"] == code, r.text


def test_google_token_signed_by_another_key_or_for_another_session_is_refused(env, google):
    client, repo, _ = env
    token, other = google
    import jwt
    now = int(time.time())
    forged = jwt.encode({"iss": "https://accounts.google.com", "aud": "web-client.apps.googleusercontent.com",
                         "sub": "109876543210", "email": "g@example.test", "email_verified": True, "iat": now,
                         "exp": now + 600, "auth_time": now, "nonce": _nonce(client)}, other, algorithm="RS256",
                        headers={"kid": "k1"})
    assert _gstep(client, forged).json()["detail"]["code"] == "google_invalid"
    repo.sessions["tok-g2"] = make_session("tok-g2", "u_google")
    other_session_nonce = client.get("/api/admin/step-up/nonce", headers=H("u_google", "tok-g2")).json()["nonce"]
    assert _gstep(client, token(other_session_nonce)).json()["detail"]["code"] == "google_invalid"
    unsigned = jwt.encode({"sub": "109876543210"}, None, algorithm="none")
    assert _gstep(client, unsigned).json()["detail"]["code"] == "google_invalid"


def test_google_step_up_is_refused_when_no_subject_is_linked(env, google, monkeypatch):
    client, *_ = env
    token, _ = google
    monkeypatch.delenv("ADMIN_GOOGLE_SUBJECTS")
    assert _gstep(client, token(_nonce(client))).json()["detail"]["code"] == "google_not_linked"


# ============================================================================== D-10 role-change audit
def test_role_changes_are_observed_with_before_after_and_honest_limits(env, monkeypatch):
    client, repo, store = env
    client.get("/api/admin/me", headers=H("u_owner"))
    client.get("/api/admin/ai/models", headers=H("u_owner"))
    first = [r for r in store.audit_rows if r["action"] == "roles.snapshot"]
    assert len(first) == 1 and first[0]["source"] == "environment"
    monkeypatch.setenv("ADMIN_ROLES", ROLES.replace("u_an:analyst", "u_an:analyst+support"))
    monkeypatch.setenv("K_REVISION", "vocabist-api-00042")
    client.get("/api/admin/ai/models", headers=H("u_owner"))
    changed = [r for r in store.audit_rows if r["action"] == "roles.changed" and r["subject_id"] == "u_an"]
    last = changed[-1]
    assert last["before"] == {"roles": ["analyst"]} and last["after"] == {"roles": ["analyst", "support"]}
    assert last["actor_user_id"] == "unknown (environment)" and last["details"]["complete_history"] is False
    assert last["details"]["deployment_revision"] == "vocabist-api-00042"
    assert last["details"]["role_map_version"] == admin_rbac.role_config().fingerprint
    assert all(r["content_hash"].startswith("ah1:") for r in store.audit_rows)


def test_audit_rows_never_keep_secret_looking_fields():
    import admin_store
    row = admin_store.build_row(actor_user_id="u1", actor_roles=["super_admin"], action="step_up.granted",
                                subject_type="session", subject_id=None, result="succeeded",
                                details={"password": "p", "id_token": "t", "nested": {"api_key": "k", "ok": 1}})
    assert row["details"] == {"password": "[redacted]", "id_token": "[redacted]",
                              "nested": {"api_key": "[redacted]", "ok": 1}}
    with pytest.raises(ValueError):
        admin_store.build_row(actor_user_id="u1", actor_roles=[], action="DROP TABLE", subject_type="x",
                              subject_id=None, result="succeeded")


# ================================================================================== Track A fixes
def _word(status="REVIEW", **k):
    return {"id": "abate", "headword": "abate", "simple_definition": "to become less strong",
            "example": "The storm abated by noon.", "easy_example": "The rain started to abate.",
            "phonetic_us": "/əˈbeɪt/", "phonetic_uk": "/əˈbeɪt/", "collocations": ["the storm abated"],
            "cefr": "C1", "topic": "academic", "status": status, "provenance": "CURATED", **k}


@pytest.fixture
def fake_regen(monkeypatch):
    from ai.tasks import enrichment

    async def regen(w, field, prefer_model=None, admin_id=None):
        return {"field": field, "json_key": "simple_definition", "value": "to lessen", "model_key": "m",
                "fallback_used": False}
    monkeypatch.setattr(enrichment, "regenerate_field", regen)


def test_sec01_regenerate_never_overwrites_published_content(env, fake_regen):
    client, repo, _ = env
    repo.words["abate"] = _word("PUBLISHED")
    r = client.post("/api/admin/vocabulary/abate/regenerate", json={"field": "definition"}, headers=H("u_pub")).json()
    assert r["saved"] is False and r["proposal"] is True
    assert repo.words["abate"]["simple_definition"] == "to become less strong"


def test_sec01_regenerate_saves_review_content_with_an_audit_entry(env, fake_regen, monkeypatch):
    client, repo, _ = env
    audits = []

    async def add_audit(*a):
        audits.append(a)
    monkeypatch.setattr(repo, "add_content_audit", add_audit, raising=False)
    repo.words["abate"] = _word("REVIEW")
    r = client.post("/api/admin/vocabulary/abate/regenerate", json={"field": "definition"}, headers=H("u_pub")).json()
    assert r["saved"] is True and repo.words["abate"]["simple_definition"] == "to lessen"
    assert audits and audits[-1][1] == "regenerate" and audits[-1][4]["model"] == "m"
    proposal = client.post("/api/admin/vocabulary/abate/regenerate?proposal=true", json={"field": "definition"},
                           headers=H("u_pub")).json()
    assert proposal["saved"] is False


def test_sec05_bounds_and_typed_counts(env):
    client, *_ = env
    assert client.get("/api/admin/vocabulary/all?limit=1000", headers=H("u_pub")).status_code == 422
    assert client.get("/api/admin/vocabulary/all?status=EVERYTHING", headers=H("u_pub")).status_code == 422
    assert client.get("/api/admin/ai/insights?days=0", headers=H("u_ops")).status_code == 422
    ids = [f"w{i}" for i in range(101)]
    assert client.post("/api/admin/vocabulary/bulk-approve", json={"word_ids": ids, "confirm": 101, "reviewed": True},
                       headers=H("u_pub")).status_code == 422
    assert client.post("/api/admin/vocabulary/bulk-reject", json={"word_ids": ["a", "b"], "confirm": 1, "reason": "dup"},
                       headers=H("u_pub")).status_code == 422
    assert client.post("/api/admin/embeddings/jobs", json={"mode": "all"}, headers=H("u_ops")).status_code == 422


def test_sec06_human_reviewed_cannot_be_patched(env):
    client, repo, _ = env
    repo.words["abate"] = _word("REVIEW", provenance="AI_GENERATED")
    r = client.patch("/api/admin/vocabulary/abate", json={"human_reviewed": True}, headers=H("u_ed"))
    assert r.status_code == 422 and "human_reviewed" in r.json()["detail"]
    assert "human_reviewed" not in repo.words["abate"]


def test_sec02_exam_review_never_approves(env):
    client, *_ = env
    r = client.post("/api/admin/exams/content/review", json={"item": {"review_status": "pending_review"},
                    "to_status": "approved", "reason": "ok"}, headers=H("u_pub"))
    assert r.status_code == 409 and r.json()["detail"]["persisted"] is False


# ---------------------------------------------------------------------------- SEC-08 protected models
@pytest.fixture
def ai_state(tmp_path):
    from ai import state_store
    path = state_store.configure(str(tmp_path / "state"))
    yield path
    state_store.configure()


def _registry_snapshot():
    from ai import registry, router
    return {k: (registry.get_model(k).model_id, registry.get_model(k).retired, tuple(registry.get_model(k).capabilities))
            for k in ("nemotron-lightning", "nemotron-bolt")}, {t: list(c) for t, c in router.DEFAULT_ROUTING.items()}


def test_sec08_protected_models_need_permission_step_up_and_reason(env, ai_state, monkeypatch):
    client, *_ = env
    before = _registry_snapshot()
    off = {"enabled": False}
    r = client.post("/api/admin/ai/models/nemotron-bolt/toggle", json=off, headers=H("u_ops"))
    assert r.status_code == 403 and r.json()["detail"]["permission"] == "ai.protected"
    r = client.post("/api/admin/ai/models/nemotron-bolt/toggle", json=off, headers=H("u_owner"))
    assert r.status_code == 403 and r.json()["detail"]["code"] == "step_up_required"
    assert step_up(client, "u_owner").status_code == 200
    r = client.post("/api/admin/ai/models/nemotron-bolt/toggle", json=off, headers=H("u_owner"))
    assert r.status_code == 422 and r.json()["detail"]["code"] == "reason_required"
    monkeypatch.setenv("AI_PROTECTED_MODELS", "")                               # cannot lift the protection
    r = client.post("/api/admin/ai/models/nemotron-lightning/toggle", json=off, headers=H("u_owner"))
    assert r.status_code == 422
    assert _registry_snapshot() == before                                       # nothing about the models changed
    from ai import state_store
    assert "nemotron-bolt" not in (asyncio.run(state_store.load_config()).get("models") or {})


def test_sec08_non_protected_models_need_only_ai_configure(env, ai_state):
    client, *_ = env
    r = client.post("/api/admin/ai/models/nemotron-super/toggle", json={"enabled": False}, headers=H("u_ops"))
    assert r.status_code in (200, 409), r.text                                  # 409 only if the registry blocks it
    assert r.status_code != 403


def test_sec08_routing_that_demotes_a_protected_model_is_a_protected_change():
    from ai import protected_models as pm
    assert pm.routing_change_touches_protected(["nemotron-bolt", "x"], ["x", "nemotron-bolt"]) == ["nemotron-bolt"]
    assert pm.routing_change_touches_protected(["nemotron-bolt", "x"], ["x"]) == ["nemotron-bolt"]
    assert pm.routing_change_touches_protected(["x", "nemotron-bolt"], ["nemotron-bolt", "x"]) == []
    assert pm.routing_change_touches_protected(["x"], ["y"]) == []


def test_sec08_fallback_check_reports_tasks_left_without_a_model():
    from ai import protected_models as pm, router
    cfg = {"models": {}, "routing": {}}
    # disabling every model of one task's chain leaves that task without a model
    row = next(r for r in router.routing_view(cfg) if r["chain"])
    assert row["task"] in pm.tasks_without_fallback(cfg, disabled=set(row["chain"]))
    assert pm.tasks_without_fallback(cfg, disabled=set()) == []


# ---------------------------------------------------------------------------- SEC-11 rate limits
def test_sec11_token_consuming_admin_routes_are_rate_limited(env, monkeypatch):
    client, *_ = env
    from ai.gateway import gateway

    async def ping(key):
        return {"ok": True}
    monkeypatch.setattr(gateway, "ping", ping)
    codes = [client.post("/api/admin/ai/models/nemotron-bolt/ping", headers=H("u_ops")).status_code for _ in range(31)]
    assert codes[:30] == [200] * 30 and codes[30] == 429


# ---------------------------------------------------------------------------- SEC-04 / SEC-12 readiness
def test_readiness_reports_role_and_cors_problems_without_values(monkeypatch):
    import provider_readiness
    monkeypatch.setenv("ADMIN_EMAILS", "a@example.test")
    monkeypatch.delenv("ADMIN_USER_IDS", raising=False)
    monkeypatch.delenv("ADMIN_ROLES", raising=False)
    monkeypatch.setenv("CORS_ORIGINS", "*")
    out = provider_readiness.admin_readiness()
    items = {p["id"]: p for p in out["providers"]}
    assert items["admin_roles"]["configured"] is False and items["cors_origins"]["configured"] is False
    assert out["admin"]["ok"] is False and any("ADMIN_USER_IDS" in p for p in out["admin"]["problems"])
    assert "a@example.test" not in str(out)


# ---------------------------------------------------------------------------- invariants (static tripwires)
def test_admin_code_never_writes_xp_fsrs_or_tier_directly():
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    for name in ("admin_routes.py", "admin_rbac.py", "admin_store.py", "admin_stepup.py", "ai/protected_models.py"):
        src = open(os.path.join(here, name), encoding="utf-8").read()
        for forbidden in ("increment_user_xp", "award_xp_idempotent", "record_answer(", "upsert_word_progress",
                          "fsrs_scheduler", "update_user(", 'table("users")', "CONTENT_AUDIO_TTS"):
            assert forbidden not in src, (name, forbidden)
