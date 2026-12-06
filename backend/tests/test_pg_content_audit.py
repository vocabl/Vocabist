"""Migration 018 in a real PostgreSQL database: words.collocations, the content audit
log and public.set_word_status (atomic status change + audit row, stale-status
protection, concurrent publishers). Runs only against a local *_test database (CI)."""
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
MIGRATION = os.path.join(os.path.dirname(HERE), "migrations", "018_vocabulary_content_enrichment.sql")


@pytest.fixture(scope="module")
def pg():
    from pg_allowance_worker import connect
    conn = connect(_safe_dsn())
    with conn.cursor() as c:
        c.execute(open(MIGRATION).read())
    yield conn
    conn.close()


def new_word(pg, status="REVIEW"):
    wid = "ca_" + uuid.uuid4().hex[:10]
    with pg.cursor() as c:
        c.execute("INSERT INTO public.words (id, headword, canonical_key, status) VALUES (%s, %s, %s, %s)",
                  (wid, wid, wid, status))
    return wid


def set_status(conn, wid, to, actor="admin-1", reason=None, details=None, expected=None):
    with conn.cursor() as c:
        c.execute("SELECT public.set_word_status(%s, %s, %s, %s, %s::jsonb, %s)",
                  (wid, to, actor, reason, json.dumps(details or {}), expected))
        return c.fetchone()[0]


def audit_rows(pg, wid):
    with pg.cursor() as c:
        c.execute("SELECT action, actor, from_status, to_status, reason FROM public.content_audit_log "
                  "WHERE word_id = %s ORDER BY id", (wid,))
        return c.fetchall()


def test_migration_is_idempotent_and_server_only(pg):
    with pg.cursor() as c:
        c.execute(open(MIGRATION).read())
    assert one(pg, "SELECT column_default FROM information_schema.columns WHERE table_name = 'words' "
                   "AND column_name = 'collocations'").startswith("'[]'")
    sig = "public.set_word_status(text, text, text, text, jsonb, text)"
    assert one(pg, "SELECT has_function_privilege('anon', %s, 'EXECUTE')", sig) is False
    assert one(pg, "SELECT has_function_privilege('authenticated', %s, 'EXECUTE')", sig) is False
    assert one(pg, "SELECT has_function_privilege('service_role', %s, 'EXECUTE')", sig) is True
    assert one(pg, "SELECT relrowsecurity FROM pg_class WHERE relname = 'content_audit_log'") is True
    assert one(pg, "SELECT has_table_privilege('anon', 'public.content_audit_log', 'SELECT')") is False
    # existing words keep their status: the migration publishes nothing
    wid = new_word(pg, "REVIEW")
    with pg.cursor() as c:
        c.execute(open(MIGRATION).read())
    assert one(pg, "SELECT status FROM public.words WHERE id = %s", wid) == "REVIEW"


def test_status_change_and_audit_in_one_transaction(pg):
    wid = new_word(pg)
    r = set_status(pg, wid, "PUBLISHED", reason="checked", details={"reviewed": True}, expected="REVIEW")
    assert r["status"] == "changed" and r["from"] == "REVIEW" and r["to"] == "PUBLISHED"
    assert one(pg, "SELECT status FROM public.words WHERE id = %s", wid) == "PUBLISHED"
    assert audit_rows(pg, wid) == [("status_change", "admin-1", "REVIEW", "PUBLISHED", "checked")]
    assert set_status(pg, wid, "PUBLISHED")["status"] == "unchanged" and len(audit_rows(pg, wid)) == 1
    assert set_status(pg, wid, "ARCHIVED", expected="REVIEW")["status"] == "conflict"     # stale editor
    assert one(pg, "SELECT status FROM public.words WHERE id = %s", wid) == "PUBLISHED"
    assert set_status(pg, "ca_missing_word", "PUBLISHED")["status"] == "not_found"


def test_invalid_input_changes_nothing(pg):
    import psycopg2
    wid = new_word(pg)
    for to, actor in (("LIVE", "admin-1"), ("PUBLISHED", "")):
        with pytest.raises(psycopg2.Error):
            set_status(pg, wid, to, actor=actor)
    assert one(pg, "SELECT status FROM public.words WHERE id = %s", wid) == "REVIEW" and audit_rows(pg, wid) == []
    with pytest.raises(psycopg2.Error):
        with pg.cursor() as c:
            c.execute("UPDATE public.words SET collocations = '{\"a\": 1}'::jsonb WHERE id = %s", (wid,))
    with pg.cursor() as c:
        c.execute("UPDATE public.words SET collocations = %s::jsonb WHERE id = %s",
                  (json.dumps(["the storm abated"]), wid))
    assert one(pg, "SELECT collocations FROM public.words WHERE id = %s", wid) == ["the storm abated"]


def test_concurrent_publishers_record_one_change(pg):
    from pg_allowance_worker import connect
    wid = new_word(pg)
    barrier = threading.Barrier(12)
    out = [None] * 12

    def run(i):
        conn = connect(DSN)
        try:
            barrier.wait(timeout=60)
            out[i] = set_status(conn, wid, "PUBLISHED", actor=f"admin-{i}", expected="REVIEW")["status"]
        except Exception as e:
            out[i] = f"error:{type(e).__name__}"
        finally:
            conn.close()
    ts = [threading.Thread(target=run, args=(i,)) for i in range(12)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert Counter(out) == {"changed": 1, "conflict": 11}, out
    assert len(audit_rows(pg, wid)) == 1
