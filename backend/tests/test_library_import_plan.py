"""Library import plan (library_import_plan.py) and the dry-run tool's repository mode (pure)."""
import copy
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools"))

import library_import_plan as lp  # noqa: E402
import scenarios as sc  # noqa: E402
from content_batches import library_records  # noqa: E402

SCEN = library_records("scenarios")
COMP = library_records("comparisons")


def test_empty_database_inserts_everything_and_never_updates():
    p = lp.plan("scenarios", SCEN, [], sc.CATEGORIES)
    assert p["counts"] == {"insert": 100, "skip_identical": 0, "skip_existing": 0, "duplicate": 0, "blocked": 0,
                           "update": 0}
    q = lp.plan("comparisons", COMP, [])
    assert q["counts"]["insert"] == 149 and q["counts"]["update"] == 0
    assert p["import_status"] == "REVIEW" and p["import_provenance"] == "AI_GENERATED"


def test_stored_rows_are_never_overwritten():
    _, s0 = SCEN[0]
    _, s1 = SCEN[1]
    edited = {**copy.deepcopy(s1), "title": s1["title"] + " (edited)", "status": "PUBLISHED", "reviewed": True}
    p = lp.plan("scenarios", SCEN, [{**copy.deepcopy(s0), "status": "REVIEW"}, edited], sc.CATEGORIES)
    by = {i["id"]: i for i in p["items"]}
    assert by[s0["id"]]["action"] == "skip_identical"
    assert by[s1["id"]]["action"] == "skip_existing" and by[s1["id"]]["stored_status"] == "PUBLISHED"
    assert by[s1["id"]]["stored_reviewed"] is True
    assert p["counts"]["insert"] == 98 and p["counts"]["update"] == 0


def test_duplicates_by_title_and_by_headwords():
    _, s = SCEN[2]
    other = {**copy.deepcopy(s), "id": "older-situation", "title": s["title"].upper() + "!", "status": "PUBLISHED"}
    p = lp.plan("scenarios", SCEN, [other], sc.CATEGORIES)
    d = next(i for i in p["items"] if i["id"] == s["id"])
    assert d["action"] == "duplicate" and d["matches"] == [{"id": "older-situation", "status": "PUBLISHED"}]
    _, c = next((b, x) for b, x in COMP if x["id"] == "lib-lie-vs-lay")
    stored = {"id": "lay-or-lie", "title": "Different title", "headwords": ["Lay", "lie"], "status": "REVIEW"}
    q = lp.plan("comparisons", COMP, [stored])
    d = next(i for i in q["items"] if i["id"] == "lib-lie-vs-lay")
    assert d["action"] == "duplicate" and d["reason"] == "same headwords"
    assert q["counts"]["duplicate"] == 1 and q["counts"]["insert"] == 148


def test_categories_the_live_table_rejects_are_blocked():
    p = lp.plan("scenarios", SCEN, [], sc.STORED_CATEGORIES)        # as before migration 026
    assert p["counts"]["blocked"] == 60 and p["counts"]["insert"] == 40
    b = next(i for i in p["items"] if i["action"] == "blocked")
    assert "not accepted by the live table" in b["problems"][0]


def test_table_checks_and_gate():
    _, c = COMP[0]
    assert lp.table_check_problems("comparisons", c, None) == []
    bad = {**c, "id": "Bad Id", "summary": "short", "headwords": ["one"]}
    assert set(lp.table_check_problems("comparisons", bad, None)) == {"id format", "summary length", "headwords"}
    p = lp.plan("comparisons", [("x", {**c, "questions": []})], [])
    assert p["items"][0]["action"] == "blocked" and any(x.startswith("gate ") for x in p["items"][0]["problems"])


