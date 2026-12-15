"""tools/prod_migrate.py without a database: connection handling, secret masking, go/no-go logic."""
import os
import stat
import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND / "tools"))

import prod_migrate as pm  # noqa: E402

FAKE_PW = "S3cr%3At-Pw!x"      # not a credential; URL-encoded ':' on purpose


def url(user="postgres.abcdefghijklmnopqrst", pw=FAKE_PW, host="aws-0-ap-southeast-1.pooler.supabase.com", port=5432, scheme="postgresql"):
    auth = user + (":" + pw if pw else "")
    return f"{scheme}://{auth}@{host}:{port}/postgres"


POOLER = url()


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    pm._SECRETS.clear()
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    yield
    pm._SECRETS.clear()


def make(monkeypatch, url, allow_local=False):
    monkeypatch.setenv("VOCABIST_PROD_DB_URL", url)
    return pm.Db(allow_local)


def test_session_pooler_url_becomes_libpq_settings_without_the_password(monkeypatch):
    db = make(monkeypatch, POOLER)
    try:
        assert "VOCABIST_PROD_DB_URL" not in os.environ and "VOCABIST_PROD_DB_URL" not in db.env
        assert db.env["PGHOST"] == "aws-0-ap-southeast-1.pooler.supabase.com" and db.env["PGPORT"] == "5432"
        assert db.env["PGUSER"] == "postgres.abcdefghijklmnopqrst"
        # the server certificate is verified (chain to the pinned Supabase roots, host name)
        assert db.env["PGSSLMODE"] == "verify-full" and db.env["PGSSLROOTCERT"] == str(pm.SUPABASE_CA_BUNDLE)
        assert "PGPASSWORD" not in db.env and all("S3cr" not in v for v in db.env.values())
        pf = Path(db.env["PGPASSFILE"])
        assert stat.S_IMODE(pf.stat().st_mode) == 0o600
        assert pf.read_text().strip().endswith(":S3cr\\:t-Pw!x")       # URL-decoded, ':' escaped for libpq
    finally:
        db.close()
    assert not pf.exists()


def test_every_part_of_the_url_is_scrubbed(monkeypatch, capsys):
    make(monkeypatch, POOLER).close()
    text = "connect to aws-0-ap-southeast-1.pooler.supabase.com as postgres.abcdefghijklmnopqrst with S3cr:t-Pw!x ref abcdefghijklmnopqrst"
    out = pm.scrub(text)
    for secret in ("S3cr:t-Pw!x", "abcdefghijklmnopqrst", "pooler.supabase.com"):
        assert secret not in out
    assert "postgres" in pm.scrub("database postgres")                   # common words are not masked


def test_github_mask_commands_are_emitted_first(monkeypatch, capsys):
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    make(monkeypatch, POOLER).close()
    lines = capsys.readouterr().out.splitlines()
    assert lines and all(line.startswith("::add-mask::") for line in lines)
    assert "::add-mask::S3cr:t-Pw!x" in lines


@pytest.mark.parametrize("url, why", [
    (url(user="postgres", host="db.abcdefghijklmnopqrst.supabase.co"), "SESSION pooler"),
    (url(host="aws-0-x.pooler.supabase.com", port=6543), "SESSION pooler"),
    (url(pw=""), "password"),
    (url(scheme="mysql"), "postgresql://"),
    ("postgresql://vocabist@localhost:5432/x", "--allow-local"),
    ("", "not set"),
])
def test_unsupported_urls_are_refused_before_connecting(monkeypatch, url, why):
    with pytest.raises(pm.Stop, match=why.replace("-", r"\-").replace("/", "/")):
        make(monkeypatch, url)


def test_reviewed_files_unchanged():
    pm.verify_reviewed_files()


def classes(**over):
    c = {f"{n:03d}": "A" for n in range(1, 10)}
    c.update({n: "C" for n in pm.ORDER})
    c["020"] = "B"
    c.update(over)
    return c


PRE0 = {"p3_invalid_local_dates": 0, "dup_daily_plans_013": 0, "dup_ledger_attempts_013": 0, "dup_completion_results_014": 0}


def plan(cls):
    return {"stop": [], "apply_in_order": [n for n in pm.ORDER if cls[n] == "C"], "020": cls["020"]}


