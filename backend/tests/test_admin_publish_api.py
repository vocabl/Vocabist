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
        self.events = []
        self.before_update = None       # hook: simulate a concurrent change

    async def get_word(self, wid):
        return copy.deepcopy(self.words.get(wid))

    async def update_word(self, wid, updates):
        self.words[wid].update(updates)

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
    r = client.post("/api/admin/vocabulary/bulk-approve", json={"word_ids": ["abate", "candid", "nope"]},
                    headers=H("admin")).json()
    assert r["published"] == 1 and r["failed"] == 2
    assert repo.words["candid"]["status"] == "REVIEW"
    assert {e["id"]: e.get("codes") for e in r["errors"]}["candid"] == ["EXAMPLE_LACKS_WORD"]
    rj = client.post("/api/admin/vocabulary/bulk-reject", json={"word_ids": ["candid"], "reason": "weak example"},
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