def test_schema_check_matches_migrations_022_023_026():
    cols = {t: dict(c) for t, c in lp.REQUIRED_COLUMNS.items()}
    sql = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "migrations", "proposed",
                            "026_scenario_categories.sql")).read()
    defn = "CHECK ((category = ANY (ARRAY[" + sql.split("CHECK (category IN (")[1].split("))")[0] + "])))"
    checks = {"scenarios_category_check": defn,
              "scenarios_status_check": "CHECK ((status = ANY (ARRAY['DRAFT'::text, 'REVIEW'::text])))",
              "scenarios_provenance_check": "CHECK ((provenance = ANY (ARRAY['CURATED'::text, 'AI_GENERATED'::text])))",
              "word_comparisons_status_check": "CHECK ((status = ANY (ARRAY['REVIEW'::text])))",
              "word_comparisons_provenance_check": "CHECK ((provenance = ANY (ARRAY['AI_GENERATED'::text])))"}
    fns = ["set_scenario_status", "set_comparison_status"]
    assert lp.schema_problems(cols, checks, fns, sc.CATEGORIES) == []
    assert len(lp.constraint_values(defn)) == 25
    old = {**checks, "scenarios_category_check": "CHECK ((category = ANY (ARRAY['everyday'::text])))"}
    assert any("lacks" in x for x in lp.schema_problems(cols, old, fns, sc.CATEGORIES))
    broken = {**cols, "scenarios": {k: v for k, v in cols["scenarios"].items() if k != "response_tasks"}}
    assert "scenarios.response_tasks missing" in lp.schema_problems(broken, checks, fns, sc.CATEGORIES)
    assert any("set_comparison_status" in x for x in lp.schema_problems(cols, checks, fns[:1], sc.CATEGORIES))
    # a missing status / provenance check is a problem, not a silent pass
    gone = {k: v for k, v in checks.items() if k != "word_comparisons_provenance_check"}
    assert "word_comparisons_provenance_check not found" in lp.schema_problems(cols, gone, fns, sc.CATEGORIES)
    no_review = {**checks, "scenarios_status_check": "CHECK ((status = ANY (ARRAY['PUBLISHED'::text])))"}
    assert "scenarios_status_check does not accept REVIEW" in lp.schema_problems(cols, no_review, fns, sc.CATEGORIES)


def test_hash_ignores_key_order_and_status():
    _, c = COMP[0]
    reordered = json.loads(json.dumps({**c, "status": "PUBLISHED"}, sort_keys=True))
    assert lp.content_hash("comparisons", reordered) == lp.content_hash("comparisons", c)


def test_repo_only_dryrun_has_no_duplicates(tmp_path):
    import library_import as tool
    assert tool.main(["dryrun", "--repo-only", "--out", str(tmp_path)]) == 0
    r = json.loads((tmp_path / "library-dryrun.json").read_text())
    assert r["plans"]["scenarios"]["counts"]["insert"] == 100
    assert r["plans"]["comparisons"]["counts"]["insert"] == 149
    assert "| scenarios | 100 |" in (tmp_path / "library-dryrun.md").read_text()


def test_dryrun_has_no_write_statements():
    src = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools",
                            "library_import.py")).read()
    sql = src[src.index("def _json_query"):src.index("def repo_stand_in")].upper()   # every query the tool runs
    for word in ("INSERT ", "UPDATE ", "DELETE ", "ALTER ", "DROP ", "TRUNCATE ", "COPY ", "GRANT ", "CALL "):
        assert word not in sql, word
    assert sql.count("CREATE ") == 1 and "CREATE TEMP TABLE LIBRARY_DRYRUN_WRITE_PROBE" in sql   # the probe only
    assert "write=True" not in src and "SET SESSION" not in src.upper()


# ---------------------------------------------------------------- the tool with a fake database
class FakeDb:
    """Stands in for prod_migrate.Db: records every psql call; answers like PostgreSQL would."""

    def __init__(self, read_only=True, probe_refused=True, fail_on=None, boom=False, rows=None, sees_all=True):
        self.calls, self.closed = [], False
        self.read_only, self.probe_refused, self.fail_on, self.boom = read_only, probe_refused, fail_on, boom
        self.rows = rows or {"scenarios": [], "word_comparisons": []}
        self.sees_all = sees_all

    def psql(self, args, *, write=False, stdin=None, timeout=900):
        assert write is False
        sql = " ".join(args)
        self.calls.append(sql)
        if "CREATE TEMP TABLE" in sql:
            return (3, "", "ERROR:  cannot execute CREATE TABLE in a read-only transaction") if self.probe_refused \
                else (0, "", "")
        if self.boom:
            raise RuntimeError("postgresql://postgres.ref:pw@host/db")      # must never be printed
        if self.fail_on and self.fail_on in sql:
            return 1, "", "ERROR:  relation does not exist"
        ro = "on" if self.read_only else "off"
        if "pg_class" in sql:
            v = {t: {"rls": True, "force": False, "sees_all": self.sees_all} for t in ("scenarios", "word_comparisons")}
        elif "information_schema.columns" in sql:
            v = {t: dict(c) for t, c in lp.REQUIRED_COLUMNS.items()}
        elif "pg_constraint" in sql:
            cats = ", ".join(f"'{c}'::text" for c in sc.CATEGORIES)
            v = {"scenarios_category_check": f"CHECK ((category = ANY (ARRAY[{cats}])))",
                 **{f"{t}_status_check": "CHECK ((status = ANY (ARRAY['REVIEW'::text])))" for t in lp.TABLE.values()},
                 **{f"{t}_provenance_check": "CHECK ((provenance = ANY (ARRAY['AI_GENERATED'::text])))"
                    for t in lp.TABLE.values()}}
        elif "pg_proc" in sql:
            v = ["set_scenario_status", "set_comparison_status"]
        elif "FROM public.scenarios" in sql:
            v = self.rows["scenarios"]
        elif "FROM public.word_comparisons" in sql:
            v = self.rows["word_comparisons"]
        else:
            v = None
        return 0, json.dumps({"ro": ro, "v": v}), ""

    def one(self, sql):
        self.calls.append(sql)
        return "on" if self.read_only else "off"

    def close(self):
        self.closed = True


