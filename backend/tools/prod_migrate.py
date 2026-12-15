"""Production migration driver for .github/workflows/prod-db-migrations.yml (manual only).

    python tools/prod_migrate.py audit  --out DIR [--api URL]   # read-only: audit, classifier, pre-checks
    python tools/prod_migrate.py main   --out DIR [--api URL]   # apply 010-019, 021-024 (what is still C)
    python tools/prod_migrate.py m020   --out DIR  --api URL    # migration 020 only, after the session checks
    python tools/prod_migrate.py ai-audit --out DIR             # read-only: identity, 027 prerequisites, 028 word-key audit
    python tools/prod_migrate.py jobs-audit --out DIR           # read-only: generation-job and AI-word invariants (counts)
    python tools/prod_migrate.py m029 --out DIR --confirm apply-029 --expect-fingerprint HEX12   # migration 029 once
    python tools/prod_migrate.py m030 --out DIR --confirm apply-030 --expect-fingerprint HEX12   # migration 030 once
    python tools/prod_migrate.py m027 --out DIR --confirm apply-027 --expect-fingerprint HEX12   # migration 027 once

Connection: only from the environment variable VOCABIST_PROD_DB_URL (a GitHub environment
secret). The URL is parsed here, every part of it is masked in the GitHub log, the password
goes to a 0600 libpq password file in a temporary directory (removed on exit), and the URL
itself never reaches a subprocess, a log line or an artifact. Everything this tool writes
or prints passes through scrub().

Stops (exit 1) at the first unexpected result. It never deletes or edits user data. The
only rows it writes itself are two session rows of the run's own test account (m020).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import unquote, urlsplit

HERE = Path(__file__).resolve().parent
BACKEND = HERE.parent
MIGRATIONS = BACKEND / "migrations"
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(BACKEND / "tests" / "e2e"))

import classify_migrations as cm  # noqa: E402

ORDER = ("010", "011", "012", "013", "014", "015", "016", "017", "018", "019", "021", "022", "023", "024")
BASELINE = tuple(f"{n:03d}" for n in range(1, 10))

# Full SHA-256 of the files reviewed in docs/PRODUCTION_MIGRATION_SAFETY_REVIEW.md
# (the execution plan lists their first 16 hex digits).
REVIEWED_SHA256_FILE = HERE / "prod_migrate_reviewed.sha256"

# Set with SQL, not PGOPTIONS: connection poolers may reject or silently drop startup options.
RO_SETUP = ["-c", "SET SESSION default_transaction_read_only = on", "-c", "SET SESSION statement_timeout = '120s'"]
RW_SETUP = ["-c", "SET LOCAL lock_timeout = '5s'", "-c", "SET LOCAL statement_timeout = '300s'"]   # inside psql -1

_SECRETS: list[str] = []

# Server certificate verification (sslmode=verify-full): the chain must end at one of these
# Supabase roots and the certificate must name the pooler host. Only these roots are trusted (no
# system CAs, no fallback). The bundle's certificates are checked against the pinned SHA-256
# (DER) before every connection, so a changed file stops the run.
SUPABASE_CA_BUNDLE = HERE / "certs" / "supabase-prod-ca.crt"
SUPABASE_CA_SHA256 = frozenset({
    "807025ad50d4ed219d2c9c7d299c004f824eb00cf7f65afef607d07b72e6cafa",   # Supabase Root 2021 CA (2021-2031)
    "5f9b77951a7aa1303f9b58eea9bfa89e358cfdc15f9786ff10d4930a722c9ae2",   # Supabase Root 2021 CA, 2025 key (2025-2035)
})


def ca_bundle_fingerprints(path: "Path | None" = None) -> set:
    import base64
    text = (path or SUPABASE_CA_BUNDLE).read_text()
    if "PRIVATE KEY" in text:
        raise Stop("the CA bundle contains a private key")
    pems = re.findall(r"-----BEGIN CERTIFICATE-----(.*?)-----END CERTIFICATE-----", text, re.S)
    return {hashlib.sha256(base64.b64decode("".join(p.split()))).hexdigest() for p in pems}


def verified_ca_bundle() -> Path:
    try:
        got = ca_bundle_fingerprints()
    except OSError:
        raise Stop("the Supabase CA bundle is missing")
    if got != SUPABASE_CA_SHA256:
        raise Stop("the Supabase CA bundle differs from the pinned certificates")
    return SUPABASE_CA_BUNDLE


# ------------------------------------------------------------------ output and secrets

def scrub(text: str) -> str:
    for s in sorted(_SECRETS, key=len, reverse=True):
        if s:
            text = text.replace(s, "***")
    return text


def say(msg: str = "") -> None:
    print(scrub(msg), flush=True)


class Stop(Exception):
    """An unexpected state: stop, change nothing more."""


def first_error(stderr: str) -> str:
    """The first ERROR/FATAL line only: DETAIL lines can quote row values (e.g. a duplicate key)."""
    for line in stderr.splitlines():
        if "ERROR:" in line or "FATAL:" in line or "error:" in line:
            return scrub(line.strip())[:300]
    return scrub(stderr.strip().splitlines()[0])[:300] if stderr.strip() else "no error text"


_NOT_SECRET = {"postgres", "postgresql", "localhost", "127.0.0.1", "vocabist"}


def mask(value: str) -> None:
    if value and value not in _SECRETS and value.lower() not in _NOT_SECRET and len(value) >= 6:
        _SECRETS.append(value)
        if os.environ.get("GITHUB_ACTIONS") == "true":
            # consumed by the runner, never shown; later log lines show *** instead
            print(f"::add-mask::{value}", flush=True)


class Db:
    """libpq settings derived from VOCABIST_PROD_DB_URL. The URL is not kept."""

    def __init__(self, allow_local: bool):
        raw = os.environ.pop("VOCABIST_PROD_DB_URL", "").strip()
        if not raw:
            raise Stop("VOCABIST_PROD_DB_URL is not set (GitHub environment secret missing or not exposed to this job)")
        mask(raw)
        try:
            u = urlsplit(raw)
            user, password = unquote(u.username or ""), unquote(u.password or "")
            host, port = (u.hostname or ""), (u.port or 5432)
            dbname = unquote((u.path or "").lstrip("/")) or "postgres"
        except ValueError:
            raise Stop("VOCABIST_PROD_DB_URL is not a valid URL")
        for part in (password, user, host):
            mask(part)
        if "." in user:
            mask(user.split(".", 1)[1])          # the project ref in postgres.<ref>
        if u.scheme not in ("postgres", "postgresql"):
            raise Stop("VOCABIST_PROD_DB_URL must start with postgresql://")
        local = host in ("localhost", "127.0.0.1")
        if local and not allow_local:
            raise Stop("a local database URL is accepted only with --allow-local (CI rehearsal)")
        if not local:
            if not host.endswith(".pooler.supabase.com") or port != 5432:
                raise Stop("VOCABIST_PROD_DB_URL must be the Supabase SESSION pooler (host *.pooler.supabase.com, port 5432); "
                           "the transaction pooler (6543) and the IPv6-only direct host are not supported here")
            if not password or not user.startswith("postgres."):
                raise Stop("VOCABIST_PROD_DB_URL needs user postgres.<project-ref> and a password")
        ca = None if local else verified_ca_bundle()
        self.tmp = Path(tempfile.mkdtemp(prefix="vocabist-pg-"))
        os.chmod(self.tmp, 0o700)
        passfile = self.tmp / "pgpass"

        def esc(v):
            return v.replace("\\", "\\\\").replace(":", "\\:")
        passfile.write_text(f"{esc(host)}:{port}:{esc(dbname)}:{esc(user)}:{esc(password)}\n")
        os.chmod(passfile, 0o600)
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("PG") and k != "VOCABIST_PROD_DB_URL"}
        self.env.update({"PGHOST": host, "PGPORT": str(port), "PGDATABASE": dbname, "PGUSER": user,
                         "PGPASSFILE": str(passfile), "PGSSLMODE": "disable" if local else "verify-full",
                         # remote: verify the chain against the pinned Supabase roots and the host name;
                         # TLS 1.2 or later; never send the password in clear text
                         **({} if local else {"PGSSLROOTCERT": str(ca), "PGSSLMINPROTOCOLVERSION": "TLSv1.2",
                                              "PGREQUIREAUTH": "scram-sha-256,md5"}),
                         "PGAPPNAME": "vocabist-prod-migrate", "PGCONNECT_TIMEOUT": "20", "PGTZ": "UTC",
                         "PGCLIENTENCODING": "UTF8"})
        del raw, password

    def close(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def psql(self, args, *, write=False, stdin=None, timeout=900, rw_rollback=False):
        """write=False: the session is read-only before the first statement. write=True: the caller
        passes -1, and lock / statement timeouts are set for that one transaction."""
        setup = RW_SETUP if write else RO_SETUP
        if rw_rollback:
            # a script that opens its own transaction and ends in ROLLBACK (migrations/verify/*.sql only)
            if write or len(args) != 2 or args[0] != "-f" or Path(args[1]).parent != MIGRATIONS / "verify":
                raise Stop("internal: rw_rollback runs only a verification script")
            if not Path(args[1]).read_text().rstrip().endswith("ROLLBACK;"):
                raise Stop("internal: a verification script must end in ROLLBACK")
            setup = ["-c", "SET SESSION statement_timeout = '60s'"]
        if write and "-1" not in args:
            raise Stop("internal: a write must run in one transaction (-1)")
        if write and stdin is not None:
            args = [*args, "-f", "-"]
        p = subprocess.run(["psql", "-X", "-q", "-v", "ON_ERROR_STOP=1", *setup, *args], input=stdin,
                           capture_output=True, text=True, env=self.env, timeout=timeout)
        return p.returncode, scrub(p.stdout), scrub(p.stderr)

    def rows(self, sql, *, write=False):
        rc, out, err = self.psql(["-tA", "-F", "|", "-c", sql], write=write)
        if rc != 0:
            raise Stop(f"query failed: {first_error(err)}")
        return [line.split("|") for line in out.splitlines() if line != ""]

    def one(self, sql):
        r = self.rows(sql)
        return r[0][0] if r and r[0] else None


# ------------------------------------------------------------------ checks

REVIEWED: dict[str, Path] = {}


def verify_reviewed_files() -> None:
    want = {}
    for line in REVIEWED_SHA256_FILE.read_text().splitlines():
        if line.strip():
            h, name = line.split()
            want[name] = h
    bad = []
    for name, h in sorted(want.items()):
        got = hashlib.sha256((MIGRATIONS / name).read_bytes()).hexdigest()
        if got != h:
            bad.append(name)
    expected = {next(MIGRATIONS.glob(f"{n}_*.sql")).name for n in (*ORDER, "020")} | {"staging_audit.sql"}
    extra = sorted(f.name for n in (*ORDER, "020") for f in MIGRATIONS.glob(f"{n}_*.sql"))
    if set(want) != expected or len(extra) != 15 or bad:
        raise Stop(f"migration files differ from the reviewed versions: {bad or 'file list differs from the reviewed list'}")
    REVIEWED.update({n: MIGRATIONS / name for name in want for n in (name[:3],) if name[:3].isdigit()})
    say(f"reviewed files unchanged: {len(want)} SHA-256 hashes match")


def audit(db: Db, out: Path, label: str):
    rc, text, err = db.psql(["-f", str(MIGRATIONS / "staging_audit.sql")])
    (out / f"audit-{label}.txt").write_text(text + ("\n-- stderr --\n" + err if err.strip() else ""))
    if rc != 0:
        raise Stop(f"audit ({label}) failed: {first_error(err)}")
    lines = text.splitlines()
    try:
        hdr = next(i for i, l in enumerate(lines) if l.startswith("database|role|server_version|read_only_transaction"))
        ro_flag = lines[hdr + 1].split("|")[3]
    except (StopIteration, IndexError):
        ro_flag = None
    if ro_flag != "on":
        raise Stop("audit did not confirm a read-only transaction")
    live = cm.parse_audit(text)
    results = cm.classify(cm.load_expectations(MIGRATIONS), live)
    plan = cm.apply_plan(results, live)
    (out / f"classification-{label}.json").write_text(json.dumps(
        {"results": [r.as_dict() for r in results], "plan": plan}, indent=2))
    line = " ".join(f"{r.number}:{r.cls}" for r in results)
    say(f"classification ({label}): {line}")
    for r in results:
        bad = [f"{s} {o}" + (f" ({n})" if n else "") for o, s, n in r.checks if s != cm.OK]
        if r.cls in ("B", "D"):
            say(f"  {r.number} {r.cls}: " + "; ".join(bad[:12]))
    say(f"plan ({label}): stop={plan['stop']} apply={plan['apply_in_order']} 020={plan['020']}")
    return {r.number: r.cls for r in results}, plan, live


PRECHECKS = {
    "p3_invalid_local_dates": """
