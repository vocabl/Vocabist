# Vocabist on Cloudflare Python Workers: POC results

- Date: 2026-12-04
- Branch: `experiment/cloudflare-python-poc` (uncommitted)
- Base: `main` at `5779f85`, unchanged
- Runtime: local Cloudflare Workers runtime (`workerd`) started by `pywrangler dev` 1.17.9 / wrangler 4.171.0
- Python 3.14.2 on Pyodide 314.0.6 (`Emscripten-5.0.3-wasm32`), compatibility date 2026-12-04, flag `python_workers`
- Code under test: the **unmodified** backend modules (read-only copy), imported by a small ASGI entry shim (`src/entry.py`)
- Raw outputs: `results/*.json` (local, git-ignored)

Evidence labels:

- **RUNTIME**: observed in the local Workers runtime.
- **SOURCE**: read from Cloudflare's runtime SDK or Vocabist code.
- **INFER**: not observed.

Local `workerd` does **not** enforce production CPU or memory limits. Wherever the 128 MB or CPU limits are mentioned, the measured values are compared against the documented limits.

## Summary table

| Test | Result | Key evidence |
|---|---|---|
| A. Runtime startup, ASGI, `/healthz`, JSON | **PASS** | 200 `{"status":"ok"}`; isolate memory 45.4 MB before the backend import |
| A2. Unmodified backend import + real routes | **PASS** after one config value | First import failed with `PermissionError` writing `ai/state` in the read-only bundle. Fixed with the existing variable `VOCABIST_AI_STATE_DIR=/tmp/vocabist-ai-state`. Then `/readyz`, `/api/`, `/api/auth/providers`, `/api/auth/me`, `/api/words` behaved correctly |
| B. Supabase (supabase-py → httpx → PostgREST) | **PASS** | counts: topics=6, words=855; `match_word_embeddings` RPC (pgvector, 2048-d) returned 5 hits with the source word ranked first |
| C. Session authentication (DB-backed opaque tokens) | **PASS** | Real `get_current_user`: valid fixture → 200; expired → 401 "Session expired"; unknown/missing → 401; random token against the real DB → 401 "Invalid session" |
| D. Password hashing, existing passlib path | **FAIL** | `ValueError: password cannot be longer than 72 bytes…` from passlib 1.7.4 + bcrypt 5.0.0 (the only bcrypt build Pyodide ships) |
| D. Password hashing, direct bcrypt | **PASS** | Verifies a `$2b$12$` hash created by the production passlib/bcrypt 4.1.3 stack. Wrong password rejected. New hashes keep `$2b$12$`. About 0.5–0.7 s per operation (client-timed) |
| E. NVIDIA via the existing AI Gateway | **PASS** | `gateway.run_embedding` → `nemotron-embed-v2`, 2048 dims, no fallback, 1.33 s. Two concurrent httpx calls overlapped (≈3.7 s total for two 2 s requests). A 1.5 s timeout raised `httpx.ConnectTimeout` (a `TimeoutException` subclass) |
| F. Visual Capture memory | **FAIL at the current 10 MB guard** | The real `extract_from_image()` path with synthetic data and a local echo upstream pushed isolate memory **65.4 → 135.8 MB** for one 7 MB image (9.8 MB data URL). That exceeds the 128 MB limit. 1 MB image → 78.5 MB, 4 MB → 94.2 MB |
| G. Fire-and-forget background tasks | **FAIL** (blocker confirmed) | `asyncio.create_task` jobs never progressed past their first `await` after the response: still `started` 57 s later, even with a 3 s delay. The same job registered with `wait_until` finished (`io_done`, HTTP 200) |
| Magpie TTS (gRPC) | **FAIL** (blocker confirmed) | `import grpc` → `ModuleNotFoundError`; `make_tts()` → `NoModelAvailable: all speech models failed`. This is caught by the existing routes, so they return 503 / `tts_url: null` |
| Bundle size | **PASS** | `deploy --dry-run`: 25,575 KiB uncompressed (6,577 KiB gzip), 1,283 modules; limit 64 MiB |
| Dependency resolution for Pyodide | **PASS** | pywrangler resolved all 38 packages to Pyodide/PyEmscripten wheels (see the dependency list below) |
| Local tooling on Windows | **PARTIAL** | Resolution works, but the install step fails because of a uv/pyodide-venv path bug (`home = C:\c\Users\…`). Worked around with `install_vendor_windows.py`. A cleaner directory-junction workaround was blocked by Kiro's security policy as unsafe, and was not attempted again |
| Production CPU time, memory limit, startup limit, snapshot | **NOT TESTED** | Requires a real deployment, which this task excluded |

