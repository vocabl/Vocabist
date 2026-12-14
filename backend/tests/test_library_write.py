"""Production library import (tools/library_write.py): gates, identity, the single transaction's
SQL (inserts only, fixed status / provenance, rollback markers), public output. Pure: fake
database; the real PostgreSQL rehearsal is tests/test_pg_library_write.py."""
import copy
import json
import os
import re
import sys
from types import SimpleNamespace

import pytest

BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BACKEND)
sys.path.insert(0, os.path.join(BACKEND, "tools"))

import library_import as ro  # noqa: E402
import library_import_plan as lp  # noqa: E402
import library_write as lw  # noqa: E402
import scenarios as sc  # noqa: E402
from content_batches import library_records  # noqa: E402

# the whole library: first edition (already in production) plus the second edition
NS, NC = len(library_records("scenarios")), len(library_records("comparisons"))

REF = "abcdefghijklmnopqrst"
FP = lw.fingerprint(REF)
SENTINEL = "SENTINEL-PRODUCTION-VALUE"
WORKFLOW = os.path.join(os.path.dirname(BACKEND), ".github", "workflows", "prod-content-write.yml")


def live(scen=(), comp=()):
    cats = ", ".join(f"'{c}'::text" for c in sc.CATEGORIES)
    checks = {"scenarios_category_check": f"CHECK ((category = ANY (ARRAY[{cats}])))",
              **{f"{t}_status_check": "CHECK ((status = ANY (ARRAY['REVIEW'::text])))" for t in lp.TABLE.values()},
              **{f"{t}_provenance_check": "CHECK ((provenance = ANY (ARRAY['AI_GENERATED'::text])))"
                 for t in lp.TABLE.values()}}
    return {"read_only": "on", "write_refused": True, "columns": {t: dict(c) for t, c in lp.REQUIRED_COLUMNS.items()},
            "checks": checks, "functions": ["set_scenario_status", "set_comparison_status"],
            "visibility": {t: {"sees_all": True} for t in lp.TABLE.values()},
            "rows": {"scenarios": list(scen), "comparisons": list(comp)}}


class FakeDb:
    def __init__(self, ref=REF, rc=0, err=""):
        self.env = {"PGUSER": f"postgres.{ref}"}
        self.rc, self.err, self.sql, self.closed = rc, err, [], False

    def psql(self, args, *, write=False, stdin=None, timeout=900):
        assert write and "-1" in args
        self.sql.append(stdin)
        return self.rc, "", self.err

    def close(self):
        self.closed = True


def args(**kw):
    base = dict(confirm=lw.CONFIRM, backup_verified=True, expect_project_sha256=FP, expect_scenarios=NS,
                expect_comparisons=NC)
    return SimpleNamespace(**{**base, **kw})


@pytest.fixture
def world(monkeypatch):
    """read_live returns `state["before"]` until a write happens, then `state["after"]`."""
    state = {"before": live(), "after": None, "dbs": []}

    def factory():
        db = FakeDb(**state.get("db_kw", {}))
        state["dbs"].append(db)
        return db

    def read_live(db):
        wrote = any(d.sql for d in state["dbs"])
        return copy.deepcopy(state["after"] if wrote and state["after"] else state["before"])
    monkeypatch.setattr(ro, "read_live", read_live)
    monkeypatch.setattr(lw, "write_prerequisites", lambda db: {"user_triggers": 0,
                                                               "audit_columns": sorted(lw.AUDIT_COLUMNS)})
    state["factory"] = factory
    return state


def imported_state():
    s = [{**copy.deepcopy(r), "status": "REVIEW", "provenance": "AI_GENERATED", "reviewed": False}
         for _, r in library_records("scenarios")]
    c = [{**copy.deepcopy(r), "status": "REVIEW", "provenance": "AI_GENERATED", "reviewed": False}
         for _, r in library_records("comparisons")]
    return live(s, c)


@pytest.mark.parametrize("kw,cat", [
    ({"confirm": "yes"}, "confirm_phrase_missing"),
    ({"backup_verified": False}, "backup_not_confirmed"),
    ({"expect_project_sha256": "abc"}, "expected_project_fingerprint_missing"),
])
def test_gates_stop_before_connecting(world, kw, cat):
    with pytest.raises(lw.Stop) as e:
        lw.run(world["factory"], args(**kw), "t")
    assert e.value.category == cat and world["dbs"] == []


def test_another_project_stops_before_reading(world):
    world["db_kw"] = {"ref": "zzzzzzzzzzzzzzzzzzzz"}
    with pytest.raises(lw.Stop) as e:
        lw.run(world["factory"], args(), "t")
    assert e.value.category == "project_mismatch" and all(not d.sql for d in world["dbs"])


