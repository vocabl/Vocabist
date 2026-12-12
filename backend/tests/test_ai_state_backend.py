"""H-1 state backend without a database server (MOCKED): mode selection, fail-closed behaviour, error mapping,
the settings cache, malformed rows, the ledger outcome table, local reservations and the admin error mapping.
The same behaviour against real PostgreSQL is in tests/test_pg_ai_operational_state.py (CI)."""
import asyncio
import json
import os
import sys

BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BACKEND)

import pytest  # noqa: E402

from ai import budget, errors, state_backend, state_store  # noqa: E402


def run(c):
    return asyncio.run(c)


@pytest.fixture(autouse=True)
def clean(tmp_path, monkeypatch):
    for v in ("AI_STATE_BACKEND", "RENDER", "K_SERVICE"):
        monkeypatch.delenv(v, raising=False)
    state_store.configure(str(tmp_path / "state"))
    state_backend.reset()
    state_store.invalidate_cache()
    budget.reset()
    yield
    state_backend.reset()
    state_store.invalidate_cache()
    state_store.configure()


class Repo:
    def __init__(self, behaviour="ok"):
        self.behaviour = behaviour
        self.calls = []

    async def ai_state_rpc(self, fn, args):
        self.calls.append(fn)
        if self.behaviour == "down":
            raise ConnectionError("network unreachable")
        if self.behaviour == "missing":
            e = Exception("Could not find the function public.ai_state_probe")
            e.code = "PGRST202"
            raise e
        if fn == "ai_state_probe":
            return [{"o_schema_version": 29, "o_now": "2026-12-12T00:00:00+00:00", "o_day": "2026-12-12"}]
        if fn == "ai_settings_list":
            return [{"o_key": "routing:classification", "o_value": {"chain": ["nemotron-bolt"], "enabled": True},
                     "o_version": 3, "o_updated_at": "2026-12-12T00:00:00+00:00", "o_updated_by": "admin-1"},
                    {"o_key": "routing:translation", "o_value": {"chain": "not-a-list"}, "o_version": 1,
                     "o_updated_at": None, "o_updated_by": "x"},
                    {"o_key": "budget:classification", "o_value": {"daily_tokens": "lots"}, "o_version": 1,
                     "o_updated_at": None, "o_updated_by": "x"}]
        if fn == "ai_model_runtime_list":
            return []
        if fn == "ai_setting_put":
            e = Exception("VOCABIST_SETTING_CONFLICT: routing:classification is at version 4, not 3")
            e.code = "VS409"
            raise e
        return []


def test_local_mode_by_default_and_database_when_the_repository_supports_it():
    assert state_backend.configure(None) == "local"
    assert state_backend.configure(object()) == "local"
    assert state_backend.configure(Repo()) == "database"


@pytest.mark.parametrize("var", ["RENDER", "K_SERVICE"])
def test_a_production_host_never_falls_back_to_files(monkeypatch, var):
    monkeypatch.setenv(var, "true")
    assert state_backend.configure(object()) == "unavailable"
    monkeypatch.setenv("AI_STATE_BACKEND", "file")
    assert state_backend.configure(Repo()) == "unavailable"
    with pytest.raises(state_backend.StateUnavailable):
        run(state_store.load_config())
    assert not os.path.exists(os.path.join(state_store._DIR, "config.json"))


def test_unknown_backend_setting_is_refused(monkeypatch):
    monkeypatch.setenv("AI_STATE_BACKEND", "redis")
    assert state_backend.configure(Repo()) == "unavailable"


def test_missing_migration_and_outage_are_unavailable_and_write_nothing():
    for behaviour, reason in (("missing", "migration 029"), ("down", "database error")):
        state_backend.configure(Repo(behaviour))
        with pytest.raises(state_backend.StateUnavailable) as ei:
            run(state_store.load_config())
        assert reason in ei.value.reason
        with pytest.raises(state_backend.StateUnavailable):
            run(budget.reserve("classification", 10))
        assert run(state_backend.ready()) is False
        assert sorted(os.listdir(state_store._DIR)) == ["jobs"]


