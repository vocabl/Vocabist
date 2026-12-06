"""How the API uses an atomic new-word repository (repo.ATOMIC_NEW_WORDS, migration 012),
through the real FastAPI routes.

The repository here emulates public.start_new_word's decisions in memory so the API's
handling of each result (started / limit / exists / duplicate / database error) can be
checked without a database. It is NOT evidence of multi-instance safety: that is
tests/test_pg_new_word_allowance.py, against a real PostgreSQL server.
"""
import copy
import os
import sys
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import daily_plan as dp  # noqa: E402
import server  # noqa: E402
from test_practice_flow import USER  # noqa: E402
from test_progress_overview_tz import LIMIT, ClockRepo, left_everywhere  # noqa: E402

KOLKATA = {"tz": "Asia/Kolkata", "tz_offset": -330}


class AtomicRepo(ClockRepo):
    ATOMIC_NEW_WORDS = True

    def __init__(self):
        super().__init__()
        self.calls = []
        self.fail = None
        self.force = None
        self.upserts = 0

    async def upsert_word_progress(self, uid, wid, doc):
        self.upserts += 1
        await super().upsert_word_progress(uid, wid, doc)

    async def start_new_word(self, uid, wid, day, limit, doc, props, aid):
        self.calls.append({"word_id": wid, "day": day, "limit": limit, "attempt_id": aid, "props": props})
        if self.fail:
            raise self.fail
        if self.force:
            return self.force
        if aid:
            for e in self.events:
                if e["event"] == "answer_submitted" and e["props"].get("attempt_id") == aid:
                    return {"status": "duplicate", "prior": copy.deepcopy(e["props"])}
        if wid in self.progress:
            return {"status": "exists"}
        used_days = [date.fromisoformat(p["first_learning_day"]) for p in self.progress.values()
                     if p.get("first_learning_day")]
        latest = max((d for d in used_days if d <= day + timedelta(days=2)), default=day)
        v = max(day, latest)
        used = sum(1 for d in used_days if d == v)
        if limit is not None and used >= limit:
            return {"status": "limit", "learning_day": v.isoformat(), "used": used}
        self.progress[wid] = {**copy.deepcopy(doc), "first_learning_day": v.isoformat()}
        self.events.append({"event": "answer_submitted", "created_at": server.now_utc(), "props": {
            **copy.deepcopy(props), "word_id": wid, "new_word": True, "local_date": v.isoformat(), "attempt_id": aid}})
        return {"status": "started", "learning_day": v.isoformat(), "used": used + 1}


@pytest.fixture
def env(monkeypatch):
    repo = AtomicRepo()
    clock = {"now": datetime.now(timezone.utc).replace(microsecond=0)}
    monkeypatch.setattr(server, "repo", repo)
    monkeypatch.setattr(server, "now_utc", lambda: clock["now"])
    for cache in (server._RECENT_ATTEMPTS, server._COMPLETED_SESSIONS, server._ATTEMPT_LOCKS,
                  server._COMPLETE_LOCKS, server._NEW_WORD_LOCKS):
        cache.clear()
    server.app.dependency_overrides[server.get_current_user] = lambda: dict(USER)
    yield TestClient(server.app), repo, clock
    server.app.dependency_overrides.clear()


def start_word(client, wid, source="word"):
    r = client.post("/api/practice/start", params={"source": source, "ref": wid, **KOLKATA})
    assert r.status_code == 200, r.text
    s = r.json()
    q = next(q for q in s["questions"] if q["mode"] != "sentence_usage")
    return s, {"word_id": q["word_id"], "mode": q["mode"], "answer": q["answer"], "response_time_ms": 3000,
               "session_id": s["session_id"], "attempt_id": q["attempt_key"], **KOLKATA}


def answer(client, body, expect=200):
    r = client.post("/api/practice/answer", json=body)
    assert r.status_code == expect, r.text
    return r.json()


def test_first_answers_go_through_the_database_decision(env):
    client, repo, _ = env
    ids = sorted(repo.words)
    for wid in ids[:3]:
        answer(client, start_word(client, wid)[1])
    assert [c["word_id"] for c in repo.calls] == ids[:3] and repo.upserts == 0
    today = dp.local_day(server.now_utc(), ZoneInfo("Asia/Kolkata"))
    assert all(c["day"] == today and c["limit"] == LIMIT for c in repo.calls)
    assert all(c["props"]["tz"] == "Asia/Kolkata" and c["props"]["new_word"] is True for c in repo.calls)
    assert {p["first_learning_day"] for p in repo.progress.values()} == {today.isoformat()}
    # A second answer on a started word is an ordinary answer (no allowance decision).
    s, body = start_word(client, ids[0])
    answer(client, body)
    assert len(repo.calls) == 3 and repo.upserts == 1
    assert repo.progress[ids[0]]["first_learning_day"] == today.isoformat()      # never rewritten


