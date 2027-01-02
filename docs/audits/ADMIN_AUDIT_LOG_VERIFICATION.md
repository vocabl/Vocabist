# Vocabist — Admin Audit Log & Mobile/Web Parity Verification

- **Audit date (UTC):** `2027-01-02`
- **Repository baseline:** `origin/main` `0ea95fb` (Migrations `045`–`047` applied & verified: `M045_FUNCTIONAL_OK`, `M046_FUNCTIONAL_OK`, `M047_FUNCTIONAL_OK`)
- **Verification mode:** Static code audit + migration SQL verification + CI PG16/PG17 verification (`53278418963`). Zero production writes executed.

---

## 1. Database-Level Append-Only Integrity (Strong)

- **`public.admin_action_log` (`045`):** `BEFORE UPDATE OR DELETE` + `BEFORE TRUNCATE` triggers raising `42501`; RLS enabled; `service_role` has **`SELECT, INSERT` only**; canonical `content_hash` (`ah1:<sha256>`); 16 KB JSONB limits.
- **`public.admin_step_up_grants` (`045`):** Session-bound (`ON DELETE CASCADE`), max 10 min TTL `CHECK`.
- **`public.admin_audit_unified` (`045`):** `security_invoker = true` view unioning `admin_action_log`, `content_audit_log` (`018`), `entitlement_audit_log` (`016`), and optionally `ai_settings_audit` (`029`) & `social_moderation_audit` (`041`).
- **`public.support_case_notes` (`046`):** Append-only trigger (cascade delete only when `pg_trigger_depth() > 1`).
- **`public.exam_review_events` (`047`):** Append-only `UPDATE`/`DELETE`/`TRUNCATE` triggers; `service_role` has `SELECT, INSERT` only.
- **Store redaction:** `SupabaseAdminStore` redacts secret keys via `scrub()` and caps JSONB at `8,192` bytes.

---

## 2. Audit Log Findings & Subtle Defects

| ID | Severity | Finding | Location |
|---|---|---|---|
| **AUD-01** | **HIGH** | **Premature `succeeded` audit on support case notes:** `add_note` writes `audit_required(..., result="succeeded")` **before** `store.add_note(...)` executes — if the DB insert fails, a false `succeeded` row remains in `admin_action_log`. | `backend/admin_platform.py:406-408` |
| **AUD-02** | **MEDIUM** | **Unhandled HTTP `500` on protected AI audit failure:** `admin_routes.py` calls `_admin_audit(request, required=True, ...)` directly instead of `_audit_required(...)`. It still **fails closed** (mutation blocked), but `AdminStoreUnavailable` escapes as `500` instead of `503 audit_unavailable`. | `backend/admin_routes.py:689, 751, 918` |
| **AUD-03** | **MEDIUM** | **Missing outcome rows on platform mutations:** `open_case`, `case_status`, `put_flag`, `create_announcement`, and announcement `_transition` record only `requested` (no follow-up `succeeded`/`failed` row). | `backend/admin_platform.py:379, 426, 471, 535, 558` |
| **AUD-04** | **MEDIUM** | **Pagination skew for non-`super_admin` audit queries:** `GET /api/admin/audit` filters `admin` rows by domain **after** fetching `limit` rows from DB, so pages can return fewer than `limit` entries (or empty pages). | `backend/admin_platform.py:744-745` |
| **AUD-05** | **LOW** | **Non-protected AI config changes bypass `admin_action_log`:** `put_budget`, non-protected `toggle_model`/`put_routing`, and `monitor_put_settings` write to `ai_settings_audit` (`029`) + Python logs only (still visible in `admin_audit_unified`). | `backend/admin_routes.py:677, 721, 809, 899, 914` |
| **AUD-06** | **LOW** | **Fail-open role snapshot/change audit:** `roles.changed` and `roles.snapshot` use `required=False` (log-only fallback if DB table unavailable). | `backend/admin_routes.py:273, 276` |

---

## 3. Admin Web vs Expo Mobile Parity & OTA / APK Verdict

- **Admin Web (`apps/admin-web`, 21 nav routes):** Full Admin 2.0 console (Overview, Analytics, Users, Support, Subscriptions, Vocabulary, Collections, Confused words, Real-world English, Listening, Listen & Repeat, Exams, Generation jobs, Games, Announcements, AI platform, Feature flags, Health, Settings, Audit log, Admins & roles) + step-up re-auth.
- **Expo Mobile (`frontend/app/admin/index.tsx`, 16 nav routes):** Vocabulary & AI monitoring/ops subset. Intentionally web-only: Users, Support, Subscriptions/Entitlements, Exams review, Games management, Announcements, Feature flags, Audit log, Admins & roles, Settings, and step-up.
- **Permissions:** Both respect backend 3-layer fail-closed RBAC (`GET /api/admin/me`); admin-route `401` never logs out ordinary learners (`tests/admin2-mobile.test.mjs`: `6/6` pass).
- **OTA / APK Verdict (`frontend/app.json`, `frontend/eas.json`, `frontend/package.json`):**
  - **`expo-updates` is NOT installed.**
  - No `updates` block (`url`, `checkAutomatically`) in `frontend/app.json`.
  - No `channel` property on any build profile in `frontend/eas.json`.
  - **Result:** **YES — any mobile change currently requires a new Android APK.** (No mobile change is required for the current backend/Admin Web deployment.) Enabling OTA in the future requires installing `expo-updates`, adding `updates.url` and `eas.json` channels, and shipping one baseline native build.
