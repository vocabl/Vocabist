"""Pro entitlement security through the real FastAPI routes (migration 016).

A client must never be able to grant itself Pro. The repository below emulates the
016 functions in memory (grants, provider syncs, event de-duplication) so the API's
decisions can be checked without a database; tests/test_pg_entitlements.py checks the
SQL functions themselves, including concurrency.
"""
import copy
import os
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import pytest  # noqa: E402
from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import entitlements as ents  # noqa: E402
import server  # noqa: E402
from admin_routes import build_admin_router  # noqa: E402

NOW = datetime.now(timezone.utc)
ALICE, BOB, ADMIN = "user_aaaaaaaaaaaa", "user_bbbbbbbbbbbb", "user_cccccccccccc"


class EntRepo:
    ENTITLEMENT_GRANTS = True

    def __init__(self):
        self.users = {
            ALICE: {"user_id": ALICE, "email": "alice@example.test", "tier": "free"},
            BOB: {"user_id": BOB, "email": "bob@example.test", "tier": "free"},
            ADMIN: {"user_id": ADMIN, "email": "admin@example.test", "tier": "free"},
        }
        self.tokens = {"tok-alice": ALICE, "tok-bob": BOB, "tok-admin": ADMIN}
        self.grants, self.audit, self.billing, self.events = [], [], {}, []
        self.legacy_activations = 0

    async def get_session(self, token):
        uid = self.tokens.get(token)
        return {"user_id": uid, "expires_at": NOW + timedelta(days=7)} if uid else None

    async def get_user_by_id(self, uid):
        return copy.deepcopy(self.users.get(uid))

    async def get_user_by_email(self, email):
        return next((copy.deepcopy(u) for u in self.users.values() if u["email"] == email), None)

    async def log_event(self, uid, event, props):
        self.events.append((uid, event, props))

    async def count_ai_coach_today(self, uid):
        return 0

    async def activate_subscription(self, uid, plan, at):
        self.legacy_activations += 1
        self.users[uid]["tier"] = "pro"

    async def cancel_subscription(self, uid):
        self.users[uid]["tier"] = "free"

    def _refresh(self, uid):
        now = datetime.now(timezone.utc)
        live = [g["expires_at"] for g in self.grants
                if g["user_id"] == uid and not g.get("revoked") and g["expires_at"] > now]
        u = self.users[uid]
        if live:
            u.update(tier="pro", pro_until=max(live))
        elif u.get("pro_until"):
            u.update(tier="free", pro_until=None)

    async def admin_grant_entitlement(self, uid, admin_id, days, reason):
        self.grants.append({"user_id": uid, "source": "admin", "granted_by": admin_id, "reason": reason,
                            "expires_at": datetime.now(timezone.utc) + timedelta(days=days)})
        self.audit.append(("admin_grant", uid, admin_id, reason))
        self._refresh(uid)
        return {"status": "granted", "tier": self.users[uid]["tier"]}

    async def admin_revoke_entitlement(self, uid, admin_id, reason):
        for g in self.grants:
            if g["user_id"] == uid:
                g["revoked"] = True
        self.audit.append(("admin_revoke", uid, admin_id, reason))
        if self.users[uid].get("tier") == "pro" and not self.users[uid].get("pro_until"):
            self.users[uid]["tier"] = "free"
        self._refresh(uid)
        return {"status": "revoked"}

    async def apply_provider_entitlement(self, uid, provider, event_id, event_type, active, expires_at, ref):
        if event_id is not None:
            if (provider, event_id) in self.billing:
                return {"status": "duplicate"}
            self.billing[(provider, event_id)] = event_type
        if uid not in self.users:
            return {"status": "no_user"}
        mine = [g for g in self.grants if g["user_id"] == uid and g["source"] == "provider" and not g.get("revoked")]
        if active:
            if mine:
                mine[0]["expires_at"] = expires_at
            else:
                self.grants.append({"user_id": uid, "source": "provider", "expires_at": expires_at})
        else:
            for g in mine:
                g["revoked"] = True
        self._refresh(uid)
        return {"status": "active" if active else "inactive"}

    async def get_entitlement_history(self, uid):
        return {"grants": [], "audit": [a for a in self.audit if a[1] == uid]}


