"""Independent, encrypted, restore-verified backup of the content-import target tables.

    python tools/content_backup.py backup  --out DIR --expect-project-sha256 HEX --run-id ID
    python tools/content_backup.py verify  --bundle F --manifest F --expect-project-sha256 HEX [--max-age-hours 24]
    python tools/content_backup.py decrypt --bundle F --out DIR            (owner, offline)
    python tools/content_backup.py run-evidence --run-json F --artifacts-json F --run-id ID --repo O/R

READ-ONLY toward production: the only statements sent to the production database are SELECTs in
one REPEATABLE READ READ ONLY transaction, plus pg_dump (itself read-only). It never writes,
and the production connection is used by `backup` only.

What is backed up (narrow on purpose; no learner table is read or dumped):
  public.scenarios, public.word_comparisons, public.content_audit_log, with schema (columns,
  defaults, constraints, indexes, triggers, RLS flag and policies, grants), the audit log's
  sequence, and the three status functions that write them (set_scenario_status,
  set_comparison_status, set_word_status). One pg_dump custom-format archive taken on an exported
  snapshot, plus a catalog description and row digests taken in that same snapshot.

Bundle (a tar, then GnuPG symmetric AES-256 with a random 256-bit passphrase held in the
GitHub environment secret VOCABIST_BACKUP_KEY and kept offline by the owner):
  manifest.json, catalog.json, functions.sql, content.dump

A backup counts as verified only after verify_bundle() passes on the ENCRYPTED file: checksum,
decrypt, member hashes, project identity, freshness, repository versions, then a restore into a
disposable local PostgreSQL database that is created and dropped here, with the catalog, row
counts, row digests and sequence compared with what the snapshot recorded. The restore never
reads the production URL.

Public output: fixed categories and aggregate counts only. No row, id, title, SQL, database
message, connection detail or key is printed, written to a summary or placed in an artifact.
"""
from __future__ import annotations

import argparse
import hashlib
import hmac
import io
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import tarfile
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import unquote, urlsplit

HERE = Path(__file__).resolve().parent
BACKEND = HERE.parent
sys.path.insert(0, str(BACKEND))
sys.path.insert(0, str(HERE))

import library_import as ro  # noqa: E402  (error_category only)
from content_batches import LIBRARY_VERSION  # noqa: E402

# Format 2 (Track B): adds the word content (words, topics) and, once migration 030 is applied,
# the listening and Listen and Repeat tables. Format 1 bundles are refused (manifest_invalid).
FORMAT = "vocabist-content-backup/2"
CORE_TABLES = ("scenarios", "word_comparisons", "content_audit_log")
WORD_TABLES = ("topics", "words")
REQUIRED_TABLES = CORE_TABLES + WORD_TABLES
OPTIONAL_TABLES = ("listening_exercises", "pronunciation_drills")          # migration 030
KNOWN_TABLES = REQUIRED_TABLES + OPTIONAL_TABLES
TABLES = REQUIRED_TABLES
SEQUENCES = ("content_audit_log_id_seq",)
# set_updated_at is the BEFORE UPDATE trigger function of public.words (migration 007)
REQUIRED_FUNCTIONS = ("set_scenario_status", "set_comparison_status", "set_word_status", "set_updated_at")
OPTIONAL_FUNCTIONS = {"listening_exercises": "set_listening_status", "pronunciation_drills": "set_drill_status"}
FUNCTIONS = REQUIRED_FUNCTIONS
# extensions a covered index or column may depend on (pg_trgm: the words trigram indexes); the
# restore recreates each in the same schema as in production, or the catalog would differ
EXTENSIONS_ALLOWED = ("pg_trgm", "vector", "pgcrypto", "citext", "unaccent", "uuid-ossp")
EXT_SCHEMA_RE = re.compile(r"[a-z_][a-z0-9_]{0,62}")


def coverage_for(present) -> tuple:
    """(tables, functions) a backup covers, given the KNOWN tables present in the source."""
    present = set(present)
    tables = REQUIRED_TABLES + tuple(t for t in OPTIONAL_TABLES if t in present)
    functions = REQUIRED_FUNCTIONS + tuple(OPTIONAL_FUNCTIONS[t] for t in OPTIONAL_TABLES if t in present)
    return tables, functions
MEMBERS = ("manifest.json", "catalog.json", "functions.sql", "content.dump")
CIPHERTEXT, PUBLIC_MANIFEST, CHECKSUMS = "backup.tar.gpg", "manifest.public.json", "SHA256SUMS"
LIB_FILTER = {"scenarios": "id LIKE 'lib-%'", "word_comparisons": "id LIKE 'lib-%'",
              "content_audit_log": "details->>'source' = 'prod-content-write'"}
# migrations that define the covered objects (a changed file means a different schema version)
MIGRATION_PREFIXES = ("001_", "002_", "007_", "018_", "021_", "022_", "023_", "026_", "030_")
ROLE_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,62}")
MAX_MEMBER_BYTES = 512 * 1024 * 1024
DEFAULT_MAX_AGE_HOURS = 24
SKEW = timedelta(minutes=5)


class Stop(Exception):
    """A failed check. `category` is a fixed word: the only text that reaches a log."""

    def __init__(self, category: str):
        super().__init__(category)
        self.category = category


# ------------------------------------------------------------------ small helpers
def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def canonical(obj) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def _mask(value: str) -> None:
    import prod_migrate
    prod_migrate.mask(value)


def tool_env(extra: dict | None = None) -> dict:
    """A minimal environment for helper processes: no PG*, no database URL, no key."""
    env = {k: os.environ[k] for k in ("PATH", "LANG", "LC_ALL", "TMPDIR") if k in os.environ}
    env.update({"LC_ALL": "C", "PGTZ": "UTC", "PGCLIENTENCODING": "UTF8", "PGCONNECT_TIMEOUT": "20"})
    env.update(extra or {})
    return env


def run(cmd, *, env, stdin=None, timeout=900):
    return subprocess.run(cmd, input=stdin, capture_output=True, text=True, env=env, timeout=timeout)


