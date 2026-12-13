"""Model diagnostics, the corrected admin Ping, retirement enforcement, Embed 8B safety, the Auto-Pinger switch and
leadership, and the AI Budgets API. In-process: the real admin router and gateway, an in-memory auth stub, a fake
NVIDIA HTTP layer (request shapes are asserted) and an in-memory stand-in for the PostgreSQL state functions.
No network, no real credentials, no production data."""
import asyncio
import json
import os
import random
import sys

BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BACKEND)

import pytest  # noqa: E402
from fastapi import FastAPI, HTTPException, Request  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import admin_routes  # noqa: E402
from ai import budget, diagnostics, errors, health, monitor, registry, router, state_backend, state_store  # noqa: E402
from ai.schemas import ALL_TASKS, ModelStatus, Task  # noqa: E402

ADMIN = {"user_id": "admin-1", "email": "admin@example.com"}
STUDENT = {"user_id": "student-1", "email": "student@example.com"}
TOKENS = {"admin-token": ADMIN, "student-token": STUDENT}
RETIRED = ["kimi-k3", "gpt-oss-20b", "nemotron-embed", "nemotron-super", "muse-glimmer"]


def fake_key():
    return "nv" + "api-" + "abcdefghijklmnop0123"      # assembled at runtime: no secret-shaped literal in the tree


def run(c):
    return asyncio.run(c)


async def fake_user(request: Request) -> dict:
    auth = request.headers.get("Authorization", "")
    user = TOKENS.get(auth[7:] if auth.startswith("Bearer ") else "")
    if not user:
        raise HTTPException(status_code=401, detail="Not authenticated")
    return dict(user)


class FakeRepo:
    async def count_collection(self, name):
        return 0


def H(token="admin-token"):
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture(autouse=True)
def clean(tmp_path, monkeypatch):
    for v in ("AI_STATE_BACKEND", "RENDER", "K_SERVICE", "AI_MONITOR_SCHEDULER", "VOCABIST_MAX_INSTANCES",
              "VOCABIST_MIN_INSTANCES", "MONITOR_DEFAULT_DAILY_TOKENS", "AI_TOKEN_BUDGET_MODEL_HEALTH_CHECK"):
        monkeypatch.delenv(v, raising=False)
    monkeypatch.setenv("ADMIN_EMAILS", "admin@example.com")
    monkeypatch.setenv("NVIDIA_API_KEY", fake_key())
    state_store.configure(str(tmp_path / "state"))
    state_backend.reset()
    state_store.invalidate_cache()
    budget.reset()
    health.breaker.reset()
    health.reset_shared_cache()
    monitor.monitor.__init__()
    yield
    state_backend.reset()
    state_store.invalidate_cache()
    state_store.configure()


@pytest.fixture
def client():
    app = FastAPI()
    admin_routes.install_ai_state_handlers(app)
    app.include_router(admin_routes.build_admin_router(FakeRepo(), fake_user))
    with TestClient(app) as c:
        yield c


class Http:
    """The NVIDIA HTTP layer: records (url, payload) and answers per URL suffix."""

    def __init__(self, answers):
        self.answers, self.calls = answers, []

    async def __call__(self, provider_self, url, payload, timeout):
        self.calls.append((url, payload))
        for suffix, ans in self.answers.items():
            if url.endswith(suffix):
                if isinstance(ans, tuple):
                    from ai.providers import nvidia
                    nvidia._raise_for_status(ans[0], ans[1], {})
                return ans
        raise AssertionError(f"unexpected URL {url}")


def patch_http(monkeypatch, answers):
    from ai.providers import nvidia
    h = Http(answers)
    monkeypatch.setattr(nvidia.NvidiaProvider, "_post_url", lambda self, url, payload, timeout: h(self, url, payload, timeout))
    return h


# =========================================================================== diagnostics and sanitisation
def test_error_line_round_trips_and_never_carries_a_credential():
    e = errors.ModelUnavailable("model not found on endpoint", http_status=404,
                                detail=f'{{"detail": "Function not found", "auth": "Bearer {fake_key()}"}}')
    line = diagnostics.error_text(e)
    assert line.startswith("model_unavailable HTTP 404: model not found on endpoint")
    assert fake_key() not in line and "nvapi-" not in line.lower() and len(line) <= 200
    assert diagnostics.parse_error(line)[:2] == ("model_unavailable", 404)
    e2 = errors.AuthError("NVIDIA auth failed", http_status=403, detail="Authorization: secretvalue123")
    assert "secretvalue123" not in diagnostics.error_text(e2)
    assert diagnostics.parse_error("an old free-text error") == (None, None, "an old free-text error")
    assert diagnostics.error_text(None) == ""