def test_error_classification():
    def err(code, msg):
        e = Exception(msg)
        e.code = code
        return e
    assert isinstance(state_backend.classify(err("VS409", "VOCABIST_SETTING_CONFLICT: x")), state_backend.StateConflict)
    assert isinstance(state_backend.classify(err("22023", "VOCABIST_AI_STATE_INVALID: key")), state_backend.StateInvalid)
    assert isinstance(state_backend.classify(err("42883", "function does not exist")), state_backend.StateUnavailable)
    # Synthetic credential URL, assembled at runtime so no secret-shaped literal is committed.
    url = "postgresql://" + "user" + ":" + "secret" + "@" + "host"
    out = state_backend.classify(err(None, f"connection to {url} failed"))
    assert isinstance(out, state_backend.StateUnavailable) and "secret" not in out.reason


def test_malformed_rows_are_ignored_without_any_write_back():
    repo = Repo()
    state_backend.configure(repo)
    cfg = run(state_store.load_config())
    assert cfg["routing"] == {"classification": {"chain": ["nemotron-bolt"], "enabled": True}}
    assert "translation" not in cfg["routing"] and "classification" not in cfg["budgets"]
    assert cfg["_meta"]["routing:classification"]["version"] == 3
    assert not any(c in ("ai_setting_put", "ai_setting_delete") for c in repo.calls)


def test_the_settings_cache_serves_reads_for_five_seconds_then_a_stale_copy_for_ten_minutes():
    repo = Repo()
    state_backend.configure(repo)
    run(state_store.load_config())
    n = len(repo.calls)
    run(state_store.load_config())
    assert len(repo.calls) == n                               # cached
    state_store._cache["at"] -= 30
    repo.behaviour = "down"
    assert run(state_store.load_config())["_stale"] is True   # last good copy during an outage
    state_store._cache["at"] -= 700
    with pytest.raises(state_backend.StateUnavailable):
        run(state_store.load_config())


def test_a_stale_write_is_a_conflict():
    state_backend.configure(Repo())
    with pytest.raises(state_backend.StateConflict):
        run(state_store.set_routing("classification", ["nemotron-bolt"], True, actor="admin-1", expected_version=3))


def test_audit_actor_is_validated():
    with pytest.raises(ValueError):
        run(state_store.set_routing("classification", ["nemotron-bolt"], True, actor="evil actor; drop table"))
    import admin_routes
    assert admin_routes.admin_actor({"user_id": "user 1;--"}) == "user_1_--"
    assert admin_routes.admin_actor({}) == "admin-unknown"


@pytest.mark.parametrize("success,code,tokens,outcome", [
    (True, None, {"total": 15, "estimated": False}, "settle"),
    (True, None, None, "settle"),
    (False, "rate_limited", None, "release"),
    (False, "auth_error", None, "release"),
    (False, "bad_request", None, "release"),
    (False, "endpoint_missing", None, "release"),
    (False, "timeout", {"total": 0}, "uncertain"),
    (False, "connection_error", None, "uncertain"),
    (False, "provider_server_error", None, "uncertain"),
    (False, "timeout", {"total": 40, "estimated": False}, "settle"),
    (False, "malformed_output", {"total": 30, "estimated": True}, "settle"),
    (False, "malformed_output", {"total": 0}, "uncertain"),
])
def test_ledger_outcomes(success, code, tokens, outcome):
    assert budget.decide(success, code, tokens)["outcome"] == outcome


