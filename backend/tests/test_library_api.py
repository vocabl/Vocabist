"""Library workflow through the API (in process; fake repository emulating migrations 022/023
and, separately, the table CHECK before proposed migration 026): the admin preview reads the
repository files, import adds REVIEW drafts only and reports needs_migration for the new
situation categories, nothing reaches learners before review, publish needs a person's
review, reject archives, editing a published row works, and the learner lists search, filter
and paginate."""
import copy
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import pytest  # noqa: E402

import scenarios as sc  # noqa: E402
import server  # noqa: E402
from content_batches import COMPARISON_LIBRARY, SCENARIO_LIBRARY_V1, library_records, library_records_v1  # noqa: E402
from content_batches.library import comparison_category  # noqa: E402
from test_phase6_api import Phase6Repo  # noqa: E402
from test_paths_api import env as paths_env  # noqa: E402,F401

H = {"Authorization": "Bearer admin"}
N_SCEN = len(library_records("scenarios"))
N_COMP = len(library_records("comparisons"))
# the in-app import adds the first edition only (the second goes through the gated workflow)
N_V1_SCEN = len(library_records_v1("scenarios"))
N_V1_COMP = len(library_records_v1("comparisons"))
N_HOTELS = sum(1 for _, s in library_records("scenarios") if s["category"] == "hotels")


class LibraryRepo(Phase6Repo):
    """Phase 6 fake plus update_scenario and, optionally, the category CHECK of migration 023."""
    check_categories = True

    async def insert_scenario(self, doc):
        if self.check_categories and doc.get("category") not in sc.STORED_CATEGORIES:
            raise RuntimeError('new row violates check constraint "scenarios_category_check"')
        return await super().insert_scenario(doc)

    async def update_scenario(self, sid, upd): self.scen[sid].update(copy.deepcopy(upd))


@pytest.fixture
def env(monkeypatch, paths_env):
    c, _, who, _ = paths_env
    repo = LibraryRepo()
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
    yield c, repo, TestClient(app)


def test_preview_works_from_the_files_before_any_import(env):
    c, repo, admin = env
    assert admin.get("/api/admin/library").status_code == 401
    r = admin.get("/api/admin/library?kind=scenarios", headers=H).json()
    assert r["library_total"] == N_SCEN and r["total"] == N_SCEN and len(r["items"]) == 20 and r["has_more"]
    assert r["by_status"] == {"NOT_IMPORTED": N_SCEN}
    assert all(i["review_state"] == "draft" and i["problems"] == [] for i in r["items"])
    assert sum(r["by_category"].values()) == N_SCEN and r["category_names"]["hotels"] == "Hotels"
    page2 = admin.get("/api/admin/library?kind=scenarios&offset=20&limit=20", headers=H).json()
    assert not {i["id"] for i in page2["items"]} & {i["id"] for i in r["items"]}
    hotels = admin.get("/api/admin/library?kind=scenarios&category=hotels&limit=100", headers=H).json()
    assert hotels["total"] == N_HOTELS and all(i["needs_migration"] for i in hotels["items"])
    q = admin.get("/api/admin/library?kind=comparisons&q=sensible", headers=H).json()
    ids = [i["id"] for i in q["items"]]
    assert "lib-sensible-vs-sensitive" in ids and 1 <= q["total"] < N_COMP
    assert next(i for i in q["items"] if i["id"] == "lib-sensible-vs-sensitive")["category"] == "adjectives"
    b2 = admin.get("/api/admin/library?kind=comparisons&level=B2&limit=100", headers=H).json()
    assert b2["total"] and all(i["level"] == "B2" for i in b2["items"])
    one = admin.get("/api/admin/library/comparisons/lib-lie-vs-lay", headers=H).json()
    assert one["stored"] is None and one["draft"]["headwords"] == ["lie", "lay"] and one["problems"] == []
    assert admin.get("/api/admin/library/comparisons/nope", headers=H).status_code == 404
    assert admin.get("/api/admin/library?kind=words", headers=H).status_code == 422
    assert admin.get("/api/admin/library?kind=scenarios&status=LIVE", headers=H).status_code == 422
    assert admin.get("/api/admin/library?kind=scenarios&batch=nope", headers=H).status_code == 422


def test_import_adds_review_drafts_and_reports_the_migration_gap(env):
    c, repo, admin = env
    r = admin.post("/api/admin/library/import", headers=H, json={"kind": "scenarios"}).json()
    new_cat = [s["id"] for _, s in library_records_v1("scenarios") if s["category"] not in sc.STORED_CATEGORIES]
    assert sorted(r["needs_migration"]) == sorted(new_cat) and "026" in r["note"]
    assert len(r["added"]) == N_V1_SCEN - len(new_cat) and not r["failed"] and not r["not_ready"]
    assert all(s["status"] == "REVIEW" and s["provenance"] == "AI_GENERATED" for s in repo.scen.values())
    assert ("scenario:" + r["added"][0], "import", "admin-1") in repo.audit
    # after the owner applies 026 the rest goes in; nothing is added twice
    repo.check_categories = False
    again = admin.post("/api/admin/library/import", headers=H, json={"kind": "scenarios"}).json()
    assert sorted(again["added"]) == sorted(new_cat) and len(again["exists"]) == N_V1_SCEN - len(new_cat)
    cmp = admin.post("/api/admin/library/import", headers=H,
                     json={"kind": "comparisons", "batch": "lib-confused-verbs"}).json()
    assert len(cmp["added"]) == len(COMPARISON_LIBRARY["lib-confused-verbs"]) and cmp["batches"] == ["lib-confused-verbs"]
    assert admin.post("/api/admin/library/import", headers=H, json={"kind": "comparisons", "batch": "x"}).status_code == 422
    assert admin.post("/api/admin/library/import", headers=H, json={"kind": "articles"}).status_code == 422
    # learners see nothing before review
    assert c.get("/api/scenarios").json()["scenarios"] == []
    assert c.get("/api/comparisons").json()["comparisons"] == []
    prev = admin.get("/api/admin/library?kind=scenarios&status=REVIEW&limit=5", headers=H).json()
    assert prev["total"] == N_V1_SCEN and prev["items"][0]["review_state"] == "pending_review"


