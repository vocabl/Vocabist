"""In-process integration tests for the Admin AI Platform API (no network).

Mounts the real admin router (admin_routes.build_admin_router) on a FastAPI app
with an in-memory auth stub and an isolated, temporary AI state directory, so
the tests never depend on a preview server, real credentials or live models.

Covers: admin authorization (401 / 403 / admin), model listing with retirement
status, retired models staying disabled even when saved config enables them,
enable/disable protections, routing updates and their validation, usage
reporting, provider grouping and ping guards.
"""
import asyncio
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest  # noqa: E402
from fastapi import FastAPI, HTTPException, Request  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import admin_routes  # noqa: E402
from ai import state_store, usage  # noqa: E402
from ai.schemas import ALL_TASKS, ModelStatus, Task  # noqa: E402

ADMIN = {"user_id": "admin-1", "email": "Admin@Example.com"}
STUDENT = {"user_id": "student-1", "email": "student@example.com"}
TOKENS = {"admin-token": ADMIN, "student-token": STUDENT}
RETIRED = {"kimi-k3", "gpt-oss-20b", "nemotron-super", "muse-glimmer", "nemotron-embed"}


async def fake_get_current_user(request: Request) -> dict:
    auth = request.headers.get("Authorization", "")
    token = auth[7:] if auth.startswith("Bearer ") else ""
    user = TOKENS.get(token)
    if not user:
        raise HTTPException(status_code=401, detail="Not authenticated")
    return dict(user)


class FakeRepo:
    """Only what the endpoints under test touch."""

    async def count_collection(self, name):
        return 3

    async def count_words_by_status(self, status):
        return {"PUBLISHED": 2, "REVIEW": 1}.get(status, 0)

    async def count_words_by_provenance(self, prov):
        return 1


@pytest.fixture
def state_dir(tmp_path):
    path = state_store.configure(str(tmp_path / "state"))
    yield path
    state_store.configure()


@pytest.fixture
def client(state_dir, monkeypatch):
    monkeypatch.setenv("ADMIN_EMAILS", "admin@example.com, other@example.com")
    monkeypatch.setenv("NVIDIA_API_KEY", "test-key-not-real")
    app = FastAPI()
    app.include_router(admin_routes.build_admin_router(FakeRepo(), fake_get_current_user))
    with TestClient(app) as c:
        yield c


def H(token):
    return {"Authorization": f"Bearer {token}"}


def _write_config(state_dir, cfg):
    with open(os.path.join(state_dir, "config.json"), "w") as f:
        json.dump(cfg, f)


def _models(client):
    r = client.get("/api/admin/ai/models", headers=H("admin-token"))
    assert r.status_code == 200, r.text
    return {m["key"]: m for m in r.json()["models"]}


# --------------------------------------------------------------------------- #
# Authorization
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("method,path,body", [
    ("get", "/api/admin/dashboard", None),
    ("get", "/api/admin/ai/models", None),
    ("get", "/api/admin/ai/providers", None),
    ("get", "/api/admin/ai/routing", None),
    ("put", "/api/admin/ai/routing", {"task": Task.CLASSIFICATION, "chain": ["nemotron-bolt"]}),
    ("post", "/api/admin/ai/models/nemotron-bolt/toggle", {"enabled": False}),
    ("post", "/api/admin/ai/models/nemotron-bolt/ping", None),
    ("get", "/api/admin/ai/usage", None),
    ("get", "/api/admin/ai/jobs", None),
    ("post", "/api/admin/ai/jobs/job_x/resume", None),
    ("post", "/api/admin/ai/jobs/job_x/cancel", None),
    ("post", "/api/admin/ai/jobs/import-legacy", None),
])
def test_admin_endpoints_require_admin(client, method, path, body):
    kw = {"json": body} if body is not None else {}
    assert getattr(client, method)(path, **kw).status_code == 401
    r = getattr(client, method)(path, headers=H("student-token"), **kw)
    assert r.status_code == 403 and r.json()["detail"] == "Admin access required"
    # the student request must not have changed anything
    assert not os.path.exists(os.path.join(state_store._DIR, "config.json"))


def test_me_reports_admin_flag(client):
    assert client.get("/api/admin/me").status_code == 401
    assert client.get("/api/admin/me", headers=H("student-token")).json()["is_admin"] is False
    # allowlist match is case-insensitive
    assert client.get("/api/admin/me", headers=H("admin-token")).json()["is_admin"] is True


