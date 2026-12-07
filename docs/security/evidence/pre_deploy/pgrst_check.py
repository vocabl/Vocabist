"""Real PostgREST 16.7 in front of the local test database. usage: python pgrst_check.py <backend dir>"""
import asyncio, base64, hashlib, hmac, json, os, sys, time
BACKEND = sys.argv[1]
sys.path.insert(0, BACKEND)
os.environ.update(SUPABASE_URL="http://127.0.0.1:3100", VOCABIST_AI_STATE_DIR="/tmp/aas-pgrst", DB_BACKEND="supabase")
os.environ["SUPABASE_SERVICE_ROLE_KEY"] = "dummy-local-only"
SECRET = os.environ["PGRST_JWT_SECRET"]

def jwt(role):
    b = lambda d: base64.urlsafe_b64encode(json.dumps(d, separators=(",", ":")).encode()).rstrip(b"=")
    head, body = b({"alg": "HS256", "typ": "JWT"}), b({"role": role, "exp": int(time.time()) + 600})
    sig = base64.urlsafe_b64encode(hmac.new(SECRET.encode(), head + b"." + body, hashlib.sha256).digest()).rstrip(b"=")
    return (head + b"." + body + b"." + sig).decode()

from postgrest import AsyncPostgrestClient
from db import supabase_repo as sr

def repo_for(role):
    r = sr.SupabaseRepository.__new__(sr.SupabaseRepository)
    c = AsyncPostgrestClient("http://127.0.0.1:3100", headers={"Authorization": "Bearer " + jwt(role), "apikey": jwt(role)})
    async def _client(): return c
    r._client = _client
    return r, c

async def main():
    repo, c = repo_for("service_role")
    new = hasattr(sr, "pgrst_quote")
    print(f"code under test: {'PR #2 (quoted filters)' if new else 'main (unquoted filters)'}")
    hostile = ["abate", "x%,id.neq.0),(status.eq.DRAFT", 'a"b', "100%", "a,b", ")(", "draftsecret", "a_t", "\\", "id.eq.1,status.eq.DRAFT"]
    for s in hostile:
        try:
            total, rows = await repo.list_words(s, None, None, None, 0, 50)
            hws = sorted(w["headword"] for w in rows)
            leak = "draftsecret" in hws and s != "draftsecret"
            print(f"  search={s!r:36} -> {total:3} rows {hws[:4]}{' <-- DRAFT LEAKED' if leak else ''}")
        except Exception as e:
            print(f"  search={s!r:36} -> ERROR {type(e).__name__}: {str(e)[:80]}")
    if not new:
        return
    # ---- PR-only checks: the new RPC through the real HTTP layer
    key = "pgrst-check:" + str(time.time())
    out = await asyncio.gather(*[repo.rate_limit_hit(key, 7, 3600, 1) for _ in range(40)])
    print("rate_limit_hit via PostgREST, 40 concurrent calls, limit 7 -> allowed:", sum(1 for o in out if o["allowed"]), "| shape:", sorted(out[0].keys()))
    print("peek:", (await repo.rate_limit_hit(key, 7, 3600, 0))["hits"], "| purge:", await repo.purge_expired_security_rows())
    # ---- the anon key (public in every Supabase app) must read nothing
    for role in ("anon", "authenticated"):
        _, cl = repo_for(role)
        for tbl in ("words", "users", "user_sessions", "rate_limit_counters", "email_verification_tokens", "password_reset_tokens"):
            try:
                r = await cl.table(tbl).select("*").limit(1).execute()
                print(f"  {role:13} GET {tbl:27} -> OPEN, {len(r.data)} row(s)  <-- PROBLEM")
            except Exception as e:
                print(f"  {role:13} GET {tbl:27} -> denied ({getattr(e, 'code', '')} {str(getattr(e, 'message', e))[:40]})")
        try:
            await cl.rpc("rate_limit_hit", {"p_key": "x", "p_limit": 1, "p_window_s": 60, "p_cost": 1}).execute()
            print(f"  {role:13} RPC rate_limit_hit -> OPEN  <-- PROBLEM")
        except Exception as e:
            print(f"  {role:13} RPC rate_limit_hit -> denied")
    await c.aclose()

asyncio.run(main())
