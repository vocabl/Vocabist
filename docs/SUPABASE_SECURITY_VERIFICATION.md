# Supabase security verification

The production project was **not** inspected (no access from this environment). This
document gives the expected state, the isolated test evidence, and read-only queries you
can run in the Supabase SQL editor to compare. None of the queries below changes data.

## Access model

The API is the only database client. It uses the `service_role` key (server-side only,
never in the app; checked in every APK build), which bypasses RLS. The app never talks
to Supabase. Therefore:

- every application table: **RLS enabled, no policies** -> `anon` and `authenticated`
  (the roles behind Supabase's public API keys) can read or change nothing;
- `anon` / `authenticated`: no table, sequence or function privileges in `public`;
- `service_role`: full table access and EXECUTE on the API's functions;
- functions: `SECURITY INVOKER` with a fixed `search_path`, except
  `match_word_embeddings` (`SECURITY DEFINER`, `search_path = ''`, EXECUTE for
  `service_role` only);
- admin features are API routes checked by `ADMIN_EMAILS` (+ `ADMIN_USER_IDS`); there
  is no database-level admin role for clients.

Migrations that establish this: 009 (embeddings), 010, 012-018 (each new object),
**019** (all tables, sequences, two helper functions), 020 (session tokens hashed), 022, and
**023** (security hardening, 2026-12: `rate_limit_counters`, `email_verification_tokens`, `rate_limit_hit()`,
`purge_expired_security_rows()`; each created with RLS on, no policies, client roles revoked).

## Isolated test evidence (GitHub Actions `postgres` job, PostgreSQL 16)

CI first reproduces Supabase's defaults (roles `anon`, `authenticated`,
`service_role BYPASSRLS`; default privileges granting client roles ALL on new tables and
EXECUTE on new functions), then applies 001-020 and runs:

| Test (`tests/test_pg_security_baseline.py` unless noted) | Result |
|---|---|
| every application table has RLS and no SELECT/INSERT/UPDATE/DELETE privilege for anon/authenticated; service_role can SELECT | pass |
| no application function executable by anon/authenticated | pass |
| statements actually executed as `anon` and as `authenticated` on 15 sensitive tables (users, user_sessions, profiles, progress, answer/analytics events, learning and study sessions, saved words, subscriptions, entitlement grants/billing/audit, content audit, password reset tokens, words): SELECT, UPDATE, DELETE and INSERT all refused with `42501` | pass |
| the same roles calling `review_counts`, `review_queue`, `refresh_user_entitlement` | refused |
| `service_role` reads another student's row and runs `review_counts` | allowed (as on Supabase) |
| no RLS policy exists in `public` (none could open a table to clients) | pass |
| SECURITY DEFINER functions: only `match_word_embeddings`, with `search_path` pinned, not callable by clients; every other function has a fixed `search_path` | pass |
| every RPC the API sends matches a function name and argument names | pass |
| `user_sessions` hashed at rest after 020; client roles cannot touch it (`tests/test_pg_session_tokens.py`) | pass |

