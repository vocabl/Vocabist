"""Ultra re-benchmark harness (tools/ai_ultra_rebench.py) - MOCKED, never a live result.

Pure helpers run everywhere; the orchestration test drives the whole tool through the real AI gateway and the
real generation engine with the HTTP transport replaced by the canned NVIDIA responses of the Phase 1 test, so a
defect in the harness is found before any live call is spent."""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "tools"))
sys.path.insert(0, HERE)

import pytest  # noqa: E402

import ai_ultra_rebench as ur  # noqa: E402

ULTRA_ID = "nvidia/nemotron-3-ultra-550b-a55b"
INKLING_ID = "thinkingmachines/inkling-2-mini"


def test_failure_classes_are_distinct():
    assert ur.failure_class("rate_limited", 429) == "rate_limited"
    assert ur.failure_class(None, 429) == "rate_limited"
    assert ur.failure_class("auth_error", 401) == "auth_error"
    assert ur.failure_class(None, 403) == "auth_error"
    assert ur.failure_class(None, 410) == "retired"
    assert ur.failure_class("model_unavailable", 404) == "not_found"
    assert ur.failure_class("bad_request", 400) == "unsupported_request"
    assert ur.failure_class(None, 422) == "unsupported_request"
    assert ur.failure_class(None, 503) == "overloaded"
    assert ur.failure_class(None, 500) == "server_error"
    assert ur.failure_class("timeout", None) == "timeout"
    assert ur.failure_class("malformed_output", 200) == "malformed_output"
    assert ur.failure_class(None, None) == "unknown"


def test_reliability_counts_every_call_by_kind():
    rows = [{"status": 200, "ms": 1000}, {"status": 200, "ms": 3000}, {"status": 429, "ms": 5},
            {"status": 503, "ms": 5}, {"status": None, "error": "timeout", "ms": 90000},
            {"status": 400, "ms": 3}]
    r = ur.reliability(rows)
    assert (r["calls"], r["ok"], r["http_429"], r["http_5xx"], r["timeouts"], r["other_failures"]) == (6, 2, 1, 1, 1, 1)
    assert r["success_rate"] == round(2 / 6, 3) and r["median_s"] == ur.percentile([1.0, 3.0], 0.5)
    assert ur.reliability([])["success_rate"] is None


def test_sample_stats_and_repeatability():
    entry = lambda w: {"headword": w}  # noqa: E731
    a = [{"ok": True, "entries": [entry(f"w{i}") for i in range(10)], "cefr": "A1", "exam": "x", "pos": "noun", "retries": [1]},
         {"ok": False, "entries": [], "error": "timeout", "calls": [{"ok": False}]}]
    b = [{"ok": True, "entries": [entry(f"w{i}") for i in range(5, 15)], "cefr": "A1", "exam": "x", "pos": "noun"},
         {"ok": True, "entries": [entry("z")]}]
    st = ur.sample_stats(a)
    assert st["valid_json_rate"] == 0.5 and st["full_yield_samples"] == 1 and st["same_model_retries"] == 1
    assert st["error_classes"] == ["timeout"] and st["failed_model_calls"] == 1
    rep = ur.repeatability(a, b)
    assert rep["both_succeeded"] == 1 and rep["pairs"][0]["overlap"] == round(5 / 15, 3)
    assert rep["mean_overlap"] == round(5 / 15, 3)


def test_summarise_has_one_row_per_model_and_flags_integrity():
    R = {"models": ["a", "b"],
         "stage_a": {"a": {"status": "AVAILABLE"}, "b": {"status": "NOT_FOUND"}},
         "vocabulary": {"a": {"stage_b": {"score": 90.0}, "stage_d": {"score": 91.0, "new_unique": 235, "expected": 300,
                                                                       "median_s": 20.0, "p95_s": 50.0, "tokens_per_new_word": 400},
                              "samples_stats": {"valid_json_rate": 1.0}, "reliability": {"success_rate": 0.98, "timeouts": 1,
                                                                                        "http_429": 0, "http_5xx": 0},
                              "repeat": {"mean_overlap": 0.2}}},
         "engine_runs": {"a": {"status": "COMPLETED", "valid_count": 100, "seconds": 300, "model_calls": 9, "failed_batches": 0,
                               "curated_words_changed": 0, "new_words_not_in_review": 0, "new_words_not_ai_generated": 0,
                               "count_matches_repository": True}}}
    s = ur.summarise(R)
    assert s["a"]["new_unique_of_expected"] == "235/300" and s["a"]["engine_integrity_ok"] is True
    assert s["b"]["endpoint"] == "NOT_FOUND" and s["b"]["engine_integrity_ok"] is None
    R["engine_runs"]["a"]["curated_words_changed"] = 1
    assert ur.summarise(R)["a"]["engine_integrity_ok"] is False


