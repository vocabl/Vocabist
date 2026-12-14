"""Library import plan (library_import_plan.py) and the dry-run tool's repository mode (pure)."""
import copy
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools"))

import library_import_plan as lp  # noqa: E402
import scenarios as sc  # noqa: E402
from content_batches import library_records, library_records_v1  # noqa: E402

SCEN = library_records("scenarios")
COMP = library_records("comparisons")
# the whole library (first edition, already in production, plus the second edition); the first
# edition alone is pinned at 100 / 149 in tests/test_content_library.py
NS, NC = len(SCEN), len(COMP)
NB = sum(1 for _, s in SCEN if s["category"] not in sc.STORED_CATEGORIES)          # need migration 026
NB_V1 = sum(1 for _, s in library_records_v1("scenarios") if s["category"] not in sc.STORED_CATEGORIES)


def test_empty_database_inserts_everything_and_never_updates():
    p = lp.plan("scenarios", SCEN, [], sc.CATEGORIES)
    assert p["counts"] == {"insert": NS, "skip_identical": 0, "skip_existing": 0, "duplicate": 0, "blocked": 0,
                           "update": 0}
    q = lp.plan("comparisons", COMP, [])
    assert q["counts"]["insert"] == NC and q["counts"]["update"] == 0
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
    assert p["counts"]["insert"] == NS - 2 and p["counts"]["update"] == 0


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
    assert q["counts"]["duplicate"] == 1 and q["counts"]["insert"] == NC - 1


def test_categories_the_live_table_rejects_are_blocked():
    p = lp.plan("scenarios", SCEN, [], sc.STORED_CATEGORIES)        # as before migration 026
    assert p["counts"]["blocked"] == NB and p["counts"]["insert"] == NS - NB and NB_V1 == 60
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
    r = json.loads((tmp_path / "summary.json").read_text())
    assert r["kinds"]["scenarios"]["classification"]["insert"] == NS
    assert r["kinds"]["comparisons"]["classification"]["insert"] == NC
    assert f"| scenarios | {NS} |" in (tmp_path / "summary.md").read_text()


TOOL = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "library_import.py")
WORKFLOW = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), ".github",
                        "workflows", "prod-content-import.yml")


def test_dryrun_has_no_write_statements():
    src = open(TOOL).read()
    sql = src[src.index("def _json_query"):src.index("def repo_stand_in")].upper()   # every query the tool runs
    for word in ("INSERT ", "UPDATE ", "DELETE ", "ALTER ", "DROP ", "TRUNCATE ", "COPY ", "GRANT ", "CALL ", "MERGE "):
        assert word not in sql, word
    assert sql.count("CREATE ") == 1 and "CREATE TEMP TABLE LIBRARY_DRYRUN_WRITE_PROBE" in sql   # the probe only
    assert "write=True" not in src and "SET SESSION" not in src.upper()
    assert "first_error" not in src and "db.one(" not in src            # no database text reaches output
    # only content tables and catalog views: no user, progress, event or account table
    for t in ("users", "user_word_progress", "events", "sessions", "learning_paths", "entitlements", "user_avatars"):
        assert f"public.{t}" not in src and f"'{t}'" not in src, t


# ---------------------------------------------------------------- the tool with a fake database
SENTINEL = "SENTINEL-PRODUCTION-VALUE"


class FakeDb:
    """Stands in for prod_migrate.Db: records every psql call; answers like PostgreSQL would."""

    def __init__(self, read_only=True, probe="refused", fail_on=None, boom=False, rows=None, sees_all=True):
        self.calls, self.closed = [], False
        self.read_only, self.probe, self.fail_on, self.boom = read_only, probe, fail_on, boom
        self.rows = rows or {"scenarios": [], "word_comparisons": []}
        self.sees_all = sees_all

    def psql(self, args, *, write=False, stdin=None, timeout=900):
        assert write is False
        sql = " ".join(args)
        self.calls.append(sql)
        if "CREATE TEMP TABLE" in sql:
            if self.probe == "refused":
                return 3, "", "ERROR:  cannot execute CREATE TABLE in a read-only transaction"
            if self.probe == "tls":
                return 2, "", f"psql: error: connection to server failed: SSL error: certificate verify failed {SENTINEL}"
            return 0, "", ""
        if self.boom:
            raise RuntimeError(f"postgresql://postgres.ref:pw@host/db {SENTINEL}")
        if self.fail_on and self.fail_on in sql:
            return 1, "", f'ERROR:  invalid input syntax for type json: "{SENTINEL}"'
        ro = "on" if self.read_only else "off"
        if "default_transaction_read_only" in sql:
            v = "on"
        elif "pg_class" in sql:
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

    def close(self):
        self.closed = True


def _run(monkeypatch, tmp_path, db, capsys=None):
    import library_import as tool
    import prod_migrate
    monkeypatch.setattr(prod_migrate, "Db", lambda allow_local: db)
    rc = tool.main(["dryrun", "--out", str(tmp_path)])
    printed = capsys.readouterr().out if capsys else ""
    files = "".join(f.read_text() for f in sorted(tmp_path.iterdir()))
    return rc, printed + files


