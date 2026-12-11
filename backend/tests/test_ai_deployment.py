"""Deployment topology validation (ai/deployment.py) and the scheduler refusal. MOCKED: environment variables only."""
import asyncio
import os
import re
import sys

BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BACKEND)

import pytest  # noqa: E402

from ai import deployment, monitor, state_store  # noqa: E402

ROOT = os.path.dirname(BACKEND)
VARS = ("K_SERVICE", "RENDER", "VOCABIST_MAX_INSTANCES", "VOCABIST_MIN_INSTANCES", "AI_REQUIRE_SINGLE_INSTANCE", "AI_MONITOR_SCHEDULER")


@pytest.fixture(autouse=True)
def clean(monkeypatch, tmp_path):
    for v in VARS:
        monkeypatch.delenv(v, raising=False)
    state_store.configure(str(tmp_path / "state"))
    monitor.monitor.__init__()
    yield
    state_store.configure()


def test_local_and_unknown_platforms_are_allowed():
    a = deployment.assess()
    assert a["platform"] == "other" and a["single_instance"] and a["scheduler_allowed"] and a["state_scope"] == "per instance"


def test_render_without_scaling_is_one_always_on_instance(monkeypatch):
    monkeypatch.setenv("RENDER", "true")
    a = deployment.assess()
    assert a["declared_max_instances"] == 1 and a["scheduler_allowed"]


def test_cloud_run_must_declare_its_scaling(monkeypatch):
    monkeypatch.setenv("K_SERVICE", "vocabist-api")
    a = deployment.assess()
    assert not a["scheduler_allowed"] and any("not declared" in f for f in a["findings"])


def test_cloud_run_single_instance_scale_to_zero_cannot_run_the_scheduler(monkeypatch):
    monkeypatch.setenv("K_SERVICE", "x")
    monkeypatch.setenv("VOCABIST_MAX_INSTANCES", "1")
    monkeypatch.setenv("VOCABIST_MIN_INSTANCES", "0")
    a = deployment.assess()
    assert a["single_instance"] and not a["always_on"] and not a["scheduler_allowed"]
    assert "scale to zero" in a["scheduler_refusal"]


def test_cloud_run_single_always_on_instance_is_the_supported_scheduler_topology(monkeypatch):
    monkeypatch.setenv("K_SERVICE", "x")
    monkeypatch.setenv("VOCABIST_MAX_INSTANCES", "1")
    monkeypatch.setenv("VOCABIST_MIN_INSTANCES", "1")
    a = deployment.assess()
    assert a["scheduler_allowed"] and a["findings"] == []


def test_more_than_one_instance_is_reported_and_refuses_the_scheduler(monkeypatch):
    monkeypatch.setenv("VOCABIST_MAX_INSTANCES", "5")
    monkeypatch.setenv("VOCABIST_MIN_INSTANCES", "1")
    a = deployment.assess()
    assert not a["single_instance"] and not a["scheduler_allowed"] and any("per instance" in f for f in a["findings"])


def test_a_garbled_declaration_is_a_finding_not_silently_ignored(monkeypatch):
    monkeypatch.setenv("K_SERVICE", "x")
    monkeypatch.setenv("VOCABIST_MAX_INSTANCES", "many")
    a = deployment.assess()
    assert any("whole number" in f for f in a["findings"]) and not a["scheduler_allowed"]


def test_strict_mode_refuses_to_start_a_multi_instance_deployment(monkeypatch):
    monkeypatch.setenv("AI_REQUIRE_SINGLE_INSTANCE", "1")
    monkeypatch.setenv("VOCABIST_MAX_INSTANCES", "3")
    with pytest.raises(RuntimeError, match="not a declared single instance"):
        deployment.enforce()
    monkeypatch.setenv("VOCABIST_MAX_INSTANCES", "1")
    assert deployment.enforce()["single_instance"]


def test_without_strict_mode_the_service_starts_and_warns(monkeypatch, caplog):
    import logging
    caplog.set_level(logging.WARNING, logger="vocabist.ai.deployment")
    monkeypatch.setenv("VOCABIST_MAX_INSTANCES", "3")
    deployment.enforce()
    assert "per instance" in caplog.text


