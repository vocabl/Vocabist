"""EXPERIMENTAL Cloudflare Python Workers entry point for the Vocabist backend POC.

Local proof of concept only. Nothing here is deployed.

Design (env/snapshot adapter, audit blocker B3):
  * Heavy third-party libraries are imported at module top level so that a
    deployed Worker would capture them in the deploy-time memory snapshot.
  * The existing backend (`server.py`, copied read-only into src/vocabist_backend
    by sync_backend.py) is imported lazily on the first request that needs it,
    AFTER the Worker bindings (vars + secrets) have been copied into os.environ.
    The backend reads os.environ at import time, so this ordering is required.
  * POC diagnostics live under /poc/*. Vocabist's own routes (/api/*, /readyz)
    are forwarded unchanged to the real FastAPI app.
Secrets are never logged or returned; only their presence is reported.
"""
import asyncio
import os
import sys
import time
from pathlib import Path

_IMPORT_T0 = time.perf_counter()

import fastapi  # noqa: E402  (snapshot-able heavy imports)
import pydantic  # noqa: E402
import httpx  # noqa: E402
from fastapi import FastAPI, Request  # noqa: E402
from fastapi.responses import JSONResponse  # noqa: E402
from workers import asgi  # noqa: E402

_TOP_IMPORT_MS = round((time.perf_counter() - _IMPORT_T0) * 1000, 1)

BACKEND_DIR = Path(__file__).parent / "vocabist_backend"

# Existing variable names used by the backend (see audit section 12).
ENV_NAMES = [
    "SUPABASE_URL", "SUPABASE_SERVICE_ROLE_KEY", "DB_BACKEND", "NVIDIA_API_KEY",
    "NVIDIA_API_BASE_URL", "GOOGLE_OAUTH_CLIENT_IDS", "ADMIN_EMAILS", "CORS_ORIGINS",
    "PUBLIC_API_URL", "APP_URL", "REQUEST_TIMEOUT_S", "LONG_REQUEST_TIMEOUT_S",
    "LOG_LEVEL", "TTS_VOICE", "VOCABIST_AI_STATE_DIR", "VOCABIST_AI_STATE_MODE",
    "VOCABIST_BACKGROUND_JOBS", "TTS_GENERATION", "VISUAL_CAPTURE_MAX_IMAGE_BYTES",
]
SECRET_NAMES = {"SUPABASE_SERVICE_ROLE_KEY", "NVIDIA_API_KEY"}

_STATE = {"lifespan_startups": 0, "requests": 0, "vocabist_import_ms": None,
          "vocabist_error": None, "bg": {}}
_vocabist_app = None


def inject_env(env) -> dict:
    """Copy Worker bindings into os.environ (names only are reported)."""
    present = {}
    for name in ENV_NAMES:
        try:
            val = getattr(env, name)
        except AttributeError:
            val = None
        if val is None or str(type(val)).endswith("JsNull'>"):
            present[name] = False
            continue
        sval = str(val)
        if sval in ("undefined", ""):
            present[name] = False
            continue
        os.environ.setdefault(name, sval)
        present[name] = True
    return present


def load_vocabist(env):
    """Import the existing backend once per isolate, after env injection."""
    global _vocabist_app
    if _vocabist_app is None:
        inject_env(env)
        if str(BACKEND_DIR) not in sys.path:
            sys.path.insert(0, str(BACKEND_DIR))
        t0 = time.perf_counter()
        try:
            import server  # noqa: F401  (the unmodified backend module)
        except Exception as e:  # report, don't hide
            _STATE["vocabist_error"] = f"{type(e).__name__}: {e}"
            raise
        _STATE["vocabist_import_ms"] = round((time.perf_counter() - t0) * 1000, 1)
        _vocabist_app = server.app
    return _vocabist_app


# ---------------------------------------------------------------------------
# POC diagnostics app
# ---------------------------------------------------------------------------
from contextlib import asynccontextmanager  # noqa: E402


@asynccontextmanager
async def _poc_lifespan(app):
    _STATE["lifespan_startups"] += 1
    yield


poc = FastAPI(title="Vocabist CF POC", lifespan=_poc_lifespan)


def _heap_bytes():
    """Best-effort WebAssembly linear-memory size (bytes) of this isolate."""
    try:
        import pyodide_js  # type: ignore
        return int(pyodide_js._module.HEAPU8.length)
    except Exception as e:  # noqa: BLE001
        return f"unavailable: {type(e).__name__}"


