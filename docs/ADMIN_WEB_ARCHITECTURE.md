# Vocabist Admin web: architecture

`apps/admin-web` is an independent Next.js application that administers the existing Vocabist
platform. It adds no database, no authentication system and no backend changes. Every action goes
through the existing FastAPI admin API (`backend/admin_routes.py`), which keeps enforcing
administrator rights on each request.

```
Browser ──HTTPS, same origin──▶ Next.js on Vercel (apps/admin-web)
                                  ├─ pages (server components check admin rights)
                                  ├─ /api/auth/login|logout|session   (BFF handlers)
                                  ├─ /api/proxy/admin/*               (allowlisted proxy)
                                  └─ /api/health
                                        │ HTTPS, Authorization: Bearer <session token>
                                        ▼
                                  Vocabist FastAPI on Render (/api/auth/*, /api/admin/*, /healthz, /readyz)
                                        ▼
                                  Supabase PostgreSQL (unchanged, never reached from the admin site)
```

## Repository structure

- `apps/admin-web/`: the admin site. It has its own `package.json`, lockfile, tests and build, and
  is not part of the mobile app (`frontend/`) or the backend (`backend/`). Neither of those was
  modified, except two CI additions (below).
- `.github/workflows/admin-web-checks.yml`: install, unit and UI tests, lint, type check,
  production build, and a smoke test of the built server.
- `.github/workflows/backend-auth-tests.yml`, job `e2e-api`: one added step that runs
  `apps/admin-web/tests/integration` against the real API on its throwaway stack.

## Authentication lifecycle

The backend issues opaque session tokens (`session_tokens.new_token()`, 7-day sessions, only the
SHA-256 stored) and expects `Authorization: Bearer`. The admin site keeps that token on the server
side of the browser boundary:

1. **Opening any page.** `middleware.ts` sets a per-request CSP nonce and a CSRF cookie. Without a
   session cookie, it redirects protected pages to `/login?next=…` (same-site paths only).
2. **Signing in.** The login form posts `{email, password}` to `/api/auth/login` on this site, with
   the CSRF header. The handler (`lib/server/handlers.ts` `login`):
   1. checks the Origin and the CSRF token, and a local rate limit;
   2. calls the backend's `POST /api/auth/login`, which applies its own per-address and per-client
      limits;
   3. calls `GET /api/admin/me` with the new token. The backend decides admin rights from
      `ADMIN_EMAILS` and, if set, `ADMIN_USER_IDS`; nothing here duplicates that list;
   4. for an administrator, sets the token in an HttpOnly cookie and rotates the CSRF token. The
      token is never in a response body;
   5. for anyone else, revokes the session it just created (`POST /api/auth/logout`) and answers
      403 `not_admin`. The page shows `/unauthorized`.
3. **Every protected page.** `app/(admin)/layout.tsx` calls `requireAdmin()`, which asks the backend
   `GET /api/admin/me` with the cookie's token before rendering:
   - an expired session redirects to `/login?reason=expired`;
   - a non-admin redirects to `/unauthorized`;
   - an unreachable backend shows an outage page with no data.
4. **Every data call.** Browser components call `/api/proxy/admin/<path>`. The proxy accepts only
   `admin/*` paths and GET, POST, PATCH and PUT. For state changes it checks the Origin and CSRF
   token, then adds `Authorization: Bearer` and calls the backend. The backend re-checks admin
   rights (`get_current_admin`):
   - a backend 401 clears the cookie and the app returns to `/login?reason=expired`;
   - a 403 leads to `/unauthorized`.
5. **Signing out.** A POST with the CSRF token goes to `/api/auth/logout`, which revokes the backend
   session (`POST /api/auth/logout`) and clears the cookie, even if the backend is unreachable.

The session cookie lives 8 hours by default (`ADMIN_SESSION_MAX_AGE_MINUTES`, 15–1,440). The
backend session itself lasts 7 days but is revoked on sign-out, and the token never leaves the
server.

## Modules and the endpoints they use

Only existing endpoints are used. A metric the backend does not provide is shown as **Not
available**, never estimated.

