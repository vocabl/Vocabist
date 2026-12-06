"""Resumable practice sessions in a real PostgreSQL database (migration 015): the stored
question snapshot, answered/skipped items, revision and status, with record_answer (013)
and complete_session (014) in the same transactions.

Independent connections, threads, separate OS processes, and fresh processes acting as
other devices (no local state at all: another phone, a reinstall) through the real
FastAPI routes. Runs only when VOCABIST_PG_TEST_DSN points at a local *_test database.
Every assertion reads persisted rows.
"""
import json
import multiprocessing as mp
import os
import sys
import threading
from collections import Counter

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

from test_pg_new_word_allowance import DSN, WORDS, _safe_dsn, in_processes, new_user, one, today  # noqa: E402

pytestmark = pytest.mark.skipif(not DSN, reason="VOCABIST_PG_TEST_DSN not set (PostgreSQL tests run in CI)")

MIGRATION_015 = os.path.join(os.path.dirname(HERE), "migrations", "015_universal_learning_continuity.sql")
FUNCTIONS = {
    "create_learning_session": "text, text, text, text, text, text, date, date, text, jsonb",
    "record_session_answer": "text, text, integer, text, text, date, integer, integer, jsonb, jsonb, integer, boolean",
    "skip_session_item": "text, text, integer",
    "abandon_learning_session": "text, text, integer",
    "complete_learning_session": "text, text, date, boolean, integer, integer, integer, text, jsonb",
    "touch_learning_session": "text, text",
}


@pytest.fixture(scope="module")
def pg():
    from pg_allowance_worker import connect
    conn = connect(_safe_dsn())
    with conn.cursor() as c:
        c.execute(open(MIGRATION_015).read())               # idempotent; CI applied it already
        for w in WORDS:
            c.execute("INSERT INTO public.words (id, headword, canonical_key) VALUES (%s, %s, %s) "
                      "ON CONFLICT (id) DO NOTHING", (w, w, w))
    yield conn
    conn.close()


# ---------------------------------------------------------------------------- helpers

def sid():
    from practice_session import new_session_id
    return new_session_id()


def questions_for(session, words, modes=None):
    return [{"question_id": f"{w}:meaning_mcq", "word_id": w, "mode": (modes or {}).get(i, "meaning_mcq"),
             "prompt": f"What does {w} mean?", "options": ["a", "b", "c", "d"], "answer": "a",
             "explanation": "secret", "metadata": {"option_notes": {"b": "no"}}, "attempt_key": f"{session}:{i}"}
            for i, w in enumerate(words)]


def create(conn, uid, session, n=5, key=None, words=None):
    from db.supabase_repo import create_learning_session_params
    from pg_allowance_worker import call_named
    return call_named(conn, "create_learning_session", create_learning_session_params(
        uid, session, key, "list", "x", None, None, today(), "Asia/Kolkata",
        questions_for(session, words or WORDS[:n])), jsonb=("p_questions",))


def answer(conn, uid, session, pos, correct=True, word=None):
    from pg_allowance_worker import session_answer_once
    return session_answer_once(conn, uid, session, pos, word or WORDS[pos], correct=correct)


def fn(conn, name, **params):
    from pg_allowance_worker import call_named
    return call_named(conn, name, {f"p_{k}": v for k, v in params.items()},
                      jsonb=tuple(f"p_{k}" for k, v in params.items() if isinstance(v, (dict, list))))


def row(pg, session):
    with pg.cursor() as c:
        c.execute("SELECT status, answered_count, skipped, revision, answered, completion, item_count "
                  "FROM public.learning_sessions WHERE session_id = %s", (session,))
        return c.fetchone()


def ledger(pg, uid):
    with pg.cursor() as c:
        c.execute("SELECT count(*), COALESCE(sum((props->>'xp_gain')::int), 0) FROM public.analytics_events "
                  "WHERE user_id = %s AND event = 'answer_submitted'", (uid,))
        return tuple(c.fetchone())


def xp(pg, uid):
    return one(pg, "SELECT xp FROM public.profiles WHERE user_id = %s", uid)


def threads(jobs, f):
    from pg_allowance_worker import connect
    barrier = threading.Barrier(len(jobs))
    out = [None] * len(jobs)

    def run(i, j):
        conn = connect(DSN)
        try:
            barrier.wait(timeout=60)
            out[i] = f(conn, j)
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


