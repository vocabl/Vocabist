"""The library dry run (tools/library_import.py) against real PostgreSQL with migration 026, as it
will run against production: read-only session confirmed, a write refused, the schema check
passes, every record planned, update = 0, and no row count changes. Runs only in CI."""
import json
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
BACKEND = os.path.dirname(HERE)
sys.path.insert(0, BACKEND)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(BACKEND, "tools"))

from test_pg_new_word_allowance import DSN, _safe_dsn, one  # noqa: E402

pytestmark = pytest.mark.skipif(not DSN, reason="VOCABIST_PG_TEST_DSN not set (PostgreSQL tests run in CI)")
MIGRATION = os.path.join(BACKEND, "migrations", "proposed", "026_scenario_categories.sql")


def test_dryrun_against_postgres(tmp_path, monkeypatch):
    from pg_allowance_worker import connect
    import library_import as tool
    conn = connect(_safe_dsn())
    with conn.cursor() as c:
        c.execute(open(MIGRATION).read())
    counts = lambda: (one(conn, "SELECT count(*) FROM public.scenarios"),            # noqa: E731
                      one(conn, "SELECT count(*) FROM public.word_comparisons"))
    before = counts()
    monkeypatch.setenv("VOCABIST_PROD_DB_URL", _safe_dsn())
    rc = tool.main(["dryrun", "--out", str(tmp_path), "--allow-local"])
    r = json.loads((tmp_path / "summary.json").read_text())
    assert rc == 0, r.get("problems") or r.get("stopped")
    sf, sch = r["safety"], r["schema"]
    assert sf["write_probe_refused"] is True and sf["default_transaction_read_only"] == "on"
    assert all(sf["rls_all_rows_visible"].values())
    assert sch["categories_accepted"] == "25/25" and sch["status_functions_found"] == "2/2"
    # the constraint names the schema check requires exist under these names on a migrated database
    assert sch["checks_found"] == {n: True for n in tool.REQUIRED_CHECKS}
    from content_batches import library_records
    for kind, n in (("scenarios", len(library_records("scenarios"))), ("comparisons", len(library_records("comparisons")))):
        k = r["kinds"][kind]
        c = k["classification"]
        assert k["library_records"] == n and k["classified_exactly_once"]
        assert c["update"] == 0 and c["blocked"] == 0 and sum(v for x, v in c.items() if x != "update") == n
    assert sorted(p.name for p in tmp_path.iterdir()) == ["summary.json", "summary.md"]
    assert counts() == before
    assert "VOCABIST_PROD_DB_URL" not in os.environ          # the tool removes it after reading
    conn.close()


def test_fails_closed_if_the_read_only_setting_is_dropped(tmp_path, monkeypatch):
    """As if a pooler silently dropped SET SESSION default_transaction_read_only: the probe is
    accepted inside BEGIN ... ROLLBACK, the run stops before any other query, nothing remains."""
    from pg_allowance_worker import connect
    import library_import as tool
    import prod_migrate
    conn = connect(_safe_dsn())
    before = one(conn, "SELECT count(*) FROM pg_class WHERE relname = 'library_dryrun_write_probe'")
    monkeypatch.setattr(prod_migrate, "RO_SETUP", ["-c", "SET SESSION statement_timeout = '120s'"])
    monkeypatch.setenv("VOCABIST_PROD_DB_URL", _safe_dsn())
    rc = tool.main(["dryrun", "--out", str(tmp_path), "--allow-local"])
    assert rc == 1 and json.loads((tmp_path / "summary.json").read_text()) == {"stopped": "write_accepted_rolled_back"}
    assert one(conn, "SELECT count(*) FROM pg_class WHERE relname = 'library_dryrun_write_probe'") == before == 0
    conn.close()


def test_postgres_refuses_writes_in_the_dry_run_session(tmp_path, monkeypatch):
    """PostgreSQL itself (not the tool) refuses DML and DDL after the tool's session setup."""
    import prod_migrate
    monkeypatch.setenv("VOCABIST_PROD_DB_URL", _safe_dsn())
    db = prod_migrate.Db(True)
    try:
        for sql in ("UPDATE public.scenarios SET title = title WHERE false",
                    "DELETE FROM public.word_comparisons WHERE false",
                    "CREATE TABLE public.dryrun_should_not_exist (x int)"):
            rc, _, err = db.psql(["-c", sql])
            assert rc != 0 and "read-only transaction" in err, (sql, err)
        # an explicit BEGIN inherits the read-only default
        rc, out, _ = db.psql(["-tA", "-c", "BEGIN", "-c", "SHOW transaction_read_only", "-c", "ROLLBACK"])
        assert rc == 0 and out.strip() == "on"
    finally:
        db.close()
