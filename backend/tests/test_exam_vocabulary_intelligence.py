"""Comprehensive M1.4 Exam Vocabulary Intelligence tests.

Covers:
  - All 10 learner scenarios (A-J) via real HTTP endpoints & deterministic engine
  - Provenance/verification gating (no unverified official PYQ claims)
  - FSRS-6 scheduling authority preservation
  - Assessment answer-key protection & strict validation
  - Cross-user isolation, auth enforcement, Pro exam lock enforcement
  - Automated exam quality evaluation harness
"""
from __future__ import annotations

import os
import sys
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock

from fastapi.testclient import TestClient

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

import exam_intelligence as ei  # noqa: E402
from tools.eval_exam_intelligence import run_exam_evaluation  # noqa: E402

EXAMS = {
    "ielts": {"slug": "ielts", "name": "IELTS", "full_name": "International English Language Testing System", "category": "study_abroad"},
    "gre": {"slug": "gre", "name": "GRE", "full_name": "Graduate Record Examination", "category": "grad_school"},
}
WORDS = [
    {"id": "w_1", "headword": "mitigate", "canonical_key": "mitigate", "status": "PUBLISHED", "cefr": "C1", "topic": "academic", "exam_relevance": ["ielts", "gre"], "academic_importance": 5, "simple_definition": "to make less severe or painful"},
    {"id": "w_2", "headword": "pragmatic", "canonical_key": "pragmatic", "status": "PUBLISHED", "cefr": "B2", "topic": "academic", "exam_relevance": ["ielts", "gre"], "academic_importance": 4, "simple_definition": "dealing with things sensibly and realistically"},
    {"id": "w_3", "headword": "meticulous", "canonical_key": "meticulous", "status": "PUBLISHED", "cefr": "C1", "topic": "academic", "exam_relevance": ["ielts", "gre"], "academic_importance": 4, "simple_definition": "showing great attention to detail"},
    {"id": "w_4", "headword": "lucid", "canonical_key": "lucid", "status": "PUBLISHED", "cefr": "C1", "topic": "academic", "exam_relevance": ["ielts", "gre"], "academic_importance": 4, "simple_definition": "clear and easy to understand"},
    {"id": "w_5", "headword": "abundant", "canonical_key": "abundant", "status": "PUBLISHED", "cefr": "B2", "topic": "academic", "exam_relevance": ["ielts"], "academic_importance": 3, "simple_definition": "present in great quantity"},
]
BY_ID = {w["id"]: w for w in WORDS}


def _ev(aid: str, wid: str, mode: str, correct: bool, *, confused_with=None, days_ago=1, now=None):
    base = now or datetime.now(timezone.utc)
    return {
        "created_at": (base - timedelta(days=days_ago)).isoformat(),
        "props": {"attempt_id": aid, "word_id": wid, "mode": mode, "correct": correct, "confused_with": confused_with, "response_ms": 5000},
    }


