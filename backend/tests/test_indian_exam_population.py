"""M1.6 Indian Exam Content Acquisition & Population tests."""
from __future__ import annotations

import os
import sys
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock

from fastapi.testclient import TestClient

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

import indian_exam_content as iec  # noqa: E402
from tools.eval_indian_content_population import run_population_evaluation  # noqa: E402


def test_m16_population_eval_passes_100_pct():
    report = run_population_evaluation()
    assert report["meets_target"] is True, [c for c in report["checks"] if not c["passed"]]


def test_http_syllabus_approved_only_content_and_admin_review_queue(monkeypatch):
    import server
    import session_tokens

    now = datetime.now(timezone.utc)
    tok_user = "tok-m16-user-00000000000000000000000"
    tok_admin = "tok-m16-admin-0000000000000000000000"
    sessions = {
        session_tokens.hash_token(tok_user): {"user_id": "user_m16", "expires_at": now + timedelta(days=1)},
        session_tokens.hash_token(tok_admin): {"user_id": "admin_m16", "expires_at": now + timedelta(days=1)},
    }
    users = {
        "user_m16": {"user_id": "user_m16", "email": "u@example.invalid", "role": "user", "email_verified": True, "tier": "free"},
        "admin_m16": {"user_id": "admin_m16", "email": "admin@example.invalid", "role": "admin", "email_verified": True, "tier": "pro"},
    }
    monkeypatch.setenv("ADMIN_EMAILS", "admin@example.invalid")
    monkeypatch.setattr(server.repo, "get_session", lambda h: AsyncMock(return_value=sessions.get(h))())
    monkeypatch.setattr(server.repo, "get_user_by_id", lambda uid: AsyncMock(return_value=users.get(uid))())
    monkeypatch.setattr(server.repo, "get_exam_by_slug", AsyncMock(return_value=None))
    monkeypatch.setattr(server.repo, "find_published_words_by_exam", AsyncMock(return_value=[]))

    client = TestClient(server.app)
    h_u = {"Authorization": f"Bearer {tok_user}"}
    h_a = {"Authorization": f"Bearer {tok_admin}"}

    # Unauthenticated blocked
    assert client.get("/api/exams/ssc_cgl/syllabus").status_code == 401
    assert client.get("/api/exams/ssc_cgl/content").status_code == 401
    assert client.get("/api/admin/exams/review-queue").status_code == 401

    # Learner sees structured SSC CGL syllabus topics with explicit origin
    r_syl = client.get("/api/exams/ssc_cgl/syllabus", headers=h_u)
    assert r_syl.status_code == 200
    assert r_syl.json()["total_topics"] == 10
    assert all(t["topic_origin"] == "explicit_syllabus" for t in r_syl.json()["topics"])

    # Learner content endpoint STRICTLY excludes pending_review / research items
    r_cnt = client.get("/api/exams/ssc_cgl/content", headers=h_u)
    assert r_cnt.status_code == 200
    assert r_cnt.json()["approved_vocabulary"] == []
    assert r_cnt.json()["approved_questions"] == []
    assert r_cnt.json()["pending_review_count"] >= 3

    # Coverage reports real syllabus_topics_extracted and zero fabricated approved counts
    r_cov = client.get("/api/exams/ssc_cgl/coverage", headers=h_u)
    assert r_cov.status_code == 200
    assert r_cov.json()["syllabus_topics_extracted"] == 10
    assert r_cov.json()["verified_historical_questions"] == 0

    # Normal user blocked from admin review queue; verified admin allowed
    assert client.get("/api/admin/exams/review-queue", headers=h_u).status_code == 403
    r_q = client.get("/api/admin/exams/review-queue", headers=h_a)
    assert r_q.status_code == 200
    assert r_q.json()["total"] == 16
    assert iec.get_review_queue(exam_slug="rspcb_jee")
