"""Video 2 follow-up: spelling validation and session/progress integrity through the real
FastAPI routes (in process, in-memory repositories, no production data).

Two repositories are exercised:
  * FakeRepo (legacy path: progress + XP + event written by the API),
  * SessionRepo (PostgreSQL-style path: record_answer / stored sessions, migrations 013-015),
so the same guarantees are checked on both answer paths.

Guarantees checked:
  * spelling is exact after case / whitespace / punctuation normalisation ("developer",
    "developing", "develo" are wrong for "develop") and the server decides, not the client,
  * every answer is counted exactly once (retries with the same attempt id are duplicates),
  * the summary comes from recorded answers only and matches progress and XP (+10 / +2),
  * FSRS-6 (smart_review.review_update) runs once per recorded answer, never for a duplicate,
  * a cancelled / abandoned session keeps exactly what was recorded and nothing more,
  * the historical "2/2 correct" after typing "developer": reproduced as a question that the
    server refused (409, skipped, not counted), which is why the app now says so in the summary.
"""
import copy
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import server  # noqa: E402
from test_answer_atomic_api import KOLKATA  # noqa: E402
from test_learning_sessions_api import SessionRepo  # noqa: E402
from test_practice_flow import USER, FakeRepo, _w  # noqa: E402

DEVELOP = _w("develop", "develop", "to grow, change, or become better over time",
             ex="Children develop quickly at this age.")


@pytest.fixture(params=["legacy", "atomic"])
def env(request, monkeypatch):
    repo = FakeRepo() if request.param == "legacy" else SessionRepo()
    repo.words["develop"] = copy.deepcopy(DEVELOP)
    monkeypatch.setattr(server, "repo", repo)
    for cache in (server._RECENT_ATTEMPTS, server._COMPLETED_SESSIONS, server._ATTEMPT_LOCKS,
                  server._COMPLETE_LOCKS, server._NEW_WORD_LOCKS):
        cache.clear()
    fsrs_calls = []
    real = server.smart_review.review_update

    def counting(prev, correct, *a, **kw):
        fsrs_calls.append(correct)
        return real(prev, correct, *a, **kw)
    monkeypatch.setattr(server.smart_review, "review_update", counting)
    server.app.dependency_overrides[server.get_current_user] = lambda: dict(USER)
    yield TestClient(server.app), repo, fsrs_calls, request.param
    server.app.dependency_overrides.clear()


def _start(client, **params):
    r = client.post("/api/practice/start", params={**params, **KOLKATA})
    assert r.status_code == 200, r.text
    return r.json()


def _answer(client, q, sid, answer, attempt, **extra):
    return client.post("/api/practice/answer", json={
        "word_id": q["word_id"], "mode": q["mode"], "answer": answer, "response_time_ms": 3000,
        "session_id": sid, "attempt_id": attempt, **KOLKATA, **extra})


def _complete(client, sid):
    r = client.post("/api/practice/complete", json={"session_id": sid, "source": "word", "answered": 99,
                                                    "correct": 99, **KOLKATA})
    assert r.status_code == 200, r.text
    return r.json()["summary"]


def _answers(repo):
    return [e for e in repo.events if e["event"] == "answer_submitted"]


SPELLING = [
    ("develop", True), (" develop ", True), ("Develop", True), ("DEVELOP", True), ("develop.", True),
    ("  Develop!  ", True), ("developer", False), ("developing", False), ("develo", False),
    ("develops", False), ("de velop", False), ("", None),
]


def _applied(repo):
    """Scheduling actually written: one progress update per recorded answer event."""
    return len(_answers(repo))