def test_full_import_writes_one_transaction_and_verifies(world):
    world["after"] = imported_state()
    r = lw.run(world["factory"], args(), "workflow:test")
    assert r["result"] == "imported" and r["write"] == "committed"
    assert r["verification"] == {"planned": {"scenarios": NS, "comparisons": NC},
                                 "stored_after": {"scenarios": NS, "comparisons": NC},
                                 "all_pending_review_ai_generated_unreviewed": True,
                                 "previously_stored_rows_unchanged": True}
    writes = [s for d in world["dbs"] for s in d.sql]
    assert len(writes) == 1                                    # exactly one write transaction
    assert r["project_fingerprint_prefix"] == FP[:8]


def test_re_run_after_success_writes_nothing(world):
    world["before"] = imported_state()
    r = lw.run(world["factory"], args(), "t")
    assert r["result"] == "already_imported_nothing_written"
    assert all(not d.sql for d in world["dbs"])


def test_plan_must_match_the_expected_counts(world):
    _, s0 = library_records("scenarios")[0]
    world["before"] = live([{**copy.deepcopy(s0), "title": "Edited by an editor", "status": "PUBLISHED",
                             "reviewed": True}])
    with pytest.raises(lw.Stop) as e:
        lw.run(world["factory"], args(), "t")                       # NS - 1 new, NS expected
    assert e.value.category == "plan_differs_from_expected_counts" and all(not d.sql for d in world["dbs"])
    # the owner re-checks and expects NS - 1: the edited row is skipped, never overwritten
    after = imported_state()
    after["rows"]["scenarios"][0] = world["before"]["rows"]["scenarios"][0]
    world["after"] = after
    r = lw.run(world["factory"], args(expect_scenarios=NS - 1), "t")
    assert r["result"] == "imported" and r["verification"]["previously_stored_rows_unchanged"]
    sql = next(s for d in world["dbs"] for s in d.sql)
    assert s0["id"] not in sql.split("INSERT INTO public.scenarios")[1].split("INSERT INTO public.content_audit_log")[0]


def test_a_failed_transaction_is_reported_as_rolled_back(world):
    world["db_kw"] = {"rc": 3, "err": f"ERROR:  VOCABIST_IMPORT_STATE_CHANGED\nCONTEXT: {SENTINEL}"}
    with pytest.raises(lw.Stop) as e:
        lw.run(world["factory"], args(), "t")
    assert e.value.category == "state_changed_rolled_back"


def test_schema_triggers_and_blocked_records_stop(world, monkeypatch):
    monkeypatch.setattr(lw, "write_prerequisites", lambda db: {"user_triggers": 1, "audit_columns": sorted(lw.AUDIT_COLUMNS)})
    with pytest.raises(lw.Stop) as e:
        lw.run(world["factory"], args(), "t")
    assert e.value.category == "user_triggers_on_target_tables"
    bad = live()
    bad["checks"]["scenarios_category_check"] = "CHECK ((category = ANY (ARRAY['everyday'::text])))"
    world["before"] = bad
    monkeypatch.setattr(lw, "write_prerequisites", lambda db: {"user_triggers": 0, "audit_columns": sorted(lw.AUDIT_COLUMNS)})
    with pytest.raises(lw.Stop) as e:
        lw.run(world["factory"], args(), "t")
    assert e.value.category == "schema_problems"


def test_write_sql_inserts_only_with_fixed_status_and_rollback_markers():
    plans = {k: lp.plan(k, library_records(k), [], sc.CATEGORIES if k == "scenarios" else None) for k in lp.TABLE}
    rows = lw.insert_rows(plans)
    sql = lw.write_sql(rows, {"scenarios": [], "comparisons": []}, "workflow:test")
    code = re.sub(r"\$v[0-9a-f]{16}\$.*?\$v[0-9a-f]{16}\$", "<DATA>", sql, flags=re.S)     # outside the data
    upper = code.upper()
    for word in ("UPDATE ", "DELETE ", "DROP ", "ALTER ", "TRUNCATE ", "GRANT ", "CREATE ", "COPY ", "MERGE ",
                 "SET_SCENARIO_STATUS", "SET_COMPARISON_STATUS", "PUBLISHED"):
        assert word not in upper, word
    assert upper.startswith("SET TRANSACTION READ WRITE;\nLOCK TABLE PUBLIC.SCENARIOS, PUBLIC.WORD_COMPARISONS IN SHARE ROW EXCLUSIVE MODE;")
    tables = set(re.findall(r"INSERT INTO (public\.\w+)", code))
    assert tables == {"public.scenarios", "public.word_comparisons", "public.content_audit_log"}
    assert code.count("ON CONFLICT (id) DO NOTHING") == 2
    assert code.count("'REVIEW', 'AI_GENERATED'") == 2
    for m in lw.MARKERS:
        assert m in code
    assert f"IF n <> {NS} " in code and f"IF n <> {NC} " in code and "IF n <> 0 OR h <> ''" in code
    assert len(rows["scenarios"]) == NS and len(rows["comparisons"]) == NC
    assert set(rows["scenarios"][0]) == set(lw.WRITE_COLUMNS["scenarios"]) | {"_batch"}
    # scalar texts are dollar-quoted plain text, not JSON strings
    assert re.search(r"'import', \$v[0-9a-f]{16}\$workflow:test\$v[0-9a-f]{16}\$, NULL", sql)
    with pytest.raises(lw.Stop):
        lw._text("bad'; DROP TABLE x; --", "$v0$")


