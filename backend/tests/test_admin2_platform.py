"""Admin 2.0 platform features through the real admin router with the real (fail-closed) rules:
metrics, user search and support view, billing redaction, support actions and cases, feature flags
(including read-only mode), announcements, games, the unified audit log, the role map and Raman aggregates."""
import asyncio
import json
import os
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest  # noqa: E402

import admin_platform  # noqa: E402
from tests.test_admin2_foundation import H, Repo as BaseRepo, build_env, step_up  # noqa: E402


def now():
    return datetime.now(timezone.utc)


class Repo(BaseRepo):
    def __init__(self):
        super().__init__()
        self.deleted_sessions = []
        self.writes = 0

    async def get_profile(self, uid):
        return {"user_id": uid, "xp": 120, "streak": 3}

    async def delete_user_sessions(self, uid):
        self.deleted_sessions.append(uid)
        for k in [k for k, s in self.sessions.items() if s["user_id"] == uid]:
            self.sessions.pop(k)

    async def find_published_words(self):
        return []


@pytest.fixture
def env(monkeypatch):
    return build_env(monkeypatch, Repo)


@pytest.fixture
def world(env):
    client, repo, store = env
    from admin_platform_store import platform_store_for
    p = platform_store_for(repo)
    t = now()
    day = lambda n: (t - timedelta(days=n)).isoformat()  # noqa: E731
    p.users = [{"user_id": "u_learner", "email": "learner@example.test", "name": "Lena Learner", "created_at": day(10),
                "tier": "free", "password_hash": "secret-hash", "email_verified": True, "onboarded": True},
               {"user_id": "u_new", "email": "new@example.test", "name": "Nina New", "created_at": day(0), "tier": "free",
                "password_hash": None}]
    p.events = [{"user_id": "u_learner", "event": "answer_submitted", "created_at": day(0), "props": {"correct": True, "new_word": True}},
                {"user_id": "u_learner", "event": "answer_submitted", "created_at": day(0), "props": {"correct": False, "new_word": False}},
                {"user_id": "u_new", "event": "answer_submitted", "created_at": day(3), "props": {"correct": True, "new_word": True}},
                {"user_id": "u_learner", "event": "password_changed", "created_at": day(2), "props": {"secret": "x"}},
                {"user_id": "u_learner", "event": "raman_message", "created_at": day(1), "props": {"text": "private"}}]
    p.progress = [{"user_id": "u_learner", "status": "MASTERED", "first_mastered_at": day(1), "next_review_at": day(-3)},
                  {"user_id": "u_learner", "status": "LEARNING", "next_review_at": day(1)}]
    p.words = [{"status": "PUBLISHED"}, {"status": "REVIEW"}, {"status": "REVIEW"}]
    p.billing = [{"user_id": "u_learner", "provider": "revenuecat", "event_id": "evt_secret_123", "event_type": "RENEWAL",
                  "outcome": "applied", "received_at": day(1)}]
    p.sessions = [{"user_id": "u_learner", "expires_at": day(-5)}]
    return client, repo, store, p


# ===================================================================================== metrics
def test_metrics_are_real_aggregates_with_bounded_ranges(world):
    client, _, _, p = world
    r = client.get("/api/admin/metrics", headers=H("u_an"))
    assert r.status_code == 200, r.text
    m = r.json()
    assert m["users_total"] == 2 and m["active_users"]["dau"] == 1 and m["active_users"]["wau"] == 2
    today = m["daily"][-1]
    assert today["answers"] == 2 and today["correct_answers"] == 1 and today["new_word_answers"] == 1
    assert today["review_answers"] == 1 and today["registrations"] == 1
    assert m["vocabulary_progress"] == {"learners_with_progress": 1, "words_in_progress": 2, "words_mastered": 1,
                                        "reviews_due_now": 1, "mastered_in_range": 1}
    assert m["content_status"] == {"PUBLISHED": 1, "REVIEW": 2} and m["games"] == {"available": False}
    assert "u_learner" not in json.dumps(m) and "learner@example.test" not in json.dumps(m)      # aggregates only
    bad = client.get("/api/admin/metrics?from=2026-01-01&to=2027-06-01", headers=H("u_an"))
    assert bad.status_code == 422
    assert client.get("/api/admin/metrics", headers=H("u_norole")).status_code == 403


