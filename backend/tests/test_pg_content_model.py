"""Migration 021 in real PostgreSQL: new word fields and their constraints, existing
articles stay published, set_word_status records the reviewer, set_article_status
(status + audit in one transaction, stale-status refusal, concurrent publishers),
and only service_role may call the functions. Runs only in CI."""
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
MIGRATION = os.path.join(os.path.dirname(HERE), "migrations", "021_content_model_and_reading.sql")


@pytest.fixture(scope="module")
def pg():
    from pg_allowance_worker import connect
    conn = connect(_safe_dsn())
    with conn.cursor() as c:
        c.execute(open(MIGRATION).read())
    yield conn
    conn.close()


def call(conn, fn, *args):
    with conn.cursor() as c:
        c.execute(f"SELECT public.{fn}(%s, %s, %s, %s, %s::jsonb, %s)", args)
        return c.fetchone()[0]


def new_article(pg, status=None):
    aid = "art_" + uuid.uuid4().hex[:8]
    with pg.cursor() as c:
        if status:
            c.execute("INSERT INTO public.articles (id, title, level, body, status) VALUES (%s, 'T', 'A1', 'x', %s)",
                      (aid, status))
        else:
            c.execute("INSERT INTO public.articles (id, title, level, body) VALUES (%s, 'T', 'A1', 'x')", (aid,))
    return aid


def test_idempotent_defaults_and_constraints(pg):
    import psycopg2
    aid = new_article(pg)                                     # as a pre-021 insert would
    with pg.cursor() as c:
        c.execute(open(MIGRATION).read())
    assert one(pg, "SELECT status FROM public.articles WHERE id = %s", aid) == "PUBLISHED"
    assert one(pg, "SELECT questions FROM public.articles WHERE id = %s", aid) == []
    wid = "cm_" + uuid.uuid4().hex[:8]
    with pg.cursor() as c:
        c.execute("INSERT INTO public.words (id, headword, canonical_key, status, register, grammar_patterns, domains) "
                  "VALUES (%s, %s, %s, 'REVIEW', 'formal', %s::jsonb, '{work}')",
                  (wid, wid, wid, json.dumps(["decide to do something"])))
    for sql in ("UPDATE public.words SET register = 'slang' WHERE id = %s",
                "UPDATE public.words SET grammar_patterns = '{\"a\": 1}'::jsonb WHERE id = %s"):
        with pytest.raises(psycopg2.Error):
            with pg.cursor() as c:
                c.execute(sql, (wid,))
    with pytest.raises(psycopg2.Error):
        with pg.cursor() as c:
            c.execute("UPDATE public.articles SET status = 'LIVE' WHERE id = %s", (aid,))


def test_set_word_status_records_the_reviewer(pg):
    wid = "cm_" + uuid.uuid4().hex[:8]
    with pg.cursor() as c:
        c.execute("INSERT INTO public.words (id, headword, canonical_key, status) VALUES (%s, %s, %s, 'REVIEW')",
                  (wid, wid, wid))
    r = call(pg, "set_word_status", wid, "PUBLISHED", "admin-7", "checked", json.dumps({"reviewed": True}), "REVIEW")
    assert r["status"] == "changed"
    assert one(pg, "SELECT reviewed_by FROM public.words WHERE id = %s", wid) == "admin-7"
    assert one(pg, "SELECT reviewed_at IS NOT NULL FROM public.words WHERE id = %s", wid) is True


def test_set_article_status_audits_and_refuses_stale_changes(pg):
    aid = new_article(pg, "REVIEW")
    assert call(pg, "set_article_status", "nope", "PUBLISHED", "admin-1", None, "{}", None)["status"] == "not_found"
    r = call(pg, "set_article_status", aid, "PUBLISHED", "admin-1", "ok", json.dumps({"reviewed": True}), "REVIEW")
    assert r["status"] == "changed" and r["from"] == "REVIEW"
    assert one(pg, "SELECT reviewed_by FROM public.articles WHERE id = %s", aid) == "admin-1"
    with pg.cursor() as c:
        c.execute("SELECT action, actor, from_status, to_status FROM public.content_audit_log WHERE word_id = %s",
                  ("article:" + aid,))
        assert c.fetchall() == [("article_status_change", "admin-1", "REVIEW", "PUBLISHED")]
    assert call(pg, "set_article_status", aid, "ARCHIVED", "admin-2", None, "{}", "REVIEW")["status"] == "conflict"
    assert call(pg, "set_article_status", aid, "PUBLISHED", "admin-2", None, "{}", None)["status"] == "unchanged"


def test_concurrent_article_publishers_change_it_once(pg):
    from pg_allowance_worker import connect
    aid = new_article(pg, "REVIEW")
    barrier, out = threading.Barrier(10), [None] * 10

    def run(i):
        conn = connect(DSN)
        try:
            barrier.wait(timeout=60)
            out[i] = call(conn, "set_article_status", aid, "PUBLISHED", f"admin-{i}", None, "{}", "REVIEW")["status"]
        finally:
            conn.close()
    ts = [threading.Thread(target=run, args=(i,)) for i in range(10)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert Counter(out) == {"changed": 1, "conflict": 9}, out


def test_functions_are_server_only(pg):
    for sig in ("public.set_article_status(text, text, text, text, jsonb, text)",
                "public.set_word_status(text, text, text, text, jsonb, text)"):
        for role in ("anon", "authenticated"):
            assert one(pg, "SELECT has_function_privilege(%s, %s, 'EXECUTE')", role, sig) is False
        assert one(pg, "SELECT has_function_privilege('service_role', %s, 'EXECUTE')", sig) is True
