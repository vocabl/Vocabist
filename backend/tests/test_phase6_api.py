"""Phase 6 through the API (in process; repositories emulate migrations 022/023):
expressions imported as REVIEW and published only through the word gate, comparisons with
their review workflow, scenario replies (verified checks vs AI opinion, nothing stored),
and the speaking endpoints (unavailable by default, published references only, retries not
charged twice, rate limit, no transcript in events)."""
import copy
import os
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import pytest  # noqa: E402

import server  # noqa: E402
from ai import speech_assessment as spa  # noqa: E402
from ai.gateway import gateway  # noqa: E402
from expression_content import COMPARISONS, EXPRESSIONS  # noqa: E402
from scenario_content import SCENARIOS  # noqa: E402
from test_paths_api import PathRepo, env as paths_env  # noqa: E402,F401

H = {"Authorization": "Bearer admin"}


class Phase6Repo(PathRepo):
    COMPARISONS_SQL = True

    def __init__(self):
        super().__init__()
        self.cmp = {}

    async def upsert_word(self, wid, doc): self.words[wid] = copy.deepcopy(doc)
    async def update_word(self, wid, upd): self.words[wid].update(copy.deepcopy(upd))
    async def load_all_words_minimal(self): return [{"id": w, "headword": d["headword"]} for w, d in self.words.items()]
    async def get_exam_slugs(self): return set()
    async def find_words_with_relation_headword(self, *a, **k): return []
    async def list_words_by_status(self, status, provenance=None, search=None, offset=0, limit=50, cefr=None,
                                   part_of_speech=None):
        rows = [copy.deepcopy(w) for w in self.words.values() if w.get("status") == status
                and (not part_of_speech or w.get("part_of_speech") == part_of_speech)]
        return len(rows), rows[offset:offset + limit]

    async def set_word_status(self, wid, to, actor, reason, details, expected=None):
        w = self.words.get(wid)
        if not w:
            return {"status": "not_found"}
        if expected is not None and w.get("status") != expected:
            return {"status": "conflict", "current": w.get("status")}
        frm, w["status"] = w.get("status"), to
        self.audit.append((wid, frm, to, actor))
        return {"status": "changed", "from": frm, "to": to}

    async def list_comparisons(self, status=None):
        return [copy.deepcopy(c) for c in self.cmp.values() if not status or c["status"] == status]

    async def get_comparison(self, cid): return copy.deepcopy(self.cmp.get(cid))

    async def insert_comparison(self, doc):
        if doc["id"] in self.cmp:
            return False
        self.cmp[doc["id"]] = copy.deepcopy(doc)
        return True

    async def update_comparison(self, cid, upd): self.cmp[cid].update(copy.deepcopy(upd))

    async def set_comparison_status(self, cid, to, actor, reason, details, expected=None):
        c = self.cmp.get(cid)
        if not c:
            return {"status": "not_found"}
        if expected is not None and c["status"] != expected:
            return {"status": "conflict", "current": c["status"]}
        frm, c["status"] = c["status"], to
        if to == "PUBLISHED":
            c["reviewed_by"] = actor
        self.audit.append(("comparison:" + cid, frm, to, actor, reason))
        return {"status": "changed", "from": frm, "to": to}


@pytest.fixture
def env(monkeypatch, paths_env):
    c, _, who, admin = paths_env
    repo = Phase6Repo()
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
    server._speak_hits.clear()
    server._speak_results.clear()
    server._reply_hits.clear()
    yield c, repo, TestClient(app)


def test_expressions_are_imported_for_review_and_published_through_the_word_gate(env):
    c, repo, admin = env
    r = admin.post("/api/admin/vocabulary/import-expressions", headers=H).json()
    assert len(r["created"]) == len(EXPRESSIONS) and not r["rejected"]
    assert admin.post("/api/admin/vocabulary/import-expressions", headers=H).json()["created"] == []   # never twice
    pv = copy.deepcopy(repo.words["put-off"])
    assert pv["status"] == "REVIEW" and pv["entry_type"] == "phrasal_verb" and pv["phrasal"]["separable"] is True
    assert c.get("/api/expressions").json()["expressions"] == []                  # nothing public before review
    q = admin.get("/api/admin/vocabulary/review?part_of_speech=phrasal%20verb", headers=H).json()
    assert q["total"] == sum(1 for e in EXPRESSIONS if e["entry_type"] == "phrasal_verb")
    bad = admin.patch("/api/admin/vocabulary/put-off", headers=H,
                      json={"phrasal": {**pv["phrasal"], "separable": None}})
    assert bad.status_code == 200                                                # edits allowed in review ...
    blocked = admin.post("/api/admin/vocabulary/put-off/publish", headers=H)
    assert blocked.status_code == 400                                           # ... the gate blocks, with reasons
    assert "MALFORMED_PHRASAL" in {b["code"] for b in blocked.json()["detail"]["readiness"]["blocking"]}
    admin.patch("/api/admin/vocabulary/put-off", headers=H, json={"phrasal": pv["phrasal"]})
    assert pv["provenance"] == "AI_GENERATED"                                   # Phase 7.1 correction
    unreviewed = admin.post("/api/admin/vocabulary/put-off/publish", headers=H)
    assert unreviewed.status_code == 400                                        # AI-drafted: a person must review
    assert "AI_NOT_REVIEWED" in {b["code"] for b in unreviewed.json()["detail"]["readiness"]["blocking"]}
    assert admin.post("/api/admin/vocabulary/put-off/publish", headers=H, json={"reviewed": True}).status_code == 200
    lst = c.get("/api/expressions?type=phrasal_verb").json()["expressions"]
    assert [x["headword"] for x in lst] == ["put off"] and lst[0]["grammar"].startswith("Separable")
    s = c.post("/api/practice/start", params={"source": "word", "ref": "put-off"}).json()
    assert s["questions"][0]["mode"] in ("multiple_choice", "expression_context")


