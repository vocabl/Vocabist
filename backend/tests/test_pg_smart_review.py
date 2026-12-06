"""Smart Review in a real PostgreSQL database (migration 017): columns and backfill,
public.record_answer writing the FSRS-6 state, public.review_queue / review_counts
against the Python implementation (smart_review.py), and measured timings at 1,000,
10,000 and 50,000 progress rows. Runs only against a local *_test database (CI)."""
import json
import os
import random
import statistics
import sys
import time
from datetime import date, datetime, timedelta, timezone

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

from test_pg_new_word_allowance import DSN, _safe_dsn, new_user, one  # noqa: E402

pytestmark = pytest.mark.skipif(not DSN, reason="VOCABIST_PG_TEST_DSN not set (PostgreSQL tests run in CI)")
MIGRATION = os.path.join(os.path.dirname(HERE), "migrations", "017_fsrs_review_state.sql")
WORDS = [f"sr_w{i:05d}" for i in range(400)]


def _apply(conn):
    with conn.cursor() as c:
        c.execute(open(MIGRATION).read())


@pytest.fixture(scope="module")
def pg():
    from pg_allowance_worker import connect
    conn = connect(_safe_dsn())
    _apply(conn)       # CI applied it already; other test files may re-apply 013's record_answer
    with conn.cursor() as c:
        c.execute("INSERT INTO public.words (id, headword, canonical_key) "
                  "SELECT w, w, w FROM unnest(%s::text[]) w ON CONFLICT (id) DO NOTHING", (WORDS,))
    yield conn
    conn.close()


def rows(conn, sql, *args):
    from psycopg2.extras import RealDictCursor
    from pg_allowance_worker import _plain
    with conn.cursor(cursor_factory=RealDictCursor) as c:
        c.execute(sql, args)
        return [{k: _plain(v) for k, v in r.items()} for r in c.fetchall()]


def insert_progress(conn, uid, wid, **cols):
    cols = {"status": "LEARNING", "times_seen": 1, **cols}
    names = ", ".join(["user_id", "word_id", *cols])
    marks = ", ".join(["%s"] * (2 + len(cols)))
    vals = [json.dumps(v) if isinstance(v, dict) else v for v in cols.values()]
    with conn.cursor() as c:
        c.execute(f"INSERT INTO public.user_word_progress ({names}) VALUES ({marks})", (uid, wid, *vals))


NOW = datetime.now(timezone.utc).replace(microsecond=0)


# ---------------------------------------------------------------------------- migration

def test_migration_is_idempotent_and_server_only(pg):
    _apply(pg)
    cols = {r["column_name"] for r in rows(pg, "SELECT column_name FROM information_schema.columns "
                                               "WHERE table_name = 'user_word_progress'")}
    assert {"srs_stability", "srs_difficulty", "srs_state", "srs_reps", "srs_lapses",
            "scheduler_version", "skills", "first_mastered_at"} <= cols
    assert one(pg, "SELECT count(*) FROM pg_indexes WHERE indexname = 'uwp_due_all_idx'") == 1
    for sig in ("public.review_queue(text, timestamptz, integer, integer, integer)",
                "public.review_counts(text, timestamptz, integer)",
                "public.record_answer(text, text, text, date, integer, integer, jsonb, jsonb, integer, boolean)"):
        assert one(pg, "SELECT has_function_privilege('anon', %s, 'EXECUTE')", sig) is False
        assert one(pg, "SELECT has_function_privilege('authenticated', %s, 'EXECUTE')", sig) is False
        assert one(pg, "SELECT has_function_privilege('service_role', %s, 'EXECUTE')", sig) is True