def major(version_text: str) -> int:
    m = re.search(r"(\d+)(?:\.\d+)*", version_text or "")
    return int(m.group(1)) if m else 0


def client_major(binary: str) -> int:
    try:
        p = run([binary, "--version"], env=tool_env())
    except (OSError, subprocess.SubprocessError):
        raise Stop(f"{binary}_not_installed")
    return major(p.stdout)


def migration_hashes() -> dict:
    out = {}
    for prefix in MIGRATION_PREFIXES:
        found = sorted(p for d in (BACKEND / "migrations", BACKEND / "migrations" / "proposed")
                       for p in d.glob(f"{prefix}*.sql") if "rollback" not in p.name)
        if len(found) != 1:
            raise Stop("migration_files_unexpected")
        out[found[0].name] = sha256_file(found[0])
    return out


# ------------------------------------------------------------------ key and encryption
def load_key(key_file: str | None = None) -> str:
    raw = Path(key_file).read_text() if key_file else os.environ.get("VOCABIST_BACKUP_KEY", "")
    key = raw.strip()
    if len(key) < 43 or len(set(key)) < 12:        # 32 random bytes in base64 are 44 characters
        raise Stop("encryption_key_missing_or_weak")
    _mask(key)
    return key


def key_id(key: str) -> str:
    return hashlib.sha256(b"vocabist-content-backup-key-id\0" + key.encode()).hexdigest()[:12]


def _gpg(args: list, key: str) -> subprocess.CompletedProcess:
    home = Path(tempfile.mkdtemp(prefix="vocabist-gpg-"))
    os.chmod(home, 0o700)
    try:
        cmd = ["gpg", "--homedir", str(home), "--batch", "--yes", "--no-tty", "--quiet",
               "--pinentry-mode", "loopback", "--passphrase-fd", "0", "--no-symkey-cache", *args]
        try:
            return subprocess.run(cmd, input=key.encode(), capture_output=True, env=tool_env(), timeout=300)
        except (OSError, subprocess.SubprocessError):
            raise Stop("gpg_not_available")
    finally:
        try:                                   # stop an agent gpg may have started for this throw-away home
            subprocess.run(["gpgconf", "--homedir", str(home), "--kill", "gpg-agent"], capture_output=True, env=tool_env(), timeout=30)
        except (OSError, subprocess.SubprocessError):
            pass
        shutil.rmtree(home, ignore_errors=True)


def encrypt_file(src: Path, dst: Path, key: str) -> None:
    p = _gpg(["--symmetric", "--cipher-algo", "AES256", "--s2k-mode", "3", "--s2k-digest-algo", "SHA512",
              "--s2k-count", "65011712", "--compress-algo", "none", "-o", str(dst), str(src)], key)
    if p.returncode != 0 or not dst.is_file() or dst.stat().st_size == 0:
        raise Stop("encryption_failed")


def decrypt_file(src: Path, dst: Path, key: str) -> None:
    p = _gpg(["--decrypt", "-o", str(dst), str(src)], key)
    if p.returncode != 0 or not dst.is_file():
        dst.unlink(missing_ok=True)
        raise Stop("decryption_failed")


# ------------------------------------------------------------------ bundle (tar)
def write_bundle(path: Path, members: dict) -> None:
    with tarfile.open(path, "w", format=tarfile.PAX_FORMAT) as tf:
        for name in MEMBERS:
            data = members[name]
            ti = tarfile.TarInfo(name)
            ti.size, ti.mode, ti.mtime = len(data), 0o600, 0
            tf.addfile(ti, io.BytesIO(data))


def read_bundle(path: Path) -> dict:
    """Exactly the four members, regular files, bounded size; nothing is ever extracted to a path."""
    out: dict = {}
    try:
        with tarfile.open(path, "r") as tf:
            for ti in tf:
                if ti.name not in MEMBERS or not ti.isreg() or ti.name in out or ti.size > MAX_MEMBER_BYTES:
                    raise Stop("bundle_malformed")
                out[ti.name] = tf.extractfile(ti).read()
    except (tarfile.TarError, OSError, EOFError):
        raise Stop("bundle_malformed")
    if set(out) != set(MEMBERS):
        raise Stop("incomplete_backup")
    return out


# ------------------------------------------------------------------ catalog SQL (run on source and on the restore)
def _lit(names) -> str:
    for n in names:
        if not ROLE_RE.fullmatch(n):
            raise Stop("internal_bad_role_name")
    return "ARRAY[" + ", ".join(f"'{n}'" for n in names) + "]::text[]"


def _grants(acl: str, owner: str, excl: str) -> str:
    return (f"(SELECT coalesce(jsonb_agg(jsonb_build_array(g.grantee, g.priv) ORDER BY g.grantee, g.priv), '[]'::jsonb) FROM ("
            f"SELECT CASE WHEN x.grantee = 0 THEN 'PUBLIC' ELSE (SELECT rolname FROM pg_roles WHERE oid = x.grantee) END AS grantee, "
            f"x.privilege_type AS priv FROM aclexplode({acl}) x WHERE x.grantee <> {owner}) g "
            f"WHERE g.grantee <> ALL ({excl}))")


