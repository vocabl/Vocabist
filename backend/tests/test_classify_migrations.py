"""tools/classify_migrations.py and migrations/staging_audit.sql, without a database.

The same tool is also run in CI against real PostgreSQL databases that are fully migrated,
partially migrated and deliberately altered (.github/workflows/backend-auth-tests.yml).
"""
import re
import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND / "tools"))

import classify_migrations as cm  # noqa: E402

EXPS = cm.load_expectations()
BY_NUM = {e.number: e for e in EXPS}


# ---------------------------------------------------------------- helpers

def audit_text(upto: str = "024", *, sessions=(3, 3, 0), drop=(), alter_column=None,
               function_digest=None, extra_overload=None, rls_baseline=True, end=True) -> str:
    """fp| lines a database migrated through `upto` would print (with optional damage)."""
    lines = ["fp|meta|audit_version|2"]
    tables: dict[str, bool] = {}
    columns: dict[str, tuple[str, bool]] = {}
    indexes: dict[str, str] = {}
    constraints: dict[str, str] = {}
    functions: dict[str, str] = {}
    for e in EXPS:
        if e.number > upto:
            break
        for t, cols in e.tables.items():
            tables.setdefault(t, False)
            for c, v in cols.items():
                columns[f"{t}.{c}"] = v
        columns.update(e.columns)
        indexes.update(e.indexes)
        for c in e.constraints:
            constraints[c] = "CHECK (category = ANY (ARRAY['meeting_people'::text]))" if c.endswith("category_check") else "CHECK (true)"
        for t in e.rls:
            tables[t] = True
        functions.update(e.functions)
        if e.number == "022":
            constraints["scenarios.scenarios_category_check"] = "CHECK (category = ANY (ARRAY['everyday'::text]))"
    if upto >= "019" and rls_baseline:
        for t in cm.RLS_BASELINE_TABLES:
            if t in tables:
                tables[t] = True
    for key in drop:
        kind, name = key.split(":", 1)
        {"table": tables, "column": columns, "index": indexes, "constraint": constraints, "function": functions}[kind].pop(name)
    if alter_column:
        key, new_type = alter_column
        columns[key] = (new_type, columns[key][1])
    if function_digest:
        functions[function_digest[0]] = function_digest[1]
    for t, rls in sorted(tables.items()):
        lines.append(f"fp|table|{t}|{'t' if rls else 'f'}")
        # Supabase's default privileges give anon/authenticated every new table; only 019
        # revokes them on the 001-009 tables.
        if t in cm.RLS_BASELINE_TABLES and not (upto >= "019" and rls_baseline):
            lines.append(f"fp|grant|{t}|anon|DELETE,INSERT,SELECT,UPDATE")
    for k, (typ, nn) in sorted(columns.items()):
        lines.append(f"fp|column|{k}|{typ}|{'t' if nn else 'f'}|")
    for i, t in sorted(indexes.items()):
        lines.append(f"fp|index|{i}|{t}|f|0123")
    for c, d in sorted(constraints.items()):
        lines.append(f"fp|constraint|{c}|c|{d}")
    for f, d in sorted(functions.items()):
        lines.append(f"fp|function|{f}|p_user_id text|{d}|f|search_path=public, pg_temp|f")
    if extra_overload:
        lines.append(f"fp|function|{extra_overload}|p_x integer|ffff|f||f")
    if sessions is not None and "user_sessions" in tables:
        lines.append("fp|sessions|%d|%d|%d" % sessions)
    if end:
        lines.append("fp|meta|end|ok")
    return "\n".join(["== 13. Fingerprint", *lines, ""])


def classes(text: str) -> dict[str, str]:
    return {r.number: r.cls for r in cm.classify(EXPS, cm.parse_audit(text))}


# ---------------------------------------------------------------- parsing the migration files

def test_every_migration_001_to_024_is_parsed_in_order():
    assert [e.number for e in EXPS] == [f"{n:03d}" for n in range(1, 25)]