def test_without_a_key_nothing_is_called(monkeypatch, tmp_path, capsys):
    monkeypatch.delenv("NVIDIA_API_KEY", raising=False)
    assert ur.main(["--out", str(tmp_path)]) == 2
    assert "nothing was called" in capsys.readouterr().out


def test_the_five_models_are_registered_and_ultra_stays_experimental_and_off():
    from ai import registry
    for k in ur.MODELS:
        assert registry.get_model(k), k
    ultra = registry.get_model("nemotron-ultra")
    assert ultra.experimental and not ultra.enabled
    from ai import router
    assert "nemotron-ultra" not in router.DEFAULT_ROUTING["vocabulary_generation"]


def test_full_rebench_against_a_fake_nvidia(monkeypatch, tmp_path):
    pytest.importorskip("pydantic")
    httpx = pytest.importorskip("httpx")
    import test_ai_model_benchmark as tb
    secret = "test-key-not-real-9f3a"
    monkeypatch.setenv("NVIDIA_API_KEY", secret)
    monkeypatch.setattr(httpx, "AsyncClient", tb.FakeClient)
    monkeypatch.setattr(tb, "LISTED", [i for i in tb.LISTED if "nemotron-3.5-bolt" not in i] + [ULTRA_ID])   # Inkling and Bolt: 404
    ur.B.LOG.clear()
    rc = ur.main(["--out", str(tmp_path), "--max-rpm", "100000", "--max-calls", "5000", "--engine-words", "20"])
    assert rc == 0
    R = json.loads((tmp_path / "results.json").read_text())
    A = R["stage_a"]
    assert A["nemotron-ultra"]["status"] == "AVAILABLE" and A["nemotron-super-vl"]["status"] == "AVAILABLE"
    assert A["nemotron-bolt"]["status"] == "NOT_FOUND" and A["inkling-2-mini"]["status"] == "NOT_FOUND"
    assert A["nemotron-bolt"]["minimal"]["class"] == "not_found"
    assert A["nemotron-ultra"]["request_params"] == {"chat_template_kwargs": {"enable_thinking": False}}
    assert "without_registry_params" in A["nemotron-ultra"]
    assert A["nemotron-ultra"]["minimal"]["max_tokens"] == 24
    assert set(R["usable_models"]) == {"nemotron-ultra", "nemotron-super-vl", "nemotron-lightning"}   # a missing model is never substituted
    V = R["vocabulary"]
    for k in R["usable_models"]:
        assert V[k]["stage_b"]["samples"] == 12 and V[k]["stage_d"]["samples"] == 30
        assert len(V[k]["repeat"]["pairs"]) == 4 and V[k]["reliability"]["calls"] >= 30
    assert V["nemotron-ultra"]["judge_model"] == "nemotron-super-vl"
    assert V["nemotron-super-vl"]["judge_model"] == "nemotron-ultra"
    E = R["engine_runs"]
    assert set(E) == {"nemotron-ultra", "nemotron-super-vl", "nemotron-lightning", "chain:ultra>super-vl>bolt"}
    for name, r in E.items():
        assert r["status"] in ("COMPLETED", "PARTIAL", "FAILED"), name
        assert r["curated_words_changed"] == 0 and r["new_words_not_in_review"] == 0 and r["new_words_not_ai_generated"] == 0, name
        assert r["count_matches_repository"], name
    assert set(R["summary"]) == set(R["models"])
    assert R["calls"]["total"] == len(ur.B.LOG)
    for f in ("results.json", "calls.json"):                     # artifacts never contain the key
        assert secret not in (tmp_path / f).read_text()
    assert (tmp_path / "samples" / "nemotron-ultra.json").exists()
    assert "vocabist-rebench-state-" in os.environ["VOCABIST_AI_STATE_DIR"]


def test_committed_rebench_artifacts_are_consistent_and_clean():
    base = os.path.join(os.path.dirname(HERE), "benchmarks", "phase2", "rebench")
    R = json.load(open(os.path.join(base, "results.json")))
    assert ur.summarise(R) == R["summary"]
    assert R["calls"]["total"] == R["calls"]["limiter_calls"] == 271
    for name in ("results.json", "calls.json"):
        text = open(os.path.join(base, name)).read().lower()
        assert "nvapi-" not in text and "bearer " not in text
    from ai import registry
    assert registry.get_model("nemotron-ultra").experimental and not registry.get_model("nemotron-ultra").enabled