def catalog_sql(exclude_roles=(), tables=REQUIRED_TABLES, functions=REQUIRED_FUNCTIONS) -> str:
    """One JSON value describing every covered object. Roles in exclude_roles (the source's owner
    names, when checking a restore that is owned by someone else) are left out of the grants.
    Run with search_path = pg_catalog on both sides, so every name is printed schema-qualified."""
    excl = _lit(exclude_roles)
    names = _lit([*tables, *SEQUENCES])
    rels = _lit(tables)
    funcs = _lit(functions)
    return f"""SELECT jsonb_build_object(
 'objects', (SELECT coalesce(jsonb_object_agg(c.relname, jsonb_build_object(
    'kind', c.relkind::text, 'rls', c.relrowsecurity, 'force_rls', c.relforcerowsecurity,
    'columns', (SELECT coalesce(jsonb_agg(jsonb_build_array(a.attname, format_type(a.atttypid, a.atttypmod), a.attnotnull,
                  pg_get_expr(d.adbin, d.adrelid), a.attidentity::text, a.attgenerated::text) ORDER BY a.attnum), '[]'::jsonb)
                FROM pg_attribute a LEFT JOIN pg_attrdef d ON d.adrelid = a.attrelid AND d.adnum = a.attnum
                WHERE a.attrelid = c.oid AND a.attnum > 0 AND NOT a.attisdropped),
    'constraints', (SELECT coalesce(jsonb_agg(jsonb_build_array(k.conname, k.contype::text, k.convalidated,
                  pg_get_constraintdef(k.oid)) ORDER BY k.conname), '[]'::jsonb) FROM pg_constraint k WHERE k.conrelid = c.oid),
    'indexes', (SELECT coalesce(jsonb_agg(jsonb_build_array(pg_get_indexdef(i.indexrelid), i.indisvalid, i.indisunique,
                  i.indisprimary) ORDER BY pg_get_indexdef(i.indexrelid)), '[]'::jsonb) FROM pg_index i WHERE i.indrelid = c.oid),
    'triggers', (SELECT coalesce(jsonb_agg(pg_get_triggerdef(t.oid) ORDER BY t.tgname), '[]'::jsonb)
                FROM pg_trigger t WHERE t.tgrelid = c.oid AND NOT t.tgisinternal),
    'policies', (SELECT coalesce(jsonb_agg(jsonb_build_array(p.polname, p.polcmd::text, pg_get_expr(p.polqual, p.polrelid),
                  pg_get_expr(p.polwithcheck, p.polrelid), to_jsonb(ARRAY(SELECT CASE WHEN r = 0 THEN 'PUBLIC'
                  ELSE (SELECT rolname FROM pg_roles WHERE oid = r) END FROM unnest(p.polroles) r ORDER BY 1)))
                  ORDER BY p.polname), '[]'::jsonb) FROM pg_policy p WHERE p.polrelid = c.oid),
    'grants', {_grants('c.relacl', 'c.relowner', excl)}
  )), '{{}}'::jsonb) FROM pg_class c WHERE c.relnamespace = 'public'::regnamespace AND c.relname = ANY ({names})),
 'functions', (SELECT coalesce(jsonb_object_agg(p.proname || '(' || pg_get_function_identity_arguments(p.oid) || ')',
    jsonb_build_object('result', pg_get_function_result(p.oid), 'language', l.lanname, 'secdef', p.prosecdef,
      'volatility', p.provolatile::text, 'config', to_jsonb(p.proconfig),
      'body_sha256', encode(sha256(convert_to(p.prosrc, 'UTF8')), 'hex'),
      'grants', {_grants('p.proacl', 'p.proowner', excl)})), '{{}}'::jsonb)
    FROM pg_proc p JOIN pg_language l ON l.oid = p.prolang
    WHERE p.pronamespace = 'public'::regnamespace AND p.proname = ANY ({funcs})),
 'sequences', (SELECT coalesce(jsonb_object_agg(s.sequencename, jsonb_build_object('type', s.data_type::text,
    'last_value', s.last_value)), '{{}}'::jsonb) FROM pg_sequences s
    WHERE s.schemaname = 'public' AND s.sequencename = ANY ({names})),
 'owners', (SELECT coalesce(jsonb_agg(DISTINCT pg_get_userbyid(c.relowner)), '[]'::jsonb) FROM pg_class c
    WHERE c.relnamespace = 'public'::regnamespace AND c.relname = ANY ({names})),
 'extensions', (SELECT coalesce(jsonb_agg(DISTINCT jsonb_build_array(e.extname, e.extnamespace::regnamespace::text)), '[]'::jsonb)
    FROM pg_extension e JOIN pg_depend d ON d.refclassid = 'pg_extension'::regclass AND d.refobjid = e.oid AND d.deptype = 'e'
    WHERE (d.classid = 'pg_opclass'::regclass AND d.objid IN (
             SELECT unnest(i.indclass::oid[]) FROM pg_index i JOIN pg_class c ON c.oid = i.indrelid
             WHERE c.relnamespace = 'public'::regnamespace AND c.relname = ANY ({rels})))
       OR (d.classid = 'pg_type'::regclass AND d.objid IN (
             SELECT a.atttypid FROM pg_attribute a JOIN pg_class c ON c.oid = a.attrelid
             WHERE c.relnamespace = 'public'::regnamespace AND c.relname = ANY ({rels}) AND a.attnum > 0)))
)::text"""


def digest_sql(tables=REQUIRED_TABLES) -> str:
    """Row count and SHA-256 over every row's JSON, in a fixed order (works for any primary key)."""
    parts = []
    for t in tables:
        if t not in KNOWN_TABLES:
            raise Stop("internal_unknown_table")
        lib = f", 'library_rows', count(*) FILTER (WHERE {LIB_FILTER[t]})" if t in LIB_FILTER else ""
        parts.append(f"'{t}', (SELECT jsonb_build_object('rows', count(*), 'sha256', encode(sha256(convert_to(coalesce("
                     f"string_agg(to_jsonb(x)::text, E'\\n' ORDER BY to_jsonb(x)::text COLLATE \"C\"), ''), 'UTF8')), 'hex'){lib}) "
                     f"FROM public.{t} x)")
    return "SELECT jsonb_build_object(" + ", ".join(parts) + ")::text"


COVERAGE_SQL = ("SELECT coalesce(jsonb_agg(c.relname ORDER BY c.relname), '[]'::jsonb)::text FROM pg_class c "
                f"WHERE c.relnamespace = 'public'::regnamespace AND c.relkind = 'r' AND c.relname = ANY ({_lit(KNOWN_TABLES)})")


def function_defs_sql(functions=REQUIRED_FUNCTIONS) -> str:
    return f"""SELECT coalesce(jsonb_agg(jsonb_build_object('signature', quote_ident(n.nspname) || '.' || quote_ident(p.proname)
  || '(' || pg_get_function_identity_arguments(p.oid) || ')', 'definition', pg_get_functiondef(p.oid),
  'grants', {_grants('p.proacl', 'p.proowner', "ARRAY[]::text[]")}) ORDER BY p.oid), '[]'::jsonb)::text
FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
WHERE p.pronamespace = 'public'::regnamespace AND p.proname = ANY ({_lit(functions)})"""


