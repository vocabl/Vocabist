"""Production import of the Real-world English / Easily Confused Words library (WRITES).

    python tools/library_write.py import --out DIR --confirm insert-library-drafts \
        --expect-project-sha256 HEX --expect-scenarios 100 --expect-comparisons 149 --backup-verified

Only from .github/workflows/prod-content-write.yml (manual, protected environment). It writes to
three tables only: public.scenarios, public.word_comparisons (new rows) and
public.content_audit_log (one "import" row per new record). It never updates or deletes, and
reads no user, progress, session or account table.

Sequence (any failure stops; nothing is half-written):
  1. arguments: the exact confirm phrase, a backup confirmation, expected counts, and the
     SHA-256 of the Supabase project ref the owner intends (from the dashboard URL);
  2. connection: tools/prod_migrate.Db (TLS verify-full to the pinned Supabase roots, password
     in a 0600 file, masked); the project ref of the connection must hash to the expected value;
  3. read-only phase, unchanged from the reviewed dry run (tools/library_import.read_live): write
     probe refused, every query read-only, schema, RLS, stored rows; plus: no user triggers on the
     two tables, and the audit table's columns;
  4. plan (library_import_plan.plan): new records only; it must match the expected counts
     exactly, with nothing blocked. If every record is already stored with identical content,
     the run reports "already imported" and writes nothing (safe to re-run);
  5. ONE transaction (psql -1, ON_ERROR_STOP): SET TRANSACTION READ WRITE; LOCK both tables
     (SHARE ROW EXCLUSIVE: no concurrent writes); re-check that each table still holds exactly
     the rows read in step 3 (count + md5 of the ids); INSERT ... ON CONFLICT (id) DO NOTHING
     with status REVIEW and provenance AI_GENERATED; the inserted count must equal the plan;
     audit rows; a final check that every new row is REVIEW / AI_GENERATED / unreviewed. Any
     mismatch raises, and the whole transaction rolls back;
  6. verification in a new read-only session: the plan now classifies every planned record as
     stored with identical content, statuses and audit rows as expected.

Public output: aggregate counts and fixed categories only (no ids, titles, text, SQL, database
messages or connection details). The workflow uploads no artifact.
"""
from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import re
import secrets
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

import library_import as ro  # noqa: E402  the reviewed read-only phase
import library_import_plan as lp  # noqa: E402
from content_batches import LIBRARY_VERSION, library_records  # noqa: E402

CONFIRM = "insert-library-drafts"
STATUS, PROVENANCE = lp.IMPORT_STATUS, lp.IMPORT_PROVENANCE          # REVIEW (pending review), AI_GENERATED
AUDIT_SUBJECT = {"scenarios": "scenario:", "comparisons": "comparison:"}
AUDIT_COLUMNS = {"word_id", "action", "actor", "from_status", "to_status", "reason", "details", "created_at"}
# Columns written per table (all of migrations 022/023's content columns; status and provenance
# are fixed below; reviewed_by / reviewed_at / timestamps keep their defaults).
WRITE_COLUMNS = {kind: [c for c in lp.REQUIRED_COLUMNS[lp.TABLE[kind]] if c not in ("status", "provenance")]
                 for kind in lp.TABLE}
MARKERS = {
    "VOCABIST_IMPORT_STATE_CHANGED": "state_changed_rolled_back",
    "VOCABIST_IMPORT_COUNT_MISMATCH": "count_mismatch_rolled_back",
    "VOCABIST_IMPORT_VERIFY_FAILED": "verification_failed_rolled_back",
}


class Stop(Exception):
    def __init__(self, category: str):
        super().__init__(category)
        self.category = category


# ------------------------------------------------------------------ identity
def project_ref(db) -> str:
    """The Supabase project ref from the pooler user postgres.<ref> (Db accepts nothing else for a
    remote host). Local rehearsal databases use the user name itself."""
    user = db.env.get("PGUSER", "")
    return user.split(".", 1)[1] if "." in user else user


def fingerprint(ref: str) -> str:
    return hashlib.sha256(ref.encode()).hexdigest()


def check_identity(db, expected_sha256: str) -> str:
    got = fingerprint(project_ref(db))
    if not hmac.compare_digest(got, expected_sha256.lower()):
        raise Stop("project_mismatch")
    return got[:8]                                     # a short prefix only, for the log