def test_local_reservations_cannot_overshoot_and_uncertain_is_never_released(monkeypatch):
    monkeypatch.setenv("AI_TOKEN_BUDGET_CLASSIFICATION", "100")

    async def flow():
        a = await budget.reserve("classification", 60)
        with pytest.raises(errors.BudgetExceeded):
            await budget.reserve("classification", 60)          # 60 + 60 > 100 while the first is in flight
        await budget.finalize(a, "uncertain", None, None, None)
        assert (await budget.finalize(a, "release", None, None, None))["applied"] is False
        assert budget._c.used["classification"] == 60
        await budget.finalize(a, "settle", 25, False, None)     # late reconciliation, once
        assert budget._c.used["classification"] == 25
        assert (await budget.finalize(a, "settle", 99, False, None))["applied"] is False
        b = await budget.reserve("classification", 70)
        await budget.finalize(b, "release", None, None, None)
        assert budget._c.used["classification"] == 25 and budget._c.reserved["classification"] == 0
    run(flow())


def test_readyz_reports_ai_state(monkeypatch):
    pytest.importorskip("fastapi")
    import server

    class R:
        async def count_collection(self, name):
            return 1
    monkeypatch.setattr(server, "repo", R())
    state_backend.configure(Repo("missing"))
    body = json.loads(run(server.readyz()).body)
    assert body["status"] == "ok"                               # non-AI readiness is not gated on the AI state
    assert body["checks"]["database"] is True and body["checks"]["ai_state"] is False
    assert body["checks"]["ai_state_mode"] == "database"


def test_admin_routes_map_unavailable_to_503():
    pytest.importorskip("fastapi")
    from fastapi import FastAPI, Request
    from fastapi.testclient import TestClient
    import admin_routes

    async def user(request: Request):
        return {"user_id": "admin-1", "email": "admin@example.com"}
    os.environ["ADMIN_EMAILS"] = "admin@example.com"

    class R:
        async def count_collection(self, name):
            return 0
    app = FastAPI()
    admin_routes.install_ai_state_handlers(app)
    app.include_router(admin_routes.build_admin_router(R(), user))
    state_backend.configure(Repo("down"))
    with TestClient(app) as c:
        for path in ("/api/admin/ai/routing", "/api/admin/ai/budgets", "/api/admin/ai/models", "/api/admin/ai/usage"):
            r = c.get(path)
            assert r.status_code == 503 and r.json()["detail"]["code"] == "ai_state_unavailable", path
            assert "secret" not in json.dumps(r.json()).lower()


# =========================================================================== audit regressions (final H-1 review)
class FakeDb:
    """An in-memory stand-in for PostgresBackend: settings with per-key versions (the CAS contract of
    ai_setting_put), plus recorders for the calls the tests look at."""

    def __init__(self):
        self.rows = {}
        self.puts = []
        self.model_records = []
        self.monitor_saves = []
        self.reserve_answer = None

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
        self.puts.append((key, actor, reason))
        return expected_version + 1

    async def model_runtime_list(self):
        return []

    async def model_record(self, model, success, latency_ms, error, error_code, counts, threshold):
        self.model_records.append((model, error, error_code))
        if state_backend.looks_secret(error) or state_backend.looks_secret(error_code):
            raise state_backend.StateInvalid("VOCABIST_AI_STATE_INVALID: error looks like a credential")
        return {"status": "UNAVAILABLE", "now": "2026-12-12T00:00:00+00:00"}

    async def monitor_state_save(self, records):
        self.monitor_saves.append(dict(records))
        return len(records)

    async def budget_reserve(self, rid, task, tokens, lim, src, ttl, req, day=None):
        return self.reserve_answer


def _fake_secret():
    return "nv" + "api-" + "0123456789abcdef"          # assembled at runtime: no secret-shaped literal in the tree


def test_python_secret_pattern_matches_the_database_pattern():
    sql = open(os.path.join(BACKEND, "migrations", "proposed", "029_ai_operational_state.sql")).read()
    assert state_backend._SECRET_RE.pattern in sql
    assert state_backend.looks_secret("upstream said: " + _fake_secret())
    assert state_backend.redact("Bea" + "rer abcdefghijkl") == "[redacted: credential-like text]"
    assert state_backend.redact("HTTP 503 from provider") == "HTTP 503 from provider"
    assert state_backend.redact(None) is None and not state_backend.looks_secret("")


