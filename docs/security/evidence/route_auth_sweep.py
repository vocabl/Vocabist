"""Authentication sweep (re-run of audit evidence/route_auth_sweep.py after remediation).

Imports the FastAPI app with a dummy environment (no network, no real database) and calls EVERY
operation in the API schema WITHOUT an Authorization header, then with a forged one.
Run from backend/ (uses an in-memory repository; no database, no network):
    cd backend && python ../docs/security/evidence/route_auth_sweep.py
The schema comes from app.openapi(): the public /openapi.json is now disabled in production.
"""
import logging
import os
import re
import sys

os.environ.update(DB_BACKEND="supabase", SUPABASE_URL="http://127.0.0.1:9",
                  VOCABIST_AI_STATE_DIR="/tmp/audit-ai-state-sweep", ADMIN_EMAILS="")
os.environ["SUPABASE_SERVICE_ROLE_KEY"] = "dummy-local-only"   # secret-check: allow (placeholder, never contacts a server)
sys.path.insert(0, ".")
import server  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

sys.path.insert(0, "tests")
from security_fakes import ContentRepo  # noqa: E402

server.repo = ContentRepo()          # in-memory: a forged token is looked up here, never in a real database

logging.getLogger("vocabist").setLevel(logging.CRITICAL)
c = TestClient(server.app, raise_server_exceptions=False)
spec = server.app.openapi()["paths"]


def sweep(headers):
    tally, odd = {}, []
    for path, ops in spec.items():
        for m in ops:
            if m.upper() not in ("GET", "POST", "PUT", "PATCH", "DELETE"):
                continue
            url = re.sub(r"\{[^}]+\}", "x", path)
            kw = {"json": {}} if m in ("post", "put", "patch") else {}
            r = c.request(m.upper(), url, headers=headers, **kw)
            tally[r.status_code] = tally.get(r.status_code, 0) + 1
            if r.status_code not in (401, 403):
                odd.append((m.upper(), path, r.status_code))
    return tally, odd


print("operations in schema:", sum(len([m for m in ops if m.upper() in ("GET", "POST", "PUT", "PATCH", "DELETE")]) for ops in spec.values()))
for label, hdr in (("NO Authorization header", {}), ("forged bearer token", {"Authorization": "Bearer forged-token-value"})):
    tally, odd = sweep(hdr)
    print(f"\nstatus tally with {label}: {tally}")
    for x in sorted(odd, key=lambda t: t[1]):
        print("  not 401/403: %-6s %-48s %s" % x)
print("\n/docs /redoc /openapi.json in production mode:", [c.get(p).status_code for p in ("/docs", "/redoc", "/openapi.json")])