SELECT count(*) FROM (
  SELECT e.props->>'local_date' AS s FROM public.analytics_events e
  WHERE e.event = 'answer_submitted' AND e.props->>'new_word' = 'true'
    AND e.props->>'local_date' ~ '^\\d{4}-\\d{2}-\\d{2}$') v
WHERE CASE WHEN substr(s, 6, 2)::int NOT BETWEEN 1 AND 12 OR substr(s, 1, 4)::int < 1 THEN true
           ELSE substr(s, 9, 2)::int NOT BETWEEN 1 AND extract(day FROM make_date(substr(s, 1, 4)::int, substr(s, 6, 2)::int, 1)
                                                            + interval '1 month' - interval '1 day')::int END""",
    "dup_daily_plans_013": """
SELECT count(*) FROM (SELECT 1 FROM public.analytics_events WHERE event = 'daily_plan_created'
                      GROUP BY user_id, props->>'plan_date' HAVING count(*) > 1) d""",
    "dup_ledger_attempts_013": """
SELECT count(*) FROM (SELECT 1 FROM public.analytics_events
                      WHERE event = 'answer_submitted' AND props ? 'xp_gain' AND props->>'attempt_id' IS NOT NULL
                      GROUP BY user_id, props->>'attempt_id' HAVING count(*) > 1) d""",
    "dup_completion_results_014": """
SELECT count(*) FROM (SELECT 1 FROM public.analytics_events
                      WHERE event = 'learning_session_completed' AND props ? 'result' AND props->>'session_id' IS NOT NULL
                      GROUP BY user_id, props->>'session_id' HAVING count(*) > 1) d""",
}

SESSION_COUNTS = """
SELECT count(*), count(*) FILTER (WHERE session_token LIKE 'h1:%'), count(*) FILTER (WHERE session_token NOT LIKE 'h1:%'),
       count(*) FILTER (WHERE session_token NOT LIKE 'h1:%' AND expires_at > now()),
       count(*) FILTER (WHERE session_token LIKE 'h1:%' AND session_token !~ '^h1:[0-9a-f]{64}$'),
       count(*) FILTER (WHERE session_token NOT LIKE 'h1:%' AND length(session_token) <> 43)
