"""Track B content import: words collections, listening exercises, Listen and Repeat drills.

    python tools/content_v2_import.py dryrun --kind words|listening|drills --out DIR [--repo-only]
    python tools/content_v2_import.py correct --kind drills|listening --out DIR --expect-project-sha256 HEX [--apply \
        --confirm correct-KIND-drafts --backup-verified --expect-counts N]   # plan read-only; --apply writes
    python tools/content_v2_import.py audit --kind KIND --out DIR --expect-project-sha256 HEX   # read-only, after an import
    python tools/content_v2_import.py import --kind KIND --out DIR --confirm insert-KIND-drafts \\
        --expect-project-sha256 HEX --expect-counts COUNTS --backup-verified

Same safety design as the reviewed library tools (tools/library_import.py, tools/library_write.py),
and it reuses their read-only machinery (write probe, per-query read-only proof, error categories):

  1. connection: tools/prod_migrate.Db only (TLS verify-full to the pinned Supabase roots, password in a
     0600 file, masked); the project ref of the connection must hash to the expected fingerprint
     before anything is read;
  2. read-only phase: the write probe must be refused; every query proves it ran read-only; schema
     (columns and types, the 030 objects, the status function, the audit table), row-level security
     visibility, user triggers (words: only the reviewed updated_at trigger), stored rows;
  3. plan (content_v2_plan.plan): insert only genuinely new records; never update; a record already
     stored (same id or same identity key) is skipped, never overwritten;
  4. import only: the plan must equal the expected counts per collection, with nothing invalid, then
     ONE transaction: SET TRANSACTION READ WRITE; LOCK the table (SHARE ROW EXCLUSIVE); re-check the
     stored state is exactly what was read; INSERT ... ON CONFLICT DO NOTHING with fixed status
     REVIEW and provenance AI_GENERATED; inserted count must equal the plan; one audit row per
     record; every new row REVIEW, AI_GENERATED, unreviewed. Any mismatch raises and rolls back;
  5. verification in a new read-only session: every planned record stored as written, rows stored
     before the run unchanged.

Public output: counts and fixed categories only (no ids, headwords, text, SQL, database messages or
connection details). --repo-only reads no database and also writes the per-record plan.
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

import content_v2_plan as P  # noqa: E402
import library_import as ro  # noqa: E402  the reviewed read-only machinery
from content_pipeline import dataset  # noqa: E402
from content_pipeline import normalize as nz  # noqa: E402
from content_pipeline.taxonomy import DATASET_VERSION  # noqa: E402

AUDIT_COLUMNS = {"word_id", "action", "actor", "from_status", "to_status", "reason", "details", "created_at"}
ALLOWED_TRIGGERS = {"words": {("trg_words_updated_at", "set_updated_at")}, "listening": set(), "drills": set()}
MARKERS = {
    "VOCABIST_V2_STATE_CHANGED": "state_changed_rolled_back",
    "VOCABIST_V2_COUNT_MISMATCH": "count_mismatch_rolled_back",
    "VOCABIST_V2_VERIFY_FAILED": "verification_failed_rolled_back",
}
SOURCE = "prod-content-v2-write"


class Stop(Exception):
    def __init__(self, category: str):
        super().__init__(category)
        self.category = category


def confirm_phrase(kind: str) -> str:
    return f"insert-{kind}-drafts"


# ------------------------------------------------------------------ identity
def project_ref(db) -> str:
    user = db.env.get("PGUSER", "")
    return user.split(".", 1)[1] if "." in user else user


def check_identity(db, expected: str) -> str:
    if not re.fullmatch(r"[0-9a-fA-F]{64}", expected or ""):
        raise Stop("expected_project_fingerprint_missing")
    got = hashlib.sha256(project_ref(db).encode()).hexdigest()
    if not hmac.compare_digest(got, expected.lower()):
        raise Stop("project_mismatch")
    return got[:8]


# ------------------------------------------------------------------ read-only phase
def _arr(names) -> str:
    for n in names:
        if not re.fullmatch(r"[a-z_]{1,63}", n):
            raise Stop("internal_bad_name")
    return "ARRAY[" + ", ".join(f"'{n}'" for n in names) + "]::text[]"


def _ids_literal(ids) -> str:
    ids = sorted(set(ids))
    for i in ids:
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,99}", i):
            raise Stop("internal_bad_id")
    return "ARRAY[" + ", ".join(f"'{i}'" for i in ids) + "]::text[]" if ids else "ARRAY[]::text[]"


def read_live(db, kind: str, candidate_ids) -> dict:
    refused = ro.write_probe(db)
    q = ro._json_query
    table = P.TABLE[kind]
    exists = q(db, f"SELECT to_regclass('public.{table}') IS NOT NULL")
    out = {"read_only": q(db, "SELECT current_setting('default_transaction_read_only')"), "write_refused": refused,
           "table_exists": bool(exists)}
    out["audit_columns"] = sorted(q(db, """SELECT coalesce(json_agg(column_name), '[]') FROM information_schema.columns
        WHERE table_schema = 'public' AND table_name = 'content_audit_log'""") or [])
    out["function"] = bool(q(db, f"""SELECT count(*) > 0 FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
        WHERE n.nspname = 'public' AND p.proname = '{P.STATUS_FUNCTION[kind]}'"""))
    if not exists:
        return out
    out["columns"] = q(db, f"""SELECT coalesce(json_object_agg(column_name, data_type), '{{}}') FROM information_schema.columns
        WHERE table_schema = 'public' AND table_name = '{table}'""") or {}
    out["checks"] = q(db, f"""SELECT coalesce(json_object_agg(conname, pg_get_constraintdef(oid)), '{{}}') FROM pg_constraint
        WHERE contype = 'c' AND conrelid = 'public.{table}'::regclass""") or {}
    out["visibility"] = q(db, f"""SELECT json_build_object('sees_all', (NOT c.relrowsecurity)
             OR (NOT c.relforcerowsecurity AND pg_get_userbyid(c.relowner) = current_user) OR r.rolbypassrls OR r.rolsuper)
        FROM pg_class c, pg_roles r WHERE c.oid = 'public.{table}'::regclass AND r.rolname = current_user""") or {}
    out["triggers"] = [tuple(t) for t in q(db, f"""SELECT coalesce(json_agg(json_build_array(t.tgname, p.proname)), '[]')
        FROM pg_trigger t JOIN pg_proc p ON p.oid = t.tgfoid
        WHERE NOT t.tgisinternal AND t.tgrelid = 'public.{table}'::regclass""") or []]
    if kind == "words":
        out["topics"] = q(db, "SELECT coalesce(json_agg(slug), '[]') FROM public.topics") or []
    if P.schema_problems_for(kind, out):                # do not read rows from a table that is not as reviewed
        return out
    cols = P.COLUMNS[kind]
    fields = ", ".join(f"'{c}', {c}" for c in cols)
    if kind == "words":
        # the identity of every stored word, and the written columns of the rows this run might touch
        out["rows"] = q(db, f"""SELECT coalesce(json_agg(CASE WHEN id = ANY ({_ids_literal(candidate_ids)})
                   OR content_collection IS NOT NULL
              THEN json_build_object({fields}, 'status', status, 'provenance', provenance, 'reviewed', reviewed_by IS NOT NULL)
              ELSE json_build_object('id', id, 'canonical_key', canonical_key, 'headword', headword) END ORDER BY id), '[]')
            FROM public.words""") or []
    else:
        out["rows"] = q(db, f"""SELECT coalesce(json_agg(json_build_object({fields}, 'status', status, 'provenance', provenance,
              'reviewed', reviewed_by IS NOT NULL) ORDER BY id), '[]') FROM public.{table}""") or []
    out["state"] = state_digest(db, kind)
    return out


def state_sql(kind: str) -> str:
    """count and md5 over every stored row (all columns): the write re-checks it under the lock, and
    the verification compares the rows that existed before."""
    table = P.TABLE[kind]
    return (f"SELECT json_build_object('n', count(*), 'h', coalesce(md5(string_agg(t.id || ':' || md5(to_jsonb(t)::text), ',' "
            f"ORDER BY t.id COLLATE \"C\")), '')) FROM public.{table} t")


def state_digest(db, kind: str) -> dict:
    return ro._json_query(db, state_sql(kind))


def before_rows_digest_sql(kind: str, ids) -> str:
    table = P.TABLE[kind]
    return (f"SELECT coalesce(md5(string_agg(t.id || ':' || md5(to_jsonb(t)::text), ',' ORDER BY t.id COLLATE \"C\")), '') "
            f"FROM public.{table} t WHERE NOT (t.id = ANY ({_ids_literal(ids)}))")


# ------------------------------------------------------------------ the write
def _literal(value, tag: str) -> str:
    text = json.dumps(value, ensure_ascii=True, separators=(",", ":"), sort_keys=True, default=str)
    if tag in text:
        raise Stop("internal_quote_collision")
    return f"{tag}{text}{tag}"


def write_sql(kind: str, plan: dict, state: dict, actor: str) -> str:
    table = P.TABLE[kind]
    tag = f"$v{secrets.token_hex(8)}$"
    do = f"$do{secrets.token_hex(8)}$"
    rows = [i["row"] for i in plan["items"] if i["action"] == "insert"]
    batches = [{"id": i["id"], "batch": i["batch"], "category": i["category"]} for i in plan["items"] if i["action"] == "insert"]
    if not re.fullmatch(r"[A-Za-z0-9 :._/-]{1,200}", actor) or tag in actor:
        raise Stop("internal_bad_actor")
    cols = list(P.COLUMNS[kind])
    subject = P.SUBJECT[kind]
    parts = [
        "SET TRANSACTION READ WRITE;",
        f"LOCK TABLE public.{table} IN SHARE ROW EXCLUSIVE MODE;",
        f"DO {do}",
        "DECLARE n bigint; s json;",
        "BEGIN",
        f"  {state_sql(kind)} INTO s;",
        f"  IF (s->>'n')::bigint <> {int(state['n'])} OR s->>'h' <> '{state['h']}' THEN "
        "RAISE EXCEPTION 'VOCABIST_V2_STATE_CHANGED'; END IF;",
        f"  INSERT INTO public.{table} ({', '.join(cols)}, status, provenance)",
        f"    SELECT {', '.join('r.' + c for c in cols)}, '{P.IMPORT_STATUS}', '{P.IMPORT_PROVENANCE}'",
        f"    FROM jsonb_populate_recordset(NULL::public.{table}, {_literal(rows, tag)}::jsonb) AS r",
        "    ON CONFLICT DO NOTHING;",
        "  GET DIAGNOSTICS n = ROW_COUNT;",
        f"  IF n <> {len(rows)} THEN RAISE EXCEPTION 'VOCABIST_V2_COUNT_MISMATCH'; END IF;",
        "  INSERT INTO public.content_audit_log (word_id, action, actor, from_status, to_status, details)",
        f"    SELECT '{subject}' || b.id, 'import', {tag}{actor}{tag}, NULL, '{P.IMPORT_STATUS}',",
        f"           jsonb_build_object('provenance', '{P.IMPORT_PROVENANCE}', 'status', '{P.IMPORT_STATUS}', 'batch', b.batch,",
        f"                              'collection', b.category, 'version', {tag}{DATASET_VERSION}{tag}, 'source', '{SOURCE}')",
        f"    FROM jsonb_to_recordset({_literal(batches, tag)}::jsonb) AS b(id text, batch text, category text);",
        f"  SELECT count(*) INTO n FROM public.{table} t",
        f"    WHERE t.id = ANY ({_ids_literal([r['id'] for r in rows])})",
        f"      AND t.status = '{P.IMPORT_STATUS}' AND t.provenance = '{P.IMPORT_PROVENANCE}' AND t.reviewed_by IS NULL;",
        f"  IF n <> {len(rows)} THEN RAISE EXCEPTION 'VOCABIST_V2_VERIFY_FAILED'; END IF;",
        "END",
        f"{do};",
    ]
    return "\n".join(parts) + "\n"


def write_category(stderr: str) -> str:
    line = ""
    for l in (stderr or "").splitlines():
        if re.search(r"\b(ERROR|FATAL|PANIC):|psql: error:|^psql:", l):
            line = l
            break
    for marker, cat in MARKERS.items():
        if marker in line:
            return cat
    cat = ro.error_category(line)
    if cat in ("connection_failed", "tls_verification_failed"):
        return f"{cat}_outcome_checked_by_verification"
    return f"{cat}_rolled_back"


# ------------------------------------------------------------------ run
def build_plan(kind: str, live: dict) -> dict:
    known = {nz.headword_key(w.get("headword")) for w in dataset.existing("word", include_v2=False)} if kind == "words" else None
    topics = set(live.get("topics") or []) if kind == "words" and "topics" in live else None
    return P.plan(kind, P.source_entries(kind, dataset.load), live.get("rows") or [], topics=topics, known_headwords=known)


def public_summary(kind: str, plan: dict, live: dict | None, source: str) -> dict:
    out = {"kind": kind, "table": P.TABLE[kind], "source": source, "dataset_version": DATASET_VERSION,
           "dataset_manifest_sha256": _manifest_sha(), "records": plan["records"], "classification": plan["counts"],
           "by_category": plan["by_category"], "missing_required_fields": plan["missing_fields"],
           "invalid_by_reason": _count(r.split(":")[0] for i in plan["items"] if i["action"] == "invalid" for r in i["reason"][:1]),
           "skip_existing_by_reason": skip_reasons(plan),
           "classified_exactly_once": len(plan["items"]) == plan["records"]}
    if live is not None:
        out["safety"] = {"write_probe_refused": bool(live.get("write_refused")),
                         "default_transaction_read_only": live.get("read_only"), "every_query_read_only": True,
                         "rls_all_rows_visible": bool((live.get("visibility") or {}).get("sees_all"))}
        out["schema_problems"] = P.schema_problems_for(kind, live)
        out["stored_rows"] = len(live.get("rows") or [])
    return out


def skip_reasons(plan: dict) -> dict:
    """skip_existing split by why: the same id already holds other content, or the same headword/identity is
    stored under another id. Both are left untouched; the import never overwrites."""
    out = {"same_id_content_differs": 0, "same_identity_other_id": 0}
    for i in plan["items"]:
        if i["action"] == "skip_existing":
            same_id = (i.get("reason") or [""])[0] == "same id"
            out["same_id_content_differs" if same_id else "same_identity_other_id"] += 1
    return out


def _count(xs):
    out = {}
    for x in xs:
        out[x] = out.get(x, 0) + 1
    return dict(sorted(out.items()))


def _manifest_sha() -> str | None:
    p = dataset.MANIFEST
    return hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else None


def markdown(s: dict) -> str:
    lines = [f"### Content import ({s.get('kind')}, {s.get('dataset_version', '')})", ""]
    if "stopped" in s:
        return "\n".join(lines + [f"**STOP: {s['stopped']}** (any write transaction was rolled back)"]) + "\n"
    if s.get("result"):
        lines.append(f"- Result: `{s['result']}`; write: `{s.get('write', 'not attempted')}`")
    if s.get("project_fingerprint_prefix"):
        lines.append(f"- Project fingerprint matches (prefix `{s['project_fingerprint_prefix']}`); TLS verify-full")
    if "safety" in s:
        lines.append(f"- Safety: `{s['safety']}`")
        lines.append(f"- Schema problems: {s['schema_problems'] or 'none'}; stored rows read: {s['stored_rows']}")
    lines.append(f"- Source: {s['source']}; records {s['records']}; dataset manifest sha256 `{(s['dataset_manifest_sha256'] or '')[:16]}`")
    lines.append(f"- Classification: `{s['classification']}`")
    for c, v in s["by_category"].items():
        lines.append(f"  - {c}: `{v}`")
    if s.get("skip_existing_by_reason"):
        r = s["skip_existing_by_reason"]
        lines.append(f"- Skipped, already stored with different content: same id {r.get('same_id_content_differs', 0)}, "
                     f"same headword under another id {r.get('same_identity_other_id', 0)} (never overwritten)")
    lines.append(f"- Invalid by reason: {s['invalid_by_reason'] or 'none'}; missing required fields: {s['missing_required_fields'] or 'none'}")
    if "verification" in s:
        lines.append(f"- Verification: `{s['verification']}`")
    return "\n".join(lines) + "\n"


def run_dryrun(db_factory, a) -> dict:
    # a live dry run reads production: it proves the target project first, like the import, and
    # refuses before connecting when the full 64-hex project hash is missing
    if not re.fullmatch(r"[0-9a-fA-F]{64}", a.expect_project_sha256 or ""):
        raise Stop("expected_project_fingerprint_missing")
    db = db_factory()
    try:
        check_identity(db, a.expect_project_sha256)
        cand = _candidate_ids(a.kind)
        live = read_live(db, a.kind, cand)
    finally:
        db.close()
    plan = build_plan(a.kind, live)
    s = public_summary(a.kind, plan, live, "live database")
    s["result"] = "dry_run_ok" if not s["schema_problems"] else "schema_problems"
    return s


def _candidate_ids(kind: str):
    """ids this dataset would write (computed without a database)."""
    plan = P.plan(kind, P.source_entries(kind, dataset.load), [], known_headwords=None)
    return [i["id"] for i in plan["items"] if i["id"] and re.fullmatch(r"[a-z0-9][a-z0-9-]{0,99}", i["id"])]


def run_import(db_factory, a, actor: str) -> dict:
    if a.confirm != confirm_phrase(a.kind):
        raise Stop("confirm_phrase_missing")
    if not a.backup_verified:
        raise Stop("backup_not_confirmed")
    if not re.fullmatch(r"[0-9a-fA-F]{64}", a.expect_project_sha256 or ""):
        raise Stop("expected_project_fingerprint_missing")
    try:
        expected = P.expected_counts(a.kind, a.expect_counts)
    except ValueError:
        raise Stop("expected_counts_invalid")
    report: dict = {"kind": a.kind, "dataset_version": DATASET_VERSION}
    cand = _candidate_ids(a.kind)
    db = db_factory()
    try:
        report["project_fingerprint_prefix"] = check_identity(db, a.expect_project_sha256)
        live = read_live(db, a.kind, cand)
    finally:
        db.close()
    problems = P.schema_problems_for(a.kind, live)
    if problems:
        raise Stop("schema_problems")
    if not (live.get("visibility") or {}).get("sees_all"):
        raise Stop("rls_hides_rows")
    if not AUDIT_COLUMNS <= set(live["audit_columns"]):
        raise Stop("audit_table_differs")
    if set(live.get("triggers") or []) - ALLOWED_TRIGGERS[a.kind]:
        raise Stop("user_triggers_on_target_table")
    plan = build_plan(a.kind, live)
    report.update(public_summary(a.kind, plan, live, "live database"))
    if plan["counts"]["invalid"]:
        raise Stop("invalid_records")
    got = {c: v["insert"] for c, v in plan["by_category"].items()}
    if plan["counts"]["insert"] == 0 and plan["counts"]["skip_identical"] > 0:
        # a re-run after success: every new record is stored exactly as written (the dataset's own
        # repeats show as skip_existing: same id as a stored record, different text, never written)
        report["result"] = "already_imported_nothing_written"
        return report
    if got != expected:
        raise Stop("plan_differs_from_expected_counts")
    inserted_ids = [i["id"] for i in plan["items"] if i["action"] == "insert"]
    before_digest = None
    db = db_factory()
    try:
        check_identity(db, a.expect_project_sha256)
        before_digest = ro._json_query(db, before_rows_digest_sql(a.kind, inserted_ids))
        rc, _, err = db.psql(["-1"], write=True, stdin=write_sql(a.kind, plan, live["state"], actor))
    finally:
        db.close()
    report["write"] = "committed" if rc == 0 else write_category(err)
    db = db_factory()
    try:
        after = read_live(db, a.kind, cand)
        after_digest = ro._json_query(db, before_rows_digest_sql(a.kind, inserted_ids))
    finally:
        db.close()
    plan_after = build_plan(a.kind, after)
    stored_after = {str(r["id"]): r for r in after.get("rows") or []}
    landed = sum(1 for i in inserted_ids if i in stored_after)
    identical = {i["id"] for i in plan_after["items"] if i["action"] == "skip_identical"}
    clean = all(stored_after[i].get("status") == P.IMPORT_STATUS and stored_after[i].get("provenance") == P.IMPORT_PROVENANCE
                and not stored_after[i].get("reviewed") for i in inserted_ids if i in stored_after)
    report["verification"] = {"planned": len(inserted_ids), "stored_after": landed,
                              "stored_as_written": len(set(inserted_ids) & identical),
                              "all_pending_review_ai_generated_unreviewed": clean,
                              "previously_stored_rows_unchanged": before_digest == after_digest}
    if rc != 0:
        if landed:
            raise Stop("write_reported_failure_but_rows_exist")
        raise Stop(report["write"])
    v = report["verification"]
    if landed != len(inserted_ids) or v["stored_as_written"] != len(inserted_ids) or not clean \
            or not v["previously_stored_rows_unchanged"]:
        raise Stop("post_import_verification_failed")
    report["result"] = "imported"
    return report


# ------------------------------------------------------------------ editorial corrections of REVIEW drafts
CORRECTIONS_FILE = HERE.parent / "content_library" / "v2" / "corrections" / "track-b-2026-12-15.json"
# the only fields a correction may change; never status, provenance, reviewer, id or identity text
CORRECTABLE = {"drills": {"stress", "tip", "pattern", "sound"}, "listening": {"questions"}}
QUESTION_KEYS = {"type", "options"}
CORRECT_SOURCE = "prod-content-v2-correct"


def load_corrections(kind: str, path: Path = CORRECTIONS_FILE) -> tuple:
    """(corrections of this kind, sha256 of the file). Refuses anything outside the whitelist."""
    raw = path.read_bytes()
    doc = json.loads(raw)
    out = []
    for c in doc.get("corrections") or []:
        if c.get("kind") != kind:
            continue
        if kind not in CORRECTABLE or c.get("field") not in CORRECTABLE[kind]:
            raise Stop("correction_field_not_allowed")
        if kind == "listening" and (c.get("key") not in QUESTION_KEYS or not isinstance(c.get("index"), int)):
            raise Stop("correction_field_not_allowed")
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]{2,79}", str(c.get("id") or "")) or c.get("from") == c.get("to"):
            raise Stop("correction_malformed")
        if not isinstance(c.get("reason"), str) or len(c["reason"]) < 10:
            raise Stop("correction_needs_reason")
        out.append(c)
    return out, hashlib.sha256(raw).hexdigest()


def current_value(row: dict, c: dict):
    if "index" in c:
        qs = row.get(c["field"]) or []
        return qs[c["index"]].get(c["key"]) if 0 <= c["index"] < len(qs) and isinstance(qs[c["index"]], dict) else None
    return row.get(c["field"])


def plan_corrections(kind: str, corrections, stored: dict) -> dict:
    """apply: REVIEW row whose current value is exactly `from`; already: the value is `to`; else conflict or not REVIEW."""
    items = []
    for c in corrections:
        r = stored.get(c["id"])
        if r is None:
            act = "missing"
        elif r.get("status") != P.IMPORT_STATUS or r.get("reviewed"):
            act = "not_review"
        else:
            v = current_value(r, c)
            act = "apply" if v == c["from"] else "already" if v == c["to"] else "conflict"
        items.append({**c, "action": act})
    return {"items": items, "counts": _count(i["action"] for i in items)}


def correct_sql(kind: str, items, actor: str, sha: str) -> str:
    table = P.TABLE[kind]
    subject = P.SUBJECT[kind]
    do = f"$do{secrets.token_hex(8)}$"
    if not re.fullmatch(r"[A-Za-z0-9 :._/-]{1,200}", actor):
        raise Stop("internal_bad_actor")
    parts = ["SET TRANSACTION READ WRITE;", f"LOCK TABLE public.{table} IN SHARE ROW EXCLUSIVE MODE;", f"DO {do}",
             "DECLARE n bigint;", "BEGIN"]
    for c in items:
        tag = f"$c{secrets.token_hex(8)}$"
        frm, to = _literal(c["from"], tag), _literal(c["to"], tag)
        rid = _ids_literal([c["id"]])
        if "index" in c:
            path = "'{" + str(int(c["index"])) + "," + c["key"] + "}'"
            cond = f"questions->{int(c['index'])}->'{c['key']}' = {frm}::jsonb"
            setv = f"questions = jsonb_set(questions, {path}, {to}::jsonb, false)"
        else:
            col = c["field"]
            cond = f"to_jsonb({col}) = {frm}::jsonb"
            setv = f"{col} = {to}::jsonb #>> '{{}}'"
        details = _literal({"field": c["field"], **({"index": c["index"], "key": c["key"]} if "index" in c else {}),
                            "from": c["from"], "to": c["to"], "reason": c["reason"], "corrections_sha256": sha,
                            "source": CORRECT_SOURCE}, tag)
        parts += [f"  UPDATE public.{table} SET {setv}, updated_at = now()",
                  f"    WHERE id = ({rid})[1] AND status = 'REVIEW' AND reviewed_by IS NULL AND {cond};",
                  "  GET DIAGNOSTICS n = ROW_COUNT;",
                  "  IF n <> 1 THEN RAISE EXCEPTION 'VOCABIST_V2_STATE_CHANGED'; END IF;",
                  "  INSERT INTO public.content_audit_log (word_id, action, actor, from_status, to_status, reason, details)",
                  f"    VALUES ('{subject}' || ({rid})[1], 'correct', $a$" + actor + "$a$, 'REVIEW', 'REVIEW',",
                  f"            'editorial correction (stays REVIEW)', {details}::jsonb);"]
    parts += ["END", f"{do};"]
    return "\n".join(parts) + "\n"


def _stored_rows(db, kind: str, ids) -> dict:
    cols = ", ".join(f"'{c}', {c}" for c in P.COLUMNS[kind])
    rows = ro._json_query(db, f"""SELECT coalesce(json_agg(json_build_object({cols}, 'status', status,
        'reviewed', reviewed_by IS NOT NULL)), '[]') FROM public.{P.TABLE[kind]} WHERE id = ANY ({_ids_literal(ids)})""") or []
    return {str(r["id"]): r for r in rows}


def run_correct(db_factory, a, actor: str) -> dict:
    """Plan (read-only) or apply (`--apply`: gated like the import) the committed corrections of one kind.
    Each change is one UPDATE that only matches a REVIEW, unreviewed row still holding the expected old value,
    with an audit row ('correct', REVIEW -> REVIEW, old and new value, reason, file hash). Nothing is published."""
    if not re.fullmatch(r"[0-9a-fA-F]{64}", a.expect_project_sha256 or ""):
        raise Stop("expected_project_fingerprint_missing")
    if a.kind not in CORRECTABLE:
        raise Stop("kind_has_no_corrections")
    corrections, sha = load_corrections(a.kind)
    if a.apply:
        if a.confirm != f"correct-{a.kind}-drafts":
            raise Stop("confirm_phrase_missing")
        if not a.backup_verified:
            raise Stop("backup_not_confirmed")
        if not re.fullmatch(r"[0-9]{1,4}", a.expect_counts or ""):
            raise Stop("expected_counts_invalid")
    ids = sorted({c["id"] for c in corrections})
    db = db_factory()
    try:
        fp = check_identity(db, a.expect_project_sha256)
        live = read_live(db, a.kind, [])
        if P.schema_problems_for(a.kind, live):
            raise Stop("schema_problems")
        stored = _stored_rows(db, a.kind, ids)
    finally:
        db.close()
    plan = plan_corrections(a.kind, corrections, stored)
    report = {"kind": a.kind, "corrections_file": CORRECTIONS_FILE.name, "corrections_sha256": sha,
              "project_fingerprint_prefix": fp, "records": len(ids), "corrections": len(corrections),
              "classification": plan["counts"], "write": "not attempted",
              "safety": {"write_probe_refused": bool(live.get("write_refused")), "default_transaction_read_only": live.get("read_only"),
                         "every_query_read_only": True, "rls_all_rows_visible": bool((live.get("visibility") or {}).get("sees_all"))}}
    todo = [i for i in plan["items"] if i["action"] == "apply"]
    bad = sum(v for k, v in plan["counts"].items() if k not in ("apply", "already"))
    if not a.apply:
        report["result"] = "correct_plan_ok" if not bad else "correct_plan_conflicts"
        return report
    if bad:
        raise Stop("corrections_conflict")
    if not todo:
        report["result"] = "already_corrected_nothing_written"
        return report
    if len(todo) != int(a.expect_counts):
        raise Stop("plan_differs_from_expected_counts")
    db = db_factory()
    try:
        check_identity(db, a.expect_project_sha256)
        before = ro._json_query(db, before_rows_digest_sql(a.kind, ids))
        rc, _, err = db.psql(["-1"], write=True, stdin=correct_sql(a.kind, todo, actor, sha))
    finally:
        db.close()
    report["write"] = "committed" if rc == 0 else write_category(err)
    db = db_factory()
    try:
        after = _stored_rows(db, a.kind, ids)
        after_digest = ro._json_query(db, before_rows_digest_sql(a.kind, ids))
    finally:
        db.close()
    final = plan_corrections(a.kind, corrections, after)
    report["verification"] = {"planned": len(todo), "now_corrected": final["counts"].get("already", 0),
                              "still_review_unreviewed": sum(1 for r in after.values() if r.get("status") == "REVIEW" and not r.get("reviewed")),
                              "other_rows_unchanged": before == after_digest}
    if rc != 0:
        raise Stop(report["write"])
    v = report["verification"]
    if v["now_corrected"] != len(corrections) or v["still_review_unreviewed"] != len(ids) or not v["other_rows_unchanged"]:
        raise Stop("post_correction_verification_failed")
    report["result"] = "corrected"
    return report


def correct_markdown(s: dict) -> str:
    lines = [f"### Editorial corrections ({s.get('kind')})", ""]
    if "stopped" in s:
        return "\n".join(lines + [f"**STOP: {s['stopped']}** (any write transaction was rolled back)"]) + "\n"
    lines += [f"- Result: `{s['result']}`; write: `{s['write']}`; project fingerprint prefix `{s['project_fingerprint_prefix']}`; TLS verify-full",
              f"- Safety: `{s['safety']}`",
              f"- File `{s['corrections_file']}` sha256 `{s['corrections_sha256'][:16]}`: {s['corrections']} corrections on {s['records']} records",
              f"- Classification: `{s['classification']}`"]
    if "verification" in s:
        lines.append(f"- Verification: `{s['verification']}`")
    return "\n".join(lines) + "\n"


# ------------------------------------------------------------------ post-import audit (read-only)
JSON_SHAPE = {"words": {"meanings": list, "practice_items": dict, "collocations": list, "regional_notes": list,
                        "dialogue": list},
              "listening": {"speakers": list, "transcript": list, "questions": list},
              "drills": {"examples": list}}


def _keys_literal(keys) -> str:
    """text[] of canonical keys (free text such as "i'd say"), passed as a dollar-quoted JSON array."""
    tag = f"$k{secrets.token_hex(8)}$"
    return f"ARRAY(SELECT jsonb_array_elements_text({_literal(sorted(set(keys)), tag)}::jsonb))::text[]"


def audit_sql(kind: str, ids, skipped_ids) -> str:
    """One read-only JSON query: aggregates over the dataset's rows, their audit history and the table."""
    table, subject = P.TABLE[kind], P.SUBJECT[kind]
    ds = _ids_literal(ids)
    sk = _keys_literal(skipped_ids)
    extra = ""
    if kind == "words":
        extra = f""",
  'topic_missing', (SELECT count(*) FROM t WHERE t.topic IS NOT NULL AND NOT EXISTS (SELECT 1 FROM public.topics p WHERE p.slug = t.topic)),
  'by_collection', (SELECT coalesce(json_object_agg(c, n), '{{}}') FROM (SELECT coalesce(content_collection, 'none') c, count(*) n FROM t GROUP BY 1) x),
  'table_by_collection', (SELECT coalesce(json_object_agg(c, n), '{{}}') FROM (SELECT coalesce(content_collection, 'none') c, count(*) n FROM public.words GROUP BY 1) x),
  'canonical_key_duplicates', (SELECT count(*) FROM (SELECT canonical_key FROM public.words GROUP BY 1 HAVING count(*) > 1) x),
  'learner_progress_on_imported', (SELECT count(*) FROM public.user_word_progress p JOIN t ON t.id = p.word_id),
  'skipped', (SELECT json_build_object('n', count(*),
       'by_status', (SELECT coalesce(json_object_agg(status, n), '{{}}') FROM (SELECT status, count(*) n FROM public.words
            WHERE canonical_key = ANY ({sk}) GROUP BY 1) y),
       'by_provenance', (SELECT coalesce(json_object_agg(provenance, n), '{{}}') FROM (SELECT provenance, count(*) n FROM public.words
            WHERE canonical_key = ANY ({sk}) GROUP BY 1) y),
       'collection_set', count(*) FILTER (WHERE w.content_collection IS NOT NULL),
       'updated_after_first_import', count(*) FILTER (WHERE w.updated_at > (SELECT min(l.created_at) FROM public.content_audit_log l
            WHERE l.action = 'import' AND l.details->>'source' = '{SOURCE}')),
       'import_audit_rows', (SELECT count(*) FROM public.content_audit_log l JOIN public.words w2 ON l.word_id = w2.id
            WHERE w2.canonical_key = ANY ({sk}) AND l.action = 'import' AND l.details->>'source' = '{SOURCE}'))
     FROM public.words w WHERE w.canonical_key = ANY ({sk}))"""
    return f"""WITH ds AS (SELECT unnest({ds}) AS id), t AS (SELECT x.* FROM public.{table} x JOIN ds USING (id)),
  a AS (SELECT l.* FROM public.content_audit_log l JOIN ds ON l.word_id = '{subject}' || ds.id)
SELECT json_build_object(
  'table_rows', (SELECT count(*) FROM public.{table}),
  'dataset_ids', (SELECT count(*) FROM ds),
  'present', (SELECT count(*) FROM t),
  'by_status', (SELECT coalesce(json_object_agg(status, n), '{{}}') FROM (SELECT status, count(*) n FROM t GROUP BY 1) x),
  'by_provenance', (SELECT coalesce(json_object_agg(provenance, n), '{{}}') FROM (SELECT provenance, count(*) n FROM t GROUP BY 1) x),
  'reviewed', (SELECT count(*) FROM t WHERE reviewed_by IS NOT NULL OR reviewed_at IS NOT NULL),
  'table_by_status', (SELECT coalesce(json_object_agg(status, n), '{{}}') FROM (SELECT status, count(*) n FROM public.{table} GROUP BY 1) x),
  'audit_import_rows', (SELECT count(*) FROM a WHERE action = 'import'),
  'ids_with_exactly_one_import_audit', (SELECT count(*) FROM (SELECT word_id FROM a WHERE action = 'import' GROUP BY 1 HAVING count(*) = 1) x),
  'audit_import_rows_as_written', (SELECT count(*) FROM a WHERE action = 'import' AND to_status = 'REVIEW' AND from_status IS NULL
       AND details->>'source' = '{SOURCE}' AND details->>'version' = '{DATASET_VERSION}' AND details->>'status' = 'REVIEW'
       AND details->>'provenance' = 'AI_GENERATED' AND actor LIKE 'workflow:prod-content-v2%'),
  'audit_other_actions', (SELECT coalesce(json_object_agg(action, n), '{{}}') FROM (SELECT action, count(*) n FROM a WHERE action <> 'import' GROUP BY 1) x),
  'import_runs', (SELECT count(DISTINCT actor) FROM a WHERE action = 'import'),
  'updated_after_insert', (SELECT count(*) FROM t WHERE updated_at > created_at + interval '1 second'){extra})"""


