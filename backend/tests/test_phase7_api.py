"""Phase 7 through the API (in process): content batches are imported as REVIEW with
provenance AI_GENERATED and never published by the import; publishing still needs a person's
review and every gate check; review filters by content type and quality issue; provider
readiness and learner capabilities report setting names and booleans only, never values."""
import copy
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import pytest  # noqa: E402

import server  # noqa: E402
from content_batches import WORD_BATCHES  # noqa: E402
from content_batches.articles_p7 import ARTICLES_P7  # noqa: E402
from content_batches.scenarios_p7 import SCENARIOS_P7  # noqa: E402
from test_phase6_api import H, Phase6Repo  # noqa: E402
from test_paths_api import env as paths_env  # noqa: E402,F401

PROVIDER_ENV = ("NVIDIA_API_KEY", "AZURE_SPEECH_KEY", "AZURE_SPEECH_REGION", "REVENUECAT_SECRET_API_KEY",
                "REVENUECAT_WEBHOOK_AUTH", "EMAIL_PROVIDER", "RESEND_API_KEY", "EMAIL_FROM",
                "GOOGLE_OAUTH_CLIENT_IDS")


class Phase7Repo(Phase6Repo):
    async def get_topics(self):
        from seed_data import TOPICS
        return copy.deepcopy(TOPICS)

    async def seed_articles(self, docs):
        for d in docs:
            self.articles[d["id"]] = copy.deepcopy(d)

    async def set_article_status(self, aid, to, actor, reason, details, expected=None):
        a = self.articles.get(aid)
        if not a:
            return {"status": "not_found"}
        cur = a.get("status") or "PUBLISHED"
        if expected is not None and cur != expected:
            return {"status": "conflict", "current": cur}
        a["status"] = to
        self.audit.append(("article:" + aid, cur, to, actor))
        return {"status": "changed", "from": cur, "to": to}


@pytest.fixture
def env(monkeypatch, paths_env):
    c, _, who, _ = paths_env
    repo = Phase7Repo()
    monkeypatch.setattr(server, "repo", repo)
    import admin_routes
    from fastapi import FastAPI, HTTPException, Request
    from fastapi.testclient import TestClient

    async def admin_user(request: Request):
        if request.headers.get("Authorization") != "Bearer admin":
            raise HTTPException(status_code=401, detail="no")
        return {"user_id": "admin-1", "email": "admin@example.test"}
    app = FastAPI()
    app.include_router(admin_routes.build_admin_router(repo, admin_user))
    for k in PROVIDER_ENV:
        monkeypatch.delenv(k, raising=False)
    yield c, repo, TestClient(app)


def _ai_words(repo):
    return {w: d for w, d in repo.words.items() if d.get("provenance") == "AI_GENERATED"}


def test_word_batches_import_as_review_and_never_publish(env):
    c, repo, admin = env
    from vocab_schema import normalize_headword
    before = {w for w, d in repo.words.items() if d.get("status") == "PUBLISHED"}
    present = {normalize_headword(d["headword"]) for d in repo.words.values()}
    snapshot = copy.deepcopy(repo.words)
    expected = 0
    for name, batch in WORD_BATCHES.items():
        r = admin.post("/api/admin/vocabulary/import-batch", headers=H, json={"batch": name})
        assert r.status_code == 200, r.text
        body = r.json()
        new = [e["headword"] for e in batch if normalize_headword(e["headword"]) not in present]
        assert sorted(body["created"]) == sorted(new) and not body["rejected"], (name, body["rejected"])
        expected += len(new)
        again = admin.post("/api/admin/vocabulary/import-batch", headers=H, json={"batch": name}).json()
        assert again["created"] == [] and len(again["exists"]) == len(batch)          # never overwritten
    for wid, doc in snapshot.items():
        assert repo.words[wid] == doc                                               # existing words untouched
    ai = _ai_words(repo)
    assert len(ai) == expected and expected >= sum(len(b) for b in WORD_BATCHES.values()) - len(present)
    assert all(d["status"] == "REVIEW" for d in ai.values())
    assert {w for w, d in repo.words.items() if d.get("status") == "PUBLISHED"} == before   # nothing published
    assert c.get("/api/expressions").json()["expressions"] == []
    assert admin.post("/api/admin/vocabulary/import-batch", headers=H, json={"batch": "nope"}).status_code == 422


def test_an_imported_word_publishes_only_after_review(env):
    _, repo, admin = env
    admin.post("/api/admin/vocabulary/import-batch", headers=H, json={"batch": "p7-words-a1-a2"})
    wid = next(iter(_ai_words(repo)))
    blocked = admin.post(f"/api/admin/vocabulary/{wid}/publish", headers=H)
    assert blocked.status_code == 400
    assert "AI_NOT_REVIEWED" in {b["code"] for b in blocked.json()["detail"]["readiness"]["blocking"]}
    ok = admin.post(f"/api/admin/vocabulary/{wid}/publish", headers=H, json={"reviewed": True})
    assert ok.status_code == 200, ok.text
    assert repo.words[wid]["status"] == "PUBLISHED"


