"""Session completion once per (student, session id), in a real PostgreSQL database
(migration 014, public.complete_session): independent connections, threads, separate OS
processes, and processes running the real /practice/answer and /practice/complete routes.

Runs only when VOCABIST_PG_TEST_DSN points at a local *_test database (see
.github/workflows/backend-auth-tests.yml). Every assertion reads persisted rows.
"""
import json
import os
import sys
import threading
from collections import Counter
from datetime import date, timedelta

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

from test_pg_new_word_allowance import DSN, WORDS, _safe_dsn, in_processes, new_user, one, today  # noqa: E402

pytestmark = pytest.mark.skipif(not DSN, reason="VOCABIST_PG_TEST_DSN not set (PostgreSQL tests run in CI)")

MIGRATION_014 = os.path.join(os.path.dirname(HERE), "migrations", "014_atomic_session_completion.sql")
FN = "public.complete_session(text, text, date, boolean, integer, integer, integer, text, jsonb)"


@pytest.fixture(scope="module")
def pg():
    from pg_allowance_worker import connect
    conn = connect(_safe_dsn())
    with conn.cursor() as c:
        c.execute(open(MIGRATION_014).read())               # idempotent; CI applied it already
        for w in WORDS:
            c.execute("INSERT INTO public.words (id, headword, canonical_key) VALUES (%s, %s, %s) "
                      "ON CONFLICT (id) DO NOTHING", (w, w, w))
    yield conn
    conn.close()


def sid():
    from practice_session import new_session_id
    return new_session_id()


def complete(conn, uid, session, day=None, counted=True, answered=3, correct=2, summary=None):
    from db.supabase_repo import complete_session_params
    from pg_allowance_worker import call_complete_session
    return call_complete_session(conn, complete_session_params(
        uid, session, day or today(), counted, answered, correct, 1000, "word",
        {"summary": summary or {"answered": answered, "correct": correct}}))


def result_of(r):
    return r.get("result") or (r.get("prior") or {}).get("result")


def profile(pg, uid):
    with pg.cursor() as c:
        c.execute("SELECT p.streak, p.longest_streak, p.last_active_date, u.streak FROM public.profiles p "
                  "JOIN public.users u USING (user_id) WHERE p.user_id = %s", (uid,))
        return c.fetchone()


def counts(pg, uid):
    """(study_sessions rows, completion events) for the student."""
    return (one(pg, "SELECT count(*) FROM public.study_sessions WHERE user_id = %s", uid),
            one(pg, "SELECT count(*) FROM public.analytics_events WHERE user_id = %s "
                    "AND event = 'learning_session_completed'", uid))


