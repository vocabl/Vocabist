"""H-1 characterization of the LOCAL file mode (tests and development only; refused on Render and Cloud Run since the H-1
implementation). They pin down why the file mode is not acceptable in production. The durable behaviour that replaces
each of them in production is tested against PostgreSQL in tests/test_pg_ai_operational_state.py. F4 is fixed in the file
mode itself: an unreadable config.json is now an error and is left untouched."""
import asyncio
import json
import os
import sys
from datetime import datetime, timezone

BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BACKEND)

import pytest  # noqa: E402

from ai import budget, health, router, state_store, usage  # noqa: E402
from ai.schemas import Task  # noqa: E402


def run(c):
    return asyncio.run(c)


@pytest.fixture
def dirs(tmp_path):
    a, b = str(tmp_path / "before"), str(tmp_path / "after")
    state_store.configure(a)
    budget.reset()
    yield a, b
    state_store.configure()
    budget.reset()


def _deploy(new_dir):
    """What a Render deploy does to the AI state: a new container, an empty /tmp, a new process."""
    state_store.configure(new_dir)
    budget.reset()
    health.breaker.reset()


def test_admin_settings_vanish_on_a_new_state_directory(dirs):
    before, after = dirs
    run(state_store.set_routing(Task.VOCABULARY_GENERATION, ["inkling-2-mini", "nemotron-super-vl"], True))
    run(state_store.update_model_state("nemotron-lightning", {"enabled": False}))
    run(state_store.set_budget(Task.VOCABULARY_GENERATION, 50_000, True))
    run(state_store.set_monitor_settings({"default_interval_s": 300}))
    _deploy(after)
    cfg = run(state_store.load_config())
    assert cfg == {"models": {}, "routing": {}}                         # every admin setting is gone
    assert router.configured_chain(Task.VOCABULARY_GENERATION, cfg) == \
        router.DEFAULT_ROUTING[Task.VOCABULARY_GENERATION]             # routing silently back to the code default
    assert budget.limit_for(Task.VOCABULARY_GENERATION, cfg) is None   # the admin limit is gone


def test_daily_budget_counters_restart_at_zero(dirs, monkeypatch):
    before, after = dirs
    monkeypatch.setenv("AI_TOKEN_BUDGET_VOCABULARY_GENERATION", "1000")
    run(usage.record(task=Task.VOCABULARY_GENERATION, provider="nvidia", model="nemotron-bolt", success=True,
                     latency_ms=1, tokens={"prompt": 500, "completion": 500, "total": 1000, "estimated": False}))
    with pytest.raises(Exception):
        run(budget.check(Task.VOCABULARY_GENERATION, {}))               # spent within the same process lifetime
    _deploy(after)
    run(budget.check(Task.VOCABULARY_GENERATION, {}))                   # after a deploy the full budget is back


def test_concurrent_calls_overshoot_a_budget(dirs, monkeypatch):
    monkeypatch.setenv("AI_TOKEN_BUDGET_CLASSIFICATION", "100")

    async def flow():
        # the legacy check-then-count helpers (kept for local compatibility; the gateway reserves instead)
        await budget._seed()
        budget._c.used[Task.CLASSIFICATION] = 90                      # 10 tokens left
        # two calls are checked before either is counted (check-then-count)
        await budget.check(Task.CLASSIFICATION, {})
        await budget.check(Task.CLASSIFICATION, {})
        budget.add(Task.CLASSIFICATION, 50)
        budget.add(Task.CLASSIFICATION, 50)
        return budget._c.used[Task.CLASSIFICATION]
    assert run(flow()) == 190                                           # 90 over the limit


def test_a_malformed_config_file_is_an_error_and_is_never_overwritten(dirs):
    run(state_store.set_routing(Task.CLASSIFICATION, ["nemotron-bolt"], True))
    path = os.path.join(state_store._DIR, "config.json")
    with open(path, "w") as f:
        f.write('{"routing": {"classification": ')                     # a truncated file
    with pytest.raises(state_store.StateUnavailable):
        run(state_store.load_config())
    with pytest.raises(state_store.StateUnavailable):
        run(state_store.update_model_state("nemotron-bolt", {"status": "AVAILABLE"}))   # what every provider call does
    assert open(path).read() == '{"routing": {"classification": '      # left for inspection, not erased


def test_runtime_status_and_admin_toggles_share_one_record(dirs):
    run(state_store.update_model_state("nemotron-bolt", {"enabled": False}))
    run(state_store.update_model_state("nemotron-bolt", {"status": "AVAILABLE", "last_latency_ms": 5}))   # gateway
    cur = run(state_store.load_config())["models"]["nemotron-bolt"]
    assert cur == {"enabled": False, "status": "AVAILABLE", "last_latency_ms": 5}


def test_usage_write_errors_are_swallowed(dirs, monkeypatch):
    os.chmod(state_store._DIR, 0o500)                                   # unwritable directory
    try:
        if os.access(state_store._DIR, os.W_OK):
            pytest.skip("running as a user that can write anyway")
        run(usage.record(task="translation", provider="nvidia", model="riva-translate", success=True, latency_ms=1))
        assert run(state_store.read_usage()) == []                     # the event is lost, no error raised
    finally:
        os.chmod(state_store._DIR, 0o700)


def test_the_circuit_breaker_is_process_memory(dirs):
    from ai import errors
    b = health.breaker
    for _ in range(b.threshold):
        b.record_failure("nemotron-bolt", errors.ProviderServerError("x"))
    assert not b.would_allow("nemotron-bolt")
    health.breaker.reset()                                              # a new process
    assert b.would_allow("nemotron-bolt")
