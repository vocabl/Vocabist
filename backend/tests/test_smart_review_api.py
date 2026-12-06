"""Smart Review through the real API routes (in-process, test repository): the server
owns every scheduling value, explicit self-ratings, time-zone independence, and a
maintenance review that is recorded once even when the response is lost and the app
retries. No network, no database."""
import os
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import server  # noqa: E402
from test_practice_flow import env, _start, _answer  # noqa: E402,F401  (env is a fixture)

NOW = datetime.now(timezone.utc)


def known(wid, **kw):
    row = {"word_id": wid, "status": "LEARNING", "times_seen": 3, "times_correct": 2, "times_wrong": 1,
           "consecutive_correct": 1, "mastery_score": 45, "confidence_score": 45, "difficulty": 0.5,
           "review_interval": 2, "recent_results": [1, 0, 1], "srs_stability": 2.0, "srs_difficulty": 5.0,
           "srs_state": 2, "srs_reps": 3, "scheduler_version": 2, "skills": {"recognition": 2},
           "last_reviewed_at": NOW - timedelta(days=3), "next_review_at": NOW - timedelta(hours=2),
           "created_at": NOW - timedelta(days=10)}
    row.update(kw)
    return row


def test_scheduling_fields_sent_by_the_app_are_ignored(env):
    client, repo = env
    repo.progress["gather"] = known("gather")
    s = _start(client, source="word", ref="gather", mode="spelling")
    q = s["questions"][0]
    r = _answer(client, q, s["session_id"], q["answer"], next_review_at="2030-01-01T00:00:00Z", srs_stability=999,
                status="MASTERED", rating="easy", xp_gain=500, review_interval=365)
    assert r.status_code == 200, r.text
    p = repo.progress["gather"]
    assert p["srs_stability"] < 100 and p["status"] != "MASTERED" and r.json()["rating"] == "good"
    assert p["last_reviewed_at"] >= NOW and p["next_review_at"] - p["last_reviewed_at"] < timedelta(days=60)
    assert repo.xp == 10                                                   # XP rule unchanged


def test_easy_only_when_the_learner_says_so_and_only_for_recall(env):
    client, repo = env
    repo.progress["gather"] = known("gather")
    repo.progress["wander"] = known("wander")
    s = _start(client, source="word", ref="gather", mode="spelling")
    q = s["questions"][0]
    assert _answer(client, q, s["session_id"], q["answer"], self_rating="easy").json()["rating"] == "easy"
    s2 = _start(client, source="word", ref="wander", mode="multiple_choice")
    q2 = s2["questions"][0]
    assert _answer(client, q2, s2["session_id"], q2["answer"], self_rating="easy").json()["rating"] == "hard"
    bad = _answer(client, q2, s2["session_id"], q2["answer"], attempt="x" * 12, self_rating="trivial")
    assert bad.status_code == 422                                          # only "hard" / "easy" exist


def test_the_learners_time_zone_does_not_change_the_memory_model(env):
    client, repo = env
    repo.progress["gather"] = known("gather")
    repo.progress["wander"] = known("wander")
    out = {}
    for wid, tz in (("gather", "America/New_York"), ("wander", "Asia/Tokyo")):
        s = _start(client, source="word", ref=wid, mode="spelling")
        q = s["questions"][0]
        assert _answer(client, q, s["session_id"], q["answer"], tz=tz).status_code == 200
        p = repo.progress[wid]
        out[wid] = (p["srs_stability"], p["srs_difficulty"], p["srs_state"], p["status"])
    assert out["gather"] == out["wander"]


def test_maintenance_review_is_recorded_once_even_after_a_lost_response(env):
    client, repo = env
    first = NOW - timedelta(days=120)
    repo.progress["argue"] = known("argue", status="MASTERED", times_seen=9, times_correct=9, times_wrong=0,
                                   recent_results=[1, 1, 1], srs_stability=60.0, srs_difficulty=3.0,
                                   skills={"recognition": 3, "recall": 3, "context": 2, "gap_success": True},
                                   first_mastered_at=first, last_reviewed_at=NOW - timedelta(days=61),
                                   next_review_at=NOW - timedelta(days=1))
    s = _start(client, source="smart")
    q = next(x for x in s["questions"] if x["word_id"] == "argue")
    r1 = _answer(client, q, s["session_id"], q["answer"]).json()
    server._RECENT_ATTEMPTS.clear()                                        # response lost, app restarted
    r2 = _answer(client, q, s["session_id"], q["answer"]).json()
    p = repo.progress["argue"]
    assert r1["duplicate"] is False and r2["duplicate"] is True
    assert p["times_seen"] == 10 and repo.xp == 10                          # one review, one XP award
    assert sum(1 for e in repo.events if e["event"] == "answer_submitted") == 1
    assert p["status"] == "MASTERED" and p["first_mastered_at"] == first   # mastery history kept
    assert p["next_review_at"] - NOW > timedelta(days=30)                  # pushed far out again
    assert r2["next_review_at"] == r1["next_review_at"]
