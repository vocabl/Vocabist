# Admin 2.0 — Final Production Activation Report

- **Date (UTC):** `2027-01-02T10:14:00Z`
- **Authoritative `origin/main` baseline:** `0ea95fb20a8d9a4ca5c816406ff215ab86dcfbe3` (PRs #57–#67 all **MERGED**)
- **Production project fingerprint:** `37c182885dcecd46c8369e28562a6d4eb99b7e247a03ba376717e16af631065d` (PostgreSQL `17.6`, TLS `verify-full`)
- **Production DB changes performed in this pass:** **NONE** (`045`–`047` were already applied & verified prior to this pass and were **not** rerun)

---

## 1. PR & Migration Baseline (Confirmed Live)

### PRs #57–#67 (All `MERGED`)
| PR | Merge Commit | Merged At (UTC) |
|---|---|---|
| #57 | `5e0bb32` | `2027-01-02T07:36:07Z` |
| #58 | `bdbd3ec` | `2027-01-02T07:37:06Z` |
| #59 | `6d9fd6d` | `2027-01-02T07:37:37Z` |
| #60 | `47acc1d` | `2027-01-02T07:38:02Z` |
| #61 | `89a4c27` | `2027-01-02T07:38:37Z` |
| #62 | `f3a8423` | `2027-01-02T07:52:01Z` |
| #63 | `d04fb96` | `2027-01-02T08:55:50Z` |
| #64 | `f09b40c` | `2027-01-02T09:10:15Z` |
| #65 | `f6b1289` | `2027-01-02T09:27:49Z` |
| #66 | `b4c2a80` | `2027-01-02T09:40:43Z` |
| #67 | `0ea95fb` | `2027-01-02T09:46:32Z` |

### Migrations 045–047 Live Production Runs (All `success`, NOT Rerun)
| Stage | Run ID | Created (UTC) | Status | Verification Token | XP Baseline (`users,xp,profiles,xp`) |
|---|---|---|---|---|---|
| `precheck` | [`53280660900`](https://github.com/vocabl/Vocabist/actions/runs/53280660900) | `2027-01-02T09:49:42Z` | `OK` | All 11 `045`–`047` objects `false` | — |
| `apply-045` | [`53281655467`](https://github.com/vocabl/Vocabist/actions/runs/53281655467) | `2027-01-02T09:59:48Z` | `APPLIED_AND_VERIFIED` | **`M045_FUNCTIONAL_OK`** | `134,1543,108,1543` |
| `apply-046` | [`53282427043`](https://github.com/vocabl/Vocabist/actions/runs/53282427043) | `2027-01-02T10:06:54Z` | `APPLIED_AND_VERIFIED` | **`M046_FUNCTIONAL_OK`** | `134,1543,108,1543` |
| `apply-047` | [`53282516879`](https://github.com/vocabl/Vocabist/actions/runs/53282516879) | `2027-01-02T10:07:43Z` | `APPLIED_AND_VERIFIED` | **`M047_FUNCTIONAL_OK`** | `134,1543,108,1543` |

- **Backup #6 (PD-11 `PASS`):** [`53278619632`](https://github.com/vocabl/Vocabist/actions/runs/53278619632) (`id: 18457679279`, `20,386,558` bytes, 94/94 tables, `1,543`/`1,543` XP, expires `2027-01-16T09:34:56Z`).
- **PD-01 (`PASS`):** [`53276605476`](https://github.com/vocabl/Vocabist/actions/runs/53276605476) (`PG 17.6`, `37c18288`, `TLS verify-full`, `003`/`004`/`006`/`016`/`017`/`018` + `025`–`044` `APPLIED`).
- **PD-12 (`WAIVED BY OWNER`):** Hosted isolated staging rehearsal was **not** performed; mitigated by CI PG16/PG17 suites, PD-01, PD-11, SHA-256 pinning, and non-destructive rollbacks.

---

## 2. Deployment & Live Endpoint Verification

### Backend — `https://vocabist-api-staging.onrender.com` (Live)
- `GET /healthz` → **`HTTP 200`** `{"status":"ok"}`
- `GET /api/admin/me` (unauth) → **`HTTP 401`** `{"detail":"Not authenticated"}`
- `GET /api/admin/flags` (unauth) → **`HTTP 401`** `{"detail":"Not authenticated"}`
- `GET /api/admin/audit` (unauth) → **`HTTP 401`**
- `GET /api/admin/support/cases` (unauth) → **`HTTP 401`**
- `GET /api/admin/exams/review/items` (unauth) → **`HTTP 401`**
- **Config gap found & documented:** `render.yaml` previously listed `ADMIN_EMAILS` and `ADMIN_USER_IDS` but omitted `ADMIN_ROLES`, `ADMIN_SESSION_MAX_HOURS`, and `ADMIN_IN_APP_ROLES`. Added as `sync: false` entries (never overwrites dashboard values).

### Admin Web — `https://vocabist-admin.vercel.app` (Live)
- Vercel deployment on `0ea95fb`: **`success`** ([deployment](https://vercel.com/vocabist/vocabist-admin/ENDPKC8GSHcL7mB6fAa9FmC67WM1))
- `GET /` → **`HTTP/2 307`** → `/login` (protected route gate active)
- `GET /login` → **`HTTP/2 200`**
- **Live security headers verified:** `Content-Security-Policy` (nonce + `strict-dynamic`, `frame-ancestors 'none'`, `object-src 'none'`, `upgrade-insecure-requests`), `Strict-Transport-Security: max-age=63072000; includeSubDomains`, `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`, `Cross-Origin-Opener-Policy: same-origin`, `Cross-Origin-Resource-Policy: same-origin`, `Permissions-Policy: camera=(), microphone=(), geolocation=(), payment=(), usb=()`, `X-Robots-Tag: noindex, nofollow`, `__Host-vx_csrf` (`SameSite=Strict; Secure`).
- **Live observation:** CSP/COOP are strict (`script-src 'self' 'nonce-...' 'strict-dynamic'`, `COOP: same-origin`), indicating `GOOGLE_OAUTH_CLIENT_ID` is not currently configured in Vercel (password login active; Google sign-in pending owner env config).

---

## 3. Automated Verification Results

| Suite | Environment | Result |
|---|---|---|
| Backend CI (`test`, `postgres` PG16, `postgres17` PG17, `e2e-api`, `docker`, `powershell-5-1`) | GitHub Actions run [`53278418963`](https://github.com/vocabl/Vocabist/actions/runs/53278418963) (`f6b1289`, identical code to `0ea95fb`) | **6 / 6 `success`** |
| `apps/admin-web`: `lint` (`--max-warnings 0`), `typecheck` (`tsc --noEmit`) | Local VM | **PASS** |
| `apps/admin-web`: `test:unit` | Local VM | **`30 passed, 0 failed`** (`462ms`) |
| `apps/admin-web`: `test:ui` (`vitest run`) | Local VM | **`8 / 8 files, 60 passed, 0 failed`** (`13.39s`) |
| `frontend` (Expo): `typecheck` (`tsc --noEmit`) | Local VM | **PASS** |
| `frontend` (Expo): `tests/admin2-mobile.test.mjs` | Local VM | **`6 passed, 0 failed`** (`219ms`) |
| Local backend RBAC pytest (`test_admin2_*.py`) | Local VM | Not runnable locally (`fastapi` not installed in global VM python; verified in CI run `53278418963`) |
| Physical Android device testing | — | **NOT DEVICE VERIFIED** |
| Authenticated live browser / Google OAuth sign-in | — | **NOT LIVE GOOGLE VERIFIED** |

---

## 4. Administrator Bootstrap & Remaining Owner Actions

No secrets, emails, user IDs, or Render/Vercel API tokens exist in this VM. Confirm the following directly in the hosting dashboards:

1. **Render Dashboard (`vocabist-api-staging` → Environment):**
   - Verify/set `ADMIN_EMAILS`, `ADMIN_USER_IDS`, and **`ADMIN_ROLES`** (`user_id:super_admin`; fail-closed if unset).
   - Keep **`ADMIN_IN_APP_ROLES`** unset/`false` until D-16 is explicitly approved.
   - Optionally set `ADMIN_SESSION_MAX_HOURS` (default `12`).
   - Optionally set `GOOGLE_OAUTH_CLIENT_IDS` if enabling Google admin sign-in.
2. **Vercel Dashboard (`vocabist-admin` → Settings → Environment Variables):**
   - Confirm `ADMIN_BACKEND_URL=https://vocabist-api-staging.onrender.com` and `ADMIN_WEB_ORIGIN=https://vocabist-admin.vercel.app`.
   - Optionally set `GOOGLE_OAUTH_CLIENT_ID` if enabling Google admin sign-in.
3. **Authenticated Smoke Check (Owner Browser):**
   - Sign in at `https://vocabist-admin.vercel.app/login` with the bootstrapped `super_admin` account.
   - Verify `GET /api/admin/me` returns `"roles": ["super_admin"]` with zero config problems.
   - Verify step-up prompt, audit log entry creation, support/flags/announcements/exam-review screens, and confirm an ordinary learner receives `403`.
4. **Optional Future Security Hardening (Separate Approval):**
   - Provision dedicated least-privilege `vocabist_audit_ro` role for future read-only DB audits.

---

## 5. Rollback Reference (Do Not Run Unless Authorized)

- **Code rollback:** Revert deployment in Render / Vercel to previous commit SHA.
- **Database rollback (only if explicitly approved; non-destructive — renames evidence tables):**
  `047_admin_roles_and_exam_review_rollback.sql` → `046_admin_platform_rollback.sql` → `045_admin_security_foundation_rollback.sql`.
