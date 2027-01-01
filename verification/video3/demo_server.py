"""Evidence harness (never deployed): real FastAPI app with in-memory repository and a fixed
demo learner so real game sessions can be played and screenshotted without any database."""
import copy, os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
BACKEND = "/projects/sandbox/Vocabist/backend"
sys.path.insert(0, BACKEND)
sys.path.insert(0, os.path.join(BACKEND, "tests"))
os.environ.setdefault("DB_BACKEND", "mongo")
os.environ.setdefault("VOCABIST_ALLOW_LEGACY_DB", "1")
os.environ.setdefault("GAMES_PERSISTENCE_BACKEND", "memory")

import uvicorn
import server
from test_practice_flow import FakeRepo, _w

USER = {"user_id": "demo", "email": "demo@example.com", "name": "Demo", "tier": "free", "onboarded": True,
        "email_verified": True, "level": "B1", "daily_minutes": 10, "xp": 0, "streak": 0}

EXTRA = [
    _w("capital", "capital", "money or property used to start or grow a business", pos="noun", cefr="B2", topic="business"),
    _w("develop", "develop", "to grow or change into something bigger or better", pos="verb", cefr="B1", topic="business"),
    _w("achieve", "achieve", "to succeed in doing or getting something after effort", pos="verb", cefr="B1", topic="business"),
    _w("ubiquitous", "ubiquitous", "present or found everywhere", pos="adjective", cefr="C1", topic="society"),
    _w("xenophobia", "xenophobia", "an intense dislike or fear of people from other countries", pos="noun", cefr="C2", topic="society"),
    _w("melancholy", "melancholy", "a quiet and lasting feeling of sadness", pos="noun", cefr="C1", topic="emotions"),
]

class DemoRepo(FakeRepo):
    def __init__(self):
        super().__init__()
        for w in EXTRA:
            self.words[w["id"]] = copy.deepcopy(w)
    async def get_user_by_id(self, uid):
        return dict(USER)
    async def load_all_words_minimal(self):
        return [copy.deepcopy(w) for w in self.words.values()]
    def __getattr__(self, name):
        if name.isupper() or name.startswith("_"):
            raise AttributeError(name)
        async def empty(*a, **k):
            if name.startswith(("find_", "list_", "get_all", "load_")) or name.endswith("s"):
                return []
            return None
        return empty

server.repo = DemoRepo()
server.app.dependency_overrides[server.get_current_user] = lambda: dict(USER)

if __name__ == "__main__":
    uvicorn.run(server.app, host="127.0.0.1", port=8765, log_level="warning")