def test_a_credential_like_provider_error_is_redacted_before_the_breaker_write():
    """Before: the raw message reached ai_model_record, the database refused it (22023), StateInvalid escaped the
    gateway's AIError handler and aborted the request's fallback chain."""
    from ai import errors as e_, health
    db = FakeDb()
    state_backend.configure(backend=db)
    health.reset_shared_cache()
    err = e_.ProviderServerError("upstream echoed the key " + _fake_secret(), http_status=502)
    run(health.record_async("nemotron-bolt", success=False, latency_ms=5, err=err, message=err.message))
    assert db.model_records and db.model_records[0][1] == "[redacted: credential-like text]"
    health.reset_shared_cache()


def test_actual_tokens_are_clamped_to_the_ledger_bound():
    async def flow():
        r = await budget.reserve("classification", 10 ** 12)
        assert r.tokens == budget.MAX_ATTEMPT_TOKENS
        out = await budget.finalize(r, "settle", 10 ** 12, False, None)
        assert out["charged"] == budget.MAX_ATTEMPT_TOKENS
    run(flow())


def test_an_estimate_never_lowers_an_uncertain_charge_locally():
    async def flow():
        r = await budget.reserve("classification", 500)
        await budget.finalize(r, "uncertain", None, None, None)
        assert (await budget.finalize(r, "settle", 20, True, None))["applied"] is False
        assert budget._c.used["classification"] == 500
        assert (await budget.finalize(r, "settle", 20, False, None))["applied"] is True
        assert budget._c.used["classification"] == 20
    run(flow())


def test_a_replayed_finished_reservation_never_authorises_another_call():
    db = FakeDb()
    state_backend.configure(backend=db)
    db.reserve_answer = {"granted": False, "status": "SETTLED", "day": "2026-12-12", "limit": None}
    with pytest.raises(state_backend.StateConflict):
        run(budget.reserve("classification", 10, reservation_id="00000000-0000-4000-8000-000000000001"))
    db.reserve_answer = {"granted": False, "status": "REFUSED", "limit": 5, "reserved": 0, "consumed": 5}
    with pytest.raises(errors.BudgetExceeded):
        run(budget.reserve("classification", 10))


def test_monitor_records_are_saved_per_model_not_as_a_whole_snapshot(tmp_path):
    db = FakeDb()
    state_backend.configure(backend=db)
    run(state_store.save_monitor_records({"nemotron-bolt": {"status": "AVAILABLE"}}))
    assert db.monitor_saves == [{"nemotron-bolt": {"status": "AVAILABLE"}}]
    state_backend.reset()                                       # local mode: the other models' records are kept
    run(state_store._file_save_monitor_state({"models": {"a": {"status": "UNKNOWN"}, "b": {"status": "UNKNOWN"}}}))
    run(state_store.save_monitor_records({"b": {"status": "AVAILABLE"}}))
    assert run(state_store._file_load_monitor_state())["models"] == {"a": {"status": "UNKNOWN"},
                                                                     "b": {"status": "AVAILABLE"}}


def test_monitor_never_writes_a_whole_state_snapshot():
    src = open(os.path.join(BACKEND, "ai", "monitor.py")).read()
    assert "save_monitor_state(" not in src and src.count("save_monitor_records(") == 3


