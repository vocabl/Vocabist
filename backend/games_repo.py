"""Persistent GameRepository abstraction for Vocabist Games.

Provides:
  - `SupabaseGameRepository`: real multi-worker, restart-safe persistence backed
    by Supabase/PostgreSQL (proposed Migrations 037 + 038).
  - `InMemoryGameRepository`: explicit test/dev adapter ONLY — never used as a
    silent production fallback when Supabase fails.
  - `GamePersistenceError`: raised on DB outages/failures so APIs return 503
    instead of falsely reporting durable persistence.

Security & Integrity:
  - Strict owner isolation (`user_id` filter on every read/write).
  - `answer_key` is NEVER returned in public session responses.
  - Optimistic concurrency control via `version` prevents multi-worker score races.
  - Attempt `idempotency_key` prevents duplicate retries from inflating scores.
  - FSRS-6 remains sole authority for scheduling/MASTERED; `increment_user_xp`
    is NEVER called or bypassed.
"""
from __future__ import annotations

import logging
import os
import re
import time
import uuid
from collections import Counter, defaultdict, deque
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Deque, Dict, List, Optional, Sequence

import games as _g

log = logging.getLogger("vocabist.games.repo")

SESSION_TTL_HOURS = 24
STATS_WINDOW_LIMIT = 200
PUBLIC_SESSION_COLS = (
    "id,user_id,game_id,difficulty,relaxed,status,total_items,attempted_count,"
    "correct_count,incorrect_count,hints_used,best_streak,current_streak,score,"
    "accuracy,avg_response_ms,duration_ms,completed_item_ids,payload,version,"
    "replayed_from_session_id,started_at,updated_at,completed_at,expires_at"
)
HISTORY_SESSION_COLS = (
    "id,user_id,game_id,difficulty,relaxed,status,total_items,attempted_count,"
    "correct_count,incorrect_count,hints_used,best_streak,score,accuracy,"
    "avg_response_ms,duration_ms,replayed_from_session_id,started_at,updated_at,"
    "completed_at,expires_at"
)


class GamePersistenceError(RuntimeError):
    """Raised when the configured durable game store fails or is unavailable."""


class GameConflictError(ValueError):
    """Raised on concurrent session version conflicts."""


def _now_dt() -> datetime:
    return datetime.now(timezone.utc)


def _now_iso() -> str:
    return _now_dt().isoformat()


def _parse_iso(value: Any) -> Optional[datetime]:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        dt = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _is_expired(session_row: Dict[str, Any]) -> bool:
    if session_row.get("status") in ("completed", "abandoned"):
        return False
    exp = _parse_iso(session_row.get("expires_at"))
    return exp is not None and exp < _now_dt()


def _score_attempt(
    game_id: str,
    difficulty: str,
    relaxed: bool,
    current_streak: int,
    correct: bool,
    response_ms: int,
) -> tuple[int, int]:
    """Return `(score_delta, new_streak)` using authoritative registry rules."""
    spec = _g.GAME_REGISTRY[game_id]["scoring"]
    mult = float(spec["difficulty_multiplier"][difficulty])
    if correct:
        new_streak = current_streak + 1
        streak_b = int(spec.get("streak_bonus", 0)) * max(0, new_streak - 1)
        time_b = 0
        if not relaxed and response_ms > 0:
            time_b = max(0, int(spec.get("time_bonus_max", 0) * max(0.0, 1.0 - response_ms / 15000.0)))
        delta = int(round((spec["correct_base"] + streak_b + time_b) * mult))
        return (delta, new_streak)
    return (-int(spec.get("wrong_penalty", 0)), 0)


def _check_answer(game_id: str, item_id: str, meta: Dict[str, Any], answer: Any) -> tuple[bool, Any]:
    if game_id in ("match_cards", "memory_cards"):
        expected_id = str(meta["match_pair_id"] if game_id == "match_cards" else item_id)
        return (str(answer or "").strip() == expected_id, meta["headword"])
    if game_id in ("speed_blitz", "gravity_challenge", "rapid_fire", "guess_the_image"):
        ok = isinstance(answer, int) and not isinstance(answer, bool) and answer == int(meta["correct_index"])
        return (ok, meta["correct_text"])
    cleaned = re.sub(r"[^A-Za-z]", "", str(answer or "")).upper()
    return (cleaned == str(meta["answer"]).upper(), meta["answer"])


