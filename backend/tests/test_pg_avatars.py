"""Proposed migration 025 in real PostgreSQL: user_avatars is server-only (RLS on, no client
role can read or write, service_role can), one row per account, shape limits enforced by
the database, rows deleted with the account, and the migration is idempotent. Runs only in CI."""
import os
import sys
import uuid

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

from test_pg_new_word_allowance import DSN, _safe_dsn, one  # noqa: E402

pytestmark = pytest.mark.skipif(not DSN, reason="VOCABIST_PG_TEST_DSN not set (PostgreSQL tests run in CI)")
MIGRATION = os.path.join(os.path.dirname(HERE), "migrations", "proposed", "025_user_avatars.sql")
SHA = "b" * 64


@pytest.fixture(scope="module")
def pg():
    from pg_allowance_worker import connect
    conn = connect(_safe_dsn())
    with conn.cursor() as c:
        c.execute(open(MIGRATION).read())
        c.execute(open(MIGRATION).read())                       # idempotent
    yield conn
    conn.close()


def user(pg):
    uid = "av_" + uuid.uuid4().hex[:10]
    with pg.cursor() as c:
        c.execute("INSERT INTO public.users (user_id, email, name) VALUES (%s, %s, 'A')", (uid, f"{uid}@example.test"))
    return uid


def put(pg, uid, size=1000, w=512, h=512, ct="image/jpeg", sha=SHA):
    with pg.cursor() as c:
        c.execute("INSERT INTO public.user_avatars (user_id, content_type, image, byte_size, width, height, sha256) "
                  "VALUES (%s, %s, %s, %s, %s, %s, %s) ON CONFLICT (user_id) DO UPDATE SET image = EXCLUDED.image, "
                  "byte_size = EXCLUDED.byte_size, sha256 = EXCLUDED.sha256, updated_at = now()",
                  (uid, ct, b"\xff\xd8\xff" + b"0" * (size - 3), size, w, h, sha))


def test_server_only(pg):
    assert one(pg, "SELECT relrowsecurity FROM pg_class WHERE relname = 'user_avatars'") is True
    assert one(pg, "SELECT count(*) FROM pg_policies WHERE tablename = 'user_avatars'") == 0
    for role in ("anon", "authenticated"):
        for priv in ("SELECT", "INSERT", "UPDATE", "DELETE"):
            assert one(pg, "SELECT has_table_privilege(%s, 'public.user_avatars', %s)", role, priv) is False, (role, priv)
    for priv in ("SELECT", "INSERT", "UPDATE", "DELETE"):
        assert one(pg, "SELECT has_table_privilege('service_role', 'public.user_avatars', %s)", priv) is True


def test_one_photo_per_account_replaced_in_place(pg):
    uid = user(pg)
    put(pg, uid, size=1000)
    put(pg, uid, size=2000, sha="c" * 64)
    assert one(pg, "SELECT count(*) FROM public.user_avatars WHERE user_id = %s", uid) == 1
    assert one(pg, "SELECT byte_size FROM public.user_avatars WHERE user_id = %s", uid) == 2000


def test_database_enforces_the_limits(pg):
    import psycopg2
    uid = user(pg)
    for kwargs in ({"size": 307201}, {"w": 2048}, {"h": 32}, {"ct": "image/gif"}, {"sha": "not-a-hash"}):
        with pytest.raises(psycopg2.errors.CheckViolation):
            put(pg, uid, **kwargs)
    with pytest.raises(psycopg2.errors.ForeignKeyViolation):
        put(pg, "no-such-user")


def test_photo_goes_with_the_account(pg):
    uid = user(pg)
    put(pg, uid)
    with pg.cursor() as c:
        c.execute("DELETE FROM public.users WHERE user_id = %s", (uid,))
    assert one(pg, "SELECT count(*) FROM public.user_avatars WHERE user_id = %s", uid) == 0