@poc.get("/healthz")
async def healthz():
    return {"status": "ok"}


@poc.get("/poc/info")
async def info(request: Request):
    import platform
    try:
        import pyodide
        pyver = getattr(pyodide, "__version__", "?")
    except Exception:
        pyver = "?"
    pkgs = {}
    from importlib import metadata
    for p in ("fastapi", "starlette", "pydantic", "pydantic_core", "httpx", "anyio",
              "supabase", "postgrest", "realtime", "websockets", "bcrypt", "passlib",
              "cryptography", "pypdf", "python-multipart", "email-validator", "yarl"):
        try:
            pkgs[p] = metadata.version(p)
        except Exception:
            pkgs[p] = None
    _STATE["requests"] += 1
    return {
        "python": sys.version.split()[0], "platform": platform.platform(),
        "pyodide": pyver, "packages": pkgs, "top_level_import_ms": _TOP_IMPORT_MS,
        "lifespan_startups": _STATE["lifespan_startups"], "requests_seen": _STATE["requests"],
        "heap_bytes": _heap_bytes(), "modules_loaded": len(sys.modules),
        "env_present": inject_env(request.scope["env"]),
    }


@poc.get("/poc/import-backend")
async def import_backend(request: Request):
    t0 = time.perf_counter()
    try:
        load_vocabist(request.scope["env"])
        ok, err = True, None
    except Exception as e:  # noqa: BLE001
        ok, err = False, f"{type(e).__name__}: {e}"
    import traceback
    return {"ok": ok, "error": err,
            "trace": None if ok else traceback.format_exc()[-3000:],
            "import_ms": _STATE["vocabist_import_ms"],
            "wall_ms": round((time.perf_counter() - t0) * 1000, 1),
            "heap_bytes": _heap_bytes(), "modules_loaded": len(sys.modules)}


# ---- Test B: Supabase via the existing repository ----------------------------
@poc.get("/poc/supabase")
async def supabase_test(request: Request):
    load_vocabist(request.scope["env"])
    import server
    from ai.registry import active_embedding_identity
    repo = server.repo
    out = {"repo_class": type(repo).__name__}
    t0 = time.perf_counter()
    out["topics_count"] = await repo.count_collection("topics")
    out["words_count"] = await repo.count_collection("words")
    out["count_ms"] = round((time.perf_counter() - t0) * 1000, 1)
    # read-only pgvector RPC with an already stored vector (no AI call)
    _, model, version, _dims = active_embedding_identity()
    sb = await repo._client()
    t1 = time.perf_counter()
    r = await sb.table("word_embeddings").select("word_id,embedding").eq(
        "embedding_model", model).eq("embedding_version", version).limit(1).execute()
    rows = r.data or []
    out["embedding_rows_fetched"] = len(rows)
    if rows:
        import json as _json
        emb = rows[0]["embedding"]
        vec = _json.loads(emb) if isinstance(emb, str) else emb
        out["vector_dims"] = len(vec)
        hits = await repo.semantic_search(vec, threshold=0.3, limit=5, model=model, version=version)
        out["rpc_match_word_embeddings_hits"] = len(hits)
        out["rpc_top_hit_is_source_word"] = bool(hits) and hits[0].get("id") == rows[0]["word_id"]
    out["rpc_ms"] = round((time.perf_counter() - t1) * 1000, 1)
    out["heap_bytes"] = _heap_bytes()
    return out