def _compute_stats_from_sessions(all_s: List[Dict[str, Any]], persistence_mode: str) -> Dict[str, Any]:
    completed = [s for s in all_s if s.get("status") == "completed"]
    by_game: Dict[str, Dict[str, Any]] = {}
    game_counts: Counter[str] = Counter()
    for s in all_s:
        gid = s["game_id"]
        if gid not in _g.GAME_REGISTRY:
            continue
        game_counts[gid] += 1
        entry = by_game.setdefault(gid, {
            "game_id": gid,
            "name": _g.GAME_REGISTRY[gid]["name"],
            "played": 0,
            "completed": 0,
            "best_score": 0,
            "avg_accuracy": 0.0,
            "_accs": [],
        })
        entry["played"] += 1
        if s.get("status") == "completed":
            entry["completed"] += 1
            entry["best_score"] = max(entry["best_score"], int(s.get("score") or 0))
            entry["_accs"].append(float(s.get("accuracy") or 0.0))
    for entry in by_game.values():
        accs = entry.pop("_accs")
        entry["avg_accuracy"] = round(sum(accs) / len(accs), 1) if accs else 0.0

    recent_accs = [
        {
            "session_id": s.get("id"),
            "game_id": s["game_id"],
            "accuracy": float(s.get("accuracy") or 0.0),
            "score": int(s.get("score") or 0),
            "completed_at": s.get("completed_at"),
        }
        for s in completed[:10]
    ]
    favourite = game_counts.most_common(1)[0][0] if game_counts else None
    weak_areas = [
        {"game_id": gid, "name": e["name"], "avg_accuracy": e["avg_accuracy"]}
        for gid, e in by_game.items()
        if e["completed"] > 0 and e["avg_accuracy"] < 70.0
    ]
    avg_acc_overall = (
        round(sum(float(s.get("accuracy") or 0.0) for s in completed) / len(completed), 1)
        if completed else 0.0
    )
    active = [s for s in all_s if s.get("status") in ("active", "paused") and not _is_expired(s)]
    abandoned = [s for s in all_s if s.get("status") == "abandoned"]
    total_attempts = sum(int(s.get("attempted_count") or 0) for s in completed)
    streak_days = 0
    done_days = {_parse_iso(s.get("completed_at")).date() for s in completed if _parse_iso(s.get("completed_at"))}
    today_d = _now_dt().date()
    cursor = today_d if today_d in done_days else (today_d - timedelta(days=1))
    while cursor in done_days:
        streak_days += 1
        cursor = cursor - timedelta(days=1)
    return {
        "total_sessions": len(all_s),
        "completed_sessions": len(completed),
        # "Completed" counts genuinely finished sessions only; active/paused and abandoned are separate.
        "active_sessions": len(active),
        "abandoned_sessions": len(abandoned),
        "total_correct": sum(int(s.get("correct_count") or 0) for s in completed),
        # Accuracy = mean of per-session accuracies (completed sessions) and question-weighted rate.
        "avg_accuracy": avg_acc_overall,
        "question_accuracy": round(100.0 * sum(int(s.get("correct_count") or 0) for s in completed) / max(1, total_attempts), 1) if completed else 0.0,
        "answered_questions": total_attempts,
        "current_streak_days": streak_days,
        "best_score": max((int(s.get("score") or 0) for s in completed), default=0),
        "favourite_game_id": favourite,
        "per_game": list(by_game.values()),
        "accuracy_trend": recent_accs,
        "areas_needing_improvement": weak_areas,
        "recommended_difficulty": _g.recommend_difficulty(completed),
        "persistence_mode": persistence_mode,
        "xp_status": "deferred_owner_rpc_pending",
        "fsrs_mastery_modified": False,
    }


