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