@pytest.fixture
def env(monkeypatch):
    repo = EntRepo()
    monkeypatch.setattr(server, "repo", repo)
    for k in ("REVENUECAT_SECRET_API_KEY", "REVENUECAT_WEBHOOK_AUTH", "VOCABIST_DEV_MOCK_PAYMENTS",
              "VOCABIST_ENV", "ADMIN_USER_IDS"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("ADMIN_EMAILS", "admin@example.test")
    server.app.dependency_overrides.clear()
    calls = []

    async def provider(user_id):                          # what the provider's API says
        calls.append(user_id)
        return provider.answer
    provider.answer = (False, None, None)
    monkeypatch.setattr(ents, "fetch_provider_entitlement", provider)
    # server.app's admin router captured the real repository when it was built, so
    # mount one bound to this test repository in front of the server's routes.
    app = FastAPI()
    app.include_router(build_admin_router(repo, server.get_current_user))
    app.mount("/", server.app)
    yield TestClient(app), repo, provider, calls, monkeypatch


def h(token):
    return {"Authorization": f"Bearer {token}"}


def is_pro(client, token):
    return client.get("/api/entitlements", headers=h(token)).json()["is_pro"]


FORGED = {"plan": "pro", "is_pro": True, "subscription_status": "active", "tier": "pro",
          "transaction_id": "GPA.1234-5678-9012-34567", "payment": {"status": "succeeded"}}


def configure_provider(monkeypatch):
    monkeypatch.setenv("REVENUECAT_SECRET_API_KEY", "sk_test_placeholder_value")   # secret-check: allow
    monkeypatch.setenv("REVENUECAT_WEBHOOK_AUTH", "Bearer whsec-test-value")       # secret-check: allow


# ============================================================================ activation

def test_unauthenticated_activation_is_refused(env):
    client, repo, *_ = env
    assert client.post("/api/subscription/activate", json=FORGED).status_code == 401
    assert all(u["tier"] == "free" for u in repo.users.values())


def test_ordinary_user_cannot_activate_without_a_payment_provider(env):
    client, repo, _, calls, _ = env
    r = client.post("/api/subscription/activate", json=FORGED, headers=h("tok-alice"))
    assert r.status_code == 503 and r.json()["detail"]["code"] == "PAYMENT_UNAVAILABLE"
    assert repo.users[ALICE]["tier"] == "free" and repo.legacy_activations == 0 and not is_pro(client, "tok-alice")
    assert calls == []


def test_dev_mock_payments_never_work_outside_development(env):
    client, repo, _, _, mp = env
    mp.setenv("VOCABIST_DEV_MOCK_PAYMENTS", "1")
    for environment in ("", "production", "staging"):
        mp.setenv("VOCABIST_ENV", environment)
        assert client.post("/api/subscription/activate", json=FORGED, headers=h("tok-alice")).status_code == 503
    assert repo.legacy_activations == 0
    mp.setenv("VOCABIST_ENV", "test")                                        # isolated test mode only
    assert client.post("/api/subscription/activate", json={}, headers=h("tok-alice")).json()["source"] == "dev_mock"


def test_forged_payment_is_not_trusted_even_with_a_provider(env):
    # The body claims success; the provider's own API says the student has nothing.
    client, repo, provider, calls, mp = env
    configure_provider(mp)
    r = client.post("/api/subscription/activate", json=FORGED, headers=h("tok-alice")).json()
    assert r["verified"] is True and r["tier"] == "free" and calls == [ALICE]
    assert not is_pro(client, "tok-alice")


def test_verified_payment_grants_pro_until_the_provider_expiry(env):
    client, repo, provider, calls, mp = env
    configure_provider(mp)
    expiry = datetime.now(timezone.utc) + timedelta(days=30)
    provider.answer = (True, expiry, "vocabist_pro_monthly")
    r = client.post("/api/subscription/sync", headers=h("tok-alice")).json()
    assert r["is_pro"] is True and r["status"] == "active"
    assert repo.users[ALICE]["pro_until"] == expiry and repo.users[BOB]["tier"] == "free"
    # a paid subscription is cancelled at the store, not by this endpoint
    assert client.post("/api/subscription/cancel", headers=h("tok-alice")).status_code == 409


def test_expired_access_reads_as_free_immediately(env):
    client, repo, *_ = env
    repo.users[ALICE].update(tier="pro", pro_until=datetime.now(timezone.utc) - timedelta(minutes=1))
    assert not is_pro(client, "tok-alice")
    assert ents.effective_tier(repo.users[ALICE]) == "free"
    repo.users[BOB].update(tier="pro", pro_until=None)                          # legacy access is kept
    assert is_pro(client, "tok-bob")


def test_cancelled_at_the_provider_ends_access(env):
    client, repo, provider, _, mp = env
    configure_provider(mp)
    provider.answer = (True, datetime.now(timezone.utc) + timedelta(days=30), "p")
    client.post("/api/subscription/sync", headers=h("tok-alice"))
    provider.answer = (False, datetime.now(timezone.utc) - timedelta(days=1), "p")
    client.post("/api/subscription/sync", headers=h("tok-alice"))
    assert not is_pro(client, "tok-alice") and repo.users[ALICE]["tier"] == "free"


def test_provider_outage_changes_nothing(env):
    client, repo, provider, _, mp = env
    configure_provider(mp)

    async def down(user_id):
        raise RuntimeError("timeout")
    mp.setattr(ents, "fetch_provider_entitlement", down)
    r = client.post("/api/subscription/sync", headers=h("tok-alice"))
    assert r.status_code == 503 and repo.users[ALICE]["tier"] == "free"


# ============================================================================ webhooks

def webhook(client, body, auth="Bearer whsec-test-value"):
    headers = {"Authorization": auth} if auth else {}
    return client.post("/api/billing/revenuecat/webhook", json=body, headers=headers)


EVENT = {"api_version": "1.0", "event": {"id": "evt-001", "type": "INITIAL_PURCHASE", "app_user_id": ALICE,
                                        "expiration_at_ms": 4102444800000, "environment": "PRODUCTION"}}


def test_webhook_is_off_without_configuration(env):
    client, *_ = env
    assert webhook(client, EVENT).status_code == 503


def test_forged_webhook_signature_is_refused(env):
    client, repo, _, calls, mp = env
    configure_provider(mp)
    for auth in (None, "Bearer wrong", "whsec-test-value", "Bearer whsec-test-valuex"):
        assert webhook(client, EVENT, auth).status_code == 401
    assert calls == [] and repo.users[ALICE]["tier"] == "free"


def test_authorised_webhook_body_is_only_a_trigger(env):
    # Even an authorised event claiming a purchase grants nothing the provider does not confirm.
    client, repo, provider, calls, mp = env
    configure_provider(mp)
    r = webhook(client, EVENT).json()
    assert r["ok"] is True and r["status"] == "inactive" and calls == [ALICE]
    assert repo.users[ALICE]["tier"] == "free"


def test_replayed_and_duplicate_webhooks_are_no_ops(env):
    client, repo, provider, calls, mp = env
    configure_provider(mp)
    provider.answer = (True, datetime.now(timezone.utc) + timedelta(days=30), "p")
    assert webhook(client, EVENT).json()["status"] == "active"
    again = webhook(client, EVENT).json()                                     # replay / duplicate delivery
    assert again["status"] == "duplicate" and again["applied"] is False
    assert len(repo.billing) == 1 and len([g for g in repo.grants if g["source"] == "provider"]) == 1


def test_webhook_for_unknown_or_anonymous_customers_changes_nothing(env):
    client, repo, _, calls, mp = env
    configure_provider(mp)
    anon = {"event": {**EVENT["event"], "id": "evt-002", "app_user_id": "$RCAnonymousID:abc"}}
    assert webhook(client, anon).json()["applied"] is False and calls == []
    assert webhook(client, {"event": {"type": "X"}}).status_code == 400


# ============================================================================ administrators

def test_authorised_administrator_grant_is_recorded(env):
    client, repo, *_ = env
    r = client.post("/api/admin/entitlements/grant", json={"user_id": ALICE, "days": 30, "reason": "Support goodwill"},
                    headers=h("tok-admin"))
    assert r.status_code == 200 and r.json()["status"] == "granted"
    assert is_pro(client, "tok-alice") and repo.audit[-1] == ("admin_grant", ALICE, ADMIN, "Support goodwill")
    hist = client.get(f"/api/admin/entitlements/{ALICE}", headers=h("tok-admin")).json()
    assert hist["audit"] and hist["tier"] == "pro"
    assert client.post("/api/admin/entitlements/revoke", json={"user_id": ALICE, "reason": "Ended"},
                       headers=h("tok-admin")).status_code == 200
    assert not is_pro(client, "tok-alice")


def test_grants_need_a_reason_and_a_bounded_duration(env):
    client, repo, *_ = env
    for body in ({"user_id": ALICE, "days": 30}, {"user_id": ALICE, "days": 0, "reason": "x y z"},
                 {"user_id": ALICE, "days": 999, "reason": "too long"}, {"user_id": ALICE, "days": "a", "reason": "abc"}):
        assert client.post("/api/admin/entitlements/grant", json=body, headers=h("tok-admin")).status_code == 422
    assert repo.grants == []


def test_ordinary_users_cannot_grant_or_revoke(env):
    client, repo, *_ = env
    body = {"user_id": ALICE, "days": 30, "reason": "self grant"}
    assert client.post("/api/admin/entitlements/grant", json=body, headers=h("tok-alice")).status_code == 403
    assert client.post("/api/admin/entitlements/grant", json=body).status_code == 401
    assert client.post("/api/admin/entitlements/revoke", json=body, headers=h("tok-bob")).status_code == 403
    assert client.get(f"/api/admin/entitlements/{ALICE}", headers=h("tok-alice")).status_code == 403
    assert repo.grants == [] and repo.users[ALICE]["tier"] == "free"


def test_admin_user_id_allowlist_blocks_a_claimed_admin_email(env):
    client, repo, _, _, mp = env
    mp.setenv("ADMIN_USER_IDS", "user_dddddddddddd")                             # the real admin's id
    r = client.post("/api/admin/entitlements/grant", json={"user_id": ALICE, "days": 5, "reason": "abc"},
                    headers=h("tok-admin"))
    assert r.status_code == 403 and client.get("/api/admin/me", headers=h("tok-admin")).json()["is_admin"] is False


def test_there_is_no_trial_endpoint(env):
    client, *_ = env
    for path in ("/api/subscription/trial", "/api/trial/start"):
        assert client.post(path, headers=h("tok-alice")).status_code in (404, 405)


# ============================================================================ analytics integrity

@pytest.mark.parametrize("event", ["answer_submitted", "daily_plan_created", "learning_session_completed",
                                   "word_mastered", "subscription_started", "x"])
def test_clients_cannot_write_server_events(env, event):
    client, repo, *_ = env
    r = client.post("/api/analytics", json={"event": event, "props": {"new_word": True}}, headers=h("tok-alice"))
    assert r.status_code == 422 and repo.events == []


def test_client_telemetry_is_still_accepted(env):
    client, repo, *_ = env
    assert client.post("/api/analytics", json={"event": "paywall_viewed", "props": {}}, headers=h("tok-alice")).status_code == 200
    assert client.post("/api/analytics", json={"event": "client_tapped_share"}, headers=h("tok-alice")).status_code == 200
    assert client.post("/api/analytics", json={"event": "client_big", "props": {"x": "y" * 3000}},
                       headers=h("tok-alice")).status_code == 422
    assert [e[1] for e in repo.events] == ["paywall_viewed", "client_tapped_share"]
    assert all(e[2]["client"] is True for e in repo.events)


def test_parse_subscriber():
    now = datetime(2030, 1, 1, tzinfo=timezone.utc)
    data = {"subscriber": {"entitlements": {"pro": {"expires_date": "2030-02-01T00:00:00Z", "product_identifier": "m"}}}}
    assert ents.parse_subscriber(data, "pro", now) == (True, datetime(2030, 2, 1, tzinfo=timezone.utc), "m")
    assert ents.parse_subscriber(data, "other", now)[0] is False
    past = {"subscriber": {"entitlements": {"pro": {"expires_date": "2029-12-01T00:00:00Z"}}}}
    assert ents.parse_subscriber(past, "pro", now)[0] is False
    life = {"subscriber": {"entitlements": {"pro": {"expires_date": None}}}}
    assert ents.parse_subscriber(life, "pro", now) == (True, now + ents.LIFETIME, None)
    assert ents.parse_subscriber({}, "pro", now) == (False, None, None)
