"""Preferences API and the learning clock through the real routes (in-memory repository)."""
import copy
import os
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import server  # noqa: E402
from test_practice_flow import USER, FakeRepo  # noqa: E402


class PrefRepo(FakeRepo):
    def __init__(self):
        super().__init__()
        self.profile["reason"] = "Career"           # an existing user from the old onboarding
        self.user_updates = []

    async def update_profile(self, uid, updates):
        self.profile.update(copy.deepcopy(updates))

    async def update_user(self, uid, updates):
        self.user_updates.append(dict(updates))

    async def get_session(self, token):
        return None                                  # no session exists for any token


@pytest.fixture
def env(monkeypatch):
    repo = PrefRepo()
    monkeypatch.setattr(server, "repo", repo)
    for cache in (server._RECENT_ATTEMPTS, server._COMPLETED_SESSIONS, server._ATTEMPT_LOCKS, server._COMPLETE_LOCKS):
        cache.clear()
    server.app.dependency_overrides[server.get_current_user] = lambda: dict(USER)
    yield TestClient(server.app), repo
    server.app.dependency_overrides.clear()


def patch(client, **body):
    return client.patch("/api/preferences", json=body)


def test_existing_user_gets_defaults_and_a_light_setup_prompt(env):
    client, _ = env
    r = client.get("/api/preferences").json()
    p = r["preferences"]
    assert p["english_variant"] == "international" and p["interface_locale"] == "en"
    assert p["learning_goals"] == ["career"]                 # from the old onboarding reason
    assert r["needs_regional_setup"] is True and r["daily_minutes"] == 10


def test_update_preferences_without_touching_learning_data(env):
    client, repo = env
    repo.profile.update({"streak": 7, "longest_streak": 9, "last_active_date": "2026-12-05"})
    repo.progress["abate"] = {"user_id": "u1", "word_id": "abate", "status": "LEARNING"}
    before = copy.deepcopy((repo.progress, repo.sessions, repo.profile["streak"]))
    r = patch(client, preferences={"country_code": "gb", "english_variant": "american", "interface_locale": "fr",
                                   "explanation_language": "de", "regional_confirmed": True})
    assert r.status_code == 200, r.text
    p = r.json()["preferences"]
    assert (p["country_code"], p["english_variant"], p["interface_locale"], p["explanation_language"]) == \
        ("GB", "american", "fr", "de")
    assert r.json()["needs_regional_setup"] is False
    assert (repo.progress, repo.sessions, repo.profile["streak"]) == before
    # Changing country later keeps the explicitly chosen English variant.
    p2 = patch(client, preferences={"country_code": "DE"}).json()["preferences"]
    assert p2["english_variant"] == "american" and p2["country_code"] == "DE"


def test_invalid_preferences_are_rejected(env):
    client, repo = env
    for body in ({"preferences": {"english_variant": "indian"}}, {"preferences": {"country_code": "UK"}},
                 {"preferences": {"timezone": "UTC+5"}}, {"preferences": {"api_key": "x"}},
                 {"daily_minutes": 7}, {"other": 1}, {"preferences": {"timezone_mode": "manual"}}):
        assert patch(client, **body).status_code == 422, body
    assert "preferences" not in repo.profile or not repo.profile["preferences"].get("english_variant")


def test_daily_goal_uses_the_existing_profile_column(env):
    client, repo = env
    r = patch(client, daily_minutes=15)
    assert r.status_code == 200 and r.json()["daily_minutes"] == 15
    assert repo.profile["daily_minutes"] == 15 and "daily_minutes" not in (repo.profile.get("preferences") or {})


def test_device_zone_is_remembered_and_used(env):
    client, repo = env
    r = client.get("/api/plan/today", params={"tz": "Europe/Paris", "tz_offset": -60})
    assert r.status_code == 200 and r.json()["timezone"] == "Europe/Paris"
    assert repo.profile["preferences"]["timezone"] == "Europe/Paris"
    # A later request without a zone (older app build) still uses the remembered zone.
    assert client.get("/api/plan/today").json()["timezone"] == "Europe/Paris"


def test_manual_zone_wins_over_the_device(env):
    client, repo = env
    r = patch(client, preferences={"timezone_mode": "manual", "timezone": "Asia/Singapore"})
    assert r.status_code == 200 and r.json()["preferences"]["timezone_updated_at"]
    out = client.get("/api/plan/today", params={"tz": "America/Los_Angeles", "tz_offset": 480}).json()
    assert out["timezone"] == "Asia/Singapore"
    assert repo.profile["preferences"]["timezone"] == "Asia/Singapore"       # the device zone did not overwrite it
    back = patch(client, preferences={"timezone_mode": "device"}).json()["preferences"]
    assert back["timezone_mode"] == "device"


