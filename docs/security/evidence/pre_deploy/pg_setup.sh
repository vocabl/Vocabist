#!/bin/bash
# local replica of the CI "postgres" job set-up (throwaway DB, trust auth)
export PATH=/projects/sandbox/audit-work/v/lib/python3.11/site-packages/pgserver/pginstall/bin:$PATH
export PGHOST=127.0.0.1 PGPORT=5433 PGUSER=vocabist
DSN="postgresql://vocabist@127.0.0.1:5433/vocabist_test"
psql -d postgres -q -c "DROP DATABASE IF EXISTS vocabist_test" -c "CREATE DATABASE vocabist_test"
psql "$DSN" -v ON_ERROR_STOP=1 -q <<'SQL'
DO $$ BEGIN
 IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='anon') THEN CREATE ROLE anon NOLOGIN; END IF;
 IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='authenticated') THEN CREATE ROLE authenticated NOLOGIN; END IF;
 IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='service_role') THEN CREATE ROLE service_role NOLOGIN BYPASSRLS; END IF;
END $$;
GRANT USAGE ON SCHEMA public TO anon, authenticated, service_role;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT ALL ON TABLES TO anon, authenticated, service_role;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT ALL ON SEQUENCES TO anon, authenticated, service_role;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT EXECUTE ON FUNCTIONS TO anon, authenticated, service_role;
SQL
cd /projects/sandbox/Vocabist/backend
for f in migrations/00[1-9]_*.sql migrations/01[01]_*.sql; do
  # LOCAL ONLY: the bundled test Postgres has no pg_trgm; strip those statements (index perf only)
  sed -E '/pg_trgm/d;/trgm_idx/,/;/d' "$f" | psql "$DSN" -v ON_ERROR_STOP=1 -q >/dev/null || { echo FAIL $f; exit 1; }
done
VOCABIST_PG_TEST_DSN=$DSN /projects/sandbox/audit-work/v/bin/python tests/pg_legacy_fixture.py >/dev/null || echo "legacy fixture failed"
for f in $(ls migrations/01[2-9]_*.sql migrations/02[0-9]_*.sql 2>/dev/null); do
  psql "$DSN" -1 -v ON_ERROR_STOP=1 -q -f "$f" >/dev/null || { echo FAIL $f; exit 1; }
  psql "$DSN" -1 -v ON_ERROR_STOP=1 -q -f "$f" >/dev/null || { echo FAIL-2nd $f; exit 1; }
done
echo "migrations applied"
