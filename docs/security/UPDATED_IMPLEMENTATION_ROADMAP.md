# Updated implementation roadmap (after security remediation, 2026-12-07)

Supersedes section 7 of the audit. Items marked **done** were implemented on `security/remediation-2026-12`.

## Phase 0: operator actions (this week, before or with the release)
| # | Item | Status |
|---|---|---|
| 0.1 | Rotate the Supabase DB password; confirm the old one is rejected (runbook A1) | **open** |
| 0.2 | Delete all sessions; decide on service-role key rotation (A2) | **open** |
| 0.3 | Apply migration 023 (A3) | **open** (blocks the deploy order) |
| 0.4 | Set `ADMIN_USER_IDS`; unset `FORWARDED_ALLOW_IPS`; review `CORS_ORIGINS`; confirm email provider (A4) | **open** |
| 0.5 | Merge the branch; run the post-deploy checks (A5) | **open** |
| 0.6 | Remove the leaked test accounts (A6) | **open** |
| 0.7 | Enable GitHub secret scanning and push protection (A7) | **open** |
| 0.8 | Run the production RLS verification queries (A9) | **open** |

## Phase 1: security hardening (code)
| Item | Status |
|---|---|
| Trusted client IP, shared rate limits (SEC-02, 03) | **done** |
| Email verification, admin identity, Google linking (SEC-04) | **done** |
| Async bcrypt (SEC-05), PDF handling (SEC-06), Pro exam enforcement (SEC-07) | **done** |
| AI allowances and input caps (SEC-08) | **done** |
| Docs off, headers, CORS (SEC-09, 10, 11), filter quoting (SEC-12), outbound URL checks, pinned actions (SEC-16) | **done** |
| Test credentials removed (SEC-13), password rules (SEC-14) | **done** |
| In-app prompt to verify email and a resend button (uses `POST /auth/email/resend`) | next |
| Surface the new responses in the app: `QUOTA_EXCEEDED` (upgrade hint), `ai_limited`, `semantic_limited`, 403 `PRO_REQUIRED` | next (UI work) |
| Android App Links / iOS Universal Links for the reset link (SEC-15); needs a domain | blocked on domain |
| Daily AI spend cap and kill switch; cost estimate in `ai/usage.py` ("Unavailable" today) | next |
| Session hardening: sliding expiry, "sign out everywhere", device list; breached-password check | later |
| Publish imported words as REVIEW or private to the importer (SEC-17) | product decision |
| DNS-aware SSRF protection for audio URLs; crafted-PDF stress test | later |
| Move `ai/state_store` (config, usage, jobs) from local files to Supabase tables so limits, usage and routing survive restarts and a second instance | next |

## Phase 2: launch readiness (from the audit, unchanged)
Purchase SDK and paywall or remove Pro claims; publish reviewed content (20 published words) and page the `words` reads
before 1,000 rows; crash and latency reporting; 1024x1024 icons; choose one host and the Supabase region; remove Mongo/
dual-write code and legacy tests after confirming no import; unused packages.

## Phase 3: performance (from the audit, unchanged)
`asyncio.gather` in Home/Mission/Progress handlers, per-request progress cache, column lists instead of `select *`,
client request cancellation and retry with backoff, `halfvec` index when vectors pass ~10k, low-end Android test plan.

## Release notes for support and QA
- Passwords chosen from now on need 8+ characters (existing passwords keep working).
- Registration sends a confirmation email; learners can keep studying without confirming.
- A student who registered with a password, never confirmed, and later uses Google with the same address keeps progress but must use Google or "Forgot password".
- Free students see 3 page scans a day, 20 AI dictionary look-ups a day, 150 meaning searches an hour; exam word lists for GRE/GMAT are Pro.
- Limits are configurable on Render with `RL_*` variables.