def test_spelling_develop_matrix_is_server_authoritative(env):
    client, repo, fsrs_calls, kind = env
    expected_correct = recorded = 0
    for i, (typed, ok) in enumerate(SPELLING):
        s = _start(client, source="word", ref="develop", mode="spelling")
        q = next(x for x in s["questions"] if x["mode"] == "spelling")
        assert q["prompt"].endswith("to grow, change, or become better over time")
        assert "develop" not in q["prompt"].lower()
        before = copy.deepcopy(repo.progress.get("develop"))
        # a client that claims "correct" is ignored (legacy flag)
        r = _answer(client, q, s["session_id"], typed, f"{q['attempt_key']}-v{i}", correct=True)
        if ok is None:
            assert r.status_code == 422                        # an empty answer is refused, not scored
            assert repo.progress.get("develop") == before
            continue
        assert r.status_code == 200, (typed, r.text)
        body = r.json()
        assert body["correct"] is ok, typed
        assert body["correct_answer"] == "develop"
        recorded += 1
        expected_correct += ok
        summary = _complete(client, s["session_id"])
        assert (summary["answered"], summary["correct"]) == (1, int(ok)), typed
    assert [e["props"]["correct"] for e in _answers(repo)] == [ok for _, ok in SPELLING if ok is not None]
    assert repo.xp == 10 * expected_correct + 2 * (recorded - expected_correct)
    assert _applied(repo) == recorded
    assert repo.progress["develop"]["times_seen"] == recorded
    assert repo.progress["develop"]["times_correct"] == expected_correct
    assert _answer(client, q, s["session_id"], "   ", "blank-attempt-01").status_code == 422


def test_developer_is_wrong_and_the_summary_says_so(env):
    """The historical flow: a spelling question answered "developer", then the summary."""
    client, repo, fsrs_calls, _ = env
    s = _start(client, source="list", ref="develop,gather,wander", mode="multiple_choice")
    qs = s["questions"]
    sid = s["session_id"]
    done = 0
    for q in qs:
        if q["word_id"] != "develop":
            assert _answer(client, q, sid, q["answer"], q["attempt_key"]).json()["correct"] is True
            done += 1
    sp = _start(client, source="word", ref="develop", mode="spelling")
    spq = next(x for x in sp["questions"] if x["mode"] == "spelling")
    r = _answer(client, spq, sp["session_id"], "developer", spq["attempt_key"])
    assert r.status_code == 200 and r.json()["correct"] is False
    summary = _complete(client, sp["session_id"])
    assert summary["answered"] == 1 and summary["correct"] == 0 and summary["accuracy"] == 0
    assert summary["needs_review"] == ["develop"]
    assert summary["words"][0]["wrong"] == 1 and summary["words"][0]["correct"] == 0
    assert repo.progress["develop"]["times_wrong"] == 1


def test_a_refused_answer_is_skipped_not_counted_which_reads_as_2_of_2(env, monkeypatch):
    """Reproduces the historical observation without any scoring bug: the third answer is
    refused with 409 (here today's new-word limit), the app skips the question, and the
    server summary correctly shows 2 of 2. The app now adds "1 question was skipped and not
    counted" to the summary (frontend tests/learning-quality.test.mjs)."""
    client, repo, fsrs_calls, _ = env
    monkeypatch.setitem(server.ENTITLEMENTS["free"], "daily_new_words", 2)
    s = _start(client, source="list", ref="gather,wander,develop", mode="spelling")
    qs = [q for q in s["questions"] if q["mode"] == "spelling"]
    by_word = {q["word_id"]: q for q in qs}
    assert {"gather", "wander"} <= set(by_word)
    for w in ("gather", "wander"):
        assert _answer(client, by_word[w], s["session_id"], w, by_word[w]["attempt_key"]).json()["correct"]
    # the same spelling question as the recording (built before the limit was used up)
    spq = by_word.get("develop") or {"word_id": "develop", "mode": "spelling", "attempt_key": "video2-develop-1"}
    r = _answer(client, spq, s["session_id"], "developer", spq["attempt_key"])
    assert r.status_code == 409 and r.json()["detail"] == server.NEW_WORD_LIMIT_MESSAGE
    # frontend serverSession.answerFailure(409, ...) == "skip": the question disappears (toast)
    summary = _complete(client, s["session_id"])
    assert (summary["answered"], summary["correct"]) == (2, 2)        # what the learner saw: "2/2"
    assert "develop" not in repo.progress                              # "developer" was never accepted
    assert repo.xp == 20 and _applied(repo) == 2


