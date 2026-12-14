"""Throwaway databases built from the real migrations, for PostgreSQL tests (never production).

create(name, ...) makes a database on the local test server (VOCABIST_PG_TEST_DSN's host) with
Supabase-like roles and default privileges, applies 001-024 in order, then the proposed
migrations asked for. extension_schema="extensions" installs pg_trgm and vector in their own
schema first, as the Supabase dashboard does, so tools that depend on where an extension lives
are tested both ways.
"""
from __future__ import annotations

import os
import subprocess
from pathlib import Path
from urllib.parse import urlparse

BACKEND = Path(__file__).resolve().parent.parent
MIGRATIONS = BACKEND / "migrations"
DSN = os.environ.get("VOCABIST_PG_TEST_DSN", "")
ORDERED = [f"{n:03d}" for n in range(1, 25)]


def url(db: str) -> str:
    return urlparse(DSN)._replace(path="/" + db).geturl()


def admin_db() -> str:
    return urlparse(DSN).path.lstrip("/")


def psql(db: str, sql: str = "", file: Path | None = None, one_tx: bool = False, check: bool = True) -> str:
    args = ["psql", "-X", "-q", "-At", "-v", "ON_ERROR_STOP=1", url(db)]
    if one_tx:
        args.insert(1, "-1")
    args += ["-f", str(file)] if file else ["-c", sql]
    p = subprocess.run(args, capture_output=True, text=True)
    if check and p.returncode != 0:
        raise RuntimeError(f"psql failed on {file or sql[:80]}: {p.stderr[:400]}")
    return p.stdout.strip() if p.returncode == 0 else p.stderr


ROLES = """DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN CREATE ROLE anon NOLOGIN; END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN CREATE ROLE authenticated NOLOGIN; END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'service_role') THEN CREATE ROLE service_role NOLOGIN BYPASSRLS; END IF;
END $$;
GRANT USAGE ON SCHEMA public TO anon, authenticated, service_role;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT ALL ON TABLES TO anon, authenticated, service_role;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT ALL ON SEQUENCES TO anon, authenticated, service_role;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT EXECUTE ON FUNCTIONS TO anon, authenticated, service_role;"""


def migration(prefix: str) -> Path:
    found = [p for p in list(MIGRATIONS.glob(f"{prefix}_*.sql")) + list((MIGRATIONS / "proposed").glob(f"{prefix}_*.sql"))
             if "rollback" not in p.name]
    if len(found) != 1:
        raise RuntimeError(f"migration {prefix}: {found}")
    return found[0]


def create(name: str, *, proposed=("026",), extension_schema: str | None = None) -> str:
    assert name.endswith("_test"), "throwaway databases end in _test"
    drop(name)
    psql(admin_db(), f'CREATE DATABASE "{name}"')
    psql(name, ROLES)
    if extension_schema:
        psql(name, f'CREATE SCHEMA IF NOT EXISTS "{extension_schema}"; '
                   f'CREATE EXTENSION IF NOT EXISTS pg_trgm WITH SCHEMA "{extension_schema}"; '
                   f'CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA "{extension_schema}"; '
                   f'ALTER DATABASE "{name}" SET search_path = "$user", public, "{extension_schema}"')
    for n in ORDERED:
        psql(name, file=migration(n), one_tx=n >= "012")
    for n in proposed:
        psql(name, file=migration(n), one_tx=True)
    return name


def drop(name: str) -> None:
    subprocess.run(["psql", "-X", "-q", url(admin_db()), "-c", f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'],
                   capture_output=True)