def threads(jobs, fn):
    from pg_allowance_worker import connect
    barrier = threading.Barrier(len(jobs))
    out = [None] * len(jobs)

    def run(i, j):
        conn = connect(DSN)
        try:
            barrier.wait(timeout=60)
            out[i] = fn(conn, j)
        except Exception as e:
            out[i] = {"status": f"error:{type(e).__name__}:{e}"}
        finally:
            conn.close()
    ts = [threading.Thread(target=run, args=(i, j)) for i, j in enumerate(jobs)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    return out


def install_failure(pg, table, timing, when):
    with pg.cursor() as c:
        c.execute(f"""
            CREATE OR REPLACE FUNCTION public.test_fail_completion() RETURNS trigger LANGUAGE plpgsql AS $$
            BEGIN IF {when} THEN RAISE EXCEPTION 'injected failure'; END IF; RETURN NEW; END $$;
            DROP TRIGGER IF EXISTS test_fail_completion ON public.{table};
            CREATE TRIGGER test_fail_completion {timing} INSERT ON public.{table}
                FOR EACH ROW EXECUTE FUNCTION public.test_fail_completion();""")


def remove_failure(pg, table):
    with pg.cursor() as c:
        c.execute(f"DROP TRIGGER IF EXISTS test_fail_completion ON public.{table}; "
                  "DROP FUNCTION IF EXISTS public.test_fail_completion();")


# ============================================================================ migration

def test_migration_014_is_idempotent_keeps_history_and_restricts_execution(pg):
    def snapshot():
        return (one(pg, "SELECT count(*) FROM pg_indexes WHERE indexname IN "
                        "('analytics_session_completed_unique', 'analytics_session_completed_lookup')"),
                one(pg, "SELECT count(*) FROM pg_proc WHERE proname = 'complete_session'"))
    assert snapshot() == (2, 1)
    uid, s = new_user(pg), sid()
    with pg.cursor() as c:                                   # duplicate completions from before 014
        for _ in range(2):
            c.execute("INSERT INTO public.analytics_events (user_id, event, props) VALUES "
                      "(%s, 'learning_session_completed', %s::jsonb)",
                      (uid, json.dumps({"session_id": s, "answered": 4, "correct": 3})))
        c.execute(open(MIGRATION_014).read())               # not blocked by history
        c.execute(open(MIGRATION_014).read())
    assert snapshot() == (2, 1) and counts(pg, uid) == (0, 2)
    r = complete(pg, uid, s)                                 # the old completion still counts
    assert r["status"] == "duplicate" and r["prior"]["answered"] == 4 and "result" not in r["prior"]
    assert counts(pg, uid) == (0, 2) and profile(pg, uid)[0] == 0
    assert one(pg, "SELECT has_function_privilege('service_role', %s, 'EXECUTE')", FN) is True
    assert one(pg, "SELECT has_function_privilege('anon', %s, 'EXECUTE')", FN) is False
    assert one(pg, "SELECT has_function_privilege('authenticated', %s, 'EXECUTE')", FN) is False


def test_inputs_are_validated(pg):
    import psycopg2
    uid = new_user(pg)
    for kwargs in ({"session": "not-a-session"}, {"session": sid(), "answered": 0},
                   {"session": sid(), "day": today() + timedelta(days=4)},
                   {"session": sid(), "answered": 2, "correct": 3}):
        session = kwargs.pop("session")
        with pytest.raises(psycopg2.Error) as e:
            complete(pg, uid, session, **kwargs)
        assert e.value.pgcode == "22023"
    with pytest.raises(psycopg2.Error):
        complete(pg, "user_pg_does_not_exist", sid())
    assert counts(pg, uid) == (0, 0) and profile(pg, uid)[0] == 0


# ============================================================================ single decisions

def test_completion_is_stored_once_and_retries_get_the_original(pg):
    uid, s = new_user(pg), sid()
    first = complete(pg, uid, s, answered=5, correct=4)
    assert first["status"] == "completed"
    res = first["result"]
    assert res["streak"] == 1 and res["longest_streak"] == 1 and res["learning_day"] == today().isoformat()
    assert res["summary"] == {"answered": 5, "correct": 4} and res["completed_at"]
    again = complete(pg, uid, s, answered=9, correct=9, summary={"answered": 9})   # a different "result"
    assert again["status"] == "duplicate" and result_of(again) == res
    assert counts(pg, uid) == (1, 1) and profile(pg, uid) == (1, 1, today(), 1)
    assert one(pg, "SELECT answered FROM public.study_sessions WHERE user_id = %s", uid) == 5


def test_streak_counts_once_per_learning_day_and_never_moves_back(pg):
    uid = new_user(pg)
    d0, d1, d2 = today(), today() + timedelta(days=1), today() + timedelta(days=2)
    assert result_of(complete(pg, uid, sid(), day=d0))["streak"] == 1
    assert result_of(complete(pg, uid, sid(), day=d0))["streak"] == 1      # same day: once
    assert result_of(complete(pg, uid, sid(), day=d1))["streak"] == 2      # next day (midnight / east)
    assert result_of(complete(pg, uid, sid(), day=d0))["streak"] == 2      # an earlier day (west): no change
    assert result_of(complete(pg, uid, sid(), day=d2, counted=False))["streak"] == 2   # not enough work
    assert profile(pg, uid) == (2, 2, d1, 2) and counts(pg, uid) == (5, 5)
    gap = new_user(pg)
    with pg.cursor() as c:
        c.execute("UPDATE public.profiles SET streak = 7, longest_streak = 9, last_active_date = %s WHERE user_id = %s",
                  (today() - timedelta(days=3), gap))
    assert result_of(complete(pg, gap, sid()))["streak"] == 1 and profile(pg, gap)[:2] == (1, 9)


# ============================================================================ concurrency

def test_twenty_concurrent_completions_of_one_session(pg):
    uid, s = new_user(pg), sid()
    res = threads(list(range(20)), lambda conn, n: complete(conn, uid, s, answered=3 + n % 3))
    assert Counter(r["status"] for r in res) == {"completed": 1, "duplicate": 19}, res
    results = [result_of(r) for r in res]
    assert all(r == results[0] for r in results)                      # one stored result for everyone
    assert counts(pg, uid) == (1, 1) and profile(pg, uid) == (1, 1, today(), 1)


def test_completions_from_two_processes(pg):
    from pg_allowance_worker import completion_worker
    uid, s = new_user(pg), sid()
    jobs = [{"user_id": uid, "session_id": s, "day": today().isoformat()} for _ in range(10)]
    res = [r for g in in_processes([jobs, jobs], completion_worker) for r in g]
    assert Counter(r["status"] for r in res) == {"completed": 1, "duplicate": 19}, res
    assert len({r["completed_at"] for r in res}) == 1 and {r["streak"] for r in res} == {1}
    assert counts(pg, uid) == (1, 1) and profile(pg, uid)[0] == 1


def test_different_sessions_of_one_student_at_once(pg):
    uid = new_user(pg)
    sessions = [sid() for _ in range(5)]
    res = threads([s for s in sessions for _ in range(4)], lambda conn, s: complete(conn, uid, s))
    assert Counter(r["status"] for r in res) == {"completed": 5, "duplicate": 15}, res
    assert counts(pg, uid) == (5, 5) and profile(pg, uid) == (1, 1, today(), 1)   # one streak day


def test_two_students_complete_at_once(pg):
    a, b = new_user(pg), new_user(pg)
    jobs = [(u, sid()) for u in (a, b) for _ in range(5)]
    res = threads(jobs, lambda conn, j: complete(conn, j[0], j[1]))
    assert Counter(r["status"] for r in res) == {"completed": 10}, res
    assert counts(pg, a) == counts(pg, b) == (5, 5)


def test_answers_and_completions_together_do_not_deadlock(pg):
    from pg_allowance_worker import answer_once
    uid = new_user(pg)
    sessions = [sid() for _ in range(10)]

    def work(conn, j):
        if j[0] == "answer":
            return {"status": answer_once(conn, uid, WORDS[j[1]], f"mix-{j[1]:03d}", today())["status"]}
        return complete(conn, uid, sessions[j[1]])
    res = threads([("answer", i) for i in range(10)] + [("complete", i) for i in range(10)], work)
    assert Counter(r["status"] for r in res) == {"recorded": 10, "completed": 10}, res
    assert counts(pg, uid) == (10, 10) and profile(pg, uid)[0] == 1
    assert one(pg, "SELECT xp FROM public.profiles WHERE user_id = %s", uid) == 100


def test_one_student_waits_only_for_their_own_completion(pg):
    import psycopg2
    from db.supabase_repo import complete_session_params
    from pg_allowance_worker import call_complete_session, connect
    a, b = new_user(pg), new_user(pg)
    holder, other = connect(DSN), connect(DSN)
    try:
        holder.autocommit = False
        assert call_complete_session(holder, complete_session_params(
            a, sid(), today(), True, 3, 2, 1000, "word", {}))["status"] == "completed"   # open: holds a's rows
        with other.cursor() as c:
            c.execute("SET lock_timeout = '1s'")
        assert complete(other, b, sid())["status"] == "completed"
        with pytest.raises(psycopg2.Error) as e:
            complete(other, a, sid())
        assert e.value.pgcode == "55P03"
        holder.rollback()
        assert counts(pg, a) == (0, 0)
    finally:
        holder.close()
        other.close()


# ============================================================================ failures

@pytest.mark.parametrize("table,timing,when", [
    ("study_sessions", "BEFORE", "TRUE"),                                           # after the streak update
    ("analytics_events", "AFTER", "NEW.event = 'learning_session_completed'"),      # after the event insert
])
def test_failure_inside_the_transaction_rolls_everything_back(pg, table, timing, when):
    import psycopg2
    uid, s = new_user(pg), sid()
    install_failure(pg, table, timing, when)
    try:
        with pytest.raises(psycopg2.Error):
            complete(pg, uid, s)
    finally:
        remove_failure(pg, table)
    assert counts(pg, uid) == (0, 0) and profile(pg, uid) == (0, 0, None, 0)
    assert complete(pg, uid, s)["status"] == "completed"                     # the retry is stored once
    assert complete(pg, uid, s)["status"] == "duplicate"
    assert counts(pg, uid) == (1, 1) and profile(pg, uid)[0] == 1


def test_connection_lost_before_commit_keeps_nothing(pg):
    from db.supabase_repo import complete_session_params
    from pg_allowance_worker import call_complete_session, connect
    uid, s = new_user(pg), sid()
    holder = connect(DSN)
    holder.autocommit = False
    assert call_complete_session(holder, complete_session_params(uid, s, today(), True, 3, 2, 1000, "word", {}))["status"] == "completed"
    with pg.cursor() as c:
        c.execute("SELECT pg_terminate_backend(%s)", (holder.get_backend_pid(),))
    holder.close()
    assert counts(pg, uid) == (0, 0) and profile(pg, uid)[0] == 0
    assert complete(pg, uid, s)["status"] == "completed" and counts(pg, uid) == (1, 1)


# ============================================================================ through the API

def _app_words(pg):
    from test_practice_flow import WORDS as APP_WORDS
    with pg.cursor() as c:
        for w in APP_WORDS:
            c.execute("INSERT INTO public.words (id, headword, canonical_key) VALUES (%s, %s, %s) "
                      "ON CONFLICT (id) DO NOTHING", (w["id"], w["headword"], w["canonical_key"]))
    return sorted(w["id"] for w in APP_WORDS)


def _practise(user_id, word_ids, clock):
    """A practice session started and answered through the real routes (this process)."""
    from fastapi.testclient import TestClient
    import server
    from pg_allowance_worker import make_pg_repo
    from test_practice_flow import USER
    saved = server.repo
    server.repo = make_pg_repo(DSN, True)(user_id)
    server.app.dependency_overrides[server.get_current_user] = lambda: {**USER, "user_id": user_id}
    try:
        c = TestClient(server.app)
        s = c.post("/api/practice/start", params={"source": "list", "ref": ",".join(word_ids), **clock}).json()
        for q in s["questions"]:
            if q["mode"] == "sentence_usage":
                continue
            r = c.post("/api/practice/answer", json={
                "word_id": q["word_id"], "mode": q["mode"], "answer": q["answer"], "response_time_ms": 3000,
                "session_id": s["session_id"], "attempt_id": q["attempt_key"], **clock})
            assert r.status_code == 200, r.text
        return s["session_id"]
    finally:
        server.repo = saved
        server.app.dependency_overrides.clear()


def test_two_api_instances_complete_the_same_session_and_a_restart_retries(pg):
    from pg_allowance_worker import complete_api_worker
    ids = _app_words(pg)
    uid = new_user(pg)
    clock = {"tz": "Asia/Kolkata", "tz_offset": -330}
    s = _practise(uid, ids[:6], clock)
    body = {"session_id": s, "source": "list", "duration_ms": 60000, **clock}
    res = [r for g in in_processes([(uid, [body] * 10), (uid, [body] * 10)], complete_api_worker) for r in g]
    assert all(code == 200 for code, _ in res), res
    assert Counter(bool(j.get("already_completed")) for _, j in res) == {False: 1, True: 19}
    assert len({j["completed_at"] for _, j in res}) == 1 and {j["streak"] for _, j in res} == {1}
    assert {j["day_counted"] for _, j in res} == {True} and {j["summary"]["answered"] for _, j in res} == {6}
    assert counts(pg, uid) == (1, 1) and profile(pg, uid)[0] == 1
    # A new process (a restart, or another instance) receives the same request again.
    again = in_processes([(uid, [body])], complete_api_worker)[0]
    assert again[0][0] == 200 and again[0][1]["already_completed"] is True
    assert again[0][1]["completed_at"] == res[0][1]["completed_at"]
    assert counts(pg, uid) == (1, 1) and profile(pg, uid)[0] == 1


def test_another_student_cannot_complete_the_session(pg):
    from pg_allowance_worker import complete_api_worker
    ids = _app_words(pg)
    owner, other = new_user(pg), new_user(pg)
    s = _practise(owner, ids[:5], {"tz": "Asia/Kolkata"})
    res = in_processes([(other, [{"session_id": s, "source": "list", "tz": "Asia/Kolkata"}])], complete_api_worker)[0]
    assert res[0][0] == 200 and res[0][1]["recorded"] is False and res[0][1]["summary"]["answered"] == 0
    assert counts(pg, other) == (0, 0) and counts(pg, owner) == (0, 0)