## Test details

### A. Runtime startup

- `/healthz` → 200 in 548 ms on the first request (cold), then 44 ms.
- `/poc/info` reports:
  - packages fastapi 0.110.1, starlette 0.37.2, pydantic 2.14.4 / core 2.50.5, httpx 0.28.1, supabase 2.32.0, bcrypt 5.0.0, cryptography 47.0.0, websockets 15.0.1;
  - 453 modules loaded;
  - WebAssembly memory 45.4 MB.
- **RUNTIME:** the ASGI adapter runs a full lifespan startup/shutdown cycle **on every request**. The POC lifespan counter went 3 → 4 across consecutive requests.
  - **SOURCE:** `workers/asgi.py` `fetch()` calls `start_application(app)` per request.
  - Consequence: if `server.app` were mounted directly, Vocabist's `@app.on_event("startup")` would run `seed_content()` (4 `count_collection` queries) on every request. The POC entry sends lifespan events only to its own app, so the backend startup hook never runs. It isn't needed: Supabase indexes are a no-op and seeding only touches empty tables.

### A2. Unmodified backend import

- **First attempt:** `PermissionError: [Errno 2] Permission denied: '/session/metadata/vocabist_backend/ai/state'`.
  - Cause: `ai/state_store.configure()` runs at import time and calls `os.makedirs` next to the code.
  - The bundle directory is read-only; `/tmp` is writable but in memory only.
- **Fix:** set the existing variable `VOCABIST_AI_STATE_DIR=/tmp/vocabist-ai-state`, which is what the Dockerfile already does for Cloud Run. No code change.
- **Import cost:** a lazy import of `server` takes **3.6–3.7 s**, raising memory to 65.4 MB (716 modules). This is paid once per new isolate in this POC design (section 4, C2).
- **Real routes:**

  | Route | Result |
  |---|---|
  | `/readyz` | 200, database true, NVIDIA configured |
  | `GET /api/` | 200 |
  | `/api/auth/providers` | 200 |
  | `/api/auth/me` (no token) | 401 |
  | `/api/words` (no token) | 401 |

  Warm requests took 67–80 ms client-side.

### B. Supabase

- The existing `SupabaseRepository` uses supabase-py `AsyncClient` → postgrest → httpx. All of it worked inside Workers: Pyodide's httpx transport works over the runtime's network APIs.
- Read-only operations only:
  - `count_collection` (topics 6, words 855, 1.28 s including client creation);
  - one `word_embeddings` row;
  - `semantic_search()` → RPC `match_word_embeddings` (1.84 s cold).
- No writes and no schema access. Credentials were never printed (presence flags only).

### C. Sessions

- Exercised the real `server.get_current_user` and `server.make_token()` (43-character URL-safe tokens).
- An in-memory fixture repository swapped in for the duration of the call provided the four synthetic cases.
- A real database lookup with a random token returned 401 "Invalid session".
- `GET /api/auth/me` with a random bearer token returned 401 through the real route.
- No tokens or hashes were printed. No user data was touched.

### D. Password hashing

- **Fixture:** `$2b$12$…`, generated on native CPython with the production `CryptContext(schemes=["bcrypt"])` (passlib 1.7.4, bcrypt 4.1.3, cost 12) for the synthetic password `poc-synthetic-Passw0rd!`.
- **passlib in Workers:** `ValueError: password cannot be longer than 72 bytes, truncate manually if necessary (e.g. my_password[:72])`.
  - The error comes from passlib's backend self-test, which hashes a long secret. It fires on the first `verify`/`hash` call.
  - Consequence: on Workers, `/api/auth/register`, `/api/auth/login` (for existing users), password change and email-account deletion would all return 500.
- **Direct bcrypt in Workers:** `checkpw` verifies the fixture, rejects a wrong password, and `hashpw(…, gensalt(12))` produces `$2b$12$`.
- **Timing (client-measured, median of 3):**

  | Operation | Time |
  |---|---|
  | No-op request | 57 ms |
  | `checkpw` | 625 ms |
  | `hashpw` | 549 ms |

  So about **0.5–0.6 s of CPU per hash or verify** on this machine. Native CPython measured 0.40 s.