Cross-user access through the API: every learner route derives the student from the
session (`get_current_user`); ids in requests are ignored or checked (tests:
`test_progress_insights.py` foreign `user_id` ignored, `test_learning_sessions_api.py`
another student's session id is "not found", entitlement and admin routes 401/403).

## What this model does and does not protect (2026-12 review)

| Question | Answer | Evidence |
|---|---|---|
| Which role does the API use? | `service_role` over HTTPS (PostgREST via supabase-py). It has `BYPASSRLS`, so RLS never filters the API's own queries. | `db/supabase_repo.py` creates one `AsyncClient(SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY)`. No Postgres driver is imported by any runtime module (`psycopg2` only in dev tooling `migrations/enable_rls.py`). |
| Who else can reach the data? | `anon` / `authenticated` (the roles behind the public API keys): nothing. RLS is on, there are no policies and every grant is revoked. A direct Postgres login with the `postgres` password (SEC-01) bypasses all of this. | Queries 1-6 below, `test_pg_security_baseline.py`, `test_pg_security_hardening.py` |
| Is the database reachable from the internet? | The Supabase Postgres host and the PostgREST URL are public by default. Network restrictions are a project setting that this repository cannot show. | UNVERIFIED: operator checklist item N1 in docs/security/PRODUCTION_SECURITY_RUNBOOK.md |
| Where is per-student ownership enforced? | Only in the API: every route takes the student from the session token and every query filters on that `user_id` (tests: `test_security_route_sweep.py`, `test_learning_sessions_api.py`, `test_progress_insights.py`). RLS is a second wall against the public keys, not against the API. | code + tests |
| Should RLS policies be added? | Not for this architecture. Policies need a per-student identity in the database (`auth.uid()` / a JWT claim), and the app does not use Supabase Auth. Adding policies that compare `user_id` to something the API cannot supply would either change nothing (service_role bypasses them) or break the API. The compensating controls are: service-role key kept only in the server environment, deny-all RLS, no client grants, and the application-level tests above. If the app ever calls Supabase directly (Supabase Auth, Realtime, Storage), design policies per table at that point, with tests. | design decision |
| SECURITY DEFINER functions? | One: `match_word_embeddings` (`search_path=''`, EXECUTE for `service_role` only). | Query 5 |
| Do grants expose sensitive data? | No grant to `anon`/`authenticated` on any table, sequence or function (queries 3, 4, 6). `service_role` has full access by design. | Queries 3, 4, 6 |

Consequence: the two credentials that matter are the `service_role` key and the `postgres` password. Anyone
holding either has every student's data; neither may appear in the app, in logs, or in Git.

## Read-only verification queries

Run each block in the SQL editor of the production project.

**1. Tables without RLS** (expected: no rows)

```sql
SELECT c.relname
FROM pg_class c
WHERE c.relnamespace = 'public'::regnamespace AND c.relkind IN ('r', 'p')
  AND NOT c.relrowsecurity
  AND NOT EXISTS (SELECT 1 FROM pg_depend d WHERE d.objid = c.oid AND d.deptype = 'e')
ORDER BY 1;
```

**2. Policies** (expected: no rows; any row is a policy that may open a table)

```sql
SELECT tablename, policyname, roles, cmd, qual, with_check
FROM pg_policies WHERE schemaname = 'public' ORDER BY 1, 2;
```

**3. Client-role table privileges** (expected: no rows)

```sql
SELECT grantee, table_name, string_agg(privilege_type, ', ' ORDER BY privilege_type) AS privileges
FROM information_schema.role_table_grants
WHERE table_schema = 'public' AND grantee IN ('anon', 'authenticated', 'PUBLIC')
GROUP BY 1, 2 ORDER BY 2, 1;
```

**4. Client-role function privileges** (expected: no rows)

```sql
SELECT p.oid::regprocedure AS function,
       has_function_privilege('anon', p.oid, 'EXECUTE') AS anon,
       has_function_privilege('authenticated', p.oid, 'EXECUTE') AS authenticated
FROM pg_proc p
WHERE p.pronamespace = 'public'::regnamespace
  AND NOT EXISTS (SELECT 1 FROM pg_depend d WHERE d.objid = p.oid AND d.deptype = 'e')
  AND (has_function_privilege('anon', p.oid, 'EXECUTE') OR has_function_privilege('authenticated', p.oid, 'EXECUTE'));
```

**5. Security definer functions and search_path** (expected: one row,
`match_word_embeddings`, with `search_path=""`; for the second query no rows)

```sql
SELECT p.oid::regprocedure, p.proconfig, pg_get_userbyid(p.proowner) AS owner
FROM pg_proc p WHERE p.pronamespace = 'public'::regnamespace AND p.prosecdef;

SELECT p.oid::regprocedure
FROM pg_proc p
WHERE p.pronamespace = 'public'::regnamespace AND NOT p.prosecdef
  AND NOT EXISTS (SELECT 1 FROM pg_depend d WHERE d.objid = p.oid AND d.deptype = 'e')
  AND NOT EXISTS (SELECT 1 FROM unnest(coalesce(p.proconfig, '{}')) c WHERE c LIKE 'search_path=%');
```

**6. Sequences** (expected: no rows)

```sql
SELECT c.relname, r.rolname
FROM pg_class c CROSS JOIN pg_roles r
WHERE c.relnamespace = 'public'::regnamespace AND c.relkind = 'S' AND r.rolname IN ('anon', 'authenticated')
  AND (has_sequence_privilege(r.rolname, c.oid, 'USAGE') OR has_sequence_privilege(r.rolname, c.oid, 'SELECT'));
```

**7. Session tokens at rest** (expected after 020: `raw` = 0)

```sql
SELECT count(*) FILTER (WHERE session_token LIKE 'h1:%') AS hashed,
       count(*) FILTER (WHERE session_token NOT LIKE 'h1:%') AS raw,
       count(*) FILTER (WHERE expires_at < now()) AS expired
FROM public.user_sessions;
```

**8. Which migrations look applied** (each `true` once applied)

```sql
SELECT to_regprocedure('public.start_new_word(text,text,date,integer,jsonb,jsonb,text)') IS NOT NULL AS m012,
       to_regprocedure('public.get_or_create_daily_plan(text,date,jsonb)') IS NOT NULL AS m013,
       to_regprocedure('public.complete_session(text,text,date,boolean,integer,integer,integer,text,jsonb)') IS NOT NULL AS m014,
       to_regclass('public.learning_sessions') IS NOT NULL AS m015,
       to_regclass('public.entitlement_grants') IS NOT NULL AS m016,
       to_regprocedure('public.review_queue(text,timestamptz,integer,integer,integer)') IS NOT NULL AS m017,
       to_regprocedure('public.set_word_status(text,text,text,text,jsonb,text)') IS NOT NULL AS m018,
       (SELECT bool_and(relrowsecurity) FROM pg_class WHERE oid = 'public.user_sessions'::regclass) AS m019_user_sessions;
```

## Interpreting results and what to do

| Result | Meaning | Action |
|---|---|---|
| Query 1, 3, 4 or 6 return rows | client roles can reach data or code | run 019 (idempotent); re-run the query |
| Query 2 returns rows | a policy exists that the migrations never created (made in the dashboard or by `enable_rls.py`) | read it: a policy for `anon`/`authenticated` with `qual = true` exposes the table; drop it after confirming nothing else uses it |
| Query 5 shows other SECURITY DEFINER functions | created outside the migrations | check their owner and body before keeping them |
| Query 7 `raw` > 0 | sessions from before hashing | after the new API is live, run 020 |
| Query 8 any `false` | migration not applied | apply in order (`docs/PRODUCTION_READINESS_DATABASE.md`) |

**9. Objects added by migration 023** (expected: two `true` rows in the first query, `false`/`false` in the second, 0 policies)

```sql
SELECT relname, relrowsecurity FROM pg_class
WHERE relname IN ('rate_limit_counters', 'email_verification_tokens') AND relnamespace = 'public'::regnamespace;

SELECT has_function_privilege('anon', 'public.rate_limit_hit(text,integer,integer,integer)', 'EXECUTE') AS anon,
       has_function_privilege('authenticated', 'public.rate_limit_hit(text,integer,integer,integer)', 'EXECUTE') AS authenticated;

SELECT count(*) AS policies FROM pg_policies WHERE schemaname = 'public'
  AND tablename IN ('rate_limit_counters', 'email_verification_tokens');
```

**10. Email verification state** (informational: how many students still need to verify)

```sql
SELECT count(*) FILTER (WHERE email_verified) AS verified, count(*) FILTER (WHERE NOT email_verified) AS unverified
FROM public.users;
```

Also check in the dashboard: Settings -> API keys: the `service_role` key is used only in
Render; the `anon` key is not used by the app (nothing breaks if it can read nothing).