# ------------------------------------------------------------------ extra read-only checks
def write_prerequisites(db) -> dict:
    """Read-only (same wrapper as the dry run): user triggers on the target tables would run code
    on insert; the audit table must have the expected columns."""
    triggers = ro._json_query(db, """
        SELECT count(*) FROM pg_trigger
        WHERE NOT tgisinternal AND tgrelid IN ('public.scenarios'::regclass, 'public.word_comparisons'::regclass)""")
    audit = ro._json_query(db, """
        SELECT coalesce(json_agg(column_name), '[]') FROM information_schema.columns
        WHERE table_schema = 'public' AND table_name = 'content_audit_log'""")
    return {"user_triggers": int(triggers or 0), "audit_columns": sorted(audit or [])}


# ------------------------------------------------------------------ the write transaction
def _ids_state(rows) -> tuple:
    ids = sorted(str(r["id"]) for r in rows)
    return len(ids), hashlib.md5(",".join(ids).encode()).hexdigest() if ids else ""


def _literal(value, tag: str) -> str:
    text = json.dumps(value, ensure_ascii=True, separators=(",", ":"), sort_keys=True)
    if tag in text:
        raise Stop("internal_quote_collision")
    return f"{tag}{text}{tag}"


def _text(value: str, tag: str) -> str:
    """A plain text value, dollar-quoted (not JSON-encoded)."""
    if not re.fullmatch(r"[A-Za-z0-9 :._/-]{1,200}", value) or tag in value:
        raise Stop("internal_bad_text_value")
    return f"{tag}{value}{tag}"


def insert_rows(plans: dict) -> dict:
    """The records to insert, per kind, with only the columns written (from the repository)."""
    by_id = {k: {r["id"]: r for _, r in library_records(k)} for k in lp.TABLE}
    batch_of = {k: {r["id"]: b for b, r in library_records(k)} for k in lp.TABLE}
    out = {}
    for kind, p in plans.items():
        rows = []
        for item in p["items"]:
            if item["action"] == "insert":
                r = by_id[kind][item["id"]]
                rows.append({**{c: r.get(c) for c in WRITE_COLUMNS[kind]}, "_batch": batch_of[kind][item["id"]]})
        out[kind] = rows
    return out


def write_sql(rows: dict, stored: dict, actor: str) -> str:
    """One script for psql -1. Inserts only; every check raises a fixed marker (rollback)."""
    tag = f"$v{secrets.token_hex(8)}$"
    do = f"$do{secrets.token_hex(8)}$"
    parts = [
        "SET TRANSACTION READ WRITE;",
        "LOCK TABLE public.scenarios, public.word_comparisons IN SHARE ROW EXCLUSIVE MODE;",
        f"DO {do}",
        "DECLARE n bigint; h text;",
        "BEGIN",
    ]
    for kind, table in lp.TABLE.items():
        count, digest = _ids_state(stored[kind])
        parts += [
            f"  SELECT count(*), coalesce(md5(string_agg(id, ',' ORDER BY id COLLATE \"C\")), '') INTO n, h FROM public.{table};",
            f"  IF n <> {count} OR h <> '{digest}' THEN RAISE EXCEPTION 'VOCABIST_IMPORT_STATE_CHANGED'; END IF;",
        ]
    for kind, table in lp.TABLE.items():
        if not rows[kind]:
            continue
        cols = WRITE_COLUMNS[kind]
        types = lp.REQUIRED_COLUMNS[table]
        spec = ", ".join(f"{c} {types[c]}" for c in cols) + ", _batch text"
        data = _literal(rows[kind], tag)
        parts += [
            f"  INSERT INTO public.{table} ({', '.join(cols)}, status, provenance)",
            f"    SELECT {', '.join('r.' + c for c in cols)}, '{STATUS}', '{PROVENANCE}'",
            f"    FROM jsonb_to_recordset({data}::jsonb) AS r({spec})",
            "    ON CONFLICT (id) DO NOTHING;",
            "  GET DIAGNOSTICS n = ROW_COUNT;",
            f"  IF n <> {len(rows[kind])} THEN RAISE EXCEPTION 'VOCABIST_IMPORT_COUNT_MISMATCH'; END IF;",
            "  INSERT INTO public.content_audit_log (word_id, action, actor, from_status, to_status, details)",
            f"    SELECT '{AUDIT_SUBJECT[kind]}' || r.id, 'import', {_text(actor, tag)}, NULL, '{STATUS}',",
            f"           jsonb_build_object('provenance', '{PROVENANCE}', 'status', '{STATUS}', 'batch', r._batch,",
            f"                              'version', {_text(LIBRARY_VERSION, tag)}, 'source', 'prod-content-write')",
            f"    FROM jsonb_to_recordset({_literal([{'id': x['id'], '_batch': x['_batch']} for x in rows[kind]], tag)}::jsonb)",
            "         AS r(id text, _batch text);",
            f"  SELECT count(*) INTO n FROM public.{table} t",
            f"    WHERE t.id IN (SELECT x FROM jsonb_array_elements_text({_literal([x['id'] for x in rows[kind]], tag)}::jsonb) AS x)",
            f"      AND t.status = '{STATUS}' AND t.provenance = '{PROVENANCE}' AND t.reviewed_by IS NULL;",
            f"  IF n <> {len(rows[kind])} THEN RAISE EXCEPTION 'VOCABIST_IMPORT_VERIFY_FAILED'; END IF;",
        ]
    parts += ["END", f"{do};"]
    return "\n".join(parts) + "\n"