def test_backfill_keeps_schedules_and_mastery(pg):
    uid = new_user(pg)
    due_at = NOW + timedelta(days=12)
    insert_progress(pg, uid, WORDS[0], status="MASTERED", times_seen=9, times_correct=9, review_interval=30,
                    difficulty=0.2, last_reviewed_at=NOW - timedelta(days=18), next_review_at=due_at,
                    updated_at=NOW - timedelta(days=18))
    insert_progress(pg, uid, WORDS[1], status="LEARNING", times_seen=2, review_interval=0, difficulty=0.7,
                    last_reviewed_at=NOW - timedelta(days=1), next_review_at=None)
    insert_progress(pg, uid, WORDS[2], status="NEW", times_seen=0)
    with pg.cursor() as c:       # recorded answers: two spellings, one fill-blank, one wrong MCQ
        for mode, ok in (("spelling", True), ("spelling", True), ("fill_blank", True), ("multiple_choice", False)):
            c.execute("INSERT INTO public.analytics_events (user_id, event, props) VALUES (%s, 'answer_submitted', %s)",
                      (uid, json.dumps({"word_id": WORDS[0], "mode": mode, "correct": ok})))
    _apply(pg)
    m, l, n = (rows(pg, "SELECT * FROM public.user_word_progress WHERE user_id = %s AND word_id = %s", uid, w)[0]
               for w in WORDS[:3])
    assert m["status"] == "MASTERED" and m["next_review_at"] == due_at          # nothing reset or made due
    assert m["srs_stability"] == 30 and m["srs_difficulty"] == pytest.approx(2.8)
    assert m["srs_state"] == 2 and m["scheduler_version"] == 1 and m["srs_reps"] == 9
    assert m["skills"] == {"recognition": 0, "recall": 2, "context": 1, "listening": 0, "legacy_mastered": True}
    assert m["first_mastered_at"] is not None
    assert l["srs_stability"] == 1 and l["skills"]["legacy_mastered"] is False and l["first_mastered_at"] is None
    assert l["next_review_at"] == l["last_reviewed_at"] + timedelta(days=1)    # had no date: one interval on
    assert n["scheduler_version"] is None and n["srs_stability"] is None       # never answered: untouched
    # a second run changes nothing, also for rows FSRS-6 has updated since
    with pg.cursor() as c:
        c.execute("UPDATE public.user_word_progress SET srs_stability = 77, scheduler_version = 2 "
                  "WHERE user_id = %s AND word_id = %s", (uid, WORDS[1]))
    _apply(pg)
    assert one(pg, "SELECT srs_stability FROM public.user_word_progress WHERE user_id = %s AND word_id = %s",
               uid, WORDS[1]) == 77


# ---------------------------------------------------------------------------- record_answer

def _record(pg, uid, wid, prev, correct, mode, now, attempt):
    import smart_review as sr
    from db.supabase_repo import record_answer_params
    from pg_allowance_worker import call_record_answer
    upd = sr.review_update(prev, correct, 4000, {"cefr": "B1"}, now, mode=mode, fuzz_key=attempt)
    doc = {"user_id": uid, "word_id": wid, **sr.storable(upd)}
    props = {"word_id": wid, "correct": correct, "mode": mode, "rating": upd["srs_rating"]}
    expected = int(prev["times_seen"]) if prev else None
    r = call_record_answer(pg, record_answer_params(uid, wid, attempt, now.date(), None, expected, doc, props,
                                                    10 if correct else 2, False))
    return r, upd


def test_record_answer_stores_the_fsrs_state(pg):
    uid, wid = new_user(pg), WORDS[10]
    r, upd = _record(pg, uid, wid, None, True, "multiple_choice", NOW, "sr-att-0001")
    assert r["status"] == "recorded"
    row = rows(pg, "SELECT * FROM public.user_word_progress WHERE user_id = %s AND word_id = %s", uid, wid)[0]
    assert row["srs_stability"] == pytest.approx(upd["srs_stability"]) and row["srs_state"] == 2
    assert row["scheduler_version"] == 2 and row["srs_reps"] == 1 and row["skills"]["recognition"] == 1
    assert row["next_review_at"] == upd["next_review_at"]
    r2, upd2 = _record(pg, uid, wid, row, True, "spelling", NOW + timedelta(days=2), "sr-att-0002")
    row2 = rows(pg, "SELECT * FROM public.user_word_progress WHERE user_id = %s AND word_id = %s", uid, wid)[0]
    assert r2["status"] == "recorded" and row2["srs_reps"] == 2 and row2["skills"]["recall"] == 1
    assert row2["srs_stability"] > row["srs_stability"]
    ev = rows(pg, "SELECT props FROM public.analytics_events WHERE user_id = %s AND event = 'answer_submitted' "
                  "ORDER BY id", uid)
    assert [e["props"]["rating"] for e in ev] == ["hard", "good"]


