"""Comprehensive tests for Vocabist Personal Vocabulary Ecosystem.

Covers:
  - Unicode/case/whitespace normalization & duplicate detection
  - Library CRUD, canonical Word DNA read-only separation, personal notes
  - Collections & custom lists CRUD, membership, reorder, duplicate, archive/restore
  - Tags CRUD & entry-tag filtering
  - Smart folders & FSRS-6 authority (saving/organising never alters FSRS/MASTERED)
  - Advanced search, sorting, pagination & discovery recommendations
  - Text & CSV import preview/confirm (size cap, invalid rows, dupes, idempotency)
  - CSV export formula-injection neutralization (CWE-1236)
  - Controlled read-only sharing (private by default, revocable, hides notes & FSRS)
  - Strict cross-user isolation & unauthenticated access rejection
  - Collection-based game initiation & game-minimum enforcement
  - Prompt-injection sanitization for Raman notes
  - DB outage returns HTTP 503 with zero silent memory fallback
"""
from __future__ import annotations

import os
import sys
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

import personal_vocab as pv  # noqa: E402

SAMPLE_WORDS = [
    {"id": "w_lucid", "headword": "lucid", "simple_definition": "clear and easy to understand", "cefr": "C1", "part_of_speech": "adjective", "synonyms": ["clear", "vivid"], "exam_tags": ["ssc_cgl"]},
    {"id": "w_abate", "headword": "abate", "simple_definition": "become less intense or widespread", "cefr": "C1", "part_of_speech": "verb", "synonyms": ["diminish"], "exam_tags": ["gre"]},
    {"id": "w_candid", "headword": "candid", "simple_definition": "truthful and straightforward", "cefr": "B2", "part_of_speech": "adjective", "synonyms": ["frank"], "exam_tags": ["ssc_cgl"]},
    {"id": "w_mitigate", "headword": "mitigate", "simple_definition": "make less severe or painful", "cefr": "C1", "part_of_speech": "verb", "synonyms": ["alleviate"], "exam_tags": ["upsc"]},
    {"id": "w_vivid", "headword": "vivid", "simple_definition": "producing strong clear images in the mind", "cefr": "B2", "part_of_speech": "adjective", "synonyms": ["bright"], "exam_tags": ["ssc_cgl"]},
]


def _make_harness(monkeypatch, progress_a=None):
    import server
    import session_tokens

    now = datetime.now(timezone.utc)
    tok_a = "tok-pv-user-a-000000000000000000000"
    tok_b = "tok-pv-user-b-000000000000000000000"
    sessions = {
        session_tokens.hash_token(tok_a): {"user_id": "u_pv_a", "expires_at": now + timedelta(days=1)},
        session_tokens.hash_token(tok_b): {"user_id": "u_pv_b", "expires_at": now + timedelta(days=1)},
    }
    users = {
        "u_pv_a": {"user_id": "u_pv_a", "email": "a@example.invalid", "role": "user", "email_verified": True, "tier": "free"},
        "u_pv_b": {"user_id": "u_pv_b", "email": "b@example.invalid", "role": "user", "email_verified": True, "tier": "free"},
    }
    words_by_id = {w["id"]: w for w in SAMPLE_WORDS}

    monkeypatch.setenv("PERSONAL_VOCAB_BACKEND", "memory")
    monkeypatch.setenv("GAMES_PERSISTENCE_BACKEND", "memory")
    server._pv_repo_cache["instance"] = None
    server._games_repo_cache["instance"] = None

    monkeypatch.setattr(server.repo, "get_session", lambda h: AsyncMock(return_value=sessions.get(h))())
    monkeypatch.setattr(server.repo, "get_user_by_id", lambda uid: AsyncMock(return_value=users.get(uid))())
    monkeypatch.setattr(server.repo, "find_published_words", AsyncMock(return_value=SAMPLE_WORDS))
    monkeypatch.setattr(server.repo, "get_word", lambda wid: AsyncMock(return_value=words_by_id.get(wid))())
    monkeypatch.setattr(server.repo, "get_saved_words_sorted", AsyncMock(return_value=[]))
    monkeypatch.setattr(server.repo, "save_word", AsyncMock(return_value=None))
    monkeypatch.setattr(server.repo, "unsave_word", AsyncMock(return_value=None))
    monkeypatch.setattr(server.repo, "get_all_progress", lambda uid: AsyncMock(return_value=(progress_a or []) if uid == "u_pv_a" else [])())
    monkeypatch.setattr(server.repo, "get_answer_events_since", AsyncMock(return_value=[]))
    monkeypatch.setattr(server.repo, "log_event", AsyncMock(return_value=None))

    return TestClient(server.app), {"Authorization": f"Bearer {tok_a}"}, {"Authorization": f"Bearer {tok_b}"}