@pytest.mark.parametrize("code,http,availability", [
    ("model_unavailable", 404, diagnostics.UNAVAILABLE),
    ("model_unavailable", 410, diagnostics.UNAVAILABLE),
    ("model_unavailable", 422, diagnostics.REJECTED),
    ("bad_request", 400, diagnostics.REJECTED),
    ("auth_error", 403, diagnostics.CREDENTIALS),
    ("rate_limited", 429, diagnostics.LIMITED),
    ("malformed_output", None, diagnostics.OUTPUT),
    ("timeout", None, diagnostics.UNAVAILABLE),
    ("provider_server_error", 502, diagnostics.UNAVAILABLE),
])
def test_each_failure_gets_its_own_availability_and_explanation(code, http, availability):
    got, reason, _rec = diagnostics.classify(code, http)
    assert got == availability and reason


def test_bolt_view_names_the_exact_provider_failure_instead_of_a_generic_unavailable():
    spec = registry.get_model("nemotron-bolt")
    assert spec.model_id == "nvidia/nemotron-3.5-bolt-e4b" and not spec.retired and spec.routable
    for err, status, avail in (
            (errors.ModelUnavailable("model not found on endpoint", http_status=404), ModelStatus.UNAVAILABLE,
             diagnostics.UNAVAILABLE),
            (errors.MalformedOutput("model output is not valid JSON"), ModelStatus.DEGRADED, diagnostics.OUTPUT),
            (errors.RateLimited("NVIDIA rate limited", http_status=429), ModelStatus.DEGRADED, diagnostics.LIMITED)):
        cfg = {"nemotron-bolt": {"enabled": True, "status": "UNAVAILABLE", "failure_count": 3,
                                 "last_error": diagnostics.error_text(err)}}
        m = registry.merge_state(spec, cfg)
        assert m["status"] == status, err
        d = m["diagnosis"]
        assert d["available"] == avail and d["enabled"] and d["configured"] and not d["retired"]
        assert d["failure_count"] == 3 and d["reason"] and d["last_error_code"] == err.code


def test_gateway_records_the_structured_error_line(monkeypatch):
    import importlib
    gw = importlib.import_module("ai.gateway")
    seen = []

    async def upd(spec, *, success, latency_ms, error=""):
        seen.append(error)
    monkeypatch.setattr(gw.gateway, "_update_status", upd)
    run(gw.gateway._record(registry.get_model("nemotron-bolt"), success=False, latency_ms=5,
                           err=errors.BadRequest("bad request to NVIDIA", http_status=400, detail="unknown field x")))
    assert seen == ["bad_request HTTP 400: bad request to NVIDIA (unknown field x)"]


# =========================================================================== admin Ping uses the right endpoint
def test_rerank_ping_calls_the_reranking_endpoint_with_the_documented_payload(monkeypatch):
    import importlib
    gw = importlib.import_module("ai.gateway")
    h = patch_http(monkeypatch, {"/reranking": {"rankings": [{"index": 1, "logit": 2.0}, {"index": 0, "logit": 1.0}]},
                                 "/chat/completions": (404, "Function not found")})
    for key, model_id in (("nemotron-rerank-1b", "nvidia/nemotron-3.5-rerank-1b"),
                          ("nemotron-rerank-8b", "nvidia/nemotron-3.5-rerank-8b")):
        h.calls.clear()
        out = run(gw.gateway.ping(key))
        assert out["status"] == ModelStatus.AVAILABLE and out["method"] == "rerank", out
        (url, payload), = h.calls
        assert url == f"https://ai.api.nvidia.com/v1/retrieval/{model_id}/reranking"
        assert payload == {"model": model_id, "query": {"text": "health"},
                           "passages": [{"text": "a"}, {"text": "b"}], "truncate": "END"}
        assert not any(u.endswith("/chat/completions") for u, _ in h.calls)     # never a chat call


