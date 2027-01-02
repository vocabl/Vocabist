# Vocabist Admin web: deployment (Vercel)

**Status: not yet deployed.** No Vercel project exists for it yet, and nothing in this repository
deploys automatically. The steps below create the project. The site goes live only when someone
completes them.

## 1. Import the repository

In Vercel, choose **Add New… → Project** and import the GitHub repository `vocabl/Vocabist`.

| Setting | Value |
|---|---|
| Project name | `vocabist-admin` (this name gives `vocabist-admin.vercel.app` if it is free; see section 4) |
| Framework Preset | **Next.js** |
| Root Directory | **`apps/admin-web`** (click *Edit* next to Root Directory). Not `backend`, not `frontend`, not the repository root. |
| Build Command | `npm run build` (the default `next build` is the same) |
| Output Directory | default (Next.js) |
| Install Command | `npm ci` (uses the committed `apps/admin-web/package-lock.json`) |
| Node.js Version | 22.x (Project → Settings → General) |
| Production Branch | `main` (Project → Settings → Git) |

The admin site is self-contained in `apps/admin-web`, with its own `package.json` and lockfile and
no workspace links. Vercel needs nothing outside that folder, so the Root Directory setting is
enough. Optionally, under Settings → Git → Ignored Build Step, use
`git diff --quiet HEAD^ HEAD -- .` so that commits which don't touch the admin site don't trigger
builds.

Do not deploy the Python backend as this project. The backend stays on Render.

## 2. Environment variables

Set these in Project → Settings → Environment Variables, for **Production** and **Preview**. All
are server-side. Never prefix them with `NEXT_PUBLIC_`.

| Variable | Required | Value |
|---|---|---|
| `VOCABIST_API_BASE_URL` | yes | The backend origin, https, no trailing slash and no `/api`. Today that is the Render service in `render.yaml`: `https://vocabist-api-staging.onrender.com`. Use whichever backend these administrators should manage. |
| `ADMIN_WEB_ORIGIN` | yes for a custom domain | The site's public origin, for example `https://vocabist-admin.vercel.app`. Comma-separate several origins. The deployment's own Vercel hosts (`VERCEL_URL`, `VERCEL_BRANCH_URL`, `VERCEL_PROJECT_PRODUCTION_URL`) are accepted automatically. |
| `ADMIN_SESSION_MAX_AGE_MINUTES` | no | Session cookie lifetime, 15–1,440 (default 480). |
| `VOCABIST_API_TIMEOUT_MS` | no | Backend timeout, 2,000–60,000 (default 15,000). |
| `ADMIN_WEB_GOOGLE_CLIENT_ID` | no | Google **web** OAuth client id (`…apps.googleusercontent.com`) for administrators who sign in with Google only. Unset: no Google button, and Google-only administrators are told that step-up is unavailable here (nothing is weakened on the backend). See section 2.1. |

### 2.1 Google sign-in and step-up (Google-only administrators)

Setting `ADMIN_WEB_GOOGLE_CLIENT_ID` adds "Sign in with Google" to the login page and Google
re-authentication to the step-up dialog. The site then also sends, automatically:

* CSP additions (only while the id is set): `script-src https://accounts.google.com/gsi/client`,
  `frame-src https://accounts.google.com/gsi/`, `connect-src https://accounts.google.com/gsi/`,
  `style-src https://accounts.google.com/gsi/style`. Without the id, `frame-src 'none'` and nothing
  from Google is allowed.
* `Cross-Origin-Opener-Policy: same-origin-allow-popups` (Google's popup needs its opener);
  `same-origin` otherwise.

Google Cloud (Google Auth Platform) for that client:

1. A **Web application** client. Authorised JavaScript origins: every `ADMIN_WEB_ORIGIN`
   (for example `https://vocabist-admin.vercel.app`). No redirect URI is needed (popup mode).
2. The app is **published and verified**, and **Settings → Advanced → Session age claims** is on.
   Without it Google sends no `auth_time`, and the backend refuses every Google step-up
   (`google_not_fresh`). Google sign-in to the console still works.

Backend (Render), in the same deployment:

* `GOOGLE_OAUTH_CLIENT_IDS` includes this web client id (audience check).
* `ADMIN_GOOGLE_SUBJECTS="user_id:google_sub,…"` links each Google-only administrator to exactly one
  Google account (`sub`, not email). An administrator without an entry cannot use Google, either to
  sign in here or to step up.

What the backend checks: RS256 signature against Google's keys, issuer, audience, expiry, verified
email, the linked subject, the administrator allowlist, and a nonce. Sign-in: the nonce this site put
in an HttpOnly, 10-minute, single-use cookie. Step-up: a session-bound nonce from
`GET /api/admin/step-up/nonce`, accepted once, and `auth_time` at most 10 minutes old. The console's
Google sign-in never creates an account.

No Supabase keys, database URLs or backend secrets are needed. Never add them to this project.

**Preview deployments** use the same backend URL unless you set a different one for Preview.
Previews of a public repository are reachable by anyone with the link, but sign-in still requires
an administrator account. Vercel Deployment Protection can additionally restrict previews to the
team.

## 3. Backend prerequisites (on Render, unchanged)

- `ADMIN_EMAILS` lists the administrators, with `ADMIN_USER_IDS` optional. This already exists for
  the mobile admin; nothing else is configured for the web.
- **No CORS change is needed.** The browser never calls the backend; the Vercel server does.

## 4. Domain

Vercel assigns `<project-name>.vercel.app`. Naming the project `vocabist-admin` requests
`vocabist-admin.vercel.app`. If that name is taken, Vercel adds a suffix, and the assigned domain
appears under Project → Settings → Domains. Set `ADMIN_WEB_ORIGIN` to the domain actually assigned,
then redeploy. A custom domain can be added in the same place.

## 5. Verify after the first deployment

1. Open the site. You should be redirected to `/login`, which shows the Vocabist logo.
2. Sign in with an administrator account and check that the Overview shows real figures.
3. Sign in with a non-administrator account and check that you reach "No administrator access".
4. Check the response headers of `/login`: there should be a `content-security-policy` with a
   nonce, `strict-transport-security`, and `x-frame-options: DENY`.
5. Sign out. Then going back to a protected page should require signing in again.
6. Platform health should show the API and database states.

## Troubleshooting

| Symptom | Cause and fix |
|---|---|
| "The Vocabist admin site is not configured" | `VOCABIST_API_BASE_URL` is missing or invalid (it must be https), or `ADMIN_WEB_ORIGIN` is missing for a custom domain. Set them and redeploy. |
| "This request was refused. Reload the page" when signing in | The page's origin is not in `ADMIN_WEB_ORIGIN` (common with a custom domain), or the CSRF cookie was blocked. Add the origin and reload. |
| "The Vocabist API could not be reached" | The Render service is asleep or down, or the URL is wrong. Render's free tier wakes in about a minute, so try again. |
| Signed in, then sent straight back to login | The backend session was revoked or expired, or the cookie was rejected because the site isn't on https. |
| "No administrator access" for a known admin | The account's email is not in the backend's `ADMIN_EMAILS`, or `ADMIN_USER_IDS` is set and doesn't include its user id. |
| Build fails on Vercel with "Couldn't find any pages" | The Root Directory is not `apps/admin-web`. |
