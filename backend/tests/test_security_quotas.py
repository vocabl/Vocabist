"""Security regression tests, batch 2 (audit 2026-12-07): SEC-08 AI quotas and request limits,
SEC-06 PDF handling. Real sign-in against an in-memory repository; the AI Gateway and the
network are stubbed, so these tests cost nothing and can be run anywhere."""
import asyncio
import os
import sys
import time
from datetime import datetime, timezone
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, HERE)

import rate_limit  # noqa: E402
import server  # noqa: E402
from ai.errors import AIError  # noqa: E402
from ai.gateway import gateway  # noqa: E402
from ai.tasks import multimodal, semantic_search  # noqa: E402
from security_fakes import ContentRepo  # noqa: E402

PW = "correct-horse-1"
PNG = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4nGNgYGD4DwABBAEAHQ4e2QAAAABJRU5ErkJggg=="


@pytest.fixture
def env(monkeypatch):
    repo = ContentRepo()
    repo.add_user("free1", "free1@example.org", PW, verified=True)
    repo.add_user("free2", "free2@example.org", PW, verified=True)
    repo.add_user("pro1", "pro1@example.org", PW, tier="pro", verified=True)
    monkeypatch.setattr(server, "repo", repo)
    monkeypatch.setenv("NVIDIA_API_KEY", "test-not-a-key")
    for v in [k for k in os.environ if k.startswith(("RL_", "TRUSTED_PROXY"))]:
        monkeypatch.delenv(v)
    # keep request-rate limits out of the way unless a test is about them
    monkeypatch.setenv("RL_VISUAL_EXTRACT_RATE", "1000/60")
    monkeypatch.setenv("RL_LOGIN_FAIL_IP", "1000/60")
    c = TestClient(server.app)
    tokens = {}

    def who(name):
        if name not in tokens:
            r = c.post("/api/auth/login", json={"email": f"{name}@example.org", "password": PW})
            assert r.status_code == 200, r.text
            tokens[name] = {"Authorization": "Bearer " + r.json()["token"]}
        return tokens[name]
    yield c, repo, who
    server.app.dependency_overrides.clear()


class Provider:
    """Counts paid calls. `delay` widens any race window."""
    def __init__(self, delay=0.0):
        self.calls = 0
        self.delay = delay
        self.fail = False


@pytest.fixture
def vision(monkeypatch):
    p = Provider()

    async def fake_extract(image, *, max_words=15, instruction="", user_id=None, **kw):
        p.calls += 1
        if p.delay:
            await asyncio.sleep(p.delay)
        if p.fail:
            raise AIError("provider down")
        return {"entries": [], "model_key": "m", "provider": "nvidia", "fallback_used": False}
    monkeypatch.setattr(multimodal, "extract_from_image", fake_extract)
    return p


def extract(c, h, **body):
    return c.post("/api/visual-capture/extract", json={"image": PNG, **body}, headers=h)


# ------------------------------------------------------------------ SEC-08 visual capture
def test_free_user_gets_an_allowance_then_a_clear_quota_error(env, vision):
    c, repo, who = env
    h = who("free1")
    assert [extract(c, h).status_code for _ in range(3)] == [200, 200, 200]
    r = extract(c, h)
    assert r.status_code == 429
    d = r.json()["detail"]
    assert d["code"] == "QUOTA_EXCEEDED" and d["feature"] == "q_visual_extract" and d["limit"] == 3
    assert d["upgrade"] is True and d["resets_at"].endswith("+00:00") and "Upgrade" in d["message"]
    assert int(r.headers["Retry-After"]) > 0
    assert vision.calls == 3                                # the provider was never called for the 4th


def test_other_free_users_have_their_own_allowance(env, vision):
    c, _, who = env
    for _ in range(3):
        extract(c, who("free1"))
    assert extract(c, who("free1")).status_code == 429
    assert extract(c, who("free2")).status_code == 200


