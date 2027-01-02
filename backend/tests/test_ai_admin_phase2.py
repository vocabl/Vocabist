"""Phase 2 admin AI API: providers, registry metadata, benchmark evidence, health, budgets and routing
validation. Same in-process harness as test_admin_ai_platform_integration.py: the real admin router, an
in-memory auth stub and a temporary state directory. No network, no real credentials, nothing live.
"""
import json
import logging
import os
import sys

BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BACKEND)

import pytest  # noqa: E402
from fastapi import FastAPI, HTTPException, Request  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import admin_routes  # noqa: E402
from ai import health, state_store  # noqa: E402
from ai import errors  # noqa: E402
from ai.schemas import ALL_TASKS, Task  # noqa: E402

ADMIN = {"user_id": "admin-1", "email": "Admin@Example.com"}
STUDENT = {"user_id": "student-1", "email": "student@example.com"}
TOKENS = {"admin-token": ADMIN, "student-token": STUDENT}
SECRET = "nvapi-test-secret-value-1234567890"


async def fake_get_current_user(request: Request) -> dict:
    auth = request.headers.get("Authorization", "")
    user = TOKENS.get(auth[7:] if auth.startswith("Bearer ") else "")
    if not user:
        raise HTTPException(status_code=401, detail="Not authenticated")
    return dict(user)


class FakeRepo:
    async def count_collection(self, name):
        return 0

    async def count_words_by_status(self, status):
        return 0

    async def count_words_by_provenance(self, prov):
        return 0


@pytest.fixture
def client(tmp_path, monkeypatch):
    state_store.configure(str(tmp_path / "state"))
    monkeypatch.setenv("ADMIN_EMAILS", "admin@example.com")
    monkeypatch.setenv("NVIDIA_API_KEY", SECRET)
    health.breaker.reset()
    app = FastAPI()
    app.include_router(admin_routes.build_admin_router(FakeRepo(), fake_get_current_user))
    with TestClient(app) as c:
        yield c
    state_store.configure()


def H(token="admin-token"):
    return {"Authorization": f"Bearer {token}"}


NEW_READ_ENDPOINTS = ["/api/admin/ai/benchmark", "/api/admin/ai/health", "/api/admin/ai/budgets"]


# --------------------------------------------------------------------------- #
# Authorization: every new endpoint, read and write
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("path", NEW_READ_ENDPOINTS)
def test_new_read_endpoints_require_an_admin(client, path):
    assert client.get(path).status_code == 401
    r = client.get(path, headers=H("student-token"))
    assert r.status_code == 403 and r.json()["detail"] == "Admin access required"
    assert client.get(path, headers=H()).status_code == 200


def test_budget_writes_require_an_admin_and_change_nothing_otherwise(client):
    body = {"task": Task.CLASSIFICATION, "daily_tokens": 5000}
    assert client.put("/api/admin/ai/budgets", json=body).status_code == 401
    assert client.put("/api/admin/ai/budgets", json=body, headers=H("student-token")).status_code == 403
    assert not os.path.exists(os.path.join(state_store._DIR, "config.json"))


def test_a_student_cannot_change_routing_or_enable_a_model(client):
    r = client.put("/api/admin/ai/routing", json={"task": Task.CLASSIFICATION, "chain": ["nemotron-bolt"]},
                   headers=H("student-token"))
    assert r.status_code == 403
    r = client.post("/api/admin/ai/models/nemotron-ultra/toggle", json={"enabled": True}, headers=H("student-token"))
    assert r.status_code == 403
    assert not os.path.exists(os.path.join(state_store._DIR, "config.json"))


# --------------------------------------------------------------------------- #
# Providers, models, benchmark, health
# --------------------------------------------------------------------------- #
def test_provider_view_has_status_capabilities_endpoints_and_health_check_time(client):
    run_state = client.post("/api/admin/ai/models/nemotron-bolt/toggle", json={"enabled": True}, headers=H())
    assert run_state.status_code == 200
    asyncio_run(state_store.update_model_state("nemotron-bolt", {"last_success": "2026-12-10T12:00:00Z",
                                                                 "status": "AVAILABLE"}))
    r = client.get("/api/admin/ai/providers", headers=H())
    assert r.status_code == 200
    (p,) = r.json()["providers"]
    assert p["provider"] == "nvidia" and p["configured"] is True and p["status"] == "AVAILABLE"
    assert {"chat", "embedding", "translation", "speech", "vision", "rerank"} <= set(p["capabilities"])
    assert p["last_health_check"] == "2026-12-10T12:00:00Z"
    assert p["models_retired"] == 5 and p["models_experimental"] == 6 and p["models_active"] >= 6
    hosts = {e["purpose"]: e["host"] for e in p["endpoints"]}
    assert hosts["chat, embeddings"] == "https://integrate.api.nvidia.com/v1"
    assert hosts["reranking"] == "https://ai.api.nvidia.com/v1" and "grpc.nvcf.nvidia.com" in hosts["text-to-speech (gRPC)"]