def test_probe_runs_first_rolled_back_and_the_whole_run_passes(monkeypatch, tmp_path):
    db = FakeDb()
    rc, _ = _run(monkeypatch, tmp_path, db)
    assert rc == 0 and db.closed
    assert db.calls[0] == "-c BEGIN -c CREATE TEMP TABLE library_dryrun_write_probe (x int) -c ROLLBACK"
    assert all("transaction_read_only" in c for c in db.calls[1:])        # every later query proves read-only
    r = json.loads((tmp_path / "summary.json").read_text())
    assert r["problems"] == [] and r["safety"]["write_probe_refused"] is True
    assert r["schema"]["categories_accepted"] == "25/25" and all(r["schema"]["checks_found"].values())
    assert r["kinds"]["scenarios"]["classification"]["insert"] == NS
    assert r["kinds"]["comparisons"]["classification"]["insert"] == NC
    assert all(k["classified_exactly_once"] and k["classification"]["update"] == 0 for k in r["kinds"].values())
    assert sorted(p.name for p in tmp_path.iterdir()) == ["summary.json", "summary.md"]   # no per-record file


def test_an_accepted_write_stops_before_any_read(monkeypatch, tmp_path):
    db = FakeDb(probe="accepted")
    rc, out = _run(monkeypatch, tmp_path, db)
    assert rc == 1 and db.closed and len(db.calls) == 1             # nothing else ran
    assert "STOP: write_accepted_rolled_back" in out


def test_a_tls_failure_is_reported_as_such_and_not_as_read_only(monkeypatch, tmp_path, capsys):
    db = FakeDb(probe="tls")
    rc, out = _run(monkeypatch, tmp_path, db, capsys)
    assert rc == 1 and len(db.calls) == 1 and "STOP: tls_verification_failed" in out
    assert SENTINEL not in out and "certificate verify failed" not in out


def test_a_query_outside_a_read_only_transaction_stops(monkeypatch, tmp_path):
    rc, out = _run(monkeypatch, tmp_path, FakeDb(read_only=False))
    assert rc == 1 and "STOP: query_not_read_only" in out


def test_database_errors_and_exceptions_print_only_a_category(monkeypatch, tmp_path, capsys):
    db = FakeDb(fail_on="pg_proc")
    rc, out = _run(monkeypatch, tmp_path, db, capsys)
    assert rc == 1 and db.closed and "STOP: query_failed" in out
    assert SENTINEL not in out and "invalid input syntax" not in out
    db = FakeDb(boom=True)
    rc, out = _run(monkeypatch, tmp_path, db, capsys)
    assert rc == 1 and db.closed and "STOP: unexpected RuntimeError" in out
    assert SENTINEL not in out and "postgresql://" not in out


def test_rows_hidden_by_rls_are_a_schema_problem(monkeypatch, tmp_path):
    rc, _ = _run(monkeypatch, tmp_path, FakeDb(sees_all=False))
    r = json.loads((tmp_path / "summary.json").read_text())
    assert rc == 1 and any("row-level security" in p for p in r["problems"])


def test_public_output_holds_no_production_ids_titles_or_text(monkeypatch, tmp_path, capsys):
    """Stored rows carry sentinel ids, titles and text; one duplicates a library record, one shares an
    id with a library record. The printed log and the written files hold aggregates only."""
    _, s0 = SCEN[0]
    _, s1 = SCEN[1]
    _, c0 = COMP[0]
    stored_s = [{**copy.deepcopy(s0), "id": f"{SENTINEL.lower()}-dup", "status": "PUBLISHED", "reviewed": True,
                 "context": f"{SENTINEL} context"},
                {**copy.deepcopy(s1), "title": f"{SENTINEL} edited title", "status": "REVIEW"}]
    stored_c = [{**copy.deepcopy(c0), "id": f"{SENTINEL.lower()}-cmp", "title": f"{SENTINEL} title",
                 "summary": f"{SENTINEL} summary", "status": "ARCHIVED"}]
    rc, out = _run(monkeypatch, tmp_path, FakeDb(rows={"scenarios": stored_s, "word_comparisons": stored_c}), capsys)
    assert rc == 0
    assert SENTINEL not in out and SENTINEL.lower() not in out
    for _, r in SCEN + COMP:                       # not even the library's own ids or titles
        assert r["id"] not in out, r["id"]
    r = json.loads((tmp_path / "summary.json").read_text())
    k = r["kinds"]["scenarios"]
    assert k["classification"]["duplicate"] == 1 and k["duplicates_by_reason"] == {"same title": 1}   # context differs
    assert k["classification"]["skip_existing"] == 1 and k["skipped_by_stored_status"] == {"REVIEW": 1}
    assert k["stored_by_status"] == {"PUBLISHED": 1, "REVIEW": 1}
    assert r["kinds"]["comparisons"]["duplicates_by_reason"] == {"same headwords": 1}


