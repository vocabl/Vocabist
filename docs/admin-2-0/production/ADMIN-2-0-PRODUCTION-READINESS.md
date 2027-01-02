# Admin 2.0 — Production Readiness Dashboard

- **Baseline `origin/main`:** `f3a8423` (PRs #57–#62 merged)
- **Updated (UTC):** `2027-01-02T08:20:00Z`
- **Overall Production Readiness:** **`NOT READY` (blocked on PD-01 live run and PD-12 isolated staging DB)**
- **Production untouched:** Zero migrations applied, zero DB writes, zero deployments, zero secret/env changes.

| Gate | Description | Status | Evidence | Outstanding Owner Action | Risk / Dependency |
|---|---|---|---|---|---|
| **PD-01** | Live read-only migration audit (`025`–`044` + `041` RLS + `045`–`047` absence) | **`BLOCKED`** | [`PD-01-migration-audit.md`](./PD-01-migration-audit.md), [`PD-01-migration-audit.json`](./PD-01-migration-audit.json), tool [`pd01_migration_audit.py`](../../../backend/tools/pd01_migration_audit.py), workflow [`.github/workflows/pd01-migration-audit.yml`](../../../.github/workflows/pd01-migration-audit.yml) | Merge PR, then dispatch **PD-01 Production Read-Only Migration Audit** on `main` with `expected_project_sha256` and approve `vocabist-production-db` | Required before PD-12 / PD-13 / production apply |
| **PD-11** | Full encrypted backup readiness | **`READY FOR OWNER APPROVAL`** | [`PD-11-backup-readiness.md`](./PD-11-backup-readiness.md); verified backup run `53162455446` (`20,335,229` bytes, expires `2027-01-15`) | Trigger a **fresh** `prod-full-db-backup.yml` run immediately before applying `045`–`047` | Required immediately before any production migration |
| **PD-12** | Isolated staging rehearsal (`045` → `046` → `047` + rollback) | **`BLOCKED`** | [`PD-12-staging-rehearsal.md`](./PD-12-staging-rehearsal.md) | Provision an isolated PG17 staging DB (**do NOT use `vocabist-api-staging`**, which connects to production Supabase) | Depends on PD-01 `PASS` & isolated DB |
| **PD-13** | Workflow registration & SHA-256 pinning for `045`–`047` | **`NOT STARTED`** | [`PD-13-workflow-registration.md`](./PD-13-workflow-registration.md) (reference SHA-256 hashes captured) | Open reviewed registration PR after PD-01 `PASS` & PD-12 rehearsal | Depends on PD-01 & PD-12 |
| **PD-15** | Fail-closed admin bootstrap (`ADMIN_EMAILS`, `ADMIN_ROLES`, `ADMIN_USER_IDS`) | **`READY FOR OWNER APPROVAL`** | [`PD-15-admin-bootstrap-readiness.md`](./PD-15-admin-bootstrap-readiness.md) (verified in `backend/admin_rbac.py`) | Configure env vars in Render/hosting secret manager **before** deploying backend #58+ | Deploying #58+ without `ADMIN_ROLES` locks out all admins |