def test_ping_of_a_retired_model_never_calls_the_provider(monkeypatch):
    import importlib
    gw = importlib.import_module("ai.gateway")
    h = patch_http(monkeypatch, {})
    for key in RETIRED:
        out = run(gw.gateway.ping(key))
        assert out["error"] == "retired" and out["called_provider"] is False
    assert h.calls == []


def test_embed_8b_ping_reports_that_its_vectors_do_not_fit_the_store(monkeypatch):
    import importlib
    gw = importlib.import_module("ai.gateway")
    patch_http(monkeypatch, {"/embeddings": {"data": [{"embedding": [0.0] * 4096, "index": 0}], "model": "x"}})
    out = run(gw.gateway.ping("nemotron-embed-8b"))
    assert out["status"] == ModelStatus.AVAILABLE and out["dims"] == 4096 and out["store_dims"] == 2048
    assert out["compatible_with_store"] is False and "re-embedding" in out["note"]


def test_a_failed_ping_returns_a_precise_sanitised_diagnosis(monkeypatch):
    import importlib
    gw = importlib.import_module("ai.gateway")
    patch_http(monkeypatch, {"/chat/completions": (404, f"Function not found for account; key {fake_key()}")})
    out = run(gw.gateway.ping("nemotron-bolt"))
    assert out["status"] == ModelStatus.UNAVAILABLE and out["error"] == "model_unavailable"
    assert out["http_status"] == 404 and out["availability"] == diagnostics.UNAVAILABLE and out["recommendation"]
    assert fake_key() not in json.dumps(out)


def test_bolt_chat_request_shape_matches_the_api_reference(monkeypatch):
    import importlib
    gw = importlib.import_module("ai.gateway")
    h = patch_http(monkeypatch, {"/chat/completions": {"choices": [{"message": {"content": "ok"},
                                                                  "finish_reason": "stop"}],
                                                      "usage": {"total_tokens": 9}}})
    assert run(gw.gateway.ping("nemotron-bolt"))["status"] == ModelStatus.AVAILABLE
    (url, payload), = h.calls
    assert url == "https://integrate.api.nvidia.com/v1/chat/completions"
    assert payload["model"] == "nvidia/nemotron-3.5-bolt-e4b" and payload["stream"] is False
    assert payload["chat_template_kwargs"] == {"enable_thinking": False} and payload["max_tokens"] >= 1


# =========================================================================== retirement and Embed 8B safety
def test_retired_models_cannot_be_enabled_routed_monitored_or_resurrected(client):
    for key in RETIRED:
        spec = registry.get_model(key)
        assert spec.retired, key
        assert client.post(f"/api/admin/ai/models/{key}/toggle", json={"enabled": True}, headers=H()).status_code == 409
        assert not registry.is_enabled(spec, {key: {"enabled": True}})      # saved state cannot resurrect it
        assert not monitor.monitorable(spec)
    r = client.put("/api/admin/ai/routing", json={"task": Task.CLASSIFICATION, "chain": ["gpt-oss-20b"]}, headers=H())
    assert r.status_code == 400
    body = client.get("/api/admin/ai/models", headers=H()).json()
    retired = [m for m in body["models"] if m.get("retired")]
    assert sorted(m["key"] for m in retired) == sorted(RETIRED) and body["counts"]["retired"] == len(RETIRED)
    assert all(m["diagnosis"]["retired"] and m["diagnosis"]["retired_reason"] for m in retired)


def test_a_saved_override_with_a_retired_model_is_flagged_and_never_executed():
    cfg = {"routing": {Task.CLASSIFICATION: {"chain": ["gpt-oss-20b", "nemotron-bolt"], "enabled": True},
                       Task.AI_COACH: {"chain": ["kimi-k3"], "enabled": True}}, "models": {}}
    view = {r["task"]: r for r in router.routing_view(cfg)}
    assert view[Task.CLASSIFICATION]["retired_models"] == ["gpt-oss-20b"] and view[Task.CLASSIFICATION]["warnings"]
    assert any("no model in this chain" in w for w in view[Task.AI_COACH]["warnings"])
    assert [s.key for s in router.resolve_chain(Task.CLASSIFICATION, cfg)] == ["nemotron-bolt"]
    assert router.resolve_chain(Task.AI_COACH, cfg) == []                # no silent substitution


