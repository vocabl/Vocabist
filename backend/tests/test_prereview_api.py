"""NVIDIA pre-review through the admin API (in process, gateway mocked): administrators only
(checked on the server), honest 503 without NVIDIA, results stored apart from the content,
resumable and idempotent runs, provider failures store nothing, suggestions compared and
accepted only through the audited edit, and nothing approves, publishes or touches learner
progress, XP or provenance. Also: unauthorised import and publish requests are refused."""
import copy
import os
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import pytest  # noqa: E402

import server  # noqa: E402
from ai.errors import NoModelAvailable, RateLimited  # noqa: E402
from ai.gateway import gateway  # noqa: E402
from ai.tasks import content_review as cr  # noqa: E402
from test_phase7_api import Phase7Repo  # noqa: E402
from test_paths_api import env as paths_env  # noqa: E402,F401

A = {"Authorization": "Bearer admin"}
S = {"Authorization": "Bearer student"}


class PrereviewRepo(Phase7Repo):
    CONTENT_PREREVIEW_SQL = True

    def __init__(self):
        super().__init__()
        self.prereviews = []

    async def save_prereview(self, doc):
        if any(p["subject"] == doc["subject"] and p["content_hash"] == doc["content_hash"]
               and p["prompt_version"] == doc["prompt_version"] for p in self.prereviews):
            return False
        self.prereviews.append({**copy.deepcopy(doc), "id": len(self.prereviews) + 1,
                                "created_at": f"2026-12-07T00:00:{len(self.prereviews):02d}Z"})
        return True

    async def get_prereviews(self, subject, limit=10):
        return [copy.deepcopy(p) for p in reversed(self.prereviews) if p["subject"] == subject][:limit]

    async def list_prereviews(self, kind=None, outcome=None, limit=200):
        return [copy.deepcopy(p) for p in reversed(self.prereviews)
                if (not kind or p["subject"].startswith(kind + ":")) and (not outcome or p["outcome"] == outcome)][:limit]


def _answer(messages, **over):
    import json
    content = messages[1]["content"]
    codes = json.loads(content.split("Checks to report (use exactly these codes): ", 1)[1].split("\n", 1)[0])
    return {"overall": "pass", "checks": [{"code": c, "status": "pass", "note": "ok"} for c in codes],
            "issues": [], "suggestions": [], "confidence": 0.9, "uncertainties": [], **over}


@pytest.fixture
def env(monkeypatch, paths_env):
    c, _, who, _ = paths_env
    repo = PrereviewRepo()
    monkeypatch.setattr(server, "repo", repo)
    import admin_routes
    from fastapi import FastAPI, HTTPException, Request
    from fastapi.testclient import TestClient

    async def current_user(request: Request):
        h = request.headers.get("Authorization")
        if h == "Bearer admin":
            return {"user_id": "admin-1", "email": "admin@example.test"}
        if h == "Bearer student":
            return {"user_id": "u1", "email": "s@example.com"}
        raise HTTPException(status_code=401, detail="no")
    app = FastAPI()
    app.include_router(admin_routes.build_admin_router(repo, current_user))
    calls = []

    async def fake_run_json(task, messages, **kw):
        calls.append({"task": task, "messages": messages, "kw": kw})
        return SimpleNamespace(data=env_state["answer"](messages), provider="nvidia", model_key="nemotron-super-vl",
                               model_id="nvidia/x", fallback_used=False)
    env_state = {"answer": _answer}
    monkeypatch.setattr(gateway, "run_json", fake_run_json)
    monkeypatch.setenv("NVIDIA_API_KEY", "test-key-not-real")
    admin = TestClient(app)
    admin.post("/api/admin/vocabulary/import-batch", headers=A, json={"batch": "p7-words-b1"})
    yield c, repo, admin, calls, env_state


def _review_ids(repo):
    return [w for w, d in repo.words.items() if d.get("status") == "REVIEW" and d.get("provenance") == "AI_GENERATED"]


