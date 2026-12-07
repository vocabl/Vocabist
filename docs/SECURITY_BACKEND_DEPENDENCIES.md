# Backend dependency security

Advisory data: GitHub Advisory Database (`gh api advisories`), cross-checked with
`pip-audit` (PyPI / OSV) in the `Dependency audit` workflow.

## Changes

| Package | Before | After | Why |
|---|---|---|---|
| fastapi | 0.110.1 | **0.164.0** | needed for Starlette >= 1.6 (FastAPI 0.164 requires `starlette>=1.6.0`); 0.164.0 is a release after a settled patch series, not the newest one-day-old 0.165.2 |
| starlette | 0.37.2 | **1.10.0** | advisories below; pinned on its own because FastAPI only sets a floor |
| pymongo | 4.6.3 | **4.18.3** | advisories below (legacy MongoDB driver) |
| motor | 3.3.1 | **3.7.1** | latest Motor; requires `pymongo>=4.9,<5` |
| anyio, h11 (transitive) | unpinned | floors `>=4.14.2`, `>=0.16.0` | advisories GHSA-82r6-8w77-94w6 (critical), GHSA-3w57-8xmc-8v26, GHSA-5p39-cfhj-2xmp; GHSA-vqfr-h8mv-ghfj (critical) |
| all transitive | unpinned | `backend/constraints.txt` | reproducible builds: the 50 packages CI resolved, used by the Dockerfile and CI (`pip install -r requirements.txt -c constraints.txt`) |

Unchanged (no applicable advisory): pydantic 2.13.5, python-multipart 0.0.32 (all
advisories fixed by 0.0.31), uvicorn 0.25.0, httpx 0.28.1, pypdf 7.2.0 (advisories fixed
by 6.21.4), bcrypt, supabase, grpcio, protobuf 7.36.2, python-dotenv 1.2.4.

## Advisories remediated

| Advisory | Package | Severity | Affected | Fixed in |
|---|---|---|---|---|
| GHSA-82w8-qh3p-5jfq (CVE-2026-54283) urlencoded form limits ignored | starlette | high | >= 0.4.1, < 1.3.1 | 1.3.1 |
| GHSA-jp82-jpqv-5vv3 (CVE-2026-54282) request path poisons `request.url` host | starlette | low | < 1.3.0 | 1.3.0 |
| GHSA-wqp7-x3pw-xc5r (CVE-2026-48818) StaticFiles UNC SSRF (Windows) | starlette | high | < 1.1.0 | 1.1.0 |
| GHSA-x746-7m8f-x49c (CVE-2026-48817) arbitrary method dispatch in HTTPEndpoint | starlette | medium | < 1.1.0 | 1.1.0 |
| GHSA-86qp-5c8j-p5mr (CVE-2026-48710) Host header poisons `request.url.path` | starlette | medium | <= 1.0.0 | 1.0.1 |
| GHSA-7f5h-v6xp-fcq8 (CVE-2025-62727) Range header O(n^2) | starlette | high | 0.39.0 - 0.49.0 | 0.49.1 |
| GHSA-2c2j-9gv5-cj73 (CVE-2025-54121) large multipart files block the loop | starlette | medium | < 0.47.2 | 0.47.2 |
| GHSA-f96h-pmfr-66vw (CVE-2024-47874) multipart form DoS | starlette | high | < 0.40.0 | 0.40.0 |
| GHSA-98qm-wvgf-w4cf BSON regex out-of-bounds read | pymongo | high | <= 4.18.2 | 4.18.3 |
| GHSA-v4x9-3549-crwv BSON size overflow write | pymongo | high | < 4.18.2 | 4.18.2 |
| GHSA-vp6j-j7w5-5xjj connection-string host injection | pymongo | high | <= 4.18.1 | 4.18.2 |
| GHSA-qx36-8mw2-4r3x forced Unix socket (CSFLE) | pymongo | medium | <= 4.18.1 | 4.18.2 |
| GHSA-8fvv-fgr5-f8ch GridFS id match | pymongo | medium | <= 4.18.0 | 4.18.1 |

`pip-audit` result after the change (run `47747327443` and later): **no known
vulnerabilities** for `requirements.txt` and for every package pinned in
`constraints.txt`. Before: 12 findings in starlette (7) and pymongo (5).

## Code migration

| Breaking change | Effect here | Change |
|---|---|---|
| Starlette 1.0 removed `on_event` / `on_startup` (FastAPI keeps a deprecated shim) | `@app.on_event("startup")` | replaced by a `lifespan` context manager (same startup work) |
| FastAPI 0.132 `strict_content_type`: JSON bodies need a JSON `Content-Type` | the app always sends `application/json`; the password-reset page too | kept on (secure default); test added (`text/plain` -> 422) |
| FastAPI 0.131+ removed `**extra` on parameter helpers | none used (only `default`, `description`, `ge`, `le`, `min_length`, `max_length`) | none |
| FastAPI router tree, null vs omitted bodies, form-bool defaults | no code iterates `router.routes`; no form models | none |
| Starlette TestClient prefers `httpx2` | httpx 0.28 still works (deprecation warning in tests only) | none |

New protection now available and used: FastAPI/Starlette `max_body_size`, enforced while
the body streams in, so chunked uploads without `Content-Length` are bounded too: 12 MB
for the app (visual capture sends images up to ~10 MB as JSON), 9 MB for
`/api/extract-pdf`. The earlier middleware (form content types only on the upload route,
early 413 on a declared size) stays as a first line.

Python runtime: FastAPI 0.164 and Starlette 1.10 need Python >= 3.11; the image uses 3.14.

## Regression evidence (GitHub Actions)

| Check | Result |
|---|---|
| Backend in-process tests (FastAPI TestClient: auth, login rate limit, PDF upload, request limits incl. chunked bodies, admin, practice, sessions, plans, progress) | 668 passed (run `47747832912`) |
| PostgreSQL integration tests | 113 passed + 2 timing tests |
| Production Docker image (new `docker` job): build, lifespan startup, `/healthz`, `/readyz`, `/api/auth/providers`, 401 without token, 415 form body, 422 wrong content type, 413 declared oversize, register -> `/auth/me` 200, token stored hashed, logout -> 401 | passed |
| Mobile API contract | unchanged routes and payloads; the app's own tests and the emulator smoke test run against the same API shape |

Not verified here: the image on Render (you deploy it), behaviour behind Render's proxy,
and the Supabase backend in the container (CI uses MongoDB for the container check and
PostgreSQL for SQL; the Supabase client itself is unchanged at 2.32.0).

## Unresolved

- MongoDB/Motor stay only as the legacy backend. Motor is in maintenance mode; remove both
  when MongoDB is retired.
- `uvicorn` 0.25.0 has no advisory but is old; upgrade separately with its own testing.
