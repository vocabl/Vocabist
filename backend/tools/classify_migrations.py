"""Classify which repository migrations a database already has, from a read-only audit.

    psql "$AUDIT_DB_URL" -X -v ON_ERROR_STOP=1 -f backend/migrations/staging_audit.sql > audit.txt
    python backend/tools/classify_migrations.py audit.txt            # table + apply plan
    python backend/tools/classify_migrations.py audit.txt --json     # machine-readable

Needs only the Python standard library and the migration files. It never connects to a
database: it reads the "fp|..." lines that staging_audit.sql prints and compares them with
what each migration file creates.

Classes (docs/SUPABASE_EXISTING_DATABASE_RECONCILIATION.md):
  A  fully applied      every object the migration creates exists with the expected definition
  B  partially applied  some objects exist, some are missing; nothing contradicts the file
  C  not applied        none of its objects exist (a function at an OLDER migration's
                        version counts as missing for the newer migration)
  D  conflicting        an object exists with a different definition: other column type or
                        nullability, a function body that matches no repository version, an
                        extra overload, a constraint without the expected rule
  E  not determinable   the audit holds no evidence for it (e.g. 020 with no sessions)

What is compared:
  tables (existence; RLS where the migration enables it), columns (type and NOT NULL),
  indexes (existence and table), named constraints (existence and table), functions (MD5 of
  the body with whitespace runs collapsed, which is what PostgreSQL stores in prosrc, so a
  file pasted into the SQL editor with other line endings still matches), 019 (RLS on and
  no client-role grants on every 001-009 table), 020 (raw vs hashed session-token counts),
  and the data pre-checks of 013 and 014 (existing duplicates those migrations refuse).
Not compared (reported as limits): column defaults, CHECK bodies other than 023's category
rule, index column lists, comments, and the data backfills of 012, 013 and 017.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

MIGRATIONS_DIR = Path(__file__).resolve().parent.parent / "migrations"

# Dependencies stated in each migration header ("-- Depends :"); tests/test_classify_migrations.py
# checks that every header still names these numbers.
DEPENDS: dict[str, tuple[str, ...]] = {
    "001": (), "002": ("001",), "003": ("001",), "004": ("002", "003"), "005": ("002", "003"),
    "006": ("003",), "007": ("001", "002", "003", "004", "005", "006"), "008": (),
    "009": ("002",),
    "010": ("003",), "011": ("003",), "012": ("004", "006", "011"), "013": ("012",),
    "014": ("003", "004", "006"), "015": ("003", "013", "014"), "016": ("003",),
    "017": ("004", "006", "012", "013", "015"), "018": ("002",),
    "019": (), "020": ("003",), "021": ("001", "002", "018"), "022": ("003", "018"),
    "023": ("002", "018", "022"), "024": ("018",),
}
IN_SCOPE = tuple(f"{n:03d}" for n in range(10, 25))

# Tables that only migration 019 protects (created by 001-009 without RLS or revokes).
RLS_BASELINE_TABLES = (
    "topics", "exams", "articles", "words", "users", "user_sessions", "profiles", "subscriptions",
    "user_word_progress", "saved_words", "study_sessions", "ai_coach_content", "ai_coach_usage",
    "tts_cache", "analytics_events", "word_embeddings", "embedding_jobs",
)

# An object a later migration re-creates in a recognisable way: the live definition must
# contain this text for the later migration to count it as present.
CONSTRAINT_MARKERS = {("023", "scenarios.scenarios_category_check"): "meeting_people"}

TYPE_MAP = {
    "TEXT": "text", "BIGSERIAL": "bigint", "SERIAL": "integer", "BIGINT": "bigint",
    "INTEGER": "integer", "INT": "integer", "SMALLINT": "smallint", "BOOLEAN": "boolean",
    "JSONB": "jsonb", "JSON": "json", "DATE": "date", "TIMESTAMPTZ": "timestamp with time zone",
    "TIMESTAMP": "timestamp without time zone", "DOUBLE PRECISION": "double precision",
    "REAL": "real", "UUID": "uuid", "BYTEA": "bytea", "INET": "inet", "TEXT[]": "text[]", "INTEGER[]": "integer[]",
}
_TYPE_RE = (r"(?P<type>DOUBLE\s+PRECISION|TIMESTAMP\s+WITH\s+TIME\s+ZONE|VARCHAR\s*\(\s*\d+\s*\)|"
            r"NUMERIC\s*\(\s*\d+\s*(?:,\s*\d+\s*)?\)|vector\s*\(\s*\d+\s*\)|"
            r"(?:TEXT|INTEGER|BIGINT|SMALLINT|INT|BOOLEAN|JSONB|JSON|DATE|TIMESTAMPTZ|TIMESTAMP|"
            r"BIGSERIAL|SERIAL|REAL|UUID|NUMERIC|BYTEA|INET)(?:\[\])?)")
_COLUMN_LINE = re.compile(r"^\s+(?P<name>[a-z_][a-z0-9_]*)\s+" + _TYPE_RE + r"(?P<rest>.*)$", re.I)
_ADD_COLUMN = re.compile(r"ADD\s+COLUMN\s+IF\s+NOT\s+EXISTS\s+(?P<name>[a-z_][a-z0-9_]*)\s+" + _TYPE_RE
                         + r"(?P<rest>[^,;\n]*)", re.I)
_ALTER_TABLE = re.compile(r"ALTER\s+TABLE\s+(?:IF\s+EXISTS\s+)?(?:ONLY\s+)?public\.([a-z_][a-z0-9_]*)", re.I)
_CREATE_TABLE = re.compile(r"CREATE\s+TABLE\s+IF\s+NOT\s+EXISTS\s+public\.([a-z_][a-z0-9_]*)\s*\(", re.I)
_CREATE_INDEX = re.compile(r"CREATE\s+(UNIQUE\s+)?INDEX\s+(?:CONCURRENTLY\s+)?IF\s+NOT\s+EXISTS\s+([a-z_][a-z0-9_]*)\s+ON\s+(?:ONLY\s+)?public\.([a-z_][a-z0-9_]*)", re.I)
_ADD_CONSTRAINT = re.compile(r"ALTER\s+TABLE\s+(?:ONLY\s+)?public\.([a-z_][a-z0-9_]*)\s+ADD\s+CONSTRAINT\s+([a-z_][a-z0-9_]*)", re.I)
_ENABLE_RLS = re.compile(r"ALTER\s+TABLE\s+public\.([a-z_][a-z0-9_]*)\s+ENABLE\s+ROW\s+LEVEL\s+SECURITY", re.I)
_FUNCTION = re.compile(r"CREATE\s+OR\s+REPLACE\s+FUNCTION\s+public\.([a-z_][a-z0-9_]*)\s*\(", re.I)


def normalise_type(raw: str) -> str:
    t = re.sub(r"\s+", " ", raw.strip())
    up = t.upper()
    if up in TYPE_MAP:
        return TYPE_MAP[up]
    m = re.fullmatch(r"VARCHAR ?\( ?(\d+) ?\)", up)
    if m:
        return f"character varying({m.group(1)})"
    m = re.fullmatch(r"NUMERIC ?\( ?(\d+) ?(?:, ?(\d+) ?)?\)", up)
    if m:
        return f"numeric({m.group(1)},{m.group(2) or 0})"
    m = re.fullmatch(r"VECTOR ?\( ?(\d+) ?\)", up)
    if m:
        return f"vector({m.group(1)})"
    if up == "TIMESTAMP WITH TIME ZONE":
        return "timestamp with time zone"
    return t.lower()


def body_digest(body: str) -> str:
    """MD5 of a function body with whitespace runs collapsed (same as staging_audit.sql)."""
    return hashlib.md5(re.sub(r"\s+", " ", body).strip().encode()).hexdigest()


def _strip_line_comments(sql: str) -> str:
    # Remove "-- ..." to end of line, outside single-quoted strings (dollar bodies are
    # extracted separately, before this is used for DDL matching).
    out = []
    for line in sql.splitlines():
        in_str = False
        cut = len(line)
        i = 0
        while i < len(line):
            ch = line[i]
            if ch == "'":
                in_str = not in_str
            elif not in_str and line.startswith("--", i):
                cut = i
                break
            i += 1
        out.append(line[:cut])
    return "\n".join(out)


@dataclass
class Expected:
    number: str
    name: str
    tables: dict[str, dict[str, tuple[str, bool]]] = field(default_factory=dict)
    columns: dict[str, tuple[str, bool]] = field(default_factory=dict)   # "table.col" -> (type, notnull), ADD COLUMN
    indexes: dict[str, str] = field(default_factory=dict)                # name -> table
    constraints: set[str] = field(default_factory=set)                   # "table.name"
    rls: set[str] = field(default_factory=set)
    functions: dict[str, str] = field(default_factory=dict)              # name -> body digest (last in file)


def _column_from(match: re.Match) -> tuple[str, bool]:
    rest = match.group("rest").upper()
    raw_type = match.group("type")
    notnull = ("NOT NULL" in rest or "PRIMARY KEY" in rest
               or raw_type.upper().startswith(("BIGSERIAL", "SERIAL")))
    return normalise_type(raw_type), notnull


def _table_block(sql: str, start: int) -> str:
    """Text inside the parentheses of CREATE TABLE ... ( starting at index `start` (the '(')."""
    depth, i, in_str = 0, start, False
    while i < len(sql):
        ch = sql[i]
        if ch == "'":
            in_str = not in_str
        elif not in_str:
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
                if depth == 0:
                    return sql[start + 1:i]
        i += 1
    raise ValueError("unterminated CREATE TABLE")


def parse_migration(number: str, name: str, sql: str) -> Expected:
    exp = Expected(number, name)
    # 1. Function bodies (every function in these files is "AS $$ ... $$").
    for m in _FUNCTION.finditer(sql):
        open_at = sql.find("$$", m.end())
        close_at = sql.find("$$", open_at + 2)
        if open_at < 0 or close_at < 0:
            raise ValueError(f"{name}: no $$ body for {m.group(1)}")
        exp.functions[m.group(1)] = body_digest(sql[open_at + 2:close_at])
    ddl = _strip_line_comments(sql)
    # 2. Tables and their columns.
    for m in _CREATE_TABLE.finditer(ddl):
        block = _table_block(ddl, m.end() - 1)
        cols: dict[str, tuple[str, bool]] = {}
        for line in block.splitlines():
            cm = _COLUMN_LINE.match(line)
            if cm and cm.group("name").upper() not in {"CONSTRAINT", "PRIMARY", "UNIQUE", "CHECK", "FOREIGN", "EXCLUDE"}:
                cols[cm.group("name")] = _column_from(cm)
        exp.tables[m.group(1)] = cols
    # 3. Added columns (attributed to the nearest preceding ALTER TABLE public.<t>).
    for m in _ADD_COLUMN.finditer(ddl):
        tables = list(_ALTER_TABLE.finditer(ddl, 0, m.start()))
        if not tables:
            raise ValueError(f"{name}: ADD COLUMN {m.group('name')} without ALTER TABLE")
        exp.columns[f"{tables[-1].group(1)}.{m.group('name')}"] = _column_from(m)
    for m in _CREATE_INDEX.finditer(ddl):
        exp.indexes[m.group(2)] = m.group(3)
    for m in _ADD_CONSTRAINT.finditer(ddl):
        exp.constraints.add(f"{m.group(1)}.{m.group(2)}")
    for m in _ENABLE_RLS.finditer(ddl):
        exp.rls.add(m.group(1))
    return exp


def load_expectations(migrations_dir: Path = MIGRATIONS_DIR) -> list[Expected]:
    out = []
    for path in sorted(migrations_dir.glob("[0-9][0-9][0-9]_*.sql")):
        number = path.name[:3]
        if number == "000":
            continue          # historical consolidated file, not part of the sequence
        out.append(parse_migration(number, path.name, path.read_text(encoding="utf-8")))
    return out


# ---------------------------------------------------------------- audit output

@dataclass
class Live:
    meta: dict[str, str] = field(default_factory=dict)
    tables: dict[str, bool] = field(default_factory=dict)                 # name -> rls
    columns: dict[str, tuple[str, bool]] = field(default_factory=dict)
    indexes: dict[str, str] = field(default_factory=dict)
    constraints: dict[str, str] = field(default_factory=dict)             # "table.name" -> definition
    functions: dict[str, list[dict]] = field(default_factory=dict)        # name -> overloads
    grants: dict[str, list[str]] = field(default_factory=dict)            # table -> ["anon:SELECT,..."]
    extensions: dict[str, str] = field(default_factory=dict)
    sessions: tuple[int, int, int] | None = None
    prechecks: list[tuple[str, str, int]] = field(default_factory=list)   # (migration, what, count)


def _bool(v: str) -> bool:
    return v.strip().lower() in {"t", "true"}


def parse_audit(text: str) -> Live:
    live = Live()
    for raw in text.splitlines():
        line = raw.strip()
        if not line.startswith("fp|"):
            continue
        parts = line.split("|")
        kind = parts[1]
        if kind == "meta":
            live.meta[parts[2]] = "|".join(parts[3:])
        elif kind == "table":
            live.tables[parts[2]] = _bool(parts[3])
        elif kind == "column":
            live.columns[parts[2]] = (parts[3], _bool(parts[4]))
        elif kind == "index":
            live.indexes[parts[2]] = parts[3]
        elif kind == "constraint":
            live.constraints[parts[2]] = "|".join(parts[4:])
        elif kind == "function":
            live.functions.setdefault(parts[2], []).append({
                "args": parts[3], "digest": parts[4], "security_definer": _bool(parts[5]),
                "settings": parts[6], "client_execute": _bool(parts[7]) if len(parts) > 7 else None})
        elif kind == "grant":
            live.grants.setdefault(parts[2], []).append(f"{parts[3]}:{parts[4]}")
        elif kind == "extension":
            live.extensions[parts[2]] = parts[3]
        elif kind == "sessions":
            live.sessions = (int(parts[2]), int(parts[3]), int(parts[4]))
        elif kind == "precheck":
            live.prechecks.append((parts[2], parts[3], int(parts[4])))
    if live.meta.get("end") != "ok":
        raise ValueError("audit output is incomplete: no 'fp|meta|end|ok' line (did the script stop on an error?)")
    return live


# ---------------------------------------------------------------- classification

OK, MISSING, DIFFERENT = "ok", "missing", "different"


@dataclass
class Result:
    number: str
    name: str
    cls: str
    checks: list[tuple[str, str, str]]   # (object, state, note)
    notes: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {"migration": self.number, "file": self.name, "class": self.cls,
                "checks": [{"object": o, "state": s, "note": n} for o, s, n in self.checks],
                "notes": self.notes}


def _function_versions(exps: list[Expected]) -> dict[str, list[tuple[str, str]]]:
    versions: dict[str, list[tuple[str, str]]] = {}
    for e in exps:
        for fname, digest in e.functions.items():
            versions.setdefault(fname, []).append((e.number, digest))
    return versions


def _first_creator(exps: list[Expected]) -> dict[tuple[str, str], str]:
    """(kind, object) -> number of the first migration that creates it."""
    first: dict[tuple[str, str], str] = {}
    for e in exps:
        keys = ([("table", t) for t in e.tables] + [("column", c) for c in e.columns]
                + [("column", f"{t}.{c}") for t, cols in e.tables.items() for c in cols]
                + [("index", i) for i in e.indexes] + [("constraint", c) for c in e.constraints])
        for k in keys:
            first.setdefault(k, e.number)
    return first


def _classify_states(states: list[str]) -> str:
    if not states:
        return "E"
    if DIFFERENT in states:
        return "D"
    if all(s == OK for s in states):
        return "A"
    if all(s == MISSING for s in states):
        return "C"
    return "B"


def _check_column(live: Live, key: str, want: tuple[str, bool]) -> tuple[str, str]:
    have = live.columns.get(key)
    if have is None:
        return MISSING, ""
    # Migration 032 intentionally drops NOT NULL on tts_cache.audio when adding tts_cache.object_key for R2 storage.
    if key == "tts_cache.audio" and "tts_cache.object_key" in live.columns and have == ("bytea", False):
        return OK, ""
    if have[0] != want[0] or have[1] != want[1]:
        return DIFFERENT, f"expected {want[0]}{' NOT NULL' if want[1] else ''}, found {have[0]}{' NOT NULL' if have[1] else ''}"
    return OK, ""


def classify(exps: list[Expected], live: Live) -> list[Result]:
    versions = _function_versions(exps)
    first = _first_creator(exps)
    results = []
    for e in exps:
        checks: list[tuple[str, str, str]] = []
        notes: list[str] = []
        if e.number == "019":
            for t in RLS_BASELINE_TABLES:
                if t not in live.tables:
                    continue
                problems = []
                if not live.tables[t]:
                    problems.append("RLS off")
                if live.grants.get(t):
                    problems.append("client grants: " + "; ".join(live.grants[t]))
                checks.append((f"table {t}: RLS on, no client grants", MISSING if problems else OK, ", ".join(problems)))
            notes.append("019 has no objects of its own; it is judged by RLS and client-role grants on the 001-009 tables.")
            results.append(Result(e.number, e.name, _classify_states([s for _, s, _ in checks]), checks, notes))
            continue
        if e.number == "020":
            if live.sessions is None:
                checks.append(("user_sessions.session_token", MISSING, "column not present"))
                cls = "E"
            else:
                total, hashed, raw = live.sessions
                checks.append(("session tokens", OK if raw == 0 else MISSING, f"{total} sessions: {hashed} hashed, {raw} raw"))
                if total == 0:
                    cls = "E"
                    notes.append("No sessions: nothing to hash, so 020 cannot be told apart from 'not applied'. Harmless either way.")
                elif raw == 0:
                    cls = "A"
                elif hashed == 0:
                    cls = "C"
                else:
                    cls = "B"
                    notes.append("Mixed raw and hashed rows also appear without 020 once the session-hashing API is live "
                                 "(it re-hashes a raw row on first use).")
            notes.append("020 changes data only; nothing in the schema shows it.")
            results.append(Result(e.number, e.name, cls, checks, notes))
            continue

        for t, cols in e.tables.items():
            if first.get(("table", t)) != e.number:
                continue
            if t not in live.tables:
                checks.append((f"table {t}", MISSING, ""))
                continue
            checks.append((f"table {t}", OK, ""))
            for c, want in cols.items():
                state, note = _check_column(live, f"{t}.{c}", want)
                # a column missing from an existing table means the table was made differently
                checks.append((f"column {t}.{c}", DIFFERENT if state == MISSING else state, note or ("not in the live table" if state == MISSING else "")))
        for key, want in e.columns.items():
            if first.get(("column", key)) != e.number:
                continue
            state, note = _check_column(live, key, want)
            checks.append((f"column {key}", state, note))
        for idx, table in e.indexes.items():
            if first.get(("index", idx)) != e.number:
                continue
            have = live.indexes.get(idx)
            if have is None:
                checks.append((f"index {idx}", MISSING, ""))
            elif have != table:
                checks.append((f"index {idx}", DIFFERENT, f"on {have}, expected on {table}"))
            else:
                checks.append((f"index {idx}", OK, ""))
        for con in sorted(e.constraints):
            marker = CONSTRAINT_MARKERS.get((e.number, con))
            if first.get(("constraint", con)) != e.number and marker is None:
                continue
            have = live.constraints.get(con)
            if have is None:
                checks.append((f"constraint {con}", MISSING, ""))
            elif marker is not None and marker not in have:
                checks.append((f"constraint {con}", MISSING, f"present but without {marker!r} (an earlier version)"))
            else:
                checks.append((f"constraint {con}", OK, ""))
        for t in sorted(e.rls):
            if t in live.tables:
                checks.append((f"RLS on {t}", OK if live.tables[t] else DIFFERENT, "" if live.tables[t] else "RLS is off"))
        for fname, digest in e.functions.items():
            overloads = live.functions.get(fname, [])
            mine = [n for n, d in versions[fname] if d == digest]
            if not overloads:
                checks.append((f"function {fname}()", MISSING, ""))
                continue
            if len(overloads) > 1:
                checks.append((f"function {fname}()", DIFFERENT, f"{len(overloads)} overloads: "
                               + "; ".join(o["args"] for o in overloads)))
                continue
            live_digest = overloads[0]["digest"]
            matches = [n for n, d in versions[fname] if d == live_digest]
            if not matches:
                checks.append((f"function {fname}()", DIFFERENT, "body matches no repository version (edited by hand?)"))
            elif max(matches) >= max(mine):
                later = max(matches)
                checks.append((f"function {fname}()", OK, "" if later == e.number else f"replaced by {later}, as expected"))
            else:
                checks.append((f"function {fname}()", MISSING, f"present at the version of {max(matches)}"))
            if overloads[0].get("client_execute"):
                notes.append(f"{fname}() is executable by anon/authenticated/PUBLIC (expected: service_role only).")
        if e.number in ("012", "013", "017"):
            notes.append("Its data backfill is not checked (no schema trace).")
        results.append(Result(e.number, e.name, _classify_states([s for _, s, _ in checks]), checks, notes))
    return results


def dependency_findings(results: list[Result]) -> list[str]:
    by = {r.number: r.cls for r in results}
    out = []
    for r in results:
        if r.cls in ("A", "B"):
            for dep in DEPENDS.get(r.number, ()):
                if by.get(dep) == "C":
                    out.append(f"{r.number} is {r.cls} but its dependency {dep} is not applied (C): applied out of order")
    return out


def apply_plan(results: list[Result], live: Live | None = None) -> dict:
    """Which in-scope migrations to apply, in order, or why to stop."""
    by = {r.number: r for r in results}
    stop = [f"{n} is {by[n].cls}" for n in IN_SCOPE if n in by and n != "020" and by[n].cls in ("B", "D", "E")]
    for number, what, count in (live.prechecks if live else []):
        if count > 0 and number in by and by[number].cls == "C":
            stop.append(f"{number} would stop on existing data: {count} {what} (see the migration's message; an operator decides which rows to keep)")
    baseline = [f"{r.number} is {r.cls}" for r in results if r.number < "010" and r.cls != "A"]
    stop += dependency_findings(results)
    if baseline:
        stop.append("baseline 001-009 not fully present: " + ", ".join(baseline))
    apply = [n for n in IN_SCOPE if n in by and n != "020" and by[n].cls == "C"]
    return {"stop": stop, "apply_in_order": [] if stop else apply,
            "020": by["020"].cls if "020" in by else "E",
            "020_rule": "apply only after the deployed API is verified to accept hashed sessions "
                        "(GET /api/auth/me with an existing session), and never roll the API back past session hashing"}


def parse_expect(spec: str) -> dict[str, set[str]]:
    out: dict[str, set[str]] = {}
    for item in filter(None, (s.strip() for s in spec.split(","))):
        nums, classes = item.split(":")
        allowed = set(classes.split("|"))
        if "-" in nums:
            lo, hi = (int(x) for x in nums.split("-"))
            for n in range(lo, hi + 1):
                out[f"{n:03d}"] = allowed
        else:
            out[f"{int(nums):03d}"] = allowed
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("audit", type=Path, help="output of migrations/staging_audit.sql")
    ap.add_argument("--migrations", type=Path, default=MIGRATIONS_DIR)
    ap.add_argument("--json", action="store_true", help="print JSON instead of a table")
    ap.add_argument("--verbose", action="store_true", help="list every checked object")
    ap.add_argument("--expect", help='fail unless classes match, e.g. "001-019:A,020:A|E,021-024:A"')
    args = ap.parse_args(argv)
    live = parse_audit(args.audit.read_text(encoding="utf-8", errors="replace"))
    results = classify(load_expectations(args.migrations), live)
    plan = apply_plan(results, live)
    if args.json:
        print(json.dumps({"results": [r.as_dict() for r in results], "plan": plan}, indent=2))
    else:
        for r in results:
            ok = sum(1 for _, s, _ in r.checks if s == OK)
            print(f"{r.number}  {r.cls}  {ok}/{len(r.checks)} objects as expected  {r.name}")
            for obj, state, note in r.checks:
                if args.verbose or state != OK or r.cls in ("B", "D"):
                    print(f"       {state:9} {obj}{'  (' + note + ')' if note else ''}")
            for n in r.notes:
                print(f"       note: {n}")
        print()
        if plan["stop"]:
            print("STOP, do not apply anything; investigate first:")
            for s in plan["stop"]:
                print(f"  - {s}")
        else:
            print("Apply in this order, each in one transaction: " + (", ".join(plan["apply_in_order"]) or "nothing"))
        print(f"020: {plan['020']}; {plan['020_rule']}")
    if args.expect:
        want = parse_expect(args.expect)
        got = {r.number: r.cls for r in results}
        bad = [f"{n}: expected {'|'.join(sorted(w))}, got {got.get(n, 'absent')}" for n, w in sorted(want.items())
               if got.get(n) not in w]
        if bad:
            print("EXPECTATION FAILED:\n  " + "\n  ".join(bad), file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
