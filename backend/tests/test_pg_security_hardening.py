"""Migration 023 in a real PostgreSQL database: the shared rate-limit / quota counter, the new
tables' access rules, the Google backfill and the purge function (SEC-03, SEC-04, SEC-08).

Runs only against a local *_test database (VOCABIST_PG_TEST_DSN)."""
import json
import os
import sys
import threading
import uuid
from collections import Counter

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

from test_pg_new_word_allowance import DSN, _safe_dsn, one  # noqa: E402

pytestmark = pytest.mark.skipif(not DSN, reason="VOCABIST_PG_TEST_DSN not set (PostgreSQL tests run in CI)")

MIGRATION = os.path.join(os.path.dirname(HERE), "migrations", "023_security_hardening.sql")


@pytest.fixture(scope="module")
def pg():
    from pg_allowance_worker import connect
    conn = connect(_safe_dsn())
    with conn.cursor() as c:
        c.execute(open(MIGRATION).read())            # idempotent; CI applied it already
    yield conn
    conn.close()


def hit(conn, key, limit, window=3600, cost=1):
    with conn.cursor() as c:
        c.execute("SELECT public.rate_limit_hit(%s, %s, %s, %s)", (key, limit, window, cost))
        return c.fetchone()[0]


def k():
    return "t:" + uuid.uuid4().hex


def test_counter_allows_up_to_the_limit_then_refuses(pg):
    key = k()
    out = [hit(pg, key, 3)["allowed"] for _ in range(5)]
    assert out == [True, True, True, False, False]
    r = hit(pg, key, 3, cost=0)
    assert r["hits"] == 5 and r["allowed"] is False and 1 <= r["retry_after"] <= 3600


def test_peek_does_not_count_and_refund_gives_units_back(pg):
    key = k()
    assert hit(pg, key, 2, cost=0)["hits"] == 0
    hit(pg, key, 2)
    hit(pg, key, 2)
    assert hit(pg, key, 2, cost=1)["allowed"] is False
    hit(pg, key, 2, cost=-1)                             # refund the refused unit
    assert hit(pg, key, 2, cost=0)["hits"] == 2
    hit(pg, key, 2, cost=-5)                             # never below zero
    assert hit(pg, key, 2, cost=0)["hits"] == 0


def test_windows_reset_on_their_boundary(pg):
    key = k()
    with pg.cursor() as c:                               # plant an old window directly
        c.execute("INSERT INTO public.rate_limit_counters (key, window_start, hits) "
                  "VALUES (%s, now() - interval '2 days', 99)", (key,))
    assert hit(pg, key, 5)["hits"] == 1                  # the current window starts fresh


def test_daily_window_ends_at_midnight_utc(pg):
    r = hit(pg, k(), 5, window=86400)
    resets = one(pg, "SELECT %s::timestamptz", r["resets_at"])
    assert resets.hour == 0 and resets.minute == 0 and resets.second == 0
    assert resets.utcoffset().total_seconds() == 0


