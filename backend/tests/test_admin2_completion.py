"""Admin 2.0 completion: in-app role management (SC-08), single-use Google step-up nonces and the admin Google
sign-in (OI-01), the persisted exam review (SC-07) and Raman aggregate suppression (D-06).

Real admin router, real (fail-closed) rules, in-memory stores. No network, no database."""
import asyncio
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest  # noqa: E402

import admin_exam_review  # noqa: E402
import admin_platform  # noqa: E402
import admin_rbac  # noqa: E402
import admin_stepup  # noqa: E402
from tests.test_admin2_foundation import H, USERS, build_env, make_session, step_up  # noqa: E402
from tests.test_admin2_platform import Repo  # noqa: E402


@pytest.fixture
def env(monkeypatch):
    monkeypatch.delenv("ADMIN_IN_APP_ROLES", raising=False)
    return build_env(monkeypatch, Repo)


@pytest.fixture
def app_roles(env, monkeypatch):
    monkeypatch.setenv("ADMIN_IN_APP_ROLES", "true")
    return env


def put_roles(client, target, roles, version=0, uid="u_owner", reason="Covering support this week", **extra):
    return client.put(f"/api/admin/admins/{target}/roles", headers=H(uid),
                      json={"roles": roles, "reason": reason, "expected_version": version, **extra})


# ====================================================================================== SC-08 in-app roles
def test_in_app_roles_are_off_by_default_and_the_page_says_so(env):
    client, _, store = env
    assert step_up(client, "u_owner").status_code == 200
    r = put_roles(client, "u_norole", ["support"])
    assert r.status_code == 409 and r.json()["detail"]["code"] == "in_app_roles_disabled"
    page = client.get("/api/admin/admins", headers=H("u_owner")).json()
    assert page["management"]["enabled"] is False and page["managed_in"] == "environment"
    store.role_rows["u_norole"] = {"user_id": "u_norole", "roles": ["support"], "version": 1}
    assert client.get("/api/admin/users", headers=H("u_norole")).status_code == 403   # stored rows ignored when off


def test_super_admin_assigns_and_removes_a_role_with_step_up_reason_and_audit(app_roles):
    client, _, store = app_roles
    assert client.get("/api/admin/users", headers=H("u_norole")).status_code == 403
    r = put_roles(client, "u_norole", ["support"])
    assert r.status_code == 403 and r.json()["detail"]["code"] == "step_up_required"
    assert step_up(client, "u_owner").status_code == 200
    r = put_roles(client, "u_norole", ["support"])
    assert r.status_code == 200 and r.json()["version"] == 1, r.text
    assert client.get("/api/admin/users", headers=H("u_norole")).status_code == 200    # the role applies at once
    me = client.get("/api/admin/me", headers=H("u_norole")).json()
    assert me["roles"] == ["support"] and me["role_sources"] == {"environment": [], "app": ["support"]}
    rows = [x for x in store.audit_rows if x["action"] == "admins.roles.update"]
    assert [x["result"] for x in rows] == ["requested", "succeeded"]
    assert rows[0]["actor_user_id"] == "u_owner" and rows[0]["subject_id"] == "u_norole"
    assert rows[0]["before"]["app_roles"] == [] and rows[0]["after"]["app_roles"] == ["support"]
    assert rows[0]["reason"] == "Covering support this week" and rows[0]["source"] == "api" and rows[0]["at"]
    # the change ended every step-up grant (the role map version changed), including the actor's own
    r = put_roles(client, "u_norole", [], version=1)
    assert r.status_code == 403 and r.json()["detail"]["code"] == "step_up_required"
    assert step_up(client, "u_owner").status_code == 200
    r = put_roles(client, "u_norole", [], version=1)
    assert r.status_code == 200 and r.json()["app_roles"] == [] and r.json()["version"] == 0
    assert client.get("/api/admin/users", headers=H("u_norole")).status_code == 403    # removal applies at once
    hist = client.get("/api/admin/admins", headers=H("u_owner")).json()["history"]
    assert any(h["action"] == "admins.roles.update" for h in hist)


@pytest.mark.parametrize("target,roles,status,code", [
    ("u_owner", ["support"], 403, "self_change_refused"),
    ("u_norole", ["super_admin"], 422, "super_admin_not_assignable"),
    ("u_norole", ["support", "super_admin"], 422, "super_admin_not_assignable"),
    ("u_learner", ["support"], 422, "not_allowlisted"),
    ("u_google", ["support"], 409, "managed_in_environment"),
])
def test_role_changes_that_are_never_allowed(app_roles, target, roles, status, code):
    client, _, store = app_roles
    assert step_up(client, "u_owner").status_code == 200
    r = put_roles(client, target, roles)
    assert r.status_code == status and r.json()["detail"]["code"] == code, r.text
    assert store.role_rows == {} and not [x for x in store.audit_rows if x["action"] == "admins.roles.update"]


