"""Progress metrics (pure) and the Progress/Profile endpoints (in process, in-memory repo).
No network and no real student data."""
import copy
import os
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import progress_insights as pi  # noqa: E402
import server  # noqa: E402

NOW = datetime(2026, 12, 3, 12, 0, tzinfo=timezone.utc)
IST = -330


def P(wid, status, seen=1, created=None, nr=None, correct=0, wrong=0, recent=None, mastery=30):
    return {"word_id": wid, "status": status, "times_seen": seen, "times_correct": correct, "times_wrong": wrong,
            "created_at": created or NOW - timedelta(days=40), "next_review_at": nr, "recent_results": recent or [],
            "mastery_score": mastery}


def E(wid, ok, at, aid=None, sid=None):
    return {"props": {"word_id": wid, "correct": ok, "attempt_id": aid, "session_id": sid}, "created_at": at}


# ------------------------------------------------------------------ pure metrics
def test_categories_are_distinct_and_follow_existing_statuses():
    ps = [P("a", "SEEN", nr=NOW + timedelta(days=1)), P("b", "LEARNING", nr=NOW - timedelta(hours=2)),
          P("c", "RECALLING", nr=NOW - timedelta(days=3)), P("d", "MASTERED", nr=NOW - timedelta(days=9)),
          P("e", "NEW", seen=0)]                     # saved/opened word with no answer: not encountered
    c = pi.vocabulary_counts(ps, NOW)
    assert c == {"encountered": 4, "learned": 3, "mastered": 1, "in_review": 3, "due": 2, "overdue": 1}


def test_duplicate_attempts_counted_once():
    ev = [E("a", True, NOW - timedelta(minutes=5), "s:0"), E("a", True, NOW - timedelta(minutes=4), "s:0"),
          E("b", False, NOW - timedelta(minutes=3), "s:1"), E("c", True, NOW - timedelta(minutes=2))]
    assert len(pi.dedupe_answers(ev)) == 3


def test_activity_uses_local_days_and_ignores_views():
    late = datetime(2026, 12, 2, 20, 0, tzinfo=timezone.utc)     # already Dec 3 in India
    ps = [P("a", "LEARNING", created=late)]
    a = pi.activity([E("a", True, late)], ps, NOW, IST)
    assert a["days"][-1] == {"date": "2026-12-03", "answered": 1, "correct": 1, "new_words": 1}
    assert len(a["days"]) == 30 and a["last_7"]["active_days"] == 1
    utc = pi.activity([E("a", True, late)], ps, NOW, 0)
    assert utc["days"][-2]["answered"] == 1 and utc["days"][-1]["answered"] == 0


def test_recall_rates_have_separate_denominators():
    start = pi.window_start(NOW, 0)
    ps = [P("new1", "LEARNING", created=NOW - timedelta(days=2), correct=2, wrong=1),
          P("old1", "RECALLING", created=NOW - timedelta(days=60), correct=10, wrong=2)]
    ev = [E("new1", False, NOW - timedelta(days=2)), E("new1", True, NOW - timedelta(days=1)),
          E("new1", True, NOW - timedelta(hours=1)), E("old1", True, NOW - timedelta(days=3))]
    r = pi.recall(ev, ps, start, NOW)
    assert r["all_time"] == {"correct": 12, "wrong": 3, "accuracy": 80}
    assert r["first_try"]["answered"] == 1 and r["first_try"]["correct"] == 0   # only new1's first answer
    assert r["review"]["answered"] == 3 and r["review"]["correct"] == 3          # repeats incl. old1
    assert r["first_try"]["accuracy"] is None                                     # < 5 answers: no percentage
    assert r["recent_7"]["answered"] == 4 and len(r["weekly"]) == 4


def test_level_and_topic_aggregation_count_only_published_words():
    pub = [{"id": "a", "cefr": "B1", "topic": "academic"}, {"id": "b", "cefr": "B1", "topic": "academic"},
           {"id": "c", "cefr": "C1", "topic": "science"}]
    ps = [P("a", "MASTERED"), P("c", "LEARNING", nr=NOW - timedelta(days=1)), P("imported", "LEARNING")]
    lv = {l["cefr"]: l for l in pi.by_level(pub, ps)}
    assert lv["B1"] == {"cefr": "B1", "available": 2, "encountered": 1, "learned": 1, "mastered": 1}
    assert lv["C1"]["learned"] == 1 and lv["A1"]["available"] == 0
    tp = pi.by_topic(pub, ps, [{"slug": "academic", "name": "Academic"}, {"slug": "science", "name": "Science"},
                               {"slug": "empty", "name": "Empty"}], NOW)
    assert [t["slug"] for t in tp] == ["academic", "science"]          # topic with no published words hidden
    assert tp[1]["due"] == 1 and tp[0]["mastered"] == 1