def test_pro_user_has_the_larger_allowance(env, vision):
    c, _, who = env
    codes = [extract(c, who("pro1")).status_code for _ in range(8)]
    assert codes == [200] * 8
    r = extract(c, who("pro1"))
    assert r.status_code == 200


def test_pro_user_hits_the_pro_limit_and_is_not_offered_an_upgrade(env, vision, monkeypatch):
    c, _, who = env
    monkeypatch.setenv("RL_Q_VISUAL_EXTRACT_PRO", "5")
    codes = [extract(c, who("pro1")).status_code for _ in range(6)]
    assert codes == [200] * 5 + [429]
    assert extract(c, who("pro1")).json()["detail"]["upgrade"] is False


def test_limits_are_configurable_without_a_code_change(env, vision, monkeypatch):
    c, _, who = env
    monkeypatch.setenv("RL_Q_VISUAL_EXTRACT_FREE", "1")
    assert extract(c, who("free1")).status_code == 200
    assert extract(c, who("free1")).status_code == 429


def test_unauthenticated_requests_never_reach_a_provider(env, vision):
    c, _, _ = env
    for path, body in [("/api/visual-capture/extract", {"image": PNG}), ("/api/visual-capture/import", {"words": [{"headword": "abate"}]}),
                       ("/api/words/import", {"headword": "abate"}), ("/api/practice/build", {"word_ids": ["w1"]}),
                       ("/api/extract", {"text": "hello world"}), ("/api/translate", {"text": "a", "target_language": "fr"})]:
        assert c.post(path, json=body).status_code == 401, path
    for path in ["/api/lookup?word=abate", "/api/search/hybrid?q=abate", "/api/words/w1/ai-coach"]:
        assert c.get(path).status_code in (401, 405), path
    assert vision.calls == 0


def test_invalid_requests_are_refused_before_any_allowance_or_provider_is_used(env, vision):
    c, _, who = env
    h = who("free1")
    assert c.post("/api/visual-capture/extract", json={"image": "not a data url"}, headers=h).status_code == 400
    assert c.post("/api/visual-capture/extract", json={"image": "data:image/png;base64,AAAAAAAAAAAAAAAA"}, headers=h).status_code == 400
    assert c.post("/api/visual-capture/extract", json={"image": "data:text/html;base64,PGI+"}, headers=h).status_code == 400
    assert extract(c, h, max_words="lots").status_code == 422
    assert extract(c, h, instruction="x" * 301).status_code == 422
    assert c.post("/api/visual-capture/extract", json={"image": "data:image/png;base64," + "A" * (10 * 1024 * 1024 + 1)}, headers=h).status_code in (400, 413)
    assert vision.calls == 0
    assert [extract(c, h).status_code for _ in range(3)] == [200, 200, 200]      # allowance untouched


def test_a_failed_provider_call_gives_the_allowance_back(env, vision):
    c, _, who = env
    h = who("free1")
    vision.fail = True
    assert [extract(c, h).status_code for _ in range(5)] == [502] * 5
    vision.fail = False
    assert [extract(c, h).status_code for _ in range(3)] == [200] * 3


def test_request_rate_is_limited_separately_from_the_daily_allowance(env, vision, monkeypatch):
    c, _, who = env
    monkeypatch.setenv("RL_VISUAL_EXTRACT_RATE", "2/60")
    monkeypatch.setenv("RL_Q_VISUAL_EXTRACT_FREE", "50")
    codes = [extract(c, who("free1")).status_code for _ in range(4)]
    assert codes == [200, 200, 429, 429]


def test_concurrent_requests_cannot_exceed_the_allowance(env, vision):
    """20 simultaneous scans against an allowance of 3: exactly 3 reach the paid provider."""
    c, repo, who = env
    h = who("free1")
    vision.delay = 0.05

    async def go():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=server.app), base_url="http://t") as ac:
            rs = await asyncio.gather(*[ac.post("/api/visual-capture/extract", json={"image": PNG}, headers=h) for _ in range(20)])
        return [r.status_code for r in rs]
    codes = asyncio.run(go())
    assert codes.count(200) == 3 and codes.count(429) == 17, codes
    assert vision.calls == 3


