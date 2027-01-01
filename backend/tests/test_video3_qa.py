"""Regression tests for Historical Video 3 feature-wide QA fixes."""

from __future__ import annotations

import os
import sys

os.environ.setdefault("DB_BACKEND", "mongo")
os.environ.setdefault("VOCABIST_ALLOW_LEGACY_DB", "1")
BACKEND = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, BACKEND)

import expressions
import indian_exam_content as iec
import reading_tools as rt
from word_dna import build_word_dna


def _read_backend(name: str) -> str:
    with open(os.path.join(BACKEND, name), encoding="utf-8") as fh:
        return fh.read()


def test_word_dna_accepts_uppercase_curated_and_respects_fsrs_mastery():
    w = {
        "id": "pragmatic",
        "headword": "pragmatic",
        "part_of_speech": "adjective",
        "cefr": "B2",
        "phonetic": "/præɡˈmætɪk/",
        "simple_definition": "Dealing with problems sensibly and practically.",
        "example": "She took a pragmatic approach to the budget.",
        "provenance": {"source": "CURATED"},
        "status": "PUBLISHED",
        "etymology": "From Greek pragma (deed).",
    }
    dna = build_word_dna(w, progress={"status": "RECALLING", "srs_stability": 30.0, "skills": {"recall": 2}})
    assert dna["provenance"]["etymology_status"] == "verified"
    assert dna["validation"]["publish_allowed"] is True
    assert dna["provenance"]["fields"]["meaning"]["verification_status"] == "verified"
    retention = next(s for s in dna["learning_stages"] if s["key"] == "long_term_retention")
    assert retention["state"] == "ready"  # status != MASTERED even when stability >= 21


def test_score_comparison_rejects_out_of_range_and_bool_answers():
    comp = {
        "id": "during-vs-while",
        "questions": [
            {"prompt": "Q1", "options": ["while", "during"], "answer": 1, "explanation": "ok"},
        ],
    }
    assert expressions.score_comparison(comp, [1])["correct"] == 1
    for bad in (-1, 2, 99, True):
        try:
            expressions.score_comparison(comp, [bad])
            raise AssertionError(f"expected ValueError for {bad!r}")
        except ValueError:
            pass


def test_exam_coverage_does_not_claim_partially_verified_without_approved_content():
    cov = iec.compute_exam_coverage("gre", sources=[], content_items=[], published_word_count=50)
    assert cov["coverage_label"] != "partially_verified"


def test_broad_lookup_candidates_and_server_video3_fixes():
    assert rt.normalize_lookup("broad") == "broad"
    cands = rt.lookup_candidates("broad")
    assert "broad" in cands

    srv = _read_backend("server.py")
    assert "d, _available = await dictionary_lookup(norm)" in srv
    assert "if wid not in pool_by_id:" in srv
    assert 'if str(w.get("status") or "PUBLISHED").upper() == "PUBLISHED"' in srv
    assert "pages_truncated = len(reader.pages) > 20" in srv
    assert "if pdf_truncated:" in srv
    assert "if h.endswith(\"ic\"):" in srv
    assert 'forms.add(h + "ally")' in srv
    assert "seen_hw: set = set()" in srv


def test_sentence_feedback_paraphrase_mode_preserves_strict_default():
    import sentence_feedback as sf

    word = {"headword": "put off", "example": "We had to put off the meeting until Friday."}
    text = "Can we postpone the meeting until Friday?"
    cats = sf.verified_categories(text, word, uses_word=False)

    # Default (word-detail writing) stays strict.
    assert sf.should_ask_ai(cats) is False
    # Scenario reply opts into evaluating valid paraphrases.
    assert sf.should_ask_ai(cats, allow_missing_target=True) is True

    # Short or copied replies stay blocked even with allow_missing_target=True.
    short_cats = sf.verified_categories("Maybe tomorrow.", word, uses_word=False)
    assert sf.should_ask_ai(short_cats, allow_missing_target=True) is False
    copied_cats = sf.verified_categories(word["example"], word, uses_word=True)
    assert sf.should_ask_ai(copied_cats, allow_missing_target=True) is False

    ai_ok = sf.parse_ai_feedback({
        "meaning_fits": True,
        "grammar_ok": True,
        "did_well": "Natural and polite way to reschedule.",
        "improvement": "",
        "natural_version": text,
        "why": "",
    }, text)
    fb = sf.structured_feedback(text, word, cats, ai_ok, allow_paraphrase=True)
    assert fb["did_well"] == {"text": "Natural and polite way to reschedule.", "source": "ai"}
    assert fb["improvement"] is None
    assert "Optional:" in fb["try_again"]["prompt"]

    # Strict default still reports missing target word as an error.
    strict_fb = sf.structured_feedback(text, word, cats, ai_ok)
    assert strict_fb["improvement"]["source"] == "verified"
    assert "put off" in strict_fb["improvement"]["text"]

    # When AI is unavailable, target_word check remains honest.
    no_ai_fb = sf.structured_feedback(text, word, cats, None, allow_paraphrase=True)
    assert no_ai_fb["improvement"]["source"] == "verified"
    assert "put off" in no_ai_fb["improvement"]["text"]


