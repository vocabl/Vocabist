# PD-13 — Production Migration Workflow Registration (045, 046, 047)

- **Status:** **`READY FOR OWNER APPROVAL`** (workflow, runner, SHA-256 pins, and unit tests implemented on branch `feat/admin2-pd-gates-045-047-readiness`; awaiting PR merge + owner approval before any production dispatch)
- **Date:** `2027-01-02`
- **Production changes performed:** None (zero migrations applied)

## Registered Artifacts

1. **SHA-256 pin file:** [`backend/tools/prod_db_045_047_reviewed.sha256`](../../../backend/tools/prod_db_045_047_reviewed.sha256)
   - Dedicated pin file covering all **9** reviewed SQL files (`045`, `046`, `047` apply, rollback, and functional verify scripts).
   - Leaves `backend/tools/prod_migrate_reviewed.sha256` untouched for `010`–`024` (preserves existing `prod_migrate.py::verify_reviewed_files()` contract).
2. **Runner:** [`backend/tools/prod_db_045_047.py`](../../../backend/tools/prod_db_045_047.py)
   - Uses `tools.prod_migrate.Db(allow_local=False)` with **TLS `verify-full`** (pinned Supabase Root CA bundle) and **zero raw URI/password on the command line**.
   - Verifies full 64-hex `expected_project_sha256` via constant-time `hmac.compare_digest` before any query.
   - Verifies all 9 SHA-256 pins before opening a DB connection.
   - Enforces strict ordering: `apply-045` → `apply-046` → `apply-047` (predecessor catalogue checks fail closed).
   - Requires exact confirmation string matching stage and a numeric `backup_run_id` for every apply stage.
   - Executes inside a single transaction (`-1 -v ON_ERROR_STOP=1`), immediately runs `verify/04X_functional_check.sql`, and asserts `users`/`profiles` row counts and XP sums are unchanged.
3. **Workflow:** [`.github/workflows/prod-db-045-047.yml`](../../../.github/workflows/prod-db-045-047.yml)
   - `workflow_dispatch` only, `if: github.ref == 'refs/heads/main'`, `environment: vocabist-production-db`, `contents: read`, `concurrency: vocabist-production-db`.
   - Stages: `precheck` (read-only), `apply-045`, `apply-046`, `apply-047`.
4. **Tests:** [`backend/tests/test_prod_db_045_047.py`](../../../backend/tests/test_prod_db_045_047.py) — wired into `.github/workflows/backend-auth-tests.yml` `test` job.

## Pinned SHA-256 Checksums

| File | SHA-256 |
|---|---|
| `proposed/045_admin_security_foundation.sql` | `168e4c8550870dc9bef951b78a21a8844201f99c8705e36c8e9e1a13c48a0434` |
| `proposed/045_admin_security_foundation_rollback.sql` | `220b982f40ef89d65076b61d880be171377d4acbbca0bb8547caf3ec13d0447e` |
| `verify/045_functional_check.sql` | `2e2632275b052f38563db3c539530720be178bd43eded34a6d8b3c81a81e43e4` |
| `proposed/046_admin_platform.sql` | `8f5b00a2faf3e1c8d610df6ab48de79877fc62fa440134e1457f946badca9d96` |
| `proposed/046_admin_platform_rollback.sql` | `5032c8e61e51d6cd31b9026922c6010900d8e0538eef7b409abc9102be01d0b4` |
| `verify/046_functional_check.sql` | `f6e8ab80f59e33d41b171fbacf8544d2a1670a13c9f9aa97a410353072ba5a4e` |
| `proposed/047_admin_roles_and_exam_review.sql` | `5883f5fed86f48ab89b4a754e72e84281354886d0e1a0d7788e1169ed4a6b235` |
| `proposed/047_admin_roles_and_exam_review_rollback.sql` | `3a8213799db4ae6abe5bab458be61a017a5796731ea103095e728fbdbe0d4187` |
| `verify/047_functional_check.sql` | `41ac3ffa8651ab882f5edd953d59bd8211dc8f2f96921c830a8cc7e58c58fead` |

## Rollback Order (If Needed)

1. `proposed/047_admin_roles_and_exam_review_rollback.sql`
2. `proposed/046_admin_platform_rollback.sql`
3. `proposed/045_admin_security_foundation_rollback.sql`

All three rollbacks rename evidence tables (`_rolled_back_045`, `_rolled_back_046`, `_rolled_back_047`) instead of dropping audit history.
