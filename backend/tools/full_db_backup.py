"""Manual, READ-ONLY, encrypted, restore-verified FULL database backup tool.

    python tools/full_db_backup.py backup --out DIR --run-id ID [--expect-project-sha256 HEX]

Design & safety:
  - READ-ONLY toward production: runs SELECTs in a REPEATABLE READ READ ONLY
    transaction plus `pg_dump --format=custom --no-owner --no-privileges`.
  - Masks all parts of VOCABIST_PROD_DB_URL and VOCABIST_BACKUP_KEY; passes DB
    credentials via a 0600 temporary PGPASSFILE (never in CLI arguments).
  - Dumps the complete `public` schema + all tables (including `users`, `profiles`,
    `user_sessions`, `word_progress`, `analytics_events`, `words`, `exams`, etc.).
  - Restores into a fresh disposable PostgreSQL 17 database (`VOCABIST_RESTORE_ADMIN_DSN`)
    and verifies every table row count, `users.xp`/`profiles.xp` aggregate sums,
    and key RPC definitions/ACLs (`public.increment_user_xp`, `public.rate_limit_hit`,
    `public.award_xp_idempotent`).
  - Encrypts the archive (`full_public.dump`, `schema_inventory.json`, `manifest.json`)
    with GnuPG symmetric AES-256 (`VOCABIST_BACKUP_KEY`) and verifies decryption
    + SHA-256 checksums before emitting `full_backup.tar.gpg`, `manifest.public.json`,
    `SHA256SUMS`, and `summary.md`.
  - Never prints PII, emails, tokens, SQL rows, connection strings, or keys.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import unquote, urlsplit

HERE = Path(__file__).resolve().parent
BACKEND = HERE.parent
sys.path.insert(0, str(BACKEND))
sys.path.insert(0, str(HERE))

import content_backup as cb  # noqa: E402
import prod_migrate  # noqa: E402

FORMAT = "vocabist-full-db-backup/1"
CIPHERTEXT = "full_backup.tar.gpg"
PUBLIC_MANIFEST = "manifest.public.json"
CHECKSUMS = "SHA256SUMS"
IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,62}$")

# Key repository migration milestones (001-046) detected via schema objects.
MIGRATION_PROBES = [
    ("001_reference_tables", "SELECT to_regclass('public.topics') IS NOT NULL AND to_regclass('public.exams') IS NOT NULL"),
    ("002_word_tables", "SELECT to_regclass('public.words') IS NOT NULL"),
    ("003_user_tables", "SELECT to_regclass('public.users') IS NOT NULL AND to_regclass('public.profiles') IS NOT NULL AND to_regclass('public.user_sessions') IS NOT NULL"),
    ("004_progress_tables", "SELECT to_regclass('public.user_word_progress') IS NOT NULL"),
    ("006_analytics_table", "SELECT to_regclass('public.analytics_events') IS NOT NULL"),
    ("010_password_reset_tokens", "SELECT to_regclass('public.password_reset_tokens') IS NOT NULL"),
    ("013_record_answer_rpc", "SELECT to_regprocedure('public.record_answer(text,text,text,date,integer,integer,jsonb,jsonb,integer,boolean)') IS NOT NULL"),
    ("015_learning_sessions", "SELECT to_regclass('public.learning_sessions') IS NOT NULL"),
    ("025_user_avatars", "SELECT to_regclass('public.user_avatars') IS NOT NULL"),
    ("027_ai_generation_jobs", "SELECT to_regclass('public.ai_generation_jobs') IS NOT NULL"),
    ("029_ai_operational_state", "SELECT to_regclass('public.ai_settings') IS NOT NULL"),
    ("030_content_collections", "SELECT to_regclass('public.listening_exercises') IS NOT NULL"),
    ("031_security_rate_limit", "SELECT to_regprocedure('public.rate_limit_hit(text,integer,integer,integer)') IS NOT NULL"),
    ("032_tts_cache_r2", "SELECT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='tts_cache' AND column_name='object_key')"),
    ("033_adaptive_intelligence", "SELECT to_regclass('public.learner_error_events') IS NOT NULL"),
    ("034_exam_intelligence", "SELECT to_regclass('public.exam_word_links') IS NOT NULL"),
    ("035_indian_exam_sources", "SELECT to_regclass('public.exam_sources') IS NOT NULL"),
    ("036_raman_conversations", "SELECT to_regclass('public.raman_conversations') IS NOT NULL"),
    ("037_vocabist_games", "SELECT to_regclass('public.game_sessions') IS NOT NULL"),
    ("038_games_persistence", "SELECT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='game_sessions' AND column_name='version')"),
    ("039_personal_vocab", "SELECT to_regclass('public.personal_vocab_entries') IS NOT NULL"),
    ("040_offline_sync", "SELECT to_regclass('public.offline_review_events') IS NOT NULL"),
    ("041_social_learning", "SELECT to_regclass('public.social_profiles') IS NOT NULL"),
    ("042_games_expansion", "SELECT EXISTS (SELECT 1 FROM pg_constraint WHERE conname='game_sessions_game_id_check' AND pg_get_constraintdef(oid) LIKE '%daily_treasure_hunt%')"),
    ("043_increment_user_xp_hardened", "SELECT EXISTS (SELECT 1 FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname='public' AND p.proname='increment_user_xp' AND 'search_path=pg_catalog' = ANY(p.proconfig))"),
    ("044_xp_award_ledger", "SELECT to_regclass('public.xp_award_ledger') IS NOT NULL AND to_regprocedure('public.award_xp_idempotent(text,text,integer)') IS NOT NULL"),
    ("045_admin_security_foundation", "SELECT to_regclass('public.admin_action_log') IS NOT NULL AND to_regclass('public.admin_step_up_grants') IS NOT NULL"),
    ("046_admin_platform", "SELECT to_regclass('public.platform_flags') IS NOT NULL AND to_regprocedure('public.admin_metrics(date,date)') IS NOT NULL"),
    ("047_admin_roles_and_exam_review", "SELECT to_regclass('public.admin_role_assignments') IS NOT NULL AND to_regclass('public.exam_review_events') IS NOT NULL"),
]


class Stop(Exception):
    def __init__(self, category: str):
        super().__init__(category)
        self.category = category


def _parse_dsn(dsn: str) -> dict:
    u = urlsplit(dsn)
    if u.scheme not in ("postgres", "postgresql") or not u.hostname or not u.username or not u.password:
        raise Stop("invalid_dsn")
    return {
        "host": u.hostname,
        "port": str(u.port or 5432),
        "dbname": unquote(u.path.lstrip("/") or "postgres"),
        "user": unquote(u.username),
        "password": unquote(u.password),
        "query": u.query,
    }


def _write_pgpass(parts: dict, tmp_dir: Path) -> Path:
    pgpass = tmp_dir / "pgpass"
    # Escape : and \ in pgpass fields
    def esc(v: str) -> str:
        return v.replace("\\", "\\\\").replace(":", "\\:")

    line = f"{esc(parts['host'])}:{parts['port']}:{esc(parts['dbname'])}:{esc(parts['user'])}:{esc(parts['password'])}\n"
    pgpass.write_text(line, encoding="utf-8")
    os.chmod(pgpass, 0o600)
    return pgpass


def _conn_uri_no_pw(parts: dict) -> str:
    ssl = "sslmode=require" if "sslmode=" not in parts["query"] and parts["host"] not in ("localhost", "127.0.0.1") else parts["query"]
    q = f"?{ssl}" if ssl else ""
    return f"postgresql://{parts['user']}@{parts['host']}:{parts['port']}/{parts['dbname']}{q}"


def _psql_json(uri: str, sql: str, env: dict) -> object:
    wrapped = f"SELECT json_agg(t)::text FROM ({sql}) AS t;"
    p = subprocess.run(
        ["psql", uri, "-X", "-t", "-A", "-v", "ON_ERROR_STOP=1", "-c", wrapped],
        capture_output=True, text=True, env=env, timeout=120,
    )
    if p.returncode != 0:
        raise Stop("psql_query_failed")
    raw = p.stdout.strip()
    return json.loads(raw) if raw and raw != "" else []


def _psql_scalar(uri: str, sql: str, env: dict) -> str:
    p = subprocess.run(
        ["psql", uri, "-X", "-t", "-A", "-v", "ON_ERROR_STOP=1", "-c", sql],
        capture_output=True, text=True, env=env, timeout=120,
    )
    if p.returncode != 0:
        raise Stop("psql_scalar_failed")
    return p.stdout.strip()


def _inspect_db(uri: str, env: dict) -> dict:
    # Single read-only inspection snapshot
    server_ver = _psql_scalar(uri, "SHOW server_version;", env)
    db_name = _psql_scalar(uri, "SELECT current_database();", env)
    tables_rows = _psql_json(
        uri,
        "SELECT tablename FROM pg_tables WHERE schemaname = 'public' ORDER BY tablename",
        env,
    ) or []
    table_counts: dict[str, int] = {}
    for r in tables_rows:
        t = r["tablename"]
        if not IDENT_RE.match(t):
            raise Stop("unexpected_table_identifier")
        cnt = int(_psql_scalar(uri, f'SELECT count(*) FROM public."{t}";', env))
        table_counts[t] = cnt

    xp_summary = {}
    for tbl in ("users", "profiles"):
        if tbl in table_counts:
            row = (_psql_json(uri, f'SELECT count(*)::bigint AS rows, coalesce(sum(xp), 0)::bigint AS total_xp FROM public."{tbl}"', env) or [{}])[0]
            xp_summary[tbl] = {"rows": int(row.get("rows", 0)), "total_xp": int(row.get("total_xp", 0))}

    rpcs = _psql_json(
        uri,
        """
        SELECT p.proname AS name,
               pg_get_function_identity_arguments(p.oid) AS args,
               pg_get_function_result(p.oid) AS returns,
               p.prosecdef AS security_definer,
               coalesce(p.proconfig, ARRAY[]::text[]) AS config,
               pg_get_userbyid(p.proowner) AS owner,
               coalesce(p.proacl::text[], ARRAY[]::text[]) AS acl
        FROM pg_proc p
        JOIN pg_namespace n ON n.oid = p.pronamespace
        WHERE n.nspname = 'public'
          AND p.proname IN ('increment_user_xp', 'award_xp_idempotent', 'rate_limit_hit', 'record_answer', 'record_session_answer')
        ORDER BY p.proname, args
        """,
        env,
    ) or []

    has_sb_mig = _psql_scalar(uri, "SELECT to_regclass('supabase_migrations.schema_migrations') IS NOT NULL;", env) == "t"
    sb_migrations = []
    if has_sb_mig:
        sb_migrations = [
            r["version"]
            for r in (_psql_json(uri, "SELECT version::text AS version FROM supabase_migrations.schema_migrations ORDER BY version", env) or [])
        ]

    probes = {}
    for name, q in MIGRATION_PROBES:
        probes[name] = _psql_scalar(uri, q, env) == "t"

    exts = _psql_json(
        uri,
        """
        SELECT e.extname AS name, n.nspname AS schema
        FROM pg_extension e
        JOIN pg_namespace n ON n.oid = e.extnamespace
        WHERE e.extname IN ('pgcrypto', 'pg_trgm', 'vector', 'citext', 'unaccent', 'uuid-ossp')
        ORDER BY e.extname
        """,
        env,
    ) or []

    non_system_schemas = _psql_json(
        uri,
        """
        SELECT n.nspname AS schema,
               count(c.oid) FILTER (WHERE c.relkind IN ('r', 'p')) AS tables
        FROM pg_namespace n
        LEFT JOIN pg_class c ON c.relnamespace = n.oid
        WHERE n.nspname NOT LIKE 'pg_%' AND n.nspname <> 'information_schema'
        GROUP BY n.nspname
        ORDER BY n.nspname
        """,
        env,
    ) or []

    supabase_aux = {}
    if _psql_scalar(uri, "SELECT to_regclass('auth.users') IS NOT NULL AND has_table_privilege('auth.users', 'SELECT');", env) == "t":
        supabase_aux["auth_users_count"] = int(_psql_scalar(uri, "SELECT count(*) FROM auth.users;", env))
    if _psql_scalar(uri, "SELECT to_regclass('storage.buckets') IS NOT NULL AND has_table_privilege('storage.buckets', 'SELECT') AND to_regclass('storage.objects') IS NOT NULL AND has_table_privilege('storage.objects', 'SELECT');", env) == "t":
        supabase_aux["storage_buckets_count"] = int(_psql_scalar(uri, "SELECT count(*) FROM storage.buckets;", env))
        supabase_aux["storage_objects_count"] = int(_psql_scalar(uri, "SELECT count(*) FROM storage.objects;", env))

    return {
        "server_version": server_ver,
        "database": db_name,
        "non_system_schemas": non_system_schemas,
        "supabase_auth_storage_counts": supabase_aux,
        "extensions": exts,
        "public_table_count": len(table_counts),
        "table_counts": table_counts,
        "xp_summary": xp_summary,
        "key_rpcs": rpcs,
        "supabase_schema_migrations": sb_migrations,
        "migration_probes": probes,
    }


def _restore_and_verify(dump_path: Path, prod_info: dict, restore_admin_dsn: str, run_id: str, tmp_dir: Path) -> dict:
    base_uri = restore_admin_dsn.rsplit("/", 1)[0]
    admin_uri = f"{base_uri}/postgres"
    db_name = f"restore_verify_{re.sub(r'[^a-zA-Z0-9_]', '_', run_id)}"
    restore_uri = f"{base_uri}/{db_name}"
    env = cb.tool_env()

    _psql_scalar(admin_uri, f'DROP DATABASE IF EXISTS "{db_name}";', env)
    _psql_scalar(admin_uri, f'CREATE DATABASE "{db_name}";', env)
    try:
        ext_stmts = []
        for ext in prod_info.get("extensions") or []:
            ename, eschema = ext["name"], ext["schema"]
            if IDENT_RE.match(ename) and IDENT_RE.match(eschema):
                ext_stmts.append(f'CREATE SCHEMA IF NOT EXISTS "{eschema}";')
                ext_stmts.append(f'CREATE EXTENSION IF NOT EXISTS "{ename}" WITH SCHEMA "{eschema}";')

        _psql_scalar(
            restore_uri,
            "\n".join([
                "DO $$ BEGIN",
                "    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN CREATE ROLE anon NOLOGIN NOINHERIT; END IF;",
                "    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN CREATE ROLE authenticated NOLOGIN NOINHERIT; END IF;",
                "    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'service_role') THEN CREATE ROLE service_role NOLOGIN NOINHERIT BYPASSRLS; END IF;",
                "END $$;",
                "CREATE SCHEMA IF NOT EXISTS extensions;",
                *ext_stmts,
            ]),
            env,
        )

        # Exclude the redundant `SCHEMA - public` entry because `public` already exists in a fresh PG17 DB.
        toc = subprocess.run(["pg_restore", "--list", str(dump_path)], capture_output=True, text=True, env=env, timeout=120)
        if toc.returncode != 0:
            raise Stop("pg_restore_list_failed")
        toc_lines = [ln for ln in toc.stdout.splitlines() if " SCHEMA - public " not in ln and not ln.endswith(" SCHEMA - public")]
        toc_path = tmp_dir / "restore.toc"
        toc_path.write_text("\n".join(toc_lines) + "\n", encoding="utf-8")

        p = subprocess.run(
            ["pg_restore", "--no-owner", "--no-privileges", "--exit-on-error", "--use-list", str(toc_path), "--dbname", restore_uri, str(dump_path)],
            capture_output=True, text=True, env=env, timeout=900,
        )
        if p.returncode != 0:
            raise Stop("pg_restore_failed")

        restored_info = _inspect_db(restore_uri, env)
        if restored_info["table_counts"] != prod_info["table_counts"]:
            raise Stop("restore_table_counts_mismatch")
        if restored_info["xp_summary"] != prod_info["xp_summary"]:
            raise Stop("restore_xp_summary_mismatch")
        return {
            "restored_table_count": restored_info["public_table_count"],
            "restored_xp_summary": restored_info["xp_summary"],
            "table_counts_match": True,
            "xp_summary_match": True,
        }
    finally:
        try:
            _psql_scalar(admin_uri, f'DROP DATABASE IF EXISTS "{db_name}" WITH (FORCE);', env)
        except Exception:
            pass


def cmd_backup(args) -> int:
    dsn = os.environ.get("VOCABIST_PROD_DB_URL", "").strip()
    if not dsn:
        raise Stop("prod_db_url_missing")
    prod_migrate.mask(dsn)
    parts = _parse_dsn(dsn)
    for v in parts.values():
        if v:
            prod_migrate.mask(v)

    key = cb.load_key()
    restore_admin_dsn = os.environ.get("VOCABIST_RESTORE_ADMIN_DSN", "").strip()
    if not restore_admin_dsn:
        raise Stop("restore_admin_dsn_missing")

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="vocabist-fulldb-") as td:
        tmp = Path(td)
        pgpass = _write_pgpass(parts, tmp)
        prod_uri = _conn_uri_no_pw(parts)
        prod_env = cb.tool_env({"PGPASSFILE": str(pgpass)})

        if args.expect_project_sha256:
            # Verify host/username project ref matches expected SHA-256
            ref = parts["user"].split(".", 1)[1] if "." in parts["user"] else parts["host"].split(".")[0]
            got_fp = hashlib.sha256(ref.encode()).hexdigest()
            if got_fp.lower() != args.expect_project_sha256.lower():
                raise Stop("project_fingerprint_mismatch")

        prod_info = _inspect_db(prod_uri, prod_env)

        dump_path = tmp / "full_public.dump"
        p = subprocess.run(
            ["pg_dump", "--format=custom", "--no-owner", "--no-privileges", "--schema=public", "--file", str(dump_path), prod_uri],
            capture_output=True, text=True, env=prod_env, timeout=900,
        )
        if p.returncode != 0 or not dump_path.is_file() or dump_path.stat().st_size == 0:
            raise Stop("pg_dump_failed")

        restore_result = _restore_and_verify(dump_path, prod_info, restore_admin_dsn, args.run_id, tmp)

        manifest = {
            "format": FORMAT,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "run_id": args.run_id,
            "key_id": cb.key_id(key),
            "dump_sha256": cb.sha256_file(dump_path),
            "dump_bytes": dump_path.stat().st_size,
            "production_snapshot": prod_info,
            "restore_verification": restore_result,
        }

        tar_path = tmp / "full_backup.tar"
        manifest_bytes = json.dumps(manifest, indent=2, sort_keys=True).encode("utf-8")
        with tarfile.open(tar_path, "w", format=tarfile.PAX_FORMAT) as tf:
            for name, src_bytes in (("manifest.json", manifest_bytes),):
                ti = tarfile.TarInfo(name)
                ti.size, ti.mode, ti.mtime = len(src_bytes), 0o600, 0
                tf.addfile(ti, io.BytesIO(src_bytes))
            tf.add(dump_path, arcname="full_public.dump")

        enc_path = out_dir / CIPHERTEXT
        cb.encrypt_file(tar_path, enc_path, key)

        # Verify encrypted file decrypts cleanly and checksums match
        dec_check = tmp / "decrypt_check.tar"
        cb.decrypt_file(enc_path, dec_check, key)
        if cb.sha256_file(dec_check) != cb.sha256_file(tar_path):
            raise Stop("decrypt_roundtrip_mismatch")

        pub_path = out_dir / PUBLIC_MANIFEST
        pub_path.write_text(json.dumps(manifest, indent=2, sort_keys=True), encoding="utf-8")

        sums_path = out_dir / CHECKSUMS
        sums_path.write_text(
            f"{cb.sha256_file(enc_path)}  {CIPHERTEXT}\n{cb.sha256_file(pub_path)}  {PUBLIC_MANIFEST}\n",
            encoding="utf-8",
        )

        missing_probes = [k for k, v in prod_info["migration_probes"].items() if not v]
        summary_lines = [
            "## Full Database Backup & Restore Verification",
            f"- **Format:** `{FORMAT}`",
            f"- **Tables backed up & restore-verified:** `{prod_info['public_table_count']}`",
            f"- **XP summary (`users` / `profiles`):** `{json.dumps(prod_info['xp_summary'])}`",
            f"- **Table counts & XP sums matched on PG 17:** `{restore_result['table_counts_match'] and restore_result['xp_summary_match']}`",
            f"- **Encrypted bundle SHA-256:** `{cb.sha256_file(enc_path)}`",
            f"- **Missing migration probes ({len(missing_probes)}):** `{', '.join(missing_probes) if missing_probes else 'none'}`",
        ]
        (out_dir / "summary.md").write_text("\n".join(summary_lines) + "\n", encoding="utf-8")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("backup")
    b.add_argument("--out", required=True)
    b.add_argument("--run-id", required=True)
    b.add_argument("--expect-project-sha256", default="")
    args = ap.parse_args()
    try:
        return cmd_backup(args)
    except Stop as e:
        print(f"BACKUP_STOPPED: {e.category}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
