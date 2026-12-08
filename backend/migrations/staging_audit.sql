-- ============================================================
-- READ-ONLY inventory of a Vocabist database, and the evidence needed to classify
-- migrations 001-024 (backend/tools/classify_migrations.py).
--
-- It changes nothing:
--   * everything runs inside BEGIN READ ONLY ... ROLLBACK; PostgreSQL itself rejects
--     any write in a read-only transaction (SQLSTATE 25006);
--   * it contains no INSERT/UPDATE/DELETE/DDL/GRANT statement and no \! or \o
--     (tests/test_staging_audit_sql.py checks this);
--   * it prints counts, names, types and MD5 digests only. It never prints a token,
--     an email address, a password hash or any other row content.
-- For a second, independent guard, run it with the session itself read-only:
--
--   PGOPTIONS='-c default_transaction_read_only=on' \
--   psql "$AUDIT_DB_URL" -X -v ON_ERROR_STOP=1 -f backend/migrations/staging_audit.sql > audit.txt
--   python backend/tools/classify_migrations.py audit.txt
--
-- Windows: backend/migrations/run_staging_audit.ps1 does both steps.
--
-- The repository's migrations were applied by hand (SQL editor / psql), so there is no
-- reliable migration history table. Status is read from the schema: section 13 prints
-- one machine-readable "fp|..." line per object (tables, columns with type and
-- nullability, indexes, constraints, functions with an MD5 of their whitespace-normalised
-- body, RLS, grants), which classify_migrations.py compares with the migration files.
-- Sections 0-12 are for people.
-- Tested in CI against fully migrated, partially migrated and deliberately altered
-- databases (.github/workflows/backend-auth-tests.yml, job "postgres").
-- ============================================================
\set ON_ERROR_STOP 1
\pset pager off
\pset format unaligned
\pset fieldsep '|'
\pset null '(null)'

BEGIN READ ONLY;

