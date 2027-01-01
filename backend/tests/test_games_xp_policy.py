"""Games XP policy (current, owner-approved): games award 0 XP and never change FSRS.

This is a guard, not a new policy. Every game endpoint is exercised for all nine games with the
repository's XP and progress writers replaced by tripwires, so any hidden XP or FSRS write fails
the test. Changing the policy needs a product-owner decision (docs/GAMES_XP_POLICY_DECISION.md).
"""
from __future__ import annotations

import os
import sys
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import games  # noqa: E402

TRIPWIRES = ("award_xp_idempotent", "increment_user_xp", "upsert_word_progress")


def _any_answer(game_id, payload, key, item_id):
    """A syntactically valid answer for the item (correctness does not matter here)."""
    if game_id in ("match_cards", "memory_cards"):
        return item_id
    meta = key["items"].get(item_id) or {}
    if "correct_index" in meta:
        return 0
    if "answer" in meta:
        return str(meta["answer"])
    if "headword" in meta:
        return str(meta["headword"])
    return 0


def _items(payload):
    for k in ("rounds", "questions", "treasures", "waves", "clues", "puzzles", "items", "words", "cards", "pairs"):
        v = payload.get(k)
        if isinstance(v, list) and v and isinstance(v[0], dict) and (v[0].get("item_id") or v[0].get("pair_id")):
            return [x.get("item_id") or x.get("pair_id") for x in v]
    return []


@pytest.fixture
def api(monkeypatch):
    import server
    import session_tokens

    now = datetime.now(timezone.utc)
    tok = "tok-games-xp-policy-0000000000000000000"
    sessions = {session_tokens.hash_token(tok): {"user_id": "u_xp", "expires_at": now + timedelta(days=1)}}
    users = {"u_xp": {"user_id": "u_xp", "email": "xp@example.invalid", "role": "user", "email_verified": True,
                      "tier": "free", "xp": 40}}
    calls = []

    def tripwire(name):
        async def _hit(*a, **k):
            calls.append(name)
            raise AssertionError(f"game endpoint called {name}")
        return _hit

    async def _log(uid, etype, payload):
        return None

    monkeypatch.setenv("GAMES_PERSISTENCE_BACKEND", "memory")
    server._games_repo_cache["instance"] = None
    monkeypatch.setattr(server.repo, "get_session", lambda h: AsyncMock(return_value=sessions.get(h))())
    monkeypatch.setattr(server.repo, "get_user_by_id", lambda uid: AsyncMock(return_value=users.get(uid))())
    monkeypatch.setattr(server.repo, "find_published_words", AsyncMock(return_value=[]))
    monkeypatch.setattr(server.repo, "get_all_progress", AsyncMock(return_value=[]))
    monkeypatch.setattr(server.repo, "log_event", _log)
    for name in TRIPWIRES:
        monkeypatch.setattr(server.repo, name, tripwire(name), raising=False)
    yield TestClient(server.app), {"Authorization": f"Bearer {tok}"}, calls, users, server
    server._games_repo_cache["instance"] = None


def test_all_nine_games_award_no_xp_and_leave_fsrs_alone(api):
    client, h, calls, users, server = api
    assert len(games.GAME_REGISTRY) == 9
    for game_id in games.GAME_REGISTRY:
        r = client.post("/api/games/sessions", headers=h, json={"game_id": game_id, "difficulty": "easy"})
        assert r.status_code == 200, (game_id, r.text)
        sess = r.json()
        sid = sess["id"]
        store = server._get_games_repo()._store
        key = store._answer_keys[sid]
        ids = _items(sess["payload"]) or list(key["items"])[:1]
        attempt = client.post(f"/api/games/sessions/{sid}/attempt", headers=h,
                              json={"item_id": ids[0], "answer": _any_answer(game_id, sess["payload"], key, ids[0]),
                                    "response_ms": 900})
        assert attempt.status_code == 200, (game_id, attempt.text)
        a = attempt.json()
        assert a.get("xp_awarded", 0) == 0 and a["fsrs_mastery_modified"] is False, (game_id, a)
        done = client.post(f"/api/games/sessions/{sid}/complete", headers=h, json={})
        assert done.status_code == 200, (game_id, done.text)
        d = done.json()
        assert d["xp_awarded"] == 0, (game_id, d)
        assert d["xp_status"] == "deferred_owner_rpc_pending"
        assert d["fsrs_mastery_modified"] is False
    stats = client.get("/api/games/stats", headers=h).json()
    assert stats["xp_status"] == "deferred_owner_rpc_pending" and stats["fsrs_mastery_modified"] is False
    assert calls == []                              # no XP RPC, no progress write
    assert users["u_xp"]["xp"] == 40                # balance untouched


def test_game_modules_contain_no_xp_or_progress_writer():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    for fn in ("games.py", "games_repo.py"):
        code = open(os.path.join(root, fn), encoding="utf-8").read()
        for name in TRIPWIRES:
            assert f".{name}(" not in code, (fn, name)
        for needle in ('rpc("increment_user_xp"', 'rpc("award_xp_idempotent"', 'table("word_progress")',
                       'table("users")', 'table("profiles")'):
            assert needle not in code, (fn, needle)
