# Vocabist security release: owner execution guide

For: the project owner. Assumes you are comfortable with web dashboards and can copy and paste a command, but have not run a
production deployment before. You do **not** need to read the source code: everything you must check or type is below.

Companion documents (more detail, written for engineers): `PRE_DEPLOYMENT_REVIEW.md`, `PRODUCTION_SECURITY_RUNBOOK.md`,
`OWNER_PRODUCTION_CHECKLIST.md`. If this guide and an older document disagree, **this guide is the newer, code-checked one**
(see section 2 for the corrections).

---

## 0. Read this first

### 0.1 What is already done, and what only you can do

| Done by the engineering work (tested on a laptop and a local database) | Only you can do (production) |
|---|---|
| The code on branch `security/remediation-2026-12` (PR #2, **draft**) | Check and change settings in **Render** |
| The database migration file `023_security_hardening.sql` | Run the migration in the **Supabase** SQL editor |
| The reports, runbook and this guide | Check the **Resend** email plan |
| | Rotate the leaked database password (Supabase) |
| | Delete leaked test accounts (Supabase) |
| | Turn on **GitHub** secret scanning |
| | Merge PR #2 and watch the deploy |

**Nothing in this guide has been done for you, and no check below is "passed" until you have written evidence for it.**

### 0.2 Golden rules
1. **Never paste a password, API key, token or session value** into chat, email, tickets, screenshots or Git. When a command needs one, the command asks for it on a hidden prompt (`read -rs`).
2. Use **throwaway test accounts** for tests. Never test with a real student's account.
3. **Do the stages in order.** Each stage ends with a STOP check. If a STOP condition is true, do not continue; undo the last step (the undo is written next to it).
4. Merging PR #2 can **deploy it automatically**. Section Stage C explains how to keep deployment under your control.
5. Database password rotation (Part 2) is separate from this release. Do it **soon**, but you do not have to finish it before deploying.

### 0.3 Words used
- **Render**: where the Vocabist API runs (service `vocabist-api-staging`). **Environment variable**: a named setting in Render (Dashboard -> your service -> **Environment**). Saving a change **restarts** the service.
- **Supabase**: the database. **SQL Editor**: Supabase Dashboard -> **SQL Editor**, where you paste and run queries.
- **Resend**: the service that sends emails (sign-up confirmation, password reset).
- **Deploy**: Render builds and starts a new version of the API. **Rollback**: go back to the previous version (Render -> **Deploys**).
- **Admin app account**: a Vocabist account that is an administrator inside the Vocabist app.
- `<HOST>` in commands means *your API's web address without `https://`*, for example `my-api.onrender.com`. **Discover it from Render**; do not copy an example.

### 0.4 What must be discovered vs what you configure

| You must **discover** (do not guess) | You **configure** (value given in this guide) |
|---|---|
| Your API's public address (Render service page) | `TRUSTED_PROXY_HOPS` (start unset = 1) |
| The admin's `user_id` (from the app/API) | Temporary `RL_*` limits |
| Your Resend plan and daily email limit | `ADMIN_USER_IDS` = the id you discovered |
| Whether you have a browser-based client (see C6) | `PUBLIC_API_URL` = `https://` + the address you discovered |
| Whether Supabase has a restore point for you | `CORS_ORIGINS` (normally leave unset) |

### 0.5 Evidence
Every check has an **Evidence** line. Evidence means something a second person could look at: a screenshot that shows variable
**names** and non-secret **values** (never secret values), pasted command output that contains no secrets, or a dated note.
Keep it in one private folder. Fill in the table in section 9 as you go.

---

## 1. What was checked for this guide (against the real code)

Read from the repository on branch `security/remediation-2026-12` (HEAD at the time of writing: `90c0728`, main baseline `b9d108c`).

| Topic | What the code actually does | File |
|---|---|---|
| Email link base (C1) | Reads `PASSWORD_RESET_URL_BASE` **first**, then `PUBLIC_API_URL`. Removes a trailing `/`, then removes a trailing `/api`. Does **not** check for `https`. If neither is set, it builds the link from the incoming request (`http` after this PR). Same function builds password-reset and verification links: `{base}/reset-password#token=...` and `{base}/verify-email#token=...` | `backend/password_reset.py` (`public_base_url`), `backend/email_verification.py` |
| Audio links | Use `PUBLIC_API_URL` only, and do **not** remove `/api`, so `PUBLIC_API_URL` must never end in `/api` | `backend/server.py` (`APP_URL`, `tts_path`) |
| Admin pin (C2) | `ADMIN_USER_IDS`: comma-separated; spaces around each id are ignored; matching is **exact and case-sensitive**. If it is set, an admin must be on `ADMIN_EMAILS` **and** have an id in the list. If it is empty, the new version requires a **verified email** instead. **The old version (current production) already behaves this way when the list is set**, so saving it before the deploy changes nothing else | `backend/admin_routes.py`, old file at `b9d108c` |
| A wrong id | Nobody is admin (in both versions). Fix = correct the variable | same |
| `user_id` shape | `user_` + 12 lowercase hex characters, e.g. `user_0123456789ab` (example shape only) | `server.py` (`make_user_id`) |
| Migration (C3) | Needs `public.password_reset_tokens` (migration 010) and the `users` / `user_sessions` tables; additive; safe to run twice | `backend/migrations/023_security_hardening.sql` |
| Rate limits (C4) | Variable `RL_<NAME>` = `limit` or `limit/window_in_seconds`; `RL_<NAME>_FREE` / `_PRO` for tiered limits. A bad value is ignored (and logged) | `backend/rate_limit.py` |
| Client IP (C4) | Takes the entry `TRUSTED_PROXY_HOPS` places from the **right** of `X-Forwarded-For` (default 1) | `backend/rate_limit.py` |
| Email (C5) | One verification email per new password sign-up; reset emails only when the account exists; a "this account uses Google" notice also counts | `server.py`, `email_verification.py`, `password_reset.py` |
| CORS (C6) | If `CORS_ORIGINS` is empty or absent there is **no CORS middleware at all**. Entries are comma-separated origins | `backend/server.py` |
| Admin client | The administrator screens are inside the **mobile app** (`frontend/app/admin/*`). `docs/ADMIN_WEB_PLAN.md` says a web admin is only a plan: nothing browser-based was built | `docs/ADMIN_WEB_PLAN.md` |

---

## 2. Corrections found in this review (they supersede older text)

1. **The diagnostic's `shared_rate_limit_store` field is not proof that migration 023 is applied.** It is `true` whenever the deployed
   code has the feature, even if the database lacks the function. (`backend/admin_routes.py` checks the code, not the database.)
   Older documents said "`false` means the migration is missing". **Do not rely on that field.** Use instead: the startup log line
   `rate_limit_store ... "shared": true` (this one *does* call the database), and the rows appearing in `rate_limit_counters`
   (Stage D). This is a small defect in a diagnostic, not a security problem, and was **not** changed (no code changes allowed here).
2. **`docs/RENDER.md` and `docs/DEPLOYMENT.md` still said CORS defaults to `*`.** That was true before PR #2. After PR #2 the default is
   "no cross-origin access". The two lines were corrected.
3. **Temporary `RL_REGISTER_GLOBAL=2000/3600` raises how many emails an abuser could trigger** (each sign-up sends one email). On a
   Resend plan with a small daily quota this matters (C5). The guide below ties the two together.
4. **A forged-`Host` test (old V9) is not expected to work against Render**, because Render is expected to route requests by host name (not verified here). The risk the
   variable (C1) removes is mainly the `http` scheme in links and any extra host names that point at the service. Check the **link in the
   real email** instead (Stage D). Setting the variable is still required.
5. **Saving a wrong `ADMIN_USER_IDS` locks the admin out immediately, even on the current version.** Older text called the save "safe";
   it is safe **only if the id is right**. Stage A has a verification step with a STOP.
6. **Merge method can skip the deploy.** The commits on this branch contain the text `[skip render]`. A GitHub *squash* merge copies commit
   titles into the message, which can make Render skip the deploy. See Stage C.

---

## Stage A: Preparation (no changes to production)

### A1. Confirm your access
- [ ] **Render:** you can open the service `vocabist-api-staging`, its **Environment**, **Logs** and **Deploys** pages.
- [ ] **Supabase:** you can open the project, **SQL Editor** and **Database -> Backups**.
- [ ] **Resend:** you can sign in and see usage/quota.
- [ ] **GitHub:** you are an admin of `vocabl/Vocabist` (Settings tab is visible).
- [ ] **Vocabist admin app account:** you can sign in as the administrator.
Evidence: _list what you can access (no screenshots of secrets)_ ______________________

**STOP** if you lack Render or Supabase access: nobody else can finish C1-C4 or C7 for you.

### A2. Review the pull request
- [ ] Open https://github.com/vocabl/Vocabist/pull/2 . Confirm it still says **Draft** and **has not been merged**.
- [ ] Skim the **Files changed** tab only for anything surprising (secrets, unfamiliar files). The list of what changed is in `docs/security/SECURITY_FIX_REGISTRY.md`.
Evidence: PR status + date ______________________

### A3. C1: confirm the public HTTPS address of your API
**Why:** emailed links (password reset, email confirmation) must point to your real address, over `https`.
**Where:** Render -> your service -> the page header shows the service URL (it ends in `.onrender.com` unless you added a custom domain; custom domains are under **Settings -> Custom Domains**).
- [ ] Write down the exact address: `https://<HOST>` ______________________
- [ ] Open `https://<HOST>/healthz` in a browser. You should see `{"status":"ok"}`.
- [ ] Compare with the address the app uses: in the repository file `frontend/src/startup/startup.ts` the line `PRODUCTION_API_URL` shows the address the mobile app calls. They should be the same host. If they differ, **STOP** and ask which one is the real production API.
- [ ] Render -> **Environment**: look for `PASSWORD_RESET_URL_BASE` and `PUBLIC_API_URL`.

| Variable | Format | Rules |
|---|---|---|
| `PUBLIC_API_URL` | `https://<HOST>` | `https://` required (the code does not enforce it, you must). **No trailing slash. Never `/api` at the end.** (Audio links break if `/api` is included.) |
| `PASSWORD_RESET_URL_BASE` | same | Optional. If you set both, **this one wins** for emailed links. Setting only `PUBLIC_API_URL` is simplest. |

- [ ] Decide: *already set correctly* / *must add* `PUBLIC_API_URL` (it goes into the single Render save in Stage C).
Evidence (screenshot of the two rows, value visible; these values are not secret): ______________________

**STOP** if the value starts with `http://`, ends with `/api`, or points at a different service.

### A4. C2: find the existing administrator's id (without exposing anyone else's data)
**Why:** after this release an admin must be pinned by account id (or have a verified email). Your admin account was created before verification existed, so it is **not verified**.

Method 1 (recommended; needs no database access). In Terminal (Mac/Linux; on Windows use WSL or Git Bash):
```bash
HOST="<HOST>"          # your address from A3, without https://
read -rs -p "Admin password: " PW; echo          # typed hidden; never shown
read -r  -p "Admin email: " EM
TOKEN=$(curl -s -X POST "https://$HOST/api/auth/login" -H 'Content-Type: application/json' \
  -d "{\"email\":\"$EM\",\"password\":\"$PW\"}" | python3 -c 'import sys,json; print(json.load(sys.stdin).get("token",""))')
unset PW
[ -n "$TOKEN" ] && echo "logged in" || echo "login FAILED"
curl -s -H "Authorization: Bearer $TOKEN" "https://$HOST/api/auth/me"
curl -s -H "Authorization: Bearer $TOKEN" "https://$HOST/api/admin/me"
```
You will see **only your own** record. Note the value after `"user_id":` (looks like `user_` and 12 letters/digits). It is an id, not a secret.
`/api/admin/me` should show `"is_admin":true` (current production behaviour, before the change). Keep `TOKEN` in this terminal window only; closing it discards it. (If the admin signs in with Google only, sign in through the app and use another route: ask an engineer for help; do not share a Google token.)

Method 2 (Supabase SQL Editor, read-only, returns one value):
```sql
SELECT user_id FROM public.users WHERE email = '<ADMIN_EMAIL>';
```
Expect exactly **one** row. Never select `password_hash`, and never list other users.

- [ ] Admin `user_id` found: `user_______________` (exact copy; case matters)
- [ ] It matches the format `user_` + 12 lowercase letters/digits.
- [ ] If there is more than one administrator, repeat for each (comma-separate them later).
Evidence: the id (not secret) + `is_admin:true` line ______________________

**STOP** if `/api/admin/me` says `is_admin:false` today: the admin email may not be in `ADMIN_EMAILS` on Render. Fix that first (Render -> Environment -> `ADMIN_EMAILS`: the admin's address, comma-separated if several).

### A5. C4: prepare temporary rate limits (no change yet)
**Why:** the new code limits sign-ups and logins per client address. If Render passes the client address in an unexpected way, **all students would look like one address** and be refused. You will deploy with generous temporary limits, check the address, then tighten.

Temporary values to add in Stage C (format `limit/seconds`; these are not secret):

| Variable | Temporary | What it limits | Value to restore later |
|---|---|---|---|
| `RL_REGISTER_IP` | `500/3600` | new accounts per address per hour | remove (default `10/3600`) or `200/3600` for schools |
| `RL_GOOGLE_IP` | `2000/900` | Google sign-ins per address per 15 min | remove (default `30/900`) or `300/900` for schools |
| `RL_LOGIN_FAIL_IP` | `500/900` | **failed** logins per address per 15 min | remove (default `50/900`) |
| `RL_REQUEST_IP` | `500/3600` | password-reset requests per address | remove (default `10/3600`) |
| `RL_CONFIRM_IP` | `500/3600` | password-reset completions per address | remove (default `10/900`) |
| `RL_VALIDATE_IP` | `500/3600` | reset-link checks per address | remove (default `30/900`) |
| `RL_VERIFY_IP` | `500/3600` | email-confirmation clicks per address | remove (default `30/900`) |
| `RL_REGISTER_GLOBAL` | **see C5 first** | all sign-ups together per hour | remove (default `300/3600`) |

Do **not** add `TRUSTED_PROXY_HOPS` now (unset = 1). Per-email limits are left alone on purpose (they do not depend on the address).
**For a school launch,** keep `RL_REGISTER_IP` and `RL_GOOGLE_IP` raised permanently: a classroom shares one public address.
- [ ] I have this table ready for Stage C.

### A6. C5: confirm email capacity
**Why:** every new password sign-up sends **one** confirmation email, and password-reset requests send more. All of them use the same Resend quota. When the quota is used up:
- sign-ups **still succeed** (the email just does not arrive; the server logs `send_failed`);
- password-reset **requests still answer "if an account exists, we sent instructions"** but no email arrives, so students cannot reset passwords.

How many emails can the limits allow? Per hour, up to: sign-ups = `RL_REGISTER_GLOBAL` (default **300**); reset emails = 3 per address per 30 minutes and 10 per client address per hour; confirmation re-sends = 3 per student per hour. So **with default limits, an abuser can already send ~300 confirmation emails an hour**, and with the temporary `2000/3600` up to ~2,000.

**Where:** Resend dashboard -> your **plan / usage / quotas** page (labels vary; look for "daily" and "monthly" limits). Do not guess or assume your plan's numbers; read them.
- [ ] Daily email limit on my plan: ________  Monthly: ________
- [ ] Expected sign-ups per day at launch (your estimate): ________  Password resets per day (assume 10% of active users): ________
- [ ] Rule: `sign-ups + resets + confirmation re-sends` must stay **below 70%** of the daily limit. If not: upgrade the plan **or** cap sign-ups with a daily window, for example `RL_REGISTER_GLOBAL=50/86400` (50 new accounts per day in total). Choose one: ______________________
- [ ] If the plan is small, **do not** raise `RL_REGISTER_GLOBAL` temporarily; leave it at its default or use the daily cap above.
- [ ] Render -> Environment, non-secret values present: `EMAIL_PROVIDER` = `resend`; `EMAIL_FROM` = `Vocabist <no-reply@your-domain>` (the domain must show **Verified** in Resend). `RESEND_API_KEY` exists (do not open or copy it).
Evidence (quota screenshot + variable names): ______________________

**STOP** if the email domain is not verified in Resend or `EMAIL_PROVIDER` is not `resend`: confirmation and reset emails would not be sent at all.

### A7. C6: review CORS
**What it is:** a browser safety rule. It matters only if a **web page** calls your API. The Vocabist mobile apps (including the admin screens, which live inside the app) do **not** use CORS.
After PR #2: if `CORS_ORIGINS` is **absent or empty**, no website may call the API (the server sends no CORS headers). If it is set, only the listed origins may (format: `https://admin.example.org`, comma-separated, no path, no trailing slash). `*` allows every website.
**Where:** Render -> Environment -> `CORS_ORIGINS`.
- [ ] Is there any browser-based client of the API (a web admin, the Expo web build used by real users)? The repository contains **none in use** (the web admin is only a plan in `docs/ADMIN_WEB_PLAN.md`), but **you** confirm: yes / no ______
- [ ] If **no** and the variable exists: plan to delete it (it may currently be `*`). If **yes**: write the exact origin(s) here and plan to set them: ______________________
- [ ] Never `*` in production.
Evidence: screenshot of the variable (or its absence) + your yes/no ______________________

---

## Stage B: Database preparation (needs Supabase admin)

All queries in this stage are **read-only** except the migration itself (B5).

### B1. C7: confirm a restore point
**Where:** Supabase Dashboard -> your project -> **Database -> Backups** (labels may differ slightly by plan).
- [ ] The page shows what applies to your plan: scheduled daily backups and/or **Point in Time Recovery**. Write what it says: ______________________
- [ ] A backup dated **within the last 24 hours** exists, **or** Point in Time Recovery is enabled and shows an available range up to now.
- [ ] If your plan has no backups: create a manual export of at least `users`, `user_word_progress` and `user_sessions` (Table Editor -> choose table -> export as CSV) and store it privately. (This contains personal data: keep it encrypted/private and delete it when the release is stable.)
- [ ] Choose a quiet time (the migration briefly locks the `users` table; fewest students online, for example early morning in your main time zone): ______________________
Evidence: backup list screenshot (dates visible) or export file names ______________________

**STOP** if there is no restore point of any kind. Do not apply the migration.

### B2. Record baseline counts
Run in the SQL Editor and **copy the result** into the evidence line:
```sql
SELECT (SELECT count(*) FROM public.users)               AS users,
       (SELECT count(*) FROM public.user_word_progress)  AS progress_rows,
       (SELECT count(*) FROM public.saved_words)         AS saved_rows,
       (SELECT count(*) FROM public.user_sessions)       AS sessions;
SELECT to_regclass('public.password_reset_tokens') IS NOT NULL AS migration_010_present;
```
Expected: four numbers, and `migration_010_present` = **true**.
- [ ] `users` ______  `progress_rows` ______  `saved_rows` ______  `sessions` ______
**STOP** if `migration_010_present` is `false`: the migration will refuse to run ("run 010 first"); ask an engineer.

### B3. Review the migration
- [ ] Open `backend/migrations/023_security_hardening.sql` on GitHub (branch `security/remediation-2026-12`). In plain words it: adds two columns to `users` (`email_verified`, `email_verified_at`), creates two new tables (`rate_limit_counters`, `email_verification_tokens`) and two functions (`rate_limit_hit`, `purge_expired_security_rows`), locks them so only the API can use them, and marks Google-created accounts as verified. It deletes nothing and can be run twice.
- Facts (tested on a local database): safe to run again; briefly locks `users` while adding the columns; the old app version keeps working with it applied; the new app works with or without it (reduced protection without it).

### B4. Choose the moment
- [ ] I will apply the migration **before** merging PR #2 (recommended).

### B5. Apply the migration (only when you explicitly decide to)
1. Supabase -> **SQL Editor** -> new query.
2. Paste the **entire** contents of `backend/migrations/023_security_hardening.sql`.
3. Run it **once**. Expected: success message, no error.
- [ ] Result: success / error text: ______________________

**STOP** if there is an error. Do not retry repeatedly. Copy the error text. Possible meaning: `run 010 first` = prerequisite missing; an error about permission = you are not on the project owner role. The migration is safe to run again after the cause is fixed; nothing destructive happened.
(If the editor stops half-way, running the whole file again is safe: every statement tolerates repetition.)

### B6. Run the four verification queries (read-only)
Run them one at a time:
```sql
-- Q1: the new column exists and is filled in
SELECT count(*) FILTER (WHERE email_verified)     AS verified,
       count(*) FILTER (WHERE NOT email_verified) AS unverified
FROM public.users;

-- Q2: both new tables have row-level security switched on
SELECT relname, relrowsecurity FROM pg_class
WHERE relname IN ('rate_limit_counters','email_verification_tokens');

-- Q3: the public (anon) role cannot run the new function
SELECT has_function_privilege('anon', 'public.rate_limit_hit(text,integer,integer,integer)', 'EXECUTE');

-- Q4: the function works and only reads (cost 0 = look, do not count)
SELECT public.rate_limit_hit('runbook-check', 5, 60, 0);
```

| Query | Expected result | If different |
|---|---|---|
| Q1 | one row; `verified + unverified` = the `users` number from B2. `verified` = accounts created with Google; `unverified` = accounts with a password (all of them, for now) | **STOP**; column missing = migration not applied |
| Q2 | two rows, both `relrowsecurity` = **true** | **STOP** |
| Q3 | **false** | **STOP** (a public key could call the function) |
| Q4 | one JSON value like `{"hits": 0, "limit": 5, "allowed": true, "resets_at": "...", "retry_after": 60}`: `allowed` true, `hits` 0, `limit` 5 | **STOP**. If the message says "not found in the schema cache", run `NOTIFY pgrst, 'reload schema';` once and repeat Q4 |

- [ ] Q1 ______ Q2 ______ Q3 ______ Q4 ______

### B7. Compare with the baseline
Run the B2 first query again.
- [ ] `users`, `progress_rows`, `saved_rows` are **identical** to B2. (`sessions` may differ slightly if people were active; it must not drop to zero.)
Evidence: before/after numbers ______________________

**STOP** if `users`, `progress_rows` or `saved_rows` changed. Do not deploy. Roll back (below) and call an engineer.

### B8. What rollback does and does not do
Rollback = run these four statements (after the app is rolled back, if the new app is already live):
```sql
DROP FUNCTION public.rate_limit_hit(text,int,int,int);
DROP FUNCTION public.purge_expired_security_rows();
DROP TABLE public.rate_limit_counters, public.email_verification_tokens;
ALTER TABLE public.users DROP COLUMN email_verified, DROP COLUMN email_verified_at;
```
**Undoes:** everything the migration added (counters, confirmation tokens, the verified flags). **Does not touch** any existing user, progress, saved word or session. **Cannot restore:** a password that was discarded after a Google "account claim" (only possible once the new version is live), and it does not "un-send" emails. The old app version works with or without these objects.

---

## Stage C: Deployment readiness

### C-1. Confirm the gate (all must be **Verified** in section 9)
- [ ] **C1** link base URL decided/confirmed (A3)
- [ ] **C2** admin id found (A4)
- [ ] **C3** migration applied and Q1-Q4 + baseline correct (B5-B7)
- [ ] **C4** temporary limits prepared (A5)
- [ ] **C5** email capacity confirmed (A6)
- [ ] **C6** CORS reviewed (A7)
- [ ] **C7** restore point + quiet time (B1)
- C8 (support note, section 5) must be ready before **public launch**, not before the merge.

### C-2. Take control of the deploy (recommended safeguard)
Render deploys `main` automatically on every commit. To decide **when** the new version goes live:
- [ ] Render -> your service -> **Settings -> Build & Deploy -> Auto-Deploy** -> set to **Off** (setting names can differ slightly). Write the previous value: ________ (you will restore it in Stage E).
- Note: `render.yaml` in the repository also says `autoDeployTrigger: commit`, but `docs/RENDER.md` explains the live service is **not linked** to that blueprint, so the dashboard value is what counts. If your service **is** linked to a blueprint, check that it does not switch Auto-Deploy back on.

### C-3. One Render environment save (still the OLD code)
Render -> **Environment** -> make **all** these changes, then save once (the service restarts on the old code; that is harmless):

| Action | Variable | Value |
|---|---|---|
| add if missing (C1) | `PUBLIC_API_URL` | `https://<HOST>` (from A3) |
| add (C2) | `ADMIN_USER_IDS` | the id(s) from A4, e.g. `user_xxxxxxxxxxxx` or `user_xxxxxxxxxxxx,user_yyyyyyyyyyyy` |
| add (C4) | temporary `RL_*` values | from A5 (apply the C5 decision for `RL_REGISTER_GLOBAL`) |
| delete if present | `FORWARDED_ALLOW_IPS`, `SUPABASE_DB_URL`, `DATABASE_URL`, `VOCABIST_ENV`, `VOCABIST_DEV_MOCK_PAYMENTS` | none of them is needed by the API |
| review (C6) | `CORS_ORIGINS` | delete if no browser client; otherwise exact origins; never `*` |
| leave unset | `TRUSTED_PROXY_HOPS`, `TRUSTED_PROXY_CIDRS` | |
| do **not** set | `VOCABIST_ENV` = `development`/`test` | it publishes the API documentation |

- [ ] Saved. Evidence: screenshot of the variable **names** (values visible only for non-secret ones) ______________________

### C-4. Confirm the admin is still an admin (STOP check)
After the restart finishes (Render -> **Events/Logs** shows live), run again:
```bash
curl -s -H "Authorization: Bearer $TOKEN" "https://$HOST/api/admin/me"
```
- [ ] `"is_admin":true`.

**STOP and UNDO** if `"is_admin":false`: the id is wrong or has a typo (it must match exactly, including case). Fix `ADMIN_USER_IDS` (or delete the variable to return to the previous behaviour), save, and repeat. **Do not continue until it is true.**
(If the token no longer works, log in again with the snippet in A4.)

### C-5. Know the rollback before you start
- [ ] I know where **Rollback** is: Render -> service -> **Deploys** -> choose the previous successful deploy -> **Rollback** (or redeploy). Previous deploy exists and is listed: ______
- [ ] I know the migration rollback (B8) and that it comes **after** rolling the app back.

### C-6. Baselines for after-deploy comparison (use a **test** learner account of your own)
- [ ] Record the learner's `GET /api/progress` result (words learned / mastered) before the deploy: ______________________ (sign in with the same helper as A4 using the test learner; keep the token private)

---

## Stage D: Deploy and verify

### D1. Choose the merge method
On the PR page: first **Ready for review** (this removes Draft). Then **Merge pull request**. **Pick "Create a merge commit"**, not "Squash". (Squash can paste `[skip render]` into the commit message and Render would skip the deploy.)
- [ ] Merged by: ____ at ____ (time)
- If Auto-Deploy is **Off** (C-2): Render -> **Manual Deploy -> Deploy latest commit**. If it is **On**: the deploy starts by itself. Confirm in Render -> **Deploys** that a deploy for the merge commit **started** (if it says skipped, use Manual Deploy).

### D2. Watch the deploy
Render -> **Logs**. Wait for the service to be **Live**.
Expected in the startup log: `"event": "rate_limit_store", "shared": true` (this one really asks the database).
**Warnings that must NOT appear:** `admin_user_ids_not_set`, `forwarded_allow_ips_wildcard`, `cors_wildcard`, `trusted_proxy_hops_zero`, and `"shared": false`.
- [ ] Live, expected line present, no unwanted warnings.

**STOP and ROLL BACK** (Render -> Deploys -> previous deploy) if the deploy fails to go live within 10 minutes, or the log shows repeated errors/tracebacks.
**If the log shows `"shared": false`:** migration 023 is not applied or Supabase has not refreshed its schema cache: run `NOTIFY pgrst, 'reload schema';` in the SQL editor, then check again. The app keeps working meanwhile with reduced protection.

### D3. The 17 verification checks
Define helpers once (hidden prompts, nothing is printed):
```bash
HOST="<HOST>"
login () { read -rs -p "Password for $1: " P; echo
  curl -s -X POST "https://$HOST/api/auth/login" -H 'Content-Type: application/json' \
   -d "{\"email\":\"$1\",\"password\":\"$P\"}" | python3 -c 'import sys,json; print(json.load(sys.stdin).get("token",""))'; unset P; }
ADMIN_TOKEN=$(login "<ADMIN_EMAIL>")
```
Use **throwaway test accounts** with an address you control (for example `yourname+vtest1@yourdomain`) and delete them afterwards (in the app: Profile -> Delete account).

| # | Check | Do | Expected | Evidence |
|---|---|---|---|---|
| V1 | Database connectivity | Open `https://<HOST>/healthz` and `https://<HOST>/readyz` | `{"status":"ok"}` and `"database": true` | [ ] ____ |
| V2 | Existing sessions | `curl -s -H "Authorization: Bearer $ADMIN_TOKEN" https://<HOST>/api/auth/me` using a token **from before the deploy** if you kept one, otherwise note that sessions are stored in the database and survive restarts | 200 with the same `user_id` as in A4 | [ ] ____ |
| V3 | Existing learning progress | Repeat the C-6 progress request and the B7 counts | numbers **identical** to before | [ ] ____ |
| V4 | **Client IP** (the key check) | **Diagnostic**, section D4 below | `resolved` = your real public address, never `9.9.9.9` | [ ] ____ |
| V5 | Rate limits | Run: `for i in $(seq 1 12); do curl -s -o /dev/null -w "%{http_code} " -X POST https://<HOST>/api/auth/login -H 'Content-Type: application/json' -d '{"email":"rl-test-12345@example.org","password":"wrong-password-1"}'; done; echo` | ten `401`, then `429` (the made-up address has no account; nothing is created) | [ ] ____ |
| V6 | Admin authentication | `curl -s -H "Authorization: Bearer $ADMIN_TOKEN" https://<HOST>/api/admin/me`; then the same with a normal test learner's token; then `curl -s -o /dev/null -w "%{http_code}" https://<HOST>/api/admin/dashboard` with no token | admin: `"is_admin":true`; learner: `false` and their `/api/admin/dashboard` = 403; no token = 401 | [ ] ____ |
| V7 | Email verification | Sign up a test account in the app (or `POST /api/auth/register`) with a real inbox | Email within a minute; link starts with **your** `https://<HOST>/verify-email#token=`; opening it says "Your email is confirmed"; a second click says the link is invalid or expired. In Supabase: `SELECT email_verified FROM public.users WHERE email = '<TEST_EMAIL>';` = true | [ ] ____ |
| V8 | Google sign-in | On a phone: (a) a **new** Google account signs in; (b) a Google account that signed in before keeps its progress; (c) a **throwaway** password account with the same address as a Google account, then use Google | (a),(b) work; (c) signs in but the old password **no longer works** and that account's other sessions are signed out. Never use a real student for (c) | [ ] ____ |
| V9 | Password reset link | In the app use "Forgot password" for a test account | The email link starts with `https://<HOST>/reset-password#token=` (your base, `https`); the page lets you set a new password of **8+ characters** | [ ] ____ |
| V10 | AI quotas | Free test learner token `T`: run four times `curl -s -X POST https://<HOST>/api/visual-capture/extract -H "Authorization: Bearer $T" -H 'Content-Type: application/json' -d '{"image":"data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4nGNgYGD4DwABBAEAHQ4e2QAAAABJRU5ErkJggg=="}'` | first three answer normally (they may report 0 words found); the **fourth** returns `"code":"QUOTA_EXCEEDED"` with `"upgrade":true`. In Supabase: `SELECT count(*) FROM public.rate_limit_counters;` > 0 | [ ] ____ |
| V11 | Pro entitlements | Free test learner: `curl -s -H "Authorization: Bearer $T" https://<HOST>/api/exams/gre` and `.../api/words?exam=gre`. Then grant Pro to the test account as admin: `curl -s -X POST https://<HOST>/api/admin/entitlements/grant -H "Authorization: Bearer $ADMIN_TOKEN" -H 'Content-Type: application/json' -d '{"email":"<TEST_EMAIL>","days":1,"reason":"release test"}'`; repeat; then revoke with `/api/admin/entitlements/revoke` (`{"email":"<TEST_EMAIL>","reason":"release test done"}`) | free: `"locked":true`, `"words":[]`, a total above 0; `/words?exam=gre` = 403 `PRO_REQUIRED`. Pro: full list. After revoking: locked again | [ ] ____ |
| V12 | PDF upload | Make a fake file `echo "<html>x</html>" > fake.pdf`; upload it: `curl -s -o /dev/null -w "%{http_code}" -X POST https://<HOST>/api/extract-pdf -H "Authorization: Bearer $T" -F "file=@fake.pdf;type=application/pdf"`; then a small real PDF; then `head -c 9500000 /dev/zero > big.pdf` | fake = **415**; real = **200**; big = **413** | [ ] ____ |
| V13 | CORS | `curl -s -i -H "Origin: https://evil.example" https://<HOST>/api/auth/providers \| grep -i access-control` | **no output** (no `access-control-allow-origin`). If you set `CORS_ORIGINS`, repeat with that origin and expect it echoed | [ ] ____ |
| V14 | Security headers | `curl -s -i https://<HOST>/healthz` | contains `x-content-type-options: nosniff`, `referrer-policy: no-referrer`, `x-frame-options: DENY`, `content-security-policy: default-src 'none'; frame-ancestors 'none'`, `strict-transport-security` | [ ] ____ |
| V15 | API documentation | `for p in docs redoc openapi.json; do curl -s -o /dev/null -w "$p %{http_code}\n" https://<HOST>/$p; done`; then `curl -s -o /dev/null -w "%{http_code}" -H "Authorization: Bearer $ADMIN_TOKEN" https://<HOST>/api/admin/openapi.json` | `404 404 404`; admin `200`; the same call with a normal learner token = `403` | [ ] ____ |
| V16 | Authentication baseline (optional, engineer) | On a laptop with the repository: `cd backend && python ../docs/security/evidence/route_auth_sweep.py` | 120 of 120 protected operations -> 401 | [ ] ____ |
| V17 | Monitoring, first 48 h | Render -> **Logs**, search for these words | `rate_limit_store_unavailable` not repeating; `email_verification_request` outcomes `sent` (not `send_failed`); no growing 5xx; few `429` on `/api/auth/*` | [ ] ____ |

**STOP conditions (any one):** V1 not OK; V2/V3 differ; V4 wrong; V6 admin false; V8(a)/(b) fail for real users; V9 link has the wrong host or `http`. Action: fix the setting if it is just configuration (table "Quick fixes" below), otherwise **Rollback** (section 7).

### D4. The client-IP diagnostic (V4), step by step
**What it tells you:** how the server sees *your own* request: which address it considers to be the client. It must find your **real** address even when someone adds a fake `X-Forwarded-For`.

1. Find your current public address: open any "what is my IP" website on this network. Write it: ________ (network 1).
2. Run (you already have `ADMIN_TOKEN`):
   ```bash
   curl -s -H "Authorization: Bearer $ADMIN_TOKEN" -H "X-Forwarded-For: 9.9.9.9" https://$HOST/api/admin/diagnostics/client-ip
   ```
3. Read the answer. A **correct** answer looks like this (addresses here are documentation examples):
   ```json
   {"resolved":"203.0.113.25","socket_peer":"10.1.2.3","x_forwarded_for":"9.9.9.9, 203.0.113.25",
    "trusted_proxy_hops":1,"shared_rate_limit_store":true,"store_failures_since_start":0}
   ```
   - `resolved` = **your** address (203.0.113.25 in the example), **not** `9.9.9.9`.
   - `x_forwarded_for` = the fake value first, **your address last**: Render added your address at the end. That is exactly what `trusted_proxy_hops: 1` expects.
   - `socket_peer` = an internal address of Render's, different from `resolved`.
   - `shared_rate_limit_store` = `true` does **not** prove the migration (see section 2): ignore it. `store_failures_since_start` should be `0` (and stay `0`).
4. Repeat from a **second network** (for example your phone on mobile data, or a friend's Wi-Fi) with its own public address. `resolved` must be that second address.

| What you see | Meaning | What to do |
|---|---|---|
| `resolved` = your address on both networks | correct | go on |
| `resolved` = `9.9.9.9` | the server is trusting the fake first value | set `TRUSTED_PROXY_HOPS` = `1`, save, repeat; if it persists: **STOP, rollback, call an engineer** |
| `resolved` is the same for both networks, or it is not yours | another proxy sits in front; your address is **not** last | count from the **right** in `x_forwarded_for`: if your address is 2nd from the right, set `TRUSTED_PROXY_HOPS=2`; if 3rd, `3`. Save, repeat from both networks |
| `x_forwarded_for` is `null` or has only the fake value | Render passed no usable client address | **STOP.** Keep the temporary high limits **on**, do not remove them, ask an engineer (a different header may be needed) |

Only when both networks give the right address: proceed to Stage E.

**Avoiding blocking a whole school:** per-address limits count one school network as one student. That is why the temporary limits are high and why, for schools, `RL_REGISTER_IP` and `RL_GOOGLE_IP` stay raised. If students report "too many attempts": raise those two (`RL_REGISTER_IP=500/3600`, `RL_GOOGLE_IP=1000/900`) and save; no code change is needed.

### Quick fixes (configuration only)

| Symptom | Fix |
|---|---|
| Many `429` for sign-ups/Google sign-ins | raise `RL_REGISTER_IP` / `RL_GOOGLE_IP` / `RL_REGISTER_GLOBAL`; recheck D4 |
| Admin lost access | add/correct `ADMIN_USER_IDS` |
| Emails wrong host or `http` | set `PUBLIC_API_URL` |
| Emails not arriving | Resend quota/domain (C5) |
| A browser client blocked | add its origin to `CORS_ORIGINS` |

---

## Stage E: After deployment

- [ ] **Restore limits:** Render -> Environment -> delete the temporary `RL_*` values (or set the school values from A5), keep `TRUSTED_PROXY_HOPS` as proven in D4, save. Repeat V4 and V5. Evidence: ____
- [ ] **Restore Auto-Deploy** to its previous setting (C-2): ____
- [ ] **Delete the throwaway test accounts** created in D3 (app: Profile -> Delete account). Evidence: ____
- [ ] **Watch for 48 hours** (V17): email delivery (Resend dashboard shows sends and failures), login errors, `429` counts.
- [ ] **Confirm students can sign in:** ask one or two real users (or a colleague on a normal account) to sign in; their progress is unchanged (V3).
- [ ] **Public launch gate:** support note ready (section 5), Resend capacity suitable (A6), limits suitable for schools (D4).
- [ ] **Open follow-ups** (not release blockers): **SEC-14** "sign out everywhere" and device list; **SEC-15** secure reset link (needs a domain for app links); SEC-17 decision on public imports; a small diagnostic fix (section 2, item 1).
- [ ] **Keep the database-credential incident OPEN** until Part 2 (below) is verified.

---

## 5. C8: support note (copy and adapt)

> **Vocabist support note: sign-in changes**
> 1. **Passwords:** new passwords must now have **at least 8 characters**. Passwords people already have still work, even if they are shorter.
> 2. **Older app versions:** if someone on an older version of the app tries to create or change a password with fewer than 8 characters, the app only says **"Request failed (422)"**. Tell them: "use a password with at least 8 characters, and update the app."
> 3. **Confirmation email:** after signing up, people get an email asking them to confirm their address. They can keep learning without confirming. People who signed up before this change are not locked out.
> 4. **Google sign-in:** if someone first signed up with an email and password, never confirmed the email, and then taps **Continue with Google** with the same address, their **progress is kept**, but the **password stops working** and they are signed out on other devices. Tell them: "Use Continue with Google from now on, or use *Forgot password* to set a new password."
> 5. **Cannot sign in?** Try in this order: (a) check the email address spelling; (b) tap *Forgot password* and use the link in the email (it works once and expires in 30 minutes); (c) if they used Google before, tap *Continue with Google*; (d) if they see "Too many attempts", wait 15 minutes (or longer if the message says so) and try again; (e) if it still fails, send the time, the email address and a screenshot (never the password) to the engineering contact.
> 6. **Free allowances:** free accounts have daily limits (for example 3 page scans a day). GRE/GMAT word lists are part of Pro.
- [ ] Note ready and shared with support. Evidence: ____

---

# Part 2: Independent security incident actions

These are **not** part of the release. Do them soon; none of them blocks the merge.

## P1. Database password rotation (closes SEC-01)

**What was exposed:** the password of the Supabase **database user `postgres`** (a connection URL and a plain password line) in the file `backend/migrations/README.md`, in Git commit **`a4aa354`** (1 October 2026). The repository has been public. The current files only contain placeholders; the old commits still contain the real value. **Deleting history is not enough; the password must be changed.**

**What it is not:** it is **not** the Supabase API key (`SUPABASE_SERVICE_ROLE_KEY`). The running API connects with `SUPABASE_URL` plus that key, **not** with this password. So **changing the password does not affect the app**, and there is **no Render secret for the app that holds it**.

**Who else may use the old password (find and update all):** your password manager; local `backend/.env` files; SQL tools (pgAdmin, DBeaver, TablePlus); the Supabase command-line tool (`supabase link`); the maintenance script `backend/migrations/enable_rls.py` (reads `SUPABASE_DB_URL`); an old Emergent or Cloud Run environment; a Render variable named `SUPABASE_DB_URL` or `DATABASE_URL` **if** it exists.

- [ ] **1. Prepare.** In your password manager create a new long random password (do not type it anywhere else). Confirm a restore point (B1).
- [ ] **2. Rotate.** Supabase -> **Project Settings -> Database -> Reset database password** -> paste the new password -> confirm. Wait about a minute.
- [ ] **3. Update stores.** Replace the old value everywhere found above. For Render: if `SUPABASE_DB_URL` or `DATABASE_URL` exists, **delete it** (the API does not read it); only if you still want it for maintenance, edit it and type the new password from the password manager.
- [ ] **4. App still connects.** `https://<HOST>/readyz` shows `"database": true`; sign in with a test account; open the Home screen. (Expected: unaffected.)
- [ ] **5. Old password is rejected.** In Terminal (needs the `psql` tool; or use any SQL client and try the **old** password):
  ```bash
  read -rs -p "OLD password: " PGPASSWORD; echo; export PGPASSWORD
  psql "host=db.<PROJECT_REF>.supabase.co port=5432 user=postgres dbname=postgres sslmode=require" -c 'select 1'
  unset PGPASSWORD
  ```
  `<PROJECT_REF>` is in Supabase -> Project Settings -> General. Expected: **`password authentication failed`**.
- [ ] **6. New password is accepted** (repeat with the new one): result `1`.
- [ ] **7. Look at the logs** (Supabase -> Logs -> Postgres) for logins as `postgres` from addresses you do not recognise. Old logs may be gone; "nothing seen" is not proof.
- [ ] **8. Sessions.** In SQL Editor run `SELECT count(*) FILTER (WHERE session_token LIKE 'h1:%') AS hashed, count(*) FILTER (WHERE session_token NOT LIKE 'h1:%') AS raw FROM public.user_sessions;`. If `raw` is **0**, session tokens are stored hashed: clearing sessions is optional. If `raw` > 0, run `DELETE FROM public.user_sessions;` (everyone signs in again once).
- [ ] **9. API key decision (separate).** The API key was **not** found in Git. Decide with an engineer whether to rotate it as a precaution (`PRE_DEPLOYMENT_REVIEW.md` section 4D). Do it in a quiet period, after step 6, and update Render's `SUPABASE_SERVICE_ROLE_KEY` immediately (the API errors until you do).
Evidence: the `password authentication failed` output (contains no secret) + `/readyz` line ______________________
**STOP** if step 4 fails: the cause is not the password (the API does not use it). Check `SUPABASE_URL`/key in Render and ask an engineer. Do not revert the password.
**The incident is closed only when steps 5 and 6 are evidenced.**

## P2. Leaked test accounts (SEC-13)

**What was exposed:** a weak password for a **student test account** and one for an **administrator QA account**, in old versions of `test_result.md` and `backend/tests/manual_admin_check.py`, and in the test scripts. The files are cleaned, but the old versions remain in history. The addresses written in those old files were `test@vocabist.com` (student) and `qa_admin@vocabist.com` (admin QA). They are test addresses; **check before deleting.** Also check `ADMIN_EMAILS` does not contain either.

- [ ] **1. Look them up (read-only, SQL Editor):**
  ```sql
  SELECT u.user_id, u.email, u.created_at,
         (SELECT count(*) FROM public.user_word_progress p WHERE p.user_id = u.user_id) AS progress_rows
  FROM public.users u
  WHERE u.email IN ('test@vocabist.com','qa_admin@vocabist.com');
  ```
  Expected: 0, 1 or 2 rows.
- [ ] **2. Decide for each row.** It is a test account if the address is exactly one of the two above **and** it was created during development (September to October 2026 per the history) **and** it has little or no progress. **STOP and do not delete** if it has a lot of progress, a real-looking name, a recent `created_at` or looks like a real student.
- [ ] **3. Delete or neutralise.** Preferred: sign in as that test account and use **Profile -> Delete account**. Alternative (SQL Editor; replace the id with the one you saw; this removes only that one account and its data):
  ```sql
  DELETE FROM public.users WHERE user_id = '<TEST_USER_ID>';
  ```
  Or keep the account but change its password (Forgot password).
- [ ] **4. Verify:** repeat step 1: no rows (or the account is gone). Trying the old password fails.
Evidence: query result before/after ______________________
**Never** run a delete with a broad condition (for example by domain). One id at a time.

## P3. GitHub security features
**Where:** GitHub -> repository `vocabl/Vocabist` -> **Settings** -> **Code security** (older layouts call it "Code security and analysis"). Requires repository admin. These features are free for public repositories.
- [ ] Turn on **Secret scanning**.
- [ ] Turn on **Push protection** (blocks commits that contain secrets).
- [ ] Turn on **Dependabot alerts** (and optionally **Dependabot security updates**).
- [ ] Check: Security tab -> **Secret scanning** shows alerts or "no alerts". If it lists the old database password as an alert, it is expected; mark it *revoked* only **after** P1 is verified.
Evidence: screenshot of the three toggles ON ______________________
(The repository's own scanner, the "Secret scan" workflow in the Actions tab, also runs weekly; it is separate.)

---

## 7. Rollback quick reference

| Situation | Action |
|---|---|
| New version misbehaves | Render -> service -> **Deploys** -> previous successful deploy -> **Rollback**. Sessions and learning data stay valid. |
| Migration problem | Roll the app back **first**, then run the four statements in B8 |
| Wrong environment edit | Render keeps an environment history: restore the previous values, or re-enter them |
| Accounts "claimed" by Google sign-in before the rollback | stay claimed; the passwords discarded cannot be restored; those people use Google or *Forgot password* |
| Password rotation | not rolled back (and should not be) |

---

## 8. Decision matrix

| Decision | Required conditions (all of them, each with evidence in section 9) |
|---|---|
| **Merge PR #2** | **C1-C7 verified with evidence**: link base URL `https://` confirmed; admin id found **and** `/api/admin/me` still `is_admin:true` after saving it (C-4); migration applied with Q1-Q4 correct and baseline counts unchanged; temporary limits ready; email capacity confirmed; CORS reviewed; restore point + quiet time; rollback known (C-5) |
| **Deploy** (go live) | Merge done (merge commit method), migration and prerequisites verified, rollback ready, **V1, V2, V3, V4, V6, V9 pass** immediately; a STOP in D2/D3 means rollback |
| **Public launch** | All of V1-V15 pass; V17 clean for 48 h; **C8** support note ready; email capacity suitable for expected sign-ups (A6); school/NAT limits settled (D4); temporary limits removed or replaced by the school values (Stage E) |
| **Close the database credential incident** | P1 steps 5 and 6 evidenced (old password **rejected**, new one accepted, app still connects); P2 test accounts removed or neutralised; P3 secret scanning and push protection on |

Stricter conditions from the review documents are preserved: nothing above is relaxed.

---

## 9. Evidence table (fill in; leave "Verified" blank until you have evidence)

| Check | What it proves | Evidence (file/screenshot/command output) | Verified (date, who) |
|---|---|---|---|
| C1 | Link base URL is `https://<HOST>` | | |
| C2 | Admin id pinned; `is_admin:true` after the save | | |
| C3 | Migration applied; Q1-Q4 correct; counts unchanged | | |
| C4 | Temporary limits ready; later V4 correct on two networks | | |
| C5 | Email capacity and sender domain | | |
| C6 | CORS reviewed | | |
| C7 | Restore point + quiet time + rollback known | | |
| C8 | Support note ready (needed for public launch) | | |
| D2 | Deploy live; expected log line; no unwanted warnings | | |
| V1-V17 | Post-deploy verification | | |
| P1 | Database password rotated; old rejected | | |
| P2 | Test accounts handled | | |
| P3 | GitHub scanning on | | |

**Current status of this repository's evidence: none of the production items above has evidence yet. Decision today: merge NO-GO, deploy NO-GO, public launch NO-GO, incident NOT closed.** Code readiness: GO.

---

## Appendix: environment variable reference (cross-checked against the code)

Every variable below is read by the backend (file in brackets). "Restart" = takes effect after Render restarts the service (every save restarts it).

| Variable | Secret? | Format | Default | Read in | Notes |
|---|---|---|---|---|---|
| `PUBLIC_API_URL` | no | `https://<HOST>` | none | `password_reset.py`, `server.py` | no trailing slash, no `/api` |
| `PASSWORD_RESET_URL_BASE` | no | same | falls back to `PUBLIC_API_URL` | `password_reset.py` | wins if both set |
| `ADMIN_EMAILS` | no (private) | `a@x.org,b@x.org` | none | `admin_routes.py`, `server.py` | lower-cased comparison |
| `ADMIN_USER_IDS` | no | `user_xxxxxxxxxxxx[,user_yyyyyyyyyyyy]` | none | `admin_routes.py`, `server.py` | exact, case-sensitive |
| `TRUSTED_PROXY_HOPS` | no | integer 0-5 | `1` | `rate_limit.py` | change only after D4 |
| `TRUSTED_PROXY_CIDRS` | no | `10.0.0.0/8,...` | none | `rate_limit.py` | leave unset |
| `RL_<NAME>` / `RL_<NAME>_FREE` / `_PRO` | no | `limit` or `limit/seconds` | built-in table in `rate_limit.py` | `rate_limit.py` | invalid values are ignored |
| `CORS_ORIGINS` | no | `https://a.example,https://b.example` | none (no CORS) | `server.py` | never `*` |
| `VOCABIST_ENV` | no | unset (production) | production | `server.py`, `entitlements.py` | `development`/`test` publishes API docs |
| `EMAIL_PROVIDER` | no | `resend` | none (no email) | `email_delivery.py` | |
| `EMAIL_FROM` | no | `Name <no-reply@domain>` | none | `email_delivery.py` | domain verified in Resend |
| `RESEND_API_KEY` | **yes** | key | none | `email_delivery.py` | check exists only |
| `EMAIL_VERIFICATION_TTL_HOURS` | no | 1-168 | 48 | `email_verification.py` | |
| `PASSWORD_RESET_TTL_MINUTES` | no | 5-120 | 30 | `password_reset.py` | |
| `BCRYPT_CONCURRENCY` | no | 1-8 | 2 | `passwords.py` | leave default |
| `PDF_EXTRACT_TIMEOUT_S` | no | seconds | 20 | `server.py` | leave default |
| `DB_BACKEND` | no | `supabase` | falls back to the old MongoDB backend if unset | `db/__init__.py` | must be `supabase` |
| `SUPABASE_URL` | no | `https://<ref>.supabase.co` | none | `db/supabase_repo.py` | |
| `SUPABASE_SERVICE_ROLE_KEY` | **yes** | key | none | `db/supabase_repo.py` | never display |
| `FORWARDED_ALLOW_IPS` | no | n/a | n/a | `server.py` (warning only) | delete if present |
| `SUPABASE_DB_URL`, `DATABASE_URL` | **yes** | URL with password | n/a | **not read by the API** (only a maintenance script) | delete from Render if present |
| `VOCABIST_DEV_MOCK_PAYMENTS` | no | `1` | off | `entitlements.py` | must be unset |
