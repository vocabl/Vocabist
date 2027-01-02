"""Admin publish workflow through the real admin router: quality gate, explicit review of
AI content, audit trail, stale-status protection, bulk publish, and who may do it.
In-memory repository (DatabaseRepository's default set_word_status); no network."""
import copy
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest  # noqa: E402
from fastapi import FastAPI, HTTPException, Request  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import admin_routes  # noqa: E402
from db.base import DatabaseRepository  # noqa: E402

ADMIN = {"user_id": "admin-1", "email": "admin@example.test"}
STUDENT = {"user_id": "student-1", "email": "student@example.test"}
TOKENS = {"admin": ADMIN, "student": STUDENT}

READY = {"id": "abate", "headword": "abate", "simple_definition": "to become less strong",
         "example": "The storm abated by noon.", "easy_example": "The rain started to abate.",
         "phonetic_us": "/əˈbeɪt/", "phonetic_uk": "/əˈbeɪt/", "collocations": ["the storm abated"],
         "cefr": "C1", "topic": "academic", "status": "REVIEW", "provenance": "CURATED"}


async def fake_user(request: Request) -> dict:
    tok = request.headers.get("Authorization", "")[7:]
    if tok not in TOKENS:
        raise HTTPException(status_code=401, detail="Not authenticated")
    return dict(TOKENS[tok])


class Repo(DatabaseRepository):
    def __init__(self):
        self.words = {}
        self.articles = {}
        self.events = []
        self.before_update = None       # hook: simulate a concurrent change

    async def get_word(self, wid):
        return copy.deepcopy(self.words.get(wid))

    async def update_word(self, wid, updates):
        self.words[wid].update(updates)

    async def list_words_by_status(self, status, provenance=None, search=None, offset=0, limit=50,
                                   cefr=None, part_of_speech=None):
        rows = [copy.deepcopy(w) for w in self.words.values() if w.get("status") == status
                and (not cefr or w.get("cefr") == cefr) and (not part_of_speech or w.get("part_of_speech") == part_of_speech)
                and (not provenance or w.get("provenance") == provenance)]
        return len(rows), rows[offset:offset + limit]

    async def get_articles(self, level, topic):
        return [{k: v for k, v in a.items() if k != "body"} for a in copy.deepcopy(list(self.articles.values()))]

    async def get_article_by_id(self, aid):
        return copy.deepcopy(self.articles.get(aid))

    async def update_article(self, aid, upd):
        self.articles[aid].update(upd)

    async def load_all_words_full(self):
        return [copy.deepcopy(w) for w in self.words.values()]

    async def load_all_words_minimal(self):
        return [{"id": w["id"], "headword": w["headword"]} for w in self.words.values()]

    async def get_exam_slugs(self):
        return {"ielts"}

    async def log_event(self, uid, event, props):
        self.events.append((uid, event, props))

    async def set_word_status(self, *a, **k):
        if self.before_update:
            self.before_update()
        return await super().set_word_status(*a, **k)


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setenv("ADMIN_EMAILS", "admin@example.test")
    monkeypatch.delenv("ADMIN_USER_IDS", raising=False)
    repo = Repo()
    app = FastAPI()
    app.include_router(admin_routes.build_admin_router(repo, fake_user))
    return TestClient(app), repo


def H(t):
    return {"Authorization": f"Bearer {t}"}


def audit(repo):
    return [p for _, e, p in repo.events if e == "content_status_changed"]


def test_ready_word_publishes_with_an_audit_entry(env):
    client, repo = env
    repo.words["abate"] = dict(READY)
    r = client.post("/api/admin/vocabulary/abate/publish", json={"reason": "checked"}, headers=H("admin"))
    assert r.status_code == 200 and r.json()["status"] == "PUBLISHED" and r.json()["changed"] is True
    assert repo.words["abate"]["status"] == "PUBLISHED"
    (a,) = audit(repo)
    assert a["from_status"] == "REVIEW" and a["to_status"] == "PUBLISHED" and a["reason"] == "checked"
    assert repo.events[0][0] == "admin-1"                                     # the acting administrator
    assert client.get("/api/admin/vocabulary/abate/audit", headers=H("admin")).json()["available"] is False


def test_word_that_fails_the_quality_gate_stays_in_review(env):
    client, repo = env
    repo.words["abate"] = {**READY, "example": "The weather improved by noon."}
    r = client.post("/api/admin/vocabulary/abate/publish", headers=H("admin"))
    assert r.status_code == 400
    assert {x["code"] for x in r.json()["detail"]["readiness"]["blocking"]} == {"EXAMPLE_LACKS_WORD"}
    assert repo.words["abate"]["status"] == "REVIEW" and audit(repo) == []
    rd = client.get("/api/admin/vocabulary/abate/readiness", headers=H("admin")).json()
    assert rd["ok"] is False


