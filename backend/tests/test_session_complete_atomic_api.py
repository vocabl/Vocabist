"""How /practice/complete uses public.complete_session (migration 014), through the real
FastAPI routes.

The repository emulates the function's decisions in memory (same streak rule, one stored
result per session) so the API's handling of each outcome can be checked without a
database. It is NOT evidence of multi-instance safety; that is
tests/test_pg_session_completion.py, against a real PostgreSQL server.
"""
import copy
import os
import sys
from datetime import date, datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import daily_plan as dp  # noqa: E402
import server  # noqa: E402
from test_answer_atomic_api import KOLKATA, AnswerRepo, post, start_word  # noqa: E402
from test_practice_flow import USER  # noqa: E402


class CompletionRepo(AnswerRepo):
    ATOMIC_COMPLETION = True

    def __init__(self):
        super().__init__()
        self.complete_calls = []
        self.complete_fail = None
        self.complete_force = None

    async def complete_practice_session(self, *a, **k):          # the pre-014 write path
        self.legacy_writes += 1
        await super().complete_practice_session(*a, **k)

    async def complete_session(self, uid, sid, day, counted, answered, correct, dur, source, result):
        self.complete_calls.append({"sid": sid, "day": day, "counted": counted, "answered": answered,
                                    "correct": correct, "result": copy.deepcopy(result)})
        if self.complete_fail:
            raise self.complete_fail
        if self.complete_force:
            return self.complete_force
        for e in self.events:
            if e["event"] == "learning_session_completed" and e["props"].get("session_id") == sid:
                return {"status": "duplicate", "prior": copy.deepcopy(e["props"])}
        streak, longest = int(self.profile.get("streak") or 0), int(self.profile.get("longest_streak") or 0)
        last = dp._as_date(self.profile.get("last_active_date"))
        if counted and (last is None or last < day):
            streak = streak + 1 if last == day - timedelta(days=1) else 1
            last = day
        longest = max(longest, streak)
        self.profile.update({"streak": streak, "longest_streak": longest,
                             "last_active_date": last.isoformat() if last else None})
        res = {**copy.deepcopy(result), "streak": streak, "longest_streak": longest,
               "learning_day": day.isoformat(), "completed_at": server.now_utc().isoformat()}
        self.sessions.append({"answered": answered, "correct": correct, "source": source})
        self._event("learning_session_completed", {"answered": answered, "correct": correct, "source": source,
                                                   "session_id": sid, "result": res})
        return {"status": "completed", "result": copy.deepcopy(res)}


@pytest.fixture
def env(monkeypatch):
    repo = CompletionRepo()
    clock = {"now": datetime.now(timezone.utc).replace(microsecond=0) + timedelta(minutes=2)}
    monkeypatch.setattr(server, "repo", repo)
    monkeypatch.setattr(server, "now_utc", lambda: clock["now"])
    for cache in (server._RECENT_ATTEMPTS, server._COMPLETED_SESSIONS, server._ATTEMPT_LOCKS,
                  server._COMPLETE_LOCKS, server._NEW_WORD_LOCKS, server._PLAN_LOCKS):
        cache.clear()
    server.app.dependency_overrides[server.get_current_user] = lambda: dict(USER)
    yield TestClient(server.app), repo, clock
    server.app.dependency_overrides.clear()


def practise(client, repo, n):
    """One list session with n answered words; returns its id."""
    ids = sorted(repo.words)[:n]
    s = client.post("/api/practice/start", params={"source": "list", "ref": ",".join(ids), **KOLKATA}).json()
    for q in s["questions"]:
        if q["mode"] != "sentence_usage":
            post(client, {"word_id": q["word_id"], "mode": q["mode"], "answer": q["answer"], "response_time_ms": 3000,
                          "session_id": s["session_id"], "attempt_id": q["attempt_key"], **KOLKATA})
    return s["session_id"]


def finish(client, sid, expect=200, **extra):
    r = client.post("/api/practice/complete", json={"session_id": sid, "source": "list", "duration_ms": 1000,
                                                    **KOLKATA, **extra})
    assert r.status_code == expect, r.text
    return r.json()


def test_completion_is_recorded_once_and_retries_get_the_stored_result(env):
    client, repo, clock = env
    sid = practise(client, repo, 6)
    first = finish(client, sid)
    assert first["recorded"] is True and first["streak"] == 1 and first["day_counted"] is True
    assert first["summary"]["answered"] == 6 and first["completed_at"] and "already_completed" not in first
    assert repo.legacy_writes == 0 and len(repo.sessions) == 1
    call = repo.complete_calls[0]
    assert (call["answered"], call["counted"]) == (6, True)
    assert call["day"] == dp.local_day(server.now_utc(), dp.resolve_tz("Asia/Kolkata")[0])
    clock["now"] += timedelta(minutes=5)                             # later, on another instance
    again = finish(client, sid, answered=99, correct=99)             # client counts are never used
    assert again["already_completed"] is True and again["completed_at"] == first["completed_at"]
    assert again["summary"] == first["summary"] and again["streak"] == 1
    assert len(repo.sessions) == 1 and xp_unchanged(repo)


