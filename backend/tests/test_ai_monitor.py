"""AI model health monitor: status transitions, probe classification and redaction, scheduling, budgets,
usage separation, retention, locking and the admin API. No network and no credentials: the provider call is
replaced with a fake, so these tests prove the monitor's logic, not any live model."""
import asyncio
import json
import os
import random
import sys
import time
from datetime import datetime, timedelta, timezone

BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BACKEND)

import pytest  # noqa: E402
from fastapi import FastAPI, HTTPException, Request  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import admin_routes  # noqa: E402
from ai import budget, errors, health, monitor, registry, state_store, usage  # noqa: E402
from ai.monitor import HealthStatus as S, ProbeResult, transition  # noqa: E402

SECRET = "nvapi-test-secret-value-1234567890"
T0 = "2026-12-10T12:00:00+00:00"


def run(coro):
    return asyncio.run(coro)


def ok(ms=500):
    return ProbeResult(True, ms)


def bad(cat, ms=100, http=None, ra=None):
    return ProbeResult(False, ms, category=cat, http_status=http, error=f"{cat}: x", retry_after=ra)


def seq(results, **kw):
    rec = None
    for r in results:
        rec = transition(rec, r, T0, threshold=3, recover=2, slow_ms=10000, **kw)
    return rec


@pytest.fixture(autouse=True)
def state(tmp_path, monkeypatch):
    state_store.configure(str(tmp_path / "state"))
    os.makedirs(str(tmp_path / "state"), exist_ok=True)
    for k in ("AI_MONITOR_SCHEDULER", "MONITOR_DEFAULT_DAILY_TOKENS", "AI_TOKEN_BUDGET_MODEL_HEALTH_CHECK"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("NVIDIA_API_KEY", SECRET)
    usage.reset() if hasattr(usage, "reset") else None
    monitor.monitor.__init__()
    yield
    state_store.configure()


# ----------------------------------------------------------------------------- transitions
def test_first_success_is_available():
    assert seq([ok()])["status"] == S.AVAILABLE


def test_slow_success_is_degraded_not_available():
    assert seq([ok(12000)])["status"] == S.DEGRADED


def test_one_transient_failure_is_degraded_never_unavailable():
    for cat in ("timeout", "connection", "server_error", "overloaded", "malformed_output", "unsupported_request"):
        rec = seq([ok(), bad(cat)])
        assert rec["status"] == S.DEGRADED, cat
        assert rec["consecutive_failures"] == 1


def test_three_consecutive_transient_failures_make_it_unavailable():
    assert seq([bad("timeout")] * 2)["status"] == S.DEGRADED
    assert seq([bad("timeout")] * 3)["status"] == S.UNAVAILABLE


def test_a_success_between_failures_resets_the_count():
    rec = seq([bad("timeout"), bad("timeout"), ok(), bad("timeout")])
    assert rec["status"] == S.DEGRADED and rec["consecutive_failures"] == 1


@pytest.mark.parametrize("cat,status", [("rate_limited", S.RATE_LIMITED), ("auth_error", S.AUTH_ERROR),
                                        ("configuration_error", S.CONFIGURATION_ERROR),
                                        ("endpoint_missing", S.UNAVAILABLE)])
def test_definitive_failures_decide_at_once(cat, status):
    assert seq([ok(), bad(cat)])["status"] == status


def test_auth_error_is_distinct_from_unavailable():
    assert seq([bad("auth_error")])["status"] != seq([bad("timeout")] * 3)["status"]


def test_recovery_needs_consecutive_successes():
    rec = seq([bad("timeout")] * 3)
    assert rec["status"] == S.UNAVAILABLE
    rec = transition(rec, ok(), T0, threshold=3, recover=2, slow_ms=10000)
    assert rec["status"] == S.DEGRADED and rec["last_error_category"] == "recovering"
    rec = transition(rec, ok(), T0, threshold=3, recover=2, slow_ms=10000)
    assert rec["status"] == S.AVAILABLE and rec["consecutive_failures"] == 0 and rec["last_error"] == ""


def test_recovery_from_rate_limit_and_auth():
    for cat in ("rate_limited", "auth_error"):
        rec = seq([bad(cat), ok(), ok()])
        assert rec["status"] == S.AVAILABLE, cat


def test_failure_during_recovery_restarts_it():
    rec = seq([bad("timeout")] * 3 + [ok(), bad("timeout"), ok()])
    assert rec["status"] == S.DEGRADED


def test_last_success_and_failure_are_kept_and_utc():
    rec = seq([ok(), bad("timeout")])
    assert rec["last_success"] == T0 and rec["last_failure"] == T0
    assert datetime.fromisoformat(rec["last_checked"]).utcoffset() == timedelta(0)
    assert monitor.utc_now().endswith("+00:00")


def test_status_since_changes_only_on_change():
    a = transition(None, ok(), "2026-01-01T00:00:00+00:00")
    b = transition(a, ok(), "2026-01-01T00:01:00+00:00")
    assert b["status_since"] == "2026-01-01T00:00:00+00:00"
    c = transition(b, bad("auth_error"), "2026-01-01T00:02:00+00:00")
    assert c["status_since"] == "2026-01-01T00:02:00+00:00" and c["previous_status"] == S.AVAILABLE


# ----------------------------------------------------------------------------- classify / sanitize
def test_classify_maps_gateway_errors():
    assert monitor.classify(errors.RateLimited("x"))[0] == "rate_limited"
    assert monitor.classify(errors.AuthError("x"))[1] == S.AUTH_ERROR
    assert monitor.classify(errors.ConfigurationError("x"))[1] == S.CONFIGURATION_ERROR
    assert monitor.classify(errors.TimeoutError_("x")) == ("timeout", None)
    assert monitor.classify(errors.ConnectionError_("x")) == ("connection", None)
    assert monitor.classify(errors.ProviderServerError("x", http_status=503)) == ("overloaded", None)
    assert monitor.classify(errors.ProviderServerError("x", http_status=500)) == ("server_error", None)
    assert monitor.classify(errors.ModelUnavailable("x", http_status=404)) == ("endpoint_missing", S.UNAVAILABLE)
    assert monitor.classify(errors.ModelUnavailable("x", http_status=422))[1] is None
    assert monitor.classify(errors.BadRequest("x"))[0] == "unsupported_request"
    assert monitor.classify(RuntimeError("boom")) == ("internal_error", None)


def test_sanitize_removes_keys_and_is_short():
    e = errors.ProviderServerError(f"upstream said Bearer {SECRET}\nnvapi-abcdefghijklmnopqrstuvwxyz0123 " + "x" * 400)
    out = monitor.sanitize("server_error", e)
    assert SECRET not in out and "nvapi-abcdefghij" not in out
    assert "\n" not in out and len(out) <= 160


# ----------------------------------------------------------------------------- probe
class FakeProvider:
    def __init__(self, behaviour):
        self.behaviour = behaviour
        self.calls = []

    async def chat(self, spec, messages, **kw):
        self.calls.append(("chat", spec.key, kw, spec.min_output_tokens, spec.timeout_s))
        return await self._go()

    async def embed(self, spec, inputs, input_type="passage"):
        self.calls.append(("embed", spec.key, inputs))
        r = await self._go()
        return {"vectors": [[0.0] * (spec.embedding_dims or 3)], "usage": {"total_tokens": 4}, "served_model": "m"}

    async def speech(self, spec, text, **kw):
        self.calls.append(("speech", spec.key, text))
        await self._go()
        return {"audio": b""}

    async def rerank(self, spec, query, passages):
        self.calls.append(("rerank", spec.key, passages))
        await self._go()
        return {"rankings": [], "usage": {"total_tokens": 7}}

    async def _go(self):
        if isinstance(self.behaviour, BaseException):
            raise self.behaviour
        return {"text": "ok", "usage": {"prompt_tokens": 9, "completion_tokens": 2, "total_tokens": 11},
                "served_model": "served"}


def patch_provider(monkeypatch, behaviour):
    p = FakeProvider(behaviour)
    monkeypatch.setattr(monitor, "get_provider", lambda name: p)
    return p


def test_chat_probe_is_minimal_and_ignores_the_generation_floor(monkeypatch):
    p = patch_provider(monkeypatch, None)
    spec = registry.get_model("inkling-2-mini")
    assert spec.min_output_tokens == 6000
    res = run(monitor.run_probe(spec))
    kind, key, kw, floor, timeout = p.calls[0]
    assert res.ok and kind == "chat" and kw["max_tokens"] == monitor.PROBE_MAX_TOKENS == 24
    assert floor is None and timeout <= monitor.probe_timeout_s()
    assert spec.min_output_tokens == 6000                       # the registry spec itself is untouched
    assert res.tokens["total"] == 11 and not res.tokens.get("estimated")


def test_probe_never_sends_vocabulary_prompts(monkeypatch):
    seen = []

    class P(FakeProvider):
        async def chat(self, spec, messages, **kw):
            seen.append(json.dumps(messages))
            return await super().chat(spec, messages, **kw)
    monkeypatch.setattr(monitor, "get_provider", lambda n: P(None))
    for s in registry.all_models():
        if monitor.monitorable(s) and s.has("chat"):
            run(monitor.run_probe(s))
    assert seen and all(len(x) < 120 for x in seen)


def test_probe_uses_the_cheapest_shape_per_capability(monkeypatch):
    p = patch_provider(monkeypatch, None)
    embed = next(s for s in registry.all_models() if monitor.monitorable(s) and s.has("embedding"))
    run(monitor.run_probe(embed))
    assert p.calls[-1][0] == "embed" and p.calls[-1][2] == ["health check"]
    speech = [s for s in registry.all_models() if monitor.monitorable(s) and s.has("speech")]
    for s in speech:
        run(monitor.run_probe(s))
        assert p.calls[-1][0] == "speech" and p.calls[-1][2] == "ok"


def test_embedding_probe_with_wrong_dimension_fails(monkeypatch):
    class P(FakeProvider):
        async def embed(self, spec, inputs, input_type="passage"):
            return {"vectors": [[0.0] * 3], "usage": {}}
    monkeypatch.setattr(monitor, "get_provider", lambda n: P(None))
    embed = next(s for s in registry.all_models() if monitor.monitorable(s) and s.has("embedding") and s.embedding_dims)
    res = run(monitor.run_probe(embed))
    assert not res.ok and res.category == "malformed_output"


def test_probe_failure_is_classified_and_sanitized(monkeypatch):
    patch_provider(monkeypatch, errors.RateLimited(f"slow down {SECRET}", retry_after=42, http_status=429))
    res = run(monitor.run_probe(registry.get_model("nemotron-bolt")))
    assert not res.ok and res.category == "rate_limited" and res.http_status == 429 and res.retry_after == 42
    assert SECRET not in res.error


def test_unexpected_exception_is_contained(monkeypatch):
    patch_provider(monkeypatch, ValueError("boom"))
    res = run(monitor.run_probe(registry.get_model("nemotron-bolt")))
    assert not res.ok and res.category == "internal_error"


# ----------------------------------------------------------------------------- check_model
def use_probe(monkeypatch, results):
    calls = []
    it = iter(results)

    async def fake(spec):
        calls.append(spec.key)
        r = next(it)
        r.tokens = r.tokens or {"total": 11, "prompt": 9, "completion": 2, "estimated": False}
        return r
    monkeypatch.setattr(monitor, "run_probe", fake)
    return calls


def test_check_model_records_state_history_and_usage(monkeypatch):
    use_probe(monkeypatch, [ok(400)])
    rec = run(monitor.monitor.check_model("nemotron-bolt", "manual"))
    assert rec["status"] == S.AVAILABLE
    hist = run(state_store.read_health("nemotron-bolt", 10))
    assert hist[0]["status"] == S.AVAILABLE and hist[0]["source"] == "manual" and hist[0]["tokens_total"] == 11
    for f in ("ts", "model", "provider", "status", "latency_ms", "http_status", "error_category", "error",
              "consecutive_failures", "method", "tokens_total"):
        assert f in hist[0]
    assert run(state_store.load_monitor_state())["models"]["nemotron-bolt"]["status"] == S.AVAILABLE


def test_monitor_tokens_are_counted_in_their_own_budget_not_normal_usage(monkeypatch):
    use_probe(monkeypatch, [ok()])
    budget.reset()
    run(budget._seed())
    run(monitor.monitor.check_model("nemotron-bolt"))
    agg = run(usage.aggregate())
    assert agg["monitoring"]["probes"] == 1
    assert monitor.MONITOR_TASK not in json.dumps(agg["by_task_detail"])
    assert budget._c.used.get(monitor.MONITOR_TASK) == 11


def test_budget_spent_pauses_without_a_provider_call_and_keeps_status(monkeypatch):
    calls = use_probe(monkeypatch, [ok(), ok()])
    run(monitor.monitor.check_model("nemotron-bolt"))
    monkeypatch.setenv("MONITOR_DEFAULT_DAILY_TOKENS", "1000")
    run(state_store.set_budget(monitor.MONITOR_TASK, 5, True))
    budget.reset()
    run(budget._seed())
    budget._c.used[monitor.MONITOR_TASK] = 99
    rec = run(monitor.monitor.check_model("nemotron-bolt"))
    assert calls == ["nemotron-bolt"]                      # the second check made no probe
    assert rec["status"] == S.AVAILABLE and "budget" in rec["paused_reason"]
    assert run(state_store.read_health("nemotron-bolt", 1))[0]["skipped"] == "budget_exhausted"


def test_check_rejects_retired_unknown_and_overlap(monkeypatch):
    use_probe(monkeypatch, [ok()])
    retired = next(s for s in registry.all_models() if s.retired)
    for k in (retired.key, "nope"):
        with pytest.raises(monitor.MonitorError):
            run(monitor.monitor.check_model(k))

    async def overlap():
        monitor.monitor._inflight.add("nemotron-bolt")
        with pytest.raises(monitor.AlreadyRunning):
            await monitor.monitor.check_model("nemotron-bolt")
    run(overlap())


def test_monitor_never_touches_breaker_or_routing(monkeypatch):
    use_probe(monkeypatch, [bad("timeout")] * 5)
    cfg_before = json.dumps(run(state_store.load_config()).get("routing"), sort_keys=True)
    for _ in range(5):
        run(monitor.monitor.check_model("nemotron-bolt"))
    assert health.breaker.snapshot() == [] or all(c["state"] == "closed" for c in health.breaker.snapshot())
    assert json.dumps(run(state_store.load_config()).get("routing"), sort_keys=True) == cfg_before


# ----------------------------------------------------------------------------- manual checks
def test_manual_check_rate_limits_per_model_and_overall(monkeypatch):
    use_probe(monkeypatch, [ok()] * 50)
    run(monitor.monitor.manual_check("nemotron-bolt"))
    with pytest.raises(monitor.ManualRateLimited) as ei:
        run(monitor.monitor.manual_check("nemotron-bolt"))
    assert 0 < ei.value.retry_in_s <= 5
    m = monitor.Monitor()
    keys = [s.key for s in registry.all_models() if monitor.monitorable(s)]
    for i in range(20):
        m._check_manual_allowed(keys[i % len(keys)] + str(i))
    with pytest.raises(monitor.ManualRateLimited):
        m._check_manual_allowed("another")


# ----------------------------------------------------------------------------- delays
def test_next_delay_jitter_backoff_and_retry_after():
    rng = random.Random(1)
    for _ in range(200):
        d = monitor.next_delay(60, {"consecutive_failures": 0}, rng)
        assert 54 <= d <= 66
    assert monitor.next_delay(60, {"consecutive_failures": 3}, random.Random(2)) >= 60 * 4 * 0.9
    assert monitor.next_delay(60, {"consecutive_failures": 12}, random.Random(3)) <= monitor.MAX_BACKOFF_S * 1.1
    until = (datetime.now(timezone.utc) + timedelta(seconds=200)).isoformat()
    assert monitor.next_delay(30, {"consecutive_failures": 1, "retry_after_until": until}, random.Random(4)) >= 190
    assert monitor.next_delay(30, {"consecutive_failures": 0}, random.Random(5)) >= 1


def test_retry_after_from_a_429_sets_the_next_due_time(monkeypatch):
    use_probe(monkeypatch, [bad("rate_limited", http=429, ra=120)])
    t = time.time()
    rec = run(monitor.monitor.check_model("nemotron-bolt"))
    assert rec["status"] == S.RATE_LIMITED and rec["next_due_ts"] >= t + 115


# ----------------------------------------------------------------------------- settings
def first_monitored():
    return [s.key for s in registry.all_models() if monitor.monitorable(s)]


def test_default_settings_monitor_active_models_only():
    mon = monitor.resolved_settings(None, {})
    for spec in registry.all_models():
        if spec.retired or spec.routing_blockers:
            assert spec.key not in mon["models"]
        elif spec.experimental:
            assert mon["models"][spec.key]["enabled"] is False
    assert mon["enabled"] is True and mon["default_interval_s"] == 60
    assert registry.get_model("nemotron-ultra").experimental
    assert mon["models"]["nemotron-ultra"]["enabled"] is False


def test_settings_validation():
    with pytest.raises(monitor.MonitorError):
        run(monitor.update_settings(global_patch={"default_interval_s": 45}))
    with pytest.raises(monitor.MonitorError):
        run(monitor.update_settings(model="nope", model_patch={"enabled": True}))
    retired = next(s for s in registry.all_models() if s.retired)
    with pytest.raises(monitor.MonitorError):
        run(monitor.update_settings(model=retired.key, model_patch={"enabled": True}))
    with pytest.raises(monitor.MonitorError):
        run(monitor.update_settings(model="nemotron-bolt", model_patch={"interval_s": 10}))
    out = run(monitor.update_settings(model="nemotron-bolt", model_patch={"interval_s": 300, "enabled": False}))
    assert out["models"]["nemotron-bolt"] == {"enabled": False, "interval_s": 300, "customised": True}


def test_at_most_three_models_at_30_seconds():
    keys = [k for k in first_monitored()][:4]
    for k in keys[:3]:
        run(monitor.update_settings(model=k, model_patch={"enabled": True, "interval_s": 30}))
    with pytest.raises(monitor.MonitorError):
        run(monitor.update_settings(model=keys[3], model_patch={"enabled": True, "interval_s": 30}))
    run(monitor.update_settings(model=keys[3], model_patch={"enabled": True, "interval_s": 60}))


def test_global_disable_stops_scheduling(monkeypatch):
    run(monitor.update_settings(global_patch={"enabled": False}))
    assert run(monitor.monitor.tick()) == []


# ----------------------------------------------------------------------------- scheduler
def test_tick_spreads_first_checks_then_runs_due_models_once(monkeypatch):
    calls = use_probe(monkeypatch, [ok()] * 40)

    async def go():
        assert await monitor.monitor.tick() == []                 # first sight: only schedules
        state = await state_store.load_monitor_state()
        for rec in state["models"].values():
            rec["next_due_ts"] = time.time() - 1
        await state_store.save_monitor_state(state)
        started = await monitor.monitor.tick()
        assert started and len(started) == len(set(started))
        await asyncio.sleep(0.2)
        again = await monitor.monitor.tick()                       # next_due moved forward by the checks
        assert not set(again) & set(started)
        return started
    started = run(go())
    assert sorted(calls) == sorted(started)


def test_tick_does_not_start_a_model_that_is_in_flight():
    async def go():
        await monitor.monitor.tick()
        state = await state_store.load_monitor_state()
        for rec in state["models"].values():
            rec["next_due_ts"] = time.time() - 1
        await state_store.save_monitor_state(state)
        monitor.monitor._inflight.add("nemotron-bolt")
        monitor.monitor._scheduled = lambda k, p: asyncio.sleep(0)
        return await monitor.monitor.tick()
    assert "nemotron-bolt" not in run(go())


def test_scheduler_only_starts_when_requested(monkeypatch):
    async def go():
        assert monitor.monitor.start() is False
        monkeypatch.setenv("AI_MONITOR_SCHEDULER", "1")
        started = monitor.monitor.start()
        assert started and monitor.monitor.lock_held
        await monitor.monitor.stop()
        assert not monitor.monitor.lock_held
    run(go())


def test_file_lock_stops_a_second_scheduler(monkeypatch):
    pytest.importorskip("fcntl")
    monkeypatch.setenv("AI_MONITOR_SCHEDULER", "1")

    async def go():
        first, second = monitor.Monitor(), monitor.Monitor()
        assert first.start() is True
        assert second.start() is False and not second.lock_held
        await first.stop()
        assert second.start() is True
        await second.stop()
    run(go())


def test_one_failing_check_does_not_stop_others(monkeypatch):
    async def boom(key, source="scheduled"):
        raise RuntimeError("x")
    monkeypatch.setattr(monitor.monitor, "check_model", boom)
    run(monitor.monitor._scheduled("nemotron-bolt", "nvidia"))      # must not raise


# ----------------------------------------------------------------------------- retention
def test_history_retention_by_age_and_count():
    async def go():
        now = datetime.now(timezone.utc)
        for i in reversed(range(30)):
            await state_store.append_health({"ts": (now - timedelta(minutes=i)).isoformat(), "model": "a"})
        await state_store.append_health({"ts": (now - timedelta(days=30)).isoformat(), "model": "b"})
        removed = await state_store.prune_health(10, (now - timedelta(days=7)).isoformat())
        return removed, await state_store.read_health("a", 100), await state_store.read_health("b", 100)
    removed, a, b = run(go())
    assert len(a) == 10 and b == [] and removed == 21
    assert a[0]["ts"] > a[-1]["ts"]                                   # newest first


def test_usage_aggregate_has_monitoring_block_and_excludes_it_from_normal_stats():
    async def go():
        await usage.record(task=monitor.MONITOR_TASK, provider="nvidia", model="nemotron-bolt", success=True,
                           latency_ms=1, tokens={"prompt": 5, "completion": 5, "total": 10, "estimated": False})
        await usage.record(task="vocabulary_generation", provider="nvidia", model="nemotron-bolt", success=True,
                           latency_ms=1, tokens={"prompt": 50, "completion": 50, "total": 100, "estimated": False})
        return await usage.aggregate()
    agg = run(go())
    assert agg["monitoring"]["probes"] == 1 and agg["monitoring"]["tokens_reported"] in (0, 10)
    assert agg["by_task_detail"].get("vocabulary_generation")
    normal = {k: v for k, v in agg.items() if k != "monitoring"}
    assert monitor.MONITOR_TASK not in json.dumps(normal)


# ----------------------------------------------------------------------------- breaker fix
def test_half_open_probe_slot_is_released_if_the_probe_never_reports():
    now = [0.0]
    b = health.CircuitBreaker(threshold=2, cooldown_s=10, clock=lambda: now[0], enabled=True)
    err = errors.ProviderServerError("x")
    b.record_failure("m", err)
    b.record_failure("m", err)
    assert not b.allow("m")
    now[0] = 11
    assert b.allow("m") is True            # the half-open probe takes the slot
    assert b.allow("m") is False           # nobody else while it runs
    now[0] = 22                            # it never reported: the slot must not stay stuck
    assert b.allow("m") is True


# ----------------------------------------------------------------------------- admin API
ADMIN = {"user_id": "admin-1", "email": "Admin@Example.com"}
TOKENS = {"admin-token": ADMIN, "student-token": {"user_id": "s1", "email": "s@example.com"}}


async def fake_user(request: Request) -> dict:
    auth = request.headers.get("Authorization", "")
    u = TOKENS.get(auth[7:] if auth.startswith("Bearer ") else "")
    if not u:
        raise HTTPException(status_code=401, detail="Not authenticated")
    return dict(u)


class FakeRepo:
    async def count_collection(self, name):
        return 0


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("ADMIN_EMAILS", "admin@example.com")
    app = FastAPI()
    app.include_router(admin_routes.build_admin_router(FakeRepo(), fake_user))
    with TestClient(app) as c:
        yield c


A = {"Authorization": "Bearer admin-token"}
U = {"Authorization": "Bearer student-token"}
ENDPOINTS = [("get", "/api/admin/ai/monitor", None), ("get", "/api/admin/ai/monitor/history", None),
             ("post", "/api/admin/ai/monitor/nemotron-bolt/check", None),
             ("put", "/api/admin/ai/monitor/settings", {"enabled": True}),
             ("put", "/api/admin/ai/monitor/nemotron-bolt", {"enabled": True})]


@pytest.mark.parametrize("method,path,body", ENDPOINTS)
def test_monitor_endpoints_require_admin(client, method, path, body):
    assert client.request(method.upper(), path, json=body).status_code == 401
    assert client.request(method.upper(), path, json=body, headers=U).status_code in (401, 403)


def test_overview_shape_and_no_secrets(client):
    r = client.get("/api/admin/ai/monitor", headers=A)
    assert r.status_code == 200
    d = r.json()
    assert d["settings"]["intervals"] == [30, 60, 300] and set(d["statuses"]) >= {"AVAILABLE", "UNKNOWN"}
    row = next(m for m in d["models"] if m["model"] == "nemotron-bolt")
    for f in ("status", "last_checked", "latency_ms", "consecutive_failures", "error", "last_success",
              "monitoring_enabled", "interval_s"):
        assert f in row
    assert row["status"] == "UNKNOWN"
    assert SECRET not in r.text and "api_key" not in r.text.lower()
    assert all(m["model"] != next(s.key for s in registry.all_models() if s.retired) for m in d["models"])


def test_check_now_updates_overview_and_history(client, monkeypatch):
    use_probe(monkeypatch, [ok(250)])
    r = client.post("/api/admin/ai/monitor/nemotron-bolt/check", headers=A)
    assert r.status_code == 200 and r.json()["status"] == "AVAILABLE"
    row = next(m for m in client.get("/api/admin/ai/monitor", headers=A).json()["models"]
               if m["model"] == "nemotron-bolt")
    assert row["status"] == "AVAILABLE" and row["latency_ms"] == 250
    h = client.get("/api/admin/ai/monitor/history?model=nemotron-bolt&limit=5", headers=A).json()["history"]
    assert len(h) == 1 and h[0]["source"] == "manual"


def test_check_now_errors(client, monkeypatch):
    use_probe(monkeypatch, [ok()] * 3)
    assert client.post("/api/admin/ai/monitor/nope/check", headers=A).status_code == 404
    retired = next(s.key for s in registry.all_models() if s.retired)
    assert client.post(f"/api/admin/ai/monitor/{retired}/check", headers=A).status_code == 400
    assert client.post("/api/admin/ai/monitor/nemotron-bolt/check", headers=A).status_code == 200
    r = client.post("/api/admin/ai/monitor/nemotron-bolt/check", headers=A)
    assert r.status_code == 429 and int(r.headers["Retry-After"]) >= 1
    monitor.monitor._inflight.add("nemotron-lightning")
    assert client.post("/api/admin/ai/monitor/nemotron-lightning/check", headers=A).status_code == 409


def test_settings_endpoints_validate_and_audit(client, caplog):
    import logging
    caplog.set_level(logging.INFO, logger="vocabist.admin")
    assert client.put("/api/admin/ai/monitor/settings", json={"default_interval_s": 45}, headers=A).status_code == 400
    assert client.put("/api/admin/ai/monitor/settings", json={}, headers=A).status_code == 400
    assert client.put("/api/admin/ai/monitor/settings", json={"bogus": 1}, headers=A).status_code == 422
    assert client.put("/api/admin/ai/monitor/settings", json={"default_interval_s": 300}, headers=A).status_code == 200
    assert client.put("/api/admin/ai/monitor/nope", json={"enabled": True}, headers=A).status_code == 404
    assert client.put("/api/admin/ai/monitor/nemotron-bolt", json={"interval_s": 7}, headers=A).status_code == 400
    r = client.put("/api/admin/ai/monitor/nemotron-bolt", json={"enabled": False, "interval_s": 30, "reason": "test: protected model change"}, headers=A)
    assert r.status_code == 200
    row = next(m for m in r.json()["models"] if m["model"] == "nemotron-bolt")
    assert row["monitoring_enabled"] is False and row["interval_s"] == 30
    assert "ai monitor settings changed" in caplog.text and "admin-1" in caplog.text


def test_history_validation(client):
    assert client.get("/api/admin/ai/monitor/history?model=nope", headers=A).status_code == 404
    assert client.get("/api/admin/ai/monitor/history?limit=501", headers=A).status_code == 422
    assert client.get("/api/admin/ai/monitor/history?limit=0", headers=A).status_code == 422
    assert client.get("/api/admin/ai/monitor/history", headers=A).json()["history"] == []


def test_health_and_budgets_state_their_per_instance_scope(client):
    for p in ("/api/admin/ai/health", "/api/admin/ai/budgets"):
        assert "Per instance" in client.get(p, headers=A).json()["scope"]


def test_the_monitor_cannot_touch_vocabulary_or_generation_jobs():
    """Static guarantee: the module imports no repository, job store, ingest or generation code and calls no word writer."""
    src = open(os.path.join(BACKEND, "ai", "monitor.py"), encoding="utf-8").read()
    for forbidden in ("insert_word", "upsert_word", "update_word", "ingest_word", "ai_job_", "create_generation_job",
                      "from . import jobs", "import jobs", "vocab_generation", "content_ingest", "set_routing", "update_model_state"):
        assert forbidden not in src, forbidden
    assert "state_store.set_monitor_settings" in src            # its only configuration write
