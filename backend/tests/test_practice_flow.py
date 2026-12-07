"""Practice & review flow, in process (no network, no real database).

The real FastAPI routes run against an in-memory repository, so these tests
check scoring, duplicate protection, scheduling hand-off, session summaries,
abandoned sessions and entitlement caps without touching production data."""
import asyncio
import copy
import os
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import server  # noqa: E402
from practice_engine import build_question  # noqa: E402

USER = {"user_id": "u1", "email": "s@example.com", "name": "Student", "tier": "free", "onboarded": True}


def _w(i, hw, d, pos="verb", cefr="B1", topic="everyday", ex=None, syn=(), ant=()):
    return {"id": i, "headword": hw, "canonical_key": hw, "simple_definition": d, "part_of_speech": pos,
            "cefr": cefr, "topic": topic, "status": "PUBLISHED", "example": ex or f"We {hw} every day.",
            "relations": {"synonyms": [{"ref": None, "headword": s} for s in syn],
                          "antonyms": [{"ref": None, "headword": a} for a in ant]},
            "academic_importance": 3, "frequency": 3}


WORDS = [
    _w("abate", "abate", "to become less strong or intense", ex="The storm began to abate by morning.",
       syn=("lessen",), ant=("increase",)),
    _w("lessen", "lessen", "to make or become smaller in amount"),
    _w("gather", "gather", "to bring people or things together"),
    _w("wander", "wander", "to walk slowly without a clear direction"),
    _w("argue", "argue", "to speak angrily with someone you disagree with"),
    _w("borrow", "borrow", "to take something and promise to return it"),
    _w("whisper", "whisper", "to speak very quietly"),
    _w("polish", "polish", "to rub something until it shines"),
    _w("vanish", "vanish", "to disappear suddenly"),
    _w("cherish", "cherish", "to love and protect something"),
]


class FakeRepo:
    def __init__(self):
        self.words = {w["id"]: copy.deepcopy(w) for w in WORDS}
        self.progress = {}
        self.events = []
        self.sessions = []
        self.xp = 0
        self.profile = {"user_id": "u1", "daily_minutes": 10, "level": "B1", "streak": 0, "longest_streak": 0,
                        "last_active_date": None, "exam_slug": None}
        self.saved = []
        self.fail_upsert = False

    async def get_word(self, wid): return copy.deepcopy(self.words.get(wid))
    async def word_exists(self, wid): return wid in self.words
    async def find_published_words(self): return [copy.deepcopy(w) for w in self.words.values()]
    async def find_words_by_ids(self, ids): return [copy.deepcopy(self.words[i]) for i in ids if i in self.words]
    async def get_word_progress(self, uid, wid): return copy.deepcopy(self.progress.get(wid))
    async def find_progress_by_words(self, uid, ids): return [copy.deepcopy(self.progress[i]) for i in ids if i in self.progress]
    async def get_all_progress(self, uid): return [copy.deepcopy(p) for p in self.progress.values()]

    async def upsert_word_progress(self, uid, wid, doc):
        if self.fail_upsert:
            raise RuntimeError("db down")
        self.progress[wid] = copy.deepcopy(doc)

    async def increment_user_xp(self, uid, n): self.xp += n

    async def log_event(self, uid, event, props):
        self.events.append({"event": event, "props": copy.deepcopy(props), "created_at": datetime.now(timezone.utc)})

    async def get_events_since(self, uid, event, since):
        return [copy.deepcopy(e) for e in self.events if e["event"] == event and e["created_at"] >= since]

    async def get_answer_events_since(self, uid, since):
        return await self.get_events_since(uid, "answer_submitted", since)

    async def get_profile(self, uid): return copy.deepcopy(self.profile)
    async def create_profile(self, doc): self.profile = doc

    async def complete_practice_session(self, uid, streak, longest, today, doc):
        self.profile.update({"streak": streak, "longest_streak": longest, "last_active_date": today})
        self.sessions.append(doc)

    async def find_words_for_mission(self, seen_ids, exam):
        return [copy.deepcopy(w) for w in self.words.values() if w["id"] not in seen_ids]

    async def get_saved_words_sorted(self, uid): return list(self.saved)
    async def get_progress_by_statuses(self, uid, statuses):
        return [copy.deepcopy(p) for p in self.progress.values() if p.get("status") in statuses]


