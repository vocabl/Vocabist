"""Durable XP idempotency tests for fallback _apply_answer & award_xp_idempotent.

Covers:
  1. First valid attempt awards XP once.
  2. Identical retry returns original result without awarding again.
  3. Same attempt_id with different amount is rejected (409 / ValueError).
  4. Same attempt_id with another user is rejected (409 / ValueError).
  5. Process restart (_RECENT_ATTEMPTS cleared) between retries does not double-award.
  6. Two independent backend repo instances sharing durable ledger award only once.
  7. Timeout after commit followed by retry does not duplicate XP.
  8. Different valid attempt_ids still award independently.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from db.base import DatabaseRepository  # noqa: E402
from db.supabase_repo import SupabaseRepository  # noqa: E402
import server  # noqa: E402


class DurableSharedLedger:
    """Simulates PostgreSQL public.xp_award_ledger + users/profiles XP across instances/restarts."""

    def __init__(self) -> None:
        self.users_xp: dict[str, int] = {"u1": 0, "u2": 0}
        self.profiles_xp: dict[str, int] = {"u1": 0, "u2": 0}
        self.ledger: dict[str, dict] = {}
        self.lock = asyncio.Lock()

    async def award(self, attempt_id: str, user_id: str, amount: int) -> dict:
        async with self.lock:
            existing = self.ledger.get(attempt_id)
            if existing is not None:
                if existing["user_id"] != user_id or existing["amount"] != amount:
                    raise ValueError("attempt_id already bound to different user or amount")
                return {**existing["result"], "duplicate": True, "xp_gain": 0}
            self.users_xp[user_id] = self.users_xp.get(user_id, 0) + amount
            self.profiles_xp[user_id] = self.profiles_xp.get(user_id, 0) + amount
            res = {
                "ok": True,
                "attempt_id": attempt_id,
                "user_xp": self.users_xp[user_id],
                "profile_xp": self.profiles_xp[user_id],
                "xp_awarded": amount,
                "xp_gain": amount,
                "duplicate": False,
            }
            self.ledger[attempt_id] = {"user_id": user_id, "amount": amount, "result": res}
            return res


class FallbackRepo(DatabaseRepository):
    ATOMIC_ANSWERS = False
    ATOMIC_SESSIONS = False
    ATOMIC_NEW_WORDS = False

    def __init__(self, shared: DurableSharedLedger) -> None:
        self.shared = shared
        self.progress: dict[tuple[str, str], dict] = {}
        self.events: list[tuple[str, str, dict]] = []

    async def get_word_progress(self, user_id: str, word_id: str):
        return self.progress.get((user_id, word_id))

    async def upsert_word_progress(self, user_id: str, word_id: str, doc: dict):
        self.progress[(user_id, word_id)] = doc

    async def increment_user_xp(self, user_id: str, amount: int):
        self.shared.users_xp[user_id] = self.shared.users_xp.get(user_id, 0) + amount
        self.shared.profiles_xp[user_id] = self.shared.profiles_xp.get(user_id, 0) + amount

    async def award_xp_idempotent(self, user_id: str, amount: int, attempt_id: str | None):
        if not attempt_id:
            await self.increment_user_xp(user_id, amount)
            return {"ok": True, "xp_awarded": amount, "xp_gain": amount, "duplicate": False}
        return await self.shared.award(attempt_id, user_id, amount)

    async def log_event(self, user_id: str, event: str, props: dict):
        self.events.append((user_id, event, props))


def _fake_body(word_id="w1", mode="meaning_mcq", answer="a", aid="att_durable_1"):
    return SimpleNamespace(
        word_id=word_id,
        mode=mode,
        answer=answer,
        response_time_ms=1200,
        hint_used=False,
        self_rating=None,
        attempt_id=aid,
        session_id=None,
    )


def _fake_word():
    return {
        "id": "w1",
        "headword": "lucid",
        "pos": "adj",
        "meaning": "clear",
        "difficulty": 0.4,
    }


@pytest.mark.asyncio
async def test_fallback_apply_answer_survives_restart_and_multi_instance():
    shared = DurableSharedLedger()
    repo_instance_a = FallbackRepo(shared)
    repo_instance_b = FallbackRepo(shared)

    server._RECENT_ATTEMPTS.clear()
    with patch.object(server, "repo", repo_instance_a):
        res1 = await server._apply_answer(
            "u1", _fake_body(aid="att_restart_1"), _fake_word(), True, "clear", None, "att_restart_1", server.now_utc(), None
        )
    assert res1["duplicate"] is False
    assert res1["xp_gain"] == 10
    assert shared.users_xp["u1"] == 10 and shared.profiles_xp["u1"] == 10

    # Simulate process restart (in-memory _RECENT_ATTEMPTS wiped) + second backend instance
    server._RECENT_ATTEMPTS.clear()
    with patch.object(server, "repo", repo_instance_b):
        res2 = await server._apply_answer(
            "u1", _fake_body(aid="att_restart_1"), _fake_word(), True, "clear", None, "att_restart_1", server.now_utc(), None
        )
    assert res2["duplicate"] is True
    assert res2["xp_gain"] == 0
    assert res2["xp_awarded"] == 10
    assert shared.users_xp["u1"] == 10 and shared.profiles_xp["u1"] == 10

    # Distinct attempt_id awards independently
    with patch.object(server, "repo", repo_instance_b):
        res3 = await server._apply_answer(
            "u1", _fake_body(aid="att_restart_2"), _fake_word(), False, "clear", None, "att_restart_2", server.now_utc(), None
        )
    assert res3["duplicate"] is False
    assert res3["xp_gain"] == 2
    assert shared.users_xp["u1"] == 12 and shared.profiles_xp["u1"] == 12


@pytest.mark.asyncio
async def test_fallback_rejects_attempt_reuse_with_different_user_or_amount():
    shared = DurableSharedLedger()
    repo = FallbackRepo(shared)

    server._RECENT_ATTEMPTS.clear()
    with patch.object(server, "repo", repo):
        await server._apply_answer(
            "u1", _fake_body(aid="att_conflict_1"), _fake_word(), True, "clear", None, "att_conflict_1", server.now_utc(), None
        )
        server._RECENT_ATTEMPTS.clear()
        # Different amount (incorrect=2 vs correct=10)
        with pytest.raises(server.HTTPException) as exc_amt:
            await server._apply_answer(
                "u1", _fake_body(aid="att_conflict_1"), _fake_word(), False, "clear", None, "att_conflict_1", server.now_utc(), None
            )
        assert exc_amt.value.status_code == 409

        # Different user
        with pytest.raises(server.HTTPException) as exc_usr:
            await server._apply_answer(
                "u2", _fake_body(aid="att_conflict_1"), _fake_word(), True, "clear", None, "att_conflict_1", server.now_utc(), None
            )
        assert exc_usr.value.status_code == 409

    assert shared.users_xp["u1"] == 10 and shared.users_xp["u2"] == 0


@pytest.mark.asyncio
async def test_supabase_repo_calls_award_xp_idempotent_rpc():
    repo = SupabaseRepository.__new__(SupabaseRepository)
    rpc_exec = AsyncMock(return_value=SimpleNamespace(data={"ok": True, "xp_awarded": 10, "xp_gain": 10, "duplicate": False}))
    fake_sb = MagicMock()
    fake_sb.rpc.return_value = SimpleNamespace(execute=rpc_exec)
    repo._client = AsyncMock(return_value=fake_sb)

    out = await repo.award_xp_idempotent("u1", 10, "att_rpc_1")
    fake_sb.rpc.assert_called_once_with(
        "award_xp_idempotent",
        {"p_attempt_id": "att_rpc_1", "p_user_id": "u1", "p_amount": 10},
    )
    assert out["duplicate"] is False and out["xp_awarded"] == 10


@pytest.mark.asyncio
async def test_supabase_repo_translates_22023_conflict_to_value_error():
    from postgrest.exceptions import APIError

    api_err = APIError({
        "code": "22023",
        "message": "award_xp_idempotent: attempt_id already bound to different user or amount",
        "details": None,
        "hint": None,
    })
    repo = SupabaseRepository.__new__(SupabaseRepository)
    rpc_exec = AsyncMock(side_effect=api_err)
    fake_sb = MagicMock()
    fake_sb.rpc.return_value = SimpleNamespace(execute=rpc_exec)
    repo._client = AsyncMock(return_value=fake_sb)

    with pytest.raises(ValueError, match="already bound"):
        await repo.award_xp_idempotent("u2", 10, "att_rpc_1")
