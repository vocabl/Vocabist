"""The production library import (tools/library_write.py) against real PostgreSQL with migration
026, exactly as it runs in production except for the local connection (--allow-local): full
import, re-run (idempotent), forced failure (rollback, nothing left), a concurrent change between
plan and write (rollback), an edited row with the same id (kept, never overwritten), a wrong
project fingerprint (nothing written), and no other table changed. Runs only in CI, on the
disposable *_test database."""
import json
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
BACKEND = os.path.dirname(HERE)
sys.path.insert(0, BACKEND)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(BACKEND, "tools"))

from test_pg_new_word_allowance import DSN, _safe_dsn  # noqa: E402


def one(conn, sql, *args):
    """No parameters: no %-formatting (psycopg2 formats whenever a tuple is passed, even an empty one)."""
    with conn.cursor() as c:
        c.execute(sql, args if args else None)
        return c.fetchone()[0]

from content_batches import library_records as _lr  # noqa: E402

# the whole library (first edition plus second edition); every record is written in one transaction
NS, NC = len(_lr("scenarios")), len(_lr("comparisons"))
pytestmark = pytest.mark.skipif(not DSN, reason="VOCABIST_PG_TEST_DSN not set (PostgreSQL tests run in CI)")
MIGRATION = os.path.join(BACKEND, "migrations", "proposed", "026_scenario_categories.sql")
OTHER_TABLES = ("users", "user_word_progress", "analytics_events", "learning_sessions", "user_sessions",
                "words", "articles", "profiles")


@pytest.fixture
def pg(monkeypatch):
    from pg_allowance_worker import connect
    conn = connect(_safe_dsn())
    with conn.cursor() as c:
        c.execute(open(MIGRATION).read())
    clean(conn)
    monkeypatch.setenv("VOCABIST_PROD_DB_URL", _safe_dsn())
    yield conn
    clean(conn)
    conn.close()


def clean(conn):
    with conn.cursor() as c:
        c.execute("DELETE FROM public.content_audit_log WHERE details->>'source' = 'prod-content-write'")
        c.execute("DELETE FROM public.scenarios WHERE id LIKE 'lib-%' OR id = 'pg-write-intruder'")
        c.execute("DELETE FROM public.word_comparisons WHERE id LIKE 'lib-%'")


def lib_counts(conn):
    return (one(conn, "SELECT count(*) FROM public.scenarios WHERE id LIKE 'lib-%'"),
            one(conn, "SELECT count(*) FROM public.word_comparisons WHERE id LIKE 'lib-%'"),
            one(conn, "SELECT count(*) FROM public.content_audit_log WHERE details->>'source' = 'prod-content-write'"))


def others(conn):
    out = {}
    for t in OTHER_TABLES:
        if one(conn, "SELECT to_regclass(%s) IS NOT NULL", f"public.{t}"):
            out[t] = one(conn, f"SELECT count(*) FROM public.{t}")
    out["non_library_scenarios"] = one(conn, "SELECT md5(coalesce(string_agg(id || status || title, ',' ORDER BY id), '')) "
                                             "FROM public.scenarios WHERE id NOT LIKE 'lib-%'")
    out["non_library_comparisons"] = one(conn, "SELECT md5(coalesce(string_agg(id || status || title, ',' ORDER BY id), '')) "
                                               "FROM public.word_comparisons WHERE id NOT LIKE 'lib-%'")
    return out


def run(tmp_path, fp=None, ns=None, nc=None):
    ns, nc = NS if ns is None else ns, NC if nc is None else nc
    import library_write as lw
    rc = lw.main(["import", "--out", str(tmp_path), "--confirm", lw.CONFIRM, "--backup-verified",
                  "--expect-project-sha256", fp or lw.fingerprint("vocabist"),
                  "--expect-scenarios", str(ns), "--expect-comparisons", str(nc), "--allow-local"])
    os.environ["VOCABIST_PROD_DB_URL"] = _safe_dsn()          # the tool removes it; the next run needs it
    return rc, json.loads((tmp_path / "summary.json").read_text())