@pytest.fixture
def env(monkeypatch):
    repo = FakeRepo()
    monkeypatch.setattr(server, "repo", repo)
    server._RECENT_ATTEMPTS.clear()
    server._COMPLETED_SESSIONS.clear()
    server._ATTEMPT_LOCKS.clear()
    server._COMPLETE_LOCKS.clear()
    server.app.dependency_overrides[server.get_current_user] = lambda: dict(USER)
    client = TestClient(server.app)
    yield client, repo
    server.app.dependency_overrides.clear()


def _start(client, **params):
    r = client.post("/api/practice/start", params=params)
    assert r.status_code == 200, r.text
    return r.json()


def _answer(client, q, sid, answer, attempt=None, **extra):
    body = {"word_id": q["word_id"], "mode": q["mode"], "answer": answer, "response_time_ms": 3000,
            "session_id": sid, "attempt_id": attempt or q["attempt_key"], **extra}
    return client.post("/api/practice/answer", json=body)


def test_start_does_not_change_progress_and_returns_session(env):
    client, repo = env
    s = _start(client, source="word", ref="abate")
    assert s["session_id"].startswith("s") and s["count"] >= 1
    assert s["questions"][0]["word_id"] == "abate"
    assert repo.progress == {} and repo.xp == 0           # starting / abandoning never marks anything


def test_server_scores_the_answer_not_the_client(env):
    client, repo = env
    s = _start(client, source="word", ref="abate", mode="multiple_choice")
    q = s["questions"][0]
    wrong = next(o for o in q["options"] if o != q["answer"])
    r = _answer(client, q, s["session_id"], wrong, correct=True)   # client claims correct
    assert r.status_code == 200 and r.json()["correct"] is False
    assert repo.progress["abate"]["times_wrong"] == 1 and repo.progress["abate"]["times_correct"] == 0


def test_spelling_ignores_case_and_spacing(env):
    client, repo = env
    s = _start(client, source="word", ref="abate", mode="spelling")
    q = s["questions"][0]
    assert _answer(client, q, s["session_id"], "  ABATE ").json()["correct"] is True


def test_duplicate_attempt_is_applied_once(env):
    client, repo = env
    s = _start(client, source="word", ref="abate", mode="multiple_choice")
    q = s["questions"][0]
    r1 = _answer(client, q, s["session_id"], q["answer"])
    r2 = _answer(client, q, s["session_id"], q["answer"])
    assert r1.json()["duplicate"] is False and r2.json()["duplicate"] is True
    assert repo.progress["abate"]["times_seen"] == 1 and repo.xp == 10
    assert sum(1 for e in repo.events if e["event"] == "answer_submitted") == 1
    # also after a server restart (in-process cache lost): persisted events are checked
    server._RECENT_ATTEMPTS.clear()
    r3 = _answer(client, q, s["session_id"], q["answer"])
    assert r3.json()["duplicate"] is True and repo.progress["abate"]["times_seen"] == 1 and repo.xp == 10


def test_scheduler_is_smart_review_fsrs6(env):
    client, repo = env
    s = _start(client, source="word", ref="abate", mode="multiple_choice")
    q = s["questions"][0]
    body = _answer(client, q, s["session_id"], q["answer"]).json()
    p = repo.progress["abate"]
    expected = server.smart_review.review_update(None, True, 3000, repo.words["abate"], p["last_reviewed_at"],
                                                 mode="multiple_choice")
    assert p["status"] == expected["status"] and p["review_interval"] == expected["review_interval"]
    assert p["srs_stability"] == expected["srs_stability"] and p["scheduler_version"] == 2
    # a correct multiple-choice answer right after the lesson card is "hard", never "easy"
    assert body["rating"] == "hard" and body["stage"] == "recognition"
    assert body["next_review_at"] == p["next_review_at"].isoformat()
    assert "srs_rating" not in p                                  # not a stored column


def test_complete_uses_recorded_answers_and_is_idempotent(env):
    client, repo = env
    s = _start(client, source="list", ref="abate,gather,wander", mode="multiple_choice")
    qs = [q for q in s["questions"] if q["mode"] == "multiple_choice"]
    _answer(client, qs[0], s["session_id"], qs[0]["answer"])
    _answer(client, qs[1], s["session_id"], next(o for o in qs[1]["options"] if o != qs[1]["answer"]))
    # client over-reports; server uses its own records
    c = client.post("/api/practice/complete", json={"answered": 99, "correct": 99, "session_id": s["session_id"], "source": "list"}).json()
    assert c["summary"]["answered"] == 2 and c["summary"]["correct"] == 1 and c["summary"]["accuracy"] == 50
    assert c["summary"]["needs_review"] == [qs[1]["word_id"]]
    assert repo.sessions[-1]["answered"] == 2 and repo.sessions[-1]["correct"] == 1
    again = client.post("/api/practice/complete", json={"session_id": s["session_id"]}).json()
    assert again["already_completed"] is True and len(repo.sessions) == 1
    server._COMPLETED_SESSIONS.clear()          # restart: persisted completion event still prevents a double count
    again2 = client.post("/api/practice/complete", json={"session_id": s["session_id"]}).json()
    assert again2["already_completed"] is True and len(repo.sessions) == 1