def _learner_state(repo):
    return copy.deepcopy((repo.progress, repo.xp, repo.saved, repo.profile,
                          [e for e in repo.events if e["event"] != "content_edit"]))


def test_only_administrators(env):
    c, repo, admin, calls, _ = env
    for method, path, body in (("get", "/api/admin/prereview/status", None), ("post", "/api/admin/prereview/run", {"kind": "word"}),
                               ("get", "/api/admin/prereview", None), ("get", "/api/admin/prereview/word/x", None),
                               ("post", "/api/admin/prereview/word/x/accept", {"fields": ["example"]}),
                               ("post", "/api/admin/vocabulary/import-batch", {"batch": "p7-words-a1-a2"}),
                               ("post", "/api/admin/articles/import-batch", None),
                               ("post", "/api/admin/scenarios/import-batch", None),
                               ("post", "/api/admin/vocabulary/x/publish", {"reviewed": True}),
                               ("post", "/api/admin/articles/x/publish", {"reviewed": True}),
                               ("post", "/api/admin/scenarios/x/publish", {"reviewed": True})):
        kw = {"json": body} if body is not None else {}
        assert getattr(admin, method)(path, **kw).status_code == 401, path
        assert getattr(admin, method)(path, headers=S, **kw).status_code == 403, path
    assert calls == [] and repo.prereviews == []
    # learners have no pre-review routes at all
    assert c.get("/api/admin/prereview").status_code in (401, 403, 404)


def test_without_nvidia_nothing_runs_and_review_still_works(env, monkeypatch):
    _, repo, admin, calls, _ = env
    monkeypatch.delenv("NVIDIA_API_KEY")
    st = admin.get("/api/admin/prereview/status", headers=A).json()
    assert st["nvidia_configured"] is False and st["storage_available"] is True
    r = admin.post("/api/admin/prereview/run", headers=A, json={"kind": "word"})
    assert r.status_code == 503 and "human review still work" in r.json()["detail"]
    assert calls == [] and repo.prereviews == []
    wid = _review_ids(repo)[0]
    assert admin.post(f"/api/admin/vocabulary/{wid}/publish", headers=A, json={"reviewed": True}).status_code == 200


def test_run_stores_results_apart_and_changes_nothing_else(env):
    _, repo, admin, calls, _ = env
    words_before = copy.deepcopy(repo.words)
    learner_before = _learner_state(repo)
    r = admin.post("/api/admin/prereview/run", headers=A, json={"kind": "word", "limit": 3}).json()
    assert len(r["reviewed"]) == 3 and r["failed"] == [] and r["remaining"] > 0
    assert "Nothing was approved" in r["note"]
    assert repo.words == words_before                                            # content untouched
    assert _learner_state(repo) == learner_before                                # no progress, XP, events
    assert all(w["status"] == "REVIEW" and w["provenance"] == "AI_GENERATED" and not w.get("human_reviewed")
               for wid, w in repo.words.items() if wid in _review_ids(repo))
    assert len(repo.prereviews) == 3
    p = repo.prereviews[0]
    assert p["subject"].startswith("word:") and p["model"] == "nemotron-super-vl" and p["created_by"] == "admin-1"
    assert p["result"]["human_review_required"] is True and "test-key-not-real" not in str(p)
    # only content was sent: no learner or admin identity in the prompt
    sent = str([c["messages"] for c in calls])
    assert "s@example.com" not in sent and "admin@example.test" not in sent and "admin-1" not in sent
    assert "user_id" not in sent and "@example" not in sent
    assert all(c["task"] == "content_review" for c in calls)


