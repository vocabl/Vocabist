"""Dedicated, audited, idempotent JSONB `examples` correction tool for Listen & Repeat drills.

Restricted for the approved 2027-01-01 editorial remediation strictly to:
  - lr-bit-beat
  - lr-bet-bat

Usage:
    # read-only plan (default)
    python tools/editorial_drills_examples_correct.py plan \\
        --expect-project-sha256 <64-hex> --out plan.json

    # apply (requires explicit confirmation phrase, verified backup, and exact count)
    python tools/editorial_drills_examples_correct.py apply \\
        --expect-project-sha256 <64-hex> \\
        --confirm correct-drill-examples-2027-01-01 \\
        --backup-verified --expect-counts 2 --out apply.json

Guarantees:
  * Parameterized/dollar-quoted SQL with explicit `::jsonb` conversion.
  * Preserves stable IDs and REVIEW status (never publishes, never sets reviewed_by).
  * Verifies exact expected before-values and validates after-values with `drill_readiness(..., reviewed=True)`.
  * Atomic single transaction (`psql -1`) with full rollback on any mismatch or concurrent modification.
  * Writes immutable `content_audit_log` rows with before/after values, record ID, actor, timestamp,
    reason, corrections file SHA-256, and operation ID.
  * Fully idempotent on retries (`already_corrected_nothing_written`).
  * Verifies no other rows or fields changed.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import secrets
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

HERE = Path(__file__).resolve().parent
BACKEND = HERE.parent
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import content_v2_plan as P  # noqa: E402
import library_import as ro  # noqa: E402
from content_v2 import drill_readiness  # noqa: E402
from tools import content_v2_import as I  # noqa: E402

CORRECTIONS_FILE = (
    BACKEND / "content_library" / "v2" / "corrections" / "proposed" / "drill-examples-2027-01-01.json"
)
ALLOWED_IDS = frozenset({"lr-bit-beat", "lr-bet-bat"})
EXPECTED_CORRECTIONS_SHA256 = "bbe9d1e37a5eaceb7b9cfad888d730e52204f8ec3003372014c71267bd0eb4cb"
CONFIRM_PHRASE = "correct-drill-examples-2027-01-01"
CORRECT_SOURCE = "editorial-drills-examples-correct"
SUBJECT_PREFIX = P.SUBJECT["drills"]
TABLE = P.TABLE["drills"]


def load_approved_examples_corrections(
    path: Path = CORRECTIONS_FILE,
    *,
    allowed_ids: frozenset[str] = ALLOWED_IDS,
    expect_file_sha256: Optional[str] = EXPECTED_CORRECTIONS_SHA256,
) -> Tuple[List[Dict[str, Any]], str]:
    """Load and validate JSONB `examples` corrections strictly matching `allowed_ids` and file SHA-256."""
    raw = path.read_bytes()
    actual_sha = hashlib.sha256(raw).hexdigest()
    if expect_file_sha256 is not None and actual_sha.lower() != expect_file_sha256.lower():
        raise I.Stop(f"correction_file_sha256_mismatch:{actual_sha[:12]}")
    doc = json.loads(raw)
    out: List[Dict[str, Any]] = []
    seen_ids: set[str] = set()
    for c in doc.get("corrections") or []:
        cid = str(c.get("id") or "")
        if c.get("kind") != "drills" or c.get("field") != "examples":
            raise I.Stop("correction_field_not_allowed")
        if cid not in allowed_ids:
            raise I.Stop(f"correction_id_not_allowed:{cid}")
        if cid in seen_ids:
            raise I.Stop(f"correction_duplicate_id:{cid}")
        seen_ids.add(cid)
        frm = c.get("from")
        to = c.get("to")
        if not isinstance(frm, list) or not all(isinstance(x, str) and x.strip() for x in frm):
            raise I.Stop("correction_malformed_from")
        if not isinstance(to, list) or not to or not all(isinstance(x, str) and x.strip() for x in to):
            raise I.Stop("correction_malformed_to")
        if frm == to:
            raise I.Stop("correction_noop")
        reason = c.get("reason")
        if not isinstance(reason, str) or len(reason.strip()) < 10:
            raise I.Stop("correction_needs_reason")
        out.append(
            {
                "kind": "drills",
                "id": cid,
                "field": "examples",
                "from": list(frm),
                "to": list(to),
                "reason": reason.strip(),
            }
        )
    if not out:
        raise I.Stop("correction_list_empty")
    if seen_ids != set(allowed_ids):
        missing = sorted(set(allowed_ids) - seen_ids)
        raise I.Stop(f"correction_ids_mismatch:{','.join(missing)}")
    return out, actual_sha


def validate_proposed_examples(stored_row: Dict[str, Any], proposed_examples: Sequence[str]) -> Dict[str, Any]:
    """Validate proposed `examples` against the authoritative `drill_readiness` gate."""
    candidate = dict(stored_row)
    candidate["examples"] = list(proposed_examples)
    return drill_readiness(candidate, reviewed=True)


def plan_examples_corrections(
    corrections: Sequence[Dict[str, Any]],
    stored: Dict[str, Dict[str, Any]],
) -> Dict[str, Any]:
    """Classify each correction: apply | already | conflict | invalid_target | not_review | missing."""
    items: List[Dict[str, Any]] = []
    for c in corrections:
        row = stored.get(c["id"])
        entry: Dict[str, Any] = dict(c)
        if row is None:
            entry["action"] = "missing"
        elif row.get("status") != P.IMPORT_STATUS or row.get("reviewed"):
            entry["action"] = "not_review"
            entry["actual_status"] = row.get("status")
        else:
            cur = row.get("examples")
            if cur == c["to"]:
                rd = validate_proposed_examples(row, c["to"])
                entry["action"] = "already" if rd.get("ready") else "invalid_target"
                entry["readiness"] = rd
            elif cur == c["from"]:
                rd = validate_proposed_examples(row, c["to"])
                entry["action"] = "apply" if rd.get("ready") else "invalid_target"
                entry["readiness"] = rd
            else:
                entry["action"] = "conflict"
                entry["actual_examples"] = cur
        items.append(entry)
    counts: Dict[str, int] = {}
    for item in items:
        counts[item["action"]] = counts.get(item["action"], 0) + 1
    return {"items": items, "counts": counts}


def correct_examples_sql(
    items: Sequence[Dict[str, Any]],
    *,
    actor: str,
    corrections_sha256: str,
    operation_id: Optional[str] = None,
    timestamp_utc: Optional[str] = None,
) -> str:
    """Build atomic, guarded, explicit-JSONB SQL updating ONLY `examples` and logging audit rows."""
    if not re.fullmatch(r"[A-Za-z0-9 :._/@-]{1,200}", actor):
        raise I.Stop("internal_bad_actor")
    op_id = operation_id or f"op-{uuid.uuid4().hex}"
    ts_utc = timestamp_utc or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    do_tag = f"$do{secrets.token_hex(8)}$"
    act_tag = f"$act{secrets.token_hex(8)}$"
    parts = [
        "SET TRANSACTION READ WRITE;",
        f"LOCK TABLE public.{TABLE} IN SHARE ROW EXCLUSIVE MODE;",
        f"DO {do_tag}",
        "DECLARE n bigint;",
        "BEGIN",
    ]
    for c in items:
        if c["id"] not in ALLOWED_IDS or c.get("field") != "examples":
            raise I.Stop(f"correction_id_not_allowed:{c.get('id')}")
        tag = f"$c{secrets.token_hex(8)}$"
        frm_lit = I._literal(c["from"], tag)
        to_lit = I._literal(c["to"], tag)
        rid_lit = I._ids_literal([c["id"]])
        details = {
            "field": "examples",
            "from": c["from"],
            "to": c["to"],
            "reason": c["reason"],
            "operation_id": op_id,
            "timestamp_utc": ts_utc,
            "corrections_sha256": corrections_sha256,
            "source": CORRECT_SOURCE,
        }
        details_lit = I._literal(details, tag)
        reason_tag = f"$rsn{secrets.token_hex(8)}$"
        parts += [
            f"  UPDATE public.{TABLE}",
            f"    SET examples = {to_lit}::jsonb, updated_at = now()",
            f"    WHERE id = ({rid_lit})[1]",
            "      AND status = 'REVIEW'",
            "      AND reviewed_by IS NULL",
            f"      AND to_jsonb(examples) = {frm_lit}::jsonb;",
            "  GET DIAGNOSTICS n = ROW_COUNT;",
            "  IF n <> 1 THEN RAISE EXCEPTION 'VOCABIST_EXAMPLES_STATE_CHANGED'; END IF;",
            "  INSERT INTO public.content_audit_log",
            "    (word_id, action, actor, from_status, to_status, reason, details)",
            f"    VALUES ('{SUBJECT_PREFIX}' || ({rid_lit})[1], 'correct', {act_tag}{actor}{act_tag},",
            f"            'REVIEW', 'REVIEW', {reason_tag}{c['reason']}{reason_tag}, {details_lit}::jsonb);",
        ]
    parts += ["END", f"{do_tag};"]
    return "\n".join(parts) + "\n"


def run_examples_correction(
    db_factory: Callable[[], Any],
    *,
    mode: str,
    expect_project_sha256: str,
    actor: str,
    confirm: str = "",
    backup_verified: bool = False,
    expect_counts: Optional[int] = None,
    corrections_path: Path = CORRECTIONS_FILE,
    expect_file_sha256: Optional[str] = EXPECTED_CORRECTIONS_SHA256,
    operation_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Execute read-only `plan` or gated `apply` for approved JSONB `examples` corrections."""
    if not re.fullmatch(r"[0-9a-fA-F]{64}", expect_project_sha256 or ""):
        raise I.Stop("expected_project_fingerprint_missing")
    if mode not in ("plan", "apply"):
        raise I.Stop("invalid_mode")
    if not actor or not actor.strip():
        raise I.Stop("actor_required")
    corrections, sha = load_approved_examples_corrections(
        corrections_path,
        expect_file_sha256=expect_file_sha256,
    )
    if mode == "apply":
        if confirm != CONFIRM_PHRASE:
            raise I.Stop("confirm_phrase_missing")
        if not backup_verified:
            raise I.Stop("backup_not_confirmed")
        if expect_counts is None or expect_counts < 0:
            raise I.Stop("expected_counts_invalid")

    ids = sorted({c["id"] for c in corrections})
    if frozenset(ids) != ALLOWED_IDS:
        raise I.Stop("plan_ids_do_not_match_allowlist")
    op_id = operation_id or f"op-{uuid.uuid4().hex}"
    db = db_factory()
    try:
        fp = I.check_identity(db, expect_project_sha256)
        live = I.read_live(db, "drills", [])
        if P.schema_problems_for("drills", live):
            raise I.Stop("schema_problems")
        stored = I._stored_rows(db, "drills", ids)
    finally:
        db.close()

    plan = plan_examples_corrections(corrections, stored)
    plan_ids = frozenset(i["id"] for i in plan["items"])
    if plan_ids != ALLOWED_IDS:
        raise I.Stop("plan_ids_do_not_match_allowlist")
    report: Dict[str, Any] = {
        "kind": "drills",
        "field": "examples",
        "operation_id": op_id,
        "corrections_file": corrections_path.name,
        "corrections_sha256": sha,
        "project_fingerprint_prefix": fp,
        "actor": actor,
        "records": len(ids),
        "target_ids": ids,
        "classification": plan["counts"],
        "items": plan["items"],
        "write": "not attempted",
    }
    bad = sum(v for k, v in plan["counts"].items() if k not in ("apply", "already"))
    todo = [i for i in plan["items"] if i["action"] == "apply"]

    if mode == "plan":
        report["result"] = "plan_ok" if not bad else "plan_conflicts"
        return report
    if bad:
        raise I.Stop("corrections_conflict")
    if not todo:
        report["result"] = "already_corrected_nothing_written"
        return report
    if len(todo) != expect_counts:
        raise I.Stop("plan_differs_from_expected_counts")

    sql = correct_examples_sql(todo, actor=actor, corrections_sha256=sha, operation_id=op_id)
    db = db_factory()
    try:
        I.check_identity(db, expect_project_sha256)
        before_digest = ro._json_query(db, I.before_rows_digest_sql("drills", ids))
        rc, _, err = db.psql(["-1"], write=True, stdin=sql)
    finally:
        db.close()
    report["write"] = "committed" if rc == 0 else I.write_category(err)

    db = db_factory()
    try:
        after = I._stored_rows(db, "drills", ids)
        after_digest = ro._json_query(db, I.before_rows_digest_sql("drills", ids))
    finally:
        db.close()

    final_plan = plan_examples_corrections(corrections, after)
    report["verification"] = {
        "planned": len(todo),
        "now_corrected": final_plan["counts"].get("already", 0),
        "still_review_unreviewed": sum(
            1 for r in after.values() if r.get("status") == "REVIEW" and not r.get("reviewed")
        ),
        "other_rows_unchanged": before_digest == after_digest,
    }
    if rc != 0:
        raise I.Stop(report["write"])
    v = report["verification"]
    if (
        v["now_corrected"] != len(corrections)
        or v["still_review_unreviewed"] != len(ids)
        or not v["other_rows_unchanged"]
    ):
        raise I.Stop("post_correction_verification_failed")
    report["result"] = "corrected"
    return report


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("mode", choices=["plan", "apply"])
    ap.add_argument("--expect-project-sha256", required=True)
    ap.add_argument("--actor", default=os.environ.get("VOCABIST_ACTOR", "admin:editorial-examples-correct"))
    ap.add_argument("--confirm", default="")
    ap.add_argument("--backup-verified", action="store_true")
    ap.add_argument("--expect-counts", type=int, default=None)
    ap.add_argument("--expect-file-sha256", default=EXPECTED_CORRECTIONS_SHA256)
    ap.add_argument("--allow-local", action="store_true")
    ap.add_argument("--out", default=None)
    a = ap.parse_args(argv)
    import prod_migrate  # noqa: PLC0415

    try:
        rep = run_examples_correction(
            lambda: prod_migrate.Db(a.allow_local),
            mode=a.mode,
            expect_project_sha256=a.expect_project_sha256,
            actor=a.actor,
            confirm=a.confirm,
            backup_verified=a.backup_verified,
            expect_counts=a.expect_counts,
            expect_file_sha256=a.expect_file_sha256,
        )
    except (I.Stop, prod_migrate.Stop) as exc:
        print(json.dumps({"stopped": str(exc)}), sort_keys=True)
        return 1
    text = json.dumps(rep, indent=2, sort_keys=True)
    if a.out:
        Path(a.out).write_text(text + "\n", encoding="utf-8")
    summary = {k: v for k, v in rep.items() if k != "items"}
    print(json.dumps(summary, sort_keys=True))
    return 0 if rep["result"] in ("plan_ok", "corrected", "already_corrected_nothing_written") else 1


if __name__ == "__main__":
    sys.exit(main())