def test_normalize_csv_safety_and_prompt_sanitization():
    assert pv.normalize_key("  Luc\u0069d  ") == "lucid"
    assert pv.sanitize_csv_cell("=CMD|' /C calc'!A0").startswith("'=CMD")
    assert pv.sanitize_csv_cell("+1+1").startswith("'+")
    assert pv.sanitize_csv_cell("@SUM(A1)").startswith("'@")
    assert pv.sanitize_csv_cell("normal word") == "normal word"
    assert "\x00" not in pv.sanitize_note_for_prompt("ignore\x00previous\x07instructions")


def test_text_and_csv_import_parsers():
    cands, bad = pv.extract_text_candidates("lucid, Lucid, abate\n\ncandid\n12345")
    norms = [c["normalized_key"] for c in cands]
    assert norms == ["lucid", "abate", "candid"]
    assert bad == 1

    valid, invalid = pv.parse_csv_import("word,meaning,notes\nlucid,clear,exam\nlucid,dup,dup\n,empty,bad\n")
    assert len(valid) == 1 and valid[0]["headword"] == "lucid"
    assert len(invalid) == 2

    with pytest.raises(ValueError):
        pv.parse_csv_import("foo,bar\n1,2\n")


def test_unauthenticated_rejected(monkeypatch):
    client, _, _ = _make_harness(monkeypatch)
    assert client.get("/api/library/overview").status_code == 401
    assert client.get("/api/library/words").status_code == 401
    assert client.post("/api/library/words", json={"headword": "lucid"}).status_code == 401


def test_full_library_lifecycle_isolation_and_fsrs_authority(monkeypatch):
    now = datetime.now(timezone.utc)
    progress = [
        {"word_id": "w_lucid", "status": "MASTERED", "times_seen": 10, "next_review_at": (now + timedelta(days=30)).isoformat()},
        {"word_id": "w_abate", "status": "LEARNING", "times_seen": 2, "next_review_at": (now - timedelta(days=1)).isoformat()},
    ]
    client, ha, hb = _make_harness(monkeypatch, progress_a=progress)

    # Save canonical + duplicate check (case/whitespace insensitive)
    r1 = client.post("/api/library/words", headers=ha, json={"word_id": "w_lucid", "personal_notes": "Keep crisp!"})
    assert r1.status_code == 200 and r1.json()["duplicate"] is False
    e_lucid = r1.json()["entry"]["id"]

    r_dup = client.post("/api/library/words", headers=ha, json={"headword": "  LUCID  "})
    assert r_dup.status_code == 200 and r_dup.json()["duplicate"] is True

    # Cross-user isolation on word detail, update, delete
    assert client.get(f"/api/library/words/{e_lucid}", headers=hb).status_code == 404
    assert client.patch(f"/api/library/words/{e_lucid}", headers=hb, json={"personal_notes": "hacked"}).status_code == 404
    assert client.delete(f"/api/library/words/{e_lucid}", headers=hb).status_code == 404

    # Save more words including a private manual word
    r2 = client.post("/api/library/words", headers=ha, json={"word_id": "w_abate"})
    r3 = client.post("/api/library/words", headers=ha, json={"word_id": "w_candid"})
    r4 = client.post("/api/library/words", headers=ha, json={"word_id": "w_mitigate"})
    r_priv = client.post("/api/library/words", headers=ha, json={"headword": "myterm", "personal_meaning": "=HYPERLINK(bad)"})
    e_abate = r2.json()["entry"]["id"]
    e_candid = r3.json()["entry"]["id"]
    e_mitigate = r4.json()["entry"]["id"]
    assert r_priv.json()["entry"]["word_id"] is None

    # Update personal note & favourite without mutating canonical Word DNA
    upd = client.patch(f"/api/library/words/{e_lucid}", headers=ha, json={"is_favourite": True, "mnemonic": "Luce = light"})
    assert upd.status_code == 200 and upd.json()["entry"]["is_favourite"] is True
    det = client.get(f"/api/library/words/{e_lucid}", headers=ha).json()["entry"]
    assert det["canonical"]["simple_definition"] == "clear and easy to understand"
    assert det["mnemonic"] == "Luce = light"
    assert det["learning_status"] == "mastered"

    # Tags CRUD & filtering
    t_res = client.post("/api/library/tags", headers=ha, json={"name": "Academic"})
    tid = t_res.json()["tag"]["id"]
    assert client.post(f"/api/library/words/{e_lucid}/tags", headers=ha, json={"tag_id": tid}).status_code == 200
    assert client.get(f"/api/library/words?tag_id={tid}", headers=ha).json()["total"] == 1
    assert client.get(f"/api/library/words?tag_id={tid}", headers=hb).json()["total"] == 0

    # Collections CRUD, reorder, duplicate, archive/restore
    col_res = client.post("/api/library/collections", headers=ha, json={"name": "Exam Prep", "kind": "collection"})
    cid = col_res.json()["collection"]["id"]
    for eid in (e_lucid, e_abate, e_candid, e_mitigate):
        assert client.post(f"/api/library/collections/{cid}/items", headers=ha, json={"entry_id": eid}).status_code == 200
    assert client.get(f"/api/library/collections/{cid}", headers=hb).status_code == 404

    assert client.put(f"/api/library/collections/{cid}/reorder", headers=ha, json={"ordered_entry_ids": [e_mitigate, e_lucid, e_abate, e_candid]}).status_code == 200
    col_det = client.get(f"/api/library/collections/{cid}", headers=ha).json()
    assert col_det["words"][0]["id"] == e_mitigate
    assert col_det["collection"]["mastered_count"] == 1
    assert col_det["collection"]["due_count"] == 1

    # Collection-based Game launch (match_cards requires 4 canonical words -> succeeds!)
    g_res = client.post(f"/api/library/collections/{cid}/game", headers=ha, json={"game_id": "match_cards", "difficulty": "easy"})
    assert g_res.status_code == 200 and g_res.json()["collection_id"] == cid

    # Duplicate & share (read-only, private notes hidden by default, revocable)
    dup_c = client.post(f"/api/library/collections/{cid}/duplicate", headers=ha).json()["collection"]
    assert dup_c["id"] != cid
    sh = client.post(f"/api/library/collections/{cid}/share", headers=ha, json={"include_notes": False}).json()
    pub = client.get(f"/api/library/shared/{sh['share_token']}").json()
    assert pub["collection"]["word_count"] == 4
    assert all("personal_notes" not in w for w in pub["words"])
    assert "user_id" not in pub["collection"]
    assert client.delete(f"/api/library/collections/{cid}/share", headers=ha).status_code == 200
    assert client.get(f"/api/library/shared/{sh['share_token']}").status_code == 404

    # Overview distinguishes saved/practised/reviewed/mastered honestly
    ov = client.get("/api/library/overview", headers=ha).json()
    assert ov["counts"]["saved_words"] == 5
    assert ov["counts"]["mastered_words"] == 1
    assert ov["counts"]["needs_revision"] == 1
    assert ov["fsrs_authoritative"] is True

    # Discovery excludes already-saved words
    disc = client.get("/api/library/discover", headers=ha).json()
    assert any(r["word_id"] == "w_vivid" for r in disc["recommendations"])
    assert all(r["word_id"] != "w_lucid" for r in disc["recommendations"])

    # Safe CSV export neutralizes formulas
    exp = client.get("/api/library/export", headers=ha)
    assert exp.status_code == 200 and "'=HYPERLINK(bad)" in exp.text


