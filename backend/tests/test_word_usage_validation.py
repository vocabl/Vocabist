"""content_quality.uses_word: a sentence uses a word only through the word itself or its
inflections, never through a longer word that starts with it ("developer" for "develop").

The rule is shared by the word page (POST /api/words/{id}/sentence-feedback), Raman's
Sentence Coach, the content publish gates and the dataset validators.
"""
import asyncio
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import content_quality as cq  # noqa: E402
import raman  # noqa: E402
import sentence_feedback as sf  # noqa: E402

USES = [
    # 1-4. exact, case, inflections
    ("I want to develop a mobile app.", "develop", None),
    ("Develop your listening every day.", "develop", None),
    ("DEVELOP", "develop", None),
    ("She developed a new plan last year.", "develop", None),
    ("They are developing a new product.", "develop", None),
    ("He develops games for phones.", "develop", None),
    # 7. punctuation around the word
    ("Develop, test, repeat.", "develop", None),
    ("“Develop!” she said.", "develop", None),
    ("(develop)", "develop", None),
    ("Did they develop it?", "develop", None),
    # other regular and irregular inflections
    ("She studied all night.", "study", None),
    ("He stopped at the corner.", "stop", None),
    ("We are travelling to Rome.", "travel", None),
    ("We traveled by train.", "travel", None),
    ("She visited her aunt.", "visit", None),
    ("He is making dinner.", "make", None),
    ("The dog is dying.", "die", None),
    ("The leaves are falling.", "leaf", None),
    ("She went home early.", "go", None),
    ("He bit the apple.", "bite", None),
    ("The children are outside.", "child", None),
    ("He panicked when the lights went out.", "panic", None),
    # contractions and possessives
    ("I can't come today.", "can", None),
    ("I cannot swim.", "can", None),
    ("The student's book is on the desk.", "student", None),
    ("Who's at the door?", "who's", None),
    # adjectives: comparatives only with the part of speech
    ("He runs faster than me.", "fast", "adjective"),
    ("This one is cheaper.", "cheap", "adjective"),
    ("She is happier now.", "happy", "adjective"),
    ("This is the biggest room.", "big", "adjective"),
    ("Her English is better now.", "good", "adjective"),
    # 9. compounds
    ("It was a well-developed plan.", "develop", None),
    ("We made a long-term plan.", "term", None),
    ("Use the check-in desk.", "check-in", None),
    ("He stood barefoot on the grass.", "bare", None),
    ("He rides a motorbike to work.", "motor", None),
    # phrases
    ("He gave it up last year.", "give up", None),
    ("The plane took off on time.", "take off", None),
    ("He got into hot water with his boss.", "in hot water", None),
    ("So what's the problem?", "so what?", None),
    ("It's very sunny today.", "it's sunny", None),
]

DOES_NOT_USE = [
    # 5. derivatives
    ("She is a developer of mobile apps.", "develop", None),
    ("Their rapid development surprised everyone.", "develop", None),
    ("The developers met today.", "develop", None),
    ("He is a teacher.", "teach", None),
    ("Refugees fear persecution.", "persecute", None),
    ("Free delivery is available.", "deliver", None),
    ("It is conveniently located.", "convenient", None),
    ("He is a teacher.", "teach", "verb"),
    # 6. similar-prefix words
    ("Catch the ball.", "cat", None),
    ("The cattle are in the field.", "cat", None),
    ("I write a note.", "not", None),
    ("It is not far.", "note", None),
    ("The carpet is new.", "car", None),
    ("She will manage the team.", "man", None),
    ("I went into the room.", "in", None),
    ("Please unpin this chat.", "pin this chat", None),
    ("She took office in May.", "take off", None),
    ("The route was closed.", "rout", None),
    # comparatives without an adjective part of speech
    ("He runs faster than me.", "fast", None),
    ("He is a farmer.", "farm", "noun"),
    # empty and unrelated
    ("", "develop", None),
    ("The report was clear.", "lucid", None),
]


@pytest.mark.parametrize("sentence,word,pos", USES)
def test_uses_the_word(sentence, word, pos):
    assert cq.uses_word(sentence, word, pos=pos) is True


@pytest.mark.parametrize("sentence,word,pos", DOES_NOT_USE)
def test_does_not_use_the_word(sentence, word, pos):
    assert cq.uses_word(sentence, word, pos=pos) is False