def _exam_test_client(monkeypatch):
    from datetime import datetime, timedelta, timezone
    from unittest.mock import AsyncMock

    from fastapi.testclient import TestClient

    import server
    import session_tokens

    now = datetime.now(timezone.utc)
    exams = {
        "ielts": {"slug": "ielts", "name": "IELTS", "full_name": "IELTS", "category": "study_abroad"},
        "gre": {"slug": "gre", "name": "GRE", "full_name": "GRE", "category": "grad_school"},
    }
    words = [
        {"id": "w_1", "headword": "mitigate", "canonical_key": "mitigate", "status": "PUBLISHED",
         "cefr": "C1", "exam_relevance": ["ielts", "gre"], "simple_definition": "make less severe"},
        {"id": "w_2", "headword": "laconic", "canonical_key": "laconic", "status": "PUBLISHED",
         "cefr": "C2", "exam_relevance": ["gre"], "simple_definition": "using very few words"},
    ]
    tok_free = "tok-v3-free-0000000000000000000000000"
    tok_pro = "tok-v3-pro-00000000000000000000000000"
    sessions = {
        session_tokens.hash_token(tok_free): {"user_id": "v3_free", "expires_at": now + timedelta(days=1)},
        session_tokens.hash_token(tok_pro): {"user_id": "v3_pro", "expires_at": now + timedelta(days=1)},
    }
    users = {
        "v3_free": {"user_id": "v3_free", "email": "free@example.invalid", "tier": "free"},
        "v3_pro": {"user_id": "v3_pro", "email": "pro@example.invalid", "tier": "pro"},
    }
    profiles = {
        "v3_free": {"user_id": "v3_free", "level": "B2", "daily_minutes": 10, "exam_slug": "ielts"},
        "v3_pro": {"user_id": "v3_pro", "level": "B2", "daily_minutes": 10, "exam_slug": "ielts"},
    }

    async def _get_session(h):
        return sessions.get(h)

    async def _get_user(uid):
        return users.get(uid)

    async def _get_exam(slug):
        return exams.get(str(slug or "").strip().lower())

    async def _words_by_exam(slug):
        s = str(slug or "").strip().lower()
        return [dict(w) for w in words if s in (w.get("exam_relevance") or [])]

    async def _get_profile(uid):
        return dict(profiles[uid])

    async def _update_profile(uid, upd):
        profiles[uid].update(upd)

    monkeypatch.setattr(server.repo, "get_session", _get_session)
    monkeypatch.setattr(server.repo, "get_user_by_id", _get_user)
    monkeypatch.setattr(server.repo, "get_exam_by_slug", _get_exam)
    monkeypatch.setattr(server.repo, "find_published_words_by_exam", _words_by_exam)
    monkeypatch.setattr(server.repo, "get_all_progress", AsyncMock(return_value=[]))
    monkeypatch.setattr(server.repo, "get_answer_events_since", AsyncMock(return_value=[]))
    monkeypatch.setattr(server.repo, "get_profile", _get_profile)
    monkeypatch.setattr(server.repo, "update_profile", _update_profile)

    return TestClient(server.app), {"Authorization": f"Bearer {tok_free}"}, {"Authorization": f"Bearer {tok_pro}"}, profiles


def test_exam_detail_and_goal_enforce_locked_exams_server_side(monkeypatch):
    client, h_free, h_pro, profiles = _exam_test_client(monkeypatch)

    # Unauthenticated requests refused.
    assert client.get("/api/exams/gre").status_code == 401
    assert client.post("/api/profile/exam-goal", json={"exam_slug": "gre"}).status_code == 401

    # Free user cannot read full word list or pathway for locked exams (including uppercase bypass).
    for slug in ("gre", "GRE"):
        r = client.get(f"/api/exams/{slug}", headers=h_free)
        assert r.status_code == 200
        body = r.json()
        assert body["locked"] is True
        assert body["words"] == []
        assert body["pathway"] is None
        assert body["total_words"] == 2

    # Free user still accesses unlocked exams normally.
    ielts = client.get("/api/exams/ielts", headers=h_free)
    assert ielts.status_code == 200
    assert ielts.json()["locked"] is False
    assert len(ielts.json()["words"]) == 1

    # Pro user receives full locked-exam word list and pathway.
    pro_gre = client.get("/api/exams/gre", headers=h_pro)
    assert pro_gre.status_code == 200
    assert pro_gre.json()["locked"] is False
    assert len(pro_gre.json()["words"]) == 2
    assert pro_gre.json()["pathway"] is not None

    # POST /profile/exam-goal enforces 403 for locked exams, 404 for unknown exams, 200 for allowed.
    assert client.post("/api/profile/exam-goal", json={"exam_slug": "gre"}, headers=h_free).status_code == 403
    assert client.post("/api/profile/exam-goal", json={"exam_slug": "GRE"}, headers=h_free).status_code == 403
    assert profiles["v3_free"]["exam_slug"] == "ielts"
    assert client.post("/api/profile/exam-goal", json={"exam_slug": "nonexistent"}, headers=h_free).status_code == 404
    assert client.post("/api/profile/exam-goal", json={"exam_slug": "ielts"}, headers=h_free).status_code == 200
    pro_goal = client.post("/api/profile/exam-goal", json={"exam_slug": "gre"}, headers=h_pro)
    assert pro_goal.status_code == 200
    assert pro_goal.json()["profile"]["exam_slug"] == "gre"


