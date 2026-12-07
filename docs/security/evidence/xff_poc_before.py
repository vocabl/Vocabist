import sys, asyncio
sys.path.insert(0, "/projects/sandbox/Vocabist/backend")
import types
# stub email_delivery/passwords deps not needed for limiter test
import password_reset as pr
from fastapi import FastAPI, Request
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware
import httpx

app = FastAPI()
@app.get("/probe")
async def probe(request: Request):
    pr.LIMITS["login_fail_ip"].hit(pr._key(pr.client_ip(request)))
    return {"seen_ip": pr.client_ip(request)}
app = ProxyHeadersMiddleware(app, trusted_hosts="*")   # == --forwarded-allow-ips='*'

async def main():
    t = httpx.ASGITransport(app=app, client=("10.0.0.1", 1234))
    async with httpx.AsyncClient(transport=t, base_url="http://x") as c:
        r1 = await c.get("/probe", headers={"X-Forwarded-For": "203.0.113.7"})
        r2 = await c.get("/probe", headers={"X-Forwarded-For": "198.51.100.9, 203.0.113.7"})
        print("client-supplied XFF accepted as client IP:", r1.json(), r2.json())
        # 200 requests, each with a different forged IP: how many distinct limiter keys?
        for i in range(200):
            await c.get("/probe", headers={"X-Forwarded-For": f"192.0.2.{i%250}.{i}".replace(".", "x") if False else f"10.1.{i//250}.{i%250}"})
        print("distinct per-IP limiter buckets after 200 forged requests:", len(pr.LIMITS["login_fail_ip"]._hits), "(limit is 50 failures/IP/15min)")
asyncio.run(main())
