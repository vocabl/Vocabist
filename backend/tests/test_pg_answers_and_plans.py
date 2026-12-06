"""Answers + XP in one transaction, attempt idempotency for every word, and one daily
plan per learning day, in a real PostgreSQL database (migration 013:
public.record_answer, public.get_or_create_daily_plan).

Independent connections, threads, separate OS processes, and processes running the real
FastAPI routes. Runs only when VOCABIST_PG_TEST_DSN points at a local *_test database
(see .github/workflows/backend-auth-tests.yml). Every assertion reads persisted rows.
"""
import json
import os
import sys
import threading
from collections import Counter
from datetime import timedelta

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

from test_pg_new_word_allowance import (DSN, WORDS, _safe_dsn, in_processes, new_user, one,  # noqa: E402
                                        today)

pytestmark = pytest.mark.skipif(not DSN, reason="VOCABIST_PG_TEST_DSN not set (PostgreSQL tests run in CI)")

MIGRATION_013 = os.path.join(os.path.dirname(HERE), "migrations", "013_atomic_answers_xp_and_daily_plans.sql")


@pytest.fixture(scope="module")
def pg():
    from pg_allowance_worker import connect
    conn = connect(_safe_dsn())
    with conn.cursor() as c:
        c.execute(open(MIGRATION_013).read())               # idempotent; CI applied it already
        for w in WORDS:
            c.execute("INSERT INTO public.words (id, headword, canonical_key) VALUES (%s, %s, %s) "
                      "ON CONFLICT (id) DO NOTHING", (w, w, w))
    yield conn
    conn.close()


# ---------------------------------------------------------------------------- helpers

def answer(pg, uid, wid, attempt, correct=True, limit=None):
    from pg_allowance_worker import answer_once
    return answer_once(pg, uid, wid, attempt, today(), correct, limit)


def xp(pg, uid):
    return (one(pg, "SELECT xp FROM public.users WHERE user_id = %s", uid),
            one(pg, "SELECT xp FROM public.profiles WHERE user_id = %s", uid))


def ledger(pg, uid):
    """(answer events, sum of their xp_gain) for the student."""
    with pg.cursor() as c:
        c.execute("SELECT count(*), COALESCE(sum((props->>'xp_gain')::int), 0) FROM public.analytics_events "
                  "WHERE user_id = %s AND event = 'answer_submitted'", (uid,))
        return tuple(c.fetchone())


def seen(pg, uid, wid):
    """times_seen of the progress row, or None when there is no row."""
    with pg.cursor() as c:
        c.execute("SELECT times_seen FROM public.user_word_progress WHERE user_id = %s AND word_id = %s", (uid, wid))
        r = c.fetchone()
    return r[0] if r else None


def plans(pg, uid):
    with pg.cursor() as c:
        c.execute("SELECT id, props->>'plan_date', props->'plan' FROM public.analytics_events "
                  "WHERE user_id = %s AND event = 'daily_plan_created' ORDER BY id", (uid,))
        return c.fetchall()