def test_the_scheduler_does_not_start_on_an_unsupported_topology_and_says_why(monkeypatch):
    monkeypatch.setenv("AI_MONITOR_SCHEDULER", "1")
    monkeypatch.setenv("K_SERVICE", "x")
    monkeypatch.setenv("VOCABIST_MAX_INSTANCES", "5")

    async def go():
        assert monitor.monitor.start() is False
        v = monitor.monitor.scheduler_view()
        assert not v["running"] and "not a declared single instance" in v["refused_reason"]
        assert v["deployment"]["declared_max_instances"] == 5
    asyncio.run(go())


def test_the_scheduler_starts_on_the_supported_topology(monkeypatch):
    monkeypatch.setenv("AI_MONITOR_SCHEDULER", "1")
    monkeypatch.setenv("K_SERVICE", "x")
    monkeypatch.setenv("VOCABIST_MAX_INSTANCES", "1")
    monkeypatch.setenv("VOCABIST_MIN_INSTANCES", "1")

    async def go():
        assert monitor.monitor.start() is True
        await monitor.monitor.stop()
    asyncio.run(go())


def _read(*p):
    return open(os.path.join(ROOT, *p), encoding="utf-8").read()


def test_deployment_descriptors_declare_and_limit_their_scaling():
    render = _read("render.yaml")
    code = re.sub(r"#.*", "", render)
    assert "numInstances" not in code and "scaling:" not in code              # Render default: one instance
    assert "VOCABIST_MAX_INSTANCES" not in re.sub(r"#.*", "", render)          # no new synced values
    ps = _read("deploy", "cloud-run", "deploy.ps1")
    assert "[int]$MaxInstances = 1" in ps and "-AcceptPerInstanceState" in ps
    assert "VOCABIST_MAX_INSTANCES=$MaxInstances" in ps and "VOCABIST_MIN_INSTANCES=$MinInstances" in ps
    assert '"--max-instances", "5"' not in ps


def test_the_actual_render_configuration_runs_the_scheduler_on_one_always_on_instance(monkeypatch):
    code = re.sub(r"#.*", "", _read("render.yaml"))
    assert "numInstances" not in code and "scaling:" not in code
    monkeypatch.setenv("RENDER", "true")                    # Render sets it on every service
    monkeypatch.setenv("AI_MONITOR_SCHEDULER", "1")

    async def go():
        a = deployment.assess()
        assert a["scheduler_allowed"] and a["declared_max_instances"] == 1
        assert monitor.monitor.start() is True
        await monitor.monitor.stop()
    asyncio.run(go())


def _ps_default(name):
    m = re.search(r"\[int\]\$%s = (\d+)" % name, _read("deploy", "cloud-run", "deploy.ps1"))
    return m.group(1)


@pytest.mark.parametrize("mn,mx,allowed", [(None, None, False), ("default", "default", False), ("1", "1", True), ("1", "5", False),
                                           ("0", "5", False)])
def test_the_actual_cloud_run_defaults_and_overrides(monkeypatch, mn, mx, allowed):
    """Cloud Run gets VOCABIST_*_INSTANCES from deploy.ps1 (its parameters). The script's own defaults, read from the
    file, are one instance that can scale to zero: supported for the API, not for the background scheduler."""
    monkeypatch.setenv("K_SERVICE", "vocabist-api")
    mn = _ps_default("MinInstances") if mn == "default" else mn
    mx = _ps_default("MaxInstances") if mx == "default" else mx
    if mn is not None:
        monkeypatch.setenv("VOCABIST_MIN_INSTANCES", mn)
        monkeypatch.setenv("VOCABIST_MAX_INSTANCES", mx)
    monkeypatch.setenv("AI_MONITOR_SCHEDULER", "1")

    async def go():
        assert deployment.assess()["scheduler_allowed"] is allowed
        started = monitor.monitor.start()
        assert started is allowed
        if started:
            await monitor.monitor.stop()
        else:
            assert monitor.monitor.scheduler_view()["refused_reason"]
    asyncio.run(go())
    if mx == "1":
        assert deployment.assess()["single_instance"]


def test_the_cloud_run_script_refuses_more_than_one_instance_without_acceptance():
    ps = _read("deploy", "cloud-run", "deploy.ps1")
    assert re.search(r"if \(\$MaxInstances -gt 1 -and -not \$AcceptPerInstanceState\)\s*\{\s*throw", ps)
    assert _ps_default("MaxInstances") == "1" and _ps_default("MinInstances") == "0"
