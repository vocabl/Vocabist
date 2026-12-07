import os, sys
sys.path.insert(0, os.getcwd()); sys.path.insert(0, os.path.join(os.getcwd(), "tests"))
os.environ.update(DB_BACKEND="supabase", SUPABASE_URL="http://127.0.0.1:9", VOCABIST_AI_STATE_DIR="/tmp/aas-e2e")
os.environ["SUPABASE_SERVICE_ROLE_KEY"] = "dummy-local-only"
import server
from security_fakes import ContentRepo
server.repo = ContentRepo()
async def _noop(): pass
server.startup = _noop