# ---- Test C: session validation (existing get_current_user) -------------------
@poc.get("/poc/session")
async def session_test(request: Request):
    load_vocabist(request.scope["env"])
    import server
    from datetime import timedelta
    from fastapi import HTTPException
    from starlette.requests import Request as SRequest

    def fake_request(token):
        headers = [(b"authorization", f"Bearer {token}".encode())] if token else []
        return SRequest({"type": "http", "headers": headers, "method": "GET", "path": "/"})

    class FixtureRepo:  # synthetic, in-memory: no DB writes
        def __init__(self, sessions, users):
            self.sessions, self.users = sessions, users

        async def get_session(self, token):
            return self.sessions.get(token)

        async def get_user_by_id(self, uid):
            return self.users.get(uid)

    now = server.now_utc()
    tok_ok, tok_old = server.make_token(), server.make_token()
    fx = FixtureRepo(
        {tok_ok: {"session_token": tok_ok, "user_id": "user_poc", "expires_at": now + timedelta(days=7)},
         tok_old: {"session_token": tok_old, "user_id": "user_poc", "expires_at": now - timedelta(seconds=1)}},
        {"user_poc": {"user_id": "user_poc", "email": "poc@example.invalid", "tier": "free"}},
    )
    results = {}
    real_repo = server.repo
    server.repo = fx  # get_current_user resolves the module-global `repo` at call time
    try:
        for label, tok in (("valid", tok_ok), ("expired", tok_old), ("unknown", "x" * 43), ("missing", None)):
            try:
                u = await server.get_current_user(fake_request(tok))
                results[label] = {"status": 200, "user_id": u.get("user_id")}
            except HTTPException as e:
                results[label] = {"status": e.status_code, "detail": e.detail}
    finally:
        server.repo = real_repo
    # Real DB-backed lookup, read-only: a random token that cannot exist.
    try:
        await server.get_current_user(fake_request(server.make_token()))
        results["db_random_token"] = {"status": 200}
    except HTTPException as e:
        results["db_random_token"] = {"status": e.status_code, "detail": e.detail}
    results["token_length"] = len(tok_ok)
    return results


# ---- Test D: password hashing ------------------------------------------------
# Synthetic fixture created on native CPython with the production CryptContext
# (passlib 1.7.4 + bcrypt 4.1.3, cost 12). Not a real user's hash.
FIXTURE_PASSWORD = "poc-synthetic-Passw0rd!"
FIXTURE_HASH = "$2b$12$5CvyCsX9YJJ1rcFOLfTCAe9vp1VCtRtXk7Bhj4dg5JXfUVcyln3tK"


@poc.get("/poc/bcrypt")
async def bcrypt_test(request: Request):
    import bcrypt as _bc
    fixture = FIXTURE_HASH
    out = {"bcrypt_version": getattr(_bc, "__version__", "?"), "fixture_prefix": fixture[:7]}
    # 1) direct bcrypt (proposed fix)
    t = time.perf_counter()
    out["direct_verify_fixture"] = _bc.checkpw(FIXTURE_PASSWORD.encode(), fixture.encode()) if fixture else None
    out["direct_verify_ms"] = round((time.perf_counter() - t) * 1000, 1)
    out["direct_wrong_pw_rejected"] = (not _bc.checkpw(b"wrong", fixture.encode())) if fixture else None
    t = time.perf_counter()
    h = _bc.hashpw(FIXTURE_PASSWORD.encode(), _bc.gensalt(12))
    out["direct_hash_ms"] = round((time.perf_counter() - t) * 1000, 1)
    out["direct_hash_prefix"] = h.decode()[:7]
    # 2) existing implementation: passlib CryptContext exactly as server.py builds it
    try:
        from passlib.context import CryptContext
        ctx = CryptContext(schemes=["bcrypt"], deprecated="auto")
        t = time.perf_counter()
        out["passlib_verify_fixture"] = ctx.verify(FIXTURE_PASSWORD, fixture) if fixture else None
        out["passlib_verify_ms"] = round((time.perf_counter() - t) * 1000, 1)
        h2 = ctx.hash(FIXTURE_PASSWORD)
        out["passlib_hash_prefix"] = h2[:7]
        out["passlib_ok"] = True
    except Exception as e:  # noqa: BLE001
        out["passlib_ok"] = False
        out["passlib_error"] = f"{type(e).__name__}: {str(e)[:300]}"
    return out


@poc.get("/poc/passwords")
async def passwords_test(request: Request):
    """The backend's own passwords.py (direct bcrypt) inside the Workers runtime."""
    load_vocabist(request.scope["env"])
    import passwords as pw
    import bcrypt as _bc
    new = pw.hash_password("staging-check-1")
    try:
        pw.hash_password("x" * 73)
        too_long = False
    except pw.PasswordTooLong:
        too_long = True
    return {"bcrypt_version": getattr(_bc, "__version__", "?"),
            "legacy_ok": pw.verify_password(FIXTURE_PASSWORD, FIXTURE_HASH),
            "wrong_rejected": not pw.verify_password("wrong", FIXTURE_HASH),
            "new_prefix": new[:7], "new_verifies": pw.verify_password("staging-check-1", new),
            "too_long_rejected": too_long and not pw.verify_password("x" * 73, FIXTURE_HASH),
            "invalid_hash_safe": not any(pw.verify_password("a", h) for h in ("", "junk", "$2b$12$short", None))}