- **Smallest safe fix:** in `server.py`, replace `pwd_ctx.hash` and `pwd_ctx.verify` (5 call sites in 4 routes: register, login, account delete, password change) with two helpers:

  ```python
  def hash_password(pw: str) -> str:
      return bcrypt.hashpw(pw.encode(), bcrypt.gensalt(12)).decode()

  def verify_password(pw: str, h: str) -> bool:
      return bcrypt.checkpw(pw.encode(), h.encode())
  ```

  Keep cost 12 and the `$2b$` format; existing hashes stay valid, as tested.
  - Inputs longer than 72 bytes must be rejected or limited at the model level, since bcrypt 5 raises on them. passlib/bcrypt 4 silently truncated such inputs, so this matches the effective behaviour for normal passwords.
  - The Docker/Cloud Run path accepts the same change. The repo pins bcrypt 4.1.3, which provides the same API.

### E. NVIDIA

- One low-cost request: a single short query embedding through the existing gateway. No chat, vision or batch calls.
- Async concurrency and timeout tests used `httpbin.org`, not NVIDIA.
- httpx surfaces timeouts as `ConnectTimeout` in Pyodide. The gateway catches the base class `httpx.TimeoutException` (`ai/providers/nvidia.py:130`), so classification is unchanged.

### F. Visual Capture memory

- Method:
  - `POST /poc/visual-memory` runs the real `ai.tasks.multimodal.extract_from_image()` → gateway → NVIDIA provider.
  - `NVIDIA_API_BASE_URL` is temporarily pointed at a local echo server that returns an empty extraction, so there was no AI cost and no external upload.
  - Images are random bytes; no real user images.

| Raw image | Data URL | Python peak (tracemalloc) | Isolate memory after |
|---|---|---|---|
| 1 MB | 1.4 MB | 5.7 MB | 78.5 MB |
| 4 MB | 5.6 MB | 22.7 MB | 94.2 MB |
| 7 MB (fresh isolate) | 9.8 MB | 39.7 MB | **135.8 MB** (> 128 MB limit) |

- Python holds about **4× the data URL size** at peak: request bytes, the decoded dict, the JSON-serialised upstream payload, and httpx buffers.
- WebAssembly memory grows and never shrinks within an isolate. Concurrent uploads in one isolate add up.
- **Safe envelope (INFER):** keep a data URL at or under about 3 MB (roughly a 2 MB JPEG), which stays below about 100 MB.
- Today's server guard allows 10 MB (`server.py:1985`). The guard must drop, and the app should downscale before upload.

### G. Background tasks

- `/poc/bg/start` mimics `ai/jobs.py:52` and `ai/embedding_jobs.py:64`: `asyncio.create_task(job())`, then return immediately. The job sleeps, then does outbound I/O.

| Mode | Delay | Status at +12 s | Status at +57 s |
|---|---|---|---|
| `create_task` | 3 s | started | **started** (never resumed) |
| `create_task` | 45 s | started | **started** |
| `wait_until` | 3 s | io_done (HTTP 200) | io_done |

- Tasks the runtime isn't told about are not driven after the response is returned. Cloudflare documents `waitUntil` as extending work by **at most 30 s**, so it cannot carry multi-minute admin jobs either.

### Bundle

`pywrangler deploy --dry-run --outdir .dryrun` (nothing uploaded):

- Total upload 25,574.94 KiB, gzip 6,577.11 KiB.
- 1,283 modules.
- Vendored packages 24,989 KiB.

---

## 1. Dependencies: compatible vs incompatible (runtime-verified)

**Installed and imported in the Workers runtime:**

| Packages | Versions |
|---|---|
| fastapi, starlette, pydantic, pydantic-core (PyEmscripten wheel from PyPI) | 0.110.1, 0.37.2, 2.14.4, 2.50.5 |
| anyio, httpx, httpcore, h11, h2, hpack, hyperframe, idna, certifi | 4.16.0, 0.28.1, … |
| supabase, postgrest, supabase-auth, storage3, supabase-functions, realtime, websockets | 2.32.0 ×6, 15.0.1 |
| bcrypt (Pyodide build), cryptography, cffi, pycparser | 5.0.0, 47.0.0, 2.0.0, 3.12 |
| pyjwt, deprecation, strenum, multidict, yarl, propcache, packaging, typing-* | pure Python |
| email-validator, dnspython, python-multipart, python-dotenv, pypdf | 2.4.0, 2.9.2, 0.0.34, 1.2.4, 7.2.0 |
| passlib | 1.7.4. **Installs and imports, but fails at first use with bcrypt 5** |