\qecho '== 0. Which database is this (no credentials or host shown)'
SELECT current_database() AS database, current_user AS role, current_setting('server_version') AS server_version,
       current_setting('transaction_read_only') AS read_only_transaction, pg_is_in_recovery() AS replica,
       to_char(now() AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS"Z"') AS audited_at_utc;

\qecho '== 1. Schemas (non-system) and their table counts'
SELECT n.nspname AS schema, count(c.oid) FILTER (WHERE c.relkind IN ('r', 'p')) AS tables,
       count(c.oid) FILTER (WHERE c.relkind = 'v') AS views
FROM pg_namespace n LEFT JOIN pg_class c ON c.relnamespace = n.oid
WHERE n.nspname NOT LIKE 'pg\_%' AND n.nspname <> 'information_schema'
GROUP BY n.nspname ORDER BY n.nspname;

\qecho '== 2. Extensions'
SELECT e.extname AS extension, e.extversion AS version, n.nspname AS schema
FROM pg_extension e JOIN pg_namespace n ON n.oid = e.extnamespace ORDER BY e.extname;

\qecho '== 3. Tables in public: RLS and exact row counts (counts only, no row content)'
SELECT c.relname AS table_name, c.relrowsecurity AS rls, c.relforcerowsecurity AS rls_forced,
       (xpath('/table/row/n/text()',
              query_to_xml(format('SELECT count(*) AS n FROM public.%I', c.relname), false, false, '')))[1]::text::bigint AS row_count,
       pg_size_pretty(pg_total_relation_size(c.oid)) AS total_size
FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p') ORDER BY c.relname;

\qecho '== 4. Quick migration markers (true = object exists; names only, see section 13 for definitions)'
WITH fn(name) AS (SELECT proname FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace WHERE n.nspname = 'public'),
col(t, c) AS (SELECT table_name, column_name FROM information_schema.columns WHERE table_schema = 'public')
SELECT * FROM (VALUES
  ('010', 'password_reset_tokens table', to_regclass('public.password_reset_tokens') IS NOT NULL),
  ('011', 'profiles.preferences column', EXISTS (SELECT 1 FROM col WHERE t = 'profiles' AND c = 'preferences')),
  ('012', 'start_new_word()', EXISTS (SELECT 1 FROM fn WHERE name = 'start_new_word')),
  ('012', 'user_word_progress.first_learning_day', EXISTS (SELECT 1 FROM col WHERE t = 'user_word_progress' AND c = 'first_learning_day')),
  ('013', 'record_answer()', EXISTS (SELECT 1 FROM fn WHERE name = 'record_answer')),
  ('013', 'get_or_create_daily_plan()', EXISTS (SELECT 1 FROM fn WHERE name = 'get_or_create_daily_plan')),
  ('014', 'complete_session()', EXISTS (SELECT 1 FROM fn WHERE name = 'complete_session')),
  ('015', 'learning_sessions table', to_regclass('public.learning_sessions') IS NOT NULL),
  ('015', 'record_session_answer()', EXISTS (SELECT 1 FROM fn WHERE name = 'record_session_answer')),
  ('016', 'entitlement_grants table', to_regclass('public.entitlement_grants') IS NOT NULL),
  ('016', 'users.pro_until column', EXISTS (SELECT 1 FROM col WHERE t = 'users' AND c = 'pro_until')),
  ('017', 'user_word_progress.srs_stability (FSRS)', EXISTS (SELECT 1 FROM col WHERE t = 'user_word_progress' AND c = 'srs_stability')),
  ('017', 'review_queue()', EXISTS (SELECT 1 FROM fn WHERE name = 'review_queue')),
  ('018', 'content_audit_log table', to_regclass('public.content_audit_log') IS NOT NULL),
  ('018', 'set_word_status()', EXISTS (SELECT 1 FROM fn WHERE name = 'set_word_status')),
  ('019', 'RLS on user_sessions', COALESCE((SELECT relrowsecurity FROM pg_class WHERE oid = to_regclass('public.user_sessions')), false)),
  ('021', 'articles.status column', EXISTS (SELECT 1 FROM col WHERE t = 'articles' AND c = 'status')),
  ('021', 'set_article_status()', EXISTS (SELECT 1 FROM fn WHERE name = 'set_article_status')),
  ('022', 'learning_paths table', to_regclass('public.learning_paths') IS NOT NULL),
  ('022', 'scenarios table', to_regclass('public.scenarios') IS NOT NULL),
  ('023', 'words.entry_type column', EXISTS (SELECT 1 FROM col WHERE t = 'words' AND c = 'entry_type')),
  ('023', 'word_comparisons table', to_regclass('public.word_comparisons') IS NOT NULL),
  ('024', 'content_prereviews table', to_regclass('public.content_prereviews') IS NOT NULL)
) AS m(migration, marker, present) ORDER BY migration, marker;

\qecho '== 5. Session tokens (020): raw = rows not yet hashed (counts only)'
SELECT EXISTS (SELECT 1 FROM information_schema.columns
               WHERE table_schema = 'public' AND table_name = 'user_sessions' AND column_name = 'session_token') AS has_sessions \gset
\if :has_sessions
SELECT count(*) AS sessions,
       count(*) FILTER (WHERE session_token LIKE 'h1:%') AS hashed,
       count(*) FILTER (WHERE session_token NOT LIKE 'h1:%') AS raw
FROM public.user_sessions;
\else
\qecho 'public.user_sessions.session_token does not exist'
\endif

\qecho '== 5b. Data pre-checks of 013 and 014 (the counts their guards test; > 0 means that migration would stop)'
SELECT to_regclass('public.analytics_events') IS NOT NULL AS has_analytics \gset
\if :has_analytics
SELECT
  (SELECT count(*) FROM (SELECT 1 FROM public.analytics_events
     WHERE event = 'answer_submitted' AND props ? 'xp_gain' AND props->>'attempt_id' IS NOT NULL
     GROUP BY user_id, props->>'attempt_id' HAVING count(*) > 1) d) AS dup_ledger_attempts_013,
  (SELECT count(*) FROM (SELECT 1 FROM public.analytics_events
     WHERE event = 'daily_plan_created'
     GROUP BY user_id, props->>'plan_date' HAVING count(*) > 1) d) AS dup_daily_plans_013,
  (SELECT count(*) FROM (SELECT 1 FROM public.analytics_events
     WHERE event = 'learning_session_completed' AND props ? 'result' AND props->>'session_id' IS NOT NULL
     GROUP BY user_id, props->>'session_id' HAVING count(*) > 1) d) AS dup_completion_results_014 \gset pre_
SELECT :pre_dup_ledger_attempts_013 AS dup_ledger_attempts_013, :pre_dup_daily_plans_013 AS dup_daily_plans_013,
       :pre_dup_completion_results_014 AS dup_completion_results_014;
\else
\qecho 'public.analytics_events does not exist'
\endif

\qecho '== 6. Row-level security policies (public and storage schemas)'
SELECT schemaname AS schema, tablename AS table_name, policyname AS policy, permissive, roles::text AS roles, cmd
FROM pg_policies WHERE schemaname IN ('public', 'storage') ORDER BY schemaname, tablename, policyname;

\qecho '== 7. Table privileges of client roles in public (anon, authenticated, PUBLIC); empty after 019'
SELECT c.relname AS table_name, CASE WHEN a.grantee = 0 THEN 'PUBLIC' ELSE r.rolname END AS grantee,
       string_agg(DISTINCT a.privilege_type, ',' ORDER BY a.privilege_type) AS privileges
FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
CROSS JOIN LATERAL aclexplode(c.relacl) a LEFT JOIN pg_roles r ON r.oid = a.grantee
WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p', 'v', 'm')
  AND (a.grantee = 0 OR r.rolname IN ('anon', 'authenticated'))
GROUP BY 1, 2 ORDER BY 1, 2;

\qecho '== 8. Functions in public (not from extensions): security, search_path, client EXECUTE'
SELECT p.proname AS function, pg_get_function_identity_arguments(p.oid) AS arguments,
       p.prosecdef AS security_definer, COALESCE(array_to_string(p.proconfig, ';'), '') AS settings,
       EXISTS (SELECT 1 FROM aclexplode(COALESCE(p.proacl, acldefault('f', p.proowner))) a
               LEFT JOIN pg_roles r ON r.oid = a.grantee
               WHERE a.privilege_type = 'EXECUTE' AND (a.grantee = 0 OR r.rolname IN ('anon', 'authenticated'))) AS client_can_execute
FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
WHERE n.nspname = 'public' AND p.prokind IN ('f', 'p')
  AND NOT EXISTS (SELECT 1 FROM pg_depend d WHERE d.classid = 'pg_proc'::regclass AND d.objid = p.oid AND d.deptype = 'e')
ORDER BY 1, 2;

\qecho '== 9. Triggers on public tables (user-defined)'
SELECT c.relname AS table_name, t.tgname AS trigger, p.proname AS function, t.tgenabled AS enabled
FROM pg_trigger t JOIN pg_class c ON c.oid = t.tgrelid JOIN pg_namespace n ON n.oid = c.relnamespace
JOIN pg_proc p ON p.oid = t.tgfoid
WHERE n.nspname = 'public' AND NOT t.tgisinternal ORDER BY 1, 2;

\qecho '== 10. Storage buckets (Supabase; names and visibility only, object counts)'
SELECT CASE WHEN to_regclass('storage.buckets') IS NULL OR to_regclass('storage.objects') IS NULL THEN false
            ELSE has_table_privilege('storage.buckets', 'SELECT') AND has_table_privilege('storage.objects', 'SELECT') END AS has_storage \gset
\if :has_storage
SELECT b.id, b.name, b.public, (SELECT count(*) FROM storage.objects o WHERE o.bucket_id = b.id) AS objects
FROM storage.buckets b ORDER BY b.id;
\else
\qecho 'no readable storage.buckets / storage.objects (not a Supabase database, or no SELECT privilege)'
\endif

\qecho '== 11. Supabase Auth (the API uses its own users table; counts only)'
SELECT CASE WHEN to_regclass('auth.users') IS NULL THEN false ELSE has_table_privilege('auth.users', 'SELECT') END AS has_auth \gset
\if :has_auth
SELECT (SELECT count(*) FROM auth.users) AS auth_users;
\else
\qecho 'no readable auth.users (not a Supabase database, or no SELECT privilege)'
\endif

\qecho '== 12. Migration history tables, if any tool ever recorded one'
SELECT n.nspname AS schema, c.relname AS table_name
FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE c.relkind = 'r' AND c.relname IN ('schema_migrations', 'flyway_schema_history', 'alembic_version', 'migrations', '_migrations')
ORDER BY 1, 2;
SELECT to_regclass('supabase_migrations.schema_migrations') IS NOT NULL AS cli_history_table;

\qecho '== 13. Fingerprint (machine-readable, for tools/classify_migrations.py)'
\pset tuples_only on
SELECT 'fp|meta|audit_version|2';
SELECT 'fp|meta|server_version_num|' || current_setting('server_version_num');
-- tables: fp|table|<name>|<rls>
SELECT 'fp|table|' || c.relname || '|' || c.relrowsecurity
FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p') ORDER BY c.relname;
-- columns: fp|column|<table>.<column>|<type>|<not null>|<default>
SELECT 'fp|column|' || c.relname || '.' || a.attname || '|' || format_type(a.atttypid, a.atttypmod) || '|' || a.attnotnull
       || '|' || COALESCE(replace(pg_get_expr(d.adbin, d.adrelid), E'\n', ' '), '')
FROM pg_attribute a JOIN pg_class c ON c.oid = a.attrelid JOIN pg_namespace n ON n.oid = c.relnamespace
LEFT JOIN pg_attrdef d ON d.adrelid = a.attrelid AND d.adnum = a.attnum
WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p') AND a.attnum > 0 AND NOT a.attisdropped
ORDER BY c.relname, a.attnum;
-- indexes: fp|index|<name>|<table>|<unique>|<md5 of definition>
SELECT 'fp|index|' || i.relname || '|' || t.relname || '|' || x.indisunique || '|' || md5(pg_get_indexdef(x.indexrelid))
FROM pg_index x JOIN pg_class i ON i.oid = x.indexrelid JOIN pg_class t ON t.oid = x.indrelid
JOIN pg_namespace n ON n.oid = t.relnamespace
WHERE n.nspname = 'public' ORDER BY i.relname;
-- constraints: fp|constraint|<table>.<name>|<type>|<definition>  (definition last: it may contain '|')
SELECT 'fp|constraint|' || t.relname || '.' || k.conname || '|' || k.contype::text || '|' || replace(pg_get_constraintdef(k.oid), E'\n', ' ')
FROM pg_constraint k JOIN pg_class t ON t.oid = k.conrelid JOIN pg_namespace n ON n.oid = t.relnamespace
WHERE n.nspname = 'public' ORDER BY t.relname, k.conname;
-- functions: fp|function|<name>|<identity arguments>|<md5 of body, whitespace runs collapsed>|<security definer>|<settings>|<client can execute>
SELECT 'fp|function|' || p.proname || '|' || pg_get_function_identity_arguments(p.oid) || '|'
       || md5(btrim(regexp_replace(p.prosrc, '\s+', ' ', 'g'))) || '|' || p.prosecdef || '|'
       || COALESCE(array_to_string(p.proconfig, ';'), '') || '|'
       || EXISTS (SELECT 1 FROM aclexplode(COALESCE(p.proacl, acldefault('f', p.proowner))) a
                  LEFT JOIN pg_roles r ON r.oid = a.grantee
                  WHERE a.privilege_type = 'EXECUTE' AND (a.grantee = 0 OR r.rolname IN ('anon', 'authenticated')))
FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
WHERE n.nspname = 'public' AND p.prokind IN ('f', 'p')
  AND NOT EXISTS (SELECT 1 FROM pg_depend d WHERE d.classid = 'pg_proc'::regclass AND d.objid = p.oid AND d.deptype = 'e')
ORDER BY p.proname, 1;
-- client table privileges: fp|grant|<table>|<grantee>|<privileges>
SELECT 'fp|grant|' || c.relname || '|' || CASE WHEN a.grantee = 0 THEN 'PUBLIC' ELSE r.rolname END || '|'
       || string_agg(DISTINCT a.privilege_type, ',' ORDER BY a.privilege_type)
FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
CROSS JOIN LATERAL aclexplode(c.relacl) a LEFT JOIN pg_roles r ON r.oid = a.grantee
WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p')
  AND (a.grantee = 0 OR r.rolname IN ('anon', 'authenticated'))
GROUP BY c.relname, a.grantee, r.rolname ORDER BY 1;
-- extensions: fp|extension|<name>|<version>
SELECT 'fp|extension|' || extname || '|' || extversion FROM pg_extension ORDER BY extname;
-- session tokens (020): fp|sessions|<total>|<hashed>|<raw>
\if :has_sessions
SELECT 'fp|sessions|' || count(*) || '|' || count(*) FILTER (WHERE session_token LIKE 'h1:%') || '|'
       || count(*) FILTER (WHERE session_token NOT LIKE 'h1:%')
FROM public.user_sessions;
\endif
-- data pre-checks: fp|precheck|<migration>|<name>|<count>
\if :has_analytics
SELECT 'fp|precheck|013|duplicate ledger attempt ids|' || :pre_dup_ledger_attempts_013;
SELECT 'fp|precheck|013|duplicate daily plans (user, plan_date)|' || :pre_dup_daily_plans_013;
SELECT 'fp|precheck|014|sessions with more than one stored completion result|' || :pre_dup_completion_results_014;
\endif
SELECT 'fp|meta|cli_history_table|' || (to_regclass('supabase_migrations.schema_migrations') IS NOT NULL);
SELECT 'fp|meta|end|ok';
\pset tuples_only off

ROLLBACK;