def test_speech_success_is_settled_at_the_estimate_not_zero(monkeypatch):
    import importlib
    gw = importlib.import_module("ai.gateway")
    seen = []

    class Prov:
        async def speech(self, spec, text, **kw):
            return {"audio": b"RIFF", "content_type": "audio/wav"}

    async def record(**kw):
        seen.append(kw)
        return {}
    monkeypatch.setenv("NVIDIA_API_KEY", "test-key-not-real")
    monkeypatch.setattr(gw, "get_provider", lambda name: Prov())
    monkeypatch.setattr(gw.usage, "record", record)
    run(gw.gateway.run_speech("hello there, this is a sentence"))
    ok = [k for k in seen if k["success"]]
    assert ok and ok[0]["tokens"]["estimated"] is True and ok[0]["tokens"]["total"] == len("hello there, this is a sentence") // 4 + 1
    assert budget.decide(True, None, ok[0]["tokens"]) == {"outcome": "settle", "actual": ok[0]["tokens"]["total"],
                                                          "estimated": True}


# ----- settings import (capture of the pre-H-1 production API -> database, insert-only)
CAPTURED = {
    "routing": {"classification": {"chain": ["nemotron-bolt"], "enabled": True},
                "translation": {"chain": [], "enabled": False},                     # "no override": skipped
                "no_such_task": {"chain": ["nemotron-bolt"], "enabled": True},
                "content_review": {"chain": "nemotron-bolt"}},                      # malformed
    "models": {"nemotron-lightning": {"enabled": False, "status": "AVAILABLE"}, "not-a-model": {"enabled": True}},
    "budgets": {"classification": {"daily_tokens": 50000, "enabled": True}, "translation": {"daily_tokens": 0},
                "ai_coach": {"daily_tokens": "lots"}},
    "monitor": {"enabled": False, "default_interval_s": 300, "models": {"nemotron-bolt": {"interval_s": 7}}},
}


def test_legacy_candidates_parse_every_section_and_report_what_cannot_be_read():
    wanted, bad = state_store.legacy_candidates(CAPTURED)
    assert wanted["routing:classification"] == {"chain": ["nemotron-bolt"], "enabled": True}
    assert "routing:translation" not in wanted and "budget:translation" not in wanted
    assert wanted["model:nemotron-lightning"] == {"enabled": False}                  # runtime fields dropped
    assert wanted["monitor:global"] == {"enabled": False, "default_interval_s": 300}
    assert wanted["monitor:model:nemotron-bolt"] == {"interval_s": 7}
    assert sorted(b["key"] for b in bad) == ["budget:ai_coach", "routing:content_review"]
    assert state_store.legacy_candidates(["not", "an", "object"])[1][0]["action"] == "invalid"


def test_import_validation_uses_the_admin_write_rules():
    import admin_routes
    v = admin_routes.validate_import_setting
    assert v("routing:classification", {"chain": ["nemotron-bolt"], "enabled": True}) is None
    assert v("routing:no_such_task", {"chain": ["nemotron-bolt"], "enabled": True}) == "unknown task"
    assert "capability" in v("routing:semantic_embedding", {"chain": ["nemotron-bolt"], "enabled": True})
    assert v("model:not-a-model", {"enabled": True}) == "unknown model"
    assert v("budget:classification", {"daily_tokens": 50000, "enabled": True}) is None
    assert "daily_tokens" in v("budget:classification", {"daily_tokens": True, "enabled": True})
    assert v("budget:model_health_check", {"daily_tokens": 5}) == "unknown task"   # not admin-settable via PUT
    assert v("monitor:global", {"enabled": False, "default_interval_s": 300}) is None
    assert "interval" in v("monitor:model:nemotron-bolt", {"interval_s": 7})
    assert "only" in v("monitor:global", {"surprise": 1})
    assert v("secret:x", {}) == "unknown setting kind"


