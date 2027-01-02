"""M1.5 Verified Indian Exam Content tests (unit, HTTP, admin-only, isolation, M1.4 compat)."""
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
from tools.eval_indian_exam_content import run_indian_exam_evaluation  # noqa: E402


def test_m15_eval_harness_passes_100_pct():
    report = run_indian_exam_evaluation()
    assert report["meets_target"] is True, [c for c in report["checks"] if not c["passed"]]


def test_source_registry_and_rights_enforcement():
    # Every official source must belong to a verified issuing-authority domain
    for src in iec.OFFICIAL_SOURCE_REGISTRY:
        assert iec.validate_source_record(src)["ok"] is True
        assert iec.validate_source_record(src)["is_official_domain"] is True
    # Missing license / unclear rights forces metadata_only and blocks approval
    batch = iec.ingest_exam_content_batch([
        {"exam_slug": "rpsc", "source_id": "src_rpsc_portal", "source_type": "official_historical_paper", "license_status": "unclear", "record_kind": "pyq", "prompt": "SYNTHETIC"},
    ])
    item = batch["accepted"][0]
    assert item["metadata_only"] is True and item["prompt"] is None
    assert item["review_status"] == "research"
    # Transition research -> pending_review -> attempt approve (blocked due to unclear license)
    t1 = iec.transition_review_status(item, "pending_review", reviewer_id="adm_1")
    assert t1["ok"] is True
    t2 = iec.transition_review_status(t1["item"], "approved", reviewer_id="adm_1")
    assert t2["ok"] is False and t2["error"] == "rights_do_not_permit_approval"


def test_review_state_machine_audit_and_reason_requirements():
    item = {"source_id": "src_ssc_gov_portal", "source_type": "editorial_practice", "license_status": "owned", "review_status": "pending_review"}
    assert iec.transition_review_status(item, "rejected", reviewer_id="adm_1", reason="no")["ok"] is False
    r = iec.transition_review_status(item, "needs_correction", reviewer_id="adm_1", reason="Clarify distractor wording")
    assert r["ok"] is True
    assert r["audit"]["from_status"] == "pending_review"
    assert r["audit"]["to_status"] == "needs_correction"
    # Cannot jump directly from needs_correction -> approved without re-entering pending_review
    assert iec.transition_review_status(r["item"], "approved", reviewer_id="adm_1")["ok"] is False


def test_http_exam_sources_coverage_and_admin_guards(monkeypatch):
    import server
    import session_tokens

    now = datetime.now(timezone.utc)
    tok_user = "tok-m15-user-00000000000000000000000"
    tok_admin = "tok-m15-admin-0000000000000000000000"
    sessions = {
        session_tokens.hash_token(tok_user): {"user_id": "user_m15", "expires_at": now + timedelta(days=1)},
        session_tokens.hash_token(tok_admin): {"user_id": "admin_m15", "expires_at": now + timedelta(days=1)},
    }
    users = {
        "user_m15": {"user_id": "user_m15", "email": "u@example.invalid", "role": "user", "email_verified": True, "tier": "free"},
        "admin_m15": {"user_id": "admin_m15", "email": "admin@example.invalid", "role": "admin", "email_verified": True, "tier": "pro"},
    }

    monkeypatch.setenv("ADMIN_EMAILS", "admin@example.invalid")
    monkeypatch.setattr(server.repo, "get_session", lambda h: AsyncMock(return_value=sessions.get(h))())
    monkeypatch.setattr(server.repo, "get_user_by_id", lambda uid: AsyncMock(return_value=users.get(uid))())
    monkeypatch.setattr(server.repo, "get_exam_by_slug", AsyncMock(return_value=None))
    monkeypatch.setattr(server.repo, "find_published_words_by_exam", AsyncMock(return_value=[]))

    client = TestClient(server.app)

    # Unauthenticated rejected
    assert client.get("/api/exams/ssc_cgl/sources").status_code == 401
    assert client.get("/api/exams/ssc_cgl/coverage").status_code == 401
    assert client.get("/api/admin/exams/sources").status_code == 401

    # Learner can read honest sources & coverage for known Indian exam slugs
    r_src = client.get("/api/exams/ssc_cgl/sources", headers={"Authorization": f"Bearer {tok_user}"})
    assert r_src.status_code == 200
    assert r_src.json()["sources"][0]["source_url"] == "https://ssc.gov.in/"
    r_cov = client.get("/api/exams/upsc/coverage", headers={"Authorization": f"Bearer {tok_user}"})
    assert r_cov.status_code == 200
    assert r_cov.json()["coverage_label"] == "awaiting_review"
    assert r_cov.json()["verified_historical_questions"] == 0
    assert r_cov.json()["approved_vocabulary"] == 0

    # Unknown exam returns 404
    assert client.get("/api/exams/unknown_xyz/sources", headers={"Authorization": f"Bearer {tok_user}"}).status_code == 404

    # Normal user blocked from admin-only review endpoints
    assert client.get("/api/admin/exams/sources", headers={"Authorization": f"Bearer {tok_user}"}).status_code == 403
    assert client.post("/api/admin/exams/content/validate", headers={"Authorization": f"Bearer {tok_user}"}, json={"records": []}).status_code == 403
    assert client.post("/api/admin/exams/content/review", headers={"Authorization": f"Bearer {tok_user}"}, json={"item": {}, "to_status": "approved"}).status_code == 403

    # Verified admin can access sources, validate batches, and enforce review transitions
    h_adm = {"Authorization": f"Bearer {tok_admin}"}
    assert client.get("/api/admin/exams/sources", headers=h_adm).status_code == 200
    r_val = client.post("/api/admin/exams/content/validate", headers=h_adm, json={"records": [
        {"exam_slug": "ssc_cgl", "source_id": "src_ssc_gov_portal", "source_type": "editorial_practice", "license_status": "owned", "record_kind": "vocab", "word_id": "w_1"},
    ]})
    assert r_val.status_code == 200 and r_val.json()["summary"]["accepted_count"] == 1
    assert r_val.json()["accepted"][0]["review_status"] == "pending_review"

    r_rev = client.post("/api/admin/exams/content/review", headers=h_adm, json={
        "item": r_val.json()["accepted"][0],
        "to_status": "approved",
        "reason": "Checked provenance and Word DNA link",
    })
    # SEC-02: approval from a client-supplied object is refused; nothing is persisted by this endpoint
    assert r_rev.status_code == 409 and r_rev.json()["detail"]["persisted"] is False
    r_sim = client.post("/api/admin/exams/content/review", headers=h_adm, json={
        "item": r_val.json()["accepted"][0], "to_status": "needs_correction", "reason": "Source year is unclear"})
    assert r_sim.status_code == 200 and r_sim.json()["persisted"] is False
    assert r_sim.json()["item"]["review_status"] == "needs_correction"