def test_runs_are_resumable_and_skip_unchanged_content(env):
    _, repo, admin, calls, _ = env
    total = len([w for w, d in repo.words.items() if d.get("status") == "REVIEW"])
    seen = set()
    for _ in range(100):
        r = admin.post("/api/admin/prereview/run", headers=A, json={"kind": "word", "limit": 10}).json()
        seen |= {x["id"] for x in r["reviewed"]}
        if r["remaining"] == 0:
            break
    assert len(seen) == total and len(calls) == total                            # each item once
    again = admin.post("/api/admin/prereview/run", headers=A, json={"kind": "word", "limit": 10}).json()
    assert again["reviewed"] == [] and len(calls) == total                        # no repeat calls
    wid = sorted(seen)[0]
    assert admin.patch(f"/api/admin/vocabulary/{wid}", headers=A,
                       json={"usage_notes": "Common at work."}).status_code == 200
    r = admin.post("/api/admin/prereview/run", headers=A, json={"kind": "word", "ids": [wid]}).json()
    assert [x["id"] for x in r["reviewed"]] == [wid]                             # edited -> reviewed again
    assert admin.post("/api/admin/prereview/run", headers=A, json={"kind": "word", "ids": ["x"] * 11}).status_code == 422
    assert admin.post("/api/admin/prereview/run", headers=A, json={"kind": "bogus"}).status_code == 422


def test_provider_failures_store_nothing_and_stop(env, monkeypatch):
    _, repo, admin, calls, _ = env
    n = {"i": 0}

    async def failing(task, messages, **kw):
        n["i"] += 1
        raise (RateLimited if n["i"] == 1 else NoModelAvailable)("provider down")
    monkeypatch.setattr(gateway, "run_json", failing)
    r = admin.post("/api/admin/prereview/run", headers=A, json={"kind": "word", "limit": 5}).json()
    assert r["reviewed"] == [] and len(r["failed"]) == 2 and r["stopped"] == "provider_failures"
    assert {f["reason"] for f in r["failed"]} == {"rate_limited", "no_model_available"}
    assert repo.prereviews == []
    assert all(w["status"] == "REVIEW" for wid, w in repo.words.items() if wid in _review_ids(repo))


def test_invalid_model_output_is_a_failure_not_a_review(env):
    _, repo, admin, _, state = env
    state["answer"] = lambda messages: {"checks": "nope"}
    r = admin.post("/api/admin/prereview/run", headers=A, json={"kind": "word", "limit": 1}).json()
    assert r["reviewed"] == [] and r["failed"][0]["reason"] == "malformed_output" and repo.prereviews == []


def test_compare_and_accept_a_suggestion_without_approving(env):
    _, repo, admin, _, state = env
    wid = _review_ids(repo)[0]
    old_example = repo.words[wid]["example"]
    hw = repo.words[wid]["headword"]
    new_example = f"In the meeting she used the word {hw} correctly."
    state["answer"] = lambda messages: _answer(messages, overall="needs_correction",
                                               checks=[{"code": "example_naturalness", "status": "fail", "note": "stiff"}],
                                               issues=[{"field": "example", "problem": "sounds unnatural", "severity": "medium"}],
                                               suggestions=[{"field": "example", "suggested": new_example, "reason": "more natural"},
                                                            {"field": "ipa_uk", "suggested": "/made/up/"},
                                                            {"field": "collocations", "suggested": "x y"}])
    admin.post("/api/admin/prereview/run", headers=A, json={"kind": "word", "ids": [wid]})
    d = admin.get(f"/api/admin/prereview/word/{wid}", headers=A).json()
    assert d["review"]["outcome"] == "needs_correction" and d["original"]["example"] == old_example
    sugg = {s["field"]: s for s in d["review"]["suggestions"]}
    assert "ipa_uk" not in sugg and sugg["example"]["original"] == old_example and sugg["example"]["acceptable"]
    assert sugg["collocations"]["acceptable"] is False
    lst = admin.get("/api/admin/prereview?kind=word&outcome=needs_correction", headers=A).json()
    assert lst["counts"] == {"needs_correction": 1} and lst["items"][0]["subject"] == f"word:{wid}"
    assert repo.words[wid]["example"] == old_example                             # nothing applied yet
    assert admin.post(f"/api/admin/prereview/word/{wid}/accept", headers=A,
                      json={"fields": ["example"], "content_hash": "0" * 64}).status_code == 409
    assert admin.post(f"/api/admin/prereview/word/{wid}/accept", headers=A,
                      json={"fields": ["collocations"], "content_hash": d["content_hash"]}).status_code == 422
    ok = admin.post(f"/api/admin/prereview/word/{wid}/accept", headers=A,
                    json={"fields": ["example"], "content_hash": d["content_hash"]})
    assert ok.status_code == 200, ok.text
    w = repo.words[wid]
    assert w["example"] == new_example and w["status"] == "REVIEW" and w["provenance"] == "AI_GENERATED"
    assert not w.get("human_reviewed")
    assert (wid, "prereview_accept", "admin-1") in repo.audit
    assert any(e["event"] == "content_edit" for e in repo.events)                # the normal audited edit
    stale = admin.get(f"/api/admin/prereview/word/{wid}", headers=A).json()
    assert stale["review"] is None and stale["older_reviews"]                    # content changed -> re-review
    assert admin.post(f"/api/admin/vocabulary/{wid}/publish", headers=A).status_code == 400   # still needs a person
    assert admin.post(f"/api/admin/vocabulary/{wid}/publish", headers=A, json={"reviewed": True}).status_code == 200
    assert admin.post(f"/api/admin/prereview/word/{wid}/accept", headers=A,
                      json={"fields": ["example"], "content_hash": d["content_hash"]}).status_code == 409