def test_quota_resets_at_midnight_utc(env, vision, monkeypatch):
    c, repo, who = env
    h = who("free1")
    for _ in range(3):
        extract(c, h)
    assert extract(c, h).status_code == 429
    real = datetime.now(timezone.utc)

    class Tomorrow(datetime):
        @classmethod
        def now(cls, tz=None):
            return real.replace(tzinfo=timezone.utc) + __import__("datetime").timedelta(days=1)
    monkeypatch.setattr(rate_limit, "datetime", Tomorrow)
    import security_fakes
    monkeypatch.setattr(security_fakes, "time", SimpleNamespace(time=lambda: real.timestamp() + 86400, perf_counter=time.perf_counter))
    assert extract(c, h).status_code == 200


def test_the_shared_store_holds_the_allowance_across_a_restart(env, vision):
    c, repo, who = env
    h = who("free1")
    for _ in range(3):
        extract(c, h)
    rate_limit.reset_local()                                  # process restarted
    assert extract(c, h).status_code == 429
    assert vision.calls == 3


def test_store_outage_keeps_enforcing_the_allowance_locally(env, vision):
    c, repo, who = env
    h = who("free1")
    repo.fail = True
    codes = [extract(c, h).status_code for _ in range(5)]
    assert codes == [200, 200, 200, 429, 429]


# ------------------------------------------------------------------ visual import
def test_visual_import_keeps_only_bounded_text_fields_and_decides_status_itself(env, monkeypatch):
    c, repo, who = env
    seen = {}

    async def fake_bulk(r, words, provenance, **kw):
        seen["words"], seen["prov"] = words, provenance
        return {"total": len(words), "created": len(words), "exists": 0, "rejected": 0, "results": []}
    monkeypatch.setattr(server, "bulk_ingest", fake_bulk)
    payload = {"words": [
        {"headword": "  Abate!! ", "simple_definition": "to lessen " * 100, "status": "PUBLISHED", "provenance": "CURATED",
         "id": "evil", "nested": {"a": 1}, "detected_context": "The storm began to abate.", "exam_relevance": ["gre"]},
        {"headword": "x"}, "not a dict", {"headword": "<script>alert(1)</script>"}]}
    r = c.post("/api/visual-capture/import", json=payload, headers=who("free1"))
    assert r.status_code == 200, r.text
    assert seen["prov"] == "AI_GENERATED"
    w = seen["words"][0]
    assert w["headword"] == "abate" and w["example"] == "The storm began to abate."
    assert len(w["simple_definition"]) <= 400
    assert not ({"status", "provenance", "id", "nested"} & set(w)) and w["exam_relevance"] == []
    assert [x["headword"] for x in seen["words"]] == ["abate", "scriptalertscript"]   # junk dropped, markup characters stripped (it then fails validation downstream)


def test_visual_import_is_rate_limited_and_needs_real_words(env, monkeypatch):
    c, repo, who = env
    monkeypatch.setenv("RL_VISUAL_IMPORT_USER_FREE", "2/3600")

    async def fake_bulk(r, words, provenance, **kw):
        return {"total": len(words), "created": 1, "exists": 0, "rejected": 0, "results": []}
    monkeypatch.setattr(server, "bulk_ingest", fake_bulk)
    h = who("free1")
    ok = {"words": [{"headword": "abate"}]}
    assert c.post("/api/visual-capture/import", json={"words": []}, headers=who("free2")).status_code == 400
    assert c.post("/api/visual-capture/import", json={"words": [{"nothing": 1}]}, headers=who("free2")).status_code == 422
    assert [c.post("/api/visual-capture/import", json=ok, headers=h).status_code for _ in range(4)] == [200, 200, 429, 429]


