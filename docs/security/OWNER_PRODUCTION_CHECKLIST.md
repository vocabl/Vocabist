# Owner production checklist for PR #2

Audience: the project owner (or whoever holds the Supabase, Render and GitHub admin roles).
**The step-by-step, beginner-level version of this checklist is `OWNER_EXECUTION_GUIDE.md`; where the two differ, the guide is newer and was checked against the code.**
Source documents: `PRE_DEPLOYMENT_REVIEW.md` (section 9, C1-C8), `PRODUCTION_SECURITY_RUNBOOK.md`, `SECURITY_FIX_REGISTRY.md`,
`backend/migrations/023_security_hardening.sql`.

Ground rules
- **Never paste a password, API key, token or session value into chat, tickets, commits or screenshots.** Where this
  checklist asks you to "check that a secret is set", look only for the variable name and that it has a value; do not read it out.
- Nothing here has been done for you. Nothing in this repository run proves anything about production.
- PR #2 stays a **draft** and is **not merged** until section 6 says GO. Merging deploys to Render automatically.
- Save evidence as text or a screenshot that shows names and non-secret values only.

## 1. What is finished and what is not

| | Status |
|---|---|
| Code for SEC-02 to SEC-12, SEC-13 (files), SEC-14 (partly), SEC-16 (mostly) | **Done, tested locally** (890 backend, 132 PostgreSQL, 168 frontend tests; mutation-checked; verified on a real PostgREST and full local stack). On branch `security/remediation-2026-12`, PR #2 (draft). |
| Migration `023_security_hardening.sql` | **Written and tested locally** (apply, re-apply, rollback, old and new code). **Not applied to production.** |
| Reports, runbook, review | **Done** |
| Everything in C1-C8 below | **Not done. Needs you.** |
| Rotating the database password (SEC-01), deleting test accounts (SEC-13), enabling GitHub secret scanning | **Not done. Needs you.** (Not part of C1-C8 but required to close the incident.) |
| SEC-15 (app links), SEC-14 (sign-out everywhere), SEC-17 (imports) | Open, not release blockers |

## 2. Who needs which access

| Task | Needs |
|---|---|
| C1, C2 (Render part), C4, C5 (Render part), C6 | **Render** account with access to the service `vocabist-api-staging` (Dashboard -> Environment, Logs, Deploys) |
| C2 (finding the id), C3, C7 | **Supabase** project Owner/Admin (Dashboard -> SQL Editor, Database -> Backups) |
| C5 | **Resend** dashboard (the email account that owns the sender domain) |
| C8 | Whoever answers learner support (no system access) |
| GitHub secret scanning, merging PR #2 | **GitHub** repository admin (`vocabl/Vocabist`) |
| Post-deploy diagnostic (C4) | An **admin app account** of Vocabist (not a platform role) |

## 3. The eight checks

Each check: what to verify, where, expected result, evidence to keep.

### C1. The emailed-link base URL is set (blocks the release if missing)
**Why:** if neither variable is set, password-reset and verification links are built from whatever `Host` header the caller sends, and (after this PR) use `http`. An attacker could make a victim's reset email point to the attacker's site.
**Where:** Render -> `vocabist-api-staging` -> **Environment**.
**Check:** at least one of these exists and has a value (you do not need to open secrets; these two are not secret):

| Variable | Expected format | Example shape |
|---|---|---|
| `PUBLIC_API_URL` | `https://` + the API host, **no trailing slash, no `/api`** | `https://vocabist-api-staging.onrender.com` |
| `PASSWORD_RESET_URL_BASE` | same format (optional if `PUBLIC_API_URL` is set) | same |

If missing: add `PUBLIC_API_URL` in the **same** environment save as C2 and C4 (section 5). If you have a custom domain, use that host instead.
**Evidence:** screenshot of the variable list showing the name and the value (this value is not a secret).

### C2. The existing admin account is pinned (blocks the release if missing)
**Why:** after the release an administrator must either have a **verified email** or be pinned by account id. Your existing admin registered with a password and is not verified, so without the pin admin access stops at deploy.
**Step 1, find the admin's user id without exposing anyone else's data.** Preferred (no database access at all):
1. Sign in to the Vocabist app or API as the admin.
2. Call `GET https://<host>/api/auth/me` with that session. Read the token from a prompt, do not paste it anywhere:
   ```bash
   read -rs T; curl -s -H "Authorization: Bearer $T" https://<host>/api/auth/me; unset T
   ```
   The answer contains only **your own** record. Note the `user_id` value: it has the shape `user_` + 12 lowercase hex characters. It is an identifier, not a secret.

Alternative (Supabase SQL Editor, read-only, returns one row and no private data):
```sql
SELECT user_id FROM public.users WHERE email = '<ADMIN_EMAIL>';
```
(Do **not** select `password_hash`, and do not list other users.) Expect exactly one row.
**Step 2, set it:** Render -> Environment:

