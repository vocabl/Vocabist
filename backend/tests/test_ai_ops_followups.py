"""Follow-ups of the post-release audit (MOCKED; no network, no database server):

* job-store selection: database when migration 027 answers, file fallback only when it is missing, never a silent
  fallback when the database is unreachable, strict modes;
* monitor usage is stored apart from application usage, so probes neither crowd out normal statistics nor count as
  model performance, and still count against the monitor's own budget;
* the monitor's schedule survives a process restart (state file), so a restart does not re-probe every model at once.
"""
import asyncio
import json
import os
import sys
import time
from datetime import datetime, timedelta, timezone

BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BACKEND)

import pytest  # noqa: E402

import generation_job_store as gjs  # noqa: E402
from ai import budget, insights, jobs, monitor, state_store, usage  # noqa: E402


def run(c):
    return asyncio.run(c)


@pytest.fixture(autouse=True)
def state(tmp_path, monkeypatch):
    state_store.configure(str(tmp_path / "state"))
    monkeypatch.delenv("AI_JOB_STORE", raising=False)
    jobs.reset_store_cache()
    budget.reset()
    monitor.monitor.__init__()
    yield
    jobs.reset_store_cache()
    state_store.configure()


# ----------------------------------------------------------------------------- job-store selection
class Repo:
    def __init__(self, behaviour):
        self.behaviour = behaviour
        self.calls = 0

    async def ai_job_list(self, limit, active_only=False):
        self.calls += 1
        if self.behaviour == "missing":
            raise gjs.JobStoreUnavailable("migration 027 (ai_generation_jobs) is not applied")
        if self.behaviour == "down":
            raise ConnectionError("database unreachable")
        return []


def test_database_store_is_chosen_when_migration_027_answers():
    repo = Repo("ok")
    store = run(jobs.get_store(repo))
    assert store.name == "database" and jobs.store_info() == {"kind": "database", "durable": True, "note": ""}
    run(jobs.get_store(repo))
    assert repo.calls == 1                                       # cached: not probed on every request


def test_missing_migration_falls_back_to_files_and_says_why():
    store = run(jobs.get_store(Repo("missing")))
    info = jobs.store_info()
    assert store.name == "file" and info["kind"] == "file" and not info["durable"] and "027" in info["note"]


def test_a_database_outage_is_never_a_silent_switch_to_files():
    with pytest.raises(ConnectionError):
        run(jobs.get_store(Repo("down")))
    assert jobs.store_info()["kind"] != "file"


def test_the_fallback_is_re_probed_and_upgrades_to_the_database(monkeypatch):
    repo = Repo("missing")
    assert run(jobs.get_store(repo)).name == "file"
    repo.behaviour = "ok"
    assert run(jobs.get_store(repo)).name == "file"             # within the recheck window
    monkeypatch.setattr(jobs, "_STORE_RECHECK_S", 0.0)
    assert run(jobs.get_store(repo)).name == "database"


def test_strict_database_mode_refuses_without_migration_027(monkeypatch):
    monkeypatch.setenv("AI_JOB_STORE", "database")
    with pytest.raises(jobs.JobStoreUnavailable):
        run(jobs.get_store(Repo("missing")))


def test_forced_file_mode_never_touches_the_database(monkeypatch):
    monkeypatch.setenv("AI_JOB_STORE", "file")
    repo = Repo("ok")
    assert run(jobs.get_store(repo)).name == "file" and repo.calls == 0


def test_legacy_import_refuses_without_the_database_store():
    with pytest.raises(jobs.JobStoreUnavailable):
        run(jobs.import_legacy_jobs(Repo("missing"), dry_run=True))
    assert run(jobs.legacy_pending_count(Repo("missing"))) == 0