def test_production_state_today_is_a_go():
    c = classes()
    assert pm.check_main_state(c, plan(c), PRE0) == []


def test_resuming_after_a_partial_run_is_a_go():
    c = classes(**{n: "A" for n in pm.ORDER[:5]})
    assert pm.check_main_state(c, plan(c), PRE0) == []


@pytest.mark.parametrize("over, pre, needle", [
    ({"013": "B"}, {}, "013 is B"),
    ({"017": "D"}, {}, "017 is D"),
    ({"011": "A"}, {}, "not a prefix"),
    ({"005": "C"}, {}, "baseline 005"),
    ({}, {"p3_invalid_local_dates": 2}, "p3_invalid_local_dates = 2"),
    ({}, {"dup_daily_plans_013": 1}, "dup_daily_plans_013 = 1"),
])
def test_unexpected_states_stop(over, pre, needle):
    c = classes(**over)
    stop = pm.check_main_state(c, plan(c), {**PRE0, **pre})
    assert any(needle in s for s in stop), stop


def test_a_data_precheck_for_an_applied_migration_does_not_stop():
    c = classes(**{n: "A" for n in pm.ORDER[:4]})       # 010-013 applied
    assert pm.check_main_state(c, plan(c), {**PRE0, "dup_daily_plans_013": 3, "p3_invalid_local_dates": 1}) == []


@pytest.mark.parametrize("argv, needle", [
    (["main"], "needs --confirm apply-main"),
    (["main", "--confirm", "yes"], "needs --confirm apply-main"),
    (["m020", "--confirm", "apply-main"], "needs --confirm hash-sessions"),
    (["main", "--confirm", "apply-main"], "needs --api"),
])
def test_writes_need_the_confirm_word_and_the_api(tmp_path, capsys, monkeypatch, argv, needle):
    monkeypatch.setenv("VOCABIST_PROD_DB_URL", POOLER)
    assert pm.main([*argv, "--out", str(tmp_path)]) == 1
    assert needle in capsys.readouterr().out


def test_error_text_keeps_only_the_error_line():
    err = ('psql:010.sql:12: ERROR:  duplicate key value violates unique constraint "users_email_unique"\n'
           "DETAIL:  Key (email)=(someone@example.com) already exists.\n")
    assert "someone@example.com" not in pm.first_error(err)
    assert "duplicate key" in pm.first_error(err)


def test_writes_must_be_single_transactions(monkeypatch):
    db = make(monkeypatch, POOLER)
    try:
        with pytest.raises(pm.Stop, match="one transaction"):
            db.psql(["-f", "x.sql"], write=True)
    finally:
        db.close()


def test_migration_027_files_match_the_reviewed_hashes():
    import hashlib
    assert hashlib.sha256(pm.M027_FILE.read_bytes()).hexdigest() == pm.M027_SHA256
    assert hashlib.sha256(pm.M027_ROLLBACK.read_bytes()).hexdigest() == pm.M027_ROLLBACK_SHA256
    check = pm.M027_CHECK.read_text()
    assert check.lstrip().splitlines()[0].startswith("--") and "BEGIN;" in check and check.rstrip().endswith("ROLLBACK;")
    assert "COMMIT" not in check.upper()


def test_m027_needs_its_confirm_word(tmp_path, capsys):
    assert pm.main(["m027", "--out", str(tmp_path)]) == 1
    assert "needs --confirm apply-027" in capsys.readouterr().out


def test_migration_029_files_match_the_reviewed_hashes_and_the_check_rolls_back():
    import hashlib
    assert hashlib.sha256(pm.M029_FILE.read_bytes()).hexdigest() == pm.M029_SHA256
    assert hashlib.sha256(pm.M029_ROLLBACK.read_bytes()).hexdigest() == pm.M029_ROLLBACK_SHA256
    check = pm.M029_CHECK.read_text()
    assert "BEGIN;" in check and check.rstrip().endswith("ROLLBACK;") and "COMMIT" not in check.upper()
    sql = pm.M029_FILE.read_text()
    for fn in pm.M029_FUNCTIONS + pm.M029_HELPERS:
        assert f"FUNCTION public.{fn}(" in sql, fn
    assert sql.count("SECURITY DEFINER SET search_path = public, pg_temp") == len(pm.M029_FUNCTIONS)
    assert "EXECUTE format(" in sql and "INSERT INTO public.ai_settings (key, value, version, updated_by)" in sql
    assert "DROP TABLE" not in sql and "TRUNCATE" not in sql and "DELETE FROM public.words" not in sql