def test_metrics_report_the_missing_tables_honestly(world):
    client, _, _, p = world
    p.unavailable = True
    r = client.get("/api/admin/metrics", headers=H("u_an"))
    assert r.status_code == 503 and "migration 046" in r.json()["detail"]["message"]


# ======================================================================================== users
def test_user_search_masks_email_without_pii_and_never_returns_secrets(world):
    client, *_ = world
    assert client.get("/api/admin/users?q=le", headers=H("u_sup")).status_code == 422
    full = client.get("/api/admin/users?q=learner", headers=H("u_sup")).json()
    assert full["users"][0]["email"] == "learner@example.test" and full["email_masked"] is False
    from admin_rbac import ROLES
    assert "users.pii" not in ROLES["moderator"]
    masked = client.get("/api/admin/users?q=u_learner", headers=H("u_owner")).json()
    assert masked["users"][0]["user_id"] == "u_learner"
    text = json.dumps(full)
    assert "secret-hash" not in text and "password_hash" not in text
    assert client.get("/api/admin/users?q=learner", headers=H("u_an")).status_code == 403     # analysts: no people
    assert client.get("/api/admin/users?q=learner", headers=H("u_learner")).status_code == 403


def test_user_detail_is_read_only_and_excludes_private_data(world):
    client, *_ = world
    r = client.get("/api/admin/users/u_learner", headers=H("u_sup")).json()
    assert r["learning"]["read_only"] is True and r["learning"]["xp"] == 120
    a = r["activity"]
    assert a["vocabulary"] == {"words_started": 2, "words_learning": 1, "words_mastered": 1, "reviews_due": 1}
    assert a["answers_30_days"] == 2 and [h["event"] for h in a["support_history"]] == ["password_changed"]
    text = json.dumps(r)
    assert "private" not in text and "secret" not in text and "raman" not in text.lower()
    assert r["can"]["password_reset"] is True and r["can"]["grant_pro"] is False


def test_billing_events_are_redacted_for_support_and_the_view_is_audited(world):
    client, repo, store, _ = world
    s = client.get("/api/admin/users/u_learner/billing-events", headers=H("u_sup")).json()
    assert s["redacted"] is True and "event_id" not in s["events"][0] and "evt_secret_123" not in json.dumps(s)
    assert len(s["events"][0]["reference"]) == 12
    assert store.audit_rows[-1]["action"] == "billing.viewed"
    b = client.get("/api/admin/users/u_learner/billing-events", headers=H("u_bil")).json()
    assert b["events"][0]["event_id"] == "evt_secret_123"
    assert client.get("/api/admin/users/u_learner/billing-events", headers=H("u_an")).status_code == 403


# ================================================================================ support actions
def test_revoking_sessions_needs_a_reason_and_a_working_audit_log(world):
    client, repo, store, _ = world
    assert client.post("/api/admin/users/u_learner/sessions/revoke", json={}, headers=H("u_sup")).status_code == 422
    store.fail_writes = True
    r = client.post("/api/admin/users/u_learner/sessions/revoke", json={"reason": "lost phone"}, headers=H("u_sup"))
    assert r.status_code == 503 and repo.deleted_sessions == []
    store.fail_writes = False
    r = client.post("/api/admin/users/u_learner/sessions/revoke", json={"reason": "lost phone"}, headers=H("u_sup"))
    assert r.status_code == 200 and repo.deleted_sessions == ["u_learner"]
    assert client.get("/api/admin/ai/models", headers=H("u_learner")).status_code == 401      # signed out


