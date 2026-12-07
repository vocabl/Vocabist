"""SEC-02 re-test. Original audit PoC (evidence/xff_poc.py) put uvicorn's ProxyHeadersMiddleware
with trusted_hosts="*" in front of the app: the FIRST X-Forwarded-For entry became the client IP, so
200 forged requests made 202 rate-limit buckets. This script sends the same 200 forged requests
through the fixed path (backend/rate_limit.client_ip, uvicorn started with --no-proxy-headers) and
through the login limiter. Run from backend/:  python ../docs/security/evidence/xff_poc_after.py
Local ASGI app only; no network, no database."""
import asyncio
import sys

sys.path.insert(0, ".")
import httpx
from fastapi import FastAPI, Request

import rate_limit

app = FastAPI()


@app.get("/probe")
async def probe(request: Request):
    ip = rate_limit.client_ip(request)
    await rate_limit.record(None, "login_fail_ip", ip)
    return {"seen_ip": ip}


async def main():
    t = httpx.ASGITransport(app=app, client=("10.0.0.1", 1234))      # the platform proxy's address
    async with httpx.AsyncClient(transport=t, base_url="http://x") as c:
        r = await c.get("/probe", headers={"X-Forwarded-For": "6.6.6.6, 203.0.113.7"})
        print("client forges leftmost entry, proxy appends the real one ->", r.json())
        seen = set()
        for i in range(200):
            r = await c.get("/probe", headers={"X-Forwarded-For": f"10.1.{i // 250}.{i % 250}, 203.0.113.7"})
            seen.add(r.json()["seen_ip"])
        print("distinct client addresses seen after 200 forged requests:", len(seen), sorted(seen))
        buckets = len([k for lim in rate_limit._local.values() for k in lim._hits])
        print("rate-limit buckets created:", buckets, "(before the fix: 202)")
        blocked = rate_limit._local_limiter("login_fail_ip", None).peek(rate_limit.key_hash("203.0.113.7"))
        print("real client blocked by the 50-failure limit:", blocked is not None)

asyncio.run(main())
