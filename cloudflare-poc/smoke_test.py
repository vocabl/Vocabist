"""Read-only smoke tests against a running Vocabist API (local workerd or staging).

Usage: python smoke_test.py https://vocabist-api-staging.<sub>.workers.dev [--diag]
  --diag  also run the /poc/* diagnostics (local dev only; 404 when deployed)

Creates/updates/deletes nothing. Prints PASS/FAIL/NOT TESTED lines and writes
results/smoke-<host>.json. Response bodies are scanned for secret-looking
strings and Python tracebacks.
"""
import json
import re
import sys
import time
from pathlib import Path
from urllib.parse import urlparse

import httpx

BASE = (sys.argv[1] if len(sys.argv) > 1 and not sys.argv[1].startswith("--") else "http://127.0.0.1:8787").rstrip("/")
DIAG = "--diag" in sys.argv
SECRETISH = re.compile(r"nvapi-[A-Za-z0-9_\-]{10,}|eyJ[A-Za-z0-9_\-]{20,}\.[A-Za-z0-9_\-]{10,}|service_role|SUPABASE_SERVICE_ROLE_KEY=|Traceback \(most recent call last\)")
results = []


def req(method, path, **kw):
    t = time.perf_counter()
    try:
        r = httpx.request(method, BASE + path, timeout=kw.pop("timeout", 90), **kw)
        return r, round((time.perf_counter() - t) * 1000)
    except Exception as e:  # noqa: BLE001
        return e, round((time.perf_counter() - t) * 1000)


def record(name, ok, detail, ms=None, status="PASS"):
    st = status if ok is None else ("PASS" if ok else "FAIL")
    results.append({"test": name, "result": st, "detail": detail, "ms": ms})
    print(f"{st:10} {name}  ({ms} ms)  {detail}")


def body_clean(r):
    return not SECRETISH.search(r.text if isinstance(r, httpx.Response) else "")


def check(name, method, path, want_status, want=None, **kw):
    r, ms = req(method, path, **kw)
    if not isinstance(r, httpx.Response):
        return record(name, False, f"request error: {type(r).__name__}: {r}", ms)
    try:
        j = r.json()
    except Exception:
        j = None
    ok = r.status_code == want_status and body_clean(r) and (want(j) if want else True)
    record(name, ok, f"HTTP {r.status_code} {json.dumps(j)[:160] if j is not None else r.text[:120]!r}", ms)
    return r, j


# ---- API basics
check("health /healthz", "GET", "/healthz", 200, lambda j: j == {"status": "ok"})
check("readiness /readyz (database + NVIDIA configured)", "GET", "/readyz", 200,
      lambda j: j["status"] == "ok" and j["checks"]["database"] is True and j["checks"]["nvidia_configured"] is True)
check("API root /api/", "GET", "/api/", 200, lambda j: j.get("service") == "vocabist")
check("auth providers /api/auth/providers", "GET", "/api/auth/providers", 200, lambda j: "email" in j)

# ---- authentication (no bypass)
check("missing token -> 401 (/api/auth/me)", "GET", "/api/auth/me", 401)
check("invalid token -> 401 (/api/auth/me)", "GET", "/api/auth/me", 401,
      lambda j: j.get("detail") == "Invalid session", headers={"Authorization": "Bearer " + "x" * 43})
check("malformed auth header -> 401", "GET", "/api/words?limit=1", 401, headers={"Authorization": "Token abc"})
for p in ("/api/words?limit=1", "/api/topics", "/api/profile", "/api/search/hybrid?q=happy", "/api/progress/overview"):
    check(f"protected {p} without token -> 401", "GET", p, 401)
check("protected POST /api/visual-capture/extract without token -> 401", "POST", "/api/visual-capture/extract", 401,
      json={"image": "data:image/jpeg;base64,AAAA"})
check("login with unknown account -> 401 (DB lookup, no write)", "POST", "/api/auth/login", 401,
      json={"email": "nobody.smoke.test@vocabist-smoke.com", "password": "not-a-real-password"})
check("login with over-long password -> 401 not 500", "POST", "/api/auth/login", 401,
      json={"email": "nobody.smoke.test@vocabist-smoke.com", "password": "p" * 300})
check("register with 73-byte password -> 422 (rejected before any write)", "POST", "/api/auth/register", 422,
      lambda j: "72 bytes" in json.dumps(j), json={"email": "x@vocabist-smoke.com", "password": "q" * 73, "name": "x"})
check("malformed JSON -> 422, no traceback", "POST", "/api/auth/login", 422,
      content=b"{not json", headers={"Content-Type": "application/json"})

# ---- CORS: wildcard must not be combined with credentials
r, ms = req("OPTIONS", "/api/auth/me", headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "GET",
                                                 "Access-Control-Request-Headers": "authorization"})
if isinstance(r, httpx.Response):
    aco, acc = r.headers.get("access-control-allow-origin"), r.headers.get("access-control-allow-credentials")
    record("CORS: no wildcard+credentials", not (acc == "true" and aco in ("*", "https://evil.example")),
           f"allow-origin={aco!r} allow-credentials={acc!r}", ms)

# ---- diagnostics (local only): real DB read, pgvector RPC, NVIDIA, sessions, bcrypt
if DIAG:
    r, j = check("Supabase read + pgvector RPC (/poc/supabase)", "GET", "/poc/supabase", 200,
                 lambda j: j["topics_count"] > 0 and j["words_count"] > 0 and j["rpc_match_word_embeddings_hits"] > 0
                 and j["rpc_top_hit_is_source_word"] is True and j["vector_dims"] == 2048)
    check("sessions: valid/expired/unknown/missing + real DB lookup (/poc/session)", "GET", "/poc/session", 200,
          lambda j: j["valid"]["status"] == 200 and j["expired"]["status"] == 401 and j["unknown"]["status"] == 401
          and j["missing"]["status"] == 401 and j["db_random_token"]["status"] == 401)
    check("bcrypt: legacy $2b$12$ hash verifies via backend passwords.py (/poc/passwords)", "GET", "/poc/passwords", 200,
          lambda j: j["legacy_ok"] and j["wrong_rejected"] and j["new_prefix"] == "$2b$12$" and j["too_long_rejected"]
          and j["invalid_hash_safe"])
    check("NVIDIA embedding via existing AI Gateway (/poc/nvidia)", "GET", "/poc/nvidia", 200,
          lambda j: j["ok"] and j["model_key"] == "nemotron-embed-v2" and j["dims"] == 2048
          and "timeout" in j["timeout_test"])
else:
    for n in ("Supabase pgvector similarity via authenticated /api/search/hybrid",
              "existing valid session (needs a disposable test account)",
              "NVIDIA embedding through an authenticated route"):
        record(n, None, "no safe test account on this deployment; verified against the same DB/keys in local workerd", status="NOT TESTED")

host = urlparse(BASE).hostname or "local"
out = Path(__file__).parent / "results"
out.mkdir(exist_ok=True)
(out / f"smoke-{host}.json").write_text(json.dumps(results, indent=1), encoding="utf-8")
fails = [r for r in results if r["result"] == "FAIL"]
print(f"\n{len(results) - len(fails)} ok/not-tested, {len(fails)} FAIL")
sys.exit(1 if fails else 0)
