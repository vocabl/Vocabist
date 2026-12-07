#!/bin/bash
export PATH=/projects/sandbox/audit-work/v/lib/python3.11/site-packages/pgserver/pginstall/bin:$PATH
export PGHOST=127.0.0.1 PGPORT=5433 PGUSER=vocabist
DSN=postgresql://vocabist@127.0.0.1:5433/vocabist_test
PY=/projects/sandbox/audit-work/v/bin/python
# database at migration 022 (NOT 023): build with pg_setup, then drop 023's objects
./pg_setup.sh >/dev/null 2>&1
psql $DSN -q -v ON_ERROR_STOP=1 <<'SQL'
DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='authenticator') THEN CREATE ROLE authenticator LOGIN NOINHERIT; END IF; END $$;
GRANT anon, authenticated, service_role TO authenticator;
DROP FUNCTION public.rate_limit_hit(text,int,int,int); DROP FUNCTION public.purge_expired_security_rows();
DROP TABLE public.rate_limit_counters, public.email_verification_tokens;
ALTER TABLE public.users DROP COLUMN email_verified, DROP COLUMN email_verified_at;
-- an existing learner from before the release: password account + some progress
INSERT INTO public.users (user_id, email, password_hash, name) VALUES ('user_old1','old@example.org', '$2b$12$' || repeat('a',53), 'Old');
SQL
export PGRST_DB_URI="postgres://authenticator@127.0.0.1:5433/vocabist_test" PGRST_DB_SCHEMAS=public PGRST_DB_ANON_ROLE=anon PGRST_SERVER_PORT=3100 PGRST_JWT_SECRET="$(head -c 30 /dev/urandom | base64 | tr -d "=+/\n")"
/projects/sandbox/audit-work/pgrst/postgrest >/tmp/pgrst.log 2>&1 & PP=$!
for i in $(seq 1 30); do curl -s -o /dev/null http://127.0.0.1:3100/ && break; sleep 0.5; done
rm -f /tmp/e2e_mail.txt /tmp/e2e_mail_full.txt
RL_LOGIN_FAIL_EMAIL=4/900 $PY -c "
import sys; sys.argv=['uvicorn','e2e_real:server.app','--app-dir','/projects/sandbox/audit-work','--port','18097','--host','127.0.0.1','--no-access-log','--no-proxy-headers']
import runpy; runpy.run_module('uvicorn', run_name='__main__')" >/tmp/e2e3.log 2>&1 & UP=$!
for i in $(seq 1 60); do curl -s -o /dev/null http://127.0.0.1:18097/healthz && break; sleep 0.5; done
B=http://127.0.0.1:18097
j() { python3 -c "import sys,json; d=json.load(sys.stdin); print($1)"; }
phase() {
  echo "---- $1"
  R=$(curl -s -X POST $B/api/auth/register -H 'Content-Type: application/json' -d "{\"email\":\"$2@example.org\",\"password\":\"correct-horse-1\",\"name\":\"T\"}")
  TOK=$(echo "$R" | j "d.get('token','')"); echo "register: status ok=$([ -n "$TOK" ] && echo yes || echo NO) user.email_verified=$(echo "$R" | j "d['user']['email_verified']")"
  echo "login: $(curl -s -o /dev/null -w '%{http_code}' -X POST $B/api/auth/login -H 'Content-Type: application/json' -d "{\"email\":\"$2@example.org\",\"password\":\"correct-horse-1\"}")"
  echo "auth/me with the registration token: $(curl -s -o /dev/null -w '%{http_code}' $B/api/auth/me -H "Authorization: Bearer $TOK")"
  echo "GET /exams/gre (free): $(curl -s $B/api/exams/gre -H "Authorization: Bearer $TOK" | j "('locked=%s words=%d' % (d.get('locked'), len(d.get('words',[]))))")"
  echo "admin/me: $(curl -s $B/api/admin/me -H "Authorization: Bearer $TOK")"
  codes=""; for i in 1 2 3 4 5 6; do codes="$codes $(curl -s -o /dev/null -w '%{http_code}' -X POST $B/api/auth/login -H 'Content-Type: application/json' -d "{\"email\":\"$2@example.org\",\"password\":\"wrong-password-$i\"}")"; done
  echo "6 wrong passwords (limit 4 per email): $codes"
  echo "verification mail captured: $(wc -l < /tmp/e2e_mail.txt 2>/dev/null || echo 0)"
  echo "rate_limit_counters rows: $(psql $DSN -tAc "select count(*) from information_schema.tables where table_name='rate_limit_counters'" | sed 's/1/table exists/;s/0/table absent/')$(psql $DSN -tAc "select ' / rows=' || count(*) from public.rate_limit_counters" 2>/dev/null)"
}
phase "PHASE A: new code, database still at migration 022 (migration NOT applied)" newA
echo "log lines about the store:"; grep -o '"event": "rate_limit_store[^}]*' /tmp/e2e3.log | sort | uniq -c | head -3
echo; echo ">>> applying migration 023 to the RUNNING system"
psql $DSN -1 -v ON_ERROR_STOP=1 -q -f /projects/sandbox/audit-work/wt_pr/backend/migrations/023_security_hardening.sql >/dev/null && echo applied
# a stock PostgREST caches the schema; Supabase reloads it automatically after DDL (event trigger), so reload by hand here
psql $DSN -q -c "NOTIFY pgrst, 'reload schema'" ; sleep 2
phase "PHASE B: same running process, after migration 023" newB
echo "pre-existing learner 'old' (password account from before the release), verified flag: $(psql $DSN -tAc "select email_verified from public.users where user_id='user_old1'")"
echo "email_verification_tokens rows: $(psql $DSN -tAc 'select count(*) from public.email_verification_tokens')"
echo "verification link host/scheme: $(sed -E 's/.*(https?:\/\/[^\/]+).*/\1/' /tmp/e2e_mail.txt | sort -u | tr '\n' ' ')"
echo "6xx errors in server log: $(grep -c ' 500 \|Traceback' /tmp/e2e3.log)"
kill $UP $PP 2>/dev/null