def test_recent_sessions_skip_empty_and_link_words():
    s_at = NOW - timedelta(hours=3)
    sessions = [{"answered": 0, "correct": 0, "source": "new", "created_at": NOW - timedelta(hours=1)},
                {"answered": 3, "correct": 2, "source": "review", "created_at": s_at, "duration_ms": 120000}]
    completed = [{"props": {"session_id": "S1", "answered": 3}, "created_at": s_at + timedelta(seconds=1)}]
    answers = [E("a", True, s_at, "S1:0", "S1"), E("b", False, s_at, "S1:1", "S1"), E("a", True, s_at, "S1:2", "S1")]
    rs = pi.recent_sessions(sessions, completed, answers, 0)
    assert rs == [{"label": "Review", "date": s_at.date().isoformat(), "answered": 3, "correct": 2,
                   "accuracy": 67, "minutes": 2, "words": 2}]


def test_next_step_priorities():
    base = {"due": 0}
    assert pi.next_step({"due": 12}, [], 5, "B1")["title"] == "You have 12 words waiting for review"
    assert pi.next_step(base, [{"reasons": ["Missed 2 of your last 3 answers"]}], 5, "B1")["kind"] == "weak"
    assert pi.next_step(base, [], 5, "B1")["title"] == "Continue learning B1 vocabulary"
    assert pi.next_step(base, [], 0, None)["kind"] == "discover"


# ------------------------------------------------------------------ endpoints
WORDS = [{"id": f"w{i}", "headword": f"word{i}", "simple_definition": f"meaning {i}", "cefr": "B1" if i < 5 else "B2",
          "topic": "academic", "status": "PUBLISHED", "part_of_speech": "noun", "academic_importance": 1, "frequency": 1}
         for i in range(10)]


class MultiRepo:
    """Per-user in-memory store, so isolation between students can be checked."""
    def __init__(self):
        self.users = {"u1": {"user_id": "u1", "email": "a@x.org", "name": "Asha", "tier": "free",
                             "password_hash": server.hash_password("secret1")},
                      "u2": {"user_id": "u2", "email": "b@x.org", "name": "Ben", "tier": "free", "password_hash": None}}
        self.profiles = {u: {"user_id": u, "daily_minutes": 10, "level": "B1", "streak": 0, "longest_streak": 0} for u in self.users}
        self.progress = {"u1": {}, "u2": {}}
        self.events = {"u1": [], "u2": []}
        self.sessions = {"u1": [], "u2": []}

    async def get_profile(self, uid): return copy.deepcopy(self.profiles.get(uid))
    async def create_profile(self, doc): self.profiles[doc["user_id"]] = doc
    async def update_profile(self, uid, upd): self.profiles[uid].update(upd)
    async def update_user(self, uid, upd): self.users[uid].update(upd)
    async def get_user_by_id(self, uid): return copy.deepcopy(self.users.get(uid))
    async def get_all_progress(self, uid): return [copy.deepcopy(p) for p in self.progress[uid].values()]
    async def find_published_words(self): return copy.deepcopy(WORDS)
    async def get_topics(self): return [{"slug": "academic", "name": "Academic Vocabulary", "icon": "school"}]
    async def get_study_sessions(self, uid): return copy.deepcopy(self.sessions[uid])
    async def get_events_since(self, uid, ev, since):
        return [copy.deepcopy(e) for e in self.events[uid] if e["event"] == ev and e["created_at"] >= since]
    async def get_answer_events_since(self, uid, since): return await self.get_events_since(uid, "answer_submitted", since)
    async def log_event(self, uid, ev, props): self.events[uid].append({"event": ev, "props": props, "created_at": datetime.now(timezone.utc)})
    async def find_words_for_mission(self, seen, exam): return [copy.deepcopy(w) for w in WORDS if w["id"] not in seen]
    async def find_words_by_ids(self, ids): return [copy.deepcopy(w) for w in WORDS if w["id"] in ids]
    async def get_progress_by_statuses(self, uid, statuses):
        return [copy.deepcopy(p) for p in self.progress[uid].values() if p.get("status") in statuses]


@pytest.fixture
def env(monkeypatch):
    repo = MultiRepo()
    monkeypatch.setattr(server, "repo", repo)
    who = {"uid": "u1"}
    server.app.dependency_overrides[server.get_current_user] = lambda: copy.deepcopy(repo.users[who["uid"]])
    yield TestClient(server.app), repo, who
    server.app.dependency_overrides.clear()