def corrected_rows(kind: str, plan_rows: dict) -> dict:
    """The dataset rows with the committed editorial corrections applied (what a corrected row should equal)."""
    import copy
    if kind not in CORRECTABLE:
        return plan_rows
    out = {i: copy.deepcopy(r) for i, r in plan_rows.items()}
    for c in load_corrections(kind)[0]:
        r = out.get(c["id"])
        if r is None:
            continue
        if "index" in c:
            r[c["field"]][c["index"]][c["key"]] = c["to"]
        else:
            r[c["field"]] = c["to"]
    return out


def audit_rows(kind: str, plan_rows: dict, stored: dict) -> dict:
    """Content checks in memory over the stored rows of this dataset (counts only leave this function)."""
    present = [i for i in plan_rows if i in stored]
    fixed = corrected_rows(kind, plan_rows)
    out = {"stored_as_written": sum(1 for i in present if P.written_hash(kind, stored[i]) == P.written_hash(kind, plan_rows[i])),
           "stored_as_written_or_corrected": sum(1 for i in present if P.written_hash(kind, stored[i]) in
                                                 (P.written_hash(kind, plan_rows[i]), P.written_hash(kind, fixed[i]))),
           "required_missing": {}, "json_shape_wrong": {}, "identity_duplicates_in_table": 0, "table_problems": {}}
    for i in present:
        r = stored[i]
        for f in P.REQUIRED_FIELDS[kind]:
            v = r.get(f)
            if v is None or v == "" or v == [] or v == {}:
                out["required_missing"][f] = out["required_missing"].get(f, 0) + 1
        for f, typ in JSON_SHAPE[kind].items():
            if f in r and r[f] is not None and not isinstance(r[f], typ):
                out["json_shape_wrong"][f] = out["json_shape_wrong"].get(f, 0) + 1
        for p in P.table_problems(kind, r):
            k = p.split(":")[0]
            out["table_problems"][k] = out["table_problems"].get(k, 0) + 1
    if kind == "listening":
        bad = 0
        for i in present:
            for q in stored[i].get("questions") or []:
                if not isinstance(q, dict) or not isinstance(q.get("answer"), int) or not (0 <= q["answer"] < len(q.get("options") or [])):
                    bad += 1
        out["answer_index_out_of_range"] = bad
    if kind != "words":
        keys = [P.identity(kind, r) for r in stored.values()]
        out["identity_duplicates_in_table"] = len(keys) - len(set(keys))
    return out


