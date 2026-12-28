"""Tests for Vocabist Games & Interactive Learning Ecosystem."""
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

import games  # noqa: E402


def test_registry_and_future_backlog():
    expected = {
        "match_cards", "memory_cards", "speed_blitz", "word_builder",
        "crossword", "gravity_challenge", "rapid_fire", "guess_the_image", "daily_treasure_hunt",
    }
    assert set(games.GAME_REGISTRY.keys()) == expected
    backlog_ids = {b["id"] for b in games.FUTURE_GAME_BACKLOG}
    for future_id in ("ai_escape_room", "diagram_labeling", "timeline_builder", "map_challenge", "sudoku_logic", "raman_quest"):
        assert future_id in backlog_ids
    rq = next(b for b in games.FUTURE_GAME_BACKLOG if b["id"] == "raman_quest")
    assert rq["status"] == "proposed_requires_product_confirmation"


@pytest.mark.parametrize("game_id", list(games.GAME_REGISTRY.keys()))
@pytest.mark.parametrize("difficulty", list(games.DIFFICULTIES))
def test_all_six_generators_produce_valid_answer_free_payloads(game_id, difficulty):
    payload, key = games.generate_game_payload(game_id, difficulty=difficulty, seed=42)
    assert payload["total_items"] >= 2
    assert len(key["items"]) == payload["total_items"]
    # Ensure no answer keys leak into client payload
    if game_id in ("speed_blitz", "gravity_challenge"):
        container = payload["questions"] if game_id == "speed_blitz" else payload["waves"]
        for item in container:
            assert "correct_index" not in item
            assert "correct_text" not in item
            assert len(item["options"]) >= 2
    if game_id == "crossword":
        assert payload["grid_valid"] is True
        for e in payload["entries"]:
            assert "answer" not in e
            assert e["direction"] in ("across", "down")


def test_crossword_validator_catches_collisions_and_duplicates():
    bad = {
        "rows": 5,
        "cols": 5,
        "entries": [
            {"answer": "CAT", "row": 0, "col": 0, "direction": "across"},
            {"answer": "DOG", "row": 0, "col": 0, "direction": "down"},
            {"answer": "CAT", "row": 2, "col": 0, "direction": "across"},
        ],
    }
    res = games.validate_crossword_puzzle(bad)
    assert res["ok"] is False
    assert any(i.startswith("collision:") for i in res["issues"])
    assert any(i.startswith("duplicate_word:") for i in res["issues"])


def test_adaptive_difficulty_never_jumps_from_single_error():
    assert games.recommend_difficulty([{"status": "completed", "accuracy": 0.0, "hints_used": 5}], fallback="medium") == "medium"
    strong = [{"status": "completed", "accuracy": 92.0, "hints_used": 0}] * 3
    assert games.recommend_difficulty(strong) == "hard"
    weak = [{"status": "completed", "accuracy": 40.0, "hints_used": 4}] * 3
    assert games.recommend_difficulty(weak) == "easy"


