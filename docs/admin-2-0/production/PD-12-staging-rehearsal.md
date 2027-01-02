# PD-12 — Isolated Staging Provisioning & Rehearsal (Migrations 045, 046, 047)

- **Status:** **`BLOCKED`** (hosted isolated staging database requires owner provisioning; **do NOT purchase paid infra automatically** and **do NOT use `vocabist-api-staging`**, which connects to production Supabase `37c18288`)
- **Date:** `2027-01-02`
- **Production changes performed:** None
- **Disposable CI coverage already passing:** `test_pg_admin2_schema.py`, `test_pg_admin2_platform.py`, and `test_pg_admin2_completion.py` pass on disposable `postgres:16` and `postgres:17` containers in CI (`backend-auth-tests.yml`).

## Critical Safety Blocker

Render service **`vocabist-api-staging`** connects to **production Supabase** (`37c18288`). It must **never** be used for migration rehearsal, write tests, or rollback tests.

## Recommended Isolated Staging Architecture (Owner Approval Required)

| Component | Requirement | Cost Estimate |
|---|---|---|
| Database | Dedicated non-production **Supabase PostgreSQL 17** project (`vocabist-staging`), different project ref & SHA-256 (`!= 37c18288`), separate credentials, TLS `verify-full` | **\$0/mo** on Supabase Free tier (if within 2-project quota) or **\$25/mo** on Pro tier |
| Data | **Synthetic test data only** (zero production user PII, emails, or tokens copied) | \$0 |
| API / Storage | Separate staging env vars (`DB_BACKEND=supabase`, staging `SUPABASE_URL`, staging keys, `CONTENT_AUDIO_TTS=false`, `ADMIN_IN_APP_ROLES=false`) | Existing host or Cloudflare/Render free/low-tier service |
| Secrets | Store staging DSN separately (never overwrite `VOCABIST_PROD_DB_URL` or `vocabist-production-db`) | \$0 |

## Isolation Verification Checklist (Fail Closed Before Any Write)

1. Confirm staging project ref SHA-256 is **not** `37c182885dcecd46c8369e28562a6d4eb99b7e247a03ba376717e16af631065d`.
2. Confirm staging credentials differ from production and point to the staging host (`sslmode=verify-full`).
3. Confirm synthetic-only dataset and no production service-role keys in staging env.
4. Confirm backup/snapshot capability exists before applying `045` → `046` → `047`.

## Rehearsal Sequence (Run ONLY on Isolated Staging DB)

```bash
# 0. Verify all 9 SHA-256 pins match before running
sha256sum -c <(awk '{print $1 "  backend/migrations/" $2}' backend/tools/prod_db_045_047_reviewed.sha256)

# 1. Apply in strict order (045 -> 046 -> 047) with immediate functional checks
psql "$STAGING_DB_URL" -X -1 -v ON_ERROR_STOP=1 -f backend/migrations/proposed/045_admin_security_foundation.sql
psql "$STAGING_DB_URL" -X -v ON_ERROR_STOP=1 -f backend/migrations/verify/045_functional_check.sql   # expect: M045_FUNCTIONAL_OK

psql "$STAGING_DB_URL" -X -1 -v ON_ERROR_STOP=1 -f backend/migrations/proposed/046_admin_platform.sql
psql "$STAGING_DB_URL" -X -v ON_ERROR_STOP=1 -f backend/migrations/verify/046_functional_check.sql   # expect: M046_FUNCTIONAL_OK

psql "$STAGING_DB_URL" -X -1 -v ON_ERROR_STOP=1 -f backend/migrations/proposed/047_admin_roles_and_exam_review.sql
psql "$STAGING_DB_URL" -X -v ON_ERROR_STOP=1 -f backend/migrations/verify/047_functional_check.sql   # expect: M047_FUNCTIONAL_OK

# 2. Idempotency re-run (must succeed with only "already exists, skipping" notices)
# 3. Rollback rehearsal in reverse order (047 -> 046 -> 045)
psql "$STAGING_DB_URL" -X -1 -v ON_ERROR_STOP=1 -f backend/migrations/proposed/047_admin_roles_and_exam_review_rollback.sql
psql "$STAGING_DB_URL" -X -1 -v ON_ERROR_STOP=1 -f backend/migrations/proposed/046_admin_platform_rollback.sql
psql "$STAGING_DB_URL" -X -1 -v ON_ERROR_STOP=1 -f backend/migrations/proposed/045_admin_security_foundation_rollback.sql
```

Verify evidence tables are **renamed, not dropped**:
- `admin_action_log_rolled_back_045`
- `_rolled_back_046` tables
- `exam_review_events_rolled_back_047`

## Application Verification Checklist (Against Isolated Staging)

- Admin login & fail-closed RBAC (`ADMIN_EMAILS`, `ADMIN_USER_IDS`, `ADMIN_ROLES`; `ADMIN_IN_APP_ROLES=false`)
- Step-up authentication (`admin_step_up_grants`)
- Unified audit log (`admin_audit_unified`)
- User search, support cases + append-only notes, read-only billing, entitlement RPCs
- Content review, persisted exam review, feature flags, announcements, games management
- Raman aggregate privacy (zero conversation content exposed)
- Ordinary learner receives `401`/`403` on all admin endpoints

## Owner Action Required to Unblock PD-12

1. Approve and create an isolated non-production Supabase PG17 project (or confirm an existing isolated project with fingerprint `!= 37c18288`).
2. Run the rehearsal and application checklist above, attach the transcript/results, and then mark **PD-12 `PASS`**.
