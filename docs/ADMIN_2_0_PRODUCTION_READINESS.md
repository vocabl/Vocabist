# Admin 2.0 production-readiness handoff

For the owner. Everything here is an owner action. Nothing in PRs #57–#61 has been merged, deployed or applied, and no
production system, credential, entitlement, content item, announcement or setting was touched while preparing them.
Feature status: `docs/ADMIN_2_0_AUDIT_AND_BLUEPRINT.md`, "Implementation status (revision 5)" (PR #57).
Browser evidence: `docs/admin-2-0/verification/README.md` (PR #61).

## 1. Merge order

| PR | Branch | Base | Contains |
|---|---|---|---|
| #57 | `docs/admin-2-0-blueprint` | `main` | Blueprint and decision register (documentation only; independent) |
| #58 | `feat/admin2-security-foundation` | `main` | SEC-01–SEC-13, fail-closed roles, step-up, audit log, migration 045 |
| #59 | `feat/admin2-platform` | #58 | Platform API, migration 046 |
| #60 | `feat/admin2-console` | #59 | Admin-web console |
| #61 | `feat/admin2-completion` | #60 | Google sign-in and step-up UI, in-app roles, persisted exam review, Raman counts, migration 047, browser verification |

Merge #58 → #59 → #60 → #61 (each retargets to `main` after the previous one merges). **Merging #58 is safe only together with
section 2**: the moment its backend runs, roles fail closed.

## 2. Administrator configuration (PD-15, PD-10): before the #58 backend runs anywhere shared

Set in the hosting platform's secret configuration (Render / Cloud Run / Secret Manager), never in the repository.
Values below are placeholders.

| Variable | Required | Example | Effect |
|---|---|---|---|
| `ADMIN_EMAILS` | yes | `owner@example.com,ops@example.com` | Identity allowlist (unchanged meaning) |
| `ADMIN_USER_IDS` | strongly recommended | `user_0123456789ab,user_ba9876543210` | Second allowlist; when set, an admin must match both. Readiness reports it missing |
| `ADMIN_ROLES` | **yes** | `user_0123456789ab:super_admin,user_ba9876543210:platform_ops+analyst` | Roles by user id. Unset, empty or invalid: **nobody** holds any admin permission |
| `ADMIN_SESSION_MAX_HOURS` | no | `12` | Admin limit per session (1–168, default 12). Learner sessions unchanged |
| `ADMIN_IN_APP_ROLES` | no (default off) | `true` | Enables in-app role changes (needs 045 and 047). Leave off until 047 is applied and the owner approves D-16 |
| `ADMIN_GOOGLE_SUBJECTS` | only for Google-only admins | `user_0123456789ab:109876543210987654321` | Links an admin to one Google account `sub` |
| `GOOGLE_OAUTH_CLIENT_IDS` | only for Google | existing list **plus** the admin web client id | Audience check for sign-in and step-up |
| `AI_PROTECTED_MODELS` | no | `` | Can only add models; Lightning and Bolt are protected in code |
| `CORS_ORIGINS` | yes in production | `https://app.example.com` | `*` is reported as a readiness problem |

Admin web (Vercel): `VOCABIST_API_BASE_URL`, `ADMIN_WEB_ORIGIN` as today; optional `ADMIN_WEB_GOOGLE_CLIENT_ID`
(see `docs/ADMIN_WEB_DEPLOYMENT.md` section 2.1 for the Google client, "Session age claims", CSP and COOP).

**Bootstrap (blueprint §8.1.1):**
1. Find the owner's user id: `GET /api/auth/me` while signed in, or `python backend/tools/admin_account.py diagnose <email>` (read-only for this purpose).
2. Set the three variables above with that id as `super_admin`. Keep a second owner-held `super_admin` for recovery.
3. On **staging** with the #58+ backend: `GET /api/admin/me` must return `"roles": ["super_admin"]` and `configuration_problems` without
   "no role"; an allowlisted account without a role must get 403 `permission_required`; `GET /api/admin/providers/readiness` lists no
   role problems.
4. Recovery if locked out: fix the variables in the hosting platform and restart. There is no API path.

## 3. Migrations 045, 046, 047

All three are additive, idempotent, with rollback and verify scripts, tested on throwaway PostgreSQL 16 (locally) and 16/17 (CI).
**None may be applied before PD-01.** Order: 045 → 046 → 047 (each refuses to apply without its predecessor where it depends on it).

### 3.1 PD-01: fresh read-only verification of 025–044 (blueprint §4.3)
- GitHub Actions: "Production migrations 031-044" stage `precheck`; "Production database migrations (manual)" stages `audit` and `ai-audit`
  (both need the `vocabist-production-db` environment approval), **or**
- locally with a read-only role: `psql "$AUDIT_DB_URL" -X -v ON_ERROR_STOP=1 -f backend/migrations/staging_audit.sql > audit.txt` then
  `python backend/tools/classify_migrations.py audit.txt --json`; for anything classified E, the presence queries in
  `backend/tools/full_db_backup.py` (`025_user_avatars` … `047_admin_roles_and_exam_review`).
- Expected: every 025–044 migration the admin features rely on is **A**, and 045–047 report **absent**. Record the run id and classes in the
  blueprint §4.4 through a documentation PR.

### 3.2 PD-11: backup
"Production full database backup (manual, READ-ONLY, encrypted)" workflow, immediately before each apply. Keep the run id.

### 3.3 PD-12: staging rehearsal (exact commands)
On a staging database restored from a recent copy (never production):
```
psql "$STAGING_DB_URL" -X -1 -v ON_ERROR_STOP=1 -f backend/migrations/proposed/045_admin_security_foundation.sql
psql "$STAGING_DB_URL" -X -v ON_ERROR_STOP=1 -f backend/migrations/verify/045_functional_check.sql   # expect: M045_FUNCTIONAL_OK
psql "$STAGING_DB_URL" -X -1 -v ON_ERROR_STOP=1 -f backend/migrations/proposed/046_admin_platform.sql
psql "$STAGING_DB_URL" -X -v ON_ERROR_STOP=1 -f backend/migrations/verify/046_functional_check.sql   # expect: M046_FUNCTIONAL_OK
psql "$STAGING_DB_URL" -X -1 -v ON_ERROR_STOP=1 -f backend/migrations/proposed/047_admin_roles_and_exam_review.sql
psql "$STAGING_DB_URL" -X -v ON_ERROR_STOP=1 -f backend/migrations/verify/047_functional_check.sql   # expect: M047_FUNCTIONAL_OK
```
Re-run each apply once more: it must succeed with only "already exists, skipping" notices. The verify scripts run in a transaction that
is rolled back. Then deploy the #61 backend to staging and check: `GET /api/admin/me` (roles), a password step-up, `GET /api/admin/flags`
(`store_available: true`), `GET /api/admin/exams/review/items` (`persisted: true`), `GET /api/admin/audit` after a flag change.

Rollback rehearsal (reverse order):
```
psql "$STAGING_DB_URL" -X -1 -v ON_ERROR_STOP=1 -f backend/migrations/proposed/047_admin_roles_and_exam_review_rollback.sql
psql "$STAGING_DB_URL" -X -1 -v ON_ERROR_STOP=1 -f backend/migrations/proposed/046_admin_platform_rollback.sql
psql "$STAGING_DB_URL" -X -1 -v ON_ERROR_STOP=1 -f backend/migrations/proposed/045_admin_security_foundation_rollback.sql
```
Evidence tables are renamed, not dropped (`admin_action_log_rolled_back_045`, the `_rolled_back_046` tables,
`exam_review_events_rolled_back_047`); a second rollback refuses to overwrite them. After rollback the API keeps working: sensitive
admin actions answer 503, in-app roles grant nothing, flags use code defaults.

### 3.4 PD-13: workflow registration (reviewed CI/CD change, not done)
Add 045–047 to `backend/tools/classify_migrations.py`, their SHA-256 to `backend/tools/prod_migrate_reviewed.sha256`, and a guarded stage
to a production workflow, in a separate reviewed PR. Until then the migrations cannot be applied through the approved path.

### 3.5 Production apply
Owner approval per migration, after 3.1–3.4, through the registered stage, then the same checks as on staging.

## 4. Deploy order (PD-14)
1. Backend with section 2 configured (staging, then production).
2. Migrations per section 3 (the backend works before them: it refuses what needs them with 503 and logs the rest).
3. Admin web.
4. Optionally `ADMIN_IN_APP_ROLES=true` (after 047) and `ADMIN_WEB_GOOGLE_CLIENT_ID` (after the Google client is verified).

## 5. Owner decisions still needed
- OI-01 to OI-06: confirm the implemented defaults (blueprint §D.3).
- D-08 to D-16: validate the derived decisions, in particular D-15 (persisted exam approvals do **not** reach learners; whether they should
  is a separate product decision) and D-16 (in-app roles as an optional second layer).
- OI-06 / SC-06: whether a real moderation restriction is wanted, with its user-impact model.
- The Raman privacy review, before any per-turn analytics.

## 6. Known limits
- Google step-up needs `auth_time`, which Google sends only for a published, verified client with Session age claims. Not verified with a
  real Google account.
- Raman figures are per server instance (the Raman store is in memory).
- Role changes made in the environment are observed, not attributed (D-10); in-app changes are attributed.
- No physical-device verification of the Expo admin was done.
