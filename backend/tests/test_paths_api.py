"""Learning paths and scenarios through the API (in process; the repository emulates the
migration 022 functions). Covers idempotent creation, one active path, pause / resume /
abandon without touching progress, server-derived completion, ownership, published-only
content, path practice sessions, validated AI copy, and the scenario review workflow."""
import copy
import os
import sys
from datetime import datetime, timezone
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import pytest  # noqa: E402
from fastapi import FastAPI, HTTPException, Request  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import admin_routes  # noqa: E402
import server  # noqa: E402
from ai.gateway import gateway  # noqa: E402
from scenario_content import SCENARIOS  # noqa: E402
from seed_data import ARTICLES  # noqa: E402
from test_practice_flow import FakeRepo, USER, _w  # noqa: E402

OTHER = {"user_id": "u2", "email": "o@example.com", "name": "Other", "tier": "free", "onboarded": True}
ADMIN = {"user_id": "admin-1", "email": "admin@example.test"}


class PathRepo(FakeRepo):
    LEARNING_PATHS_SQL = True
    SCENARIOS_SQL = True

    def __init__(self):
        super().__init__()
        for i, hw in enumerate(["harbour", "neighbour", "market", "ticket", "recipe", "weekend"]):
            self.words[hw] = {**_w(hw, hw, f"meaning of {hw}"), "collocations": [f"a busy {hw}"]}
        self.words["draft"] = {**_w("draft", "draft", "unreviewed"), "status": "REVIEW"}
        self.articles = {a["id"]: copy.deepcopy(a) for a in ARTICLES}
        self.paths = {}
        self.scen = {}
        self.audit = []

    async def find_published_words(self):
        return [copy.deepcopy(w) for w in self.words.values() if w.get("status") == "PUBLISHED"]

    async def get_articles(self, level, topic):
        return [copy.deepcopy(a) for a in self.articles.values()]

    async def get_article_by_id(self, aid): return copy.deepcopy(self.articles.get(aid))
    async def get_topics(self): return []

    # migration 022 semantics -------------------------------------------------
    async def create_learning_path(self, uid, pid, rid, doc):
        same = next((p for p in self.paths.values() if p["user_id"] == uid and rid and p["request_id"] == rid), None)
        if same:
            return {"status": "existing", "path": copy.deepcopy(same)}
        for p in self.paths.values():
            if p["user_id"] == uid and p["status"] == "active":
                p["status"] = "paused"
                p["revision"] += 1
        now = datetime.now(timezone.utc).isoformat()
        row = {"id": pid, "user_id": uid, "request_id": rid, "status": "active", "revision": 1,
               "created_at": now, "updated_at": now, "completed_at": None, **copy.deepcopy(doc)}
        self.paths[pid] = row
        return {"status": "created", "path": copy.deepcopy(row)}

    async def list_learning_paths(self, uid):
        return [copy.deepcopy(p) for p in self.paths.values() if p["user_id"] == uid]

    async def get_learning_path(self, uid, pid):
        p = self.paths.get(pid)
        return copy.deepcopy(p) if p and p["user_id"] == uid else None

    async def set_learning_path_status(self, uid, pid, to, expected=None):
        p = self.paths.get(pid)
        if not p or p["user_id"] != uid:
            return {"status": "not_found"}
        if expected is not None and p["status"] != expected:
            return {"status": "conflict", "current": p["status"]}
        if p["status"] == to:
            return {"status": "unchanged", "current": to}
        if p["status"] in ("completed", "abandoned"):
            return {"status": "conflict", "current": p["status"]}
        if to == "active":
            for o in self.paths.values():
                if o["user_id"] == uid and o["status"] == "active":
                    o["status"] = "paused"
        frm, p["status"] = p["status"], to
        p["revision"] += 1
        return {"status": "changed", "from": frm, "to": to}

    async def update_learning_path_stages(self, uid, pid, stages, rev):
        p = self.paths.get(pid)
        if not p or p["user_id"] != uid or p["revision"] != rev:
            return False
        p["stages"], p["revision"] = copy.deepcopy(stages), rev + 1
        return True

    async def list_scenarios(self, status=None):
        return [copy.deepcopy(s) for s in self.scen.values() if not status or s["status"] == status]

    async def get_scenario(self, sid): return copy.deepcopy(self.scen.get(sid))

    async def insert_scenario(self, doc):
        if doc["id"] in self.scen:
            return False
        self.scen[doc["id"]] = copy.deepcopy(doc)
        return True

    async def set_scenario_status(self, sid, to, actor, reason, details, expected=None):
        s = self.scen.get(sid)
        if not s:
            return {"status": "not_found"}
        if expected is not None and s["status"] != expected:
            return {"status": "conflict", "current": s["status"]}
        frm, s["status"] = s["status"], to
        if to == "PUBLISHED":
            s["reviewed_by"] = actor
        self.audit.append(("scenario:" + sid, frm, to, actor))
        return {"status": "changed", "from": frm, "to": to}

    async def add_content_audit(self, subject, action, actor, reason, details):
        self.audit.append((subject, action, actor))

    async def get_content_audit(self, word_id, limit=50): return []


