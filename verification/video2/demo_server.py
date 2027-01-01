"""Evidence harness only (never deployed): the real FastAPI app with an in-memory repository and
a fixed demo learner, so the real web build can be screenshotted without any database, AI
provider or production data. Unknown repository reads return empty results.

  python verification/video2/demo_server.py 8765
"""
import copy
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
BACKEND = os.path.join(HERE, "..", "..", "backend")
sys.path.insert(0, BACKEND)
sys.path.insert(0, os.path.join(BACKEND, "tests"))
os.environ.setdefault("DB_BACKEND", "mongo")
os.environ.setdefault("VOCABIST_ALLOW_LEGACY_DB", "1")
os.environ["CONTENT_AUDIO_TTS"] = ""          # off, as in production

import uvicorn  # noqa: E402
import server  # noqa: E402
from ai.errors import AIError  # noqa: E402
from ai.gateway import gateway  # noqa: E402
from test_practice_flow import FakeRepo, _w  # noqa: E402

USER = {"user_id": "demo", "email": "demo@example.com", "name": "Demo", "tier": "free", "onboarded": True,
        "email_verified": True, "level": "B1", "daily_minutes": 10, "xp": 0, "streak": 0}

EXTRA = [
    _w("develop", "develop", "to grow, change, or become better over time", ex="Children develop quickly at this age."),
    _w("achieve", "achieve", "to succeed in doing something after working hard", ex="She worked hard to achieve her goals."),
    {**_w("capital", "capital", "money or property used to start or grow a business", pos="noun", cefr="B2",
          topic="business", ex="Paris is the capital of France."),
     "easy_example": "The company raised enough capital to open two new stores."},
    _w("go", "go", "to move or travel to a place", ex="We go to the park on Sundays."),
]


class DemoRepo(FakeRepo):
    def __init__(self):
        super().__init__()
        for w in EXTRA:
            self.words[w["id"]] = copy.deepcopy(w)
        self.profile.update({"user_id": "demo"})

    async def get_user_by_id(self, uid):
        return dict(USER)

    async def load_all_words_minimal(self):
        return [copy.deepcopy(w) for w in self.words.values()]

    def __getattr__(self, name):
        if name.isupper() or name.startswith("_"):
            raise AttributeError(name)          # capability flags (ATOMIC_*, *_SQL): not supported
        async def empty(*a, **k):
            if name.startswith(("find_", "list_", "get_all", "load_")) or name.endswith("s"):
                return []
            return None
        return empty


async def _no_ai(*a, **k):
    raise AIError("AI is not used in the evidence harness")

@server.app.post("/api/_demo/new-word-limit")
async def _demo_limit(n: int):
    """Evidence harness only: lower today's new-word allowance mid-session (as when words were
    started on another device), to reproduce a refused answer."""
    server.ENTITLEMENTS["free"]["daily_new_words"] = n
    return {"daily_new_words": n}


server.repo = DemoRepo()
gateway.run_json = _no_ai
server.app.dependency_overrides[server.get_current_user] = lambda: dict(USER)

if __name__ == "__main__":
    uvicorn.run(server.app, host="127.0.0.1", port=int(sys.argv[1] if len(sys.argv) > 1 else 8765), log_level="warning")
