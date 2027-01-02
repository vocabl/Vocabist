# Vocabist Admin Panel audit and Admin 2.0 blueprint

| | |
|---|---|
| **Status** | **Awaiting final implementation review.** D-01 to D-07 are owner decisions approved earlier (§D.1). D-08 to D-16 are derived design decisions (§D.2); they need owner validation wherever they add a security or operational choice. OI-01 to OI-06 are open items (§D.3): their recommended defaults are implemented in PRs #58–#61 but are **not owner-approved**. Implementation PRs are open for review; **nothing is merged, deployed or applied to production**. |
| **Revision** | 5: completion state (PR #61 on top of #58–#60): Google sign-in and step-up in the admin web, in-app role management (SC-08), persisted exam review (SC-07), Raman conversation-level counts with complementary suppression, browser verification; migration 047; status labels made explicit. Revision 4 recorded the implementation review state; revision 3 corrected approval boundaries; revision 2 added the owner decisions; revision 1 was the read-only audit. |
| **Audited code** | `vocabl/Vocabist` `main` at `d650ad2` (merge of PR #56) |
| **Primary console** | `apps/admin-web` (Next.js) |
| **Companion** | Expo mobile admin (`frontend/app/admin`), for quick operations |

**This document changes nothing at runtime.** It adds no code, configuration, migration or deployment. It does not alter:
- production data, XP rules, FSRS-6 scheduling or subscription entitlements;
- NVIDIA Nemotron Lightning or Bolt, or AI routing;
- `CONTENT_AUDIO_TTS` (stays off);
- Raman conversations, which stay private.

Approving this document does not approve any implementation, migration, deployment or production operation. Every later implementation step needs its own pull request and owner review. Production migrations additionally need the read-only verification in §4 and the reviewed workflow described in D-14, §10 and §12.3, with owner approval for each production apply.

**How this document is organised**

| Part | Content |
|---|---|
| I | Decision register: owner decisions, derived design decisions, open items |
| II | Audit findings: inventory, missing capabilities, security gaps. Preserved from revision 1, with evidence. |
| III | Production dependencies and migration state (§4) |
| IV | Blueprint: immediate security fixes (§5), kept separate from new features (§6–§12) |
| Appendices | A evidence and test results · B guardrails · C change log |

**Status labels**

| Label | Meaning |
|---|---|
| **Existing** | Backend endpoint and at least one UI are implemented and enforce permissions on the server. |
| **Partial** | Some layers exist (for example a backend endpoint with no UI, data kept in memory only, or logic that does not persist). |
| **Missing** | No implementation found. |

---

# Implementation status (revision 5)

Labels: **IMPLEMENTED** (code written) · **AUTOMATED-TESTED** (unit, UI, PostgreSQL or API e2e tests pass locally and, where noted, in CI) · **BROWSER-VERIFIED** (exercised in Chromium against a local throwaway full stack: Next.js production build, real API, PostgreSQL 16, PostgREST) · **DEVICE-VERIFIED** (on a physical phone) · **READY-FOR-REVIEW** (in an open PR) · **BLOCKED** · **NOT-STARTED**. Nothing is merged, deployed or applied to production. No physical device was used: nothing is DEVICE-VERIFIED.

| Item | PR | Status |
|---|---|---|
| Track A SEC-01 to SEC-13 | #58 | IMPLEMENTED · AUTOMATED-TESTED · READY-FOR-REVIEW; browser-verified where they have UI (role gating, step-up, learner refusal) |
| Fail-closed roles (D-08), route manifest, 12-hour admin session (OI-04) | #58 | IMPLEMENTED · AUTOMATED-TESTED · BROWSER-VERIFIED (four roles) · READY-FOR-REVIEW |
| Password step-up (D-04, D-09) | #58 | IMPLEMENTED · AUTOMATED-TESTED · BROWSER-VERIFIED · READY-FOR-REVIEW |
| Google step-up and Google console sign-in (OI-01) | #58 backend, #61 single-use nonce, sign-in route and web UI | IMPLEMENTED · AUTOMATED-TESTED (forged, wrong-audience, wrong-subject, stale, replayed tokens) · READY-FOR-REVIEW. BROWSER-VERIFIED only as far as Google's button loading under the CSP with `same-origin-allow-popups`; **a real Google account sign-in was not possible here** (needs the owner's verified OAuth client with Session age claims) |
| Admin action log, role-change observation (D-10), migration 045 | #58 | IMPLEMENTED · AUTOMATED-TESTED (PostgreSQL 16 locally, 16 and 17 in CI) · READY-FOR-REVIEW · BLOCKED for production (PD-01, PD-11–PD-13) |
| Protected models (D-11, OI-02) | #58 | IMPLEMENTED · AUTOMATED-TESTED · READY-FOR-REVIEW |
| Platform API and migration 046 (metrics, users, support, billing visibility, flags, announcements, games, audit viewer) | #59 | IMPLEMENTED · AUTOMATED-TESTED · BROWSER-VERIFIED · READY-FOR-REVIEW · 046 BLOCKED for production |
| Admin-web console pages | #60, fixes in #61 | IMPLEMENTED · AUTOMATED-TESTED (unit, UI, axe) · BROWSER-VERIFIED (21 routes desktop, 6 routes at 390 px) · READY-FOR-REVIEW |
| In-app role management (SC-08, D-16), migration 047 | #61 | IMPLEMENTED · AUTOMATED-TESTED (incl. API e2e through PostgREST) · BROWSER-VERIFIED · READY-FOR-REVIEW · off by default (`ADMIN_IN_APP_ROLES`) · 047 BLOCKED for production |
| Persisted exam review (SC-07, D-15), migration 047 | #61 | IMPLEMENTED · AUTOMATED-TESTED (incl. API e2e) · BROWSER-VERIFIED · READY-FOR-REVIEW. Publishing persisted approvals to learners: NOT-STARTED (owner decision D-15) |
| Raman aggregates (D-12) | #59, #61 | IMPLEMENTED · AUTOMATED-TESTED · BROWSER-VERIFIED · READY-FOR-REVIEW. Per-turn aggregates: BLOCKED (Raman privacy review) |
| Moderation `restrict` (SC-06, OI-06) | #58 | Refusal IMPLEMENTED and AUTOMATED-TESTED. A real restriction: NOT-STARTED on purpose (no approved user-impact model, enforcement or expiry; see OI-06) |
| Expo admin gating (D-02) | #58 | IMPLEMENTED · AUTOMATED-TESTED · not device-verified |
| Production workflow stages for 045–047 (PD-13) | — | NOT-STARTED: a reviewed CI/CD change for the owner |

**Production blockers:** PD-01 (read-only verification of 025–044), PD-11 to PD-13 for 045, 046 and 047, PD-15 (super-admin bootstrap before the #58 backend reaches production), PD-14 (backend before admin web).

---

# Part I. Decision register

**Approval status of each part**

| Part | Status | Meaning |
|---|---|---|
| §D.1, D-01 to D-07 | **Owner-approved decisions** | Decided by the owner. The **Decision** column records the decision. The **Consequence** column is the author's interpretation of it and is reviewed with the rest of this blueprint. |
| §D.2, D-08 to D-16 | **Derived design decisions (need validation)** | Written by the author to carry out §D.1 and implemented in #58–#61. **Not owner-approved.** Each one that adds a security or operational choice (D-08 fail-closed roles, D-09 grant rules, D-10 role-change audit, D-11 protected models, D-12 Raman counts, D-15 exam review that does not publish, D-16 in-app roles) needs the owner's validation before the PRs are merged. |
| §D.3, OI-01 to OI-06 | **Open: recommended defaults, awaiting explicit owner confirmation** | Each has a recommended default, implemented in #58–#60 so it can be reviewed in code. **No default is approved** until the owner confirms it; if the owner chooses otherwise, the code changes before merge. |

## D.1 Owner decisions (owner-approved)

| ID | Decision | Consequence for this blueprint | Where |
|---|---|---|---|
| **D-01** | Admin web (Next.js) becomes the primary administrative console. | All new Admin 2.0 screens are built in `apps/admin-web`. It reaches parity with the mobile admin for content, pipeline and AI operations (Phase P5), and the web AI routing view becomes editable. | §6, §11 P5 |
| **D-02** | The existing Expo mobile admin remains available for quick mobile operations. | The Expo/React Native/TypeScript mobile admin is kept. It keeps its existing screens (§6), gets permission-aware menus (P1) and accessibility labels (P8), and gets no new large modules. Actions that require re-authentication (D-04) are offered in the web UI only. The backend enforces step-up for every client, so neither the mobile admin nor a direct API call can bypass it (§8.1). | §6, §9, §11 |
| **D-03** | Implement all eight proposed roles, enforced on the backend. | The roles are `super_admin`, `platform_ops`, `content_publisher`, `content_editor`, `support`, `billing_admin`, `moderator` and `analyst`. Every `/api/admin` route declares one permission, checked by `require_permission`. The UI only hides what the backend refuses anyway. | §9, §11 P1 |
| **D-04** | Password re-authentication for Pro grants and revocations, password reset-link issuance, and sensitive permission changes. | New `POST /api/admin/step-up` checks the admin's current password (or, if OI-01 is confirmed, a fresh Google re-authentication) and opens a 10-minute step-up grant bound to the current session (D-09, proposed schema change SC-03). These permissions require it: `entitlements.grant`, `entitlements.revoke`, `support.reset` and `admins.manage`. The backend enforces it on every request whatever the client (§8.1). For "sensitive permission changes", see D-10: while roles are set in the hosting environment (D-08), the API cannot require step-up for them, and in-app role management, if adopted, requires it. | §8.1, §9, §10 |
| **D-05** | Feature flags and announcements are approved as planned capabilities. | Phase P7 is approved in principle. Its schema changes SC-04 and SC-05 are proposals; each needs owner approval before it is applied (§10). Protected settings can never become flags: FSRS, XP, entitlements, `CONTENT_AUDIO_TTS` and the protection of Lightning and Bolt. | §8.11, §10, §11 P7 |
| **D-06** | Do not expose Raman conversations to administrators. Excluded pending a separate privacy review. | There is no `raman.transcripts` permission and no transcript or message route. Raman monitoring is **aggregate counts only**, with no message text and no user feedback comments. Moving Raman storage to the migration 036 tables is **out of scope**, because it would store transcripts. | §8.8, §9 |
| **D-07** | Verify production migration state read-only. Never assume migrations 025–044 are applied. | Each of 025–044 is treated as **Unverified** until a fresh read-only audit confirms it (production dependency PD-01). Any phase that relies on one of those tables is blocked until then. Historical CI evidence is recorded in §4.2 but is not treated as current state. | §4 |

## D.2 Derived design decisions (proposed by the author; not owner-approved)

| ID | Decision | Reason |
|---|---|---|
| **D-08** | **Fail-closed role assignment from the environment (implemented: `backend/admin_rbac.py`).** Roles come from `ADMIN_ROLES="user_id:role[+role],…"`, keyed by user id. An admin holds a permission only if **both** are true: the account passes `is_admin_user` (email in `ADMIN_EMAILS`, and user id in `ADMIN_USER_IDS` whenever that is set), and `ADMIN_ROLES` gives its user id a role that includes the permission. `ADMIN_USER_IDS` is strongly recommended: readiness reports an incomplete configuration while it is unset or does not list every role holder.<br>**No automatic privilege:** an unset, empty or unparsable `ADMIN_ROLES` grants nothing; an entry with an unknown role, a malformed user id or a duplicate id grants nothing and is reported; there is no implicit `super_admin`.<br>**Diagnostics:** `GET /api/admin/me` shows a role-less admin why access is refused (other admins' ids are shown to super admins only); `GET /api/admin/providers/readiness` lists role, `ADMIN_USER_IDS` and CORS problems as counts and messages, never values; the role map has a fingerprint (`rm1:…`).<br>**Bootstrap and recovery:** §8.1.1 and PD-15. No API route can create or grant a role, so recovery is done in the hosting platform. Keep a second owner-held `super_admin` to avoid a lock-out.<br>Tests: missing, empty, malformed, unknown role, duplicate, no super_admin, unlisted user id, prompt revocation (`tests/test_admin2_foundation.py`). | Keeps the existing custom authentication and the environment allowlist as the root of trust, with no schema change. A missing or broken configuration removes admin access instead of granting full access. |
| **D-09** | **Step-up grants are short-lived and session-bound (implemented: `backend/admin_stepup.py`, migration 045).** A grant belongs to one session (the stored hash of the session token) and lasts at most 10 minutes, never past the 12-hour admin session limit or the session's own expiry. Every protected request re-checks it. A grant is **refused and deleted** when:<br>• the underlying session expires, is revoked or signs out (ON DELETE CASCADE from `user_sessions`);<br>• the password is changed (all the account's grants are deleted, including those of the current session) or reset (every session ends);<br>• a permission is revoked or the role map changes (each grant records the role-map fingerprint and is refused once it differs; permissions are evaluated on every request);<br>• the administrator is disabled or removed (removed from `ADMIN_EMAILS`, `ADMIN_USER_IDS` or `ADMIN_ROLES`: the next request fails the admin check before any grant is read).<br>Failed step-ups have their own rate-limit counters (5 per 15 minutes per admin, 20 per IP), separate from sign-in. | A stolen grant cannot move to another session, and no grant survives an event that should end it. |
| **D-10** | **Role-change audit (implemented: `admin_routes.observe_role_map`, `admin_store`).** While D-08 applies, roles change in the hosting environment, so the API cannot require step-up for them; the hosting platform's access controls and audit log govern those changes.<br>**What is recorded:** on the first admin request of each process after a role-map change, the backend compares the effective map with the last snapshot in `admin_action_log` and writes one `roles.changed` row per affected admin with previous and new roles, detection time, source `environment`, the deployment revision when the platform provides it (`K_REVISION`, `RENDER_GIT_COMMIT`), actor `unknown (environment)`, the configuration fingerprint before and after, and `complete_history: false`. A `roles.snapshot` row keeps the full map.<br>**Integrity:** `admin_action_log` is append-only (a trigger refuses UPDATE, DELETE and TRUNCATE for every role; service_role may only SELECT and INSERT), and each row carries a SHA-256 content hash computed by the API.<br>**Failure behaviour:** role observation is best effort (an unavailable store is logged and retried by the next process). Sensitive actions (grants, step-up, support actions, flags, announcements) write their audit row first and are refused with 503 when that fails.<br>**Limits, stated plainly:** detection cannot name who edited the variable, misses a change reverted between two observations, and records detection time, not change time. **It is not a complete role-change history**; the hosting platform's audit log is the authoritative source for actor and time.<br>**In-app changes (SC-08, D-16)** are different: the API knows the actor. Each one writes a required `admins.roles.update` row before the change (503 if it cannot), with actor, target, previous and new in-app roles, the unchanged environment roles, reason, time and source `api`, then a `succeeded` or `failed` row. | Records every role change the backend can observe, with previous and new assignments, and does not claim more than it can prove. |
| **D-11** | **Protected models (implemented: `backend/ai/protected_models.py`, SEC-08).** `nemotron-lightning` and `nemotron-bolt` are protected in code. `AI_PROTECTED_MODELS` can add models but cannot remove these two, so changing the protection itself is an environment change that can only widen it.<br>**Protected-model changes:** disabling the model, removing it from a routing chain, moving it to a later position, or turning its health monitor off. Each needs the explicit permission `ai.protected` (super_admin only), step-up (OI-02), a reason of 3–500 characters, and a required audit row.<br>**Safe fallback:** the change is refused (409) if any task would be left without an enabled, non-retired, routable, capable, non-quarantined model; routing changes also keep the existing compare-and-swap version.<br>This work **does not change** Lightning or Bolt registry entries, default routing, saved settings or operating state; a snapshot test checks it. | Guards Lightning and Bolt against accidental or malicious change. |
| **D-12** | **Aggregate-only Raman monitoring (implemented: `GET /api/admin/raman/metrics`).** Administrators see feedback counts only (helpful, not helpful, total) from the existing store, with any count from 1 to 9 shown as "<10". No route returns, filters by or stores conversation text, message text, feedback comments, conversation or message ids, or any per-user Raman figure; tests check the response contains none of them.<br>**Not implemented, on purpose:** per-turn aggregate events (`raman_turn`) are not recorded. Recording them is new data collection and waits for the separate Raman privacy review (D-06). Revision 5 adds conversation-level counts from conversation metadata only (total, per mode, distinct learners; no title, text, id or user) and **complementary suppression**: when exactly one count of a group is hidden, a second one is withheld, so the hidden value cannot be recovered by subtraction. The legacy `GET /raman/feedback` uses the same rule. If per-turn events are approved later, props must be closed enumerations only (mode, provider used, fallback and validation codes, model key), grouped by day or longer, suppressed below 10, with no user, conversation or free-text filter and no raw-row export. | Meets D-06. No individual conversation can be reconstructed from, or disclosed by, the admin data. |
| **D-13** | Security fixes (**Track A**, §5) ship before any new feature. They need no schema change and are kept in separate pull requests from new features (**Track B**, §6–§11). | Reduces risk now, and keeps each review small. |
| **D-15** | **Persisted exam review does not publish (implemented: `backend/admin_exam_review.py`, migration 047).** Decisions are made on the versioned dataset the backend ships; the request names an item by fingerprint and a status, and the server takes content, source, source type and licence from its own files only. Approval also needs rights that permit it, a source in the server registry, an official claim only for a source on the issuing authority's domain, and a canonical word id; 047 repeats the rights and source-type rules as CHECKs. Each decision is bound to the item's content hash: if the dataset item changes, the decision stops applying. Learner-facing exam content still shows only what the dataset itself marks approved. Whether persisted approvals should reach learners is an owner decision. 035's tables are not used: their foreign keys (`exams.slug`, `words.id`) do not match the dataset's keys, and 035 is unverified (PD-06). | A real, audited review that cannot publish unreviewed or unlicensed content by itself. |
| **D-16** | **In-app roles are an optional second layer (implemented: `admin_rbac.context_for_async`, migration 047).** Off unless `ADMIN_IN_APP_ROLES=true`. `ADMIN_ROLES` stays the bootstrap and recovery layer and is never written from the app. A super_admin (environment only) may add non-super_admin roles to an account that already passes `is_admin_user`; never super_admin (CHECK and code), never the caller's own roles (CHECK and code), never a super_admin's roles. Step-up, reason and `expected_version` are required. If the store cannot be read, in-app roles grant nothing and environment roles keep working. The role-map version covers both layers, so any change ends every step-up grant, the actor's included. | Lets the owner delegate routine role changes with a full API-side audit, without moving the root of trust out of the environment. |
| **D-14** | Every new migration follows the repository convention: `migrations/proposed/NNN_*.sql`, a rollback file, `migrations/verify/NNN_functional_check.sql`, CI tests on a throwaway PostgreSQL, registration in `tools/classify_migrations.py` and the reviewed production workflow, a backup first, and owner approval for every production apply. | This is how the existing production migrations were applied (`.github/workflows/prod-db-031-044.yml`, `prod-db-migrations.yml`). |

## D.3 Open items (recommended defaults; each needs explicit owner confirmation)

The recommended defaults below are implemented in #58–#60 so they can be reviewed in code. **None of them is owner-approved.** Each keeps its status until the owner confirms it; if the owner decides otherwise, the code is changed before merge.

| ID | Question | Recommended default | Security and operational notes | Implemented in | Status |
|---|---|---|---|---|---|
| **OI-01** | How do Google-only administrators re-authenticate? | Fresh **Google re-authentication** as an alternative to the password; password re-authentication stays for password accounts. Google-only administrators are **not** required to create a password. | The backend verifies the ID token itself and fails closed: **RS256 signature** against Google's published keys (cached one hour); issuer `accounts.google.com`; audience in `GOOGLE_OAUTH_CLIENT_IDS`; expiry; `email_verified`; **subject** equal to the subject linked in `ADMIN_GOOGLE_SUBJECTS="user_id:sub,…"` (no schema change; no link, no Google step-up); email equal to the admin's email; **`auth_time` at most 10 minutes old** (a token without it is refused); and a **nonce bound to the current session** (derived from the session's token hash and a timestamp, valid 10 minutes). Revision 5: each step-up nonce is random and accepted **once** (replay refused as `google_replayed`). The admin web offers Google sign-in (`POST /api/auth/google/admin`: allowlisted admin, linked subject, the site's one-time nonce cookie; never creates an account) and Google step-up, only when `ADMIN_WEB_GOOGLE_CLIENT_ID` is set; the CSP and COOP change only then (section 2.1 of docs/ADMIN_WEB_DEPLOYMENT.md). Google returns `auth_time` only for a published, verified client with Session age claims enabled; without it every Google step-up is refused. | #58 (backend), #61 (nonce, sign-in, web UI) | Recommended default, implemented in #58–#60. Awaiting owner confirmation |
| **OI-02** | Should step-up cover protected models and feature flags? | **Yes**: disabling Lightning or Bolt, removing or demoting them in routing, turning their monitor off (`ai.protected`), and changing a privileged flag (`flags.manage_privileged`). Changing which models are protected is an environment change that can only add models (D-11). | Both permissions belong to `super_admin` only. Non-privileged flags need `flags.manage`, a reason and the current version. | #58, #59 | Recommended default, implemented in #58–#60. Awaiting owner confirmation |
| **OI-03** | Who may publish announcements? | Only `super_admin` and `content_publisher` may schedule or publish. **Separate permissions:** `announcements.read` (list and preview), `announcements.draft` (create and edit drafts; also `content_editor`), `announcements.schedule`, `announcements.publish` (publish, unpublish, archive). `support` and `analyst` get none of them. | Plain text, bounded length, versions, reasons, required audit. Learners see announcements only while the `learner_announcements` flag is on. **No push or email notification exists.** No announcement was published anywhere during this work. | #59, #60 | Recommended default, implemented in #58–#60. Awaiting owner confirmation |
| **OI-04** | Admin session maximum age? | **12 hours** for admin routes only (`ADMIN_SESSION_MAX_HOURS`, bounded 1–168; an invalid value means 12). Learner sessions are unchanged. | After 12 hours admin routes answer 401 `admin_session_expired`; the admin web signs in again; the Expo app never treats an admin-only 401 as a learner sign-out. No idle timeout or MFA is added. | #58 | Recommended default, implemented in #58–#60. Awaiting owner confirmation |
| **OI-05** | Should `support` see billing events? | **Limited, read-only** billing-event metadata for the account being viewed. | **Redaction:** provider, event type, outcome, time and a 12-character SHA-256 reference; never the provider event id, never payment credentials (Vocabist stores none). Entitlement history for support hides the granting administrator and event details. **Prohibited for support:** `entitlements.grant`, `entitlements.revoke`, any billing write or provider sync (tests assert 403). **Logged:** every billing view writes a `billing.viewed` audit row. | #58, #59 | Recommended default, implemented in #58–#60. Awaiting owner confirmation |
| **OI-06** | What happens to the moderation action `restrict`? | **Refused and removed** in Track A (422 `restrict_not_available`); the report stays open. Removal of content types the backend cannot remove is refused instead of being marked actioned. | A real restriction may be considered in P6 only with backend enforcement (SC-06 `restricted_until` checked on every social write), expiry and reversal, permissions and audit. | #58 | Recommended default, implemented in #58–#60. Revision 5: still refused; no restrict control exists in the admin web or the Expo app. Building it needs an owner-approved user-impact model (what a restricted learner can and cannot do, notice to the learner, appeal), SC-06 enforcement on every social write, expiry, reversal and audit. Awaiting owner confirmation |


---

# Part II. Audit findings (preserved from revision 1)

Audited at `d650ad2`. The evidence, file references and gap IDs (M1–M14, S1–S15) are unchanged. Cross-references now point to Part IV. The owner decisions that change these findings are summarised in the addendum after §3.

## 0. Summary

1. **Two admin UIs exist. Both sit on one backend admin API.**
   - **Mobile admin (Expo):** `frontend/app/admin/*`, 17 screens. Content review, generation jobs, embeddings and the full AI control plane.
   - **Admin web (Next.js):** `apps/admin-web`, 9 navigation pages. It uses a well-built backend-for-frontend (BFF) layer: HttpOnly `__Host-` cookie, double-submit CSRF, CSP nonce, allowlisted proxy.
   - Neither UI covers everything the backend can do.
2. **Authorization is binary.** `is_admin_user` (`backend/admin_routes.py:56-79`) is an environment allowlist: `ADMIN_EMAILS`, optionally intersected with `ADMIN_USER_IDS`.
   - There are no roles or permissions.
   - Every admin can do everything: publish content, grant Pro, disable Nemotron Lightning or Bolt, start token-consuming jobs.
   - Enforcement itself is sound. All 95 `/api/admin/*` routes depend on `get_current_admin` (verified by AST), except `GET /api/admin/me`, which only reports status.
3. **Audit history is split across five stores, and some mutations have none.**
   - Stores: `content_audit_log`, `entitlement_audit_log`, `ai_settings_audit`, `social_moderation_audit`, and the stdout logger `vocabist.admin`.
   - `POST /vocabulary/{id}/regenerate` (`admin_routes.py:1563-1584`) writes an AI-generated value to a word of any status, including PUBLISHED. It runs no validation, no publish gate and writes no audit row.
4. **Several admin features are Partial:**
   - **Exam review** (`/exams/content/review`) computes a status transition on an item the client sends, and persists nothing.
   - **Raman feedback** lives in process memory (`raman.py:2106-2225`), although migration 036 defines the tables for it.
   - **The moderation action `restrict`** marks a report "actioned" but changes nothing about the reported user.
5. **Missing entirely:** user list and search, user learning summary, platform analytics (DAU, retention, learning), feature flags, announcements, games management, a unified audit viewer, admin role management, and admin-specific session controls.
6. **Protected invariants are currently safe.**
   - No admin route writes XP, FSRS state or `users.tier` directly.
   - Entitlements change only through the atomic RPCs `admin_grant_entitlement` and `admin_revoke_entitlement` (migration 016).
   - Games award no XP (`docs/GAMES_XP_POLICY_DECISION.md`, test `tests/test_games_xp_policy.py`).
   - Admin 2.0 must keep all of these true and test them.

---

## 1. Existing feature inventory

### 1.1 Admin surfaces, routes and navigation

| Surface | Evidence | Status |
|---|---|---|
| Mobile admin entry | `frontend/app/(tabs)/profile.tsx:132`: entry shown only when `useIsAdmin()` is true | Existing |
| Mobile admin guard | `frontend/app/admin/_layout.tsx`: UI-only redirect. The comment states that the server enforces access. | Existing (UI convenience only) |
| Mobile admin home | `frontend/app/admin/index.tsx`: stats (vocabulary counts, AI today, provider health) and a navigation list in two sections, **Vocabulary** (8 items) and **AI** (8 items) | Existing |
| Mobile admin screens | `review, prereview, library, scenarios, comparisons, content, jobs, embeddings, insights, providers, models, routing, usage, budgets, health, benchmark` (`frontend/app/admin/*.tsx`) | Existing |
| Admin web shell | `apps/admin-web/components/shell/AppShell.tsx`, `nav.ts`: sections Overview (Overview, Analytics, Users), Content (Vocabulary, Confused words, Real-world English), Platform (AI platform, Platform health, Settings); review-queue bell; theme toggle; mobile drawer | Existing |
| Admin web pages | `apps/admin-web/app/(admin)/{page, analytics, users, vocabulary, vocabulary/[id], comparisons, comparisons/[id], situations, situations/[id], ai, health, settings}` | Existing |
| Admin web auth pages | `app/login`, `app/logout`, `app/unauthorized` | Existing |

### 1.2 Backend admin API (95 routes)

Router: `build_admin_router(repo, get_current_user)` (`admin_routes.py:213`), mounted at `server.py:6083-6085`. Sub-modules: `admin_content_v2.py` (6 routes) and `admin_prereview.py` (5 routes).

| Domain | Routes (all under `/api/admin`) | Used by |
|---|---|---|
| Identity | `GET /me` | both UIs |
| Dashboard | `GET /dashboard` (`:283`) | both |
| Entitlements | `POST /entitlements/grant`, `POST /entitlements/revoke`, `GET /entitlements/{user_id}` (`:245-281`) | web only |
| AI providers and models | `GET /ai/providers`, `GET /providers/readiness`, `GET /ai/models`, `POST /ai/models/{key}/toggle`, `POST /ai/models/{key}/ping` | both (web: toggle only) |
| AI routing | `GET/PUT /ai/routing` (`:409-442`) | mobile edits; web read-only |
| AI usage, benchmark, health, budgets | `GET /ai/usage`, `GET /ai/benchmark`, `GET /ai/health`, `GET/PUT /ai/budgets`, `GET /ai/insights` | both |
| AI settings audit | `GET /ai/settings/audit`, `POST /ai/state/import-legacy` | **no UI** reads the audit |
| Model monitor | `GET /ai/monitor`, `GET /ai/monitor/history`, `POST /ai/monitor/{key}/check`, `PUT /ai/monitor/settings`, `PUT /ai/monitor/{key}` | both |
| Generation jobs | `GET/POST /ai/jobs`, `POST /ai/jobs/import-legacy`, `GET /ai/jobs/{id}`, `POST …/cancel`, `POST …/resume`, `POST /vocabulary/bulk-generate` | mobile |
| Vocabulary review | `GET /vocabulary/review`, `GET /vocabulary/all`, `GET/PATCH /vocabulary/{id}`, `GET …/readiness`, `GET …/audit`, `POST …/regenerate`, `POST …/approve`, `POST …/publish`, `POST …/reject`, `POST …/archive`, `POST …/reopen`, `POST /vocabulary/bulk-approve`, `POST /vocabulary/bulk-reject` | both (web: no bulk, no regenerate) |
| Imports | `POST /vocabulary/import-batch`, `POST /vocabulary/import-expressions`, `POST /articles/import-batch`, `POST /scenarios/import-batch`, `POST /scenarios/import-curated`, `POST /comparisons/import-curated`, `GET /content-batches`, `GET /library`, `GET /library/{kind}/{id}`, `POST /library/import`, `POST /library/bulk-status` | mobile |
| Articles (reading) | `GET /articles`, `GET/PATCH /articles/{id}`, `POST …/publish`, `POST …/archive` (`:909-985`) | **no UI** |
| Scenarios (Real-world English situations) | `GET /scenarios`, `GET/PATCH /scenarios/{id}`, `POST …/publish`, `POST …/archive` | both |
| Comparisons (confused words) | `GET /comparisons`, `GET/PATCH /comparisons/{id}`, `POST …/publish`, `POST …/archive` | both |
| Track B content (listening, drills, word collections) | `GET /content/{kind}`, `GET /content/{kind}/{id}`, `POST …/publish`, `POST …/reject`, `POST …/reopen`, `POST /content/{kind}/bulk-status` (`admin_content_v2.py`) | mobile |
| NVIDIA pre-review | `GET /prereview/status`, `POST /prereview/run`, `GET /prereview`, `GET /prereview/{kind}/{id}`, `POST /prereview/word/{id}/accept` | mobile |
| AI utilities | `POST /ai/translate`, `POST /ai/embed`, `POST /ai/multimodal/extract` | mobile (translate, extract) |
| Embeddings | `GET /embeddings/status`, `GET/POST /embeddings/jobs` | mobile |
| Indian exams | `GET /exams/sources`, `POST /exams/content/validate`, `POST /exams/content/review`, `GET /exams/review-queue`, `GET /exams/coverage` (`:1865-1921`) | **no UI** |
| Raman | `GET /raman/feedback` (`:1923`) | **no UI** |

Outside `/api/admin`, the social moderation routes are admin-only by an inline check: `GET /api/social/moderation/reports` and `POST /api/social/moderation/reports/{id}/resolve` (`social_routes.py:1350-1390`). The admin-web proxy cannot reach them, because it allows only `admin/*` paths (`apps/admin-web/lib/server/proxy-policy.ts`). No UI uses them.

### 1.3 Authentication (custom, on `public.users`)

| Item | Evidence | Status |
|---|---|---|
| Users table | `public.users` (`migrations/000_consolidated_migration.sql:178-193`): `user_id` is `user_`+hex(6), not Supabase `auth.users`; bcrypt `password_hash` (NULL for Google accounts); `tier` ∈ {free, pro}; `xp`; `streak`. Later columns: `pro_until` (016), `email_verified` (031). | Existing |
| Sessions | `user_sessions` stores only `h1:`+SHA-256 of a 256-bit token (`session_tokens.py`); 7-day TTL (`server.py:161-169`); logout deletes the session (`server.py:442-449`) | Existing |
| Login | `POST /auth/login` (`server.py:321-352`): dummy bcrypt check against email enumeration; failure limits of 10 per address and 50 per IP per 15 minutes | Existing |
| Google sign-in | `POST /auth/google` (`server.py:388-434`): verified email reclaims an unverified password account and drops its sessions | Existing |
| Current user | `get_current_user` (`server.py:140-158`): Bearer token → session → user; expired grant-based Pro reads as free | Existing |
| Admin check | `is_admin_user` (`admin_routes.py:56-79`): email in `ADMIN_EMAILS`, and user id in `ADMIN_USER_IDS` when that is set. When it is unset, an unverified password account is refused. | Existing |
| Admin web BFF | `apps/admin-web/lib/server/handlers.ts`: login calls the backend, then `GET /admin/me`. A non-admin's new session is revoked at once. The token lives in an HttpOnly cookie (8-hour cookie; the backend session is still 7 days). CSRF (`csrf.ts`), proxy allowlist (`proxy-policy.ts`), page guard on every render (`page-guard.ts`). | Existing |
| Admin account recovery | `backend/tools/admin_account.py`: an operator CLI for diagnosis and one-time reset links. It never changes roles. | Existing (operator CLI only) |

### 1.4 Content management and editorial review

| Capability | Evidence | Status |
|---|---|---|
| Word lifecycle DRAFT/REVIEW → PUBLISHED / ARCHIVED, reopen ARCHIVED → REVIEW | `admin_routes.py:1586-1650`; atomic RPC `set_word_status` with compare-and-swap on the expected status (`db/supabase_repo.py:915`, migrations 018 and 021) | Existing |
| Publish gate | `_publish_check` = `content_validation.validate_word` + `content_quality.publish_readiness`. AI_GENERATED content needs `reviewed: true` or `human_reviewed` (`content_quality.py:445`). | Existing |
| Word edit | `PATCH /vocabulary/{id}` (`:853-905`): field allowlist, validation, published words must keep passing the gate, audited (field names only) | Existing |
| Articles, scenarios, comparisons | Same lifecycle pattern, with RPCs `set_article_status`, `set_scenario_status`, `set_comparison_status` | Existing (articles have no UI) |
| Listening, drills, word collections | `admin_content_v2.py`: compare-and-swap status changes; bulk routes need a typed count (`confirm == len(ids)`), max 100 | Existing (mobile only) |
| NVIDIA pre-review | `admin_prereview.py`: advice kept apart from content (`content_prereviews`, 024); it never publishes | Existing (mobile only) |
| Content audit trail | `content_audit_log` (018); `GET /vocabulary/{id}/audit`; comparisons and scenarios return audit entries in their detail responses | Existing (no cross-content view) |
| Unified review inbox | Only the bell counts in `AppShell.tsx` (words, situations, comparisons) | Partial |
| Editorial assignment, second-reviewer rule, comments | none | Missing |

### 1.5 User management and support

| Capability | Evidence | Status |
|---|---|---|
| Look up by user ID → tier, `pro_until`, grants, entitlement audit | `GET /entitlements/{user_id}`; `apps/admin-web/app/(admin)/users/page.tsx` | Existing |
| Lookup by email, list, search | The Users page says so itself: "The backend has no admin endpoint to list or search users" (`users/page.tsx:19`) | Missing |
| Learning summary, activity, profile | The Users page lists these under "Not available yet" | Missing |
| Revoke a user's sessions, resend verification, issue a reset link | Only the operator CLI `tools/admin_account.py reset-link`; `repo.delete_user_sessions` exists but no admin route calls it | Missing in the API |
| Account deletion | Learner self-service `/account/delete` only; `docs/ADMIN_WEB_ARCHITECTURE.md` excludes admin deletion on purpose | Missing (intentionally) |
| Social moderation | Backend routes exist (see §1.2); `restrict` is a no-op; `remove_content` handles only `activity` and `discussion` targets, not comment, reply, pack or collection (`social_routes.py:1377-1381`) | Partial, no UI |

### 1.6 Games, Guess the Image and Daily Treasure Hunt

| Capability | Evidence | Status |
|---|---|---|
| Game registry (9 games, scoring, config) | Python constant in `games.py` (Guess the Image `:220-245`, Daily Treasure Hunt `:246-270`); learner `GET /games/registry` | Existing as code. **No admin view or controls.** |
| Guess the Image catalogue | `backend/data/guess_image_catalogue.json`: 100 assets with source, creator, licence, attribution and sha256, loaded by `load_guess_image_catalogue()` (`games.py:588`) | Existing as a committed file. **No admin view, licence QA or enable/disable.** |
| Daily Treasure Hunt | Deterministic UTC daily seed (`daily_window_utc`, `generate_validated_game_payload`); persisted in `game_daily_challenges` (037, `games_repo.py:716`) | Existing for learners. **No admin preview, override or schedule.** |
| Game analytics | Tables `game_sessions`, `game_attempts` (037/042); events `game_attempt_answered`, `game_session_completed` | Data exists. **No admin aggregate.** |
| XP policy | Games award 0 XP and do not touch FSRS (`docs/GAMES_XP_POLICY_DECISION.md`, pending owner decision) | Existing. Must stay unchanged. |

### 1.7 Vocabulary, learning paths, exams and listening

| Capability | Evidence | Status |
|---|---|---|
| Vocabulary review, edit, publish, bulk, generation, embeddings | §1.2 and §1.4 | Existing |
| Learning paths | User-owned personal paths only (`/paths*` learner routes, RPC `create_learning_path`). No admin route. | Missing for admins (analytics only would be appropriate) |
| Exams: source registry, freshness, coverage, review queue | `indian_exam_content.py`, read from a committed dataset (`get_all_populated_items`, `:599`) | Existing, read-only, no UI |
| Exam review transition | `POST /exams/content/review` runs `transition_review_status(item, …)` on an **item supplied in the request body** and returns the updated item (`indian_exam_content.py:381-429`). Nothing is stored. The rights and provenance checks read fields the client controls. Tables `exam_content_items` and `exam_content_review_audit` (035) are referenced by no Python code. | **Partial: not persisted and not trustworthy as an approval** |
| Listening exercises and drills | `admin_content_v2.py` (kinds `listening`, `drills`); audio generated on demand only when `CONTENT_AUDIO_TTS` is on (`server.py:4352-4359`, off by default) | Existing (mobile only) |

### 1.8 Subscriptions and entitlements

| Capability | Evidence | Status |
|---|---|---|
| Admin grant (1–366 days, reason 3–500 characters) and revoke | `admin_routes.py:245-269` → RPCs `admin_grant_entitlement` / `admin_revoke_entitlement` (016), recording the acting admin | Existing |
| Grant and audit history | `get_entitlement_history` (`supabase_repo.py:1243-1249`): 50 grants, 100 audit rows | Existing |
| Provider sync (RevenueCat) | `/subscription/sync`, `/billing/revenuecat/webhook` (`server.py:3313`), `apply_provider_entitlement`, `billing_events` deduplication | Existing (learner and webhook side) |
| Admin view of billing events or provider state | none | Missing |
| Plans and prices | `PRICING` constant; the Settings page says prices are configured with the payment provider | Intentionally not admin-editable |

### 1.9 Raman and AI service monitoring

| Capability | Evidence | Status |
|---|---|---|
| Model registry, toggle, ping, routing, budgets, usage, insights, benchmark, circuit breaker, auto-pinger history | `admin_routes.py:319-603`; shared state in PostgreSQL (029) when `ai_state.mode() == "database"` | Existing |
| AI settings audit (old and new value, actor, version) | `ai_settings_audit` (029); `GET /ai/settings/audit` | Existing API, **no UI** |
| Raman feedback | `GET /raman/feedback` returns total/helpful/not_helpful counts from an **in-memory** `RamanStore` (`raman.py:2106-2225`). Conversations are in memory too, so they are lost on restart and differ per instance. Migration 036 tables are unused by the code. | Partial |
| Raman quality signals (fallback reasons, validation failures, per-mode usage) | Computed per turn (`fallback_reason` in `raman.py:2290-2320`); gateway usage is recorded by task, but nothing Raman-specific is aggregated for admins | Missing |

### 1.10 Analytics and reporting

| Capability | Evidence | Status |
|---|---|---|
| Vocabulary counts, AI usage, model insights | `GET /dashboard`, `GET /ai/usage`, `GET /ai/insights`; `apps/admin-web/app/(admin)/analytics/page.tsx` | Existing |
| User growth, DAU/MAU, retention, words practised, reviews, feature usage | The Analytics page lists all eight as `NotAvailable` (`analytics/page.tsx:17-26`). The source data exists in `analytics_events`, indexed on `(event, created_at DESC)` (`007_…sql:150`). | Missing |

### 1.11 Feature flags, announcements and platform settings

| Capability | Evidence | Status |
|---|---|---|
| AI settings (models, routing, budgets, monitor) | Versioned, audited (029) | Existing |
| Feature flags | Environment variables only (for example `CONTENT_AUDIO_TTS`, `DUAL_WRITE_ENABLED`); `/capabilities` reports provider readiness as booleans | Missing (the Settings page says so) |
| Announcements | none (Settings page: "The backend has no announcements feature") | Missing |
| Administrator list | Environment variables `ADMIN_EMAILS`, `ADMIN_USER_IDS` | Existing (environment only) |

### 1.12 Audit logging and action history

| Store | Covers | Gaps |
|---|---|---|
| `content_audit_log` (018) | word, article, scenario, comparison and Track B status changes; edits (field names only); imports | no before/after values for edits; `regenerate` not audited |
| `entitlement_audit_log` (016) | grants, revokes, provider sync | none found |
| `ai_settings_audit` (029) | model, routing, budget and monitor settings, with old and new values | ping, manual checks, jobs and embedding jobs not covered |
| `social_moderation_audit` (041) | report resolutions | no UI |
| `exam_content_review_audit` (035) | nothing: no code writes it | unused |
| stdout logger `vocabist.admin` | toggles, routing, budgets, monitor, legacy imports | not queryable from the admin; retention depends on Cloud Run logs |
| No audit at all | `POST /vocabulary/{id}/regenerate`, `POST /ai/multimodal/extract` (creates words through `bulk_ingest`), `POST /embeddings/jobs`, `POST /ai/translate`, `POST /ai/embed`, job cancel and resume (the job record keeps `admin_id` only at creation) | |

No unified "who did what" viewer exists.

### 1.13 Mobile responsiveness and accessibility

| Item | Evidence | Status |
|---|---|---|
| Admin web responsive shell | Mobile drawer (`AppShell.tsx:200-218`, `md:hidden`), tables with `overflow-x-auto` and `hideOnMobile` columns (`components/ui/data.tsx`) | Existing |
| Admin web accessibility | Skip link (`AppShell.tsx:184`); dialogs with `aria-modal`, focus trap and focus return (`components/ui/Dialog.tsx`); table `<caption>` and `scope="col"`; `aria-current` in the navigation; `role="switch"` toggles; screen-reader labels on charts | Existing. No automated axe or contrast checks. |
| Mobile admin accessibility | `Card` adds `accessibilityRole="button"` when pressable (`frontend/src/components/Card.tsx:21`). Only 5 `accessibilityLabel` uses across the 17 admin screens (routing 4, library 1); none in `AdminUI.tsx`. | Partial |
| Visual identity | Source of truth: `frontend/src/theme.ts` (navy, ivory, muted gold; DM Sans + Cormorant Garamond). Admin web uses the same fonts (`app/fonts/*`, `tailwind.config.ts`). `design_guidelines.json` is marked SUPERSEDED. | Existing. Keep. |

---

## 2. Missing capabilities (prioritised)

| # | Capability | Why it matters | Priority |
|---|---|---|---|
| M1 | Roles and permissions (backend-enforced) | Every admin can currently grant Pro, publish content and disable production models | P0 |
| M2 | Unified, append-only admin audit log plus viewer | Accountability; several mutations are unaudited (§1.12) | P0 |
| M3 | User search (email prefix or user id), user detail, read-only learning summary | Support work currently needs a user id obtained out of band | P1 |
| M4 | Support actions: revoke all sessions, resend verification, issue a reset link (audited) | These exist only as an operator CLI | P1 |
| M5 | Platform analytics (growth, DAU/MAU, retention, learning, feature usage) | Only AI metrics exist today | P1 |
| M6 | Admin web parity for listening, drills, collections, articles, pre-review, imports, jobs, embeddings | Desktop editors must use the phone for most content types | P1 |
| M7 | Persisted exam review (035 tables) | The current endpoint cannot approve anything durably | P1 |
| M8 | Moderation console; real `restrict`; removal for all target types | Reports cannot be worked from any UI | P2 |
| M9 | Games console: registry view, Guess the Image catalogue and licence QA, Daily Treasure Hunt preview by date, session and completion aggregates | No visibility into games | P2 |
| M10 | Raman monitoring: persistence (036), feedback and fallback metrics, per-mode usage | Current figures are per instance and reset on deploy | P2 |
| M11 | Billing visibility: provider events and sync state per user (read-only) | Support cannot explain an entitlement mismatch | P2 |
| M12 | Feature flags (server-evaluated) | Today only environment changes plus a redeploy | P3, needs product approval |
| M13 | Announcements (in-app banners) | None exist | P3, needs product approval |
| M14 | AI settings audit UI, routing editor on the web | The API exists | P2 |

---

## 3. Security and authorization gaps

Severity reflects impact if an admin account is compromised or misused. No gap lets a non-admin reach admin functions: all admin routes check on the server, and the UI guards are cosmetic by design.

| ID | Gap | Evidence | Severity | Recommendation |
|---|---|---|---|---|
| S1 | No least privilege: one admin level for every action | `is_admin_user`, `get_current_admin` (`admin_routes.py:56-79, 216-220`) | High | RBAC with `require_permission(...)` dependencies (§9) |
| S2 | `regenerate` writes AI output straight into any word, PUBLISHED included, with no validation, publish gate or audit | `admin_routes.py:1563-1584` | High | Only for REVIEW/DRAFT words, or return the value as a proposal and save it through `PATCH` (which validates); audit with model key and field |
| S3 | Exam review approves a client-supplied object; rights checks read client fields | `admin_routes.py:1883-1896`, `indian_exam_content.py:403-413` | High (once learners read it) | Load the item from the server (035 table) by id; store the transition and audit row atomically; until then label the route "simulation" |
| S4 | Admin sessions are 7-day learner sessions. No admin-specific lifetime, idle timeout, step-up or MFA. A stolen mobile admin token gives 7 days of full admin. | `server.py:161-169`; `docs/ADMIN_WEB_SECURITY.md` (accepted risk) | High | In `get_current_admin`, refuse sessions older than `ADMIN_SESSION_MAX_HOURS` (default 12) using `user_sessions.created_at`. No schema change. Add step-up re-authentication for the most sensitive permissions (§9) |
| S5 | `ADMIN_USER_IDS` is optional. Without it, admin rests on the email address plus an `email_verified` flag. | `admin_routes.py:48-79`; `provider_readiness.py:53` checks only `ADMIN_EMAILS` | Medium | Fail readiness (or warn loudly) in production when `ADMIN_USER_IDS` is unset |
| S6 | Several mutations are unaudited or logged to stdout only | §1.12 | Medium | Unified `admin_action_log` (§10) written in the same request as the change |
| S7 | Unbounded inputs: `/vocabulary/all` `offset`/`limit` have no bounds (`:774-782`); `/ai/insights` `days` has no bound (`:1728-1743`); `bulk-approve` and `bulk-reject` have no maximum list size (`:1784-1862`); `embeddings/jobs` mode `all` needs no confirmation (`:1703-1718`) | cited | Medium | `Query(ge, le)` bounds; a 100-id maximum with typed-count confirmation like `admin_content_v2` |
| S8 | `human_reviewed` can be set through `PATCH /vocabulary/{id}` (`EDITABLE_WORD_FIELDS`, `:843-851`) and satisfies the AI review gate (`content_quality.py:445`), so the gate can be passed without a `reviewed` confirmation at publish time | cited | Medium (High once editor and publisher roles are separate) | Allow `human_reviewed` only with `content.publish`, and audit it as a review event |
| S9 | `multimodal/extract` creates AI_GENERATED words from an admin upload with no audit entry | `:1676-1694` | Low–Medium | Audit it; confirm the words land in REVIEW (verify in `content_ingest.bulk_ingest`) |
| S10 | Disabling Nemotron Lightning or Bolt, or routing away from them, is one click for any admin | `toggle_model`, `put_routing` | Medium (availability) | "Protected models" list: needs `ai.protected` plus a reason; refuse when it would leave a task with no chain |
| S11 | Admin web model toggle sends no `expected_version` (last write wins) | `apps/admin-web/app/(admin)/settings/page.tsx:24` | Low | Send `settings_version` |
| S12 | Moderation `restrict` is a no-op; removal misses comment, reply, pack and collection | `social_routes.py:1365-1381` | Low–Medium | Implement or remove those actions; cover every target type |
| S13 | No per-admin rate limits on token-consuming admin routes (ping, translate, embed, prereview run, jobs) | no `rate_limit` in the admin modules | Low (AI budgets cap tokens) | Per-admin limits through the existing `rate_limit` module |
| S14 | `CORS_ORIGINS` defaults to `*` | `server.py:42, 6180` | Low (Bearer tokens, no cookies) | Set explicit origins in production |
| S15 | No test asserts that every `/api/admin` route needs admin rights | searched `backend/tests` | Medium (regression risk) | A route-manifest test: each route must declare a permission, otherwise CI fails |

**Confirmed secure, keep as is:**
- Service-role credentials are backend-only (`SUPABASE_SERVICE_ROLE_KEY`). Admin web holds no credentials. `docs/ADMIN_WEB_SECURITY.md` and `lib/server/config.ts` confirm that nothing is `NEXT_PUBLIC_`.
- Row-level security with no client-role privileges (019).
- Atomic, compare-and-swap status changes.
- Entitlement RPCs are service_role only.


### Part II addendum: effect of the owner decisions on the findings

| Finding | Effect |
|---|---|
| M1 roles, S1 least privilege | Owner-approved: D-03. Proposed implementation: D-08 (fail-closed, not owner-approved). |
| S4 admin sessions | Split in two. SEC-03 (Track A) sets a maximum session age. Step-up (D-04) is built in P1. |
| M10 Raman monitoring | Reduced to aggregate counts (D-06, D-12). Persisting Raman storage is out of scope. |
| M12 flags, M13 announcements | Approved as P7 (D-05) |
| M6, M14 web parity | Approved as P5 (D-01) |
| Migration-dependent findings (exam review on 035, moderation on 041, games on 037/042, Track B content on 030, AI audit on 029) | Blocked until PD-01 confirms the migration (D-07) |

---

# Part III. Production dependencies and migration state

## 4. Production migration state (D-07)

### 4.1 Rule

Migrations 025–044 are **Unverified** in this blueprint. No phase may depend on a table, column or function from them until production dependency **PD-01** is met. PD-01 means a fresh read-only audit of production, run by the owner, classifies the migration as **A (fully applied)** in the classification of `backend/tools/classify_migrations.py`.

### 4.2 Historical evidence (recorded, not relied on)

I read these from GitHub Actions run metadata and logs, read-only. They show what earlier runs did. They do not prove the current state: a later rollback, manual SQL or a restore could have changed it.

| Migrations | Evidence | What it shows |
|---|---|---|
| 027 | `docs/ai/PR13_FINAL_RELEASE_READINESS.md` and related runbooks | documented as applied, 2026-12-11 |
| 029 | Run [49000139526](https://github.com/vocabl/Vocabist/actions/runs/49000139526) (`prod-db-migrations.yml`); `docs/ai/PR13_FINAL_RELEASE_READINESS.md:367` | `M029_RESULT APPLIED` (documented) |
| 030 | Run [49506830316](https://github.com/vocabl/Vocabist/actions/runs/49506830316); `docs/TRACK_B_RELEASE_VERIFICATION.md:12` | `M030_RESULT APPLIED` (documented) |
| 043, 044 | Run [52461094065](https://github.com/vocabl/Vocabist/actions/runs/52461094065) (`prod-db-031-044.yml`, stage `apply-xp-043-044`), success, 2026-12-29 | 043 and 044 applied and verified, with an XP baseline check |
| 031–042 | Run [53163388906](https://github.com/vocabl/Vocabist/actions/runs/53163388906) (`prod-db-031-044.yml`, stage `apply-031-042`, commit `bba212f`), success, 2027-01-01 | Each file applied with `ON_ERROR_STOP=1` and followed by its `verify/03X_functional_check.sql`. The log prints `M031_FUNCTIONAL_OK` and `M032_FUNCTIONAL_OK`; the other checks print no marker, and the job succeeded. Many objects already existed ("already exists, skipping"). |
| 025, 026, 028 | no run evidence found. 026 and 028 are optional inputs of `prod-db-031-044.yml`. | unknown |

### 4.3 Required read-only verification (owner action, PD-01)

**Not done in this task.** I have no production access and did not start any production workflow.

The owner runs one of the two paths below, both read-only.

**Path 1: GitHub Actions**
1. Open **Actions**.
2. Run `Production migrations 031-044` with stage `precheck`. It inspects only: 020, 026, 028, the presence of 031–044, the ACL of `increment_user_xp`, and XP totals.
3. Run `Production database migrations` with stage `audit` (and `ai-audit` for 027–029).
4. Both workflows need the `vocabist-production-db` environment approval.

**Path 2: locally, with a read-only connection**
1. Run `psql "$AUDIT_DB_URL" -X -v ON_ERROR_STOP=1 -f backend/migrations/staging_audit.sql > audit.txt`.
2. Run `python backend/tools/classify_migrations.py audit.txt --json`. It reads the audit file and never connects to a database.

**Then:**
- Record the result (run id, date, class per migration) in a new table §4.4 in this document, through a documentation pull request.
- **Gap:** `classify_migrations.py` may not cover every object of 033–044. Its docstring lists 001–024 checks in detail. Where the classifier reports **E (not determinable)**, confirm presence with `SELECT to_regclass(...)` and `to_regprocedure(...)` queries. Those queries are already listed in `backend/tools/full_db_backup.py:55-80`.

### 4.4 Production dependency register

| ID | Dependency | Needed by | Status |
|---|---|---|---|
| **PD-01** | Read-only verification of 025–044 (§4.3) | every phase using those tables; numbering of new migrations | **Open** (owner) |
| PD-02 | 016 `entitlement_*` and RPCs present and unchanged | P3 (billing view), step-up on grants | in the reviewed sequence; confirm in the same audit |
| PD-03 | 029 `ai_settings_audit` in database mode (`ai_state.mode() == "database"`) | P2 union view, AI settings audit UI | Unverified |
| PD-04 | 030 `listening_exercises`, `pronunciation_drills` | P5 Track B content in the web | Unverified |
| PD-05 | 031 `email_verified`, `email_verification_tokens`, `rate_limit_counters` | SEC-04, P3 verification resend, step-up rate limits | Unverified |
| PD-06 | 035 `exam_sources`, `exam_content_items`, `exam_content_review_audit` | Not used by the revision 5 exam review (D-15 uses 047) | Unverified |
| PD-07 | 037, 038, 042 game tables | P6 game statistics | Unverified |
| PD-08 | 041 social tables, including `social_reports` and `social_moderation_audit` | P6 moderation console, P2 union view | Unverified |
| PD-09 | 044 `xp_award_ledger`, `award_xp_idempotent` | P3 read-only learning summary (XP figures); XP tripwire tests | Unverified (historical evidence in §4.2) |
| PD-10 | Production environment settings: `ADMIN_USER_IDS`, `ADMIN_ROLES`, `ADMIN_SESSION_MAX_HOURS` (optional, default 12), `ADMIN_GOOGLE_SUBJECTS` (optional, for Google step-up), `AI_PROTECTED_MODELS` (optional, can only add), explicit `CORS_ORIGINS`; revision 5: `ADMIN_IN_APP_ROLES` (optional, default off), `GOOGLE_OAUTH_CLIENT_IDS` including the admin web client, and `ADMIN_WEB_GOOGLE_CLIENT_ID` on the admin web (optional) | Track A, P1 | set by the owner in the hosting dashboard (Cloud Run / Render) and in Secret Manager; never in the repository |
| PD-11 | Fresh full backup before each production migration (`prod-full-db-backup.yml` / `tools/full_db_backup.py`) | every SC-xx applied to production | per migration |
| PD-12 | Staging rehearsal of every new migration (`docs/STAGING_ENVIRONMENT_SEPARATION.md`) | every SC-xx | per migration |
| PD-13 | Registration of each new migration in `tools/classify_migrations.py`, `tools/prod_migrate_reviewed.sha256` and a production workflow stage (CI/CD change, reviewed pull request only) | every SC-xx | per migration |
| PD-14 | Deploy order: backend before admin web. Admin web is deployed to Vercel (`docs/ADMIN_WEB_DEPLOYMENT.md`). | every phase | per release |
| PD-15 | Super-admin bootstrap (§8.1.1): `ADMIN_EMAILS`, `ADMIN_ROLES` (and, strongly recommended, `ADMIN_USER_IDS`) set with at least one `super_admin`, and verified on staging, **before** the #58 backend is deployed to production. Because roles fail closed (D-08), a deploy without this configuration removes all admin access until it is fixed; learner features are unaffected. | #58 production deploy | owner action; not started |

---

# Part IV. Blueprint

## 5. Track A: immediate security fixes (no new features, no schema changes)

These fix gaps S2–S15 from §3. Each is small, backend-first, backward compatible, and ships in its own pull request before any Track B work (D-13). None changes XP, FSRS-6, entitlements, Lightning or Bolt, or `CONTENT_AUDIO_TTS`.

| ID | Fix | Gap | Change | Acceptance criteria | Production dependency |
|---|---|---|---|---|---|
| **SEC-01** | Guard `regenerate` | S2 | Refuse PUBLISHED and ARCHIVED words (409), or return `mode=proposal` without saving. Run `validate_word`. Write an `add_content_audit(word, "regenerate", …, {field, model})` row. | A PUBLISHED word is unchanged after the call; REVIEW words get an audit row; a test covers both | none |
| **SEC-02** | Make exam review honest | S3 | `POST /exams/content/review` returns `persisted: false` and refuses `to_status=approved` (409, "approval requires the persisted review, P5") | A test asserts no approval is returned and nothing is written | none |
| **SEC-03** | Admin session maximum age | S4 | In `get_current_admin`, return 401 when `now - session.created_at > ADMIN_SESSION_MAX_HOURS` (default 12, OI-04). Learner routes are unchanged. | An old session gets 401 on `/api/admin/*` and 200 on `/api/auth/me` | PD-10 |
| **SEC-04** | Make `ADMIN_USER_IDS` mandatory in production | S5 | `provider_readiness` reports "admin allowlist incomplete"; `/readyz` stays up, but the Admin health page shows a warning | A test covers the readiness output with the variable unset and set | PD-10 |
| **SEC-05** | Input bounds and bulk caps | S7 | `/vocabulary/all`: `offset` ≤ 100000, `limit` 1–200. `/ai/insights`: `days` 1–366. `bulk-approve` and `bulk-reject`: at most 100 ids plus `confirm == len(ids)`. `embeddings/jobs` mode `all`: needs `confirm: "all"` | 422 on each out-of-range input; existing clients keep working within the bounds (the mobile admin sends the count, adjusted in the same PR) | none |
| **SEC-06** | Restrict `human_reviewed` | S8 | `PATCH /vocabulary/{id}` and `PATCH /articles/{id}` refuse `human_reviewed` (422: "use publish with reviewed: true"). In P1 this becomes the `content.publish` permission. | A test shows `human_reviewed` cannot be set through PATCH; the publish gate is unchanged | none |
| **SEC-07** | Interim audit of unaudited mutations | S6, S9 | Structured `vocabist.admin` log lines (actor, action, subject, no secrets) for `multimodal/extract`, `embeddings/jobs`, `ai/translate`, `ai/embed`, job cancel and resume. `multimodal/extract` also writes `content_audit_log` rows for the words it creates and asserts they land in REVIEW. | `caplog` tests; a test that created words have status REVIEW | none |
| **SEC-08** | Protected models guard (D-11) | S10 | `toggle`, `PUT routing` and `PUT monitor/{key}` refuse a protected-model change (disable, remove, demote in a chain, monitor off, as defined in D-11) without a `reason` (and, from P1, without `ai.protected`). They refuse any change that would leave a task without a valid chain (409). Lightning and Bolt stay protected even when `AI_PROTECTED_MODELS` is empty. | Tests:<br>• disabling `nemotron-bolt` without a reason is refused;<br>• moving `nemotron-lightning` later in a chain without a reason is refused;<br>• a change that leaves a task without a valid model returns 409;<br>• with `AI_PROTECTED_MODELS` empty, both models stay protected.<br>**The registry, default routing and current state of Lightning and Bolt are unchanged** (snapshot test). | PD-10 (`AI_PROTECTED_MODELS`, optional) |
| **SEC-09** | Optimistic concurrency in the web toggle | S11 | `settings/page.tsx` sends `expected_version: settings_version` | A UI test asserts the body; a backend 409 is shown as "changed meanwhile" | none |
| **SEC-10** | Honest moderation actions | S12 | `restrict` is refused (422 "not available") and removed from the accepted actions and from any UI (OI-06 recommendation). `remove_content` also covers `comment`, `reply`, `pack` and `collection`, where 041 defines `is_removed`, and returns 422 for types it cannot remove. | A test per target type | PD-08 (code path only runs where 041 exists) |
| **SEC-11** | Per-admin rate limits | S13 | `rate_limit.consume(repo, "admin_ai", admin_id)` on ping, translate, embed, `prereview/run`, jobs and `bulk-generate` (limits in code, for example 30 per minute) | 429 with `Retry-After` in a test | PD-05 (`rate_limit_counters`; falls back as the module already does) |
| **SEC-12** | Explicit CORS origins | S14 | No code change. The owner sets `CORS_ORIGINS` in production. | A readiness note lists `*` as a warning | PD-10 |
| **SEC-13** | Admin route manifest test | S15 | A test enumerates `server.app.routes` under `/api/admin` and asserts the admin dependency. In P1 it is extended to "declares a permission that exists in the matrix". | The test fails if an unprotected admin route is added | none |

## 6. Track B: new features. Navigation and information architecture

**Surfaces (D-01, D-02).**
- `apps/admin-web` is the primary console.
- The Expo mobile admin keeps its screens for quick operations and gains permission-aware menus.
- Both use the same backend API and the same permission model.
- Actions that require step-up (D-04) are offered **in the web UI only**. This is a UI choice; the backend enforces step-up for every client (§8.1), so the mobile admin and direct API calls cannot bypass it.

**Menu visibility.** Menu items appear only when `GET /api/admin/me` lists the permission. This hides items only; the backend refuses the actions either way.

```
Home                          Dashboard (role-aware)

Content
  Review inbox                unified queue: words, collections, situations, comparisons, articles, listening, drills, exams
  Vocabulary                  list, detail, edit, publish, regenerate (proposal), bulk
  Collections                 Real-world English, Idioms and expressions, Phrasal verbs (Track B words)        [PD-04]
  Confused words
  Real-world English          situations
  Reading                     articles                                     (new UI; API exists)
  Listening                   exercises                                    (new web UI; API exists)   [PD-04]
  Listen and Repeat           drills                                       (new web UI; API exists)   [PD-04]
  Exams                       sources and freshness, review queue (persisted), coverage               [PD-06]
  Pipeline                    imports and batches, NVIDIA pre-review, generation jobs, embeddings

Learning and engagement
  Games                       registry (read-only), Guess the Image catalogue and licences, Daily Treasure Hunt preview, stats  [PD-07]
  Learning paths              aggregate analytics only (user-owned, no editing)
  Raman                       aggregate counts only: turns, fallback and validation rates, modes, feedback ratio (D-06)

People
  Users                       search, detail, learning summary (read-only)
  Support                     revoke sessions, resend verification, reset link (step-up)
  Subscriptions               entitlement state, grants and revokes (step-up), provider events (read-only)
  Moderation                  social reports queue                                                     [PD-08]

Insights
  Analytics                   growth, engagement, learning, content usage
  AI usage and cost           usage, insights, benchmark

Platform
  AI models and routing       protected models marked (D-11), routing editor
  Budgets and monitor
  Providers and health        readiness, /healthz, /readyz
  Feature flags               (P7, D-05)
  Announcements               (P7, D-05)

Governance
  Audit log                   unified, filterable, exportable
  Admins and roles            read-only view of the effective role map and its change history (D-10)
```

**Mobile admin scope (D-02).**

| | Screens |
|---|---|
| Kept | review, prereview, library, scenarios, comparisons, content, jobs, embeddings, insights, providers, models, routing, usage, budgets, health, benchmark |
| Added | permission gating in `frontend/app/admin/index.tsx` NAV; accessibility labels in `src/components/admin/AdminUI.tsx` |
| Not added | users, support, subscriptions, flags, announcements, audit log (web only) |

## 7. Recommended dashboard layout

Each tile is backed by one existing or proposed endpoint. Tiles without permission are not rendered. Nothing is estimated (this matches the current principle in `analytics/page.tsx`).

**Desktop (12-column grid)**

| Row | Tiles |
|---|---|
| 1. Needs attention (full width, a list sorted by severity) | open circuit breakers or unavailable models, with Lightning and Bolt first (`/ai/health`, `/ai/monitor`); budgets above 80 % (`/ai/budgets`); FAILED or PARTIAL jobs (`/ai/jobs`); pending moderation reports; stale exam sources; readiness warnings (including SEC-04 and SEC-12) |
| 2. KPI cards (4 × 3 columns) | Review queue total by kind · New users today and 7-day trend · DAU today (answer_submitted definition) · AI success rate and fallback rate today |
| 3. Left (8 columns) | Content pipeline funnel by kind: DRAFT → REVIEW → PUBLISHED / ARCHIVED |
| 3. Right (4 columns) | Model health (status, latency, last check) |
| 4. Left (8 columns) | Learning activity for 30 days: words practised, reviews completed |
| 4. Right (4 columns) | Recent admin actions (last 10 rows of `admin_action_log`) |

**Mobile web and the Expo admin home (single column):** Needs attention, then the four KPI cards as a 2 × 2 grid, then the review-queue shortcut, model health, and recent actions. Charts collapse to sparklines with a text summary for screen readers.

**Role variants**

| Role | Dashboard shows |
|---|---|
| content editor or publisher | rows 1 (content items only), 2 (review queue), 3 (funnel) |
| platform operations | the AI rows |
| support | user search box, then recent support actions |
| billing | entitlement changes today |
| moderator | the report queue |
| analyst | rows 2 and 4 with no personal data |

## 8. Backend API requirements

All routes go under `/api/admin` unless noted. General rules for every route:
- Each route declares a permission through `Depends(require_permission("…"))`.
- Bodies are Pydantic models with bounds.
- Mutations take `reason` where they affect learners or money, use compare-and-swap or `expected_version`, and write `admin_action_log` in the same request (SC-01).
- Responses contain no password hash, token, token hash or secret.

### 8.1 Identity, permissions and step-up (P1)
- `GET /me` is extended to return `{is_admin, email, user_id, roles[], permissions[], session_expires_at, step_up_until}` without breaking the current fields.
- `POST /step-up` with body `{password}`:
  - verifies the password with bcrypt against `users.password_hash` (the existing `verify_password_async`);
  - body `{"method": "password", "password"}`, or `{"method": "google", "id_token", "nonce"}` if OI-01 is confirmed (checks listed in OI-01);
  - rate limits failures per admin and per IP with dedicated counters (`admin_step_up_fail`, D-09), separate from sign-in;
  - on success, writes a row in `admin_step_up_grants` (SC-03) for the current session hash, lasting 10 minutes, recording the method and the role-map version;
  - audits the outcome (no password, no token).
  - Accounts without a password use the Google method (OI-01); if that is not confirmed, they cannot step up.
- `require_step_up()` is a dependency layered on `require_permission` for `entitlements.grant`, `entitlements.revoke`, `support.reset` and `admins.manage`, plus `ai.protected` and `flags.manage` if OI-02 is confirmed. Without a valid grant it returns **403** with `{"code": "step_up_required"}`, not 401. The admin web proxy turns every backend 401 into "session expired" and clears the cookie (`apps/admin-web/lib/server/handlers.ts:198`), so P1 changes the proxy to pass this 403 `code` through, and the page then prompts and retries.
- Grant invalidation follows D-09: `POST /auth/logout`, session revocation and expiry (`ON DELETE CASCADE` from `user_sessions`, and a check against the session's own expiry), password change and reset, permission or role-map change, and unlinking of the Google identity.
- **Backend enforcement is authoritative (D-02, D-04):**
  - The check belongs to the permission, not the client. Every route that needs a 🔒 permission refuses without a grant, whether it is called by the admin web, the Expo admin, or directly with a bearer token.
  - A grant is looked up by the hash of the presented session token, so a grant from a web session is useless to a mobile token, and the reverse.
  - The Expo admin has no step-up screen, so those actions fail there with `step_up_required`. Today its API client calls no entitlement route (`frontend/src/api/admin.ts`).
  - Routes outside `/api/admin` that check `is_admin_user` inline (`social_routes.py:540, 1352, 1362`) are converted to `require_permission`. Otherwise they would bypass the role model. The route-manifest test (SEC-13) covers them.
  - Legacy aliases (`/vocabulary/{id}/approve` next to `/publish`, `/vocabulary/bulk-generate` next to `/ai/jobs`) declare the same permission as the route they duplicate.
- `GET /admins` returns the effective role map (user id, masked email, roles, source `env`), the entries rejected at startup (reason only), and the role-change history of D-10. Permission: `admins.read`.

#### 8.1.1 Super-admin bootstrap procedure (D-08, PD-15)

Roles fail closed, so the first `super_admin` must be configured before the P1 backend reaches production. No API route can create or grant a role. Steps, all performed by the owner:

1. Find the owner account's user id. `GET /api/auth/me` returns it, and so does `python backend/tools/admin_account.py diagnose <email>` (operator tool, read-only for this purpose).
2. In the hosting platform's secret configuration (Secret Manager or the hosting dashboard; never the repository), make sure that:
   - the account's email is in `ADMIN_EMAILS`;
   - its user id is in `ADMIN_USER_IDS` (strongly recommended; enforced whenever the variable is set, and readiness reports it missing);
   - `ADMIN_ROLES` contains `<user_id>:super_admin`.
   A second `super_admin` account held by the owner is recommended for recovery. Each one must meet the same conditions.
3. Deploy the P1 backend to **staging** with the same settings and check:
   - `GET /api/admin/me` returns `roles: ["super_admin"]`;
   - the startup log reports the number of admins with roles, at least one `super_admin`, and no rejected entries;
   - an admin without a role gets 403.
4. Deploy to production only with owner approval (PD-14), then repeat the `/me` check.
5. Add the other admins' roles in `ADMIN_ROLES` and restart. Each change appears in the D-10 role-change audit.
6. **Recovery:** if no working `super_admin` remains, restore the variables in the hosting platform and restart. This is the only recovery path. It is deliberately not available through the API.

The backend prints no variable values. It logs user ids, counts and rejection reasons only.

### 8.2 Audit (P2)
- `GET /audit?actor=&action=&subject_type=&subject_id=&from=&to=&cursor=&limit≤200`. Permission: `audit.read`, filtered to the roles' domains.
- `GET /audit/export` (CSV, same filters, at most 10,000 rows). Permission: `audit.export`. The export itself is audited.

### 8.3 Users and support (P3)

| Route | Returns / does | Permission |
|---|---|---|
| `GET /users?q=&offset=&limit≤100` | `q` = email prefix (at least 3 characters) or exact `user_…` id; rows `{user_id, email (masked unless users.pii), created_at, tier, pro_until, email_verified, onboarded, last_active_at, auth_methods}` | `users.read` |
| `GET /users/{id}` | profile plus `learning: {words_learning, words_mastered, reviews_due, streak, xp}` **read-only**; `activity.last_30_days` | `users.read` |
| `POST /users/{id}/sessions/revoke` | `{reason}`; calls `repo.delete_user_sessions` | `support.sessions` |
| `POST /users/{id}/verification/resend` | rate-limited; uses `email_verification` [PD-05] | `support.verification` |
| `POST /users/{id}/password-reset-link` | sends a normal reset email (the `password_reset` flow); **never returns the link**; step-up required | `support.reset` |

### 8.4 Subscriptions (P3)
- Keep `POST /entitlements/grant|revoke`; **add step-up** (D-04). Keep `GET /entitlements/{id}`.
- Add `GET /billing/events?user_id=` (read-only `billing_events`, 016). Permission: `billing.read`. For `support`, the response is redacted as recommended in OI-05 (`provider`, `event_type`, `outcome`, `received_at`, and a hashed correlation reference; no full `event_id`).
- `support` holds no entitlement or billing write permission. Grants, revocations and provider syncs are refused for that role (OI-05).
- No route sets `users.tier` or `pro_until` directly. The RPCs `admin_grant_entitlement` and `admin_revoke_entitlement` stay the only admin write path, **unchanged**.

### 8.5 Analytics (P4; aggregates only, cached for 5–15 minutes)
- `GET /metrics/users?from&to`, `GET /metrics/retention?weeks≤12`, `GET /metrics/learning?from&to`, `GET /metrics/usage?from&to`, `GET /metrics/games?from&to` [PD-07].
- The date range is capped at 366 days.
- Definitions match `home_summary.py`: active = at least one `answer_submitted` that day.
- Permission: `analytics.read`.

### 8.6 Content (P5)
- `GET /review-inbox?kinds=&limit=`: counts and the newest items across kinds.
- Exams [PD-06, SC-07]:
  - `GET /exams/items?status=&exam=`;
  - `POST /exams/items/{id}/transition` with `{to_status, reason, expected_status}`, loaded on the server and stored with its audit row in one transaction;
  - the CHECK constraints of 035 (approval rules for source type and licence) stay the last line of defence.
- Web UI for the existing routes: articles, `content/{kind}`, prereview, library, imports, jobs, embeddings, `ai/settings/audit`, `PUT ai/routing`.

### 8.7 Games (P6, read-only) [PD-07]
- `GET /games/registry`: the `GAMES` definitions.
- `GET /games/guess-image/catalogue?missing_licence=`: assets with licence and attribution, plus flags for an unknown licence or a missing file.
- `GET /games/daily-treasure-hunt/preview?date=YYYY-MM-DD`: runs `generate_validated_game_payload` for that UTC day. No session is created and nothing is written. Permission: `games.preview`.
- **No route changes game scoring or makes it award XP.** The XP decision stays with `docs/GAMES_XP_POLICY_DECISION.md`.

### 8.8 Raman (P6, aggregates only, D-06 and D-12)
- `GET /raman/metrics?from&to` returns:
  - turns per mode;
  - AI-answered versus fallback share;
  - fallback reason codes;
  - validation issue codes;
  - model keys;
  - feedback helpful and not-helpful counts (today from the in-memory store, per instance; no comment text).
- Every figure follows the D-12 safeguards: counts only, grouped by day or longer, groups under 10 suppressed, and no user, conversation or free-text filter.
- **No** conversation, message, transcript or feedback-comment route. **No** permission to read them.
- The existing `GET /raman/feedback` (counts only) stays, behind `raman.read`.
- **Implemented (revision 5):** feedback counts and conversation-level counts (total, per mode, distinct learners) with the <10 rule and complementary suppression. The per-turn figures listed above are not implemented (D-12).

### 8.9 AI platform (Track A SEC-08, then P1 and P5)
- Protected models as in D-11.
- `GET /ai/settings/audit` in the web UI.
- The routing editor in the web UI.

### 8.10 Moderation (P6) [PD-08]
- `/api/admin/moderation/reports` and `/api/admin/moderation/reports/{id}/resolve`, calling the same code as `/api/social/moderation/*`, so the admin web proxy can reach them. Permission: `moderation.act`.
- `restrict` is refused in Track A (SEC-10). A real implementation may be considered in P6, only with SC-06, backend enforcement and audit (OI-06).

### 8.11 Feature flags and announcements (P7, D-05)
- **Flags:**
  - `GET /flags`, `PUT /flags/{key}` with `{enabled, rollout_percent?, platforms?, expected_version, reason}`; privileged changes need step-up if OI-02 is confirmed;
  - learner `GET /api/config` returns `{flags: {key: bool}}`, evaluated on the server (`rollout_percent` uses a stable hash of `user_id`);
  - an unknown or missing flag falls back to the default in code.
- **Protected-key denylist.** Keys are refused if they match `fsrs|xp|srs|entitle|subscription|pro|tier|tts|audio_tts|nemotron|lightning|bolt|routing|budget|admin`. `CONTENT_AUDIO_TTS`, XP rules and FSRS stay in code or environment.
- **Announcements:**
  - `GET/POST/PATCH /announcements` with `{title ≤80, body ≤500 plain text, audience: all|free|pro, platforms, starts_at, ends_at, status DRAFT|SCHEDULED|PUBLISHED|ARCHIVED, expected_version}`;
  - publishing needs `announcements.publish` and a reason (revision 4: drafting, scheduling and publishing are separate permissions, OI-03);
  - learner `GET /api/announcements/active` returns at most 3 entries;
  - dismissal is stored on the device (Expo AsyncStorage). No table is needed.

## 9. Role and permission matrix (D-03, D-04, D-06)

Permissions are strings checked by `require_permission` on the backend. Roles are bundles of permissions. An admin can hold several roles.

**Revision 4: the implemented catalogue is authoritative.** `backend/admin_rbac.py` (also served by `GET /api/admin/admins/permissions` and shown on the admin web's Admins and roles page) refines this matrix:
- `announcements.manage` is split into `announcements.read`, `announcements.draft`, `announcements.schedule` and `announcements.publish` (OI-03);
- `flags.manage` is split into `flags.read`, `flags.manage` (platform_ops and super_admin) and `flags.manage_privileged` (super_admin, step-up);
- `billing.read` is split into `billing.read_limited` (support, redacted) and `billing.read` (billing_admin, super_admin);
- `support.cases` is added for support cases;
- every `/api/admin` route's permission is listed in `ROUTE_PERMISSIONS`, and a test fails if a route has none.

Roles: **SA** super_admin (owner) · **OPS** platform_ops · **PUB** content_publisher · **ED** content_editor · **SUP** support · **BIL** billing_admin · **MOD** moderator · **AN** analyst (read-only).

Legend: ✔ allowed · R read-only · ✖ refused · 🔒 allowed, step-up required (D-04; password, or Google if OI-01 is confirmed) · (🔒) step-up recommended, awaiting OI-02.

Roles are assigned fail-closed (D-08): an admin with no valid role holds no permission. Cells that cite an OI follow that open item's recommendation and are **not owner-approved**.

| Permission | SA | OPS | PUB | ED | SUP | BIL | MOD | AN |
|---|---|---|---|---|---|---|---|---|
| `dashboard.read` | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ |
| `content.read` | ✔ | R | ✔ | ✔ | ✖ | ✖ | ✖ | R |
| `content.edit` (PATCH, regenerate proposal) | ✔ | ✖ | ✔ | ✔ | ✖ | ✖ | ✖ | ✖ |
| `content.publish` (publish, archive, reopen) | ✔ | ✖ | ✔ | ✖ | ✖ | ✖ | ✖ | ✖ |
| `content.bulk` (≤100, typed count) | ✔ | ✖ | ✔ | ✖ | ✖ | ✖ | ✖ | ✖ |
| `content.import` | ✔ | ✖ | ✔ | ✖ | ✖ | ✖ | ✖ | ✖ |
| `content.prereview.run` | ✔ | ✖ | ✔ | ✔ | ✖ | ✖ | ✖ | ✖ |
| `exams.review` | ✔ | ✖ | ✔ | ✖ | ✖ | ✖ | ✖ | ✖ |
| `ai.read` | ✔ | ✔ | R | R | ✖ | ✖ | ✖ | R |
| `ai.configure` (routing, budgets, monitor, toggle non-protected) | ✔ | ✔ | ✖ | ✖ | ✖ | ✖ | ✖ | ✖ |
| `ai.protected` (Lightning/Bolt disable or reroute, D-11) | ✔ (🔒) | ✖ | ✖ | ✖ | ✖ | ✖ | ✖ | ✖ |
| `ai.jobs.run` (generation, embeddings, extract) | ✔ | ✔ | ✔ | ✖ | ✖ | ✖ | ✖ | ✖ |
| `users.read` (masked email) | ✔ | ✖ | ✖ | ✖ | ✔ | ✔ | ✔ | ✖ |
| `users.pii` (full email, profile) | ✔ | ✖ | ✖ | ✖ | ✔ | ✔ | ✖ | ✖ |
| `support.sessions` / `support.verification` | ✔ | ✖ | ✖ | ✖ | ✔ | ✖ | ✖ | ✖ |
| `support.reset` (reset-link issuance) | 🔒 | ✖ | ✖ | ✖ | 🔒 | ✖ | ✖ | ✖ |
| `billing.read` | ✔ | ✖ | ✖ | ✖ | R, redacted (OI-05) | ✔ | ✖ | ✖ |
| `entitlements.grant` / `entitlements.revoke` | 🔒 | ✖ | ✖ | ✖ | ✖ | 🔒 | ✖ | ✖ |
| `moderation.act` | ✔ | ✖ | ✖ | ✖ | ✖ | ✖ | ✔ | ✖ |
| `games.read` / `games.preview` | ✔ | R | ✔ | R | ✖ | ✖ | ✖ | R |
| `raman.read` (aggregates only, D-06) | ✔ | ✔ | R | ✖ | ✖ | ✖ | ✖ | R |
| `analytics.read` | ✔ | ✔ | ✔ | ✖ | ✖ | ✔ | ✖ | ✔ |
| `flags.manage` | ✔ (🔒) | ✖ | ✖ | ✖ | ✖ | ✖ | ✖ | ✖ |
| `announcements.manage` | ✔ | ✖ | ✔ (OI-03) | ✖ | ✖ | ✖ | ✖ | ✖ |
| `audit.read` / `audit.export` | ✔ / ✔ | R (own domain) | R (content) | ✖ | R (support) | R (billing) | R (moderation) | ✖ |
| `admins.read` | ✔ | ✖ | ✖ | ✖ | ✖ | ✖ | ✖ | ✖ |
| `admins.manage` (SC-08, D-16; only with `ADMIN_IN_APP_ROLES=true`) | 🔒 | ✖ | ✖ | ✖ | ✖ | ✖ | ✖ | ✖ |

**No permission exists**, for any role, to:
- read Raman conversations, messages or feedback comments (D-06);
- write XP or `xp_award_ledger`;
- write FSRS state, or any other `user_word_progress` column;
- set `users.tier` or `pro_until` directly;
- change XP rules or turn game scoring into XP;
- read password hashes or tokens;
- change `CONTENT_AUDIO_TTS`;
- change model registry definitions.

Those paths are absent from the API, and tripwire tests fail if one appears (§12).

## 10. Schema change register

No schema change is needed for Track A. Every change below is additive, comes with a rollback, follows D-14, and is applied to production only after PD-01, PD-11, PD-12 and PD-13 and owner approval. **None is applied by this document.** Migration numbers are assigned after PD-01 confirms the production sequence; `045+` below is provisional.

| ID | Change | Phase | Necessary? | Depends on | Notes |
|---|---|---|---|---|---|
| **SC-01** | `admin_action_log`: `id`, `at`, `actor_user_id`, `actor_roles text[]`, `action` (`^[a-z_.]{3,60}$`), `subject_type`, `subject_id`, `reason ≤500`, `before jsonb`, `after jsonb` (size-capped, secrets stripped), `request_id`, `ip_hash`. RLS on; service_role INSERT and SELECT only; a trigger refuses UPDATE and DELETE. Plus view `admin_audit_unified`, a UNION with `content_audit_log` (018) and `entitlement_audit_log` (016), and with `ai_settings_audit` (029) and `social_moderation_audit` (041) **only when present**. | P2 | **Yes.** No existing table can hold the uncovered actions. | PD-01, PD-03, PD-08 for the optional view parts | provisional `045_admin_action_log.sql` |
| **SC-02** | Index `users (created_at DESC)`, built `CONCURRENTLY` outside a transaction | P3 | Recommended (user list, growth metrics) | PD-01 | cannot run in the single-transaction migration style; needs its own workflow step |
| **SC-03** | `admin_step_up_grants`: `session_token TEXT PRIMARY KEY REFERENCES user_sessions(session_token) ON DELETE CASCADE ON UPDATE CASCADE` (the update cascade covers the legacy raw-to-hash upgrade in `session_tokens.lookup_session`), `user_id`, `method` (`password` or `google`), `role_map_version`, `granted_at`, `expires_at` (never later than the session's own expiry). RLS on; service_role only. Rows are deleted on password change or reset and on permission change (D-09). | P1 | **Yes** (D-04, D-09) | PD-01 | leaves `public.users` and `user_sessions` unchanged (custom authentication preserved) |
| **SC-04** | `platform_flags` (`key` PK with CHECK against the protected denylist, `value jsonb`, `version`, `updated_by`, `updated_at`) and `platform_flags_audit` (old/new value, versions, actor, reason), modelled on `ai_settings` and `ai_settings_audit` (029) | P7 | **Yes** (D-05) | PD-01 | |
| **SC-05** | `announcements` (`id`, `title`, `body`, `audience`, `platforms text[]`, `starts_at`, `ends_at`, `status`, `version`, `created_by`, `published_by`, timestamps; length and status CHECKs) | P7 | **Yes** (D-05) | PD-01 | changes are audited through SC-01 |
| **SC-06** | `social_profiles.restricted_until TIMESTAMPTZ NULL`, plus its enforcement in `social_routes` | P6 | Only if OI-06 chooses to build `restrict` | PD-08 | |
| **SC-07** | Persisted exam review. Revision 5: `exam_review_decisions` and append-only `exam_review_events` (047) instead of an RPC on the 035 tables (D-15) | P5 | **Yes** | PD-01 (not PD-06) | **implemented in 047** (proposed, not applied) |
| **SC-08** | `admin_role_assignments` (optional in-app role management, always intersected with the environment allowlist; `admins.manage` with step-up) | revision 5 | Optional (D-16) | PD-01, SC-01, SC-03 | **implemented in 047** (proposed, not applied) |

**Explicitly unchanged:**
- `public.users`, `user_sessions`, `profiles`;
- `users.xp`, `xp_award_ledger` (044);
- `user_word_progress` FSRS columns (017);
- `entitlement_*` and the entitlement RPCs (016);
- game tables (037, 038, 042);
- Raman tables (036), which Admin 2.0 does not read or write;
- `ai_settings` rows for Lightning and Bolt.

## 11. Implementation phases and dependencies

```
PD-01 (owner, read-only verification)
  │
Track A: SEC-01..SEC-13 (no schema) ─────────────┐
  │                                              │
P1 RBAC + step-up (SC-03) ───────────────────────┤
  ├─> P2 Unified audit (SC-01) ─┬─> P3 Users, support, billing (SC-02)
  │                             ├─> P5 Content parity in admin web (SC-07 for exams) ─> P8 A11y, responsive, E2E
  │                             ├─> P6 Games, Raman aggregates, moderation (SC-06 optional)
  │                             └─> P7 Flags and announcements (SC-04, SC-05)
  └─> P4 Analytics (no schema; SC-02 helps)
```

| Phase | Track | Scope | Depends on | Schema | Production dependencies | Exit (acceptance) criteria |
|---|---|---|---|---|---|---|
| **A** | Security fixes | SEC-01 to SEC-13 (§5) | none | none | PD-10 (settings), PD-14 | every SEC acceptance criterion in §5; all existing tests pass |
| **P1** | Feature | `ADMIN_ROLES` parser (D-08); `require_permission` on all 95 routes plus the moderation aliases; `/me` with permissions; step-up (D-04, D-09); role-change audit (D-10; a structured log line until SC-01 exists); menu gating in the web and Expo admin | A | SC-03 | PD-01, PD-05, PD-10–PD-13, PD-15 | • matrix tests (every role × every permission, 200/403);<br>• **fail-closed:** with `ADMIN_ROLES` unset, empty, unparsable or with an unknown role, the affected admins hold no permission;<br>• the §8.1.1 bootstrap is verified on staging;<br>• step-up is required for the 🔒 permissions (and the (🔒) ones once OI-02 is confirmed);<br>• step-up returns 403 `step_up_required` and the admin web does not sign out;<br>• a grant expires after 10 minutes and does not carry to another session;<br>• a grant is invalidated by logout, session expiry, password change or reset, and permission or role-map change;<br>• a direct API call and an Expo admin token without a grant are refused;<br>• the inline `is_admin_user` routes are converted;<br>• 5 failed step-ups are rate-limited without affecting sign-in |
| **P2** | Feature | SC-01; `audit()` helper called by every mutation; union view; web Audit page with filters and export | P1 | SC-01 | PD-01, PD-03, PD-08, PD-11–PD-13 | exactly one audit row per mutating route (parameterised test); UPDATE and DELETE refused; no secrets in `before` or `after`; role-map changes appear |
| **P3** | Feature | §8.3, §8.4; Users page rebuilt; the web UI for grants, revokes and reset links, using the P1 step-up | P1, P2 | SC-02 | PD-01, PD-02, PD-05, PD-09 | • email-prefix search (at least 3 characters) masks email without `users.pii`;<br>• the learning summary is read-only (tripwire);<br>• the reset link never appears in a response;<br>• revoked sessions get 401;<br>• grant and revoke keep the step-up enforced since P1 and still go through the unchanged 016 RPCs;<br>• `support` sees only redacted billing metadata and gets 403 on every entitlement and billing mutation (OI-05, once confirmed) |
| **P4** | Feature | §8.5; Analytics page fills its 8 "Not available" cards; dashboard KPIs | P1 | none | PD-01 (for game metrics: PD-07) | seeded-database metrics equal hand-computed values; DAU definition identical to `home_summary.py`; at most 366 days; p95 under 2 s on a staging-size dataset |
| **P5** | Feature (D-01) | §8.6; web pages for articles, listening, drills, collections, pre-review, imports, jobs, embeddings, exams, review inbox, routing editor, AI settings audit | P1, P2 | SC-07 | PD-04, PD-06 | every content kind can be reviewed on the web with the same gates as mobile; AI_GENERATED content never publishes without `reviewed: true`; exam approval is persisted and audited, and refused by the 035 CHECKs when rights or source do not allow it |
| **P6** | Feature | §8.7 games (read-only), §8.8 Raman aggregates (D-12), §8.10 moderation console | P1, P2 | SC-06 (optional) | PD-07, PD-08 | the Daily Treasure Hunt preview writes no rows; Guess the Image assets with a missing licence are listed; Raman responses contain only counts and the listed keys, accept no user filter, and suppress groups under 10 (schema tests on the response); moderation actions are audited; game XP stays 0 (existing `test_games_xp_policy.py`) |
| **P7** | Feature (D-05) | §8.11 flags and announcements; Expo reads `/api/config` and `/api/announcements/active` | P1, P2 | SC-04, SC-05 | PD-01, PD-11–PD-13 | flags are evaluated on the server and the learner response holds booleans only; protected keys are refused; a missing flag uses the code default; announcements are plain text, limited in length, scheduled, and audited |
| **P8** | Quality | axe checks in Vitest; Playwright keyboard-only and 360-px runs on staging; Expo `AdminUI` accessibility labels | P5 | none | staging only | no serious or critical axe violations; all actions work keyboard-only; no horizontal page scroll at 360 px; mobile admin controls are labelled |

## 12. Acceptance criteria (cross-cutting) and test strategy

### 12.1 Cross-cutting acceptance criteria (apply to every pull request)

1. **Server-side enforcement.** The route-manifest test (SEC-13, extended in P1) passes. Every `/api/admin/*` route declares a permission that exists in §9.
2. **Each permission is tested in both directions** (P1 onward). Tests are parameterised over §9; requests without a session get 401.
3. **Frontend guards are cosmetic.** Calling a refused route directly with a valid token of the wrong role returns 403. This is covered in the backend tests and the admin web integration suite.
4. **Audit completeness** (P2 onward). Each mutating route writes exactly one audit row with actor, action, subject and reason, and no secrets.
5. **Step-up** (P1 onward). Without a valid grant for the same session, the 🔒 permissions return 403 `step_up_required`, whatever the client (admin web, Expo admin or a direct API call). Grants are invalidated as listed in D-09.
6. **Protected invariants** (tripwire tests in the style of `tests/test_games_xp_policy.py`):
   - No admin route calls `increment_user_xp`, `award_xp_idempotent`, `record_answer`, `upsert_word_progress`, or any FSRS writer, or updates `users.tier` / `pro_until` outside the 016 RPCs.
   - XP stays +10 for a correct answer and +2 for an incorrect one (`server.py:2107, 2174`); `fsrs_scheduler.py` stays the only scheduling authority.
   - `CONTENT_AUDIO_TTS` stays off unless an environment variable sets it (`server.py:4359`).
   - Lightning and Bolt registry entries, default routing and saved state are unchanged by any Admin 2.0 code (snapshot test).
   - No admin response contains Raman message or comment text.
7. **No credentials in the browser.** The admin web smoke test additionally scans the bundle for `service_role`, `SUPABASE_`, an NVIDIA key prefix and JWT-looking strings.
8. **Fail-closed roles and compatibility.** With `ADMIN_ROLES` unset or invalid, no admin holds any permission, and learner routes are unaffected. With roles configured through the §8.1.1 bootstrap, existing mobile admin screens keep working for the permissions the admin holds. The existing suites listed in Appendix A.2 still pass.
9. **No production writes from tests.** Tests run against fakes, a throwaway PostgreSQL, or staging. End-to-end runs never target production.

### 12.2 Test layers

| Layer | Tool | Where it runs |
|---|---|---|
| Backend unit and API (fake repository) | pytest with `DB_BACKEND=mongo` as placeholder (`backend-auth-tests.yml`) | CI |
| PostgreSQL functional tests | throwaway PostgreSQL with migrations applied (`tests/test_pg_*.py`, `migrations/verify/NNN_functional_check.sql`), one per SC-xx including rollback | CI postgres job |
| Admin web BFF | `node --test` (`tests/unit`) | CI `admin-web-checks.yml` |
| Admin web UI | Vitest, Testing Library, axe (P8) | CI |
| Admin web integration | `tests/integration` against the real API on a throwaway stack, one seeded admin per role | CI `e2e-api` |
| Mobile admin | `frontend` `npm test` plus component tests for permission gating | CI `frontend-checks.yml` |
| End to end | Playwright against staging, with seeded test admins per role | manual or scheduled; **never production** |

### 12.3 Rollout safety
- Track A first, then the phases in dependency order.
- Backend before admin web (PD-14). Defaults are backward compatible.
- Each migration is staged, backed up, classified and applied through the reviewed workflow with owner approval (D-14).
- Each phase is revertible on its own. Migration rollbacks keep data, following the existing `*_rollback.sql` convention.

---

## Appendix A. Evidence and test results

### A.1 Revision 1 (audit), commit `d650ad2`
- `grep -n "@router.(get|post|put|patch|delete)"` over `backend/admin_routes.py`, `admin_content_v2.py`, `admin_prereview.py`: 84 + 6 + 5 = **95 routes**.
- AST check: every route function in those modules takes `Depends(get_current_admin)`, except `admin_me` (`Depends(get_current_user)`, which returns status only).
- pytest, 11 admin, security and content files: **156 passed**.
- `apps/admin-web`: unit **25 passed**, UI **35 passed**.

### A.2 Revision 2 (this document), branch `docs/admin-2-0-blueprint` from `d650ad2`

This change is documentation only. The suites were run to record the baseline Admin 2.0 must keep green. All runs were local, offline, with no production credentials; `SUPABASE_*` and `NVIDIA_API_KEY` were unset.

| Suite | Command (as in CI) | Result |
|---|---|---|
| Backend: full `backend-auth-tests.yml` "Tests" list (174 files) | `DB_BACKEND=mongo VOCABIST_ALLOW_LEGACY_DB=1 FSRS_REFERENCE_REQUIRED=1 python -m pytest -q <list>` with `requirements.txt`, `requirements-legacy-mongo.txt`, `constraints.txt`, `pytest==9.1.1`, `pytest-asyncio==1.5.0`, `fsrs==6.3.4`, `pyyaml==6.0.3` | **2416 passed, 270 skipped, 0 failed** (369 s) |
| Skipped tests, by reason | `-rs` | Nearly all need `VOCABIST_PG_TEST_DSN` (a throwaway PostgreSQL, CI postgres job) or `psql`/`pg_dump`/`gpg` (`test_content_backup.py`). `test_pg_upgrade_path.py` needs the CI legacy fixture. 22 in `test_polysemy_review_regressions.py` skip on "uncertain context (safe fallback)". |
| Admin web lint | `npm run lint` | no warnings or errors |
| Admin web types | `npm run typecheck` | passed |
| Admin web BFF unit | `npm run test:unit` | **25 passed, 0 failed** |
| Admin web UI | `npm run test:ui` | **35 passed (5 files)** |
| Frontend (Expo), including `ai-admin`, `ai-admin-helpers`, `generation-jobs`, `content-v2`, `library`, `track-b-review`, `games` | `npm test` | **514 passed, 0 failed** |

Not run here: PostgreSQL functional tests (no database in this environment; they run in CI), the admin web integration suite against a live API, and the production build.

### A.3 Production evidence (read-only, GitHub Actions metadata and logs)
Recorded in §4.2. No workflow was started, and no production system was contacted.

### A.4 Revision 3 (final-review corrections)
This revision changes only this document. The repository has no documentation linter (no markdownlint, link-check or Vale configuration), so a local, read-only script checked the document. It is not committed. It verified that:
- every Markdown table row has as many cells as its header (pipes inside code spans ignored);
- every referenced D, OI, PD, SC and SEC identifier has a table row;
- every § reference has a matching heading;
- wording from revision 2 that revision 3 replaces no longer appears: the former approval wording of the header, the automatic `super_admin`, 401 for step-up, shared sign-in counters, and unredacted support billing access;
- every OI row has the status "Awaiting owner confirmation";
- no string matches the secret patterns of `.gitleaks.toml`.

Result: no problems found. Run against revision 2, the same script reports the 17 replaced items, which confirms it detects them. The code test suites were not re-run, because no code changed; the revision 2 results in A.2 still describe the code at `d650ad2`.

### A.5 Revision 4 (implementation PRs #58–#60, final branch `feat/admin2-console`)
All local and offline; no production credentials; PostgreSQL was a throwaway local 16.4 server (CI uses 17).

| Suite | Result |
|---|---|
| Backend `backend-auth-tests.yml` list (179 files, including the new `test_admin2_foundation.py`, `test_admin2_moderation.py`, `test_admin2_platform.py`) | 2500 passed, 281 skipped (PostgreSQL or psql needed), 0 failed |
| PostgreSQL `test_pg_*` plus backup and import tests, CI database setup replicated | 279 passed, 2 failed; both fail identically on `main` locally (old local pgvector without `halfvec`; an order-dependent search_path check) |
| New PostgreSQL tests for 045 and 046 | 11 passed (metrics equal hand-computed values) |
| Admin web lint, typecheck, unit, UI (with axe), production build | clean, clean, 27 passed, 49 passed, build succeeds |
| Frontend (Expo) `tsc`, `eslint`, `npm test` | clean, clean, 520 passed |

Not done: screenshots, browser and physical-device checks, PostgreSQL 17 runs (CI), anything against staging or production.

### A.6 Revision 5 (PR #61, branch `feat/admin2-completion` on top of #60)
All local and offline except Google's public sign-in library; no production credentials; throwaway databases only.

| Suite | Result |
|---|---|
| Backend `backend-auth-tests.yml` list (181 files, including the new `test_admin2_completion.py`) | 2542 passed, 287 skipped (PostgreSQL or psql needed), 0 failed |
| PostgreSQL list of the `postgres` CI job (local 16.4) | 275 passed, 1 failed: `test_pgvector_ann_index_limits_for_2048_and_4096_dimensions` (local pgvector 0.6.2 has no `halfvec`, added in 0.7.0; CI uses the current `pgvector/pgvector:pg16` image). Environment-specific; fails identically on `main` |
| New PostgreSQL tests for 045, 046, 047 | 17 passed (apply, re-apply, verify, rollback keeping evidence, privileges) |
| API e2e (`tests/e2e/api_e2e.py --phase base`) on a local PostgreSQL + PostgREST + API stack with 045–047 | 132 passed, 0 failed (20 new Admin 2.0 checks) |
| Admin web lint, typecheck, unit, UI (with axe), production build | clean, clean, 30 passed, 60 passed, build succeeds (35 routes) |
| Browser verification (Chromium, production build, local full stack) | 60 passed, 0 failed; screenshots in PR #61 (`docs/admin-2-0/verification/`) |
| Frontend (Expo) `tsc`, `eslint`, `npm test` | clean, clean, 520 passed |

The search_path failure reported in revision 4 is a test-isolation defect, not a regression: `test_pg_ai_operational_state.py` applies 029 (27 SECURITY DEFINER functions with a pinned search_path) to the shared test database, and `test_pg_security_baseline.py` asserts the 001–024 baseline ("`match_word_embeddings` is the only SECURITY DEFINER function"). It fails when the 029 test runs first and passes in the CI order; reproduced identically on `main` (`d650ad2`). A second order dependency of the same kind exists on `main` (`test_pg_generation_jobs.py` before `test_pg_ai_operational_state.py` fails `test_settings_import_end_to_end_on_postgresql`). Neither is fixed here: both are outside Admin 2.0, and the fix (per-test throwaway databases, as the Admin 2.0 PostgreSQL tests use) belongs in its own PR.

## Appendix B. Guardrails for every Admin 2.0 pull request

- No production data changes, and no migrations applied outside the reviewed workflow with owner approval.
- No change to XP rules, the XP ledger, FSRS-6 or `fsrs_scheduler.py`.
- No change to subscription entitlements or the 016 RPCs. Grants and revokes only through them.
- No change to Nemotron Lightning or Bolt definitions, default routing or saved state. Only the protection in D-11 is added.
- `CONTENT_AUDIO_TTS` stays off.
- No admin access to Raman conversations, messages or feedback comments (D-06).
- Service-role credentials stay on the backend. Nothing is `NEXT_PUBLIC_`.
- Keep the Vocabist visual identity (`frontend/src/theme.ts`; DM Sans and Cormorant Garamond in the admin web).
- No merge or deploy without owner review.

## Appendix C. Change log

| Revision | Date | Change |
|---|---|---|
| 1 | 2027-01-01 | Read-only audit and proposed blueprint (workspace draft, not committed) |
| 2 | 2027-01-01 | Owner decisions D-01 to D-07 recorded; derived decisions D-08 to D-14; open items; production dependency register and migration evidence (§4); Track A security fixes separated from Track B features; schema change register; phase dependencies and acceptance criteria; Raman limited to aggregates; baseline test results. Moved to `docs/ADMIN_2_0_AUDIT_AND_BLUEPRINT.md`. |
| 3 | 2027-01-01 | Final-review corrections:<br>• the header states that the blueprint awaits final owner review;<br>• approval status per part: D-01–D-07 owner-approved, D-08–D-14 proposed, OI-01–OI-06 awaiting confirmation;<br>• D-08 is fail-closed, with a super-admin bootstrap procedure (§8.1.1, PD-15);<br>• D-09 adds grant invalidation;<br>• D-10 adds the role-change audit fields and their limits;<br>• D-11 adds demotion, the in-code protection and a safe routing fallback;<br>• D-12 adds the Raman privacy safeguards;<br>• OI-01 to OI-06 have revised recommendations, still unconfirmed;<br>• step-up returns 403, backend enforcement covers every client, and inline admin checks are converted;<br>• support sees redacted billing metadata only;<br>• `restrict` is refused in Track A. |
| 4 | 2027-01-02 | Implementation review state:<br>• header: awaiting final implementation review; PRs #58–#60 open, nothing merged, deployed or applied;<br>• implementation status table;<br>• D-08 as implemented (role entry keyed by user id plus the admin allowlist; diagnostics; recovery);<br>• D-09 adds admin removal; D-10 adds fingerprint, integrity and failure behaviour and states that history is incomplete;<br>• D-11 adds the restriction on changing protection; D-12: counts only, per-turn events not recorded;<br>• OI-01 to OI-06 recommended defaults (Google signature and session-bound nonce; step-up for protected models and privileged flags; separate announcement permissions; 12-hour admin sessions; redacted and logged support billing access; restrict refused), all awaiting owner confirmation;<br>• PD-10 and PD-15 updated. |
| 5 | 2027-01-02 | Completion state (PR #61): status table with explicit labels; Google sign-in and single-use step-up nonces (OI-01); D-10 in-app role audit; D-12 conversation-level counts and complementary suppression; new D-15 (exam review does not publish) and D-16 (in-app roles); OI-06 unchanged (still refused, reasons stated); PD-06, PD-10, SC-07, SC-08 updated; A.6 results, including the root cause of the two local PostgreSQL failures. |
