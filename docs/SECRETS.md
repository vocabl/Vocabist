# Secrets and configuration

Rule: **no credential is ever written into a file in this repository.** Real values
live in the Render Dashboard (production), in your shell, or in git-ignored local
`.env` files. Example files contain placeholders only.

## Where each value lives

| Variable | Secret? | Production location | Used by |
|---|---|---|---|
| `SUPABASE_URL` | No (project URL) | Render -> Environment | API |
| `SUPABASE_SERVICE_ROLE_KEY` | **Yes** | Render -> Environment | API (full database access over HTTPS) |
| `NVIDIA_API_KEY` | **Yes** | Render -> Environment | API (AI features) |
| `RESEND_API_KEY` | **Yes** | Render -> Environment | API (password reset email) |
| `EMAIL_FROM`, `EMAIL_PROVIDER`, `PASSWORD_RESET_*` | No | Render -> Environment | API |
| `ADMIN_EMAILS`, `GOOGLE_OAUTH_CLIENT_IDS`, `CORS_ORIGINS`, `PUBLIC_API_URL` | No | Render -> Environment | API |
| `SUPABASE_DB_URL` (contains the `postgres` password) | **Yes** | Your shell only, while running a maintenance task | `backend/migrations/enable_rls.py` (not the API) |
| `EXPO_PUBLIC_*` | No: compiled into the app and readable by anyone | `eas.json` / CI | Mobile app |

The mobile app never holds a secret. Anything named `EXPO_PUBLIC_*` is public.

## Local development

```bash
cp backend/.env.example backend/.env      # git-ignored; fill in your own values
cp frontend/.env.example frontend/.env    # optional; public values only
```

For one-off database work, export the URL in the shell and unset it afterwards:

```bash
read -rs SUPABASE_DB_URL; export SUPABASE_DB_URL   # paste, Enter (not saved in history)
python backend/migrations/enable_rls.py
unset SUPABASE_DB_URL
```

In documentation use placeholders such as
`postgresql://<DB_USER>:<DB_PASSWORD>@<DB_HOST>:<DB_PORT>/<DB_NAME>`.

## Protections in this repository

| Control | What it does |
|---|---|
| `.github/workflows/secret-scan.yml` | On every push and pull request: gitleaks over the current tree and the full history of all branches, plus `scripts/secret_check.py` over tracked files. Logs show rule, file, line and commit, never the value |
| `.gitleaks.toml` | Gitleaks defaults plus rules for Postgres and Mongo URLs with passwords, NVIDIA, Resend and Supabase secret keys |
| `.gitleaksignore` | Fingerprints (commit:path:rule:line) of known, already-handled historical findings. Never add a current-tree finding here; fix it instead |
| `scripts/git-hooks/pre-commit` | Blocks commits that add obvious credentials. Enable once per clone: `git config core.hooksPath scripts/git-hooks` |
| `.gitignore` | Ignores `.env`, `.env.*` (except `.env.example`), keys, keystores and scanner reports |

False positive in a reviewed line: end it with `# secret-check: allow`.

## If a secret is committed

1. **Rotate it first**, at the provider. Deleting the file or rewriting history does
   not make a leaked value safe.
2. Update the new value where it is used (Render Environment page).
3. Remove it from the current source and push.
4. Plan history cleanup separately (see `docs/SECURITY_INCIDENT_2026-12_DB_PASSWORD.md`).
