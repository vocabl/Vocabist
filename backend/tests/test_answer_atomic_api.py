"""How the API uses public.record_answer and public.get_or_create_daily_plan (migration
013), through the real FastAPI routes.

The repository emulates the two functions' decisions in memory so each result
(recorded / duplicate / stale / limit / error; created / existing) can be checked
without a database. It is NOT evidence of multi-instance safety; that is
tests/test_pg_answers_and_plans.py, against a real PostgreSQL server.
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
from test_practice_flow import USER  # noqa: E402
from test_progress_overview_tz import LIMIT, ClockRepo, left_everywhere  # noqa: E402

KOLKATA = {"tz": "Asia/Kolkata", "tz_offset": -330}


class AnswerRepo(ClockRepo):
    ATOMIC_NEW_WORDS = True
    ATOMIC_ANSWERS = True
    ATOMIC_PLANS = True

    def __init__(self):
        super().__init__()
        self.calls, self.plan_calls = [], []
        self.fail = self.plan_fail = None
        self.force = []                      # results to return first, one per call
        self.legacy_writes = 0
        self.next_id = 1

    # The pre-013 write paths must not be used.
    async def upsert_word_progress(self, uid, wid, doc):
        self.legacy_writes += 1
        await super().upsert_word_progress(uid, wid, doc)

    async def increment_user_xp(self, uid, n):
        self.legacy_writes += 1
        await super().increment_user_xp(uid, n)

    async def start_new_word(self, *a, **k):
        self.legacy_writes += 1
        raise AssertionError("start_new_word must not be used with record_answer")

    def _event(self, event, props):
        self.events.append({"id": self.next_id, "event": event, "props": copy.deepcopy(props),
                            "created_at": server.now_utc()})
        self.next_id += 1
        return self.next_id - 1

    async def record_answer(self, uid, wid, aid, day, limit, expected, doc, props, xp, mastered):
        self.calls.append({"word_id": wid, "attempt_id": aid, "expected": expected, "xp": xp, "limit": limit})
        if self.fail:
            raise self.fail
        if self.force:
            return self.force.pop(0)
        if aid:
            for e in self.events:
                if e["event"] == "answer_submitted" and e["props"].get("attempt_id") == aid:
                    return {"status": "duplicate", "prior": copy.deepcopy(e["props"])}
        cur = self.progress.get(wid)
        new = cur is None
        v = day
        if cur is not None:
            if expected is None or int(cur.get("times_seen") or 0) != expected:
                return {"status": "stale", "times_seen": cur.get("times_seen")}
            self.progress[wid] = {**cur, **{k: v_ for k, v_ in doc.items() if k not in ("created_at", "first_learning_day")}}
        else:
            if expected is not None:
                return {"status": "stale", "times_seen": None}
            used = [date.fromisoformat(p["first_learning_day"]) for p in self.progress.values()
                    if p.get("first_learning_day")]
            v = max(day, max((d for d in used if d <= day + timedelta(days=2)), default=day))
            if limit is not None and sum(1 for d in used if d == v) >= limit:
                return {"status": "limit", "learning_day": v.isoformat()}
            self.progress[wid] = {**copy.deepcopy(doc), "first_learning_day": v.isoformat()}
        eid = self._event("answer_submitted", {**props, "word_id": wid, "attempt_id": aid, "new_word": new,
                                               "local_date": v.isoformat(), "xp_gain": xp})
        self.xp += xp
        if mastered:
            self._event("word_mastered", {"word_id": wid})
        return {"status": "recorded", "answer_id": eid, "new_word": new, "xp_gain": xp}

    async def get_or_create_daily_plan(self, uid, day, plan):
        self.plan_calls.append(day)
        if self.plan_fail:
            raise self.plan_fail
        for e in self.events:
            if e["event"] == "daily_plan_created" and e["props"]["plan_date"] == day.isoformat():
                return {"status": "existing", "plan_id": e["id"], "plan": copy.deepcopy(e["props"]["plan"])}
        eid = self._event("daily_plan_created", {"plan_date": day.isoformat(), "plan": plan})
        return {"status": "created", "plan_id": eid, "plan": copy.deepcopy(plan)}


@pytest.fixture
def env(monkeypatch):
    repo = AnswerRepo()
    # Two minutes ahead: session ids carry the real start time, and completion reads the
    # answers recorded after it.
    clock = {"now": datetime.now(timezone.utc).replace(microsecond=0) + timedelta(minutes=2)}
    monkeypatch.setattr(server, "repo", repo)
    monkeypatch.setattr(server, "now_utc", lambda: clock["now"])
    for cache in (server._RECENT_ATTEMPTS, server._COMPLETED_SESSIONS, server._ATTEMPT_LOCKS,
                  server._COMPLETE_LOCKS, server._NEW_WORD_LOCKS, server._PLAN_LOCKS):
        cache.clear()
    server.app.dependency_overrides[server.get_current_user] = lambda: dict(USER)
    yield TestClient(server.app), repo, clock
    server.app.dependency_overrides.clear()


def start_word(client, wid):
    s = client.post("/api/practice/start", params={"source": "word", "ref": wid, **KOLKATA}).json()
    q = next(q for q in s["questions"] if q["mode"] != "sentence_usage")
    return s, {"word_id": q["word_id"], "mode": q["mode"], "answer": q["answer"], "response_time_ms": 3000,
               "session_id": s["session_id"], "attempt_id": q["attempt_key"], **KOLKATA}


def post(client, body, expect=200):
    r = client.post("/api/practice/answer", json=body)
    assert r.status_code == expect, r.text
    return r.json()


def answers(repo):
    return [e for e in repo.events if e["event"] == "answer_submitted"]


# ============================================================================ answers

def test_correct_and_incorrect_answers_record_xp_with_the_answer(env):
    client, repo, _ = env
    wid = sorted(repo.words)[0]
    r1 = post(client, start_word(client, wid)[1])
    _, body = start_word(client, wid)
    r2 = post(client, {**body, "answer": "definitely-not-the-answer"})
    assert (r1["correct"], r1["xp_gain"], r1["xp_awarded"]) == (True, 10, 10)
    assert (r2["correct"], r2["xp_gain"], r2["xp_awarded"]) == (False, 2, 2)
    assert repo.xp == 12 and [e["props"]["xp_gain"] for e in answers(repo)] == [10, 2]
    assert [c["expected"] for c in repo.calls] == [None, 1]               # optimistic check on times_seen
    assert repo.legacy_writes == 0 and repo.progress[wid]["times_seen"] == 2


def test_retry_on_another_instance_returns_the_original_result(env):
    client, repo, _ = env
    _, body = start_word(client, sorted(repo.words)[0])
    first = post(client, {**body, "answer": "definitely-not-the-answer"})
    server._RECENT_ATTEMPTS.clear()                                     # another instance / a restart
    again = post(client, body)                                          # even with a different answer
    assert again["duplicate"] is True and again["correct"] is False and again["correct"] == first["correct"]
    assert again["xp_gain"] == 0 and again["xp_awarded"] == 2
    assert repo.xp == 2 and len(answers(repo)) == 1 and repo.progress[body["word_id"]]["times_seen"] == 1


def test_same_process_retry_is_answered_from_the_cache_without_a_second_write(env):
    client, repo, _ = env
    _, body = start_word(client, sorted(repo.words)[0])
    post(client, body)
    again = post(client, body)
    assert again["duplicate"] is True and again["xp_awarded"] == 10 and len(repo.calls) == 1 and repo.xp == 10


def test_stale_progress_is_reread_and_recomputed(env):
    client, repo, _ = env
    wid = sorted(repo.words)[0]
    post(client, start_word(client, wid)[1])
    _, body = start_word(client, wid)
    repo.force = [{"status": "stale", "times_seen": 2}]               # another answer landed first
    r = post(client, body)
    assert r["duplicate"] is False and len(repo.calls) == 3 and repo.calls[-1]["expected"] == 1
    repo.force = [{"status": "stale"}] * server.ANSWER_ATTEMPTS
    _, body = start_word(client, wid)
    r = client.post("/api/practice/answer", json=body)
    assert r.status_code == 503 and r.json()["detail"] == server.ANSWER_NOT_SAVED_MESSAGE


def test_limit_is_409_and_database_errors_are_503_without_fallback(env):
    client, repo, _ = env
    _, body = start_word(client, sorted(repo.words)[0])
    repo.force = [{"status": "limit"}]
    assert client.post("/api/practice/answer", json=body).status_code == 409
    for failure in (RuntimeError("connection reset"), TimeoutError()):
        repo.fail = failure
        r = client.post("/api/practice/answer", json=body)
        assert r.status_code == 503 and r.json()["detail"] == server.ANSWER_NOT_SAVED_MESSAGE
    assert repo.progress == {} and answers(repo) == [] and repo.xp == 0 and repo.legacy_writes == 0
    assert server._RECENT_ATTEMPTS == {}
    repo.fail = None
    assert post(client, body)["duplicate"] is False and repo.xp == 10    # the retry is recorded once
    repo.force = [{"status": "nonsense"}]
    _, b2 = start_word(client, sorted(repo.words)[1])
    assert client.post("/api/practice/answer", json=b2).status_code == 503


def test_older_apps_without_attempt_ids_still_work(env):
    client, repo, _ = env
    _, body = start_word(client, sorted(repo.words)[0])
    old = {k: v for k, v in body.items() if k not in ("attempt_id", "session_id", "tz")}
    post(client, old)
    post(client, old)                                                   # two real answers
    assert len(answers(repo)) == 2 and repo.xp == 20 and repo.progress[body["word_id"]]["times_seen"] == 2


def test_allowance_xp_and_counts_agree_everywhere_after_retries(env):
    client, repo, _ = env
    ids = sorted(repo.words)
    sessions = []
    for wid in ids[:3]:
        s, body = start_word(client, wid)
        post(client, body)
        server._RECENT_ATTEMPTS.clear()
        assert post(client, body)["duplicate"] is True
        sessions.append(s)
    assert left_everywhere(client, **KOLKATA) == LIMIT - 3
    h = client.get("/api/home/summary", params=KOLKATA).json()
    assert h["today"]["new_words"] == 3 and repo.xp == 30
    done = client.post("/api/practice/complete", json={"session_id": sessions[0]["session_id"], "source": "word", **KOLKATA})
    assert done.status_code == 200 and repo.xp == 30                     # completion adds no XP
    again = client.post("/api/practice/complete", json={"session_id": sessions[0]["session_id"], "source": "word", **KOLKATA})
    assert again.json().get("already_completed") is True and len(repo.sessions) == 1


# ============================================================================ daily plans

def test_plan_is_created_once_and_its_id_is_stable(env):
    client, repo, _ = env
    p1 = client.get("/api/plan/today", params=KOLKATA).json()
    p2 = client.get("/api/plan/today", params={"tz": "Asia/Calcutta"}).json()
    p3 = client.get("/api/plan/today", params={"tz_offset": -330}).json()
    assert p1["plan_id"] and p1["plan_id"] == p2["plan_id"] == p3["plan_id"]
    assert p1["activities"] == p2["activities"] == p3["activities"]
    assert len(repo.plan_calls) == 1 and len([e for e in repo.events if e["event"] == "daily_plan_created"]) == 1


def test_plan_stored_by_another_instance_wins(env):
    client, repo, _ = env
    day = dp.local_day(server.now_utc(), dp.resolve_tz("Asia/Kolkata")[0])
    theirs = None

    async def other_instance_first(uid, d, plan):
        nonlocal theirs
        theirs = {**copy.deepcopy(plan), "activities": plan["activities"][:1], "target": 99}
        repo._event("daily_plan_created", {"plan_date": d.isoformat(), "plan": theirs})
        return {"status": "existing", "plan_id": repo.next_id - 1, "plan": copy.deepcopy(theirs)}
    repo.get_or_create_daily_plan = other_instance_first
    p = client.get("/api/plan/today", params=KOLKATA).json()
    assert p["date"] == day.isoformat() and p["target"] == 99
    assert [a["id"] for a in p["activities"]] == [a["id"] for a in theirs["activities"]]


def test_plan_database_failure_is_503_and_nothing_is_stored(env):
    client, repo, _ = env
    repo.plan_fail = RuntimeError("down")
    r = client.get("/api/plan/today", params=KOLKATA)
    assert r.status_code == 503 and r.json()["detail"] == server.PLAN_NOT_LOADED_MESSAGE
    assert not [e for e in repo.events if e["event"] == "daily_plan_created"]
    repo.plan_fail = None
    assert client.get("/api/plan/today", params=KOLKATA).json()["plan_id"]


def test_plan_in_an_older_format_is_not_reused(env):
    client, repo, _ = env
    day = dp.local_day(server.now_utc(), dp.resolve_tz("Asia/Kolkata")[0])
    repo._event("daily_plan_created", {"plan_date": day.isoformat(), "plan": {"version": -1, "activities": []}})
    p = client.get("/api/plan/today", params=KOLKATA).json()
    assert p["plan_id"] is None and p["activities"]                     # a fresh plan, not stored
