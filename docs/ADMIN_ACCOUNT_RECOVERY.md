# Administrator account recovery (owner procedure)

For the original administrator address `imsunil0202@gmail.com`, which now gets "Invalid email
or password" at sign-in. **Status: not yet restored in production.** Kiro has no production
database access, no Render access and no access to that mailbox, so it could not look at the
account or change it. This page is the exact procedure for the owner.

## What the code shows (diagnosis without production data)

- There is no separate admin login. Administrators sign in like every learner
  (`POST /api/auth/login`), and the server then allows the admin screens only when the
  account's email is in `ADMIN_EMAILS` **and**, if `ADMIN_USER_IDS` is set, its user id is in
  that list (`backend/admin_routes.py` `is_admin_user`). There is no role column, and no API
  route can change it.
- Sign-in returns the same 401 message for an unknown email, a wrong password, a Google-only
  account (no password) and a stored hash the server cannot read. The message does not show
  which one happened, so that nobody can test which addresses have accounts.
- No migration, seed, cleanup script or Phase 1-9 change sets, removes or rewrites any user's
  password. Phase 9 only moved the bcrypt check to a worker thread (same function, same
  arguments). bcrypt hashes from the earlier passlib code (`$2b$12$…`) verify unchanged.
- The repository never contained this account's password (`37c0bf2`: "password is NOT known
  to the agent").
- Phase 9 fix: sign-in now also finds an account whose stored email differs only in letter case
  (rows migrated from MongoDB were not lower-cased). Before, such an account could not sign in.

Most likely causes, in order: the password typed is not the stored one; the account was created
with Google (no password); the stored email differs in case (fixed now); the account was
deleted or lives in another database (staging). Ten failures in 15 minutes give a different
message ("Too many sign-in attempts").

## Step 1: diagnose (read-only)

On the owner's computer, in `backend/`, with the production values of `DB_BACKEND=supabase`,
`SUPABASE_URL` and `SUPABASE_SERVICE_ROLE_KEY` exported in the shell (from the Render
dashboard; never commit or paste them anywhere), and optionally `ADMIN_EMAILS` and
`ADMIN_USER_IDS`:

```
python tools/admin_account.py diagnose imsunil0202@gmail.com
```

It prints facts only: how many accounts match ignoring case, each account's user id, whether it
has a password, whether the stored hash is a format the server accepts, whether it is
Google-only, whether the email and user id are on the admin lists, how many sessions are active,
and what that means. It never prints a password, hash or token.

Record the **user id**. It identifies the existing account; do not create a new one.

## Step 2: reset the password (owner-controlled channel)

Preferred: the normal reset email. It works only if email delivery is configured on Render
(`EMAIL_PROVIDER=resend`, `RESEND_API_KEY`, `EMAIL_FROM`). Open the app, "Forgot password",
enter the address, and use the link in the mailbox.

If email is not configured, the operator tool issues the same single-use link to the owner's
own terminal:

```
python tools/admin_account.py reset-link imsunil0202@gmail.com --confirm imsunil0202@gmail.com \
    --base-url https://<the API address>
```

- The link works once, for 30 minutes by default; only its SHA-256 is stored; earlier links stop
  working.
- Using it sets a new password and signs out every session of the account (including any
  unknown one).
- An `account_recovery_link_issued` event is recorded for the account, with no link or
  credential in it.
- Open the link on the owner's own device. Do not paste it into chat, email or tickets.

For a Google-only account the link adds a password; signing in with Google keeps working.

## Step 3: restore administrator access (Render dashboard)

1. Set `ADMIN_EMAILS` to include `imsunil0202@gmail.com` (comma-separated list).
2. Set `ADMIN_USER_IDS` to the user id from step 1. With both set, an account registered later
   with the same address (sign-up does not verify email ownership) is **not** an administrator.
3. Save; Render restarts the service with the new values. This is a production setting change
   and is done by the owner, not by Kiro.

## Step 4: check

1. Sign in with the address and the new password. Expect Home.
2. Profile shows the "Admin" entry; the admin screens open.
3. Sign in with an ordinary account: no Admin entry; `/api/admin/*` answers 403.
4. Run `diagnose` again: `email_in_ADMIN_EMAILS: True`, `user_id_in_ADMIN_USER_IDS=True`.

Tests for this procedure (in-process, no production data): `backend/tests/test_admin_recovery.py`.
