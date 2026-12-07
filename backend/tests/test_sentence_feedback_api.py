"""POST /words/{id}/sentence-feedback returns the six-part teacher feedback, labels AI parts,
skips the AI for sentences the server can already reject, and never changes progress.
In process; the AI Gateway is stubbed."""
import os
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import server  # noqa: E402
from ai.gateway import gateway  # noqa: E402
from test_practice_flow import FakeRepo, USER  # noqa: E402


@pytest.fixture
def env(monkeypatch):
    repo = FakeRepo()
    monkeypatch.setattr(server, "repo", repo)
    import rate_limit; rate_limit.reset_local()
    calls = []

    async def fake_run_json(task, messages, **kw):
        calls.append(messages)
        return SimpleNamespace(data={
            "meaning_fits": True, "grammar_ok": False, "did_well": "You used abate about the weather.",
            "improvement": "Use 'abated' for a finished change.", "natural_version": "The wind abated at night.",
            "why": "The past tense fits an event that is over."})
    monkeypatch.setattr(gateway, "run_json", fake_run_json)
    server.app.dependency_overrides[server.get_current_user] = lambda: dict(USER)
    yield TestClient(server.app), repo, calls
    server.app.dependency_overrides.clear()


def _post(c, sentence):
    r = c.post("/api/words/abate/sentence-feedback", json={"sentence": sentence})
    assert r.status_code == 200, r.text
    return r.json()


def test_six_parts_with_ai_labels_and_no_progress_change(env):
    c, repo, calls = env
    out = _post(c, "The wind abate at night.")
    fb = out["feedback"]
    assert fb["your_sentence"] == "The wind abate at night."
    assert fb["did_well"]["source"] == fb["improvement"]["source"] == fb["natural_version"]["source"] == "ai"
    assert fb["why"]["text"].startswith("The past tense") and fb["try_again"]["prompt"]
    assert out["ai"]["suggestion"] == "The wind abated at night."          # legacy field kept
    assert "Do not invent problems" in calls[0][1]["content"]
    assert repo.progress == {} and repo.xp == 0


def test_server_rejections_do_not_call_the_ai(env):
    c, _, calls = env
    out = _post(c, "The dog is brave today.")
    assert calls == [] and out["ai"] is None
    assert out["feedback"]["improvement"]["source"] == "verified"
    assert out["feedback"]["natural_version"] is None
