"""Admin review of the second-edition library (Phase 2): the in-app import stays limited to the
first edition (v2 goes through the gated production workflow), the preview shows edition,
generation metadata and review flags with filters, and the bulk review route only acts on a
person's explicit decision, only on rows still pending review, through the same publish gate."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import content_batches  # noqa: E402
from content_batches import library_records_v1  # noqa: E402
from content_pipeline import prompts, records as R  # noqa: E402
from test_library_api import H, env  # noqa: E402,F401
from test_paths_api import env as paths_env  # noqa: E402,F401

N_V1_COMP = len(library_records_v1("comparisons"))
N_V1_SCEN = len(library_records_v1("scenarios"))


def _v2_scenario(title, rid):
    raw = prompts.scenario_example()
    raw["title"] = title
    return R.build_scenario(raw, rid=rid, category="everyday", level="A2")


def _with_v2(monkeypatch, records, meta):
    lib = {k: dict(v) for k, v in content_batches.LIBRARIES.items()}
    lib["scenarios"]["lib-v2-test"] = records
    monkeypatch.setattr(content_batches, "LIBRARIES", lib)
    monkeypatch.setattr(content_batches, "library_records",
                        lambda kind: [(n, r) for n, b in lib[kind].items() for r in b])
    monkeypatch.setattr(content_batches.v2, "meta_by_id", lambda cat: meta if cat == "scenarios" else {})


def test_in_app_import_is_first_edition_only(env, monkeypatch):
    c, repo, admin = env
    _with_v2(monkeypatch, [_v2_scenario("A v2 draft", "lib-v2-draft")], {})
    r = admin.post("/api/admin/library/import", headers=H, json={"kind": "comparisons"}).json()
    assert len(r["added"]) == N_V1_COMP and len(repo.cmp) == N_V1_COMP
    r = admin.post("/api/admin/library/import", headers=H, json={"kind": "scenarios"})
    assert "lib-v2-draft" not in repo.scen
    refused = admin.post("/api/admin/library/import", headers=H, json={"kind": "scenarios", "batch": "lib-v2-test"})
    assert refused.status_code == 409 and "production import workflow" in refused.json()["detail"]
    assert "lib-v2-draft" not in repo.scen


def test_preview_shows_edition_metadata_flags_and_filters(env, monkeypatch):
    c, repo, admin = env
    meta = {"lib-v2-draft": {"sub": "friends-family", "model": "nemotron-super-vl", "provider": "nvidia",
                             "generated_at": "2026-12-14T08:00:00Z", "prompt_version": "p2-2026-12-v1",
                             "dataset_version": "library-2026-12-v2", "run_id": "1", "content_hash": "ab",
                             "validation": {"flags": ["regional_usage_claim"]}}}
    _with_v2(monkeypatch, [_v2_scenario("A v2 draft", "lib-v2-draft")], meta)
    p = admin.get("/api/admin/library?kind=scenarios&edition=v2", headers=H).json()
    assert p["total"] == p["by_edition"]["v2"] >= 1 and p["by_edition"]["v1"] == N_V1_SCEN
    p = admin.get("/api/admin/library?kind=scenarios&edition=v2&q=v2 draft", headers=H).json()
    it = p["items"][0]
    assert it["edition"] == "v2" and it["meta"]["model"] == "nemotron-super-vl" and it["flags"] == ["regional_usage_claim"]
    assert admin.get("/api/admin/library?kind=scenarios&flag=regional_usage_claim&edition=v2", headers=H).json()["total"] >= 1
    assert p["by_flag"]["regional_usage_claim"] >= 1
    assert admin.get("/api/admin/library?kind=scenarios&edition=v3", headers=H).status_code == 422
    v1 = admin.get("/api/admin/library?kind=scenarios&edition=v1&limit=1", headers=H).json()
    assert v1["total"] == N_V1_SCEN and "meta" not in v1["items"][0]


def test_bulk_review_needs_explicit_decisions_and_touches_only_pending_rows(env):
    c, repo, admin = env
    admin.post("/api/admin/library/import", headers=H, json={"kind": "comparisons"})
    ids = ["lib-fun-vs-funny", "lib-lie-vs-lay", "lib-hear-vs-listen"]
    assert admin.post(f"/api/admin/comparisons/{ids[0]}/publish", headers=H, json={"reviewed": True}).status_code == 200

    def bulk(**kw):
        return admin.post("/api/admin/library/bulk-status", headers=H, json={"kind": "comparisons", **kw})
    assert bulk(ids=ids, action="reject", reason="no", confirm=3).status_code == 422          # reason too short
    assert bulk(ids=ids, action="reject", reason="needs rewrite", confirm=2).status_code == 422  # stale count
    assert bulk(ids=ids, action="publish", confirm=3).status_code == 422                     # not reviewed
    assert bulk(ids=ids, action="approve", confirm=3).status_code == 422
    assert bulk(ids=[f"x{i}" for i in range(101)], action="reject", reason="too many", confirm=101).status_code == 422
    assert admin.post("/api/admin/library/bulk-status", json={"kind": "comparisons"}).status_code == 401

    r = bulk(ids=ids + ["lib-missing"], action="reject", reason="needs rewrite", confirm=4).json()
    assert r["changed"] == ids[1:] and r["not_found"] == ["lib-missing"]
    assert r["skipped"] == [{"id": ids[0], "status": "PUBLISHED"}]                      # published row untouched
    assert repo.cmp[ids[0]]["status"] == "PUBLISHED"
    assert all(repo.cmp[i]["status"] == "ARCHIVED" for i in ids[1:])
    # rejected rows are no longer pending, so a bulk publish of them changes nothing
    again = bulk(ids=ids[1:], action="publish", reviewed=True, confirm=2).json()
    assert again["changed"] == [] and {s["status"] for s in again["skipped"]} == {"ARCHIVED"}

    pend = ["lib-win-vs-earn", "lib-rob-vs-steal"]
    ok = bulk(ids=pend, action="publish", reviewed=True, confirm=2).json()
    assert ok["changed"] == pend and all(repo.cmp[i]["status"] == "PUBLISHED" for i in pend)


def test_bulk_publish_applies_the_gate_to_every_row(env):
    c, repo, admin = env
    admin.post("/api/admin/library/import", headers=H, json={"kind": "comparisons"})
    repo.cmp["lib-win-vs-earn"]["questions"] = []                           # an edit that breaks the gate
    r = admin.post("/api/admin/library/bulk-status", headers=H,
                   json={"kind": "comparisons", "ids": ["lib-win-vs-earn", "lib-rob-vs-steal"], "action": "publish",
                         "reviewed": True, "confirm": 2}).json()
    assert r["changed"] == ["lib-rob-vs-steal"] and r["blocked"][0]["id"] == "lib-win-vs-earn"
    assert repo.cmp["lib-win-vs-earn"]["status"] == "REVIEW"
