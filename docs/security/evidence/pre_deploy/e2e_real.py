"""uvicorn -> FastAPI (PR #2) -> real PostgREST -> local PostgreSQL. Launcher module."""
import base64, hashlib, hmac, json, os, sys, time, re
wt = "/projects/sandbox/audit-work/wt_pr/backend"
sys.path.insert(0, wt); os.chdir(wt)
os.environ.update(DB_BACKEND="supabase", SUPABASE_URL="http://127.0.0.1:3100", VOCABIST_AI_STATE_DIR="/tmp/aas-e2e3",
                  PUBLIC_API_URL="https://api.example.org", VOCABIST_ENV="")
os.environ["SUPABASE_SERVICE_ROLE_KEY"] = "dummy-local-only"
SECRET = os.environ["PGRST_JWT_SECRET"]
def jwt(role):
    b = lambda d: base64.urlsafe_b64encode(json.dumps(d, separators=(",", ":")).encode()).rstrip(b"=")
    h, bd = b({"alg": "HS256", "typ": "JWT"}), b({"role": role, "exp": int(time.time()) + 3600})
    return (h + b"." + bd + b"." + base64.urlsafe_b64encode(hmac.new(SECRET.encode(), h + b"." + bd, hashlib.sha256).digest()).rstrip(b"=")).decode()
import server, email_delivery
from postgrest import AsyncPostgrestClient
repo = server.repo
_c = {}
async def _client():
    if "c" not in _c:
        _c["c"] = AsyncPostgrestClient("http://127.0.0.1:3100", headers={"Authorization": "Bearer " + jwt("service_role"), "apikey": jwt("service_role")}, timeout=20)
    return _c["c"]
repo._client = _client
class Cap(email_delivery.EmailSender):
    name = "cap"
    async def send(self, m):
        open("/tmp/e2e_mail.txt", "a").write(m.subject + " | " + re.sub(r"token=\S+", "token=<hidden>", [l for l in m.text.splitlines() if "http" in l][0]) + "\n")
        open("/tmp/e2e_mail_full.txt", "a").write(m.text + "\n")
email_delivery.set_email_sender(Cap())
