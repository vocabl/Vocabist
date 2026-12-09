"""Phase 7 (Speaking and Listening) through the API, in process. The pronunciation provider is
MOCKED (spa.assess is replaced); no Azure call is made and no real key is used, so these tests
show the server's handling, not that real scoring works.

- /speaking/status reports whether compressed (Android AAC) recordings can be converted;
- a provider failure gives the learner's hourly attempt back; "no speech" does not;
- a speaking attempt logs one event without audio or transcript and never creates progress,
  answers or daily-goal activity;
- a retried request id reaches the provider once;
- a listening session alternates single-word and sentence questions for words being learned,
  and a sentence question is scored by the server like any other answer."""
import base64
import os
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import pytest  # noqa: E402

import server  # noqa: E402
from ai import speech_assessment as spa  # noqa: E402
from test_phase6_api import env  # noqa: E402,F401
from test_paths_api import env as paths_env  # noqa: E402,F401
from test_speech_assessment import wav  # noqa: E402
import test_practice_flow as pf  # noqa: E402
from test_practice_flow import env as practice  # noqa: E402,F401

AUDIO = "data:audio/wav;base64," + base64.b64encode(wav(1)).decode()


@pytest.fixture
def configured(monkeypatch):
    monkeypatch.setenv("AZURE_SPEECH_KEY", "test-key-not-real")
    monkeypatch.setenv("AZURE_SPEECH_REGION", "westeurope")


def _body(rid, **kw):
    return {"kind": "word", "word_id": "abate", "audio": AUDIO, "request_id": rid, **kw}


def test_status_reports_whether_android_recordings_can_be_checked(env, configured, monkeypatch):
    c, _, _ = env
    monkeypatch.setattr(spa.shutil, "which", lambda name: None)
    st = c.get("/api/speaking/status").json()
    assert st["available"] is True and st["accepts_compressed"] is False
    monkeypatch.setattr(spa.shutil, "which", lambda name: "/usr/bin/ffmpeg")
    assert c.get("/api/speaking/status").json()["accepts_compressed"] is True


def test_unconfigured_speaking_is_503_and_never_calls_a_provider(env, monkeypatch):
    c, repo, _ = env
    monkeypatch.delenv("AZURE_SPEECH_KEY", raising=False)
    called = []

    async def fake(*a, **k):
        called.append(1)
    monkeypatch.setattr(spa, "assess", fake)
    assert c.post("/api/speaking/assess", json=_body("req_10000001")).status_code == 503
    assert called == [] and not [e for e in repo.events if e["event"] == "speaking_attempt"]


def test_a_failed_check_does_not_use_up_the_hourly_limit(env, configured, monkeypatch):
    c, repo, _ = env
    errors = {"n": 0}

    async def failing(audio, ref, lang, user_id=None):
        errors["n"] += 1
        raise spa.SpeechError("timeout", "The speech service took too long.")
    monkeypatch.setattr(spa, "assess", failing)
    monkeypatch.setitem(server.SPEAKING_LIMIT, "free", 1)
    for i in range(3):                                  # each failure gives the attempt back
        assert c.post("/api/speaking/assess", json=_body(f"req_2000000{i}")).status_code == 504
    assert errors["n"] == 3 and server._speak_hits.get("u1", []) == []

    async def silent(audio, ref, lang, user_id=None):
        raise spa.SpeechError("no_speech", "We couldn't hear any speech.")
    monkeypatch.setattr(spa, "assess", silent)
    assert c.post("/api/speaking/assess", json=_body("req_30000001")).status_code == 422
    assert len(server._speak_hits.get("u1", [])) == 1   # the service did check this one
    assert c.post("/api/speaking/assess", json=_body("req_30000002")).status_code == 429
    assert not [e for e in repo.events if e["event"] == "speaking_attempt"]


def test_an_assessed_attempt_logs_one_event_and_changes_no_progress(env, configured, monkeypatch):
    c, repo, _ = env
    calls = []

    async def fake(audio, ref, lang, user_id=None):
        calls.append(ref)
        return {"recognized_text": "the storm began to abate", "scores": {"pronunciation": 78, "accuracy": 80},
                "words": [{"word": "abate", "accuracy": 55, "issue": "mispronounced"}]}
    monkeypatch.setattr(spa, "assess", fake)
    r = c.post("/api/speaking/assess", json=_body("req_40000001"))
    again = c.post("/api/speaking/assess", json=_body("req_40000001"))
    assert r.status_code == 200 and again.json()["duplicate"] is True and calls == ["abate"]
    out = r.json()
    assert out["scores"] == {"pronunciation": 78, "accuracy": 80} and out["words"][0]["issue"] == "mispronounced"
    ev = [e for e in repo.events if e["event"] == "speaking_attempt"]
    assert len(ev) == 1
    assert not {"audio", "recognized_text", "reference_text"} & set(ev[0]["props"])
    assert {e["event"] for e in repo.events} == {"speaking_attempt"}      # no answer or session events
    assert repo.progress == {} and repo.xp == 0


def test_a_sentence_attempt_without_a_stored_sentence_is_409(env, configured, monkeypatch):
    c, repo, _ = env

    async def fake(*a, **k):
        raise AssertionError("the provider must not be called")
    monkeypatch.setattr(spa, "assess", fake)
    repo.words["abate"]["example"] = None
    repo.words["abate"]["easy_example"] = None
    assert c.post("/api/speaking/assess", json=_body("req_50000001", kind="sentence")).status_code == 409
    assert server._speak_hits.get("u1", []) == []


def test_listening_session_alternates_word_and_sentence_questions(practice):
    client, repo = practice
    now = datetime.now(timezone.utc)
    learning = {"status": "LEARNING", "times_seen": 2, "times_correct": 1, "mastery_score": 40,
                "last_reviewed_at": now - timedelta(days=1), "next_review_at": now - timedelta(hours=1)}
    repo.progress = {w: {"word_id": w, **learning} for w in ("abate", "gather", "wander", "argue")}
    s = pf._start(client, source="listening")
    modes = [q["mode"] for q in s["questions"]]
    assert set(modes) <= {"listening_choice", "listening_sentence"}
    assert "listening_choice" in modes and "listening_sentence" in modes
    sq = next(q for q in s["questions"] if q["mode"] == "listening_sentence")
    assert sq["audio"] is True and sq["audio_kind"] == "sentence" and sq["sentence"]
    assert isinstance(sq["example_index"], int)
    others = [o for o in sq["options"] if o != sq["headword"]]
    assert all(o.lower() not in sq["sentence"].lower().split() for o in others)
    # scored on the server from the rebuilt question, like any other answer
    r = pf._answer(client, sq, s["session_id"], sq["headword"])
    assert r.status_code == 200 and r.json()["correct"] is True
    assert pf._start(client, source="listening", audio=False)["count"] == 0