def test_embed_8b_stays_blocked_and_is_never_mixed_into_the_2048_store(client):
    spec = registry.get_model("nemotron-embed-8b")
    assert spec.embedding_dims == 4096 and spec.routing_blockers and "nemotron-embed-8b" not in registry.EMBEDDING_IDENTITIES
    assert registry.active_embedding_identity() == ("nemotron-embed-v2", "nvidia/nemotron-3.5-embed-1b", "v2", 2048)
    r = client.post("/api/admin/ai/models/nemotron-embed-8b/toggle", json={"enabled": True}, headers=H())
    assert r.status_code == 409 and "4096" in r.json()["detail"]
    assert router.validate_chain(Task.SEMANTIC_EMBEDDING, ["nemotron-embed-8b"])
    assert client.put("/api/admin/ai/routing", json={"task": Task.SEMANTIC_EMBEDDING, "chain": ["nemotron-embed-8b"]},
                      headers=H()).status_code == 400
    cfg = {"models": {"nemotron-embed-8b": {"enabled": True}}, "routing": {}}
    assert [s.key for s in router.resolve_chain(Task.SEMANTIC_EMBEDDING, cfg, "nemotron-embed-8b")] == ["nemotron-embed-v2"]


# =========================================================================== Auto-Pinger
@pytest.mark.parametrize("env,saved,effective", [
    ("", None, False), ("", False, False), ("", True, True),
    ("1", None, True), ("1", False, True), ("0", True, False), ("off", True, False),
])
def test_scheduler_switch_policy(monkeypatch, env, saved, effective):
    if env:
        monkeypatch.setenv("AI_MONITOR_SCHEDULER", env)
    mon = {} if saved is None else {"scheduler_enabled": saved}
    assert monitor.scheduler_enabled(mon) is effective


class StateDb:
    """In-memory stand-in for migration 029's settings, monitor, lease and budget functions."""

    calls = 0
    call_ms_total = 0.0

    def __init__(self):
        self.rows, self.leases, self.mon, self.now = {}, {}, {}, 1000.0

    async def probe(self):
        return {"schema_version": 29}

    async def settings_list(self, prefix=""):
        return [{"key": k, "value": v, "version": n, "updated_at": None, "updated_by": "x"}
                for k, (v, n) in sorted(self.rows.items()) if k.startswith(prefix or "")]

    async def setting_put(self, key, value, expected_version, actor, reason=None):
        cur = self.rows.get(key)
        if (cur[1] if cur else 0) != expected_version:
            raise state_backend.StateConflict(f"VOCABIST_SETTING_CONFLICT: {key}")
        self.rows[key] = (value, expected_version + 1)
        return expected_version + 1

    async def setting_delete(self, key, expected_version, actor, reason=None):
        cur = self.rows.get(key)
        if (cur[1] if cur else 0) != expected_version:
            raise state_backend.StateConflict(f"VOCABIST_SETTING_CONFLICT: {key}")
        self.rows.pop(key, None)
        return expected_version

    async def model_runtime_list(self):
        return []

    async def monitor_state_list(self):
        return dict(self.mon)

    async def monitor_state_save(self, records):
        self.mon.update(records)
        return len(records)

    async def lease_acquire(self, name, holder, ttl_s):
        cur = self.leases.get(name)
        if cur and cur[0] != holder and cur[1] > self.now:
            return False
        self.leases[name] = (holder, self.now + ttl_s)
        return True

    async def lease_release(self, name, holder):
        if self.leases.get(name, ("",))[0] == holder:
            del self.leases[name]
            return True
        return False

    async def lease_get(self, name):
        cur = self.leases.get(name)
        return {"holder": cur[0], "expires_at": "2030-01-01T00:00:00+00:00",
                "now": "2026-12-12T00:00:00+00:00"} if cur else None

    async def budget_status(self, day=None):
        return [{"task": "classification", "day": "2026-12-12", "reserved": 40, "consumed": 100, "open": 1,
                 "admin_value": {"daily_tokens": 1000, "enabled": True}, "admin_version": 3}]