def test_comparisons_need_review_and_are_scored_on_the_server(env):
    c, repo, admin = env
    assert len(admin.post("/api/admin/comparisons/import-curated", headers=H).json()["added"]) == len(COMPARISONS)
    assert c.get("/api/comparisons").json()["comparisons"] == []
    assert c.get("/api/comparisons/say-vs-tell").status_code == 404
    repo.cmp["ai-one"] = {**copy.deepcopy(COMPARISONS[0]), "id": "ai-one", "status": "REVIEW", "provenance": "AI_GENERATED"}
    assert admin.post("/api/admin/comparisons/ai-one/publish", headers=H).status_code == 400
    assert admin.post("/api/admin/comparisons/ai-one/publish", headers=H, json={"reviewed": True}).status_code == 200
    assert repo.cmp["say-vs-tell"]["provenance"] == "AI_GENERATED"                 # Phase 7.1 correction
    assert admin.post("/api/admin/comparisons/say-vs-tell/publish", headers=H).status_code == 400
    assert admin.post("/api/admin/comparisons/say-vs-tell/publish", headers=H, json={"reviewed": True}).status_code == 200
    assert ("comparison:say-vs-tell", "REVIEW", "PUBLISHED", "admin-1", None) in repo.audit
    assert admin.patch("/api/admin/comparisons/say-vs-tell", headers=H, json={"questions": []}).status_code == 422
    assert admin.patch("/api/admin/comparisons/say-vs-tell", headers=H, json={"status": "X"}).status_code == 422
    v = c.get("/api/comparisons/say-vs-tell").json()["comparison"]
    assert all("answer" not in q for q in v["questions"])
    right = [q["answer"] for q in repo.cmp["say-vs-tell"]["questions"]]
    out = c.post("/api/comparisons/say-vs-tell/check", json={"answers": right}).json()
    assert out["correct"] == out["total"]
    assert [e for e in repo.events if e["event"] == "comparison_completed"][0]["props"]["comparison_id"] == "say-vs-tell"
    assert admin.post("/api/admin/comparisons/say-vs-tell/archive", headers=H, json={"reason": "duplicate"}).status_code == 200
    assert ("comparison:say-vs-tell", "PUBLISHED", "ARCHIVED", "admin-1", "duplicate") in repo.audit
    assert c.get("/api/comparisons/say-vs-tell").status_code == 404
    assert repo.xp == 0


def _publish_scenario(repo, sid):
    s = copy.deepcopy(next(x for x in SCENARIOS if x["id"] == sid))
    repo.scen[sid] = {**s, "status": "PUBLISHED", "provenance": "CURATED"}


def test_scenario_reply_separates_verified_checks_from_ai_opinion(env, monkeypatch):
    c, repo, _ = env
    _publish_scenario(repo, "rescheduling-a-meeting")
    calls = []

    async def ai(task, messages, **kw):
        calls.append(messages)
        return SimpleNamespace(data={"meaning_fits": True, "grammar_ok": True, "did_well": "Polite request.",
                                     "improvement": "", "natural_version": "Could we put off the meeting until Friday?",
                                     "why": ""})
    monkeypatch.setattr(gateway, "run_json", ai)
    task = len(repo.scen["rescheduling-a-meeting"]["response_tasks"]) - 1
    short = c.post("/api/scenarios/rescheduling-a-meeting/respond", json={"task": task, "text": "Maybe later?"}).json()
    assert short["verified"]["uses_target"] is False and short["ai"] is None and calls == []  # too short: skip AI
    para = c.post("/api/scenarios/rescheduling-a-meeting/respond", json={"task": task, "text": "Can we meet later?"}).json()
    assert para["verified"]["uses_target"] is False and para["ai"]["meaning_fits"] is True and len(calls) == 1
    assert para["feedback"]["improvement"] is None and para["feedback"]["did_well"]["source"] == "ai"
    ok = c.post("/api/scenarios/rescheduling-a-meeting/respond",
                json={"task": task, "text": "Could we put the meeting off until Friday?"}).json()
    assert ok["verified"]["uses_target"] is True and ok["feedback"]["did_well"]["source"] == "ai"
    assert ok["model_answer"] and "Situation:" in calls[0][1]["content"]
    ev = [e for e in repo.events if e["event"] == "scenario_response"]
    assert len(ev) == 3 and all("text" not in e["props"] for e in ev)                 # the reply is not stored
    assert not any(e["event"] == "sentence_written" and not e["props"].get("uses_word") for e in repo.events)
    assert c.post("/api/scenarios/rescheduling-a-meeting/respond", json={"task": 9, "text": "x"}).status_code == 404
    assert repo.xp == 0 and repo.progress == {}