@poc.get("/poc/bcrypt-op")
async def bcrypt_op(op: str = "noop"):
    """One operation per request, so the client can time it independently of
    in-isolate timers (deployed Workers coarsen timers during CPU work, so
    in-isolate timings are not a reliable CPU measure there)."""
    import bcrypt as _bc
    if op == "direct_verify":
        ok = _bc.checkpw(FIXTURE_PASSWORD.encode(), FIXTURE_HASH.encode())
    elif op == "direct_hash":
        ok = _bc.hashpw(FIXTURE_PASSWORD.encode(), _bc.gensalt(12)).startswith(b"$2b$12$")
    elif op == "passlib_verify":
        from passlib.context import CryptContext
        ok = CryptContext(schemes=["bcrypt"], deprecated="auto").verify(FIXTURE_PASSWORD, FIXTURE_HASH)
    else:
        ok = True
    return {"op": op, "ok": ok}


# ---- Test E: NVIDIA through the existing AI Gateway --------------------------
@poc.get("/poc/nvidia")
async def nvidia_test(request: Request):
    load_vocabist(request.scope["env"])
    from ai.gateway import gateway
    out = {"nvidia_key_present": bool(os.environ.get("NVIDIA_API_KEY"))}
    t = time.perf_counter()
    try:
        res = await gateway.run_embedding(["vocabulary"], input_type="query", user_id="poc")
        vec = (res.data or [[]])[0]
        out.update(ok=res.ok, model_key=res.model_key, dims=len(vec), fallback_used=res.fallback_used)
    except Exception as e:  # noqa: BLE001
        out.update(ok=False, error=f"{type(e).__name__}: {str(e)[:300]}")
    out["embedding_ms"] = round((time.perf_counter() - t) * 1000, 1)
    # async concurrency + timeout handling with httpx (no NVIDIA cost)
    async def get(url, timeout):
        t0 = time.perf_counter()
        try:
            async with httpx.AsyncClient(timeout=timeout) as c:
                r = await c.get(url)
            return {"status": r.status_code, "ms": round((time.perf_counter() - t0) * 1000)}
        except httpx.TimeoutException as e:
            return {"timeout": type(e).__name__, "ms": round((time.perf_counter() - t0) * 1000)}
        except Exception as e:  # noqa: BLE001
            return {"error": f"{type(e).__name__}: {str(e)[:200]}", "ms": round((time.perf_counter() - t0) * 1000)}
    t = time.perf_counter()
    a, b = await asyncio.gather(get("https://httpbin.org/delay/2", 10), get("https://httpbin.org/delay/2", 10))
    out["parallel_two_2s_requests_total_ms"] = round((time.perf_counter() - t) * 1000)
    out["parallel_results"] = [a, b]
    out["timeout_test"] = await get("https://httpbin.org/delay/5", 1.5)
    return out


# ---- Test F: Visual Capture memory -------------------------------------------
@poc.post("/poc/visual-memory")
async def visual_memory(request: Request):
    """Run the real extract_from_image() path with a synthetic image, but with the
    NVIDIA base URL pointed at a local echo server (no real AI call, no upload)."""
    import tracemalloc
    load_vocabist(request.scope["env"])
    from ai.tasks.multimodal import extract_from_image
    heap0 = _heap_bytes()
    tracemalloc.start()
    t = time.perf_counter()
    payload = await request.json()
    image = str(payload.get("image", ""))
    echo = str(payload.get("echo_base_url", ""))
    after_parse = tracemalloc.get_traced_memory()
    saved = os.environ.get("NVIDIA_API_BASE_URL")
    os.environ["NVIDIA_API_BASE_URL"] = echo
    err = None
    try:
        await extract_from_image(image, max_words=15, user_id="poc")
    except Exception as e:  # noqa: BLE001  (echo returns an empty extraction)
        err = f"{type(e).__name__}: {str(e)[:200]}"
    finally:
        if saved is None:
            os.environ.pop("NVIDIA_API_BASE_URL", None)
        else:
            os.environ["NVIDIA_API_BASE_URL"] = saved
    cur, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    return {"image_chars": len(image), "python_peak_mb": round(peak / 1048576, 1),
            "python_after_parse_mb": round(after_parse[0] / 1048576, 1),
            "heap_before_bytes": heap0, "heap_after_bytes": _heap_bytes(),
            "wall_ms": round((time.perf_counter() - t) * 1000), "extract_result": err or "ok"}