def test_dashboard_for_admin(client):
    r = client.get("/api/admin/dashboard", headers=H("admin-token"))
    assert r.status_code == 200
    d = r.json()
    assert d["vocabulary"]["published"] == 2 and d["vocabulary"]["review"] == 1
    assert d["nvidia_configured"] is True and "emergent_configured" not in d
    assert d["jobs"]["total"] == 0


# --------------------------------------------------------------------------- #
# Model listing + retirement status
# --------------------------------------------------------------------------- #
def test_model_listing_reports_retirement(client):
    models = _models(client)
    for key in RETIRED:
        m = models[key]
        assert m["retired"], key
        assert m["enabled"] is False and m["status"] == ModelStatus.UNAVAILABLE
        assert m["status_reason"].startswith("retired by provider")
    live = models["nemotron-bolt"]
    assert not live["retired"] and live["enabled"] is True
    # enabled for other tasks, quarantined for vocabulary generation, with the reason shown to the admin
    assert list(live["quarantined_tasks"]) == [Task.VOCABULARY_GENERATION]
    assert "DEGRADED" in live["quarantined_tasks"][Task.VOCABULARY_GENERATION]
    assert models["nemotron-super-vl"]["quarantined_tasks"] == {}
    # never-called live models report UNKNOWN, not a faked AVAILABLE
    assert models["magpie-tts"]["status"] == ModelStatus.UNKNOWN
    assert not any(k.startswith("emergent") for k in models)
    # secrets never appear in the listing
    assert "test-key-not-real" not in json.dumps(models)


def test_saved_config_cannot_reenable_retired_model(client, state_dir):
    _write_config(state_dir, {
        "models": {"muse-glimmer": {"enabled": True, "status": "AVAILABLE"},
                   "kimi-k3": {"enabled": True}},
        "routing": {Task.MULTIMODAL_LEARNING: {"chain": ["muse-glimmer", "nemotron-super-vl"],
                                               "enabled": True}},
    })
    models = _models(client)
    for key in ("muse-glimmer", "kimi-k3"):
        assert models[key]["enabled"] is False and models[key]["status"] == ModelStatus.UNAVAILABLE
    routes = {r["task"]: r for r in client.get("/api/admin/ai/routing", headers=H("admin-token")).json()["routing"]}
    mm = routes[Task.MULTIMODAL_LEARNING]
    assert mm["retired_models"] == ["muse-glimmer"] and "muse-glimmer" in mm["invalid_models"]


def test_providers_group_models(client):
    r = client.get("/api/admin/ai/providers", headers=H("admin-token"))
    assert r.status_code == 200
    groups = {p["provider"]: p for p in r.json()["providers"]}
    assert list(groups) == ["nvidia"] and groups["nvidia"]["configured"] is True
    keys = {m["key"] for m in groups["nvidia"]["models"]}
    assert {"magpie-tts", "riva-translate", "nemotron-embed-v2"} <= keys


# --------------------------------------------------------------------------- #
# Enable / disable protections
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("key", sorted(RETIRED))
def test_retired_model_cannot_be_enabled(client, state_dir, key):
    r = client.post(f"/api/admin/ai/models/{key}/toggle", json={"enabled": True}, headers=H("admin-token"))
    assert r.status_code == 409 and "retired" in r.json()["detail"]
    assert not os.path.exists(os.path.join(state_dir, "config.json"))   # nothing persisted


def test_toggle_round_trip_and_disabled_model_leaves_routes(client):
    r = client.post("/api/admin/ai/models/nemotron-bolt/toggle", json={"enabled": False, "reason": "test: protected model change"}, headers=H("admin-token"))
    assert r.status_code == 200
    assert r.json()["enabled"] is False and r.json()["status"] == ModelStatus.DISABLED
    from ai import router
    cfg = asyncio.run(state_store.load_config())
    assert "nemotron-bolt" not in [s.key for s in router.resolve_chain(Task.CLASSIFICATION, cfg)]
    r = client.post("/api/admin/ai/models/nemotron-bolt/toggle", json={"enabled": True}, headers=H("admin-token"))
    assert r.status_code == 200 and r.json()["enabled"] is True
    assert _models(client)["nemotron-bolt"]["enabled"] is True


def test_retired_model_may_still_be_disabled(client):
    r = client.post("/api/admin/ai/models/kimi-k3/toggle", json={"enabled": False}, headers=H("admin-token"))
    assert r.status_code == 200 and r.json()["enabled"] is False


def test_unknown_model_toggle_and_ping_are_404(client):
    h = H("admin-token")
    assert client.post("/api/admin/ai/models/nope/toggle", json={"enabled": True}, headers=h).status_code == 404
    assert client.post("/api/admin/ai/models/nope/ping", headers=h).status_code == 404


