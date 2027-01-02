# Admin 2.0 — Production Readiness Dashboard

- **Authoritative `origin/main`:** `f6b128952628bdd3dd8da7d7db44e9a93302721e` (PRs #57–#65 merged)
- **Updated (UTC):** `2027-01-02T09:38:00Z`
- **Production untouched:** Zero Admin 2.0 migrations (`045`–`047`) applied, zero production data/schema/role/env changes, zero deployments.
- **Note on `vocabist-api-staging`:** Connects to production Supabase (`37c18288`). **Never** use for staging rehearsal or write tests.

## PD Gate Status

| Gate | Description | Status | Evidence | Outstanding Owner Action | Risk / Dependency |
|---|---|---|---|---|---|
| **PD-01** | Live read-only migration audit (`025`–`044` + `041` RLS + `045`–`047` absence) | **`PASS`** | Run [`53276605476`](https://github.com/vocabl/Vocabist/actions/runs/53276605476) (`f09b40c`, `2027-01-02T09:11:16Z`), [`PD-01-migration-audit.md`](./PD-01-migration-audit.md), [`PD-01-migration-audit.json`](./PD-01-migration-audit.json) | Optional future hardening: dedicated `vocabist_audit_ro` role | Privileged `postgres` role used (cooperative read-only) |
| **PD-11** | Full encrypted backup & PG17 restore verification | **`PASS`** | Backup **#6** run [`53278619632`](https://github.com/vocabl/Vocabist/actions/runs/53278619632) (`f6b1289`, artifact `18457679279`, `20,386,558` bytes, 94/94 tables, expires `2027-01-16T09:34:56Z`), [`PD-11-backup-readiness.md`](./PD-11-backup-readiness.md) | None — pass `backup_run_id = 53278619632` to `prod-db-045-047.yml` | Both `users` & `profiles` verified at **`1,543` XP** (`+30` legitimate delta) |
| **PD-12** | Isolated hosted staging rehearsal (`045` → `046` → `047` + rollback) | **`BLOCKED`** | [`PD-12-staging-rehearsal.md`](./PD-12-staging-rehearsal.md); disposable CI PG16/PG17 tests (`test_pg_admin2_*.py`) pass | Provision a **separate** non-production Supabase/PG17 project (`fingerprint != 37c18288`) before hosted rehearsal | Cannot purchase/create external cloud DB without owner approval |
| **PD-13** | Workflow registration & SHA-256 pinning for `045`–`047` | **`READY FOR OWNER APPROVAL`** | [`PD-13-workflow-registration.md`](./PD-13-workflow-registration.md), [`prod-db-045-047.yml`](../../../.github/workflows/prod-db-045-047.yml) (merged in PR #65 `f6b1289`) | Explicitly approve dispatch of `apply-045` → `apply-046` → `apply-047` | Pass `backup_run_id = 53278619632` |
| **PD-15** | Fail-closed admin bootstrap (`ADMIN_EMAILS`, `ADMIN_ROLES`, `ADMIN_USER_IDS`) | **`READY FOR OWNER APPROVAL`** | [`PD-15-admin-bootstrap-readiness.md`](./PD-15-admin-bootstrap-readiness.md) | Configure env vars in hosting secret manager **before** deploying #58+ backend | Keep `ADMIN_IN_APP_ROLES` off until `047` applied & D-16 approved |

## Migration Status

| Migration | Scope | Status | Evidence |
|---|---|---|---|
| **025–044** | Existing production schema (`041` RLS, `042` 9-game CHECKs, `043`/`044` XP RPC hardening) | **`APPLIED`** | PD-01 run `53276605476` & Backup #6 probes `53278619632` |
| **045** | Admin action log, step-up grants, unified audit view | **`READY FOR OWNER APPROVAL`** | Absent in prod (`53276605476`, `53278619632`); SHA-256 pinned |
| **046** | Feature flags, announcements, support cases, metrics | **`READY FOR OWNER APPROVAL`** | Absent in prod (`53276605476`, `53278619632`); SHA-256 pinned |
| **047** | Admin role assignments & persisted exam review | **`READY FOR OWNER APPROVAL`** | Absent in prod (`53276605476`, `53278619632`); SHA-256 pinned |

## Remaining Owner Actions (No Duplicate Backup Needed)

1. **(Recommended for PD-12):** Provision an isolated non-production Supabase/PG17 project (`fingerprint != 37c18288`, separate credentials, synthetic data only) and run the rehearsal steps in [`PD-12-staging-rehearsal.md`](./PD-12-staging-rehearsal.md).
2. **(Before backend deploy — PD-15):** Set `ADMIN_EMAILS`, `ADMIN_USER_IDS`, and `ADMIN_ROLES` in hosting secret manager (keep `ADMIN_IN_APP_ROLES` unset/`false`).
3. **(Production migrations — explicit approval required):** Dispatch `prod-db-045-047.yml` on `main` with `expected_project_sha256 = 37c182885dcecd46c8369e28562a6d4eb99b7e247a03ba376717e16af631065d` and `backup_run_id = 53278619632`:
   - `stage = precheck`
   - `stage = apply-045`, `confirm = apply-045`
   - `stage = apply-046`, `confirm = apply-046`
   - `stage = apply-047`, `confirm = apply-047`
4. Deploy Admin 2.0 backend, then `apps/admin-web`, and verify `/api/admin/me`, step-up, audit log, and learner `403` isolation.