FUNCTION_DEFS_SQL = function_defs_sql()

SESSION_SQL = ("SET TIME ZONE 'UTC'; SET LOCAL statement_timeout = '120s'; SET LOCAL search_path = pg_catalog; "
               "SELECT jsonb_build_object('server_version_num', current_setting('server_version_num')::int, "
               "'read_only', current_setting('transaction_read_only'), "
               "'created_at', to_char(now() AT TIME ZONE 'UTC', 'YYYY-MM-DD\"T\"HH24:MI:SS\"Z\"'))::text")


def functions_script(defs: list) -> str:
    """Re-creates the functions with their grants in a restored database."""
    out = []
    for f in defs:
        sig = f["signature"]
        if not re.fullmatch(r"[a-z_.\"]+\([A-Za-z0-9_ ,\[\]\"'.()=:]*\)", sig):
            raise Stop("internal_bad_function_signature")
        out.append(f["definition"].rstrip().rstrip(";") + ";")
        if f["grants"]:
            out.append(f"REVOKE ALL ON FUNCTION {sig} FROM PUBLIC;")
            for grantee, priv in f["grants"]:
                if priv != "EXECUTE" or not (grantee == "PUBLIC" or ROLE_RE.fullmatch(grantee)):
                    raise Stop("internal_bad_function_grant")
                out.append(f"GRANT EXECUTE ON FUNCTION {sig} TO {grantee if grantee == 'PUBLIC' else chr(34) + grantee + chr(34)};")
    return "\n".join(out) + "\n"


# ------------------------------------------------------------------ production snapshot (read-only)
NOT_FOR_PRODUCTION_PROCESSES = ("VOCABIST_BACKUP_KEY", "VOCABIST_RESTORE_ADMIN_DSN", "VOCABIST_PROD_DB_URL")


def prod_env(db) -> dict:
    """The libpq environment for psql / pg_dump against production, without the backup key or the
    restore target (prod_migrate.Db copies the rest of the process environment)."""
    return {k: v for k, v in db.env.items() if k not in NOT_FOR_PRODUCTION_PROCESSES}


class Snapshot:
    """One psql process holds a REPEATABLE READ READ ONLY transaction open and exports its snapshot,
    so pg_dump, the catalog and the row digests describe exactly the same state."""

    def __init__(self, db):
        self.db = db
        self.err = tempfile.TemporaryFile()
        self.p = subprocess.Popen(["psql", "-X", "-q", "-At", "-v", "ON_ERROR_STOP=1"], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=self.err, text=True, env=prod_env(db))
        self.send("BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;")
        self.info = json.loads(self.query(SESSION_SQL + ";")[-1])
        if self.info["read_only"] != "on":
            raise Stop("session_not_read_only")
        self.snapshot_id = self.query("SELECT pg_export_snapshot();")[-1]
        if not re.fullmatch(r"[0-9A-F-]{8,64}", self.snapshot_id):
            raise Stop("snapshot_not_exported")

    def send(self, sql: str) -> None:
        try:
            self.p.stdin.write(sql + "\n")
            self.p.stdin.flush()
        except (BrokenPipeError, OSError):
            raise Stop(self._category())

    def query(self, sql: str) -> list:
        token = "END" + secrets.token_hex(8)
        self.send(sql.rstrip().rstrip(";") + f";\n\\echo {token}")
        lines = []
        for line in self.p.stdout:
            line = line.rstrip("\n")
            if line == token:
                return lines
            lines.append(line)
        raise Stop(self._category())

    def _category(self) -> str:
        self.err.seek(0)
        return ro.error_category(self.err.read().decode("utf8", "replace"))

    def close(self) -> None:
        try:
            self.p.stdin.write("ROLLBACK;\n\\q\n")
            self.p.stdin.flush()
        except (BrokenPipeError, OSError, ValueError):
            pass
        try:
            self.p.wait(timeout=30)
        except subprocess.TimeoutExpired:
            self.p.kill()
        self.err.close()


def dump_tables(db, snapshot_id: str, dest: Path, tables=REQUIRED_TABLES) -> None:
    cmd = ["pg_dump", "--format=custom", "--no-owner", "--no-tablespaces", "--strict-names", "--lock-wait-timeout=30000",
           f"--snapshot={snapshot_id}", f"--file={dest}", *[a for t in tables for a in ("--table", f"public.{t}")]]
    p = run(cmd, env=prod_env(db))
    if p.returncode != 0 or not dest.is_file() or dest.stat().st_size == 0:
        raise Stop("pg_dump_failed_" + ro.error_category(p.stderr))


# ------------------------------------------------------------------ project identity
def fingerprint(ref: str) -> str:
    return hashlib.sha256(ref.encode()).hexdigest()


def project_ref(db) -> str:
    user = db.env.get("PGUSER", "")
    return user.split(".", 1)[1] if "." in user else user


def check_identity(db, expected: str) -> str:
    if not re.fullmatch(r"[0-9a-fA-F]{64}", expected or ""):
        raise Stop("expected_project_fingerprint_missing")
    got = fingerprint(project_ref(db))
    if not hmac.compare_digest(got, expected.lower()):
        raise Stop("project_mismatch")
    return got