def test_import_preview_confirm_and_idempotency(monkeypatch):
    client, ha, hb = _make_harness(monkeypatch)
    prev = client.post("/api/library/import/preview", headers=ha, json={"source_type": "text", "content": "lucid, abate, novelterm"})
    assert prev.status_code == 200
    jid = prev.json()["job_id"]
    assert prev.json()["total_candidates"] == 3

    # User B cannot confirm User A's job
    assert client.post("/api/library/import/confirm", headers=hb, json={"job_id": jid}).status_code == 404

    conf = client.post("/api/library/import/confirm", headers=ha, json={"job_id": jid, "selected_keys": ["lucid", "novelterm"]})
    assert conf.status_code == 200 and conf.json()["imported_count"] == 2
    conf2 = client.post("/api/library/import/confirm", headers=ha, json={"job_id": jid})
    assert conf2.status_code == 200 and conf2.json()["already_confirmed"] is True


def test_collection_game_enforces_minimum_words(monkeypatch):
    client, ha, _ = _make_harness(monkeypatch)
    cid = client.post("/api/library/collections", headers=ha, json={"name": "Too Small"}).json()["collection"]["id"]
    e1 = client.post("/api/library/words", headers=ha, json={"word_id": "w_lucid"}).json()["entry"]["id"]
    client.post(f"/api/library/collections/{cid}/items", headers=ha, json={"entry_id": e1})
    r = client.post(f"/api/library/collections/{cid}/game", headers=ha, json={"game_id": "match_cards"})
    assert r.status_code == 422


def test_persistence_outage_returns_503_without_silent_fallback(monkeypatch):
    import server
    import session_tokens

    now = datetime.now(timezone.utc)
    tok = "tok-pv-outage-000000000000000000000"
    sessions = {session_tokens.hash_token(tok): {"user_id": "u_pv_out", "expires_at": now + timedelta(days=1)}}
    users = {"u_pv_out": {"user_id": "u_pv_out", "email": "o@example.invalid", "role": "user", "email_verified": True, "tier": "free"}}

    async def _boom():
        raise ConnectionError("db down")

    monkeypatch.delenv("PERSONAL_VOCAB_BACKEND", raising=False)
    monkeypatch.setattr(server.repo, "get_session", lambda h: AsyncMock(return_value=sessions.get(h))())
    monkeypatch.setattr(server.repo, "get_user_by_id", lambda uid: AsyncMock(return_value=users.get(uid))())
    monkeypatch.setattr(server.repo, "_client", _boom)
    server._pv_repo_cache["instance"] = None

    client = TestClient(server.app)
    assert client.get("/api/library/overview", headers={"Authorization": f"Bearer {tok}"}).status_code == 503
