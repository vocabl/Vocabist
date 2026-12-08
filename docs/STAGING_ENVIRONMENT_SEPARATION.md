# Staging environment separation

**Status: there is no separate staging environment. Nothing was created or changed by this
work.** Creating a project or service, and changing any Render setting, needs your
authorization. These steps are runbook stages 8–10 (`docs/DATABASE_MIGRATION_RUNBOOK.md`).

## Current state

```
Android release build ──► https://vocabist-api-staging.onrender.com ──► Supabase project labelled "PRODUCTION"
   (frontend/src/startup/startup.ts            (Render service                (real learners' accounts,
    PRODUCTION_API_URL, always used             vocabist-api-staging,          sessions, progress)
    by release builds)                          deploys f392cb9)
```

- **The service named "staging" is the production API.** Release builds of the app have no
  other address. `startup.ts` calls it "the one authoritative production API address".
- **There is nowhere to test a migration or a release before learners see it.** Every
  deploy and every SQL statement goes straight to production.
- **The name misleads.** Someone told to "try it on staging" would change production. This
  report treats `vocabist-api-staging` and its project as **production** from now on.

**Do not rename the existing service or project now.**

- The app's release builds hard-code the URL, so it must keep working.
- A rename is cosmetic, and getting it wrong breaks sign-in for every installed copy.
- Once separation is in place, record the true roles in `docs/RENDER.md` and the Supabase
  project description.

## Target state

| | Production (existing) | Staging (new) |
|---|---|---|
| Render service | `vocabist-api-staging` (unchanged) | new, e.g. `vocabist-api-test`, region `singapore` |
| URL | `https://vocabist-api-staging.onrender.com` | `https://vocabist-api-test.onrender.com` (assigned by Render) |
| Supabase project | existing, "PRODUCTION" | new, e.g. `vocabist-staging`, region closest to Singapore |
| Data | real learners | **synthetic accounts only**, plus a copy of the content tables |
| Deploys | manual, after staging passed | manual, or automatic from `main` |
| Migrations | after the same file passed on staging | first |
| App builds | release builds (unchanged) | debug or internal builds with `EXPO_PUBLIC_BACKEND_URL` set to the staging URL |

## Rules for staging data

- **Never copy learner data from production.** That covers `users`, `user_sessions`,
  `profiles`, `subscriptions`, `user_word_progress`, `saved_words`, `study_sessions`,
  `analytics_events`, `ai_coach_usage`, `learning_sessions`, `learning_paths`,
  `password_reset_tokens`, `entitlement_*` and `billing_events`. These hold email addresses,
  password hashes, session tokens and learning histories.
- Content may be copied, read-only, from production: `topics`, `exams`, `articles`, `words`,
  `word_comparisons`, `scenarios`, `ai_coach_content`, `tts_cache`, and `word_embeddings` if
  present. None of these contain personal data.
  - `content_audit_log` and `content_prereviews` hold admin identifiers. Leave them out.
- Create test learners through the API itself (`POST /api/auth/register` on staging), with
  addresses on a domain you control. `backend/tests/e2e/api_e2e.py` does this against the base URL in
  `E2E_API`.

## Creating staging (stages 8–9, need authorization)

1. **Supabase.**
   1. Create a project named `vocabist-staging` in a Singapore-near region.
   2. Record its ref.
   3. Store the database password in your password manager only.
2. **Schema.** Apply `001`–`024` in order, each with `psql -1`, then audit:
   ```bash
   for n in $(seq 1 24); do psql "$STAGING_DB_URL" -1 -X -v ON_ERROR_STOP=1 -f backend/migrations/$(printf '%03d' $n)_*.sql || break; done
   PGOPTIONS='-c default_transaction_read_only=on' psql "$STAGING_DB_URL" -X -f backend/migrations/staging_audit.sql > ~/staging-audit.txt
   python backend/tools/classify_migrations.py ~/staging-audit.txt      # expect 001-019 A, 020 E (no sessions), 021-024 A
   ```
   CI does exactly this on every backend change ("partially migrated database" step).
