# Security incident: Supabase database password committed to a public repository

Status: **contained in current source; rotation and history cleanup pending (owner action).** Step-by-step runbook with verification and rollback: `docs/security/PRODUCTION_SECURITY_RUNBOOK.md` (A1).
Found: 2026-12-06. Severity: **Critical**.

No secret value appears in this document.

## What was exposed

| Item | Detail |
|---|---|
| Credential | Password of the `postgres` database role of the Supabase project, plus the direct host and port (`db.<project-ref>.supabase.co:5432`) |
| Not the same as | The Supabase service-role API key (`SUPABASE_SERVICE_ROLE_KEY`). That is a different credential and was **not** found in the repository or its history |
| File | `backend/migrations/README.md`: a full connection URL (Option B psql example), the plain password in a `password = "..."` line, and a URL template in the "SUPABASE_DB_URL Note" section |
| Introduced | Commit `a4aa354` (2026-10-01, author `emergent-agent-e1`). It is the only commit that added it, and no commit removed it |
| Present at the tip of | `main`, `fix/android-startup-render-api`, `backup/main-5779f85`, `experiment/cloudflare-python-poc` (all contain `a4aa354`). Not in `conflict_011026_1230` |
| Repository visibility | **Public** since 2026-09-29. Anyone could read it for about 2 months. Forks: 0 |
| GitHub secret scanning | Disabled on this repository (including push protection), so GitHub raised no alert |

The README's own "Connectivity Summary" recorded a pooler authentication error at
the time, so the password may already have been wrong. That cannot be confirmed
from the repository. **Treat it as valid and compromised.**

### Related finding (lower severity)

`memory/test_credentials.md` (added in `844364c`, modified in `4ddb2af`, `2ab3cff`
and `37c0bf2`, deleted in `6558e11`) held the email and password of app test
accounts (student role). It held no API keys. Its "Environment Variables Status"
lines are status text, not values. The admin entry holds only an email and states
that the password was never recorded. The file is gone from current source but
still in history.

## Impact if the password was used

The `postgres` role has full access to the database:

- Users' emails and names, bcrypt password hashes, and learning data.
- `user_sessions.session_token` values. These are stored in plain text, so anyone who
  read them could use them as login tokens until they expire (7 days).
- Possibly the project's JWT secret (on older Supabase projects it is readable as the
  `app.settings.jwt_secret` database setting). With it, someone could create a
  service-role token.

## What depends on this password

| Consumer | Uses the DB password? |
|---|---|
| Production API on Render (`vocabist-api-staging`) | **No.** It uses `SUPABASE_URL` + `SUPABASE_SERVICE_ROLE_KEY` over HTTPS (`backend/db/supabase_repo.py`) |
| `render.yaml`, Dockerfile, GitHub workflows | No (checked) |
| `backend/migrations/enable_rls.py` | Yes, via the `SUPABASE_DB_URL` environment variable. A one-off maintenance script |
| psql / SQL clients on your machines, an old Emergent environment, Supabase CLI links | Possibly. Check your own machines and tools |

**Rotating the password does not affect the running app.**

## Fixes made in the repository

- `backend/migrations/README.md`: credentials, host and project ref removed;
  placeholder documentation and environment variables only.
- Secret scanning: `.github/workflows/secret-scan.yml` (gitleaks over the current tree
  and full history, plus `scripts/secret_check.py`), `.gitleaks.toml`, and a
  pre-commit hook (`scripts/git-hooks/pre-commit`).
- `.gitignore` hardening, `backend/.env.example`, `frontend/.env.example`, `docs/SECRETS.md`.

These stop new leaks. **They do not remove the password from history.** Only
rotation makes the leaked value useless.

## Owner actions, in order

### 1. Rotate the database password (do this first)

1. Supabase Dashboard -> project used by Vocabist -> **Project Settings -> Database**.
2. Under **Database password**, choose **Reset database password**. Generate a strong
   password and store it in your password manager. Do not paste it into chat, issues
   or files in this repository.
3. Wait for the reset to finish (about a minute). The connection pooler picks up the
   new password automatically.
4. Check the app still works (it does not use this password):
   `curl https://vocabist-api-staging.onrender.com/readyz` should report `"database": true`.
5. Check the old password no longer works. Run this from your own machine; the
   password is not written to shell history:

   ```bash
   read -rs PGPASSWORD; export PGPASSWORD     # type the OLD password, Enter
   psql "host=db.<project-ref>.supabase.co port=5432 user=postgres dbname=postgres sslmode=require" -c 'select 1'
   unset PGPASSWORD
   ```

   Expected result: `password authentication failed`.
