# Admin 2.0 — Production Readiness Dashboard

- **Authoritative `origin/main`:** `f09b40c221e8f64be6727dbc3cb9de2e9be3c480` (PRs #57–#64 merged)
- **Updated (UTC):** `2027-01-02T09:16:00Z`
- **Production untouched:** Zero Admin 2.0 migrations (`045`–`047`) applied, zero production data/schema/role/env changes, zero deployments.
- **Note on `vocabist-api-staging`:** Connects to production Supabase (`37c18288`). **Never** use for staging rehearsal or write tests.

## PD Gate Status

| Gate | Description | Status | Evidence | Outstanding Owner Action | Risk / Dependency |
|---|---|---|---|---|---|
| **PD-01** | Live read-only migration audit (`025`–`044` + `041` RLS + `045`–`047` absence) | **`PASS`** | Run [`53276605476`](https://github.com/vocabl/Vocabist/actions/runs/53276605476) (`f09b40c`, `2027-01-02T09:11:16Z`), [`PD-01-migration-audit.md`](./PD-01-migration-audit.md), [`PD-01-migration-audit.json`](./PD-01-migration-audit.json) | Optional future hardening: provision dedicated `vocabist_audit_ro` least-privilege role | Audit used privileged `postgres` role (cooperative `transaction_read_only = on`) |
| **PD-11** | Full encrypted backup & restore verification | **`READY FOR OWNER APPROVAL`** | [`PD-11-backup-readiness.md`](./PD-11-backup-readiness.md); verified backup run `53162455446` (`id: 18411311088`, `20,335,229` bytes, `expired: false`, expires `2027-01-15T16:05:10Z`) | Dispatch a **fresh** `prod-full-db-backup.yml` run immediately before applying `045`–`047` | Existing backup predates `031`–`042` apply (`53163388906`) |
| **PD-12** | Isolated staging rehearsal (`045` → `046` → `047` + rollback) | **`BLOCKED`** | [`PD-12-staging-rehearsal.md`](./PD-12-staging-rehearsal.md); disposable CI PG16/PG17 tests (`test_pg_admin2_*.py`) verify schema/platform/completion | Provision an isolated non-production Supabase/PG17 project (`fingerprint != 37c18288`) for hosted staging rehearsal | Cannot mark `PASS` without an isolated hosted staging DB |
| **PD-13** | Workflow registration & SHA-256 pinning for `045`–`047` | **`READY FOR OWNER APPROVAL`** | [`PD-13-workflow-registration.md`](./PD-13-workflow-registration.md), [`prod-db-045-047.yml`](../../../.github/workflows/prod-db-045-047.yml), [`prod_db_045_047.py`](../../../backend/tools/prod_db_045_047.py), [`prod_db_045_047_reviewed.sha256`](../../../backend/tools/prod_db_045_047_reviewed.sha256) | Review & merge this PR, then explicitly approve `apply-045` → `apply-046` → `apply-047` | Requires fresh `backup_run_id` |
| **PD-15** | Fail-closed admin bootstrap (`ADMIN_EMAILS`, `ADMIN_ROLES`, `ADMIN_USER_IDS`) | **`READY FOR OWNER APPROVAL`** | [`PD-15-admin-bootstrap-readiness.md`](./PD-15-admin-bootstrap-readiness.md) | Set `ADMIN_EMAILS`, `ADMIN_USER_IDS`, `ADMIN_ROLES` in hosting secret manager **before** deploying #58+ backend | Keep `ADMIN_IN_APP_ROLES` off until `047` applied & D-16 approved |

## Migration Status

| Migration | Scope | Status | Evidence |
|---|---|---|---|
| **025–044** | Existing production schema (`041` RLS, `042` 9-game CHECKs, `043`/`044` XP RPC hardening) | **`APPLIED`** | Live PD-01 run `53276605476` (`PG 17.6`, `37c18288`, `TLS verify-full`) |
| **045** | Admin action log, step-up grants, unified audit view | **`READY FOR OWNER APPROVAL`** | Absent in prod (`53276605476`); SHA-256 pinned in PD-13 |
| **046** | Feature flags, announcements, support cases, metrics | **`READY FOR OWNER APPROVAL`** | Absent in prod (`53276605476`); SHA-256 pinned in PD-13 |
| **047** | Admin role assignments & persisted exam review | **`READY FOR OWNER APPROVAL`** | Absent in prod (`53276605476`); SHA-256 pinned in PD-13 |

## Consolidated Final Production Execution Sequence (Requires Explicit Owner Approval)

1. Merge the PD-13 registration PR into `main`.
2. Dispatch `prod-full-db-backup.yml` on `main` (`confirm = create-full-db-backup`, `expected_project_sha256 = 37c182885dcecd46c8369e28562a6d4eb99b7e247a03ba376717e16af631065d`); record new `<BACKUP_RUN_ID>`.
3. Set `ADMIN_EMAILS`, `ADMIN_USER_IDS`, `ADMIN_ROLES` in hosting secret manager (keep `ADMIN_IN_APP_ROLES` unset/`false`).
4. Dispatch `prod-db-045-047.yml` on `main`:
   - `stage = precheck` (read-only)
   - `stage = apply-045`, `backup_run_id = <BACKUP_RUN_ID>`, `confirm = apply-045`
   - `stage = apply-046`, `backup_run_id = <BACKUP_RUN_ID>`, `confirm = apply-046`
   - `stage = apply-047`, `backup_run_id = <BACKUP_RUN_ID>`, `confirm = apply-047`
5. Deploy Admin 2.0 backend, then `apps/admin-web`.
6. Verify `/api/admin/me`, step-up, audit log, learner `403` isolation, zero XP/FSRS/Raman privacy regressions.