def test_role_change_validation_and_concurrency(app_roles):
    client, _, store = app_roles
    assert step_up(client, "u_owner").status_code == 200
    assert put_roles(client, "u_norole", ["root"]).status_code == 422
    assert put_roles(client, "u_norole", ["support", "support"]).status_code == 422
    assert put_roles(client, "u_norole", ["support"], reason="x").status_code == 422
    assert client.put("/api/admin/admins/u_norole/roles", headers=H("u_owner"),
                      json={"roles": ["support"], "reason": "valid reason"}).status_code == 422   # no version
    assert put_roles(client, "u_norole", ["support"], version=3).status_code == 409
    assert put_roles(client, "u_nobody", ["support"]).status_code == 404
    assert store.role_rows == {}


def test_only_super_admin_can_change_roles_and_nobody_can_raise_their_own(app_roles):
    client, _, store = app_roles
    for uid in ("u_ops", "u_sup", "u_bil", "u_an", "u_norole", "u_learner"):
        assert step_up(client, uid).status_code in (200, 403)
        r = put_roles(client, "u_norole" if uid != "u_norole" else "u_an", ["support"], uid=uid)
        assert r.status_code == 403, (uid, r.text)
    # a stored row can never grant super_admin (or an unknown role), even if the database were edited directly
    store.role_rows["u_norole"] = {"user_id": "u_norole", "roles": ["super_admin", "root"], "version": 1}
    me = client.get("/api/admin/me", headers=H("u_norole")).json()
    assert me["roles"] == [] and me["permissions"] == []


def test_role_store_outage_fails_closed_for_app_roles_only(app_roles):
    client, _, store = app_roles
    assert step_up(client, "u_owner").status_code == 200
    assert put_roles(client, "u_norole", ["analyst"]).status_code == 200
    store.fail_role_reads = True
    me = client.get("/api/admin/me", headers=H("u_norole")).json()
    assert me["roles"] == [] and me["in_app_roles"] == "unavailable"                  # app role no longer applies
    assert client.get("/api/admin/users", headers=H("u_owner")).status_code == 200      # environment still works
    assert step_up(client, "u_owner").status_code == 200
    r = put_roles(client, "u_sup", ["analyst"])
    assert r.status_code == 503


def test_role_change_is_refused_when_the_audit_log_is_unavailable(app_roles):
    client, _, store = app_roles
    assert step_up(client, "u_owner").status_code == 200
    store.fail_writes = True
    r = put_roles(client, "u_norole", ["support"])
    assert r.status_code == 503 and r.json()["detail"]["code"] == "audit_unavailable"
    assert store.role_rows == {}


def test_roles_page_lists_both_layers_without_full_emails(app_roles):
    client, _, _ = app_roles
    assert step_up(client, "u_owner").status_code == 200
    assert put_roles(client, "u_norole", ["analyst"]).status_code == 200
    page = client.get("/api/admin/admins", headers=H("u_owner")).json()
    rows = {a["user_id"]: a for a in page["admins"]}
    assert rows["u_norole"]["app_roles"] == ["analyst"] and rows["u_norole"]["environment_roles"] == []
    assert rows["u_norole"]["manageable"] is True and rows["u_owner"]["manage_block"] == "self_change_refused"
    assert rows["u_google"]["manage_block"] == "managed_in_environment"
    assert all("***@" in (a["email"] or "***@") for a in page["admins"])
    assert "super_admin" not in page["management"]["assignable_roles"]
    # the analyst can read nothing here and cannot manage
    assert client.get("/api/admin/admins", headers=H("u_an")).status_code == 403


# ================================================================================ OI-01 Google: replay, sign-in
@pytest.fixture
def google(monkeypatch):
    import jwt
    from cryptography.hazmat.primitives.asymmetric import rsa
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    monkeypatch.setenv("GOOGLE_OAUTH_CLIENT_IDS", "web-client.apps.googleusercontent.com")
    monkeypatch.setenv("ADMIN_GOOGLE_SUBJECTS", "u_google:109876543210")

    async def keys():
        return {"k1": key.public_key()}
    monkeypatch.setattr(admin_stepup, "_google_keys", keys)

    def token(nonce, **over):
        t = int(time.time())
        claims = {"iss": "https://accounts.google.com", "aud": "web-client.apps.googleusercontent.com",
                  "sub": "109876543210", "email": "g@example.test", "email_verified": True, "iat": t,
                  "exp": t + 600, "auth_time": t - 30, "nonce": nonce, **over}
        return jwt.encode({k: v for k, v in claims.items() if v is not None}, key, algorithm="RS256",
                          headers={"kid": "k1"})
    return token


