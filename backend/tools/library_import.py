"""Real-world English / Easily Confused Words library import: dry run (read-only).

    python tools/library_import.py dryrun --out DIR              # live database, read-only
    python tools/library_import.py dryrun --out DIR --repo-only  # no database: the repository's
                                                                 # curated content stands in for it

Connection: only VOCABIST_PROD_DB_URL, handled by tools/prod_migrate.Db (masked in the log,
password in a 0600 file, every session SET default_transaction_read_only = on). This tool
issues SELECT statements only; it has no write path. It never prints secrets or learner data:
the report holds content ids, titles, statuses and counts.

Checks:
  1. schema: the columns the importer writes, their types, the category / status / provenance
     CHECKs (all 25 scenario categories after migration 026) and the status functions;
  2. stored rows of public.scenarios and public.word_comparisons (content fields only);
  3. the plan per record (library_import_plan.plan): insert / skip_identical / skip_existing /
     duplicate / blocked, and update = 0 always;
  4. that the read-only session really refuses writes.

Writes DIR/library-dryrun.json and DIR/library-dryrun.md. Exit 1 on a schema problem or a stop.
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


def _json_query(db, sql: str):
    rc, out, err = db.psql(["-tA", "-c", sql])
    if rc != 0:
        from prod_migrate import Stop, first_error
        raise Stop(f"query failed: {first_error(err)}")
    text = out.strip()
    return json.loads(text) if text else None


def read_live(db) -> dict:
    ro = db.one("SHOW default_transaction_read_only")
    cols = _json_query(db, """
        SELECT coalesce(json_object_agg(t, c), '{}') FROM (
          SELECT table_name AS t, json_object_agg(column_name, data_type) AS c
          FROM information_schema.columns
          WHERE table_schema = 'public' AND table_name IN ('scenarios', 'word_comparisons')
          GROUP BY table_name) x""")
    checks = _json_query(db, """
        SELECT coalesce(json_object_agg(conname, pg_get_constraintdef(oid)), '{}') FROM pg_constraint
        WHERE contype = 'c' AND conrelid IN ('public.scenarios'::regclass, 'public.word_comparisons'::regclass)""")
    fns = _json_query(db, """
        SELECT coalesce(json_agg(DISTINCT proname), '[]') FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
        WHERE n.nspname = 'public' AND proname IN ('set_scenario_status', 'set_comparison_status')""")
    rows = {}
    for kind, table in lp.TABLE.items():
        fields = ", ".join(f"'{c}', {c}" for c in CONTENT_COLS[kind])
        rows[kind] = _json_query(db, f"""
            SELECT coalesce(json_agg(json_build_object('id', id, 'status', status, 'provenance', provenance,
                   'reviewed', reviewed_by IS NOT NULL, {fields}) ORDER BY id), '[]') FROM public.{table}""")
    # the session must refuse a write (proves nothing here could have changed data)
    rc, _, err = db.psql(["-c", "CREATE TEMP TABLE library_dryrun_write_probe (x int)"])
    return {"read_only": ro, "write_refused": rc != 0 and "read-only" in err, "columns": cols, "checks": checks,
            "functions": fns, "rows": rows}


def repo_stand_in() -> dict:
    """No database: the curated repository content plays the stored rows (status unknown)."""
    from content_batches.scenarios_p7 import SCENARIOS_P7
    from expression_content import COMPARISONS
    from scenario_content import SCENARIOS
    return {"rows": {"scenarios": [{**s, "status": "repository"} for s in SCENARIOS + SCENARIOS_P7],
                     "comparisons": [{**c, "status": "repository"} for c in COMPARISONS]}}


def build_report(live: dict, source: str) -> dict:
    allowed = None
    schema = []
    if "checks" in live:
        allowed = lp.constraint_values(live["checks"].get("scenarios_category_check", ""))
        schema = lp.schema_problems(live["columns"], live["checks"], live["functions"], sc.CATEGORIES)
        if live.get("read_only") != "on" or not live.get("write_refused"):
            schema.append("the session was not confirmed read-only")
    plans = {k: lp.plan(k, library_records(k), live["rows"][k], allowed if k == "scenarios" else None)
             for k in lp.TABLE}
    return {
        "source": source, "library_version": LIBRARY_VERSION,
        "schema": {"problems": schema, "categories_accepted": sorted(allowed) if allowed is not None else None,
                   "categories_needed": sorted(sc.CATEGORIES),
                   "checks": live.get("checks"), "functions": live.get("functions"),
                   "read_only": live.get("read_only"), "write_refused": live.get("write_refused")},
        "plans": plans,
    }


def markdown(r: dict) -> str:
    s = r["schema"]
    lines = [f"### Library import dry run ({r['source']}, {r['library_version']})", ""]
    if s["categories_accepted"] is not None:
        lines.append(f"- Read-only session: `{s['read_only']}`, write refused: `{s['write_refused']}`")
        lines.append(f"- Scenario categories accepted: {len(s['categories_accepted'])} "
                     f"(needed {len(s['categories_needed'])}, missing "
                     f"{sorted(set(s['categories_needed']) - set(s['categories_accepted'])) or 'none'})")
        lines.append(f"- Schema problems: {s['problems'] or 'none'}")
    lines += ["", "| Kind | Library | Stored rows | Insert | Update | Skip (identical) | Skip (stored, differs) | Duplicate | Blocked |",
              "|---|---|---|---|---|---|---|---|---|"]
    for k, p in r["plans"].items():
        c = p["counts"]
        lines.append(f"| {k} | {p['records']} | {p['existing_rows']} | {c['insert']} | {c['update']} | "
                     f"{c['skip_identical']} | {c['skip_existing']} | {c['duplicate']} | {c['blocked']} |")
    for k, p in r["plans"].items():
        lines.append(f"\nStored {k} by status: {p['existing_by_status'] or 'none'}")
        for i in p["items"]:
            if i["action"] != "insert":
                extra = i.get("matches") or i.get("problems") or i.get("stored_status")
                lines.append(f"- `{i['id']}`: {i['action']} {i.get('reason', '')} {extra}")
    return "\n".join(lines) + "\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("stage", choices=["dryrun"])
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--repo-only", action="store_true", help="no database: compare with the repository's content")
    ap.add_argument("--allow-local", action="store_true", help="CI rehearsal only: accept a localhost database")
    a = ap.parse_args(argv)
    a.out.mkdir(parents=True, exist_ok=True)
    if a.repo_only:
        report = build_report(repo_stand_in(), "repository only")
    else:
        from prod_migrate import Db, Stop, say
        try:
            db = Db(a.allow_local)
        except Stop as e:
            print(f"STOP: {e}")
            (a.out / "STOP.txt").write_text(str(e))
            return 1
        try:
            report = build_report(read_live(db), "live database")
        except Stop as e:
            say(f"STOP: {e}")
            (a.out / "STOP.txt").write_text(str(e))
            return 1
        finally:
            db.close()
    (a.out / "library-dryrun.json").write_text(json.dumps(report, indent=2, ensure_ascii=False))
    md = markdown(report)
    (a.out / "library-dryrun.md").write_text(md)
    print(md)
    return 1 if report["schema"]["problems"] else 0


if __name__ == "__main__":
    sys.exit(main())