def test_http_games_lifecycle_anti_cheat_isolation_and_adaptive_events(monkeypatch):
    import server
    import session_tokens

    now = datetime.now(timezone.utc)
    tok_a = "tok-games-user-a-000000000000000000000"
    tok_b = "tok-games-user-b-000000000000000000000"
    sessions = {
        session_tokens.hash_token(tok_a): {"user_id": "u_ga", "expires_at": now + timedelta(days=1)},
        session_tokens.hash_token(tok_b): {"user_id": "u_gb", "expires_at": now + timedelta(days=1)},
    }
    users = {
        "u_ga": {"user_id": "u_ga", "email": "ga@example.invalid", "role": "user", "email_verified": True, "tier": "free"},
        "u_gb": {"user_id": "u_gb", "email": "gb@example.invalid", "role": "user", "email_verified": True, "tier": "free"},
    }
    events = []

    async def _log(uid, etype, payload):
        events.append((uid, etype, payload))

    monkeypatch.setenv("GAMES_PERSISTENCE_BACKEND", "memory")
    server._games_repo_cache["instance"] = None
    monkeypatch.setattr(server.repo, "get_session", lambda h: AsyncMock(return_value=sessions.get(h))())
    monkeypatch.setattr(server.repo, "get_user_by_id", lambda uid: AsyncMock(return_value=users.get(uid))())
    monkeypatch.setattr(server.repo, "find_published_words", AsyncMock(return_value=[]))
    monkeypatch.setattr(server.repo, "get_all_progress", AsyncMock(return_value=[]))
    monkeypatch.setattr(server.repo, "log_event", _log)

    client = TestClient(server.app)
    h_a = {"Authorization": f"Bearer {tok_a}"}
    h_b = {"Authorization": f"Bearer {tok_b}"}

    # Unauthenticated blocked
    assert client.get("/api/games/hub").status_code == 401
    assert client.get("/api/games/registry").status_code == 401
    assert client.post("/api/games/sessions", json={"game_id": "match_cards"}).status_code == 401

    # Invalid game id rejected
    assert client.post("/api/games/sessions", headers=h_a, json={"game_id": "nonexistent"}).status_code == 422

    # Hub returns 9 games + featured + daily challenge + backlog
    hub = client.get("/api/games/hub", headers=h_a)
    assert hub.status_code == 200
    assert len(hub.json()["games"]) == 9
    assert hub.json()["daily_challenge"]["game_id"] in games.GAME_REGISTRY

    # Create Match Cards session for User A
    r_s = client.post("/api/games/sessions", headers=h_a, json={"game_id": "match_cards", "difficulty": "easy"})
    assert r_s.status_code == 200
    sess = r_s.json()
    sid = sess["id"]
    first_pair_id = sess["payload"]["words"][0]["pair_id"]
    wrong_pair_id = sess["payload"]["words"][1]["pair_id"]

    # Cross-user isolation: User B blocked on read, attempt, hint, state, complete, replay
    assert client.get(f"/api/games/sessions/{sid}", headers=h_b).status_code == 404
    assert client.post(f"/api/games/sessions/{sid}/attempt", headers=h_b, json={"item_id": first_pair_id, "answer": first_pair_id}).status_code == 404
    assert client.post(f"/api/games/sessions/{sid}/hint", headers=h_b, json={"item_id": first_pair_id}).status_code == 404
    assert client.post(f"/api/games/sessions/{sid}/state", headers=h_b, json={"action": "pause"}).status_code == 404
    assert client.post(f"/api/games/sessions/{sid}/complete", headers=h_b, json={}).status_code == 404
    assert client.post(f"/api/games/sessions/{sid}/replay", headers=h_b).status_code == 404

    # Wrong match then correct match, hint tracked, duplicate rejected
    r_w = client.post(f"/api/games/sessions/{sid}/attempt", headers=h_a, json={"item_id": first_pair_id, "answer": wrong_pair_id, "response_ms": 1500})
    assert r_w.status_code == 200 and r_w.json()["correct"] is False
    r_h = client.post(f"/api/games/sessions/{sid}/hint", headers=h_a, json={"item_id": first_pair_id})
    assert r_h.status_code == 200 and r_h.json()["hints_used"] == 1
    r_ok = client.post(f"/api/games/sessions/{sid}/attempt", headers=h_a, json={"item_id": first_pair_id, "answer": first_pair_id, "response_ms": 1200})
    assert r_ok.status_code == 200 and r_ok.json()["correct"] is True
    assert r_ok.json()["fsrs_mastery_modified"] is False
    # Duplicate submission rejected
    assert client.post(f"/api/games/sessions/{sid}/attempt", headers=h_a, json={"item_id": first_pair_id, "answer": first_pair_id}).status_code == 400

    # Pause & resume
    assert client.post(f"/api/games/sessions/{sid}/state", headers=h_a, json={"action": "pause"}).json()["status"] == "paused"
    assert client.post(f"/api/games/sessions/{sid}/state", headers=h_a, json={"action": "resume"}).json()["status"] == "active"

    # Anti-cheat: client-supplied fake score is IGNORED on completion
    r_done = client.post(f"/api/games/sessions/{sid}/complete", headers=h_a, json={"score": 999999, "duration_ms": 10000})
    assert r_done.status_code == 200
    summary = r_done.json()
    assert summary["score"] < 999999
    assert summary["xp_status"] == "deferred_owner_rpc_pending"
    assert summary["fsrs_mastery_modified"] is False
    assert any(e[1] == "game_attempt_answered" for e in events)
    assert any(e[1] == "game_session_completed" for e in events)

    # Replay creates a fresh session for same game & difficulty
    r_rep = client.post(f"/api/games/sessions/{sid}/replay", headers=h_a)
    assert r_rep.status_code == 200 and r_rep.json()["id"] != sid and r_rep.json()["game_id"] == "match_cards"

    # Stats reflect completed session for User A only (not User B)
    assert client.get("/api/games/stats", headers=h_a).json()["completed_sessions"] >= 1
    assert client.get("/api/games/stats", headers=h_b).json()["completed_sessions"] == 0


def test_games_rate_limit():
    store = games.GameStore()
    for _ in range(games.MAX_SESSIONS_PER_MINUTE):
        store.create_session("u_rate", "match_cards", difficulty="easy")
    with pytest.raises(RuntimeError):
        store.create_session("u_rate", "match_cards", difficulty="easy")
