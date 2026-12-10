# Vocabist Admin web: security

The admin site holds no secrets and no data of its own. It reaches the backend only with the
signed-in administrator's own session, and the backend decides every permission. The browser
never talks to the backend or the database directly.

## Controls

| Area | Control | Where |
|---|---|---|
| Session token | Kept in an `HttpOnly`, `Secure`, `SameSite=Strict`, `Path=/` cookie named `__Host-vx_session`. The `__Host-` prefix means no `Domain` attribute, so other subdomains can neither read nor set it. It is never in a response body, URL, `localStorage` or browser JavaScript. Lifetime 8 hours by default. | `lib/server/cookies.ts`, `handlers.ts` |
| Admin rights | Decided by the backend only (`ADMIN_EMAILS`, `ADMIN_USER_IDS`, `admin_routes.is_admin_user`). Checked at sign-in, on every protected page render (`requireAdmin`), and by the backend on every proxied call. No client-side flag is trusted. | `handlers.ts` `verifyAdmin`, `page-guard.ts` |
| Non-admins | Their newly created backend session is revoked at once, and no cookie is set. | `handlers.ts` `login` |
| CSRF | Every state-changing request, including login and logout, needs an allowed `Origin` (or `Sec-Fetch-Site: same-origin` when there is no Origin) and an `X-Vocabist-CSRF` header equal to the `__Host-vx_csrf` cookie (double submit, constant-time compare). The CSRF token is rotated at sign-in and sign-out, and the session cookie is `SameSite=Strict`. | `lib/server/csrf.ts` |
| Proxy scope | Only `/api/admin/*` paths. Path segments are validated (no `..`, no encoded separators). Methods are GET, POST, PATCH and PUT only. Bodies must be JSON, at most 1 MB; queries at most 2,000 characters. | `lib/server/proxy-policy.ts` |
| Backend responses | Backend headers are never passed on (no `Set-Cookie`, no server details); only `Retry-After` is. 5xx details are replaced by a fixed message. Redirects are not followed, so a redirect can't carry the token. Timeout 15 seconds by default. | `lib/server/backend.ts`, `handlers.ts` |
| Expired sessions | A backend 401 clears the cookie and sends the user to `/login?reason=expired`. | `handlers.ts` `proxy` |
| Sign-out | A POST with the CSRF token revokes the backend session and clears the cookie, even when the backend is unreachable. There is no GET sign-out link that another site could trigger. | `handlers.ts` `logout` |
| Sign-in limits | Backend: 10 failures per address and 50 per client per 15 minutes. Admin site: 20 failures per client per 15 minutes, per server instance. | `lib/server/ratelimit.ts` |
| Open redirects | `next=` accepts same-site paths only. | `lib/server/gate.ts` `safeNext` |
| Content-Security-Policy | A per-request nonce with `'strict-dynamic'` for scripts. `connect-src 'self'`, `frame-ancestors 'none'`, `object-src 'none'`, `base-uri 'self'`, `form-action 'self'`. | `middleware.ts`, `lib/server/headers.ts` |
| Other headers | `X-Frame-Options: DENY`, `nosniff`, `Referrer-Policy: no-referrer`, a restrictive `Permissions-Policy`, COOP and CORP `same-origin`, HSTS in production, `noindex`. | `next.config.ts` |
| Configuration | Server-side only; nothing is `NEXT_PUBLIC_`. The backend URL must be https (http only for localhost) and contain no credentials or path. A misconfigured deployment answers with the setting's name, never a value. CI checks that the configured URL does not appear in the browser bundle. | `lib/server/config.ts`, `admin-web-checks.yml` |
| Personal data | The site shows only what admin endpoints return: email, user id, tier and grant history. There is no password, hash or token anywhere. | |
| Secrets in the repository | None. `.env.example` holds names only, and `.env*.local` is git-ignored. No Supabase key is used or requested. | |

## Accepted risks and notes

- **XSS.** An XSS on this origin could make same-origin requests that carry the cookies. The CSP
  with nonces makes that hard, React escapes output, and the site renders no HTML from the
  backend.
- **Styles.** `style-src 'unsafe-inline'` is allowed. Tailwind and the chart library use inline
  styles. It does not permit scripts.
- **Backend session lifetime.** The backend session lasts 7 days. The cookie expires after
  8 hours, and sign-out revokes the session. Shortening the backend session would be a backend
  change and would affect the mobile app.
- **Shared rate limit.** The backend's per-client limit sees the Vercel server, not the
  administrator (see the architecture doc).

## Tests

- **Unit** (`tests/unit/server.test.ts`, runs without Next.js):
  - login success, with the cookie flags, the token absent from the body, and the admin check
    made with the new token;
  - login failure, and a non-admin refused with the backend session revoked;
  - rate limits;
  - login CSRF (mismatched token, missing token, foreign origin, missing origin);
  - proxy scope, unauthenticated and non-admin rejection, and CSRF on mutations;
  - body size and media type;
  - no backend headers passed on, and no 5xx details;
  - session expiry clearing the cookie;
  - logout revoking the backend session, also when the backend is down;
  - health returning booleans only;
  - configuration validation, cookie parsing, `next=` safety, CSP and headers.
- **Integration** (`tests/integration/backend.test.ts`, CI job `e2e-api`), against the real FastAPI
  backend and PostgreSQL:
  - the full lifecycle: login, session, the dashboard and other admin endpoints, CSRF refusal,
    health, logout, and the revoked token refused afterwards;
  - a wrong password;
  - a learner refused, both at login and with a learner token through the proxy.
- **CI smoke test** (`admin-web-checks.yml`), on the built server:
  - CSP with a nonce, `X-Frame-Options` and the CSRF cookie on `/login`;
  - the protected page redirect;
  - 401 from the proxy without a session;
  - cross-site login refused;
  - no server configuration in the browser bundle.
