# Production Configuration & Deployment Readiness Audit

> **CRITICAL INFRASTRUCTURE NOTE:** Per `docs/RENDER.md` and `render.yaml`, the live Render service `vocabist-api-staging` (`https://vocabist-api-staging.onrender.com`, Singapore `0.5c-512mb`, `branch: main`) is **connected directly to the production Supabase PostgreSQL database**. Treat all changes affecting Render or Supabase as production-impacting.

## 1. Environment & App Configuration Audit

- **Frontend / Mobile App (`frontend/app.json`, `frontend/src/startup/startup.ts`):**
  - **Package / Application ID:** `com.vocabist.app`
  - **Versioning:** `version: "1.1.0"`, `android.versionCode: 2` (`runtimeVersion: { policy: "appVersion" }`).
  - **Production API endpoint:** `PRODUCTION_API_URL = 'https://vocabist-api-staging.onrender.com'` baked into `android-apk.yml` builds (`api_url` verified in `build-report.txt`; `info_10.0.2.2_mentions_in_bundle: 0`, `EXPO_PUBLIC_ALLOW_SERVER_OVERRIDE` unset in preview/production).
  - **Theme config alignment:** Fixed stale `primaryColor: "#0B2545"` -> `"#0E6B6E"` in `frontend/app.json` while keeping `backgroundColor: "#FDF8F2"` locked to the owner-approved logo `assets/brand/manifest.json` (`brand.test.mjs`).
  - **Diagnostics banner:** Disabled in release builds (`build-report.txt: diagnostics: banner disabled (release build)`).
- **Backend / Render Configuration (`render.yaml`, `backend/server.py`):**
  - `DB_BACKEND=supabase` required at startup (fail-closed if unset).
  - Single-instance constraint enforced (`0.5c-512mb`, no `numInstances` scaling) so per-instance AI platform breaker/state aligns cleanly; `ai_state_mode: database` verified live on `/readyz`.
  - Health probes: `/healthz` (`0.3155s`, fast no-DB liveness) and `/readyz` (`0.5491s`, verifies DB + NVIDIA + `ai_state`).
  - Rate limiting active across `register_ip`, `register_global`, `login`, `google_ip`, `account_delete_user`, `password_change_user`, and `raman`.
  - CORS: `CORS_ORIGINS` defaults to `"*"` (bearer-token Authorization headers, no cookies). Setting an explicit origin allowlist (`CORS_ORIGINS`) is recommended if a production web frontend is exposed, though mobile native requests do not depend on browser CORS.
  - Authentication providers (`GET /api/auth/providers`): `{"email":true,"google":false}` — Google button remains cleanly hidden until `GOOGLE_OAUTH_CLIENT_IDS` is intentionally enabled.

## 2. Secrets, Credentials & Dependency Security Audit

- **Tracked repository scan:** `scripts/secret_check.py` + `gitleaks` (`secret-scan.yml`, run `52913826904` passed on `main` and re-verified on PR branch). Zero secrets or credentials present in tracked files or build logs.
- **Historical note:** `.gitleaksignore` records only fingerprinted pre-rotation incident lines documented in `docs/SECURITY_INCIDENT_2026-12_DB_PASSWORD.md`.
- **Frontend production dependencies (`npm audit --omit=dev`):**
  - **Resolved in PR #44 (`frontend/package-lock.json`):** Non-breaking lockfile refresh (`npm audit fix --package-lock-only --ignore-scripts`, verified reproducible with clean `npm ci`) upgraded:
    - `js-yaml`: `4.3.2` -> `4.3.3` (`GHSA-2xrw-5p2q-h55j` high, via `@expo/cli -> @expo/xcpretty` and dev `@eslint/eslintrc`)
    - `ws`: `7.5.14` -> `7.5.16` (via `react-native`, `metro`, `@react-native/dev-middleware`, `react-devtools-core`) & `8.23.1` -> `8.23.4` (via `@expo/cli`, `@expo/ws-tunnel@2.1.2`), resolving `GHSA-rx28-c24h-x234`, `GHSA-w7p6-25gg-jppr`, `GHSA-8862-65x6-997w`, `GHSA-25qv-j4h4-x525`
    - `ua-parser-js`: `1.0.41` -> `1.0.42` (`GHSA-xmcr-vgrj-vxj8` moderate, via `react-native-web -> fbjs`)
    - `@isaacs/nonrecursive-glob-match`: `1.1.10` -> `1.1.14` (`GHSA-69rp-mmxg-f33g` moderate, via `minimatch`)
  - **After fix:** `npm audit --omit=dev --audit-level=high` exits `0` (`0 critical`, `0 high`, `12 moderate` — all remaining 12 moderate items are build/CLI/SDK-pinned `glob`/`minimatch`/Expo CLI toolchain packages whose only listed upgrade is a breaking major jump to `expo@58.1.5`). `frontend/package.json` `overrides` allowlist remains 100% intact.
- **Backend dependencies:** Audited via `dependency-audit.yml` (`pip-audit -r backend/requirements.txt` and `backend/constraints.txt`).

## 3. Database & Migration Readiness

- **Applied production-track baseline (`backend/migrations/000..024`):**
  - `000`–`024` cover core users, words, progress, analytics, `010` password reset tokens, `011` profile preferences, `012` atomic new-word allowance, `013` atomic answers/XP/daily plans, `014` atomic session completion, `015` continuity, `016` entitlement security, `017` FSRS review state, `018` vocabulary enrichment, `019` RLS baseline, `020` hashed session tokens, `021` reading/content model, `022` learning paths & scenarios, `023` expressions/comparisons, `024` content prereviews.
- **Proposed/Deferred migrations (`backend/migrations/proposed/025..044`):**
  - Audited `025`–`044` (paired with `*_rollback.sql` scripts), covering avatars (`025`), AI jobs/state (`027`, `029`), Track B collections (`030`), security & email verification (`031`), disabled R2 TTS cache (`032`), adaptive & exam intelligence (`033`–`035`), Raman (`036`), and deferred Games/Personal/Offline/Social/XP-hardening (`037`–`044`).
  - **No migration needed for this PR:** All fixes in `feat/product-excellence-release-readiness` require **zero** database schema changes.
  - **Play-launch blocker check:** If live email verification, Games, Offline, or Social XP are switched on in production later, corresponding `031`/`037..044` migrations must be reviewed and applied via the gated `prod-db-migrations.yml` / `prod-db-031-044.yml` workflow after a verified backup (`prod-full-db-backup.yml`) — **never** manually or from this PR.

## 4. Deployment Safeguards & Rollback Plan (Draft — No Auto-Deploy)

1. Verify source commit SHA, green CI (`Frontend checks`, `Backend & Auth Tests`, `Secret scan`, `Android preview APK`), and backup confirmation (`prod-full-db-backup.yml`).
2. Note Render service `vocabist-api-staging` currently auto-deploys `backend/` commits on `main` merge (`render.yaml: autoDeployTrigger: commit`). Only merge after owner review; verify `/healthz` + `/readyz` post-merge; roll back cleanly via git revert + Render previous deploy if `/readyz` degrades.
