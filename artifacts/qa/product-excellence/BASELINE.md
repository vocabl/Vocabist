# Product Excellence — Merged Baseline Verification

## 1. Repository & Branch State

- **Baseline branch:** `main`
- **Baseline commit SHA:** `a11c5809143c3f93fcb2619ade0aac4b2f438f34`
- **Working branch:** `feat/product-excellence-release-readiness` (cleanly branched from `a11c5809143c3f93fcb2619ade0aac4b2f438f34`)
- **Upstream visual redesign PRs confirmed merged in `main`:**
  - **PR #42** (`feat/playful-precision-redesign`) — merged commit `4b7cad1104c218a278ec7af2c54f106ae292ec4f` at `2026-12-31T06:03:39Z`
  - **PR #43** (`feat/playful-intelligence`) — merged commit `a11c5809143c3f93fcb2619ade0aac4b2f438f34` at `2026-12-31T06:10:47Z`
- **Playful Intelligence presence verified in `main`:**
  - `frontend/src/theme.ts`: Warm Ivory-Chalk daylight canvas (`#FAF8F4`), Deep Teal-Ink dark mode (`#0C141D`), Deep Lagoon Teal (`#0E6B6E`) primary, Coral-Tangerine (`#C4410A` / `#FF6B35`) accent, `Outfit` display + `DM Sans` body typography.
  - Note discovered in `frontend/app.json`: `primaryColor` still held legacy `#0B2545` while `backgroundColor` was `#FDF8F2` (locked to `assets/brand/manifest.json` `background_hex` for the owner-approved logo). Updated `primaryColor` to `#0E6B6E` on the working branch.

## 2. Baseline `main` GitHub Actions Evidence (`a11c5809143c3f93fcb2619ade0aac4b2f438f34`)

| Workflow | Run ID | Status | Scope Verified |
| --- | --- | --- | --- |
| Secret scan | `52913826904` | `success` | Tracked files `secret_check.py` + `gitleaks` |
| Frontend checks | `52913826905` | `success` | Node unit suite, `tsc --noEmit`, `eslint .`, `expo install --check` |
| Android preview APK (arm64) | `52913826906` | `success` | Arm64 preview APK build + emulator install check |
| Android emulator smoke test | `52913826935` | `success` | 47/47 UI checks, 129/129 API checks against throwaway Postgres + PostgREST |

## 3. Baseline Android Preview APK Inspection (`52913826906`)

Inspected downloaded artifact `vocabist-preview-arm64/build-report.txt`:
- **Package ID:** `com.vocabist.app`
- **Version:** `versionName: 1.1.0`, `versionCode: 2`
- **ABI / Architecture:** `arm64-v8a`
- **Size:** `52,480,824` bytes (`~50.05 MiB` / `51M` on disk)
- **SHA-256:** `239749a06128667e4bc13b823bd2f95db97b5abeb2155c6eb55f4c62f80b1500`
- **API URL baked into bundle:** `https://vocabist-api-staging.onrender.com` (`info_10.0.2.2_mentions_in_bundle: 0`, `diagnostics banner disabled`)
- **Signing status:** `CN=Android Debug` (`signing: DEBUG key (installable preview, NOT a Play Store release signature)`)

## 4. Baseline Local & Live API Checks

- **ADB device discovery (`adb devices -l`):** Empty — zero physical Android devices attached in this remote VM environment.
- **Backend unit/in-memory pytest baseline (`DB_BACKEND=mongo VOCABIST_ALLOW_LEGACY_DB=1 FSRS_REFERENCE_REQUIRED=1`):** `1970 passed, 16 skipped` in `359.62s`.
- **Frontend suite gap discovered on `main`:** `frontend/tests/adaptive-intelligence.test.mjs` and `frontend/tests/m1-core-mastery.test.mjs` (3 passing tests) existed in `frontend/tests/` but were omitted from `frontend/package.json`'s `"test"` script (`448` executed vs `451` total). Added both to `"test"` on the working branch.
- **Read-only Render API checks (`https://vocabist-api-staging.onrender.com`):**
  - `GET /healthz`: `200` in `0.3155s`
  - `GET /readyz`: `200` in `0.5491s` (`{"status": "ok", "checks": {"database": true, "nvidia_configured": true, "ai_state": true, "ai_state_mode": "database"}}`)
  - `GET /api/auth/providers`: `200` in `0.2661s` (`{"email":true,"google":false}`)
- **Core architecture & product invariants confirmed:**
  - Auth: Custom bearer-token session + bcrypt hashing + optional Resend password reset; Google sign-in hidden on mobile (`google: false`).
  - Scheduling & XP: `fsrs_scheduler.py` (`FSRS-6`) is the sole scheduling authority; XP `+10` correct / `+2` incorrect enforced server-side with atomic RPCs (`013_atomic_answers_xp_and_daily_plans.sql`, `014_atomic_session_completion.sql`); TTS remains disabled; Games/Offline/Social remain deferred (`proposed/037..044` not required for core launch).