3. **Content.** Copy the content tables:
   1. Dump data only, for the content tables, from production. This is read-only for
      production:
      `pg_dump -a -t public.topics -t public.exams -t public.words -t public.articles …`
   2. Restore into staging with `pg_restore --data-only`.
   3. Alternatively, leave staging empty and set `SEED_WORD_BANK=1` so the API seeds its
      bundled word bank at start-up.
4. **Render.**
   1. Create a new Web Service from this repository: Docker, `rootDir: backend`, branch
      `main`, region `singapore`, health check `/healthz`.
   2. Do **not** do this through the Blueprint. `render.yaml` describes only the existing
      service (see its header and `docs/RENDER.md`).
   3. Set the environment variables listed below with **staging** values.
5. **Verify.**
   - `/healthz` and `/readyz` return 200.
   - `E2E_API=<staging URL> python backend/tests/e2e/api_e2e.py` passes.
   - The audit after the e2e run shows 020 as A: the API wrote only hashed sessions.
6. **App.**
   1. Build a debug or internal APK with `EXPO_PUBLIC_BACKEND_URL=https://vocabist-api-test.onrender.com`.
   2. Run the phone checks against it.
   3. Release builds keep `PRODUCTION_API_URL`.

**Rollback:** delete the new Render service and the new Supabase project. Production is not
involved at any point. Step 3 only reads from it.

## Environment variable inventory

This inventory comes from the code: every `os.environ` / `os.getenv` read in `backend/` and
every `EXPO_PUBLIC_*` read in `frontend/`. Values are never listed. "Render" means the key is
declared in `render.yaml`.

### Backend: needed in production and staging

| Variable | Read by | Required | Secret | Staging value |
|---|---|---|---|---|
| `DB_BACKEND` | `db/__init__.py`, `maintenance.py` | yes (`supabase`) | no | `supabase` |
| `SUPABASE_URL` | `db/supabase_repo.py` | yes | no (identifies the project) | **staging project URL** |
| `SUPABASE_SERVICE_ROLE_KEY` | `db/supabase_repo.py` | yes | **yes** | **staging project key** |
| `NVIDIA_API_KEY` | `ai/` | optional (AI features degrade honestly) | **yes** | a separate key, or unset |
| `NVIDIA_API_BASE_URL`, `NVIDIA_NVCF_GRPC_URI` | `ai/providers/nvidia.py` | optional (defaults) | no | unset |
| `TTS_VOICE` | `server.py` | optional | no | unset |
| `AZURE_SPEECH_KEY` / `AZURE_SPEECH_REGION` | `ai/speech_assessment.py` | optional (pronunciation scoring) | key **yes** | unset, or a separate key |
| `GOOGLE_OAUTH_CLIENT_IDS` | `server.py` | optional (Google sign-in) | no | same client IDs are fine |
| `ADMIN_EMAILS`, `ADMIN_USER_IDS` | `admin_routes.py` | optional | no, but personal | staging test admins only |
| `CORS_ORIGINS` | `server.py` | optional (default `*`) | no | unset |
| `PUBLIC_API_URL` (`APP_URL` legacy fallback) | `server.py`, `password_reset.py` | recommended | no | **staging URL** |
| `EMAIL_PROVIDER`, `RESEND_API_KEY`, `EMAIL_FROM` | `email_delivery.py` | optional (password-reset email) | key **yes** | unset, or a separate sender |
| `PASSWORD_RESET_URL_BASE`, `PASSWORD_RESET_TTL_MINUTES` | `password_reset.py` | optional | no | unset |
| `REVENUECAT_SECRET_API_KEY`, `REVENUECAT_WEBHOOK_AUTH` | `entitlements.py` | only with purchases | **yes** | sandbox project keys, or unset |
| `REVENUECAT_ENTITLEMENT_ID` | `entitlements.py` | optional (`pro`) | no | unset |
| `FSRS_DESIRED_RETENTION`, `FSRS_MAX_INTERVAL_DAYS` | `fsrs_scheduler.py` | optional (0.9, 1825) | no | unset |
| `REQUEST_TIMEOUT_S`, `LONG_REQUEST_TIMEOUT_S` | `server.py` | optional | no | unset |
| `LOG_LEVEL` | `server.py` | optional | no | unset or `INFO` |
| `PREREVIEW_RUN_BUDGET_S`, `PREREVIEW_ITEM_TIMEOUT_S` | `admin_prereview.py` | optional | no | unset |
| `SEED_WORD_BANK` | `server.py` start-up | optional | no | `1` only for an empty staging database |
| `VOCABIST_AI_STATE_DIR` | `ai/state_store.py` | optional | no | unset |

