"""NVIDIA editorial pre-review (ai/tasks/content_review.py), no network: minimal payloads,
stable hashes, structured result validation, outcome rules, deterministic duplicate and
self-reference checks, and the real AI Gateway against a mocked NVIDIA endpoint (success,
fallback, missing key, rate limit, server error, timeout, invalid output)."""
import asyncio
import copy
import importlib
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest  # noqa: E402

from ai.errors import AIError, MalformedOutput  # noqa: E402
from ai.tasks import content_review as cr  # noqa: E402
from content_batches import WORD_BATCHES  # noqa: E402
from content_batches.articles_p7 import ARTICLES_P7  # noqa: E402
from content_batches.scenarios_p7 import SCENARIOS_P7  # noqa: E402
from expression_content import COMPARISONS  # noqa: E402

WORD = {**WORD_BATCHES["p7-words-b1"][0], "provenance": "AI_GENERATED", "status": "REVIEW",
        "id": "w1", "audio": {"tts_url": "x"}, "phonetic": "/x/", "reviewed_by": None}
PV = {**next(e for e in WORD_BATCHES["p7-expressions"] if e["entry_type"] == "phrasal_verb"),
      "provenance": "AI_GENERATED", "status": "REVIEW"}
IDIOM = {**next(e for e in WORD_BATCHES["p7-expressions"] if e["entry_type"] == "idiom"),
         "provenance": "AI_GENERATED", "status": "REVIEW"}


def _good(kind, item, **over):
    checks = [{"code": c, "status": "pass", "note": "fine"} for c in cr.applicable_checks(kind, item)
              if not cr.CHECKS[c].get("rules")]
    return {"overall": "pass", "checks": checks, "issues": [], "suggestions": [], "confidence": 0.9,
            "uncertainties": [], "human_verification_important": False, **over}


class FakeGateway:
    def __init__(self, data, model="nemotron-super-vl"):
        self.data, self.model, self.calls = data, model, []

    async def run_json(self, task, messages, **kw):
        from types import SimpleNamespace
        self.calls.append((task, messages, kw))
        d = self.data(messages) if callable(self.data) else self.data
        return SimpleNamespace(data=d, provider="nvidia", model_key=self.model, model_id="nvidia/x", fallback_used=False)


def test_payload_is_minimal_content_only():
    p = cr.review_payload("word", WORD)
    assert p["headword"] == WORD["headword"] and p["simple_definition"]
    for k in ("id", "audio", "phonetic", "status", "provenance", "reviewed_by", "user_id", "email"):
        assert k not in p
    assert "phrasal" in cr.review_payload("word", PV) and cr.review_payload("word", IDIOM)["entry_type"] == "idiom"
    for kind, item in (("article", ARTICLES_P7[0]), ("scenario", SCENARIOS_P7[0]), ("comparison", COMPARISONS[0])):
        assert "status" not in cr.review_payload(kind, {**item, "status": "REVIEW"})
    msgs = cr.build_messages("word", PV)
    assert "phrasal_grammar" in msgs[1]["content"] and "Never invent IPA" in msgs[0]["content"]


def test_hash_is_stable_and_changes_with_content():
    h = cr.content_hash("word", WORD)
    assert h == cr.content_hash("word", copy.deepcopy(WORD)) and len(h) == 64
    assert h == cr.content_hash("word", {**WORD, "status": "PUBLISHED", "reviewed_by": "x"})   # not content
    assert h != cr.content_hash("word", {**WORD, "example": "Another sentence."})


def test_checks_cover_the_fifteen_editorial_questions_by_kind():
    assert len(cr.CHECKS) == 15
    assert "phrasal_grammar" in cr.applicable_checks("word", PV)
    assert "idiom_meaning" in cr.applicable_checks("word", IDIOM)
    assert "synonyms_antonyms" not in cr.applicable_checks("word", IDIOM)          # idioms have no opposites
    assert "questions_answerable" in cr.applicable_checks("article", ARTICLES_P7[0])
    assert {"scenario_realism", "questions_answerable"} <= set(cr.applicable_checks("scenario", SCENARIOS_P7[0]))
    assert "definition_accuracy" in cr.applicable_checks("comparison", COMPARISONS[0])