# ------------------------------------------------------------------ disposable restore
class Disposable:
    """A throw-away database on a LOCAL server (VOCABIST_RESTORE_ADMIN_DSN). Never production: the
    host must be loopback, the environment carries no production URL, and the database is created
    and dropped here under a random name."""

    def __init__(self, dsn: str):
        try:
            u = urlsplit(dsn or "")
            host, port = u.hostname or "", u.port or 5432
            user, password = unquote(u.username or ""), unquote(u.password or "")
            admin_db = unquote((u.path or "").lstrip("/")) or "postgres"
        except ValueError:
            raise Stop("restore_database_not_configured")
        if u.scheme not in ("postgres", "postgresql") or not user:
            raise Stop("restore_database_not_configured")
        if host not in ("localhost", "127.0.0.1", "::1"):
            raise Stop("restore_database_not_local")
        if password:
            _mask(password)
        self.tmp = Path(tempfile.mkdtemp(prefix="vocabist-restore-"))
        os.chmod(self.tmp, 0o700)
        env = {"PGHOST": host, "PGPORT": str(port), "PGUSER": user, "PGSSLMODE": "disable"}
        if password:
            pf = self.tmp / "pgpass"
            esc = lambda v: v.replace("\\", "\\\\").replace(":", "\\:")  # noqa: E731
            pf.write_text(f"{esc(host)}:{port}:*:{esc(user)}:{esc(password)}\n")
            os.chmod(pf, 0o600)
            env["PGPASSFILE"] = str(pf)
        self.base = tool_env(env)
        self.admin_db = admin_db
        self.name = "vocabist_restore_" + secrets.token_hex(6)
        self.created = False

    def psql(self, db: str, args: list, stdin: str | None = None, timeout=600):
        return run(["psql", "-X", "-q", "-At", "-v", "ON_ERROR_STOP=1", "-d", db, *args], env=self.base, stdin=stdin, timeout=timeout)

    def create(self) -> None:
        p = self.psql(self.admin_db, ["-c", f'CREATE DATABASE "{self.name}"'])
        if p.returncode != 0:
            raise Stop("restore_database_create_failed")
        self.created = True

    def close(self) -> None:
        try:
            if self.created:
                self.psql(self.admin_db, ["-c", f'DROP DATABASE IF EXISTS "{self.name}" WITH (FORCE)'])
        finally:
            shutil.rmtree(self.tmp, ignore_errors=True)


def rehearse(members: dict, admin_dsn: str) -> list:
    """Restore the bundle into a fresh local database and compare it with what the snapshot recorded.
    Returns the names of the checks that passed; any failure raises Stop(category)."""
    manifest = json.loads(members["manifest.json"])
    try:
        catalog = json.loads(members["catalog.json"])
    except ValueError:
        raise Stop("catalog_unreadable")
    if "owners" not in catalog or "objects" not in catalog or "extensions" not in catalog:
        raise Stop("catalog_incomplete")
    tables = tuple(manifest.get("tables") or ())
    functions = tuple(manifest.get("functions") or ())
    d = Disposable(admin_dsn)
    work = Path(tempfile.mkdtemp(prefix="vocabist-restore-work-"))
    os.chmod(work, 0o700)
    passed: list = []
    try:
        dump = work / "content.dump"
        dump.write_bytes(members["content.dump"])
        # the archive must hold exactly the covered tables' data: nothing narrower, nothing wider
        toc = run(["pg_restore", "--list", str(dump)], env=tool_env())
        if toc.returncode != 0:
            raise Stop("dump_unreadable")
        data = sorted(re.findall(r"TABLE DATA public (\S+)", toc.stdout))
        if data != sorted(tables):
            raise Stop("incomplete_backup" if set(tables) - set(data) else "unexpected_tables_in_backup")
        passed.append("archive_lists_exactly_the_covered_tables")

        roles = set(catalog["owners"])
        for obj in catalog["objects"].values():
            roles.update(g for g, _ in obj["grants"])
        for fn in catalog["functions"].values():
            roles.update(g for g, _ in fn["grants"])
        roles.discard("PUBLIC")
        d.create()
        for r in sorted(roles):
            if not ROLE_RE.fullmatch(r):
                raise Stop("catalog_role_invalid")
            sql = (f"DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{r}') THEN "
                   f'CREATE ROLE "{r}" NOLOGIN; END IF; END $$;')
            if d.psql(d.name, ["-c", sql]).returncode != 0:
                raise Stop("restore_roles_failed")
        # extensions first (same schema as the source), then tables, then the functions (the words
        # trigger needs set_updated_at), then data, indexes, constraints and triggers: one script,
        # one transaction, so a failure leaves nothing half-restored
        ext_sql = []
        for name, schema in catalog["extensions"]:
            if name not in EXTENSIONS_ALLOWED or not EXT_SCHEMA_RE.fullmatch(schema):
                raise Stop("catalog_extension_not_allowed")
            ext_sql.append(f'CREATE SCHEMA IF NOT EXISTS "{schema}";\nCREATE EXTENSION IF NOT EXISTS "{name}" WITH SCHEMA "{schema}";')
        sections = {}
        for sec in ("pre-data", "data", "post-data"):
            r = run(["pg_restore", "--no-owner", f"--section={sec}", "--file=-", str(dump)], env=tool_env())
            if r.returncode != 0:
                raise Stop("dump_unreadable")
            sections[sec] = r.stdout
        parts = [("extensions", "\n".join(ext_sql)), ("pre-data", sections["pre-data"]),
                 ("functions", members["functions.sql"].decode("utf8")), ("data", sections["data"]),
                 ("post-data", sections["post-data"])]
        script, starts = "", []
        for label, text in parts:
            starts.append((script.count("\n") + 1, label))
            script += text.rstrip("\n") + "\n"
        fr = d.psql(d.name, ["-1", "-f", "-"], stdin=script, timeout=1800)
        if fr.returncode != 0:
            err = fr.stderr or ""
            m = re.search(r"psql:<stdin>:(\d+):", err)
            where = next((lab for first, lab in reversed(starts) if m and int(m.group(1)) >= first), "")
            if where == "functions":
                raise Stop("restore_functions_failed")
            raise Stop("restore_failed_" + ro.error_category(err))
        passed += ["archive_restored_in_one_transaction", "functions_recreated"]

        def one(sql: str) -> dict:
            p = d.psql(d.name, ["-c", "SET TIME ZONE 'UTC'", "-c", "SET search_path = pg_catalog", "-c", sql])
            if p.returncode != 0 or not p.stdout.strip():
                raise Stop("restore_check_query_failed")
            return json.loads(p.stdout.strip().splitlines()[-1])
        restored = one(catalog_sql(exclude_roles=catalog["owners"], tables=tables, functions=functions))
        restored.pop("owners")
        expected = {k: v for k, v in catalog.items() if k != "owners"}
        if restored != expected:
            diff = sorted(k for k in set(restored) | set(expected) if restored.get(k) != expected.get(k))
            raise Stop("schema_mismatch_" + "_".join(diff) if diff else "schema_mismatch")
        passed += ["tables_columns_constraints_indexes_triggers_rls_grants_match", "functions_and_sequence_match"]
        if sorted(restored["objects"]) != sorted([*tables, *SEQUENCES]):
            raise Stop("incomplete_backup")
        if any(o["kind"] == "r" and not all(c[2] for c in o["constraints"]) for o in restored["objects"].values()):
            raise Stop("constraint_not_validated")
        if any(not i[1] for o in restored["objects"].values() for i in o["indexes"]):
            raise Stop("index_not_valid")
        passed.append("constraints_validated_and_indexes_valid")
        digests = one(digest_sql(tables))
        if digests != manifest["row_digests"]:
            raise Stop("row_digest_mismatch")
        passed.append("row_counts_and_sha256_digests_match")
        return passed
    finally:
        shutil.rmtree(work, ignore_errors=True)
        d.close()