def device(user_id, steps):
    """Run a scripted device in a fresh OS process and return its log."""
    from pg_allowance_worker import device_worker
    ctx = mp.get_context("spawn")
    out = ctx.Queue()
    p = ctx.Process(target=device_worker, args=(DSN, user_id, steps, out))
    p.start()
    log = out.get(timeout=180)
    p.join(timeout=60)
    assert log and log[0][0] != "error", log
    return log


def _app_words(pg):
    from test_practice_flow import WORDS as APP_WORDS
    with pg.cursor() as c:
        for w in APP_WORDS:
            c.execute("INSERT INTO public.words (id, headword, canonical_key) VALUES (%s, %s, %s) "
                      "ON CONFLICT (id) DO NOTHING", (w["id"], w["headword"], w["canonical_key"]))
    return sorted(w["id"] for w in APP_WORDS)


# ============================================================================ migration

def test_migration_015_is_idempotent_and_server_only(pg):
    def snapshot():
        return (one(pg, "SELECT count(*) FROM pg_proc WHERE proname = ANY(%s)", list(FUNCTIONS)),
                one(pg, "SELECT count(*) FROM pg_indexes WHERE tablename = 'learning_sessions'"),
                one(pg, "SELECT relrowsecurity FROM pg_class WHERE relname = 'learning_sessions'"))
    before = snapshot()
    assert before[0] == len(FUNCTIONS) and before[1] >= 3 and before[2] is True
    with pg.cursor() as c:
        c.execute(open(MIGRATION_015).read())
    assert snapshot() == before
    for name, args in FUNCTIONS.items():
        sig = f"public.{name}({args})"
        assert one(pg, "SELECT has_function_privilege('service_role', %s, 'EXECUTE')", sig) is True
        assert one(pg, "SELECT has_function_privilege('anon', %s, 'EXECUTE')", sig) is False
        assert one(pg, "SELECT has_function_privilege('authenticated', %s, 'EXECUTE')", sig) is False
    assert one(pg, "SELECT has_table_privilege('anon', 'public.learning_sessions', 'SELECT')") is False


# ============================================================================ creating

def test_creation_is_idempotent_per_request_id(pg):
    uid, a, b = new_user(pg), sid(), sid()
    first = create(pg, uid, a, key="req-00000001")
    again = create(pg, uid, b, key="req-00000001")                # a retried start with a new session id
    assert first["status"] == "created" and again["status"] == "existing"
    assert again["session"]["session_id"] == a and again["questions"] == first["questions"]
    assert one(pg, "SELECT count(*) FROM public.learning_sessions WHERE user_id = %s", uid) == 1


def test_twenty_concurrent_starts_with_one_request_id_store_one_session(pg):
    uid = new_user(pg)
    res = threads(list(range(20)), lambda conn, n: create(conn, uid, sid(), key="req-concurrent"))
    assert Counter(r["status"] for r in res) == {"created": 1, "existing": 19}, res
    assert len({r["session"]["session_id"] for r in res}) == 1
    assert one(pg, "SELECT count(*) FROM public.learning_sessions WHERE user_id = %s", uid) == 1


# ============================================================================ answering

def test_answers_mark_items_once_and_duplicates_change_nothing(pg):
    uid, s = new_user(pg), sid()
    create(pg, uid, s, n=5)
    r = answer(pg, uid, s, 0)
    assert r["status"] == "recorded" and r["session"]["answered_count"] == 1 and r["session"]["revision"] == 2
    again = answer(pg, uid, s, 0, correct=False)
    assert again["status"] == "duplicate" and again["session"]["revision"] == 2
    assert row(pg, s)[:4] == ("active", 1, [], 2) and row(pg, s)[4] == {"0": {"correct": True, "word_id": WORDS[0],
                                                                               "attempt_id": f"{s}:0"}}
    assert ledger(pg, uid) == (1, 10) and xp(pg, uid) == 10


def test_twenty_concurrent_copies_of_one_item(pg):
    uid, s = new_user(pg), sid()
    create(pg, uid, s, n=5)
    res = threads(list(range(20)), lambda conn, n: answer(conn, uid, s, 2))
    assert Counter(r["status"] for r in res) == {"recorded": 1, "duplicate": 19}, res
    assert row(pg, s)[1:4] == (1, [], 2) and ledger(pg, uid) == (1, 10) and xp(pg, uid) == 10