def reconcile_sql(kind: str, ids) -> str:
    """Read-only: which dataset ids carry this import's audit row (and how many), and which stored rows were
    updated after insert. Ids never leave the tool; reconcile() turns them into counts."""
    table, subject = P.TABLE[kind], P.SUBJECT[kind]
    ds = _ids_literal(ids)
    return f"""WITH ds AS (SELECT unnest({ds}) AS id),
  a AS (SELECT ds.id, count(*) AS n FROM public.content_audit_log l JOIN ds ON l.word_id = '{subject}' || ds.id
        WHERE l.action = 'import' AND l.details->>'source' = '{SOURCE}' GROUP BY ds.id)
SELECT json_build_object(
  'import_audited', (SELECT coalesce(json_object_agg(id, n), '{{}}') FROM a),
  'updated_after_insert', (SELECT coalesce(json_agg(x.id), '[]') FROM public.{table} x JOIN ds USING (id)
                           WHERE x.updated_at > x.created_at + interval '1 second'))"""


RECONCILE_KEYS = ("inserted_by_import", "same_id_conflict_content_differs", "same_id_identical_not_audited",
                  "same_headword_other_id", "missing", "invalid_in_dataset")


def reconcile(kind: str, plan_rows: dict, stored: dict, info: dict, other_id_keys: set, invalid: int) -> dict:
    """Every dataset record in exactly one category (counts only):
      inserted_by_import              stored under its id with this import's audit row
      same_id_conflict_content_differs  stored under its id, no import audit row, content differs from the dataset
                                      (an earlier record with the same id, which the import never overwrites)
      same_id_identical_not_audited   stored under its id, no import audit row, content equals the dataset
      same_headword_other_id          (words) not under its id; its headword is stored under another id
      missing                         not stored at all (a failed or not yet run import)
      invalid_in_dataset              rejected by the dataset validators, never written
    plus: updated after insert (split by category), audit anomalies (several import rows for one id; an import
    row whose record is not stored), and whether the categories add up to the dataset."""
    audited = {str(k): int(v) for k, v in (info.get("import_audited") or {}).items()}
    updated = set(str(x) for x in info.get("updated_after_insert") or [])
    fixed = corrected_rows(kind, plan_rows)
    cat: dict = {}
    for i, row in plan_rows.items():
        if i in stored and i in audited:
            cat[i] = "inserted_by_import"
        elif i in stored:
            same = P.written_hash(kind, stored[i]) in (P.written_hash(kind, row), P.written_hash(kind, fixed[i]))
            cat[i] = "same_id_identical_not_audited" if same else "same_id_conflict_content_differs"
        elif kind == "words" and row.get("canonical_key") in other_id_keys:
            cat[i] = "same_headword_other_id"
        else:
            cat[i] = "missing"
    counts = {k: 0 for k in RECONCILE_KEYS}
    for c in cat.values():
        counts[c] += 1
    counts["invalid_in_dataset"] = invalid
    upd = {"inserted_by_import": 0, "pre_existing_same_id": 0}
    for i in updated:
        if cat.get(i) == "inserted_by_import":
            upd["inserted_by_import"] += 1
        elif cat.get(i, "").startswith("same_id"):
            upd["pre_existing_same_id"] += 1
    return {"records": counts,
            "accounted": sum(counts.values()) == len(plan_rows) + invalid,
            "updated_after_insert": upd,
            "audit_anomalies": {"ids_with_several_import_rows": sum(1 for n in audited.values() if n > 1),
                                "import_rows_without_stored_record": sum(1 for i in audited if i not in stored)}}


