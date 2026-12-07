"""SEC-07: Pro exam word lists are enforced on the server, on every path that could list them.
Real sign-in, in-memory repository."""
import os
import sys
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, HERE)

import server  # noqa: E402
from security_fakes import ContentRepo  # noqa: E402

PW = "correct-horse-1"
GRE_IDS = {f"w{i}" for i in range(1, 7)}
TOEFL_IDS = {f"w{i}" for i in range(7, 10)}


@pytest.fixture
def env(monkeypatch):
    repo = ContentRepo()
    repo.add_user("free1", "free1@example.org", PW, verified=True)
    repo.add_user("pro1", "pro1@example.org", PW, tier="pro", verified=True)
    repo.add_user("pro_active", "pa@example.org", PW, tier="pro", verified=True,
                  pro_until=datetime.now(timezone.utc) + timedelta(days=5))
    repo.add_user("pro_lapsed", "pl@example.org", PW, tier="pro", verified=True,
                  pro_until=datetime.now(timezone.utc) - timedelta(minutes=1))
    monkeypatch.setattr(server, "repo", repo)
    monkeypatch.setenv("RL_LOGIN_FAIL_IP", "1000/60")
    c = TestClient(server.app)
    cache = {}

    def who(name, email=None):
        if name not in cache:
            r = c.post("/api/auth/login", json={"email": email or f"{name}@example.org", "password": PW})
            assert r.status_code == 200, r.text
            cache[name] = {"Authorization": "Bearer " + r.json()["token"]}
        return cache[name]
    return c, repo, who


def ids(resp):
    return {w["id"] for w in resp.json()["words"]}


def test_free_student_gets_no_gre_words_from_the_exam_endpoint(env):
    c, repo, who = env
    r = c.get("/api/exams/gre", headers=who("free1"))
    assert r.status_code == 200
    d = r.json()
    assert d["locked"] is True and d["words"] == [] and d["total_words"] == 6        # the app still shows "Vocabulary (6)" + Unlock
    assert d["exam"]["slug"] == "gre"
    blob = r.text
    assert not any(repo.words[i]["headword"] in blob for i in GRE_IDS)                  # no headword, no definition anywhere


def test_free_student_still_gets_open_exams_in_full(env):
    c, _, who = env
    d = c.get("/api/exams/toefl", headers=who("free1")).json()
    assert d["locked"] is False and {w["id"] for w in d["words"]} == TOEFL_IDS and d["total_words"] == 3


def test_pro_student_gets_the_full_list_and_unlocked_flag(env):
    c, _, who = env
    d = c.get("/api/exams/gre", headers=who("pro1")).json()
    assert d["locked"] is False and {w["id"] for w in d["words"]} == GRE_IDS
    d = c.get("/api/exams/gre", headers=who("pro_active", "pa@example.org")).json()
    assert len(d["words"]) == 6


def test_lapsed_pro_reads_as_free_at_once(env):
    c, _, who = env
    d = c.get("/api/exams/gre", headers=who("pro_lapsed", "pl@example.org")).json()
    assert d["locked"] is True and d["words"] == []


def test_unauthenticated_requests_are_refused(env):
    c, _, _ = env
    for path in ("/api/exams/gre", "/api/exams/toefl", "/api/words?exam=gre", "/api/exams"):
        assert c.get(path).status_code == 401, path
    assert c.get("/api/exams/gre", headers={"Authorization": "Bearer forged"}).status_code == 401


def test_words_filter_cannot_be_used_to_list_a_locked_exam(env):
    c, _, who = env
    h = who("free1")
    r = c.get("/api/words?exam=gre", headers=h)
    assert r.status_code == 403 and r.json()["detail"]["code"] == "PRO_REQUIRED"
    # paging, limits and combined filters cannot reach it either
    for q in ("exam=gre&limit=100", "exam=gre&offset=3&limit=1", "exam=gre&cefr=B2&topic=everyday", "exam=gre&search=word"):
        assert c.get(f"/api/words?{q}", headers=h).status_code == 403, q
    assert c.get("/api/words?exam=GRE", headers=h).status_code in (200, 403)             # unknown slug: no GRE rows either way
    if c.get("/api/words?exam=GRE", headers=h).status_code == 200:
        assert ids(c.get("/api/words?exam=GRE", headers=h)) == set()


def test_words_filter_works_for_open_exams_and_for_pro(env):
    c, _, who = env
    assert ids(c.get("/api/words?exam=toefl", headers=who("free1"))) == TOEFL_IDS
    r = c.get("/api/words?exam=gre&limit=2&offset=2", headers=who("pro1"))
    assert r.status_code == 200 and r.json()["total"] == 6 and len(r.json()["words"]) == 2


def test_practice_for_a_locked_exam_is_still_refused(env):
    c, _, who = env
    assert c.post("/api/practice/start?source=exam&ref=gre", headers=who("free1")).status_code == 402


def test_exam_goal_does_not_leak_the_locked_list_through_recommendations(env):
    """A free student may set GRE as their goal, but the word selectors ignore it until Pro."""
    c, repo, who = env
    repo.profiles["free1"] = {"user_id": "free1", "exam_slug": "gre", "daily_minutes": 10}
    repo.profiles["pro1"] = {"user_id": "pro1", "exam_slug": "gre", "daily_minutes": 10}
    free = c.get("/api/discover/overview", headers=who("free1")).json()
    assert free["active_exam"] is None
    rec = {w["id"] for w in free["recommended"]["words"]}
    pro = c.get("/api/discover/overview", headers=who("pro1")).json()
    assert pro["active_exam"]["slug"] == "gre" and pro["active_exam"]["word_count"] == 6
    assert {w["id"] for w in pro["recommended"]["words"]} <= GRE_IDS
    assert repo.profiles["free1"]["exam_slug"] == "gre"                                  # the stored goal is untouched


def test_content_profile_helper():
    free = {"user_id": "u", "tier": "free"}
    pro = {"user_id": "u", "tier": "pro"}
    assert server.content_profile(free, {"exam_slug": "gmat", "level": "B1"}) == {"exam_slug": None, "level": "B1"}
    assert server.content_profile(free, {"exam_slug": "toefl"})["exam_slug"] == "toefl"
    assert server.content_profile(pro, {"exam_slug": "gmat"})["exam_slug"] == "gmat"
    assert server.exam_is_locked(free, "gre") and not server.exam_is_locked(pro, "gre") and not server.exam_is_locked(free, None)


def test_a_client_cannot_claim_pro_through_the_request(env):
    c, _, who = env
    h = {**who("free1"), "X-Tier": "pro", "X-User-Tier": "pro"}
    assert c.get("/api/exams/gre?tier=pro&is_pro=true&locked=false", headers=h).json()["locked"] is True
    assert c.get("/api/words?exam=gre&tier=pro", headers=h).status_code == 403
