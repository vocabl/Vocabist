# Admin 2.0 — Production Readiness Dashboard

- **Authoritative `origin/main`:** `b4c2a80` (PRs #57–#66 merged)
- **Updated (UTC):** `2027-01-02T09:44:00Z`
- **Production untouched:** Zero Admin 2.0 migrations (`045`–`047`) applied, zero production data/schema/role/env changes, zero deployments.
- **STOP gate:** Awaiting explicit owner confirmation to execute **`prod-db-045-047.yml`** (`precheck` → `apply-045` → `apply-046` → `apply-047`).

## PD Gate Status

| Gate | Description | Status | Evidence | Notes / Risk |
|---|---|---|---|---|
| **PD-01** | Live read-only migration audit (`025`–`044` + `041` RLS + `045`–`047` absence) | **`PASS`** | Run [`53276605476`](https://github.com/vocabl/Vocabist/actions/runs/53276605476) (`PG 17.6`, `37c18288`, `TLS verify-full`) | Used privileged `postgres` role (cooperative read-only); recommend `vocabist_audit_ro` follow-up |
| **PD-11** | Full encrypted backup & PG17 restore verification | **`PASS`** | Backup **#6** run [`53278619632`](https://github.com/vocabl/Vocabist/actions/runs/53278619632) (`id: 18457679279`, `20,386,558` bytes, 94/94 tables, `1,543`/`1,543` XP, expires `2027-01-16T09:34:56Z`) | Pass `backup_run_id = 53278619632` to `prod-db-045-047.yml` |
| **PD-12** | Hosted isolated staging rehearsal | **`WAIVED BY OWNER`** | [`PD-12-staging-rehearsal.md`](./PD-12-staging-rehearsal.md) | **Hosted staging rehearsal NOT performed.** Mitigated by CI PG16/PG17 suites, PD-01, PD-11, SHA-256 pinning, and non-destructive rollbacks |
| **PD-13** | Workflow registration & SHA-256 pinning (`045`–`047`) | **`READY FOR OWNER APPROVAL`** | [`prod-db-045-047.yml`](../../../.github/workflows/prod-db-045-047.yml), [`prod_db_045_047.py`](../../../backend/tools/prod_db_045_047.py), [`prod_db_045_047_reviewed.sha256`](../../../backend/tools/prod_db_045_047_reviewed.sha256) | All 9 SQL SHA-256 pins verified; `test_prod_db_045_047.py` + `test_pd01_migration_audit.py` green |
| **PD-15** | Fail-closed admin bootstrap (`ADMIN_EMAILS`, `ADMIN_USER_IDS`, `ADMIN_ROLES`) | **`READY FOR OWNER APPROVAL`** | [`PD-15-admin-bootstrap-readiness.md`](./PD-15-admin-bootstrap-readiness.md) | Configure **before** deploying #58+ backend; keep `ADMIN_IN_APP_ROLES` off until `047` applied & D-16 approved |

## Migration Status

| Migration | Scope | Status | Evidence |
|---|---|---|---|
| **025–044** | Existing production schema (`041` RLS, `042` 9-game CHECKs, `043`/`044` XP RPC hardening) | **`APPLIED`** | PD-01 run `53276605476` & Backup #6 probes `53278619632` |
| **045** | Admin action log, step-up grants, unified audit view | **`READY FOR OWNER APPROVAL`** | Absent in prod; SHA-256 `168e4c85...a0434` |
| **046** | Feature flags, announcements, support cases, metrics | **`READY FOR OWNER APPROVAL`** | Absent in prod; SHA-256 `8f5b00a2...d96` |
| **047** | Admin role assignments & persisted exam review | **`READY FOR OWNER APPROVAL`** | Absent in prod; SHA-256 `5883f5fe...235` |

## Final Production Migration Execution Sequence (`prod-db-045-047.yml` on `main`)

Common inputs for every dispatch:
- **`expected_project_sha256`:** `37c182885dcecd46c8369e28562a6d4eb99b7e247a03ba376717e16af631065d`
- **Protected environment:** `vocabist-production-db` (approve reviewer prompt)

| Step | `stage` | `backup_run_id` | `confirm` | Expected Output |
|---|---|---|---|---|
| 1 | `precheck` | *(blank)* | *(blank)* | `status: "OK"`, all 11 `045`–`047` flags `false` |
| 2 | `apply-045` | `53278619632` | `apply-045` | `status: "APPLIED_AND_VERIFIED"`, `M045_FUNCTIONAL_OK`, XP unchanged |
| 3 | `apply-046` | `53278619632` | `apply-046` | `status: "APPLIED_AND_VERIFIED"`, `M046_FUNCTIONAL_OK`, XP unchanged |
| 4 | `apply-047` | `53278619632` | `apply-047` | `status: "APPLIED_AND_VERIFIED"`, `M047_FUNCTIONAL_OK`, XP unchanged |

**Stop immediately on any non-zero exit.** Do not proceed to the next migration stage. Rollback order if ever required: `047` → `046` → `045` (renames evidence tables, never drops audit history).
