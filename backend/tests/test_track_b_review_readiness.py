"""Track B review readiness: the review lifecycle a person relies on before publishing 2,569 AI drafts.

Words (Review Queue, /api/admin/vocabulary/...) and listening / drills (/api/admin/content/...), in process,
with fake repositories (no database, no network):
  * a rejection needs a reason and is a compare-and-swap against the status the reviewer saw;
  * a rejected (archived) item can never be published directly, alone or in bulk: it must be reopened
    (ARCHIVED -> REVIEW, reason required, audited) and then reviewed and published like any draft;
  * only a record awaiting review can be published (listening, drills);
  * bulk reject needs a reason and leaves published and archived words alone;
  * the queue filters by collection in the database, pages, and finds a word by its exact id;
  * the word preview in the content screen shows the stored word, flags a same-id earlier word, and runs the
    publish route's structural checks;
  * every action is admin-only and audited.
"""
import copy
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import pytest  # noqa: E402

pytest.importorskip("fastapi")

import test_admin_publish_api as W  # noqa: E402
import test_content_v2_api as V  # noqa: E402
from test_content_v2_api import env as v2_env, rows  # noqa: E402,F401
from test_paths_api import env as paths_env  # noqa: E402,F401

A = W.H("admin")


class QueueRepo(W.Repo):
    """The publish-test repository plus the database-side filters of list_words_by_status."""

    async def list_words_by_status(self, status, provenance=None, search=None, offset=0, limit=50, cefr=None,
                                   part_of_speech=None, content_collection=None):
        rows_ = [copy.deepcopy(w) for w in sorted(self.words.values(), key=lambda w: w["id"])
                 if w.get("status") == status and (not search or search.lower() in w["headword"].lower())
                 and (not content_collection or w.get("content_collection") == content_collection)]
        return len(rows_), rows_[offset:offset + limit]


