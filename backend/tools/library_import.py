"""Real-world English / Easily Confused Words library import: dry run (read-only).

    python tools/library_import.py dryrun --out DIR              # live database, read-only
    python tools/library_import.py dryrun --out DIR --repo-only  # no database: the repository's
                                                                 # curated content stands in for it

Connection: only VOCABIST_PROD_DB_URL, handled by tools/prod_migrate.Db: masked, password in a
0600 file, TLS sslmode=verify-full against the pinned Supabase root CAs, every session SET
default_transaction_read_only = on. This tool has no write path.

Public output only (the repository and its Actions logs are public): aggregate counts, schema
check results and safe error categories. Never printed or written: production record ids,
titles, text, headwords, database error messages, SQL results, connection details. Live mode
writes DIR/summary.json and DIR/summary.md with the same aggregates (the workflow uploads no
artifact). Only --repo-only, which reads no database, writes the per-record plan.

Order: (1) a write probe inside BEGIN ... ROLLBACK, which PostgreSQL must refuse, before any read;
(2) every query reports current_setting('transaction_read_only') from its own transaction;
(3) schema, RLS visibility, stored rows of public.scenarios and public.word_comparisons (content
columns only); (4) the plan (library_import_plan.plan), reduced to counts.

Exit 0: all checks passed. Exit 1: a stop or a schema problem (category printed).
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
BACKEND = HERE.parent
sys.path.insert(0, str(BACKEND))
sys.path.insert(0, str(HERE))

import library_import_plan as lp  # noqa: E402
import scenarios as sc  # noqa: E402
from content_batches import LIBRARY_VERSION, library_records  # noqa: E402

CONTENT_COLS = {"scenarios": lp.SCENARIO_FIELDS, "comparisons": lp.COMPARISON_FIELDS}
REQUIRED_CHECKS = ("scenarios_category_check", "scenarios_status_check", "scenarios_provenance_check",
                   "word_comparisons_status_check", "word_comparisons_provenance_check")


class DryRunStop(Exception):
    """Stop with a safe category (no database text)."""

    def __init__(self, category: str):
        super().__init__(category)
        self.category = category


def error_category(stderr: str) -> str:
    """A fixed category for a psql failure. The text itself is never printed: it can quote values."""
    t = (stderr or "").lower()
    if any(k in t for k in ("certificate", "ssl", "tls", "does not match host name", "sslrootcert")):
        return "tls_verification_failed"
    if "authentication" in t or "password" in t:
        return "authentication_failed"
    if "read-only transaction" in t:
        return "write_refused"
    if any(k in t for k in ("could not connect", "connection refused", "could not translate host", "timeout expired",
                            "server closed the connection", "connection to server")):
        return "connection_failed"
    if "statement timeout" in t or "canceling statement" in t:
        return "statement_timeout"
    if "permission denied" in t:
        return "permission_denied"
    if "does not exist" in t:
        return "schema_object_missing"
    return "query_failed"


def _json_query(db, sql: str):
    """One SELECT returning one JSON value, with PostgreSQL's own report of whether that very
    transaction is read-only. Anything but 'on' stops the run."""
    wrapped = f"SELECT json_build_object('ro', current_setting('transaction_read_only'), 'v', ({sql}))"
    rc, out, err = db.psql(["-tA", "-c", wrapped])
    if rc != 0:
        raise DryRunStop(error_category(err))
    text = out.strip()
    if not text:
        raise DryRunStop("empty_result")
    try:
        res = json.loads(text)
    except ValueError:
        raise DryRunStop("unreadable_result")
    if res.get("ro") != "on":
        raise DryRunStop("query_not_read_only")
    return res.get("v")


# Runs first. Inside an explicit transaction that is rolled back, so even if the read-only
# setting had not applied, the probe would leave nothing behind; the run then stops before any
# other query.
PROBE = ["-c", "BEGIN", "-c", "CREATE TEMP TABLE library_dryrun_write_probe (x int)", "-c", "ROLLBACK"]


def write_probe(db) -> bool:
    rc, _, err = db.psql(PROBE)
    if rc == 0:
        raise DryRunStop("write_accepted_rolled_back")
    cat = error_category(err)
    if cat != "write_refused":
        raise DryRunStop(cat)            # e.g. TLS or connection failure: not proof of read-only
    return True


def read_live(db) -> dict:
    refused = write_probe(db)
    ro = _json_query(db, "SELECT current_setting('default_transaction_read_only')")
    cols = _json_query(db, """
        SELECT coalesce(json_object_agg(t, c), '{}') FROM (
          SELECT table_name AS t, json_object_agg(column_name, data_type) AS c
          FROM information_schema.columns
          WHERE table_schema = 'public' AND table_name IN ('scenarios', 'word_comparisons')
          GROUP BY table_name) x""")
    checks = _json_query(db, """
        SELECT coalesce(json_object_agg(conname, pg_get_constraintdef(oid)), '{}') FROM pg_constraint
        WHERE contype = 'c' AND conrelid IN ('public.scenarios'::regclass, 'public.word_comparisons'::regclass)""")
    # Rows hidden by row-level security would look like "nothing stored" and plan false inserts.
    visibility = _json_query(db, """
        SELECT json_object_agg(c.relname, json_build_object(
                 'rls', c.relrowsecurity, 'force', c.relforcerowsecurity,
                 'sees_all', (NOT c.relrowsecurity)
                             OR (NOT c.relforcerowsecurity AND pg_get_userbyid(c.relowner) = current_user)
                             OR r.rolbypassrls OR r.rolsuper))
        FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace, pg_roles r
        WHERE n.nspname = 'public' AND c.relname IN ('scenarios', 'word_comparisons') AND r.rolname = current_user""")
    fns = _json_query(db, """
        SELECT coalesce(json_agg(DISTINCT proname), '[]') FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
        WHERE n.nspname = 'public' AND proname IN ('set_scenario_status', 'set_comparison_status')""")
    rows = {}
    for kind, table in lp.TABLE.items():
        fields = ", ".join(f"'{c}', {c}" for c in CONTENT_COLS[kind])
        rows[kind] = _json_query(db, f"""
            SELECT coalesce(json_agg(json_build_object('id', id, 'status', status, 'provenance', provenance,
                   'reviewed', reviewed_by IS NOT NULL, {fields}) ORDER BY id), '[]') FROM public.{table}""")
    return {"read_only": ro, "write_refused": refused, "columns": cols or {}, "checks": checks or {},
            "functions": fns or [], "visibility": visibility or {}, "rows": rows}


def repo_stand_in() -> dict:
    """No database: the curated repository content plays the stored rows (status unknown)."""
    from content_batches.scenarios_p7 import SCENARIOS_P7
    from expression_content import COMPARISONS
    from scenario_content import SCENARIOS
    return {"rows": {"scenarios": [{**s, "status": "repository"} for s in SCENARIOS + SCENARIOS_P7],
                     "comparisons": [{**c, "status": "repository"} for c in COMPARISONS]}}


def _blocked_class(problem: str) -> str:
    if "not accepted by the live table" in problem:
        return "category_not_accepted"
    if problem.startswith("gate "):
        return "publish_gate"
    return "table_check"


def build_plans(live: dict) -> dict:
    allowed = lp.constraint_values(live["checks"].get("scenarios_category_check", "")) if "checks" in live else None
    return {k: lp.plan(k, library_records(k), live["rows"][k], allowed if k == "scenarios" else None)
            for k in lp.TABLE}


def public_summary(live: dict, plans: dict, source: str) -> dict:
    """Aggregates only: counts, schema results, categories. No ids, titles, text or error messages."""
    out: dict = {"source": source, "library_version": LIBRARY_VERSION, "kinds": {}}
    problems: list = []
    if "checks" in live:
        checks = live["checks"]
        accepted = set(lp.constraint_values(checks.get("scenarios_category_check", "")))
        problems = lp.schema_problems(live["columns"], checks, live["functions"], sc.CATEGORIES)
        vis = {t: bool((live["visibility"].get(t) or {}).get("sees_all")) for t in lp.TABLE.values()}
        for t, ok in vis.items():
            if not ok:
                problems.append(f"row-level security may hide rows of public.{t} from this role")
        if live.get("read_only") != "on" or not live.get("write_refused"):
            problems.append("the session was not confirmed read-only")
        out["safety"] = {"write_probe_refused": bool(live.get("write_refused")),
                         "default_transaction_read_only": live.get("read_only"),
                         "every_query_read_only": True,          # otherwise the run would have stopped
                         "rls_all_rows_visible": vis}
        out["schema"] = {
            "columns_present": {t: f"{sum(1 for c in want if c in (live['columns'].get(t) or {}))}/{len(want)}"
                                for t, want in lp.REQUIRED_COLUMNS.items()},
            "categories_accepted": f"{len(accepted & set(sc.CATEGORIES))}/{len(sc.CATEGORIES)}",
            "categories_missing": sorted(set(sc.CATEGORIES) - accepted),
            "checks_found": {n: n in checks for n in REQUIRED_CHECKS},
            "status_functions_found": f"{len(set(live['functions']))}/2",
            "problems": problems,
        }
    for k, p in plans.items():
        items = p["items"]
        out["kinds"][k] = {
            "library_records": p["records"],
            "stored_rows": p["existing_rows"],
            "stored_by_status": p["existing_by_status"],
            "classification": p["counts"],          # insert, skip_identical, skip_existing, duplicate, blocked, update=0
            "duplicates_by_reason": lp._count(i.get("reason") for i in items if i["action"] == "duplicate"),
            "blocked_by_class": lp._count(_blocked_class(x) for i in items if i["action"] == "blocked"
                                          for x in i.get("problems", [])[:1]),
            "skipped_by_stored_status": lp._count(i.get("stored_status") for i in items
                                                  if i["action"] in ("skip_identical", "skip_existing")),
            "classified_exactly_once": len(items) == p["records"] == len({i["id"] for i in items}),
        }
    out["problems"] = problems
    return out


def markdown(s: dict) -> str:
    lines = [f"### Library import dry run ({s['source']}, {s['library_version']})", ""]
    if "safety" in s:
        sf, sch = s["safety"], s["schema"]
        lines += [
            "- TLS: `verify-full` against the pinned Supabase root CAs (connection succeeded)",
            f"- Write probe refused: `{sf['write_probe_refused']}`; default read-only: `{sf['default_transaction_read_only']}`; "
            f"every query read-only: `{sf['every_query_read_only']}`",
            f"- RLS, all rows visible: `{sf['rls_all_rows_visible']}`",
            f"- Columns present: `{sch['columns_present']}`; categories accepted: `{sch['categories_accepted']}` "
            f"(missing: {sch['categories_missing'] or 'none'}); status functions: `{sch['status_functions_found']}`",
            f"- Checks found: `{sch['checks_found']}`",
            f"- Schema problems: {sch['problems'] or 'none'}",
        ]
    lines += ["", "| Kind | Library | Stored rows | Insert | Update | Skip (same id, same content) | "
                  "Skip (same id, different content) | Duplicate | Blocked |", "|---|---|---|---|---|---|---|---|---|"]
    for k, v in s["kinds"].items():
        c = v["classification"]
        lines.append(f"| {k} | {v['library_records']} | {v['stored_rows']} | {c['insert']} | {c['update']} | "
                     f"{c['skip_identical']} | {c['skip_existing']} | {c['duplicate']} | {c['blocked']} |")
    for k, v in s["kinds"].items():
        lines.append(f"\n{k}: stored by status {v['stored_by_status'] or 'none'}; duplicates by reason "
                     f"{v['duplicates_by_reason'] or 'none'}; blocked by class {v['blocked_by_class'] or 'none'}; "
                     f"skipped by stored status {v['skipped_by_stored_status'] or 'none'}; "
                     f"classified exactly once: {v['classified_exactly_once']}")
    return "\n".join(lines) + "\n"


def _stop(out: Path, category: str) -> int:
    msg = f"STOP: {category}"
    print(msg)
    (out / "summary.md").write_text(f"### Library import dry run\n\n**{msg}**\n")
    (out / "summary.json").write_text(json.dumps({"stopped": category}))
    return 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("stage", choices=["dryrun"])
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--repo-only", action="store_true", help="no database: compare with the repository's content")
    ap.add_argument("--allow-local", action="store_true", help="CI rehearsal only: accept a localhost database")
    a = ap.parse_args(argv)
    a.out.mkdir(parents=True, exist_ok=True)
    if a.repo_only:
        live = repo_stand_in()
        plans = build_plans(live)
        (a.out / "plan-repo-only.json").write_text(json.dumps(plans, indent=2, ensure_ascii=False))
        summary = public_summary(live, plans, "repository only")
    else:
        import prod_migrate
        try:
            db = prod_migrate.Db(a.allow_local)
        except prod_migrate.Stop as e:          # fixed texts from Db (no secrets, no database output)
            return _stop(a.out, f"configuration: {e}")
        except Exception as e:  # noqa: BLE001  only the type, never a message
            return _stop(a.out, f"configuration: unexpected {type(e).__name__}")
        try:
            live = read_live(db)
            plans = build_plans(live)
            summary = public_summary(live, plans, "live database")
        except DryRunStop as e:
            return _stop(a.out, e.category)
        except Exception as e:  # noqa: BLE001  no traceback, no message: they could echo values
            return _stop(a.out, f"unexpected {type(e).__name__}")
        finally:
            db.close()
    (a.out / "summary.json").write_text(json.dumps(summary, indent=2))
    md = markdown(summary)
    (a.out / "summary.md").write_text(md)
    print(md)
    return 1 if summary["problems"] else 0


if __name__ == "__main__":
    sys.exit(main())