def test_two_devices_answer_different_items_at_once(pg):
    uid, s = new_user(pg), sid()
    create(pg, uid, s, n=12, words=WORDS[:12])
    res = threads([p for p in range(12) for _ in range(2)], lambda conn, p: answer(conn, uid, s, p))
    assert Counter(r["status"] for r in res) == {"recorded": 12, "duplicate": 12}, res
    status, count, skipped, revision, answered, _, _ = row(pg, s)
    assert count == 12 and sorted(answered, key=int) == [str(i) for i in range(12)] and revision == 13
    assert ledger(pg, uid) == (12, 120) and xp(pg, uid) == 120


def test_items_that_do_not_belong_are_refused(pg):
    uid, s = new_user(pg), sid()
    create(pg, uid, s, n=3)
    assert answer(pg, uid, s, 1, word=WORDS[2])["status"] == "mismatch"       # another word at this position
    assert answer(pg, uid, s, 7)["status"] == "mismatch"                      # no such position
    other = new_user(pg)
    assert answer(pg, other, s, 0)["status"] == "no_session"                  # someone else's session
    for name in ("touch_learning_session",):
        assert fn(pg, name, user_id=other, session_id=s)["status"] == "no_session"
    assert fn(pg, "skip_session_item", user_id=other, session_id=s, position=0)["status"] == "no_session"
    assert fn(pg, "abandon_learning_session", user_id=other, session_id=s, expected_revision=1)["status"] == "no_session"
    assert row(pg, s)[1:4] == (0, [], 1) and ledger(pg, uid) == (0, 0) and ledger(pg, other) == (0, 0)


def test_new_word_limit_skips_the_item(pg):
    uid, s = new_user(pg), sid()
    create(pg, uid, s, n=3)
    from pg_allowance_worker import session_answer_once
    assert session_answer_once(pg, uid, s, 0, WORDS[0], limit=0)["status"] == "limit"
    assert row(pg, s)[1:4] == (0, [0], 2)
    assert fn(pg, "skip_session_item", user_id=uid, session_id=s, position=0)["session"]["revision"] == 2  # idempotent


def test_skip_is_idempotent_and_never_undoes_an_answer(pg):
    uid, s = new_user(pg), sid()
    create(pg, uid, s, n=3)
    answer(pg, uid, s, 0)
    assert fn(pg, "skip_session_item", user_id=uid, session_id=s, position=0)["session"]["skipped"] == []
    assert fn(pg, "skip_session_item", user_id=uid, session_id=s, position=1)["session"]["skipped"] == [1]
    assert fn(pg, "skip_session_item", user_id=uid, session_id=s, position=1)["session"]["revision"] == 3
    assert row(pg, s)[1:4] == (1, [1], 3)


def test_abandon_needs_the_current_revision(pg):
    uid, s = new_user(pg), sid()
    create(pg, uid, s, n=3)
    answer(pg, uid, s, 0)                                        # revision 2 (made "on another device")
    stale = fn(pg, "abandon_learning_session", user_id=uid, session_id=s, expected_revision=1)
    assert stale["status"] == "conflict" and stale["session"]["revision"] == 2 and row(pg, s)[0] == "active"
    done = fn(pg, "abandon_learning_session", user_id=uid, session_id=s, expected_revision=2)
    assert done["status"] == "abandoned" and row(pg, s)[0] == "abandoned"
    assert answer(pg, uid, s, 1)["status"] == "session_closed"   # no new answers
    assert answer(pg, uid, s, 0)["status"] == "duplicate"        # the recorded one is still known
    assert ledger(pg, uid) == (1, 10)


def test_completion_closes_the_session_once(pg):
    uid, s = new_user(pg), sid()
    create(pg, uid, s, n=3)
    for p in range(3):
        answer(pg, uid, s, p)
    res = threads(list(range(20)), lambda conn, n: fn(
        conn, "complete_learning_session", user_id=uid, session_id=s, learning_day=today().isoformat(),
        counted=True, answered=3, correct=3, duration_ms=1000, source="list", result={"summary": {"answered": 3}}))
    assert Counter(r["status"] for r in res) == {"completed": 1, "duplicate": 19}, res
    results = [r.get("result") or r["prior"]["result"] for r in res]
    assert all(x == results[0] for x in results)
    status, count, _, revision, _, completion, _ = row(pg, s)
    assert status == "completed" and revision == 5 and completion == results[0]
    assert one(pg, "SELECT count(*) FROM public.study_sessions WHERE user_id = %s", uid) == 1
    assert one(pg, "SELECT streak FROM public.profiles WHERE user_id = %s", uid) == 1
    assert answer(pg, uid, s, 0)["status"] == "duplicate"
    assert ledger(pg, uid) == (3, 30)