@pytest.mark.parametrize("number, kind, name", [
    ("010", "table", "password_reset_tokens"), ("010", "index", "password_reset_tokens_expires_idx"),
    ("011", "column", "profiles.preferences"), ("012", "column", "user_word_progress.first_learning_day"),
    ("012", "function", "start_new_word"), ("013", "function", "get_or_create_daily_plan"),
    ("013", "index", "analytics_daily_plan_unique"), ("014", "function", "complete_session"),
    ("015", "table", "learning_sessions"), ("015", "function", "touch_learning_session"),
    ("016", "table", "billing_events"), ("016", "column", "users.pro_until"),
    ("016", "function", "apply_provider_entitlement"), ("017", "column", "user_word_progress.srs_stability"),
    ("017", "function", "review_queue"), ("017", "constraint", "user_word_progress.uwp_srs_bounds"),
    ("018", "table", "content_audit_log"), ("018", "constraint", "words.words_collocations_array"),
    ("021", "column", "articles.status"), ("021", "function", "set_article_status"),
    ("022", "table", "scenarios"), ("022", "function", "set_scenario_status"),
    ("023", "table", "word_comparisons"), ("023", "column", "scenarios.response_tasks"),
    ("023", "constraint", "scenarios.scenarios_category_check"), ("024", "table", "content_prereviews"),
])
def test_expected_objects_are_found(number, kind, name):
    e = BY_NUM[number]
    found = {"table": e.tables, "column": e.columns, "index": e.indexes,
             "constraint": e.constraints, "function": e.functions}[kind]
    assert name in found


def test_column_types_and_nullability_are_read():
    assert BY_NUM["011"].columns["profiles.preferences"] == ("jsonb", True)
    assert BY_NUM["017"].columns["user_word_progress.srs_stability"] == ("double precision", False)
    assert BY_NUM["017"].columns["user_word_progress.srs_reps"] == ("integer", True)
    assert BY_NUM["021"].columns["words.domains"] == ("text[]", True)
    assert BY_NUM["015"].tables["learning_sessions"]["skipped"] == ("integer[]", True)
    assert BY_NUM["010"].tables["password_reset_tokens"]["id"] == ("bigint", True)


def test_replaced_functions_have_one_version_per_file():
    assert BY_NUM["013"].functions["record_answer"] != BY_NUM["017"].functions["record_answer"]
    assert BY_NUM["018"].functions["set_word_status"] != BY_NUM["021"].functions["set_word_status"]


def test_body_digest_ignores_line_endings_and_indentation_only():
    a = cm.body_digest("\nBEGIN\n    RETURN 1;\nEND;\n")
    assert a == cm.body_digest("\r\nBEGIN\r\n\tRETURN 1;\r\nEND;\r\n")
    assert a != cm.body_digest("\nBEGIN\n    RETURN 2;\nEND;\n")


def test_header_dependencies_match_the_dependency_map():
    for path in sorted((BACKEND / "migrations").glob("0[0-2][0-9]_*.sql")):
        number = path.name[:3]
        m = re.search(r"^-- Depends\s*:(.*)$", path.read_text(encoding="utf-8"), re.M)
        if not m or number == "000":
            continue
        named = set(re.findall(r"\b0\d\d\b", m.group(1)))
        for lo, hi in re.findall(r"\b(0\d\d)\s*[-–]\s*(0\d\d)\b", m.group(1)):
            named |= {f"{n:03d}" for n in range(int(lo), int(hi) + 1)}
        assert set(cm.DEPENDS[number]) <= named, (number, cm.DEPENDS[number], sorted(named))
        assert all(d < number for d in cm.DEPENDS[number])


# ---------------------------------------------------------------- classification

def test_fully_migrated_database_is_all_a():
    got = classes(audit_text("024"))
    assert all(got[n] == "A" for n in got), got