def run_audit(db_factory, a) -> dict:
    """Read-only check of what an import left in production: counts, status, provenance, review state,
    stored-as-written, required fields, JSON shape, references, audit history and (words) the records the
    import skipped. Writes nothing; prints aggregates only."""
    if not re.fullmatch(r"[0-9a-fA-F]{64}", a.expect_project_sha256 or ""):
        raise Stop("expected_project_fingerprint_missing")
    intended = P.plan(a.kind, P.source_entries(a.kind, dataset.load), [], known_headwords=None)
    plan_rows = {i["id"]: i["row"] for i in intended["items"] if i.get("row") and i["id"]}
    db = db_factory()
    try:
        fp = check_identity(db, a.expect_project_sha256)
        live = read_live(db, a.kind, list(plan_rows))
        if P.schema_problems_for(a.kind, live):
            raise Stop("schema_problems")
        stored = {str(r["id"]): r for r in live.get("rows") or [] if str(r["id"]) in plan_rows}
        skipped_keys = []
        if a.kind == "words":
            by_key = {r.get("canonical_key"): str(r["id"]) for r in live.get("rows") or []}
            skipped_keys = sorted({row["canonical_key"] for i, row in plan_rows.items()
                                   if i not in stored and by_key.get(row.get("canonical_key")) not in (None, i)})
        agg = ro._json_query(db, audit_sql(a.kind, list(plan_rows), []) if a.kind != "words" else
                             audit_sql(a.kind, list(plan_rows), skipped_keys))
        info = ro._json_query(db, reconcile_sql(a.kind, list(plan_rows)))
    finally:
        db.close()
    report = {"kind": a.kind, "table": P.TABLE[a.kind], "dataset_version": DATASET_VERSION, "project_fingerprint_prefix": fp,
              "dataset_manifest_sha256": _manifest_sha(), "dataset_records": len(plan_rows), "audit": agg,
              "content": audit_rows(a.kind, plan_rows, stored),
              "safety": {"write_probe_refused": bool(live.get("write_refused")), "default_transaction_read_only": live.get("read_only"),
                         "every_query_read_only": True, "rls_all_rows_visible": bool((live.get("visibility") or {}).get("sees_all"))}}
    if a.kind == "words":
        report["skipped_identity_keys"] = len(skipped_keys)
    report["reconciliation"] = reconcile(a.kind, plan_rows, stored, info or {}, set(skipped_keys),
                                         intended["counts"].get("invalid", 0))
    report["result"] = "audit_ok"
    return report