def test_auto_pinger_is_off_by_default_and_holds_no_lease_until_switched_on(monkeypatch):
    db = StateDb()
    state_backend.configure(backend=db)
    ticks = []

    async def tick():
        ticks.append(1)
        return []
    m = monitor.Monitor()
    monkeypatch.setattr(m, "tick", tick)

    async def go():
        assert m.start() is True                          # database mode: the loop starts, armed but idle
        await asyncio.sleep(0.05)
        assert ticks == [] and monitor.SCHEDULER_LEASE not in db.leases and not m.active
        await state_store.set_monitor_settings({"scheduler_enabled": True}, actor="admin-1")
        assert await m._switched_on() and await m._hold_lease()
        assert db.leases[monitor.SCHEDULER_LEASE][0] == state_backend.instance_id()
        await state_store.set_monitor_settings({"scheduler_enabled": False}, actor="admin-1")
        assert not await m._switched_on()
        await m._give_up_lease()
        assert monitor.SCHEDULER_LEASE not in db.leases
        await m.stop()
    run(go())


def test_two_instances_never_lead_at_the_same_time(monkeypatch):
    db = StateDb()
    state_backend.configure(backend=db)
    run(state_store.set_monitor_settings({"scheduler_enabled": True}, actor="admin-1"))
    ids = iter(["instance-a", "instance-b"])
    a_id, b_id = next(ids), next(ids)

    async def go():
        monkeypatch.setattr(state_backend, "instance_id", lambda: a_id)
        a = monitor.Monitor()
        assert await a._hold_lease() is True
        monkeypatch.setattr(state_backend, "instance_id", lambda: b_id)
        b = monitor.Monitor()
        assert await b._hold_lease() is False             # a still holds an unexpired lease
        db.now += 61                                      # a crashed: its 60 s lease expires
        assert await b._hold_lease() is True
        monkeypatch.setattr(state_backend, "instance_id", lambda: a_id)
        assert await a._hold_lease() is False             # a comes back: b now leads
    run(go())


def test_environment_off_refuses_the_scheduler_even_when_switched_on(monkeypatch):
    db = StateDb()
    state_backend.configure(backend=db)
    run(state_store.set_monitor_settings({"scheduler_enabled": True}, actor="admin-1"))
    monkeypatch.setenv("AI_MONITOR_SCHEDULER", "0")
    m = monitor.Monitor()
    assert m.start() is False and "off" in m.refused_reason


def test_local_mode_still_needs_the_environment_variable():
    assert monitor.Monitor().start() is False             # no database lease locally: never from the admin switch


def test_a_stale_settings_copy_never_switches_the_pinger_on(monkeypatch):
    db = StateDb()
    state_backend.configure(backend=db)
    m = monitor.Monitor()

    async def stale():
        return {"monitor": {"scheduler_enabled": True}, "_stale": True}
    monkeypatch.setattr(state_store, "load_config", stale)
    assert run(m._switched_on()) is False


def test_definitive_failures_back_off_for_up_to_an_hour_transient_ones_for_five_minutes():
    rng = random.Random(1)
    gone = {"consecutive_failures": 10, "last_error_category": "endpoint_missing"}
    flaky = {"consecutive_failures": 10, "last_error_category": "timeout"}
    assert monitor.next_delay(60, gone, rng) > monitor.MAX_BACKOFF_S * 2
    assert monitor.next_delay(60, gone, rng) <= monitor.DEFINITIVE_BACKOFF_S * 1.1
    assert monitor.next_delay(60, flaky, rng) <= monitor.MAX_BACKOFF_S * 1.1


def test_monitor_settings_route_switches_the_pinger_with_admin_only_access(client, monkeypatch):
    db = StateDb()
    state_backend.configure(backend=db)
    p = "/api/admin/ai/monitor/settings"
    assert client.put(p, json={"scheduler_enabled": True}).status_code == 401
    assert client.put(p, json={"scheduler_enabled": True}, headers=H("student-token")).status_code == 403
    assert client.put(p, json={"scheduler_enabled": "maybe"}, headers=H()).status_code == 422
    r = client.put(p, json={"scheduler_enabled": True}, headers=H())
    assert r.status_code == 200
    body = r.json()
    assert body["settings"]["scheduler_enabled"] is True and body["scheduler"]["enabled"] is True
    assert body["scheduler"]["policy"] == "admin" and body["scheduler"]["explanation"]
    assert db.rows["monitor:global"][0]["scheduler_enabled"] is True
    assert all(not registry.get_model(m["model"]).retired for m in body["models"])      # retired never listed
    # a stale version is a conflict, never a silent overwrite
    r = client.put(p, json={"scheduler_enabled": False, "expected_version": 0}, headers=H())
    assert r.status_code == 409 and r.json()["detail"]["code"] == "ai_state_conflict"


