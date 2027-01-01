"""Evidence harness (never deployed): real FastAPI app, in-memory repository, 30 editorially
reviewed drills published plus 2 published expressions, so the learner screens can be
screenshotted with real content. No production database, no AI provider.

  python verification/editorial/demo_server.py 8765
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
BACKEND = os.path.join(HERE, "..", "..", "backend")
sys.path.insert(0, BACKEND)
sys.path.insert(0, os.path.join(BACKEND, "tests"))
os.environ.setdefault("DB_BACKEND", "mongo")
os.environ.setdefault("VOCABIST_ALLOW_LEGACY_DB", "1")

import uvicorn  # noqa: E402
import server  # noqa: E402
import content_v2_plan as P  # noqa: E402
from content_pipeline import dataset  # noqa: E402
from test_content_v2_api import V2Repo  # noqa: E402

USER = {"user_id": "demo", "email": "demo@example.com", "name": "Demo", "tier": "free", "onboarded": True,
        "email_verified": True, "level": "B1", "daily_minutes": 10, "xp": 0, "streak": 0}

repo = V2Repo()
async def _no_indexes():
    return None
repo.setup_indexes = _no_indexes
ledger = json.load(open(os.path.join(BACKEND, "content_library", "v2", "editorial", "listen_repeat_initial_review.json")))
ids = [e["id"] for e in ledger["entries"]]
by_id = {r["id"]: r for r in (P.drill_row(e["record"]) for e in dataset.load("listen_repeat"))}
for rid in ids:
    repo.add_v2("drills", by_id[rid], "PUBLISHED")
repo.words.update({
    "expr1": {"id": "expr1", "headword": "put off", "entry_type": "phrasal_verb",
              "content_collection": "phrasal_verbs", "status": "PUBLISHED", "cefr": "B1",
              "simple_definition": "to delay something until later", "grammar": "put something off",
              "register": "neutral", "provenance": "CURATED"},
    "expr2": {"id": "expr2", "headword": "a piece of cake", "entry_type": "idiom",
              "content_collection": "idioms_expressions", "status": "PUBLISHED", "cefr": "A2",
              "simple_definition": "something that is very easy", "grammar": "",
              "register": "informal", "provenance": "CURATED"},
    "expr3": {"id": "expr3", "headword": "draft only", "entry_type": "expression",
              "content_collection": "real_world_english", "status": "REVIEW", "cefr": "B1",
              "simple_definition": "not visible", "grammar": "", "register": "neutral",
              "provenance": "AI_GENERATED"},
})
async def _no_seed():
    return None
server.seed_content = _no_seed
server.repo = repo
server.app.dependency_overrides[server.get_current_user] = lambda: dict(USER)

if __name__ == "__main__":
    uvicorn.run(server.app, host="127.0.0.1", port=int(sys.argv[1] if len(sys.argv) > 1 else 8765), log_level="warning")