def test_home_progress_plan_mission_practice_agree_after_real_answers(env):
    client, repo, _ = env
    ids = sorted(repo.words)
    sessions = []
    for wid in ids[:3]:
        s, body = start_word(client, wid)
        answer(client, body)
        answer(client, body)                                       # retry: answered from the record
        sessions.append(s)
    assert left_everywhere(client, **KOLKATA) == LIMIT - 3
    h = client.get("/api/home/summary", params=KOLKATA).json()
    o = client.get("/api/progress/overview", params=KOLKATA).json()
    assert h["today"]["new_words"] == 3 == LIMIT - h["new_words_left"]
    assert o["activity"]["days"][-1]["new_words"] == 3 and o["activity"]["days"][-1]["date"] == h["date"]
    r = client.post("/api/practice/complete", json={"session_id": sessions[0]["session_id"], "source": "word", **KOLKATA})
    assert r.status_code == 200, r.text
    assert left_everywhere(client, **KOLKATA) == LIMIT - 3                   # completion changes nothing

    for wid in ids[3:LIMIT]:
        answer(client, start_word(client, wid)[1])
    assert left_everywhere(client, **KOLKATA) == 0
    b = client.post("/api/practice/build", json={"word_ids": [ids[LIMIT]], **KOLKATA}).json()
    assert b["questions"] == [] and b["new_limit_reached"] is True
    w = client.post("/api/practice/start", params={"source": "word", "ref": ids[LIMIT], **KOLKATA}).json()
    assert w["questions"] == [] and w["new_limit_reached"] is True
    assert client.get("/api/home/summary", params=KOLKATA).json()["today"]["new_words"] == LIMIT


def test_limit_from_the_database_is_a_409_and_nothing_is_written(env):
    client, repo, _ = env
    _, body = start_word(client, sorted(repo.words)[0])
    repo.force = {"status": "limit", "learning_day": "2030-01-01", "used": LIMIT}
    r = client.post("/api/practice/answer", json=body)
    assert r.status_code == 409 and r.json()["detail"] == server.NEW_WORD_LIMIT_MESSAGE
    assert repo.progress == {} and repo.upserts == 0
    assert not [e for e in repo.events if e["event"] == "answer_submitted"]


@pytest.mark.parametrize("failure", [RuntimeError("connection reset"), TimeoutError()])
def test_database_failure_refuses_the_answer_without_an_in_memory_fallback(env, failure):
    client, repo, _ = env
    _, body = start_word(client, sorted(repo.words)[0])
    repo.fail = failure
    r = client.post("/api/practice/answer", json=body)
    assert r.status_code == 503 and r.json()["detail"] == server.ANSWER_NOT_SAVED_MESSAGE
    assert repo.progress == {} and repo.upserts == 0 and server._NEW_WORD_LOCKS == {}
    assert server._RECENT_ATTEMPTS == {}
    repo.fail = None                                                  # retrying the same attempt works
    assert answer(client, body)["duplicate"] is False and len(repo.progress) == 1


def test_unexpected_database_result_is_refused(env):
    client, repo, _ = env
    _, body = start_word(client, sorted(repo.words)[0])
    repo.force = {"status": "something-else"}
    assert client.post("/api/practice/answer", json=body).status_code == 503
    assert repo.progress == {}


def test_duplicate_from_the_database_returns_the_recorded_answer(env):
    # Another instance recorded this attempt first: no second XP, nothing re-applied.
    client, repo, _ = env
    wid = sorted(repo.words)[0]
    _, body = start_word(client, wid)
    body["session_id"] = None                     # skip the API's own event lookup: the database decides
    first = answer(client, body)
    server._RECENT_ATTEMPTS.clear()                                   # as on another instance
    xp = repo.xp
    repo.progress.pop(wid)                                            # force the new-word path again
    again = answer(client, body)
    assert again["duplicate"] is True and again["xp_gain"] == 0 and again["correct"] == first["correct"]
    assert repo.xp == xp and len([e for e in repo.events if e["event"] == "answer_submitted"]) == 1


def test_word_started_meanwhile_is_recorded_as_an_ordinary_answer(env):
    client, repo, _ = env
    wid = sorted(repo.words)[0]
    _, body = start_word(client, wid)
    now = server.now_utc()
    original = repo.get_word_progress

    async def stale_then_real(uid, w):                               # first read misses the row
        repo.get_word_progress = original
        repo.progress[w] = {"word_id": w, "status": "LEARNING", "times_seen": 1, "times_correct": 1, "times_wrong": 0,
                            "mastery_score": 20, "confidence_score": 20, "difficulty": 0.3, "created_at": now,
                            "first_learning_day": "2030-01-01", "recent_results": [1]}
        return None
    repo.get_word_progress = stale_then_real
    r = answer(client, body)
    assert r["duplicate"] is False and repo.upserts == 1
    assert repo.progress[wid]["first_learning_day"] == "2030-01-01" and repo.progress[wid]["times_seen"] == 2


def test_unlimited_plans_pass_no_limit(env, monkeypatch):
    client, repo, _ = env
    server.app.dependency_overrides[server.get_current_user] = lambda: {**USER, "tier": "pro"}
    answer(client, start_word(client, sorted(repo.words)[0])[1])
    assert repo.calls[-1]["limit"] is None


def test_supabase_rpc_arguments_match_the_sql_function():
    from db.supabase_repo import start_new_word_params
    now = datetime(2030, 3, 6, 3, 0, tzinfo=timezone.utc)
    p = start_new_word_params("u1", "abate", date(2030, 3, 6), 8,
                              {"id": 5, "user_id": "u1", "word_id": "abate", "created_at": now, "recent_results": [1]},
                              {"tz": "Asia/Kolkata", "local_date": "2030-03-06"}, "s1:0")
    assert set(p) == {"p_user_id", "p_word_id", "p_learning_day", "p_daily_limit", "p_progress",
                      "p_answer_props", "p_attempt_id"}
    assert p["p_learning_day"] == "2030-03-06" and p["p_daily_limit"] == 8 and p["p_attempt_id"] == "s1:0"
    assert "id" not in p["p_progress"] and p["p_progress"]["created_at"] == now.isoformat()
    assert start_new_word_params("u1", "w", date(2030, 3, 6), None, {}, {}, "")["p_daily_limit"] is None
    sql = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                            "migrations", "012_atomic_new_word_allowance.sql")).read()
    for name in p:
        assert name in sql