| Variable | Expected format |
|---|---|
| `ADMIN_USER_IDS` | the id(s), comma-separated, no spaces required, e.g. `user_0123456789ab` (two admins: `user_0123456789ab,user_ba9876543210`) |
| `ADMIN_EMAILS` | must already list the same admin's address (unchanged) |

Safe to save **before** the deploy **only if the id is exactly right**: the current production code already treats it as a second required list (exact, case-sensitive match), so a typo locks the admin out immediately. Right after saving, confirm `GET /api/admin/me` still answers `is_admin: true`; if not, correct or delete the variable.
**Evidence:** the variable name and the id value (screenshot). Confirm after deploy with V6 (`/api/admin/me` -> `is_admin: true`).

### C3. Migration 023 is applied and verified
Procedure in section 4. **Needs Supabase admin.** Do it **before** merging.
**Evidence:** the output of the four verification queries (they contain counts and true/false only).

### C4. Client-IP handling is understood, with temporary safety limits ready
**Why:** the app trusts the right-most `X-Forwarded-For` entry (`TRUSTED_PROXY_HOPS=1`). Render's exact header layout is not documented. If it is wrong, all students look like one address and sign-ups/Google sign-ins get refused.
**Before deploy (Render -> Environment, same save as C1/C2):** add these **temporary** variables (all non-secret, format `limit/window_in_seconds`):

| Variable | Temporary value | Normal default (what you will return to) |
|---|---|---|
| `RL_REGISTER_IP` | `500/3600` | `10/3600` |
| `RL_GOOGLE_IP` | `2000/900` | `30/900` |
| `RL_LOGIN_FAIL_IP` | `500/900` | `50/900` |
| `RL_REQUEST_IP` | `500/3600` | `10/3600` |
| `RL_CONFIRM_IP` | `500/3600` | `10/900` |
| `RL_VALIDATE_IP` | `500/3600` | `30/900` |
| `RL_VERIFY_IP` | `500/3600` | `30/900` |
| `RL_REGISTER_GLOBAL` | `2000/3600` **only if your Resend plan can carry it (C5)**; each sign-up sends one email | `300/3600` |
| `TRUSTED_PROXY_HOPS` | leave **unset** (default 1) | `1` |

For a school launch keep `RL_REGISTER_IP` and `RL_GOOGLE_IP` raised permanently (suggested `200/3600` and `300/900`).

**After deploy: the diagnostic** (needs an admin app account; prints only your own request):
```bash
read -rs T; curl -s -H "Authorization: Bearer $T" -H "X-Forwarded-For: 9.9.9.9" https://<host>/api/admin/diagnostics/client-ip; unset T
```
Run it from a network whose public address you know (search "what is my IP" on that network), then again from a second network (for example phone data).

| Field | Expected | If not |
|---|---|---|
| `resolved` | **your real public address**, different between the two networks, **never** `9.9.9.9` | If it is the same for both networks or looks like a Render/Cloudflare address: set `TRUSTED_PROXY_HOPS=2`, redeploy, repeat. If it is `9.9.9.9`: set `TRUSTED_PROXY_HOPS=1`; if still wrong, stop and raise it. |
| `trusted_proxy_hops` | `1` (or what you set) | |
| `shared_rate_limit_store` | `true` | **Not proof of the migration**: it reports whether the deployed code has the feature, not whether the database function exists. Confirm the migration with the startup log line `rate_limit_store ... "shared": true` and with rows appearing in `public.rate_limit_counters`. If the log says `"shared": false`, apply the migration or run `NOTIFY pgrst, 'reload schema';` in the SQL editor |
| `store_failures_since_start` | `0` | growing = the shared store is failing: check Supabase |

Only when `resolved` is correct: delete the temporary `RL_*` values (keep school-launch values) and redeploy.
**Evidence:** the JSON output from both networks (it contains your own public IP only; blur it if you prefer).

### C5. Email plan can carry verification + reset mail
**Why:** every sign-up now sends one email. Resend's free plan allows 100 emails a day; when exhausted, password-reset emails also fail (sign-up still works).
**Check (Resend dashboard):** your plan, daily and monthly quota, and the expected sign-ups per day (rough estimate is fine). Rule: expected daily sign-ups + resets + a safety margin must be below the daily quota; otherwise upgrade before launch.
**Check (Render -> Environment), non-secret ones:**

| Variable | Expected |
|---|---|
| `EMAIL_PROVIDER` | `resend` |
| `EMAIL_FROM` | `Vocabist <no-reply@your-verified-domain>` (domain shown as **Verified** in Resend) |
| `RESEND_API_KEY` | present (value hidden, do not read it out) |