def _run(monkeypatch, tmp_path, db):
    import library_import as tool
    import prod_migrate
    monkeypatch.setattr(prod_migrate, "Db", lambda allow_local: db)
    rc = tool.main(["dryrun", "--out", str(tmp_path)])
    return rc, tool


def test_probe_runs_first_rolled_back_and_the_whole_run_passes(monkeypatch, tmp_path):
    db = FakeDb()
    rc, tool = _run(monkeypatch, tmp_path, db)
    assert rc == 0 and db.closed
    assert "CREATE TEMP TABLE" in db.calls[0] and db.calls[0].startswith("-c BEGIN") and db.calls[0].endswith("ROLLBACK")
    r = json.loads((tmp_path / "library-dryrun.json").read_text())
    assert r["schema"]["problems"] == [] and r["schema"]["write_refused"] is True
    assert r["plans"]["scenarios"]["counts"]["insert"] == 100 and r["plans"]["comparisons"]["counts"]["insert"] == 149


def test_an_accepted_write_stops_before_any_read(monkeypatch, tmp_path):
    db = FakeDb(probe_refused=False)
    rc, _ = _run(monkeypatch, tmp_path, db)
    assert rc == 1 and db.closed and len(db.calls) == 1             # nothing else ran
    assert "accepted a write" in (tmp_path / "STOP.txt").read_text()
    assert not (tmp_path / "library-dryrun.json").exists()


def test_a_query_outside_a_read_only_transaction_stops(monkeypatch, tmp_path):
    db = FakeDb(read_only=False)
    rc, _ = _run(monkeypatch, tmp_path, db)
    assert rc == 1 and db.closed
    assert "outside a read-only transaction" in (tmp_path / "STOP.txt").read_text()


def test_query_failure_and_unexpected_errors_stop_cleanly(monkeypatch, tmp_path, capsys):
    db = FakeDb(fail_on="pg_proc")
    rc, _ = _run(monkeypatch, tmp_path, db)
    assert rc == 1 and db.closed and "query failed" in (tmp_path / "STOP.txt").read_text()
    db = FakeDb(boom=True)
    rc, _ = _run(monkeypatch, tmp_path, db)
    out = capsys.readouterr().out + (tmp_path / "STOP.txt").read_text()
    assert rc == 1 and db.closed and "unexpected RuntimeError" in out
    assert "postgresql://" not in out and "pw@" not in out          # the exception text is never shown


def test_rows_hidden_by_rls_are_a_schema_problem(monkeypatch, tmp_path):
    rc, _ = _run(monkeypatch, tmp_path, FakeDb(sees_all=False))
    r = json.loads((tmp_path / "library-dryrun.json").read_text())
    assert rc == 1 and any("row-level security" in p for p in r["schema"]["problems"])


def test_report_holds_no_stored_content_beyond_ids_and_statuses(monkeypatch, tmp_path):
    _, s = SCEN[0]
    stored = [{**copy.deepcopy(s), "id": "stored-one", "status": "PUBLISHED", "reviewed": True,
               "context": "SENTINEL-CONTEXT", "objective": "SENTINEL-OBJECTIVE"}]
    rc, _ = _run(monkeypatch, tmp_path, FakeDb(rows={"scenarios": stored, "word_comparisons": []}))
    text = (tmp_path / "library-dryrun.json").read_text() + (tmp_path / "library-dryrun.md").read_text()
    assert "SENTINEL" not in text
    assert '"stored-one"' in text                                     # the matching id and status only
    r = json.loads((tmp_path / "library-dryrun.json").read_text())
    assert r["plans"]["scenarios"]["counts"]["duplicate"] == 1