# --------------------------------------------------------------------------- #
# Routing updates
# --------------------------------------------------------------------------- #
def test_routing_view_covers_all_tasks(client):
    body = client.get("/api/admin/ai/routing", headers=H("admin-token")).json()
    assert {r["task"] for r in body["routing"]} == set(ALL_TASKS) == set(body["tasks"])
    for r in body["routing"]:
        assert r["retired_models"] == [] and r["invalid_models"] == [], r


@pytest.mark.parametrize("body,needle", [
    ({"task": "not_a_task", "chain": ["nemotron-bolt"]}, "Unknown task"),
    ({"task": Task.CLASSIFICATION, "chain": ["gpt-oss-20b", "nemotron-bolt"]}, "retired"),
    ({"task": Task.SEMANTIC_EMBEDDING, "chain": ["nemotron-embed"]}, "retired"),
    ({"task": Task.SEMANTIC_EMBEDDING, "chain": ["nemotron-bolt"]}, "capability"),
    ({"task": Task.MULTIMODAL_LEARNING, "chain": ["nemotron-bolt"]}, "capability"),
    ({"task": Task.SPEECH_SYNTHESIS, "chain": ["nemotron-lightning"]}, "capability"),
])
def test_invalid_routing_updates_are_rejected(client, state_dir, body, needle):
    r = client.put("/api/admin/ai/routing", json=body, headers=H("admin-token"))
    assert r.status_code == 400 and needle in r.json()["detail"]
    assert not os.path.exists(os.path.join(state_dir, "config.json"))


def test_valid_routing_override_is_saved_and_reported(client):
    chain = ["nemotron-lightning", "nemotron-bolt"]
    r = client.put("/api/admin/ai/routing", json={"task": Task.CLASSIFICATION, "chain": chain, "reason": "test: protected model change"},
                   headers=H("admin-token"))
    assert r.status_code == 200, r.text
    routes = {x["task"]: x for x in client.get("/api/admin/ai/routing", headers=H("admin-token")).json()["routing"]}
    assert routes[Task.CLASSIFICATION]["chain"] == chain and routes[Task.CLASSIFICATION]["is_override"] is True
    cfg = asyncio.run(state_store.load_config())
    assert cfg["routing"][Task.CLASSIFICATION] == {"chain": chain, "enabled": True}


# --------------------------------------------------------------------------- #
# Usage reporting
# --------------------------------------------------------------------------- #
def test_usage_is_aggregated(client):
    assert client.get("/api/admin/ai/usage", headers=H("admin-token")).json()["requests_total"] == 0

    async def seed():
        await usage.record(task=Task.CLASSIFICATION, provider="nvidia", model="nemotron-bolt",
                           success=True, latency_ms=100, usage={"total_tokens": 42})
        await usage.record(task=Task.TRANSLATION, provider="nvidia", model="riva-translate",
                           success=False, latency_ms=20, error_code="timeout")
        await usage.record(task=Task.AI_COACH, provider="nvidia", model="nemotron-super-vl",
                           success=True, latency_ms=300, fallback=True, attempt=1)
    asyncio.run(seed())

    agg = client.get("/api/admin/ai/usage", headers=H("admin-token")).json()
    assert agg["requests_total"] == 3 and agg["requests_today"] == 3
    assert agg["success"] == 2 and agg["failure"] == 1 and agg["fallback_events"] == 1
    assert agg["by_provider"] == {"nvidia": 3}
    assert agg["by_task"][Task.AI_COACH] == 1 and agg["by_task"][Task.TRANSLATION] == 1
    assert agg["avg_latency_ms"] == 140 and agg["total_tokens"] == 42
    # usage records land in the isolated state dir, never the repo copy
    assert os.path.exists(os.path.join(state_store._DIR, "usage.jsonl"))


def test_jobs_listing_uses_isolated_state(client):
    r = client.get("/api/admin/ai/jobs", headers=H("admin-token"))
    assert r.status_code == 200 and r.json()["jobs"] == []
    # extra keys only (API compatible): where jobs are stored and whether that survives a redeploy
    assert r.json()["job_store"]["kind"] == "file" and r.json()["job_store"]["durable"] is False
    assert r.json()["legacy_pending"] == 0