def test_parse_validates_and_never_accepts_pronunciation_or_status_suggestions():
    data = _good("word", WORD, suggestions=[
        {"field": "example", "suggested": "A better example sentence.", "reason": "clearer"},
        {"field": "ipa_uk", "suggested": "/x/"}, {"field": "status", "suggested": "PUBLISHED"},
        {"field": "etymology", "suggested": "from Latin"}, {"field": "simple_definition", "suggested": WORD["simple_definition"]}],
        checks=[{"code": "definition_accuracy", "status": "pass"}, {"code": "made_up", "status": "pass"},
                {"code": "grammar_pos", "status": "weird"}])
    p = cr.parse_result("word", WORD, data)
    assert [s["field"] for s in p["suggestions"]] == ["example"]
    s = p["suggestions"][0]
    assert s["original"] == WORD["example"] and s["acceptable"] is True
    assert "made_up" not in p["checks"]
    assert p["checks"]["grammar_pos"]["status"] == "uncertain"                     # invalid status -> not assessed
    for bad in (None, [], {"checks": []}, {"checks": [{"code": "nope", "status": "pass"}]}):
        with pytest.raises(MalformedOutput):
            cr.parse_result("word", WORD, bad)


def test_outcome_rules():
    ok = {"a": {"status": "pass"}}
    assert cr.decide(ok, [], ["AI_NOT_REVIEWED"], [], 0.9) == "ready_for_human_review"
    assert cr.decide(ok, [], ["MISSING_EXAMPLE"], [], 0.9) == "blocked"
    assert cr.decide({"a": {"status": "fail"}}, [], [], [], 0.9) == "needs_correction"
    assert cr.decide(ok, [{"severity": "high"}], [], [], 0.9) == "needs_correction"
    assert cr.decide({"a": {"status": "uncertain"}}, [], [], [], 0.9) == "uncertain"
    assert cr.decide(ok, [], [], ["is this British?"], 0.9) == "uncertain"
    assert cr.decide(ok, [], [], [], 0.3) == "uncertain"


def test_rule_checks_find_duplicates_and_self_references():
    a = {"headword": "alpha", "simple_definition": "to make something clear or easy to understand", "example": "x y"}
    b = {"headword": "beta", "simple_definition": "to make something clearer or easier to understand", "example": "z"}
    r = cr.rule_checks("word", a, [("alpha", a), ("beta", b)])
    assert r["duplicates"]["status"] == "fail" and "beta" in r["duplicates"]["note"]
    selfref = {**a, "synonyms": ["alpha"], "antonyms": ["gamma"], "related": []}
    assert cr.rule_checks("word", selfref, [])["circular_relations"]["status"] == "fail"
    both = {**a, "synonyms": ["gamma"], "antonyms": ["gamma"]}
    assert cr.rule_checks("word", both, [])["circular_relations"]["status"] == "fail"
    assert cr.rule_checks("word", WORD, [])["circular_relations"]["status"] == "pass"


def test_review_item_result_shape_and_human_review_always_required():
    gw = FakeGateway(_good("word", WORD))
    r = asyncio.run(cr.review_item(gw, "word", WORD, admin_id="admin-1"))
    assert r["outcome"] == "ready_for_human_review" and r["human_review_required"] is True
    assert r["model"] == "nemotron-super-vl" and r["provider"] == "nvidia" and r["prompt_version"] == cr.PROMPT_VERSION
    assert r["content_hash"] == cr.content_hash("word", WORD) and r["reviewed_at"]
    assert {c["code"] for c in r["checks"]} >= {"duplicates", "circular_relations", "definition_accuracy"}
    task, messages, kw = gw.calls[0]
    assert task == "content_review" and kw["admin_id"] == "admin-1"
    assert "user" not in json.dumps(cr.review_payload("word", WORD)).lower()
    idiom = asyncio.run(cr.review_item(FakeGateway(_good("word", IDIOM)), "word", IDIOM))
    assert idiom["human_verification_important"] is True                         # idioms: always look closely
    bad = asyncio.run(cr.review_item(FakeGateway(_good("article", ARTICLES_P7[0], checks=[
        {"code": "questions_answerable", "status": "fail", "note": "Q2 is not in the text"}])), "article",
        {**ARTICLES_P7[0]}))
    assert bad["outcome"] == "needs_correction" and bad["human_verification_important"] is True