def test_unconfigured_provider_reports_unavailable_not_a_faked_status(client, monkeypatch):
    monkeypatch.delenv("NVIDIA_API_KEY")
    (p,) = client.get("/api/admin/ai/providers", headers=H()).json()["providers"]
    assert p["configured"] is False and p["status"] == "UNAVAILABLE"


def test_models_carry_lifecycle_benchmark_latency_and_reliability(client):
    models = {m["key"]: m for m in client.get("/api/admin/ai/models", headers=H()).json()["models"]}
    svl = models["nemotron-super-vl"]
    assert svl["lifecycle"] == "active" and svl["family"] == "Nemotron 3.5" and svl["vision"] is True
    assert svl["benchmark_score"]["metric"] == "vocabulary_generation_score" and svl["benchmark_score"]["value"] == 88.6
    assert svl["benchmark_date"] == "2026-12-10" and svl["latency_ms"]["median"] > 0
    assert svl["reliability"]["http_ok"] <= svl["reliability"]["http_calls"]
    assert models["nemotron-ultra"]["lifecycle"] == "experimental" and models["nemotron-ultra"]["enabled"] is False
    assert models["kimi-k3"]["lifecycle"] == "retired" and models["kimi-k3"]["routable"] is False
    assert models["nemotron-embed-8b"]["routing_blockers"] and models["nemotron-embed-8b"]["embedding_dims"] == 4096
    assert SECRET not in json.dumps(models)


def test_benchmark_endpoint_serves_the_committed_evidence_read_only(client):
    d = client.get("/api/admin/ai/benchmark", headers=H()).json()
    assert d["run"]["main_run"]["id"] == "48598650133" and d["run"]["main_run"]["date"] == "2026-12-10"
    assert d["models"]["nvidia/nemotron-3.5-bolt-e4b"]["vocabulary"]["score"] == 88.3
    assert d["registry_keys"]["nemotron-bolt"] == "nvidia/nemotron-3.5-bolt-e4b"
    for method in ("post", "put", "delete"):
        assert getattr(client, method)("/api/admin/ai/benchmark", headers=H()).status_code == 405


def test_health_view_shows_circuit_state(client):
    for _ in range(health.breaker.threshold):
        health.breaker.record_failure("nemotron-lightning", errors.TimeoutError_())
    d = client.get("/api/admin/ai/health", headers=H()).json()
    rows = {r["model"]: r for r in d["models"]}
    assert rows["nemotron-lightning"]["circuit"]["state"] == "open"
    assert rows["nemotron-bolt"]["circuit"]["state"] == "closed"
    assert "kimi-k3" not in rows                                   # retired models are not health-checked
    assert d["breaker"]["enabled"] is True and d["breaker"]["threshold"] >= 1


# --------------------------------------------------------------------------- #
# Budgets
# --------------------------------------------------------------------------- #
def test_budget_round_trip_and_removal(client):
    r = client.put("/api/admin/ai/budgets", json={"task": Task.VOCABULARY_GENERATION, "daily_tokens": 250000},
                   headers=H())
    assert r.status_code == 200
    row = {b["task"]: b for b in r.json()["budgets"]}[Task.VOCABULARY_GENERATION]
    assert row["daily_limit"] == 250000 and row["used_today"] == 0 and row["source"] == "admin"
    rows = client.get("/api/admin/ai/budgets", headers=H()).json()["budgets"]
    # every admin-settable task, plus the monitor's own budget shown read-only
    assert {b["task"] for b in rows} == set(ALL_TASKS) | {"model_health_check"}
    assert all(b["editable"] is (b["task"] in ALL_TASKS) for b in rows)
    r = client.put("/api/admin/ai/budgets", json={"task": Task.VOCABULARY_GENERATION, "daily_tokens": 0}, headers=H())
    assert {b["task"]: b for b in r.json()["budgets"]}[Task.VOCABULARY_GENERATION]["daily_limit"] is None


@pytest.mark.parametrize("body,status", [
    ({"task": "not_a_task", "daily_tokens": 10}, 400),
    ({"task": Task.CLASSIFICATION, "daily_tokens": -1}, 422),
    ({"task": Task.CLASSIFICATION, "daily_tokens": 10 ** 12}, 422),
    ({"task": "Bad Task!", "daily_tokens": 10}, 422),
    ({"task": Task.CLASSIFICATION}, 422),
])
def test_invalid_budgets_are_rejected_and_nothing_is_stored(client, body, status):
    assert client.put("/api/admin/ai/budgets", json=body, headers=H()).status_code == status
    assert not os.path.exists(os.path.join(state_store._DIR, "config.json"))


