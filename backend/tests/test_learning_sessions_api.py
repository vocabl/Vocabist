"""Resumable sessions through the real FastAPI routes (migration 015).

SessionRepo emulates the 015 functions in memory (on top of the 013/014 emulations) so
the API's handling of each outcome can be checked without a database. It is NOT
evidence of multi-device or multi-instance safety: that is
tests/test_pg_learning_continuity.py, against a real PostgreSQL server.
"""
import copy
import os
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import server  # noqa: E402
from test_answer_atomic_api import KOLKATA  # noqa: E402
from test_practice_flow import USER, FakeRepo  # noqa: E402
from test_session_complete_atomic_api import CompletionRepo  # noqa: E402


class SessionRepo(CompletionRepo):
    ATOMIC_SESSIONS = True

    def __init__(self):
        super().__init__()
        self.ls = {}
        self.fail_sessions = None

    def _state(self, s):
        return {k: copy.deepcopy(v) for k, v in s.items() if k not in ("questions", "idempotency_key")}

    def _check(self):
        if self.fail_sessions:
            raise self.fail_sessions

    async def create_learning_session(self, uid, sid, key, source, ref, mode, plan_date, day, tzl, questions):
        self._check()
        for s in self.ls.values():
            if key and s["idempotency_key"] == key:
                return {"status": "existing", "session": self._state(s), "questions": copy.deepcopy(s["questions"])}
        now = server.now_utc()
        self.ls[sid] = {"session_id": sid, "user_id": uid, "status": "active", "source": source, "ref": ref,
                        "mode": mode, "plan_date": plan_date, "learning_day": day, "timezone": tzl,
                        "idempotency_key": key, "questions": copy.deepcopy(questions), "item_count": len(questions),
                        "answered": {}, "answered_count": 0, "skipped": [], "revision": 1, "completion": None,
                        "created_at": now, "last_activity_at": now, "completed_at": None}
        return {"status": "created", "session": self._state(self.ls[sid]), "questions": copy.deepcopy(questions)}

    async def record_session_answer(self, uid, sid, pos, wid, aid, day, limit, expected, doc, props, xp, mastered):
        self._check()
        s = self.ls.get(sid)
        if not s or s["user_id"] != uid:
            return {"status": "no_session"}
        item = s["questions"][pos] if 0 <= pos < s["item_count"] else None
        if not item or item["word_id"] != wid or item["mode"] != props.get("mode") or aid != f"{sid}:{pos}":
            return {"status": "mismatch", "session": self._state(s)}
        already = str(pos) in s["answered"]
        if s["status"] != "active" and not already:
            return {"status": "session_closed", "session": self._state(s)}
        r = await self.record_answer(uid, wid, aid, day, limit, expected, doc, props, xp, mastered)
        if r["status"] in ("recorded", "duplicate") and not already:
            ok = props["correct"] if r["status"] == "recorded" else r["prior"].get("correct")
            s["answered"][str(pos)] = {"correct": bool(ok), "word_id": wid, "attempt_id": aid}
            s["answered_count"] += 1
            s["revision"] += 1
        elif r["status"] == "limit" and pos not in s["skipped"]:
            s["skipped"].append(pos)
            s["revision"] += 1
        return {**r, "session": self._state(s)}

    async def skip_session_item(self, uid, sid, pos):
        self._check()
        s = self.ls.get(sid)
        if not s or s["user_id"] != uid:
            return {"status": "no_session"}
        if not 0 <= pos < s["item_count"]:
            return {"status": "mismatch", "session": self._state(s)}
        if s["status"] != "active":
            return {"status": "session_closed", "session": self._state(s)}
        if str(pos) not in s["answered"] and pos not in s["skipped"]:
            s["skipped"].append(pos)
            s["revision"] += 1
        return {"status": "ok", "session": self._state(s)}

    async def abandon_learning_session(self, uid, sid, rev):
        self._check()
        s = self.ls.get(sid)
        if not s or s["user_id"] != uid:
            return {"status": "no_session"}
        if s["status"] != "active":
            return {"status": s["status"], "session": self._state(s)}
        if rev != s["revision"]:
            return {"status": "conflict", "session": self._state(s)}
        s["status"] = "abandoned"
        s["revision"] += 1
        return {"status": "abandoned", "session": self._state(s)}

    async def complete_learning_session(self, uid, sid, day, counted, answered, correct, dur, source, result):
        self._check()
        r = await self.complete_session(uid, sid, day, counted, answered, correct, dur, source, result)
        s = self.ls.get(sid)
        if s and s["user_id"] == uid:
            if s["status"] != "completed":
                s.update(status="completed", completion=r.get("result") or r["prior"].get("result"))
                s["revision"] += 1
            return {**r, "session": self._state(s)}
        return r

    async def touch_learning_session(self, uid, sid):
        self._check()
        s = self.ls.get(sid)
        if not s or s["user_id"] != uid:
            return {"status": "no_session"}
        return {"status": "ok", "session": self._state(s), "questions": copy.deepcopy(s["questions"])}

    async def get_learning_session(self, uid, sid):
        self._check()
        s = self.ls.get(sid)
        return copy.deepcopy(s) if s and s["user_id"] == uid else None

    async def find_learning_session_by_request(self, uid, key):
        self._check()
        return next((copy.deepcopy(s) for s in self.ls.values() if s["user_id"] == uid and s["idempotency_key"] == key), None)

    async def get_active_learning_session(self, uid):
        self._check()
        rows = [s for s in self.ls.values() if s["user_id"] == uid and s["status"] == "active" and s["answered_count"] >= 1]
        return copy.deepcopy(max(rows, key=lambda s: s["last_activity_at"])) if rows else None