# ---------------------------------------------------------------- real gateway, mocked NVIDIA HTTP
@pytest.fixture
def nvidia(monkeypatch, tmp_path):
    import httpx
    from ai import state_store
    from ai.providers import nvidia as nv
    gw_mod = importlib.import_module("ai.gateway")
    state_store.configure(str(tmp_path))
    monkeypatch.setattr(gw_mod, "RETRY_BACKOFF_S", 0)
    monkeypatch.setenv("NVIDIA_API_KEY", "test-key-not-real")
    calls = []
    behaviour = {"fn": None}
    real = httpx.AsyncClient

    def handler(request):
        body = json.loads(request.content)
        calls.append({"model": body["model"], "auth": request.headers.get("authorization")})
        return behaviour["fn"](body)

    monkeypatch.setattr(nv.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler)))
    yield behaviour, calls, gw_mod.gateway
    state_store.configure(None)


def _chat(content):
    import httpx
    return httpx.Response(200, json={"choices": [{"message": {"content": content}, "finish_reason": "stop"}],
                                     "usage": {"total_tokens": 10}})


def test_gateway_success_records_model(nvidia):
    behaviour, calls, gw = nvidia
    behaviour["fn"] = lambda body: _chat(json.dumps(_good("word", WORD)))
    r = asyncio.run(cr.review_item(gw, "word", WORD))
    assert r["model"] == "nemotron-super-vl" and r["outcome"] == "ready_for_human_review"
    assert calls[0]["model"] == "nvidia/nemotron-3.5-super-vl-120b-a12b"
    assert "test-key-not-real" not in json.dumps(r)                               # never in the result


def test_gateway_falls_back_after_rate_limit_and_invalid_output(nvidia):
    import httpx
    behaviour, calls, gw = nvidia
    seq = {"n": 0}

    def fn(body):
        seq["n"] += 1
        if "super-vl" in body["model"]:
            return httpx.Response(429, text="slow down")
        if "lightning" in body["model"]:
            return _chat("this is not json")
        return _chat(json.dumps(_good("word", WORD)))
    behaviour["fn"] = fn
    r = asyncio.run(cr.review_item(gw, "word", WORD))
    assert r["model"] == "nemotron-bolt" and r["fallback_used"] is True


@pytest.mark.parametrize("failure", ["rate_limit", "server_error", "timeout", "invalid_json", "wrong_shape"])
def test_gateway_failures_raise_and_never_return_a_fake_review(nvidia, failure):
    import httpx
    behaviour, _, gw = nvidia

    def fn(body):
        if failure == "rate_limit":
            return httpx.Response(429, text="limit")
        if failure == "server_error":
            return httpx.Response(503, text="down")
        if failure == "timeout":
            raise httpx.ReadTimeout("slow")
        if failure == "invalid_json":
            return _chat("{not json")
        return _chat(json.dumps({"checks": "nope"}))
    behaviour["fn"] = fn
    with pytest.raises(AIError):
        asyncio.run(cr.review_item(gw, "word", WORD))


def test_missing_key_means_no_call(nvidia, monkeypatch):
    behaviour, calls, gw = nvidia
    monkeypatch.delenv("NVIDIA_API_KEY")
    behaviour["fn"] = lambda body: _chat(json.dumps(_good("word", WORD)))
    with pytest.raises(AIError):
        asyncio.run(cr.review_item(gw, "word", WORD))
    assert calls == []
