"""AI Coach (POST /words/{id}/ai-coach) and provider readiness for NVIDIA: configured and
answering, missing key (honest 503, no provider call), provider errors, rate limiting,
timeouts and invalid output through the real AI Gateway with a mocked NVIDIA endpoint
(502, nothing stored or counted), cache and daily limit, minimal prompt, and no secret in
/capabilities or the admin readiness view."""
import copy
import importlib
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import pytest  # noqa: E402

import server  # noqa: E402
from test_paths_api import PathRepo, env as paths_env  # noqa: E402,F401

KEY = "test-key-not-real-0123456789"
GOOD = {"explanation": "Two warm sentences.", "example": "A fresh example.", "mnemonic": "A hook."}


class CoachRepo(PathRepo):
    def __init__(self):
        super().__init__()
        self.coach, self.coach_usage = {}, []

    async def get_ai_coach_content(self, wid): return copy.deepcopy(self.coach.get(wid))
    async def count_ai_coach_today(self, uid): return sum(1 for u in self.coach_usage if u["user_id"] == uid)
    async def insert_ai_coach_content(self, doc): self.coach[doc["word_id"]] = copy.deepcopy(doc)
    async def insert_ai_coach_usage(self, doc): self.coach_usage.append(copy.deepcopy(doc))


@pytest.fixture
def env(monkeypatch, paths_env, tmp_path):
    import httpx
    from ai import state_store
    from ai.providers import nvidia as nv
    c, _, who, admin = paths_env
    repo = CoachRepo()
    monkeypatch.setattr(server, "repo", repo)
    gw_mod = importlib.import_module("ai.gateway")
    monkeypatch.setattr(gw_mod, "RETRY_BACKOFF_S", 0)
    # paths_env replaces gateway.run_json with a failing stub; use the real gateway here
    monkeypatch.setattr(gw_mod.gateway, "run_json", type(gw_mod.gateway).run_json.__get__(gw_mod.gateway))
    state_store.configure(str(tmp_path))
    beh = {"fn": lambda body: httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(GOOD)},
                                                                   "finish_reason": "stop"}]})}
    sent = []
    real = httpx.AsyncClient

    def handler(request):
        sent.append({"body": json.loads(request.content), "auth": request.headers.get("authorization")})
        return beh["fn"](sent[-1]["body"])
    monkeypatch.setattr(nv.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler)))
    monkeypatch.delenv("NVIDIA_API_KEY", raising=False)
    yield c, repo, admin, beh, sent
    state_store.configure(None)


WID = "harbour"


def test_missing_key_is_honest_and_calls_nothing(env):
    c, repo, admin, _, sent = env
    r = c.post(f"/api/words/{WID}/ai-coach")
    assert r.status_code == 503 and r.json()["detail"] == "AI is not configured"
    assert c.get("/api/capabilities").json()["capabilities"]["ai_coach"] is False
    assert sent == [] and repo.coach == {} and repo.coach_usage == []


def test_configured_coach_answers_caches_and_sends_only_the_word(env, monkeypatch):
    c, repo, _, _, sent = env
    monkeypatch.setenv("NVIDIA_API_KEY", KEY)
    assert c.get("/api/capabilities").json()["capabilities"]["ai_coach"] is True
    r = c.post(f"/api/words/{WID}/ai-coach")
    assert r.status_code == 200, r.text
    assert r.json()["content"] == GOOD and r.json()["cached"] is False
    assert len(repo.coach_usage) == 1 and repo.xp == 0
    prompt = json.dumps(sent[0]["body"]["messages"])
    assert "harbour" in prompt and "s@example.com" not in prompt and "u1" not in prompt
    assert sent[0]["auth"] == f"Bearer {KEY}"                                     # key only in the header
    again = c.post(f"/api/words/{WID}/ai-coach")
    assert again.json()["cached"] is True and len(sent) == 1


@pytest.mark.parametrize("failure", ["rate_limit", "server_error", "timeout", "invalid_json", "wrong_shape", "auth"])
def test_provider_failures_give_a_friendly_error_and_store_nothing(env, monkeypatch, failure):
    import httpx
    c, repo, _, beh, sent = env
    monkeypatch.setenv("NVIDIA_API_KEY", KEY)

    def fn(body):
        if failure == "rate_limit":
            return httpx.Response(429, text="limit")
        if failure == "server_error":
            return httpx.Response(500, text="boom")
        if failure == "auth":
            return httpx.Response(401, text="bad key")
        if failure == "timeout":
            raise httpx.ReadTimeout("slow")
        content = "not json" if failure == "invalid_json" else json.dumps({"explanation": ""})
        return httpx.Response(200, json={"choices": [{"message": {"content": content}, "finish_reason": "stop"}]})
    beh["fn"] = fn
    r = c.post(f"/api/words/{WID}/ai-coach")
    assert r.status_code == 502 and KEY not in r.text
    assert repo.coach == {} and repo.coach_usage == []                           # a failure is not counted
    assert len(sent) >= 1


def test_daily_limit(env, monkeypatch):
    c, repo, _, _, _ = env
    monkeypatch.setenv("NVIDIA_API_KEY", KEY)
    repo.coach_usage = [{"user_id": "u1"}] * 3
    assert c.post(f"/api/words/{WID}/ai-coach").status_code == 402


def test_readiness_follows_backend_configuration_without_values(env, monkeypatch):
    c, _, admin, _, _ = env
    H = {"Authorization": "Bearer admin"}
    d = admin.get("/api/admin/providers/readiness", headers=H).json()
    nv = {p["id"]: p for p in d["providers"]}["nvidia"]
    assert nv["configured"] is False and nv["missing"] == ["NVIDIA_API_KEY"]
    monkeypatch.setenv("NVIDIA_API_KEY", KEY)
    raw = admin.get("/api/admin/providers/readiness", headers=H).text
    assert KEY not in raw and "nvapi-" not in raw
    assert {p["id"]: p for p in json.loads(raw)["providers"]}["nvidia"]["configured"] is True
    caps = c.get("/api/capabilities").text
    assert KEY not in caps and json.loads(caps)["capabilities"]["ai_coach"] is True
    st = admin.get("/api/admin/prereview/status", headers=H)
    assert st.status_code == 200 and KEY not in st.text
