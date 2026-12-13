"""tools/ai_model_compat_probe.py against a FAKE NVIDIA (mocked; not a live result): request shapes, the hard call
cap, the adaptive third Bolt call, rerank validation, embedding dimensions and retrieval metrics, and that the
output never contains the key."""
import json
import os
import sys

BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BACKEND)
sys.path.insert(0, os.path.join(BACKEND, "tools"))

import pytest  # noqa: E402

import ai_model_compat_probe as probe  # noqa: E402
from ai.providers import nvidia  # noqa: E402

KEY = "nv" + "api-" + "fake0123456789abcdef"
WORDS = {"words": [{"headword": w, "part_of_speech": "adjective", "cefr": "B1", "simple_definition": f"{w} means x",
                    "example": f"It was {w}.", "synonyms": [], "antonyms": []} for w in ("fragile", "sturdy", "vivid")]}


def fake_factory(*, bolt_400=False, rerank_404=False, dims_param_400=False):
    seen = []

    async def post(self, url, payload, timeout):
        seen.append((url, payload))
        if url.endswith("/chat/completions"):
            if bolt_400 and "chat_template_kwargs" in payload:
                nvidia._raise_for_status(400, '{"detail":"unknown parameter chat_template_kwargs"}', {})
            return {"choices": [{"message": {"content": json.dumps(WORDS) if payload["max_tokens"] > 100 else "ok"},
                                 "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}, "model": payload["model"]}
        if url.endswith("/reranking"):
            if rerank_404:
                nvidia._raise_for_status(404, "404 page not found", {})
            return {"rankings": [{"index": 1, "logit": 4.0}, {"index": 2, "logit": -2.0}, {"index": 0, "logit": -5.0}]}
        if url.endswith("/embeddings"):
            if "dimensions" in payload and dims_param_400:
                nvidia._raise_for_status(400, "dimensions not supported", {})
            d = payload.get("dimensions") or (4096 if "8b" in payload["model"] else 2048)
            vecs = []
            for t in payload["input"]:
                h = abs(hash(t.split(":")[0].replace("___", "").strip()[:6])) % 997
                vecs.append([((h * (i + 1)) % 13) / 13.0 for i in range(d)])
            return {"data": [{"embedding": v, "index": i} for i, v in enumerate(vecs)], "model": payload["model"]}
        raise AssertionError(url)
    return post, seen


@pytest.fixture(autouse=True)
def env(monkeypatch):
    monkeypatch.setenv("NVIDIA_API_KEY", KEY)
    probe.LOG.clear()
    yield
    probe.LOG.clear()


def run(monkeypatch, tmp_path, parts, max_calls=48, **kw):
    post, seen = fake_factory(**kw)
    monkeypatch.setattr(nvidia.NvidiaProvider, "_post_url", post)
    out_file = tmp_path / "out.json"
    assert probe.main(["--parts", parts, "--max-calls", str(max_calls), "--out", str(out_file), "--batch", "64"]) == 0
    text = out_file.read_text()
    assert KEY not in text
    return json.loads(text), seen


def test_bolt_sends_the_production_requests_and_validates_the_output(monkeypatch, tmp_path):
    out, seen = run(monkeypatch, tmp_path, "bolt")
    labels = [r["label"] for r in out["bolt"]]
    assert len(labels) == 3 and labels[0].startswith("minimal") and labels[1].startswith("vocabulary generation (10")
    assert labels[2].startswith("largest production batch (20 words, rich, max_tokens=5900)")
    minimal = seen[0][1]
    assert minimal["model"] == "nvidia/nemotron-3.5-bolt-e4b" and minimal["max_tokens"] == 24
    assert minimal["chat_template_kwargs"] == {"enable_thinking": False} and minimal["stream"] is False
    gen = seen[1][1]
    assert gen["max_tokens"] == 1900 and gen["temperature"] == 0.7 and gen["messages"][0]["role"] == "system"
    assert out["bolt"][1]["validation"] == {"ok": True, "rows": 3, "valid_entries": 3}
    assert out["calls"]["total"] == 3 and out["calls"]["reported_tokens"] == 45


def test_a_refused_bolt_request_is_repeated_once_without_the_suspect_parameter(monkeypatch, tmp_path):
    out, seen = run(monkeypatch, tmp_path, "bolt", bolt_400=True)
    assert [r["ok"] for r in out["bolt"]] == [False, False, True]
    assert out["bolt"][0]["http"] == 400 and "chat_template_kwargs" in out["bolt"][0]["detail"]
    assert "chat_template_kwargs" not in seen[2][1]
    assert out["calls"]["total"] == 3


def test_rerank_checks_indices_order_and_the_expected_top_passage(monkeypatch, tmp_path):
    out, seen = run(monkeypatch, tmp_path, "rerank")
    for key, mid in (("nemotron-rerank-1b", "nvidia/nemotron-3.5-rerank-1b"),
                     ("nemotron-rerank-8b", "nvidia/nemotron-3.5-rerank-8b")):
        r = out["rerank"][key]
        assert r["ok"] and r["valid_indices"] and r["sorted_by_logit"] and r["top_is_expected"]
    assert [u for u, _ in seen] == ["https://ai.api.nvidia.com/v1/retrieval/nvidia/nemotron-3.5-rerank-1b/reranking",
                                    "https://ai.api.nvidia.com/v1/retrieval/nvidia/nemotron-3.5-rerank-8b/reranking"]
    assert seen[0][1] == {"model": "nvidia/nemotron-3.5-rerank-1b", "query": {"text": probe.RERANK_QUERY},
                          "passages": [{"text": p} for p in probe.RERANK_PASSAGES], "truncate": "END"}
    assert not any(u.endswith("/chat/completions") for u, _ in seen)


def test_a_rerank_404_is_checked_once_against_the_underscore_url(monkeypatch, tmp_path):
    out, seen = run(monkeypatch, tmp_path, "rerank", rerank_404=True)
    r = out["rerank"]["nemotron-rerank-1b"]
    assert r["ok"] is False and r["http"] == 404 and r["underscore_url"]["http"] == 404
    assert r["underscore_url"]["url"].endswith("/retrieval/nvidia/nemotron-3_5-rerank-1b/reranking")
    assert out["calls"]["total"] == 4


def test_embedding_dimensions_and_isolated_retrieval_metrics(monkeypatch, tmp_path):
    out, seen = run(monkeypatch, tmp_path, "embed", max_calls=60)
    d = out["embedding_dims"]
    assert d["embed-1b"]["dims"] == [2048] and d["embed-8b"]["dims"] == [4096] and d["embed-8b@2048"]["dims"] == [2048]
    assert out["retrieval_set"]["queries"] == 60 and out["retrieval_set"]["documents"] > 200
    comp = out["retrieval_comparison"]
    for name in ("embed-1b", "embed-8b", "embed-8b@2048"):
        for m in ("recall@1", "recall@5", "recall@10", "mrr", "ndcg@10"):
            assert 0 <= comp[name][m] <= 1
    assert comp["embed-8b"]["bytes_per_vector_float32"] == 4 * 4096 + 8
    assert all("dimensions" not in p or p["dimensions"] == 2048 for _, p in seen)


def test_the_hard_cap_stops_outbound_calls(monkeypatch, tmp_path):
    out, seen = run(monkeypatch, tmp_path, "embed", max_calls=5)
    assert len(seen) == 5 and out["calls"]["total"] == 5 and any("hard cap" in n for n in out["notes"])


def test_an_unsupported_dimensions_parameter_is_recorded_not_hidden(monkeypatch, tmp_path):
    out, _ = run(monkeypatch, tmp_path, "embed", max_calls=60, dims_param_400=True)
    assert out["embedding_dims"]["embed-8b@2048"]["http"] == 400
    assert "embed-8b@2048" not in out["retrieval_comparison"]