def test_password_reset_needs_step_up_and_never_returns_the_link(world, monkeypatch):
    client, *_ = world
    import password_reset
    sent = []

    async def issue(repo, email, base):
        sent.append(email)
        return "sent"
    monkeypatch.setattr(password_reset, "issue_reset", issue)
    body = {"reason": "cannot sign in"}
    r = client.post("/api/admin/users/u_learner/password-reset", json=body, headers=H("u_sup"))
    assert r.status_code == 403 and r.json()["detail"]["code"] == "step_up_required" and sent == []
    assert step_up(client, "u_sup").status_code == 200
    r = client.post("/api/admin/users/u_learner/password-reset", json=body, headers=H("u_sup"))
    assert r.status_code == 200 and r.json() == {"user_id": "u_learner", "outcome": "sent"}
    assert sent == ["learner@example.test"] and "reset-password" not in r.text


def test_support_cases_lifecycle_with_plain_text_notes_and_versions(world):
    client, repo, store, _ = world
    r = client.post("/api/admin/support/cases", json={"user_id": "u_learner", "subject": "Cannot sign in",
                                                      "category": "sign_in", "note": "Called in."}, headers=H("u_sup"))
    assert r.status_code == 200, r.text
    case = r.json()["case"]
    bad = client.post(f"/api/admin/support/cases/{case['id']}/notes", json={"body": "<script>x</script>"}, headers=H("u_sup"))
    assert bad.status_code == 422
    assert client.post(f"/api/admin/support/cases/{case['id']}/notes", json={"body": "Reset sent."},
                       headers=H("u_sup")).status_code == 200
    detail = client.get(f"/api/admin/support/cases/{case['id']}", headers=H("u_sup")).json()
    assert [n["body"] for n in detail["notes"]] == ["Called in.", "Reset sent."]
    done = client.post(f"/api/admin/support/cases/{case['id']}/status",
                       json={"status": "resolved", "resolution": "User signed in", "expected_version": 1}, headers=H("u_sup"))
    assert done.status_code == 200 and done.json()["case"]["status"] == "resolved"
    stale = client.post(f"/api/admin/support/cases/{case['id']}/status",
                        json={"status": "open", "expected_version": 1}, headers=H("u_sup"))
    assert stale.status_code == 409
    assert client.get("/api/admin/support/cases", headers=H("u_an")).status_code == 403
    assert [(a["action"], a["result"]) for a in store.audit_rows if a["action"].startswith("support.case")] == [
        ("support.case.open", "requested"),
        ("support.case.open", "succeeded"),
        ("support.case.note", "requested"),
        ("support.case.note", "succeeded"),
        ("support.case.resolved", "requested"),
        ("support.case.resolved", "succeeded"),
        ("support.case.open", "requested"),
        ("support.case.open", "failed"),
    ]


# ======================================================================================== flags
def test_flags_come_from_the_catalogue_and_protected_areas_are_never_flags(world):
    client, *_ = world
    flags = {f["key"]: f for f in client.get("/api/admin/flags", headers=H("u_ops")).json()["flags"]}
    assert set(flags) == set(admin_platform.FLAG_CATALOGUE) and flags["learner_announcements"]["enabled"] is False
    for key in ("xp_multiplier", "content_audio_tts", "fsrs_v7", "disable_bolt", "invented_flag"):
        r = client.put(f"/api/admin/flags/{key}", json={"enabled": True, "reason": "test"}, headers=H("u_owner"))
        assert r.status_code == 404, key
    assert client.put("/api/admin/flags/learner_announcements", json={"enabled": True}, headers=H("u_ops")).status_code == 422
    r = client.put("/api/admin/flags/learner_announcements", json={"enabled": True, "reason": "launch banner",
                                                                  "expected_version": 0}, headers=H("u_ops"))
    assert r.status_code == 200 and r.json()["enabled"] is True and r.json()["version"] == 1
    stale = client.put("/api/admin/flags/learner_announcements", json={"enabled": False, "reason": "undo",
                                                                      "expected_version": 0}, headers=H("u_ops"))
    assert stale.status_code == 409
    assert client.put("/api/admin/flags/learner_announcements", json={"enabled": True, "reason": "x y z"},
                      headers=H("u_pub")).status_code == 403