**Not usable in Workers:**

| Package | Status |
|---|---|
| grpcio / grpcio-tools | No Pyodide build. `ModuleNotFoundError` at runtime |
| nvidia-riva-client | Depends on grpcio. Excluded |
| uvicorn | Not needed; the Workers ASGI adapter replaces it |
| motor, pymongo | Legacy and excluded; not imported with `DB_BACKEND=supabase` |

**Version drift versus `backend/requirements.txt`:** pydantic resolves to 2.14.4 (repo 2.13.5), bcrypt to 5.0.0 (repo 4.1.3), cryptography to 47.0.0 (repo 50.0.2), python-multipart to 0.0.34 (repo 0.0.32). None broke the tested paths except bcrypt with passlib.

## 2. The five known blockers: verdict, fix and estimate

| # | Blocker | POC verdict | Concrete solution | Estimate |
|---|---|---|---|---|
| 1 | Magpie TTS on gRPC/Riva | **Confirmed incompatible** | Small HTTP→gRPC TTS adapter outside the Worker that reuses `_riva_synthesize` (Cloud Run, or a Cloudflare Container). `ai/providers/nvidia.py speech()` calls it over HTTPS when `TTS_SERVICE_URL` is set. Check first whether NVIDIA exposes Magpie over HTTP | 1–2 days (adapter + provider branch + deploy) |
| 2 | AI settings/usage on local files | **Confirmed**: per-isolate `/tmp` only; works but does not persist or share | Move `ai/state_store.py` to Supabase tables (`ai_state_config`, `ai_usage_events`, `ai_jobs`) behind the same async functions. Interim: `VOCABIST_AI_STATE_DIR=/tmp/...` | 1.5–2 days incl. migration SQL + tests |
| 3 | `asyncio.create_task` jobs | **Confirmed**: tasks don't run after the response | Cloudflare **Workflows (Python)**: one `WorkflowEntrypoint` per job type, wrapping the existing batch loop as `step.do` steps; the admin route calls `env.<WORKFLOW>.create(params)`. Job status stays in the existing DB table. Alternative with no new infrastructure: run the jobs via CLI or a Cloud Run job | 2–3 days |
| 4 | Env read at import time | **Solved for local dev** by the entry shim (lazy import after copying `env` → `os.environ`) | Keep the shim. To let the deploy-time snapshot include the backend, defer env reads in `db/supabase_repo.py` (module-level `SUPABASE_URL`/key and the `__init__` check) and `server.py` (CORS/APP_URL) to first use. Measured payoff: 3.6 s cold import per isolate | 0.5–1 day |
| 5 | passlib + bcrypt 5 | **Confirmed failure**; direct bcrypt verified compatible with existing hashes | Replace the 5 passlib call sites with `bcrypt.hashpw`/`checkpw` helpers (cost 12); add a ≤72-byte password limit | 0.5 day incl. tests |

Additional findings:

| # | Finding | Severity | Fix | Estimate |
|---|---|---|---|---|
| A | Visual Capture memory: one 7 MB image exceeds 128 MB | High | Lower the guard to about 3 MB data URL; downscale or recompress in the app (≈1600 px JPEG q≈0.8) | 0.5–1 day (server + app) |
| B | Lifespan runs per request in `workers.asgi` | Medium | Don't forward lifespan to `server.app` (the POC does this already), or remove the `startup` hook from the Worker path | Done in shim |
| C | Read-only bundle FS | Low | `VOCABIST_AI_STATE_DIR=/tmp/...` (existing variable) | Done (config) |
| D | In-memory rate limits/duplicate guards are per isolate | Medium | Supabase counters or the Workers rate-limiting binding | 1 day |
| E | bcrypt CPU ~0.5–0.6 s per login | Plan | Workers Paid (Free allows 10 ms CPU) | Config |
| F | Windows local tooling bug | Dev-only | `install_vendor_windows.py`, or develop under WSL/macOS/Linux, or report upstream | n/a |

