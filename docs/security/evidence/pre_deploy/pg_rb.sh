#!/bin/bash
export PATH=/projects/sandbox/audit-work/v/lib/python3.11/site-packages/pgserver/pginstall/bin:$PATH
export PGHOST=127.0.0.1 PGPORT=5433 PGUSER=vocabist
DSN=postgresql://vocabist@127.0.0.1:5433/vocabist_test
PY=/projects/sandbox/audit-work/v/bin/python
PGLIST="tests/test_pg_new_word_allowance.py tests/test_pg_answers_and_plans.py tests/test_pg_session_completion.py tests/test_pg_learning_continuity.py tests/test_pg_entitlements.py tests/test_pg_smart_review.py tests/test_pg_content_audit.py tests/test_pg_security_baseline.py tests/test_pg_session_tokens.py tests/test_pg_content_model.py tests/test_pg_learning_paths.py"
./pg_setup.sh >/dev/null 2>&1
psql $DSN -v ON_ERROR_STOP=1 -q <<'SQL'
INSERT INTO public.users (user_id,email,password_hash) VALUES ('user_rb1','rb1@x.org','h'),('user_rb2','rb2@x.org',NULL);
UPDATE public.users SET email_verified=true WHERE user_id='user_rb2';
DROP FUNCTION public.rate_limit_hit(text,int,int,int);
DROP FUNCTION public.purge_expired_security_rows();
DROP TABLE public.rate_limit_counters, public.email_verification_tokens;
ALTER TABLE public.users DROP COLUMN email_verified, DROP COLUMN email_verified_at;
SQL
echo "rolled back; rows preserved: $(psql $DSN -tAc "select count(*) from public.users where user_id like 'user_rb%'")"
cd wt_main/backend && VOCABIST_PG_TEST_DSN=$DSN DB_BACKEND=mongo PYTHONDONTWRITEBYTECODE=1 VOCABIST_AI_STATE_DIR=/tmp/aas $PY -m pytest -q -p no:cacheprovider $PGLIST -k "not perf" 2>&1 | tail -1