# --------------------------------------------------------------------------- #
# Routing and model validation
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("body,needle", [
    ({"task": Task.CLASSIFICATION, "chain": ["nemotron-bolt", "nemotron-bolt"]}, "more than once"),
    ({"task": Task.CLASSIFICATION, "chain": ["nemotron-bolt"] * 7}, "at most"),
    ({"task": Task.CLASSIFICATION, "chain": []}, "empty"),
    ({"task": Task.SEMANTIC_EMBEDDING, "chain": ["nemotron-embed-8b"]}, "4096"),
    ({"task": Task.CLASSIFICATION, "chain": ["nemotron-rerank-1b"]}, "capability"),
])
def test_routing_overrides_are_validated_when_written(client, body, needle):
    r = client.put("/api/admin/ai/routing", json=body, headers=H())
    assert r.status_code == 400 and needle in r.json()["detail"], r.text
    assert not os.path.exists(os.path.join(state_store._DIR, "config.json"))


@pytest.mark.parametrize("body", [
    {"task": "../../etc/passwd", "chain": ["nemotron-bolt"]},
    {"task": Task.CLASSIFICATION, "chain": ["NEMOTRON BOLT"]},
    {"task": Task.CLASSIFICATION, "chain": ["x" * 200]},
    {"task": Task.CLASSIFICATION, "chain": ["a"] * 13},
    {"task": Task.CLASSIFICATION, "chain": [{"k": 1}]},
])
def test_malformed_routing_identifiers_never_reach_the_router(client, body):
    assert client.put("/api/admin/ai/routing", json=body, headers=H()).status_code == 422


def test_an_experimental_chat_model_can_be_enabled_and_routed_by_an_admin(client):
    r = client.post("/api/admin/ai/models/nemotron-ultra/toggle", json={"enabled": True}, headers=H())
    assert r.status_code == 200 and r.json()["enabled"] is True and r.json()["lifecycle"] == "experimental"
    r = client.put("/api/admin/ai/routing", json={"task": Task.VOCABULARY_GENERATION,
                                                  "chain": ["nemotron-super-vl", "nemotron-ultra"], "reason": "test: protected model change"}, headers=H())
    assert r.status_code == 200
    row = {x["task"]: x for x in r.json()["routing"]}[Task.VOCABULARY_GENERATION]
    assert [c["key"] for c in row["chain_detail"]] == ["nemotron-super-vl", "nemotron-ultra"]
    assert row["is_override"] is True and row["default_chain"][0] == "inkling-2-mini"
    assert row["chain_detail"][1]["lifecycle"] == "experimental" and row["chain_detail"][1]["timeout_s"] == 150.0


def test_a_model_with_a_routing_blocker_cannot_be_enabled(client):
    r = client.post("/api/admin/ai/models/nemotron-embed-8b/toggle", json={"enabled": True}, headers=H())
    assert r.status_code == 409 and "4096" in r.json()["detail"]
    assert not os.path.exists(os.path.join(state_store._DIR, "config.json"))


def test_routing_and_budget_changes_are_logged_with_the_admin_but_never_the_key(client, caplog):
    with caplog.at_level(logging.INFO, logger="vocabist.admin"):
        client.put("/api/admin/ai/routing", json={"task": Task.CLASSIFICATION, "chain": ["nemotron-bolt"], "reason": "test: protected model change"}, headers=H())
        client.put("/api/admin/ai/budgets", json={"task": Task.CLASSIFICATION, "daily_tokens": 1000}, headers=H())
    text = "\n".join(caplog.messages)
    assert "ai routing changed" in text and "ai budget changed" in text and "admin-1" in text
    assert SECRET not in text


def test_no_new_endpoint_leaks_the_provider_key(client):
    blob = ""
    for path in ["/api/admin/ai/providers", "/api/admin/ai/models", "/api/admin/ai/routing", "/api/admin/ai/usage",
                 *NEW_READ_ENDPOINTS, "/api/admin/dashboard"]:
        r = client.get(path, headers=H())
        assert r.status_code == 200, path
        blob += r.text
    assert SECRET not in blob and "Bearer" not in blob


def test_existing_response_shapes_are_unchanged_for_current_clients(client):
    """Mobile and web admin written before Phase 2 keep working: every pre-existing field is still there."""
    m = client.get("/api/admin/ai/models", headers=H()).json()["models"][0]
    for k in ("key", "provider", "model_id", "display_name", "capabilities", "modality", "enabled", "status",
              "status_reason", "notes", "retired", "timeout_s", "last_success", "failure_count", "last_latency_ms"):
        assert k in m, k
    route = client.get("/api/admin/ai/routing", headers=H()).json()["routing"][0]
    for k in ("task", "required_capability", "chain", "enabled", "is_override", "invalid_models", "retired_models"):
        assert k in route, k
    usage = client.get("/api/admin/ai/usage", headers=H()).json()
    for k in ("requests_total", "requests_today", "success_rate", "failure_rate", "fallback_rate", "avg_latency_ms",
              "by_model", "by_task", "by_provider", "total_tokens", "token_info", "estimated_cost"):
        assert k in usage, k


def asyncio_run(coro):
    import asyncio
    return asyncio.run(coro)