def test_privileged_flag_needs_super_admin_and_step_up_and_read_only_mode_pauses_changes(world):
    client, repo, store, p = world
    on = {"enabled": True, "reason": "incident 42"}
    r = client.put("/api/admin/flags/admin_readonly_mode", json=on, headers=H("u_ops"))
    assert r.status_code == 403 and r.json()["detail"]["permission"] == "flags.manage_privileged"
    r = client.put("/api/admin/flags/admin_readonly_mode", json=on, headers=H("u_owner"))
    assert r.json()["detail"]["code"] == "step_up_required"
    assert step_up(client, "u_owner").status_code == 200
    assert client.put("/api/admin/flags/admin_readonly_mode", json=on, headers=H("u_owner")).status_code == 200
    blocked = client.post("/api/admin/support/cases", json={"user_id": "u_learner", "subject": "Hello there",
                                                           "category": "other"}, headers=H("u_sup"))
    assert blocked.status_code == 423 and blocked.json()["detail"]["code"] == "admin_readonly_mode"
    assert client.get("/api/admin/users?q=learner", headers=H("u_sup")).status_code == 200        # reads keep working
    off = client.put("/api/admin/flags/admin_readonly_mode", json={"enabled": False, "reason": "resolved"},
                     headers=H("u_owner"))
    assert off.status_code == 200


def test_learner_flag_evaluation_is_server_side_and_stable():
    rows = {"learner_announcements": {"enabled": True, "rollout_percent": 0, "platforms": []}}
    assert admin_platform.learner_flag_on(rows, "learner_announcements", "u1", None) is False
    rows["learner_announcements"]["rollout_percent"] = 100
    assert admin_platform.learner_flag_on(rows, "learner_announcements", "u1", None) is True
    rows["learner_announcements"]["platforms"] = ["ios"]
    assert admin_platform.learner_flag_on(rows, "learner_announcements", "u1", "android") is False
    rows["admin_readonly_mode"] = {"enabled": True}
    assert admin_platform.learner_flag_on(rows, "admin_readonly_mode", "u1", None) is False     # never to learners
    half = {"learner_announcements": {"enabled": True, "rollout_percent": 50, "platforms": []}}
    picks = [admin_platform.learner_flag_on(half, "learner_announcements", f"user_{i}", None) for i in range(400)]
    assert 120 < sum(picks) < 280 and picks == [admin_platform.learner_flag_on(half, "learner_announcements",
                                                                              f"user_{i}", None) for i in range(400)]


# ================================================================================ announcements
def _draft(client, uid="u_ed", **over):
    body = {"title": "New listening drills", "body": "Ten new drills are ready.", "audience": "all", **over}
    return client.post("/api/admin/announcements", json=body, headers=H(uid))


def test_announcement_permissions_are_separated(world):
    client, *_ = world
    assert _draft(client, "u_sup").status_code == 403
    assert _draft(client, "u_an").status_code == 403
    a = _draft(client, "u_ed").json()["announcement"]
    assert a["status"] == "DRAFT"
    pub = {"reason": "release", "expected_version": 1}
    assert client.post(f"/api/admin/announcements/{a['id']}/publish", json=pub, headers=H("u_ed")).status_code == 403
    future = (now() + timedelta(days=2)).isoformat()
    assert client.post(f"/api/admin/announcements/{a['id']}/schedule", json={**pub, "starts_at": future},
                       headers=H("u_ed")).status_code == 403
    r = client.post(f"/api/admin/announcements/{a['id']}/publish", json=pub, headers=H("u_pub"))
    assert r.status_code == 200 and r.json()["announcement"]["published_by"] == "u_pub"