def test_record_answer_keeps_fsrs_state_and_first_mastery_when_not_sent(pg):
    """An older API release (no FSRS keys) must not wipe the state; first_mastered_at
    is historical and never overwritten."""
    from db.supabase_repo import record_answer_params
    from pg_allowance_worker import call_record_answer
    uid, wid = new_user(pg), WORDS[11]
    first = NOW - timedelta(days=40)
    insert_progress(pg, uid, wid, times_seen=5, srs_stability=33.0, srs_difficulty=4.0, srs_state=2,
                    scheduler_version=2, skills={"recall": 2}, first_mastered_at=first, status="MASTERED")
    doc = {"status": "RECALLING", "times_seen": 6, "first_mastered_at": NOW.isoformat(),
           "next_review_at": (NOW + timedelta(days=3)).isoformat(), "last_reviewed_at": NOW.isoformat()}
    r = call_record_answer(pg, record_answer_params(uid, wid, "sr-att-0003", NOW.date(), None, 5, doc,
                                                    {"correct": False}, 2, False))
    assert r["status"] == "recorded"
    row = rows(pg, "SELECT * FROM public.user_word_progress WHERE user_id = %s AND word_id = %s", uid, wid)[0]
    assert row["srs_stability"] == 33.0 and row["skills"] == {"recall": 2} and row["first_mastered_at"] == first
    assert row["status"] == "RECALLING"


def test_record_answer_rejects_out_of_range_state(pg):
    import psycopg2
    from db.supabase_repo import record_answer_params
    from pg_allowance_worker import call_record_answer
    uid = new_user(pg)
    with pytest.raises(psycopg2.Error):
        call_record_answer(pg, record_answer_params(uid, WORDS[12], "sr-att-0004", NOW.date(), None, None,
                                                    {"times_seen": 1, "srs_difficulty": 42}, {}, 10, False))
    assert one(pg, "SELECT count(*) FROM public.user_word_progress WHERE user_id = %s", uid) == 0
    assert one(pg, "SELECT xp FROM public.users WHERE user_id = %s", uid) == 0          # rolled back


# ---------------------------------------------------------------------------- queue

def _random_rows(pg, uid, n, rng):
    statuses = ["SEEN", "LEARNING", "RECALLING", "MASTERED"]
    with pg.cursor() as c:
        for i in range(n):
            last = NOW - timedelta(days=rng.randint(0, 120), hours=rng.randint(0, 23))
            s = round(rng.uniform(0.3, 90), 3)
            c.execute("""INSERT INTO public.user_word_progress (user_id, word_id, status, times_seen,
                           srs_stability, srs_difficulty, srs_state, scheduler_version, last_reviewed_at,
                           next_review_at, review_interval)
                         VALUES (%s, %s, %s, 3, %s, 5, 2, 2, %s, %s, %s)""",
                      (uid, WORDS[i], rng.choice(statuses), s if rng.random() > 0.1 else None, last,
                       last + timedelta(days=rng.randint(0, 60), minutes=rng.randint(0, 600)) if rng.random() > 0.05
                       else None, rng.randint(0, 40)))


def _sql_queue(pg, uid, now, limit, offset, cap):
    return rows(pg, "SELECT * FROM public.review_queue(%s, %s, %s, %s, %s)", uid, now, limit, offset, cap)


def test_queue_matches_python_order_caps_and_pages(pg):
    import smart_review as sr
    rng = random.Random(17)
    uid = new_user(pg)
    _random_rows(pg, uid, 300, rng)
    allp = rows(pg, "SELECT * FROM public.user_word_progress WHERE user_id = %s", uid)
    for limit, offset in ((1, 0), (7, 0), (20, 0), (20, 20), (50, 100), (300, 0)):
        cap = sr.maintenance_cap(limit)
        got = [r["word_id"] for r in _sql_queue(pg, uid, NOW, limit, offset, cap)]
        want = [r["word_id"] for r in sr.build_queue(allp, NOW, limit, offset, cap)]
        assert got == want, (limit, offset)
    full = _sql_queue(pg, uid, NOW, 500, 0, 5)
    assert sum(r["status"] == "MASTERED" for r in full) == 5          # maintenance capped
    assert all(r["next_review_at"] <= NOW for r in full)
    assert len({r["word_id"] for r in full}) == len(full)
    counts = one(pg, "SELECT public.review_counts(%s, %s)", uid, NOW)
    want = sr.breakdown(allp, NOW)
    assert {k: counts[k] for k in want} == want


def test_queue_input_validation_and_isolation(pg):
    import psycopg2
    uid, other = new_user(pg), new_user(pg)
    insert_progress(pg, other, WORDS[20], next_review_at=NOW - timedelta(days=1))
    assert _sql_queue(pg, uid, NOW, 10, 0, 5) == []                  # never another student's rows
    for limit, offset, cap in ((0, 0, 5), (501, 0, 5), (10, -1, 5), (10, 0, -1)):
        with pytest.raises(psycopg2.Error):
            _sql_queue(pg, uid, NOW, limit, offset, cap)


