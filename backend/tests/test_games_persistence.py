"""Persistence & multi-worker hardening tests for SupabaseGameRepository."""
from __future__ import annotations

import asyncio
import os
import sys
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

import games_repo as gr  # noqa: E402


class _FakeResponse:
    def __init__(self, data: Any):
        self.data = data


class _FakeQuery:
    def __init__(self, tables: Dict[str, List[Dict[str, Any]]], name: str):
        self._tables = tables
        self._name = name
        self._op = "select"
        self._payload: Any = None
        self._filters: List[tuple[str, Any]] = []
        self._order_col: Optional[str] = None
        self._order_desc = False
        self._range: Optional[tuple[int, int]] = None
        self._single = False

    def select(self, cols: str = "*"):
        self._op = "select"
        return self

    def insert(self, row: Dict[str, Any]):
        self._op = "insert"
        self._payload = deepcopy(row)
        return self

    def upsert(self, row: Dict[str, Any]):
        self._op = "upsert"
        self._payload = deepcopy(row)
        return self

    def update(self, updates: Dict[str, Any]):
        self._op = "update"
        self._payload = deepcopy(updates)
        return self

    def eq(self, col: str, val: Any):
        self._filters.append((col, val))
        return self

    def order(self, col: str, desc: bool = False):
        self._order_col = col
        self._order_desc = desc
        return self

    def range(self, start: int, end: int):
        self._range = (start, end)
        return self

    def maybe_single(self):
        self._single = True
        return self

    def _matches(self, row: Dict[str, Any]) -> bool:
        return all(row.get(c) == v for c, v in self._filters)

    async def execute(self):
        rows = self._tables.setdefault(self._name, [])
        if self._op == "insert":
            # Enforce idempotency unique index on game_attempts
            if self._name == "game_attempts" and self._payload.get("idempotency_key"):
                for existing in rows:
                    if (
                        existing.get("session_id") == self._payload.get("session_id")
                        and existing.get("idempotency_key") == self._payload.get("idempotency_key")
                    ):
                        raise RuntimeError("duplicate_idempotency_key")
            rows.append(self._payload)
            return _FakeResponse([deepcopy(self._payload)])

        if self._op == "upsert":
            key_cols = ("user_id", "challenge_date") if self._name == "game_daily_challenges" else ("id",)
            for i, r in enumerate(rows):
                if all(r.get(k) == self._payload.get(k) for k in key_cols):
                    rows[i] = self._payload
                    return _FakeResponse([deepcopy(self._payload)])
            rows.append(self._payload)
            return _FakeResponse([deepcopy(self._payload)])

        if self._op == "update":
            updated = []
            for r in rows:
                if self._matches(r):
                    r.update(self._payload)
                    updated.append(deepcopy(r))
            return _FakeResponse(updated)

        matched = [deepcopy(r) for r in rows if self._matches(r)]
        if self._order_col:
            matched.sort(key=lambda r: r.get(self._order_col) or "", reverse=self._order_desc)
        if self._range is not None:
            start, end = self._range
            matched = matched[start:end + 1]
        if self._single:
            return _FakeResponse(matched[0] if matched else None)
        return _FakeResponse(matched)


class _FakeSupabase:
    def __init__(self, tables: Dict[str, List[Dict[str, Any]]], *, fail: bool = False):
        self.tables = tables
        self.fail = fail

    def table(self, name: str):
        if self.fail:
            raise ConnectionError("simulated_supabase_outage")
        return _FakeQuery(self.tables, name)