**Estimated total to a production-ready Worker:** about 8–12 developer-days (INFER), plus staging verification.

## 3. Code changes needed for full migration

All of these go on a branch, keep the Docker/Cloud Run path working, and run the existing tests.

1. `cloudflare/` (or this folder, hardened): `pyproject.toml`, `wrangler.jsonc`, `src/entry.py`. Build packaging should replace `sync_backend.py`.
2. `server.py`: bcrypt helpers replacing passlib (5 call sites); a ≤72-byte password validator; lower the Visual Capture size guard; optionally lazy CORS/APP_URL reads.
3. `db/supabase_repo.py`: read `SUPABASE_URL`/`SUPABASE_SERVICE_ROLE_KEY` at first `_client()` call instead of at import.
4. `ai/state_store.py`: Supabase-backed implementation (plus migration SQL for 3 new tables; existing tables untouched).
5. `ai/jobs.py`, `ai/embedding_jobs.py`: dispatch to Workflows when running on Workers; keep `create_task` for Docker.
6. `ai/providers/nvidia.py` `speech()`: HTTPS call to the TTS adapter when configured.
7. In-memory rate limiting (`_translate_hits`, attempt guards): shared store.
8. Mobile app: downscale images before Visual Capture upload.
9. `requirements.txt`: drop passlib once the helpers land; keep the bcrypt pin for Docker.

## 4. Estimated Cloudflare cost (INFER, from measured inputs)

Inputs:

- **Measured:** bcrypt about 0.6 s per login/register; cold backend import 3.6 s per new isolate (current lazy design); simple routes return in tens of milliseconds locally.
- **Assumed:** 40 ms average CPU per API request; 2% of requests hash or verify a password; 1,000 new isolates per month.
- **Pricing:** Workers Paid $5/month includes 10M requests and 30M CPU-ms; then $0.30 per million requests and $0.02 per million CPU-ms.

| Scenario | Requests/mo | CPU-ms/mo | Monthly |
|---|---|---|---|
| Pilot | 100k | 4M + 1.2M + 3.6M ≈ 8.8M | **$5.00** |
| Small launch | 3M | 120M + 36M + 3.6M ≈ 160M | $5 + 130×$0.02 ≈ **$7.60** |
| Growth | 10M | 400M + 120M + 3.6M ≈ 524M | $5 + 494×$0.02 ≈ **$14.88** |

Not included:

- Workflows usage (admin jobs only; small).
- The TTS adapter: free tier or a few dollars on Cloud Run.
- Supabase and NVIDIA usage, which are unchanged.

The Free plan is not viable because of its 10 ms CPU limit.

## 5. Recommendation

**Proceed with conditions.** The core of the existing backend runs unmodified inside the Cloudflare Python Workers runtime:

- FastAPI routing and middleware;
- Supabase with pgvector RPCs;
- DB-backed session validation;
- the NVIDIA AI Gateway with async httpx and timeouts.

The remaining work is a bounded list of targeted changes, not a rewrite.

Conditions before production:

1. Fix password hashing (direct bcrypt).
2. Cap Visual Capture image size and downscale in the app.
3. Move AI state to Supabase.
4. Move admin jobs to Workflows, or run them externally.
5. Run TTS through an external adapter.
6. Pass a real **staging** deployment test, which this POC could not do, for:
   - CPU time per request (Workers Logs);
   - the 128 MB limit under concurrent requests;
   - snapshot/startup time;
   - cold-start latency.

## 6. Next steps toward production

1. Commit this POC on the experimental branch, after review.
2. Implement blockers 5 and 4 (bcrypt helpers, deferred env reads) in `backend/` behind tests. They are also safe for Cloud Run.
3. Add the Visual Capture size cap and in-app downscaling.
4. Choose and build the TTS adapter (or confirm an NVIDIA HTTP endpoint).
5. Implement the Supabase-backed `state_store`, with migration SQL reviewed before it is applied.
6. Implement Python Workflows for the two admin job types.
7. Create a Workers Paid account and a **staging** Worker on `workers.dev`, with secrets set via `wrangler secret put`. Run the A–G suite against it and record CPU, memory and cold-start numbers.
8. Point the Android preview build at staging via Server settings and run an end-to-end smoke test.
9. Add a custom domain and do a gradual rollout; keep Cloud Run as the rollback target for one release.