def test_mastered_words_return_for_maintenance(pg):
    import smart_review as sr
    uid, wid = new_user(pg), WORDS[30]
    insert_progress(pg, uid, wid, status="MASTERED", times_seen=8, srs_stability=40.0, srs_difficulty=3.0,
                    srs_state=2, scheduler_version=2, last_reviewed_at=NOW - timedelta(days=41),
                    next_review_at=NOW - timedelta(hours=2))
    q = _sql_queue(pg, uid, NOW, 10, 0, sr.maintenance_cap(10))
    assert [r["word_id"] for r in q] == [wid]
    c = one(pg, "SELECT public.review_counts(%s, %s)", uid, NOW)
    assert c["maintenance_due"] == 1 and c["learning_due"] == 0 and c["due"] == 1


# ---------------------------------------------------------------------------- performance

PERF_SIZES = (1_000, 10_000, 50_000)


def _perf_user(pg, n):
    uid = new_user(pg)
    with pg.cursor() as c:
        c.execute("INSERT INTO public.words (id, headword, canonical_key) "
                  "SELECT 'perf_' || g, 'perf_' || g, 'perf_' || g FROM generate_series(1, %s) g "
                  "ON CONFLICT (id) DO NOTHING", (n,))
        # ~20 % due, 15 % mastered, stabilities 0.5-200 days, as in a long-used account
        c.execute("""
            INSERT INTO public.user_word_progress (user_id, word_id, status, times_seen, srs_stability,
                srs_difficulty, srs_state, scheduler_version, last_reviewed_at, next_review_at, review_interval)
            SELECT %s, 'perf_' || g,
                   CASE WHEN g %% 7 = 0 THEN 'MASTERED' WHEN g %% 3 = 0 THEN 'RECALLING' ELSE 'LEARNING' END,
                   3 + g %% 9, 0.5 + (g * 37 %% 2000) / 10.0, 1 + (g %% 90) / 10.0, 2, 2,
                   now() - make_interval(days => g %% 200),
                   now() + make_interval(days => (g * 13 %% 100) - 20, mins => g %% 1440),
                   g %% 60
            FROM generate_series(1, %s) g""", (uid, n))
        c.execute("ANALYZE public.user_word_progress")
    return uid


def _time(fn, runs=7):
    out = []
    for _ in range(runs):
        t = time.perf_counter()
        fn()
        out.append((time.perf_counter() - t) * 1000)
    return round(statistics.median(out), 2), round(max(out), 2)


def test_perf_queue_and_counts_at_scale(pg):
    """Real timings on the CI runner (pgvector/pgvector:pg16 container), printed as
    JSON. Bounds are generous ceilings to catch a full-table or quadratic regression,
    not targets."""
    import smart_review as sr
    report = {}
    for n in PERF_SIZES:
        uid = _perf_user(pg, n)
        due = one(pg, "SELECT count(*) FROM public.user_word_progress WHERE user_id = %s AND next_review_at <= now()", uid)
        q_med, q_max = _time(lambda: _sql_queue(pg, uid, datetime.now(timezone.utc), 20, 0, 5))
        p_med, p_max = _time(lambda: _sql_queue(pg, uid, datetime.now(timezone.utc), 20, 200, 5))
        c_med, c_max = _time(lambda: one(pg, "SELECT public.review_counts(%s, now())", uid))

        def python_path():
            allp = rows(pg, "SELECT * FROM public.user_word_progress WHERE user_id = %s", uid)
            sr.build_queue(allp, datetime.now(timezone.utc), 20)
        py_med, py_max = _time(python_path, runs=3)
        with pg.cursor() as c:
            c.execute("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) SELECT * FROM public.review_queue(%s, now(), 20, 0, 5)",
                      (uid,))
            fn_plan = c.fetchone()[0][0]
            c.execute("""EXPLAIN (ANALYZE, BUFFERS, FORMAT TEXT)
                         SELECT p.id FROM public.user_word_progress p
                         WHERE p.user_id = %s AND p.next_review_at <= now()""", (uid,))
            scan_plan = "\n".join(r[0] for r in c.fetchall())
        report[n] = {"rows": n, "due": due,
                     "review_queue_ms": {"median": q_med, "max": q_max},
                     "review_queue_page_11_ms": {"median": p_med, "max": p_max},
                     "review_counts_ms": {"median": c_med, "max": c_max},
                     "python_full_read_and_sort_ms": {"median": py_med, "max": py_max},
                     "function_execution_ms": round(fn_plan["Execution Time"], 2),
                     "due_scan_plan": scan_plan}
        assert q_med < 3000 and c_med < 3000
        with pg.cursor() as c:
            c.execute("DELETE FROM public.user_word_progress WHERE user_id = %s", (uid,))
    sys.stderr.write("\nSMART_REVIEW_PERF " + json.dumps(report, indent=1) + "\n")