6. Update every place you saved the old URL or password: local `backend/.env` files,
   SQL clients (pgAdmin, DBeaver, TablePlus), the Supabase CLI (`supabase link`), and
   any old Emergent or Cloud Run environment.

### 2. Render

The Render service does not need the database password. On **Render Dashboard ->
vocabist-api-staging -> Environment**:

- If `SUPABASE_DB_URL` or `DATABASE_URL` exists, **delete it**, because the API does not
  read it. Or, if you want it for maintenance, update it with the new password. Saving
  environment changes redeploys the service.
- Do **not** change `SUPABASE_URL` or `SUPABASE_SERVICE_ROLE_KEY` for this step.

### 3. Look for misuse (as far as logs allow)

Supabase Dashboard -> **Logs -> Postgres**. Filter for connections as `postgres` from
addresses that are not Supabase internal services, your own IP, or the Supabase SQL
Editor. Retention is limited (about 1 day on Free, 7 days on Pro), so this cannot
cover the whole 2-month window. No evidence is not proof of no access.

### 4. Decide on follow-up rotations (recommended)

| Credential | Exposed? | Recommendation |
|---|---|---|
| `postgres` DB password | **Yes** | Rotate now (step 1) |
| Session tokens (`user_sessions`) | Readable to anyone who used the password | Recommended: run `DELETE FROM public.user_sessions;` in the SQL Editor after step 1. Every user is signed out once; no account or learning data changes |
| JWT secret / service-role key | Not in the repo. Possibly readable from inside the database (see Impact) | Recommended as a precaution, because misuse cannot be ruled out. Rotate in **Project Settings -> API** (or move to the new `sb_secret_...` API keys). Then set the new value as `SUPABASE_SERVICE_ROLE_KEY` on Render immediately: the API fails until it is updated |
| App test accounts in `memory/test_credentials.md` | Yes (history) | Change those accounts' passwords in the app, or delete the test accounts |
| NVIDIA, Resend, Google OAuth keys | No evidence in source or history | No rotation needed |

### 5. Turn on GitHub protection (one click each)

Repository -> **Settings -> Code security**: enable **Secret scanning** and **Push
protection** (free for public repositories).

### 6. Remove the password from Git history (separate step, after rotation)

Rotation is the security control. Rewriting history only removes the dead value from
view. It needs a force-push, which I did not do and will not do without your
explicit authorisation.

Affected refs: `main`, `fix/android-startup-render-api`, `backup/main-5779f85`,
`experiment/cloudflare-python-poc`. Anyone with a clone or fork still has the old
history. GitHub may also keep cached views of old commits until they are garbage
collected. Ask GitHub Support to purge cached views if needed.

```bash
# 0. Coordinate: tell collaborators to push their work and stop pushing until step 6.
# 1. Backup (keep it offline, then delete it after the rewrite is verified)
git clone --mirror https://github.com/vocabl/Vocabist.git vocabist-backup.git

# 2. Work on a fresh mirror clone
git clone --mirror https://github.com/vocabl/Vocabist.git vocabist-clean.git
cd vocabist-clean.git

# 3. Replacement rules in a file OUTSIDE any repository. Type the old password into
#    the file with an editor; do not echo it on the command line. One line per form:
#      <old password>==>REDACTED
#      <old password, URL-encoded>==>REDACTED
#      regex:postgres(ql)?://postgres:[^@\s]+@==>postgresql://<DB_USER>:<DB_PASSWORD>@
pip install git-filter-repo
# One run: replace the password everywhere AND drop the old test-credentials file
# from every commit (a second filter-repo run on the same clone would need --force).
git filter-repo --replace-text ../replacements.txt --invert-paths --path memory/test_credentials.md

# 4. Verify before pushing. Both counts must be 0:
awk -F'==>' '!/^regex:/{print $1}' ../replacements.txt > ../needles.txt
git log --all -p | grep -c -F -f ../needles.txt
git log --all --format=%h -- memory/test_credentials.md | wc -l
rm -f ../needles.txt

# 5. Push the rewritten refs (force, all branches and tags) — only with explicit approval
git push --force --mirror origin

# 6. Everyone re-clones (or: git fetch && git reset --hard origin/<branch> on each branch).
#    Old clones must not be pushed again, or the old commits come back.
# 7. Delete replacements.txt and the backup when done.
```

After a rewrite, all commit hashes change, including those in this document and in
`.gitleaksignore`. Update `.gitleaksignore`: the known entries are no longer needed
once the value is gone.

## GO / NO-GO

- **Merging the code in this branch:** GO. It removes the credential from current
  source and adds scanning. It does not change runtime behaviour.
- **Considering the incident closed:** NO-GO until step 1 (rotation) is done and the
  old password is confirmed rejected (step 1.5). Steps 4 to 6 are recommended.