def test_announcement_lifecycle_validation_and_versions(world):
    client, *_ = world
    assert _draft(client, title="<b>Hi</b>").status_code == 422
    assert _draft(client, body="x" * 501).status_code == 422
    a = _draft(client).json()["announcement"]
    e = client.patch(f"/api/admin/announcements/{a['id']}", json={"title": "Fresh drills", "expected_version": 1},
                     headers=H("u_ed"))
    assert e.status_code == 200 and e.json()["announcement"]["version"] == 2
    past = (now() - timedelta(hours=1)).isoformat()
    assert client.post(f"/api/admin/announcements/{a['id']}/schedule",
                       json={"reason": "plan", "expected_version": 2, "starts_at": past}, headers=H("u_pub")).status_code == 422
    future = (now() + timedelta(days=1)).isoformat()
    s = client.post(f"/api/admin/announcements/{a['id']}/schedule",
                    json={"reason": "plan", "expected_version": 2, "starts_at": future}, headers=H("u_pub"))
    assert s.status_code == 200 and s.json()["announcement"]["status"] == "SCHEDULED"
    assert client.patch(f"/api/admin/announcements/{a['id']}", json={"title": "Changed", "expected_version": 3},
                        headers=H("u_ed")).status_code == 409                     # only drafts are editable
    down = client.post(f"/api/admin/announcements/{a['id']}/unpublish",
                       json={"reason": "wrong date", "expected_version": 3, "to": "DRAFT"}, headers=H("u_pub"))
    assert down.status_code == 200 and down.json()["announcement"]["status"] == "DRAFT"
    preview = client.get(f"/api/admin/announcements/{a['id']}", headers=H("u_ed")).json()["preview"]
    assert preview["title"] == "Fresh drills"


def test_learners_see_only_live_matching_announcements_when_the_flag_is_on(world, monkeypatch):
    client, repo, _, p = world
    import server
    monkeypatch.setattr(server, "repo", repo)
    admin_platform._FLAG_CACHE.clear()
    a = _draft(client, audience="pro").json()["announcement"]
    b = _draft(client, title="For everyone").json()["announcement"]
    for x in (a, b):
        r = client.post(f"/api/admin/announcements/{x['id']}/publish", json={"reason": "go live", "expected_version": 1},
                        headers=H("u_pub"))
        assert r.status_code == 200, r.text
    learner = {"user_id": "u_learner", "tier": "free"}
    assert asyncio.run(server.active_announcements(platform=None, user=learner)) == {"announcements": []}   # flag off
    r = client.put("/api/admin/flags/learner_announcements", json={"enabled": True, "reason": "launch"}, headers=H("u_ops"))
    assert r.status_code == 200, r.text
    admin_platform._FLAG_CACHE.clear()
    got = asyncio.run(server.active_announcements(platform=None, user=learner))["announcements"]
    assert [x["title"] for x in got] == ["For everyone"] and set(got[0]) == {"id", "title", "body"}
    cfg = asyncio.run(server.learner_config(platform=None, user=learner))
    assert cfg == {"flags": {"learner_announcements": True}}


# ======================================================================================== games
def test_games_admin_is_read_only_and_keeps_zero_xp(world):
    client, repo, *_ = world
    cat = client.get("/api/admin/games/catalogue", headers=H("u_ed")).json()
    assert cat["xp_policy"]["xp_awarded"] == 0 and cat["editable"] is False
    assert {"guess_the_image", "daily_treasure_hunt"} <= {g["id"] for g in cat["games"]}
    gi = client.get("/api/admin/games/guess-image", headers=H("u_ed")).json()
    assert gi["asset_count"] == 100 and all("licence" in a for a in gi["assets"])
    assert client.get("/api/admin/games/daily-treasure-hunt/preview?date=" + now().date().isoformat(),
                      headers=H("u_ed")).status_code == 403                      # preview reveals answers
    day = now().date().isoformat()
    r = client.get(f"/api/admin/games/daily-treasure-hunt/preview?date={day}", headers=H("u_pub"))
    assert r.status_code == 200, r.text
    assert r.json()["writes"] == "none" and r.json()["answer_key"]
    far = (now() + timedelta(days=90)).date().isoformat()
    assert client.get(f"/api/admin/games/daily-treasure-hunt/preview?date={far}", headers=H("u_pub")).status_code == 422
    health = client.get("/api/admin/games/health", headers=H("u_an")).json()
    assert len(health["games"]) == 9