def test_google_step_up_nonce_works_once(env, google):
    client, *_ = env
    nonce = client.get("/api/admin/step-up/nonce", headers=H("u_google")).json()["nonce"]
    assert nonce.startswith("su2.")
    tok = google(nonce)
    assert client.post("/api/admin/step-up", json={"method": "google", "id_token": tok},
                       headers=H("u_google")).status_code == 200
    r = client.post("/api/admin/step-up", json={"method": "google", "id_token": tok}, headers=H("u_google"))
    assert r.status_code == 403 and r.json()["detail"]["code"] == "google_replayed"
    # two nonces in the same second differ, so a fresh one still works
    n2 = client.get("/api/admin/step-up/nonce", headers=H("u_google")).json()["nonce"]
    assert n2 != nonce
    assert client.post("/api/admin/step-up", json={"method": "google", "id_token": google(n2)},
                       headers=H("u_google")).status_code == 200


def test_nonce_policy_cannot_be_loosened_by_environment(monkeypatch):
    import rate_limit
    monkeypatch.setenv("RL_ADMIN_STEP_UP_NONCE", "1000/1")
    assert rate_limit.policy("admin_step_up_nonce") == (1, 15 * 60)


class SignInRepo:
    def __init__(self):
        self.users = {k: dict(v) for k, v in USERS.items()}
        self.sessions = {}
        self.created = []

    async def get_user_by_email(self, email):
        return next((dict(u) for u in self.users.values() if u["email"] == email), None)

    async def get_user_by_id(self, uid):
        u = self.users.get(uid)
        return dict(u) if u else None

    async def create_user(self, doc):
        self.created.append(doc)

    async def create_session(self, doc):
        self.sessions[doc["session_token"]] = dict(doc)


@pytest.fixture
def server_env(monkeypatch, google, tmp_path):
    import rate_limit
    import server
    from ai import state_store
    from fastapi.testclient import TestClient
    repo = SignInRepo()
    monkeypatch.setattr(server, "repo", repo)
    monkeypatch.setenv("ADMIN_EMAILS", "g@example.test,owner@example.test")
    monkeypatch.setenv("ADMIN_USER_IDS", "u_google,u_owner")
    rate_limit.reset_local()
    old = state_store._DIR
    state_store.configure(str(tmp_path))
    yield TestClient(server.app), repo, google
    state_store.configure(old)


NONCE = "n" * 32


def test_google_only_admin_signs_in_to_the_console_without_a_password(server_env):
    client, repo, token = server_env
    r = client.post("/api/auth/google/admin", json={"id_token": token(NONCE, auth_time=None), "nonce": NONCE})
    assert r.status_code == 200 and r.json()["token"] and r.json()["user"]["user_id"] == "u_google"
    assert len(repo.sessions) == 1 and repo.created == []


@pytest.mark.parametrize("over,nonce", [
    ({}, "m" * 32),                                          # token nonce is not this browser's nonce
    ({"sub": "100000000001"}, NONCE),                        # not the linked Google account
    ({"email": "learner@example.test"}, NONCE),              # a learner
    ({"email": "stranger@example.test"}, NONCE),             # no account: none is created
    ({"email": "owner@example.test"}, NONCE),                # admin, but no Google subject linked
    ({"email_verified": False}, NONCE),
    ({"aud": "another-app"}, NONCE),
])
def test_admin_google_sign_in_refusals_look_the_same_and_create_nothing(server_env, over, nonce):
    client, repo, token = server_env
    r = client.post("/api/auth/google/admin", json={"id_token": token(NONCE, **over), "nonce": nonce})
    assert r.status_code == 403 and r.json()["detail"]["code"] == "not_admin", r.text
    assert repo.sessions == {} and repo.created == []


def test_admin_google_sign_in_without_configuration_is_unavailable(server_env, monkeypatch):
    client, repo, token = server_env
    monkeypatch.delenv("GOOGLE_OAUTH_CLIENT_IDS")
    r = client.post("/api/auth/google/admin", json={"id_token": token(NONCE), "nonce": NONCE})
    assert r.status_code == 503 and repo.sessions == {}