@pytest.fixture
def words(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    import admin_routes
    monkeypatch.setenv("ADMIN_EMAILS", "admin@example.test")
    monkeypatch.delenv("ADMIN_USER_IDS", raising=False)
    repo = QueueRepo()
    app = FastAPI()
    app.include_router(admin_routes.build_admin_router(repo, W.fake_user))
    return TestClient(app), repo


def word(wid="abate", **kw):
    return {**W.READY, "id": wid, "headword": wid, **kw}


# ------------------------------------------------------------------ words
def test_rejecting_a_word_needs_a_reason_and_is_audited(words):
    client, repo = words
    repo.words["abate"] = word(provenance="AI_GENERATED")
    for body in ({}, {"reason": ""}, {"reason": " x "}):
        assert client.post("/api/admin/vocabulary/abate/reject", json=body, headers=A).status_code == 422
    assert repo.words["abate"]["status"] == "REVIEW" and W.audit(repo) == []
    r = client.post("/api/admin/vocabulary/abate/reject", json={"reason": "definition is wrong"}, headers=A)
    assert r.status_code == 200 and repo.words["abate"]["status"] == "ARCHIVED"
    (a,) = W.audit(repo)
    assert a["from_status"] == "REVIEW" and a["to_status"] == "ARCHIVED" and a["reason"] == "definition is wrong"
    assert client.post("/api/admin/vocabulary/abate/archive", headers=A).status_code == 422       # same reason rule


def test_a_rejected_word_cannot_be_published_until_it_is_reopened(words):
    client, repo = words
    repo.words["abate"] = word(status="ARCHIVED", provenance="AI_GENERATED")
    for path in ("publish", "approve"):
        r = client.post(f"/api/admin/vocabulary/abate/{path}", json={"reviewed": True}, headers=A)
        assert r.status_code == 409 and "Reopen" in r.json()["detail"]
    bulk = client.post("/api/admin/vocabulary/bulk-approve", json={"word_ids": ["abate"], "confirm": 1, "reviewed": True}, headers=A).json()
    assert bulk["published"] == 0 and "reopen" in bulk["errors"][0]["error"]
    assert repo.words["abate"]["status"] == "ARCHIVED" and W.audit(repo) == []
    # reopening: a reason, only from ARCHIVED, audited; then the normal review gate applies again
    assert client.post("/api/admin/vocabulary/abate/reopen", json={"reason": ""}, headers=A).status_code == 422
    assert client.post("/api/admin/vocabulary/abate/reopen", json={"reason": "fixed"}, headers=W.H("student")).status_code == 403
    assert client.post("/api/admin/vocabulary/abate/reopen", json={"reason": "fixed the example"}, headers=A).status_code == 200
    assert repo.words["abate"]["status"] == "REVIEW"
    assert W.audit(repo)[-1]["details"]["action"] == "reopen" and W.audit(repo)[-1]["reason"] == "fixed the example"
    assert client.post("/api/admin/vocabulary/abate/reopen", json={"reason": "again"}, headers=A).status_code == 409
    assert client.post("/api/admin/vocabulary/abate/publish", headers=A).status_code == 400          # still needs a person
    assert client.post("/api/admin/vocabulary/abate/publish", json={"reviewed": True}, headers=A).status_code == 200


def test_reject_does_not_overwrite_a_concurrent_change(words):
    client, repo = words
    repo.words["abate"] = word()
    repo.before_update = lambda: repo.words["abate"].update(status="PUBLISHED")        # another reviewer published it
    r = client.post("/api/admin/vocabulary/abate/reject", json={"reason": "too hard"}, headers=A)
    assert r.status_code == 409 and repo.words["abate"]["status"] == "PUBLISHED" and W.audit(repo) == []


def test_bulk_reject_needs_a_reason_and_touches_pending_words_only(words):
    client, repo = words
    repo.words["a1"] = word("a1")
    repo.words["a2"] = word("a2", status="PUBLISHED")
    repo.words["a3"] = word("a3", status="ARCHIVED")
    ids = ["a1", "a2", "a3"]
    assert client.post("/api/admin/vocabulary/bulk-reject", json={"word_ids": ids, "confirm": len(ids)}, headers=A).status_code == 422
    r = client.post("/api/admin/vocabulary/bulk-reject", json={"word_ids": ids, "confirm": len(ids), "reason": "duplicates"}, headers=A).json()
    assert r["rejected"] == 1 and {s["id"] for s in r["skipped"]} == {"a2", "a3"}
    assert [repo.words[i]["status"] for i in ids] == ["ARCHIVED", "PUBLISHED", "ARCHIVED"]
    assert client.post("/api/admin/vocabulary/bulk-reject", json={"word_ids": ids, "confirm": len(ids), "reason": "x y"},
                       headers=W.H("student")).status_code == 403


def test_review_queue_filters_a_collection_pages_and_finds_an_exact_id(words):
    client, repo = words
    for i in range(5):
        repo.words[f"w{i}"] = word(f"w{i}", content_collection="phrasal_verbs" if i % 2 else "real_world_english")
    repo.words["i-m-afraid"] = word("i-m-afraid", headword="I'm afraid", content_collection="real_world_english")
    repo.words["gone"] = word("gone", status="PUBLISHED")
    q = lambda **p: client.get("/api/admin/vocabulary/review", params=p, headers=A).json()   # noqa: E731
    assert [w["id"] for w in q(collection="phrasal_verbs")["words"]] == ["w1", "w3"]
    assert client.get("/api/admin/vocabulary/review", params={"collection": "users"}, headers=A).status_code == 422
    first, second = q(limit=4), q(limit=4, offset=4)
    assert first["total"] == second["total"] == 6 and len(first["words"]) == 4 and len(second["words"]) == 2
    assert not {w["id"] for w in first["words"]} & {w["id"] for w in second["words"]}
    hit = q(search="i-m-afraid")                                   # the headword "I'm afraid" does not contain it
    assert [w["id"] for w in hit["words"]] == ["i-m-afraid"] and "blocking" in hit["words"][0]["quality"]
    assert q(search="gone")["words"] == []                         # an exact id outside REVIEW is not listed
    assert q(search="i-m-afraid", collection="phrasal_verbs")["words"] == []


# ------------------------------------------------------------------ listening and drills
def test_listening_publish_only_from_review_and_reopen_is_audited(v2_env):
    _, repo, admin = v2_env
    x, y = rows("listening")[3], rows("listening")[4]
    repo.add_v2("listening", x, "ARCHIVED")
    repo.add_v2("listening", y, "DRAFT")
    pub = lambda i: admin.post(f"/api/admin/content/listening/{i}/publish", headers=V.H, json={"reviewed": True})  # noqa: E731
    r = pub(x["id"])
    assert r.status_code == 409 and "Reopen" in r.json()["detail"]
    assert pub(y["id"]).status_code == 409
    assert repo.v2_audit == []
    reopen = lambda i, why: admin.post(f"/api/admin/content/listening/{i}/reopen", headers=V.H, json={"reason": why})  # noqa: E731
    assert reopen(x["id"], "").status_code == 422
    assert reopen(y["id"], "not archived").status_code == 409
    assert admin.post(f"/api/admin/content/listening/{x['id']}/reopen", json={"reason": "fixed"}).status_code == 401
    assert reopen(x["id"], "answer key corrected").status_code == 200
    assert repo.v2["listening"][x["id"]]["status"] == "REVIEW"
    assert repo.v2_audit[-1] == ("listening", x["id"], "ARCHIVED", "REVIEW", "reopened: answer key corrected")
    assert admin.post(f"/api/admin/content/listening/{x['id']}/publish", headers=V.H).status_code == 400   # needs review
    assert pub(x["id"]).status_code == 200 and repo.v2["listening"][x["id"]]["reviewed_by"] == "admin-1"


def test_a_concurrent_reviewer_change_is_a_409_not_an_overwrite(v2_env, monkeypatch):
    _, repo, admin = v2_env
    d = rows("drills")[5]
    repo.add_v2("drills", d)
    real = repo.set_content_v2_status

    async def racing(kind, item_id, to, *a, **k):
        repo.v2[kind][item_id]["status"] = "ARCHIVED"                # another reviewer rejected it meanwhile
        return await real(kind, item_id, to, *a, **k)
    monkeypatch.setattr(repo, "set_content_v2_status", racing)
    r = admin.post(f"/api/admin/content/drills/{d['id']}/publish", headers=V.H, json={"reviewed": True})
    assert r.status_code == 409 and repo.v2["drills"][d["id"]]["status"] == "ARCHIVED" and repo.v2_audit == []


def test_drill_and_listening_checks_block_publishing(v2_env):
    _, repo, admin = v2_env
    d = dict(rows("drills")[6], text="")
    repo.add_v2("drills", d)
    r = admin.post(f"/api/admin/content/drills/{d['id']}/publish", headers=V.H, json={"reviewed": True})
    assert r.status_code == 400 and r.json()["detail"]["readiness"]["blocking"]
    ls = copy.deepcopy(rows("listening")[5])
    ls["questions"][0]["answer"] = 9                               # answer index outside the options
    repo.add_v2("listening", ls)
    r = admin.post(f"/api/admin/content/listening/{ls['id']}/publish", headers=V.H, json={"reviewed": True})
    assert r.status_code == 400
    assert repo.v2["drills"][d["id"]]["status"] == repo.v2["listening"][ls["id"]]["status"] == "REVIEW"


def test_content_list_search_by_id_and_level_filter(v2_env):
    _, repo, admin = v2_env
    x = rows("drills")[7]
    r = admin.get("/api/admin/content/drills", headers=V.H, params={"q": x["id"]}).json()
    assert x["id"] in [i["id"] for i in r["items"]]
    lv = admin.get("/api/admin/content/listening", headers=V.H, params={"level": "B1", "limit": 100}).json()
    assert lv["total"] and all(i["level"] == "B1" for i in lv["items"])


class WordsV2Repo(V.V2Repo):
    def __init__(self):
        super().__init__()
        self.words = {}

    async def find_words_by_ids(self, ids):
        return [copy.deepcopy(self.words[i]) for i in ids if i in self.words]

    async def load_all_words_minimal(self):
        return [{"id": w["id"], "headword": w["headword"]} for w in self.words.values()]

    async def get_exam_slugs(self):
        return set()


@pytest.fixture
def words_v2(monkeypatch, paths_env):
    import admin_routes
    import server
    from fastapi import FastAPI, HTTPException, Request
    from fastapi.testclient import TestClient
    repo = WordsV2Repo()
    monkeypatch.setattr(server, "repo", repo)

    async def admin_user(request: Request):
        if request.headers.get("Authorization") != "Bearer admin":
            raise HTTPException(status_code=401, detail="no")
        return {"user_id": "admin-1", "email": "admin@example.test"}
    app = FastAPI()
    app.include_router(admin_routes.build_admin_router(repo, admin_user))
    return repo, TestClient(app)


def test_word_preview_shows_the_stored_word_flags_a_same_id_word_and_runs_the_publish_checks(words_v2):
    import admin_content_v2 as AC
    repo, admin = words_v2
    page = admin.get("/api/admin/content/words", headers=V.H, params={"collection": "real_world_english", "limit": 2}).json()
    imported, earlier = page["items"][0]["id"], page["items"][1]["id"]
    repo.words[imported] = {"id": imported, "headword": page["items"][0]["title"], "status": "REVIEW",
                            "provenance": "AI_GENERATED", "content_collection": "real_world_english",
                            "simple_definition": "stored text", "relations": {"synonyms": [{"headword": "nowhere", "ref": None}]}}
    repo.words[earlier] = {"id": earlier, "headword": page["items"][1]["title"], "status": "REVIEW",
                           "provenance": "AI_GENERATED", "content_collection": None, "simple_definition": "older word"}
    items = {i["id"]: i for i in admin.get("/api/admin/content/words", headers=V.H,
                                           params={"collection": "real_world_english", "limit": 2}).json()["items"]}
    assert AC.SAME_ID_FLAG in items[earlier]["flags"] and items[earlier]["stored_differs"] is True
    assert AC.SAME_ID_FLAG not in items[imported]["flags"]
    flagged = admin.get("/api/admin/content/words", headers=V.H, params={"flag": AC.SAME_ID_FLAG}).json()
    assert [i["id"] for i in flagged["items"]] == [earlier] and flagged["by_flag"][AC.SAME_ID_FLAG] == 1
    d = admin.get(f"/api/admin/content/words/{imported}", headers=V.H).json()
    assert d["stored"]["simple_definition"] == "stored text"
    assert d["validation"] is not None and {"valid", "errors", "warnings"} <= set(d["validation"])
    codes = {x["code"] for x in d["readiness"]["blocking"] + d["readiness"]["warnings"]}
    assert "AI_NOT_REVIEWED" in codes and "RELATION_UNRESOLVED" in codes        # relations checked against the library
    # words are still published only through the word routes and their gate
    assert admin.post(f"/api/admin/content/words/{imported}/reopen", headers=V.H, json={"reason": "abc"}).status_code == 409