# ------------------------------------------------------------------ verification of an encrypted backup
def parse_time(text: str) -> datetime:
    try:
        return datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except (ValueError, TypeError):
        raise Stop("manifest_invalid")


def verify_bundle(bundle: Path, public_manifest: Path, key: str, *, expect_project_sha256: str,
                  max_age_hours: float = DEFAULT_MAX_AGE_HOURS, admin_dsn: str = "", now: datetime | None = None,
                  expect_run_id: str | None = None, require_tables=REQUIRED_TABLES) -> dict:
    """Every check a backup must pass before it counts. Works from the ENCRYPTED file only.
    require_tables: what the caller needs covered (an import gate names the tables it writes)."""
    if not bundle.is_file() or not public_manifest.is_file():
        raise Stop("backup_missing")
    if not re.fullmatch(r"[0-9a-fA-F]{64}", expect_project_sha256 or ""):
        raise Stop("expected_project_fingerprint_missing")
    try:
        pub = json.loads(public_manifest.read_text())
        ct = pub["ciphertext"]
    except (ValueError, KeyError, TypeError):
        raise Stop("manifest_invalid")
    if pub.get("format") != FORMAT:
        raise Stop("manifest_invalid")
    if not hmac.compare_digest(str(ct.get("sha256", "")), sha256_file(bundle)) or ct.get("bytes") != bundle.stat().st_size:
        raise Stop("checksum_mismatch")
    if ct.get("key_id") != key_id(key):
        raise Stop("wrong_key")
    work = Path(tempfile.mkdtemp(prefix="vocabist-verify-"))
    os.chmod(work, 0o700)
    try:
        plain = work / "bundle.tar"
        decrypt_file(bundle, plain, key)
        members = read_bundle(plain)
        plain.unlink()
        try:
            inner = json.loads(members["manifest.json"])
        except ValueError:
            raise Stop("manifest_invalid")
        if inner.get("format") != FORMAT:
            raise Stop("manifest_invalid")
        for name, want in inner.get("members_sha256", {}).items():
            if name not in members or not hmac.compare_digest(want, hashlib.sha256(members[name]).hexdigest()):
                raise Stop("member_checksum_mismatch")
        if set(inner.get("members_sha256", {})) != set(MEMBERS) - {"manifest.json"}:
            raise Stop("incomplete_backup")
        covered = inner.get("tables") or []
        if not isinstance(covered, list) or len(set(covered)) != len(covered) or not set(covered) <= set(KNOWN_TABLES):
            raise Stop("incomplete_backup")
        want_tables, want_functions = coverage_for(covered)
        if sorted(covered) != sorted(want_tables) or sorted(inner.get("functions", [])) != sorted(want_functions):
            raise Stop("incomplete_backup")
        if not set(require_tables) <= set(KNOWN_TABLES):
            raise Stop("required_table_unknown")
        if not set(require_tables) <= set(covered):
            raise Stop("required_table_not_covered")
        for field in ("backup_id", "created_at", "run_id"):
            if pub.get(field) != inner.get(field):
                raise Stop("manifest_mismatch")
        if expect_run_id is not None and str(inner.get("run_id")) != str(expect_run_id):
            raise Stop("manifest_mismatch")
        if not hmac.compare_digest(str(inner.get("project_fingerprint", "")), expect_project_sha256.lower()):
            raise Stop("project_mismatch")
        age = (now or datetime.now(timezone.utc)) - parse_time(inner.get("created_at"))
        if age < -SKEW:
            raise Stop("backup_timestamp_in_future")
        if age > timedelta(hours=max_age_hours):
            raise Stop("backup_expired")
        if inner.get("library_version") != LIBRARY_VERSION or inner.get("migration_files_sha256") != migration_hashes():
            raise Stop("version_mismatch")
        if not admin_dsn:
            raise Stop("restore_database_not_configured")
        checks = rehearse(members, admin_dsn)
        return {"backup_id": inner["backup_id"], "created_at": inner["created_at"], "age_hours": round(age.total_seconds() / 3600, 2),
                "row_counts": {t: v["rows"] for t, v in inner["row_digests"].items()}, "restore_checks": checks,
                "covered_tables": covered,
                "schema_fingerprint": inner["schema_fingerprint"]}
    finally:
        shutil.rmtree(work, ignore_errors=True)