def test_simulated_429_is_recovered_by_the_real_engine_and_gateway(monkeypatch):
    """MOCKED: the first provider calls answer HTTP 429 with Retry-After; the gateway retries and the engine finishes
    the job, with every word REVIEW / AI_GENERATED and no curated word touched."""
    import asyncio
    pytest.importorskip("pydantic")
    httpx = pytest.importorskip("httpx")
    import test_ai_model_benchmark as tb
    import importlib
    from ai import health
    gw = importlib.import_module("ai.gateway")
    monkeypatch.setenv("NVIDIA_API_KEY", "test-key-not-real")
    monkeypatch.setattr(httpx, "AsyncClient", tb.FakeClient)
    monkeypatch.setattr(tb, "LISTED", tb.LISTED + [ULTRA_ID])
    state = {"chat": 0}
    real_chat = tb._chat

    def flaky(body):
        if "vocabulary entries" in json.dumps(body.get("messages") or []):
            state["chat"] += 1
            if state["chat"] <= 3:
                return tb.FakeResp(429, {"detail": "slow down"}, headers={"retry-after": "0.01"})
        return real_chat(body)
    monkeypatch.setattr(tb, "_chat", flaky)
    monkeypatch.setattr(gw, "RETRY_BACKOFF_S", 0.01)
    health.breaker.reset()
    ur.B.LIMITER = ur.B.Limiter(100000, 5000)
    ur.B.install_gateway_hooks()
    ur.B.LOG.clear()
    bank = ur.B.load_bank()
    res = asyncio.run(ur.engine_check("sim429", bank, 20, ur.ENGINE_PARAMS, pinned_key="nemotron-ultra",
                                      config_overrides={"rate_limit_backoff_s": 0.01, "rate_limit_backoff_max_s": 0.05,
                                                        "retry_backoff_s": 0.01, "retry_backoff_max_s": 0.05}))
    assert res["http_by_status"].get("429", 0) >= 1 and res["http_by_status"].get("200", 0) >= 1
    assert res["status"] in ("COMPLETED", "PARTIAL") and (res["valid_count"] or 0) > 0
    assert res["curated_words_changed"] == 0 and res["new_words_not_in_review"] == 0 and res["new_words_not_ai_generated"] == 0


def test_fixtures_are_independent_of_phase_1_and_of_each_other():
    f = ur.FIXTURES
    assert f[1]["plan"] == list(ur.B.SAMPLE_PLAN) and f[1]["engine"] == ur.ENGINE_PARAMS
    for n in (2, 3):
        assert len(f[n]["plan"]) == 30 and len(set(f[n]["plan"])) == 30
        assert not set(f[n]["plan"]) & set(ur.B.SAMPLE_PLAN)
        assert f[n]["engine"] != ur.ENGINE_PARAMS
    assert not set(f[2]["plan"]) & set(f[3]["plan"])
    assert f[2]["engine"] != f[3]["engine"]
    assert ur._plan(0) == f[2]["plan"] and ur._plan(1) == f[3]["plan"]                      # deterministic


def test_fixture_two_also_runs_the_live_fallback_chain_with_a_retired_first_model(monkeypatch, tmp_path):
    pytest.importorskip("pydantic")
    httpx = pytest.importorskip("httpx")
    import test_ai_model_benchmark as tb
    monkeypatch.setenv("NVIDIA_API_KEY", "test-key-not-real-77")
    monkeypatch.setattr(httpx, "AsyncClient", tb.FakeClient)
    monkeypatch.setattr(tb, "LISTED", tb.LISTED + [ULTRA_ID])        # kimi-k3 is not listed: the fake answers 404 for it
    ur.B.LOG.clear()
    rc = ur.main(["--out", str(tmp_path), "--fixture", "2", "--models", "nemotron-ultra,nemotron-super-vl",
                  "--max-rpm", "100000", "--max-calls", "5000", "--engine-words", "20", "--only", "a,c"])
    assert rc == 0
    R = json.loads((tmp_path / "results.json").read_text())
    assert R["fixture"] == 2 and R["config"]["engine_params"] == ur.FIXTURES[2]["engine"]
    run = R["engine_runs"]["chain:retired>ultra>super-vl"]
    assert run["status"] in ("COMPLETED", "PARTIAL") and run["curated_words_changed"] == 0
    assert run["model_calls"].get("kimi-k3", {}).get("failures", 0) >= 1          # fell through from the dead first model


def test_aggregate_over_the_three_committed_fixtures_is_reproducible():
    import ai_rebench_aggregate as ag
    agg = ag.aggregate(ag.load())
    assert agg["fixtures"] == [1, 2, 3]
    saved = json.load(open(os.path.join(os.path.dirname(HERE), "benchmarks", "phase2", "rebench_aggregate.json")))
    assert saved == json.loads(json.dumps(agg))
    for k, m in agg["models"].items():
        assert m["samples"] == 90 and m["engine_integrity_ok"], k
        assert m["http_429"] == 0
    assert agg["models"]["nemotron-ultra"]["engine_runs"] == 3
    assert any(c["chain"] == "chain:retired>ultra>super-vl" and c["model_calls"]["kimi-k3"]["failures"] >= 1 for c in agg["chain_runs"])
