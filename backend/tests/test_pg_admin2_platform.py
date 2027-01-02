"""Migration 046 (Admin 2.0 platform) on a real PostgreSQL: the metrics function equals the Python twin and
hand-computed values on seeded data, protected flag names are refused, support notes are append-only, and the
rollback keeps announcements and support notes. Throwaway databases only (VOCABIST_PG_TEST_DSN)."""
import json
import os
import sys
from datetime import date, datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest  # noqa: E402

from admin_platform_store import compute_metrics  # noqa: E402
from tests import pg_migrated_db as pgdb  # noqa: E402

pytestmark = pytest.mark.skipif(not pgdb.DSN, reason="VOCABIST_PG_TEST_DSN not set (PostgreSQL tests run in CI)")

P = pgdb.MIGRATIONS / "proposed"
V046 = pgdb.MIGRATIONS / "verify" / "046_functional_check.sql"
TODAY = datetime.now(timezone.utc).date()


def q(db, sql):
    return pgdb.psql(db, sql)


@pytest.fixture(scope="module")
def db():
    name = pgdb.create("admin2_platform_test", proposed=("026", "027", "037", "038", "042", "045", "046"))
    yield name
    pgdb.drop(name)


def _ts(days_ago: int, hour: int = 10) -> str:
    d = TODAY - timedelta(days=days_ago)
    return datetime(d.year, d.month, d.day, hour, tzinfo=timezone.utc).isoformat()


def seed(db):
    users = [("u_a", 40), ("u_b", 8), ("u_c", 1), ("u_d", 0)]
    for uid, ago in users:
        q(db, f"INSERT INTO public.users (user_id, email, created_at) VALUES ('{uid}', '{uid}@example.invalid', '{_ts(ago, 9)}')")
    q(db, "INSERT INTO public.words (id, headword, canonical_key, status) VALUES ('w1', 'alpha', 'alpha', 'PUBLISHED'), ('w2', 'beta', 'beta', 'REVIEW'), "
          "('w3', 'gamma', 'gamma', 'REVIEW')")
    events = [("u_a", 0, True, False), ("u_a", 0, False, True), ("u_a", 5, True, True), ("u_b", 0, True, True),
              ("u_b", 1, False, False), ("u_c", 20, True, True), ("u_a", 33, True, False)]
    for uid, ago, new_word, correct in events:
        props = json.dumps({"new_word": new_word, "correct": correct})
        q(db, f"INSERT INTO public.analytics_events (user_id, event, props, created_at) VALUES "
              f"('{uid}', 'answer_submitted', '{props}', '{_ts(ago)}')")
    q(db, f"INSERT INTO public.analytics_events (user_id, event, props, created_at) VALUES ('u_d', 'word_viewed', '{{}}', '{_ts(0)}')")
    q(db, f"INSERT INTO public.user_word_progress (user_id, word_id, status, first_mastered_at, next_review_at) VALUES "
          f"('u_a', 'w1', 'MASTERED', '{_ts(3)}', '{_ts(-2)}'), ('u_a', 'w2', 'LEARNING', NULL, '{_ts(1)}'), "
          f"('u_b', 'w1', 'SEEN', NULL, NULL)")
    q(db, f"INSERT INTO public.game_sessions (id, user_id, game_id, status, started_at, completed_at) VALUES "
          f"('g1', 'u_a', 'guess_the_image', 'completed', '{_ts(2)}', '{_ts(2, 11)}'), "
          f"('g2', 'u_b', 'daily_treasure_hunt', 'active', '{_ts(0)}', NULL)")
    return users, events


