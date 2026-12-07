# Production security runbook (for an authorized operator)

Everything here changes production, so the repository work did **not** do it. Nothing below is complete until
an operator has run it and independently verified the result. Never paste a password, key or token into chat,
tickets, commits or logs. Where a command needs a secret, read it from the prompt (`read -rs`).

Services involved: **Supabase** (project of the API; Dashboard + SQL editor), **Render** (`vocabist-api-staging`;
Dashboard -> Environment), **GitHub** (`vocabl/Vocabist`; Settings), Resend (verification and reset email).

## Order of work

```
A1 rotate DB password  ->  A2 sessions / keys  ->  A3 apply migration 023  ->  A4 Render settings
   ->  merge + deploy  ->  A5 post-deploy checks  ->  A6 test accounts  ->  A7 GitHub  ->  A8 verification of users
```
A1, A2, A6 and A7 do not depend on the release and should start now. A3 must happen **before** the deploy.
The deploy happens when the branch is merged to `main` (Render builds every commit to `main`).

---

## A1. Rotate the Supabase database password (SEC-01) - Critical

| | |
|---|---|
| Secret | Password of the `postgres` database role of the Vocabist Supabase project (exposed in Git commit `a4aa354`, public repository since 2026-09-29) |
| Affected service | Supabase Postgres. The running API does **not** use it (it uses the service-role key over HTTPS), so rotating does not take the app down. Consumers: `backend/migrations/enable_rls.py` (reads `SUPABASE_DB_URL`), your SQL clients, Supabase CLI links, any old Emergent / Cloud Run environment. |
| Permission | Supabase project Owner/Admin; Render Dashboard access if `SUPABASE_DB_URL` or `DATABASE_URL` is set there |

Sequence
1. Supabase Dashboard -> Project Settings -> Database -> **Reset database password**. Generate a long random one in a password manager.
2. Wait about a minute.
3. Update every place that stored the old URL: local `backend/.env` (never committed), pgAdmin/DBeaver/TablePlus, `supabase link`, Render env (`SUPABASE_DB_URL`, `DATABASE_URL`: delete them if present; the API does not read them).
4. Do **not** change `SUPABASE_URL` or `SUPABASE_SERVICE_ROLE_KEY` in this step.

Verification
- `curl https://<render-host>/readyz` still reports `"database": true` (the app does not depend on the password).
- The old password is refused. On your machine, type the OLD password at the prompt (it is not saved in shell history):
  ```bash
  read -rs PGPASSWORD; export PGPASSWORD
  psql "host=db.<project-ref>.supabase.co port=5432 user=postgres dbname=postgres sslmode=require" -c 'select 1'
  unset PGPASSWORD
  ```
  Expected: `password authentication failed`.
- Supabase -> Logs -> Postgres: look for logins as `postgres` from addresses that are not yours or Supabase's (retention is short, so this cannot cover the whole exposure window; "nothing seen" is not proof).

Rollback: a password reset cannot be undone, and should not be. If a tool breaks, give it the new password.
Do not consider SEC-01 closed until the old password is confirmed rejected.

## A2. Sessions and service-role key (SEC-01 follow-up)

The leaked role could read `user_sessions` and other tables. Sessions are stored hashed (migration 020), so a stolen
row does not log anyone in, but a precaution is cheap.
1. After A1, in the SQL editor: `DELETE FROM public.user_sessions;` (every student signs in once again; no learning data changes).
2. Decide on the **service-role key**: it was not found in Git, but the old project JWT secret may have been readable by the `postgres` role. Rotating is recommended. Supabase -> Project Settings -> API: rotate the JWT secret / move to the new secret key format, then **immediately** set the new value as `SUPABASE_SERVICE_ROLE_KEY` on Render (the API returns errors until you do). Do it in a quiet period.
3. Verify: `/readyz` shows `"database": true`; sign in on a test account.

Rollback for step 2: Supabase keeps no way to restore the old JWT secret; if the new value was mistyped on Render, correct it. Prepare the new value before rotating.

## A3. Apply migration 023 (before the deploy) - SEC-03, SEC-04, SEC-08, SEC-14

File: `backend/migrations/023_security_hardening.sql` (additive; safe to run twice; requires 010 to exist).
Permission: Supabase SQL editor on the production project. Run in a **transaction-capable** editor tab, or paste whole.

What it does: two new tables (`rate_limit_counters`, `email_verification_tokens`), two columns on `users`
(`email_verified`, `email_verified_at`), functions `rate_limit_hit` and `purge_expired_security_rows`, RLS on with no
policies, client roles revoked. One data change: Google-created accounts (no password) are marked verified.