# ---- Blocker 1: Magpie TTS (gRPC) ---------------------------------------------
@poc.get("/poc/tts")
async def tts_test(request: Request):
    """Calls the existing make_tts() path. nvidia-riva-client/grpcio are NOT
    installed in this Worker (no Pyodide build), so this shows the failure mode
    the app would see. No NVIDIA request can be made by this path."""
    load_vocabist(request.scope["env"])
    import server
    out = {}
    try:
        import grpc  # noqa: F401
        out["grpc_importable"] = True
    except Exception as e:  # noqa: BLE001
        out["grpc_importable"] = f"{type(e).__name__}: {e}"
    try:
        key = await server.make_tts("poc")
        out["make_tts"] = f"returned key {key[:8]}..."
    except Exception as e:  # noqa: BLE001
        out["make_tts"] = f"{type(e).__name__}: {str(e)[:300]}"
    return out


# ---- Test G: fire-and-forget background task ---------------------------------
@poc.get("/poc/bg/start")
async def bg_start(mode: str = "create_task", delay: float = 3.0):
    """Mimics ai/jobs.py: asyncio.create_task() then return immediately.
    After `delay` seconds the task does I/O (an outbound fetch), like a real job."""
    import uuid
    key = f"{mode}-{delay:g}s-{uuid.uuid4().hex[:6]}"
    _STATE["bg"][key] = {"status": "started"}

    async def job():
        try:
            await asyncio.sleep(delay)
            _STATE["bg"][key]["status"] = "slept"
            async with httpx.AsyncClient(timeout=10) as c:
                r = await c.get("https://httpbin.org/get")
            _STATE["bg"][key].update(status="io_done", http=r.status_code)
        except BaseException as e:  # noqa: BLE001  (record cancellation too)
            _STATE["bg"][key].update(status="failed", error=f"{type(e).__name__}: {str(e)[:200]}")
            raise

    if mode == "wait_until":
        from workers import wait_until
        from pyodide.ffi import create_proxy
        fut = asyncio.ensure_future(job())
        wait_until(create_proxy(fut))
    else:
        asyncio.create_task(job())
    return {"key": key, "mode": mode}


@poc.get("/poc/bg/status")
async def bg_status():
    return _STATE["bg"]


# ---------------------------------------------------------------------------
# Router: Vocabist routes → real app; everything else → POC app
# ---------------------------------------------------------------------------
def _diagnostics_enabled(env) -> bool:
    """/poc/* diagnostics are local-dev only (POC_DIAGNOSTICS=1 via run_dev.ps1).
    They are never enabled by wrangler.jsonc, so deployed Workers return 404."""
    try:
        return str(getattr(env, "POC_DIAGNOSTICS")) == "1"
    except AttributeError:
        return False


async def _send_json(send, status: int, body: dict):
    import json as _json
    data = _json.dumps(body).encode()
    await send({"type": "http.response.start", "status": status,
                "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(data)).encode())]})
    await send({"type": "http.response.body", "body": data})


async def app(scope, receive, send):
    if scope["type"] == "lifespan":
        # The Workers ASGI adapter runs lifespan startup on EVERY request. It is
        # answered by the tiny POC app only, so Vocabist's startup hook
        # (seed_content: 4 DB queries) never runs per request on Workers.
        return await poc(scope, receive, send)
    if scope["type"] == "http":
        path = scope.get("path", "")
        if path.startswith("/api") or path == "/readyz":
            try:
                inner = load_vocabist(scope["env"])
            except Exception:
                import logging
                logging.getLogger("vocabist.worker").exception("backend import failed")
                return await _send_json(send, 503, {"detail": "Service starting or misconfigured"})
            return await inner(scope, receive, send)
        if path.startswith("/poc/") and not _diagnostics_enabled(scope["env"]):
            return await _send_json(send, 404, {"detail": "Not Found"})
    return await poc(scope, receive, send)


Default = asgi.entrypoint(app)