def test_perf_queue_with_many_users_and_concurrent_readers(pg):
    """1,000 and then 10,000 students with 20 progress rows each (200,000 rows), plus
    whatever earlier tests left: one student's queue must still come from the index,
    and 8 concurrent readers (separate connections) must not serialise. Real timings,
    printed as JSON; the ceilings only catch a full-table or quadratic regression."""
    import threading
    from pg_allowance_worker import connect
    report = {}
    with pg.cursor() as c:
        c.execute("INSERT INTO public.words (id, headword, canonical_key) "
                  "SELECT 'pm_' || g, 'pm_' || g, 'pm_' || g FROM generate_series(1, 20) g ON CONFLICT (id) DO NOTHING")
    made = 0
    for target in (1_000, 10_000):
        with pg.cursor() as c:
            c.execute("INSERT INTO public.users (user_id, email) SELECT 'user_pm_' || g, 'pm' || g || '@example.test' "
                      "FROM generate_series(%s, %s) g", (made + 1, target))
            c.execute("""
                INSERT INTO public.user_word_progress (user_id, word_id, status, times_seen, srs_stability,
                    srs_difficulty, srs_state, scheduler_version, last_reviewed_at, next_review_at)
                SELECT 'user_pm_' || u, 'pm_' || w,
                       CASE WHEN (u + w) %% 6 = 0 THEN 'MASTERED' ELSE 'LEARNING' END, 3,
                       1 + ((u * w) %% 60), 5, 2, 2, now() - make_interval(days => (u + w) %% 40),
                       now() + make_interval(days => ((u * 7 + w * 3) %% 30) - 10)
                FROM generate_series(%s, %s) u, generate_series(1, 20) w""", (made + 1, target))
            c.execute("ANALYZE public.user_word_progress")
            total = one(pg, "SELECT count(*) FROM public.user_word_progress")
        made = target
        uid = f"user_pm_{target // 2}"
        q_med, q_max = _time(lambda: _sql_queue(pg, uid, datetime.now(timezone.utc), 20, 0, 5))
        c_med, c_max = _time(lambda: one(pg, "SELECT public.review_counts(%s, now())", uid))
        with pg.cursor() as c:
            c.execute("EXPLAIN (ANALYZE, FORMAT TEXT) SELECT p.id FROM public.user_word_progress p "
                      "WHERE p.user_id = %s AND p.next_review_at <= now()", (uid,))
            plan = "\n".join(r[0] for r in c.fetchall())

        out, errors = [], []

        def reader(i):
            conn = connect(DSN)
            try:
                t = time.perf_counter()
                for k in range(25):
                    _sql_queue(conn, f"user_pm_{(i * 97 + k * 13) % target + 1}", datetime.now(timezone.utc), 20, 0, 5)
                out.append((time.perf_counter() - t) * 1000 / 25)
            except Exception as e:
                errors.append(type(e).__name__)
            finally:
                conn.close()
        ts = [threading.Thread(target=reader, args=(i,)) for i in range(8)]
        t0 = time.perf_counter()
        for t in ts:
            t.start()
        for t in ts:
            t.join()
        wall = (time.perf_counter() - t0) * 1000
        assert not errors, errors
        report[target] = {"students": target, "progress_rows_in_table": total,
                          "one_student_queue_ms": {"median": q_med, "max": q_max},
                          "one_student_counts_ms": {"median": c_med, "max": c_max},
                          "concurrent_8x25_queue_calls_wall_ms": round(wall, 1),
                          "concurrent_mean_ms_per_call": round(statistics.mean(out), 2),
                          "plan": plan}
        assert "Seq Scan" not in plan, plan                     # one student out of many: index only
        assert q_med < 1000 and c_med < 1000
    sys.stderr.write("\nSMART_REVIEW_PERF_MANY_USERS " + json.dumps(report, indent=1) + "\n")
