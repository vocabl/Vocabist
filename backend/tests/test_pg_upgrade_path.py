"""Upgrade from a representative pre-012 database (tests/pg_legacy_fixture.py, inserted
by CI after 001-011 and before 012-019): every row survives, the documented backfills
happen, nothing becomes due or reset because of a migration, legacy Pro keeps its
access, and the upgraded rows work with the current functions. Runs only in CI."""
import os
import sys
from datetime import date, datetime, timedelta, timezone

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

from test_pg_new_word_allowance import DSN, _safe_dsn, one  # noqa: E402
import pg_legacy_fixture as L  # noqa: E402

pytestmark = pytest.mark.skipif(not DSN or os.environ.get("VOCABIST_PG_LEGACY_FIXTURE") != "1",
                                reason="needs the CI database with the legacy fixture (VOCABIST_PG_LEGACY_FIXTURE=1)")


@pytest.fixture(scope="module")
def pg():
    from pg_allowance_worker import connect
    conn = connect(_safe_dsn())
    with conn.cursor() as c:     # other test files re-apply 013's record_answer; 017's is the current one
        c.execute(open(os.path.join(os.path.dirname(HERE), "migrations", "017_fsrs_review_state.sql")).read())
    yield conn
    conn.close()


def rows(conn, sql, *args):
    from psycopg2.extras import RealDictCursor
    from pg_allowance_worker import _plain
    with conn.cursor(cursor_factory=RealDictCursor) as c:
        c.execute(sql, args)
        return [{k: _plain(v) for k, v in r.items()} for r in c.fetchall()]


def progress(pg):
    return {r["word_id"]: r for r in rows(pg, "SELECT * FROM public.user_word_progress WHERE user_id = %s", L.FREE)}


def test_every_legacy_row_survived_unchanged(pg):
    p = progress(pg)
    assert set(p) == set(L.PROGRESS)
    for wid, (st, ivl, diff, seen, ok, nr) in L.PROGRESS.items():
        r = p[wid]
        assert (r["status"], r["review_interval"], r["times_seen"], r["times_correct"]) == (st, ivl, seen, ok), wid
        assert r["difficulty"] == pytest.approx(diff) and r["last_reviewed_at"] == L.T
        if nr is not None:
            assert r["next_review_at"] == nr, wid                 # due dates kept: nothing made due
    assert one(pg, "SELECT count(*) FROM public.analytics_events WHERE user_id = %s AND event = 'answer_submitted'",
               L.FREE) == len(L.ANSWERS)
    assert one(pg, "SELECT count(*) FROM public.study_sessions WHERE user_id = %s", L.FREE) == 1
    assert one(pg, "SELECT count(*) FROM public.user_sessions WHERE user_id = %s", L.FREE) == 1
    for uid in (L.FREE, L.PRO):
        assert one(pg, "SELECT xp FROM public.users WHERE user_id = %s", uid) == 120


def test_012_backfilled_the_learning_day_in_the_students_zone(pg):
    # created 22:30 UTC on 1 October = 00:30 on 2 October in Berlin
    assert {r["first_learning_day"] for r in progress(pg).values()} == {date(2026, 10, 2)}


def test_017_backfill_estimates_memory_without_resetting_anyone(pg):
    p = progress(pg)
    a, c, n = p["lw_abate"], p["lw_candid"], p["lw_novice"]
    assert a["srs_stability"] == 30 and a["srs_difficulty"] == pytest.approx(2.8) and a["srs_state"] == 2
    assert a["scheduler_version"] == 1 and a["status"] == "MASTERED"
    assert a["skills"] == {"recognition": 1, "recall": 1, "context": 1, "listening": 0, "legacy_mastered": True}
    assert a["first_mastered_at"] == L.T                              # updated_at of the mastered row
    assert c["skills"]["recall"] == 1 and c["skills"]["recognition"] == 0     # the wrong MCQ does not count
    assert c["srs_stability"] == 2 and c["first_mastered_at"] is None
    assert n["next_review_at"] == L.T + timedelta(days=1)             # no date before: one interval on
    assert all(r["status"] != "NEW" for r in p.values())


def test_016_keeps_legacy_pro_and_grants_nothing_new(pg):
    assert rows(pg, "SELECT tier, pro_until FROM public.users WHERE user_id = %s", L.PRO)[0] == \
        {"tier": "pro", "pro_until": None}
    assert rows(pg, "SELECT tier FROM public.users WHERE user_id = %s", L.FREE)[0]["tier"] == "free"
    assert one(pg, "SELECT count(*) FROM public.entitlement_grants WHERE user_id IN (%s, %s)", L.FREE, L.PRO) == 0
    assert one(pg, "SELECT status FROM public.subscriptions WHERE user_id = %s", L.PRO) == "active"


def test_019_protects_the_legacy_tables(pg):
    for t in ("user_sessions", "users", "user_word_progress", "analytics_events"):
        assert one(pg, "SELECT relrowsecurity FROM pg_class WHERE oid = %s::regclass", f"public.{t}") is True
        assert one(pg, "SELECT has_table_privilege('anon', %s, 'SELECT')", f"public.{t}") is False


def test_an_upgraded_row_accepts_answers_once(pg):
    import smart_review as sr
    from db.supabase_repo import record_answer_params
    from pg_allowance_worker import call_record_answer
    prev = progress(pg)["lw_candid"]
    now = datetime.now(timezone.utc)
    upd = sr.review_update(prev, True, 4000, {"cefr": "B1"}, now, mode="spelling", fuzz_key="legacy-att-0001")
    doc = {"user_id": L.FREE, "word_id": "lw_candid", **sr.storable(upd)}
    params = record_answer_params(L.FREE, "lw_candid", "legacy-att-0001", now.date(), None, prev["times_seen"],
                                  doc, {"correct": True, "mode": "spelling"}, 10, False)
    assert call_record_answer(pg, params)["status"] == "recorded"
    assert call_record_answer(pg, params)["status"] == "duplicate"          # retried request
    r = progress(pg)["lw_candid"]
    assert r["times_seen"] == prev["times_seen"] + 1 and r["scheduler_version"] == 2
    assert r["first_learning_day"] == date(2026, 10, 2)                     # never moved
    assert one(pg, "SELECT xp FROM public.users WHERE user_id = %s", L.FREE) == 130   # +10 once
    assert one(pg, "SELECT xp FROM public.profiles WHERE user_id = %s", L.FREE) == 130
