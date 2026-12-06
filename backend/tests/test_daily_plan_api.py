"""Daily plan through the real FastAPI routes, against the in-memory FakeRepo used by
test_practice_flow.py (no network, no real database)."""
import os
import sys
from datetime import date, datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import daily_plan as dp  # noqa: E402
import server  # noqa: E402
from test_practice_flow import USER, FakeRepo  # noqa: E402

TZ = -330  # India


@pytest.fixture
def env(monkeypatch):
    repo = FakeRepo()
    monkeypatch.setattr(server, "repo", repo)
    for cache in (server._RECENT_ATTEMPTS, server._COMPLETED_SESSIONS, server._ATTEMPT_LOCKS, server._COMPLETE_LOCKS):
        cache.clear()
    server.app.dependency_overrides[server.get_current_user] = lambda: dict(USER)
    yield TestClient(server.app), repo
    server.app.dependency_overrides.clear()


def plan(client, tz=TZ):
    r = client.get("/api/plan/today", params={"tz_offset": tz})
    assert r.status_code == 200, r.text
    return r.json()


def start(client, ref, tz=TZ):
    r = client.post("/api/practice/start", params={"source": "plan", "ref": ref, "tz_offset": tz})
    assert r.status_code == 200, r.text
    return r.json()


def answer_all(client, s, correct=True, limit=None):
    for q in s["questions"][:limit]:
        if q["mode"] == "sentence_usage":
            continue
        given = q["answer"] if correct else "definitely-not-the-answer"
        r = client.post("/api/practice/answer", json={
            "word_id": q["word_id"], "mode": q["mode"], "answer": given, "response_time_ms": 3000,
            "session_id": s["session_id"], "attempt_id": q["attempt_key"]})
        assert r.status_code == 200, r.text


def complete(client, s, tz=TZ):
    body = {"session_id": s["session_id"], "source": "plan"}
    if tz is not None:
        body["tz_offset"] = tz
    r = client.post("/api/practice/complete", json=body)
    assert r.status_code == 200, r.text
    return r.json()


def by_id(p):
    return {a["id"]: a for a in p["activities"]}


def stored_plans(repo):
    return [e for e in repo.events if e["event"] == "daily_plan_created"]


def test_new_user_plan_is_created_once_and_stays_the_same(env):
    client, repo = env
    p1 = plan(client)
    assert p1["is_new_student"] and p1["done_items"] == 0 and not p1["completed"]
    acts = by_id(p1)
    assert set(acts) == {"new", "context"} and acts["new"]["total"] == 8
    assert p1["next_activity"] == "new" and p1["estimated_minutes"] >= 1
    p2 = plan(client)
    assert by_id(p2)["new"]["word_ids"] == acts["new"]["word_ids"]
    assert len(stored_plans(repo)) == 1


def test_plan_session_teaches_new_words_and_is_linked_to_the_activity(env):
    client, repo = env
    p = plan(client)
    s = start(client, "new")
    assert [q["word_id"] for q in s["questions"]] == by_id(p)["new"]["word_ids"]
    assert all(q["teach"] for q in s["questions"])
    started = [e["props"] for e in repo.events if e["event"] == "learning_session_started"][-1]
    assert started["source"] == "plan" and started["ref"] == "new"
    assert started["plan_date"] == p["date"] and started["session_id"] == s["session_id"]


def test_finishing_an_activity_advances_the_plan_without_refilling_new_words(env):
    client, repo = env
    p = plan(client)
    s = start(client, "new")
    answer_all(client, s)
    after = plan(client)
    acts = by_id(after)
    assert acts["new"]["completed"] and acts["new"]["done"] == 8
    assert after["next_activity"] == "context" and not after["completed"]
    assert start(client, "new")["questions"] == []            # nothing left in that activity
    assert by_id(plan(client))["new"]["word_ids"] == by_id(p)["new"]["word_ids"]