def test_ai_generated_word_needs_an_explicit_review(env):
    client, repo = env
    repo.words["abate"] = {**READY, "provenance": "AI_GENERATED"}
    assert client.post("/api/admin/vocabulary/abate/approve", headers=H("admin")).status_code == 400
    assert repo.words["abate"]["status"] == "REVIEW"
    r = client.post("/api/admin/vocabulary/abate/approve", json={"reviewed": True}, headers=H("admin"))
    assert r.status_code == 200 and audit(repo)[0]["details"]["reviewed"] is True


def test_a_status_change_in_between_is_refused(env):
    client, repo = env
    repo.words["abate"] = dict(READY)
    repo.before_update = lambda: repo.words["abate"].update(status="ARCHIVED")   # another editor archived it
    r = client.post("/api/admin/vocabulary/abate/publish", headers=H("admin"))
    assert r.status_code == 409 and repo.words["abate"]["status"] == "ARCHIVED" and audit(repo) == []


def test_bulk_publish_applies_the_same_gate(env):
    client, repo = env
    repo.words["abate"] = dict(READY)
    repo.words["candid"] = {**READY, "id": "candid", "headword": "candid", "example": "No use here.",
                            "collocations": []}
    r = client.post("/api/admin/vocabulary/bulk-approve", json={"word_ids": ["abate", "candid", "nope"], "confirm": 3},
                    headers=H("admin")).json()
    assert r["published"] == 1 and r["failed"] == 2
    assert repo.words["candid"]["status"] == "REVIEW"
    assert {e["id"]: e.get("codes") for e in r["errors"]}["candid"] == ["EXAMPLE_LACKS_WORD"]
    rj = client.post("/api/admin/vocabulary/bulk-reject", json={"word_ids": ["candid"], "confirm": 1, "reason": "weak example"},
                     headers=H("admin")).json()
    assert rj["rejected"] == 1 and audit(repo)[-1]["reason"] == "weak example"


def test_only_administrators_can_publish(env):
    client, repo = env
    repo.words["abate"] = dict(READY)
    assert client.post("/api/admin/vocabulary/abate/publish", headers=H("student")).status_code == 403
    assert client.post("/api/admin/vocabulary/abate/publish").status_code == 401
    assert repo.words["abate"]["status"] == "REVIEW"


def test_maintenance_promotion_uses_the_same_gate_and_is_a_dry_run_by_default(env):
    import asyncio
    import maintenance
    _, repo = env
    repo.words["abate"] = dict(READY)
    repo.words["candid"] = {**READY, "id": "candid", "headword": "candid", "example": "No use here."}
    repo.words["novice"] = {**READY, "id": "novice", "headword": "novice", "example": "A novice asked.",
                            "collocations": ["a complete novice"], "provenance": "AI_GENERATED"}
    dry = asyncio.run(maintenance.promote_reviewed(repo))
    assert dry["ready"] == 1 and dry["promoted"] == 0 and dry["skipped"] == 2
    assert all(w["status"] == "REVIEW" for w in repo.words.values()) and audit(repo) == []
    out = asyncio.run(maintenance.promote_reviewed(repo, apply=True))
    assert out["promoted"] == 1 and repo.words["abate"]["status"] == "PUBLISHED"
    assert repo.words["candid"]["status"] == "REVIEW"                       # example does not use the word
    assert repo.words["novice"]["status"] == "REVIEW"                       # AI content needs a person
    (a,) = audit(repo)
    assert a["word_id"] == "abate" and repo.events[0][0] == "maintenance:promote_reviewed"


# ---------------------------------------------------------------------------- review workflow

def test_review_queue_filters_and_shows_quality_codes(env):
    client, repo = env
    repo.words["abate"] = dict(READY, part_of_speech="verb")
    repo.words["candid"] = {**READY, "id": "candid", "headword": "candid", "cefr": "B2", "part_of_speech": "adjective",
                            "example": "No use here.", "provenance": "AI_GENERATED"}
    r = client.get("/api/admin/vocabulary/review", params={"cefr": "b2"}, headers=H("admin")).json()
    assert [w["id"] for w in r["words"]] == ["candid"]
    q = r["words"][0]["quality"]
    assert {"EXAMPLE_LACKS_WORD", "AI_NOT_REVIEWED"} <= set(q["blocking"])
    assert [w["id"] for w in client.get("/api/admin/vocabulary/review", params={"part_of_speech": "verb"},
                                        headers=H("admin")).json()["words"]] == ["abate"]
    assert client.get("/api/admin/vocabulary/review", params={"cefr": "Z9"}, headers=H("admin")).status_code == 422
    assert client.get("/api/admin/vocabulary/review", headers=H("student")).status_code == 403