# ------------------------------------------------------------------ semantic search
@pytest.fixture
def embeds(monkeypatch):
    calls = []

    async def fake_embed(query, **kw):
        calls.append(query)
        return {"vector": [], "dimensions": 0, "model_key": None, "provider": None}
    monkeypatch.setattr(semantic_search, "embed_query", fake_embed)
    return calls


def test_semantic_search_degrades_to_text_search_when_the_allowance_is_used(env, embeds, monkeypatch):
    c, repo, who = env
    monkeypatch.setenv("RL_Q_SEMANTIC_SEARCH_FREE", "2")
    h = who("free1")
    outs = [c.get(f"/api/search/hybrid?q=word{ch}", headers=h) for ch in "abcd"]
    assert [o.status_code for o in outs] == [200] * 4                    # search keeps working
    assert len(embeds) == 2                                              # only 2 paid embeddings
    assert [bool(o.json().get("semantic_limited")) for o in outs] == [False, False, True, True]
    assert outs[3].json()["words"], "exact search results are still returned"


def test_pro_search_allowance_is_larger(env, embeds, monkeypatch):
    c, repo, who = env
    monkeypatch.setenv("RL_Q_SEMANTIC_SEARCH_FREE", "1")
    monkeypatch.setenv("RL_Q_SEMANTIC_SEARCH_PRO", "10")
    for ch in "abcde":
        assert not c.get(f"/api/search/hybrid?q=word{ch}", headers=who("pro1")).json().get("semantic_limited")


def test_repeated_identical_queries_are_embedded_once(env, monkeypatch):
    c, repo, who = env
    calls = []

    async def fake_embed(query, **kw):
        calls.append(query)
        return {"vector": [0.1], "dimensions": 1, "model_key": None, "provider": None}
    monkeypatch.setattr(semantic_search, "embed_query", fake_embed)
    h = who("free1")
    for _ in range(4):
        c.get("/api/search/hybrid?q=Calm%20Down", headers=h)
    assert len(calls) == 1


def test_search_input_is_bounded_and_rate_limited(env, embeds, monkeypatch):
    c, repo, who = env
    h = who("free1")
    assert c.get("/api/search/hybrid?q=" + "a" * 201, headers=h).status_code == 422
    assert c.get("/api/search/hybrid?q=%20%20%20", headers=h).status_code == 422
    assert c.get("/api/words?search=" + "a" * 101, headers=h).status_code == 422
    assert c.get("/api/words?offset=-1", headers=h).status_code == 422
    monkeypatch.setenv("RL_SEARCH_USER", "3/60")
    rate_limit.reset_local()
    repo.rows.clear()
    codes = [c.get("/api/search/hybrid?q=ab", headers=h).status_code for _ in range(5)]
    assert codes == [200, 200, 200, 429, 429]


# ------------------------------------------------------------------ lookup / import / practice build
@pytest.fixture
def dictionary(monkeypatch):
    """Free dictionary: nothing found (so the AI fallback is what costs money). The AI answers."""
    calls = []

    class Resp:
        status_code = 404

        def json(self):
            return []

    class Client:
        def __init__(self, *a, **k): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *a): return False
        async def get(self, *a, **k): return Resp()
    monkeypatch.setattr(server.httpx, "AsyncClient", Client)

    async def fake_run_json(task, messages, **kw):
        calls.append(messages[-1]["content"])
        return SimpleNamespace(data={"simple_definition": "a made-up meaning", "phonetic": "/x/", "example": "An example.",
                                     "part_of_speech": "noun"})
    monkeypatch.setattr(gateway, "run_json", fake_run_json)
    return calls


def test_lookup_serves_bank_words_without_any_allowance(env, dictionary):
    c, repo, who = env
    h = who("free1")
    for _ in range(30):
        assert c.get("/api/lookup?word=worda", headers=h).json()["in_bank"] is True
    assert dictionary == []