def _make_client(monkeypatch, *, user_progress=None, user_events=None):
    import server
    import session_tokens

    now = datetime.now(timezone.utc)
    tok_a = "tok-m14-user-a-000000000000000000000"
    tok_b = "tok-m14-user-b-000000000000000000000"
    sessions = {
        session_tokens.hash_token(tok_a): {"user_id": "user_m14_a", "expires_at": now + timedelta(days=1)},
        session_tokens.hash_token(tok_b): {"user_id": "user_m14_b", "expires_at": now + timedelta(days=1)},
    }
    users = {
        "user_m14_a": {"user_id": "user_m14_a", "email": "a@example.invalid", "name": "A", "tier": "free"},
        "user_m14_b": {"user_id": "user_m14_b", "email": "b@example.invalid", "name": "B", "tier": "free"},
    }
    prog_store = user_progress or {}
    ev_store = user_events or {}
    logged = []

    async def _get_session(h):
        return sessions.get(h)

    async def _get_user(uid):
        return users.get(uid)

    async def _get_exam(slug):
        return EXAMS.get(slug)

    async def _words_by_exam(slug):
        return [dict(w) for w in WORDS if slug in (w.get("exam_relevance") or [])]

    async def _all_progress(uid):
        return list(prog_store.get(uid, []))

    async def _events(uid, since):
        return list(ev_store.get(uid, []))

    async def _log_event(uid, name, props):
        logged.append((uid, name, props))

    monkeypatch.setattr(server.repo, "get_session", _get_session)
    monkeypatch.setattr(server.repo, "get_user_by_id", _get_user)
    monkeypatch.setattr(server.repo, "get_exams", AsyncMock(return_value=list(EXAMS.values())))
    monkeypatch.setattr(server.repo, "get_exam_by_slug", _get_exam)
    monkeypatch.setattr(server.repo, "count_words_by_exam", AsyncMock(return_value=5))
    monkeypatch.setattr(server.repo, "find_published_words_by_exam", _words_by_exam)
    monkeypatch.setattr(server.repo, "get_all_progress", _all_progress)
    monkeypatch.setattr(server.repo, "get_answer_events_since", _events)
    monkeypatch.setattr(server.repo, "log_event", _log_event)
    monkeypatch.setattr(server.repo, "get_profile", AsyncMock(return_value={"level": "B2", "daily_minutes": 10, "exam_slug": "ielts", "exam_date": (datetime.now(timezone.utc).date() + timedelta(days=30)).isoformat()}))
    monkeypatch.setattr(server.repo, "get_word", lambda wid: AsyncMock(return_value=BY_ID.get(wid))())
    monkeypatch.setattr(server.repo, "find_saved_word", AsyncMock(return_value=None))
    monkeypatch.setattr(server.repo, "get_word_progress", AsyncMock(return_value=None))
    monkeypatch.setattr(server.repo, "find_exams_by_slugs", AsyncMock(return_value=[EXAMS["ielts"]]))
    monkeypatch.setattr(server.repo, "find_words_by_headwords", AsyncMock(return_value=[]))
    monkeypatch.setattr(server, "_published_comparisons", AsyncMock(return_value=[]))
    monkeypatch.setattr(server, "build_word_graph", AsyncMock(return_value={"synonyms": [], "antonyms": [], "related": [], "confusing_words": []}))

    return TestClient(server.app), {"Authorization": f"Bearer {tok_a}"}, {"Authorization": f"Bearer {tok_b}"}, now, logged


def test_m14_eval_harness_passes():
    report = run_exam_evaluation()
    assert report["meets_target"] is True, report
    assert report["score_pct"] == 100.0, [c for c in report["checks"] if not c["passed"]]


def test_scenario_a_new_exam_learner_no_fabricated_readiness(monkeypatch):
    client, h_a, _, _, _ = _make_client(monkeypatch)
    r = client.get("/api/exams/ielts", headers=h_a)
    assert r.status_code == 200
    body = r.json()
    assert body["metadata"]["support_tier"] == "partially_supported"
    assert body["readiness"]["readiness_status"] == "insufficient_data"
    assert body["readiness"]["assessment_performance"]["accuracy_pct"] is None
    assert body["readiness"]["fsrs_authoritative"] is True
    assert any(s["kind"] == "exam_new_vocabulary" for s in body["pathway"]["steps"])


def test_scenario_b_and_c_existing_learner_and_strong_learner(monkeypatch):
    now = datetime.now(timezone.utc)
    progs = {
        "user_m14_a": [
            {"word_id": w["id"], "times_seen": 6, "status": "MASTERED", "recent_results": [1, 1, 1], "next_review_at": (now + timedelta(days=10)).isoformat()}
            for w in WORDS
        ]
    }
    evs = {"user_m14_a": [_ev(f"s{i}", w["id"], "multiple_choice", True, days_ago=1, now=now) for i, w in enumerate(WORDS)]}
    client, h_a, _, _, _ = _make_client(monkeypatch, user_progress=progs, user_events=evs)
    rd = client.get("/api/exams/ielts/readiness", headers=h_a).json()
    assert rd["coverage"]["coverage_pct"] == 100
    assert rd["coverage"]["mastery_pct"] == 100
    assert rd["readiness_status"] == "strong_progress"
    assert rd["assessment_performance"]["accuracy_pct"] == 100


