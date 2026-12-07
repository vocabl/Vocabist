#!/bin/bash
export PATH=/projects/sandbox/audit-work/v/lib/python3.11/site-packages/pgserver/pginstall/bin:$PATH
export PGHOST=127.0.0.1 PGPORT=5433 PGUSER=vocabist
DSN=postgresql://vocabist@127.0.0.1:5433/vocabist_test
./pg_setup.sh >/dev/null 2>&1
psql $DSN -v ON_ERROR_STOP=1 -q <<'SQL'
DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='authenticator') THEN CREATE ROLE authenticator LOGIN NOINHERIT; END IF; END $$;
GRANT anon, authenticated, service_role TO authenticator;
INSERT INTO public.words (id, headword, canonical_key, status, simple_definition) VALUES
 ('p1','abate','abate','PUBLISHED','to lessen'), ('p2','a_t','a_t','PUBLISHED','underscore word'), ('p3','100%','100%','PUBLISHED','percent word'),
 ('p4','a,b','a,b','PUBLISHED','comma word'), ('d1','draftsecret','draftsecret','DRAFT','secret draft') ON CONFLICT DO NOTHING;
SQL
export PGRST_DB_URI="postgres://authenticator@127.0.0.1:5433/vocabist_test" PGRST_DB_SCHEMAS=public PGRST_DB_ANON_ROLE=anon PGRST_SERVER_PORT=3100 PGRST_JWT_SECRET="$(head -c 30 /dev/urandom | base64 | tr -d "=+/\n")"
/projects/sandbox/audit-work/pgrst/postgrest >/tmp/pgrst.log 2>&1 &
PP=$!
for i in $(seq 1 30); do curl -s -o /dev/null http://127.0.0.1:3100/ && break; sleep 0.5; done
PY=/projects/sandbox/audit-work/v/bin/python
echo "=========== main (before)"; $PY pgrst_check.py /projects/sandbox/audit-work/wt_main/backend 2>&1 | grep -v Warn
echo "=========== PR #2 (after)"; $PY pgrst_check.py /projects/sandbox/audit-work/wt_pr/backend 2>&1 | grep -v Warn
kill $PP 2>/dev/null