def test_new_student_overview_has_no_fake_numbers(env):
    client, repo, who = env
    o = client.get("/api/progress/overview", params={"tz_offset": IST}).json()
    assert o["is_new_student"] is True and o["counts"]["encountered"] == 0
    assert o["recall"]["all_time"]["accuracy"] is None and o["strengthen"] == [] and o["sessions"] == []
    assert o["next_step"]["kind"] == "new"


def test_overview_is_isolated_per_student(env):
    client, repo, who = env
    now = datetime.now(timezone.utc)
    repo.progress["u2"]["w1"] = P("w1", "MASTERED", correct=9, mastery=95)
    repo.events["u2"].append({"event": "answer_submitted", "props": {"word_id": "w1", "correct": True}, "created_at": now})
    repo.progress["u1"]["w2"] = P("w2", "LEARNING", nr=now - timedelta(days=2), recent=[0, 0], wrong=2, mastery=20)
    o = client.get("/api/progress/overview", params={"user_id": "u2"}).json()   # a foreign id is ignored
    assert o["counts"]["encountered"] == 1 and o["counts"]["mastered"] == 0 and o["counts"]["due"] == 1
    assert [w["word_id"] for w in o["strengthen"]] == ["w2"] and o["strengthen"][0]["reasons"][0].startswith("Missed 2")
    assert o["next_step"]["kind"] == "review"
    who["uid"] = "u2"
    o2 = client.get("/api/progress/overview").json()
    assert o2["counts"]["mastered"] == 1 and o2["strengthen"] == []


def test_overview_survives_unreadable_answer_log(env, monkeypatch):
    client, repo, who = env

    async def boom(*a, **k):
        raise RuntimeError("down")
    monkeypatch.setattr(repo, "get_answer_events_since", boom)
    o = client.get("/api/progress/overview").json()
    assert o["activity"] is None and o["recall"] is None and o["levels"] is not None


def test_overview_reports_skills_reading_and_memory_insights(env):
    client, repo, who = env
    now = datetime.now(timezone.utc)
    repo.progress["u1"]["w2"] = P("w2", "LEARNING", nr=now - timedelta(days=2), recent=[1, 0], wrong=1)
    for i in range(5):
        repo.events["u1"].append({"event": "answer_submitted", "created_at": now - timedelta(minutes=i),
                                  "props": {"word_id": "w2", "correct": i < 4, "mode": "spelling", "skill": "recall",
                                            "attempt_id": f"a{i}"}})
    repo.events["u1"].append({"event": "article_completed", "created_at": now,
                              "props": {"article_id": "a-busy-saturday", "correct": 2, "total": 3}})
    o = client.get("/api/progress/overview").json()
    assert o["skills"]["recall"] == {"answered": 5, "correct": 4, "accuracy": 80}
    assert o["skills"]["recognition"]["accuracy"] is None
    assert o["reading"] == {"articles": 1, "checks": 1, "comprehension": 67}
    mi = o["memory_insights"]
    assert mi["is_estimate"] is True and mi["needs_attention"]["count"] == 1
    assert mi["needs_attention"]["words"][0]["word_id"] == "w2" and "word_ids" not in mi["needs_attention"]


def test_profile_update_persists_valid_values_only(env):
    client, repo, who = env
    r = client.patch("/api/profile", json={"name": "  Asha   K ", "daily_minutes": 15, "level": "b2", "reason": "IELTS"})
    assert r.status_code == 200
    assert repo.users["u1"]["name"] == "Asha K"
    assert repo.profiles["u1"]["daily_minutes"] == 15 and repo.profiles["u1"]["level"] == "B2"
    assert repo.profiles["u2"]["daily_minutes"] == 10                    # other student untouched
    for bad in ({"daily_minutes": 7}, {"level": "D9"}, {"reason": "hack"}, {"name": "   "}):
        assert client.patch("/api/profile", json=bad).status_code == 422
    assert client.patch("/api/profile", json={"tier": "pro"}).status_code == 200 and repo.users["u1"]["tier"] == "free"


def test_daily_goal_changes_target_but_not_entitlement(env):
    client, repo, who = env
    client.patch("/api/profile", json={"daily_minutes": 30})
    sel = __import__("asyncio").run(server.select_mission_words(repo.users["u1"], 0))
    assert sel["target"] == 36 and sel["new_count"] <= server.ENTITLEMENTS["free"]["daily_new_words"]


def test_password_change(env):
    client, repo, who = env
    assert client.post("/api/auth/password", json={"current_password": "wrong", "new_password": "newpass1"}).status_code == 400
    assert client.post("/api/auth/password", json={"current_password": "secret1", "new_password": "newpass1"}).status_code == 200
    assert server.verify_password("newpass1", repo.users["u1"]["password_hash"])
    who["uid"] = "u2"   # Google account: no password to change
    assert client.post("/api/auth/password", json={"current_password": "x", "new_password": "newpass1"}).status_code == 400