def test_stored_state_digest_matches_postgres_c_collation():
    count, digest = lw._ids_state([{"id": "b-2"}, {"id": "a-10"}, {"id": "a-1"}])
    import hashlib
    assert count == 3 and digest == hashlib.md5(b"a-1,a-10,b-2").hexdigest()
    assert lw._ids_state([]) == (0, "")


def test_public_output_holds_categories_only(world, tmp_path, capsys):
    world["db_kw"] = {"rc": 3, "err": f"ERROR:  duplicate key value violates unique constraint DETAIL: Key (id)=({SENTINEL})"}
    rc = lw.main(["import", "--out", str(tmp_path), "--confirm", lw.CONFIRM, "--backup-verified",
                  "--expect-project-sha256", FP, "--expect-scenarios", str(NS), "--expect-comparisons", str(NC)],
                 db_factory=world["factory"])
    out = capsys.readouterr().out + "".join(f.read_text() for f in tmp_path.iterdir())
    assert rc == 1 and "STOP: query_failed_rolled_back" in out
    assert SENTINEL not in out and "duplicate key" not in out
    for _, r in library_records("scenarios") + library_records("comparisons"):
        assert r["id"] not in out


def test_write_categories():
    assert lw.write_category("ERROR:  VOCABIST_IMPORT_COUNT_MISMATCH") == "count_mismatch_rolled_back"
    assert lw.write_category("ERROR:  VOCABIST_IMPORT_VERIFY_FAILED") == "verification_failed_rolled_back"
    assert lw.write_category("ERROR:  new row violates check constraint") == "query_failed_rolled_back"
    assert lw.write_category("psql: error: server closed the connection unexpectedly") == \
        "connection_failed_outcome_checked_by_verification"
    # context lines quote the statement and lesson text: only the primary line counts
    ctx = ('psql:<stdin>:40: ERROR:  new row for relation "word_comparisons" violates check constraint "x"\n'
           'CONTEXT:  SQL statement "INSERT ... \\"fastly\\" does not exist ... VOCABIST_IMPORT_STATE_CHANGED"\n'
           "PL/pgSQL function inline_code_block line 12 at SQL statement")
    assert lw.write_category(ctx) == "query_failed_rolled_back"
    assert lw.write_category("psql:<stdin>:9: ERROR:  VOCABIST_IMPORT_STATE_CHANGED\nCONTEXT: PL/pgSQL") == \
        "state_changed_rolled_back"


def test_dry_run_tool_stays_write_free():
    src = open(os.path.join(BACKEND, "tools", "library_import.py")).read()
    assert "library_write" not in src and "write=True" not in src


def test_workflow_gates():
    w = open(WORKFLOW).read()
    on = w[w.index("\non:"):w.index("\npermissions:")]
    assert "workflow_dispatch:" in on
    for trig in ("push:", "pull_request", "schedule:", "workflow_call:", "workflow_run:"):
        assert trig not in on, trig
    assert "permissions:\n  contents: read\n" in w
    assert "environment: vocabist-production-db" in w and "if: github.ref == 'refs/heads/main'" in w
    assert "upload-artifact" not in w and "pip install" not in w and "--allow-local" not in w
    uses = re.findall(r"uses:\s*(\S+)", w)
    assert uses and all(re.fullmatch(r"[\w.-]+/[\w.-]+@[0-9a-f]{40}", u) for u in uses), uses
    run_job, gate_job = w[w.index("\n  run:\n"):w.index("\n  backup-gate:\n")], w[w.index("\n  backup-gate:\n"):]
    assert run_job.count("secrets.") == 1 and "secrets.VOCABIST_PROD_DB_URL" in run_job   # the import job: the database URL only
    assert gate_job.count("secrets.") == 1 and "secrets.VOCABIST_BACKUP_KEY" in gate_job   # the backup gate: the key, never the database URL
    assert w.count("secrets.") == 2
    inputs_step = w[w.index("Inputs (validated before anything else)"):w.index("actions/checkout")]
    for check in ('[ "$CONFIRM" = "insert-library-drafts" ]', '[ "$BACKUP" = "true" ]', "[0-9a-fA-F]{64}"):
        assert check in inputs_step
    assert "${{ inputs." not in run_job[run_job.index("run: >-"):]   # inputs reach the shell only as env