FROM public.user_sessions"""
SESSION_COLLISIONS = """
SELECT count(*) FROM public.user_sessions r
JOIN public.user_sessions h ON h.session_token = 'h1:' || encode(sha256(convert_to(r.session_token, 'UTF8')), 'hex')
WHERE r.session_token NOT LIKE 'h1:%'"""


def session_counts(db: Db) -> dict:
    t, h, r, live, bad_h, odd = (int(x) for x in db.rows(SESSION_COUNTS)[0])
    return {"sessions": t, "hashed": h, "raw": r, "raw_unexpired": live, "malformed_hashed": bad_h,
            "raw_unusual_length": odd, "raw_whose_hash_exists": int(db.one(SESSION_COLLISIONS))}


def prechecks(db: Db, out: Path) -> dict:
    res = {k: int(db.one(sql)) for k, sql in PRECHECKS.items()}
    res.update({"sessions": session_counts(db)})
    (out / "prechecks.json").write_text(json.dumps(res, indent=2))
    say("pre-checks: " + json.dumps(res))
    return res


# ------------------------------------------------------------------ data preservation snapshot

UWP_EXCLUDE = ("first_learning_day", "updated_at", "next_review_at", "srs_stability", "srs_difficulty", "srs_state",
               "srs_reps", "srs_lapses", "scheduler_version", "skills", "first_mastered_at")
WORD_EXCLUDE = ("collocations", "register", "grammar_patterns", "domains", "reviewed_by", "reviewed_at", "entry_type",
                "phrasal", "literal_meaning", "regional_notes", "dialogue", "practice_items", "updated_at")
ARTICLE_EXCLUDE = ("status", "provenance", "questions", "key_expressions", "vocabulary", "reviewed_by", "reviewed_at",
                   "updated_at")


def _arr(keys):
    return "ARRAY[" + ", ".join(f"'{k}'" for k in keys) + "]"


def snapshot(db: Db, start: str | None = None) -> dict:
    """Per-row MD5 digests (kept in memory only; never printed or written)."""
    s = {"start": start or db.one("SELECT now()::text")}
    s["users"] = dict(db.rows("SELECT user_id, md5(user_id || '|' || coalesce(email, '') || '|' || created_at::text) FROM public.users"))
    s["profiles"] = {r[0] for r in db.rows("SELECT user_id FROM public.profiles")}
    s["subscriptions"] = dict(db.rows("SELECT id::text, md5(user_id || '|' || coalesce(plan, '') || '|' || coalesce(status, '')) FROM public.subscriptions"))
    s["saved_words"] = dict(db.rows("SELECT id::text, md5(user_id || '|' || word_id) FROM public.saved_words"))
    s["study_sessions"] = dict(db.rows("SELECT id::text, md5(user_id || '|' || answered || '|' || correct || '|' || duration_ms) FROM public.study_sessions"))
    s["analytics_max"] = db.one("SELECT coalesce(max(id), 0) FROM public.analytics_events")
    s["analytics_digest"] = db.one(f"SELECT md5(coalesce(string_agg(id::text || event || props::text, ',' ORDER BY id), '')) "
                                   f"FROM public.analytics_events WHERE id <= {int(s['analytics_max'])}")
    s["uwp"] = {r[0]: (r[1], r[2], r[3]) for r in db.rows(
        f"SELECT id::text, md5((to_jsonb(p) - {_arr(UWP_EXCLUDE)})::text), coalesce(next_review_at::text, ''), user_id "
        f"FROM public.user_word_progress p")}
    s["words"] = dict(db.rows(f"SELECT id, md5((to_jsonb(w) - {_arr(WORD_EXCLUDE)})::text) FROM public.words w"))
    s["articles"] = dict(db.rows(f"SELECT id, md5((to_jsonb(a) - {_arr(ARTICLE_EXCLUDE)})::text) FROM public.articles a"))
    if db.one("SELECT to_regclass('public.word_embeddings') IS NOT NULL") == "t":
        s["embeddings"] = db.one("SELECT count(*) || ':' || md5(coalesce(string_agg(id::text || word_id || coalesce(embedding_version, '') "
                                 "|| coalesce(content_hash, ''), ',' ORDER BY id), '')) FROM public.word_embeddings")
    return s


def compare_snapshots(db: Db, before: dict, after: dict) -> list[str]:
    """Rows that existed before must be unchanged. Allowed: new rows; progress rows a learner
    answered after the run started (last_reviewed_at >= start); due dates only where there was none."""
    problems = []
    active = {r[0] for r in db.rows(f"SELECT id::text FROM public.user_word_progress "
                                    f"WHERE last_reviewed_at >= '{before['start']}'::timestamptz")}
    deleted = set(before["users"]) - set(after["users"])      # learners who deleted their account meanwhile
    if deleted:
        say(f"note: {len(deleted)} account(s) deleted by their owners during the run; their rows are not compared")
    for key in ("users", "subscriptions", "saved_words", "study_sessions", "words", "articles"):
        b, a = before[key], after[key]
        if key == "users":
            b = {k: v for k, v in b.items() if k not in deleted}
        elif deleted and key in ("subscriptions", "saved_words", "study_sessions"):
            b = {k: v for k, v in b.items() if k in a}       # rows of deleted accounts cannot be told apart cheaply
        missing = [k for k in b if k not in a]
        changed = [k for k in b if k in a and a[k] != b[k]]
        if key == "saved_words":           # a learner may unsave a word: report, do not fail
            if missing:
                say(f"note: {len(missing)} saved_words rows removed during the run (learner action)")
            missing = []
        if missing or changed:
            problems.append(f"{key}: {len(missing)} rows missing, {len(changed)} rows changed")
    if (before["profiles"] - after["profiles"]) - deleted:
        problems.append(f"profiles: {len((before['profiles'] - after['profiles']) - deleted)} rows missing")
    if not deleted and before["analytics_digest"] != db.one(f"SELECT md5(coalesce(string_agg(id::text || event || props::text, ',' ORDER BY id), '')) "
                                           f"FROM public.analytics_events WHERE id <= {int(before['analytics_max'])}"):
        problems.append("analytics_events: rows that existed before the run changed or disappeared")
    miss = chg = due = 0
    for k, (dig, nxt, uid) in before["uwp"].items():
        if uid in deleted:
            continue
        if k not in after["uwp"]:
            miss += 1
        elif k in active:
            continue
        else:
            adig, anxt, _ = after["uwp"][k]
            chg += adig != dig
            due += bool(nxt) and anxt != nxt
    if miss or chg or due:
        problems.append(f"user_word_progress: {miss} rows missing, {chg} rows changed, {due} existing due dates changed")
    if before.get("embeddings") and before["embeddings"] != after.get("embeddings"):
        problems.append("word_embeddings changed")
    say(f"data preservation: {len(before['users'])} users, {len(before['uwp'])} progress rows, {len(before['words'])} words, "
        f"{len(before['articles'])} articles, analytics up to id {before['analytics_max']}; learner-active progress rows "
        f"excluded: {len(active)}; problems: {problems or 'none'}")
    return problems


# ------------------------------------------------------------------ per-migration checks

def has_role(db, role):
    return db.one(f"SELECT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{role}')") == "t"


def post_checks(db: Db, n: str, before: dict, pre: dict) -> list[str]:
    """Data and permission checks beyond the classifier (which checks every object's definition)."""
    p = []

    def expect(desc, sql, want):
        got = db.one(sql)
        if got != want:
            p.append(f"{desc}: expected {want}, got {got}")
    anon = has_role(db, "anon")
    if n == "010" and anon:
        expect("anon cannot read password_reset_tokens", "SELECT has_table_privilege('anon', 'public.password_reset_tokens', 'SELECT')", "f")
    if n == "011":
        expect("no profile without preferences", "SELECT count(*) FROM public.profiles WHERE preferences IS NULL", "0")
    if n == "012":
        expect("every progress row has first_learning_day", "SELECT count(*) FROM public.user_word_progress WHERE first_learning_day IS NULL", "0")
    if n == "013":
        expect("one record_answer", "SELECT count(*) FROM pg_proc WHERE pronamespace = 'public'::regnamespace AND proname = 'record_answer'", "1")
        expect("unique indexes valid", "SELECT count(*) FROM pg_index x JOIN pg_class c ON c.oid = x.indexrelid WHERE c.relname IN "
               "('analytics_answer_attempt_unique', 'analytics_daily_plan_unique') AND x.indisvalid AND x.indisunique", "2")
    if n == "016":
        expect("users unchanged in number", "SELECT count(*) FROM public.users WHERE created_at < '" + before["start"] + "'::timestamptz",
               str(len(before["users"])))
        expect("no grant created", "SELECT count(*) FROM public.entitlement_grants", "0")
        expect("no pro_until set", "SELECT count(*) FROM public.users WHERE pro_until IS NOT NULL", "0")
    if n == "017":
        expect("every answered row backfilled", "SELECT count(*) FROM public.user_word_progress WHERE times_seen > 0 AND scheduler_version IS NULL", "0")
        expect("every answered row has a due date", "SELECT count(*) FROM public.user_word_progress WHERE times_seen > 0 AND next_review_at IS NULL", "0")
        expect("one record_answer", "SELECT count(*) FROM pg_proc WHERE pronamespace = 'public'::regnamespace AND proname = 'record_answer'", "1")
    if n == "019":
        expect("every public table has RLS", "SELECT count(*) FROM pg_class c JOIN pg_namespace s ON s.oid = c.relnamespace "
               "WHERE s.nspname = 'public' AND c.relkind = 'r' AND NOT c.relrowsecurity", "0")
        if anon:
            expect("no client-role table privileges", "SELECT count(*) FROM information_schema.role_table_grants "
                   "WHERE table_schema = 'public' AND grantee IN ('anon', 'authenticated')", "0")
            expect("anon cannot read user_sessions", "SELECT has_table_privilege('anon', 'public.user_sessions', 'SELECT')", "f")
        if has_role(db, "service_role"):
            expect("service_role keeps full access", "SELECT bool_and(has_table_privilege('service_role', c.oid, 'SELECT,INSERT,UPDATE,DELETE')) "
                   "FROM pg_class c JOIN pg_namespace s ON s.oid = c.relnamespace WHERE s.nspname = 'public' AND c.relkind = 'r' "
                   "AND c.relname NOT IN ('content_prereviews', 'learning_paths', 'scenarios', 'word_comparisons', 'content_audit_log')", "t")
            expect("service_role bypasses RLS", "SELECT rolbypassrls FROM pg_roles WHERE rolname = 'service_role'", "t")
        if anon:
            leftover = db.rows("SELECT p.proname FROM pg_proc p WHERE p.pronamespace = 'public'::regnamespace AND p.prokind IN ('f', 'p') "
                               "AND NOT EXISTS (SELECT 1 FROM pg_depend d WHERE d.classid = 'pg_proc'::regclass AND d.objid = p.oid AND d.deptype = 'e') "
                               "AND (has_function_privilege('anon', p.oid, 'EXECUTE') OR has_function_privilege('authenticated', p.oid, 'EXECUTE'))")
            if leftover:
                say("note: functions not created by the repository's migrations are still executable by client roles: "
                    + ", ".join(sorted({r[0] for r in leftover})))
    if n == "021":
        expect("every article that existed before reads PUBLISHED / CURATED",
               "SELECT count(*) FROM public.articles WHERE created_at < '" + before["start"] + "'::timestamptz "
               "AND (status <> 'PUBLISHED' OR provenance <> 'CURATED')", "0")
        expect("one set_word_status", "SELECT count(*) FROM pg_proc WHERE pronamespace = 'public'::regnamespace AND proname = 'set_word_status'", "1")
    if n == "023":
        expect("every existing word is entry_type 'word'", "SELECT count(*) FROM public.words WHERE entry_type <> 'word'", "0")
    if n == "024" and has_role(db, "service_role"):
        expect("pre-reviews append-only for the API", "SELECT has_table_privilege('service_role', 'public.content_prereviews', 'INSERT')::text "
               "|| has_table_privilege('service_role', 'public.content_prereviews', 'UPDATE')::text", "truefalse")
    return p


def apply_file(db: Db, n: str, out: Path) -> None:
    f = REVIEWED[n]                      # the exact file whose hash was verified
    rc, o, e = db.psql(["-1", "-f", str(f)], write=True)
    (out / f"apply-{n}.log").write_text(scrub(o + e))
    if rc != 0:
        raise Stop(f"migration {f.name} failed and was rolled back completely (psql -1): {first_error(e)}")
    db.psql(["-1", "-c", "NOTIFY pgrst, 'reload schema'"], write=True)   # PostgREST schema cache
    say(f"applied {f.name} (one transaction)")


# ------------------------------------------------------------------ stages

def require_deployed_api(api: str | None) -> None:
    if not api:
        return
    import prod_smoke as ps
    r = ps.health(api)
    if not r["ok"]:
        raise Stop(f"deployed API is not healthy: {r}")
    say(f"deployed API healthy: {r}")


def stage_audit(db, out, api):
    classes, plan, live = audit(db, out, "before")
    pre = prechecks(db, out)
    if api:
        require_deployed_api(api)
    return classes, plan, pre


# ------------------------------------------------------------------ AI release audit (read-only)

AI_AUDIT_SQL = {
    "identity": """SELECT json_build_object('database', current_database(), 'role', current_user,
        'server_version', current_setting('server_version'), 'read_only', current_setting('transaction_read_only'),
        'in_recovery', pg_is_in_recovery(), 'public_tables',
        (SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
          WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p')),
        'words', (SELECT count(*) FROM public.words))""",
    "m027": """SELECT json_build_object(
        'table', to_regclass('public.ai_generation_jobs') IS NOT NULL,
        'rolled_back_table', to_regclass('public.ai_generation_jobs_rolled_back_027') IS NOT NULL,
        'functions', (SELECT coalesce(json_agg(p.proname ORDER BY p.proname), '[]'::json) FROM pg_proc p
                      JOIN pg_namespace n ON n.oid = p.pronamespace WHERE n.nspname = 'public' AND p.proname LIKE 'ai\\_job\\_%'),
        'roles', (SELECT json_agg(rolname ORDER BY rolname) FROM pg_roles
                  WHERE rolname IN ('service_role', 'anon', 'authenticated')),
        'plpgsql', EXISTS (SELECT 1 FROM pg_language WHERE lanname = 'plpgsql'),
        'm028_table', to_regclass('public.word_key_repairs') IS NOT NULL)""",
    "words": """SELECT coalesce(json_agg(json_build_object('id', id, 'headword', headword, 'canonical_key', canonical_key,
        'provenance', provenance, 'status', status, 'simple_definition', simple_definition, 'example', example,
        'easy_meaning', easy_meaning, 'easy_example', easy_example, 'detailed_definition', detailed_definition,
        'usage_notes', usage_notes)
        ORDER BY id), '[]'::json) FROM public.words""",
}


def stage_ai_audit(db, out, api):
    """Read-only facts the AI release needs. Prints counts and booleans only: never a row, a word or a key."""
    res = {}
    for name in ("identity", "m027"):
        res[name] = json.loads(db.one(AI_AUDIT_SQL[name]))
    ref = (db.env.get("PGUSER") or "").split(".", 1)[-1]
    res["identity"]["project_ref_sha256_12"] = hashlib.sha256(ref.encode()).hexdigest()[:12]
    if res["identity"]["read_only"] != "on":
        raise Stop("the AI audit session is not read-only")
    import word_key_repair as wkr
    rows = json.loads(db.one(AI_AUDIT_SQL["words"]))
    plan = wkr.plan_repairs(rows)
    by = {r["id"]: r for r in rows}
    affected = [by[p["id"]] for p in plan["repairs"] + plan["conflicts"]]
    res["m028"] = {**plan["summary"],
                   "affected_by_provenance": {k: sum(1 for r in affected if r.get("provenance") == k)
                                              for k in sorted({r.get("provenance") or "?" for r in affected})},
                   "affected_by_status": {k: sum(1 for r in affected if r.get("status") == k)
                                          for k in sorted({r.get("status") or "?" for r in affected})},
                   "non_ascii_headwords": sum(1 for r in rows if not (r.get("headword") or "").isascii())}
    res["m027"]["absent_and_prerequisites_met"] = (not res["m027"]["table"] and not res["m027"]["functions"]
                                                   and not res["m027"]["rolled_back_table"] and res["m027"]["plpgsql"]
                                                   and "service_role" in (res["m027"]["roles"] or []))
    res["backup_pitr"] = "not visible to a database role: verify in the Supabase dashboard (Database > Backups)"
    (out / "ai-audit.json").write_text(scrub(json.dumps(res, indent=2)))
    say("ai-audit: " + scrub(json.dumps(res)))
    return res


# ------------------------------------------------------------------ migration 027 (owner-approved, outside 010-024)

M027_FILE = MIGRATIONS / "proposed" / "027_ai_generation_jobs.sql"
M027_ROLLBACK = MIGRATIONS / "proposed" / "027_ai_generation_jobs_rollback.sql"
M027_CHECK = MIGRATIONS / "verify" / "027_functional_check.sql"
# Reviewed in docs/product/AI_FINALIZATION_AND_MIGRATION_READINESS.md (section 6). A changed file stops the run.
M027_SHA256 = "cc5b17a0eb7a3d0e0a00df7bf4c85d7051310d3cb8bffa85da1dc44dd750c350"
M027_ROLLBACK_SHA256 = "ca4ee06443137e35b026937822970397d07056cf2a59acb34b8082efcd3893a2"
M027_FUNCTIONS = ("ai_job_cas", "ai_job_create", "ai_job_get", "ai_job_import", "ai_job_list", "ai_job_status")
M027_INDEXES = ("ai_generation_jobs_active_lease", "ai_generation_jobs_created_at", "ai_generation_jobs_idempotency",
                "ai_generation_jobs_one_active_per_settings", "ai_generation_jobs_pkey")
M027_VERIFY_SQL = """SELECT json_build_object(
  'table', to_regclass('public.ai_generation_jobs') IS NOT NULL,
  'rls', (SELECT relrowsecurity FROM pg_class WHERE oid = to_regclass('public.ai_generation_jobs')),
  'policies', (SELECT count(*) FROM pg_policies WHERE schemaname = 'public' AND tablename = 'ai_generation_jobs'),
  'indexes', (SELECT coalesce(json_agg(indexname ORDER BY indexname), '[]'::json) FROM pg_indexes
              WHERE schemaname = 'public' AND tablename = 'ai_generation_jobs'),
  'constraints', (SELECT coalesce(json_agg(conname ORDER BY conname), '[]'::json) FROM pg_constraint
                  WHERE conrelid = to_regclass('public.ai_generation_jobs')),
  'functions', (SELECT coalesce(json_agg(json_build_object('name', p.proname, 'definer', p.prosecdef,
                   'service_role', has_function_privilege('service_role', p.oid, 'EXECUTE'),
                   'anon', has_function_privilege('anon', p.oid, 'EXECUTE'),
                   'authenticated', has_function_privilege('authenticated', p.oid, 'EXECUTE')) ORDER BY p.proname), '[]'::json)
                FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
                WHERE n.nspname = 'public' AND p.proname LIKE 'ai\\_job\\_%'),
  'table_privileges', CASE WHEN to_regclass('public.ai_generation_jobs') IS NULL THEN NULL ELSE json_build_object(
     'service_role', json_build_object('select', has_table_privilege('service_role', 'public.ai_generation_jobs', 'SELECT'),
                                       'insert', has_table_privilege('service_role', 'public.ai_generation_jobs', 'INSERT'),
                                       'update', has_table_privilege('service_role', 'public.ai_generation_jobs', 'UPDATE'),
                                       'delete', has_table_privilege('service_role', 'public.ai_generation_jobs', 'DELETE')),
     'anon', has_table_privilege('anon', 'public.ai_generation_jobs', 'SELECT,INSERT,UPDATE,DELETE'),
     'authenticated', has_table_privilege('authenticated', 'public.ai_generation_jobs', 'SELECT,INSERT,UPDATE,DELETE')) END)"""


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify_m027_objects(db) -> dict:
    v = json.loads(db.one(M027_VERIFY_SQL))
    v["rows"] = int(db.one("SELECT count(*) FROM public.ai_generation_jobs")) if v["table"] else None
    fns = {f["name"]: f for f in v["functions"] or []}
    problems = []
    if not v["table"]:
        problems.append("table ai_generation_jobs missing")
    else:
        if v["rls"] is not True:
            problems.append("RLS is not enabled")
        if v["policies"]:
            problems.append(f"{v['policies']} RLS policies exist (expected none)")
        missing = sorted(set(M027_INDEXES) - set(v["indexes"]))
        if missing:
            problems.append(f"missing indexes {missing}")
        for c in ("ai_generation_jobs_no_overshoot", "ai_generation_jobs_running_has_worker"):
            if c not in v["constraints"]:
                problems.append(f"missing constraint {c}")
        tp = v["table_privileges"]
        if tp["service_role"] != {"select": True, "insert": True, "update": True, "delete": False}:
            problems.append(f"service_role table privileges {tp['service_role']}")
        if tp["anon"] or tp["authenticated"]:
            problems.append("a client role has table privileges")
    if sorted(fns) != sorted(M027_FUNCTIONS):
        problems.append(f"functions {sorted(fns)}")
    for name, f in fns.items():
        if f["definer"] or not f["service_role"] or f["anon"] or f["authenticated"]:
            problems.append(f"function {name} security {f}")
    v["problems"] = problems
    return v


def _fp_lines(text: str) -> set:
    return {l for l in text.splitlines() if l.startswith("fp|") and not l.startswith("fp|meta|")}


def _row_counts(text: str) -> dict:
    out, on = {}, False
    for l in text.splitlines():
        if l.startswith("== 3."):
            on = True
            continue
        if on and l.startswith("=="):
            break
        parts = l.split("|")
        if on and len(parts) == 5 and parts[3].isdigit():
            out[parts[0]] = int(parts[3])
    return out


def stage_m027(db, out, api, expect_fingerprint=""):
    if _sha(M027_FILE) != M027_SHA256 or _sha(M027_ROLLBACK) != M027_ROLLBACK_SHA256:
        raise Stop("migration 027 or its rollback differs from the reviewed file (SHA-256)")
    say(f"migration 027 file unchanged: sha256 {M027_SHA256[:16]}; rollback {M027_ROLLBACK_SHA256[:16]}")
    pre = stage_ai_audit(db, out, api)
    fp = pre["identity"]["project_ref_sha256_12"]
    if not re.fullmatch(r"[0-9a-f]{12}", expect_fingerprint or ""):
        raise Stop("m027 needs --expect-fingerprint (12 hex digits from a previous ai-audit run)")
    if fp != expect_fingerprint:
        raise Stop(f"project fingerprint {fp} differs from the expected {expect_fingerprint}: wrong database")
    classes, plan, _ = audit(db, out, "before-027")
    if any(classes.get(n) != "A" for n in (*BASELINE, *ORDER)) or classes.get("020") not in ("A", "B") or plan["stop"]:
        raise Stop(f"migrations 001-024 are not all applied as reviewed: {classes} {plan['stop']}")
    before_text = (out / "audit-before-027.txt").read_text()
    state = verify_m027_objects(db)
    already = state["table"] or state["functions"]
    if already:
        if state["problems"]:
            raise Stop(f"migration 027 is partly present: {state['problems']}; nothing applied, an operator decides")
        say("migration 027 is ALREADY APPLIED: not applied again; verifying only")
    else:
        if not pre["m027"]["absent_and_prerequisites_met"]:
            raise Stop(f"027 prerequisites not met: {pre['m027']}")
        rc, text, err = db.psql(["-1", "-f", str(M027_FILE)], write=True)
        (out / "m027-apply.txt").write_text(text + ("\n-- stderr --\n" + err if err.strip() else ""))
        if rc != 0:
            raise Stop(f"migration 027 failed and was rolled back by its transaction: {first_error(err)}")
        say("migration 027 applied in one transaction")
    state = verify_m027_objects(db)
    (out / "m027-objects.json").write_text(scrub(json.dumps(state, indent=2)))
    if state["problems"]:
        raise Stop(f"migration 027 objects do not verify: {state['problems']}")
    say(f"objects verified: table, RLS (no policies), {len(state['indexes'])} indexes, {len(state['functions'])} functions, "
        "service_role SELECT/INSERT/UPDATE without DELETE, no client-role access")
    rows_before = state["rows"]
    rc, text, err = db.psql(["-f", str(M027_CHECK)], write=False, rw_rollback=True)
    (out / "m027-functional.txt").write_text(scrub(text + "\n" + err))
    if rc != 0 or "M027_FUNCTIONAL_OK" not in err + text:
        raise Stop(f"functional check failed (inside a rolled-back transaction): {first_error(err)}")
    if verify_m027_objects(db)["rows"] != rows_before:
        raise Stop("the functional check left rows behind")
    say(f"functional check passed inside a rolled-back transaction (create, idempotency, one active per settings, "
        f"compare-and-swap lease, stale worker refused, count and worker constraints, completed jobs final, "
        f"insert-only import); job rows unchanged at {rows_before}")
    classes2, plan2, _ = audit(db, out, "after-027")
    after_text = (out / "audit-after-027.txt").read_text()
    removed = sorted(_fp_lines(before_text) - _fp_lines(after_text))
    added = sorted(_fp_lines(after_text) - _fp_lines(before_text))
    foreign = [l for l in added if "ai_generation_jobs" not in l and "ai_job_" not in l]
    rc_b, rc_a = _row_counts(before_text), _row_counts(after_text)
    changed = sorted(t for t in rc_b if rc_a.get(t) != rc_b[t])
    drift = {"removed": removed, "added_outside_027": foreign, "added_027": len(added) - len(foreign),
             "row_counts_changed": changed, "classes_after": classes2}
    (out / "m027-drift.json").write_text(scrub(json.dumps(drift, indent=2)))
    if removed or foreign or changed or any(classes2.get(n) != classes.get(n) for n in (*BASELINE, *ORDER, "020")):
        raise Stop(f"unexpected schema or data change around 027: {drift}")
    say(f"no other schema object changed; {len(rc_b)} existing tables keep their exact row counts; 001-024 classification unchanged")
    say("M027_RESULT " + ("ALREADY_APPLIED" if already else "APPLIED"))


# ------------------------------------------------------------------ migration 029 (H-1 durable AI operational state)

M029_FILE = MIGRATIONS / "proposed" / "029_ai_operational_state.sql"
M029_ROLLBACK = MIGRATIONS / "proposed" / "029_ai_operational_state_rollback.sql"
M029_CHECK = MIGRATIONS / "verify" / "029_functional_check.sql"
M029_SHA256 = "ca6268298379e06f90b48181075355ba00d50bacefde472d97b91a04f0320286"
M029_ROLLBACK_SHA256 = "81792ecc76a7add2dc46fb26fd35e590b00b43b00e90a52367a340042cf42bdd"
M029_TABLES = ("ai_budget_days", "ai_budget_reservations", "ai_leases", "ai_model_runtime", "ai_monitor_history",
               "ai_monitor_state", "ai_settings", "ai_settings_audit", "ai_usage_events")
M029_FUNCTIONS = ("ai_budget_expire", "ai_budget_finalize", "ai_budget_reserve", "ai_budget_status", "ai_circuit_reset",
                  "ai_circuit_try_probe", "ai_lease_acquire", "ai_lease_get", "ai_lease_release", "ai_model_record",
                  "ai_model_runtime_list", "ai_monitor_history_add", "ai_monitor_history_list", "ai_monitor_prune",
                  "ai_monitor_state_list", "ai_monitor_state_save", "ai_setting_delete", "ai_setting_put",
                  "ai_settings_audit_list", "ai_settings_list", "ai_state_probe", "ai_usage_forget_user", "ai_usage_prune",
                  "ai_usage_recent", "ai_usage_record", "ai_usage_summary")
M029_HELPERS = ("ai__looks_secret", "ai__require", "ai__today", "ai__usage_insert", "ai__valid_actor", "ai__valid_name")
# every index 029 creates (primary keys included): a re-apply after a rollback must recreate them all
M029_INDEXES = ("ai_budget_days.ai_budget_days_pkey", "ai_budget_reservations.ai_budget_reservations_day",
                "ai_budget_reservations.ai_budget_reservations_open", "ai_budget_reservations.ai_budget_reservations_pkey",
                "ai_leases.ai_leases_pkey", "ai_model_runtime.ai_model_runtime_pkey",
                "ai_monitor_history.ai_monitor_history_model_ts", "ai_monitor_history.ai_monitor_history_pkey",
                "ai_monitor_history.ai_monitor_history_ts", "ai_monitor_state.ai_monitor_state_pkey",
                "ai_settings.ai_settings_pkey", "ai_settings_audit.ai_settings_audit_key_at",
                "ai_settings_audit.ai_settings_audit_pkey", "ai_usage_events.ai_usage_events_day",
                "ai_usage_events.ai_usage_events_pkey", "ai_usage_events.ai_usage_events_reservation",
                "ai_usage_events.ai_usage_events_scope_ts", "ai_usage_events.ai_usage_events_user")
M029_PREFIXES = tuple(M029_TABLES) + ("ai_budget_", "ai_circuit_", "ai_lease_", "ai_model_", "ai_monitor_", "ai_setting",
                                      "ai_state_", "ai_usage_", "ai__")
M029_VERIFY_SQL = """SELECT json_build_object(
  'tables', (SELECT coalesce(json_agg(json_build_object('name', c.relname, 'rls', c.relrowsecurity,
        'policies', (SELECT count(*) FROM pg_policies p WHERE p.schemaname = 'public' AND p.tablename = c.relname),
        'service_role', json_build_object('select', has_table_privilege('service_role', c.oid, 'SELECT'),
                                          'insert', has_table_privilege('service_role', c.oid, 'INSERT'),
                                          'update', has_table_privilege('service_role', c.oid, 'UPDATE'),
                                          'delete', has_table_privilege('service_role', c.oid, 'DELETE')),
        'clients', has_table_privilege('anon', c.oid, 'SELECT,INSERT,UPDATE,DELETE')
                   OR has_table_privilege('authenticated', c.oid, 'SELECT,INSERT,UPDATE,DELETE')) ORDER BY c.relname), '[]'::json)
     FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
     WHERE n.nspname = 'public' AND c.relkind = 'r' AND c.relname = ANY (%(tables)s)),
  'functions', (SELECT coalesce(json_agg(json_build_object('name', p.proname, 'definer', p.prosecdef,
        'search_path', array_to_string(p.proconfig, ','),
        'owner_is_table_owner', p.proowner = (SELECT c.relowner FROM pg_class c WHERE c.oid = to_regclass('public.ai_settings')),
        'service_role', has_function_privilege('service_role', p.oid, 'EXECUTE'),
        'public', has_function_privilege('public', p.oid, 'EXECUTE'),
        'anon', has_function_privilege('anon', p.oid, 'EXECUTE'),
        'authenticated', has_function_privilege('authenticated', p.oid, 'EXECUTE')) ORDER BY p.proname), '[]'::json)
     FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
     WHERE n.nspname = 'public' AND (p.proname = ANY (%(functions)s) OR p.proname = ANY (%(helpers)s))),
  'indexes', (SELECT coalesce(json_agg(i.tablename || '.' || i.indexname ORDER BY 1), '[]'::json)
     FROM pg_indexes i WHERE i.schemaname = 'public' AND i.tablename = ANY (%(tables)s)),
  'sequences_open', (SELECT coalesce(json_agg(s.relname), '[]'::json)
     FROM pg_class s JOIN pg_depend d ON d.objid = s.oid AND d.deptype IN ('a', 'i')
     JOIN pg_class t ON t.oid = d.refobjid JOIN pg_namespace n ON n.oid = t.relnamespace
     WHERE s.relkind = 'S' AND n.nspname = 'public' AND t.relname = ANY (%(tables)s)
       AND (has_sequence_privilege('anon', s.oid, 'USAGE,SELECT,UPDATE')
            OR has_sequence_privilege('authenticated', s.oid, 'USAGE,SELECT,UPDATE')
            OR has_sequence_privilege('service_role', s.oid, 'USAGE,SELECT,UPDATE'))),
  'rows', (SELECT coalesce(json_object_agg(c.relname,
        (xpath('/row/n/text()', query_to_xml(format('SELECT count(*) AS n FROM public.%%I', c.relname), false, false, '')))[1]::text::bigint), '{}'::json)
     FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
     WHERE n.nspname = 'public' AND c.relkind = 'r' AND c.relname = ANY (%(tables)s)))"""


def _sql_array(names) -> str:
    return "ARRAY[" + ", ".join("'" + n + "'" for n in names) + "]::name[]"


def verify_m029_objects(db) -> dict:
    sql = M029_VERIFY_SQL % {"tables": _sql_array(M029_TABLES), "functions": _sql_array(M029_FUNCTIONS),
                             "helpers": _sql_array(M029_HELPERS)}
    v = json.loads(db.one(sql))
    tables = {t["name"]: t for t in v["tables"] or []}
    fn_list = v["functions"] or []
    fns = {f["name"]: f for f in fn_list}
    problems = []
    dupes = sorted({f["name"] for f in fn_list if [g["name"] for g in fn_list].count(f["name"]) > 1})
    if dupes:
        problems.append(f"functions with more than one definition (overloads): {dupes}")
    if tables:
        missing_idx = sorted(set(M029_INDEXES) - set(v.get("indexes") or []))
        if missing_idx:
            problems.append(f"indexes missing: {missing_idx}")
    if v.get("sequences_open"):
        problems.append(f"identity sequences usable by a client role: {v['sequences_open']}")
    if sorted(tables) != sorted(M029_TABLES):
        problems.append(f"tables {sorted(tables)}")
    for name, t in tables.items():
        if t["rls"] is not True or t["policies"]:
            problems.append(f"{name}: RLS {t['rls']} policies {t['policies']}")
        if t["service_role"] != {"select": True, "insert": False, "update": False, "delete": False}:
            problems.append(f"{name}: service_role privileges {t['service_role']}")
        if t["clients"]:
            problems.append(f"{name}: a client role has privileges")
    if sorted(fns) != sorted(M029_FUNCTIONS + M029_HELPERS):
        problems.append(f"functions {sorted(fns)}")
    for name, f in fns.items():
        if "search_path=public, pg_temp" not in (f["search_path"] or "").replace('"', ""):
            problems.append(f"{name}: search_path {f['search_path']}")
        if f["anon"] or f["authenticated"] or f.get("public"):
            problems.append(f"{name}: executable by a client role or PUBLIC")
        if f.get("owner_is_table_owner") is False:
            problems.append(f"{name}: owned by a different role than the 029 tables")
        if name in M029_FUNCTIONS and (not f["definer"] or not f["service_role"]):
            problems.append(f"{name}: definer {f['definer']} service_role {f['service_role']}")
        if name in M029_HELPERS and f["service_role"]:
            problems.append(f"{name}: internal helper executable by service_role")
    v["present"] = bool(tables or fns)
    v["problems"] = problems
    return v


def stage_m029(db, out, api, expect_fingerprint=""):
    if _sha(M029_FILE) != M029_SHA256 or _sha(M029_ROLLBACK) != M029_ROLLBACK_SHA256:
        raise Stop("migration 029 or its rollback differs from the reviewed file (SHA-256)")
    if not M029_CHECK.read_text().rstrip().endswith("ROLLBACK;"):
        raise Stop("the 029 verification script must end in ROLLBACK")
    say(f"migration 029 file unchanged: sha256 {M029_SHA256[:16]}; rollback {M029_ROLLBACK_SHA256[:16]}")
    pre = stage_ai_audit(db, out, api)
    fp = pre["identity"]["project_ref_sha256_12"]
    if not re.fullmatch(r"[0-9a-f]{12}", expect_fingerprint or ""):
        raise Stop("m029 needs --expect-fingerprint (12 hex digits from a previous ai-audit run)")
    if fp != expect_fingerprint:
        raise Stop(f"project fingerprint {fp} differs from the expected {expect_fingerprint}: wrong database")
    if verify_m027_objects(db)["problems"]:
        raise Stop("migration 027 is not applied as reviewed; 029 is released after 027")
    classes, plan, _ = audit(db, out, "before-029")
    if any(classes.get(n) != "A" for n in (*BASELINE, *ORDER)) or classes.get("020") not in ("A", "B") or plan["stop"]:
        raise Stop(f"migrations 001-024 are not all applied as reviewed: {classes} {plan['stop']}")
    if db.one("SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
              "WHERE n.nspname = 'public' AND c.relname LIKE '%\\_rolled\\_back\\_029'") not in ("0", 0):
        raise Stop("tables from an earlier 029 rollback exist: restore or archive them first (runbook)")
    before_text = (out / "audit-before-029.txt").read_text()
    state = verify_m029_objects(db)
    already = state["present"]
    if already:
        if state["problems"]:
            raise Stop(f"migration 029 is partly present: {state['problems']}; nothing applied, an operator decides")
        say("migration 029 is ALREADY APPLIED: not applied again; verifying only")
    else:
        rc, text, err = db.psql(["-1", "-f", str(M029_FILE)], write=True)
        (out / "m029-apply.txt").write_text(text + ("\n-- stderr --\n" + err if err.strip() else ""))
        if rc != 0:
            raise Stop(f"migration 029 failed and was rolled back by its transaction: {first_error(err)}")
        say("migration 029 applied in one transaction")
    state = verify_m029_objects(db)
    (out / "m029-objects.json").write_text(scrub(json.dumps(state, indent=2)))
    if state["problems"]:
        raise Stop(f"migration 029 objects do not verify: {state['problems']}")
    say(f"objects verified: {len(state['tables'])} tables with RLS and no policies, service_role SELECT only, "
        f"{len(M029_FUNCTIONS)} SECURITY DEFINER functions (fixed search_path, service_role only), "
        f"{len(M029_HELPERS)} internal helpers (owner only), no client-role access")
    rows_before = state["rows"]
    rc, text, err = db.psql(["-f", str(M029_CHECK)], write=False, rw_rollback=True)
    (out / "m029-functional.txt").write_text(scrub(text + "\n" + err))
    if rc != 0 or "M029_FUNCTIONAL_OK" not in err + text:
        raise Stop(f"functional check failed (inside a rolled-back transaction): {first_error(err)}")
    if verify_m029_objects(db)["rows"] != rows_before:
        raise Stop("the functional check left rows behind")
    say(f"functional check passed inside a rolled-back transaction (settings CAS and audit, credential refusal, "
        f"reservation idempotency and conflict, limit enforcement, settle, double settle, uncertain charge, an "
        f"estimate never lowers it, no re-grant of a finished reservation, late reconciliation, release, monitor scope, duplicate usage id, circuit breaker and single probe, monitor state, "
        f"history, lease); rows unchanged {rows_before}")
    classes2, plan2, _ = audit(db, out, "after-029")
    after_text = (out / "audit-after-029.txt").read_text()
    removed = sorted(_fp_lines(before_text) - _fp_lines(after_text))
    added = sorted(_fp_lines(after_text) - _fp_lines(before_text))
    foreign = [l for l in added if not any(px in l for px in M029_PREFIXES)]
    rc_b, rc_a = _row_counts(before_text), _row_counts(after_text)
    changed = sorted(t for t in rc_b if rc_a.get(t) != rc_b[t])
    drift = {"removed": removed, "added_outside_029": foreign, "added_029": len(added) - len(foreign),
             "row_counts_changed": changed, "classes_after": classes2}
    (out / "m029-drift.json").write_text(scrub(json.dumps(drift, indent=2)))
    if removed or foreign or changed or any(classes2.get(n) != classes.get(n) for n in (*BASELINE, *ORDER, "020")):
        raise Stop(f"unexpected schema or data change around 029: {drift}")
    say(f"no other schema object changed; {len(rc_b)} existing tables keep their exact row counts; 001-024 classification unchanged")
    say("M029_RESULT " + ("ALREADY_APPLIED" if already else "APPLIED"))


M030_FILE = MIGRATIONS / "proposed" / "030_content_collections_listening_drills.sql"
M030_ROLLBACK = MIGRATIONS / "proposed" / "030_content_collections_listening_drills_rollback.sql"
M030_CHECK = MIGRATIONS / "verify" / "030_functional_check.sql"
M030_SHA256 = "6fdb5d2b56eb210132c15d618d48fecbe9793ef98840a49d376576a2bd67631f"
M030_ROLLBACK_SHA256 = "edcad0b8d2b557e77e662a72a7fdb9f51b3fe0e83eb1dcb5ad93ce33167b5077"
M030_TABLES = ("listening_exercises", "pronunciation_drills")
M030_FUNCTIONS = ("set_drill_status", "set_listening_status")
M030_INDEXES = ("listening_exercises.listening_exercises_pkey", "listening_exercises.listening_exercises_status_level",
                "pronunciation_drills.pronunciation_drills_pkey", "pronunciation_drills.pronunciation_drills_status_level",
                "words.words_collection_status")
M030_MARKERS = M030_TABLES + M030_FUNCTIONS + ("content_collection", "words_collection_status")
M030_VERIFY_SQL = """SELECT json_build_object(
  'tables', (SELECT coalesce(json_agg(json_build_object('name', c.relname, 'rls', c.relrowsecurity,
        'policies', (SELECT count(*) FROM pg_policies p WHERE p.schemaname = 'public' AND p.tablename = c.relname),
        'service_role', json_build_object('select', has_table_privilege('service_role', c.oid, 'SELECT'),
                                          'insert', has_table_privilege('service_role', c.oid, 'INSERT'),
                                          'update', has_table_privilege('service_role', c.oid, 'UPDATE'),
                                          'delete', has_table_privilege('service_role', c.oid, 'DELETE')),
        'clients', has_table_privilege('anon', c.oid, 'SELECT,INSERT,UPDATE,DELETE')
                   OR has_table_privilege('authenticated', c.oid, 'SELECT,INSERT,UPDATE,DELETE')) ORDER BY c.relname), '[]'::json)
     FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
     WHERE n.nspname = 'public' AND c.relkind = 'r' AND c.relname = ANY (%(tables)s)),
  'functions', (SELECT coalesce(json_agg(json_build_object('name', p.proname, 'definer', p.prosecdef,
        'service_role', has_function_privilege('service_role', p.oid, 'EXECUTE'),
        'public', has_function_privilege('public', p.oid, 'EXECUTE'),
        'anon', has_function_privilege('anon', p.oid, 'EXECUTE'),
        'authenticated', has_function_privilege('authenticated', p.oid, 'EXECUTE')) ORDER BY p.proname), '[]'::json)
     FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
     WHERE n.nspname = 'public' AND p.proname = ANY (%(functions)s)),
  'indexes', (SELECT coalesce(json_agg(i.tablename || '.' || i.indexname ORDER BY 1), '[]'::json)
     FROM pg_indexes i WHERE i.schemaname = 'public' AND (i.tablename = ANY (%(tables)s) OR i.indexname = 'words_collection_status')),
  'collection_column', (SELECT data_type FROM information_schema.columns WHERE table_schema = 'public'
     AND table_name = 'words' AND column_name = 'content_collection'),
  'collection_check', (SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conname = 'words_content_collection_check'
     AND conrelid = 'public.words'::regclass),
  'collection_rows', (SELECT count(*) FROM public.words WHERE to_jsonb(words) ? 'content_collection'
     AND to_jsonb(words)->>'content_collection' IS NOT NULL),
  'rows', (SELECT coalesce(json_object_agg(c.relname,
        (xpath('/row/n/text()', query_to_xml(format('SELECT count(*) AS n FROM public.%%I', c.relname), false, false, '')))[1]::text::bigint), '{}'::json)
     FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
     WHERE n.nspname = 'public' AND c.relkind = 'r' AND c.relname = ANY (%(tables)s)))"""


def verify_m030_objects(db) -> dict:
    v = json.loads(db.one(M030_VERIFY_SQL % {"tables": _sql_array(M030_TABLES), "functions": _sql_array(M030_FUNCTIONS)}))
    tables = {t["name"]: t for t in v["tables"] or []}
    fns = {f["name"]: f for f in v["functions"] or []}
    problems = []
    if sorted(tables) != sorted(M030_TABLES):
        problems.append(f"tables {sorted(tables)}")
    if sorted(fns) != sorted(M030_FUNCTIONS) or len(v["functions"] or []) != len(M030_FUNCTIONS):
        problems.append(f"functions {sorted(fns)} (overloads or missing)")
    missing_idx = sorted(set(M030_INDEXES) - set(v.get("indexes") or []))
    if missing_idx:
        problems.append(f"indexes missing: {missing_idx}")
    if v.get("collection_column") != "text":
        problems.append("words.content_collection missing")
    if not all(f"'{c}'" in (v.get("collection_check") or "") for c in ("real_world_english", "idioms_expressions", "phrasal_verbs")):
        problems.append("words_content_collection_check missing or different")
    for name, t in tables.items():
        if t["rls"] is not True or t["policies"]:
            problems.append(f"{name}: RLS {t['rls']} policies {t['policies']}")
        if t["service_role"] != {"select": True, "insert": True, "update": True, "delete": False}:
            problems.append(f"{name}: service_role privileges {t['service_role']}")
        if t["clients"]:
            problems.append(f"{name}: a client role has privileges")
    for name, f in fns.items():
        if f["definer"] or not f["service_role"] or f["anon"] or f["authenticated"] or f["public"]:
            problems.append(f"{name}: security {f}")
    v["rows"] = {t: int(db.one(f"SELECT count(*) FROM public.{t}")) for t in M030_TABLES if t in tables}
    v["present"] = bool(tables or fns or v.get("collection_column"))
    v["problems"] = problems
    return v


def stage_m030(db, out, api, expect_fingerprint=""):
    """Migration 030 once: content collections, listening exercises, pronunciation drills (additive)."""
    if _sha(M030_FILE) != M030_SHA256 or _sha(M030_ROLLBACK) != M030_ROLLBACK_SHA256:
        raise Stop("migration 030 or its rollback differs from the reviewed file (SHA-256)")
    if not M030_CHECK.read_text().rstrip().endswith("ROLLBACK;"):
        raise Stop("the 030 verification script must end in ROLLBACK")
    say(f"migration 030 file unchanged: sha256 {M030_SHA256[:16]}; rollback {M030_ROLLBACK_SHA256[:16]}")
    pre = stage_ai_audit(db, out, api)
    fp = pre["identity"]["project_ref_sha256_12"]
    if not re.fullmatch(r"[0-9a-f]{12}", expect_fingerprint or ""):
        raise Stop("m030 needs --expect-fingerprint (12 hex digits from a previous ai-audit run)")
    if fp != expect_fingerprint:
        raise Stop(f"project fingerprint {fp} differs from the expected {expect_fingerprint}: wrong database")
    classes, plan, _ = audit(db, out, "before-030")
    if any(classes.get(n) != "A" for n in (*BASELINE, *ORDER)) or classes.get("020") not in ("A", "B") or plan["stop"]:
        raise Stop(f"migrations 001-024 are not all applied as reviewed: {classes} {plan['stop']}")
    before_text = (out / "audit-before-030.txt").read_text()
    state = verify_m030_objects(db)
    already = state["present"]
    if already:
        if state["problems"]:
            raise Stop(f"migration 030 is partly present: {state['problems']}; nothing applied, an operator decides")
        say("migration 030 is ALREADY APPLIED: not applied again; verifying only")
    else:
        rc, text, err = db.psql(["-1", "-f", str(M030_FILE)], write=True)
        (out / "m030-apply.txt").write_text(text + ("\n-- stderr --\n" + err if err.strip() else ""))
        if rc != 0:
            raise Stop(f"migration 030 failed and was rolled back by its transaction: {first_error(err)}")
        say("migration 030 applied in one transaction")
    state = verify_m030_objects(db)
    (out / "m030-objects.json").write_text(scrub(json.dumps(state, indent=2)))
    if state["problems"]:
        raise Stop(f"migration 030 objects do not verify: {state['problems']}")
    say(f"objects verified: {len(M030_TABLES)} tables with RLS and no policies, service_role SELECT/INSERT/UPDATE, "
        f"{len(M030_FUNCTIONS)} status functions (service_role only), words.content_collection with its CHECK and index")
    rows_before = state["rows"]
    rc, text, err = db.psql(["-f", str(M030_CHECK)], write=False, rw_rollback=True)
    (out / "m030-functional.txt").write_text(scrub(text + "\n" + err))
    if rc != 0 or "M030_FUNCTIONAL_OK" not in err + text:
        raise Stop(f"functional check failed (inside a rolled-back transaction): {first_error(err)}")
    if verify_m030_objects(db)["rows"] != rows_before:
        raise Stop("the functional check left rows behind")
    say(f"functional check passed inside a rolled-back transaction (defaults, status change, conflict, not found, "
        f"audit rows, reviewed_by, pair and collection CHECKs); rows unchanged {rows_before}")
    classes2, plan2, _ = audit(db, out, "after-030")
    after_text = (out / "audit-after-030.txt").read_text()
    removed = sorted(_fp_lines(before_text) - _fp_lines(after_text))
    added = sorted(_fp_lines(after_text) - _fp_lines(before_text))
    foreign = [l for l in added if not any(px in l for px in M030_MARKERS)]
    rc_b, rc_a = _row_counts(before_text), _row_counts(after_text)
    changed = sorted(t for t in rc_b if rc_a.get(t) != rc_b[t])
    drift = {"removed": removed, "added_outside_030": foreign, "added_030": len(added) - len(foreign),
             "row_counts_changed": changed, "classes_after": classes2}
    (out / "m030-drift.json").write_text(scrub(json.dumps(drift, indent=2)))
    if removed or foreign or changed or any(classes2.get(n) != classes.get(n) for n in (*BASELINE, *ORDER, "020")):
        raise Stop(f"unexpected schema or data change around 030: {drift}")
    say(f"no other schema object changed; {len(rc_b)} existing tables keep their exact row counts; 001-024 classification unchanged")
    say("M030_RESULT " + ("ALREADY_APPLIED" if already else "APPLIED"))


# ------------------------------------------------------------------ generation-job audit (read-only, counts only)

JOBS_AUDIT_SQL = """SELECT json_build_object(
  'jobs', (SELECT count(*) FROM public.ai_generation_jobs),
  'by_status', (SELECT coalesce(json_object_agg(status, n), '{}'::json)
                FROM (SELECT status, count(*) AS n FROM public.ai_generation_jobs GROUP BY status) s),
  'status_column_differs_from_record', (SELECT count(*) FROM public.ai_generation_jobs WHERE job->>'status' IS DISTINCT FROM status),
  'id_differs_from_record', (SELECT count(*) FROM public.ai_generation_jobs WHERE job->>'id' IS DISTINCT FROM id),
  'running_without_worker', (SELECT count(*) FROM public.ai_generation_jobs WHERE status = 'RUNNING' AND worker_id IS NULL),
  'running_without_lease', (SELECT count(*) FROM public.ai_generation_jobs WHERE status = 'RUNNING' AND lease_expires_at IS NULL),
  'running_lease_expired', (SELECT count(*) FROM public.ai_generation_jobs WHERE status = 'RUNNING' AND lease_expires_at < now()),
  'queued_older_than_1h', (SELECT count(*) FROM public.ai_generation_jobs WHERE status = 'QUEUED' AND created_at < now() - interval '1 hour'),
  'terminal_holding_worker_or_lease', (SELECT count(*) FROM public.ai_generation_jobs
        WHERE status IN ('COMPLETED', 'PARTIAL', 'FAILED', 'CANCELLED') AND (worker_id IS NOT NULL OR lease_expires_at > now())),
  'overshoot', (SELECT count(*) FROM public.ai_generation_jobs WHERE valid_count > requested_count),
  'completed_below_requested', (SELECT count(*) FROM public.ai_generation_jobs WHERE status = 'COMPLETED' AND valid_count < requested_count),
  'duplicate_active_settings', (SELECT count(*) FROM (SELECT settings_signature FROM public.ai_generation_jobs
        WHERE status IN ('QUEUED', 'RUNNING') AND settings_signature IS NOT NULL GROUP BY 1 HAVING count(*) > 1) d),
  'duplicate_idempotency_keys', (SELECT count(*) FROM (SELECT admin_id, idempotency_key FROM public.ai_generation_jobs
        WHERE idempotency_key IS NOT NULL GROUP BY 1, 2 HAVING count(*) > 1) d),
  'updated_before_created', (SELECT count(*) FROM public.ai_generation_jobs WHERE updated_at < created_at),
  'created_in_future', (SELECT count(*) FROM public.ai_generation_jobs WHERE created_at > now() + interval '5 minutes'),
  'version_min', (SELECT min(version) FROM public.ai_generation_jobs),
  'version_max', (SELECT max(version) FROM public.ai_generation_jobs),
  'requested_total', (SELECT coalesce(sum(requested_count), 0) FROM public.ai_generation_jobs),
  'valid_total', (SELECT coalesce(sum(valid_count), 0) FROM public.ai_generation_jobs),
  'oldest_created_day', (SELECT to_char(min(created_at), 'YYYY-MM-DD') FROM public.ai_generation_jobs),
  'newest_updated_day', (SELECT to_char(max(updated_at), 'YYYY-MM-DD') FROM public.ai_generation_jobs),
  'words', (SELECT count(*) FROM public.words),
  'words_by_provenance_status', (SELECT coalesce(json_object_agg(k, n), '{}'::json) FROM (
        SELECT coalesce(provenance, '?') || '/' || coalesce(status, '?') AS k, count(*) AS n FROM public.words GROUP BY 1) w),
  'words_duplicate_canonical_key', (SELECT count(*) FROM (SELECT canonical_key FROM public.words GROUP BY 1 HAVING count(*) > 1) d),
  'words_non_ascii_headword', (SELECT count(*) FROM public.words WHERE headword ~ '[^[:ascii:]]'))"""

# Migration 029 AI state (when present): model keys, enabled flags and call counts only; never a setting's other
# fields, a prompt, a user or a request. PR13_DEPLOYED_AT: Render deploy of 3afadda (PR #13) reported success.
PR13_DEPLOYED_AT = "2026-12-15T15:03:31Z"
AI_ROUTING_AUDIT_SQL = f"""SELECT json_build_object(
  'routing_overrides', (SELECT coalesce(json_agg(key ORDER BY key), '[]'::json) FROM public.ai_settings WHERE key LIKE 'routing:%'),
  'vocabulary_generation_override_chain', (SELECT value->'chain' FROM public.ai_settings WHERE key = 'routing:vocabulary_generation'),
  'vocabulary_generation_override_enabled', (SELECT value->'enabled' FROM public.ai_settings WHERE key = 'routing:vocabulary_generation'),
  'model_enabled_flags', (SELECT coalesce(json_object_agg(substr(key, 7), value->'enabled'), '{{}}'::json) FROM public.ai_settings
        WHERE key LIKE 'model:%' AND value ? 'enabled'),
  'vocabulary_generation_since_pr13', (SELECT coalesce(json_object_agg(model, s), '{{}}'::json) FROM (
        SELECT model, json_build_object('calls', count(*), 'ok', count(*) FILTER (WHERE success),
               'fallback', count(*) FILTER (WHERE (event->>'fallback')::boolean IS TRUE)) AS s
        FROM public.ai_usage_events WHERE scope = 'app' AND task = 'vocabulary_generation' AND ts >= '{PR13_DEPLOYED_AT}'
        GROUP BY model) v),
  'vocabulary_generation_7d', (SELECT coalesce(json_object_agg(model, n), '{{}}'::json) FROM (
        SELECT model, count(*) AS n FROM public.ai_usage_events WHERE scope = 'app' AND task = 'vocabulary_generation'
        AND ts >= now() - interval '7 days' GROUP BY model) v),
  'tasks_since_pr13', (SELECT coalesce(json_object_agg(task, m), '{{}}'::json) FROM (
        SELECT task, json_object_agg(model, n) AS m FROM (SELECT task, model, count(*) AS n FROM public.ai_usage_events
        WHERE scope = 'app' AND ts >= '{PR13_DEPLOYED_AT}' GROUP BY 1, 2) x GROUP BY task) t),
  'reservations_by_status', (SELECT coalesce(json_object_agg(status, n), '{{}}'::json) FROM (
        SELECT status, count(*) AS n FROM public.ai_budget_reservations GROUP BY 1) r),
  'reservations_reserved_past_expiry', (SELECT count(*) FROM public.ai_budget_reservations
        WHERE status = 'RESERVED' AND expires_at < now()),
  'reservations_finalized_without_time', (SELECT count(*) FROM public.ai_budget_reservations
        WHERE status IN ('SETTLED', 'RELEASED') AND finalized_at IS NULL))"""

JOBS_EXPECT_ZERO = ("status_column_differs_from_record", "id_differs_from_record", "running_without_worker",
                    "running_without_lease", "terminal_holding_worker_or_lease", "overshoot", "duplicate_active_settings",
                    "duplicate_idempotency_keys", "updated_before_created", "created_in_future")


def stage_jobs_audit(db, out, api):
    """Read-only invariants of the generation-job store and the words it wrote. Counts, statuses and dates only:
    never a job record, a setting, an admin id or a word."""
    if to_bool(db.one("SELECT current_setting('transaction_read_only')")) is not True:
        raise Stop("the jobs audit session is not read-only")
    if db.one("SELECT to_regclass('public.ai_generation_jobs') IS NOT NULL") != "t":
        raise Stop("ai_generation_jobs does not exist (migration 027 not applied)")
    res = json.loads(db.one(JOBS_AUDIT_SQL))
    if db.one("SELECT to_regclass('public.ai_settings') IS NOT NULL AND to_regclass('public.ai_usage_events') IS NOT NULL") == "t":
        res["ai"] = json.loads(db.one(AI_ROUTING_AUDIT_SQL))
        ai = res["ai"]
        ai["bolt_vocabulary_generation_since_pr13"] = (ai.get("vocabulary_generation_since_pr13") or {}).get("nemotron-bolt", {})
    res["violations"] = {k: res[k] for k in JOBS_EXPECT_ZERO if res[k]}
    res["attention"] = {k: res[k] for k in ("running_lease_expired", "queued_older_than_1h") if res[k]}
    (out / "jobs-audit.json").write_text(scrub(json.dumps(res, indent=2)))
    say("jobs-audit: " + scrub(json.dumps(res)))
    if res["violations"]:
        raise Stop(f"job store invariants violated: {res['violations']}")
    return res


def to_bool(v):
    return {"on": True, "off": False, "t": True, "f": False}.get(str(v).strip().lower())


def check_main_state(classes, plan, pre) -> list[str]:
    stop = list(plan["stop"])
    stop += [f"baseline {n} is {classes.get(n)}" for n in BASELINE if classes.get(n) != "A"]
    done = [n for n in ORDER if classes.get(n) == "A"]
    todo = [n for n in ORDER if classes.get(n) == "C"]
    stop += [f"{n} is {classes.get(n)} (expected A or C)" for n in ORDER if classes.get(n) not in ("A", "C")]
    if list(ORDER[:len(done)]) != done:
        stop.append(f"applied migrations are not a prefix of the order: {done}")
    if not stop and plan["apply_in_order"] != todo:
        stop.append(f"classifier plan {plan['apply_in_order']} differs from the expected {todo}")
    if classes.get("020") not in ("A", "B", "C", "E"):
        stop.append(f"020 is {classes.get('020')}")
    for k, mig in (("p3_invalid_local_dates", "012"), ("dup_daily_plans_013", "013"),
                   ("dup_ledger_attempts_013", "013"), ("dup_completion_results_014", "014")):
        if pre[k] != 0 and mig in todo:
            stop.append(f"data pre-check {k} = {pre[k]}: that migration would stop on existing rows; an operator decides "
                        f"which rows to keep (nothing is changed by this tool)")
    return stop


def api_after_019(api, out, label):
    import prod_smoke as ps
    res = ps.quick(api, say)
    (out / f"api-after-019-{label}.json").write_text(scrub(json.dumps(res, indent=2)))
    shutil.copy(out / f"api-after-019-{label}.json", out / "api-after-019.json")
    failed = [r["check"] for r in res if not r["ok"]]
    if failed:
        raise Stop(f"API checks after 019 failed: {failed}. The service-role key or RLS needs attention; "
                   "021-024 were not applied. Nothing was reverted (reverting 019 would re-expose tables).")
    say("API works after 019 (service-role access through RLS confirmed)")


DATA_WRITING = ("012", "016", "017")      # migrations whose files UPDATE existing rows (012, 017) or users (016 column)


def stage_main(db, out, api):
    classes, plan, pre = stage_audit(db, out, api)
    stop = check_main_state(classes, plan, pre)
    if stop:
        raise Stop("not applying anything: " + "; ".join(stop))
    todo = plan["apply_in_order"]
    if not todo:
        say("nothing to apply: 010-019 and 021-024 are already present")
    if classes.get("019") == "A" and todo and api:
        api_after_019(api, out, "resume")     # a resumed run re-checks the API before 021-024
    before = snapshot(db)
    for n in todo:
        apply_file(db, n, out)
        after_classes, after_plan, _ = audit(db, out, f"after-{n}")
        idx = ORDER.index(n)
        wrong = [m for m in ORDER[:idx + 1] if after_classes.get(m) != "A"]
        wrong += [f"baseline {m}" for m in BASELINE if after_classes.get(m) != "A"]
        if wrong:
            raise Stop(f"after {n}: not fully applied: {wrong}")
        problems = post_checks(db, n, before, pre)
        if problems:
            raise Stop(f"after {n}: " + "; ".join(problems))
        if n in DATA_WRITING:
            problems = compare_snapshots(db, before, snapshot(db, before["start"]))
            if problems:
                raise Stop(f"after {n}: data preservation check failed: " + "; ".join(problems))
        say(f"verified {n}")
        if n == "019" and api:
            api_after_019(api, out, "019")
    after = snapshot(db, before["start"])
    problems = compare_snapshots(db, before, after)
    final_classes, final_plan, _ = audit(db, out, "after-main")
    if problems:
        raise Stop("data preservation check failed: " + "; ".join(problems))
    if any(final_classes.get(m) != "A" for m in ORDER) or final_plan["apply_in_order"] or final_plan["stop"]:
        raise Stop(f"final audit not as expected: {final_plan}")
    say(f"main sequence complete: {', '.join(todo) or 'nothing new'}; 020 is {final_classes.get('020')}")


_TOKEN = re.compile(r"^[A-Za-z0-9_-]{43}$")
_UID = re.compile(r"^user_[0-9a-f]{12}$")


def insert_test_raw_session(db: Db, uid: str) -> str:
    """A legacy (raw) session row for the run's own test account. Value masked, never printed."""
    tok = secrets.token_urlsafe(32)
    mask(tok)
    if not _TOKEN.match(tok) or not _UID.match(uid):
        raise Stop("unexpected token or user id format")
    sql = (f"INSERT INTO public.user_sessions (session_token, user_id, expires_at) "
           f"VALUES ('{tok}', '{uid}', now() + interval '2 hours');")
    rc, o, e = db.psql(["-1", "-q"], write=True, stdin=sql)
    if rc != 0:
        raise Stop(f"could not create the test account's legacy session: {e.strip()[:300]}")
    return tok


def stage_m020(db, out, api):
    if not api:
        raise Stop("m020 needs --api (the deployed API is tested before and after)")
    import prod_smoke as ps
    classes, plan, pre = stage_audit(db, out, api)
    not_a = [n for n in BASELINE + ORDER if classes.get(n) != "A"]
    if not_a:
        raise Stop(f"020 runs only after 001-019 and 021-024 are applied; not A: {not_a}")
    if plan["stop"] or plan["apply_in_order"]:
        raise Stop(f"the classifier does not report a clean state: {plan}")
    s = pre["sessions"]
    if classes.get("020") == "A":
        say("020 already applied (no raw session tokens); nothing to do")
        return
    if classes.get("020") not in ("B", "C"):
        raise Stop(f"020 is {classes.get('020')}: nothing to hash or not determinable; not applying")
    if s["malformed_hashed"] or s["raw_whose_hash_exists"]:
        raise Stop(f"session pre-check failed: {s}")
    acct = ps.TestAccount(api, say, mask)
    results = []
    try:
        uid = acct.register()
        results.append(ps.result("test account signs in", bool(uid)))
        results.append(ps.result("GET /api/auth/me with an existing (hashed) session", acct.me(acct.token)))
        raw1 = insert_test_raw_session(db, uid)
        raw2 = insert_test_raw_session(db, uid)
        results.append(ps.result("GET /api/auth/me with an existing legacy (raw) session", acct.me(raw1)))
        if not all(r["ok"] for r in results):
            raise Stop(f"session checks before 020 failed: {results}")
        say("session checks passed; applying 020")
        before = session_counts(db)
        apply_file(db, "020", out)
        after = session_counts(db)
        say(f"sessions before 020: {before}; after: {after}")
        results.append(ps.result("no raw session token left", after["raw"] == 0, after))
        results.append(ps.result("every session row now in the h1: format", after["malformed_hashed"] == 0, after))
        results.append(ps.result("hashed session still valid after 020", acct.me(acct.token)))
        results.append(ps.result("a legacy session hashed by 020 is accepted by the API", acct.me(raw2)))
        results.append(ps.result("the session upgraded by the API before 020 still works", acct.me(raw1)))
    finally:
        results.append(ps.result("test account deleted", acct.delete()))
        (out / "m020-results.json").write_text(scrub(json.dumps(results, indent=2)))
    classes, plan, _ = audit(db, out, "after-020")
    results.append(ps.result("audit: 020 is A", classes.get("020") == "A", classes.get("020")))
    (out / "m020-results.json").write_text(scrub(json.dumps(results, indent=2)))
    failed = [r["check"] for r in results if not r["ok"]]
    for r in results:
        say(("PASS " if r["ok"] else "FAIL ") + r["check"])
    if failed:
        raise Stop(f"020 checks failed: {failed}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("stage", choices=("audit", "main", "m020", "ai-audit", "m027", "m029", "m030", "jobs-audit"))
    ap.add_argument("--expect-fingerprint", default="", help="m027: the project fingerprint printed by ai-audit")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--api", help="deployed API base URL, e.g. https://vocabist-api-staging.onrender.com")
    ap.add_argument("--allow-local", action="store_true", help="CI rehearsal only: accept a localhost database")
    ap.add_argument("--confirm", default="", help='writes need "apply-main" (main) or "hash-sessions" (m020)')
    args = ap.parse_args(argv)
    args.out.mkdir(parents=True, exist_ok=True)
    need = {"main": "apply-main", "m020": "hash-sessions", "m027": "apply-027", "m029": "apply-029",
            "m030": "apply-030"}.get(args.stage)
    if need and args.confirm != need:
        say(f"STOP: stage {args.stage} writes to the database and needs --confirm {need}")
        return 1
    if args.stage == "main" and not args.api and not args.allow_local:
        say("STOP: stage main against a real database needs --api (the API is checked right after 019)")
        return 1
    db = None
    try:
        verify_reviewed_files()
        db = Db(args.allow_local)
        say(f"server {db.one('SHOW server_version')}, database reachable (read-only check)")
        if args.stage == "m027":
            stage_m027(db, args.out, args.api, args.expect_fingerprint)
        elif args.stage == "m029":
            stage_m029(db, args.out, args.api, args.expect_fingerprint)
        elif args.stage == "m030":
            stage_m030(db, args.out, args.api, args.expect_fingerprint)
        else:
            {"audit": stage_audit, "main": stage_main, "m020": stage_m020, "ai-audit": stage_ai_audit,
             "jobs-audit": stage_jobs_audit}[args.stage](db, args.out, args.api)
        say(f"stage {args.stage}: OK")
        return 0
    except Stop as e:
        say(f"STOP: {e}")
        (args.out / "STOP.txt").write_text(scrub(str(e)) + "\n")
        return 1
    except Exception as e:      # no traceback: it could carry connection details
        say(f"STOP (unexpected error): {type(e).__name__}: {scrub(str(e))[:500]}")
        (args.out / "STOP.txt").write_text(scrub(f"unexpected error: {type(e).__name__}: {e}")[:2000] + "\n")
        return 1
    finally:
        if db:
            db.close()
        for f in args.out.glob("*"):          # last line of defence for artifacts
            if f.is_file():
                t = f.read_text(errors="replace")
                if any(s and s in t for s in _SECRETS):
                    f.write_text(scrub(t))


if __name__ == "__main__":
    sys.exit(main())