def test_m029_needs_its_confirm_word(tmp_path, capsys):
    assert pm.main(["m029", "--out", str(tmp_path)]) == 1
    assert "needs --confirm apply-029" in capsys.readouterr().out


def _m029_state(**over):
    fn = {"definer": True, "search_path": "search_path=public, pg_temp", "owner_is_table_owner": True,
          "service_role": True, "public": False, "anon": False, "authenticated": False}
    helper = dict(fn, definer=False, service_role=False)
    v = {"tables": [{"name": t, "rls": True, "policies": 0, "clients": False,
                     "service_role": {"select": True, "insert": False, "update": False, "delete": False}}
                    for t in pm.M029_TABLES],
         "functions": [dict(fn, name=f) for f in pm.M029_FUNCTIONS] + [dict(helper, name=h) for h in pm.M029_HELPERS],
         "indexes": list(pm.M029_INDEXES), "sequences_open": [], "rows": {}}
    v.update(over)
    return v


class _FakeDb:
    def __init__(self, state):
        self.state = state

    def one(self, sql):
        import json
        return json.dumps(self.state)


def test_m029_object_verification_accepts_the_reviewed_shape_and_names_every_deviation():
    assert pm.verify_m029_objects(_FakeDb(_m029_state()))["problems"] == []
    s = _m029_state()
    s["functions"].append(dict(s["functions"][0]))                           # an extra overload of one function
    s["functions"][1]["public"] = True                                       # PUBLIC may execute
    s["functions"][2]["owner_is_table_owner"] = False                        # owned by another role
    s["indexes"] = [i for i in s["indexes"] if not i.endswith("_scope_ts")]  # re-apply after rollback lost an index
    s["sequences_open"] = ["ai_settings_audit_id_seq"]
    problems = " | ".join(pm.verify_m029_objects(_FakeDb(s))["problems"])
    assert "overloads" in problems and "PUBLIC" in problems and "different role" in problems
    assert "ai_usage_events.ai_usage_events_scope_ts" in problems and "identity sequences" in problems


def test_m029_index_list_matches_the_migration_and_the_rollback_renames_indexes():
    sql = pm.M029_FILE.read_text()
    for entry in pm.M029_INDEXES:
        table, idx = entry.split(".")
        assert idx == f"{table}_pkey" or f"CREATE INDEX IF NOT EXISTS {idx} ON public.{table}" in sql, entry
    assert sql.count("CREATE INDEX IF NOT EXISTS") == sum(1 for e in pm.M029_INDEXES if not e.endswith("_pkey"))
    rb = pm.M029_ROLLBACK.read_text()
    assert "ALTER INDEX public.%I RENAME TO %I" in rb and "ALTER SEQUENCE public.%I RENAME TO %I" in rb


def test_migration_030_files_match_the_reviewed_hashes_and_the_check_rolls_back():
    import hashlib
    assert hashlib.sha256(pm.M030_FILE.read_bytes()).hexdigest() == pm.M030_SHA256
    assert hashlib.sha256(pm.M030_ROLLBACK.read_bytes()).hexdigest() == pm.M030_ROLLBACK_SHA256
    assert pm.M030_CHECK.read_text().rstrip().endswith("ROLLBACK;") and "M030_FUNCTIONAL_OK" in pm.M030_CHECK.read_text()
    import re
    sql = re.sub(r"--[^\n]*", "", pm.M030_FILE.read_text()).upper()       # code only, not comments
    for forbidden in ("DROP ", "DELETE ", "TRUNCATE", "UPDATE PUBLIC.WORDS", "ALTER TABLE PUBLIC.WORDS DROP"):
        assert forbidden not in sql, forbidden                     # additive only
    assert "SECURITY DEFINER" not in sql and sql.count("ENABLE ROW LEVEL SECURITY") == 2


def test_m030_needs_its_confirm_word(tmp_path, capsys):
    assert pm.main(["m030", "--out", str(tmp_path)]) == 1
    assert "needs --confirm apply-030" in capsys.readouterr().out
