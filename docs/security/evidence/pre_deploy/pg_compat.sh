#!/bin/bash
export PATH=/projects/sandbox/audit-work/v/lib/python3.11/site-packages/pgserver/pginstall/bin:$PATH
export PGHOST=127.0.0.1 PGPORT=5433 PGUSER=vocabist
DSN=postgresql://vocabist@127.0.0.1:5433/vocabist_test
PY=/projects/sandbox/audit-work/v/bin/python
PGLIST="tests/test_pg_new_word_allowance.py tests/test_pg_answers_and_plans.py tests/test_pg_session_completion.py tests/test_pg_learning_continuity.py tests/test_pg_entitlements.py tests/test_pg_smart_review.py tests/test_pg_content_audit.py tests/test_pg_security_baseline.py tests/test_pg_session_tokens.py tests/test_pg_content_model.py tests/test_pg_learning_paths.py"
echo "== 1. DB with migrations 001-023 applied, OLD application code (main) test-suite"
./pg_setup.sh >/dev/null 2>&1
cd wt_main/backend && VOCABIST_PG_TEST_DSN=$DSN DB_BACKEND=mongo PYTHONDONTWRITEBYTECODE=1 VOCABIST_AI_STATE_DIR=/tmp/aas $PY -m pytest -q -p no:cacheprovider $PGLIST -k "not perf" 2>&1 | tail -2
cd ../..
echo "== 2. migration fails cleanly when 010 is missing (single transaction, nothing left behind)"
psql postgres -q -c "DROP DATABASE IF EXISTS vocabist_nodep" -c "CREATE DATABASE vocabist_nodep" 
psql -d vocabist_nodep -q -c "CREATE TABLE public.users(user_id text primary key, password_hash text)"
psql -d vocabist_nodep -1 -v ON_ERROR_STOP=1 -q -f wt_pr/backend/migrations/023_security_hardening.sql 2>&1 | grep -m1 "migration 023"
echo "tables left behind: $(psql -d vocabist_nodep -tAc "select count(*) from pg_class where relname in ('rate_limit_counters','email_verification_tokens')"); column left: $(psql -d vocabist_nodep -tAc "select count(*) from information_schema.columns where table_name='users' and column_name='email_verified'")"
echo "== 3. NEW code, full PostgreSQL suite incl. 023"
./pg_setup.sh >/dev/null 2>&1
cd wt_pr/backend && VOCABIST_PG_TEST_DSN=$DSN DB_BACKEND=mongo PYTHONDONTWRITEBYTECODE=1 VOCABIST_AI_STATE_DIR=/tmp/aas $PY -m pytest -q -p no:cacheprovider $PGLIST tests/test_pg_security_hardening.py -k "not perf" 2>&1 | tail -1