def test_database_stopped_at_015():
    got = classes(audit_text("015", sessions=(5, 0, 5)))
    assert all(got[f"{n:03d}"] == "A" for n in range(1, 16)), got
    assert all(got[n] == "C" for n in ("016", "017", "018", "019", "020", "021", "022", "023", "024")), got
    plan = cm.apply_plan(cm.classify(EXPS, cm.parse_audit(audit_text("015", sessions=(5, 0, 5)))))
    assert plan["stop"] == []
    assert plan["apply_in_order"] == ["016", "017", "018", "019", "021", "022", "023", "024"]


def test_database_at_009_like_the_dashboard_screenshot():
    got = classes(audit_text("009", sessions=(2, 0, 2)))
    assert all(got[f"{n:03d}"] == "A" for n in range(1, 10))
    assert all(got[f"{n:03d}"] == "C" for n in range(10, 25))


def test_older_function_version_counts_as_not_applied():
    # 017 missing: record_answer is still at 013's version
    got = classes(audit_text("016"))
    assert got["013"] == "A" and got["017"] == "C"


def test_one_missing_index_is_partial():
    got = classes(audit_text("024", drop=["index:learning_paths_user_updated"]))
    assert got["022"] == "B"
    plan = cm.apply_plan(cm.classify(EXPS, cm.parse_audit(audit_text("024", drop=["index:learning_paths_user_updated"]))))
    assert "022 is B" in plan["stop"] and plan["apply_in_order"] == []


def test_other_column_type_is_conflicting():
    assert classes(audit_text("024", alter_column=("user_word_progress.srs_reps", "bigint")))["017"] == "D"


def test_hand_edited_function_is_conflicting():
    assert classes(audit_text("024", function_digest=("review_counts", "0" * 32)))["017"] == "D"


def test_extra_overload_is_conflicting():
    assert classes(audit_text("024", extra_overload="set_article_status"))["021"] == "D"


def test_missing_column_in_existing_table_is_conflicting():
    assert classes(audit_text("024", drop=["column:learning_sessions.revision"]))["015"] == "D"


def test_023_category_rule_needs_the_new_category():
    text = audit_text("022").replace("fp|meta|end|ok", "fp|column|scenarios.response_tasks|jsonb|t|\nfp|meta|end|ok")
    got = classes(text)
    assert got["022"] == "A" and got["023"] == "B"


def test_019_reads_rls_and_client_grants():
    assert classes(audit_text("024", rls_baseline=False))["019"] == "C"


@pytest.mark.parametrize("sessions, want", [((10, 10, 0), "A"), ((10, 0, 10), "C"), ((10, 4, 6), "B"), ((0, 0, 0), "E")])
def test_020_from_session_counts(sessions, want):
    assert classes(audit_text("024", sessions=sessions))["020"] == want


def test_out_of_order_application_stops_the_plan():
    # 017's objects exist, but 012 (its dependency) does not
    text = audit_text("024", drop=["column:user_word_progress.first_learning_day", "function:start_new_word",
                                   "index:uwp_user_first_day_idx", "index:analytics_answer_attempt_idx"])
    results = cm.classify(EXPS, cm.parse_audit(text))
    assert {r.number: r.cls for r in results}["012"] == "C"
    assert any("017 is A but its dependency 012" in s for s in cm.apply_plan(results)["stop"])


def test_existing_duplicate_daily_plans_stop_the_plan_before_013():
    text = audit_text("011", sessions=(2, 0, 2)).replace(
        "fp|meta|end|ok", "fp|precheck|013|duplicate daily plans (user, plan_date)|3\nfp|precheck|014|sessions with more than one stored completion result|0\nfp|meta|end|ok")
    live = cm.parse_audit(text)
    plan = cm.apply_plan(cm.classify(EXPS, live), live)
    assert plan["apply_in_order"] == []
    assert any(s.startswith("013 would stop on existing data: 3 duplicate daily plans") for s in plan["stop"])
    # the same count is irrelevant once 013 is applied
    live = cm.parse_audit(audit_text("024").replace("fp|meta|end|ok", "fp|precheck|013|duplicate daily plans (user, plan_date)|3\nfp|meta|end|ok"))
    assert cm.apply_plan(cm.classify(EXPS, live), live)["stop"] == []


