"""Phase 6: reading lookup (word forms, sentence context, caching), Learn from Text extraction,
one completion per article, typed visual-capture payloads, and the rule that reading, lookups,
saving and extraction never create progress or count as practice. In process; no database."""
import copy
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import server  # noqa: E402
from test_practice_flow import USER, _w  # noqa: E402
from test_reading_api import ReadRepo  # noqa: E402

BRIGHT = {**_w("bright", "bright", "giving out a lot of light", pos="adjective", ex="The room was bright and sunny."),
          "meanings": [{"part_of_speech": "adjective", "definition": "giving out a lot of light", "example": "a bright lamp"},
                       {"part_of_speech": "adjective", "definition": "intelligent and quick to learn",
                        "example": "a bright student who learns fast"}],
          "synonyms": ["shining", "brilliant"]}


class Repo(ReadRepo):
    def __init__(self):
        super().__init__()
        self.words["bright"] = copy.deepcopy(BRIGHT)
        self.words["draft-word"] = {**_w("draft-word", "shimmer", "to shine softly"), "status": "REVIEW"}
        self.saved_ids = set()

    async def get_word_by_headword(self, hw):
        return copy.deepcopy(next((w for w in self.words.values() if w["headword"] == hw), None))

    async def get_word_by_canonical_or_headword(self, ck, norm):
        # like the real repositories: only the id
        for w in self.words.values():
            if w.get("canonical_key") == ck or w["headword"] == norm:
                return {"id": w["id"]}
        return None

    async def find_saved_word(self, uid, wid):
        return {"word_id": wid} if wid in self.saved_ids else None

    async def find_words_by_headwords(self, hws):
        return [copy.deepcopy(w) for w in self.words.values() if w["headword"] in set(hws)]

    async def save_word(self, uid, wid):
        self.saved_ids.add(wid)


@pytest.fixture
def client(monkeypatch):
    repo = Repo()
    monkeypatch.setattr(server, "repo", repo)
    server._dict_cache.clear()
    server._ai_cache.clear()
    server.app.dependency_overrides[server.get_current_user] = lambda: dict(USER)
    yield TestClient(server.app), repo
    server.app.dependency_overrides.clear()


def no_practice(repo):
    """Nothing here may count as practice: no progress rows, no answer events."""
    assert repo.progress == {}
    assert not [e for e in repo.events if e["event"] == "answer_submitted"]


# --------------------------------------------------------------------------- lookup
def test_lookup_maps_forms_to_the_entry_and_reports_saved_and_synonyms(client):
    c, repo = client
    repo.saved_ids.add("borrow")
    r = c.get("/api/lookup", params={"word": "Borrowed,"}).json()
    assert r["in_bank"] and r["id"] == "borrow" and r["tapped"] == "borrowed" and r["saved"] is True
    r = c.get("/api/lookup", params={"word": "bright"}).json()
    assert r["synonyms"] == ["shining", "brilliant"] and r["meaning_count"] == 2
    assert "context_sense" not in r
    # a draft is never shown to learners
    r = c.get("/api/lookup", params={"word": "shimmer"}, ).json()
    assert r.get("id") != "draft-word"
    no_practice(repo)


def test_lookup_uses_the_sentence_to_choose_the_meaning(client):
    c, repo = client
    r = c.get("/api/lookup", params={"word": "bright", "context": "He is a bright student and learns fast."}).json()
    assert r["context_sense"]["definition"] == "intelligent and quick to learn"
    assert r["simple_definition"] == "giving out a lot of light"            # the main meaning is still there
    no_practice(repo)


class FakeResponse:
    def __init__(self, status, data=None):
        self.status_code, self._data = status, data

    def json(self):
        return self._data

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(self.status_code)


def fake_http(monkeypatch, responses, calls):
    class Client:
        def __init__(self, *a, **k): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *a): return False

        async def get(self, url):
            calls.append(url)
            return responses(url)
    monkeypatch.setattr(server.httpx, "AsyncClient", Client)


DICT = [{"phonetic": "/ˈkæp.ər/", "meanings": [
    {"partOfSpeech": "noun", "definitions": [{"definition": "a light-hearted adventure", "example": "a fun caper"}]},
    {"partOfSpeech": "noun", "definitions": [{"definition": "a pickled flower bud used in cooking",
                                               "example": "add capers to the sauce for cooking fish"}]}]}]


def test_dictionary_words_use_context_and_are_cached(client, monkeypatch):
    c, repo = client
    calls = []
    fake_http(monkeypatch, lambda url: FakeResponse(200, DICT), calls)
    r = c.get("/api/lookup", params={"word": "capers", "context": "Add the capers to the sauce before cooking."}).json()
    assert r["source"] == "dictionary" and r["in_context"] is True and "pickled" in r["simple_definition"]
    assert r["meaning_count"] == 2
    r2 = c.get("/api/lookup", params={"word": "capers"}).json()
    assert r2["simple_definition"] == "a light-hearted adventure" and r2["in_context"] is False
    assert len(calls) == 1                                                    # the second tap was cached
    no_practice(repo)