def test_import_is_a_dry_run_first_insert_only_repeatable_and_never_overwrites():
    import admin_routes
    db = FakeDb()
    state_backend.configure(backend=db)
    db.rows["budget:classification"] = ({"daily_tokens": 1000, "enabled": True}, 4)     # saved by an admin already
    dry = run(state_store.import_legacy_settings("admin-1", source=CAPTURED,
                                                 validate=admin_routes.validate_import_setting))
    assert dry["dry_run"] is True and dry["source"] == "request" and db.puts == []
    by = {i["key"]: i for i in dry["items"]}
    assert by["routing:classification"]["action"] == "would_import"
    assert by["budget:classification"]["action"] == "already_saved_differs"
    assert by["budget:classification"]["saved"] == {"daily_tokens": 1000, "enabled": True}
    assert by["routing:no_such_task"]["action"] == "invalid" and by["monitor:model:nemotron-bolt"]["action"] == "invalid"
    applied = run(state_store.import_legacy_settings("admin-1", dry_run=False, source=CAPTURED,
                                                     validate=admin_routes.validate_import_setting))
    assert applied["imported"] == dry["would_import"] == 3                            # routing, model, monitor global
    assert db.rows["budget:classification"] == ({"daily_tokens": 1000, "enabled": True}, 4)   # untouched
    assert all(actor == "admin-1" and "import" in reason for _, actor, reason in db.puts)
    again = run(state_store.import_legacy_settings("admin-1", dry_run=False, source=CAPTURED,
                                                   validate=admin_routes.validate_import_setting))
    assert again["imported"] == 0 and again["already_saved"] == 3 and len(db.puts) == 3   # nothing duplicated


def test_import_retries_after_a_partial_failure_without_duplicates():
    db = FakeDb()
    state_backend.configure(backend=db)
    real_put, calls = db.setting_put, []

    async def flaky(key, value, ev, actor, reason=None):
        calls.append(key)
        if len(calls) == 2:
            raise state_backend.StateUnavailable("network")
        return await real_put(key, value, ev, actor, reason)
    db.setting_put = flaky
    src = {"routing": {"classification": {"chain": ["nemotron-bolt"], "enabled": True}},
           "models": {"nemotron-lightning": {"enabled": False}}, "budgets": {"classification": {"daily_tokens": 9}}}
    with pytest.raises(state_backend.StateUnavailable):
        run(state_store.import_legacy_settings("admin-1", dry_run=False, source=src))
    out = run(state_store.import_legacy_settings("admin-1", dry_run=False, source=src))
    assert out["imported"] + out["already_saved"] == 3 and sorted(db.rows) == [
        "budget:classification", "model:nemotron-lightning", "routing:classification"]
    assert all(n == 1 for _, n in db.rows.values())


def test_import_from_a_missing_or_unreadable_file_is_explicit():
    db = FakeDb()
    state_backend.configure(backend=db)
    out = run(state_store.import_legacy_settings("admin-1"))
    assert out["source"] == "none" and out["found"] == 0
    with open(state_store._CONFIG_PATH, "w") as f:
        f.write("{not json")
    with pytest.raises(state_backend.StateInvalid):
        run(state_store.import_legacy_settings("admin-1"))
    assert open(state_store._CONFIG_PATH).read() == "{not json"                      # left for inspection
    state_backend.reset()
    with pytest.raises(state_backend.StateUnavailable):                               # needs the database mode
        run(state_store.import_legacy_settings("admin-1"))


