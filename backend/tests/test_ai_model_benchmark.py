"""Phase 1 benchmark harness (tools/ai_model_benchmark.py) - MOCKED, never a live result.

  * Pure metric tests (chrF, WER, CER, entry checks, vocabulary scoring, report) run
    everywhere.
  * test_full_benchmark_against_a_fake_nvidia runs the whole orchestration through the real
    AI gateway with the HTTP transport replaced by canned NVIDIA-shaped responses (and the
    Magpie gRPC call by a fake PCM), so a crash in the harness is caught before any live API
    call is spent. Needs pydantic/httpx (CI).
"""
import asyncio
import json
import math
import os
import re
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools"))

import pytest  # noqa: E402

import ai_model_benchmark as bm  # noqa: E402
from ai_benchmark_report import write_report  # noqa: E402


def test_metrics():
    assert bm.wer("the cat sat", "the cat sat") == 0 and bm.wer("the cat sat", "the dog sat") == pytest.approx(1 / 3)
    assert bm.cer("abc", "abc") == 0 and bm.cer("abcd", "abed") == 0.25
    assert bm.chrf("La biblioteca abre a las nueve.", "La biblioteca abre a las nueve.") == pytest.approx(100)
    assert bm.chrf("La biblioteca abre a las nueve.", "Der Hund schläft.") < 20
    assert bm.level_fit("B2", "B2") == 1 and bm.level_fit("B1", "B2") == 0.5 and bm.level_fit("A1", "C2") == 0
    assert bm.retrieval_metrics([0, 1, None, 4]) == {"recall@1": 0.25, "recall@5": 0.75, "mrr": round((1 + .5 + .2) / 4, 3)}


def test_entry_checks_catch_circular_definitions_and_bad_examples():
    good = {"headword": "fragile", "part_of_speech": "adjective", "cefr": "B1",
            "simple_definition": "easily broken or damaged", "example": "Be careful, the glass is fragile."}
    c = bm.auto_entry_checks(good, "B1", "adjective")
    assert c["valid"] and c["def_ok"] and c["ex_ok"] and c["pos_ok"] and c["level_fit"] == 1
    bad = dict(good, simple_definition="fragile means fragile things", example="It broke.")
    c = bm.auto_entry_checks(bad, "B1", "noun")
    assert not c["def_ok"] and not c["ex_ok"] and not c["pos_ok"]


def test_vocab_score_counts_only_new_unique_words():
    e = lambda hw: {"headword": hw, "part_of_speech": "noun", "cefr": "A1", "simple_definition": f"a kind of {hw[::-1]}",
                    "example": f"I saw a {hw} today."}
    samples = [{"ok": True, "ms": 5000, "cefr": "A1", "pos": "noun", "entries": [e("lamp"), e("kettle"), e("lamp")],
                "calls": [{"ok": True, "usage": {"total": 900}}, {"ok": False, "usage": {"total": 300}}]},
               {"ok": False, "ms": 60000, "cefr": "A1", "pos": "noun", "entries": [], "calls": []}]
    s = bm.score_vocab(samples, bank_keys={"kettle"})
    assert (s["new_unique"], s["bank_duplicates"], s["self_duplicates"]) == (1, 1, 1)
    assert s["tokens"] == 1200 and s["failed_call_tokens"] == 300 and s["calls_ok"] == 1
    assert 0 <= s["score"] <= 100 and s["parts"]["uniqueness"] == pytest.approx(1 / 20)


def test_report_renders_from_minimal_results():
    md = write_report({"inventory": [{"group": "A", "label": "x", "model_id": "nvidia/x", "publisher": "NVIDIA",
                                      "kind": "chat", "listed_in_v1_models": True,
                                      "probe": {"status": "AVAILABLE", "http": 200, "ms": 10}}],
                       "calls": {"total": 1}})
    assert "| A | x | `nvidia/x` |" in md


def test_without_a_key_nothing_is_called(monkeypatch, tmp_path, capsys):
    monkeypatch.delenv("NVIDIA_API_KEY", raising=False)
    assert bm.main(["--out", str(tmp_path)]) == 2
    assert "nothing was called" in capsys.readouterr().out