def audit_markdown(s: dict) -> str:
    lines = [f"### Post-import audit ({s.get('kind')}, {s.get('dataset_version', '')})", ""]
    if "stopped" in s:
        return "\n".join(lines + [f"**STOP: {s['stopped']}** (read-only; nothing was written)"]) + "\n"
    lines += [f"- Result: `{s['result']}` (read-only); project fingerprint prefix `{s['project_fingerprint_prefix']}`; TLS verify-full",
              f"- Safety: `{s['safety']}`", f"- Dataset records: {s['dataset_records']}"]
    rec = s.get("reconciliation")
    if rec:
        r = rec["records"]
        lines += ["", "**Reconciliation** (every dataset record in exactly one row; "
                  f"{'adds up' if rec['accounted'] else 'DOES NOT add up'})", "",
                  "| Category | Records |", "|---|---|",
                  f"| Inserted by this import (import audit row present) | {r['inserted_by_import']} |",
                  f"| Same id already stored with different content: skipped, not overwritten | {r['same_id_conflict_content_differs']} |",
                  f"| Same id already stored with identical content, no import audit row | {r['same_id_identical_not_audited']} |",
                  f"| Same headword stored under another id: skipped | {r['same_headword_other_id']} |",
                  f"| Missing (not stored) | {r['missing']} |",
                  f"| Invalid in the dataset (never written) | {r['invalid_in_dataset']} |", "",
                  f"- Updated after insert: imported {rec['updated_after_insert']['inserted_by_import']}, "
                  f"pre-existing same-id rows {rec['updated_after_insert']['pre_existing_same_id']}",
                  f"- Audit anomalies: `{rec['audit_anomalies']}`",
                  "- Note: `present` counts every dataset id found in the table, whoever wrote it; "
                  "`skipped` below covers only same-headword records stored under another id.", ""]
    for k, v in s["audit"].items():
        lines.append(f"- {k}: `{v}`")
    for k, v in s["content"].items():
        lines.append(f"- content {k}: `{v}`")
    if "skipped_identity_keys" in s:
        lines.append(f"- skipped identity keys: {s['skipped_identity_keys']}")
    return "\n".join(lines) + "\n"