def test_resume_after_interruption_serves_only_remaining_items(env):
    client, repo = env
    plan(client)
    s = start(client, "new")
    answer_all(client, s, limit=3)                              # app closed after 3 answers
    rest = start(client, "new")
    assert len(rest["questions"]) == 5
    assert not {q["word_id"] for q in rest["questions"]} & {q["word_id"] for q in s["questions"][:3]}


def test_context_activity_uses_its_own_mode_and_completes_the_plan(env):
    client, repo = env
    plan(client)
    answer_all(client, start(client, "new"))
    ctx = start(client, "context")
    assert ctx["questions"] and all(q["word_id"] in by_id(plan(client))["context"]["word_ids"] for q in ctx["questions"])
    answer_all(client, ctx)
    final = plan(client)
    assert final["completed"] and final["next_activity"] is None and final["done_items"] == final["total_items"]


def test_duplicate_answer_submission_does_not_double_count(env):
    client, repo = env
    plan(client)
    s = start(client, "new")
    answer_all(client, s, limit=2)
    answer_all(client, s, limit=2)                              # same attempt ids again
    assert by_id(plan(client))["new"]["done"] == 2


def test_streak_counts_a_real_study_day_in_local_time(env):
    client, repo = env
    plan(client)
    s = start(client, "new")
    answer_all(client, s)
    out = complete(client, s)
    assert out["streak"] == 1 and out["day_counted"] is True
    local_today = dp.local_day(datetime.now(timezone.utc), TZ).isoformat()
    assert repo.profile["last_active_date"] == local_today
    p = plan(client)
    assert p["streak"]["current"] == 1 and p["streak"]["today_counted"]
    assert p["week"]["days"][-1]["qualified"]


def test_too_little_practice_does_not_count_toward_the_streak(env):
    client, repo = env
    repo.profile.update({"streak": 4, "longest_streak": 4,
                         "last_active_date": (dp.local_day(datetime.now(timezone.utc), TZ) - timedelta(days=1)).isoformat()})
    plan(client)
    s = start(client, "new")
    answer_all(client, s, limit=2)                              # 2 words < 5 and < the plan size
    out = complete(client, s)
    assert out["day_counted"] is False and out["streak"] == 4
    assert len(repo.sessions) == 1                              # the session is still recorded


def test_older_app_without_timezone_keeps_previous_streak_behaviour(env):
    client, repo = env
    s = client.post("/api/practice/start", params={"source": "word", "ref": "abate"}).json()
    answer_all(client, s, limit=1)
    out = complete(client, s, tz=None)
    assert out["streak"] == 1 and "day_counted" not in out
    assert repo.profile["last_active_date"] == date.today().isoformat()


def test_due_reviews_come_first_and_failed_answers_are_rescheduled(env):
    client, repo = env
    now = datetime.now(timezone.utc)
    for wid in ("abate", "gather"):
        repo.progress[wid] = {"user_id": "u1", "word_id": wid, "status": "LEARNING", "times_seen": 3,
                              "times_correct": 2, "times_wrong": 1, "consecutive_correct": 1, "mastery_score": 45,
                              "confidence_score": 45, "review_interval": 2, "recent_results": [1, 0, 1],
                              "last_reviewed_at": now - timedelta(days=3), "next_review_at": now - timedelta(days=1),
                              "created_at": now - timedelta(days=10)}
    p = plan(client)
    assert p["next_activity"] == "review" and set(by_id(p)["review"]["word_ids"]) == {"abate", "gather"}
    assert p["reviews_due"] == 2
    s = start(client, "review")
    answer_all(client, s, correct=False)
    for wid in ("abate", "gather"):
        pr = repo.progress[wid]
        assert pr["times_wrong"] == 2 and pr["consecutive_correct"] == 0
        assert pr["next_review_at"] - datetime.now(timezone.utc) <= timedelta(days=1)
    assert by_id(plan(client))["review"]["completed"]            # attempted counts as done for today


def test_unknown_activity_is_rejected(env):
    client, _ = env
    plan(client)
    r = client.post("/api/practice/start", params={"source": "plan", "ref": "bogus", "tz_offset": TZ})
    assert r.status_code == 404


