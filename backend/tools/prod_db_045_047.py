"""Controlled, SHA-256-pinned runner for Admin 2.0 migrations 045, 046, and 047.

Usage:
    python tools/prod_db_045_047.py precheck  --expect-project-sha256 <64-hex>
    python tools/prod_db_045_047.py apply-045 --expect-project-sha256 <64-hex> --backup-run-id <id> --confirm apply-045
    python tools/prod_db_045_047.py apply-046 --expect-project-sha256 <64-hex> --backup-run-id <id> --confirm apply-046
    python tools/prod_db_045_047.py apply-047 --expect-project-sha256 <64-hex> --backup-run-id <id> --confirm apply-047

Security invariants:
  * Uses `tools.prod_migrate.Db(allow_local=False)` (TLS `verify-full`, pinned Supabase Root CA,
    zero raw DSN/password on command line).
  * Verifies full 64-hex SHA-256 of the project ref via constant-time comparison before any query.
  * Verifies SHA-256 pins of all 9 reviewed SQL files (apply, rollback, verify) before execution.
  * Enforces strict ordering: 045 -> 046 -> 047 (checks predecessor objects exist first).
  * Requires exact confirmation string matching stage and a numeric backup run ID for apply stages.
  * Runs each migration inside a single transaction (`-1 -v ON_ERROR_STOP=1`), immediately runs
    its `verify/04X_functional_check.sql`, and asserts users/profiles XP totals are unchanged.
  * Never modifies `users.tier`, XP balances, FSRS columns, or Raman conversations.
"""
from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

HERE = Path(__file__).resolve().parent
BACKEND = HERE.parent
MIGRATIONS = BACKEND / "migrations"
PIN_FILE = HERE / "prod_db_045_047_reviewed.sha256"

if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

EXPECTED_PINS = 9

STAGES: Dict[str, Dict[str, Any]] = {
    "apply-045": {
        "confirm": "apply-045",
        "sql": "proposed/045_admin_security_foundation.sql",
        "verify": "verify/045_functional_check.sql",
        "verify_token": "M045_FUNCTIONAL_OK",
        "predecessors": [
            ("table:users", "to_regclass('public.users') IS NOT NULL"),
            ("table:user_sessions", "to_regclass('public.user_sessions') IS NOT NULL"),
            ("table:entitlement_audit_log", "to_regclass('public.entitlement_audit_log') IS NOT NULL"),
            ("table:content_audit_log", "to_regclass('public.content_audit_log') IS NOT NULL"),
        ],
    },
    "apply-046": {
        "confirm": "apply-046",
        "sql": "proposed/046_admin_platform.sql",
        "verify": "verify/046_functional_check.sql",
        "verify_token": "M046_FUNCTIONAL_OK",
        "predecessors": [
            ("table:admin_action_log", "to_regclass('public.admin_action_log') IS NOT NULL"),
            ("table:analytics_events", "to_regclass('public.analytics_events') IS NOT NULL"),
            ("col:user_word_progress.first_mastered_at",
             "EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='user_word_progress' AND column_name='first_mastered_at')"),
        ],
    },
    "apply-047": {
        "confirm": "apply-047",
        "sql": "proposed/047_admin_roles_and_exam_review.sql",
        "verify": "verify/047_functional_check.sql",
        "verify_token": "M047_FUNCTIONAL_OK",
        "predecessors": [
            ("table:admin_action_log", "to_regclass('public.admin_action_log') IS NOT NULL"),
            ("table:users", "to_regclass('public.users') IS NOT NULL"),
        ],
    },
}


class MigrationGateError(Exception):
    """Raised when a safety gate refuses execution."""


def load_and_verify_pins(pin_file: Path = PIN_FILE, migrations_dir: Path = MIGRATIONS) -> Dict[str, str]:
    """Load and verify all 9 SHA-256 pins for migrations 045-047."""
    if not pin_file.is_file():
        raise MigrationGateError("pin_file_missing")
    pins: Dict[str, str] = {}
    for raw in pin_file.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        if len(parts) != 2 or not re.fullmatch(r"[0-9a-f]{64}", parts[0]):
            raise MigrationGateError("pin_file_malformed")
        digest, rel = parts
        target = migrations_dir / rel
        if not target.is_file():
            raise MigrationGateError(f"pinned_file_missing:{rel}")
        got = hashlib.sha256(target.read_bytes()).hexdigest()
        if not hmac.compare_digest(got, digest):
            raise MigrationGateError(f"sha256_mismatch:{rel}")
        pins[rel] = digest
    if len(pins) != EXPECTED_PINS:
        raise MigrationGateError(f"unexpected_pin_count:{len(pins)}")
    return pins


