# Vocabist — Supabase SQL Migrations

## Overview

These versioned SQL files define the complete PostgreSQL schema for the Vocabist
application, designed to faithfully represent the existing MongoDB data model.

**Current status:** Schema design complete. Data migration NOT yet started.
**Active database:** MongoDB (unchanged). Supabase is the migration target.

---

## File Order (run in sequence)

| File | Tables Created | MongoDB Source |
|------|---------------|----------------|
| `001_create_reference_tables.sql` | topics, exams, articles | db.topics (6), db.exams (6), db.articles (4) |
| `002_create_word_tables.sql` | words | db.words (231) |
| `003_create_user_tables.sql` | users, user_sessions, profiles, subscriptions | db.users (16), db.user_sessions (17), db.profiles (11), db.subscriptions (2) |
| `004_create_progress_tables.sql` | user_word_progress, saved_words, study_sessions | db.user_word_progress (7), db.saved_words (2), db.study_sessions (3) |
| `005_create_ai_and_tts_tables.sql` | ai_coach_content, ai_coach_usage, tts_cache | db.ai_coach_content (4), db.ai_coach_usage (4), db.tts_cache (1) |
| `006_create_analytics_table.sql` | analytics_events | db.analytics_events (63) |
| `007_create_indexes_and_constraints.sql` | All indexes + updated_at trigger | — |
| `010_password_reset_tokens.sql` | password_reset_tokens (additive) | — |
| `011_profile_preferences.sql` | profiles.preferences JSONB (additive, default `{}`) | — |
| `012_atomic_new_word_allowance.sql` | user_word_progress.first_learning_day DATE (additive, backfilled where NULL), two indexes, `public.start_new_word()` (atomic daily new-word allowance) | — |
| `013_atomic_answers_xp_and_daily_plans.sql` | Unique attempt ids for ledger answer events, one daily plan per (user, day), `public.record_answer()` (answer + XP in one transaction), `public.get_or_create_daily_plan()` (additive; stops if existing plans already collide) | — |
| `014_atomic_session_completion.sql` | One stored completion per (user, session id), `public.complete_session()` (streak, study_sessions row and completion event in one transaction; additive; historical duplicates reported, kept) | — |
| `015_universal_learning_continuity.sql` | learning_sessions (resumable practice sessions: question snapshot, answered/skipped items, status, revision) and six functions wrapping record_answer / complete_session (additive) | — |
| `016_entitlement_security.sql` | users.pro_until, entitlement_grants, billing_events (provider event de-duplication), entitlement_audit_log, `admin_grant_entitlement` / `admin_revoke_entitlement` / `apply_provider_entitlement` / `refresh_user_entitlement` (service_role only; legacy Pro kept). See docs/SUBSCRIPTIONS.md | — |
| `017_fsrs_review_state.sql` | user_word_progress FSRS-6 columns (srs_*, scheduler_version, skills, first_mastered_at) with a backfill that keeps every due date, all-status due index, `record_answer` replaced with the same signature, `review_queue` / `review_counts` / `fsrs_retrievability`. See docs/SMART_REVIEW.md | — |
| `018_vocabulary_content_enrichment.sql` | words.collocations, content_audit_log, `set_word_status` (status change + audit row in one transaction). No word changes status. See docs/CONTENT_QUALITY.md | — |
| `019_rls_baseline.sql` | RLS and no client-role privileges on every application table; fixed search_path for two helpers. See docs/SUPABASE_SECURITY_VERIFICATION.md | — |
| `020_hash_session_tokens.sql` | Hashes remaining raw session tokens. Run only after the API with session hashing is live. See docs/SESSION_TOKEN_SECURITY.md | — |
| `021_content_model_and_reading.sql` | words.register / grammar_patterns / domains / reviewed_by / reviewed_at; articles.status (existing rows stay PUBLISHED), provenance, questions, key_expressions, vocabulary, reviewer fields; `set_word_status` replaced with the same signature (records the reviewer on publish); `set_article_status` (service_role only). Additive. Run before the API that reads `articles.status`. See docs/LEARNING_PLATFORM.md | — |
| `022_learning_paths_and_scenarios.sql` | learning_paths, scenarios (RLS, service_role only), `create_learning_path` / `set_learning_path_status` / `set_scenario_status`. Additive. Run before the API that serves /paths and /scenarios. See docs/PHASE_5_RELEASE_CHECKLIST.md | — |
| `023_expressions_and_comparisons.sql` | words.entry_type + phrasal / literal_meaning / regional_notes / dialogue / practice_items; word_comparisons (RLS, service_role only) and `set_comparison_status`; scenarios.response_tasks and the meeting_people category. Additive. See docs/PHASE_6_RELEASE_CHECKLIST.md | — |
| `024_content_prereviews.sql` | content_prereviews (NVIDIA editorial pre-reviews stored apart from content; RLS, service_role SELECT/INSERT only, one row per subject + content hash + prompt version). Additive; changes no existing row. Run before the API that serves /api/admin/prereview/*. See docs/PHASE_7_1_COMPLETION_REPORT.md | — |

**Proposed, not in the reviewed production sequence (AI generation):**
`proposed/027_ai_generation_jobs.sql` (durable admin generation jobs: `ai_generation_jobs` + six
`ai_job_*` functions for atomic claims, leases and versioned updates; RLS, service_role only;
additive) with `proposed/027_ai_generation_jobs_rollback.sql` (drops the functions, keeps the rows
in a renamed table). Until 027 is applied the API keeps job files on the instance. After applying
it, import those files with `POST /api/admin/ai/jobs/import-legacy` (dry run first).
`proposed/028_word_key_repairs.sql` (backup table for `tools/word_key_repair.py`, which repairs
headwords / canonical keys damaged by the pre-Unicode normalisation; audit is read-only, apply and
rollback need confirmation phrases) with its rollback. CI applies all four in
`tests/test_pg_generation_jobs.py`. See docs/product/VOCAB_GENERATION_FIX.md.

**Proposed, not in the reviewed production sequence:** `proposed/025_user_avatars.sql` (profile
photos: one row per account, RLS, service_role only, ON DELETE CASCADE). Additive. Needs owner
approval; then run it once in the Supabase SQL editor (one transaction). Until then the photo
routes answer 503 and the app shows initials. It is kept in `proposed/` so that
`tools/classify_migrations.py` and `tools/prod_migrate.py` (and their reviewed hash list) are
unchanged; to adopt it, move it next to 024 and add it to those tools. CI applies it in
`tests/test_pg_avatars.py`.

**Proposed, not in the reviewed production sequence (Admin 2.0, docs/ADMIN_2_0_AUDIT_AND_BLUEPRINT.md):**
`proposed/045_admin_security_foundation.sql` creates `admin_action_log` (append-only: a trigger refuses
UPDATE, DELETE and TRUNCATE; service_role SELECT and INSERT only), `admin_step_up_grants` (one grant per session,
at most 10 minutes, ON DELETE CASCADE from `user_sessions`) and the read view `admin_audit_unified` (only audit
tables that exist are included). Additive; depends on 003, 016 and 018. Rollback:
`proposed/045_admin_security_foundation_rollback.sql` drops the grants and the view and keeps the log as
`admin_action_log_rolled_back_045`. Verify: `verify/045_functional_check.sql` (runs in a transaction that is
rolled back). CI: `tests/test_pg_admin2_schema.py`. Until 045 is applied, Admin 2.0 refuses sensitive actions
that need the audit log or step-up (503) and logs the rest. **Not applied anywhere**; applying it needs PD-01
(read-only verification of 025-044), a backup, a staging rehearsal and owner approval.

`proposed/046_admin_platform.sql` (needs 045) creates `platform_flags` (a CHECK refuses names of protected areas:
XP, FSRS, entitlements, TTS, Lightning/Bolt, routing, budgets, roles), `announcements`, `support_cases`,
`support_case_notes` (append-only) and `admin_metrics(date, date)` (aggregate counts from existing tables; service_role
only). Rollback drops the function and the flags (flags fall back to their code defaults) and keeps announcements and
support notes under a `_rolled_back_046` suffix. Verify: `verify/046_functional_check.sql`. CI:
`tests/test_pg_admin2_platform.py` (metrics checked against hand-computed values). **Not applied anywhere.**

`proposed/047_admin_roles_and_exam_review.sql` (needs 003 and 045) creates `admin_role_assignments` (in-app roles;
a CHECK refuses `super_admin`, unknown roles and self-assignment; read by the API only when `ADMIN_IN_APP_ROLES=true`),
`exam_review_decisions` (current decision per exam dataset item, bound to its content hash; the same approval CHECKs
as 035) and `exam_review_events` (append-only). service_role only. Rollback drops the assignments and decisions
(both are re-derivable; every change is in `admin_action_log`) and keeps the events as `exam_review_events_rolled_back_047`.
Verify: `verify/047_functional_check.sql`. CI: `tests/test_pg_admin2_completion.py` and the e2e job. **Not applied
anywhere.**

---

## How to Run

### Option A — Supabase Dashboard (Recommended for this environment)

1. Open your project at https://app.supabase.com
2. Navigate to **SQL Editor** (left sidebar)
3. Open each file in numbered order (001 → 007)
4. Click **Run** for each file
5. Verify the output panel shows no errors

### Option B — psql (direct database access)

Never write the connection string into a file in this repository. Copy it from
Supabase Dashboard -> **Connect** (or Project Settings -> Database) and keep it in
your shell environment only:

```bash
# Set in your shell (not in a committed file). URL-encode special characters in
# the password (for example @ becomes %40).
export SUPABASE_DB_URL='postgresql://<DB_USER>:<DB_PASSWORD>@<DB_HOST>:<DB_PORT>/<DB_NAME>'

# 020 is not in this loop: run it only after the matching API is live.
for n in 001 002 003 004 005 006 007 008 009 010 011 012 013 014 015 016 017 018 019 021 022 023 024; do
  echo "Running migration ${n}..."
  psql "$SUPABASE_DB_URL" -f ${n}_*.sql
done
unset SUPABASE_DB_URL
```

---

## Safety Guarantees

- Every `CREATE TABLE` uses `IF NOT EXISTS` — safe to re-run
- Every `CREATE INDEX` uses `IF NOT EXISTS` — safe to re-run
- No `DROP`, `TRUNCATE`, or `DELETE` statements anywhere
- No data modification (INSERT/UPDATE) in any migration file, except 012, which only fills its own
  new column where it is NULL (re-running changes nothing)
- Foreign keys reference only stable natural PKs (no UUIDs invented)

---

## SUPABASE_DB_URL

`migrations/enable_rls.py` is the only code that reads a database connection
string, from the `SUPABASE_DB_URL` environment variable. The running API does not
use it: it connects over HTTPS with `SUPABASE_URL` and `SUPABASE_SERVICE_ROLE_KEY`.

If the password contains characters such as `@`, `:` or `/`, URL-encode it when
building the URL:

```python
import os, urllib.parse
password = os.environ["DB_PASSWORD"]          # from your shell, never from a file
encoded = urllib.parse.quote(password, safe="")
url = f"postgresql://<DB_USER>:{encoded}@<DB_HOST>:<DB_PORT>/<DB_NAME>"
```

See `docs/SECRETS.md` for where each credential lives.

---

## Connectivity Summary (from this Kubernetes environment)

| Method | Status | Notes |
|--------|--------|-------|
| Supabase REST API (HTTPS/443) | ✅ CONNECTED | Primary method for all app data operations |
| Supabase Pooler host (TCP) | ✅ HOST RESOLVES | Auth error indicates password issue; use Dashboard |
| Direct DB host (port 5432) | ❌ DNS BLOCKED | Kubernetes network policy; use Dashboard SQL Editor |

---

## Pending Stages (DO NOT START until each is approved)

- **Stage 2:** Data migration scripts (MongoDB → Supabase COPY)
- **Stage 3:** Dual-write / application code switchover
- **Stage 4:** Auth migration (custom sessions → Supabase Auth)
- **Stage 5:** MongoDB decommission
