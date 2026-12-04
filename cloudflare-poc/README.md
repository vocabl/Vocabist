# Vocabist API on Cloudflare Python Workers (staging)

The existing FastAPI backend (`backend/`) runs on Cloudflare Python Workers through
`src/entry.py`, which uses the `workers.asgi` adapter. Cloud Run (`backend/Dockerfile`) stays
the production and fallback deployment, and nothing here changes it.

POC evidence is in [`POC_RESULTS.md`](POC_RESULTS.md).

## What runs on the Worker

These were verified in the local Workers runtime against the real Supabase project and NVIDIA (`smoke_test.py --diag`):

- FastAPI routes, middleware and CORS (wildcard origin, credentials disabled).
- Supabase (supabase-py → PostgREST over HTTPS) and the pgvector `match_word_embeddings` RPC.
- DB-backed session tokens with a 7-day expiry. Missing, invalid and expired tokens are rejected.
- Passwords: direct bcrypt (`backend/passwords.py`). Existing `$2b$12$` hashes verify, new hashes use cost 12, and passwords longer than 72 bytes are rejected (never truncated).
- The NVIDIA AI Gateway: embeddings, chat, translation and the Visual Capture vision path (all HTTPS).

## Deliberately unavailable on the Worker (set in `wrangler.jsonc`)

| Variable | Effect | Why |
|---|---|---|
| `TTS_GENERATION=disabled` | No new Magpie clips. Cached clips are still served, and the app falls back to dictionary audio or device speech | Magpie uses gRPC (`grpcio`/`nvidia-riva-client`), which has no Workers build |
| `VOCABIST_BACKGROUND_JOBS=disabled` | Admin vocabulary-generation and embedding jobs return 503 | `asyncio.create_task` is not run after the response on Workers. Run these jobs on Cloud Run or with `backend/tools/backfill_embeddings.py` |
| `VOCABIST_AI_STATE_MODE=ephemeral` | Admin model toggles and routing overrides return 503, and the AI usage log is not recorded. Defaults from `ai/registry.py` apply | No persistent shared filesystem. Isolate `/tmp` is not presented as storage |
| `VISUAL_CAPTURE_MAX_IMAGE_BYTES=3145728` | Images over 3 MB (decoded) return 413. Type and magic bytes are checked without decoding the whole image | 128 MB per isolate. A 7 MB image reached 135.8 MB in the POC |

All four default to the existing behaviour when unset, so Cloud Run and local dev are unchanged.

## Deploy to staging

Requirements: the Workers **Paid** plan (bcrypt and the first import need more than the Free plan's 10 ms of CPU), Node 20+, and `uv`.

```powershell
$env:Path = "C:\Users\Sunil\.venvs\cfpoc-tools\Scripts;$env:Path"
cd cloudflare-poc
npx wrangler login                      # once: approve in the browser
python deploy_staging.py                # syncs backend, sets secrets from ../backend/.env via stdin, deploys
python smoke_test.py https://vocabist-api-staging.<subdomain>.workers.dev
```

- The deploy creates the Worker `vocabist-api-staging` with `workers_dev: true`; no custom domain or DNS is involved.
- Secrets set: `SUPABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY`, `NVIDIA_API_KEY`, plus `GOOGLE_OAUTH_CLIENT_IDS` and `ADMIN_EMAILS` if they are present in `.env`.

## Local development (Windows)

```powershell
python sync_backend.py
uv run pywrangler sync              # resolves Pyodide wheels; the install step fails on Windows (uv path bug)
python install_vendor_windows.py    # installs the resolved wheels (Windows workaround)
.\run_dev.ps1                       # http://127.0.0.1:8787, /poc/* diagnostics enabled
python smoke_test.py http://127.0.0.1:8787 --diag
```

`/poc/*` routes exist only when `POC_DIAGNOSTICS=1`, which `run_dev.ps1` passes. A deployed Worker returns 404 for them.

## Mobile app

The app already supports a backend URL chosen per build or per device (`frontend/src/api/client.ts`):

- **Existing preview APK:** Profile → Server settings → enter the staging URL. The app checks `GET /api/` before saving it.
- **New staging build:** set `EXPO_PUBLIC_BACKEND_URL=https://vocabist-api-staging.<subdomain>.workers.dev` for the EAS `preview` environment (or the local build's environment). Production builds are unaffected.