def test_incomplete_audit_is_refused():
    with pytest.raises(ValueError, match="incomplete"):
        cm.parse_audit(audit_text("024", end=False))


def test_cli_expect(tmp_path, capsys):
    f = tmp_path / "audit.txt"
    f.write_text(audit_text("015", sessions=(1, 0, 1)))
    assert cm.main([str(f), "--expect", "001-015:A,016-024:C"]) == 0
    assert cm.main([str(f), "--expect", "016:A"]) == 1
    assert "Apply in this order, each in one transaction: 016, 017, 018, 019, 021, 022, 023, 024" in capsys.readouterr().out


# ---------------------------------------------------------------- the audit script is read-only

AUDIT_SQL = (BACKEND / "migrations" / "staging_audit.sql").read_text(encoding="utf-8")


def _sql_without_comments_and_strings(sql: str) -> str:
    sql = re.sub(r"--[^\n]*", "", sql)
    return re.sub(r"'(?:[^']|'')*'", "''", sql)


def test_audit_runs_in_one_read_only_transaction_that_is_rolled_back():
    sql = "\n".join(line for line in _sql_without_comments_and_strings(AUDIT_SQL).splitlines()
                    if not line.lstrip().startswith("\\"))
    statements = [s.strip() for s in sql.split(";") if s.strip()]
    assert statements[0] == "BEGIN READ ONLY"
    assert statements[-1] == "ROLLBACK"
    assert len(re.findall(r"\b(BEGIN|COMMIT|ROLLBACK|SAVEPOINT|ABORT|START\s+TRANSACTION|END\s*;)", _sql_without_comments_and_strings(AUDIT_SQL))) == 2


def test_audit_contains_no_write_or_ddl_statement():
    body = _sql_without_comments_and_strings(AUDIT_SQL).upper()
    forbidden = r"\b(INSERT|UPDATE|DELETE|MERGE|UPSERT|CREATE|ALTER|DROP|TRUNCATE|GRANT|REVOKE|COPY|VACUUM|ANALYZE|REINDEX|CLUSTER|COMMENT|LOCK|CALL|DO|NOTIFY|REFRESH|IMPORT|SECURITY\s+LABEL|SET\s+(SESSION|LOCAL|ROLE))\b"
    assert re.findall(forbidden, body) == []
    # only harmless functions that run SQL text: query_to_xml with fixed SELECT count(*)
    assert set(re.findall(r"QUERY_TO_XML\(FORMAT\('([^']*)'", AUDIT_SQL.upper())) <= {"SELECT COUNT(*) AS N FROM PUBLIC.%I"}


def test_audit_uses_no_shell_or_file_meta_commands():
    sql = re.sub(r"--[^\n]*", "", AUDIT_SQL)
    metas = set(re.findall(r"^\s*\\([a-z!]+)", sql, re.M)) | set(re.findall(r"\\(gset|g|o|w|copy|!|i|ir|include)\b", sql))
    assert metas <= {"set", "pset", "qecho", "if", "else", "endif", "gset"}, metas


def test_audit_never_selects_secret_columns():
    body = _sql_without_comments_and_strings(AUDIT_SQL).lower()
    for col in ("password_hash", "token_hash", "email", "picture", "revenuecat"):
        assert col not in body
    # session tokens appear only inside count(*) FILTER (...) predicates
    for m in re.finditer(r"session_token", body):
        before = body[max(0, m.start() - 40):m.start()]
        assert "filter (where" in before or "column_name =" in before or "column_name" in body[m.start() - 60:m.start()], before
