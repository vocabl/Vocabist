"""PD-01 Production Read-Only Migration Audit (migrations 025-044 + 045-047 absence + 041 RLS).

Usage:
    python tools/pd01_migration_audit.py --out DIR --expect-project-sha256 <64-hex>
    python tools/pd01_migration_audit.py --out DIR --dsn postgresql://... --allow-local

Guarantees:
  * Strictly READ-ONLY: runs inside `BEGIN TRANSACTION READ ONLY` and verifies BOTH
    `SHOW transaction_read_only = on` AND that a write probe is refused by PostgreSQL.
  * Never applies, repairs, registers, seeds, or modifies any database object or row.
  * Uses `tools/prod_migrate.Db` (TLS `verify-full` to pinned Supabase roots) when no
    `--dsn` is supplied; redacts all credentials, URLs, and sensitive identifiers.
  * Outputs machine-readable `audit.json` and human-readable `audit.md`.
  * Exit codes: 0 = PASS, 1 = FAIL (missing/inconsistent/unexpected objects), 2 = BLOCKED.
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
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

HERE = Path(__file__).resolve().parent
BACKEND = HERE.parent
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

# Status constants
APPLIED = "APPLIED"
MISSING = "MISSING"
INCONSISTENT = "INCONSISTENT"
UNVERIFIED = "UNVERIFIED"
NOT_APPLICABLE = "NOT_APPLICABLE"

# Expected schema checks for dependencies (003, 004, 006, 016, 017, 018) and 025-044.
# Each entry: (migration_id, filename, purpose, predecessors, checks)
# Each check: (object_key, sql_bool_expr)
MIGRATION_SPECS: List[Dict[str, Any]] = [
    {
        "id": "003", "file": "003_create_user_tables.sql", "scope": "dependency",
        "purpose": "Core users, profiles, user_sessions tables", "predecessors": ["001"],
        "checks": [
            ("table:users", "to_regclass('public.users') IS NOT NULL"),
            ("table:profiles", "to_regclass('public.profiles') IS NOT NULL"),
            ("table:user_sessions", "to_regclass('public.user_sessions') IS NOT NULL"),
        ],
    },
    {
        "id": "004", "file": "004_create_progress_tables.sql", "scope": "dependency",
        "purpose": "Core user_word_progress and study_sessions tables", "predecessors": ["002", "003"],
        "checks": [
            ("table:user_word_progress", "to_regclass('public.user_word_progress') IS NOT NULL"),
            ("table:study_sessions", "to_regclass('public.study_sessions') IS NOT NULL"),
        ],
    },
    {
        "id": "006", "file": "006_create_analytics_table.sql", "scope": "dependency",
        "purpose": "Analytics events table", "predecessors": ["003"],
        "checks": [
            ("table:analytics_events", "to_regclass('public.analytics_events') IS NOT NULL"),
        ],
    },
    {
        "id": "016", "file": "016_entitlement_security.sql", "scope": "dependency",
        "purpose": "Entitlement audit log", "predecessors": ["003"],
        "checks": [
            ("table:entitlement_audit_log", "to_regclass('public.entitlement_audit_log') IS NOT NULL"),
        ],
    },
    {
        "id": "017", "file": "017_fsrs_review_state.sql", "scope": "dependency",
        "purpose": "FSRS-6 review columns including first_mastered_at", "predecessors": ["004", "006", "012", "013", "015"],
        "checks": [
            ("col:user_word_progress.first_mastered_at", "EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='user_word_progress' AND column_name='first_mastered_at')"),
        ],
    },
    {
        "id": "018", "file": "018_vocabulary_content_enrichment.sql", "scope": "dependency",
        "purpose": "Content audit log table", "predecessors": ["002"],
        "checks": [
            ("table:content_audit_log", "to_regclass('public.content_audit_log') IS NOT NULL"),
        ],
    },
    {
        "id": "025", "file": "proposed/025_user_avatars.sql", "scope": "025-044",
        "purpose": "User avatar metadata table", "predecessors": ["003"],
        "checks": [("table:user_avatars", "to_regclass('public.user_avatars') IS NOT NULL")],
    },
    {
        "id": "026", "file": "proposed/026_scenario_categories.sql", "scope": "025-044",
        "purpose": "Expanded scenario category CHECK constraint", "predecessors": ["022", "023"],
        "checks": [("table:scenarios", "to_regclass('public.scenarios') IS NOT NULL")],
    },
    {
        "id": "027", "file": "proposed/027_ai_generation_jobs.sql", "scope": "025-044",
        "purpose": "AI generation job queue table", "predecessors": ["005"],
        "checks": [("table:ai_generation_jobs", "to_regclass('public.ai_generation_jobs') IS NOT NULL")],
    },
    {
        "id": "028", "file": "proposed/028_word_key_repairs.sql", "scope": "025-044",
        "purpose": "Word canonical key repair ledger", "predecessors": ["002", "018"],
        "checks": [("col:words.canonical_key", "EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='words' AND column_name='canonical_key')")],
    },
    {
        "id": "029", "file": "proposed/029_ai_operational_state.sql", "scope": "025-044",
        "purpose": "AI operational state and settings audit", "predecessors": ["027"],
        "checks": [
            ("table:ai_settings", "to_regclass('public.ai_settings') IS NOT NULL"),
            ("table:ai_settings_audit", "to_regclass('public.ai_settings_audit') IS NOT NULL"),
        ],
    },
    {
        "id": "030", "file": "proposed/030_content_collections_listening_drills.sql", "scope": "025-044",
        "purpose": "Listening exercises and pronunciation drills", "predecessors": ["018"],
        "checks": [
            ("table:listening_exercises", "to_regclass('public.listening_exercises') IS NOT NULL"),
            ("table:pronunciation_drills", "to_regclass('public.pronunciation_drills') IS NOT NULL"),
        ],
    },
    {
        "id": "031", "file": "proposed/031_security_and_email_verification.sql", "scope": "025-044",
        "purpose": "Security hardening and rate_limit_hit RPC", "predecessors": ["003"],
        "checks": [("fn:rate_limit_hit", "to_regprocedure('public.rate_limit_hit(text,integer,integer,integer)') IS NOT NULL")],
    },
    {
        "id": "032", "file": "proposed/032_tts_cache_r2.sql", "scope": "025-044",
        "purpose": "R2 object key column on tts_cache", "predecessors": ["005"],
        "checks": [("col:tts_cache.object_key", "EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='tts_cache' AND column_name='object_key')")],
    },
    {
        "id": "033", "file": "proposed/033_adaptive_vocabulary_intelligence.sql", "scope": "025-044",
        "purpose": "Learner error events table", "predecessors": ["004"],
        "checks": [("table:learner_error_events", "to_regclass('public.learner_error_events') IS NOT NULL")],
    },
    {
        "id": "034", "file": "proposed/034_exam_vocabulary_intelligence.sql", "scope": "025-044",
        "purpose": "Exam word links table", "predecessors": ["001", "002"],
        "checks": [("table:exam_word_links", "to_regclass('public.exam_word_links') IS NOT NULL")],
    },
    {
        "id": "035", "file": "proposed/035_indian_exam_sources_and_review.sql", "scope": "025-044",
        "purpose": "Exam sources and review table", "predecessors": ["034"],
        "checks": [("table:exam_sources", "to_regclass('public.exam_sources') IS NOT NULL")],
    },
    {
        "id": "036", "file": "proposed/036_raman_conversations.sql", "scope": "025-044",
        "purpose": "Raman conversation history table", "predecessors": ["003"],
        "checks": [("table:raman_conversations", "to_regclass('public.raman_conversations') IS NOT NULL")],
    },
    {
        "id": "037", "file": "proposed/037_vocabist_games.sql", "scope": "025-044",
        "purpose": "Vocabist games tables", "predecessors": ["003", "002"],
        "checks": [("table:game_sessions", "to_regclass('public.game_sessions') IS NOT NULL")],
    },
    {
        "id": "038", "file": "proposed/038_games_persistence_hardening.sql", "scope": "025-044",
        "purpose": "Games version column & daily challenges table", "predecessors": ["037"],
        "checks": [
            ("col:game_sessions.version", "EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='game_sessions' AND column_name='version')"),
            ("table:game_daily_challenges", "to_regclass('public.game_daily_challenges') IS NOT NULL"),
        ],
    },
    {
        "id": "039", "file": "proposed/039_personal_vocabulary_ecosystem.sql", "scope": "025-044",
        "purpose": "Personal vocabulary entries table", "predecessors": ["003"],
        "checks": [("table:personal_vocab_entries", "to_regclass('public.personal_vocab_entries') IS NOT NULL")],
    },
    {
        "id": "040", "file": "proposed/040_offline_learning_sync.sql", "scope": "025-044",
        "purpose": "Offline review events table", "predecessors": ["003", "004"],
        "checks": [("table:offline_review_events", "to_regclass('public.offline_review_events') IS NOT NULL")],
    },
    {
        "id": "041", "file": "proposed/041_social_learning_communities.sql", "scope": "025-044",
        "purpose": "Social learning communities (tables + RLS)", "predecessors": ["003", "037"],
        "checks": [
            ("table:social_profiles", "to_regclass('public.social_profiles') IS NOT NULL"),
            ("table:communities", "to_regclass('public.communities') IS NOT NULL"),
            ("table:social_challenges", "to_regclass('public.social_challenges') IS NOT NULL"),
            ("table:social_notifications", "to_regclass('public.social_notifications') IS NOT NULL"),
            ("table:social_moderation_audit", "to_regclass('public.social_moderation_audit') IS NOT NULL"),
            ("rls:social_profiles", "EXISTS (SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='public' AND c.relname='social_profiles' AND c.relrowsecurity)"),
            ("rls:communities", "EXISTS (SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='public' AND c.relname='communities' AND c.relrowsecurity)"),
            ("rls:social_challenges", "EXISTS (SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='public' AND c.relname='social_challenges' AND c.relrowsecurity)"),
            ("rls:social_notifications", "EXISTS (SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='public' AND c.relname='social_notifications' AND c.relrowsecurity)"),
            ("rls:social_moderation_audit", "EXISTS (SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='public' AND c.relname='social_moderation_audit' AND c.relrowsecurity)"),
        ],
    },
    {
        "id": "042", "file": "proposed/042_games_expansion.sql", "scope": "025-044",
        "purpose": "9-game CHECK constraints on game_sessions, social_challenges, game_daily_challenges",
        "predecessors": ["037", "038", "041"],
        "checks": [
            ("chk:game_sessions_game_id_check", "EXISTS (SELECT 1 FROM pg_constraint WHERE conname='game_sessions_game_id_check' AND pg_get_constraintdef(oid) LIKE '%daily_treasure_hunt%')"),
            ("chk:social_challenges_game_id_check", "EXISTS (SELECT 1 FROM pg_constraint WHERE conname='social_challenges_game_id_check' AND pg_get_constraintdef(oid) LIKE '%daily_treasure_hunt%')"),
            ("chk:game_daily_challenges_game_id_check", "EXISTS (SELECT 1 FROM pg_constraint WHERE conname='game_daily_challenges_game_id_check' AND pg_get_constraintdef(oid) LIKE '%daily_treasure_hunt%')"),
        ],
    },
    {
        "id": "043", "file": "proposed/043_harden_increment_user_xp.sql", "scope": "025-044",
        "purpose": "Hardened increment_user_xp (SECURITY DEFINER, search_path=pg_catalog, no client execute)",
        "predecessors": ["003"],
        "checks": [
            ("fn:increment_user_xp_hardened", "EXISTS (SELECT 1 FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname='public' AND p.proname='increment_user_xp' AND p.prosecdef AND 'search_path=pg_catalog' = ANY(p.proconfig))"),
            ("priv:increment_user_xp_no_public", "EXISTS (SELECT 1 FROM pg_proc p WHERE p.oid = to_regprocedure('public.increment_user_xp(text,integer)') AND NOT has_function_privilege('public', p.oid, 'EXECUTE'))"),
        ],
    },
    {
        "id": "044", "file": "proposed/044_durable_xp_idempotency.sql", "scope": "025-044",
        "purpose": "Durable xp_award_ledger & award_xp_idempotent RPC",
        "predecessors": ["043"],
        "checks": [
            ("table:xp_award_ledger", "to_regclass('public.xp_award_ledger') IS NOT NULL"),
            ("fn:award_xp_idempotent", "to_regprocedure('public.award_xp_idempotent(text,text,integer)') IS NOT NULL"),
            ("fn:award_xp_idempotent_hardened", "EXISTS (SELECT 1 FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname='public' AND p.proname='award_xp_idempotent' AND p.prosecdef AND 'search_path=pg_catalog' = ANY(p.proconfig))"),
        ],
    },
]

# Objects introduced by proposed Admin 2.0 migrations 045-047 (MUST be absent before approval)
PROPOSED_045_047_OBJECTS: List[Tuple[str, str, str]] = [
    ("045", "table:admin_action_log", "to_regclass('public.admin_action_log') IS NOT NULL"),
    ("045", "table:admin_step_up_grants", "to_regclass('public.admin_step_up_grants') IS NOT NULL"),
    ("045", "view:admin_audit_unified", "to_regclass('public.admin_audit_unified') IS NOT NULL"),
    ("046", "table:platform_flags", "to_regclass('public.platform_flags') IS NOT NULL"),
    ("046", "table:announcements", "to_regclass('public.announcements') IS NOT NULL"),
    ("046", "table:support_cases", "to_regclass('public.support_cases') IS NOT NULL"),
    ("046", "table:support_case_notes", "to_regclass('public.support_case_notes') IS NOT NULL"),
    ("046", "fn:admin_metrics", "to_regprocedure('public.admin_metrics(date,date)') IS NOT NULL"),
    ("047", "table:admin_role_assignments", "to_regclass('public.admin_role_assignments') IS NOT NULL"),
    ("047", "table:exam_review_decisions", "to_regclass('public.exam_review_decisions') IS NOT NULL"),
    ("047", "table:exam_review_events", "to_regclass('public.exam_review_events') IS NOT NULL"),
]


class AuditBlocked(Exception):
    """Raised when secure read-only verification cannot be established."""


def classify_checks(checks: Dict[str, Optional[bool]]) -> str:
    """Classify one migration from per-object boolean probe results."""
    if not checks:
        return NOT_APPLICABLE
    vals = list(checks.values())
    if any(v is None for v in vals):
        return UNVERIFIED
    if all(v is True for v in vals):
        return APPLIED
    if all(v is False for v in vals):
        return MISSING
    return INCONSISTENT


def evaluate_snapshot(
    *,
    meta: Dict[str, Any],
    probe_results: Dict[str, Dict[str, Optional[bool]]],
    proposed_present: Dict[str, bool],
) -> Dict[str, Any]:
    """Turn raw read-only catalogue probe results into a structured PD-01 report."""
    migrations: List[Dict[str, Any]] = []
    blockers: List[str] = []
    unexpected_045_047: List[str] = []

    if not meta.get("read_only_confirmed"):
        raise AuditBlocked("transaction_read_only_not_confirmed")
    if not meta.get("write_probe_refused"):
        raise AuditBlocked("write_probe_was_not_refused")

    for spec in MIGRATION_SPECS:
        mid = spec["id"]
        res = probe_results.get(mid, {})
        # If any expected key is absent from probe_results, mark it None (unverified)
        check_map = {k: res.get(k, None) for k, _ in spec["checks"]}
        status = classify_checks(check_map)
        missing_objs = sorted(k for k, v in check_map.items() if v is False)
        unverified_objs = sorted(k for k, v in check_map.items() if v is None)
        migrations.append({
            "id": mid,
            "file": spec["file"],
            "scope": spec["scope"],
            "purpose": spec["purpose"],
            "predecessors": spec["predecessors"],
            "status": status,
            "checks": check_map,
            "missing_objects": missing_objs,
            "unverified_objects": unverified_objs,
        })
        if status in (MISSING, INCONSISTENT, UNVERIFIED):
            blockers.append(f"{mid}:{status}")

    for mig_id, obj_key, _ in PROPOSED_045_047_OBJECTS:
        if proposed_present.get(obj_key):
            unexpected_045_047.append(f"{mig_id}:{obj_key}")

    if unexpected_045_047:
        blockers.append("unexpected_045_047_objects_present")

    conclusion = "PASS" if not blockers else "FAIL"
    return {
        "audit": "PD-01",
        "timestamp_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "conclusion": conclusion,
        "meta": meta,
        "migrations": migrations,
        "unexpected_045_047_objects": unexpected_045_047,
        "blockers": blockers,
    }


def _build_probe_sql() -> str:
    """Single read-only SELECT returning JSON with metadata, all migration probes, and 045-047 absence."""
    parts = []
    for spec in MIGRATION_SPECS:
        mid = spec["id"]
        sub = ", ".join(f"'{k}', ({expr})" for k, expr in spec["checks"])
        parts.append(f"'{mid}', json_build_object({sub})")
    proposed_sub = ", ".join(f"'{obj_key}', ({expr})" for _, obj_key, expr in PROPOSED_045_047_OBJECTS)
    return (
        "SELECT json_build_object("
        "'server_version', current_setting('server_version'), "
        "'db_role', current_user, "
        "'transaction_read_only', current_setting('transaction_read_only'), "
        f"'migrations', json_build_object({', '.join(parts)}), "
        f"'proposed', json_build_object({proposed_sub})"
        ")::text;"
    )


def project_ref_from_db(db: Any) -> str:
    """Extract the Supabase project ref from prod_migrate.Db.env['PGUSER'] ('postgres.<ref>')."""
    user = (db.env.get("PGUSER") or "").strip()
    if not user:
        raise AuditBlocked("project_ref_missing")
    if "." in user:
        ref = user.split(".", 1)[1].strip()
        if not ref:
            raise AuditBlocked("project_ref_missing")
        return ref
    return user


def verify_project_identity(db: Any, expected_sha256: str) -> str:
    """Verify full 64-hex SHA-256 of the project ref using constant-time comparison."""
    if not re.fullmatch(r"[0-9a-fA-F]{64}", expected_sha256 or ""):
        raise AuditBlocked("expected_project_sha256_missing_or_invalid")
    got = hashlib.sha256(project_ref_from_db(db).encode()).hexdigest()
    if not hmac.compare_digest(got, expected_sha256.lower()):
        raise AuditBlocked("project_fingerprint_mismatch")
    return got


def _run_psql_readonly(
    dsn: Optional[str],
    sql: str,
    *,
    env: Optional[Dict[str, str]] = None,
    timeout: int = 60,
) -> Tuple[int, str, str]:
    cmd = ["psql"]
    if dsn:
        cmd.append(dsn)
    cmd += ["-X", "-t", "-A", "-v", "ON_ERROR_STOP=1", "-c", sql]
    p = subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=timeout)
    return p.returncode, p.stdout.strip(), p.stderr.strip()


def run_live_audit(
    *,
    dsn: Optional[str] = None,
    env: Optional[Dict[str, str]] = None,
    project_fingerprint_prefix: str = "local/disposable",
    tls_verified: bool = False,
) -> Dict[str, Any]:
    """Execute fail-closed read-only audit using `dsn` or libpq `env` (never prints credentials)."""
    # 1. Verify session is read-only AND write probe is refused
    try:
        probe_rc, probe_out, probe_err = _run_psql_readonly(
            dsn,
            "BEGIN TRANSACTION READ ONLY; SHOW transaction_read_only; CREATE TEMP TABLE _pd01_ro_probe(x int); ROLLBACK;",
            env=env,
        )
    except (OSError, subprocess.TimeoutExpired):
        raise AuditBlocked("db_connection_failed")
    err_low = (probe_err or "").lower()
    write_refused = probe_rc != 0 and ("read-only" in err_low or "permission denied" in err_low)
    ro_on = "on" in (probe_out or "").lower().splitlines()
    if not (ro_on and write_refused):
        raise AuditBlocked("read_only_enforcement_failed")

    # 2. Execute single read-only catalogue snapshot query
    snapshot_sql = f"BEGIN TRANSACTION READ ONLY; {_build_probe_sql()} ROLLBACK;"
    try:
        rc, out, err = _run_psql_readonly(dsn, snapshot_sql, env=env)
    except (OSError, subprocess.TimeoutExpired):
        raise AuditBlocked("db_connection_failed")
    if rc != 0 or not out:
        raise AuditBlocked("catalogue_query_failed")
    # Strip BEGIN/ROLLBACK lines if psql echoes them
    json_line = next((ln for ln in out.splitlines() if ln.strip().startswith("{")), "")
    if not json_line:
        raise AuditBlocked("catalogue_json_missing")
    payload = json.loads(json_line)

    meta = {
        "project_fingerprint_prefix": project_fingerprint_prefix,
        "server_version": payload.get("server_version"),
        "db_role": payload.get("db_role"),
        "tls_verified": tls_verified,
        "read_only_confirmed": payload.get("transaction_read_only") == "on",
        "write_probe_refused": True,
    }
    return evaluate_snapshot(
        meta=meta,
        probe_results=payload.get("migrations") or {},
        proposed_present=payload.get("proposed") or {},
    )


def render_markdown(report: Dict[str, Any]) -> str:
    m = report["meta"]
    lines = [
        "# PD-01 — Production Read-Only Migration Audit Report",
        "",
        f"- **Timestamp (UTC):** `{report['timestamp_utc']}`",
        f"- **Conclusion:** **`{report['conclusion']}`**",
        f"- **Project fingerprint prefix:** `{m.get('project_fingerprint_prefix')}`",
        f"- **PostgreSQL version:** `{m.get('server_version')}`",
        f"- **Database role:** `{m.get('db_role')}`",
        f"- **TLS verified:** `{m.get('tls_verified')}`",
        f"- **Read-only confirmed / write probe refused:** `{m.get('read_only_confirmed')}` / `{m.get('write_probe_refused')}`",
        "",
        "## Migration Status Matrix",
        "",
        "| ID | Scope | Status | File | Missing / Unverified |",
        "|---|---|---|---|---|",
    ]
    for row in report["migrations"]:
        gaps = ", ".join(row["missing_objects"] + [f"?{x}" for x in row["unverified_objects"]]) or "—"
        lines.append(f"| `{row['id']}` | `{row['scope']}` | **`{row['status']}`** | `{row['file']}` | {gaps} |")
    lines += [
        "",
        "## Proposed Admin 2.0 Objects (045–047 — must be absent)",
        "",
        f"- Unexpected objects present: `{report['unexpected_045_047_objects'] or 'none'}`",
        f"- Blockers: `{report['blockers'] or 'none'}`",
        "",
    ]
    return "\n".join(lines)


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", required=True, help="Output directory for audit.json and audit.md")
    ap.add_argument("--expect-project-sha256", default="")
    ap.add_argument("--dsn", default="", help="Optional disposable/local DSN (requires --allow-local)")
    ap.add_argument("--allow-local", action="store_true")
    a = ap.parse_args(argv)

    out_dir = Path(a.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    try:
        if a.dsn:
            if not a.allow_local:
                raise AuditBlocked("local_dsn_requires_allow_local")
            report = run_live_audit(dsn=a.dsn, project_fingerprint_prefix="local/disposable", tls_verified=False)
        else:
            if not re.fullmatch(r"[0-9a-fA-F]{64}", a.expect_project_sha256 or ""):
                raise AuditBlocked("expected_project_sha256_missing_or_invalid")
            from tools import prod_migrate  # noqa: PLC0415

            raw_url = os.environ.get("VOCABIST_PROD_DB_URL", "").strip()
            if not raw_url:
                raise AuditBlocked("production_db_url_not_configured")
            try:
                db = prod_migrate.Db(allow_local=False)
            except prod_migrate.Stop:
                raise AuditBlocked("production_db_connection_invalid")
            try:
                if db.env.get("PGSSLMODE") != "verify-full":
                    raise AuditBlocked("tls_verify_full_required")
                fp = verify_project_identity(db, a.expect_project_sha256)
                report = run_live_audit(
                    dsn=None,
                    env=db.env,
                    project_fingerprint_prefix=fp[:8],
                    tls_verified=True,
                )
            finally:
                db.close()
    except AuditBlocked as exc:
        blocked = {
            "audit": "PD-01",
            "timestamp_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "conclusion": "BLOCKED",
            "blocker": str(exc),
        }
        (out_dir / "audit.json").write_text(json.dumps(blocked, indent=2) + "\n", encoding="utf-8")
        (out_dir / "audit.md").write_text(f"# PD-01 Audit BLOCKED\n\n- Blocker: `{exc}`\n", encoding="utf-8")
        print(json.dumps(blocked, sort_keys=True))
        return 2

    (out_dir / "audit.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    (out_dir / "audit.md").write_text(render_markdown(report), encoding="utf-8")
    print(json.dumps({"audit": "PD-01", "conclusion": report["conclusion"], "blockers": report["blockers"]}, sort_keys=True))
    return 0 if report["conclusion"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
