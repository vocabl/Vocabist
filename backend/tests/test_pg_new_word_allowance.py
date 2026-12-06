"""Daily new-word allowance in a real PostgreSQL database (migration 012,
public.start_new_word): independent connections, threads and separate processes.

Runs only when VOCABIST_PG_TEST_DSN points at a local *_test database (CI provisions
one with migrations 001-011, see .github/workflows/backend-auth-tests.yml). It never
runs against Supabase or any non-test database. Each test uses fresh user ids.
"""
import json
import multiprocessing as mp
import os
import sys
import threading
import uuid
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from urllib.parse import urlparse

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

DSN = os.environ.get("VOCABIST_PG_TEST_DSN", "")
pytestmark = pytest.mark.skipif(not DSN, reason="VOCABIST_PG_TEST_DSN not set (PostgreSQL tests run in CI)")

MIGRATION = os.path.join(os.path.dirname(HERE), "migrations", "012_atomic_new_word_allowance.sql")
LIMIT = 8
WORDS = [f"pgw{i:02d}" for i in range(40)]


def _safe_dsn():
    u = urlparse(DSN)
    assert u.hostname in ("localhost", "127.0.0.1", "postgres"), "PostgreSQL tests only run on a local server"
    assert (u.path or "").lstrip("/").endswith("_test"), "PostgreSQL tests only run on a *_test database"
    return DSN


@pytest.fixture(scope="module")
def pg():
    from pg_allowance_worker import connect
    conn = connect(_safe_dsn())
    with conn.cursor() as c:
        c.execute(open(MIGRATION).read())                  # idempotent; CI applied it already
        for w in WORDS:
            c.execute("INSERT INTO public.words (id, headword, canonical_key) VALUES (%s, %s, %s) "
                      "ON CONFLICT (id) DO NOTHING", (w, w, w))
    yield conn
    conn.close()


def today():
    return datetime.now(timezone.utc).date()


def new_user(pg, tz=None):
    uid = "user_pg_" + uuid.uuid4().hex[:12]
    with pg.cursor() as c:
        c.execute("INSERT INTO public.users (user_id, email) VALUES (%s, %s)", (uid, f"{uid}@example.test"))
        c.execute("INSERT INTO public.profiles (user_id, preferences) VALUES (%s, %s::jsonb)",
                  (uid, json.dumps({"timezone": tz} if tz else {})))
    return uid


def call(pg, uid, wid, day=None, limit=LIMIT, attempt=None, props=None):
    from pg_allowance_worker import call_start_new_word, sql_params
    return call_start_new_word(pg, sql_params(uid, wid, day or today(), limit, attempt, props=props))


def one(pg, sql, *args):
    with pg.cursor() as c:
        c.execute(sql, args)
        return c.fetchone()[0]


def started_rows(pg, uid, day=None):
    if day is None:
        return one(pg, "SELECT count(*) FROM public.user_word_progress WHERE user_id = %s", uid)
    return one(pg, "SELECT count(*) FROM public.user_word_progress WHERE user_id = %s AND first_learning_day = %s",
               uid, day)


def new_word_events(pg, uid):
    return one(pg, "SELECT count(*) FROM public.analytics_events WHERE user_id = %s AND event = 'answer_submitted' "
                   "AND props->>'new_word' = 'true'", uid)