def test_edit_then_publish_ai_word_with_review_and_audit(env):
    client, repo = env
    repo.words["candid"] = {**READY, "id": "candid", "headword": "candid", "example": "No use here.",
                            "collocations": [], "provenance": "AI_GENERATED", "antonyms": ["dishonest"]}
    assert client.post("/api/admin/vocabulary/candid/publish", json={"reviewed": True}, headers=H("admin")).status_code == 400
    bad = client.patch("/api/admin/vocabulary/candid", json={"status": "PUBLISHED"}, headers=H("admin"))
    assert bad.status_code == 422 and repo.words["candid"]["status"] == "REVIEW"          # status is not editable
    assert client.patch("/api/admin/vocabulary/candid", json={"register": "slangy"}, headers=H("admin")).status_code == 422
    r = client.patch("/api/admin/vocabulary/candid", headers=H("admin"), json={
        "example": "She gave a candid answer about her mistakes.", "collocations": ["a candid answer"],
        "synonyms": ["frank", "honest"], "register": "neutral", "grammar_patterns": ["be candid about something"]})
    assert r.status_code == 200, r.text
    assert set(r.json()["changed"]) == {"example", "collocations", "synonyms", "register", "grammar_patterns"}
    assert [x["headword"] for x in repo.words["candid"]["relations"]["synonyms"]] == ["frank", "honest"]
    edits = [p for _, e, p in repo.events if e == "content_edit"]
    assert edits and edits[0]["subject"] == "candid" and "example" in edits[0]["details"]["fields"]
    assert repo.events[-1][0] == "admin-1"
    assert client.post("/api/admin/vocabulary/candid/publish", headers=H("admin")).status_code == 400   # not confirmed
    ok = client.post("/api/admin/vocabulary/candid/publish", json={"reviewed": True}, headers=H("admin"))
    assert ok.status_code == 200 and repo.words["candid"]["status"] == "PUBLISHED"
    assert repo.words["candid"]["reviewed_by"] == "admin-1" and repo.words["candid"]["reviewed_at"]
    # a published word cannot be edited into a state that fails the gate
    worse = client.patch("/api/admin/vocabulary/candid", json={"example": "Nothing relevant."}, headers=H("admin"))
    assert worse.status_code == 422 and "candid answer" in repo.words["candid"]["example"]


ARTICLE = {"id": "a1", "title": "A Short Walk", "level": "A1", "topic": "everyday", "minutes": 1,
           "excerpt": "Tom walks to the park.", "status": "REVIEW", "provenance": "AI_GENERATED",
           "body": " ".join(["Tom walks to the park every morning with his dog."] * 8),
           "questions": [{"question": "Where does Tom walk?", "options": ["To the park", "To school"], "answer": 0,
                          "explanation": "He walks to the park."},
                         {"question": "Who walks with Tom?", "options": ["His dog", "His sister"], "answer": 0,
                          "explanation": "With his dog."}],
           "key_expressions": ["every morning"], "vocabulary": [{"headword": "park", "note": "a public garden"}]}


def test_article_review_workflow(env):
    client, repo = env
    repo.articles["a1"] = copy.deepcopy(ARTICLE)
    got = client.get("/api/admin/articles/a1", headers=H("admin")).json()
    assert got["readiness"]["blocking"][0]["code"] == "AI_NOT_REVIEWED"
    bad = client.patch("/api/admin/articles/a1", json={"key_expressions": ["not in the text"]}, headers=H("admin"))
    assert bad.status_code == 200 and not bad.json()["readiness"]["ready"]                # REVIEW articles may be work in progress
    client.patch("/api/admin/articles/a1", json={"key_expressions": ["every morning"]}, headers=H("admin"))
    assert client.post("/api/admin/articles/a1/publish", headers=H("admin")).status_code == 400
    ok = client.post("/api/admin/articles/a1/publish", json={"reviewed": True}, headers=H("admin"))
    assert ok.status_code == 200 and repo.articles["a1"]["status"] == "PUBLISHED"
    assert repo.articles["a1"]["reviewed_by"] == "admin-1"
    assert client.patch("/api/admin/articles/a1", json={"questions": [{"question": "x"}]},
                        headers=H("admin")).status_code == 422                            # published stays valid
    assert client.get("/api/admin/articles", params={"status": "published"}, headers=H("admin")).json()["total"] == 1
    assert client.post("/api/admin/articles/a1/publish", headers=H("student")).status_code == 403
