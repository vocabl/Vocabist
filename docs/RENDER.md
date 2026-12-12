# Backend on Render

The Vocabist API runs on Render as the Docker web service **`vocabist-api-staging`**:

- URL: https://vocabist-api-staging.onrender.com
- Region: Singapore. Plan: Starter (0.5 CPU, 512 MB). Branch: `main`.

`render.yaml` in the repository root describes this service as a Render Blueprint, so its configuration is version-controlled. Cloud Run (`deploy/cloud-run/`, `docs/DEPLOYMENT.md`) remains available as a fallback; both use the same `backend/Dockerfile`.

## What `render.yaml` sets

| Setting | Value | Notes |
|---|---|---|
| `type` / `runtime` | `web` / `docker` | |
| `region` | `singapore` | Can't be changed after creation |
| `plan` | `0.5c-512mb` | Render's current ID for Starter |
| `branch` | `main` | |
| `rootDir` | `backend` | Only changes under `backend/` trigger a build |
| `dockerfilePath` | `./Dockerfile` | Relative to `rootDir`, so `backend/Dockerfile` |
| `dockerContext` | `.` | Relative to `rootDir`, so `backend/` |
| start command | Dockerfile `CMD` | `uvicorn server:app --host 0.0.0.0 --port ${PORT}`. Render injects `PORT` |
| `healthCheckPath` | `/healthz` | Liveness only, with no database or AI calls. Use `GET /readyz` to check the database |
| `autoDeployTrigger` | `commit` | |

Environment variables:

| Key | In `render.yaml` | Purpose |
|---|---|---|
| `DB_BACKEND` | `supabase` (value) | **Required.** If unset (or any other value) the backend refuses to start with an explicit message; it no longer falls back to MongoDB |
| `SUPABASE_URL` | `sync: false` | Secret (Dashboard only) |
| `SUPABASE_SERVICE_ROLE_KEY` | `sync: false` | Secret (Dashboard only) |
| `NVIDIA_API_KEY` | `sync: false` | Secret (Dashboard only) |
| `ADMIN_EMAILS` | `sync: false` | Server-side admin allowlist, comma-separated |
| `ADMIN_USER_IDS` | `sync: false` | Optional second allowlist: an admin must match both (`docs/SUBSCRIPTIONS.md`) |
| `REVENUECAT_SECRET_API_KEY` | `sync: false` | Secret. Enables server-to-server purchase checks. Set only with an app release that purchases through RevenueCat |
| `REVENUECAT_WEBHOOK_AUTH` | `sync: false` | Secret. RevenueCat webhook `Authorization` header value |
| `REVENUECAT_ENTITLEMENT_ID` | `sync: false` | Optional, default `pro` |
| `FSRS_DESIRED_RETENTION` | `sync: false` | Optional, default `0.9` (bounded 0.80-0.97; `docs/SMART_REVIEW.md`) |
| `FSRS_MAX_INTERVAL_DAYS` | `sync: false` | Optional, default `1825` |
| `GOOGLE_OAUTH_CLIENT_IDS` | `sync: false` | Optional: Google sign-in audiences |
| `CORS_ORIGINS` | `sync: false` | Optional, default `*`. Needed only for browser clients such as the web admin |
| `PUBLIC_API_URL` | `sync: false` | Optional: absolute base for generated audio URLs |
| `EMAIL_PROVIDER` | `sync: false` | Password-reset email. `resend` to send; unset means no email is sent (see `docs/PASSWORD_RESET.md`) |
| `RESEND_API_KEY` | `sync: false` | Secret (Dashboard only). Resend API key |
| `EMAIL_FROM` | `sync: false` | Sender, e.g. `Vocabist <no-reply@your-domain>`; domain verified in Resend |
| `PASSWORD_RESET_URL_BASE` | `sync: false` | Optional: base of the emailed link. Default `PUBLIC_API_URL`, else the request host |
| `PASSWORD_RESET_TTL_MINUTES` | `sync: false` | Optional, default `30` (allowed 5 to 120) |

`VOCABIST_AI_STATE_DIR` and `PORT` come from the Dockerfile. Render overrides `PORT`.

How `sync: false` behaves:

- Render asks for a value only when it **creates** a service.
- For an existing service, the keys are ignored and the values already set in the Dashboard are kept.
- New or rotated secrets are always set on the service's **Environment** page. Never put them in this file.

AI admin state (model toggles, routing overrides, admin budgets, the usage log and the daily budget counters built from it, the circuit breaker, and the model-health monitor's settings, state and history) is stored under `/tmp` in the container, so it resets on every deploy or restart. This is the same as on Cloud Run. Generation jobs are the exception: since migration 027 (applied 2026-12-11) they are stored in PostgreSQL. The plan to make the rest durable is `docs/ai/DURABLE_OPERATIONAL_STATE_DESIGN.md`. `render.yaml` does not set `AI_MONITOR_SCHEDULER`, so background model monitoring is off unless it is set on the service.

## Adopting this Blueprint for the existing service (one-time, in the Dashboard)

Committing `render.yaml` does nothing on Render until a Blueprint is linked. The live service was created by hand, so it is **not** Blueprint-managed yet.

If you prefer to keep managing the service by hand, skip this section. The file then serves as documentation and stays harmless.

To adopt it **without creating a second service**:

1. **Compare first.**
   1. In the Dashboard, select `vocabist-api-staging` and click **Generate Blueprint**.
   2. Compare the generated YAML with this file. It should differ only in comments, and in env values being `sync: false`.
   3. Pay attention to `plan`, `region`, `rootDir`, `dockerfilePath`, `dockerContext`, `healthCheckPath`, `autoDeployTrigger`, any `dockerCommand`, `numInstances`, `buildFilter`, `preDeployCommand` and custom domains.
   4. If the service has a setting this file lacks (for example a build filter or a custom start command), add it here first. Omitted fields fall back to Render defaults.
2. Make sure `ADMIN_EMAILS` and every other key in the table above that is currently set exists on the service's **Environment** page with the right value.
3. Choose **New → Blueprint**, select `vocabl/Vocabist`, branch `main`, path `render.yaml`.
4. **Read the plan before approving.** It must show `vocabist-api-staging` as an **existing** service to be updated, and **no new services**.
   - If it offers to create `vocabist-api-staging-xxxx` (a suffixed name) or any new resource, **cancel**. The workspace or name doesn't match.
   - Contact Render support or use **Generate Blueprint** from the service instead.
5. Approve.
   - Render applies the configuration to the existing service. The URL, region and secrets are unchanged, and env values not set in this file are kept.
   - Expect one redeploy.
6. Verify:
   1. The service shows the Blueprint icon.
   2. `GET /healthz` and `GET /readyz` return 200.
   3. The Environment page still lists all secrets.
7. Optional: turn **Auto Sync** off on the Blueprint's Settings page, then sync manually after you review changes to `render.yaml`.

After adoption, configuration changes go through `render.yaml`. The next sync overwrites Dashboard edits to fields this file defines.

## Deploying

A push to `main` that touches `backend/` builds and deploys automatically. A push that only changes files outside `backend/`, such as `render.yaml` or docs, doesn't trigger a build of the API, because `rootDir` is `backend`.
