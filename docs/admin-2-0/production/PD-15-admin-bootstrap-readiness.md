# PD-15 — Admin Bootstrap Readiness (Fail-Closed RBAC)

- **Status:** **`READY FOR OWNER APPROVAL`** (code verified fail-closed on `origin/main` `f3a8423`; owner must configure hosting env vars before deploying #58+ backend)
- **Date:** `2027-01-02`
- **Production changes performed:** None (no environment variables changed, nothing deployed)

## Code Verification (`backend/admin_rbac.py`)

Verified directly from `origin/main` (`f3a8423`):

1. **No implicit `super_admin` fallback:** `parse_role_config()` fails closed — when `ADMIN_ROLES` is unset, empty, malformed, or exceeds `MAX_ENTRIES`, **nobody** holds any admin permission.
2. **Explicit per-user role assignments:** Format is `user_id:role[+role],user_id2:role`. Unknown roles grant nothing; duplicate user IDs keep only the first entry.
3. **Second allowlist cross-check:** When `ADMIN_USER_IDS` is set, any `ADMIN_ROLES` user ID not listed in `ADMIN_USER_IDS` holds **no permission**.
4. **In-app roles (`047`) disabled by default:** Only active when `ADMIN_IN_APP_ROLES=true`; `super_admin` is **never** storable in `admin_role_assignments` (enforced by SQL `CHECK`).
5. **No value leakage:** Role configuration diagnostics describe problems without printing secret values, and `_fingerprint()` uses a truncated SHA-256 digest (`rm1:...`).

## Required Hosting Environment Variables (Set in Render / Secret Manager — Never in Repo)

| Variable | Required | Notes |
|---|---|---|
| `ADMIN_EMAILS` | **Yes** | Comma-separated verified admin email allowlist |
| `ADMIN_USER_IDS` | **Strongly recommended** | Comma-separated user IDs matching `ADMIN_EMAILS` |
| `ADMIN_ROLES` | **Yes** | Explicit `user_id:super_admin` (plus any secondary roles). Keep a second owner-held `super_admin` for recovery |
| `ADMIN_SESSION_MAX_HOURS` | No | Default `12` (1–168); learner sessions unchanged |
| `ADMIN_IN_APP_ROLES` | No | Keep **unset/`false`** until `047` is applied and owner approves D-16 |
| `GOOGLE_OAUTH_CLIENT_IDS` | Only if Google admin sign-in | Existing client IDs plus admin web client ID |

## Pre-Deployment Verification Checklist

1. Confirm owner `user_id` via `GET /api/auth/me` or read-only `python backend/tools/admin_account.py diagnose <email>`.
2. Set `ADMIN_EMAILS`, `ADMIN_USER_IDS`, and `ADMIN_ROLES` in the hosting platform.
3. After deploying to staging/production, verify:
   - `GET /api/admin/me` returns `"roles": ["super_admin"]` with no `"no role"` problem.
   - An allowlisted account without a role in `ADMIN_ROLES` receives `403 permission_required`.
   - `GET /api/admin/providers/readiness` reports zero role configuration problems.
4. **Recovery if locked out:** Update `ADMIN_ROLES` in the hosting platform and restart (no API bypass exists).