def test_failure_inside_an_answer_leaves_the_session_unchanged(pg):
    import psycopg2
    uid, s = new_user(pg), sid()
    create(pg, uid, s, n=3)
    with pg.cursor() as c:
        c.execute("""
            CREATE OR REPLACE FUNCTION public.test_fail_session() RETURNS trigger LANGUAGE plpgsql AS $$
            BEGIN IF NEW.event = 'answer_submitted' THEN RAISE EXCEPTION 'injected failure'; END IF; RETURN NEW; END $$;
            DROP TRIGGER IF EXISTS test_fail_session ON public.analytics_events;
            CREATE TRIGGER test_fail_session BEFORE INSERT ON public.analytics_events
                FOR EACH ROW EXECUTE FUNCTION public.test_fail_session();""")
    try:
        with pytest.raises(psycopg2.Error):
            answer(pg, uid, s, 0)
    finally:
        with pg.cursor() as c:
            c.execute("DROP TRIGGER IF EXISTS test_fail_session ON public.analytics_events; "
                      "DROP FUNCTION IF EXISTS public.test_fail_session();")
    assert row(pg, s)[1:4] == (0, [], 1) and ledger(pg, uid) == (0, 0) and xp(pg, uid) == 0
    assert answer(pg, uid, s, 0)["status"] == "recorded" and row(pg, s)[1] == 1


def test_connection_lost_before_commit_keeps_nothing(pg):
    from pg_allowance_worker import connect, session_answer_once
    uid, s = new_user(pg), sid()
    create(pg, uid, s, n=3)
    holder = connect(DSN)
    holder.autocommit = False
    assert session_answer_once(holder, uid, s, 0, WORDS[0])["status"] == "recorded"
    with pg.cursor() as c:
        c.execute("SELECT pg_terminate_backend(%s)", (holder.get_backend_pid(),))
    holder.close()
    assert row(pg, s)[1:4] == (0, [], 1) and ledger(pg, uid) == (0, 0)
    assert answer(pg, uid, s, 0)["status"] == "recorded"


def test_two_processes_answer_the_same_session(pg):
    from pg_allowance_worker import session_answer_worker
    uid, s = new_user(pg), sid()
    create(pg, uid, s, n=10, words=WORDS[:10])
    jobs = [{"user_id": uid, "session_id": s, "position": p, "word_id": WORDS[p]} for p in range(10)]
    res = [r for g in in_processes([jobs, jobs], session_answer_worker) for r in g]
    assert Counter(res) == {"recorded": 10, "duplicate": 10}, res
    assert row(pg, s)[1] == 10 and ledger(pg, uid) == (10, 100) and xp(pg, uid) == 100


# ============================================================================ devices, through the API

