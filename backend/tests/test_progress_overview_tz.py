"""/progress/overview uses the same learning day and new-word allowance as /plan/today,
/home/summary, mission and practice.

The real FastAPI routes run against the in-memory FakeRepo from test_practice_flow.py
(no network, no real database). The server clock (`server.now_utc`) is set to fixed
instants so that UTC midnight, local midnight, travel and daylight-saving cases are exact.
Time-zone resolution itself is not mocked: requests send `tz` / `tz_offset` like the app.

Answers are seeded in the shape the answer route records (`answer_submitted` with
`new_word` and the stamped `local_date`); the end-to-end tests at the bottom record them
through /practice/answer instead."""
import copy
import os
import sys
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import daily_plan as dp  # noqa: E402
import server  # noqa: E402
from test_practice_flow import USER, FakeRepo  # noqa: E402

LIMIT = server.ENTITLEMENTS["free"]["daily_new_words"]   # 8


def utc(*a):
    return datetime(*a, tzinfo=timezone.utc)


class ClockRepo(FakeRepo):
    """FakeRepo whose events use the server clock and which can store preferences."""

    async def log_event(self, uid, event, props):
        self.events.append({"event": event, "props": copy.deepcopy(props), "created_at": server.now_utc()})

    async def update_profile(self, uid, updates):
        self.profile.update(copy.deepcopy(updates))


@pytest.fixture
def env(monkeypatch):
    repo = ClockRepo()
    clock = {"now": datetime.now(timezone.utc).replace(microsecond=0)}
    monkeypatch.setattr(server, "repo", repo)
    monkeypatch.setattr(server, "now_utc", lambda: clock["now"])
    for cache in (server._RECENT_ATTEMPTS, server._COMPLETED_SESSIONS, server._ATTEMPT_LOCKS, server._COMPLETE_LOCKS):
        cache.clear()
    server.app.dependency_overrides[server.get_current_user] = lambda: dict(USER)
    yield TestClient(server.app), repo, clock
    server.app.dependency_overrides.clear()


def seed_new_words(repo, n, at, local_date, start=0):
    """n words first answered at `at`, stamped with learning day `local_date`."""
    ids = sorted(repo.words)[start:start + n]
    assert len(ids) == n
    for wid in ids:
        repo.progress[wid] = {"word_id": wid, "status": "LEARNING", "times_seen": 1, "times_correct": 1,
                              "times_wrong": 0, "created_at": at, "last_reviewed_at": at,
                              "next_review_at": at + timedelta(days=30), "recent_results": [1], "mastery_score": 40}
        repo.events.append({"event": "answer_submitted", "created_at": at, "props": {
            "word_id": wid, "correct": True, "new_word": True, "local_date": local_date,
            "session_id": "s_seed", "attempt_id": f"s_seed:{wid}"}})
    return ids


def get(client, path, **params):
    r = client.get(f"/api{path}", params=params)
    assert r.status_code == 200, r.text
    return r.json()


def overview_left(client, **params):
    o = get(client, "/progress/overview", **params)
    assert "new_words_left" in o, o
    return o["new_words_left"]


def left_everywhere(client, **params):
    """Remaining allowance from the progress overview, plan, Home summary, practice overview
    and mission for the same request context; they must all agree."""
    o = get(client, "/progress/overview", **params)
    p = get(client, "/plan/today", **params)
    h = get(client, "/home/summary", **params)
    po = get(client, "/practice/overview", **params)
    m = get(client, "/mission", **params)
    left = o["new_words_left"]
    assert p["new_words_left"] == left and h["new_words_left"] == left, (o["new_words_left"], p["new_words_left"], h["new_words_left"])
    assert h["date"] == p["date"]
    unseen = len([w for w in server.repo.words if w not in server.repo.progress])
    assert po["new_available"] == m["new_count"] == min(left, unseen)
    assert get(client, "/progress/overview", **params)["new_words_left"] == left    # stable on repeat
    return left