# ========================================================================================= SC-07 exam review
def _first(client, uid="u_pub", **q):
    r = client.get("/api/admin/exams/review/items", headers=H(uid), params=q)
    assert r.status_code == 200, r.text
    return r.json()


def test_exam_review_lists_server_items_with_pagination_and_filters(env):
    client, *_ = env
    page = _first(client, limit=5)
    assert page["total"] >= 100 and len(page["items"]) == 5 and page["persisted"] is True
    assert page["status_counts"].get("pending_review", 0) == page["total"]
    nxt = _first(client, limit=5, offset=5)
    assert {i["fingerprint"] for i in nxt["items"]}.isdisjoint({i["fingerprint"] for i in page["items"]})
    one = _first(client, exam_slug="ssc_cgl", q="mitigate")
    assert one["total"] >= 1 and all(i["exam_slug"] == "ssc_cgl" for i in one["items"])
    assert _first(client, status="approved")["total"] == 0
    assert client.get("/api/admin/exams/review/items", headers=H("u_learner")).status_code == 403


def test_exam_approval_is_persisted_audited_and_bound_to_the_content(env, monkeypatch):
    client, _, store = env
    fp = _first(client, exam_slug="ssc_cgl", q="mitigate")["items"][0]["fingerprint"]
    url = f"/api/admin/exams/review/items/{fp}/decision"
    assert client.post(url, headers=H("u_ed"), json={"to_status": "approved", "reason": "checked",
                                                      "expected_version": 0}).status_code == 403   # editor
    assert client.post(url, headers=H("u_pub"), json={"to_status": "approved", "reason": "x",
                                                       "expected_version": 0}).status_code == 422
    r = client.post(url, headers=H("u_pub"), json={"to_status": "approved", "reason": "Checked against syllabus",
                                                    "expected_version": 0})
    assert r.status_code == 200 and r.json()["persisted"] is True, r.text
    assert r.json()["item"]["status"] == "approved" and r.json()["decision"]["version"] == 1
    d = client.get(f"/api/admin/exams/review/items/{fp}", headers=H("u_pub")).json()
    assert d["item"]["status"] == "approved" and d["events"][0]["to_status"] == "approved"
    assert d["events"][0]["reviewer_id"] == "u_pub" and "D-15" in d["learner_visibility"]
    rows = [x for x in store.audit_rows if x["action"] == "content.exam_review.decide"]
    assert [x["result"] for x in rows] == ["requested", "succeeded"] and rows[0]["subject_id"] == fp
    # a stale version is refused
    assert client.post(url, headers=H("u_pub"), json={"to_status": "archived", "reason": "old version",
                                                       "expected_version": 0}).status_code == 409
    # learners still see only what the dataset itself approves
    import indian_exam_content as iec
    assert iec.get_learner_exam_content("ssc_cgl")["approved_vocabulary"] == []
    # if the dataset item changes, the approval no longer applies
    real = admin_exam_review.dataset

    def changed():
        ds, items, sources = real()
        items[fp] = {**items[fp], "definition": "A different definition."}
        return ds, items, sources
    monkeypatch.setattr(admin_exam_review, "dataset", changed)
    d = client.get(f"/api/admin/exams/review/items/{fp}", headers=H("u_pub")).json()
    assert d["item"]["status"] == "pending_review" and d["item"]["stale"] is True


def _fake_dataset(monkeypatch, **item_over):
    real = admin_exam_review.dataset

    def fake():
        ds, items, sources = real()
        fp = next(iter(items))
        items = {fp: {**items[fp], **item_over}}
        return ds, items, sources
    monkeypatch.setattr(admin_exam_review, "dataset", fake)
    return next(iter(fake()[1]))


@pytest.mark.parametrize("over,blocker", [
    ({"source_type": "ai_generated_practice"}, "source_type_cannot_be_approved_as_verified"),
    ({"license_status": "reference_only"}, "rights_do_not_permit_approval"),
    ({"license_status": "unclear"}, "rights_do_not_permit_approval"),
    ({"source_id": "doc_not_in_registry"}, "source_not_in_registry"),
    ({"source_type": "official_syllabus"}, "official_claim_not_backed_by_source"),
    ({"is_official_pyq": True}, "invalid_official_pyq_claim"),
    ({"word_id": ""}, "missing_canonical_word_id"),
])
def test_exam_approval_checks_the_servers_record_not_the_request(env, monkeypatch, over, blocker):
    client, _, store = env
    fp = _fake_dataset(monkeypatch, **over)
    # the request claims everything that would make approval pass: all of it is ignored
    r = client.post(f"/api/admin/exams/review/items/{fp}/decision", headers=H("u_pub"), json={
        "to_status": "approved", "reason": "Looks fine to me", "expected_version": 0,
        "license_status": "owned", "source_type": "editorial_practice", "source_id": "doc_sathee_ssc_cgl_2026",
        "item": {"license_status": "owned", "source_type": "official_historical_paper", "review_status": "approved"}})
    assert r.status_code == 422 and blocker in r.json()["detail"]["blockers"], r.text
    assert not [x for x in store.audit_rows if x["action"] == "content.exam_review.decide"]