@pytest.fixture
def env(monkeypatch):
    repo = SessionRepo()
    clock = {"now": datetime.now(timezone.utc).replace(microsecond=0) + timedelta(minutes=2)}
    monkeypatch.setattr(server, "repo", repo)
    monkeypatch.setattr(server, "now_utc", lambda: clock["now"])
    for cache in (server._RECENT_ATTEMPTS, server._COMPLETED_SESSIONS, server._ATTEMPT_LOCKS,
                  server._COMPLETE_LOCKS, server._NEW_WORD_LOCKS, server._PLAN_LOCKS):
        cache.clear()
    server.app.dependency_overrides[server.get_current_user] = lambda: dict(USER)
    yield TestClient(server.app), repo
    server.app.dependency_overrides.clear()


def start(client, repo, n=4, **params):
    ref = ",".join(sorted(repo.words)[:n])
    r = client.post("/api/practice/start", params={"source": "list", "ref": ref, **KOLKATA, **params})
    assert r.status_code == 200, r.text
    return r.json()


def answer_body(q, sid, answer="definitely-wrong"):
    return {"word_id": q["word_id"], "mode": q["mode"], "answer": answer, "response_time_ms": 3000,
            "session_id": sid, "attempt_id": q["attempt_key"], **KOLKATA}


def test_start_stores_the_session_and_hides_answers_when_asked(env):
    client, repo = env
    s = start(client, repo, include_answers="false", request_id="req-start-01")
    assert s["revision"] == 1 and s["session_status"] == "active" and s["next_position"] == 0
    assert all("answer" not in q and "correct_answer" not in q and "explanation" not in q for q in s["questions"])
    stored = repo.ls[s["session_id"]]
    assert stored["item_count"] == len(s["questions"]) and stored["questions"][0]["answer"]   # kept on the server
    assert stored["learning_day"] and stored["timezone"] == "Asia/Kolkata"
    again = start(client, repo, include_answers="false", request_id="req-start-01")   # retried start
    assert again["session_id"] == s["session_id"] and again["already_started"] is True and len(repo.ls) == 1
    r = client.post("/api/practice/answer", json=answer_body(s["questions"][0], s["session_id"]))
    assert r.status_code == 200 and r.json()["correct_answer"] and r.json()["session"]["next_position"] == 1


def test_retried_start_returns_the_original_even_when_rebuilding_would_differ(env):
    client, repo = env
    s = start(client, repo, n=4, request_id="req-limit-01")
    repo.words.clear()                                   # a rebuild now would find nothing
    again = client.post("/api/practice/start", params={"source": "list", "ref": "x", "request_id": "req-limit-01", **KOLKATA}).json()
    assert again["session_id"] == s["session_id"] and len(again["questions"]) == len(s["questions"])