**Evidence:** screenshot of the plan quota line and of the variable names.

### C6. CORS setting reviewed
**Why:** the default changes from "any website" to "no website". The mobile app is not affected; a browser client would be.
**Check:** Render -> Environment -> `CORS_ORIGINS`.

| Situation | Action |
|---|---|
| Variable absent, no browser client in use | Nothing to do (recommended) |
| Variable is `*` | It stays `*` after deploy (weaker than needed). If no browser client exists, delete it. |
| A web admin or other browser client exists | Set `CORS_ORIGINS` to its exact origin(s), format `https://admin.example.org` (comma-separated for several; no paths, no trailing slash) |

**Evidence:** screenshot of the variable (or its absence) and a line stating whether a browser client exists.

### C7. Restore point and quiet period
**Where:** Supabase -> **Database -> Backups** (daily backups on paid plans; Point-in-time recovery if enabled).
**Check:** a backup dated within the last 24 hours exists, or PITR is enabled. If the project has no backups (free plan), create a manual export of at least the `users`, `user_word_progress` and `user_sessions` tables (Table Editor -> Export, or `pg_dump` from your machine using the **rotated** password) and store it privately.
Also pick a window with the fewest students online (the migration briefly locks the `users` table) and keep the previous Render deploy available for rollback (Render -> Deploys shows it).
**Evidence:** screenshot of the backup list (dates) or the export file names.

### C8. Support note ready
No system access. Prepare a short note for whoever answers learners:
1. New passwords need **8 or more** characters. Older, shorter passwords still work for sign-in. Older app builds show only "Request failed (422)" when a 6-7 character password is refused.
2. A confirmation email is sent after sign-up; learners can keep studying without confirming.
3. If a learner who signed up with a password later taps **Continue with Google** with the same address, their progress is kept but the **password stops working** and they are signed out on other devices. They can use Google, or choose "Forgot password" to set a new one.
4. Free allowances: 3 page scans a day, 20 AI dictionary look-ups a day, meaning-search 150 an hour. GRE/GMAT word lists are Pro.
**Evidence:** the note text (or a link to where it is stored).

## 4. Database backup and migration procedure (C3, C7)

**Needs Supabase admin. Run in the Supabase SQL Editor of the production project. All checks below are read-only except step 5.**

1. **Backup first** (C7). Do not continue without a restore point.
2. **Baseline** (record these numbers; they must not change because of the migration):
   ```sql
   SELECT (SELECT count(*) FROM public.users) AS users,
          (SELECT count(*) FROM public.user_word_progress) AS progress_rows,
          (SELECT count(*) FROM public.saved_words) AS saved_rows;
   SELECT to_regclass('public.password_reset_tokens') IS NOT NULL AS migration_010_present;   -- must be true
   ```
3. Read the file `backend/migrations/023_security_hardening.sql` (in the PR branch) once; it is additive and safe to run twice.
4. Choose the quiet window (C7).
5. **Apply:** paste the whole file into a new SQL Editor tab and run it once. Expected: success with no error. If it stops with "run 010 first", nothing was changed (it runs as one unit); stop and ask.
6. **Verify with the four queries** (read-only):
   ```sql
   -- Q1: the email_verified column exists and is populated (Google-only accounts verified, password accounts not yet)
   SELECT count(*) FILTER (WHERE email_verified) AS verified, count(*) FILTER (WHERE NOT email_verified) AS unverified FROM public.users;
   -- Q2: both new tables have row-level security on
   SELECT relname, relrowsecurity FROM pg_class WHERE relname IN ('rate_limit_counters','email_verification_tokens');
   -- Q3: the public API key's role cannot run the new function
   SELECT has_function_privilege('anon', 'public.rate_limit_hit(text,integer,integer,integer)', 'EXECUTE');
   -- Q4: the function answers and only reads (cost 0)
   SELECT public.rate_limit_hit('runbook-check', 5, 60, 0);
   ```

   | Query | Expected |
   |---|---|
   | Q1 | one row; `verified` + `unverified` equals the `users` count from step 2; `unverified` is roughly the number of password accounts |
   | Q2 | two rows, `relrowsecurity` = `true` for both |
   | Q3 | `false` |
   | Q4 | JSON with `"allowed": true`, `"hits": 0`, `"limit": 5` |

7. **Re-run the baseline query** of step 2: identical numbers.
8. **If anything differs:** do not deploy. The rollback statements are in the header of the migration file (drop the two tables and functions, then the two columns); the old application does not depend on any of them.

Optional extra (read-only, recommended once): run queries 1-6 of `docs/SUPABASE_SECURITY_VERIFICATION.md` and keep the output.

## 5. Where each setting is saved, and the one-save rule

Do the Render changes in **one** save (Environment -> edit -> Save). Saving restarts the service on the **current (old)** code, which is harmless: the old code already honours `ADMIN_USER_IDS`, and ignores the new settings.