def test_review_publish_reject_and_edit(env):
    c, repo, admin = env
    admin.post("/api/admin/library/import", headers=H, json={"kind": "comparisons"})
    assert len(repo.cmp) == N_V1_COMP
    cid = "lib-fun-vs-funny"
    assert admin.post(f"/api/admin/comparisons/{cid}/publish", headers=H).status_code == 400       # not reviewed
    assert admin.post(f"/api/admin/comparisons/{cid}/publish", headers=H, json={"reviewed": True}).status_code == 200
    assert admin.post("/api/admin/comparisons/lib-lie-vs-lay/archive", headers=H,
                      json={"reason": "rejected: needs rewrite"}).status_code == 200                  # reject
    # editing a published AI-drafted row keeps working (it was reviewed before publishing)
    new_summary = repo.cmp[cid]["summary"] + " Edited."
    e = admin.patch(f"/api/admin/comparisons/{cid}", headers=H, json={"summary": new_summary})
    assert e.status_code == 200 and repo.cmp[cid]["summary"] == new_summary
    assert admin.patch(f"/api/admin/comparisons/{cid}", headers=H, json={"questions": []}).status_code == 422
    lst = c.get("/api/comparisons").json()
    assert [x["id"] for x in lst["comparisons"]] == [cid] and lst["comparisons"][0]["category"] == "adjectives"
    view = c.get(f"/api/comparisons/{cid}").json()["comparison"]
    assert view["items"][0]["part_of_speech"] == "adjective" and len(view["items"][0]["examples"]) >= 2
    assert all("answer" not in q and "explanation" not in q for q in view["questions"])
    st = admin.get("/api/admin/library?kind=comparisons&limit=1", headers=H).json()["by_status"]
    assert st.pop("NOT_IMPORTED", 0) == len(library_records("comparisons")) - N_V1_COMP     # second edition: not imported in-app
    assert st == {"PUBLISHED": 1, "ARCHIVED": 1, "REVIEW": N_V1_COMP - 2}
    assert repo.xp == 0


def test_learner_lists_search_filter_and_paginate(env):
    c, repo, admin = env
    repo.check_categories = False
    admin.post("/api/admin/library/import", headers=H, json={"kind": "scenarios"})
    admin.post("/api/admin/library/import", headers=H, json={"kind": "comparisons"})
    for s in repo.scen.values():
        s["status"] = "PUBLISHED"
    for x in repo.cmp.values():
        x["status"] = "PUBLISHED"
    full = c.get("/api/scenarios").json()
    assert full["total"] == N_V1_SCEN and len(full["scenarios"]) == N_V1_SCEN and full["has_more"] is False
    p1 = c.get("/api/scenarios?limit=12").json()
    p2 = c.get("/api/scenarios?limit=12&offset=12").json()
    assert len(p1["scenarios"]) == 12 and p1["has_more"] and p1["total"] == N_V1_SCEN
    assert not {s["id"] for s in p1["scenarios"]} & {s["id"] for s in p2["scenarios"]}
    hotels = c.get("/api/scenarios?category=hotels").json()
    assert hotels["total"] == 5 and all(s["category"] == "hotels" for s in hotels["scenarios"])
    assert {x["slug"] for x in hotels["categories"]} == {s["category"] for _, s in library_records_v1("scenarios")}
    lv = c.get("/api/scenarios?level=B2").json()
    assert lv["total"] == full["levels"]["B2"] and all(s["level"] == "B2" for s in lv["scenarios"])
    assert c.get("/api/scenarios?q=zzzz").json()["total"] == 0
    cm = c.get("/api/comparisons?category=prepositions&limit=5").json()
    assert cm["total"] == sum(1 for _, x in library_records_v1("comparisons") if comparison_category(x) == "prepositions")
    assert len(cm["comparisons"]) == 5 and all(x["category"] == "prepositions" for x in cm["comparisons"])
    hit = c.get("/api/comparisons?q=its").json()
    assert "lib-its-vs-its" in [x["id"] for x in hit["comparisons"]]
    a1 = c.get("/api/comparisons?level=A1").json()
    assert a1["total"] == sum(1 for _, x in library_records_v1("comparisons") if x["level"] == "A1")
    assert len(c.get("/api/comparisons?limit=0").json()["comparisons"]) == 1             # clamped to 1
    assert c.get("/api/comparisons?limit=abc").status_code == 422                         # FastAPI type check
    assert sum(x["count"] for x in c.get("/api/comparisons").json()["categories"]) == N_V1_COMP
    assert len(SCENARIO_LIBRARY_V1) == 4