def test_word_forms_are_inflections_only():
    forms = cq.word_forms("develop")
    assert {"develop", "develops", "developed", "developing"} <= forms
    assert not forms & {"developer", "developers", "development", "developmental"}
    assert {"faster", "fastest"} <= cq.word_forms("fast", "adjective")
    assert not {"faster", "fastest"} & cq.word_forms("fast")


def test_listed_family_members_still_count_for_the_publish_gate():
    assert cq.uses_word("Their development surprised everyone.", "develop", ["development"]) is True
    assert cq.uses_word("Their developments surprised everyone.", "develop", ["development"]) is True
    assert cq.uses_word("She is a developer.", "develop", ["development"]) is False


def test_publish_gate_blocks_an_example_that_uses_only_a_derivative():
    word = {"headword": "develop", "part_of_speech": "verb", "example": "She is a software developer.",
            "collocations": ["develop a plan", "develop skills"]}
    codes = {b["code"] for b in cq.publish_readiness(word, reviewed=True)["blocking"]}
    assert "EXAMPLE_LACKS_WORD" in codes
    word["example"] = "She developed a new plan."
    codes = {b["code"] for b in cq.publish_readiness(word, reviewed=True)["blocking"]}
    assert "EXAMPLE_LACKS_WORD" not in codes


def test_publish_gate_uses_the_part_of_speech_for_comparatives():
    word = {"headword": "cheap", "part_of_speech": "adjective", "example": "Trains are cheaper than taxis.",
            "collocations": ["much cheaper", "cheap flights"]}
    codes = {b["code"] for b in cq.publish_readiness(word, reviewed=True)["blocking"]}
    assert not codes & {"EXAMPLE_LACKS_WORD", "MALFORMED_COLLOCATIONS"}


# 10. word page and Sentence Coach agree
AGREE = [
    ("She is a developer of modern apps.", "develop", None, False),
    ("She developed a new app last year.", "develop", None, True),
    ("They are developing a new product.", "develop", None, True),
    ("He runs faster than his brother.", "fast", "adjective", True),
    ("She went to the market.", "go", None, True),
]


@pytest.mark.parametrize("sentence,word,pos,expected", AGREE)
def test_word_page_and_sentence_coach_agree(sentence, word, pos, expected):
    assert sf.uses_word(sentence, word, pos=pos) is expected
    coach = raman.evaluate_sentence_deterministic(sentence, target_word=word, target_pos=pos)
    assert coach["uses_target_word"] is expected


def test_word_page_endpoint_rejects_developer_for_develop(monkeypatch):
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import server
    from fastapi.testclient import TestClient
    from ai.errors import AIError
    from ai.gateway import gateway
    from test_practice_flow import FakeRepo, USER

    repo = FakeRepo()
    repo.words["develop"] = {"id": "develop", "headword": "develop", "canonical_key": "develop",
                             "simple_definition": "to grow or make something grow", "part_of_speech": "verb",
                             "cefr": "B1", "topic": "everyday", "status": "PUBLISHED",
                             "example": "She wants to develop her skills.", "relations": {}}
    monkeypatch.setattr(server, "repo", repo)
    server._sentence_hits.clear()

    async def unavailable(task, messages, **kw):
        raise AIError("provider down")
    monkeypatch.setattr(gateway, "run_json", unavailable)
    server.app.dependency_overrides[server.get_current_user] = lambda: dict(USER)
    try:
        c = TestClient(server.app)
        bad = c.post("/api/words/develop/sentence-feedback", json={"sentence": "She is a developer of modern apps."})
        ok = c.post("/api/words/develop/sentence-feedback", json={"sentence": "She developed a new app last year."})
    finally:
        server.app.dependency_overrides.clear()
    assert bad.status_code == 200, bad.text
    assert bad.json()["verified"]["uses_word"] is False
    assert ok.status_code == 200, ok.text
    assert ok.json()["verified"]["uses_word"] is True
    assert repo.xp == 0 and repo.progress == {}          # feedback never changes XP or progress


def test_sentence_coach_turn_reads_the_part_of_speech_from_word_dna():
    w = {"id": "w-fast", "headword": "fast", "part_of_speech": "adjective", "status": "PUBLISHED",
         "simple_definition": "moving quickly", "example": "She is a fast runner."}
    turn = asyncio.run(raman.generate_raman_turn(user_id="u1", user_message="He runs faster than his brother.",
                                                 mode="sentence_coach", word=w, ai_gateway=None))
    assert turn["sentence_check"]["uses_target_word"] is True
    assert turn["sentence_check"]["verdict"] != "word_usage"