### Backend: never set on Render

| Variable | Why |
|---|---|
| `VOCABIST_ENV`, `VOCABIST_DEV_MOCK_PAYMENTS` | Mock payments are honoured only when `VOCABIST_ENV` is `development` or `test` (`entitlements.py`). Not for staging or production |
| `MONGO_URL`, `DB_NAME`, `DUAL_WRITE_ENABLED` | legacy Mongo backend |
| `SUPABASE_DB_URL` | read only by the maintenance tools in `backend/tools/` and `backend/migrations/`, run from your machine |
| `VOCABIST_PG_TEST_DSN`, `VOCABIST_PG_LEGACY_FIXTURE`, `FSRS_REFERENCE_REQUIRED`, `E2E_WORK`, `E2E_API`, `CAL_REPORT_TXT`, `VOCABIST_API_URL` | tests and CI only |

### Frontend (build time, `EXPO_PUBLIC_*`, baked into the app; never secrets)

| Variable | Purpose | Staging build |
|---|---|---|
| `EXPO_PUBLIC_BACKEND_URL` | API base for debug builds (release builds use `PRODUCTION_API_URL`) | staging URL |
| `EXPO_PUBLIC_ALLOW_SERVER_OVERRIDE` | allows the in-app server switch | optional |
| `EXPO_PUBLIC_BUILD_ID`, `EXPO_PUBLIC_STARTUP_DIAGNOSTICS` | build label, start-up diagnostics | optional |
| `EXPO_PUBLIC_GOOGLE_ANDROID_CLIENT_ID`, `_IOS_CLIENT_ID`, `_WEB_CLIENT_ID` | Google sign-in | same as production |
| `EXPO_PUBLIC_LEGAL_UPDATED`, `_OPERATOR_ADDRESS`, `_OPERATOR_NAME`, `_PRIVACY_URL`, `_SUPPORT_EMAIL`, `_TERMS_URL` | legal and support texts | same as production |

### Checked against `render.yaml`

- Every key in `render.yaml` is read by the code. That includes `FSRS_DESIRED_RETENTION`
  (`fsrs_scheduler.py`) and `PASSWORD_RESET_URL_BASE` (`password_reset.py`).
- Variables the code reads but `render.yaml` does not declare:
  - `AZURE_SPEECH_KEY`, `AZURE_SPEECH_REGION`, `TTS_VOICE`, `NVIDIA_API_BASE_URL`,
    `NVIDIA_NVCF_GRPC_URI`
  - `REQUEST_TIMEOUT_S`, `LONG_REQUEST_TIMEOUT_S`, `LOG_LEVEL`
  - `PREREVIEW_*`, `SEED_WORD_BANK`, `VOCABIST_AI_STATE_DIR`
- All of these are optional with defaults. If any is set in the Render Dashboard, it still
  works, because `render.yaml` is not linked as a Blueprint.

## Risks while staging does not exist

| Risk | Effect | Mitigation now |
|---|---|---|
| A migration fails halfway on production | partial schema | `psql -1` per file; audit before and after; backup first |
| A deploy needs a migration that is missing (**the current situation**, probably) | practice and preferences fail with 5xx | audit now; apply the missing migrations in the runbook order |
| 020 applied before the hashing API is live | everyone signed out | 020 only after `GET /api/auth/me` works on the deployed API (`f392cb9` includes hashing) |
| Testing on "staging" touches learners | data damage, privacy | treat the service as production; no test accounts with real emails; no test writes |