def primary_error(stderr: str) -> str:
    """The first ERROR / FATAL / psql error line only. CONTEXT, QUERY and DETAIL lines quote the
    statement and its data (lesson text), which must not steer the category."""
    for line in (stderr or "").splitlines():
        if re.search(r"\b(ERROR|FATAL|PANIC):|psql: error:|^psql:", line):
            return line
    return ""


def write_category(stderr: str) -> str:
    line = primary_error(stderr)
    for marker, cat in MARKERS.items():
        if marker in line:
            return cat
    cat = ro.error_category(line)
    if cat in ("connection_failed", "tls_verification_failed"):
        return f"{cat}_outcome_checked_by_verification"
    return f"{cat}_rolled_back"


# ------------------------------------------------------------------ run
def _summary(plans: dict) -> dict:
    return {k: {"classification": p["counts"], "stored_rows": p["existing_rows"],
                "stored_by_status": p["existing_by_status"]} for k, p in plans.items()}


def run(db_factory, a, actor: str) -> dict:
    if a.confirm != CONFIRM:
        raise Stop("confirm_phrase_missing")
    if not a.backup_verified:
        raise Stop("backup_not_confirmed")
    if not re.fullmatch(r"[0-9a-fA-F]{64}", a.expect_project_sha256 or ""):
        raise Stop("expected_project_fingerprint_missing")
    expected = {"scenarios": a.expect_scenarios, "comparisons": a.expect_comparisons}
    report: dict = {"library_version": LIBRARY_VERSION, "expected_inserts": expected}

    db = db_factory()
    try:
        report["project_fingerprint_prefix"] = check_identity(db, a.expect_project_sha256)
        live = ro.read_live(db)                                   # probe first, then read-only reads
        pre = write_prerequisites(db)
    finally:
        db.close()
    summary = ro.public_summary(live, ro.build_plans(live), "live database")
    if summary["problems"]:
        raise Stop("schema_problems")
    if pre["user_triggers"]:
        raise Stop("user_triggers_on_target_tables")
    if not AUDIT_COLUMNS <= set(pre["audit_columns"]):
        raise Stop("audit_table_differs")
    plans = ro.build_plans(live)
    report["before"] = _summary(plans)
    counts = {k: p["counts"] for k, p in plans.items()}
    if any(c["blocked"] for c in counts.values()):
        raise Stop("blocked_records")
    if all(c["skip_identical"] == plans[k]["records"] for k, c in counts.items()):
        report["result"] = "already_imported_nothing_written"
        return report
    if any(counts[k]["insert"] != expected[k] for k in counts):
        raise Stop("plan_differs_from_expected_counts")

    rows = insert_rows(plans)
    sql = write_sql(rows, {k: live["rows"][k] for k in lp.TABLE}, actor)
    db = db_factory()
    try:
        check_identity(db, a.expect_project_sha256)               # same project for the write connection
        rc, _, err = db.psql(["-1"], write=True, stdin=sql)
    finally:
        db.close()
    report["write"] = "committed" if rc == 0 else write_category(err)

    # verification, new read-only session (also after a lost connection: did it commit or not?)
    db = db_factory()
    try:
        after = ro.read_live(db)
    finally:
        db.close()
    plans_after = ro.build_plans(after)
    report["after"] = _summary(plans_after)
    planned = {k: {r["id"] for r in rows[k]} for k in rows}
    stored_after = {k: {r["id"]: r for r in after["rows"][k]} for k in lp.TABLE}
    landed = {k: sum(1 for i in planned[k] if i in stored_after[k]) for k in planned}
    clean = all(stored_after[k][i].get("status") == STATUS and stored_after[k][i].get("provenance") == PROVENANCE
                and not stored_after[k][i].get("reviewed") for k in planned for i in planned[k] if i in stored_after[k])
    report["verification"] = {"planned": {k: len(v) for k, v in planned.items()}, "stored_after": landed,
                              "all_pending_review_ai_generated_unreviewed": clean,
                              "previously_stored_rows_unchanged": _unchanged(live, after)}
    if rc != 0:
        if any(landed.values()):
            raise Stop("write_reported_failure_but_rows_exist")
        raise Stop(report["write"])
    if landed != {k: len(v) for k, v in planned.items()} or not clean or not report["verification"]["previously_stored_rows_unchanged"]:
        raise Stop("post_import_verification_failed")
    report["result"] = "imported"
    return report