def validate_inputs(
    *,
    stage: str,
    expected_project_sha256: str,
    confirm: str = "",
    backup_run_id: str = "",
) -> None:
    if stage != "precheck" and stage not in STAGES:
        raise MigrationGateError("unknown_stage")
    if not re.fullmatch(r"[0-9a-fA-F]{64}", expected_project_sha256 or ""):
        raise MigrationGateError("expected_project_sha256_missing_or_invalid")
    if stage != "precheck":
        want_confirm = STAGES[stage]["confirm"]
        if confirm != want_confirm:
            raise MigrationGateError(f"confirm_mismatch:expected_{want_confirm}")
        if not re.fullmatch(r"[0-9]{5,}", (backup_run_id or "").strip()):
            raise MigrationGateError("backup_run_id_missing_or_invalid")


def _run_psql(env: Dict[str, str], args: List[str], *, timeout: int = 300) -> Tuple[int, str, str]:
    p = subprocess.run(
        ["psql", "-X", "-v", "ON_ERROR_STOP=1", *args],
        capture_output=True, text=True, env=env, timeout=timeout,
    )
    return p.returncode, p.stdout, p.stderr


def _xp_baseline(env: Dict[str, str]) -> str:
    sql = (
        "SELECT (SELECT count(*) FROM public.users) || ',' || "
        "(SELECT coalesce(sum(xp), 0) FROM public.users) || ',' || "
        "(SELECT count(*) FROM public.profiles) || ',' || "
        "(SELECT coalesce(sum(xp), 0) FROM public.profiles);"
    )
    rc, out, _ = _run_psql(env, ["-t", "-A", "-c", f"BEGIN TRANSACTION READ ONLY; {sql} ROLLBACK;"])
    if rc != 0:
        raise MigrationGateError("xp_baseline_query_failed")
    line = next((ln.strip() for ln in out.splitlines() if re.fullmatch(r"\d+,\d+,\d+,\d+", ln.strip())), "")
    if not line:
        raise MigrationGateError("xp_baseline_parse_failed")
    return line


def _check_predecessors(env: Dict[str, str], predecessors: List[Tuple[str, str]]) -> None:
    exprs = ", ".join(f"'{k}', ({expr})" for k, expr in predecessors)
    sql = f"BEGIN TRANSACTION READ ONLY; SELECT json_build_object({exprs})::text; ROLLBACK;"
    rc, out, _ = _run_psql(env, ["-t", "-A", "-c", sql])
    if rc != 0:
        raise MigrationGateError("predecessor_query_failed")
    jline = next((ln.strip() for ln in out.splitlines() if ln.strip().startswith("{")), "")
    if not jline:
        raise MigrationGateError("predecessor_json_missing")
    data = json.loads(jline)
    missing = sorted(k for k, v in data.items() if v is not True)
    if missing:
        raise MigrationGateError(f"predecessor_missing:{','.join(missing)}")


