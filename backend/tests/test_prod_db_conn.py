"""Regression tests for backend/tools/prod_db_conn.py."""

from __future__ import annotations

import os
import stat
import subprocess
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from urllib.parse import quote  # noqa: E402
from tools.prod_db_conn import prepare_pgpass_and_uri  # noqa: E402


def test_prepare_pgpass_and_uri_handles_url_encoded_special_chars(tmp_path: Path):
    pgpass = tmp_path / "pgpass"
    raw_pw = "s3cr3t:p@ss/w%rd\\end!"
    dsn = f"postgresql://postgres.projref123:{quote(raw_pw, safe='')}@aws-0-ap-south-1.pooler.supabase.com:5432/postgres"

    uri = prepare_pgpass_and_uri(dsn, pgpass)

    assert uri == "postgresql://postgres.projref123@aws-0-ap-south-1.pooler.supabase.com:5432/postgres?sslmode=require"
    assert raw_pw not in uri
    assert "s3cr3t" not in uri

    mode = stat.S_IMODE(pgpass.stat().st_mode)
    assert mode == 0o600
    content = pgpass.read_text(encoding="utf-8").strip()
    assert content == r"aws-0-ap-south-1.pooler.supabase.com:5432:postgres:postgres.projref123:s3cr3t\:p@ss/w%rd\\end!"


def test_cli_never_leaks_credentials_on_success_or_error(tmp_path: Path):
    pgpass = tmp_path / "pgpass"
    script = BACKEND_DIR / "tools" / "prod_db_conn.py"
    secret_pw = "VerySecretPass99"
    dsn = f"postgresql://user%40org:{secret_pw}%21%3A@db.example.invalid:6543/appdb"

    env = {**os.environ, "VOCABIST_PROD_DB_URL": dsn}
    ok = subprocess.run([sys.executable, str(script), str(pgpass)], capture_output=True, text=True, env=env, check=True)
    assert secret_pw not in ok.stdout
    assert secret_pw not in ok.stderr
    assert ok.stdout.strip() == "postgresql://user%40org@db.example.invalid:6543/appdb?sslmode=require"

    bad_env = {**os.environ, "VOCABIST_PROD_DB_URL": "postgresql://onlyhost.invalid/db"}
    bad = subprocess.run([sys.executable, str(script), str(pgpass)], capture_output=True, text=True, env=bad_env)
    assert bad.returncode == 1
    assert "onlyhost.invalid" not in bad.stderr
    assert bad.stdout == ""
