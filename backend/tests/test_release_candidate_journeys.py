"""End-to-end Release Candidate QA across all critical user journeys.

Exercises the complete lifecycle through real FastAPI routes using an
in-memory SessionRepo:
  1. Registration, login (including bad-password rejection), /auth/me
  2. Onboarding & learning preferences (GET/PATCH /api/preferences)
  3. Daily learning plan (/api/plan/today)
  4. New vocabulary session start (/api/practice/start with include_answers=false)
  5. Flashcards/lesson + quiz: correct & incorrect answers, FSRS scheduling,
     mastery/XP updates, and duplicate attempt_id idempotence
  6. Word saving, listing, and unsaving (/words/{id}/save, /saved)
  7. Review queue (/api/review/queue)
  8. Session resume (/practice/sessions/active, /resume) & completion (/practice/complete)
  9. Progress & statistics (/progress, /home/summary, /progress/overview) with IANA tz
 10. Discover search & recommendations (/words, /discover/overview, /practice/recommendations)
 11. Profile & settings (/profile GET/PATCH)
 12. Logout & token invalidation (/auth/logout -> 401 on subsequent /auth/me)
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import password_reset  # noqa: E402
import server  # noqa: E402
from test_learning_sessions_api import SessionRepo  # noqa: E402


class JourneyRepo(SessionRepo):
    def __init__(self):
        super().__init__()
        self.users = {}
        self.auth_sessions = {}
        self.saved = {}
        self.topics = [
            {"slug": "everyday", "name": "Everyday", "description": "Core words", "icon": "book-open-variant"},
            {"slug": "academic", "name": "Academic", "description": "Study words", "icon": "school"},
        ]
        self.exams = [
            {"slug": "ielts", "name": "IELTS", "description": "IELTS prep"},
        ]

    async def get_user_by_id(self, user_id):
        u = self.users.get(user_id)
        return dict(u) if u else None

    async def get_user_by_email(self, email):
        for u in self.users.values():
            if (u.get("email") or "").lower() == email.lower():
                return dict(u)
        return None

    async def create_user(self, doc):
        self.users[doc["user_id"]] = dict(doc)

    async def update_user(self, user_id, update):
        if user_id in self.users:
            self.users[user_id].update(update)

    async def update_profile(self, user_id, update):
        self.profile.update(update)

    async def create_session(self, doc):
        self.auth_sessions[doc["session_token"]] = dict(doc)

    async def get_session(self, token):
        s = self.auth_sessions.get(token)
        return dict(s) if s else None

    async def delete_session(self, token):
        self.auth_sessions.pop(token, None)

    async def save_word(self, user_id, word_id):
        lst = self.saved.setdefault(user_id, [])
        if word_id not in lst:
            lst.insert(0, word_id)

    async def unsave_word(self, user_id, word_id):
        lst = self.saved.get(user_id, [])
        if word_id in lst:
            lst.remove(word_id)

    async def get_saved_words_sorted(self, user_id):
        return list(self.saved.get(user_id, []))

    async def get_saved_word_ids(self, user_id):
        return set(self.saved.get(user_id, []))

    async def list_words(self, search=None, topic=None, cefr=None, exam=None, offset=0, limit=30):
        items = list(self.words.values())
        if search:
            q = search.lower()
            items = [w for w in items if q in w["headword"].lower() or q in (w.get("simple_definition") or "").lower()]
        if topic:
            items = [w for w in items if w.get("topic") == topic]
        if cefr:
            items = [w for w in items if w.get("cefr") == cefr]
        if exam:
            items = [w for w in items if exam in (w.get("exam_relevance") or [])]
        return len(items), items[offset:offset + limit]

    async def get_topics(self):
        return list(self.topics)

    async def get_exams(self):
        return list(self.exams)

    async def load_all_words_minimal(self):
        return [{"id": w["id"], "headword": w["headword"], "topic": w.get("topic"),
                 "cefr": w.get("cefr"), "exam_relevance": w.get("exam_relevance", [])}
                for w in self.words.values()]

    async def count_words_by_topic(self, topic):
        return sum(1 for w in self.words.values() if w.get("topic") == topic)

    async def count_words_by_exam(self, exam_slug):
        return sum(1 for w in self.words.values() if exam_slug in (w.get("exam_relevance") or []))

    async def get_study_sessions(self, user_id, limit=20):
        return list(self.sessions)[-limit:]

    async def list_published_articles(self):
        return []

    async def list_published_scenarios(self):
        return []

    async def list_user_paths(self, user_id):
        return []

    async def record_answer(self, uid, word_id, aid, day, limit, expected, doc, props, xp_gain, just_mastered):
        r = await super().record_answer(uid, word_id, aid, day, limit, expected, doc, props, xp_gain, just_mastered)
        if r.get("status") == "recorded":
            self.profile["xp"] = int(self.profile.get("xp") or 0) + xp_gain
        return r


@pytest.fixture
def journey_env(monkeypatch):
    password_reset.reset_rate_limits()
    repo = JourneyRepo()
    monkeypatch.setattr(server, "repo", repo)
    server._RECENT_ATTEMPTS.clear()
    yield repo, TestClient(server.app)
    password_reset.reset_rate_limits()


def test_complete_user_lifecycle_journeys(journey_env):
    repo, client = journey_env

    # 1. Registration -> /auth/me -> bad login (401) -> valid login
    reg = client.post("/api/auth/register", json={
        "email": "rc1.learner@example.com",
        "password": "StrongPassword123!",
        "name": "RC1 Learner",
    })
    assert reg.status_code == 200, reg.text
    token = reg.json()["token"]
    assert reg.json()["user"]["onboarded"] is False
    headers = {"Authorization": f"Bearer {token}"}

    me = client.get("/api/auth/me", headers=headers)
    assert me.status_code == 200
    assert me.json()["user"]["email"] == "rc1.learner@example.com"

    bad_login = client.post("/api/auth/login", json={
        "email": "rc1.learner@example.com",
        "password": "WrongPassword!",
    })
    assert bad_login.status_code == 401

    login = client.post("/api/auth/login", json={
        "email": "rc1.learner@example.com",
        "password": "StrongPassword123!",
    })
    assert login.status_code == 200
    token = login.json()["token"]
    headers = {"Authorization": f"Bearer {token}"}

    # 2. Onboarding & learning preferences
    ob = client.post("/api/onboarding", headers=headers, json={
        "reason": "IELTS",
        "level": "B1",
        "daily_minutes": 15,
        "exam_slug": "ielts",
    })
    assert ob.status_code == 200
    assert ob.json()["profile"]["level"] == "B1"

    prefs_get = client.get("/api/preferences", headers=headers)
    assert prefs_get.status_code == 200
    prefs_patch = client.patch("/api/preferences", headers=headers, json={
        "preferences": {"english_variant": "british"},
    })
    assert prefs_patch.status_code == 200
    assert prefs_patch.json()["preferences"]["english_variant"] == "british"

    # 3. Daily learning plan (Asia/Kolkata timezone)
    plan = client.get("/api/plan/today?tz=Asia/Kolkata", headers=headers)
    assert plan.status_code == 200
    assert plan.json()["total_items"] > 0

    # 4. Start new vocabulary session (answer leak protection: no answers returned)
    start = client.post("/api/practice/start?include_answers=false", headers=headers, json={
        "source": "mission",
        "tz": "Asia/Kolkata",
    })
    assert start.status_code == 200
    sdata = start.json()
    sid = sdata["session_id"]
    questions = sdata["questions"]
    assert len(questions) >= 2
    assert all("answer" not in q for q in questions)

    # 5. Submit 1st answer CORRECT and 2nd answer INCORRECT + test idempotent retry
    q0 = questions[0]
    w0 = repo.words[q0["word_id"]]
    # Reconstruct the expected answer from server engine to test real server scoring
    from practice_engine import rebuild_question
    rebuilt0 = rebuild_question(w0, q0["mode"], list(repo.words.values()))
    ans_ok = client.post("/api/practice/answer", headers=headers, json={
        "word_id": q0["word_id"],
        "mode": q0["mode"],
        "answer": rebuilt0["answer"],
        "response_time_ms": 1800,
        "session_id": sid,
        "attempt_id": q0["attempt_key"],
        "tz": "Asia/Kolkata",
    })
    assert ans_ok.status_code == 200
    assert ans_ok.json()["correct"] is True
    assert ans_ok.json()["xp_gain"] == 10
    assert ans_ok.json()["next_review_at"] is not None

    # Idempotent retry on same attempt_id must not double-award XP
    retry_ok = client.post("/api/practice/answer", headers=headers, json={
        "word_id": q0["word_id"],
        "mode": q0["mode"],
        "answer": rebuilt0["answer"],
        "response_time_ms": 1800,
        "session_id": sid,
        "attempt_id": q0["attempt_key"],
        "tz": "Asia/Kolkata",
    })
    assert retry_ok.status_code == 200
    assert retry_ok.json()["duplicate"] is True
    assert retry_ok.json()["xp_gain"] == 0

    # 6. Session resume mid-session
    active = client.get("/api/practice/sessions/active", headers=headers)
    assert active.status_code == 200
    assert active.json()["session"]["session_id"] == sid
    resumed = client.post(f"/api/practice/sessions/{sid}/resume", headers=headers)
    assert resumed.status_code == 200
    assert resumed.json()["session"]["next_position"] == 1

    # Submit 2nd answer INCORRECT
    q1 = questions[1]
    ans_bad = client.post("/api/practice/answer", headers=headers, json={
        "word_id": q1["word_id"],
        "mode": q1["mode"],
        "answer": "__definitely_wrong_answer__",
        "response_time_ms": 2400,
        "session_id": sid,
        "attempt_id": q1["attempt_key"],
        "tz": "Asia/Kolkata",
    })
    assert ans_bad.status_code == 200
    assert ans_bad.json()["correct"] is False
    assert ans_bad.json()["xp_gain"] == 2

    # 7. Complete session & verify summary
    comp = client.post("/api/practice/complete", headers=headers, json={
        "session_id": sid,
        "duration_ms": 12000,
        "source": "mission",
        "tz": "Asia/Kolkata",
    })
    assert comp.status_code == 200
    assert comp.json()["recorded"] is True
    assert comp.json()["summary"]["answered"] == 2
    assert comp.json()["summary"]["correct"] == 1

    # 8. Save word -> verify /saved -> unsave -> verify empty
    save_r = client.post(f"/api/words/{q0['word_id']}/save", headers=headers)
    assert save_r.status_code == 200 and save_r.json()["saved"] is True
    saved_list = client.get("/api/saved", headers=headers)
    assert saved_list.status_code == 200
    assert [w["id"] for w in saved_list.json()["words"]] == [q0["word_id"]]

    unsave_r = client.delete(f"/api/words/{q0['word_id']}/save", headers=headers)
    assert unsave_r.status_code == 200 and unsave_r.json()["saved"] is False
    assert client.get("/api/saved", headers=headers).json()["words"] == []

    # 9. Review queue, progress, home summary, and progress overview
    assert client.get("/api/review/queue", headers=headers).status_code == 200
    prog = client.get("/api/progress", headers=headers)
    assert prog.status_code == 200
    assert prog.json()["xp"] == 12
    summary = client.get("/api/home/summary?tz=Asia/Kolkata", headers=headers)
    assert summary.status_code == 200
    assert summary.json()["today"]["words_practiced"] >= 2
    assert "week" in summary.json()
    overview = client.get("/api/progress/overview?tz=Asia/Kolkata", headers=headers)
    assert overview.status_code == 200

    # 10. Discover search & recommendations
    search_r = client.get(f"/api/words?search={w0['headword'][:3]}", headers=headers)
    assert search_r.status_code == 200
    assert search_r.json()["total"] >= 1
    assert client.get("/api/discover/overview", headers=headers).status_code == 200
    assert client.get("/api/practice/recommendations", headers=headers).status_code == 200

    # 11. Profile & settings update
    prof_patch = client.patch("/api/profile", headers=headers, json={
        "name": "RC1 Updated",
        "daily_minutes": 20,
    })
    assert prof_patch.status_code == 200
    assert prof_patch.json()["user"]["name"] == "RC1 Updated"
    assert prof_patch.json()["profile"]["daily_minutes"] == 20

    # 12. Logout & token invalidation
    out = client.post("/api/auth/logout", headers=headers)
    assert out.status_code == 200
    assert client.get("/api/auth/me", headers=headers).status_code == 401