def test_articles_and_scenarios_can_be_pre_reviewed(env):
    _, repo, admin, calls, _ = env
    admin.post("/api/admin/articles/import-batch", headers=A)
    admin.post("/api/admin/scenarios/import-batch", headers=A)
    for kind in ("article", "scenario"):
        r = admin.post("/api/admin/prereview/run", headers=A, json={"kind": kind, "limit": 2}).json()
        assert len(r["reviewed"]) == 2, (kind, r)
    assert {p["subject"].split(":")[0] for p in repo.prereviews} == {"article", "scenario"}
    assert all(a["status"] == "REVIEW" for a in repo.articles.values() if a.get("provenance") == "AI_GENERATED")
    assert all(s["status"] == "REVIEW" for s in repo.scen.values())


def test_storage_missing_gives_503(env, monkeypatch):
    _, repo, admin, _, _ = env
    monkeypatch.setattr(PrereviewRepo, "CONTENT_PREREVIEW_SQL", False)
    assert admin.post("/api/admin/prereview/run", headers=A, json={"kind": "word"}).status_code == 503
    assert admin.get("/api/admin/prereview", headers=A).status_code == 503


def test_phase6_provenance_correction_tool(env):
    import asyncio
    from tools import correct_phase6_provenance as fix
    _, repo, admin, _, _ = env
    admin.post("/api/admin/vocabulary/import-expressions", headers=A)
    # rows created before 7.1 were labelled CURATED: simulate them, one already published
    from expression_content import EXPRESSIONS
    from vocab_schema import canonical_id
    ids = [canonical_id(e["headword"]) for e in EXPRESSIONS]
    for i in ids:
        repo.words[i]["provenance"] = "CURATED"
    repo.words[ids[0]]["status"] = "PUBLISHED"
    progress_before = copy.deepcopy(repo.progress)
    dry = asyncio.run(fix.plan_and_apply(repo, apply=False))
    assert len(dry["would_change"]) == len(ids) and dry["changed"] == []
    assert all(repo.words[i]["provenance"] == "CURATED" for i in ids)              # dry run writes nothing
    done = asyncio.run(fix.plan_and_apply(repo, apply=True))
    assert len(done["changed"]) == len(ids)
    assert all(repo.words[i]["provenance"] == "AI_GENERATED" for i in ids)
    assert repo.words[ids[0]]["status"] == "PUBLISHED" and repo.words[ids[1]]["status"] == "REVIEW"   # status kept
    assert (ids[0], "provenance_correct", fix.ACTOR) in repo.audit
    assert repo.progress == progress_before
    again = asyncio.run(fix.plan_and_apply(repo, apply=True))
    assert again["changed"] == [] and len(again["already"]) == len(ids)