Verification (read-only; also queries 9-10 in `docs/SUPABASE_SECURITY_VERIFICATION.md`)
```sql
SELECT count(*) FILTER (WHERE email_verified) AS verified, count(*) FILTER (WHERE NOT email_verified) AS unverified FROM public.users;
SELECT relname, relrowsecurity FROM pg_class WHERE relname IN ('rate_limit_counters','email_verification_tokens');       -- both true
SELECT has_function_privilege('anon', 'public.rate_limit_hit(text,integer,integer,integer)', 'EXECUTE');                 -- false
SELECT public.rate_limit_hit('runbook-check', 5, 60, 0);                                                                 -- {"allowed": true, "hits": 0, ...}
```
Rollback: roll the API back first. The objects can then be dropped (statements are in the migration header). If the API is
deployed **before** the migration, it still works: limits fall back to per-process counters (logged as
`rate_limit_store_unavailable`), registration still succeeds, verification emails are not sent, and admin access that depends on a
verified email is refused (use A4's `ADMIN_USER_IDS`).

## A4. Render settings (Dashboard -> vocabist-api-staging -> Environment) - SEC-02, 04, 09, 11

Saving environment changes redeploys the service. Make all changes in one save, after A3.

| Variable | Action | Why |
|---|---|---|
| `ADMIN_USER_IDS` | **Set** to the `user_id` (`user_xxxxxxxxxxxx`) of each administrator. Find it in the SQL editor: `SELECT user_id, email, email_verified FROM public.users WHERE email = '<ADMIN_EMAIL>';` | SEC-04: pins the administrator to that exact account. Without it, the admin account must have a verified email (and is refused until it has). Check this first or admin access ends at deploy. |
| `ADMIN_EMAILS` | keep | allow-list |
| `TRUSTED_PROXY_HOPS` | `1` (default; confirm in A5) | SEC-02 |
| `FORWARDED_ALLOW_IPS` | should be unset (never `*`); no longer security-relevant, see `PRE_DEPLOYMENT_REVIEW.md` R-10 | SEC-02 |
| `VOCABIST_ENV` | **unset** (or `production`). Never `development`/`test` | SEC-09: docs stay off |
| `CORS_ORIGINS` | unset, or the exact web origin(s). **Not `*`** unless a web build really needs it | SEC-11 |
| `EMAIL_PROVIDER`, `RESEND_API_KEY`, `EMAIL_FROM` | confirm set, sender domain verified, plan quota sufficient (free plan: 100 emails/day) | verification and reset emails |
| `PUBLIC_API_URL` or `PASSWORD_RESET_URL_BASE` | **required**: `https://` API address | without it, emailed links are built from the request Host (reset-link poisoning) and now use `http` (`PRE_DEPLOYMENT_REVIEW.md` R-1) |
| `RL_*` | optional, only to change limits (`RL_Q_VISUAL_EXTRACT_FREE=5`, `RL_LOGIN_FAIL_IP=50/900`) | SEC-08, tuning |
| `ADMIN_USER_IDS` for anyone else | do not add | least privilege |

Rollback: re-enter the previous values (Render keeps an environment history). Removing `ADMIN_USER_IDS` returns to
"verified email" mode.

## A5. Post-deploy checks (after merging to `main` and the deploy finishes)

1. `GET /healthz`, `GET /readyz` -> 200, `"database": true`.
2. **Client IP (SEC-02).** As the administrator, from a machine whose public address you know:
   ```bash
   curl -s -H "Authorization: Bearer <admin session token>" -H "X-Forwarded-For: 9.9.9.9" https://<host>/api/admin/diagnostics/client-ip
   ```
   `resolved` must be **your** public address, never `9.9.9.9`. (`shared_rate_limit_store` only reports that the code has the feature; confirm the migration with the startup log line `rate_limit_store ... "shared": true`.)
   - `resolved` is a Render/Cloudflare address, or the same for different networks: set `TRUSTED_PROXY_HOPS=2` (or higher) and repeat.
   - `resolved` equals the forged value: hops is `0` or the platform does not append; set `1` and re-check; if it still happens do not rely on per-IP limits and tell the engineer.
3. `GET /docs`, `/redoc`, `/openapi.json` -> 404. `GET /api/admin/openapi.json` with a non-admin token -> 403.
4. Response headers on `/healthz`: `x-content-type-options`, `referrer-policy`, `content-security-policy` present; note whether `strict-transport-security` is also added by the edge (LOCK 11).
5. Limits: `POST /api/auth/register` 11 times in an hour from one address -> the 11th is 429 (use disposable addresses on a test domain and delete them afterwards).
6. Verification email: register a new test account; the email arrives; the link marks `email_verified` (`SELECT email_verified FROM public.users WHERE email = ...`).
7. Search smoke test (SEC-12): in the app, search for `a,b)` and `100%`; expected: results or empty list, no error.
8. Exam (SEC-07): a free account opening GRE sees the locked screen with the count and no words.
9. Log line `rate_limit_store ... "shared": true` appears at startup; `rate_limit_store_unavailable` must not repeat.

Rollback of the release: redeploy the previous Render deploy. Migration 023 objects are harmless to an older API
(they are only added); leave them.

## A6. Test and QA accounts (SEC-13)

Exposed: a student test account and password (`test_result.md`, scripts, and Git history), an administrator QA account
name and password in `backend/tests/manual_admin_check.py` (history). Whether they exist in production is unknown.
1. Read-only look-up (the addresses are in the historical versions of `test_result.md` and `backend/tests/manual_admin_check.py`; list the commits with `git log --all --oneline -- test_result.md backend/tests/manual_admin_check.py`):
   ```sql
   SELECT user_id, email, tier, created_at FROM public.users WHERE email IN ('<TEST_EMAIL>', '<QA_ADMIN_EMAIL>');
   ```
2. If they exist: **delete the accounts** (preferred; sign in as the account and use Profile -> Delete account, or in SQL `DELETE FROM public.users WHERE user_id = '<id>';` which cascades), or change their passwords.
3. Make sure neither address is in `ADMIN_EMAILS`.
Verification: the query returns no rows; signing in with the old values fails.
Rollback: none needed; recreate throwaway accounts locally for tests, using environment variables.

## A7. GitHub (SEC-01, SEC-13)

Permission: repository admin.
1. Settings -> Code security: enable **Secret scanning**, **Push protection**, Dependabot security updates (all report `disabled` today; free for public repositories).
2. Optional **history rewrite** (only after A1 and A6; removes dead values from view, does not make them safe): follow `docs/SECURITY_INCIDENT_2026-12_DB_PASSWORD.md` step 6. It needs a force-push of every branch; coordinate with every clone owner.
3. After rewriting, update `.gitleaksignore` (hashes change) and re-run the `secret-scan` workflow.
Verification: `gh api repos/vocabl/Vocabist --jq .security_and_analysis` shows `enabled`; the workflow is green.

## A8. Existing accounts and email verification (SEC-04) - user strategy

- **No learner is locked out.** Password sign-in does not require verification. Only administrators need it, and Google linking uses it.
- Google-created accounts are verified by migration 023. Password accounts become verified when the owner opens the emailed link or completes a password reset. There is no resend button in the app yet; the endpoint exists (`POST /api/auth/email/resend`).
- A student who registered with a password, never verified, and later taps "Continue with Google" with the same address **keeps all progress but loses the password** (it is discarded because it may have been set by someone else). Support answer: "use Google, or choose 'Forgot password' to set a new password".
- Recovery for a student who lost access: they request a password reset (the link proves the address and signs out all other sessions).
- Reporting query for support: `SELECT count(*) FILTER (WHERE NOT email_verified) FROM public.users WHERE password_hash IS NOT NULL;`
- Optional follow-up (product decision, not built): an in-app prompt to verify.

## A9. Items awaiting external action

| Item | Action | Owner |
|---|---|---|
| SEC-15 reset deep link | Register a domain for Android App Links / iOS Universal Links, host `assetlinks.json` and the apple-app-site-association file, switch the reset page from `vocabist://` to the https link | engineering + domain owner |
| SEC-16 DNS-level SSRF | Resolve audio hosts with a custom resolver and refuse private results, or only allow a fixed list of recording hosts | engineering |
| Supabase network restrictions | Dashboard -> Database -> Network restrictions: allow only the Render egress addresses/your office if direct Postgres access is not needed; enforce SSL | Supabase admin |
| RLS and grants (LOCK 16) | Run queries 1-10 of `docs/SUPABASE_SECURITY_VERIFICATION.md` in the production SQL editor; all expectations are in the file; attach the output to the incident ticket | Supabase admin |

## Verification checklist (production, to be ticked by the operator)

| # | Check | Done by | Date |
|---|---|---|---|
| 1 | Old DB password rejected (A1) | | |
| 2 | `user_sessions` cleared; key decision recorded (A2) | | |
| 3 | Migration 023 applied; four verification queries pass (A3) | | |
| 4 | `ADMIN_USER_IDS` set; `FORWARDED_ALLOW_IPS`, `VOCABIST_ENV` unset; `CORS_ORIGINS` reviewed (A4) | | |
| 5 | Diagnostic shows the real client address (A5.2) | | |
| 6 | Docs/OpenAPI 404, headers present (A5.3-4) | | |
| 7 | Verification email works (A5.6) | | |
| 8 | Test accounts removed (A6) | | |
| 9 | GitHub secret scanning + push protection enabled (A7) | | |
| 10 | Queries 1-10 of the Supabase verification file return the expected rows (A9) | | |
