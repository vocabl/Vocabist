"""Phase 2 gateway smoke tool (tools/ai_gateway_smoke.py) - MOCKED, never a live result.

Runs the whole tool against the same fake NVIDIA the benchmark tests use, through the real gateway, so a crash
or a wrong assertion in the tool is found before a live call is spent.
"""
import json
import os
import struct
import sys

BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BACKEND)
sys.path.insert(0, os.path.join(BACKEND, "tools"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import pytest  # noqa: E402

import ai_gateway_smoke as smoke  # noqa: E402
import ai_model_benchmark as bm  # noqa: E402


def test_without_a_key_nothing_is_called(monkeypatch, tmp_path, capsys):
    monkeypatch.delenv("NVIDIA_API_KEY", raising=False)
    assert smoke.main(["--out", str(tmp_path)]) == 2
    assert "nothing was called" in capsys.readouterr().out
    assert not list(tmp_path.iterdir())


def test_the_smoke_tool_end_to_end_against_a_fake_nvidia(monkeypatch, tmp_path):
    pytest.importorskip("pydantic")
    httpx = pytest.importorskip("httpx")
    import test_ai_model_benchmark as tb
    from ai.providers import nvidia as nv
    from ai import router

    orig_route = tb._route

    def route(method, url, json_body=None, files=None, data=None):
        if url.endswith("/embeddings"):                          # the real model returns 2048 dimensions
            return tb.FakeResp(200, {"data": [{"embedding": [0.1] * 2048} for _ in json_body["input"]],
                                     "usage": {"prompt_tokens": 5, "total_tokens": 5}})
        return orig_route(method, url, json_body=json_body, files=files, data=data)

    monkeypatch.setattr(tb, "_route", route)
    monkeypatch.setattr(tb, "LISTED", tb.LISTED + ["thinkingmachines/inkling-2-mini"])
    monkeypatch.setenv("NVIDIA_API_KEY", "test-key-not-real")
    monkeypatch.setattr(httpx, "AsyncClient", tb.FakeClient)
    pcm = struct.pack("<" + "h" * 4000, *([0, 3000, -3000, 6000] * 1000))
    monkeypatch.setattr(nv, "_riva_synthesize", lambda *a, **k: pcm)
    monkeypatch.setattr(nv.NvidiaProvider, "chat", nv.NvidiaProvider.chat)
    monkeypatch.setattr(nv.NvidiaProvider, "_post", nv.NvidiaProvider._post)
    monkeypatch.setattr(router, "resolve_chain", router.resolve_chain)
    monkeypatch.setattr(nv, "_raise_for_status", nv._raise_for_status)
    bm.LOG.clear()
    rc = smoke.main(["--out", str(tmp_path), "--max-rpm", "100000", "--max-calls", "100"])
    R = json.loads((tmp_path / "smoke.json").read_text())
    rows = {r["check"]: r for r in R["checks"]}
    assert rc in (0, 1) and set(rows) >= {
        "default vocabulary chain is the evidence-based one",
        "pinned nemotron-super-vl: valid structured vocabulary", "pinned nemotron-bolt: valid structured vocabulary",
        "pinned inkling-2-mini: valid structured vocabulary",
        "default routing: primary serves vocabulary generation without a fallback",
        "real fallback: a missing model (404) falls through to Bolt and both are recorded",
        "embeddings: active identity, 2048 dimensions, never adjusted", "speech: Magpie returns a valid WAV",
        "structured output: coach JSON parses with the required keys",
        "usage: events carry http status, served model and provider-reported tokens",
        "usage: no key or prompt text in the usage log",
    }
    # the checks this fake can fully satisfy must pass; translation depends on the fake's language
    for name in ("default vocabulary chain is the evidence-based one", "pinned nemotron-super-vl: valid structured vocabulary",
                 "pinned inkling-2-mini: valid structured vocabulary",
                 "real fallback: a missing model (404) falls through to Bolt and both are recorded",
                 "embeddings: active identity, 2048 dimensions, never adjusted", "speech: Magpie returns a valid WAV",
                 "usage: no key or prompt text in the usage log"):
        assert rows[name]["pass"], rows[name]
    assert rows["pinned inkling-2-mini: valid structured vocabulary"]["output_floor"] == 6000
    assert rows["pinned inkling-2-mini: valid structured vocabulary"]["request_params"] == {"reasoning_effort": "low"}
    assert R["calls"]["total"] == len(bm.LOG)
    assert "test-key-not-real" not in (tmp_path / "smoke.json").read_text()
    assert "test-key-not-real" not in (tmp_path / "calls.json").read_text()