def _precheck_state(env: Dict[str, str]) -> Dict[str, Any]:
    sql = (
        "BEGIN TRANSACTION READ ONLY; SELECT json_build_object("
        "'server_version', current_setting('server_version'), "
        "'db_role', current_user, "
        "'m045_admin_action_log', to_regclass('public.admin_action_log') IS NOT NULL, "
        "'m045_admin_step_up_grants', to_regclass('public.admin_step_up_grants') IS NOT NULL, "
        "'m045_admin_audit_unified', to_regclass('public.admin_audit_unified') IS NOT NULL, "
        "'m046_platform_flags', to_regclass('public.platform_flags') IS NOT NULL, "
        "'m046_announcements', to_regclass('public.announcements') IS NOT NULL, "
        "'m046_support_cases', to_regclass('public.support_cases') IS NOT NULL, "
        "'m046_support_case_notes', to_regclass('public.support_case_notes') IS NOT NULL, "
        "'m046_admin_metrics', to_regprocedure('public.admin_metrics(date,date)') IS NOT NULL, "
        "'m047_admin_role_assignments', to_regclass('public.admin_role_assignments') IS NOT NULL, "
        "'m047_exam_review_decisions', to_regclass('public.exam_review_decisions') IS NOT NULL, "
        "'m047_exam_review_events', to_regclass('public.exam_review_events') IS NOT NULL"
        ")::text; ROLLBACK;"
    )
    rc, out, _ = _run_psql(env, ["-t", "-A", "-c", sql])
    if rc != 0:
        raise MigrationGateError("precheck_query_failed")
    jline = next((ln.strip() for ln in out.splitlines() if ln.strip().startswith("{")), "")
    if not jline:
        raise MigrationGateError("precheck_json_missing")
    return json.loads(jline)


def execute_stage(
    *,
    stage: str,
    env: Dict[str, str],
    project_prefix: str,
    backup_run_id: str = "",
    migrations_dir: Path = MIGRATIONS,
) -> Dict[str, Any]:
    """Run precheck or a single atomic apply+verify stage using libpq `env`."""
    state = _precheck_state(env)
    if stage == "precheck":
        return {"stage": "precheck", "project_prefix": project_prefix, "status": "OK", "state": state}

    spec = STAGES[stage]
    _check_predecessors(env, spec["predecessors"])
    xp_before = _xp_baseline(env)

    sql_path = migrations_dir / spec["sql"]
    rc, _, _ = _run_psql(env, ["-1", "-f", str(sql_path)])
    if rc != 0:
        raise MigrationGateError(f"apply_failed:{stage}")

    verify_path = migrations_dir / spec["verify"]
    vrc, vout, _ = _run_psql(env, ["-f", str(verify_path)])
    if vrc != 0 or spec["verify_token"] not in vout:
        raise MigrationGateError(f"verify_failed:{stage}")

    xp_after = _xp_baseline(env)
    if xp_before != xp_after:
        raise MigrationGateError(f"xp_baseline_changed:{xp_before}->{xp_after}")

    return {
        "stage": stage,
        "project_prefix": project_prefix,
        "backup_run_id": backup_run_id,
        "status": "APPLIED_AND_VERIFIED",
        "verify_token": spec["verify_token"],
        "xp_baseline_unchanged": xp_after,
    }


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("stage", choices=["precheck", "apply-045", "apply-046", "apply-047"])
    ap.add_argument("--expect-project-sha256", required=True)
    ap.add_argument("--backup-run-id", default="")
    ap.add_argument("--confirm", default="")
    a = ap.parse_args(argv)

    try:
        validate_inputs(
            stage=a.stage,
            expected_project_sha256=a.expect_project_sha256,
            confirm=a.confirm,
            backup_run_id=a.backup_run_id,
        )
        load_and_verify_pins()
        if not os.environ.get("VOCABIST_PROD_DB_URL", "").strip():
            raise MigrationGateError("production_db_url_not_configured")

        from tools import pd01_migration_audit, prod_migrate  # noqa: PLC0415

        try:
            db = prod_migrate.Db(allow_local=False)
        except prod_migrate.Stop:
            raise MigrationGateError("production_db_connection_invalid")
        try:
            if db.env.get("PGSSLMODE") != "verify-full":
                raise MigrationGateError("tls_verify_full_required")
            try:
                fp = pd01_migration_audit.verify_project_identity(db, a.expect_project_sha256)
            except pd01_migration_audit.AuditBlocked as exc:
                raise MigrationGateError(str(exc))
            result = execute_stage(
                stage=a.stage,
                env=db.env,
                project_prefix=fp[:8],
                backup_run_id=a.backup_run_id.strip(),
            )
        finally:
            db.close()
    except MigrationGateError as exc:
        print(json.dumps({"tool": "prod_db_045_047", "stage": a.stage, "status": "REFUSED", "reason": str(exc)}, sort_keys=True))
        return 1

    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