def test_onboarding_stores_preferences_and_completes(env):
    client, repo = env
    r = client.post("/api/onboarding", json={
        "reason": "Career", "level": "B1", "daily_minutes": 10,
        "preferences": {"country_code": "NL", "interface_locale": "nl", "english_variant": "british",
                        "learning_goals": ["career", "speaking"], "notifications": {"daily_reminder": True}},
    })
    assert r.status_code == 200, r.text
    p = repo.profile["preferences"]
    assert p["country_code"] == "NL" and p["english_variant"] == "british" and p["regional_confirmed"] is True
    assert p["onboarding_version"] == 2 and {"onboarded": True} in repo.user_updates
    bad = client.post("/api/onboarding", json={"reason": "x", "level": "B1", "daily_minutes": 10,
                                               "preferences": {"english_variant": "martian"}})
    assert bad.status_code == 422


def test_older_onboarding_without_preferences_still_works(env):
    client, repo = env
    r = client.post("/api/onboarding", json={"reason": "Career", "level": "B1", "daily_minutes": 15})
    assert r.status_code == 200 and {"onboarded": True} in repo.user_updates


def test_answers_are_stamped_with_the_learners_local_date(env):
    client, repo = env
    s = client.post("/api/practice/start", params={"source": "word", "ref": "abate", "tz": "Asia/Kolkata"}).json()
    q = s["questions"][0]
    r = client.post("/api/practice/answer", json={"word_id": q["word_id"], "mode": q["mode"], "answer": q["answer"],
                                                  "response_time_ms": 2000, "session_id": s["session_id"],
                                                  "attempt_id": q["attempt_key"], "tz": "Asia/Kolkata"})
    assert r.status_code == 200, r.text
    ev = [e["props"] for e in repo.events if e["event"] == "answer_submitted"][-1]
    from zoneinfo import ZoneInfo
    assert ev["tz"] == "Asia/Kolkata"
    assert ev["local_date"] == datetime.now(timezone.utc).astimezone(ZoneInfo("Asia/Kolkata")).date().isoformat()


# ---------------------------------------------------------------- independence of choices

COMBINATIONS = [
    # The acceptance scenario, then the other required combinations.
    {"country_code": "DE", "interface_locale": "en", "explanation_language": "de", "learning_language": "en",
     "english_variant": "american", "timezone_mode": "manual", "timezone": "Europe/Berlin"},
    {"country_code": "US", "english_variant": "british"},
    {"country_code": "GB", "english_variant": "american"},
    {"country_code": "IN", "english_variant": "international"},
    {"country_code": "CA", "interface_locale": "de"},
    {"country_code": "AU", "interface_locale": "en", "explanation_language": "fr"},
]


@pytest.mark.parametrize("combo", COMBINATIONS)
def test_any_combination_is_kept_exactly(env, combo):
    client, repo = env
    r = patch(client, preferences=combo)
    assert r.status_code == 200, r.text
    got = client.get("/api/preferences").json()["preferences"]
    for k, v in combo.items():
        assert got[k] == v, (k, got[k], v)


def test_changing_one_choice_never_changes_another(env):
    client, _ = env
    base = COMBINATIONS[0]
    assert patch(client, preferences=base).status_code == 200
    for change in ({"country_code": "FR"}, {"interface_locale": "es"}, {"explanation_language": "ja"},
                   {"english_variant": "canadian"}, {"timezone": "Asia/Tokyo"}):
        assert patch(client, preferences=change).status_code == 200
        got = client.get("/api/preferences").json()["preferences"]
        expected = {**base, **change}
        for k in base:
            assert got[k] == expected[k], (change, k, got[k])
        base = expected


def test_country_is_optional_and_can_be_cleared(env):
    client, _ = env
    assert patch(client, preferences={"country_code": "SE"}).json()["preferences"]["country_code"] == "SE"
    assert patch(client, preferences={"country_code": None}).json()["preferences"]["country_code"] is None


# ---------------------------------------------------------------- API safety


def test_preferences_require_a_session(monkeypatch):
    monkeypatch.setattr(server, "repo", PrefRepo())
    server.app.dependency_overrides.clear()
    c = TestClient(server.app)
    assert c.get("/api/preferences").status_code == 401
    assert c.patch("/api/preferences", json={"preferences": {"english_variant": "british"}}).status_code == 401
    assert c.get("/api/preferences", headers={"Authorization": "Bearer not-a-session"}).status_code == 401


