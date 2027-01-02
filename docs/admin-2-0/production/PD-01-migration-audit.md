# PD-01 — Production Migration Audit (Admin 2.0)

- **Audit timestamp:** `2027-01-02T08:03:00Z`
- **Target repository commit (`origin/main`):** `f3a8423` (Merge PR #62 `feat/admin2-completion`)
- **Production database identity (redacted):** Supabase project fingerprint SHA-256 prefix `37c18288` (`37c182885dcecd46c8369e28562a6d4eb99b7e247a03ba376717e16af631065d`), PostgreSQL 17, TLS `verify-full`
- **Read-only access verification:** **BLOCKED in this VM.** No `AUDIT_DB_URL`, `VOCABIST_PROD_DB_URL`, `DATABASE_URL`, or Supabase credentials are mounted in the VM environment. Zero live `psql` catalogue queries were executed from this session. Zero writes were attempted.
- **Evidence basis:** Read-only inspection of repository (`origin/main` at `f3a8423`) and logs of completed, owner-approved GitHub Actions workflow runs (`prod-db-migrations.yml` and `prod-db-031-044.yml`).
- **PD-01 Conclusion:** **`FAIL` (BLOCKED — live read-only catalogue audit required before proceeding to PD-11 / PD-12 / PD-13 / production apply)**

> No migrations were applied, repaired, or registered. No database records, schema, permissions, extensions, or hosting variables were changed. No commits, pushes, merges, or deployments were performed.

---

## 1. Authoritative Migration Tracking Mechanism

Vocabist does **not** use a `schema_migrations` or migration-history table. Schema state is tracked by **object-level catalogue introspection** and SHA-256 pinning:

1. `backend/migrations/staging_audit.sql` — prints `fp|...` catalogue fingerprints (read-only).
2. `backend/tools/classify_migrations.py` — compares fingerprints against repository SQL files.
   - **Gap identified:** `IN_SCOPE` is currently `tuple(f"{n:03d}" for n in range(10, 25))` (`010`–`024` only). Migrations **`025`–`047` are not yet registered** in `classify_migrations.py`.
3. `backend/tools/prod_migrate_reviewed.sha256` — SHA-256 pinning for reviewed production migrations (does not yet include `045`–`047`).
4. Per-migration verification scripts under `backend/migrations/verify/031_...` through `047_...`.
5. Manual protected workflows (`environment: vocabist-production-db`):
   - `.github/workflows/prod-db-migrations.yml` (`m027`, `m029`, `m030`, `audit`, `ai-audit`, `jobs-audit`)
   - `.github/workflows/prod-db-031-044.yml` (`precheck`, `apply-xp-043-044`, `apply-031-042`)

---

## 2. Migration Status Matrix (025–044)

Because direct read-only DB access is unavailable in this VM, statuses below reflect **only** verified GitHub Actions production run logs (never assumptions or local DB state):

| Migration | File | Status | Evidence (GitHub Actions Run) | Notes |
|---|---|---|---|---|
| **025** | `025_user_avatars.sql` | **UNVERIFIED** | No standalone `m025` run in recent workflow list | Requires live read-only catalogue check |
| **026** | `026_scenario_categories.sql` | **UNVERIFIED** | Referenced in `prod-db-031-044.yml` precheck, no standalone apply log inspected | Requires live read-only catalogue check |
| **027** | `027_ai_generation_jobs.sql` | **APPLIED** (historical run) | `prod-db-migrations.yml` run `48749705200` (`stage=m027`, `success`, `2026-12-11`) | Live schema drift not re-queried today |
| **028** | `028_word_key_repairs.sql` | **UNVERIFIED** | Referenced in `prod-db-031-044.yml` precheck, no standalone apply log inspected | Requires live read-only catalogue check |
| **029** | `029_ai_operational_state.sql` | **APPLIED** (historical run) | `prod-db-migrations.yml` run `49000139526` (`stage=m029`, `success`, `2026-12-12`) | Live schema drift not re-queried today |
| **030** | `030_content_collections_listening_drills.sql` | **APPLIED** (historical run) | `prod-db-migrations.yml` run `49506830316` (`stage=m030`, `success`, `2026-12-15`) | Live content audit `53164666344` also confirmed `pronunciation_drills` + `content_audit_log` exist |
| **031** | `031_security_and_email_verification.sql` | **APPLIED** | `prod-db-031-044.yml` run `53163388906` (`stage=apply-031-042`, `success`, `2027-01-01`) | `M031_FUNCTIONAL_OK` |
| **032** | `032_tts_cache_r2.sql` | **APPLIED** | Run `53163388906` (`success`, `2027-01-01`) | `M032_FUNCTIONAL_OK` |
| **033** | `033_adaptive_vocabulary_intelligence.sql` | **APPLIED** | Run `53163388906` (`success`, `2027-01-01`) | `033_functional_check.sql` ran, exit 0 |
| **034** | `034_exam_vocabulary_intelligence.sql` | **APPLIED** | Run `53163388906` (`success`, `2027-01-01`) | `034_functional_check.sql` ran, exit 0 |
| **035** | `035_indian_exam_sources_and_review.sql` | **APPLIED** | Run `53163388906` (`success`, `2027-01-01`) | `035_functional_check.sql` ran, exit 0 |
| **036** | `036_raman_conversations.sql` | **APPLIED** | Run `53163388906` (`success`, `2027-01-01`) | `036_functional_check.sql` ran, exit 0 |
| **037** | `037_vocabist_games.sql` | **APPLIED** | Run `53163388906` (`success`, `2027-01-01`) | `037_functional_check.sql` ran, exit 0 |
| **038** | `038_games_persistence_hardening.sql` | **APPLIED** | Run `53163388906` (`success`, `2027-01-01`) | `038_functional_check.sql` ran, exit 0 |
| **039** | `039_personal_vocabulary_ecosystem.sql` | **APPLIED** | Run `53163388906` (`success`, `2027-01-01`) | `039_functional_check.sql` ran, exit 0 |
| **040** | `040_offline_learning_sync.sql` | **APPLIED** | Run `53163388906` (`success`, `2027-01-01`) | `040_functional_check.sql` ran, exit 0 |
| **041** | `041_social_learning_communities.sql` | **APPLIED** | Run `53163388906` (`success`, `2027-01-01`) | Applied (most relations printed `already exists, skipping`; `social_challenges`, `social_notifications`, `social_moderation_audit`, and indexes created) + `041_functional_check.sql` ran, exit 0 |
| **042** | `042_games_expansion.sql` | **APPLIED** | Run `53163388906` (`success`, `2027-01-01`) | `042_functional_check.sql` ran, exit 0; note `NOTICE: constraint "..._game_id_check" does not exist, skipping` before adding the 9-game CHECK constraints |
| **043** | `043_harden_increment_user_xp.sql` | **APPLIED** | `prod-db-031-044.yml` run `52461094065` (`stage=apply-xp-043-044`, `success`, `2026-12-29`) & re-verified in `53163388906` | `increment_user_xp`: `prosecdef=t`, `search_path=pg_catalog`, `postgres,service_role` only; XP baseline unchanged |
| **044** | `044_durable_xp_idempotency.sql` | **APPLIED** | Run `52461094065` (`success`, `2026-12-29`) & re-verified in `53163388906` | `award_xp_idempotent`: `prosecdef=t`, `search_path=pg_catalog`, `postgres,service_role` only; XP baseline unchanged (`134,1513,108,1513`) |

### Schema / Security Evidence Highlights
- **041 observation (minor, worth confirming live):** Run `53163388906` logged `already exists, skipping` for most `041` tables, meaning a prior partial run had created some `041` relations earlier. Confirm all `041` RLS policies, indexes, and constraints exist via live catalogue query.
- **042 observation (expected):** Run `53163388906` logged `constraint "..._game_id_check" does not exist, skipping` on `game_sessions`, `social_challenges`, and `game_daily_challenges` before adding the new 9-game CHECK constraints.
- **XP / FSRS integrity:** Baseline remained identical before and after `043`/`044` (`132,1407,106,1407` on `2026-12-29`) and before and after `031`–`042` (`134,1513,108,1513` on `2027-01-01`).

---

## 3. Migrations 045, 046, and 047 — Dependencies, Objects & Risks

All three migrations exist on `origin/main` (`f3a8423`) under `backend/migrations/proposed/` with matching rollback scripts and `verify/*_functional_check.sql` scripts. None have been approved, registered in `prod_migrate_reviewed.sha256`, or applied to production.

| Migration | Creates | Stated Dependencies | Live Dependency Status | Key Risks / Notes |
|---|---|---|---|---|
| **045** (`045_admin_security_foundation.sql`) | `public.admin_action_log` (append-only trigger), step-up grants table, `public.admin_audit_unified` view | `003` (`users`, `user_sessions`), `016` (`entitlement_audit_log`), `018` (`content_audit_log`); optionally reads `029` (`ai_settings_audit`) & `041` (`social_moderation_audit`) if present | `029` & `041` applied per workflow logs; `003`/`016`/`018` require fresh live check | **Safe/additive** design. Unified view skips missing optional audit tables. Deploying backend #58+ enforces fail-closed `ADMIN_ROLES` before 045 is needed. |
| **046** (`046_admin_platform.sql`) | `public.platform_flags` (CHECK blocks protected keys), `public.announcements`, `public.support_cases`, `public.support_case_notes` (append-only trigger), `public.admin_metrics(p_from, p_to)` | `003`, `004`, `006`, `017` (`first_mastered_at`), `045` (`admin_action_log`) | `045` not yet applied; `003`/`004`/`006`/`017` require fresh live check | **Safe/additive** design. `admin_metrics` is `SECURITY INVOKER`, `EXECUTE` for `service_role` only. Must apply **after** `045`. |
| **047** (`047_admin_roles_and_exam_review.sql`) | `public.admin_role_assignments` (CHECK forbids `super_admin`), `public.exam_review_decisions`, `public.exam_review_events` (append-only trigger) | `003` (`users`), `045` (`admin_action_log`) | `045` not yet applied; `003` requires fresh live check | **Safe/additive** design. In-app roles are inert unless `ADMIN_IN_APP_ROLES=true` (keep off until owner approves D-16). Must apply **after** `045`. |

**Rollback safety:** All three rollbacks rename evidence tables (`_rolled_back_045`, `_rolled_back_046`, `_rolled_back_047`) instead of dropping data.

---

## 4. Unresolved Blockers

1. **No direct read-only production DB access in this VM** — live catalogue verification of `003`/`004`/`006`/`016`/`017`/`018`, `025`/`026`/`028`, `041` RLS/constraints, and confirmation that `045`–`047` objects are currently **absent** in production could **not** be executed here.
2. **`classify_migrations.py` coverage gap** — `IN_SCOPE` only covers `010`–`024`; `025`–`047` are not yet classified automatically.
3. **`prod_migrate_reviewed.sha256` & workflow registration (PD-13)** — `045`–`047` are not yet pinned or wired into a gated production workflow stage.
4. **No live `staging_audit.sql` output from current `f3a8423` state** — required before declaring PD-01 `PASS`.

---

## 5. Required Owner Action to Complete PD-01 (Read-Only)

Run one of the following read-only paths and record the output:

1. **GitHub Actions (recommended, protected environment):**
   - Dispatch **Production database migrations (manual)** (`prod-db-migrations.yml`) with `stage = audit` and `stage = ai-audit`.
   - Dispatch **Production migrations 031-044** (`prod-db-031-044.yml`) with `stage = precheck`.
2. **Direct read-only `psql` (from an approved workstation with `AUDIT_DB_URL`):**
   ```bash
   psql "$AUDIT_DB_URL" -X -v ON_ERROR_STOP=1 -f backend/migrations/staging_audit.sql > audit.txt
   python backend/tools/classify_migrations.py audit.txt --json
   ```
   And explicitly confirm presence of `025`, `026`, `028` objects, `041` RLS policies, and absence of `045`–`047` objects (`admin_action_log`, `platform_flags`, `announcements`, `support_cases`, `support_case_notes`, `admin_role_assignments`, `exam_review_decisions`, `exam_review_events`).

---

## 6. Conclusion

**PD-01: `FAIL` (INCOMPLETE / BLOCKED on live read-only catalogue access in this VM).**

- Historical owner-approved GitHub Actions evidence strongly indicates `027`, `029`, `030`, and `031`–`044` are **APPLIED** (with XP baseline and hardened RPCs intact).
- `025`, `026`, and `028` remain **UNVERIFIED**, and absence of `045`–`047` has not been re-confirmed by a fresh live catalogue query.
- **Do not proceed to PD-11, PD-12, PD-13, or any production migration** until a fresh read-only production audit confirms every `025`–`044` object and confirms `045`–`047` are absent.