# ------------------------------------------------------------------ backup
def build_members(db, snap: Snapshot, work: Path, fp: str, run_id: str) -> dict:
    srv_major = snap.info["server_version_num"] // 10000
    if client_major("pg_dump") < srv_major:
        raise Stop("pg_dump_older_than_server")
    present = json.loads(snap.query(COVERAGE_SQL)[-1])
    if not set(REQUIRED_TABLES) <= set(present):
        raise Stop("required_table_missing")
    tables, functions = coverage_for(present)
    catalog = json.loads(snap.query(catalog_sql(tables=tables, functions=functions))[-1])
    if sorted(catalog["objects"]) != sorted([*tables, *SEQUENCES]):
        raise Stop("required_table_missing")
    if sorted(k.split("(")[0] for k in catalog["functions"]) != sorted(functions):
        raise Stop("required_function_missing")
    for name, schema in catalog["extensions"]:
        if name not in EXTENSIONS_ALLOWED or not EXT_SCHEMA_RE.fullmatch(schema):
            raise Stop("extension_not_allowed")
    digests = json.loads(snap.query(digest_sql(tables))[-1])
    defs = json.loads(snap.query(function_defs_sql(functions))[-1])
    dump = work / "content.dump"
    dump_tables(db, snap.snapshot_id, dump, tables)
    after = json.loads(snap.query(digest_sql(tables))[-1])
    if after != digests:                                       # same snapshot: must be impossible
        raise Stop("snapshot_not_stable")
    members = {"catalog.json": canonical(catalog).encode(), "functions.sql": functions_script(defs).encode(),
               "content.dump": dump.read_bytes()}
    created = snap.info["created_at"]
    stamp = re.sub(r"[-:]", "", created)
    inner = {"format": FORMAT, "backup_id": f"vcb-{stamp}-{secrets.token_hex(3)}", "created_at": created, "run_id": run_id,
             "project_fingerprint": fp, "tables": list(tables), "functions": list(functions), "sequences": list(SEQUENCES),
             "extensions": catalog["extensions"],
             "row_digests": digests, "schema_fingerprint": hashlib.sha256(canonical(catalog).encode()).hexdigest(),
             "source_server_major": srv_major, "pg_dump_major": client_major("pg_dump"), "library_version": LIBRARY_VERSION,
             "migration_files_sha256": migration_hashes(),
             "members_sha256": {n: hashlib.sha256(b).hexdigest() for n, b in members.items()}}
    members["manifest.json"] = canonical(inner).encode()
    return members, inner


def public_manifest(inner: dict, ciphertext: Path, key: str, rehearsal: dict) -> dict:
    return {"format": FORMAT, "backup_id": inner["backup_id"], "created_at": inner["created_at"], "run_id": inner["run_id"],
            "project_fingerprint_prefix": inner["project_fingerprint"][:8], "covered_tables": inner["tables"],
            "covered_functions": inner["functions"], "row_counts": {t: v["rows"] for t, v in inner["row_digests"].items()},
            "library_version": inner["library_version"], "schema_fingerprint": inner["schema_fingerprint"],
            "source_server_major": inner["source_server_major"], "extensions": inner.get("extensions", []),
            "ciphertext": {"file": CIPHERTEXT, "sha256": sha256_file(ciphertext), "bytes": ciphertext.stat().st_size,
                           "cipher": "gpg symmetric AES256 with integrity protection, passphrase from environment secret", "key_id": key_id(key)},
            "restore_rehearsal": rehearsal}


def do_backup(db_factory, a) -> dict:
    key = load_key()
    admin_dsn = os.environ.get("VOCABIST_RESTORE_ADMIN_DSN", "")
    if not admin_dsn:
        raise Stop("restore_database_not_configured")
    Disposable(admin_dsn).close()                              # fail before touching production if the target is not local
    for tool in ("pg_dump", "pg_restore", "psql", "gpg"):
        if not shutil.which(tool):
            raise Stop(f"{tool}_not_installed")
    work = Path(tempfile.mkdtemp(prefix="vocabist-backup-"))
    os.chmod(work, 0o700)
    report: dict = {}
    try:
        db = db_factory()
        snap = None
        try:
            fp = check_identity(db, a.expect_project_sha256)   # before any production read
            report["project_fingerprint_prefix"] = fp[:8]
            snap = Snapshot(db)
            members, inner = build_members(db, snap, work, fp, str(a.run_id))
        finally:
            if snap:
                snap.close()
            db.close()
        report["row_counts"] = {t: v["rows"] for t, v in inner["row_digests"].items()}
        tar = work / "bundle.tar"
        write_bundle(tar, members)
        cipher = work / CIPHERTEXT
        encrypt_file(tar, cipher, key)
        tar.unlink()
        del members
        pub = public_manifest(inner, cipher, key, {"passed": False})
        (work / PUBLIC_MANIFEST).write_text(json.dumps(pub, indent=2, sort_keys=True))
        result = verify_bundle(cipher, work / PUBLIC_MANIFEST, key, expect_project_sha256=fp, max_age_hours=1,
                               admin_dsn=admin_dsn, expect_run_id=str(a.run_id))
        pub["restore_rehearsal"] = {"passed": True, "checks": result["restore_checks"], "against": "disposable local PostgreSQL"}
        (work / PUBLIC_MANIFEST).write_text(json.dumps(pub, indent=2, sort_keys=True))
        (work / CHECKSUMS).write_text(f"{pub['ciphertext']['sha256']}  {CIPHERTEXT}\n"
                                      f"{sha256_file(work / PUBLIC_MANIFEST)}  {PUBLIC_MANIFEST}\n")
        for name in (CIPHERTEXT, PUBLIC_MANIFEST, CHECKSUMS):
            shutil.copy2(work / name, a.out / name)
        report.update({"result": "backup_created_and_verified", "backup_id": inner["backup_id"], "created_at": inner["created_at"],
                       "ciphertext_sha256": pub["ciphertext"]["sha256"], "restore_checks": result["restore_checks"],
                       "schema_fingerprint": inner["schema_fingerprint"], "library_version": LIBRARY_VERSION})
        return report
    finally:
        shutil.rmtree(work, ignore_errors=True)


# ------------------------------------------------------------------ evidence about the producing workflow run
BACKUP_WORKFLOW = ".github/workflows/prod-content-backup.yml"


