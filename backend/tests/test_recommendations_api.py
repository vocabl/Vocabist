"""Adaptive practice through the API: a wrong answer that is another published word is
recorded as confusion evidence (word id only), questions explain why they were chosen
without revealing the answer, and recommendations come from the learner's own evidence.
In process; no database."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from test_practice_flow import _answer, _start, env  # noqa: E402,F401


def test_confusion_is_recorded_and_recommended(env):
    client, repo = env
    for _ in range(2):
        s = _start(client, source="word", ref="abate", mode="word_recognition")
        q = s["questions"][0]
        wrong = next(o for o in q["options"] if o != q["answer"])
        assert _answer(client, q, s["session_id"], wrong).json()["correct"] is False
    ev = [e for e in repo.events if e["event"] == "answer_submitted"]
    assert ev[-1]["props"]["confused_with"] in repo.words and ev[-1]["props"]["confused_with"] != "abate"
    out = client.get("/api/practice/recommendations").json()
    kinds = [r["kind"] for r in out["recommendations"]]
    assert "confusion" in kinds or "struggling" in kinds
    assert out["primary"] and all(r["reason"] for r in out["recommendations"])
    before = len(repo.events)
    client.get("/api/practice/recommendations")
    assert len(repo.events) == before                     # read-only


def test_right_answers_and_meanings_never_carry_confusion(env):
    client, repo = env
    s = _start(client, source="word", ref="abate", mode="multiple_choice")    # options are definitions
    q = s["questions"][0]
    wrong = next(o for o in q["options"] if o != q["answer"])
    _answer(client, q, s["session_id"], wrong)
    s2 = _start(client, source="word", ref="gather", mode="word_recognition")
    q2 = s2["questions"][0]
    _answer(client, q2, s2["session_id"], q2["answer"])
    assert not any("confused_with" in e["props"] for e in repo.events if e["event"] == "answer_submitted")


def test_questions_say_why_without_revealing_the_answer(env):
    client, repo = env
    repo.progress["abate"] = {"word_id": "abate", "status": "LEARNING", "times_seen": 3, "times_correct": 2,
                              "recent_results": [1, 1], "skills": {"recognition": 2, "recall": 0},
                              "mastery_score": 50}
    s = _start(client, source="word", ref="abate")
    q = s["questions"][0]
    assert q["why"] == "You recognise this word. Now recall it without options."
    assert q["answer"].lower() not in q["why"].lower()
    assert client.get("/api/practice/recommendations?minutes=0").status_code == 422
