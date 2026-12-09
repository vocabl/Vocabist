"""Read & Learn for students: only published articles, questions without answers,
server-side comprehension check recorded as reading activity, vocabulary notes linked
to published words, and the repository's curated articles all pass the article gate.
In process; no database."""
import copy
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import server  # noqa: E402
from content_quality import article_readiness  # noqa: E402
from seed_data import ARTICLES, TOPICS  # noqa: E402
from test_practice_flow import FakeRepo, USER  # noqa: E402


class ReadRepo(FakeRepo):
    def __init__(self):
        super().__init__()
        self.articles = {a["id"]: copy.deepcopy(a) for a in ARTICLES}
        self.articles["draft"] = {**copy.deepcopy(ARTICLES[0]), "id": "draft", "status": "REVIEW"}
        self.articles["legacy"] = {k: v for k, v in copy.deepcopy(ARTICLES[1]).items()
                                   if k not in ("status", "questions")} | {"id": "legacy"}

    async def get_articles(self, level, topic):
        return [{k: v for k, v in copy.deepcopy(a).items() if k != "body"} for a in self.articles.values()
                if (not level or a["level"] == level) and (not topic or a["topic"] == topic)]

    async def get_article_by_id(self, aid):
        return copy.deepcopy(self.articles.get(aid))


@pytest.fixture
def client(monkeypatch):
    repo = ReadRepo()
    monkeypatch.setattr(server, "repo", repo)
    server.app.dependency_overrides[server.get_current_user] = lambda: dict(USER)
    yield TestClient(server.app), repo
    server.app.dependency_overrides.clear()


def test_curated_articles_pass_the_gate_at_every_level():
    topics = {t["slug"] for t in TOPICS}
    assert {a["level"] for a in ARTICLES} == {"A1", "A2", "B1", "B2", "C1", "C2"}
    for a in ARTICLES:
        r = article_readiness(a, topics=topics)
        assert r["ready"], (a["id"], r["blocking"])
        assert len(a["questions"]) >= 3 and a["key_expressions"] and a["vocabulary"], a["id"]


def test_only_published_articles_are_listed_in_level_order(client):
    c, repo = client
    arts = c.get("/api/articles").json()["articles"]
    ids = [a["id"] for a in arts]
    assert "draft" not in ids and "legacy" in ids                       # no status = published before 021
    levels = [a["level"] for a in arts]
    assert levels == sorted(levels, key=["A1", "A2", "B1", "B2", "C1", "C2"].index)
    assert c.get("/api/articles/draft").status_code == 404


def test_questions_hide_answers_and_check_scores_on_the_server(client):
    c, repo = client
    art = c.get("/api/articles/a-busy-saturday").json()["article"]
    assert art["questions"] and all(set(q) == {"question", "options"} for q in art["questions"])
    assert "reviewed_by" not in art
    right = [q["answer"] for q in ARTICLES[[a["id"] for a in ARTICLES].index("a-busy-saturday")]["questions"]]
    wrong = [(x + 1) % 3 for x in right]
    r = c.post("/api/articles/a-busy-saturday/check", json={"answers": wrong}).json()
    assert r["correct"] == 0 and all(x["explanation"] for x in r["results"])
    r = c.post("/api/articles/a-busy-saturday/check", json={"answers": right}).json()
    assert r["correct"] == r["total"] == 3
    done = [e for e in repo.events if e["event"] == "article_completed"]
    # One completion per article (Phase 6): trying again is scored but not recorded as a second read.
    assert len(done) == 1 and done[0]["props"] == {"article_id": "a-busy-saturday", "level": "A1",
                                                   "correct": 0, "total": 3}
    assert repo.xp == 0 and repo.progress == {}                         # reading changes no word progress
    assert next(a for a in c.get("/api/articles").json()["articles"] if a["id"] == "a-busy-saturday")["read"]
    assert c.post("/api/articles/a-busy-saturday/check", json={"answers": [0]}).status_code == 422
    assert c.post("/api/articles/legacy/check", json={"answers": [0]}).status_code == 400
    assert c.post("/api/articles/draft/check", json={"answers": [0, 0, 0]}).status_code == 404


def test_vocabulary_notes_link_to_published_words(client):
    c, repo = client
    repo.words["busy"] = {**copy.deepcopy(next(iter(repo.words.values()))), "id": "busy", "headword": "busy"}
    voc = c.get("/api/articles/a-busy-saturday").json()["article"]["vocabulary"]
    assert {v["headword"]: v["word_id"] for v in voc} == {"busy": "busy", "noisy": None}


def test_recommended_articles_and_article_words(client):
    c, repo = client
    rec = c.get("/api/articles/recommended")
    assert rec.status_code == 200                                    # not captured by /articles/{id}
    ids = [a["id"] for a in rec.json()["articles"]]
    assert ids and "draft" not in ids and len(ids) <= 3
    assert all(a["reasons"] for a in rec.json()["articles"])
    c.post("/api/articles/a-busy-saturday/check", json={"answers": [0, 0, 0]})
    assert "a-busy-saturday" not in [a["id"] for a in c.get("/api/articles/recommended").json()["articles"]]
    words = c.get("/api/articles/a-busy-saturday/words").json()
    assert set(words) >= {"new", "learning", "known", "practice_ids", "unlinked_notes"}
    assert repo.progress == {} and repo.xp == 0                      # read-only
    assert c.get("/api/articles/draft/words").status_code == 404