def threads(jobs, fn):
    """Run fn(conn, job) for every job at the same moment, one connection each."""
    from pg_allowance_worker import connect
    barrier = threading.Barrier(len(jobs))
    out = [None] * len(jobs)

    def run(i, j):
        conn = connect(DSN)
        try:
            barrier.wait(timeout=60)
            out[i] = fn(conn, j)
        except Exception as e:
            out[i] = f"error:{type(e).__name__}:{e}"
        finally:
            conn.close()
    ts = [threading.Thread(target=run, args=(i, j)) for i, j in enumerate(jobs)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    return out


def install_failure(pg, table, when):
    """A trigger that makes the next matching write on `table` fail inside the transaction."""
    with pg.cursor() as c:
        c.execute(f"""
            CREATE OR REPLACE FUNCTION public.test_fail_write() RETURNS trigger LANGUAGE plpgsql AS $$
            BEGIN IF {when} THEN RAISE EXCEPTION 'injected failure'; END IF; RETURN NEW; END $$;
            DROP TRIGGER IF EXISTS test_fail_write ON public.{table};
            CREATE TRIGGER test_fail_write BEFORE INSERT OR UPDATE ON public.{table}
                FOR EACH ROW EXECUTE FUNCTION public.test_fail_write();""")


def remove_failure(pg, table):
    with pg.cursor() as c:
        c.execute(f"DROP TRIGGER IF EXISTS test_fail_write ON public.{table}; "
                  "DROP FUNCTION IF EXISTS public.test_fail_write();")


# ============================================================================ migration

def test_migration_013_is_idempotent_and_guarded(pg):
    import psycopg2
    def snapshot():
        return (one(pg, "SELECT count(*) FROM pg_indexes WHERE indexname IN "
                        "('analytics_answer_attempt_unique', 'analytics_daily_plan_unique')"),
                one(pg, "SELECT count(*) FROM pg_proc WHERE proname IN ('record_answer', 'get_or_create_daily_plan')"))
    assert snapshot() == (2, 2)
    with pg.cursor() as c:
        c.execute(open(MIGRATION_013).read())
    assert snapshot() == (2, 2)
    for fn in ("public.record_answer(text, text, text, date, integer, integer, jsonb, jsonb, integer, boolean)",
               "public.get_or_create_daily_plan(text, date, jsonb)"):
        assert one(pg, "SELECT has_function_privilege('service_role', %s, 'EXECUTE')", fn) is True
        assert one(pg, "SELECT has_function_privilege('anon', %s, 'EXECUTE')", fn) is False
    # Existing duplicate plans stop the migration; nothing is changed (all in one rolled-back transaction).
    uid = new_user(pg)
    from pg_allowance_worker import connect
    tx = connect(DSN)
    tx.autocommit = False
    try:
        with tx.cursor() as c:
            c.execute("DROP INDEX public.analytics_daily_plan_unique")
            for _ in range(2):
                c.execute("INSERT INTO public.analytics_events (user_id, event, props) VALUES "
                          "(%s, 'daily_plan_created', %s::jsonb)", (uid, json.dumps({"plan_date": "2030-01-01", "plan": {}})))
            with pytest.raises(psycopg2.Error) as e:
                c.execute(open(MIGRATION_013).read())
            assert "more than one stored daily plan" in str(e.value)
    finally:
        tx.rollback()
        tx.close()
    assert snapshot() == (2, 2) and plans(pg, uid) == []


# ============================================================================ answers and XP

def test_correct_incorrect_and_zero_xp_answers(pg):
    from db.supabase_repo import record_answer_params
    from pg_allowance_worker import call_record_answer, sql_params
    uid = new_user(pg)
    assert answer(pg, uid, WORDS[0], "att-000", correct=True)["status"] == "recorded"
    assert answer(pg, uid, WORDS[0], "att-001", correct=False)["status"] == "recorded"
    assert xp(pg, uid) == (12, 12) and ledger(pg, uid) == (2, 12) and seen(pg, uid, WORDS[0]) == 2
    base = sql_params(uid, WORDS[1], today(), None, "att-002")
    r = call_record_answer(pg, record_answer_params(uid, WORDS[1], "att-002", today(), None, None, base["p_progress"],
                                                    base["p_answer_props"], 0, False))
    assert r["status"] == "recorded" and r["xp_gain"] == 0
    assert xp(pg, uid) == (12, 12) and ledger(pg, uid) == (3, 12)


def test_duplicate_returns_the_original_without_changing_anything(pg):
    uid = new_user(pg)
    answer(pg, uid, WORDS[0], "att-000", correct=False)
    before = (xp(pg, uid), ledger(pg, uid), seen(pg, uid, WORDS[0]))
    r = answer(pg, uid, WORDS[0], "att-000", correct=True)           # a retry cannot change the outcome
    assert r["status"] == "duplicate" and r["prior"]["correct"] is False and r["prior"]["xp_gain"] == 2
    assert (xp(pg, uid), ledger(pg, uid), seen(pg, uid, WORDS[0])) == before


def test_twenty_concurrent_copies_of_one_attempt(pg):
    uid = new_user(pg)
    answer(pg, uid, WORDS[0], "att-000")                             # an already started word
    res = threads([{} for _ in range(20)], lambda conn, j: answer_once_status(conn, uid, WORDS[0], "att-001"))
    assert Counter(res) == {"recorded": 1, "duplicate": 19}, res
    assert ledger(pg, uid) == (2, 20) and xp(pg, uid) == (20, 20) and seen(pg, uid, WORDS[0]) == 2


def answer_once_status(conn, uid, wid, attempt, correct=True, limit=None):
    from pg_allowance_worker import answer_once
    return answer_once(conn, uid, wid, attempt, today(), correct, limit)["status"]


def test_twenty_distinct_attempts_on_twenty_words(pg):
    uid = new_user(pg)
    for w in WORDS[:20]:
        answer(pg, uid, w, f"seed:{w}")
    res = threads(list(range(20)), lambda conn, i: answer_once_status(conn, uid, WORDS[i], f"att-{i:03d}", i % 2 == 0))
    assert Counter(res) == {"recorded": 20}, res
    assert ledger(pg, uid) == (40, 20 * 10 + 10 * 10 + 10 * 2)
    assert xp(pg, uid) == (320, 320) and [seen(pg, uid, w) for w in WORDS[:20]] == [2] * 20


def test_twenty_distinct_attempts_on_one_word_lose_no_update(pg):
    uid = new_user(pg)
    answer(pg, uid, WORDS[0], "att-seed")
    res = threads(list(range(20)), lambda conn, i: answer_once_status(conn, uid, WORDS[0], f"att-{i:03d}"))
    assert Counter(res) == {"recorded": 20}, res                # 'stale' answers were recomputed
    assert seen(pg, uid, WORDS[0]) == 21
    assert one(pg, "SELECT times_correct FROM public.user_word_progress WHERE user_id = %s", uid) == 21
    assert ledger(pg, uid) == (21, 210) and xp(pg, uid) == (210, 210)


def test_stale_update_is_refused_and_changes_nothing(pg):
    from db.supabase_repo import record_answer_params
    from pg_allowance_worker import call_record_answer, sql_params
    uid = new_user(pg)
    answer(pg, uid, WORDS[0], "att-000")
    p = sql_params(uid, WORDS[0], today(), None, "att-001")
    r = call_record_answer(pg, record_answer_params(uid, WORDS[0], "att-001", today(), None, 0, p["p_progress"],
                                                    p["p_answer_props"], 10, False))      # expects 0, row has 1
    assert r["status"] == "stale" and r["times_seen"] == 1
    assert ledger(pg, uid) == (1, 10) and seen(pg, uid, WORDS[0]) == 1


def test_attempts_without_an_id_are_separate_answers(pg):
    uid = new_user(pg)                                           # older apps send no attempt id
    assert [answer(pg, uid, WORDS[0], None)["status"] for _ in range(2)] == ["recorded", "recorded"]
    assert seen(pg, uid, WORDS[0]) == 2 and ledger(pg, uid) == (2, 20)


def test_same_attempt_id_for_different_users_is_independent(pg):
    a, b = new_user(pg), new_user(pg)
    res = threads([a, b] * 5, lambda conn, u: answer_once_status(conn, u, WORDS[0], "att-shared"))
    assert Counter(res) == {"recorded": 2, "duplicate": 8}, res
    assert ledger(pg, a) == (1, 10) and ledger(pg, b) == (1, 10)


def test_many_students_answer_at_once(pg):
    users = [new_user(pg) for _ in range(4)]
    jobs = [(u, i) for u in users for i in range(10)]
    res = threads(jobs, lambda conn, j: answer_once_status(conn, j[0], WORDS[j[1]], f"att-{j[1]:03d}"))
    assert Counter(res) == {"recorded": 40}, res
    assert [ledger(pg, u) for u in users] == [(10, 100)] * 4 and [xp(pg, u) for u in users] == [(100, 100)] * 4


def test_new_word_allowance_counts_each_attempt_once(pg):
    uid = new_user(pg)
    jobs = [(w, n) for w in WORDS[:12] for n in range(2)]          # every first answer sent twice
    res = threads(jobs, lambda conn, j: answer_once_status(conn, uid, j[0], f"att-{j[0]}", limit=8))
    assert Counter(res) == {"recorded": 8, "duplicate": 8, "limit": 8}, res
    assert one(pg, "SELECT count(*) FROM public.user_word_progress WHERE user_id = %s AND first_learning_day = %s",
               uid, today()) == 8
    assert ledger(pg, uid) == (8, 80) and xp(pg, uid) == (80, 80)


@pytest.mark.parametrize("table,when", [
    ("analytics_events", "NEW.props->>'inject' = 'ledger'"),    # the XP ledger row
    ("profiles", "NEW.xp >= 5000"),                               # the XP balance
    ("users", "NEW.xp >= 5000"),
])
def test_failure_in_any_write_rolls_back_the_whole_answer(pg, table, when):
    import psycopg2
    from db.supabase_repo import record_answer_params
    from pg_allowance_worker import call_record_answer, sql_params
    uid = new_user(pg)
    answer(pg, uid, WORDS[0], "att-000")
    with pg.cursor() as c:
        c.execute("UPDATE public.users SET xp = 4995 WHERE user_id = %s", (uid,))
        c.execute("UPDATE public.profiles SET xp = 4995 WHERE user_id = %s", (uid,))
    before = (xp(pg, uid), ledger(pg, uid), seen(pg, uid, WORDS[0]))
    p = sql_params(uid, WORDS[0], today(), None, "att-001", props={"inject": "ledger"})
    install_failure(pg, table, when)
    try:
        with pytest.raises(psycopg2.Error):
            call_record_answer(pg, record_answer_params(uid, WORDS[0], "att-001", today(), None, 1, p["p_progress"],
                                                        p["p_answer_props"], 10, False))
    finally:
        remove_failure(pg, table)
    assert (xp(pg, uid), ledger(pg, uid), seen(pg, uid, WORDS[0])) == before      # nothing partial
    assert answer(pg, uid, WORDS[0], "att-001")["status"] == "recorded"               # the retry works once
    assert ledger(pg, uid)[0] == before[1][0] + 1 and xp(pg, uid) == (5005, 5005)


def test_interruption_before_commit_keeps_nothing(pg):
    from db.supabase_repo import record_answer_params
    from pg_allowance_worker import call_record_answer, connect, sql_params
    uid = new_user(pg)
    holder = connect(DSN)
    holder.autocommit = False
    p = sql_params(uid, WORDS[0], today(), None, "att-000")
    assert call_record_answer(holder, record_answer_params(uid, WORDS[0], "att-000", today(), None, None,
                                                           p["p_progress"], p["p_answer_props"], 10, False))["status"] == "recorded"
    pid = holder.get_backend_pid()
    with pg.cursor() as c:                                       # the server process dies mid-transaction
        c.execute("SELECT pg_terminate_backend(%s)", (pid,))
    holder.close()
    assert ledger(pg, uid) == (0, 0) and xp(pg, uid) == (0, 0) and seen(pg, uid, WORDS[0]) is None
    assert answer(pg, uid, WORDS[0], "att-000")["status"] == "recorded"               # the retry is recorded once
    assert answer(pg, uid, WORDS[0], "att-000")["status"] == "duplicate"
    assert ledger(pg, uid) == (1, 10) and xp(pg, uid) == (10, 10)


def test_existing_users_keep_their_xp_and_history(pg):
    uid = new_user(pg)
    with pg.cursor() as c:                                       # XP and an answer from before 013
        c.execute("UPDATE public.users SET xp = 730 WHERE user_id = %s", (uid,))
        c.execute("UPDATE public.profiles SET xp = 730 WHERE user_id = %s", (uid,))
        c.execute("INSERT INTO public.user_word_progress (user_id, word_id, times_seen, times_correct, status) "
                  "VALUES (%s, %s, 3, 3, 'LEARNING')", (uid, WORDS[0]))
        c.execute("INSERT INTO public.analytics_events (user_id, event, props) VALUES (%s, 'answer_submitted', %s::jsonb)",
                  (uid, json.dumps({"word_id": WORDS[0], "correct": True, "attempt_id": "legacy-0"})))
    assert answer(pg, uid, WORDS[0], "legacy-0")["status"] == "duplicate"           # a legacy attempt is still known
    assert answer(pg, uid, WORDS[0], "fresh-0")["status"] == "recorded"
    assert xp(pg, uid) == (740, 740) and seen(pg, uid, WORDS[0]) == 4
    # Balance = XP from before 013 + the ledger (answers recorded by record_answer).
    assert one(pg, "SELECT COALESCE(sum((props->>'xp_gain')::int), 0) FROM public.analytics_events "
                   "WHERE user_id = %s AND event = 'answer_submitted' AND props ? 'xp_gain'", uid) == 740 - 730


def test_two_processes_submit_the_same_attempts(pg):
    from pg_allowance_worker import answer_worker
    uid = new_user(pg)
    day = today().isoformat()
    jobs = [{"user_id": uid, "word_id": WORDS[i], "attempt_id": f"att-{i:03d}", "day": day} for i in range(10)]
    res = [r for g in in_processes([jobs, jobs], answer_worker) for r in g]
    assert Counter(res) == {"recorded": 10, "duplicate": 10}, res
    assert ledger(pg, uid) == (10, 100) and xp(pg, uid) == (100, 100)
    assert one(pg, "SELECT sum(times_seen) FROM public.user_word_progress WHERE user_id = %s", uid) == 10


def _start_sessions(user_id, word_ids, atomic=True):
    """Practice sessions created through the real /practice/start route (this process)."""
    from fastapi.testclient import TestClient
    import server
    from pg_allowance_worker import make_pg_repo
    from test_practice_flow import USER
    saved = server.repo
    server.repo = make_pg_repo(DSN, atomic)(user_id)
    server.app.dependency_overrides[server.get_current_user] = lambda: {**USER, "user_id": user_id}
    try:
        c = TestClient(server.app)
        bodies = []
        for wid in word_ids:
            s = c.post("/api/practice/start", params={"source": "word", "ref": wid, "tz": "Asia/Kolkata"}).json()
            q = next(q for q in s["questions"] if q["mode"] != "sentence_usage")
            bodies.append({"word_id": q["word_id"], "mode": q["mode"], "answer": q["answer"],
                           "response_time_ms": 3000, "session_id": s["session_id"],
                           "attempt_id": q["attempt_key"], "tz": "Asia/Kolkata"})
        return bodies
    finally:
        server.repo = saved
        server.app.dependency_overrides.clear()


def _app_words(pg):
    from test_practice_flow import WORDS as APP_WORDS
    with pg.cursor() as c:
        for w in APP_WORDS:
            c.execute("INSERT INTO public.words (id, headword, canonical_key) VALUES (%s, %s, %s) "
                      "ON CONFLICT (id) DO NOTHING", (w["id"], w["headword"], w["canonical_key"]))
    return sorted(w["id"] for w in APP_WORDS)


def test_two_api_instances_receive_the_same_answers(pg):
    """The same answer requests (same attempt ids) reach two API processes at once, as
    when a client retries and the load balancer picks another instance; then a third,
    freshly started process (a restart) receives them again."""
    from pg_allowance_worker import answer_bodies_worker
    ids = _app_words(pg)
    uid = new_user(pg)
    bodies = _start_sessions(uid, ids[:6])
    res = [r for g in in_processes([(uid, bodies), (uid, bodies)], answer_bodies_worker) for r in g]
    assert all(code == 200 for code, _ in res), res
    assert Counter(j["duplicate"] for _, j in res) == {False: 6, True: 6}
    by_attempt = {}
    for (code, j), body in zip(res, bodies + bodies):
        by_attempt.setdefault(body["attempt_id"], []).append(j)
    for a, (x, y) in by_attempt.items():                         # both copies report the same outcome
        assert x["correct"] == y["correct"] and {x["xp_awarded"], y["xp_awarded"]} == {10}
    assert ledger(pg, uid) == (6, 60) and xp(pg, uid) == (60, 60)
    assert one(pg, "SELECT sum(times_seen) FROM public.user_word_progress WHERE user_id = %s", uid) == 6
    again = in_processes([(uid, bodies)], answer_bodies_worker)[0]  # after a restart
    assert all(code == 200 and j["duplicate"] and j["xp_gain"] == 0 for code, j in again), again
    assert ledger(pg, uid) == (6, 60) and xp(pg, uid) == (60, 60)


# ============================================================================ daily plans

def plan_body(n):
    return {"version": 1, "date": today().isoformat(), "activities": [{"id": "new", "word_ids": [f"w{n}"]}]}


def test_twenty_concurrent_plan_requests_store_one_plan(pg):
    from pg_allowance_worker import call_daily_plan
    uid = new_user(pg)
    res = threads(list(range(20)), lambda conn, n: call_daily_plan(
        conn, {"p_user_id": uid, "p_plan_date": today().isoformat(), "p_plan": plan_body(n)}))
    assert not [r for r in res if isinstance(r, str)], res
    assert Counter(r["status"] for r in res) == {"created": 1, "existing": 19}
    assert len({r["plan_id"] for r in res}) == 1 and len({json.dumps(r["plan"], sort_keys=True) for r in res}) == 1
    rows = plans(pg, uid)
    assert len(rows) == 1 and rows[0][0] == res[0]["plan_id"] and rows[0][2] == res[0]["plan"]
    winner = next(r for r in res if r["status"] == "created")["plan"]
    assert rows[0][2] == winner                                    # the stored plan is the first one written


def test_plan_retries_later_days_and_other_students(pg):
    from pg_allowance_worker import call_daily_plan
    a, b = new_user(pg), new_user(pg)
    d0, d1 = today().isoformat(), (today() + timedelta(days=1)).isoformat()
    first = call_daily_plan(pg, {"p_user_id": a, "p_plan_date": d0, "p_plan": plan_body(1)})
    retry = call_daily_plan(pg, {"p_user_id": a, "p_plan_date": d0, "p_plan": plan_body(2)})
    assert first["status"] == "created" and retry["status"] == "existing"
    assert retry["plan_id"] == first["plan_id"] and retry["plan"] == plan_body(1)  # frozen
    later = call_daily_plan(pg, {"p_user_id": a, "p_plan_date": d1, "p_plan": plan_body(3)})
    other = call_daily_plan(pg, {"p_user_id": b, "p_plan_date": d0, "p_plan": plan_body(4)})
    assert later["status"] == other["status"] == "created" and len({first["plan_id"], later["plan_id"], other["plan_id"]}) == 3
    assert len(plans(pg, a)) == 2 and len(plans(pg, b)) == 1


def test_many_students_create_plans_at_once(pg):
    from pg_allowance_worker import call_daily_plan
    users = [new_user(pg) for _ in range(5)]
    res = threads([u for u in users for _ in range(4)], lambda conn, u: call_daily_plan(
        conn, {"p_user_id": u, "p_plan_date": today().isoformat(), "p_plan": plan_body(0)}))
    assert Counter(r["status"] for r in res) == {"created": 5, "existing": 15}
    assert [len(plans(pg, u)) for u in users] == [1] * 5


def test_plan_requests_from_two_processes(pg):
    from pg_allowance_worker import plan_worker
    uid = new_user(pg)
    jobs = [{"user_id": uid, "day": today().isoformat(), "plan": plan_body(n)} for n in range(10)]
    res = [r for g in in_processes([jobs, jobs], plan_worker) for r in g]
    assert Counter(r["status"] for r in res) == {"created": 1, "existing": 19}, res
    assert len({r["plan_id"] for r in res}) == 1 and len(plans(pg, uid)) == 1


def test_plan_api_two_instances_and_clock_representations(pg):
    """/plan/today through the real route in two processes at once, with different ways
    of sending the same Indian clock (zone, alias, offset only)."""
    from pg_allowance_worker import plan_api_worker
    _app_words(pg)
    uid = new_user(pg)
    clocks = [{"tz": "Asia/Kolkata", "tz_offset": -330}, {"tz": "Asia/Calcutta"}, {"tz_offset": -330}] * 3
    res = [r for g in in_processes([(uid, clocks), (uid, clocks)], plan_api_worker) for r in g]
    assert all(code == 200 for code, *_ in res), res
    assert len({pid for _, pid, *_ in res}) == 1 and len({d for _, _, d, _ in res}) == 1
    assert len({json.dumps(acts, sort_keys=True) for *_, acts in res}) == 1
    assert len(plans(pg, uid)) == 1 and str(plans(pg, uid)[0][0]) == res[0][1]


def test_plan_api_travel_does_not_duplicate_plans(pg):
    """In this process: the same student moves between zones on one day."""
    from fastapi.testclient import TestClient
    import server
    from pg_allowance_worker import make_pg_repo
    from test_practice_flow import USER
    _app_words(pg)
    uid = new_user(pg)
    saved = server.repo
    server.repo = make_pg_repo(DSN, True)(uid)
    server.app.dependency_overrides[server.get_current_user] = lambda: {**USER, "user_id": uid}
    try:
        c = TestClient(server.app)
        east = c.get("/api/plan/today", params={"tz": "Pacific/Kiritimati"}).json()      # UTC+14
        west = c.get("/api/plan/today", params={"tz": "Pacific/Pago_Pago"}).json()       # UTC-11
        again = c.get("/api/plan/today", params={"tz": "Pacific/Kiritimati"}).json()
        # Flying west keeps the learning day (never moves back): the same stored plan.
        assert west["date"] == east["date"] and west["plan_id"] == east["plan_id"] == again["plan_id"]
        assert east["activities"] == west["activities"] == again["activities"]
        assert len(plans(pg, uid)) == 1
    finally:
        server.repo = saved
        server.app.dependency_overrides.clear()