def test_supabase_repo_restart_multiworker_idempotency_pagination_and_isolation():
    shared_db: Dict[str, List[Dict[str, Any]]] = {"game_sessions": [], "game_attempts": [], "game_daily_challenges": []}
    sb = _FakeSupabase(shared_db)

    async def _get_sb():
        return sb

    # Worker 1 creates session and records an attempt with idempotency_key
    worker1 = gr.SupabaseGameRepository(_get_sb)
    sess = asyncio.run(worker1.create_session("u_1", "speed_blitz", difficulty="easy"))
    assert "answer_key" not in sess
    assert sess["persistence_mode"] == "supabase"
    sid = sess["id"]
    item0 = sess["payload"]["questions"][0]["item_id"]
    correct_idx = shared_db["game_sessions"][0]["answer_key"]["items"][item0]["correct_index"]

    r1 = asyncio.run(worker1.submit_attempt("u_1", sid, item_id=item0, answer=correct_idx, response_ms=1000, idempotency_key="ik_1"))
    assert r1["correct"] is True
    assert r1["score"] > 0

    # Duplicate retry with same idempotency_key does NOT inflate score or add duplicate attempt
    r1_dup = asyncio.run(worker1.submit_attempt("u_1", sid, item_id=item0, answer=correct_idx, response_ms=1000, idempotency_key="ik_1"))
    assert r1_dup["idempotent_replay"] is True
    assert r1_dup["score"] == r1["score"]
    assert len(shared_db["game_attempts"]) == 1

    # Simulated backend restart -> brand-new Worker 2 reads & completes the same persisted session
    worker2 = gr.SupabaseGameRepository(_get_sb)
    loaded = asyncio.run(worker2.get_session("u_1", sid))
    assert loaded is not None and loaded["score"] == r1["score"] and "answer_key" not in loaded
    # Cross-user isolation on Worker 2
    assert asyncio.run(worker2.get_session("u_2", sid)) is None

    summary = asyncio.run(worker2.complete_session("u_1", sid, duration_ms=9000))
    assert summary["status"] == "completed"
    assert summary["persistence_mode"] == "supabase"
    assert summary["fsrs_mastery_modified"] is False
    assert summary["xp_status"] == "deferred_owner_rpc_pending"

    # Replay keeps lineage to original session
    replayed = asyncio.run(worker2.replay_session("u_1", sid))
    assert replayed["replayed_from_session_id"] == sid
    assert replayed["id"] != sid

    # Pagination
    p1 = asyncio.run(worker2.list_sessions("u_1", limit=1, offset=0))
    p2 = asyncio.run(worker2.list_sessions("u_1", limit=1, offset=1))
    assert len(p1) == 1 and len(p2) == 1 and p1[0]["id"] != p2[0]["id"]

    # Expired session rejects new attempts & resume
    shared_db["game_sessions"][1]["expires_at"] = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    with pytest.raises(ValueError, match="session_expired"):
        asyncio.run(worker2.submit_attempt("u_1", replayed["id"], item_id="x", answer=0))

    # Incomplete replayed session is NOT counted as completed
    stats = asyncio.run(worker2.get_stats("u_1"))
    assert stats["total_sessions"] == 2
    assert stats["completed_sessions"] == 1
    assert asyncio.run(worker2.get_stats("u_2"))["total_sessions"] == 0


def test_db_outage_returns_503_and_never_falls_back_to_memory(monkeypatch):
    import server
    import session_tokens

    now = datetime.now(timezone.utc)
    tok = "tok-games-outage-000000000000000000000"
    sessions = {session_tokens.hash_token(tok): {"user_id": "u_out", "expires_at": now + timedelta(days=1)}}
    users = {"u_out": {"user_id": "u_out", "email": "out@example.invalid", "role": "user", "email_verified": True, "tier": "free"}}

    failing_sb = _FakeSupabase({}, fail=True)

    async def _fail_client():
        return failing_sb

    monkeypatch.delenv("GAMES_PERSISTENCE_BACKEND", raising=False)
    monkeypatch.setattr(server.repo, "get_session", lambda h: AsyncMock(return_value=sessions.get(h))())
    monkeypatch.setattr(server.repo, "get_user_by_id", lambda uid: AsyncMock(return_value=users.get(uid))())
    monkeypatch.setattr(server.repo, "get_all_progress", AsyncMock(return_value=[]))
    monkeypatch.setattr(server, "all_words_cache", AsyncMock(return_value=[]))
    monkeypatch.setattr(server.repo, "_client", _fail_client)
    server._games_repo_cache["instance"] = None

    client = TestClient(server.app)
    r = client.get("/api/games/hub", headers={"Authorization": f"Bearer {tok}"})
    assert r.status_code == 503
    r2 = client.post("/api/games/sessions", headers={"Authorization": f"Bearer {tok}"}, json={"game_id": "match_cards"})
    assert r2.status_code == 503


def test_resolve_game_repository_refuses_missing_client_without_explicit_memory(monkeypatch):
    monkeypatch.delenv("GAMES_PERSISTENCE_BACKEND", raising=False)
    with pytest.raises(gr.GamePersistenceError):
        gr.resolve_game_repository(object())