def test_timezone_changes_the_plan_day(env):
    # A clock that is a day ahead starts the next learning day; going back to the earlier
    # clock continues that day instead of reopening the past one (effective_learning_day).
    client, _ = env
    west = plan(client, tz=720)    # UTC-12
    east = plan(client, tz=-840)   # UTC+14
    assert date.fromisoformat(east["date"]) - date.fromisoformat(west["date"]) >= timedelta(days=1)
    assert plan(client, tz=720)["date"] == east["date"]


def test_home_summary_streak_uses_the_local_day(env):
    client, repo = env
    now = datetime.now(timezone.utc)
    local_yesterday = dp.local_day(now, TZ) - timedelta(days=1)
    repo.profile.update({"streak": 3, "longest_streak": 3, "last_active_date": local_yesterday.isoformat()})
    r = client.get("/api/home/summary", params={"tz_offset": TZ})
    assert r.status_code == 200 and r.json()["totals"]["streak"] == 3


# ---------------------------------------------------------------- daily new-word limit everywhere

import asyncio  # noqa: E402

from fastapi import HTTPException  # noqa: E402


def learn_plan_new_words(client):
    plan(client)
    answer_all(client, start(client, "new"))           # 8 new words = the free daily limit


def test_mission_and_learn_new_source_respect_todays_allowance(env):
    client, repo = env
    learn_plan_new_words(client)
    m = client.get("/api/mission", params={"tz_offset": TZ}).json()
    assert m["new_count"] == 0
    s = client.post("/api/practice/start", params={"source": "new", "tz_offset": TZ}).json()
    assert s["questions"] == [] and s["new_limit_reached"] is True
    ov = client.get("/api/practice/overview", params={"tz_offset": TZ}).json()
    assert ov["new_available"] == 0


def test_list_and_word_sources_cannot_start_more_new_words(env):
    client, repo = env
    learn_plan_new_words(client)
    unseen = [w for w in repo.words if w not in repo.progress]
    assert unseen
    s = client.post("/api/practice/start", params={"source": "list", "ref": f"{unseen[0]},abate", "tz_offset": TZ}).json()
    assert {q["word_id"] for q in s["questions"]} <= {"abate"} and s["new_limit_reached"] is True
    w = client.post("/api/practice/start", params={"source": "word", "ref": unseen[0], "tz_offset": TZ}).json()
    assert w["questions"] == [] and w["new_limit_reached"] is True


def test_first_answer_on_an_unseen_word_beyond_the_limit_is_refused(env):
    client, repo = env
    learn_plan_new_words(client)
    unseen = next(w for w in repo.words if w not in repo.progress)
    r = client.post("/api/practice/answer", json={"word_id": unseen, "mode": "multiple_choice", "answer": "x",
                                                  "response_time_ms": 2000, "tz_offset": TZ})
    assert r.status_code == 409
    assert unseen not in repo.progress
    if r.json()["detail"] != server.NEW_WORD_LIMIT_MESSAGE:
        pytest.skip("question for this word could not be rebuilt (also a 409)")


def test_concurrent_first_answers_cannot_exceed_the_limit(env):
    client, repo = env
    orig = repo.get_all_progress

    async def slow_all(uid):
        await asyncio.sleep(0.01)            # widen the race window
        return await orig(uid)

    repo.get_all_progress = slow_all
    words = list(repo.words)[:10]

    async def one(wid):
        body = server.AnswerBody(word_id=wid, mode="multiple_choice", answer="x", response_time_ms=1500, tz_offset=TZ)
        try:
            await server._record_answer("u1", body, repo.words[wid], True, "x", None, None,
                                        server.now_utc(), limit=8, clock=TZ)
            return "ok"
        except HTTPException as e:
            return e.status_code

    async def run():
        return await asyncio.gather(*(one(w) for w in words))

    results = asyncio.run(run())
    assert results.count("ok") == 8 and results.count(409) == 2
    assert len(repo.progress) == 8