# --------------------------------------------------------------------------- #
# Generation jobs: views, duplicate protection, resume (the worker is stubbed)
# --------------------------------------------------------------------------- #
def test_generation_job_routes(client, monkeypatch):
    from ai import jobs

    async def no_run(repo, job_id):
        return None

    monkeypatch.setattr(jobs, "_run_job", no_run)
    body = {"count": 12, "cefr": "A1", "part_of_speech": "noun"}
    r = client.post("/api/admin/ai/jobs", json=body, headers=H("admin-token"))
    assert r.status_code == 200, r.text
    job = r.json()
    assert job["status"] == "QUEUED" and job["remaining"] == 12
    assert job["progress"]["label"] == "0 / 12 unique words generated" and "seen_keys" not in job

    dup = client.post("/api/admin/ai/jobs", json=body, headers=H("admin-token"))
    assert dup.status_code == 409 and dup.json()["detail"]["job_id"] == job["id"]

    assert client.post(f"/api/admin/ai/jobs/{job['id']}/resume", headers=H("admin-token")).status_code == 409
    assert client.post("/api/admin/ai/jobs/job_missing/resume", headers=H("admin-token")).status_code == 404

    async def to_partial():
        store = await jobs.get_store(None)
        await store.mutate(job["id"], lambda j: j.update({"status": "PARTIAL", "valid_count": 5,
                                                          "stop_reason": "saturated"}) or j)
    asyncio.run(to_partial())
    bad = client.post(f"/api/admin/ai/jobs/{job['id']}/resume", json={"token_budget": 5}, headers=H("admin-token"))
    assert bad.status_code == 400
    r = client.post(f"/api/admin/ai/jobs/{job['id']}/resume", headers=H("admin-token"))
    assert r.status_code == 200 and r.json()["status"] == "QUEUED" and r.json()["remaining"] == 7

    c = client.post(f"/api/admin/ai/jobs/{job['id']}/cancel", headers=H("admin-token")).json()
    assert c["status"] == "CANCELLED" and c["stop_reason"] == "cancelled"
    listed = client.get("/api/admin/ai/jobs", headers=H("admin-token")).json()["jobs"]
    assert [j["id"] for j in listed] == [job["id"]] and listed[0]["valid_count"] == 5
    assert client.get(f"/api/admin/ai/jobs/{job['id']}", headers=H("admin-token")).json()["status"] == "CANCELLED"


def test_a_quarantined_model_cannot_be_chosen_for_a_generation_job(client):
    r = client.post("/api/admin/ai/jobs", json={"count": 5, "model": "nemotron-bolt"}, headers=H("admin-token"))
    assert r.status_code == 400 and "quarantined for vocabulary generation" in r.json()["detail"]
    r = client.put("/api/admin/ai/routing", json={"task": Task.VOCABULARY_GENERATION,
                                                  "chain": ["nemotron-super-vl", "nemotron-bolt"]},
                   headers=H("admin-token"))
    assert r.status_code == 400 and "quarantined" in r.json()["detail"]
    r = client.put("/api/admin/ai/routing", json={"task": Task.VOCABULARY_ENRICHMENT,
                                                  "chain": ["nemotron-bolt", "nemotron-super-vl"], "reason": "test: protected model change"},
                   headers=H("admin-token"))
    assert r.status_code == 200                                     # other tasks keep Bolt


def test_generation_job_idempotency_and_legacy_import_routes(client, monkeypatch):
    from ai import jobs

    async def no_run(repo, job_id):
        return None

    monkeypatch.setattr(jobs, "_run_job", no_run)
    body = {"count": 7, "cefr": "B1", "token_budget": 20000}
    hdr = {**H("admin-token"), "Idempotency-Key": "client-req-0001"}
    a = client.post("/api/admin/ai/jobs", json=body, headers=hdr)
    b = client.post("/api/admin/ai/jobs", json=body, headers=hdr)          # retried request: same job, no 409
    assert a.status_code == b.status_code == 200 and a.json()["id"] == b.json()["id"]
    assert a.json()["budgets"]["tokens"] == 20000 and "idempotency_key" not in a.json()
    assert client.post("/api/admin/ai/jobs", json=body,
                       headers={**H("admin-token"), "Idempotency-Key": "x"}).status_code == 400
    assert client.post("/api/admin/ai/jobs", json={"count": 7, "token_budget": 10},
                       headers=H("admin-token")).status_code == 422
    # legacy import needs the database store (migration 027); on the file store it is refused
    r = client.post("/api/admin/ai/jobs/import-legacy", json={"dry_run": True}, headers=H("admin-token"))
    assert r.status_code == 409 and "027" in r.json()["detail"]
    assert client.post("/api/admin/ai/jobs/import-legacy", json={}, headers=H("student-token")).status_code == 403