def test_database_failure_is_reported_and_changes_nothing(env):
    client, repo = env
    before = copy.deepcopy(repo.profile)

    async def boom(uid, updates):
        raise RuntimeError("db down")

    repo.update_profile = boom
    r = patch(client, preferences={"english_variant": "british"})
    assert r.status_code == 503 and "Nothing was changed" in r.json()["detail"]
    assert repo.profile == before


def test_preferences_survive_logout_and_login(env):
    client, repo = env
    patch(client, preferences={"english_variant": "australian", "country_code": "NZ"})
    fresh = TestClient(server.app)                 # new device / new login, same account
    p = fresh.get("/api/preferences").json()["preferences"]
    assert (p["english_variant"], p["country_code"]) == ("australian", "NZ")


def test_profiles_from_before_migration_011_still_work(env):
    client, repo = env
    repo.profile.pop("preferences", None)          # column missing in an old document
    assert client.get("/api/preferences").status_code == 200
    repo.profile["preferences"] = None             # or NULL
    assert client.get("/api/preferences").json()["preferences"]["english_variant"] == "international"
    repo.profile["preferences"] = {"english_variant": "removed-option"}
    assert client.get("/api/preferences").json()["preferences"]["english_variant"] == "international"


# ---------------------------------------------------------------- travel through the real routes

# UTC-11 and UTC+14 are 25 hours apart: their dates always differ, whatever time CI runs.
WEST, EAST = "Pacific/Pago_Pago", "Pacific/Kiritimati"


def plan_in(client, zone):
    r = client.get("/api/plan/today", params={"tz": zone})
    assert r.status_code == 200, r.text
    return r.json()


def learn_new(client, zone, limit=None):
    s = client.post("/api/practice/start", params={"source": "plan", "ref": "new", "tz": zone}).json()
    for q in s["questions"][:limit]:
        r = client.post("/api/practice/answer", json={
            "word_id": q["word_id"], "mode": q["mode"], "answer": q["answer"], "response_time_ms": 2000,
            "session_id": s["session_id"], "attempt_id": q["attempt_key"], "tz": zone})
        assert r.status_code == 200, r.text
    return s


def test_travel_east_then_back_west_never_reopens_a_day_or_re_earns_allowance(env):
    client, repo = env
    p1 = plan_in(client, WEST)
    learn_new(client, WEST, limit=3)
    assert plan_in(client, WEST)["new_words_left"] == 5
    # East across the date line: the next learning day, its own plan and allowance.
    p2 = plan_in(client, EAST)
    assert p2["date"] > p1["date"] and p2["new_words_left"] == 8
    learn_new(client, EAST, limit=2)
    # Back west: the date on the clock is earlier, but the learning day does not go back.
    p3 = plan_in(client, WEST)
    assert p3["date"] == p2["date"] and p3["new_words_left"] == 6
    m = client.get("/api/mission", params={"tz": WEST}).json()
    assert m["new_count"] <= 6
    plans = [e for e in repo.events if e["event"] == "daily_plan_created"]
    assert sorted(e["props"]["plan_date"] for e in plans) == sorted({p1["date"], p2["date"]})   # no duplicates
    # Earlier answers kept the day they were given.
    days = [e["props"]["local_date"] for e in repo.events if e["event"] == "answer_submitted"]
    assert days == [p1["date"]] * 3 + [p2["date"]] * 2


def test_allowance_limit_holds_across_endpoints_after_travel(env):
    client, repo = env
    plan_in(client, EAST)
    learn_new(client, EAST)                                   # all 8 for this learning day
    for zone in (WEST, EAST, "Europe/London"):
        assert plan_in(client, zone)["new_words_left"] == 0
        s = client.post("/api/practice/start", params={"source": "new", "tz": zone}).json()
        assert s["questions"] == []
    unseen = next(w for w in repo.words if w not in repo.progress)
    r = client.post("/api/practice/answer", json={"word_id": unseen, "mode": "multiple_choice", "answer": "x",
                                                  "response_time_ms": 2000, "tz": WEST})
    assert r.status_code == 409 and unseen not in repo.progress


def test_first_answers_are_marked_as_new_words(env):
    client, repo = env
    plan_in(client, "Europe/Berlin")
    learn_new(client, "Europe/Berlin", limit=1)
    ev = [e["props"] for e in repo.events if e["event"] == "answer_submitted"]
    assert ev[0]["new_word"] is True and ev[0]["tz"] == "Europe/Berlin"