def test_android_then_ios_continue_at_the_next_question_and_finish_once(pg):
    ids = _app_words(pg)
    uid = new_user(pg)
    # "Android": starts a session of 6 words and answers 3, then is closed.
    a = device(uid, [{"op": "start", "params": {"source": "list", "ref": ",".join(ids[:6]),
                                                "request_id": "android-0001"}},
                     {"op": "answer", "n": 3}])
    sid_a = a[0][2]["session_id"]
    assert a[1][1] == 200 and a[1][2]["session"]["answered_count"] == 3
    # "iOS" / a reinstall: a new process with no local state signs in and asks the server.
    b = device(uid, [{"op": "active"}, {"op": "resume"}, {"op": "answer", "n": 10, "correct": False},
                     {"op": "complete"}, {"op": "get"}])
    active = b[0][2]["session"]
    assert active["session_id"] == sid_a and active["answered_count"] == 3 and active["next_position"] == 3
    assert active["next_question"]["word_id"] == active["questions"][3]["word_id"]
    assert "answer" not in active["next_question"] and "correct_answer" not in active["next_question"]
    assert [q["word_id"] for q in active["questions"]] == [q["word_id"] for q in a[0][2]["questions"]]  # same order
    assert b[1][2]["session"]["revision"] == active["revision"]                  # resuming changes nothing
    assert b[2][1] == 200 and b[2][2]["session"]["next_position"] is None
    assert b[3][1] == 200 and b[3][2]["recorded"] is True and b[3][2]["session"]["status"] == "completed"
    assert b[4][2]["session"]["status"] == "completed" and b[4][2]["session"]["completion"]["summary"]["answered"] == 6
    assert ledger(pg, uid) == (6, 3 * 10 + 3 * 2) and xp(pg, uid) == 36
    assert one(pg, "SELECT count(*) FROM public.study_sessions WHERE user_id = %s", uid) == 1
    # A third device sees it finished; completing again changes nothing.
    c = device(uid, [{"op": "active"}, {"op": "get", "sid": sid_a}, {"op": "resume", "sid": sid_a}])
    assert c[0][2]["session"] is None and c[1][2]["session"]["status"] == "completed"
    assert one(pg, "SELECT count(*) FROM public.analytics_events WHERE user_id = %s "
                   "AND event = 'learning_session_completed'", uid) == 1


def test_a_retried_start_returns_the_same_session(pg):
    ids = _app_words(pg)
    uid = new_user(pg)
    log = device(uid, [{"op": "start", "params": {"source": "list", "ref": ",".join(ids[:4]), "request_id": "retry-0001"}},
                       {"op": "answer", "n": 4},
                       {"op": "start", "params": {"source": "list", "ref": ",".join(ids[:4]), "request_id": "retry-0001"}}])
    first, again = log[0][2], log[2][2]
    assert again["session_id"] == first["session_id"] and again["already_started"] is True
    assert [q["attempt_key"] for q in again["questions"]] == [q["attempt_key"] for q in first["questions"]]
    assert one(pg, "SELECT count(*) FROM public.learning_sessions WHERE user_id = %s", uid) == 1


def test_two_devices_answer_the_same_question_at_once(pg):
    from pg_allowance_worker import answer_bodies_worker
    ids = _app_words(pg)
    uid = new_user(pg)
    a = device(uid, [{"op": "start", "params": {"source": "list", "ref": ",".join(ids[:3]), "request_id": "both-0001"}},
                     {"op": "answer", "n": 1}, {"op": "active"}])
    nq = a[2][2]["session"]["next_question"]
    body = {"word_id": nq["word_id"], "mode": nq["mode"], "answer": "definitely-wrong", "response_time_ms": 3000,
            "session_id": a[0][2]["session_id"], "attempt_id": nq["attempt_key"], "tz": "Asia/Kolkata"}
    res = [r for g in in_processes([(uid, [body] * 5), (uid, [body] * 5)], answer_bodies_worker) for r in g]
    assert all(code == 200 for code, _ in res), res
    assert Counter(j["duplicate"] for _, j in res) == {False: 1, True: 9}
    assert {j["session"]["answered_count"] for _, j in res} == {2}
    assert ledger(pg, uid) == (2, 12) and xp(pg, uid) == 12


def test_abandoned_session_is_not_offered_and_a_stale_device_cannot_discard(pg):
    ids = _app_words(pg)
    uid = new_user(pg)
    a = device(uid, [{"op": "start", "params": {"source": "list", "ref": ",".join(ids[:3]), "request_id": "aban-0001"}},
                     {"op": "answer", "n": 1}])
    rev_seen = a[1][2]["session"]["revision"]
    b = device(uid, [{"op": "active"}, {"op": "answer", "n": 1, "correct": False}])         # progress elsewhere
    assert b[1][2]["session"]["revision"] == rev_seen + 1
    c = device(uid, [{"op": "active"}, {"op": "abandon", "revision": rev_seen}])            # an old view
    assert c[1][1] == 409 and c[1][2]["detail"]["session"]["revision"] == rev_seen + 1
    d = device(uid, [{"op": "active"}, {"op": "abandon", "revision": rev_seen + 1}, {"op": "active"}])
    assert d[1][1] == 200 and d[1][2]["session"]["status"] == "abandoned" and d[2][2]["session"] is None
    assert ledger(pg, uid) == (2, 12)                          # recorded answers stay