# ------------------------------------------------------------------ zones and day boundaries

def test_asia_kolkata_local_midnight_while_utc_date_is_unchanged(env):
    # 19:00Z on Mar 5 is 00:30 on Mar 6 in India: a new learning day there, not in UTC.
    client, repo, clock = env
    clock["now"] = utc(2030, 3, 5, 19, 0)
    seed_new_words(repo, LIMIT, utc(2030, 3, 5, 17, 0), "2030-03-05")      # 22:30 IST, Mar 5
    assert left_everywhere(client, tz="Asia/Kolkata", tz_offset=-330) == LIMIT
    o = get(client, "/progress/overview", tz="Asia/Kolkata", tz_offset=-330)
    assert o["next_step"]["kind"] == "new"


def test_america_new_york_utc_midnight_while_local_day_is_unchanged(env):
    # 00:30Z on Mar 6 is still 19:30 on Mar 5 in New York: the allowance is still used up.
    client, repo, clock = env
    clock["now"] = utc(2030, 3, 6, 0, 30)
    seed_new_words(repo, LIMIT, utc(2030, 3, 5, 22, 0), "2030-03-05")      # 17:00 EST, Mar 5
    assert left_everywhere(client, tz="America/New_York", tz_offset=300) == 0
    o = get(client, "/progress/overview", tz="America/New_York", tz_offset=300)
    assert o["next_step"]["kind"] == "discover"          # no "Learn new words" past the limit


def test_europe_london_partially_used_allowance(env):
    # 23:30Z on Jul 1 is 00:30 BST on Jul 2. Two words were learned on Jul 1, three on Jul 2.
    client, repo, clock = env
    clock["now"] = utc(2030, 7, 1, 23, 30)
    seed_new_words(repo, 2, utc(2030, 7, 1, 22, 30), "2030-07-01")
    seed_new_words(repo, 3, utc(2030, 7, 1, 23, 15), "2030-07-02", start=2)
    assert left_everywhere(client, tz="Europe/London", tz_offset=-60) == LIMIT - 3


def test_america_los_angeles_evening_counts_on_the_local_day(env):
    # 07:30Z on Jan 15 is 23:30 PST on Jan 14; four words were learned that evening.
    client, repo, clock = env
    clock["now"] = utc(2030, 1, 15, 7, 30)
    seed_new_words(repo, 4, utc(2030, 1, 15, 6, 0), "2030-01-14")
    assert left_everywhere(client, tz="America/Los_Angeles", tz_offset=480) == LIMIT - 4


def test_no_new_words_used(env):
    client, _, clock = env
    clock["now"] = utc(2030, 5, 20, 12, 0)
    assert left_everywhere(client, tz="Asia/Kolkata", tz_offset=-330) == LIMIT


# ------------------------------------------------------------------ which clock decides

def test_manual_zone_wins_over_the_device_zone(env):
    # Manual Asia/Tokyo: 16:00Z on Jan 15 is Jan 16 there, but still Jan 15 on the LA device.
    client, repo, clock = env
    repo.profile["preferences"] = {"timezone_mode": "manual", "timezone": "Asia/Tokyo"}
    clock["now"] = utc(2030, 1, 15, 16, 0)
    seed_new_words(repo, 6, utc(2030, 1, 15, 14, 0), "2030-01-15")          # 23:00 JST, Jan 15
    assert left_everywhere(client, tz="America/Los_Angeles", tz_offset=480) == LIMIT
    assert repo.profile["preferences"]["timezone"] == "Asia/Tokyo"            # device zone not stored


def test_last_known_zone_is_used_when_the_request_has_none(env):
    client, repo, clock = env
    clock["now"] = utc(2030, 3, 6, 0, 30)
    seed_new_words(repo, LIMIT, utc(2030, 3, 5, 22, 0), "2030-03-05")
    assert overview_left(client, tz="America/New_York", tz_offset=300) == 0   # remembers the zone
    assert repo.profile["preferences"]["timezone"] == "America/New_York"
    assert left_everywhere(client, tz_offset=0) == 0                          # stored zone beats offset
    assert left_everywhere(client) == 0                                       # older app: nothing sent


