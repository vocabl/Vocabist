"""Benchmark latency measurement (tools/ai_model_benchmark.py, tools/ai_latency_recompute.py).

MOCKED / OFFLINE: no network and no API key.

Defect found in run 48598650133: the harness timers wrapped the rate limiter's sleep, so a
350 ms call was reported as about 3,000 ms at 20 requests/minute. These tests prove that

  * time spent waiting for a rate-limit slot is excluded from a measured latency,
  * time the request really takes is included,
  * concurrent measurements do not subtract each other's waits,
  * the provider hook logs the post-limiter time,
  * the committed latency_corrected.json is exactly what ai_latency_recompute derives from the
    committed per-call log (calls.json), so it cannot drift from the evidence.
"""
import asyncio
import json
import os
import sys
import time

BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BACKEND)
sys.path.insert(0, os.path.join(BACKEND, "tools"))

import pytest  # noqa: E402

import ai_latency_recompute as lr  # noqa: E402
import ai_model_benchmark as bm  # noqa: E402

PHASE1 = os.path.join(BACKEND, "benchmarks", "phase1")


@pytest.fixture(autouse=True)
def _restore_limiter():
    saved = bm.LIMITER
    yield
    bm.LIMITER = saved


def _run(coro):
    return asyncio.run(coro)


def test_limiter_wait_is_excluded_and_network_time_is_included():
    """3 sequential acquires at 300 requests/min (slots 0.2 s apart) wait 0 + 0.2 + 0.2 s; the
    'request' itself takes 0.3 s."""
    async def go():
        bm.LIMITER = bm.Limiter(300, 100)          # one slot every 0.2 s
        wall0 = time.monotonic()
        t0, wt = bm.stopwatch()
        for _ in range(3):
            await bm.LIMITER.acquire()
        await asyncio.sleep(0.3)                   # the network time
        wall_ms = (time.monotonic() - wall0) * 1000
        return bm.elapsed_ms(t0, wt), wall_ms, wt[0]

    measured, wall, waited = _run(go())
    assert waited == pytest.approx(0.4, abs=0.12)        # the limiter did sleep
    assert wall >= 650                                   # a plain wall-clock timer would say ~700 ms
    assert 250 <= measured <= 450                        # the stopwatch says ~300 ms


def test_without_limiter_wait_the_whole_call_is_counted():
    async def go():
        bm.LIMITER = bm.Limiter(100000, 100)
        t0, wt = bm.stopwatch()
        await bm.LIMITER.acquire()
        await asyncio.sleep(0.25)
        return bm.elapsed_ms(t0, wt)

    assert 240 <= _run(go()) <= 400


def test_concurrent_measurements_only_subtract_their_own_wait():
    """Two concurrent requests share one limiter (interval 0.3 s): one waits 0.3 s, one does not.
    Both took 0.1 s of network time, so both must report about 100 ms."""
    async def one():
        t0, wt = bm.stopwatch()
        await bm.LIMITER.acquire()
        await asyncio.sleep(0.1)
        return bm.elapsed_ms(t0, wt), wt[0]

    async def go():
        bm.LIMITER = bm.Limiter(200, 100)           # one slot every 0.3 s
        return await asyncio.gather(one(), one())

    results = _run(go())
    waits = sorted(w for _, w in results)
    assert waits[0] < 0.05 and waits[1] == pytest.approx(0.3, abs=0.12)
    for ms, _ in results:
        assert 90 <= ms <= 250


def test_budget_exhaustion_does_not_corrupt_the_wait_account():
    async def go():
        bm.LIMITER = bm.Limiter(100000, 1)
        t0, wt = bm.stopwatch()
        await bm.LIMITER.acquire()
        with pytest.raises(bm.Budget):
            await bm.LIMITER.acquire()
        return wt[0]

    assert _run(go()) < 0.05


def test_provider_hook_logs_the_post_limiter_time(monkeypatch):
    """install_gateway_hooks() wraps NvidiaProvider._post: the logged ms is the request itself
    (about 50 ms here), even though the second call queued for the limiter for about 0.4 s."""
    pytest.importorskip("pydantic")
    pytest.importorskip("httpx")
    from ai import registry, router
    from ai.providers import nvidia as nv

    async def fake_post(self, path, payload, timeout):
        await asyncio.sleep(0.05)
        return {"choices": [{"message": {"content": "ok"}, "finish_reason": "stop"}], "usage": {}}

    monkeypatch.setattr(nv.NvidiaProvider, "_post", fake_post)
    monkeypatch.setattr(router, "resolve_chain", router.resolve_chain)
    monkeypatch.setattr(nv, "_raise_for_status", nv._raise_for_status)
    monkeypatch.setattr(nv, "_riva_synthesize", nv._riva_synthesize)
    monkeypatch.setattr(bm, "LOG", [])
    bm.LIMITER = bm.Limiter(150, 100)               # one slot every 0.4 s
    bm.install_gateway_hooks()

    async def go():
        provider = nv.NvidiaProvider()
        wall0 = time.monotonic()
        await provider._post("/chat/completions", {"model": "m"}, 30)
        await provider._post("/chat/completions", {"model": "m"}, 30)
        return (time.monotonic() - wall0) * 1000

    wall_ms = _run(go())
    logged = [c["ms"] for c in bm.LOG if c.get("kind") == "http"]
    assert len(logged) == 2
    assert wall_ms >= 400                            # the second call really queued
    assert all(40 <= ms <= 200 for ms in logged)     # but neither logged entry includes the queue
    assert registry.get_model("nemotron-bolt") is not None


