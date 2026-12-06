"""Pure helpers for resumable sessions (learning_sessions.py): next item, answer
stripping and the public session shape. No database, no network."""
import os
import sys
from datetime import date, datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import learning_sessions as ls  # noqa: E402

SID = "s1767000000000_0123abcd"


def q(i, mode="meaning_mcq"):
    return {"word_id": f"w{i}", "mode": mode, "prompt": "?", "options": ["a", "b"], "answer": "a",
            "correct_answer": "a", "explanation": "the meaning", "metadata": {"option_notes": {"b": "no"}, "scored": True},
            "card": {"headword": f"w{i}"}, "attempt_key": f"{SID}:{i}"}


def state(**kw):
    base = {"session_id": SID, "status": "active", "source": "list", "item_count": 4, "answered": {},
            "answered_count": 0, "skipped": [], "revision": 1, "learning_day": date(2030, 1, 2),
            "created_at": datetime(2030, 1, 2, 9, 0, tzinfo=timezone.utc)}
    base.update(kw)
    return base


def test_position_of_reads_the_issued_attempt_key_only():
    assert ls.position_of(SID, f"{SID}:3") == 3
    for bad in (f"{SID}:x", f"{SID}:", "other:1", f"{SID}:1:2", f"{SID}:1234", None):
        assert ls.position_of(SID, bad) is None
    assert ls.position_of(None, f"{SID}:1") is None


def test_next_position_skips_answered_and_skipped_items():
    assert ls.next_position(state()) == 0
    assert ls.next_position(state(answered={"0": {"correct": True}, "1": {"correct": False}})) == 2
    assert ls.next_position(state(answered={"0": {}}, skipped=[1, 2])) == 3
    assert ls.next_position(state(answered={"0": {}, "2": {}}, skipped=[1])) == 3     # out of order
    assert ls.next_position(state(answered={"0": {}, "1": {}, "3": {}}, skipped=[2])) is None


def test_unanswered_items_never_carry_the_answer():
    s = ls.safe_question(q(1), None)
    for k in ("answer", "correct_answer", "explanation"):
        assert k not in s
    assert "option_notes" not in s["metadata"] and s["metadata"]["scored"] is True and s["options"] == ["a", "b"]
    done = ls.safe_question(q(1), {"correct": False})
    assert done["answer"] == "a" and done["result"] == {"correct": False}
    original = q(1)
    ls.safe_question(original, None)
    assert original["answer"] == "a"                                                  # not mutated
    assert all("answer" not in x for x in ls.strip_answers([q(0), q(1)]))


def test_public_session_counts_and_next_question():
    st = state(answered={"0": {"correct": True, "word_id": "w0"}, "2": {"correct": False}}, answered_count=2,
               skipped=[1], revision=4)
    out = ls.public_session(st, [q(i) for i in range(4)])
    assert (out["total"], out["answered_count"], out["correct_count"], out["remaining"]) == (4, 2, 1, 1)
    assert out["next_position"] == 3 and out["next_question"]["word_id"] == "w3"
    assert "answer" not in out["next_question"] and out["questions"][0]["answer"] == "a"
    assert out["answered"] == {"0": {"correct": True}, "2": {"correct": False}}         # no internal fields
    assert out["learning_day"] == "2030-01-02" and out["created_at"].startswith("2030-01-02T09:00")
    done = ls.public_session(state(answered={str(i): {} for i in range(4)}, answered_count=4))
    assert done["next_position"] is None and done["remaining"] == 0 and "questions" not in done


def test_request_ids():
    assert ls.valid_request_id("req-0001abcd") and ls.valid_request_id("a" * 64)
    for bad in (None, "", "short", "x" * 65, "has space1", "semi;colon1"):
        assert not ls.valid_request_id(bad)