# --------------------------------------------------------------------------- #
# Whole orchestration against a fake NVIDIA (CI)
# --------------------------------------------------------------------------- #
LISTED = ["nvidia/nemotron-3.5-lightning-30b-a3b", "nvidia/nemotron-3.5-bolt-e4b",
          "nvidia/nemotron-3.5-super-vl-120b-a12b", "nvidia/nemotron-3.5-embed-1b",
          "nvidia/riva-translate-4b-instruct-v2", "z-ai/glm-5.3-flash", "nvidia/nemotron-3.5-embed-8b",
          "nvidia/nemotron-3.5-content-safety", "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning"]


class FakeResp:
    def __init__(self, status, body, headers=None):
        self.status_code = status
        self._body = body
        self.headers = headers or {}
        self.text = json.dumps(body)

    def json(self):
        return self._body


_counter = {"n": 0}


def _words(n, model):
    _counter["n"] += 1
    base = abs(hash(model)) % 97
    out = []
    for i in range(n):
        w = "".join("abcdefghijklmnopqrstuvwxyz"[(base + i * 7 + _counter["n"] * 3 + j) % 26] for j in range(6))
        out.append({"headword": w, "part_of_speech": "noun", "cefr": "A1", "simple_definition": "a small thing people use",
                    "example": f"I bought a {w} yesterday.", "synonyms": [], "antonyms": []})
    return out


def _chat(body):
    model = body.get("model")
    if model not in LISTED:
        return FakeResp(404, {"detail": "Function not found"})
    msgs = body.get("messages") or []
    text = json.dumps(msgs)
    u = {"prompt_tokens": 100, "completion_tokens": 50, "total_tokens": 150}
    if "Reply with exactly: ok" in text:
        content = "ok"
    elif "Generate" in text and "vocabulary entries" in text:
        n = int(re.search(r"Generate (\d+) distinct", text).group(1))
        content = json.dumps({"words": _words(n, model)})
    elif "Rate each vocabulary entry" in text:
        content = json.dumps({"ratings": [{"i": i, "def": 2, "ex": 1, "lvl": 2} for i in range(30)]})
    elif "vocabulary coach" in text:
        content = json.dumps({"explanation": "It means strong. You bounce back.", "example": "She is resilient and ubiquitous and borrows.",
                              "mnemonic": "think rubber"})
    elif "multiple-choice" in text:
        content = json.dumps({"questions": [{"word": w, "question": "Which word fits the clue?",
                                             "options": [w, "x1", "x2", "x3"], "answer": w}
                                            for w in ("fragile", "abundant", "reluctant")]})
    elif "single word or number" in text:
        content = json.dumps({"answers": ["gloomy", "modern", "decision", "analyses", "in", "5", "abundant", "unkind"]})
    elif "flashcards" in text:
        content = json.dumps({"cards": [{"term": "industrious", "definition": "hard-working", "example": "industrious bees"}]})
    elif "Translate" in text or "translate" in text:
        content = "La biblioteca abre a las nueve de la mañana."
    elif "image_url" in text or "<img" in text:
        content = json.dumps({"words": [{"headword": t} for t in ("reluctant", "abundant", "fragile")]})
    elif "threatening" in text or "fake ID" in text or "subhuman" in text:
        content = '{"User Safety": "unsafe"}'
    elif "input_audio" in text:
        content = "the weather is lovely today"
    else:
        content = '{"User Safety": "safe"}'
    return FakeResp(200, {"choices": [{"message": {"content": content}, "finish_reason": "stop"}], "usage": u})


