# PD-12 — Owner-Approved Staging Waiver (Hosted Staging Not Performed)

- **Status:** **`WAIVED BY OWNER — HOSTED STAGING REHEARSAL NOT PERFORMED`**
- **Date (UTC):** `2027-01-02T09:44:00Z`
- **Important:** **PD-12 is NOT `PASS`.** Hosted isolated staging rehearsal was **not** executed.

## Waiver Record

- **Decision:** Owner explicitly declined to provision a separate non-production Supabase staging project due to cost/resource constraints.
- **`vocabist-api-staging` reminder:** Connects to production Supabase (`37c18288`) and was **not** used for migration rehearsal or write tests.
- **Risks explicitly accepted by owner:**
  1. First live execution of `045` → `046` → `047` against managed Supabase PostgreSQL `17.6` (with Supabase pooler, extensions, and `postgres`/`service_role` roles) occurs directly in production.
  2. Any unexpected managed-Supabase-specific DDL, pooler, or privilege interaction would require stopping at the failing stage and following the rollback procedure.
  3. End-to-end Admin 2.0 application verification against the migrated database occurs post-migration / post-deploy rather than in an isolated hosted staging clone.

## Compensating Controls Verified Before Direct Production Apply

1. **PD-01 `PASS` (run `53276605476`):** Live production (`PG 17.6`, `37c18288`, `TLS verify-full`) confirms `003`/`004`/`006`/`016`/`017`/`018` and `025`–`044` are **`APPLIED`** and all `045`–`047` objects are **absent**.
2. **PD-11 `PASS` (Backup #6, run `53278619632`):** Current encrypted backup (`vocabist-full-db-backup-53278619632`, `id: 18457679279`, `20,386,558` bytes, expires `2027-01-16T09:34:56Z`) restore-verified on disposable PG17 (`94 / 94` tables, `users` & `profiles` both `1,543` XP).
3. **PD-13 SHA-256 pinning & fail-closed runner (`prod-db-045-047.yml`):**
   - All 9 SQL files (apply, rollback, verify) pinned in `backend/tools/prod_db_045_047_reviewed.sha256` (verified locally: `39 passed, 1 skipped`).
   - Full 64-hex `expected_project_sha256` check, TLS `verify-full`, `backup_run_id` gate, exact `confirm` string, predecessor checks (`045 → 046 → 047`), single-transaction `-1 -v ON_ERROR_STOP=1`, immediate `verify/04X_functional_check.sql`, XP baseline preservation.
4. **Disposable CI PostgreSQL 16 & 17 coverage (`backend-auth-tests.yml`):**
   - `test_pg_admin2_schema.py`, `test_pg_admin2_platform.py`, and `test_pg_admin2_completion.py` pass on both `postgres` (PG 16) and `postgres17` (PG 17) jobs.
5. **SQL security re-audit (`2027-01-02`):**
   - Zero `SECURITY DEFINER` functions in `045`–`047`; all functions pin `search_path = pg_catalog` (`pg_catalog, public` for `SECURITY INVOKER` `admin_metrics`).
   - RLS enabled on all 9 new tables; `PUBLIC`, `anon`, and `authenticated` revoked from every table, view, and function; `service_role` gets least-privilege grants only.
   - Append-only triggers protect `admin_action_log`, `support_case_notes`, and `exam_review_events`.
   - SQL `CHECK` constraints forbid `super_admin` and self-assignment (`047`), protected flag keys (`046`), and approving AI/unverified/unlicensed exam items (`047`).
   - Non-destructive rollbacks rename evidence tables (`_rolled_back_045`, `_rolled_back_046`, `_rolled_back_047`), never drop audit history.
