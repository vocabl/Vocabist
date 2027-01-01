"""Sentence feedback: the Video 2 follow-up sentences, and the same verdict on every surface
(word page POST /words/{id}/sentence-feedback, Raman Sentence Coach, the deterministic check).
In process; the AI Gateway is stubbed (unavailable, or returning a chosen opinion)."""
import asyncio
import os
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import raman  # noqa: E402
import sentence_feedback as sf  # noqa: E402
import server  # noqa: E402
from ai.errors import AIError  # noqa: E402
from ai.gateway import gateway  # noqa: E402
from test_practice_flow import FakeRepo, USER  # noqa: E402

# (sentence, target word, expected verdict, expected corrected sentence or None)
CASES = [
    ("I want to achieve big.", "achieve", "unnatural", "I want to achieve big things."),
    ("I want to achieve big things.", "achieve", "acceptable", None),
    ("Does she want to come?", "want", "acceptable", None),
    ("If I were you, I would wait.", "wait", "acceptable", None),
    ("I waited an hour.", "wait", "acceptable", None),
    ("I ain't going there.", "go", "acceptable", None),          # informal, noted, not corrected
    ("The data are correct.", "correct", "acceptable", None),
    ("The data is correct.", "correct", "acceptable", None),
    ("She has went there.", "go", "grammar_error", "She has gone there."),
    ("i waited an hour", "wait", "style", None),   # missing capital/full stop: optional polish, no rewrite
    ("He go to school every day.", "go", "grammar_error", "He goes to school every day."),
    ("We discussed about the plan.", "discuss", "word_usage", "We discussed the plan."),
]
WORDS = {hw: {"id": hw, "headword": hw, "canonical_key": hw, "simple_definition": f"meaning of {hw}",
              "part_of_speech": "verb", "cefr": "B1", "topic": "everyday", "status": "PUBLISHED",
              "example": f"An example sentence for {hw}.", "relations": {}}
         for hw in {c[1] for c in CASES}}


class Repo(FakeRepo):
    def __init__(self):
        super().__init__()
        self.words.update(WORDS)


@pytest.fixture
def client(monkeypatch):
    repo = Repo()
    monkeypatch.setattr(server, "repo", repo)
    server._sentence_hits.clear()

    async def unavailable(task, messages, **kw):
        raise AIError("provider down")
    monkeypatch.setattr(gateway, "run_json", unavailable)
    server.app.dependency_overrides[server.get_current_user] = lambda: dict(USER)
    yield TestClient(server.app), repo
    server.app.dependency_overrides.clear()


@pytest.mark.parametrize("sentence,hw,verdict,corrected", CASES)
def test_same_verdict_on_word_page_raman_and_deterministic_check(client, sentence, hw, verdict, corrected):
    c, repo = client
    page = c.post(f"/api/words/{hw}/sentence-feedback", json={"sentence": sentence})
    assert page.status_code == 200, page.text
    fb = page.json()["feedback"]
    assert page.json()["verified"]["uses_word"] is True
    assert fb["verdict"]["type"] == verdict, fb
    assert fb["verdict"]["required"] is (verdict in ("grammar_error", "word_usage"))
    if corrected:
        assert fb["natural_version"]["text"] == corrected
    else:
        assert fb["natural_version"] is None
        assert fb["improvement"] is None or fb["improvement_type"] == "style"
    coach = raman.evaluate_sentence_deterministic(sentence, target_word=hw)
    assert coach["uses_target_word"] is True
    assert coach["verdict"] == verdict
    assert coach["corrected"] == corrected
    turn = asyncio.run(raman.generate_raman_turn(user_id="u1", user_message=sentence, mode="sentence_coach",
                                                 word=WORDS[hw], ai_gateway=None))
    assert turn["sentence_check"]["verdict"] == verdict
    if corrected:
        assert corrected in turn["reply"]
    if verdict not in ("grammar_error", "word_usage"):
        assert "Grammar correction" not in turn["reply"] and "Word choice correction" not in turn["reply"]
    assert repo.progress == {} and repo.xp == 0            # feedback never changes progress or XP


def test_informal_english_gets_a_note_not_a_correction(client):
    c, _ = client
    fb = c.post("/api/words/go/sentence-feedback", json={"sentence": "I ain't going there."}).json()["feedback"]
    assert fb["note"]["text"].startswith("“Ain't” is informal")
    assert fb["verdict"]["type"] == "acceptable" and fb["polish"] is None
    reply = asyncio.run(raman.generate_raman_turn(user_id="u1", user_message="I ain't going there.",
                                                  mode="sentence_coach", word=WORDS["go"]))["reply"]
    assert "**Informal English:**" in reply


def test_an_ai_that_corrects_an_accepted_variant_is_overruled(monkeypatch, client):
    c, _ = client

    async def pedantic(task, messages, **kw):
        return SimpleNamespace(data={"meaning_fits": True, "grammar_ok": False, "issue_type": "grammar_error",
                                     "did_well": "Clear.", "improvement": "Use 'is' with 'data'.",
                                     "natural_version": "The data is correct."})
    monkeypatch.setattr(gateway, "run_json", pedantic)
    fb = c.post("/api/words/correct/sentence-feedback", json={"sentence": "The data are correct."}).json()["feedback"]
    assert fb["verdict"]["type"] == "acceptable" and fb["improvement"] is None and fb["natural_version"] is None
    assert "Both “the data is” and “the data are” are correct" in fb["note"]["text"]


def test_a_real_error_the_ai_missed_is_still_reported(monkeypatch, client):
    c, _ = client

    async def lenient(task, messages, **kw):
        return SimpleNamespace(data={"meaning_fits": True, "grammar_ok": True, "issue_type": "none",
                                     "did_well": "Nice.", "improvement": ""})
    monkeypatch.setattr(gateway, "run_json", lenient)
    fb = c.post("/api/words/go/sentence-feedback", json={"sentence": "She has went there."}).json()["feedback"]
    assert fb["verdict"]["type"] == "grammar_error" and fb["natural_version"]["text"] == "She has gone there."


def test_target_word_detection_is_the_same_everywhere():
    for sentence, hw in [("She went home early.", "go"), ("He ran to school.", "run"), ("I gave up smoking.", "give up"),
                         ("She studied all night.", "study"), ("I was writing a letter.", "write"),
                         ("Could you turn the music down?", "turn down")]:
        assert server.sentence_uses_word(sentence, hw) is True, (sentence, hw)
        assert raman.evaluate_sentence_deterministic(sentence, target_word=hw)["uses_target_word"] is True
    assert not server.sentence_uses_word("He gave the book to me.", "give up")
    assert not raman.evaluate_sentence_deterministic("The report was clear.", target_word="lucid")["uses_target_word"]