def test_complete_without_answers_is_not_a_study_session(env):
    client, repo = env
    s = _start(client, source="word", ref="abate")
    c = client.post("/api/practice/complete", json={"session_id": s["session_id"], "answered": 5, "correct": 5}).json()
    assert c["recorded"] is False and repo.sessions == [] and repo.profile["streak"] == 0


def test_failed_save_is_not_recorded(env):
    client, repo = env
    s = _start(client, source="word", ref="abate", mode="multiple_choice")
    q = s["questions"][0]
    repo.fail_upsert = True
    assert _answer(client, q, s["session_id"], q["answer"]).status_code == 500   # app shows "not saved, retry"
    assert repo.progress == {} and not [e for e in repo.events if e["event"] == "answer_submitted"]
    repo.fail_upsert = False
    assert _answer(client, q, s["session_id"], q["answer"]).json()["duplicate"] is False   # retry works


def test_sentence_usage_is_never_scored(env):
    client, repo = env
    s = _start(client, source="word", ref="abate")
    su = [q for q in s["questions"] if q["mode"] == "sentence_usage"]
    assert su, "a word session ends with an optional sentence step"
    r = client.post("/api/practice/answer", json={"word_id": "abate", "mode": "sentence_usage", "answer": "x", "correct": True})
    assert r.status_code == 400 and repo.progress == {}


def test_review_source_is_smart_review_order_with_mastered_maintenance(env):
    client, repo = env
    now = datetime.now(timezone.utc)
    repo.progress = {     # FSRS-6 recall estimates now: wander 0.865, gather 0.870, argue 0.888
        "gather": {"word_id": "gather", "status": "LEARNING", "mastery_score": 40, "confidence_score": 40,
                   "times_seen": 2, "srs_stability": 2.0, "srs_difficulty": 5.0, "srs_state": 2,
                   "last_reviewed_at": now - timedelta(days=3, hours=1),
                   "next_review_at": now - timedelta(hours=1), "recent_results": [1]},
        "wander": {"word_id": "wander", "status": "LEARNING", "mastery_score": 40, "confidence_score": 40,
                   "times_seen": 3, "srs_stability": 10.0, "srs_difficulty": 6.0, "srs_state": 2,
                   "last_reviewed_at": now - timedelta(days=16, hours=1),
                   "next_review_at": now - timedelta(days=6), "recent_results": [0]},
        "argue": {"word_id": "argue", "status": "MASTERED", "mastery_score": 95, "confidence_score": 90,
                  "times_seen": 9, "srs_stability": 51.0, "srs_difficulty": 3.0, "srs_state": 2,
                  "last_reviewed_at": now - timedelta(days=60, hours=1),
                  "next_review_at": now - timedelta(days=9), "recent_results": [1]},
        "borrow": {"word_id": "borrow", "status": "LEARNING", "mastery_score": 40, "next_review_at": now + timedelta(days=2)},
    }
    for src in ("review", "smart"):
        ids = [q["word_id"] for q in _start(client, source=src)["questions"]]
        assert ids[:3] == ["wander", "gather", "argue"] and "borrow" not in ids   # mastered stays in review
    ov = client.get("/api/practice/overview").json()
    assert ov["reviews"] == {"due": 3, "overdue": 1, "learning_due": 2, "maintenance_due": 1,
                             "maintenance_today": 1, "estimated_minutes": 3, "needs_attention": 1,
                             "forget_soon": 0}   # borrow has no answers yet, so it is not an estimate
    rq = client.get("/api/review/queue?limit=2").json()
    assert [i["id"] for i in rq["items"]] == ["wander", "gather"] and rq["has_more"] is True
    assert rq["items"][0]["retrievability"] == 0.865 and rq["counts"]["due"] == 3
    rq2 = client.get("/api/review/queue?limit=2&offset=2").json()
    assert [i["id"] for i in rq2["items"]] == ["argue"] and rq2["items"][0]["maintenance"] is True
    assert client.get("/api/review/queue?limit=1000").status_code == 422