@pytest.fixture
def env(monkeypatch):
    repo = PathRepo()
    monkeypatch.setattr(server, "repo", repo)
    who = {"u": USER}
    server.app.dependency_overrides[server.get_current_user] = lambda: dict(who["u"])

    async def no_ai(*a, **k):
        raise RuntimeError("AI offline")
    monkeypatch.setattr(gateway, "run_json", no_ai)
    monkeypatch.setenv("ADMIN_EMAILS", "admin@example.test")
    monkeypatch.delenv("ADMIN_USER_IDS", raising=False)

    async def admin_user(request: Request):
        if request.headers.get("Authorization") != "Bearer admin":
            raise HTTPException(status_code=401, detail="no")
        return dict(ADMIN)
    admin_app = FastAPI()
    admin_app.include_router(admin_routes.build_admin_router(repo, admin_user))
    yield TestClient(server.app), repo, who, TestClient(admin_app)
    server.app.dependency_overrides.clear()


def _create(c, goal="everyday", rid="req_000001", **kw):
    r = c.post("/api/paths", json={"goal": goal, "request_id": rid, **kw})
    assert r.status_code == 200, r.text
    return r.json()


def test_create_is_idempotent_personal_and_published_only(env):
    c, repo, who, _ = env
    a = _create(c)
    b = _create(c)                                   # retried request: same path, not a second one
    assert a["created"] is True and b["created"] is False and a["path"]["id"] == b["path"]["id"]
    assert len(repo.paths) == 1
    p = a["path"]
    ids = {w["id"] for w in p["words"]}
    assert "draft" not in ids and ids
    assert p["status"] == "active" and p["generator"] == "rules"           # AI offline: rule-based copy
    assert p["current_stage"] == "s1" and p["next_activity"]["href"].startswith("/session?source=path&ref=")
    assert p["personalization"] and p["progress"]["done"] == 0
    assert c.post("/api/paths", json={"goal": "astrology", "request_id": "req_000002"}).status_code == 422
    assert c.post("/api/paths", json={"goal": "everyday", "request_id": "bad id!"}).status_code == 422


def test_one_active_path_and_status_changes_keep_progress(env):
    c, repo, who, _ = env
    first = _create(c, "everyday", "req_000001")["path"]["id"]
    repo.progress["harbour"] = {"word_id": "harbour", "status": "LEARNING", "times_seen": 1, "times_correct": 1}
    before = copy.deepcopy(repo.progress)
    second = _create(c, "speaking", "req_000002")["path"]["id"]
    lst = c.get("/api/paths").json()
    assert lst["active_id"] == second and {p["status"] for p in lst["paths"]} == {"active", "paused"}
    assert c.post(f"/api/paths/{first}/status", json={"status": "active"}).json()["path"]["status"] == "active"
    assert repo.paths[second]["status"] == "paused"
    assert c.post(f"/api/paths/{first}/status", json={"status": "abandoned"}).status_code == 200
    assert c.post(f"/api/paths/{first}/status", json={"status": "active"}).status_code == 409   # final
    assert c.post(f"/api/paths/{first}/status", json={"status": "completed"}).status_code == 422  # client can't
    assert repo.progress == before and repo.xp == 0          # paths never change word progress or XP


