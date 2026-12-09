"""Answer leakage through the API (in process, no database): a word whose stored definition
names the word ("Social describes …") never reaches the app as a leaked question, the answer is
still scored on the server, progress and the daily counts are recorded exactly once, and nothing
the app receives before answering contains the answer."""
import copy
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import answer_leak as al  # noqa: E402
import test_practice_flow as pf  # noqa: E402
from test_practice_flow import env  # noqa: E402,F401

SOCIAL = {**pf._w("social", "social", "Social describes people meeting, living, or working together.",
                  pos="adjective", ex="Humans are social animals."), "cefr": "B1"}


def _add(repo):
    repo.words["social"] = copy.deepcopy(SOCIAL)


def test_no_leaked_question_reaches_the_app_in_any_requested_mode(env):
    client, repo = env
    _add(repo)
    for mode in ("multiple_choice", "word_recognition", "spelling", "true_false", "context_choice", "definition_recall",
                 "fill_blank", "listening_choice", "mixed_adaptive"):
        s = pf._start(client, source="word", ref="social", mode=mode)
        for q in s["questions"]:
            assert al.check_question(q, q["headword"]) == [], (mode, q["mode"], q["prompt"])
            assert "accepted_answers" not in q
            if q["mode"] in al.HEADWORD_ANSWER_MODES:
                assert not al.mention(q["prompt"], "social")
            for o in q.get("options") or []:
                if q["mode"] in ("multiple_choice", "context_choice"):
                    assert not al.mention(o, "social")


def test_the_fixed_question_is_scored_and_counted_once(env):
    client, repo = env
    _add(repo)
    s = pf._start(client, source="word", ref="social", mode="word_recognition")
    q = s["questions"][0]
    assert q["mode"] == "word_recognition" and q["prompt"].startswith("Which word means: used to describe people")
    r = pf._answer(client, q, s["session_id"], "social")
    assert r.status_code == 200 and r.json()["correct"] is True
    again = pf._answer(client, q, s["session_id"], "social")                # a retry is not counted twice
    assert again.json().get("duplicate") is True
    answers = [e for e in repo.events if e["event"] == "answer_submitted"]
    assert len(answers) == 1 and repo.progress["social"]["times_seen"] == 1


def test_meaning_question_feedback_shows_the_answer_after_answering(env):
    client, repo = env
    _add(repo)
    s = pf._start(client, source="word", ref="social", mode="multiple_choice")
    q = s["questions"][0]
    wrong = next(o for o in q["options"] if o != q.get("answer"))
    r = pf._answer(client, q, s["session_id"], wrong).json()
    assert r["correct"] is False
    assert r["correct_answer"] == "used to describe people meeting, living, or working together."