# --------------------------------------------------------------------------- #
# Corrected latency is derived from the original per-call log
# --------------------------------------------------------------------------- #
def test_recompute_helpers_on_a_tiny_log():
    calls = [
        {"kind": "http", "model": "a", "status": 200, "ms": 100, "tag": "translate:a"},
        {"kind": "http", "model": "a", "status": 200, "ms": 300, "tag": "translate:a"},
        {"kind": "http", "model": "a", "status": 429, "ms": 5, "tag": "translate:a"},      # not a success
        {"kind": "grpc", "model": "tts", "status": "OK", "ms": 400, "tag": ""},            # not HTTP
        {"kind": "http", "model": "b", "status": 200, "ms": 1000, "tag": "vocab:b"},
    ]
    assert lr.per_model(calls) == {"a": {"calls": 2, "median": 200, "p95": 300},
                                   "b": {"calls": 1, "median": 1000, "p95": 1000}}
    assert lr.per_workload(calls)["translate:a"] == {"calls": 2, "median": 200, "max": 300}
    results = {"vocabulary": {"b": {"stage1": {"score": 50.0, "samples": 2, "calls_ok": 2,
                                               "parts": {"latency": 0.0}}}}}
    # median call 1 s, 2 of 2 ok -> latency part (60-1)/50 clamped to 1.0 -> +10 points
    assert lr.vocabulary_effect(calls, results)["b"] == [50.0, 60.0]


def test_committed_latency_file_matches_the_committed_call_log():
    calls_path = os.path.join(PHASE1, "calls.json")
    results_path = os.path.join(PHASE1, "results.json")
    corrected_path = os.path.join(PHASE1, "latency_corrected.json")
    for p in (calls_path, results_path, corrected_path):
        assert os.path.exists(p), p
    with open(calls_path, "rb") as f:
        calls_bytes = f.read()
    with open(results_path, "rb") as f:
        results_bytes = f.read()
    with open(corrected_path) as f:
        committed = json.load(f)
    closure = {}
    for name, fname in (("targeted", "calls_targeted.json"), ("targeted_followup", "calls_targeted_followup.json")):
        path = os.path.join(PHASE1, fname)
        if os.path.exists(path):
            with open(path, "rb") as f:
                closure[name] = f.read()
    assert committed == lr.build(calls_bytes, results_bytes, closure or None), \
        "latency_corrected.json is out of date: run tools/ai_latency_recompute.py (with --closure for the closure runs)"
    assert set(committed.get("closure_runs", {})) == set(closure)
    assert committed["source"]["calls"] == len(json.loads(calls_bytes)) == 528


def test_the_defect_is_visible_in_the_original_run_and_removed_in_the_recomputation():
    """Riva: the published (limiter-inflated) median was about 3,006 ms; the call log says 374 ms."""
    with open(os.path.join(PHASE1, "results.json")) as f:
        published = json.load(f)["translation"]["riva-translate"]["median_ms"]
    with open(os.path.join(PHASE1, "latency_corrected.json")) as f:
        corrected = json.load(f)["per_workload_model_ms"]["translate:riva-translate"]["median"]
    assert published > 2500 and corrected < 500


def test_closure_latency_is_derived_from_the_closure_call_logs_and_excludes_pacing():
    """Inkling 2 Mini at reasoning_effort=low: median network time about 10-13 s per call (the closure
    runs paced at 20 requests/min, i.e. 3 s of limiter wait per call, which must not be in this figure)."""
    with open(os.path.join(PHASE1, "latency_corrected.json")) as f:
        doc = json.load(f)
    for name in ("targeted", "targeted_followup"):
        mini = doc["closure_runs"][name]["per_model_ms"]["thinkingmachines/inkling-2-mini"]
        with open(os.path.join(PHASE1, f"calls_{name}.json")) as f:
            calls = json.load(f)
        ok = sorted(c["ms"] for c in calls if c.get("model") == "thinkingmachines/inkling-2-mini"
                    and c.get("status") == 200 and c.get("kind") in ("http", "http-direct"))
        assert mini["calls"] == len(ok) and mini["median"] == (ok[len(ok) // 2] if len(ok) % 2 else
                                                              (ok[len(ok) // 2 - 1] + ok[len(ok) // 2]) / 2)
        assert 5000 < mini["median"] < 20000