def test_exam_review_state_machine_and_outage(env):
    client, _, _ = env
    deps_store = admin_exam_review.exam_store_for(env[1])
    fp = _first(client, exam_slug="ssc_cgl", q="mitigate")["items"][0]["fingerprint"]
    url = f"/api/admin/exams/review/items/{fp}/decision"
    r = client.post(url, headers=H("u_pub"), json={"to_status": "research", "reason": "back to research",
                                                    "expected_version": 0})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "transition_refused"
    deps_store.fail = True
    page = _first(client, limit=1)
    assert page["persisted"] is False
    r = client.post(url, headers=H("u_pub"), json={"to_status": "rejected", "reason": "duplicate item",
                                                    "expected_version": 0})
    assert r.status_code == 503


def test_legacy_exam_review_route_still_never_approves(env):
    client, *_ = env
    r = client.post("/api/admin/exams/content/review", headers=H("u_pub"), json={
        "item": {"review_status": "pending_review", "license_status": "owned", "source_type": "editorial_practice",
                 "source_id": "x"}, "to_status": "approved", "reason": "ok"})
    assert r.status_code == 409 and "decision" in r.json()["detail"]["message"]


# ========================================================================================= D-06 Raman aggregates
@pytest.mark.parametrize("total,parts,want_total,want", [
    (0, {"a": 0, "b": 0}, 0, {"a": 0, "b": 0}),
    (5, {"a": 3, "b": 2}, "<10", {"a": "<10", "b": "<10"}),
    (15, {"a": 12, "b": 3}, 15, {"a": "withheld", "b": "<10"}),
    (25, {"a": 12, "b": 10, "c": 3}, 25, {"a": 12, "b": "withheld", "c": "<10"}),
    (30, {"a": 20, "b": 10}, 30, {"a": 20, "b": 10}),
    (12, {"a": 3, "b": 9}, 12, {"a": "<10", "b": "<10"}),
])
def test_small_counts_and_complementary_suppression(total, parts, want_total, want):
    assert admin_platform.suppress_partition(total, parts) == (want_total, want)


def test_raman_metrics_are_counts_only(env):
    client, *_ = env
    import raman
    store = raman.raman_store
    saved = (dict(store._conversations), list(store._feedback))
    try:
        for i in range(12):
            c = store.create_conversation(f"u_l{i}", title=f"SECRET-TITLE-{i}", mode="conversation")
            store.append_message(f"u_l{i}", c["id"], role="user", content="SECRET-MESSAGE")
            store.record_feedback(f"u_l{i}", c["id"], "m", "helpful" if i < 11 else "not_helpful", "SECRET-COMMENT")
        r = client.get("/api/admin/raman/metrics", headers=H("u_an"))
        assert r.status_code == 200
        text = r.text
        assert "SECRET" not in text and "u_l" not in text
        body = r.json()
        assert body["feedback"]["not_helpful"] == "<10" and body["feedback"]["helpful"] == "withheld"
        assert body["conversations"]["learners"] >= 12 and body["turn_metrics"]["available"] is False
        legacy = client.get("/api/admin/raman/feedback", headers=H("u_an")).json()
        assert legacy["not_helpful"] == "<10" and "SECRET" not in json.dumps(legacy)
    finally:
        store._conversations.clear()
        store._conversations.update(saved[0])
        store._feedback[:] = saved[1]


def test_concurrent_first_requests_record_a_role_change_once(env):
    import admin_routes
    client, _, store = env
    admin_routes._OBSERVED_ROLE_MAPS.clear()

    async def many():
        ver = admin_rbac.role_config().fingerprint
        await asyncio.gather(*(admin_routes.observe_role_map(store, ver) for _ in range(5)))
    asyncio.run(many())
    assert len([r for r in store.audit_rows if r["action"] == "roles.snapshot"]) == 1