# ----------------------------------------------------------------------------- monitor usage separation
def _ev(task, model="nemotron-bolt", total=10, latency=5, ok=True):
    return dict(task=task, provider="nvidia", model=model, success=ok, latency_ms=latency,
                tokens={"prompt": total // 2, "completion": total - total // 2, "total": total, "estimated": False})


def test_probe_usage_is_written_to_its_own_file():
    run(usage.record(**_ev(state_store.MONITOR_TASK)))
    run(usage.record(**_ev("vocabulary_generation", total=100)))
    normal = run(state_store.read_usage())
    probes = run(state_store.read_usage(monitor=True))
    assert [e["task"] for e in normal] == ["vocabulary_generation"]
    assert [e["task"] for e in probes] == [state_store.MONITOR_TASK]


def test_many_probes_do_not_push_application_usage_out_of_the_statistics():
    run(usage.record(**_ev("vocabulary_generation", total=100)))
    line = json.dumps({"task": state_store.MONITOR_TASK, "ts": datetime.now(timezone.utc).isoformat(),
                       "model": "nemotron-bolt", "success": True, "total_tokens": 5}) + "\n"
    with open(state_store._MONITOR_USAGE_PATH, "a") as f:     # more than aggregate()'s 8,000-event window
        f.write(line * 9000)
    agg = run(usage.aggregate())
    assert agg["requests_total"] == 1 and agg["by_task_detail"].get("vocabulary_generation")
    assert agg["monitoring"]["probes"] == 9000


def test_probes_do_not_count_as_model_performance():
    run(usage.record(**_ev("vocabulary_generation", latency=1000)))
    run(usage.record(**_ev(state_store.MONITOR_TASK, latency=5, ok=False)))
    out = run(insights.model_insights())
    assert state_store.MONITOR_TASK not in json.dumps(out)


def test_probe_tokens_still_count_against_the_monitor_budget_after_a_restart():
    run(usage.record(**_ev(state_store.MONITOR_TASK, total=40)))
    run(usage.record(**_ev("vocabulary_generation", total=100)))
    budget.reset()                                               # a new process: counters seeded from both logs
    run(budget._seed())
    assert budget._c.used[state_store.MONITOR_TASK] == 40 and budget._c.used["vocabulary_generation"] == 100


def test_monitor_budget_exhaustion_from_seeded_usage_pauses_without_a_call(monkeypatch):
    monkeypatch.setenv("MONITOR_DEFAULT_DAILY_TOKENS", "1000")
    run(state_store.append_usage({"task": state_store.MONITOR_TASK, "ts": datetime.now(timezone.utc).isoformat(),
                                  "total_tokens": 1000}))
    called = []

    async def probe(spec):
        called.append(spec.key)
        return monitor.ProbeResult(True, 1)
    monkeypatch.setattr(monitor, "run_probe", probe)
    rec = run(monitor.monitor.check_model("nemotron-bolt"))
    assert called == [] and "budget" in rec["paused_reason"] and rec.get("status") == monitor.HealthStatus.UNKNOWN


def test_probe_usage_retention():
    old = (datetime.now(timezone.utc) - timedelta(days=10)).isoformat()
    new = datetime.now(timezone.utc).isoformat()
    for ts in (old, old, new):
        run(state_store.append_usage({"task": state_store.MONITOR_TASK, "ts": ts}))
    cutoff = (datetime.now(timezone.utc) - timedelta(days=7)).isoformat()
    assert run(state_store.prune_monitor_usage(cutoff)) == 2
    assert len(run(state_store.read_usage(monitor=True))) == 1


def test_lines_from_before_the_split_are_still_kept_out_of_normal_statistics():
    run(state_store.append_usage({"task": "vocabulary_generation", "ts": datetime.now(timezone.utc).isoformat(),
                                  "success": True}))
    with open(state_store._USAGE_PATH, "a") as f:                # a probe line written by the previous release
        f.write(json.dumps({"task": state_store.MONITOR_TASK, "ts": datetime.now(timezone.utc).isoformat()}) + "\n")
    agg = run(usage.aggregate())
    assert agg["requests_total"] == 1


# ----------------------------------------------------------------------------- monitor restart
def test_the_schedule_survives_a_restart(monkeypatch):
    async def probe(spec):
        return monitor.ProbeResult(True, 100)
    monkeypatch.setattr(monitor, "run_probe", probe)
    run(monitor.monitor.check_model("nemotron-bolt"))
    due = run(state_store.load_monitor_state())["models"]["nemotron-bolt"]["next_due_ts"]
    assert due > time.time() + 30
    fresh = monitor.Monitor()                                     # a new process reads the same state file
    started = run(fresh.tick())
    assert "nemotron-bolt" not in started
    rec = run(state_store.load_monitor_state())["models"]["nemotron-bolt"]
    assert rec["status"] == monitor.HealthStatus.AVAILABLE and rec["next_due_ts"] == due