def test_lookup_ai_fallback_has_a_daily_allowance_and_degrades_politely(env, dictionary, monkeypatch):
    c, _, who = env
    monkeypatch.setenv("RL_Q_AI_DEFINE_FREE", "2")
    h = who("free1")
    outs = [c.get(f"/api/lookup?word=zz{ch}", headers=h) for ch in "abcd"]
    assert [o.status_code for o in outs] == [200] * 4
    assert [o.json().get("found") for o in outs] == [True, True, False, False]
    assert outs[2].json()["ai_limited"] is True and "allowance" in outs[2].json()["message"]
    assert len(dictionary) == 2


def test_lookup_caches_ai_answers_so_repeats_are_free(env, dictionary, monkeypatch):
    c, _, who = env
    monkeypatch.setenv("RL_Q_AI_DEFINE_FREE", "1")
    h = who("free1")
    for _ in range(5):
        assert c.get("/api/lookup?word=zzq", headers=h).json()["found"] is True
    assert len(dictionary) == 1


def test_other_students_reuse_a_cached_definition_without_spending_theirs(env, dictionary, monkeypatch):
    c, _, who = env
    monkeypatch.setenv("RL_Q_AI_DEFINE_FREE", "1")
    assert c.get("/api/lookup?word=zzr", headers=who("free1")).json()["found"] is True
    assert c.get("/api/lookup?word=zzr", headers=who("free2")).json()["found"] is True
    assert len(dictionary) == 1


def test_pro_students_have_a_larger_ai_dictionary_allowance(env, dictionary, monkeypatch):
    c, _, who = env
    monkeypatch.setenv("RL_Q_AI_DEFINE_FREE", "1")
    monkeypatch.setenv("RL_Q_AI_DEFINE_PRO", "5")
    outs = [c.get(f"/api/lookup?word=zy{ch}", headers=who("pro1")).json()["found"] for ch in "abcd"]
    assert outs == [True] * 4


def test_import_returns_a_clear_429_when_the_ai_allowance_is_used(env, dictionary, monkeypatch):
    c, repo, who = env
    monkeypatch.setenv("RL_Q_AI_DEFINE_FREE", "1")

    async def fake_ingest(r, raw, provenance=None, **kw):
        return {"id": raw["headword"]}
    monkeypatch.setattr(server, "ingest_word", fake_ingest)
    h = who("free1")
    assert c.post("/api/words/import", json={"headword": "zza"}, headers=h).status_code == 200
    r = c.post("/api/words/import", json={"headword": "zzb"}, headers=h)
    assert r.status_code == 429 and r.json()["detail"]["code"] == "QUOTA_EXCEEDED"
    assert c.post("/api/words/import", json={"headword": "x" * 61}, headers=h).status_code == 422


def test_import_and_lookup_request_rates_are_limited(env, dictionary, monkeypatch):
    c, _, who = env
    h = who("free1")
    monkeypatch.setenv("RL_LOOKUP_USER", "3/60")
    assert [c.get("/api/lookup?word=worda", headers=h).status_code for _ in range(5)] == [200, 200, 200, 429, 429]
    monkeypatch.setenv("RL_IMPORT_USER", "2/60")
    codes = [c.post("/api/words/import", json={"headword": "worda"}, headers=h).status_code for _ in range(4)]
    assert codes == [200, 200, 429, 429]


def test_practice_build_is_rate_limited_and_bounded(env, monkeypatch):
    c, _, who = env
    h = who("free1")
    assert c.post("/api/practice/build", json={"word_ids": ["a"] * 51}, headers=h).status_code == 422
    monkeypatch.setenv("RL_PRACTICE_BUILD_USER", "2/60")
    codes = [c.post("/api/practice/build", json={"word_ids": []}, headers=h).status_code for _ in range(4)]
    assert codes == [200, 200, 429, 429]