def concurrently(jobs):
    """Run start_new_word for every job at the same moment, one connection per job."""
    from pg_allowance_worker import call_start_new_word, connect, sql_params
    barrier = threading.Barrier(len(jobs))
    out = [None] * len(jobs)

    def run(i, j):
        conn = connect(DSN)
        try:
            p = sql_params(j["user_id"], j["word_id"], j.get("day") or today(), j.get("limit", LIMIT), j.get("attempt_id"))
            barrier.wait(timeout=60)
            out[i] = call_start_new_word(conn, p)["status"]
        except Exception as e:
            out[i] = f"error:{type(e).__name__}"
        finally:
            conn.close()
    threads = [threading.Thread(target=run, args=(i, j)) for i, j in enumerate(jobs)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return out


def in_processes(groups, target):
    """One OS process per group (a simulated API instance), all released together.
    A group is a list of jobs (target(dsn, barrier, jobs, out)) or a tuple whose second
    item is the list of work items (target(dsn, barrier, *group, out))."""
    ctx = mp.get_context("spawn")
    barrier = ctx.Barrier(sum(len(g) if isinstance(g, list) else len(g[1]) for g in groups))
    out = ctx.Queue()
    procs = []
    for g in groups:
        args = (DSN, barrier, g, out) if isinstance(g, list) else (DSN, barrier, *g, out)
        procs.append(ctx.Process(target=target, args=args))
    for p in procs:
        p.start()
    results = [out.get(timeout=180) for _ in procs]
    for p in procs:
        p.join(timeout=60)
    return results


# ============================================================================ migration

def test_migration_adds_the_column_indexes_and_function_idempotently(pg):
    def snapshot():
        return (
            one(pg, "SELECT count(*) FROM information_schema.columns WHERE table_name = 'user_word_progress' "
                    "AND column_name = 'first_learning_day' AND data_type = 'date'"),
            one(pg, "SELECT count(*) FROM pg_indexes WHERE indexname IN "
                    "('uwp_user_first_day_idx', 'analytics_answer_attempt_idx')"),
            one(pg, "SELECT count(*) FROM pg_proc WHERE proname = 'start_new_word'"),
        )
    assert snapshot() == (1, 2, 1)
    with pg.cursor() as c:
        c.execute(open(MIGRATION).read())
        c.execute(open(MIGRATION).read())
    assert snapshot() == (1, 2, 1)
    assert one(pg, "SELECT has_function_privilege('service_role', "
                   "'public.start_new_word(text, text, date, integer, jsonb, jsonb, text)', 'EXECUTE')") is True
    assert one(pg, "SELECT has_function_privilege('anon', "
                   "'public.start_new_word(text, text, date, integer, jsonb, jsonb, text)', 'EXECUTE')") is False


def test_migration_backfills_only_missing_days(pg):
    india, nowhere, stamped, kept = new_user(pg, "Asia/Kolkata"), new_user(pg, "Mars/Olympus"), new_user(pg), new_user(pg)
    at = "2030-01-01T20:00:00+00:00"                     # Jan 2, 01:30 in India
    with pg.cursor() as c:
        for uid, wid, first in ((india, WORDS[0], None), (nowhere, WORDS[0], None), (stamped, WORDS[0], None),
                                (kept, WORDS[0], "2029-06-01")):
            c.execute("INSERT INTO public.user_word_progress (user_id, word_id, times_seen, created_at, first_learning_day) "
                      "VALUES (%s, %s, 1, %s, %s)", (uid, wid, at, first))
        c.execute("INSERT INTO public.analytics_events (user_id, event, props, created_at) VALUES "
                  "(%s, 'answer_submitted', %s::jsonb, %s)",
                  (stamped, json.dumps({"word_id": WORDS[0], "new_word": True, "local_date": "2029-12-31"}), at))
        c.execute(open(MIGRATION).read())
    day = lambda uid: one(pg, "SELECT first_learning_day FROM public.user_word_progress WHERE user_id = %s", uid)  # noqa: E731
    assert day(india) == date(2030, 1, 2)                 # stored zone
    assert day(nowhere) == date(2030, 1, 1)               # invalid zone -> UTC
    assert day(stamped) == date(2029, 12, 31)             # the stamped first answer wins
    assert day(kept) == date(2029, 6, 1)                  # existing values are never changed
    with pg.cursor() as c:
        c.execute(open(MIGRATION).read())
    assert (day(india), day(kept)) == (date(2030, 1, 2), date(2029, 6, 1))


def test_inputs_are_validated(pg):
    import psycopg2
    uid = new_user(pg)
    for bad in (today() - timedelta(days=2), today() + timedelta(days=4)):
        with pytest.raises(psycopg2.Error) as e:
            call(pg, uid, WORDS[0], day=bad)
        assert e.value.pgcode == "22023"
    with pytest.raises(psycopg2.Error):
        call(pg, uid, WORDS[0], limit=-1)
    assert started_rows(pg, uid) == 0


# ============================================================================ single decisions

def test_started_writes_the_progress_row_and_answer_together(pg):
    uid = new_user(pg)
    r = call(pg, uid, WORDS[0], attempt="s1:0")
    assert r["status"] == "started" and r["used"] == 1 and r["learning_day"] == today().isoformat()
    row = one(pg, "SELECT row_to_json(p) FROM public.user_word_progress p WHERE user_id = %s", uid)
    assert row["first_learning_day"] == today().isoformat() and row["times_seen"] == 1 and row["status"] != "NEW"
    ev = one(pg, "SELECT props FROM public.analytics_events WHERE user_id = %s", uid)
    assert ev["new_word"] is True and ev["local_date"] == today().isoformat() and ev["attempt_id"] == "s1:0"
    assert call(pg, uid, WORDS[0], attempt="s1:0")["status"] == "duplicate"
    assert call(pg, uid, WORDS[0], attempt="s2:0")["status"] == "exists"
    assert started_rows(pg, uid) == 1 and new_word_events(pg, uid) == 1


def test_allowance_exactly_exhausted(pg):
    uid = new_user(pg)
    assert [call(pg, uid, w)["status"] for w in WORDS[:LIMIT]] == ["started"] * LIMIT
    r = call(pg, uid, WORDS[LIMIT])
    assert r["status"] == "limit" and r["used"] == LIMIT
    assert started_rows(pg, uid) == LIMIT
    assert call(pg, uid, WORDS[LIMIT], limit=None)["status"] == "started"          # unlimited plan


# ============================================================================ concurrency

def test_twenty_concurrent_distinct_words_never_exceed_eight(pg):
    uid = new_user(pg)
    res = concurrently([{"user_id": uid, "word_id": w} for w in WORDS[:20]])
    assert Counter(res) == {"started": LIMIT, "limit": 12}, res
    assert started_rows(pg, uid, today()) == LIMIT and started_rows(pg, uid) == LIMIT
    assert new_word_events(pg, uid) == LIMIT


def test_concurrent_requests_for_the_same_word_start_it_once(pg):
    uid = new_user(pg)
    res = concurrently([{"user_id": uid, "word_id": WORDS[0], "attempt_id": f"s{i}:0"} for i in range(12)])
    assert Counter(res) == {"started": 1, "exists": 11}, res
    assert started_rows(pg, uid) == 1 and new_word_events(pg, uid) == 1


def test_simultaneous_submissions_and_retries_are_idempotent(pg):
    uid = new_user(pg)
    jobs = [{"user_id": uid, "word_id": w, "attempt_id": f"s:{i}", "limit": 5}
            for i, w in enumerate(WORDS[:8]) for _ in range(3)]                   # every attempt sent 3 times
    res = concurrently(jobs)
    by_attempt = {}
    for j, r in zip(jobs, res):
        by_attempt.setdefault(j["attempt_id"], []).append(r)
    started = [a for a, rs in by_attempt.items() if "started" in rs]
    assert len(started) == 5
    for a, rs in by_attempt.items():
        if a in started:
            assert sorted(rs) == ["duplicate", "duplicate", "started"], (a, rs)
        else:
            assert rs == ["limit"] * 3, (a, rs)
    assert started_rows(pg, uid) == 5 and new_word_events(pg, uid) == 5


def test_nearly_exhausted_allowance_admits_exactly_one_more(pg):
    uid = new_user(pg)
    for w in WORDS[:LIMIT - 1]:
        assert call(pg, uid, w)["status"] == "started"
    res = concurrently([{"user_id": uid, "word_id": w} for w in WORDS[LIMIT - 1:LIMIT + 9]])
    assert Counter(res) == {"started": 1, "limit": 9}, res
    assert started_rows(pg, uid) == LIMIT


def test_exhausted_allowance_admits_none(pg):
    uid = new_user(pg)
    for w in WORDS[:LIMIT]:
        call(pg, uid, w)
    res = concurrently([{"user_id": uid, "word_id": w} for w in WORDS[LIMIT:LIMIT + 10]])
    assert Counter(res) == {"limit": 10}, res
    assert started_rows(pg, uid) == LIMIT


def test_different_users_are_independent(pg):
    users = [new_user(pg) for _ in range(4)]
    res = concurrently([{"user_id": u, "word_id": w} for u in users for w in WORDS[:12]])
    assert Counter(res) == {"started": 4 * LIMIT, "limit": 4 * 4}, res
    assert [started_rows(pg, u) for u in users] == [LIMIT] * 4


def test_one_students_open_transaction_does_not_block_another(pg):
    import psycopg2
    from pg_allowance_worker import connect, sql_params
    a, b = new_user(pg), new_user(pg)
    holder, other_a, other_b = connect(DSN), connect(DSN), connect(DSN)
    try:
        holder.autocommit = False
        p = sql_params(a, WORDS[0], today(), LIMIT)
        with holder.cursor() as c:                          # transaction left open: holds a's lock
            c.execute("SELECT public.start_new_word(%s, %s, %s, %s, %s::jsonb, %s::jsonb, %s)",
                      (p["p_user_id"], p["p_word_id"], p["p_learning_day"], p["p_daily_limit"],
                       json.dumps(p["p_progress"]), json.dumps(p["p_answer_props"]), p["p_attempt_id"]))
        for conn in (other_a, other_b):
            with conn.cursor() as c:
                c.execute("SET lock_timeout = '1s'")
        from pg_allowance_worker import call_start_new_word
        assert call_start_new_word(other_b, sql_params(b, WORDS[0], today(), LIMIT))["status"] == "started"
        with pytest.raises(psycopg2.Error) as e:            # same student: waits for the lock
            call_start_new_word(other_a, sql_params(a, WORDS[1], today(), LIMIT))
        assert e.value.pgcode == "55P03"
        holder.rollback()
        assert started_rows(pg, a) == 0                     # rolled back: nothing kept
        assert call_start_new_word(other_a, sql_params(a, WORDS[1], today(), LIMIT))["status"] == "started"
    finally:
        for conn in (holder, other_a, other_b):
            conn.close()


def test_rollback_after_a_failure_keeps_nothing(pg):
    import psycopg2
    uid = new_user(pg)
    call(pg, uid, WORDS[0])
    with pg.cursor() as c:                                  # fail inside the transaction, after the progress insert
        c.execute("""
            CREATE OR REPLACE FUNCTION public.test_fail_answer() RETURNS trigger LANGUAGE plpgsql AS $$
            BEGIN
                IF NEW.props->>'inject_failure' = 'true' THEN RAISE EXCEPTION 'injected failure'; END IF;
                RETURN NEW;
            END $$;
            DROP TRIGGER IF EXISTS test_fail_answer ON public.analytics_events;
            CREATE TRIGGER test_fail_answer BEFORE INSERT ON public.analytics_events
                FOR EACH ROW EXECUTE FUNCTION public.test_fail_answer();""")
    try:
        with pytest.raises(psycopg2.Error):
            call(pg, uid, WORDS[1], attempt="s:1", props={"inject_failure": True})
    finally:
        with pg.cursor() as c:
            c.execute("DROP TRIGGER IF EXISTS test_fail_answer ON public.analytics_events; "
                      "DROP FUNCTION IF EXISTS public.test_fail_answer();")
    assert one(pg, "SELECT count(*) FROM public.user_word_progress WHERE user_id = %s AND word_id = %s",
               uid, WORDS[1]) == 0
    assert started_rows(pg, uid) == 1 and new_word_events(pg, uid) == 1
    assert call(pg, uid, WORDS[1], attempt="s:1")["status"] == "started"        # the retry succeeds


def test_learning_day_boundary_and_travel(pg):
    uid = new_user(pg)
    d0, d1 = today(), today() + timedelta(days=1)
    for w in WORDS[:LIMIT]:
        call(pg, uid, w, day=d0)
    assert call(pg, uid, WORDS[8], day=d0)["status"] == "limit"
    # The next learning day (local midnight, or flying east) has a fresh allowance.
    r = call(pg, uid, WORDS[8], day=d1)
    assert r["status"] == "started" and r["learning_day"] == d1.isoformat()
    # A request still on the earlier day (flying west, or a stale instance) cannot
    # reopen it: the word counts on the later day already in use.
    r = call(pg, uid, WORDS[9], day=d0)
    assert r["status"] == "started" and r["learning_day"] == d1.isoformat()
    assert one(pg, "SELECT first_learning_day FROM public.user_word_progress WHERE user_id = %s AND word_id = %s",
               uid, WORDS[9]) == d1
    assert one(pg, "SELECT props->>'local_date' FROM public.analytics_events WHERE user_id = %s "
                   "AND props->>'word_id' = %s", uid, WORDS[9]) == d1.isoformat()
    for w in WORDS[10:16]:
        call(pg, uid, w, day=d1)
    assert started_rows(pg, uid, d1) == LIMIT
    assert [call(pg, uid, w, day=d)["status"] for w, d in ((WORDS[16], d0), (WORDS[17], d1))] == ["limit", "limit"]
    assert started_rows(pg, uid, d0) == LIMIT and started_rows(pg, uid) == 2 * LIMIT


def test_concurrent_requests_across_a_learning_day_boundary(pg):
    uid = new_user(pg)
    d0, d1 = today(), today() + timedelta(days=1)
    jobs = [{"user_id": uid, "word_id": w, "day": d0 if i % 2 else d1} for i, w in enumerate(WORDS[:20])]
    res = concurrently(jobs)
    # Whatever the order, no day exceeds the limit and no word counts twice.
    assert started_rows(pg, uid, d0) <= LIMIT and started_rows(pg, uid, d1) <= LIMIT
    assert started_rows(pg, uid) == res.count("started") and new_word_events(pg, uid) == res.count("started")
    assert started_rows(pg, uid, d1) == LIMIT                # d1 requests alone fill d1
    assert one(pg, "SELECT count(DISTINCT word_id) FROM public.user_word_progress WHERE user_id = %s", uid) \
        == started_rows(pg, uid)


# ============================================================================ separate processes

def test_two_processes_with_independent_connections(pg):
    from pg_allowance_worker import sql_worker
    uid = new_user(pg)
    day = today().isoformat()
    a = [{"user_id": uid, "word_id": w, "day": day, "limit": LIMIT} for w in WORDS[:15]]
    b = [{"user_id": uid, "word_id": w, "day": day, "limit": LIMIT} for w in WORDS[7:22]]   # overlapping words
    res = [r for group in in_processes([a, b], sql_worker) for r in group]
    assert not [r for r in res if r.startswith("error")], res
    assert res.count("started") == LIMIT, res
    assert set(res) <= {"started", "limit", "exists"}
    assert started_rows(pg, uid) == LIMIT and new_word_events(pg, uid) == LIMIT


def test_two_api_instances_through_the_answer_route(pg):
    """Two processes, each running the real /practice/start and /practice/answer
    routes, answer the same ten new words at the same time (20 requests)."""
    from pg_allowance_worker import api_worker
    from test_practice_flow import WORDS as APP_WORDS
    with pg.cursor() as c:
        for w in APP_WORDS:
            c.execute("INSERT INTO public.words (id, headword, canonical_key) VALUES (%s, %s, %s) "
                      "ON CONFLICT (id) DO NOTHING", (w["id"], w["headword"], w["canonical_key"]))
    uid = new_user(pg)
    ids = sorted(w["id"] for w in APP_WORDS)
    codes = [c for group in in_processes([(uid, ids, "Asia/Kolkata"), (uid, ids, "Asia/Kolkata")], api_worker)
             for c in group]
    assert len(codes) == 2 * len(ids) and set(codes) <= {200, 409}, codes
    rows = started_rows(pg, uid)
    assert rows == LIMIT and new_word_events(pg, uid) == LIMIT
    assert codes.count(200) == 2 * LIMIT and codes.count(409) == 2 * (len(ids) - LIMIT), codes
    assert one(pg, "SELECT count(*) FROM public.analytics_events WHERE user_id = %s "
                   "AND event = 'answer_submitted'", uid) == 2 * LIMIT
    assert one(pg, "SELECT count(DISTINCT first_learning_day) FROM public.user_word_progress WHERE user_id = %s", uid) == 1