def _build_hub(
    stats: Dict[str, Any],
    recent: List[Dict[str, Any]],
    persistence_mode: str,
    *,
    all_sessions: Optional[Sequence[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    today = _now_dt().date()
    keys = list(_g.GAME_REGISTRY.keys())
    featured_id = keys[today.toordinal() % len(keys)]
    challenge_id = keys[(today.toordinal() + 2) % len(keys)]
    today_str = today.isoformat()
    pool = all_sessions if all_sessions is not None else recent
    challenge_done = any(
        s.get("game_id") == challenge_id
        and s.get("status") == "completed"
        and float(s.get("accuracy") or 0.0) >= 75.0
        and str(s.get("completed_at") or "").startswith(today_str)
        for s in pool
    )
    return {
        "featured_game": _g.GAME_REGISTRY[featured_id],
        "daily_challenge": {
            "date": today_str,
            "game_id": challenge_id,
            "game_name": _g.GAME_REGISTRY[challenge_id]["name"],
            "difficulty": stats["recommended_difficulty"],
            "target": "Complete 1 session with 75%+ accuracy",
            "completed": challenge_done,
        },
        "categories": list(_g.GAME_CATEGORIES),
        "games": list(_g.GAME_REGISTRY.values()),
        "recent_sessions": recent,
        "stats": stats,
        "future_backlog": _g.FUTURE_GAME_BACKLOG,
        "persistence_mode": persistence_mode,
    }


def _public_row(row: Dict[str, Any], persistence_mode: str) -> Dict[str, Any]:
    out = {k: v for k, v in row.items() if k != "answer_key"}
    out["accuracy"] = float(out.get("accuracy") or 0.0)
    out["score"] = int(out.get("score") or 0)
    out["completed_item_ids"] = list(out.get("completed_item_ids") or [])
    out["fsrs_mastery_modified"] = False
    out["xp_status"] = "deferred_owner_rpc_pending"
    out["persistence_mode"] = persistence_mode
    return out


def _summary_from_row(row: Dict[str, Any], missed_word_ids: List[str], persistence_mode: str) -> Dict[str, Any]:
    gid = row["game_id"]
    return {
        "session_id": row["id"],
        "game_id": gid,
        "game_name": _g.GAME_REGISTRY[gid]["name"],
        "difficulty": row["difficulty"],
        "status": row["status"],
        "score": int(row.get("score") or 0),
        "total_items": int(row.get("total_items") or 0),
        "resolved_items": len(row.get("completed_item_ids") or []),
        "attempted_count": int(row.get("attempted_count") or 0),
        "correct_count": int(row.get("correct_count") or 0),
        "incorrect_count": int(row.get("incorrect_count") or 0),
        "accuracy": float(row.get("accuracy") or 0.0),
        "best_streak": int(row.get("best_streak") or 0),
        "hints_used": int(row.get("hints_used") or 0),
        "avg_response_ms": int(row.get("avg_response_ms") or 0),
        "duration_ms": int(row.get("duration_ms") or 0),
        "missed_word_ids": missed_word_ids,
        "replayed_from_session_id": row.get("replayed_from_session_id"),
        "persistence_mode": persistence_mode,
        "xp_awarded": 0,
        "xp_status": "deferred_owner_rpc_pending",
        "fsrs_mastery_modified": False,
        "fsrs_note": "Game performance builds practice signals; FSRS-6 alone schedules reviews and MASTERED promotion.",
        "completed_at": row.get("completed_at"),
    }


class _RateLimiter:
    def __init__(self) -> None:
        self._session_rates: Dict[str, Deque[float]] = defaultdict(deque)
        self._attempt_rates: Dict[str, Deque[float]] = defaultdict(deque)

    def _allow(self, bucket: Dict[str, Deque[float]], user_id: str, limit: int) -> bool:
        now = time.time()
        dq = bucket[user_id]
        while dq and now - dq[0] > 60.0:
            dq.popleft()
        if len(dq) >= limit:
            return False
        dq.append(now)
        return True

    def allow_session(self, user_id: str) -> bool:
        return self._allow(self._session_rates, user_id, _g.MAX_SESSIONS_PER_MINUTE)

    def allow_attempt(self, user_id: str) -> bool:
        return self._allow(self._attempt_rates, user_id, _g.MAX_ATTEMPTS_PER_MINUTE)


# ---------------------------------------------------------------------------
# Supabase-backed persistent repository (Migrations 037 + 038)
# ---------------------------------------------------------------------------
class SupabaseGameRepository:
    persistence_mode = "supabase"

    def __init__(self, get_client: Callable[[], Any]) -> None:
        self._get_client = get_client
        self._rates = _RateLimiter()

    async def _sb(self):
        try:
            return await self._get_client()
        except Exception as exc:
            log.error("games_db_connect_failed: %s", type(exc).__name__)
            raise GamePersistenceError("Games database is currently unavailable.") from exc

    async def create_session(
        self,
        user_id: str,
        game_id: str,
        *,
        difficulty: Optional[str] = None,
        relaxed: bool = False,
        raw_words: Optional[Sequence[Dict[str, Any]]] = None,
        progress_rows: Optional[Sequence[Dict[str, Any]]] = None,
        replayed_from_session_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        if game_id not in _g.GAME_REGISTRY:
            raise ValueError(f"invalid_game_id:{game_id}")
        if not self._rates.allow_session(user_id):
            raise RuntimeError("rate_limited")

        sb = await self._sb()
        recent = await self.list_sessions(user_id, limit=10)
        eff_diff = difficulty if difficulty in _g.DIFFICULTIES else _g.recommend_difficulty(recent)
        now = _now_dt()                               # one UTC instant: Daily Treasure Hunt day and started_at
        payload, key = _g.generate_validated_game_payload(
            game_id, difficulty=eff_diff, raw_words=raw_words, progress_rows=progress_rows, relaxed=relaxed,
            now=now,
        )
        row = {
            "id": f"gs_{uuid.uuid4().hex[:16]}",
            "user_id": user_id,
            "game_id": game_id,
            "difficulty": eff_diff,
            "relaxed": bool(relaxed),
            "status": "active",
            "total_items": int(payload.get("total_items") or 0),
            "attempted_count": 0,
            "correct_count": 0,
            "incorrect_count": 0,
            "hints_used": 0,
            "best_streak": 0,
            "current_streak": 0,
            "score": 0,
            "accuracy": 0.0,
            "avg_response_ms": 0,
            "duration_ms": 0,
            "completed_item_ids": [],
            "payload": payload,
            "answer_key": key,
            "version": 1,
            "replayed_from_session_id": replayed_from_session_id,
            "started_at": now.isoformat(),
            "updated_at": now.isoformat(),
            "completed_at": None,
            "expires_at": (now + timedelta(hours=SESSION_TTL_HOURS)).isoformat(),
        }
        try:
            await sb.table("game_sessions").insert(row).execute()
        except Exception as exc:
            log.error("games_create_session_failed: %s", type(exc).__name__)
            raise GamePersistenceError("Could not persist new game session.") from exc
        return _public_row(row, self.persistence_mode)

    async def _fetch_owned_full(self, user_id: str, session_id: str) -> Optional[Dict[str, Any]]:
        sb = await self._sb()
        try:
            r = await sb.table("game_sessions").select("*").eq("id", session_id).eq("user_id", user_id).maybe_single().execute()
            return r.data if r is not None else None
        except Exception as exc:
            log.error("games_fetch_session_failed: %s", type(exc).__name__)
            raise GamePersistenceError("Could not load game session.") from exc

    async def get_session(self, user_id: str, session_id: str) -> Optional[Dict[str, Any]]:
        row = await self._fetch_owned_full(user_id, session_id)
        if not row:
            return None
        return _public_row(row, self.persistence_mode)

    async def list_sessions(
        self,
        user_id: str,
        *,
        game_id: Optional[str] = None,
        limit: int = 25,
        offset: int = 0,
    ) -> List[Dict[str, Any]]:
        sb = await self._sb()
        safe_limit = max(1, min(int(limit or 25), 200))
        safe_offset = max(0, int(offset or 0))
        try:
            q = (
                sb.table("game_sessions")
                .select(HISTORY_SESSION_COLS)
                .eq("user_id", user_id)
            )
            if game_id:
                q = q.eq("game_id", game_id)
            r = await q.order("started_at", desc=True).range(safe_offset, safe_offset + safe_limit - 1).execute()
            return [_public_row(d, self.persistence_mode) for d in (r.data or [])]
        except Exception as exc:
            log.error("games_list_sessions_failed: %s", type(exc).__name__)
            raise GamePersistenceError("Could not load game session history.") from exc

    async def submit_attempt(
        self,
        user_id: str,
        session_id: str,
        *,
        item_id: str,
        answer: Any,
        response_ms: int = 0,
        idempotency_key: Optional[str] = None,
    ) -> Dict[str, Any]:
        if not self._rates.allow_attempt(user_id):
            raise RuntimeError("rate_limited")

        sb = await self._sb()
        # Idempotency short-circuit: return persisted response for exact duplicate retry
        if idempotency_key:
            try:
                ex = (
                    await sb.table("game_attempts")
                    .select("response_payload")
                    .eq("session_id", session_id)
                    .eq("user_id", user_id)
                    .eq("idempotency_key", idempotency_key)
                    .maybe_single()
                    .execute()
                )
                if ex is not None and ex.data and ex.data.get("response_payload"):
                    cached = dict(ex.data["response_payload"])
                    cached["idempotent_replay"] = True
                    return cached
            except Exception as exc:
                log.error("games_idempotency_check_failed: %s", type(exc).__name__)
                raise GamePersistenceError("Could not verify request idempotency.") from exc

        for attempt_no in range(2):
            row = await self._fetch_owned_full(user_id, session_id)
            if not row:
                raise LookupError("session_not_found")
            if _is_expired(row):
                raise ValueError("session_expired")
            if row["status"] != "active":
                raise ValueError(f"session_not_playable:{row['status']}")

            key_items = (row.get("answer_key") or {}).get("items") or {}
            if item_id not in key_items:
                raise ValueError("invalid_item_id")
            done_ids = list(row.get("completed_item_ids") or [])
            if item_id in done_ids:
                raise ValueError("duplicate_item_submission")

            gid = row["game_id"]
            meta = key_items[item_id]
            correct, expected_display = _check_answer(gid, item_id, meta, answer)
            client_ms = max(0, min(int(response_ms or 0), 120_000))
            last_dt = _parse_iso(row.get("updated_at") or row.get("started_at"))
            server_ms = max(0, int((_now_dt() - last_dt).total_seconds() * 1000)) if last_dt else 0
            # Never let a spoofed tiny response_ms earn max time bonus faster than elapsed server time
            resp_ms = min(max(client_ms, min(server_ms, 120_000)), 120_000) if int(row.get("attempted_count") or 0) > 0 else client_ms
            delta, new_streak = _score_attempt(
                gid, row["difficulty"], bool(row.get("relaxed")), int(row.get("current_streak") or 0), correct, resp_ms,
            )
            new_score = max(0, int(row.get("score") or 0) + delta)
            new_correct = int(row.get("correct_count") or 0) + (1 if correct else 0)
            new_incorrect = int(row.get("incorrect_count") or 0) + (0 if correct else 1)
            new_attempted = int(row.get("attempted_count") or 0) + 1
            new_best_streak = max(int(row.get("best_streak") or 0), new_streak)
            new_acc = round(100.0 * new_correct / max(1, new_attempted), 2)
            prev_total_ms = int(row.get("avg_response_ms") or 0) * max(0, new_attempted - 1)
            new_avg_ms = int(round((prev_total_ms + resp_ms) / max(1, new_attempted)))
            if correct or gid not in ("match_cards", "memory_cards"):
                done_ids.append(item_id)
            cur_ver = int(row.get("version") or 1)
            now_iso = _now_iso()

            result_payload = {
                "correct": correct,
                "score_delta": delta,
                "expected": expected_display if (correct or gid not in ("match_cards", "memory_cards")) else None,
                "item_resolved": item_id in done_ids,
                "score": new_score,
                "correct_count": new_correct,
                "incorrect_count": new_incorrect,
                "current_streak": new_streak,
                "accuracy": new_acc,
                "completed_item_ids": done_ids,
                "persistence_mode": self.persistence_mode,
                "fsrs_mastery_modified": False,
                "adaptive_event": {
                    "event_type": "game_attempt_answered",
                    "game_id": gid,
                    "word_id": meta["word_id"],
                    "correct": correct,
                    "response_ms": resp_ms,
                    "difficulty": row["difficulty"],
                    "error_type": None if correct else "game_recall_miss",
                },
            }

            try:
                upd = (
                    await sb.table("game_sessions")
                    .update({
                        "score": new_score,
                        "correct_count": new_correct,
                        "incorrect_count": new_incorrect,
                        "attempted_count": new_attempted,
                        "current_streak": new_streak,
                        "best_streak": new_best_streak,
                        "accuracy": new_acc,
                        "avg_response_ms": new_avg_ms,
                        "completed_item_ids": done_ids,
                        "version": cur_ver + 1,
                        "updated_at": now_iso,
                    })
                    .eq("id", session_id)
                    .eq("user_id", user_id)
                    .eq("version", cur_ver)
                    .execute()
                )
            except Exception as exc:
                log.error("games_update_session_failed: %s", type(exc).__name__)
                raise GamePersistenceError("Could not persist game progress.") from exc

            if not (upd.data or []):
                if attempt_no == 0:
                    continue  # optimistic lock retry
                raise GameConflictError("concurrent_session_update")

            try:
                await sb.table("game_attempts").insert({
                    "id": f"ga_{uuid.uuid4().hex[:14]}",
                    "session_id": session_id,
                    "user_id": user_id,
                    "item_id": item_id,
                    "word_id": meta["word_id"],
                    "correct": correct,
                    "score_delta": delta,
                    "response_ms": resp_ms,
                    "idempotency_key": idempotency_key,
                    "response_payload": result_payload,
                    "created_at": now_iso,
                }).execute()
            except Exception as exc:
                log.error("games_insert_attempt_failed: %s", type(exc).__name__)
                raise GamePersistenceError("Session updated but attempt audit write failed.") from exc

            return result_payload

        raise GameConflictError("concurrent_session_update")

    async def use_hint(self, user_id: str, session_id: str, item_id: str) -> Dict[str, Any]:
        sb = await self._sb()
        row = await self._fetch_owned_full(user_id, session_id)
        if not row:
            raise LookupError("session_not_found")
        if _is_expired(row):
            raise ValueError("session_expired")
        if row["status"] != "active":
            raise ValueError(f"session_not_active:{row['status']}")
        key_items = (row.get("answer_key") or {}).get("items") or {}
        if item_id not in key_items:
            raise ValueError("invalid_item_id")
        meta = key_items[item_id]
        pen = int(_g.GAME_REGISTRY[row["game_id"]]["scoring"].get("hint_penalty", 20))
        new_hints = int(row.get("hints_used") or 0) + 1
        new_score = max(0, int(row.get("score") or 0) - pen)
        cur_ver = int(row.get("version") or 1)
        try:
            upd = (
                await sb.table("game_sessions")
                .update({
                    "hints_used": new_hints,
                    "score": new_score,
                    "version": cur_ver + 1,
                    "updated_at": _now_iso(),
                })
                .eq("id", session_id)
                .eq("user_id", user_id)
                .eq("version", cur_ver)
                .execute()
            )
            if not (upd.data or []):
                raise GameConflictError("concurrent_session_update")
        except GameConflictError:
            raise
        except Exception as exc:
            log.error("games_use_hint_failed: %s", type(exc).__name__)
            raise GamePersistenceError("Could not persist hint usage.") from exc
        hint_text = meta.get("hint") or f"Match with '{meta.get('headword', '')[:1]}…'"
        return {"item_id": item_id, "hint": hint_text, "hint_penalty": pen, "hints_used": new_hints, "score": new_score}

    async def update_state(self, user_id: str, session_id: str, action: str) -> Dict[str, Any]:
        sb = await self._sb()
        row = await self._fetch_owned_full(user_id, session_id)
        if not row:
            raise LookupError("session_not_found")
        if row["status"] in ("completed", "abandoned"):
            raise ValueError(f"session_already_finished:{row['status']}")
        if action == "pause":
            new_status = "paused"
            comp_at = None
        elif action == "resume":
            if _is_expired(row):
                raise ValueError("session_expired")
            new_status = "active"
            comp_at = None
        elif action == "abandon":
            new_status = "abandoned"
            comp_at = _now_iso()
        else:
            raise ValueError(f"invalid_action:{action}")

        cur_ver = int(row.get("version") or 1)
        updates: Dict[str, Any] = {"status": new_status, "version": cur_ver + 1, "updated_at": _now_iso()}
        if comp_at is not None:
            updates["completed_at"] = comp_at
        try:
            upd = (
                await sb.table("game_sessions")
                .update(updates)
                .eq("id", session_id)
                .eq("user_id", user_id)
                .eq("version", cur_ver)
                .execute()
            )
            if not (upd.data or []):
                raise GameConflictError("concurrent_session_update")
            return _public_row(upd.data[0], self.persistence_mode)
        except GameConflictError:
            raise
        except Exception as exc:
            log.error("games_update_state_failed: %s", type(exc).__name__)
            raise GamePersistenceError("Could not update session state.") from exc

    async def complete_session(self, user_id: str, session_id: str, duration_ms: Optional[int] = None) -> Dict[str, Any]:
        sb = await self._sb()
        row = await self._fetch_owned_full(user_id, session_id)
        if not row:
            raise LookupError("session_not_found")

        # Load missed words from persisted attempts
        try:
            ar = await sb.table("game_attempts").select("word_id,correct").eq("session_id", session_id).eq("user_id", user_id).execute()
            missed = sorted({str(a["word_id"]) for a in (ar.data or []) if not a.get("correct") and a.get("word_id")})
        except Exception:
            missed = []

        if row["status"] == "completed":
            return _summary_from_row(row, missed, self.persistence_mode)
        if row["status"] == "abandoned":
            raise ValueError("session_already_abandoned")

        now = _now_dt()
        st = _parse_iso(row.get("started_at")) or now
        server_dur = max(0, int((now - st).total_seconds() * 1000))
        if isinstance(duration_ms, int) and not isinstance(duration_ms, bool) and duration_ms >= 0:
            dur = min(max(duration_ms, min(server_dur, 3_600_000)), 3_600_000)
        else:
            dur = min(server_dur, 3_600_000)

        new_score = int(row.get("score") or 0)
        done_ids = list(row.get("completed_item_ids") or [])
        if int(row.get("total_items") or 0) > 0 and len(done_ids) >= int(row.get("total_items") or 0) and int(row.get("correct_count") or 0) > 0 and not row.get("relaxed"):
            spec = _g.GAME_REGISTRY[row["game_id"]]["scoring"]
            tb = max(0, int(spec.get("time_bonus_max", 0) * max(0.0, 1.0 - dur / 180000.0)))
            new_score += tb

        cur_ver = int(row.get("version") or 1)
        try:
            upd = (
                await sb.table("game_sessions")
                .update({
                    "status": "completed",
                    "score": new_score,
                    "duration_ms": dur,
                    "completed_at": now.isoformat(),
                    "updated_at": now.isoformat(),
                    "version": cur_ver + 1,
                })
                .eq("id", session_id)
                .eq("user_id", user_id)
                .eq("version", cur_ver)
                .execute()
            )
            if not (upd.data or []):
                raise GameConflictError("concurrent_session_update")
            final_row = upd.data[0]
        except GameConflictError:
            raise
        except Exception as exc:
            log.error("games_complete_session_failed: %s", type(exc).__name__)
            raise GamePersistenceError("Could not persist game completion.") from exc

        # Record daily challenge completion if applicable (best-effort)
        try:
            today = now.date()
            keys = list(_g.GAME_REGISTRY.keys())
            challenge_id = keys[(today.toordinal() + 2) % len(keys)]
            if final_row["game_id"] == challenge_id and float(final_row.get("accuracy") or 0.0) >= 75.0:
                await sb.table("game_daily_challenges").upsert({
                    "user_id": user_id,
                    "challenge_date": today.isoformat(),
                    "game_id": challenge_id,
                    "session_id": session_id,
                    "completed_at": now.isoformat(),
                }).execute()
        except Exception:
            pass

        return _summary_from_row(final_row, missed, self.persistence_mode)

    async def replay_session(
        self,
        user_id: str,
        session_id: str,
        *,
        raw_words: Optional[Sequence[Dict[str, Any]]] = None,
        progress_rows: Optional[Sequence[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        prev = await self.get_session(user_id, session_id)
        if not prev:
            raise LookupError("session_not_found")
        return await self.create_session(
            user_id,
            prev["game_id"],
            difficulty=prev["difficulty"],
            relaxed=bool(prev.get("relaxed")),
            raw_words=raw_words,
            progress_rows=progress_rows,
            replayed_from_session_id=session_id,
        )

    async def get_stats(self, user_id: str) -> Dict[str, Any]:
        rows = await self.list_sessions(user_id, limit=STATS_WINDOW_LIMIT)
        return _compute_stats_from_sessions(rows, self.persistence_mode)

    async def get_hub(self, user_id: str) -> Dict[str, Any]:
        rows = await self.list_sessions(user_id, limit=STATS_WINDOW_LIMIT)
        stats = _compute_stats_from_sessions(rows, self.persistence_mode)
        return _build_hub(stats, rows[:8], self.persistence_mode, all_sessions=rows)


# ---------------------------------------------------------------------------
# Explicit in-memory adapter (tests & isolated local dev ONLY)
# ---------------------------------------------------------------------------
class InMemoryGameRepository:
    persistence_mode = "memory_test"

    def __init__(self) -> None:
        self._store = _g.GameStore()
        self._idempotency: Dict[tuple[str, str, str], Dict[str, Any]] = {}

    async def create_session(
        self,
        user_id: str,
        game_id: str,
        *,
        difficulty: Optional[str] = None,
        relaxed: bool = False,
        raw_words: Optional[Sequence[Dict[str, Any]]] = None,
        progress_rows: Optional[Sequence[Dict[str, Any]]] = None,
        replayed_from_session_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        s = self._store.create_session(
            user_id, game_id, difficulty=difficulty, relaxed=relaxed, raw_words=raw_words, progress_rows=progress_rows,
        )
        internal = self._store._sessions[s["id"]]
        internal["version"] = 1
        internal["replayed_from_session_id"] = replayed_from_session_id
        internal["expires_at"] = (_now_dt() + timedelta(hours=SESSION_TTL_HOURS)).isoformat()
        return _public_row(internal, self.persistence_mode)

    async def get_session(self, user_id: str, session_id: str) -> Optional[Dict[str, Any]]:
        s = self._store.get_session(user_id, session_id)
        return _public_row(s, self.persistence_mode) if s else None

    async def list_sessions(
        self,
        user_id: str,
        *,
        game_id: Optional[str] = None,
        limit: int = 25,
        offset: int = 0,
    ) -> List[Dict[str, Any]]:
        all_rows = self._store.list_sessions(user_id, game_id=game_id, limit=max(1, limit + offset))
        return [_public_row(r, self.persistence_mode) for r in all_rows[offset:offset + limit]]

    async def submit_attempt(
        self,
        user_id: str,
        session_id: str,
        *,
        item_id: str,
        answer: Any,
        response_ms: int = 0,
        idempotency_key: Optional[str] = None,
    ) -> Dict[str, Any]:
        internal = self._store._sessions.get(session_id)
        if not internal or internal["user_id"] != user_id:
            raise LookupError("session_not_found")
        scoped_key = (user_id, session_id, idempotency_key) if idempotency_key else None
        if scoped_key and scoped_key in self._idempotency:
            cached = dict(self._idempotency[scoped_key])
            cached["idempotent_replay"] = True
            return cached
        if _is_expired(internal):
            raise ValueError("session_expired")
        res = self._store.submit_attempt(user_id, session_id, item_id=item_id, answer=answer, response_ms=response_ms)
        res["persistence_mode"] = self.persistence_mode
        internal["version"] = int(internal.get("version") or 1) + 1
        if scoped_key:
            self._idempotency[scoped_key] = dict(res)
        return res

    async def use_hint(self, user_id: str, session_id: str, item_id: str) -> Dict[str, Any]:
        internal = self._store._sessions.get(session_id)
        if internal and internal["user_id"] == user_id and _is_expired(internal):
            raise ValueError("session_expired")
        res = self._store.use_hint(user_id, session_id, item_id)
        if internal:
            internal["version"] = int(internal.get("version") or 1) + 1
        return res

    async def update_state(self, user_id: str, session_id: str, action: str) -> Dict[str, Any]:
        internal = self._store._sessions.get(session_id)
        if internal and internal["user_id"] == user_id and action == "resume" and _is_expired(internal):
            raise ValueError("session_expired")
        s = self._store.update_state(user_id, session_id, action)
        if internal:
            internal["version"] = int(internal.get("version") or 1) + 1
            s["version"] = internal["version"]
        return _public_row(s, self.persistence_mode)

    async def complete_session(self, user_id: str, session_id: str, duration_ms: Optional[int] = None) -> Dict[str, Any]:
        summary = self._store.complete_session(user_id, session_id, duration_ms=duration_ms)
        summary["persistence_mode"] = self.persistence_mode
        internal = self._store._sessions.get(session_id)
        if internal:
            summary["replayed_from_session_id"] = internal.get("replayed_from_session_id")
        return summary

    async def replay_session(
        self,
        user_id: str,
        session_id: str,
        *,
        raw_words: Optional[Sequence[Dict[str, Any]]] = None,
        progress_rows: Optional[Sequence[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        prev = await self.get_session(user_id, session_id)
        if not prev:
            raise LookupError("session_not_found")
        return await self.create_session(
            user_id,
            prev["game_id"],
            difficulty=prev["difficulty"],
            relaxed=bool(prev.get("relaxed")),
            raw_words=raw_words,
            progress_rows=progress_rows,
            replayed_from_session_id=session_id,
        )

    async def get_stats(self, user_id: str) -> Dict[str, Any]:
        rows = await self.list_sessions(user_id, limit=STATS_WINDOW_LIMIT)
        return _compute_stats_from_sessions(rows, self.persistence_mode)

    async def get_hub(self, user_id: str) -> Dict[str, Any]:
        rows = await self.list_sessions(user_id, limit=STATS_WINDOW_LIMIT)
        stats = _compute_stats_from_sessions(rows, self.persistence_mode)
        return _build_hub(stats, rows[:8], self.persistence_mode, all_sessions=rows)


def resolve_game_repository(db_repo: Any) -> Any:
    """Resolve the active GameRepository.

    Production/staging default: SupabaseGameRepository (NO silent memory fallback).
    Explicit `GAMES_PERSISTENCE_BACKEND=memory` selects InMemoryGameRepository
    for isolated tests or local dev only.
    """
    mode = (os.environ.get("GAMES_PERSISTENCE_BACKEND") or "").strip().lower()
    if mode in ("memory", "memory_test"):
        return InMemoryGameRepository()
    client_fn = getattr(db_repo, "_client", None)
    if callable(client_fn):
        return SupabaseGameRepository(client_fn)
    raise GamePersistenceError(
        "Supabase game persistence is required, but no Supabase client is configured. "
        "Set GAMES_PERSISTENCE_BACKEND=memory explicitly only for isolated tests."
    )