# ======================================================================================== audit
def test_audit_log_is_limited_to_the_role_domains(world):
    client, repo, store, _ = world
    client.get("/api/admin/users/u_learner/billing-events", headers=H("u_sup"))
    client.post("/api/admin/support/cases", json={"user_id": "u_learner", "subject": "Billing question",
                                                  "category": "billing"}, headers=H("u_sup"))
    all_rows = client.get("/api/admin/audit", headers=H("u_owner")).json()["entries"]
    assert {"billing.viewed", "support.case.open"} <= {r["action"] for r in all_rows}
    sup = client.get("/api/admin/audit", headers=H("u_sup")).json()["entries"]
    assert all(admin_platform._domain_of_admin_action(r["action"]) == "support" for r in sup)
    assert "support.case.open" in {r["action"] for r in sup} and "billing.viewed" not in {r["action"] for r in sup}
    assert client.get("/api/admin/audit?source=billing", headers=H("u_sup")).status_code == 403
    assert client.get("/api/admin/audit", headers=H("u_an")).status_code == 403
    paged = client.get("/api/admin/audit?limit=1&offset=1", headers=H("u_owner")).json()["entries"]
    assert len(paged) == 1


# ======================================================================================== roles
def test_role_map_is_visible_to_super_admin_only_and_read_only(world):
    client, *_ = world
    r = client.get("/api/admin/admins", headers=H("u_owner")).json()
    ops = next(a for a in r["admins"] if a["user_id"] == "u_ops")
    assert r["managed_in"] == "environment" and r["management"]["enabled"] is False
    assert {k: ops[k] for k in ("email", "account_exists", "roles", "environment_roles", "app_roles", "source", "manageable")} == {
        "email": "op***@example.test", "account_exists": True, "roles": ["platform_ops"],
        "environment_roles": ["platform_ops"], "app_roles": [], "source": "environment", "manageable": False}
    assert client.get("/api/admin/admins", headers=H("u_ops")).status_code == 403
    perms = client.get("/api/admin/admins/permissions", headers=H("u_an")).json()
    assert "entitlements.grant" in perms["step_up"] and "analyst" in perms["roles"]


# ======================================================================================== Raman
def test_raman_metrics_are_suppressed_counts_without_text(world, monkeypatch):
    client, *_ = world
    import raman
    monkeypatch.setattr(raman.raman_store, "_feedback", [
        {"rating": "helpful", "comment": "my private words", "user_id": "u_learner"} for _ in range(3)])
    r = client.get("/api/admin/raman/metrics", headers=H("u_an")).json()
    assert r["feedback"] == {"total": "<10", "helpful": "<10", "not_helpful": 0}
    assert "private" not in json.dumps(r) and "u_learner" not in json.dumps(r)
    assert client.get("/api/admin/raman/metrics", headers=H("u_sup")).status_code == 403


# ===================================================================================== invariants
def test_platform_code_never_writes_xp_fsrs_tier_or_reads_raman_text():
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    for name in ("admin_platform.py", "admin_platform_store.py"):
        src = open(os.path.join(here, name), encoding="utf-8").read()
        for forbidden in ("increment_user_xp", "award_xp_idempotent", "record_answer(", "upsert_word_progress",
                          "fsrs_scheduler", "update_user(", 'table("users").update', "raman_messages",
                          "raman_conversations", "get_messages(", "CONTENT_AUDIO_TTS", "admin_grant_entitlement"):
            assert forbidden not in src, (name, forbidden)