def _unchanged(before: dict, after: dict) -> bool:
    for k in lp.TABLE:
        now = {r["id"]: lp.content_hash(k, r) + str(r.get("status")) for r in after["rows"][k]}
        for r in before["rows"][k]:
            if now.get(r["id"]) != lp.content_hash(k, r) + str(r.get("status")):
                return False
    return True


def markdown(report: dict) -> str:
    lines = [f"### Library import ({report.get('library_version')})", ""]
    if "stopped" in report:
        return "\n".join(lines + [f"**STOP: {report['stopped']}** (any write transaction was rolled back)"]) + "\n"
    lines.append(f"- Result: `{report.get('result')}`; write: `{report.get('write', 'not attempted')}`")
    lines.append(f"- Project fingerprint matches (prefix `{report.get('project_fingerprint_prefix')}`); "
                 "TLS verify-full; read-only checks passed before writing")
    for phase in ("before", "after"):
        for k, v in (report.get(phase) or {}).items():
            lines.append(f"- {phase} {k}: stored {v['stored_rows']} {v['stored_by_status'] or ''}; plan {v['classification']}")
    if "verification" in report:
        lines.append(f"- Verification: `{report['verification']}`")
    return "\n".join(lines) + "\n"


def main(argv=None, db_factory=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("stage", choices=["import"])
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--confirm", default="")
    ap.add_argument("--expect-project-sha256", default="")
    ap.add_argument("--expect-scenarios", type=int, required=True)
    ap.add_argument("--expect-comparisons", type=int, required=True)
    ap.add_argument("--backup-verified", action="store_true")
    ap.add_argument("--actor", default="workflow:prod-content-write")
    ap.add_argument("--allow-local", action="store_true", help="CI rehearsal only: accept a localhost database")
    a = ap.parse_args(argv)
    a.out.mkdir(parents=True, exist_ok=True)
    import prod_migrate
    if db_factory is None:
        import os
        url = os.environ.get("VOCABIST_PROD_DB_URL", "")            # Db pops it; three connections need it

        def db_factory():
            os.environ["VOCABIST_PROD_DB_URL"] = url
            try:
                return prod_migrate.Db(a.allow_local)
            finally:
                os.environ.pop("VOCABIST_PROD_DB_URL", None)
        os.environ.pop("VOCABIST_PROD_DB_URL", None)
    try:
        report = run(db_factory, a, a.actor[:200])
    except Stop as e:
        report = {"library_version": LIBRARY_VERSION, "stopped": e.category}
    except ro.DryRunStop as e:
        report = {"library_version": LIBRARY_VERSION, "stopped": e.category}
    except prod_migrate.Stop as e:                                  # fixed configuration texts from Db
        report = {"library_version": LIBRARY_VERSION, "stopped": f"configuration: {e}"}
    except Exception as e:  # noqa: BLE001  type only: a message could echo values
        report = {"library_version": LIBRARY_VERSION, "stopped": f"unexpected {type(e).__name__}"}
    (a.out / "summary.json").write_text(json.dumps(report, indent=2))
    md = markdown(report)
    (a.out / "summary.md").write_text(md)
    print(md)
    return 0 if report.get("result") in ("imported", "already_imported_nothing_written") else 1


if __name__ == "__main__":
    sys.exit(main())