def xp_unchanged(repo):
    return repo.xp == 60                                              # 6 correct answers; completion adds none


def test_two_sessions_on_one_day_count_the_streak_once(env):
    client, repo, _ = env
    a = finish(client, practise(client, repo, 5))
    b = finish(client, practise(client, repo, 3))
    assert a["streak"] == b["streak"] == 1 and len(repo.sessions) == 2


def test_nothing_recorded_is_not_completed_and_never_reaches_the_database(env):
    client, repo, _ = env
    from practice_session import new_session_id
    empty = client.post("/api/practice/start", params={"source": "list", "ref": sorted(repo.words)[0], **KOLKATA}).json()
    for sid in (empty["session_id"], new_session_id()):                # started but unanswered; unknown
        r = finish(client, sid)
        assert r["recorded"] is False and r["summary"]["answered"] == 0
    r = client.post("/api/practice/complete", json={"session_id": "bogus", **KOLKATA}).json()
    assert r["recorded"] is False and r["summary"] is None
    assert repo.complete_calls == [] and repo.sessions == []


def test_database_failure_is_503_without_fallback_and_a_retry_works(env):
    client, repo, _ = env
    sid = practise(client, repo, 3)
    repo.complete_fail = RuntimeError("connection reset")
    r = client.post("/api/practice/complete", json={"session_id": sid, **KOLKATA})
    assert r.status_code == 503 and r.json()["detail"] == server.COMPLETION_NOT_SAVED_MESSAGE
    assert repo.sessions == [] and repo.legacy_writes == 0 and server._COMPLETED_SESSIONS == {}
    repo.complete_fail = None
    assert finish(client, sid)["recorded"] is True and len(repo.sessions) == 1
    repo.complete_force = {"status": "nonsense"}
    assert client.post("/api/practice/complete", json={"session_id": practise(client, repo, 1), **KOLKATA}).status_code == 503


def test_unreadable_answers_or_learning_day_are_503(env, monkeypatch):
    client, repo, _ = env
    sid = practise(client, repo, 3)
    original = repo.get_events_since

    async def plans_down(uid, event, since):
        if event == "daily_plan_created":
            raise RuntimeError("down")
        return await original(uid, event, since)
    monkeypatch.setattr(repo, "get_events_since", plans_down)
    assert client.post("/api/practice/complete", json={"session_id": sid, **KOLKATA}).status_code == 503
    monkeypatch.setattr(repo, "get_events_since", original)

    async def answers_down(*a, **k):
        raise RuntimeError("down")
    monkeypatch.setattr(repo, "get_answer_events_since", answers_down)
    assert client.post("/api/practice/complete", json={"session_id": sid, **KOLKATA}).status_code == 503
    assert repo.complete_calls == []


def test_older_apps_without_a_clock(env):
    client, repo, _ = env
    sid = practise(client, repo, 2)
    r = client.post("/api/practice/complete", json={"session_id": sid, "source": "list"}).json()
    assert r["recorded"] is True and "day_counted" not in r and r["streak"] == 1
    assert repo.complete_calls[-1]["counted"] is True and repo.complete_calls[-1]["day"] == date.today()


def test_session_completed_before_migration_014(env):
    client, repo, _ = env
    sid = practise(client, repo, 3)
    repo.profile.update({"streak": 4, "longest_streak": 6})
    repo._event("learning_session_completed", {"session_id": sid, "answered": 3, "correct": 3})   # no result
    r = finish(client, sid)
    assert r["already_completed"] is True and r["recorded"] is True and (r["streak"], r["longest_streak"]) == (4, 6)
    assert repo.sessions == []


def test_plan_session_completion_does_not_change_the_plan_or_allowance(env):
    client, repo, _ = env
    plan = client.get("/api/plan/today", params=KOLKATA).json()
    act = plan["activities"][0]
    s = client.post("/api/practice/start", params={"source": "plan", "ref": act["id"], **KOLKATA}).json()
    for q in s["questions"]:
        if q["mode"] != "sentence_usage":
            post(client, {"word_id": q["word_id"], "mode": q["mode"], "answer": q["answer"], "response_time_ms": 3000,
                          "session_id": s["session_id"], "attempt_id": q["attempt_key"], **KOLKATA})
    before = client.get("/api/plan/today", params=KOLKATA).json()
    for _ in range(2):
        finish(client, s["session_id"], source="plan")
    after = client.get("/api/plan/today", params=KOLKATA).json()
    assert after["plan_id"] == plan["plan_id"] and after["done_items"] == before["done_items"]
    assert after["new_words_left"] == before["new_words_left"] and len(repo.plan_calls) == 1
    assert len(repo.sessions) == 1
