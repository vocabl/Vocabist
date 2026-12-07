# Security release checklist

Nothing in this release has been deployed. Migrations ran only on throwaway CI
databases. The release commit and the APK built from it are named in the final release
report (the Android workflows run on every commit that changes `frontend/`; use the run
whose commit equals the `main` HEAD you deploy).

## Fixed in this release

| Area | Change | Details |
|---|---|---|
| Web framework | FastAPI 0.110.1 -> 0.164.0, Starlette 0.37.2 -> 1.10.0 (8 Starlette advisories); startup via lifespan; streaming body limits (12 MB app, 9 MB PDF) | `SECURITY_BACKEND_DEPENDENCIES.md` |
| Legacy driver | pymongo 4.6.3 -> 4.18.3, motor 3.3.1 -> 3.7.1 (5 advisories) | same |
| Reproducible builds | `backend/constraints.txt` pins all 50 runtime packages; `pip-audit`: 0 findings | same |
| Session tokens | stored as SHA-256 only; old sessions keep working and are upgraded on use; migration 020 hashes the rest | `SESSION_TOKEN_SECURITY.md` |
| Password change | now ends every other session of the account (this device stays signed in) | same |
| App dependencies | `npm audit`: 6 (3 high, 3 moderate) -> 0; dev tooling 2 low -> 0; no Expo SDK upgrade | `SECURITY_MOBILE_DEPENDENCIES.md` |
| Database permissions | role-level tests as anon / authenticated / service_role; SECURITY DEFINER audit; fixed `search_path` for the last two helpers (019, 015) | `SUPABASE_SECURITY_VERIFICATION.md` |
| Seeding | an empty database could not be seeded (missing `canonical_key`) | found by the new Docker smoke test |

## Unresolved

- Production Supabase configuration is unverified until you run the read-only queries.
- Failed-sign-in limits are per API instance (memory).
- MongoDB/Motor remain as the legacy backend; uvicorn 0.25.0 is old (no advisory).
- No physical-device test; emulator only. Login/logout/session restoration on a device
  are manual checks (the emulator test does not sign in, to avoid writing to production).
- Payments remain postponed; entitlements are unchanged.

## Migrations

| Order | When | Files |
|---|---|---|
| 1 | before deploying the API | 010-019, 021 and 022, skipping those already applied (`PRODUCTION_READINESS_DATABASE.md`, `LEARNING_PLATFORM.md`) |
| 2 | after the API is live and an existing session still works | 020 |

## Your manual steps

### Supabase (before the deploy)

1. Backup or point-in-time-recovery window.
2. Run the read-only queries in `SUPABASE_SECURITY_VERIFICATION.md` and keep the output.
3. Apply 010-019, 021 and 022 as needed, then `NOTIFY pgrst, 'reload schema';`.
4. Re-run the verification queries: queries 1-6 return no rows (query 5: only
   `match_word_embeddings`).

### Render

1. No new environment variable is required. Do not set any `REVENUECAT_*` or
   `VOCABIST_DEV_MOCK_PAYMENTS`. Recommended: `ADMIN_USER_IDS`.
2. Manual Deploy of the release commit on `vocabist-api-staging` (the live production
   service). The image now installs with `constraints.txt` and needs no other change.
3. Smoke tests (`PRODUCTION_RELEASE_CHECKLIST.md` step 7), plus: sign in with a test
   account on an existing device: still signed in (old token accepted and upgraded).

### Supabase (after the deploy)

1. Run `020_hash_session_tokens.sql`.
2. Query 7 of `SUPABASE_SECURITY_VERIFICATION.md`: `raw` = 0. The app stays signed in.

### Android

Install the release-candidate APK (`vocabist-preview-arm64`, from the `Android preview
APK (arm64)` run on the release commit) and run the checklist in
`ANDROID_RELEASE_VALIDATION.md`, including: sign in, close and reopen (still signed in),
sign out, wrong password 11 times (the 11th shows "Too many sign-in attempts. Try again
in N minutes.").

## Rollback

- **Before 020:** roll the API back on Render to the previous deploy. Every session the
  new API created or upgraded (any device used since the deploy) is hashed and stops
  working: those users sign in again. Sessions not used since the deploy keep working.
  Migrations 010-019, 021 and 022 are additive and safe with the previous API.
- **After 020:** roll back only to this release or later. An older API cannot read hashed
  tokens and would sign everyone out. If an older release is unavoidable, accept that all
  users sign in again; no data is lost.
- Dependencies: the previous image is still available on Render (redeploy it). The code
  change for Starlette 1.x (lifespan) is not compatible with Starlette 0.37, so revert
  the requirement and the code together (revert the commit), never one alone.