def test_monitor_budget_still_pauses_probes_without_a_provider_call(monkeypatch):
    monkeypatch.setenv("AI_TOKEN_BUDGET_MODEL_HEALTH_CHECK", "10")       # less than one probe reservation (64)
    called = []

    async def probe(spec):
        called.append(spec.key)
        return monitor.ProbeResult(True, 1)
    monkeypatch.setattr(monitor, "run_probe", probe)
    rec = run(monitor.monitor.check_model("nemotron-bolt", "manual"))
    assert called == [] and "budget" in rec["paused_reason"]


# =========================================================================== AI Budgets API
def test_budgets_show_limit_source_used_reserved_remaining_version_scope_and_reset(client):
    db = StateDb()
    state_backend.configure(backend=db)
    body = client.get("/api/admin/ai/budgets", headers=H()).json()
    rows = {b["task"]: b for b in body["budgets"]}
    c = rows["classification"]
    assert (c["daily_limit"], c["source"], c["used_today"], c["reserved_now"], c["remaining"], c["version"],
            c["open_reservations"], c["editable"]) == (1000, "admin", 100, 40, 860, 3, 1, True)
    mon = rows["model_health_check"]
    assert mon["editable"] is False and mon["source"] == "default" and mon["daily_limit"] == 300_000
    assert body["shared"] is True and body["scope"].startswith("Shared") and body["resets_at"].endswith("+00:00")
    assert "T00:00:00" in body["resets_at"]


def test_budget_update_needs_admin_and_rejects_a_stale_version(client):
    db = StateDb()
    state_backend.configure(backend=db)
    body = {"task": "classification", "daily_tokens": 5000, "enabled": True, "expected_version": 0}
    assert client.put("/api/admin/ai/budgets", json=body).status_code == 401
    assert client.put("/api/admin/ai/budgets", json=body, headers=H("student-token")).status_code == 403
    db.rows["budget:classification"] = ({"daily_tokens": 1000, "enabled": True}, 3)   # someone saved meanwhile
    r = client.put("/api/admin/ai/budgets", json=body, headers=H())
    assert r.status_code == 409 and r.json()["detail"]["code"] == "ai_state_conflict"
    assert db.rows["budget:classification"][0]["daily_tokens"] == 1000                 # not overwritten
    r = client.put("/api/admin/ai/budgets", json=dict(body, expected_version=3), headers=H())
    assert r.status_code == 200 and db.rows["budget:classification"] == ({"daily_tokens": 5000, "enabled": True}, 4)
    bad = client.put("/api/admin/ai/budgets", json=dict(body, task="model_health_check", expected_version=0), headers=H())
    assert bad.status_code == 400                                                       # not admin-settable


def test_budget_screen_gets_503_during_a_database_outage(client):
    class Down(StateDb):
        async def settings_list(self, prefix=""):
            raise state_backend.StateUnavailable("AI state database error (ConnectionError)")
        budget_status = settings_list

        async def setting_put(self, *a, **k):
            raise state_backend.StateUnavailable("AI state database error (ConnectionError)")
    state_backend.configure(backend=Down())
    for method, path, kw in (("get", "/api/admin/ai/budgets", {}),
                             ("put", "/api/admin/ai/budgets", {"json": {"task": "classification", "daily_tokens": 5,
                                                                         "expected_version": 0}})):
        r = getattr(client, method)(path, headers=H(), **kw)
        assert r.status_code == 503 and r.json()["detail"]["code"] == "ai_state_unavailable", path


def test_an_unsupported_topology_refuses_the_admin_scheduler_quietly(monkeypatch, caplog):
    import logging
    state_backend.configure(backend=StateDb())
    monkeypatch.setenv("K_SERVICE", "vocabist-api")             # Cloud Run without a declared single instance
    m = monitor.Monitor()
    with caplog.at_level(logging.INFO, logger="vocabist.ai.monitor"):
        assert m.start() is False
    assert m.refused_reason and "single instance" in m.refused_reason
    assert not [r for r in caplog.records if r.levelno >= logging.ERROR]
    monkeypatch.setenv("AI_MONITOR_SCHEDULER", "1")             # asked for by the environment: an error, as before
    with caplog.at_level(logging.INFO, logger="vocabist.ai.monitor"):
        assert monitor.Monitor().start() is False
    assert [r for r in caplog.records if r.levelno >= logging.ERROR]