def check_run_evidence(run_json: dict, artifacts_json: dict, run_id: str, repo: str) -> str:
    """The GitHub API's description of the backup run: it must be this repository's backup workflow
    on main, started by hand, finished successfully, with its (unexpired) artifact. Returns the
    artifact name. The ciphertext itself is verified separately (verify_bundle)."""
    try:
        path = str(run_json.get("path", "")).split("@", 1)[0]
        ok = (str(run_json.get("id")) == str(run_id) and path == BACKUP_WORKFLOW and run_json.get("head_branch") == "main"
              and run_json.get("event") == "workflow_dispatch" and run_json.get("status") == "completed"
              and run_json.get("conclusion") == "success"
              and (run_json.get("head_repository") or {}).get("full_name") == repo
              and (run_json.get("repository") or {}).get("full_name") == repo)
        name = f"vocabist-content-backup-{run_id}"
        found = [a for a in artifacts_json.get("artifacts", []) if a.get("name") == name]
    except (AttributeError, TypeError):
        raise Stop("run_evidence_invalid")
    if not ok:
        raise Stop("backup_run_not_acceptable")
    if len(found) != 1:
        raise Stop("backup_artifact_missing")
    if found[0].get("expired"):
        raise Stop("backup_artifact_expired")
    return name


# ------------------------------------------------------------------ output
def markdown(report: dict, title: str) -> str:
    lines = [f"### {title}", ""]
    if "stopped" in report:
        return "\n".join(lines + [f"**STOP: {report['stopped']}** (no backup is published or accepted)"]) + "\n"
    for k in ("result", "backup_id", "created_at", "age_hours", "library_version", "project_fingerprint_prefix"):
        if k in report:
            lines.append(f"- {k}: `{report[k]}`")
    if "row_counts" in report:
        lines.append(f"- covered rows: `{report['row_counts']}`")
    if "ciphertext_sha256" in report:
        lines.append(f"- ciphertext SHA-256: `{report['ciphertext_sha256']}`")
    for c in report.get("restore_checks", []):
        lines.append(f"- restore check passed: {c}")
    return "\n".join(lines) + "\n"


def finish(report: dict, out: Path, title: str, ok_result: str) -> int:
    (out / "summary.json").write_text(json.dumps(report, indent=2))
    md = markdown(report, title)
    (out / "summary.md").write_text(md)
    print(md)
    return 0 if report.get("result") == ok_result else 1


def main(argv=None, db_factory=None) -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("backup")
    b.add_argument("--out", type=Path, required=True)
    b.add_argument("--expect-project-sha256", default="")
    b.add_argument("--run-id", default="local")
    b.add_argument("--allow-local", action="store_true", help="CI rehearsal only: accept a localhost database")
    v = sub.add_parser("verify")
    v.add_argument("--bundle", type=Path, required=True)
    v.add_argument("--manifest", type=Path, required=True)
    v.add_argument("--out", type=Path, required=True)
    v.add_argument("--expect-project-sha256", default="")
    v.add_argument("--expect-run-id", default=None)
    v.add_argument("--max-age-hours", type=float, default=DEFAULT_MAX_AGE_HOURS)
    v.add_argument("--require-tables", default=",".join(REQUIRED_TABLES),
                   help="comma-separated tables the caller writes; the backup must cover them")
    e = sub.add_parser("run-evidence")
    e.add_argument("--run-json", type=Path, required=True)
    e.add_argument("--artifacts-json", type=Path, required=True)
    e.add_argument("--run-id", required=True)
    e.add_argument("--repo", required=True)
    d = sub.add_parser("decrypt")
    d.add_argument("--bundle", type=Path, required=True)
    d.add_argument("--out", type=Path, required=True)
    d.add_argument("--key-file", default=None)
    a = ap.parse_args(argv)
    if a.cmd == "run-evidence":
        try:
            print(check_run_evidence(json.loads(a.run_json.read_text()), json.loads(a.artifacts_json.read_text()),
                                     a.run_id, a.repo))
            return 0
        except Stop as e:
            print(f"STOP: {e.category}")
        except (OSError, ValueError):
            print("STOP: run_evidence_invalid")
        return 1
    a.out.mkdir(parents=True, exist_ok=True)
    title = {"backup": "Content backup", "verify": "Content backup verification", "decrypt": "Content backup decrypt"}[a.cmd]
    try:
        if a.cmd == "backup":
            import prod_migrate
            if db_factory is None:
                url = os.environ.pop("VOCABIST_PROD_DB_URL", "")

                def db_factory():
                    os.environ["VOCABIST_PROD_DB_URL"] = url
                    try:
                        return prod_migrate.Db(a.allow_local)
                    finally:
                        os.environ.pop("VOCABIST_PROD_DB_URL", None)
            report = do_backup(db_factory, a)
        elif a.cmd == "verify":
            os.environ.pop("VOCABIST_PROD_DB_URL", None)        # a restore rehearsal never needs it
            r = verify_bundle(a.bundle, a.manifest, load_key(), expect_project_sha256=a.expect_project_sha256,
                              max_age_hours=a.max_age_hours, admin_dsn=os.environ.get("VOCABIST_RESTORE_ADMIN_DSN", ""),
                              expect_run_id=a.expect_run_id,
                              require_tables=tuple(t for t in a.require_tables.split(",") if t))
            report = {"result": "backup_verified", **r}
        else:
            key = load_key(a.key_file)
            plain = a.out / "bundle.tar"
            decrypt_file(a.bundle, plain, key)
            for name, data in read_bundle(plain).items():
                (a.out / name).write_bytes(data)
            plain.unlink()
            report = {"result": "decrypted"}
    except Stop as e:
        report = {"stopped": e.category}
    except Exception as e:  # noqa: BLE001  type only: a message could echo values
        cat = getattr(e, "category", None)
        report = {"stopped": cat or f"unexpected {type(e).__name__}"}
    if a.cmd == "decrypt":
        print(report.get("result") or f"STOP: {report['stopped']}")
        return 0 if report.get("result") == "decrypted" else 1
    ok = {"backup": "backup_created_and_verified", "verify": "backup_verified"}[a.cmd]
    return finish(report, a.out, title, ok)


if __name__ == "__main__":
    sys.exit(main())