def test_answers_move_the_server_position_and_retries_are_idempotent(env):
    client, repo = env
    s = start(client, repo, n=4)
    sid, qs = s["session_id"], s["questions"]
    r2 = client.post("/api/practice/answer", json=answer_body(qs[2], sid)).json()   # out of order
    r0 = client.post("/api/practice/answer", json=answer_body(qs[0], sid, qs[0]["answer"])).json()
    assert r2["session"]["next_position"] == 0 and r0["session"]["next_position"] == 1
    server._RECENT_ATTEMPTS.clear()
    dup = client.post("/api/practice/answer", json=answer_body(qs[0], sid)).json()
    assert dup["duplicate"] is True and dup["correct"] is True and dup["session"]["answered_count"] == 2
    assert repo.xp == 12 and repo.ls[sid]["revision"] == 3


def test_active_get_resume_skip_and_completion(env):
    client, repo = env
    s = start(client, repo, n=3)
    sid, qs = s["session_id"], s["questions"]
    assert client.get("/api/practice/sessions/active").json()["session"] is None     # nothing answered yet
    client.post("/api/practice/answer", json=answer_body(qs[0], sid, qs[0]["answer"]))
    act = client.get("/api/practice/sessions/active").json()["session"]
    assert act["session_id"] == sid and act["answered_count"] == 1 and act["next_position"] == 1
    assert "answer" not in act["next_question"] and act["questions"][0]["result"] == {"correct": True}
    res = client.post(f"/api/practice/sessions/{sid}/resume").json()["session"]
    assert res["revision"] == act["revision"] and res["next_position"] == 1
    sk = client.post(f"/api/practice/sessions/{sid}/skip", json={"position": 1}).json()["session"]
    assert sk["skipped"] == [1] and sk["next_position"] == 2
    client.post("/api/practice/answer", json=answer_body(qs[2], sid))
    done = client.post("/api/practice/complete", json={"session_id": sid, "source": "list", **KOLKATA}).json()
    assert done["recorded"] is True and done["session"]["status"] == "completed"
    assert client.get("/api/practice/sessions/active").json()["session"] is None
    got = client.get(f"/api/practice/sessions/{sid}").json()["session"]
    assert got["status"] == "completed" and got["completion"]["summary"]["answered"] == 2
    late = client.post("/api/practice/answer", json=answer_body(qs[1], sid))
    assert late.status_code == 409 and late.json()["detail"] == server.SESSION_CLOSED_MESSAGE
    closed = client.post(f"/api/practice/sessions/{sid}/skip", json={"position": 1})
    assert closed.status_code == 409 and closed.json()["detail"]["session"]["status"] == "completed"


def test_mismatched_items_other_students_and_bad_ids(env):
    client, repo = env
    s = start(client, repo, n=3)
    sid, qs = s["session_id"], s["questions"]
    wrong = {**answer_body(qs[0], sid), "word_id": qs[1]["word_id"], "mode": qs[1]["mode"]}
    r = client.post("/api/practice/answer", json=wrong)
    assert r.status_code == 409 and r.json()["detail"] == server.SESSION_ITEM_MISMATCH_MESSAGE
    assert client.get("/api/practice/sessions/bogus").status_code == 404
    assert client.post(f"/api/practice/sessions/{sid}/skip", json={"position": 50}).status_code == 422
    server.app.dependency_overrides[server.get_current_user] = lambda: {**USER, "user_id": "u2"}
    for call in (lambda: client.get(f"/api/practice/sessions/{sid}"),
                 lambda: client.post(f"/api/practice/sessions/{sid}/resume"),
                 lambda: client.post(f"/api/practice/sessions/{sid}/skip", json={"position": 0}),
                 lambda: client.post(f"/api/practice/sessions/{sid}/abandon", json={"expected_revision": 1})):
        assert call().status_code == 404
    assert repo.ls[sid]["revision"] == 1