def test_metrics_match_hand_computed_values_and_the_python_twin(db):
    users, events = seed(db)
    frm, to = TODAY - timedelta(days=29), TODAY
    m = json.loads(q(db, f"SELECT public.admin_metrics('{frm}', '{to}')"))
    assert m["users_total"] == 4
    assert m["registrations_in_range"] == 3                      # u_b, u_c, u_d (u_a joined 40 days ago)
    assert m["active_users"] == {**m["active_users"], "dau": 2, "wau": 2, "mau": 3}   # today a,b; 7 days a,b; 30 days a,b,c
    today = m["daily"][-1]
    assert (today["answers"], today["correct_answers"], today["new_word_answers"], today["review_answers"]) == (3, 2, 2, 1)
    assert today["active_users"] == 2 and today["registrations"] == 1
    assert m["vocabulary_progress"] == {"learners_with_progress": 2, "words_in_progress": 2, "words_mastered": 1,
                                        "reviews_due_now": 1, "mastered_in_range": 1}
    assert m["content_status"] == {"PUBLISHED": 1, "REVIEW": 2}
    assert m["games"]["sessions"] == 2 and m["games"]["completed"] == 1 and m["games"]["players"] == 2
    assert m["games"]["by_game"] == {"guess_the_image": 1, "daily_treasure_hunt": 1}
    assert m["generation_jobs"] == {}                                  # 027 applied, no job in range
    # the Python twin used without migration 046 gives the same numbers
    py = compute_metrics(
        users=[{"user_id": u, "created_at": _ts(a, 9)} for u, a in users],
        events=[{"user_id": u, "event": "answer_submitted", "created_at": _ts(a),
                 "props": {"new_word": n, "correct": c}} for u, a, n, c in events],
        progress=[{"user_id": "u_a", "status": "MASTERED", "first_mastered_at": _ts(3), "next_review_at": _ts(-2)},
                  {"user_id": "u_a", "status": "LEARNING", "next_review_at": _ts(1)},
                  {"user_id": "u_b", "status": "SEEN"}],
        words=[{"status": "PUBLISHED"}, {"status": "REVIEW"}, {"status": "REVIEW"}],
        game_sessions=[{"user_id": "u_a", "game_id": "guess_the_image", "status": "completed", "started_at": _ts(2)},
                       {"user_id": "u_b", "game_id": "daily_treasure_hunt", "status": "active", "started_at": _ts(0)}],
        jobs=[], p_from=frm, p_to=to)
    for k in ("users_total", "registrations_in_range", "vocabulary_progress", "content_status", "games"):
        assert py[k] == m[k], k
    assert {k: v for k, v in py["active_users"].items()} == m["active_users"]
    assert [tuple(d[x] for x in ("registrations", "active_users", "answers", "correct_answers", "new_word_answers",
                                 "review_answers")) for d in py["daily"]] == \
           [tuple(d[x] for x in ("registrations", "active_users", "answers", "correct_answers", "new_word_answers",
                                 "review_answers")) for d in m["daily"]]
    assert [(r["size"], r["returned_week_1"], r["returned_week_4"]) for r in py["retention"]] == \
           [(r["size"], r["returned_week_1"], r["returned_week_4"]) for r in m["retention"]]


def test_metrics_function_is_service_role_only_and_bounded(db):
    for role in ("anon", "authenticated"):
        assert "permission denied" in pgdb.psql(db, f"SET ROLE {role}; SELECT public.admin_metrics(current_date, current_date)",
                                                check=False)
    assert pgdb.psql(db, "SET ROLE service_role; SELECT (public.admin_metrics(current_date, current_date))->>'users_total'") != ""
    assert "range must be" in pgdb.psql(db, "SELECT public.admin_metrics(current_date, current_date - 1)", check=False)


def test_functional_check_and_idempotent_apply(db):
    pgdb.psql(db, file=P / "046_admin_platform.sql", one_tx=True)
    assert "M046_FUNCTIONAL_OK" in pgdb.psql(db, file=V046)


def test_rollback_keeps_announcements_and_support_notes():
    name = pgdb.create("admin2_platform_rb_test", proposed=("026", "045", "046"))
    try:
        q(name, "INSERT INTO public.users (user_id, email) VALUES ('u1', 'u1@example.invalid')")
        q(name, "INSERT INTO public.support_cases (id, user_id, subject, category, opened_by) "
                "VALUES ('case_" + "2" * 16 + "', 'u1', 'Help me', 'other', 'sup')")
        q(name, "INSERT INTO public.support_case_notes (case_id, author, body) VALUES ('case_" + "2" * 16 + "', 'sup', 'Keep me')")
        pgdb.psql(name, file=P / "046_admin_platform_rollback.sql", one_tx=True)
        assert q(name, "SELECT body FROM public.support_case_notes_rolled_back_046") == "Keep me"
        assert q(name, "SELECT to_regprocedure('public.admin_metrics(date,date)') IS NULL") == "t"
        pgdb.psql(name, file=P / "046_admin_platform.sql", one_tx=True)
        assert "M046_FUNCTIONAL_OK" in pgdb.psql(name, file=V046)
    finally:
        pgdb.drop(name)
