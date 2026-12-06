# Web Admin Dashboard: findings and implementation plan

Status: **plan only.** Nothing has been built, deployed or changed in the live app or the backend.

## What exists today (inspected on `main`)

### Server-side authorisation (`backend/admin_routes.py`)

- All 31 routes live under `/api/admin/*`.
- Each one depends on `get_current_admin`:
  1. It runs the normal `get_current_user`, which looks up the DB-backed session token (7-day expiry).
  2. It then requires the user's email to be in the **`ADMIN_EMAILS`** environment allowlist.
  3. If not, it returns **403** (401 without a token).
- No client-side check grants access.
- `GET /api/admin/me` returns `{is_admin, email}` so a client can decide whether to *show* admin UI. Access is still enforced per request.
- **Verified live (read-only):** `GET https://vocabist-api-staging.onrender.com/api/admin/me` without a token returns **401**.
- **Not verified:**
  - That `imsunil0202@gmail.com` exists in the Supabase `users` table. The read-only database query was blocked by Kiro's security policy, because it needs the service-role key.
  - That this address is in `ADMIN_EMAILS` on Render. Dashboard values aren't readable from here, and the local `backend/.env` doesn't define `ADMIN_EMAILS`.
  - Check both under Render → `vocabist-api-staging` → Environment.

### Admin API capabilities

| Area | Endpoints |
|---|---|
| Overview | `GET /dashboard` (vocabulary counts by status and provenance, AI model and job summary) |
| AI Gateway | `GET /ai/providers`, `GET /ai/models`, `POST /ai/models/{key}/toggle`, `POST /ai/models/{key}/ping`, `GET`/`PUT /ai/routing`, `GET /ai/usage`, `GET /ai/insights` |
| AI tools | `POST /ai/translate`, `POST /ai/embed`, `POST /ai/multimodal/extract` |
| Vocabulary | `GET /vocabulary/review`, `GET /vocabulary/all`, `GET /vocabulary/{id}`; `POST /vocabulary/{id}/{regenerate,approve,publish,reject,archive}`; `POST /vocabulary/bulk-{generate,approve,reject}` |
| Jobs | `GET`/`POST /ai/jobs`, `GET /ai/jobs/{id}`, `POST /ai/jobs/{id}/cancel`; `GET /embeddings/status`, `GET`/`POST /embeddings/jobs` |
| Users | **None.** There are no admin endpoints for listing, searching or managing users |

### Mobile Admin Control Center (`frontend/app/admin/*`)

- **Entry point:** **Profile → Admin**, shown only when `/api/admin/me` reports `is_admin` (`frontend/app/(tabs)/profile.tsx`). I found no admin link in the Progress tab.
- **Screens:** `index`, `models`, `routing`, `usage`, `jobs`, `review`, `embeddings`, `insights`. About 1,100 lines in total, plus `src/components/admin/AdminUI.tsx`.
- **API client:** all calls go through `frontend/src/api/admin.ts` (`adminApi.*`) and the shared `src/api/client.ts`.

### Web readiness of the existing Expo app

- The app is already set up for web:
  - `react-native-web` and `react-dom` are dependencies.
  - `app.json` → `web.bundler: metro`, `output: single`.
  - `package.json` has a `web` script.
  - `client.ts` already branches on the web platform: the token goes to browser storage instead of SecureStore, and `EXPO_PUBLIC_BACKEND_URL` sets the API base at build time.
- The live API already answers a CORS preflight from `https://admin.vocabist.com` (`allow-origin: *`, no credentials).
- The browser holds only the user's session token. Supabase and NVIDIA keys never leave the backend.

### Known server-side limits that affect a dashboard

- AI state (model toggles, routing, usage log, job records) is stored in files under the container's `/tmp`, so it **resets on every Render deploy or restart**.
- Background jobs run in-process (`asyncio.create_task`) and stop when the instance restarts.

## Recommendation

