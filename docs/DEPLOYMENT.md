# Backend deployment (Google Cloud Run, asia-south1)

The Vocabist API is the existing FastAPI app in `backend/`, packaged by
`backend/Dockerfile` and deployed to Cloud Run in Mumbai (`asia-south1`). The
database stays on the existing Supabase project; nothing is migrated.

## What is in the repo

| File | Purpose |
|---|---|
| `backend/Dockerfile` | Python 3.14 slim image, non-root user, `uvicorn` on `$PORT` (8080) |
| `backend/.dockerignore`, `backend/.gcloudignore` | Keep `.env`, tests, local AI state and caches out of the image and the upload |
| `backend/requirements.txt` | Lean, pinned runtime dependencies (dev tools: `requirements-dev.txt`) |
| `deploy/cloud-run/deploy.ps1` | Enables APIs, creates a least-privilege runtime service account, loads secrets into Secret Manager, builds and deploys, then runs health checks |

## Runtime behaviour

- Health: `GET /healthz` (liveness, no I/O) and `GET /readyz` (database reachable;
  503 when not). `GET /api/` is the public service check.
- Requests time out after 60 s (`REQUEST_TIMEOUT_S`); Visual Capture and admin
  routes get 150 s (`LONG_REQUEST_TIMEOUT_S`). Cloud Run's own timeout is 300 s.
- Logs: one JSON line per request (method, path, status, latency, request id) to
  stdout → Cloud Logging. No headers, bodies, tokens or query strings are logged.
  Unhandled errors return `{"detail": "Internal server error", "request_id": …}`.
- CORS: native iOS/Android apps do not use CORS. `CORS_ORIGINS` (default `*`)
  only matters for the Expo web build; credentials are never allowed with `*`
  because auth uses Bearer tokens, not cookies.
- Scaling: `deploy.ps1` defaults to min 0, **max 1** instance (the AI platform's budgets, breaker, usage, overrides and monitor are
  per instance; more than one needs `-AcceptPerInstanceState`; the model-health scheduler also needs `-MinInstances 1`).
  Concurrency 40, 1 vCPU / 1 GiB, startup CPU boost. One uvicorn worker per instance.
- Database: `supabase-py` over HTTPS (PostgREST), so there is no connection pool to
  exhaust as instances scale.
- AI runtime state (model status, usage, jobs) is per instance under
  `/tmp/vocabist-ai-state` and resets on new instances.

## Secrets and configuration

Stored in Secret Manager and mounted as env vars (never in the image or the repo):

| Name | Required | Notes |
|---|---|---|
| `NVIDIA_API_KEY` | yes | All AI: chat, embeddings, translation, Magpie speech |
| `SUPABASE_URL` | yes | Existing project |
| `SUPABASE_SERVICE_ROLE_KEY` | yes | Backend only. Never put this in the mobile app |
| `GOOGLE_OAUTH_CLIENT_IDS` | optional | Comma-separated iOS/Android/web OAuth client IDs; enables Google sign-in |
| `ADMIN_EMAILS` | optional | Admin console allowlist |

Plain env vars set by the script: `DB_BACKEND=supabase`, `CORS_ORIGINS`,
`LOG_LEVEL`, `REQUEST_TIMEOUT_S`, `LONG_REQUEST_TIMEOUT_S`, and `PUBLIC_API_URL`
(the service URL, used to build absolute audio URLs).

## One-time external requirement (current blocker)

On 2026-12-02 the gcloud account on this machine (`imsunil0202@gmail.com`) was
authenticated, but enabling Cloud Run failed with:

```
FAILED_PRECONDITION: Billing account for project '804494441053' is not open.
Billing must be enabled for activation of service(s) 'run.googleapis.com, ...'
```

None of the three visible projects has an open billing account. To unblock:

1. In the Cloud Console → Billing, create or reopen a billing account.
2. Create a project for Vocabist (recommended) and link the billing account:
   ```
   gcloud projects create vocabist-prod-<suffix> --name "Vocabist"
   gcloud billing projects link vocabist-prod-<suffix> --billing-account <ACCOUNT_ID>
   ```
3. Deploy (reads secrets from `backend/.env` through stdin, never echoes them):
   ```
   powershell -ExecutionPolicy Bypass -File deploy\cloud-run\deploy.ps1 -Project vocabist-prod-<suffix>
   ```
   The script ends by calling `/healthz`, `/readyz` and `/api/` on the deployed URL
   and fails if any of them does not answer.
4. Put the printed service URL into the EAS environment (`EXPO_PUBLIC_BACKEND_URL`,
   see `docs/MOBILE_RELEASE.md`).

Expected cost at launch: Cloud Run has a monthly free tier (CPU/memory seconds and
2 million requests); with `min-instances 0` an idle service costs nothing beyond
Artifact Registry storage for the image.

## Alternative evaluated: Railway (Singapore)

Railway would deploy the same Dockerfile with less setup (no IAM, no Secret
Manager) and a Singapore region close to India. It was not chosen as primary: it
has no Mumbai region, no free tier for always-available services, and no managed
secret store separate from service variables. Nothing in the image is
Cloud Run-specific (it only reads `$PORT`), so switching later is a redeploy, not
a rewrite. No Railway config was added, to avoid a second hosting setup.

## Local run

```
cd backend
python -m venv .venv && .venv\Scripts\pip install -r requirements-dev.txt
.venv\Scripts\uvicorn server:app --port 8001
```
or with Docker: `docker build -t vocabist-api backend` then
`docker run --env-file backend/.env -p 8080:8080 vocabist-api`.
