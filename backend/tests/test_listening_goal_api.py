"""Listening and speaking never count toward the daily goal (in process; Phase 6 fake repo).

"Listen to all words" on the Learn New Words intro, the per-word listen buttons and the Listen
& Repeat screen only read /words/{id}/audio; a pronunciation check (/speaking/assess, with a
provider) records a speaking_attempt event. None of them writes progress, XP or an answer, so
the words-practised count on Home stays where it was. Only answered questions count."""
import base64
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import server  # noqa: E402
from ai import speech_assessment as spa  # noqa: E402
from test_phase6_api import env, paths_env  # noqa: E402,F401


def _today(c):
    return c.get("/api/home/summary").json()["today"]


def test_listening_and_speaking_leave_the_daily_goal_unchanged(env, monkeypatch):
    c, repo, _ = env
    before = _today(c)

    async def ok(url):
        return True
    monkeypatch.setattr(server, "audio_url_ok", ok)
    repo.words["abate"]["audio"] = {"tts_url": "/api/tts/abate.mp3"}
    for _ in range(3):                                   # "Listen to all words", then single replays
        a = c.get("/api/words/abate/audio").json()
        assert a["available"] is True and a["tts_url"]

    from test_speech_assessment import wav
    monkeypatch.setenv("AZURE_SPEECH_KEY", "test-key-not-real")
    monkeypatch.setenv("AZURE_SPEECH_REGION", "westeurope")

    async def fake_assess(audio, ref, lang, user_id=None):
        return {"recognized_text": "abate", "scores": {"accuracy": 90}, "words": []}
    monkeypatch.setattr(spa, "assess", fake_assess)
    audio = "data:audio/wav;base64," + base64.b64encode(wav(1)).decode()
    r = c.post("/api/speaking/assess", json={"kind": "word", "word_id": "abate", "audio": audio,
                                             "request_id": "req_goal_0001"})
    assert r.status_code == 200

    after = _today(c)
    assert after["words_practiced"] == before["words_practiced"]
    assert after["answered"] == before["answered"]
    assert repo.progress == {} and repo.xp == 0
    assert not [e for e in repo.events if e["event"] in ("answer_submitted", "session_completed")]