def test_same_content_under_another_id_is_a_duplicate():
    _, c = COMP[5]
    q = lp.plan("comparisons", COMP, [{**copy.deepcopy(c), "id": "renamed-copy", "status": "REVIEW"}])
    d = next(i for i in q["items"] if i["id"] == c["id"])
    assert d["action"] == "duplicate" and d["reason"] == "same content"
    # retitled copy: the headword set still catches it
    q = lp.plan("comparisons", COMP, [{**copy.deepcopy(c), "id": "renamed-copy", "title": "Another title",
                                       "status": "REVIEW"}])
    d = next(i for i in q["items"] if i["id"] == c["id"])
    assert d["action"] == "duplicate" and d["reason"] == "same headwords"
    _, s0 = SCEN[7]
    p = lp.plan("scenarios", SCEN, [{**copy.deepcopy(s0), "id": "older-copy", "status": "PUBLISHED"}], sc.CATEGORIES)
    d = next(i for i in p["items"] if i["id"] == s0["id"])
    assert d["action"] == "duplicate" and d["reason"] == "same content" and p["counts"]["insert"] == 99


def test_every_record_is_classified_exactly_once_and_deterministically():
    for kind, recs in (("scenarios", SCEN), ("comparisons", COMP)):
        a = lp.plan(kind, recs, [], sc.CATEGORIES if kind == "scenarios" else None)
        b = lp.plan(kind, list(recs), [], sc.CATEGORIES if kind == "scenarios" else None)
        assert [i["id"] for i in a["items"]] == [r["id"] for _, r in recs]
        assert len({i["id"] for i in a["items"]}) == len(recs) and a == b
        assert sum(v for k, v in a["counts"].items() if k != "update") == len(recs)


def test_connection_secret_is_masked_kept_in_a_private_file_and_removed(monkeypatch):
    import stat
    import prod_migrate
    # fake value, assembled at run time so no URL with a password is stored in the source
    url = "postgresql://postgres.abcdefghijkl:" + "Sup3r-Secret_pw" + "@aws-0-eu-west-2.pooler.supabase.com:5432/postgres"
    monkeypatch.setenv("VOCABIST_PROD_DB_URL", url)
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.setattr(prod_migrate, "_SECRETS", [])
    db = prod_migrate.Db(allow_local=False)
    try:
        assert "VOCABIST_PROD_DB_URL" not in os.environ                         # popped
        text = prod_migrate.scrub(f"{url} postgres.abcdefghijkl Sup3r-Secret_pw aws-0-eu-west-2.pooler.supabase.com")
        for secret in ("Sup3r-Secret_pw", "abcdefghijkl", "aws-0-eu-west-2.pooler.supabase.com", "postgresql://postgres."):
            assert secret not in text, secret
        passfile = db.tmp / "pgpass"
        assert stat.S_IMODE(os.stat(passfile).st_mode) == 0o600 and stat.S_IMODE(os.stat(db.tmp).st_mode) == 0o700
        assert all("Sup3r-Secret_pw" not in v for v in db.env.values())        # the child sees a file path only
        assert "VOCABIST_PROD_DB_URL" not in db.env and db.env["PGSSLMODE"] == "require"
        assert db.env["PGREQUIREAUTH"] == "scram-sha-256,md5"                  # never a clear-text password
    finally:
        db.close()
    assert not db.tmp.exists()


def test_only_the_session_pooler_is_accepted(monkeypatch):
    import prod_migrate
    for bad in ("postgresql://postgres.ref:pw@aws-0-x.pooler.supabase.com:6543/postgres",   # transaction pooler
                "postgresql://postgres:pw@db.abcdefghijklmnop.supabase.co:5432/postgres",    # direct host
                "postgresql://vocabist@localhost:5432/x"):                                    # local without the flag
        monkeypatch.setenv("VOCABIST_PROD_DB_URL", bad)
        try:
            prod_migrate.Db(allow_local=False)
            raise AssertionError(bad)
        except prod_migrate.Stop:
            pass