def test_completion_is_derived_on_the_server_and_logged_once(env):
    c, repo, who, _ = env
    p = _create(c, "reading", "req_000003")["path"]
    words = {w for s in repo.paths[p["id"]]["stages"] for w in s.get("word_ids") or []}
    for w in words:
        repo.progress[w] = {"word_id": w, "status": "RECALLING", "times_seen": 4, "times_correct": 3,
                            "skills": {"context": 1, "recall": 1}}
    for s in repo.paths[p["id"]]["stages"]:
        if s["kind"] == "read":
            repo.events.append({"event": "article_completed", "props": {"article_id": s["article_id"]},
                                "created_at": datetime.now(timezone.utc)})
    v1 = c.get(f"/api/paths/{p['id']}").json()["path"]
    v2 = c.get(f"/api/paths/{p['id']}").json()["path"]
    assert v1["complete"] and v1["status"] == "completed" and v2["status"] == "completed"
    assert sum(1 for e in repo.events if e["event"] == "learning_path_completed") == 1
    assert repo.xp == 0


def test_paths_are_private_to_their_owner(env):
    c, repo, who, _ = env
    pid = _create(c)["path"]["id"]
    who["u"] = OTHER
    assert c.get(f"/api/paths/{pid}").status_code == 404
    assert c.post(f"/api/paths/{pid}/status", json={"status": "paused"}).status_code == 404
    assert c.post(f"/api/paths/{pid}/words", json={"word_id": "abate"}).status_code == 404
    assert c.post("/api/practice/start", params={"source": "path", "ref": pid}).status_code == 404
    assert c.get("/api/paths").json()["paths"] == []
    assert c.get("/api/paths/../etc").status_code == 404


def test_adding_words_validates_and_detects_concurrent_edits(env):
    c, repo, who, _ = env
    pid = _create(c)["path"]["id"]
    assert c.post(f"/api/paths/{pid}/words", json={"word_id": "draft"}).status_code == 404     # unpublished
    path_words = {w for s in repo.paths[pid]["stages"] for w in s.get("word_ids") or []}
    outside = next(w for w in repo.words if w not in path_words and repo.words[w].get("status") == "PUBLISHED")
    r = c.post(f"/api/paths/{pid}/words", json={"word_id": outside})
    assert r.status_code == 200 and any(s["kind"] == "custom" for s in r.json()["path"]["stages"])
    assert c.post(f"/api/paths/{pid}/words", json={"word_id": outside}).status_code == 409    # already there

    async def stale(*a, **k):
        return False
    repo.update_learning_path_stages = stale
    other = next(w for w in repo.words if w not in path_words | {outside} and repo.words[w].get("status") == "PUBLISHED")
    assert c.post(f"/api/paths/{pid}/words", json={"word_id": other}).status_code == 409


def test_path_practice_uses_the_stage_words_and_existing_engine(env):
    c, repo, who, _ = env
    p = _create(c)["path"]
    s1 = repo.paths[p["id"]]["stages"][0]["word_ids"]
    r = c.post("/api/practice/start", params={"source": "path", "ref": f"{p['id']}:s1"})
    assert r.status_code == 200, r.text
    qs = r.json()["questions"]
    assert qs and {q["word_id"] for q in qs} <= set(s1)
    assert c.post("/api/practice/start", params={"source": "path", "ref": f"{p['id']}:s99"}).status_code == 404
    assert repo.progress == {}                         # starting never records progress


def test_ai_copy_is_validated_and_cannot_change_words(env, monkeypatch):
    c, repo, who, _ = env

    async def ai(task, messages, **kw):
        keys = [l.split(" ")[1] for l in messages[1]["content"].splitlines() if l.startswith("- s")]
        return SimpleNamespace(data={"title": "Everyday English, step by step", "description": "Short daily steps.",
                                     "why": {k: f"Why {k}." for k in keys}, "word_ids": ["draft"]})
    monkeypatch.setattr(gateway, "run_json", ai)
    p = _create(c, rid="req_000009")["path"]
    assert p["generator"] == "rules+ai" and p["title"] == "Everyday English, step by step"
    assert "draft" not in {w["id"] for w in p["words"]}


