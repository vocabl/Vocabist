"""Migration 024 in real PostgreSQL: content_prereviews is server-only (RLS, no client
grants), append-only for the API role, one row per (subject, content hash, prompt
version), shape checks, and the migration is idempotent and refuses to run without 018.
Runs only in CI."""
import json
import os
import sys
import uuid

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

from test_pg_new_word_allowance import DSN, _safe_dsn, one  # noqa: E402

pytestmark = pytest.mark.skipif(not DSN, reason="VOCABIST_PG_TEST_DSN not set (PostgreSQL tests run in CI)")
MIGRATION = os.path.join(os.path.dirname(HERE), "migrations", "024_content_prereviews.sql")
H = "a" * 64


@pytest.fixture(scope="module")
def pg():
    from pg_allowance_worker import connect
    conn = connect(_safe_dsn())
    with conn.cursor() as c:
        c.execute(open(MIGRATION).read())
    yield conn
    conn.close()


def insert(pg, subject=None, h=H, outcome="uncertain", result=None):
    subject = subject or "word:" + uuid.uuid4().hex[:8]
    with pg.cursor() as c:
        c.execute("INSERT INTO public.content_prereviews (subject, content_hash, prompt_version, outcome, provider, model, result) "
                  "VALUES (%s, %s, 'cr-1', %s, 'nvidia', 'nemotron-super-vl', %s) RETURNING id",
                  (subject, h, outcome, json.dumps(result if result is not None else {"checks": []})))
        return subject, c.fetchone()[0]


def test_idempotent_and_server_only(pg):
    before = one(pg, "SELECT count(*) FROM pg_indexes WHERE tablename = 'content_prereviews'")
    with pg.cursor() as c:
        c.execute(open(MIGRATION).read())
    assert one(pg, "SELECT count(*) FROM pg_indexes WHERE tablename = 'content_prereviews'") == before
    assert one(pg, "SELECT relrowsecurity FROM pg_class WHERE relname = 'content_prereviews'") is True
    for role in ("anon", "authenticated"):
        for priv in ("SELECT", "INSERT", "UPDATE", "DELETE"):
            assert one(pg, "SELECT has_table_privilege(%s, 'public.content_prereviews', %s)", role, priv) is False
    assert one(pg, "SELECT has_table_privilege('service_role', 'public.content_prereviews', 'INSERT')") is True
    assert one(pg, "SELECT has_table_privilege('service_role', 'public.content_prereviews', 'UPDATE')") is False
    assert one(pg, "SELECT has_table_privilege('service_role', 'public.content_prereviews', 'DELETE')") is False


def test_one_row_per_content_version_and_shape_checks(pg):
    import psycopg2
    subject, _ = insert(pg)
    with pytest.raises(psycopg2.errors.UniqueViolation):
        insert(pg, subject)
    insert(pg, subject, h="b" * 64)                                        # edited content -> new row
    for kw in ({"subject": "user:abc"}, {"h": "not-a-hash"}, {"outcome": "approved"}, {"result": []}):
        with pytest.raises(psycopg2.errors.CheckViolation):
            insert(pg, **kw)
    with pg.cursor() as c:
        c.execute("INSERT INTO public.content_prereviews (subject, content_hash, prompt_version, outcome, provider, model, result) "
                  "VALUES (%s, %s, 'cr-1', 'uncertain', 'nvidia', 'm', '{}') ON CONFLICT DO NOTHING", (subject, H))
        assert c.rowcount == 0                                             # what the API's upsert relies on


def test_refuses_without_018():
    from pg_allowance_worker import connect
    conn = connect(_safe_dsn())
    db = "vocabist_024_dep_" + uuid.uuid4().hex[:6]
    with conn.cursor() as c:
        c.execute(f"CREATE DATABASE {db}")
    try:
        dsn = _safe_dsn().rsplit("/", 1)[0] + "/" + db
        other = connect(dsn)
        import psycopg2
        with pytest.raises(psycopg2.Error) as e:
            with other.cursor() as c:
                c.execute(open(MIGRATION).read())
        assert "migration 024: run 018 first" in str(e.value)
        other.close()
    finally:
        with conn.cursor() as c:
            c.execute(f"DROP DATABASE IF EXISTS {db}")
        conn.close()