def test_listening_source_uses_audio_modes_for_known_words_only(env):
    client, repo = env
    now = datetime.now(timezone.utc)
    repo.progress = {
        "abate": {"word_id": "abate", "status": "LEARNING", "times_seen": 2, "times_correct": 1,
                  "mastery_score": 40, "last_reviewed_at": now - timedelta(days=1), "next_review_at": now + timedelta(days=2)},
        "gather": {"word_id": "gather", "status": "RECALLING", "times_seen": 5, "times_correct": 4,
                   "mastery_score": 70, "last_reviewed_at": now - timedelta(days=2), "next_review_at": now - timedelta(hours=1)},
    }
    s = _start(client, source="listening")
    by = {q["word_id"]: q["mode"] for q in s["questions"]}
    assert set(by) == {"abate", "gather"}                                  # never a new word
    assert by["abate"] == "listening_choice" and by["gather"] == "listening_spelling"
    assert [q["word_id"] for q in s["questions"]][0] == "gather"           # due first
    assert _start(client, source="listening", audio=False)["count"] == 0   # no sound, no listening set


def test_new_words_respect_daily_entitlement(env, monkeypatch):
    client, repo = env
    monkeypatch.setitem(server.ENTITLEMENTS["free"], "daily_new_words", 2)
    s = _start(client, source="new")
    assert len({q["word_id"] for q in s["questions"]}) <= 2
    lv = _start(client, source="level", ref="B1")
    assert len({q["word_id"] for q in lv["questions"]}) <= 2       # all fresh → capped too
    assert all(q["teach"] for q in s["questions"])                  # new words get a lesson card first


def test_client_correct_flag_alone_is_rejected(env):
    client, repo = env
    r = client.post("/api/practice/answer", json={"word_id": "abate", "mode": "multiple_choice", "correct": True})
    assert r.status_code == 422 and "update Vocabist" in r.json()["detail"]
    assert repo.progress == {} and repo.xp == 0 and not repo.events


def test_concurrent_duplicate_attempt_is_applied_once(env, monkeypatch):
    client, repo = env
    s = _start(client, source="word", ref="abate", mode="multiple_choice")
    q = s["questions"][0]
    orig = repo.get_word_progress

    async def slow(uid, wid):
        await asyncio.sleep(0.02)                 # lets the two requests interleave
        return await orig(uid, wid)
    monkeypatch.setattr(repo, "get_word_progress", slow)
    server._ATTEMPT_LOCKS.clear()
    body = server.AnswerBody(word_id=q["word_id"], mode=q["mode"], answer=q["answer"], response_time_ms=3000,
                             session_id=s["session_id"], attempt_id=q["attempt_key"])

    async def both():
        return await asyncio.gather(server.practice_answer(body, dict(USER)), server.practice_answer(body, dict(USER)))
    r1, r2 = asyncio.run(both())
    assert sorted([r1["duplicate"], r2["duplicate"]]) == [False, True]
    assert repo.progress["abate"]["times_seen"] == 1 and repo.xp == 10
    assert sum(1 for e in repo.events if e["event"] == "answer_submitted") == 1


def test_complete_without_session_id_records_nothing(env):
    client, repo = env
    for body in ({"answered": 10, "correct": 10}, {"answered": 3, "correct": 3, "session_id": "not-a-session"}):
        c = client.post("/api/practice/complete", json=body).json()
        assert c["recorded"] is False and c["summary"] is None
    assert repo.sessions == [] and repo.profile["streak"] == 0


def test_complete_never_falls_back_to_client_counts(env, monkeypatch):
    client, repo = env
    s = _start(client, source="word", ref="abate", mode="multiple_choice")
    q = s["questions"][0]
    _answer(client, q, s["session_id"], q["answer"])

    async def down(uid, since):
        raise RuntimeError("db down")
    monkeypatch.setattr(repo, "get_answer_events_since", down)
    r = client.post("/api/practice/complete", json={"session_id": s["session_id"], "answered": 50, "correct": 50})
    assert r.status_code == 503 and repo.sessions == []


def test_rebuilt_question_matches_served_answer():
    pool = [copy.deepcopy(w) for w in WORDS]
    for mode in ("multiple_choice", "word_recognition", "fill_blank", "spelling", "synonym_select", "antonym_select"):
        a = build_question(pool[0], mode, pool)
        b = build_question(pool[0], mode, list(reversed(pool)))
        if a:
            assert b and a["answer"] == b["answer"], mode