def test_scenario_d_e_f_weak_context_and_due_fsrs_priority(monkeypatch):
    now = datetime.now(timezone.utc)
    due_iso = (now - timedelta(days=3)).isoformat()
    progs = {
        "user_m14_a": [
            {"word_id": "w_1", "times_seen": 5, "status": "LEARNING", "recent_results": [0, 0, 1], "next_review_at": due_iso},
        ]
    }
    evs = {
        "user_m14_a": [
            _ev("e1", "w_1", "fill_blank", False, days_ago=2, now=now),
            _ev("e2", "w_1", "fill_blank", False, days_ago=1, now=now),
            _ev("e3", "w_1", "fill_blank", False, days_ago=1, now=now),
            _ev("e4", "w_1", "fill_blank", False, days_ago=1, now=now),
            _ev("e5", "w_1", "fill_blank", True, days_ago=1, now=now),
        ]
    }
    client, h_a, _, _, _ = _make_client(monkeypatch, user_progress=progs, user_events=evs)
    body = client.get("/api/exams/ielts", headers=h_a).json()
    assert body["pathway"]["steps"][0]["kind"] == "exam_fsrs_review"
    assert body["pathway"]["steps"][0]["category"] == "scheduled_review"
    assert body["readiness"]["adaptive_remediation"]["weak_words_count"] == 1
    assert any(s["skill"] == "context" for s in body["readiness"]["adaptive_remediation"]["weakest_skills"])
    # FSRS schedule untouched
    assert progs["user_m14_a"][0]["next_review_at"] == due_iso


def test_scenario_g_h_assessment_submission_no_key_leak_and_word_exam_context(monkeypatch):
    client, h_a, _, _, logged = _make_client(monkeypatch)
    r_ass = client.get("/api/exams/ielts/assessment?limit=3", headers=h_a)
    assert r_ass.status_code == 200
    items = r_ass.json()["items"]
    assert len(items) == 3
    assert all("answer_index" not in it and it["is_official_pyq"] is False for it in items)

    # Server-side grading
    sub = client.post(
        "/api/exams/ielts/assessment/submit",
        headers=h_a,
        json={"item_id": items[0]["item_id"], "selected_index": 0, "attempt_id": "att_exam_1", "response_ms": 4200},
    )
    assert sub.status_code == 200
    assert sub.json()["is_official_pyq"] is False
    assert sub.json()["fsrs_authoritative"] is True
    assert len(logged) == 1 and logged[0][1] == "answer_submitted"

    # Extra field (e.g. user_id override or answer_index manipulation) rejected with 422
    bad = client.post(
        "/api/exams/ielts/assessment/submit",
        headers=h_a,
        json={"item_id": items[0]["item_id"], "selected_index": 0, "attempt_id": "att_exam_2", "user_id": "evil"},
    )
    assert bad.status_code == 422

    # Word detail exposes exam_context
    r_word = client.get("/api/words/w_1", headers=h_a)
    assert r_word.status_code == 200
    assert r_word.json()["exam_context"]["has_verified_tags"] is True


def test_scenario_i_and_j_provenance_auth_lock_and_isolation(monkeypatch):
    client, h_a, h_b, _, _ = _make_client(
        monkeypatch,
        user_progress={"user_m14_a": [{"word_id": "w_1", "times_seen": 3, "status": "LEARNING", "recent_results": [0, 0]}]},
    )
    # Unauthenticated blocked
    assert client.get("/api/exams/ielts/readiness").status_code == 401
    assert client.get("/api/exams/ielts/assessment").status_code == 401
    assert client.post("/api/exams/ielts/assessment/submit", json={}).status_code == 401

    # Free user blocked from Pro-locked GRE assessment
    assert client.get("/api/exams/gre/assessment", headers=h_a).status_code == 403

    # Unknown exam returns 404
    assert client.get("/api/exams/nonexistent/readiness", headers=h_a).status_code == 404

    # Cross-user isolation
    rd_a = client.get("/api/exams/ielts/readiness", headers=h_a).json()
    rd_b = client.get("/api/exams/ielts/readiness", headers=h_b).json()
    assert rd_a["coverage"]["encountered"] == 1
    assert rd_b["coverage"]["encountered"] == 0

    # Provenance validator blocks unverified official PYQ claims
    assert not ei.validate_exam_content_item({
        "source_name": "Site", "source_ref": "ref", "retrieved_at": "2026-12-27",
        "exam_slug": "upsc", "verification_status": "estimated", "license_status": "unknown", "is_official_pyq": True,
    })["publish_allowed"]