| Module | Backend endpoints (all under `/api/admin/` unless noted) |
|---|---|
| Overview | `GET dashboard` (vocabulary counts, AI usage, jobs, NVIDIA flag), `GET scenarios`, `GET comparisons` (counts by status), `/healthz` and `/readyz` (via `/api/health`) |
| Analytics | `GET ai/usage`, `GET ai/insights?days=`, `GET dashboard` |
| Users | `GET entitlements/{user_id}` (tier, Pro until, grants, audit), `POST entitlements/grant` `{user_id, days, reason}`, `POST entitlements/revoke` `{user_id, reason}` |
| Vocabulary | `GET vocabulary/review` (search, cefr, entry_type, provenance, offset, limit), `GET vocabulary/all?status=`, `GET vocabulary/{id}`, `GET vocabulary/{id}/audit`, `PATCH vocabulary/{id}` (content fields), `POST vocabulary/{id}/publish` `{reviewed}`, `POST vocabulary/{id}/reject` `{reason}` |
| Confused words | `GET comparisons[?status=]`, `GET comparisons/{id}` (record, readiness, audit), `PATCH comparisons/{id}`, `POST comparisons/{id}/publish` `{reviewed}`, `POST comparisons/{id}/archive` `{reason}` |
| Real-world English | `GET scenarios[?status=]`, `GET scenarios/{id}`, `PATCH scenarios/{id}`, `POST scenarios/{id}/publish` `{reviewed}`, `POST scenarios/{id}/archive` `{reason}` |
| Platform health | `/healthz`, `/readyz` (booleans only), `GET providers/readiness` (configured yes or no, setting names only), `GET ai/models` |
| Settings | `GET ai/models`, `POST ai/models/{key}/toggle` `{enabled}`, `GET ai/routing` (read-only here) |
| Notifications | Review-queue counts: `GET vocabulary/review?limit=1`, `GET scenarios?status=REVIEW`, `GET comparisons?status=REVIEW` |

**Content review is preserved.**
- Publishing goes through the backend's publish checks.
- AI-generated content cannot be published without the "I reviewed this" confirmation
  (`reviewed: true`). The button stays disabled until it is ticked.
- Nothing is published automatically.
- Rejecting archives the item with a reason, which is kept in the audit log.

**List sizes.** The situation and comparison lists are filtered and paginated in the browser. The
backend returns them whole (at most 2,000 rows). Vocabulary is paginated by the backend.

## Missing backend capabilities

None of these exist in the backend today, so the site shows them as not available. Each would
need a new admin endpoint. They should be read-only, behind `get_current_admin`, and return
aggregates rather than raw rows where possible.

| Capability | Proposed contract |
|---|---|
| User list and search | `GET /api/admin/users?q=&offset=&limit=` → `{total, users:[{user_id, email, created_at, tier, pro_until, last_active_at, onboarded}]}`. No password hash, no tokens. `q` matches email prefix or user id. |
| User detail and learning summary | `GET /api/admin/users/{user_id}` → `{user:{…as above}, progress:{words_learned, words_mastered, reviews_due}, activity:{last_7_days:[{date, answered, words_practised}]}}` |
| Platform user metrics | `GET /api/admin/metrics/users?from=&to=` → `{registered_total, new_registrations:[{date, count}], dau:[{date, count}], mau:[{month, count}]}`. Active means at least one `answer_submitted` that day, matching the daily-goal definition. |
| Retention | `GET /api/admin/metrics/retention?cohort=week&weeks=8` → `{cohorts:[{start, size, returned:[pct…]}]}` |
| Learning metrics | `GET /api/admin/metrics/learning?from=&to=` → `{words_practised:[{date, count}], new_words_learned:[…], reviews_completed:[…]}`. The same definitions as Home's daily goal (`home_summary.py`): reading, look-ups, saves, speaking and listening are excluded. |
| Content and feature usage | `GET /api/admin/metrics/usage?from=&to=` → counts of `scenario_completed`, `comparison_completed`, `article_completed`, `speaking_attempt` and similar events |
| Announcements, feature flags | No backend feature exists. They would need a design and a table first. |
| Service error log | Not exposed. Render's dashboard has the logs. |

**Not added on purpose:** account deletion and password resets for other users. No authorised
backend admin operation exists for them.

## Known limitations

- **Sign-in rate limiting.** The backend sees the Vercel server as the client, so its per-client
  limit counts all admin sign-ins together. The per-address limit still applies to each account,
  and the admin site adds its own per-client limit (in memory, per server instance).
- **Google sign-in** is not offered in this version. The backend accepts Google ID tokens
  (`POST /api/auth/google`), but the site would need a Google web client ID and a sign-in button
  first. Administrators sign in with email and password.
- **AI routing** is read-only here. The mobile admin can edit it.
- **Users** can be looked up by user ID only, because the backend has no email lookup for admins.