def test_ai_fallback_gets_the_sentence_and_is_labelled(client, monkeypatch):
    c, repo = client
    fake_http(monkeypatch, lambda url: FakeResponse(404), [])
    seen = []

    async def fake_ai(word, context=None):
        seen.append((word, context))
        return {"simple_definition": "a made-up meaning", "example": "", "part_of_speech": "noun",
                "phonetic": "", "source": "ai", "in_context": bool(context)}
    monkeypatch.setattr(server, "ai_define", fake_ai)
    r = c.get("/api/lookup", params={"word": "zorbing", "context": "We went zorbing down the hill."}).json()
    assert r["source"] == "ai" and r["found"] and seen[0] == ("zorbing", "We went zorbing down the hill.")
    no_practice(repo)


def test_lookup_failures_are_honest(client, monkeypatch):
    c, repo = client
    fake_http(monkeypatch, lambda url: FakeResponse(404), [])

    async def nothing(word, context=None):
        return None
    monkeypatch.setattr(server, "ai_define", nothing)
    r = c.get("/api/lookup", params={"word": "qwzx"}).json()
    assert r["found"] is False and r["simple_definition"] is None
    assert c.get("/api/lookup", params={"word": "123"}).status_code == 400
    assert c.get("/api/lookup", params={"word": "a" * 81}).status_code == 422


def test_saving_from_a_form_reuses_the_entry(client):
    c, repo = client
    r = c.post("/api/words/import", json={"headword": "borrowed"})
    assert r.json()["id"] == "borrow"                                         # no second entry for a form
    assert c.post("/api/words/borrow/save").json()["saved"] is True
    no_practice(repo)


# --------------------------------------------------------------------------- Learn from Text
def test_extract_returns_context_forms_and_names_without_saving_anything(client):
    c, repo = client
    before = copy.deepcopy(repo.words)
    r = c.post("/api/extract", json={"text": "Yesterday Lena borrowed a book. Then Lena whispered the answer. Gathering friends is fun."})
    body = r.json()
    new = {w["headword"]: w for w in body["new"]}
    assert new["borrow"]["form"] == "borrowed" and new["borrow"]["context"] == "Yesterday Lena borrowed a book."
    assert new["gather"]["form"] == "gathering"
    assert "lena" in body["skipped_names"] and body["truncated"] is False
    assert repo.words == before
    no_practice(repo)


def test_extract_limits(client):
    c, _ = client
    assert c.post("/api/extract", json={"text": "   "}).status_code == 400
    assert c.post("/api/extract", json={"text": "word " * 12000}).status_code == 413


# --------------------------------------------------------------------------- reading completion
def test_trying_the_questions_again_is_not_a_second_read(client):
    c, repo = client
    aid = "morning-routines"
    n = len(repo.articles[aid]["questions"])
    first = c.post(f"/api/articles/{aid}/check", json={"answers": [0] * n}).json()
    again = c.post(f"/api/articles/{aid}/check", json={"answers": [1] * n}).json()
    assert first["first_completion"] is True and again["first_completion"] is False
    assert len([e for e in repo.events if e["event"] == "article_completed"]) == 1
    assert "results" in again and again["total"] == n                       # still scored
    no_practice(repo)


# --------------------------------------------------------------------------- Capture Words
def test_visual_capture_rejects_bad_input_with_422(client, monkeypatch):
    c, _ = client
    monkeypatch.delenv("NVIDIA_API_KEY", raising=False)
    assert c.post("/api/visual-capture/extract", json={"image": "data:image/png;base64,AA", "max_words": "lots"}).status_code == 422
    assert c.post("/api/visual-capture/extract", json={"image": "data:image/png;base64,AA", "max_words": 99}).status_code == 422
    assert c.post("/api/visual-capture/extract", json={"image": "data:image/png;base64,AA"}).status_code == 503
    assert c.post("/api/visual-capture/import", json={"words": []}).status_code == 422
    assert c.post("/api/visual-capture/import", json={"words": ["oops"]}).status_code == 422
    assert c.post("/api/visual-capture/import", json={"words": [{"headword": "x"}] * 51}).status_code == 422


def test_visual_capture_import_passes_only_known_fields(client, monkeypatch):
    c, repo = client
    got = []

    async def fake_ingest(r, words, provenance):
        got.append((words, provenance))
        return {"created": len(words)}
    monkeypatch.setattr(server, "bulk_ingest", fake_ingest)
    r = c.post("/api/visual-capture/import", json={"words": [
        {"headword": "serene", "detected_context": "A serene lake.", "status": "PUBLISHED", "provenance": "CURATED"}]})
    assert r.status_code == 200
    words, prov = got[0]
    assert prov == "AI_GENERATED" and words == [{"headword": "serene", "example": "A serene lake."}]
    no_practice(repo)