def test_import_then_rerun(pg, tmp_path):
    before = others(pg)
    rc, r = run(tmp_path)
    assert rc == 0 and r["result"] == "imported" and r["write"] == "committed", r
    assert lib_counts(pg) == (NS, NC, NS + NC)
    assert one(pg, "SELECT count(*) FROM public.scenarios WHERE id LIKE 'lib-%' AND (status <> 'REVIEW' "
                   "OR provenance <> 'AI_GENERATED' OR reviewed_by IS NOT NULL OR reviewed_at IS NOT NULL)") == 0
    assert one(pg, "SELECT count(*) FROM public.word_comparisons WHERE id LIKE 'lib-%' AND (status <> 'REVIEW' "
                   "OR provenance <> 'AI_GENERATED' OR reviewed_by IS NOT NULL)") == 0
    assert one(pg, "SELECT count(*) FROM public.content_audit_log WHERE details->>'source' = 'prod-content-write' "
                   "AND action = 'import' AND to_status = 'REVIEW' AND details->>'provenance' = 'AI_GENERATED'") == NS + NC
    assert one(pg, "SELECT count(DISTINCT actor) FROM public.content_audit_log WHERE details->>'source' = 'prod-content-write' "
                   "AND actor = 'workflow:prod-content-write' AND details->>'version' = %s AND from_status IS NULL",
               __import__("content_batches").LIBRARY_VERSION) == 1
    assert one(pg, "SELECT count(*) FROM public.content_audit_log WHERE details->>'source' = 'prod-content-write' "
                   "AND word_id LIKE 'scenario:lib-%'") == NS
    assert r["verification"]["all_pending_review_ai_generated_unreviewed"] is True
    assert r["verification"]["previously_stored_rows_unchanged"] is True
    assert others(pg) == before                                        # nothing else changed
    # the imported content is the repository content, unchanged
    from content_batches import library_records
    _, s = library_records("scenarios")[0]
    assert one(pg, "SELECT title FROM public.scenarios WHERE id = %s", s["id"]) == s["title"]
    assert one(pg, "SELECT dialogue::text FROM public.scenarios WHERE id = %s", s["id"]) is not None
    rc, r = run(tmp_path)
    assert rc == 0 and r["result"] == "already_imported_nothing_written"
    assert lib_counts(pg) == (NS, NC, NS + NC) and others(pg) == before


def test_a_failure_inside_the_transaction_leaves_nothing(pg, tmp_path, monkeypatch):
    import library_write as lw
    real = lw.insert_rows

    def poisoned(plans):
        rows = real(plans)
        rows["comparisons"] = rows["comparisons"] + [{**rows["comparisons"][0], "id": "lib-poison", "level": "Z9"}]
        return rows
    monkeypatch.setattr(lw, "insert_rows", poisoned)
    before = others(pg)
    rc, r = run(tmp_path)
    assert rc == 1 and r["stopped"] == "query_failed_rolled_back", r
    assert lib_counts(pg) == (0, 0, 0) and others(pg) == before        # scenarios were inserted first: rolled back too


def test_a_concurrent_change_rolls_back(pg, tmp_path, monkeypatch):
    import library_write as lw
    real = lw.write_sql

    def racing(rows, stored, actor):
        with pg.cursor() as c:                                         # someone adds a row after the plan
            c.execute("INSERT INTO public.scenarios (id, title, category, level, objective, context) "
                      "VALUES ('pg-write-intruder', 'Intruder', 'everyday', 'B1', 'x', 'y')")
        return real(rows, stored, actor)
    monkeypatch.setattr(lw, "write_sql", racing)
    rc, r = run(tmp_path)
    assert rc == 1 and r["stopped"] == "state_changed_rolled_back", r
    assert lib_counts(pg) == (0, 0, 0)


def test_an_edited_row_with_the_same_id_is_never_overwritten(pg, tmp_path):
    from content_batches import library_records
    _, s = library_records("scenarios")[3]
    with pg.cursor() as c:
        c.execute("INSERT INTO public.scenarios (id, title, category, level, objective, context, status, provenance, "
                  "reviewed_by) VALUES (%s, 'Edited by an editor', %s, %s, 'Edited.', 'Edited.', 'PUBLISHED', "
                  "'AI_GENERATED', 'admin-1')", (s["id"], s["category"], s["level"]))
    rc, r = run(tmp_path)                                              # NS expected, NS - 1 new: refused
    assert rc == 1 and r["stopped"] == "plan_differs_from_expected_counts"
    assert lib_counts(pg) == (1, 0, 0)
    rc, r = run(tmp_path, ns=NS - 1)                                       # after the owner re-checks
    assert rc == 0 and r["result"] == "imported", r
    assert lib_counts(pg) == (NS, NC, NS + NC - 1)
    assert one(pg, "SELECT title || '|' || status || '|' || reviewed_by FROM public.scenarios WHERE id = %s",
               s["id"]) == "Edited by an editor|PUBLISHED|admin-1"


def test_another_project_writes_nothing(pg, tmp_path):
    rc, r = run(tmp_path, fp="0" * 64)
    assert rc == 1 and r["stopped"] == "project_mismatch"
    assert lib_counts(pg) == (0, 0, 0)