def test_review_queue_filters_by_content_type_and_quality(env):
    _, repo, admin = env
    admin.post("/api/admin/vocabulary/import-batch", headers=H, json={"batch": "p7-expressions"})
    admin.post("/api/admin/vocabulary/import-batch", headers=H, json={"batch": "p7-words-b1"})
    pv = admin.get("/api/admin/vocabulary/review?entry_type=phrasal_verb", headers=H).json()
    n_pv = sum(1 for e in WORD_BATCHES["p7-expressions"] if e["entry_type"] == "phrasal_verb")
    assert pv["total"] == n_pv and all(w["entry_type"] == "phrasal_verb" for w in pv["words"])
    assert pv["scan_complete"] is True
    q = admin.get("/api/admin/vocabulary/review?quality=AI_NOT_REVIEWED&limit=5", headers=H).json()
    assert q["total"] >= len(WORD_BATCHES["p7-words-b1"]) and len(q["words"]) == 5
    assert all("AI_NOT_REVIEWED" in w["quality"]["blocking"] for w in q["words"])
    assert admin.get("/api/admin/vocabulary/review?entry_type=bogus", headers=H).status_code == 422
    assert admin.get("/api/admin/vocabulary/review?quality=bad-code", headers=H).status_code == 422


def test_article_batch_is_hidden_until_reviewed_and_published(env):
    c, repo, admin = env
    r = admin.post("/api/admin/articles/import-batch", headers=H).json()
    assert sorted(r["added"]) == sorted(a["id"] for a in ARTICLES_P7) and r["skipped"] == []
    assert admin.post("/api/admin/articles/import-batch", headers=H).json()["added"] == []
    aid = ARTICLES_P7[0]["id"]
    assert repo.articles[aid]["status"] == "REVIEW" and repo.articles[aid]["provenance"] == "AI_GENERATED"
    assert c.get(f"/api/articles/{aid}").status_code == 404
    assert aid not in {a["id"] for a in c.get("/api/articles").json()["articles"]}
    assert admin.post(f"/api/admin/articles/{aid}/publish", headers=H).status_code == 400
    assert admin.post(f"/api/admin/articles/{aid}/publish", headers=H, json={"reviewed": True}).status_code == 200
    assert c.get(f"/api/articles/{aid}").status_code == 200


def test_scenario_batch_is_hidden_until_reviewed_and_published(env):
    c, repo, admin = env
    r = admin.post("/api/admin/scenarios/import-batch", headers=H).json()
    assert sorted(r["added"]) == sorted(s["id"] for s in SCENARIOS_P7) and r["skipped"] == []
    assert admin.post("/api/admin/scenarios/import-batch", headers=H).json()["added"] == []
    sid = SCENARIOS_P7[0]["id"]
    assert repo.scen[sid]["status"] == "REVIEW" and repo.scen[sid]["provenance"] == "AI_GENERATED"
    assert c.get(f"/api/scenarios/{sid}").status_code == 404
    assert admin.post(f"/api/admin/scenarios/{sid}/publish", headers=H).status_code == 400
    assert admin.post(f"/api/admin/scenarios/{sid}/publish", headers=H, json={"reviewed": True}).status_code == 200
    assert c.get(f"/api/scenarios/{sid}").status_code == 200


def test_content_batch_listing(env):
    _, _, admin = env
    d = admin.get("/api/admin/content-batches", headers=H).json()
    assert d["provenance"] == "AI_GENERATED" and d["import_status"] == "REVIEW"
    by = {b["name"]: b for b in d["batches"]}
    assert by["p7-words-b1"]["count"] == len(WORD_BATCHES["p7-words-b1"])
    assert by["p7-articles"]["kind"] == "articles" and by["p7-scenarios"]["count"] == len(SCENARIOS_P7)
    assert admin.get("/api/admin/content-batches").status_code == 401


def test_readiness_names_missing_settings_and_never_returns_values(env, monkeypatch):
    c, _, admin = env
    d = admin.get("/api/admin/providers/readiness", headers=H).json()
    by = {p["id"]: p for p in d["providers"]}
    assert by["azure_speech"]["configured"] is False
    assert by["azure_speech"]["missing"] == ["AZURE_SPEECH_KEY", "AZURE_SPEECH_REGION"]
    assert by["nvidia"]["missing"] == ["NVIDIA_API_KEY"] and by["nvidia"]["without_it"]
    caps = c.get("/api/capabilities").json()["capabilities"]
    assert caps["speaking_assessment"] is False and caps["ai_coach"] is False and caps["translation"] is False
    assert all(isinstance(v, bool) for v in caps.values())

    secret = "sk-phase7-do-not-leak-0123456789"
    for k in PROVIDER_ENV:
        monkeypatch.setenv(k, secret)
    monkeypatch.setenv("EMAIL_PROVIDER", "resend")
    raw = admin.get("/api/admin/providers/readiness", headers=H).text
    assert secret not in raw and "sk-" not in raw
    by = {p["id"]: p for p in json.loads(raw)["providers"]}
    assert by["azure_speech"]["missing"] == [] and by["nvidia"]["configured"] is True
    caps_raw = c.get("/api/capabilities").text
    assert secret not in caps_raw
    caps = json.loads(caps_raw)["capabilities"]
    assert caps["speaking_assessment"] is True and caps["ai_coach"] is True
    assert admin.get("/api/admin/providers/readiness").status_code == 401


def test_speaking_status_and_capabilities_agree(env, monkeypatch):
    c, _, _ = env
    assert c.get("/api/speaking/status").json()["available"] is False
    assert c.get("/api/capabilities").json()["capabilities"]["speaking_assessment"] is False
    monkeypatch.setenv("AZURE_SPEECH_KEY", "x" * 20)
    monkeypatch.setenv("AZURE_SPEECH_REGION", "westeurope")
    assert c.get("/api/speaking/status").json()["available"] is True
    assert c.get("/api/capabilities").json()["capabilities"]["speaking_assessment"] is True