def test_offset_fallback_and_invalid_zone(env):
    client, repo, clock = env
    clock["now"] = utc(2030, 3, 6, 0, 30)
    seed_new_words(repo, LIMIT, utc(2030, 3, 5, 22, 0), "2030-03-05")
    assert left_everywhere(client, tz_offset=300) == 0                        # older app: offset only
    assert left_everywhere(client, tz="Mars/Olympus", tz_offset=300) == 0     # invalid zone: offset
    assert "timezone" not in (repo.profile.get("preferences") or {})


def test_no_timezone_information_uses_utc(env):
    # Nothing known: UTC. 00:30Z on Mar 6 is a new UTC day, so the Mar 5 words don't count.
    client, repo, clock = env
    clock["now"] = utc(2030, 3, 6, 0, 30)
    seed_new_words(repo, LIMIT, utc(2030, 3, 5, 22, 0), "2030-03-05")
    assert left_everywhere(client) == LIMIT
    assert get(client, "/plan/today")["timezone"] == "UTC"


# ------------------------------------------------------------------ travel and DST

def test_eastward_travel_starts_the_next_day_once(env):
    client, repo, clock = env
    # Mar 5, 21:00 in London (21:00Z): three words learned on Mar 5.
    clock["now"] = utc(2030, 3, 5, 21, 0)
    seed_new_words(repo, 3, utc(2030, 3, 5, 20, 0), "2030-03-05")
    assert left_everywhere(client, tz="Europe/London", tz_offset=0) == LIMIT - 3
    # 23:00Z: still Mar 5 in London, already Mar 6 (04:30) in India after flying east.
    clock["now"] = utc(2030, 3, 5, 23, 0)
    assert left_everywhere(client, tz="Asia/Kolkata", tz_offset=-330) == LIMIT
    seed_new_words(repo, 1, utc(2030, 3, 5, 23, 0), "2030-03-06", start=3)   # learned in India
    assert left_everywhere(client, tz="Asia/Kolkata", tz_offset=-330) == LIMIT - 1
    # Switching back to London does not reopen Mar 5 or refill Mar 6.
    assert left_everywhere(client, tz="Europe/London", tz_offset=0) == LIMIT - 1
    assert left_everywhere(client, tz="Asia/Kolkata", tz_offset=-330) == LIMIT - 1


def test_westward_travel_does_not_reopen_an_earlier_day(env):
    client, repo, clock = env
    # Mar 6, 09:00 in India (03:30Z): the whole allowance used on Mar 6.
    clock["now"] = utc(2030, 3, 6, 3, 30)
    seed_new_words(repo, LIMIT, utc(2030, 3, 6, 3, 0), "2030-03-06")
    assert left_everywhere(client, tz="Asia/Kolkata", tz_offset=-330) == 0
    # An hour later in New York it is still Mar 5 (23:30 EST): the learning day stays Mar 6.
    clock["now"] = utc(2030, 3, 6, 4, 30)
    assert left_everywhere(client, tz="America/New_York", tz_offset=300) == 0
    assert get(client, "/plan/today", tz="America/New_York", tz_offset=300)["date"] == "2030-03-06"


def test_daylight_saving_transition_uses_the_zone_not_a_stale_offset(env):
    # New York moved to EDT on Mar 10, 2030. 04:30Z on Mar 11 is 00:30 EDT on Mar 11
    # (with the old EST offset it would still look like 23:30 on Mar 10).
    client, repo, clock = env
    clock["now"] = utc(2030, 3, 11, 4, 30)
    seed_new_words(repo, LIMIT, utc(2030, 3, 11, 2, 0), "2030-03-10")       # 22:00 EDT, Mar 10
    assert clock["now"].astimezone(ZoneInfo("America/New_York")).utcoffset() == timedelta(hours=-4)
    assert left_everywhere(client, tz="America/New_York", tz_offset=300) == LIMIT  # stale EST offset ignored


