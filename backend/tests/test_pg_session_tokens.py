"""Session token hashing against real PostgreSQL: the SQL hash of migration 020 equals
session_tokens.hash_token, 020 upgrades only raw rows and is idempotent, the lazy upgrade
(one conditional UPDATE) is safe with 20 concurrent connections, lookups use the unique
index, and client roles cannot read user_sessions. Runs only in CI."""
import os
import sys
import threading
import uuid
from datetime import datetime, timedelta, timezone

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

from test_pg_new_word_allowance import DSN, _safe_dsn, new_user, one  # noqa: E402
import session_tokens as st  # noqa: E402

pytestmark = pytest.mark.skipif(not DSN, reason="VOCABIST_PG_TEST_DSN not set (PostgreSQL tests run in CI)")
MIGRATION = os.path.join(os.path.dirname(HERE), "migrations", "020_hash_session_tokens.sql")


@pytest.fixture(scope="module")
def pg():
    from pg_allowance_worker import connect
    conn = connect(_safe_dsn())
    yield conn
    conn.close()


def add_session(pg, uid, stored):
    with pg.cursor() as c:
        c.execute("INSERT INTO public.user_sessions (session_token, user_id, expires_at) VALUES (%s, %s, %s)",
                  (stored, uid, datetime.now(timezone.utc) + timedelta(days=7)))


def stored_for(pg, uid):
    with pg.cursor() as c:
        c.execute("SELECT session_token FROM public.user_sessions WHERE user_id = %s ORDER BY id", (uid,))
        return [r[0] for r in c.fetchall()]


class PgRepo:
    """The two calls session_tokens.lookup_session makes, as SupabaseRepository does them."""

    def __init__(self, conn):
        self.conn = conn

    async def get_session(self, token):
        with self.conn.cursor() as c:
            c.execute("SELECT user_id, session_token FROM public.user_sessions WHERE session_token = %s", (token,))
            r = c.fetchone()
        return {"user_id": r[0], "session_token": r[1]} if r else None

    async def rehash_session(self, raw, hashed):
        with self.conn.cursor() as c:
            c.execute("UPDATE public.user_sessions SET session_token = %s WHERE session_token = %s", (hashed, raw))


def test_sql_hash_matches_python_and_020_upgrades_only_raw_rows(pg):
    uid = new_user(pg)
    raw, new = st.new_token(), st.new_token()
    add_session(pg, uid, raw)
    add_session(pg, uid, st.hash_token(new))
    assert one(pg, "SELECT 'h1:' || encode(sha256(convert_to(%s, 'UTF8')), 'hex')", raw) == st.hash_token(raw)
    for _ in range(2):                                            # idempotent
        with pg.cursor() as c:
            c.execute(open(MIGRATION).read())
        assert stored_for(pg, uid) == [st.hash_token(raw), st.hash_token(new)]
    assert one(pg, "SELECT count(*) FROM public.user_sessions WHERE session_token NOT LIKE 'h1:%%'") == 0


def test_twenty_concurrent_first_uses_of_one_legacy_token(pg):
    import asyncio
    from pg_allowance_worker import connect
    uid = new_user(pg)
    raw = st.new_token()
    add_session(pg, uid, raw)
    barrier, out = threading.Barrier(20), [None] * 20

    def run(i):
        conn = connect(DSN)
        try:
            barrier.wait(timeout=60)
            s = asyncio.run(st.lookup_session(PgRepo(conn), raw))
            out[i] = s and s["user_id"]
        except Exception as e:
            out[i] = f"error:{type(e).__name__}"
        finally:
            conn.close()
    ts = [threading.Thread(target=run, args=(i,)) for i in range(20)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert out == [uid] * 20, out                                # nobody signed out
    assert stored_for(pg, uid) == [st.hash_token(raw)]           # one row, hashed


def test_lookup_uses_the_unique_index_and_client_roles_cannot_read_tokens(pg):
    # The test table is tiny, so the planner may prefer a sequential scan; with that option
    # switched off it must find an index on session_token (the UNIQUE constraint of 003).
    with pg.cursor() as c:
        c.execute("SET enable_seqscan = off")
        c.execute("EXPLAIN SELECT * FROM public.user_sessions WHERE session_token = %s", (st.hash_token("x"),))
        plan = " ".join(r[0] for r in c.fetchall())
        c.execute("RESET enable_seqscan")
    assert "Index" in plan and "Seq Scan" not in plan, plan
    assert one(pg, "SELECT count(*) FROM pg_indexes WHERE tablename = 'user_sessions' "
                   "AND indexdef LIKE '%%UNIQUE%%(session_token)%%'") >= 1
    for role in ("anon", "authenticated"):
        for priv in ("SELECT", "UPDATE", "DELETE", "INSERT"):
            assert one(pg, "SELECT has_table_privilege(%s, 'public.user_sessions', %s)", role, priv) is False


def test_a_presented_hash_is_never_a_token(pg):
    import asyncio
    uid = new_user(pg)
    token = st.new_token()
    add_session(pg, uid, st.hash_token(token))
    assert asyncio.run(st.lookup_session(PgRepo(pg), st.hash_token(token))) is None
    assert asyncio.run(st.lookup_session(PgRepo(pg), token))["user_id"] == uid
    assert asyncio.run(st.lookup_session(PgRepo(pg), "unknown-" + uuid.uuid4().hex)) is None