def test_mixed_session_counts_every_answer_once(env):
    client, repo, fsrs_calls, kind = env
    s = _start(client, source="list", ref="abate,gather,wander", mode="multiple_choice")
    sid, qs = s["session_id"], [q for q in s["questions"] if q["mode"] == "multiple_choice"]
    a, b, c = qs[0], qs[1], qs[2]
    wrong_b = next(o for o in b["options"] if o != b["answer"])
    assert _answer(client, a, sid, a["answer"], a["attempt_key"]).json()["correct"] is True
    rb = _answer(client, b, sid, wrong_b, b["attempt_key"]).json()
    assert rb["correct"] is False
    b_after_first = copy.deepcopy(repo.progress[b["word_id"]])
    # retry of the same attempt (double tap / network retry), even with a different answer
    dup = _answer(client, b, sid, b["answer"], b["attempt_key"]).json()
    assert dup["duplicate"] is True and dup["correct"] is False and dup["xp_gain"] == 0
    server._RECENT_ATTEMPTS.clear()                     # after a restart the stored record decides
    dup2 = _answer(client, b, sid, b["answer"], b["attempt_key"]).json()
    assert dup2["duplicate"] is True and dup2["correct"] is False
    assert repo.progress[b["word_id"]] == b_after_first       # FSRS-6 state not scheduled twice
    assert _answer(client, c, sid, c["answer"], c["attempt_key"]).json()["correct"] is True
    summary = _complete(client, sid)
    assert (summary["answered"], summary["correct"], summary["accuracy"]) == (3, 2, 67)
    assert summary["needs_review"] == [b["word_id"]]
    assert repo.xp == 10 + 2 + 10
    assert _applied(repo) == 3
    if kind == "legacy":
        assert len(fsrs_calls) == 3           # duplicates are answered from the record before scheduling
    for q, ok in ((a, True), (b, False), (c, True)):
        p = repo.progress[q["word_id"]]
        assert p["times_seen"] == 1 and p["times_correct"] == int(ok)
    # completing again (retry) changes nothing
    again = client.post("/api/practice/complete", json={"session_id": sid, "source": "list", **KOLKATA}).json()
    assert again.get("already_completed") is True or again.get("summary", {}).get("answered") == 3
    assert repo.xp == 22 and _applied(repo) == 3


def test_a_repeated_word_is_two_answers_in_the_summary(env):
    client, repo, fsrs_calls, kind = env
    s = _start(client, source="word", ref="abate", mode="multiple_choice")
    q = s["questions"][0]
    wrong = next(o for o in q["options"] if o != q["answer"])
    assert _answer(client, q, s["session_id"], wrong, q["attempt_key"] + "-1").json()["correct"] is False
    assert _answer(client, q, s["session_id"], q["answer"], q["attempt_key"] + "-2").json()["correct"] is True
    summary = _complete(client, s["session_id"])
    assert (summary["answered"], summary["correct"], summary["words_practised"]) == (2, 1, 1)
    w = summary["words"][0]
    assert (w["correct"], w["wrong"], w["needs_review"]) == (1, 1, True)
    assert repo.progress["abate"]["times_seen"] == 2 and repo.xp == 12 and _applied(repo) == 2 == len(fsrs_calls)


def test_cancelled_session_keeps_only_what_was_recorded(env):
    client, repo, fsrs_calls, kind = env
    s = _start(client, source="list", ref="abate,gather,wander", mode="multiple_choice")
    sid, qs = s["session_id"], [q for q in s["questions"] if q["mode"] == "multiple_choice"]
    assert _answer(client, qs[0], sid, qs[0]["answer"], qs[0]["attempt_key"]).json()["correct"] is True
    if kind == "atomic":
        rev = repo.ls[sid]["revision"]
        ab = client.post(f"/api/practice/sessions/{sid}/abandon", json={"expected_revision": rev})
        assert ab.status_code == 200 and ab.json()["session"]["status"] == "abandoned"
    # the learner left: nothing else is recorded, no study session, no streak
    assert len(_answers(repo)) == 1 and repo.xp == 10 and _applied(repo) == 1
    assert set(repo.progress) == {qs[0]["word_id"]}
    assert repo.sessions == [] and repo.profile.get("streak", 0) == 0
    # a later answer with a failed save is not recorded either (no half-written progress)
    if kind == "legacy":
        repo.fail_upsert = True
        r = _answer(client, qs[1], sid, qs[1]["answer"], qs[1]["attempt_key"])
        assert r.status_code >= 500 or r.status_code == 503
        assert qs[1]["word_id"] not in repo.progress and repo.xp == 10 and len(_answers(repo)) == 1


def test_xp_rule_is_ten_for_correct_and_two_for_wrong():
    import inspect
    src = inspect.getsource(server)
    assert src.count("xp_gain = 10 if correct else 2") >= 3           # every answer path uses the same rule