def test_answers_keep_the_learning_day_they_were_stamped_with(env):
    # Stamped Mar 5 although 02:00Z on Mar 5 is Mar 4 in Los Angeles: they count on Mar 5.
    client, repo, clock = env
    clock["now"] = utc(2030, 3, 5, 20, 0)                                      # 12:00 PST, Mar 5
    seed_new_words(repo, 3, utc(2030, 3, 5, 2, 0), "2030-03-05")
    assert left_everywhere(client, tz="America/Los_Angeles", tz_offset=480) == LIMIT - 3


def test_repeated_requests_are_consistent_and_read_only(env):
    client, repo, clock = env
    clock["now"] = utc(2030, 1, 15, 7, 30)
    seed_new_words(repo, 4, utc(2030, 1, 15, 6, 0), "2030-01-14")
    before = len([e for e in repo.events if e["event"] == "answer_submitted"])
    values = {overview_left(client, tz="America/Los_Angeles", tz_offset=480) for _ in range(5)}
    assert values == {LIMIT - 4}
    assert len([e for e in repo.events if e["event"] == "answer_submitted"]) == before
    assert len(repo.progress) == 4


def test_overview_omits_the_allowance_when_the_answer_log_is_unreadable(env, monkeypatch):
    client, repo, _ = env

    async def boom(*a, **k):
        raise RuntimeError("down")
    monkeypatch.setattr(repo, "get_answer_events_since", boom)
    o = get(client, "/progress/overview", tz="Asia/Kolkata", tz_offset=-330)
    assert "new_words_left" not in o and o["activity"] is None


# ------------------------------------------------------------------ end to end through /practice/answer

KOLKATA = {"tz": "Asia/Kolkata", "tz_offset": -330}


def start_word(client, wid):
    r = client.post("/api/practice/start", params={"source": "word", "ref": wid, **KOLKATA})
    assert r.status_code == 200, r.text
    s = r.json()
    q = next(q for q in s["questions"] if q["mode"] != "sentence_usage")
    return {"word_id": q["word_id"], "mode": q["mode"], "answer": q["answer"], "response_time_ms": 3000,
            "session_id": s["session_id"], "attempt_id": q["attempt_key"], **KOLKATA}


def answer(client, body, expect=200):
    r = client.post("/api/practice/answer", json=body)
    assert r.status_code == expect, r.text


def test_cross_endpoint_allowance_after_real_answers(env):
    client, repo, _ = env
    ids = sorted(repo.words)
    late = start_word(client, ids[LIMIT])        # started while allowance remains, answered later
    for wid in ids[:3]:
        body = start_word(client, wid)
        answer(client, body)
        answer(client, body)                     # the same attempt again (retry): counted once
    assert left_everywhere(client, **KOLKATA) == LIMIT - 3
    stamped = [e for e in repo.events if e["event"] == "answer_submitted" and e["props"].get("new_word")]
    assert len(stamped) == 3
    today = dp.local_day(server.now_utc(), ZoneInfo("Asia/Kolkata")).isoformat()
    assert {e["props"]["local_date"] for e in stamped} == {today}

    for wid in ids[3:LIMIT]:
        answer(client, start_word(client, wid))
    assert left_everywhere(client, **KOLKATA) == 0
    answer(client, late, expect=409)             # server-side limit holds for the earlier session
    assert left_everywhere(client, **KOLKATA) == 0                # never negative
    assert ids[LIMIT] not in repo.progress
    s = client.post("/api/practice/start", params={"source": "new", **KOLKATA}).json()
    assert s["questions"] == [] and s["new_limit_reached"] is True
    w = client.post("/api/practice/start", params={"source": "word", "ref": ids[LIMIT], **KOLKATA}).json()
    assert w["questions"] == [] and w["new_limit_reached"] is True