def test_pro_accounts_are_not_limited(env):
    client, repo = env
    server.app.dependency_overrides[server.get_current_user] = lambda: {**USER, "tier": "pro"}
    now = datetime.now(timezone.utc)
    started_today = list(repo.words)[:8]
    for wid in started_today:                       # 8 words already started today
        repo.progress[wid] = {"user_id": "u1", "word_id": wid, "status": "SEEN", "times_seen": 1,
                              "created_at": now - timedelta(minutes=5), "next_review_at": now + timedelta(days=1)}
    unseen = [w for w in repo.words if w not in repo.progress]
    s = client.post("/api/practice/start", params={"source": "list", "ref": ",".join(unseen), "tz_offset": TZ}).json()
    assert s["new_limit_reached"] is False
    assert s["questions"] and {q["word_id"] for q in s["questions"]} <= set(unseen)


def test_plan_defers_new_items_after_new_words_were_learned_elsewhere(env):
    client, repo = env
    p = plan(client)
    planned = set(by_id(p)["new"]["word_ids"])
    outside = [w for w in repo.words if w not in planned][:2]
    s = client.post("/api/practice/start", params={"source": "list", "ref": ",".join(outside), "tz_offset": TZ}).json()
    answer_all(client, s)                                    # 2 new words outside the plan
    after = plan(client)
    acts = by_id(after)
    assert acts["new"]["deferred"] == len(outside) and acts["new"]["total"] == 8 - len(outside)
    assert after["new_words_left"] == 8 - len(outside)
    answer_all(client, start(client, "new"))
    final = by_id(plan(client))
    assert final["new"]["completed"] and len(repo.progress) == 8   # never more than the limit


# ---------------------------------------------------------------- integrity


def test_concurrent_first_plan_requests_store_one_plan(env):
    client, repo = env
    orig = repo.get_events_since

    async def slow_events(uid, event, since):
        await asyncio.sleep(0.01)
        return await orig(uid, event, since)

    repo.get_events_since = slow_events

    async def run():
        return await asyncio.gather(*(server.today_plan_state(dict(USER), TZ) for _ in range(5)))

    states = asyncio.run(run())
    assert len(stored_plans(repo)) == 1
    assert len({tuple(a["word_ids"]) for st in states for a in st["plan"]["activities"] if a["id"] == "new"}) == 1


def test_iana_zone_is_used_and_reported(env):
    client, _ = env
    r = client.get("/api/plan/today", params={"tz": "America/New_York", "tz_offset": 300})
    assert r.status_code == 200 and r.json()["timezone"] == "America/New_York"
    bad = client.get("/api/plan/today", params={"tz": "Mars/Olympus", "tz_offset": -330}).json()
    assert bad["timezone"] == "UTC+05:30"
    assert client.get("/api/plan/today").json()["timezone"] == "UTC"


def test_answers_record_response_time_for_later_analysis(env):
    client, repo = env
    plan(client)
    answer_all(client, start(client, "new"), limit=1)
    ev = [e["props"] for e in repo.events if e["event"] == "answer_submitted"][-1]
    assert ev["response_time_ms"] == 3000


def test_completing_the_same_session_twice_counts_once(env):
    client, repo = env
    plan(client)
    s = start(client, "new")
    answer_all(client, s)
    first = complete(client, s)
    second = complete(client, s)
    assert first["streak"] == second["streak"] == 1
    assert second.get("already_completed") is True and len(repo.sessions) == 1


def test_plan_survives_an_app_restart(env):
    client, repo = env
    p1 = plan(client)
    answer_all(client, start(client, "new"), limit=4)
    # "restart": a new client, caches cleared, same stored data
    for cache in (server._RECENT_ATTEMPTS, server._COMPLETED_SESSIONS, server._ATTEMPT_LOCKS):
        cache.clear()
    p2 = plan(TestClient(server.app))
    assert by_id(p2)["new"]["word_ids"] == by_id(p1)["new"]["word_ids"] and by_id(p2)["new"]["done"] == 4
    assert len(stored_plans(repo)) == 1
