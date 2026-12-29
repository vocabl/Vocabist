"""Safe PostgreSQL connection helper for CI workflows.

Reads VOCABIST_PROD_DB_URL from the environment, writes a 0600 PGPASSFILE
for libpq (`psql`), and prints ONLY the password-free connection URI to stdout.
Never prints passwords, full URLs, or credentials to stdout/stderr.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit


def _escape_pgpass(value: str) -> str:
    return value.replace("\\", "\\\\").replace(":", "\\:")


def prepare_pgpass_and_uri(dsn: str, pgpass_path: Path) -> str:
    u = urlsplit((dsn or "").strip())
    if u.scheme not in ("postgres", "postgresql") or not u.hostname or not u.username or not u.password:
        raise ValueError("Invalid VOCABIST_PROD_DB_URL (missing scheme, host, username, or password)")

    host = u.hostname
    port = u.port or 5432
    dbname = unquote(u.path.lstrip("/") or "postgres")
    user = unquote(u.username)
    password = unquote(u.password)

    line = f"{_escape_pgpass(host)}:{port}:{_escape_pgpass(dbname)}:{_escape_pgpass(user)}:{_escape_pgpass(password)}\n"
    pgpass_path.write_text(line, encoding="utf-8")
    os.chmod(pgpass_path, 0o600)

    safe_user = quote(user, safe="")
    safe_db = quote(dbname, safe="")
    return f"postgresql://{safe_user}@{host}:{port}/{safe_db}?sslmode=require"


def main() -> int:
    if len(sys.argv) != 2:
        print("Usage: prod_db_conn.py <pgpass_path>", file=sys.stderr)
        return 2
    dsn = os.environ.get("VOCABIST_PROD_DB_URL", "")
    try:
        uri = prepare_pgpass_and_uri(dsn, Path(sys.argv[1]))
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    print(uri)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
