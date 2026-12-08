-- ============================================================
-- READ-ONLY audit of which Vocabist migrations (010-024) a database already has.
-- Changes nothing: everything runs in a READ ONLY transaction that is rolled back.
--
--   psql "$STAGING_DB_URL" -X -v ON_ERROR_STOP=1 -f backend/migrations/staging_audit.sql
--
-- Each check looks for the objects a migration creates, not for a migration number:
-- the repository's migrations were applied by hand in the SQL editor, so there is no
-- reliable history table. A migration is "present" only if ALL its markers are present;
-- "partial" means some objects exist and some do not: stop and investigate, do not
-- re-run blindly (docs/STAGING_MIGRATION_REPORT.md).
-- ============================================================
BEGIN READ ONLY;

\echo '== 0. Which database is this (no credentials shown)'
SELECT current_database() AS database, current_user AS role, version() AS server,
       (SELECT count(*) FROM public.users) AS users, (SELECT count(*) FROM public.words) AS words,
       (SELECT count(*) FROM public.user_word_progress) AS progress_rows;

\echo '== 1. Migration markers (true = object exists)'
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

\echo '== 2. Session tokens (020): raw = rows not yet hashed'
SELECT count(*) AS sessions,
       count(*) FILTER (WHERE session_token LIKE 'h1:%') AS hashed,
       count(*) FILTER (WHERE session_token NOT LIKE 'h1:%') AS raw
FROM public.user_sessions;

\echo '== 3. RLS on application tables (false = exposed to client roles if grants allow)'
SELECT c.relname AS table_name, c.relrowsecurity AS rls
FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE n.nspname = 'public' AND c.relkind = 'r' ORDER BY rls, table_name;

\echo '== 4. Client-role privileges on public tables (should be empty after 019)'
SELECT grantee, table_name, string_agg(privilege_type, ',' ORDER BY privilege_type) AS privileges
FROM information_schema.role_table_grants
WHERE table_schema = 'public' AND grantee IN ('anon', 'authenticated')
GROUP BY grantee, table_name ORDER BY table_name, grantee;

\echo '== 5. SECURITY DEFINER functions: search_path must be fixed'
SELECT p.proname, p.prosecdef AS security_definer, p.proconfig AS settings
FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
WHERE n.nspname = 'public' AND p.prosecdef ORDER BY p.proname;

\echo '== 6. Functions the API calls: find_words_with_relation_headword is in no repository migration (the API falls back without it); match_word_embeddings is migration 009'
SELECT name, EXISTS (SELECT 1 FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
                     WHERE n.nspname = 'public' AND p.proname = name) AS present
FROM (VALUES ('find_words_with_relation_headword'), ('match_word_embeddings')) AS f(name);

\echo '== 7. Supabase CLI migration history, if this project ever used it'
SELECT to_regclass('supabase_migrations.schema_migrations') IS NOT NULL AS cli_history_table;

ROLLBACK;