def test_error_categories():
    import library_import as tool
    cases = {
        "psql: error: connection to server at \"h\" failed: SSL error: certificate verify failed": "tls_verification_failed",
        "server certificate for \"x\" does not match host name \"y\"": "tls_verification_failed",
        "FATAL:  password authentication failed for user \"u\"": "authentication_failed",
        "ERROR:  cannot execute CREATE TABLE in a read-only transaction": "write_refused",
        "psql: error: connection to server at \"h\", port 5432 failed: timeout expired": "connection_failed",
        "ERROR:  canceling statement due to statement timeout": "statement_timeout",
        "ERROR:  permission denied for table scenarios": "permission_denied",
        "ERROR:  relation \"public.scenarios\" does not exist": "schema_object_missing",
        "ERROR:  something else": "query_failed",
    }
    for text, cat in cases.items():
        assert tool.error_category(text) == cat, text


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
    assert d["action"] == "duplicate" and d["reason"] == "same content" and p["counts"]["insert"] == NS - 1


def test_every_record_is_classified_exactly_once_and_deterministically():
    for kind, recs in (("scenarios", SCEN), ("comparisons", COMP)):
        a = lp.plan(kind, recs, [], sc.CATEGORIES if kind == "scenarios" else None)
        b = lp.plan(kind, list(recs), [], sc.CATEGORIES if kind == "scenarios" else None)
        assert [i["id"] for i in a["items"]] == [r["id"] for _, r in recs]
        assert len({i["id"] for i in a["items"]}) == len(recs) and a == b
        assert sum(v for k, v in a["counts"].items() if k != "update") == len(recs)


def test_connection_uses_verify_full_with_the_pinned_supabase_roots(monkeypatch):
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
        assert "VOCABIST_PROD_DB_URL" not in db.env
        assert db.env["PGSSLMODE"] == "verify-full"                             # chain and host name verified
        assert db.env["PGSSLROOTCERT"] == str(prod_migrate.SUPABASE_CA_BUNDLE)  # only the pinned roots
        assert db.env["PGSSLMINPROTOCOLVERSION"] == "TLSv1.2"
        assert db.env["PGREQUIREAUTH"] == "scram-sha-256,md5"                  # never a clear-text password
        # nothing from the runner's environment can override or loosen TLS (PG* are dropped)
        assert {k for k in db.env if k.startswith("PGSSL")} == {"PGSSLMODE", "PGSSLROOTCERT", "PGSSLMINPROTOCOLVERSION"}
    finally:
        db.close()
    assert not db.tmp.exists()


def test_ca_bundle_is_the_pinned_public_supabase_roots():
    import prod_migrate
    assert prod_migrate.ca_bundle_fingerprints() == prod_migrate.SUPABASE_CA_SHA256
    text = prod_migrate.SUPABASE_CA_BUNDLE.read_text()
    assert text.count("-----BEGIN CERTIFICATE-----") == 2 and "PRIVATE KEY" not in text


def test_a_changed_or_missing_ca_bundle_stops_before_connecting(monkeypatch, tmp_path):
    import prod_migrate
    url = "postgresql://postgres.abcdefghijkl:" + "pw-pw-pw-pw" + "@aws-0-eu-west-2.pooler.supabase.com:5432/postgres"
    other = tmp_path / "ca.pem"
    other.write_text(prod_migrate.SUPABASE_CA_BUNDLE.read_text().split("-----BEGIN CERTIFICATE-----")[0]
                     + "-----BEGIN CERTIFICATE-----" + prod_migrate.SUPABASE_CA_BUNDLE.read_text()
                     .split("-----BEGIN CERTIFICATE-----")[1])                       # only one of the two roots
    for path in (other, tmp_path / "missing.pem"):
        monkeypatch.setattr(prod_migrate, "SUPABASE_CA_BUNDLE", path)
        monkeypatch.setenv("VOCABIST_PROD_DB_URL", url)
        try:
            prod_migrate.Db(allow_local=False)
            raise AssertionError(path)
        except prod_migrate.Stop as e:
            assert "CA bundle" in str(e)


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


def test_workflow_is_dry_run_only_pinned_and_uploads_nothing():
    w = open(WORKFLOW).read()
    on = w[w.index("\non:"):w.index("\npermissions:")]
    assert "workflow_dispatch:" in on and "options: [dryrun]" in on
    for trig in ("push:", "pull_request", "schedule:", "workflow_call:", "workflow_run:"):
        assert trig not in on, trig
    assert "permissions:\n  contents: read\n" in w
    assert "environment: vocabist-production-db" in w and "if: github.ref == 'refs/heads/main'" in w
    assert "upload-artifact" not in w and "pip install" not in w
    import re
    uses = re.findall(r"uses:\s*(\S+)", w)
    assert uses and all(re.fullmatch(r"[\w.-]+/[\w.-]+@[0-9a-f]{40}", u) for u in uses), uses
    assert w.count("secrets.") == 1 and w.count("VOCABIST_PROD_DB_URL: ${{ secrets.VOCABIST_PROD_DB_URL }}") == 1
    assert 'python tools/library_import.py "$STAGE" --out "$RUNNER_TEMP/library-import"' in w
    assert "--allow-local" not in w and "--repo-only" not in w
