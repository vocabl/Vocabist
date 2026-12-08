"""Phase 7.2 regressions through the real routes (in-memory repository):
- every preference saves and reads back independently, including device-reported legacy
  IANA zone names (Asia/Calcutta, US/Eastern) and three-part zones;
- reminders stay off unless explicitly set (the app no longer sends them);
- /lookup returns only PUBLISHED words from the library, labels where a definition comes
  from, never asks the AI for a pronunciation, and its AI fallback is time-bounded."""
import asyncio
import copy
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import server  # noqa: E402
from test_preferences_api import PrefRepo  # noqa: E402
from test_practice_flow import USER  # noqa: E402

CASES = [
    ("country_code", "DE"), ("country_code", None), ("interface_locale", "fr"), ("explanation_language", "hi"),
    ("english_variant", "australian"), ("time_format", "24h"), ("date_format", "ymd"), ("appearance", "dark"),
    ("week_start", "sunday"), ("learning_goals", ["speaking", "career"]), ("difficulty", "gentle"),
]


class LookupRepo(PrefRepo):
    def __init__(self):
        super().__init__()
        self.by_headword = {}

    async def get_word_by_headword(self, hw):
        return copy.deepcopy(self.by_headword.get(hw))

    async def find_saved_word(self, uid, wid):
        return None


@pytest.fixture
def env(monkeypatch):
    repo = LookupRepo()
    monkeypatch.setattr(server, "repo", repo)
    server.app.dependency_overrides[server.get_current_user] = lambda: dict(USER)
    yield TestClient(server.app), repo
    server.app.dependency_overrides.clear()


@pytest.mark.parametrize("field,value", CASES)
def test_each_preference_saves_alone_and_reads_back(env, field, value):
    c, repo = env
    before = c.get("/api/preferences").json()["preferences"]
    r = c.patch("/api/preferences", json={"preferences": {field: value}})
    assert r.status_code == 200, r.text
    after = c.get("/api/preferences").json()["preferences"]
    assert after[field] == value
    for k, v in before.items():                       # nothing else changed
        if k not in (field, "timezone_updated_at"):
            assert after[k] == v, k


@pytest.mark.parametrize("zone", ["Asia/Kolkata", "Asia/Calcutta", "US/Eastern", "America/Argentina/Buenos_Aires",
                                  "Etc/GMT+5", "UTC"])
def test_device_zone_names_are_accepted(env, zone):
    c, _ = env
    r = c.patch("/api/preferences", json={"preferences": {"timezone_mode": "manual", "timezone": zone}})
    assert r.status_code == 200, (zone, r.text)
    p = c.get("/api/preferences").json()["preferences"]
    assert p["timezone"] == zone and p["timezone_mode"] == "manual" and p["timezone_updated_at"]
    assert c.patch("/api/preferences", json={"preferences": {"timezone_mode": "device"}}).status_code == 200
    assert c.get("/api/preferences").json()["preferences"]["timezone_mode"] == "device"


def test_daily_goal_and_reminders_default_off(env):
    c, repo = env
    assert c.patch("/api/preferences", json={"daily_minutes": 15}).json()["daily_minutes"] == 15
    n = c.get("/api/preferences").json()["preferences"]["notifications"]
    assert not (n["daily_reminder"] or n["review_reminder"] or n["streak_reminder"])
    assert c.patch("/api/preferences", json={"preferences": {"timezone": "Not/AZone"}}).status_code == 422
    assert c.get("/api/preferences").json()["preferences"]["timezone"] != "Not/AZone"   # nothing stored


def test_lookup_only_returns_published_library_words(env, monkeypatch):
    c, repo = env
    async def no_dict(word):
        return None
    monkeypatch.setattr(server, "dictionary_lookup", no_dict)
    repo.by_headword["draftword"] = {"id": "draftword", "headword": "draftword", "simple_definition": "AI draft, unreviewed",
                                     "status": "REVIEW", "provenance": "AI_GENERATED"}
    r = c.get("/api/lookup", params={"word": "draftword"}).json()
    assert r["found"] is False and "unreviewed" not in str(r)          # a draft never reaches a learner
    repo.by_headword["habit"] = {"id": "habit", "headword": "habit", "simple_definition": "something you do often",
                                 "status": "PUBLISHED", "cefr": "B1"}
    r = c.get("/api/lookup", params={"word": "Habit,"}).json()
    assert r["in_bank"] is True and r["source"] == "vocabist" and r["found"] is True


def test_lookup_labels_dictionary_and_ai_sources_and_never_asks_ai_for_ipa(env, monkeypatch):
    c, _ = env
    import httpx
    from types import SimpleNamespace
    from ai.gateway import gateway

    class Dict404:
        def __init__(self, *a, **k): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *a): return False
        async def get(self, url): return SimpleNamespace(status_code=404)
    monkeypatch.setattr(httpx, "AsyncClient", Dict404)
    seen = {}

    async def fake(task, messages, **kw):
        seen["prompt"] = messages[-1]["content"]
        return SimpleNamespace(data={"simple_definition": "a made-up test meaning", "phonetic": "/invented/",
                                     "example": "An example.", "part_of_speech": "noun"})
    monkeypatch.setattr(gateway, "run_json", fake)
    r = c.get("/api/lookup", params={"word": "zorbleq"}).json()
    assert r["source"] == "ai" and r["phonetic"] == "" and "IPA" not in seen["prompt"]


def test_ai_fallback_is_time_bounded(env, monkeypatch):
    from ai.gateway import gateway

    async def slow(*a, **k):
        await asyncio.sleep(30)
    monkeypatch.setattr(gateway, "run_json", slow)
    monkeypatch.setattr(server, "AI_DEFINE_TIMEOUT_S", 0.2)
    t0 = time.monotonic()
    assert asyncio.run(server.ai_define("zorbleq")) is None
    assert time.monotonic() - t0 < 5
