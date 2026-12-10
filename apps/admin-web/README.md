# Vocabist Admin (web)

A standalone Next.js administration site for the existing Vocabist platform. It signs administrators
in with their existing Vocabist accounts and manages content through the existing FastAPI admin API.
It has no database and no credentials of its own.

- **Architecture:** [`docs/ADMIN_WEB_ARCHITECTURE.md`](../../docs/ADMIN_WEB_ARCHITECTURE.md)
- **Security:** [`docs/ADMIN_WEB_SECURITY.md`](../../docs/ADMIN_WEB_SECURITY.md)
- **Deployment (Vercel):** [`docs/ADMIN_WEB_DEPLOYMENT.md`](../../docs/ADMIN_WEB_DEPLOYMENT.md)

## Stack

- Next.js (App Router), React and TypeScript in strict mode.
- Tailwind CSS.
- lucide-react icons and Recharts.
- React Hook Form with Zod.
- Tests:
  - the Node test runner, for the server security layer and client logic, with no dependencies;
  - Vitest and Testing Library, for the UI.

## Local development

```bash
cd apps/admin-web
cp .env.example .env.local        # then fill in VOCABIST_API_BASE_URL and ADMIN_WEB_ORIGIN
npm install
npm run dev                       # http://localhost:3000
```

For a local backend, set `VOCABIST_API_BASE_URL=http://127.0.0.1:8000` and
`ADMIN_WEB_ORIGIN=http://localhost:3000`. Sign in with an account listed in the backend's
`ADMIN_EMAILS`.

| Script | What it does |
|---|---|
| `npm run dev` / `build` / `start` | Next.js development server, production build, production server |
| `npm run lint` | ESLint (Next.js rules), no warnings allowed |
| `npm run typecheck` | `tsc --noEmit` |
| `npm run test:unit` | `node --test`: BFF security (login, cookies, CSRF, proxy, expiry, logout, headers) and client logic |
| `npm run test:ui` | Vitest + jsdom: components, login form, shell, content workflows |
| `npm run test:integration` | The BFF against a running local backend (CI job `e2e-api`) |

## Layout

```
app/                    routes (App Router)
  (admin)/              protected pages: overview, analytics, users, vocabulary, comparisons, situations, health, settings
  api/auth/*            login, logout, session      (BFF route handlers)
  api/proxy/[...path]   same-origin proxy to the backend's /api/admin/*
  api/health            backend liveness/readiness for the health page
  login, logout, unauthorized
components/             ui/ (primitives, dialogs, tables, states), shell/, content/, auth/
hooks/                  useApi, useDebounced
lib/server/             server only: config, cookies, CSRF, backend client, proxy policy, handlers, CSP, page guard
lib/client/             browser: API client, formatting, content helpers, theme
types/                  backend response types
tests/unit, tests/ui, tests/integration
middleware.ts           CSP nonce, CSRF cookie, login redirect
```