def test_practice_build_stops_spending_ai_when_the_allowance_is_used(env, dictionary, monkeypatch):
    c, repo, who = env
    monkeypatch.setenv("RL_Q_AI_DEFINE_FREE", "2")

    async def fake_ingest(r, raw, provenance=None, **kw):
        return {"id": None}
    monkeypatch.setattr(server, "ingest_word", fake_ingest)
    r = c.post("/api/practice/build", json={"word_ids": [f"qq{ch}" for ch in "abcdefgh"]}, headers=who("free1"))
    assert r.status_code == 200 and len(dictionary) == 2


# ------------------------------------------------------------------ AI coach, translate, sentence feedback
@pytest.fixture
def coach_ai(monkeypatch):
    p = Provider()

    async def fake_run_json(task, messages, **kw):
        p.calls += 1
        await asyncio.sleep(p.delay)
        if p.fail:
            raise AIError("down")
        return SimpleNamespace(data={"explanation": "e", "example": "x", "mnemonic": "m"})
    monkeypatch.setattr(gateway, "run_json", fake_run_json)
    return p


def test_ai_coach_free_allowance_is_three_a_day_with_the_existing_402(env, coach_ai):
    c, repo, who = env
    h = who("free1")
    codes = [c.post(f"/api/words/w{i}/ai-coach", headers=h).status_code for i in range(1, 6)]
    assert codes == [200, 200, 200, 402, 402]
    assert coach_ai.calls == 3
    # an already generated explanation is shared by everyone and costs nothing
    assert c.post("/api/words/w1/ai-coach", headers=h).json()["cached"] is True


def test_ai_coach_parallel_requests_cannot_beat_the_limit(env, coach_ai):
    """The old check read the count, called the model, then wrote the usage row: parallel
    requests all passed. Now the allowance is taken atomically first."""
    c, repo, who = env
    h = who("free1")
    coach_ai.delay = 0.05

    async def go():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=server.app), base_url="http://t") as ac:
            rs = await asyncio.gather(*[ac.post(f"/api/words/w{i}/ai-coach", headers=h) for i in range(1, 11)])
        return [r.status_code for r in rs]
    codes = asyncio.run(go())
    assert codes.count(200) == 3 and codes.count(402) == 7, codes
    assert coach_ai.calls == 3


def test_ai_coach_pro_is_not_limited_and_failures_refund(env, coach_ai):
    c, repo, who = env
    assert [c.post(f"/api/words/w{i}/ai-coach", headers=who("pro1")).status_code for i in range(1, 5)] == [200] * 4
    h = who("free1")
    coach_ai.fail = True
    assert [c.post(f"/api/words/w{i}/ai-coach", headers=h).status_code for i in range(5, 10)] == [502] * 5
    coach_ai.fail = False
    assert [c.post(f"/api/words/w{i}/ai-coach", headers=h).status_code for i in range(10, 13)] == [200] * 3


def test_translate_hourly_limit_by_tier(env, monkeypatch):
    c, repo, who = env
    from ai.tasks import translation

    async def fake_translate(text, **kw):
        return {"translation": "x", "source_language": "en", "detected_source_language": "en", "target_language": "fr", "cached": False}
    monkeypatch.setattr(translation, "translate", fake_translate)
    monkeypatch.setenv("RL_TRANSLATE_USER_FREE", "2/3600")
    body = {"text": "hello", "target_language": "fr"}
    codes = [c.post("/api/translate", json=body, headers=who("free1")).status_code for _ in range(4)]
    assert codes == [200, 200, 429, 429]
    assert c.post("/api/translate", json=body, headers=who("pro1")).status_code == 200


