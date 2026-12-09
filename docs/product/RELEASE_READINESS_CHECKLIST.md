# Release readiness checklist (Phase 9)

Status at the end of Phase 9. Each line says what the evidence is and who verified it:
**Kiro** (read or ran in this environment), **CI** (GitHub Actions), **Owner device**,
**Production credentials**, **Production operator**, **Business/legal**.
`[x]` done with evidence, `[~]` partly, `[ ]` open.

## Product

- [x] Core learning journeys work in automated tests: sign-up, login, session, answers,
  completion, Smart Review, paths, reading, lookup, Learn from Text (CI: API end-to-end 101/101,
  emulator end-to-end journeys).
- [x] No fake feature claims: speaking shows "Listen & Repeat" and no score without Azure;
  AI features show their unavailable state without NVIDIA (Kiro, CI; Phases 6-7).
- [x] Pro cannot be bought without a payment provider: no prices, plans or purchase buttons
  (F-10, `e936c93`, tested). **Business:** connect RevenueCat before selling.
- [~] Legal and privacy texts match the app's behaviour, but are drafts until the owner's
  details are set and reviewed (F-01). **Business/legal.**
- [x] Daily-goal definitions unchanged (approved in `97f6c62`): words practised = unique new
  and reviewed words, once per local day; new words learned and reviews completed are separate;
  speaking, reading and lookups do not add to them (Kiro: no change to the counting code in
  Phases 7 and 9; CI: `test_learning_day_counts.py`, `test_home_summary.py`,
  `test_speaking_api.py`, `test_phase6_reading.py`). Listening questions are ordinary practice
  answers, as before.

## Mobile

- [x] Android arm64 APK builds, passes `verify-apk.sh` and installs on the emulator (CI run
  48291162887, SHA-256 `5d685d79…2c091c4d`).
- [x] Emulator smoke and end-to-end tests (x86_64 build of the same code): CI run 48291964467,
  success on the first attempt (UI end-to-end 31/31, NVIDIA stub 2/2, admin 7/7).
- [ ] Physical Android ARM64 test: **pending** (F-90, `docs/PHYSICAL_DEVICE_TEST_CHECKLIST.md`).
  **Owner device.**
- [ ] iPhone test: **pending**; no iOS build exists in CI. **Owner device** and an Apple
  developer account.
- [~] Startup, session persistence, critical journeys: verified on the emulator only.
- [x] Audio and microphone limits documented (Phase 7 report; checklist section 6).
- [~] Dark mode and profile photo: built and tested in code; not yet seen on a phone (checklist). Profile photos need the owner-approved migration 025.

## Backend

- [x] Backend tests pass (CI run 48291964379: 962 passed).
- [x] PostgreSQL integration passes (same run: 132 passed, 2 deselected; performance 2 passed).
- [x] API end-to-end passes against a container (base 101/101, NVIDIA stub 17/17, 24/24).
- [x] Production configuration documented: `render.yaml`, `docs/RENDER.md`,
  `docs/PROVIDER_CONFIGURATION.md`, environment variable names below.
- [x] No unapproved production change in Phases 1-9 (Kiro: no deploy, no production migration,
  no environment change; every commit carries `[skip render]`).

## Security

- [x] Secret scanning green: tracked-file checker and gitleaks over the tree and full history
  (CI run 48289839858 and later). Only vendored third-party packages of the Cloudflare proof of
  concept are excluded; one reviewed non-secret is listed.
- [x] No secrets committed in Phases 1-9 (Kiro: `scripts/secret_check.py --staged` before each
  commit; CI scan).
- [~] Open security findings have an owner and an action (audit, "Security observations"):
  database password rotation (**Production operator**), session cleanup cron (**Production
  operator**), legal texts (**Business/legal**), per-process limits before scaling.
- [x] No known critical issue silently accepted: the database password exposure is listed
  in `.gitleaksignore` only as a historical finding and is an open owner action.

## Operations

- [x] Deployment steps: `docs/RENDER.md`, `docs/DEPLOYMENT.md`. Render auto-deploys commits on
  `main` unless the message has `[skip render]`.
- [x] Rollback: `docs/PRODUCTION_RELEASE_CHECKLIST.md` section 9 (redeploy the previous commit
  in Render; no down migrations needed for an API rollback).
- [x] Health checks: `/healthz` (process, used by Render), `/readyz` (database within 5 s).
  Recommendation: an uptime monitor on `/readyz` (**Production operator**).
- [x] Backup and recovery: `docs/SUPABASE_BACKUP_AND_RECOVERY.md`. On the Free plan there are no
  downloadable daily backups; a logical dump before every migration is required.
  **Production operator:** confirm the plan and take a dump before the next migration.
- [x] Environment variables (names only; values in Render, never in the repository):
  `DB_BACKEND` (must be `supabase`), `SUPABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY`,
  `NVIDIA_API_KEY`, `ADMIN_EMAILS`, `ADMIN_USER_IDS`, `REVENUECAT_SECRET_API_KEY`,
  `REVENUECAT_WEBHOOK_AUTH`, `REVENUECAT_ENTITLEMENT_ID`, `FSRS_DESIRED_RETENTION`,
  `FSRS_MAX_INTERVAL_DAYS`, `GOOGLE_OAUTH_CLIENT_IDS`, `CORS_ORIGINS`, `PUBLIC_API_URL`,
  `EMAIL_PROVIDER`, `RESEND_API_KEY`, `EMAIL_FROM`, `PASSWORD_RESET_URL_BASE`,
  `PASSWORD_RESET_TTL_MINUTES`; for speaking `AZURE_SPEECH_KEY`, `AZURE_SPEECH_REGION` (not in
  `render.yaml` yet); optional `TTS_VOICE`. App build values `EXPO_PUBLIC_*` in
  `docs/PRIVACY_FACTS.md`.