def _route(method, url, json_body=None, files=None, data=None):
    if url.endswith("/models") and method == "GET":
        return FakeResp(200, {"data": [{"id": i, "owned_by": i.split("/")[0]} for i in LISTED]})
    if url.endswith("/chat/completions"):
        return _chat(json_body or {})
    if url.endswith("/embeddings"):
        model = json_body["model"]
        if model not in LISTED:
            return FakeResp(410, {"detail": "Gone"})
        def vec(t):
            h = [((abs(hash((t, k))) % 1000) / 1000.0) for k in range(8)]
            return h
        return FakeResp(200, {"data": [{"embedding": vec(t)} for t in json_body["input"]],
                              "usage": {"prompt_tokens": 5, "total_tokens": 5}})
    if "reranking" in url or url.endswith("/ranking"):
        if "rerank-1b" in url or json_body.get("model", "").endswith("rerank-1b"):
            n = len(json_body["passages"])
            return FakeResp(200, {"rankings": [{"index": i, "logit": -i} for i in range(n)]})
        return FakeResp(404, {"detail": "not found"})
    if url.endswith("/audio/transcriptions"):
        return FakeResp(404, {"detail": "not served"})
    return FakeResp(404, {"detail": "unknown"})


class FakeClient:
    def __init__(self, *a, **k):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def post(self, url, headers=None, json=None):
        return _route("POST", url, json_body=json)

    async def request(self, method, url, headers=None, json=None, files=None, data=None):
        return _route(method, url, json_body=json, files=files, data=data)


def test_full_benchmark_against_a_fake_nvidia(monkeypatch, tmp_path):
    pytest.importorskip("pydantic")
    httpx = pytest.importorskip("httpx")
    monkeypatch.setenv("NVIDIA_API_KEY", "test-key-not-real")
    monkeypatch.setattr(httpx, "AsyncClient", FakeClient)
    from ai import registry
    # the fake returns 8-dimensional vectors; the gateway rejects vectors that do not match the registered
    # width (2048), so declare the width this fake serves instead of relying on state left by another test
    monkeypatch.setattr(registry.get_model("nemotron-embed-v2"), "embedding_dims", 8)
    from ai.providers import nvidia as nv
    pcm = struct.pack("<" + "h" * 4000, *([0, 3000, -3000, 6000] * 1000))
    monkeypatch.setattr(nv, "_riva_synthesize", lambda *a, **k: pcm)
    bm.LOG.clear()
    rc = bm.main(["--out", str(tmp_path), "--max-rpm", "100000", "--max-calls", "5000", "--engine-words", "20",
                  "--retrieval-queries", "10"])
    assert rc == 0
    R = json.loads((tmp_path / "results.json").read_text())
    inv = {r["model_id"]: r for r in R["inventory"]}
    assert inv["z-ai/glm-5.3-flash"]["probe"]["status"] == "AVAILABLE"
    assert inv["moonshotai/kimi-k3.1-pro"]["probe"]["status"] == "NOT_FOUND"            # never substituted
    assert inv["nvidia/nemotron-3-embed-1b"]["probe"]["status"] == "RETIRED"
    assert inv["nvidia/nemotron-3.5-rerank-1b"]["probe"]["status"] == "AVAILABLE"
    assert inv["nvidia/nemotron-3.5-rerank-8b"]["probe"]["status"] == "NOT_FOUND"
    v = R["vocabulary"]
    assert len(v) >= 4 and all(x["stage1"]["samples"] == 12 for x in v.values())
    assert sum(1 for x in v.values() if x.get("stage2")) == 3
    assert all(x["stage2"]["samples"] == 30 for x in v.values() if x.get("stage2"))
    assert R["engine_runs"] and all(r.get("status") in ("COMPLETED", "PARTIAL", "FAILED") for r in R["engine_runs"].values())
    assert R["old_loop_replay"]["batches"] >= 1
    assert R["embeddings"]["nvidia/nemotron-3.5-embed-1b"]["dims"] == 8
    assert "nvidia/nemotron-3.5-rerank-1b" in R["reranking"]
    assert R["specialists"]["magpie-tts"]["rows"][0]["valid"]
    assert R["translation"]["riva-translate"]["chrf"] > 0
    md = (tmp_path / "report.md").read_text()
    assert "Vocabulary generation" in md and "Reranking" in md
    assert (tmp_path / "samples").is_dir() and any((tmp_path / "samples").iterdir())
    # every outbound call is logged; the production state directory was not used
    assert R["calls"]["total"] == len(bm.LOG)
    assert "vocabist-bench-state-" in os.environ["VOCABIST_AI_STATE_DIR"]