def test_abandon_conflict_and_idempotence(env):
    client, repo = env
    s = start(client, repo, n=3)
    sid, qs = s["session_id"], s["questions"]
    client.post("/api/practice/answer", json=answer_body(qs[0], sid))
    stale = client.post(f"/api/practice/sessions/{sid}/abandon", json={"expected_revision": 1})
    assert stale.status_code == 409 and stale.json()["detail"]["session"]["revision"] == 2
    ok = client.post(f"/api/practice/sessions/{sid}/abandon", json={"expected_revision": 2})
    assert ok.status_code == 200 and ok.json()["session"]["status"] == "abandoned"
    again = client.post(f"/api/practice/sessions/{sid}/abandon", json={"expected_revision": 2})
    assert again.status_code == 200 and again.json()["session"]["status"] == "abandoned"
    assert client.get("/api/practice/sessions/active").json()["session"] is None


def test_database_failures_are_503_and_nothing_falls_back(env):
    client, repo = env
    repo.fail_sessions = RuntimeError("down")
    r = client.post("/api/practice/start", params={"source": "list", "ref": sorted(repo.words)[0], **KOLKATA})
    assert r.status_code == 503 and r.json()["detail"] == server.SESSION_NOT_STARTED_MESSAGE
    r = client.post("/api/practice/start", params={"source": "list", "ref": sorted(repo.words)[0],
                                                   "request_id": "req-fail-001", **KOLKATA})
    assert r.status_code == 503
    for path in ("/api/practice/sessions/active",):
        assert client.get(path).status_code == 503
    assert repo.ls == {} and not [e for e in repo.events if e["event"] == "learning_session_started"]


def test_servers_without_stored_sessions_keep_the_old_behaviour(monkeypatch):
    repo = FakeRepo()
    monkeypatch.setattr(server, "repo", repo)
    server.app.dependency_overrides[server.get_current_user] = lambda: dict(USER)
    try:
        c = TestClient(server.app)
        assert c.get("/api/practice/sessions/active").json() == {"session": None, "stored_sessions": False}
        s = c.post("/api/practice/start", params={"source": "word", "ref": "abate", "include_answers": "false"}).json()
        assert s["session_id"] and "revision" not in s and all("answer" not in q for q in s["questions"])
        assert c.post(f"/api/practice/sessions/{s['session_id']}/resume").status_code == 404
        q = next(x for x in s["questions"] if x["mode"] != "sentence_usage")
        r = c.post("/api/practice/answer", json={"word_id": q["word_id"], "mode": q["mode"], "answer": "nope",
                                                 "response_time_ms": 3000, "session_id": s["session_id"],
                                                 "attempt_id": q["attempt_key"]})
        assert r.status_code == 200 and "session" not in r.json()
    finally:
        server.app.dependency_overrides.clear()


def test_time_zone_change_during_an_unfinished_session(env):
    """Started in Kolkata, continued after flying to London, finished in Los Angeles:
    every answer counts once, the session keeps its learning day, completion once."""
    client, repo = env
    s = start(client, repo, n=3)
    sid, qs = s["session_id"], s["questions"]
    day = repo.ls[sid]["learning_day"]
    london = {"tz": "Europe/London", "tz_offset": 0}
    la = {"tz": "America/Los_Angeles", "tz_offset": 480}
    r0 = client.post("/api/practice/answer", json={**answer_body(qs[0], sid, qs[0]["answer"]), **london})
    assert r0.status_code == 200 and r0.json()["session"]["next_position"] == 1
    act = client.get("/api/practice/sessions/active", params=la).json()["session"]
    assert act["session_id"] == sid and act["next_position"] == 1           # same place after the trip
    for q in qs[1:]:
        assert client.post("/api/practice/answer", json={**answer_body(q, sid), **la}).status_code == 200
    done = client.post("/api/practice/complete", json={"session_id": sid, "source": "list", **la}).json()
    again = client.post("/api/practice/complete", json={"session_id": sid, "source": "list", **london}).json()
    assert done["recorded"] is True and again.get("already_completed") is True
    assert repo.xp == 10 + 2 + 2                                             # one right, two wrong, once each
    assert repo.ls[sid]["learning_day"] == day and repo.ls[sid]["answered_count"] == 3