| Save in one batch | Variable |
|---|---|
| C1 | `PUBLIC_API_URL` (if missing) |
| C2 | `ADMIN_USER_IDS` |
| C4 | the temporary `RL_*` values |
| housekeeping | delete `FORWARDED_ALLOW_IPS`, `SUPABASE_DB_URL`, `DATABASE_URL`, `VOCABIST_ENV`, `VOCABIST_DEV_MOCK_PAYMENTS` **if they exist** (none is needed) |
| never | do not set `VOCABIST_ENV` to `development` or `test`; do not set `CORS_ORIGINS=*` |

GitHub (admin): Settings -> Code security: enable **Secret scanning** and **Push protection** (currently reported disabled). This is independent of the release.

## 6. Final checklist

Fill in as you go. "Verified" only with the evidence in the third column.

| # | Check | Evidence required | Owner action | Access | Status | Verified (date, by) |
|---|---|---|---|---|---|---|
| C1 | `PUBLIC_API_URL` or `PASSWORD_RESET_URL_BASE` is a correct `https://` base | Screenshot of the variable and value | Check; add if missing | Render | **NOT VERIFIED** | |
| C2 | Admin `user_id` found and in `ADMIN_USER_IDS`; `ADMIN_EMAILS` lists the admin | Variable screenshot; post-deploy `/api/admin/me` -> `is_admin: true` | Find id (`/auth/me`), set variable | Render (+ admin app account) | **NOT VERIFIED** | |
| C3 | Migration 023 applied; baseline unchanged; Q1-Q4 as expected | Pasted outputs of baseline, Q1-Q4, baseline again | Apply and verify in SQL Editor | Supabase admin | **NOT VERIFIED** | |
| C4 | Temporary IP limits set; diagnostic shows real address from two networks; temporary limits removed afterwards | Diagnostic JSON from both networks; variable list before/after | Set, deploy, run diagnostic, adjust hops, clean up | Render + admin app account | **NOT VERIFIED** | |
| C5 | Resend plan quota is sufficient; `EMAIL_PROVIDER`/`EMAIL_FROM` set; domain verified | Quota screenshot; variable names | Check plan; upgrade if needed | Resend + Render | **NOT VERIFIED** | |
| C6 | `CORS_ORIGINS` reviewed and not `*` unless justified | Screenshot or "absent" | Review/adjust | Render | **NOT VERIFIED** | |
| C7 | Backup within 24 h or PITR; quiet window chosen; previous deploy available | Backup list screenshot; chosen time | Check/create backup | Supabase admin + Render | **NOT VERIFIED** | |
| C8 | Support note ready | The note | Write and share | none | **NOT VERIFIED** | |
| S1 | DB password rotated; old one rejected (runbook A1) | The `password authentication failed` output | Rotate and test | Supabase admin | **NOT STARTED** (not a merge blocker; closes SEC-01) | |
| S2 | Test accounts removed (runbook A6) | Query result: no rows | Delete | Supabase admin | **NOT STARTED** | |
| S3 | GitHub secret scanning + push protection on | Settings screenshot | Enable | GitHub admin | **NOT STARTED** | |

**Outstanding blockers to merging PR #2:** C1, C2, C3, C4 (preparation), C5, C6, C7 (C8 is required before launch but does not stop the merge).
No evidence for any of them has been provided to this repository.

## 7. After all of C1-C7 are verified: the deploy steps (owner)

1. Mark PR #2 "Ready for review", merge (GitHub admin). Render deploys `main` automatically; watch the deploy log until it reports live.
2. Run verification V1-V16 from `PRE_DEPLOYMENT_REVIEW.md` section 6, **V4 (the diagnostic) first**.
3. Remove the temporary `RL_*` values and redeploy; repeat V4 and V5.
4. Watch the logs for 48 hours (V17). Rollback instructions: `PRE_DEPLOYMENT_REVIEW.md` section 8 (Render -> Deploys -> roll back to the previous deploy; the migration can stay).

## 8. Recommendation

| Question | Answer |
|---|---|
| Is the code ready? | **GO.** Complete and tested locally. |
| Is production ready? | **Unknown: no evidence for C1-C8.** |
| Merge/deploy PR #2 today on the evidence available? | **NO-GO.** C1, C2, C3 and C4 each decide whether sign-ups, admin access and reset links work in the first minutes after deploy, and none of them can be seen from the repository. |
| When does it become GO? | When C1-C7 show "Verified" with evidence in the table above, and the migration verification outputs match section 4. Then proceed with section 7. |
| Independent of the release | Rotate the database password (S1), delete the leaked test accounts (S2), enable GitHub secret scanning (S3). The security incident is not closed until S1 is verified. |