def test_concurrent_connections_cannot_exceed_the_limit(pg):
    """40 separate connections fire at the same moment against a limit of 7: exactly 7 pass."""
    from pg_allowance_worker import connect
    key, limit, n = k(), 7, 40
    barrier = threading.Barrier(n)
    results = [None] * n

    def run(i):
        conn = connect(_safe_dsn())
        try:
            barrier.wait(timeout=60)
            results[i] = hit(conn, key, limit)["allowed"]
        finally:
            conn.close()
    ts = [threading.Thread(target=run, args=(i,)) for i in range(n)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert Counter(results) == {True: limit, False: n - limit}, Counter(results)


def test_invalid_arguments_are_refused(pg):
    import psycopg2
    for args in [("", 1, 60, 1), ("k", 0, 60, 1), ("k", 1, 0, 1), ("k", 1, 10**9, 1), ("k", 1, 60, 10**6), ("x" * 201, 1, 60, 1)]:
        with pytest.raises(psycopg2.Error):
            with pg.cursor() as c:
                c.execute("SELECT public.rate_limit_hit(%s, %s, %s, %s)", args)


def test_python_repository_wrapper_matches_the_function(pg):
    """The API's call (db/supabase_repo.rate_limit_hit) sends exactly these named arguments."""
    import asyncio
    from db.supabase_repo import SupabaseRepository
    captured = {}

    class Res:
        def __init__(self, data):
            self.data = data

    class Rpc:
        def __init__(self, name, params):
            captured["name"], captured["params"] = name, params

        async def execute(self):
            with pg.cursor() as c:
                c.execute("SELECT public.rate_limit_hit(%(p_key)s, %(p_limit)s, %(p_window_s)s, %(p_cost)s)", captured["params"])
                return Res(c.fetchone()[0])

    class Client:
        def rpc(self, name, params):
            return Rpc(name, params)

    repo = SupabaseRepository.__new__(SupabaseRepository)

    async def _client():
        return Client()
    repo._client = _client
    r = asyncio.run(repo.rate_limit_hit("t:" + uuid.uuid4().hex, 2, 60, 1))
    assert captured["name"] == "rate_limit_hit" and r["allowed"] is True and r["hits"] == 1


def test_new_tables_are_closed_to_client_roles(pg):
    for t in ("rate_limit_counters", "email_verification_tokens"):
        assert one(pg, "SELECT relrowsecurity FROM pg_class WHERE oid = %s::regclass", f"public.{t}") is True
        for role in ("anon", "authenticated"):
            for priv in ("SELECT", "INSERT", "UPDATE", "DELETE"):
                assert one(pg, "SELECT has_table_privilege(%s, %s, %s)", role, f"public.{t}", priv) is False, (t, role, priv)
        assert one(pg, "SELECT has_table_privilege('service_role', %s, 'SELECT')", f"public.{t}") is True
    assert one(pg, "SELECT count(*) FROM pg_policies WHERE schemaname='public' AND tablename IN "
                   "('rate_limit_counters','email_verification_tokens')") == 0


def test_functions_are_service_role_only(pg):
    for f in ("public.rate_limit_hit(text,integer,integer,integer)", "public.purge_expired_security_rows()"):
        for role in ("anon", "authenticated"):
            assert one(pg, "SELECT has_function_privilege(%s, %s, 'EXECUTE')", role, f) is False, (f, role)
        assert one(pg, "SELECT has_function_privilege('service_role', %s, 'EXECUTE')", f) is True


def test_client_roles_really_get_permission_denied(pg):
    import psycopg2
    for role in ("anon", "authenticated"):
        with pg.cursor() as c:
            c.execute(f"SET ROLE {role}")
            try:
                with pytest.raises(psycopg2.errors.InsufficientPrivilege):
                    c.execute("SELECT public.rate_limit_hit('x', 1, 60, 1)")
                with pytest.raises(psycopg2.errors.InsufficientPrivilege):
                    c.execute("SELECT * FROM public.email_verification_tokens")
            finally:
                c.execute("RESET ROLE")


def test_backfill_marks_only_passwordless_accounts_verified(pg):
    """Re-running the migration verifies Google-created accounts and leaves password accounts alone."""
    g, p = "user_pg_" + uuid.uuid4().hex[:10], "user_pg_" + uuid.uuid4().hex[:10]
    with pg.cursor() as c:
        c.execute("INSERT INTO public.users (user_id, email, password_hash) VALUES (%s, %s, NULL), (%s, %s, 'h')",
                  (g, g + "@x.org", p, p + "@x.org"))
        c.execute(open(MIGRATION).read())
    assert one(pg, "SELECT email_verified FROM public.users WHERE user_id = %s", g) is True
    assert one(pg, "SELECT email_verified FROM public.users WHERE user_id = %s", p) is False


def test_verification_token_is_unique_and_cascades_with_the_user(pg):
    import psycopg2
    uid = "user_pg_" + uuid.uuid4().hex[:10]
    with pg.cursor() as c:
        c.execute("INSERT INTO public.users (user_id, email, password_hash) VALUES (%s, %s, 'h')", (uid, uid + "@x.org"))
        c.execute("INSERT INTO public.email_verification_tokens (token_hash, user_id, email, expires_at) "
                  "VALUES (%s, %s, %s, now() + interval '1 hour')", ("h" + uid, uid, uid + "@x.org"))
        with pytest.raises(psycopg2.errors.UniqueViolation):
            c.execute("INSERT INTO public.email_verification_tokens (token_hash, user_id, email, expires_at) "
                      "VALUES (%s, %s, %s, now())", ("h" + uid, uid, uid + "@x.org"))
        c.execute("DELETE FROM public.users WHERE user_id = %s", (uid,))
    assert one(pg, "SELECT count(*) FROM public.email_verification_tokens WHERE user_id = %s", uid) == 0


def test_purge_removes_only_expired_rows(pg):
    uid = "user_pg_" + uuid.uuid4().hex[:10]
    with pg.cursor() as c:
        c.execute("INSERT INTO public.users (user_id, email, password_hash) VALUES (%s, %s, 'h')", (uid, uid + "@x.org"))
        c.execute("INSERT INTO public.user_sessions (session_token, user_id, expires_at) VALUES "
                  "(%s, %s, now() - interval '1 hour'), (%s, %s, now() + interval '1 day')",
                  ("h1:dead" + uid, uid, "h1:live" + uid, uid))
        c.execute("INSERT INTO public.rate_limit_counters (key, window_start, hits) VALUES "
                  "(%s, now() - interval '30 days', 1), (%s, now(), 1)", ("old" + uid, "new" + uid))
        c.execute("SELECT public.purge_expired_security_rows()")
        out = c.fetchone()[0]
    assert out["sessions"] >= 1 and out["counters"] >= 1
    assert one(pg, "SELECT count(*) FROM public.user_sessions WHERE user_id = %s", uid) == 1
    assert one(pg, "SELECT count(*) FROM public.rate_limit_counters WHERE key IN (%s, %s)", "old" + uid, "new" + uid) == 1