def test_sentence_feedback_degrades_to_server_checks_when_the_hourly_limit_is_used(env, monkeypatch):
    c, repo, who = env
    calls = []

    async def fake_run_json(task, messages, **kw):
        calls.append(1)
        return SimpleNamespace(data={})
    monkeypatch.setattr(gateway, "run_json", fake_run_json)
    monkeypatch.setenv("RL_SENTENCE_USER_FREE", "2/3600")
    h = who("free1")
    outs = [c.post("/api/words/w1/sentence-feedback", json={"sentence": "I will worda the plan today."}, headers=h).json() for _ in range(4)]
    assert len(calls) == 2
    assert outs[3]["ai_unavailable_reason"] == "Hourly feedback limit reached" and "verified" in outs[3]


# ------------------------------------------------------------------ text and PDF import (SEC-06)
def make_pdf(text="abandon benevolent candid"):
    stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET"
    objs = ["<< /Type /Catalog /Pages 2 0 R >>", "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
            f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream", "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out, offs = b"%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        offs.append(len(out))
        out += f"{i} 0 obj\n{o}\nendobj\n".encode()
    x = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode() + b"".join(f"{o:010d} 00000 n \n".encode() for o in offs)
    return out + f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{x}\n%%EOF\n".encode()


def pdf(c, h, data, name="a.pdf", ctype="application/pdf"):
    return c.post("/api/extract-pdf", files={"file": (name, data, ctype)}, headers=h)


def test_pdf_happy_path_still_works(env):
    c, _, who = env
    r = pdf(c, who("free1"), make_pdf())
    assert r.status_code == 200 and r.json()["counts"]["new"] >= 3


def test_pdf_content_not_name_or_declared_type_decides(env):
    c, _, who = env
    h = who("free1")
    assert pdf(c, h, b"<html><script>alert(1)</script></html>", name="evil.pdf").status_code == 415
    assert pdf(c, h, b"MZ\x90\x00 not a pdf at all", name="a.pdf").status_code == 415
    assert pdf(c, h, make_pdf(), name="../../etc/passwd", ctype="text/plain").status_code == 200   # name is never used
    assert pdf(c, h, b"%PDF-1.4\n garbage that is not a pdf").status_code == 400


def test_pdf_size_limit_is_enforced_without_trusting_headers(env):
    c, _, who = env
    r = pdf(c, who("free1"), b"%PDF-" + b"0" * (8 * 1024 * 1024 + 10))
    assert r.status_code == 413


def test_pdf_parsing_runs_off_the_event_loop_and_times_out(env, monkeypatch):
    c, _, who = env
    h = who("free1")
    monkeypatch.setattr(server, "_extract_pdf_text", lambda data: (time.sleep(0.4), "abandon benevolent candid")[1])

    async def go():
        gaps, stop = [], False

        async def ticker():
            last = time.perf_counter()
            while not stop:
                await asyncio.sleep(0.01)
                now = time.perf_counter(); gaps.append(now - last); last = now
        t = asyncio.create_task(ticker())
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=server.app), base_url="http://t") as ac:
            r = await ac.post("/api/extract-pdf", files={"file": ("a.pdf", make_pdf(), "application/pdf")}, headers=h)
        stop = True
        await t
        return r.status_code, max(gaps)
    status, worst = asyncio.run(go())
    assert status == 200 and worst < 0.2, (status, worst)
    monkeypatch.setattr(server, "PDF_EXTRACT_TIMEOUT_S", 0.05)
    assert pdf(c, h, make_pdf()).status_code == 422


def test_pdf_and_text_imports_are_rate_limited_and_text_is_bounded(env, monkeypatch):
    c, _, who = env
    h = who("free1")
    monkeypatch.setenv("RL_EXTRACT_PDF_USER_FREE", "2/3600")
    assert [pdf(c, h, make_pdf()).status_code for _ in range(3)] == [200, 200, 429]
    assert c.post("/api/extract", json={"text": "x" * 50_001}, headers=h).status_code == 422
    monkeypatch.setenv("RL_EXTRACT_TEXT_USER_FREE", "2/3600")
    assert [c.post("/api/extract", json={"text": "abandon benevolent"}, headers=h).status_code for _ in range(3)] == [200, 200, 429]
