import os, sys
wt = os.environ["WT"]
sys.path.insert(0, wt); sys.path.insert(0, os.path.join(wt, "tests"))
os.chdir(wt)
os.environ.update(DB_BACKEND="supabase", SUPABASE_URL="http://127.0.0.1:9", VOCABIST_AI_STATE_DIR="/tmp/aas-e2e2")
os.environ["SUPABASE_SERVICE_ROLE_KEY"] = "dummy-local-only"
import server, email_delivery
class Cap(email_delivery.EmailSender):
    name = "cap"
    async def send(self, m):
        import re
        open("/tmp/e2e_link.txt", "a").write(re.sub(r"#token=\S+", "#token=<hidden>", [l for l in m.text.splitlines() if "http" in l][0]) + "\n")
email_delivery.set_email_sender(Cap())
if "ContentRepo" in dir(__import__("builtins")) or True:
    try:
        from security_fakes import ContentRepo
        r = ContentRepo(); r.add_user("u1", "victim@example.org", "correct-horse-1", verified=True)
    except ImportError:
        sys.path.insert(0, "/projects/sandbox/audit-work/wt_pr/backend/tests")
        from security_fakes import ContentRepo
        r = ContentRepo(); r.add_user("u1", "victim@example.org", "correct-horse-1", verified=True)
        async def _p(*a, **k): return None
        for n in ("create_password_reset", "invalidate_password_resets"): pass
    server.repo = r
async def _noop(): pass
server.startup = _noop