def test_scenario_reply_evaluates_paraphrases_and_guards_ai_failures(monkeypatch):
    from datetime import datetime, timedelta, timezone
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from fastapi.testclient import TestClient

    import ai.gateway as gw_mod
    import server
    import session_tokens

    now = datetime.now(timezone.utc)
    tok = "tok-v3-scen-0000000000000000000000000"
    logged: list = []
    scenario = {
        "id": "reschedule-chat",
        "status": "PUBLISHED",
        "context": "Asking a colleague to move a meeting.",
        "response_tasks": [{
            "turn": "Can we meet on Wednesday at 3?",
            "prompt": "Ask to move the meeting to Friday.",
            "target": "put off",
            "model_answer": "Could we put off the meeting until Friday?",
        }],
    }

    async def _get_session(h):
        if h == session_tokens.hash_token(tok):
            return {"user_id": "v3_scen", "expires_at": now + timedelta(days=1)}
        return None

    async def _get_user(uid):
        return {"user_id": uid, "email": "s@example.invalid", "tier": "free"} if uid == "v3_scen" else None

    async def _log_event(uid, name, props):
        logged.append((name, props))

    monkeypatch.setattr(server.repo, "get_session", _get_session)
    monkeypatch.setattr(server.repo, "get_user_by_id", _get_user)
    monkeypatch.setattr(server.repo, "SCENARIOS_SQL", True, raising=False)
    monkeypatch.setattr(server.repo, "get_scenario", AsyncMock(return_value=scenario), raising=False)
    monkeypatch.setattr(server.repo, "log_event", _log_event)
    monkeypatch.setattr(server, "all_words_cache", AsyncMock(return_value=[{"id": "w_put_off", "headword": "put off"}]))
    monkeypatch.setattr(server, "_reply_hits", {})

    client = TestClient(server.app)
    hdrs = {"Authorization": f"Bearer {tok}"}

    # 1. Valid paraphrase omitting exact target phrase reaches AI and is not flagged as an error.
    ai_mock = AsyncMock(return_value=SimpleNamespace(data={
        "meaning_fits": True,
        "grammar_ok": True,
        "did_well": "Clear and polite paraphrase.",
        "improvement": "",
        "natural_version": "Could we postpone the meeting until Friday?",
        "why": "",
    }))
    monkeypatch.setattr(gw_mod.gateway, "run_json", ai_mock)
    r1 = client.post("/api/scenarios/reschedule-chat/respond",
                     json={"task": 0, "text": "Could we postpone the meeting until Friday?"}, headers=hdrs)
    assert r1.status_code == 200
    d1 = r1.json()
    assert ai_mock.await_count == 1
    assert d1["verified"]["uses_target"] is False
    assert d1["ai"]["meaning_fits"] is True
    assert d1["feedback"]["improvement"] is None
    assert not any(ev == "sentence_written" for ev, _ in logged)

    # 2. Target phrase present but AI marks meaning_fits=False -> sentence_written must NOT be logged.
    logged.clear()
    ai_reject = AsyncMock(return_value=SimpleNamespace(data={
        "meaning_fits": False,
        "grammar_ok": True,
        "did_well": "You included the phrase.",
        "improvement": "Match the context of moving the meeting.",
        "natural_version": "Could we put off the meeting until Friday?",
        "why": "The reply talks about lunch instead.",
    }))
    monkeypatch.setattr(gw_mod.gateway, "run_json", ai_reject)
    r2 = client.post("/api/scenarios/reschedule-chat/respond",
                     json={"task": 0, "text": "I want to put off lunch today."}, headers=hdrs)
    assert r2.status_code == 200
    assert not any(ev == "sentence_written" for ev, _ in logged)

    # 3. AI unavailable -> honest ai=None and ai_unavailable_reason returned.
    monkeypatch.setattr(gw_mod.gateway, "run_json", AsyncMock(side_effect=RuntimeError("boom")))
    r3 = client.post("/api/scenarios/reschedule-chat/respond",
                     json={"task": 0, "text": "Could we postpone the meeting until Friday?"}, headers=hdrs)
    assert r3.status_code == 200
    d3 = r3.json()
    assert d3["ai"] is None
    assert d3.get("ai_unavailable_reason")
    assert d3["model_answer"] == scenario["response_tasks"][0]["model_answer"]
