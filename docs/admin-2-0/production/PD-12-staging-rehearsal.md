# PD-12 — Isolated Staging Rehearsal Plan (Migrations 045, 046, 047)

- **Status:** **`BLOCKED`** (no isolated staging database confirmed — `vocabist-api-staging` connects to production Supabase)
- **Date:** `2027-01-02`
- **Production changes performed:** None

## Critical Safety Blocker

The Render service named **`vocabist-api-staging`** connects to **production Supabase** (project fingerprint prefix `37c18288`). It **must not** be used for migration rehearsal, write tests, or rollback tests.

Before running PD-12, the owner must provision (or confirm) a **genuinely isolated** PostgreSQL 17 database (separate Supabase branch/project or disposable local PG17 restored from an encrypted backup) whose project fingerprint is **not** `37c18288`.

## Rehearsal Sequence (Run ONLY on Isolated Staging DB)

### 1. Apply Order & Idempotency
```bash
# First apply
psql "$STAGING_DB_URL" -X -1 -v ON_ERROR_STOP=1 -f backend/migrations/proposed/045_admin_security_foundation.sql
psql "$STAGING_DB_URL" -X -v ON_ERROR_STOP=1 -f backend/migrations/verify/045_functional_check.sql   # expect: M045_FUNCTIONAL_OK

psql "$STAGING_DB_URL" -X -1 -v ON_ERROR_STOP=1 -f backend/migrations/proposed/046_admin_platform.sql
psql "$STAGING_DB_URL" -X -v ON_ERROR_STOP=1 -f backend/migrations/verify/046_functional_check.sql   # expect: M046_FUNCTIONAL_OK

psql "$STAGING_DB_URL" -X -1 -v ON_ERROR_STOP=1 -f backend/migrations/proposed/047_admin_roles_and_exam_review.sql
psql "$STAGING_DB_URL" -X -v ON_ERROR_STOP=1 -f backend/migrations/verify/047_functional_check.sql   # expect: M047_FUNCTIONAL_OK
```
Re-run each apply file once more: all three must succeed with only `already exists, skipping` notices.

### 2. Functional Checks (with Admin 2.0 backend connected to isolated staging)
- `GET /api/admin/me` returns explicit configured roles (`super_admin`).
- Unassigned allowlisted account receives `403 permission_required`.
- Password step-up succeeds and creates row in `admin_step_up_grants`.
- `GET /api/admin/flags` returns `store_available: true`; protected flag keys rejected.
- `POST /api/admin/announcements` draft/schedule flow works and writes `admin_action_log`.
- `POST /api/admin/support/cases` + note append-only trigger refuses UPDATE/DELETE.
- `GET /api/admin/exams/review/items` returns `persisted: true`; learner exam API unchanged.
- `GET /api/admin/audit` surfaces entries in `admin_audit_unified`.
- Confirm `users.xp`, `profiles.xp`, FSRS-6 review columns, and `CONTENT_AUDIO_TTS=False` are untouched.

### 3. Rollback Rehearsal (Reverse Order)
```bash
psql "$STAGING_DB_URL" -X -1 -v ON_ERROR_STOP=1 -f backend/migrations/proposed/047_admin_roles_and_exam_review_rollback.sql
psql "$STAGING_DB_URL" -X -1 -v ON_ERROR_STOP=1 -f backend/migrations/proposed/046_admin_platform_rollback.sql
psql "$STAGING_DB_URL" -X -1 -v ON_ERROR_STOP=1 -f backend/migrations/proposed/045_admin_security_foundation_rollback.sql
```
Confirm evidence tables are renamed (never dropped):
- `admin_action_log_rolled_back_045`
- `_rolled_back_046` tables
- `exam_review_events_rolled_back_047`

Confirm backend degrades gracefully (sensitive actions return `503`, in-app roles grant nothing, flags use code defaults).

## Owner Action Required

1. Provide or spin up an isolated PG17 staging database (fingerprint != `37c18288`).
2. Execute sections 1–3 above and record the transcript/checksums.
