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
    r = json.loads((tmp_path / "library-dryrun.json").read_text())
    assert rc == 0, r["schema"]["problems"]
    assert r["schema"]["read_only"] == "on" and r["schema"]["write_refused"] is True
    assert len(r["schema"]["categories_accepted"]) == 25
    for kind, n in (("scenarios", 100), ("comparisons", 149)):
        p = r["plans"][kind]
        assert p["records"] == n and p["counts"]["update"] == 0 and p["counts"]["blocked"] == 0
        assert sum(v for k, v in p["counts"].items() if k != "update") == n
    assert counts() == before
    assert "VOCABIST_PROD_DB_URL" not in os.environ          # the tool removes it after reading
    conn.close()