def test_scenarios_need_review_before_learners_see_them(env):
    c, repo, who, admin = env
    H = {"Authorization": "Bearer admin"}
    assert admin.post("/api/admin/scenarios/import-curated").status_code == 401
    r = admin.post("/api/admin/scenarios/import-curated", headers=H).json()
    assert len(r["added"]) == len(SCENARIOS) and all(s["status"] == "REVIEW" for s in repo.scen.values())
    assert admin.post("/api/admin/scenarios/import-curated", headers=H).json()["added"] == []   # never overwrites
    assert c.get("/api/scenarios").json()["scenarios"] == []
    sid = SCENARIOS[0]["id"]
    assert c.get(f"/api/scenarios/{sid}").status_code == 404
    assert repo.scen[sid]["provenance"] == "AI_GENERATED"                           # Phase 7.1 correction
    assert admin.post(f"/api/admin/scenarios/{sid}/publish", headers=H).status_code == 400
    pub = admin.post(f"/api/admin/scenarios/{sid}/publish", headers=H, json={"reviewed": True})
    assert pub.status_code == 200 and repo.scen[sid]["reviewed_by"] == "admin-1"
    assert ("scenario:" + sid, "REVIEW", "PUBLISHED", "admin-1") in repo.audit
    repo.scen["ai-made"] = {**copy.deepcopy(SCENARIOS[1]), "id": "ai-made", "status": "REVIEW",
                            "provenance": "AI_GENERATED"}
    assert admin.post("/api/admin/scenarios/ai-made/publish", headers=H).status_code == 400   # needs review tick
    view = c.get(f"/api/scenarios/{sid}").json()["scenario"]
    assert all("answer" not in q and "explanation" not in q for q in view["questions"])
    right = [q["answer"] for q in repo.scen[sid]["questions"]]
    out = c.post(f"/api/scenarios/{sid}/check", json={"answers": right}).json()
    assert out["correct"] == out["total"] and all(x["explanation"] for x in out["results"])
    assert c.post(f"/api/scenarios/{sid}/check", json={"answers": right[:1]}).status_code == 422
    done = [e for e in repo.events if e["event"] == "scenario_completed"]
    assert len(done) == 1 and done[0]["props"]["scenario_id"] == sid and repo.xp == 0
    assert c.get("/api/scenarios").json()["scenarios"][0]["done"] is True


def test_without_migration_022_the_features_report_unavailable(env, monkeypatch):
    c, repo, who, _ = env
    monkeypatch.setattr(PathRepo, "LEARNING_PATHS_SQL", False)
    monkeypatch.setattr(PathRepo, "SCENARIOS_SQL", False)
    assert c.get("/api/paths").json()["available"] is False
    assert c.post("/api/paths", json={"goal": "everyday", "request_id": "req_000001"}).status_code == 503
    assert c.get("/api/scenarios").json() == {"available": False, "scenarios": [], "categories": [], "levels": {},
                                              "total": 0, "offset": 0, "has_more": False}


def test_home_next_combines_path_recommendation_and_reading(env):
    c, repo, who, _ = env
    empty = c.get("/api/home/next").json()
    assert empty["path"] is None and empty["recommendation"] is None          # new learner: nothing invented
    assert empty["reading"] and empty["reading"]["reasons"]
    pid = _create(c)["path"]["id"]
    repo.progress["harbour"] = {"word_id": "harbour", "status": "LEARNING", "times_seen": 3,
                                "recent_results": [1, 0, 0], "times_correct": 1}
    out = c.get("/api/home/next").json()
    assert out["path"]["id"] == pid and out["path"]["next_activity"]["href"]
    assert out["recommendation"]["kind"] != "path" and out["recommendation"]["reason"]