def main(argv=None, db_factory=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("stage", choices=["dryrun", "import", "audit", "correct"])
    ap.add_argument("--kind", choices=P.KINDS, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--repo-only", action="store_true", help="dry run without a database (the repository only)")
    ap.add_argument("--confirm", default="")
    ap.add_argument("--expect-project-sha256", default="")
    ap.add_argument("--expect-counts", default="")
    ap.add_argument("--backup-verified", action="store_true")
    ap.add_argument("--apply", action="store_true", help="correct: write (gated); without it the stage only plans, read-only")
    ap.add_argument("--actor", default="workflow:prod-content-v2")
    ap.add_argument("--allow-local", action="store_true", help="CI rehearsal only: accept a localhost database")
    a = ap.parse_args(argv)
    a.out.mkdir(parents=True, exist_ok=True)
    import prod_migrate
    if a.stage == "dryrun" and a.repo_only:
        plan = build_plan(a.kind, {"rows": []})
        report = public_summary(a.kind, plan, None, "repository only")
        report["result"] = "dry_run_ok"
        (a.out / "plan-repo-only.json").write_text(json.dumps(
            [{k: i[k] for k in ("category", "id", "action", "reason", "batch")} for i in plan["items"]], indent=1))
    else:
        if db_factory is None:
            import os
            url = os.environ.pop("VOCABIST_PROD_DB_URL", "")

            def db_factory():
                os.environ["VOCABIST_PROD_DB_URL"] = url
                try:
                    return prod_migrate.Db(a.allow_local)
                finally:
                    os.environ.pop("VOCABIST_PROD_DB_URL", None)
        try:
            report = (run_dryrun(db_factory, a) if a.stage == "dryrun" else run_audit(db_factory, a) if a.stage == "audit"
                      else run_correct(db_factory, a, a.actor[:200]) if a.stage == "correct"
                      else run_import(db_factory, a, a.actor[:200]))
        except (Stop, ro.DryRunStop) as e:
            report = {"kind": a.kind, "stopped": e.category}
        except prod_migrate.Stop as e:
            report = {"kind": a.kind, "stopped": f"configuration: {e}"}
        except Exception as e:  # noqa: BLE001  type only: a message could echo values
            report = {"kind": a.kind, "stopped": f"unexpected {type(e).__name__}"}
    (a.out / "summary.json").write_text(json.dumps(report, indent=2))
    md = audit_markdown(report) if a.stage == "audit" else correct_markdown(report) if a.stage == "correct" else markdown(report)
    (a.out / "summary.md").write_text(md)
    print(md)
    return 0 if report.get("result") in ("dry_run_ok", "imported", "already_imported_nothing_written", "audit_ok",
                                           "correct_plan_ok", "corrected", "already_corrected_nothing_written") else 1


if __name__ == "__main__":
    sys.exit(main())