def test_import_route_is_admin_only_and_validates_its_body():
    pytest.importorskip("fastapi")
    from fastapi import FastAPI, HTTPException, Request
    from fastapi.testclient import TestClient
    import admin_routes

    async def user(request: Request):
        tok = request.headers.get("Authorization")
        if tok == "Bearer admin":
            return {"user_id": "admin-1", "email": "admin@example.com"}
        if tok == "Bearer learner":
            return {"user_id": "user-2", "email": "learner@example.com"}
        raise HTTPException(status_code=401)
    os.environ["ADMIN_EMAILS"] = "admin@example.com"

    class R:
        async def count_collection(self, name):
            return 0
    db = FakeDb()
    state_backend.configure(backend=db)
    app = FastAPI()
    admin_routes.install_ai_state_handlers(app)
    app.include_router(admin_routes.build_admin_router(R(), user))
    with TestClient(app) as c:
        p = "/api/admin/ai/state/import-legacy"
        assert c.post(p, json={}).status_code == 401
        assert c.post(p, json={}, headers={"Authorization": "Bearer learner"}).status_code == 403
        h = {"Authorization": "Bearer admin"}
        assert c.post(p, json={"dry_run": "no"}, headers=h).status_code == 400
        assert c.post(p, json={"config": [1]}, headers=h).status_code == 400
        assert c.post(p, json={"actor": "someone"}, headers=h).status_code == 400
        r = c.post(p, json={"config": CAPTURED}, headers=h)
        assert r.status_code == 200 and r.json()["dry_run"] is True and db.puts == []
        r = c.post(p, json={"dry_run": False, "config": CAPTURED}, headers=h)
        # routing, model toggle, budget (nothing saved here before) and monitor global; 2 unreadable + 3 refused
        assert r.status_code == 200 and r.json()["imported"] == 4 and r.json()["invalid"] == 5
        assert {actor for _, actor, _ in db.puts} == {"admin-1"}


def test_capture_converter_keeps_only_admin_choices_and_reports_opening_balances():
    sys.path.insert(0, os.path.join(BACKEND, "tools"))
    import ai_settings_capture as cap
    from ai import registry
    from ai.router import DEFAULT_ROUTING
    default_cls = list(DEFAULT_ROUTING["classification"])
    lightning = registry.get_model("nemotron-lightning")
    routing = {"routing": [
        {"task": "classification", "chain": ["nemotron-bolt"], "enabled": True, "is_override": True},
        {"task": "translation", "chain": list(DEFAULT_ROUTING["translation"]), "enabled": True, "is_override": False},
        {"task": "ai_coach", "chain": ["nemotron-bolt"], "enabled": False, "is_override": True},   # = default
        {"task": "content_review", "chain": list(DEFAULT_ROUTING["content_review"]), "enabled": True,
         "is_override": True}]}
    models = {"models": [{"key": "nemotron-lightning", "enabled": not lightning.enabled, "status": "AVAILABLE"},
                         {"key": "nemotron-bolt", "enabled": registry.get_model("nemotron-bolt").enabled},
                         {"key": "gone-model", "enabled": True}]}
    budgets = {"budgets": [{"task": "classification", "daily_limit": 50000, "used_today": 1234, "source": "admin"},
                           {"task": "translation", "daily_limit": 9000, "used_today": 0, "source": "environment"},
                           {"task": "ai_coach", "daily_limit": None, "used_today": 5, "source": "admin"}]}
    monitor = {"settings": {"enabled": True, "default_interval_s": 300},
               "scheduler": {"running": False}, "models": []}
    cfg, notes, opening = cap.convert(routing, models, budgets, monitor)
    assert default_cls != ["nemotron-bolt"]
    assert cfg["routing"] == {"classification": {"chain": ["nemotron-bolt"], "enabled": True}}
    assert cfg["models"] == {"nemotron-lightning": {"enabled": not lightning.enabled}}
    assert cfg["budgets"] == {"classification": {"daily_tokens": 50000, "enabled": True}}
    assert cfg["monitor"] == {"default_interval_s": 300}
    assert opening == {"classification": 1234, "ai_coach": 5}
    assert any("gone-model" in n for n in notes) and any("budget:ai_coach" in n for n in notes)
    wanted, bad = state_store.legacy_candidates(cfg)                                 # the importer reads it as is
    assert not bad and "budget:classification" in wanted
    with pytest.raises(ValueError):
        cap.convert({}, models, budgets, monitor)


def test_the_repository_never_forwards_an_internal_helper_call():
    pytest.importorskip("supabase")
    from db.supabase_repo import SupabaseRepository
    for fn in ("ai__usage_insert", "ai__today", "words", "ai_x; drop"):
        with pytest.raises(ValueError):
            run(SupabaseRepository.ai_state_rpc(object(), fn, {}))