Build the web admin from the **same Expo codebase and the same `frontend/app/admin/*` screens and `adminApi` client**, exported as a static web build. This avoids a second front end with duplicated logic, needs no new auth system, and keeps every permission decision on the server.

### Phase 1: Web admin from the existing screens

About 1–2 days.

1. **Web target.**
   - `npx expo export --platform web` produces `frontend/dist/`, a single-page app.
   - Add `EXPO_PUBLIC_APP_MODE=admin` for the admin build. The root route redirects to `/admin`, and the learner tabs are not linked. They stay in the bundle, so nothing is duplicated.
2. **Responsive layout.**
   - Wrap `app/admin/_layout.tsx` with a sidebar on wide screens and the current stack on narrow ones.
   - Widen review tables. `AdminUI.tsx` is the only admin-specific component to touch.
3. **Sign-in.**
   - Reuse the existing email/password `POST /api/auth/login`.
   - If `/api/admin/me` reports `is_admin: false`, show "not authorised" and sign out. This is only UX; the server still returns 403.
4. **Fix native-only APIs on web** (`expo-secure-store`, haptics, audio) where admin screens touch them. Web fallbacks for the token already exist.
5. **Tests.**
   - Playwright smoke test: login page, admin dashboard loads for an admin, and a 403 view for a non-admin.
   - Backend tests already cover the 401/403 gate (`tests/test_admin_ai_platform_integration.py`).

### Phase 2: Hosting on Render (Static Site)

About half a day, after Phase 1 is merged.

Add a second service to `render.yaml` **only when the build is ready**:

```yaml
  - type: web
    name: vocabist-admin
    runtime: static
    rootDir: frontend
    buildCommand: npm ci && npx expo export --platform web   # repo has package-lock.json
    staticPublishPath: ./dist
    envVars:
      - key: EXPO_PUBLIC_BACKEND_URL
        value: https://vocabist-api-staging.onrender.com
      - key: EXPO_PUBLIC_APP_MODE
        value: admin
    routes:
      - type: rewrite
        source: /*
        destination: /index.html
    headers:
      - path: /*
        name: Content-Security-Policy
        value: "default-src 'self'; connect-src 'self' https://vocabist-api-staging.onrender.com; img-src 'self' data: https:; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'"
      - path: /*
        name: X-Frame-Options
        value: DENY
      - path: /*
        name: Referrer-Policy
        value: no-referrer
    domains:
      - admin.vocabist.com
```

- Static sites have no compute plan.
- `admin.vocabist.com` needs a CNAME to the site's `onrender.com` hostname once you own the domain. Render then issues TLS.
- When the site is live, set `CORS_ORIGINS=https://admin.vocabist.com` on the API. Native apps don't send `Origin`, so they are unaffected.
- `X-Frame-Options: DENY` is set; this is an inference that the dashboard will never need to be framed.

### Phase 3: Gaps worth closing (backend; each needs its own review)

| Gap | Why it matters | Suggested change |
|---|---|---|
| AI state lost on redeploy | Toggles and routing silently revert | Move `ai/state_store.py` to Supabase tables. The migration file needs review before it is applied |
| Jobs die on restart | Bulk generation and embedding jobs can stop halfway | A Render Background Worker or cron, with job rows in Supabase |
| No user management | Admin can't look up users or handle support requests | Read-only `GET /api/admin/users?query=` (email, created date, tier, last session) behind `get_current_admin`. Add write actions only when needed |
| Token in browser storage | An XSS bug would expose an admin session | Strict CSP (above). Optionally shorter sessions for admin accounts and an audit log of admin actions |

## Guardrails

- No second auth system, no Supabase Auth, no JWT.
- All admin decisions stay server-side (`ADMIN_EMAILS` plus the session).
- No Supabase or NVIDIA secrets in the web build. Only `EXPO_PUBLIC_*` values, which are public.
- The in-app Admin Control Center stays as it is; the web build reuses its screens.
- No new Render service until the Phase 1 build passes its tests.
