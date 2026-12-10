"""Phase 1 closure probes (tools/ai_targeted_probe.py) - MOCKED, never a live result.

Pure tests cover the failure classification (a timeout, a rate limit, an authorization failure,
a provider error and malformed output must stay distinguishable) and the plan (documented
controls only). The end-to-end test drives the whole tool through the real AI gateway against the
same fake NVIDIA the full-benchmark test uses, so a harness crash is caught before any live call.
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

import ai_model_benchmark as bm  # noqa: E402
import ai_targeted_probe as tp  # noqa: E402


def _ok_body(content="ok", finish="stop", usage=None):
    return {"choices": [{"message": {"content": content}, "finish_reason": finish}],
            "usage": usage or {"prompt_tokens": 5, "completion_tokens": 3, "total_tokens": 8}}


def test_classification_keeps_failure_modes_apart():
    assert tp.classify_probe(None, "ReadTimeout", {})["class"] == "timeout"
    assert tp.classify_probe(None, "ConnectError", {})["class"] == "connection_error"
    assert tp.classify_probe(429, None, {"detail": "slow down"})["class"] == "rate_limit"
    assert tp.classify_probe(401, None, {})["class"] == "authorization"
    assert tp.classify_probe(403, None, {})["class"] == "authorization"
    assert tp.classify_probe(404, None, {})["class"] == "not_found"
    assert tp.classify_probe(410, None, {})["class"] == "retired"
    assert tp.classify_probe(422, None, {"error": "invalid"})["class"] == "bad_request"
    assert tp.classify_probe(503, None, {"message": "queue max_wait_ms limit reached"})["class"] == "provider_error"
    assert tp.classify_probe(200, None, _ok_body())["class"] == "ok"
    assert tp.classify_probe(200, None, {"choices": []})["class"] == "malformed_output"
    assert tp.classify_probe(200, None, _ok_body(content=""))["class"] == "empty_content"


def test_truncation_by_reasoning_is_reported_with_its_token_split():
    usage = {"prompt_tokens": 40, "completion_tokens": 1900, "total_tokens": 1940,
             "completion_tokens_details": {"reasoning_tokens": 1900}}
    r = tp.classify_probe(200, None, _ok_body(content="", finish="length", usage=usage))
    assert r["class"] == "truncated_reasoning" and r["reasoning_tokens"] == 1900 and r["content_chars"] == 0
    r = tp.classify_probe(200, None, _ok_body(content='{"entries": [', finish="length", usage=usage))
    assert r["class"] == "truncated"
    body = _ok_body(content="ok")
    body["choices"][0]["message"]["reasoning_content"] = "thinking..."
    assert tp.classify_probe(200, None, body)["reasoning_fields"] == ["reasoning_content"]


def test_json_validity():
    good = json.dumps({"entries": [{"headword": "run", "simple_definition": "to move fast"},
                                   {"headword": "", "simple_definition": "x"}, "junk"]})
    assert tp.json_validity(good) == {"json": True, "entries": 1}
    assert tp.json_validity("```json\n" + good + "\n```") == {"json": True, "entries": 1}
    assert tp.json_validity("not json") == {"json": False, "entries": 0}
    assert tp.json_validity('["a"]') == {"json": True, "entries": 0}


def test_a_single_failure_never_gives_a_verdict():
    one = [{"class": "timeout"}]
    assert tp.summarise_attempts(one) == "INCONCLUSIVE"
    assert tp.summarise_attempts([{"class": "timeout"}, {"class": "timeout"}]) == "INCONCLUSIVE"
    assert tp.summarise_attempts([{"class": "timeout"}] * 3) == "FAILED_TIMEOUT"
    assert tp.summarise_attempts([{"class": "timeout"}, {"class": "provider_error"}, {"class": "timeout"}]) == "FAILED_MIXED"
    assert tp.summarise_attempts([{"class": "ok"}, {"class": "timeout"}, {"class": "ok"}]) == "INTERMITTENT"
    assert tp.summarise_attempts([{"class": "ok"}] * 2) == "RELIABLE"
    assert tp.summarise_attempts([]) == "NOT_TESTED"


def test_the_plan_uses_only_documented_controls_and_a_bounded_number_of_configurations():
    allowed = {"reasoning_effort"}
    efforts = {"none", "minimal", "low", "medium", "high", "xhigh", "max"}
    for model_id, ladder in tp.LADDERS.items():
        assert 1 <= len(ladder) <= 3, model_id                       # no endless retry of one idea
        names = [c[0] for c in ladder]
        assert len(names) == len(set(names))
        for _name, params, cap in ladder:
            assert set(params) <= allowed
            assert params.get("reasoning_effort") in efforts
            assert cap is None or 1900 < cap <= 8000
    # MiniMax rejects "none" and Step / GLM / Kimi cannot be switched off: never send it to them
    for m in ("minimaxai/minimax-m3.1-flash", "stepfun-ai/step-5-preview", "z-ai/glm-5.3-flash",
              "moonshotai/kimi-k3.1-pro"):
        assert all(c[1].get("reasoning_effort") != "none" for c in tp.LADDERS[m]), m
    assert set(tp.THIRD_PARTY) <= set(tp.LADDERS)


def test_pii_shapes_omit_max_tokens_and_name_the_text():
    for name, make in tp.PII_SHAPES:
        body = make("hello Maria")
        assert "max_tokens" not in body
        assert body["messages"][0]["content"] == "hello Maria"
    assert any("schema" in make("x") for _n, make in tp.PII_SHAPES)


def test_registered_probe_models_do_not_get_the_nemotron_thinking_hack(monkeypatch):
    pytest.importorskip("pydantic")
    from ai import registry
    key = tp.register("thinkingmachines/inkling-2-mini", "effort-low", {"reasoning_effort": "low"})
    spec = registry.get_model(key)
    try:
        assert "reasoning" not in spec.capabilities          # the provider injects "detailed thinking off" for it
        assert spec.request_params == {"reasoning_effort": "low"}
        assert spec.model_id == "thinkingmachines/inkling-2-mini"
    finally:
        registry._MODELS.pop(key, None)


def test_unknown_followup_part_is_rejected_before_any_call(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("NVIDIA_API_KEY", "test-key-not-real")
    assert tp.main(["--out", str(tmp_path), "--only", "bogus"]) == 2
    assert "unknown --only parts" in capsys.readouterr().out
    assert not list(tmp_path.iterdir())


def test_followup_uses_a_new_labels_shape_not_a_repeat():
    first = {name for name, _ in tp.PII_SHAPES}
    assert {name for name, _ in tp.PII_SHAPES_FOLLOWUP}.isdisjoint(first)
    body = tp.PII_SHAPES_FOLLOWUP[0][1]("hello")
    assert "labels" in body and "max_tokens" not in body


def test_without_a_key_nothing_is_called(monkeypatch, tmp_path, capsys):
    monkeypatch.delenv("NVIDIA_API_KEY", raising=False)
    assert tp.main(["--out", str(tmp_path)]) == 2
    assert "nothing was called" in capsys.readouterr().out


# --------------------------------------------------------------------------- #
# Whole tool against a fake NVIDIA (CI)
# --------------------------------------------------------------------------- #
def test_targeted_probe_end_to_end_against_a_fake_nvidia(monkeypatch, tmp_path):
    pytest.importorskip("pydantic")
    httpx = pytest.importorskip("httpx")
    import test_ai_model_benchmark as tb
    extra = ["thinkingmachines/inkling-2-mini", "thinkingmachines/inkling-2-small", "stepfun-ai/step-5-preview",
             "minimaxai/minimax-m3.1-flash", "moonshotai/kimi-k3.1-pro", "fastino/gliner2-pii"]
    monkeypatch.setattr(tb, "LISTED", tb.LISTED + extra)
    monkeypatch.setenv("NVIDIA_API_KEY", "test-key-not-real")
    monkeypatch.setattr(httpx, "AsyncClient", tb.FakeClient)
    from ai.providers import nvidia as nv
    monkeypatch.setattr(nv.NvidiaProvider, "chat", nv.NvidiaProvider.chat)      # restored after the hook
    monkeypatch.setattr(nv.NvidiaProvider, "_post", nv.NvidiaProvider._post)
    from ai import router
    monkeypatch.setattr(router, "resolve_chain", router.resolve_chain)
    monkeypatch.setattr(nv, "_raise_for_status", nv._raise_for_status)
    monkeypatch.setattr(nv, "_riva_synthesize", lambda *a, **k: struct.pack("<hhhh", 0, 1, 0, 1))
    bm.LOG.clear()
    assert tp.main(["--out", str(tmp_path), "--max-rpm", "100000", "--max-calls", "400"]) == 0
    R = json.loads((tmp_path / "results_targeted.json").read_text())
    assert set(R["reasoning"]) == set(tp.LADDERS)
    for m in tp.THIRD_PARTY:
        tpd = R["third_party"][m]
        assert len(tpd["attempts"]) == 3
        assert tpd["verdict"] in ("RELIABLE", "INTERMITTENT", "INCONCLUSIVE") or tpd["verdict"].startswith("FAILED_")
        assert all("class" in a for a in tpd["attempts"])
    mini = R["reasoning"]["thinkingmachines/inkling-2-mini"]
    assert mini["runs"] and mini["runs"][0]["diagnostic"]["class"] in ("ok", "truncated", "empty_content")
    assert mini["runs"][0]["score"]["samples"] == 4
    assert R["pii"]["working_shape"] == "messages-only"
    # every outbound call was logged, and the key never appears in any output
    assert R["calls"]["total"] == len(bm.LOG)
    for p in tmp_path.iterdir():
        assert "test-key-not-real" not in p.read_text()


def test_followup_end_to_end_against_a_fake_nvidia(monkeypatch, tmp_path):
    pytest.importorskip("pydantic")
    httpx = pytest.importorskip("httpx")
    import test_ai_model_benchmark as tb
    monkeypatch.setattr(tb, "LISTED", tb.LISTED + ["thinkingmachines/inkling-2-mini", "stepfun-ai/step-5-preview",
                                                   "fastino/gliner2-pii"])
    monkeypatch.setenv("NVIDIA_API_KEY", "test-key-not-real")
    monkeypatch.setattr(httpx, "AsyncClient", tb.FakeClient)
    from ai.providers import nvidia as nv
    from ai import router
    monkeypatch.setattr(nv.NvidiaProvider, "chat", nv.NvidiaProvider.chat)
    monkeypatch.setattr(nv.NvidiaProvider, "_post", nv.NvidiaProvider._post)
    monkeypatch.setattr(router, "resolve_chain", router.resolve_chain)
    monkeypatch.setattr(nv, "_raise_for_status", nv._raise_for_status)
    monkeypatch.setattr(nv, "_riva_synthesize", nv._riva_synthesize)
    bm.LOG.clear()
    assert tp.main(["--out", str(tmp_path), "--max-rpm", "100000", "--max-calls", "200",
                    "--only", "baseline,stage1,pii2"]) == 0
    R = json.loads((tmp_path / "results_targeted_followup.json").read_text())
    assert set(R["baseline"]) == {"thinkingmachines/inkling-2-mini", "stepfun-ai/step-5-preview"}
    assert R["baseline"]["stepfun-ai/step-5-preview"]["params"] == {}            # NO reasoning control
    mini = R["stage1"]["thinkingmachines/inkling-2-mini"]
    assert mini["config"] == "effort-low-cap6000" and mini["score"]["samples"] == 12
    assert R["pii"]["tried"][0]["shape"] == "labels-toplevel"
    assert R["calls"]["total"] == len(bm.LOG)
    assert "test-key-not-real" not in (tmp_path / "results_targeted_followup.json").read_text()
