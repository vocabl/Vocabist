# PD-13 — Production Migration Workflow Registration (045, 046, 047)

- **Status:** **`NOT STARTED`** (awaiting PD-01 live PASS + PD-12 isolated staging rehearsal)
- **Date:** `2027-01-02`
- **Production changes performed:** None

## Current Gaps Verified on `origin/main` (`f3a8423`)

1. `backend/tools/classify_migrations.py` — `IN_SCOPE` covers only `010`–`024`. (`backend/tools/pd01_migration_audit.py` now provides read-only audit coverage for `025`–`044` + `045`–`047` absence.)
2. `backend/tools/prod_migrate_reviewed.sha256` — pins only `010`–`024` + `staging_audit.sql`. Migrations `045`–`047` are **not** pinned yet.
3. No guarded `workflow_dispatch` stage exists in `.github/workflows/` to apply `045`, `046`, or `047`.

## Reviewed File SHA-256 Hashes at `f3a8423` (Reference Only — Do Not Pin Until Final Review)

| File | SHA-256 |
|---|---|
| `backend/migrations/proposed/045_admin_security_foundation.sql` | `168e4c8550870dc9bef951b78a21a8844201f99c8705e36c8e9e1a13c48a0434` |
| `backend/migrations/proposed/045_admin_security_foundation_rollback.sql` | `220b982f40ef89d65076b61d880be171377d4acbbca0bb8547caf3ec13d0447e` |
| `backend/migrations/proposed/046_admin_platform.sql` | `8f5b00a2faf3e1c8d610df6ab48de79877fc62fa440134e1457f946badca9d96` |
| `backend/migrations/proposed/046_admin_platform_rollback.sql` | `5032c8e61e51d6cd31b9026922c6010900d8e0538eef7b409abc9102be01d0b4` |
| `backend/migrations/proposed/047_admin_roles_and_exam_review.sql` | `5883f5fed86f48ab89b4a754e72e84281354886d0e1a0d7788e1169ed4a6b235` |
| `backend/migrations/proposed/047_admin_roles_and_exam_review_rollback.sql` | `3a8213799db4ae6abe5bab458be61a017a5796731ea103095e728fbdbe0d4187` |
| `backend/migrations/verify/045_functional_check.sql` | `2e2632275b052f38563db3c539530720be178bd43eded34a6d8b3c81a81e43e4` |
| `backend/migrations/verify/046_functional_check.sql` | `f6e8ab80f59e33d41b171fbacf8544d2a1670a13c9f9aa97a410353072ba5a4e` |
| `backend/migrations/verify/047_functional_check.sql` | `41ac3ffa8651ab882f5edd953d59bd8211dc8f2f96921c830a8cc7e58c58fead` |

## Required Registration PR (After PD-01 PASS & PD-12 Rehearsal)

1. Pin final reviewed SHA-256 digests in `backend/tools/prod_migrate_reviewed.sha256`.
2. Add a separate manual workflow (e.g. `.github/workflows/prod-db-045-047.yml`) with:
   - `workflow_dispatch` only, `environment: vocabist-production-db`, `contents: read`.
   - Separate per-migration stages (`apply-045`, `apply-046`, `apply-047`) with exact confirm strings and strict ordering (`045` → `046` → `047`).
   - Mandatory `backup-gate` check requiring a fresh full DB backup run ID (`prod-full-db-backup.yml`).
   - Automatic execution of `verify/045_functional_check.sql`, `verify/046_functional_check.sql`, `verify/047_functional_check.sql` after each apply.
   - Zero XP/FSRS changes; automatic rollback on error (`psql -1 -v ON_ERROR_STOP=1`).
3. Keep `ADMIN_IN_APP_ROLES` disabled until owner approves D-16.
