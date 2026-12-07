"""Runs the read-only verification queries from docs/SUPABASE_SECURITY_VERIFICATION.md against a
LOCAL throwaway PostgreSQL database that has migrations 001-023 applied with Supabase's default
privileges (see backend/tests and .github/workflows/backend-auth-tests.yml). It refuses to run against
anything that is not localhost / *_test. NEVER point it at production: production checks are done by an
authorized operator in the Supabase SQL editor (docs/security/PRODUCTION_SECURITY_RUNBOOK.md).

    VOCABIST_PG_TEST_DSN=postgresql://vocabist@127.0.0.1:5433/vocabist_test python run_rls_verification.py
"""
import os
import re
import sys
from urllib.parse import urlparse

import psycopg2

DSN = os.environ.get("VOCABIST_PG_TEST_DSN", "")
u = urlparse(DSN)
assert u.hostname in ("localhost", "127.0.0.1") and (u.path or "").lstrip("/").endswith("_test"), "local *_test database only"
doc = open(os.path.join(os.path.dirname(__file__), "..", "..", "SUPABASE_SECURITY_VERIFICATION.md"), encoding="utf-8").read()
blocks = re.findall(r"\*\*(\d+)\. ([^*]+)\*\*[^\n]*\n(?:[^\n]*\n)*?```sql\n(.*?)```", doc, re.S)
conn = psycopg2.connect(DSN)
conn.autocommit = True
cur = conn.cursor()
bad = 0
for num, title, sql in blocks:
    print(f"--- Query {num}: {title.strip()}")
    for stmt in [s.strip() for s in sql.split(";") if s.strip()]:
        cur.execute(stmt)
        rows = cur.fetchall()
        for r in rows[:12]:
            print("   ", r)
        print(f"    ({len(rows)} row(s))")
        expected_empty = num in ("1", "2", "3", "4", "6") or (num == "5" and "NOT p.prosecdef" in stmt)
        if expected_empty and rows:
            bad += 1
            print("    !! expected no rows")
print("\nRESULT:", "all checks as expected" if not bad else f"{bad} query(ies) returned unexpected rows")
sys.exit(1 if bad else 0)