def test_speaking_is_unavailable_until_configured(env, monkeypatch):
    c, repo, _ = env
    monkeypatch.delenv("AZURE_SPEECH_KEY", raising=False)
    st = c.get("/api/speaking/status").json()
    assert st["available"] is False and st["metrics"] == []
    body = {"kind": "word", "word_id": "abate", "audio": "data:audio/wav;base64,AAAAAAAAAAAAAAAA", "request_id": "req_00000001"}
    assert c.post("/api/speaking/assess", json=body).status_code == 503


def test_speaking_uses_published_references_and_never_charges_a_retry_twice(env, monkeypatch):
    import base64
    from test_speech_assessment import wav
    c, repo, _ = env
    monkeypatch.setenv("AZURE_SPEECH_KEY", "test-key-not-real")
    monkeypatch.setenv("AZURE_SPEECH_REGION", "westeurope")
    calls = []

    async def fake_assess(audio, ref, lang, user_id=None):
        calls.append((ref, lang))
        return {"recognized_text": "abate", "scores": {"accuracy": 82}, "words": [{"word": "abate", "accuracy": 82,
                                                                                   "issue": None}]}
    monkeypatch.setattr(spa, "assess", fake_assess)
    audio = "data:audio/wav;base64," + base64.b64encode(wav(1)).decode()
    body = {"kind": "word", "word_id": "abate", "audio": audio, "request_id": "req_00000001"}
    r1 = c.post("/api/speaking/assess", json=body).json()
    r2 = c.post("/api/speaking/assess", json=body).json()
    assert r1["scores"] == {"accuracy": 82} and r2["duplicate"] is True and len(calls) == 1
    assert calls[0] == ("abate", "en-US") and r1["default_used"] is True            # International -> US model, shown
    sent = c.post("/api/speaking/assess", json={**body, "kind": "sentence", "request_id": "req_00000002"}).json()
    assert sent["reference_text"] == (repo.words["abate"].get("easy_example") or repo.words["abate"]["example"])
    assert c.post("/api/speaking/assess", json={**body, "word_id": "draft", "request_id": "req_00000003"}).status_code == 404
    assert c.post("/api/speaking/assess", json={**body, "kind": "reply", "scenario_id": "nope",
                                                "request_id": "req_00000004"}).status_code == 404
    assert c.post("/api/speaking/assess", json={**body, "audio": "data:audio/wav;base64,!!!notbase64!!",
                                                "request_id": "req_00000005"}).status_code == 415
    ev = [e for e in repo.events if e["event"] == "speaking_attempt"]
    assert ev and all("recognized_text" not in e["props"] and "audio" not in e["props"] for e in ev)
    monkeypatch.setitem(server.SPEAKING_LIMIT, "free", len(server._speak_hits.get("u1", [])))
    assert c.post("/api/speaking/assess", json={**body, "request_id": "req_00000009"}).status_code == 429
    assert repo.xp == 0 and repo.progress == {}


def test_review_queue_collection_filter_reaches_every_imported_word(env, monkeypatch):
    """Production holds 1,143 imported REVIEW words; the collection filter runs in the database query,
    not over the newest 1000 rows, so every word of a collection can be reached."""
    c, repo, admin = env
    calls = []
    words = {f"w{i:04d}": {"id": f"w{i:04d}", "headword": f"word {i}", "status": "REVIEW", "provenance": "AI_GENERATED",
                           "content_collection": "real_world_english" if i % 2 else None} for i in range(2400)}

    async def list_words_by_status(status, provenance=None, search=None, offset=0, limit=50, cefr=None,
                                   part_of_speech=None, content_collection=None):
        calls.append({"limit": limit, "content_collection": content_collection})
        rows = [copy.deepcopy(w) for w in words.values() if w["status"] == status
                and (not content_collection or w.get("content_collection") == content_collection)]
        return len(rows), rows[offset:offset + limit]
    monkeypatch.setattr(repo, "list_words_by_status", list_words_by_status)
    q = admin.get("/api/admin/vocabulary/review?collection=real_world_english&limit=200&offset=1100", headers=H).json()
    assert q["total"] == 1200 and len(q["words"]) == 100
    assert all(w["content_collection"] == "real_world_english" for w in q["words"])
    assert calls[-1] == {"limit": 200, "content_collection": "real_world_english"}      # filtered by the database
    q = admin.get("/api/admin/vocabulary/review?limit=10", headers=H).json()
    assert q["total"] == 2400 and calls[-1]["content_collection"] is None
    assert admin.get("/api/admin/vocabulary/review?collection=bogus", headers=H).status_code == 422
