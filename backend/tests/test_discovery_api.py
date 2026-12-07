"""Discover suggestions and word-detail visibility through the API (in process, no database):
suggestions carry a reason and include vocabulary from finished articles; unreviewed words
stay hidden unless the student already practised or saved them; editorial fields never leak."""
import copy
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import server  # noqa: E402
from test_practice_flow import FakeRepo, USER, _w  # noqa: E402


class DiscoverRepo(FakeRepo):
    def __init__(self):
        super().__init__()
        self.words["abate"]["relations"]["antonyms"] = [{"ref": None, "headword": "increase"}]
        self.words["increase"] = _w("increase", "increase", "to become larger in amount")
        self.words["harbour"] = _w("harbour", "harbour", "a sheltered area of water for boats")
        self.words["draft"] = {**_w("draft", "draft", "an unreviewed word"), "status": "REVIEW",
                               "reviewed_by": "admin-1", "human_reviewed": False, "source_mongo_id": "m1"}
        self.articles = {"art1": {"id": "art1", "title": "At the Harbour", "level": "B1", "status": "PUBLISHED",
                                  "vocabulary": [{"headword": "harbour", "note": "a place for boats"}]}}

    async def find_published_words(self):
        return [copy.deepcopy(w) for w in self.words.values() if w.get("status") == "PUBLISHED"]

    async def get_topics(self): return []
    async def get_exams(self): return []
    async def get_saved_word_ids(self, uid): return set(self.saved)
    async def find_saved_word(self, uid, wid): return {"word_id": wid} if wid in self.saved else None
    async def find_exams_by_slugs(self, slugs): return []
    async def find_words_by_headwords(self, hws): return []
    async def get_article_by_id(self, aid): return copy.deepcopy(self.articles.get(aid))


@pytest.fixture
def client(monkeypatch):
    repo = DiscoverRepo()
    monkeypatch.setattr(server, "repo", repo)

    async def no_graph(_repo, _w):
        return {"nodes": [], "edges": []}
    monkeypatch.setattr(server, "build_word_graph", no_graph)
    server.app.dependency_overrides[server.get_current_user] = lambda: dict(USER)
    yield TestClient(server.app), repo
    server.app.dependency_overrides.clear()


def test_suggestions_have_reasons_and_use_finished_articles(client):
    c, repo = client
    repo.progress["abate"] = {"word_id": "abate", "status": "LEARNING", "last_reviewed_at": "2026-12-05T10:00:00+00:00"}
    assert c.post("/api/articles/art1/check", json={"answers": [0]}).status_code == 400   # no questions: not logged
    repo.events.append({"event": "article_completed", "props": {"article_id": "art1"},
                        "created_at": server.now_utc()})
    out = c.get("/api/discover/overview").json()
    by = {s["id"]: s for s in out["suggestions"]}
    assert by["increase"]["reason"] == "The opposite of “abate”, which you practised"
    assert by["harbour"]["source"] == "reading" and "At the Harbour" in by["harbour"]["reason"]
    assert "abate" not in by and "draft" not in by                        # known and unpublished words excluded
    assert all(s["reason"] for s in out["suggestions"])
    assert "recommended" in out                                           # existing field unchanged


def test_unreviewed_word_is_hidden_unless_already_learned(client):
    c, repo = client
    assert c.get("/api/words/draft").status_code == 404
    repo.saved.append("draft")
    r = c.get("/api/words/draft")
    assert r.status_code == 200
    w = r.json()["word"]
    assert not {"reviewed_by", "human_reviewed", "source_mongo_id", "_id"} & set(w)


def test_published_word_detail_still_works(client):
    c, _ = client
    r = c.get("/api/words/abate")
    assert r.status_code == 200 and r.json()["word"]["headword"] == "abate"


def test_connections_are_personal_published_only_and_user_scoped(client, monkeypatch):
    c, repo = client
    repo.words["abate"]["relations"]["antonyms"] = [{"ref": None, "headword": "increase"},
                                                    {"ref": None, "headword": "draft"}]
    repo.progress["increase"] = {"word_id": "increase", "status": "LEARNING", "times_seen": 2,
                                 "recent_results": [0, 0]}
    seen_uids = []
    orig = repo.get_all_progress

    async def spy(uid):
        seen_uids.append(uid)
        return await orig(uid)
    monkeypatch.setattr(repo, "get_all_progress", spy)
    out = c.get("/api/words/abate/connections").json()
    ant = next(g for g in out["groups"] if g["type"] == "antonyms")
    assert [i["id"] for i in ant["items"]] == ["increase"]                 # the unpublished "draft" is dropped
    assert ant["items"][0]["state"] == "struggling" and ant["items"][0]["reason"]
    assert out["unresolved"] >= 1 and seen_uids == ["u1"]                  # only the signed-in learner
    assert all("reviewed_by" not in i for g in out["groups"] for i in g["items"])
    assert c.get("/api/words/draft/connections").status_code == 404        # unpublished, never practised
    assert c.get("/api/words/nope/connections").status_code == 404
