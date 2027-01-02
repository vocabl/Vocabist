"""
SupabaseRepository — supabase-py AsyncClient implementation of DatabaseRepository.

Uses the existing 15-table Supabase schema (migrations 001-008).
Uses RPCs for atomic/complex operations:
  - public.increment_user_xp(p_user_id, p_amount)
  - public.find_words_with_relation_headword(p_headword)
  - public.purge_expired_sessions()  [called by pg_cron, not here]

BYTEA (TTS audio): stored as '\\x' + hex string (PostgreSQL hex literal),
read back and converted to Python bytes.

DB_BACKEND=supabase activates this class.
"""
from __future__ import annotations

import json
import logging
import re
import os
import time
import asyncio
import base64
from datetime import datetime, timezone, date as _date
from typing import Any, Dict, List, Optional, Set, Tuple

from supabase import create_async_client, AsyncClient
from dotenv import load_dotenv

from db.base import DatabaseRepository
from vocab_schema import normalize_headword

load_dotenv()

SUPABASE_URL = os.environ.get("SUPABASE_URL", "")
SUPABASE_SERVICE_ROLE_KEY = os.environ.get("SUPABASE_SERVICE_ROLE_KEY", "")

# TTL for the published-words read-only cache (seconds).
_WORDS_CACHE_TTL = 60.0
_words_cache: Optional[List[Dict[str, Any]]] = None
_words_cache_ts: Optional[float] = None


# ------------------------------------------------------------------ #
# Datetime helpers
# ------------------------------------------------------------------ #

_DT_FIELDS = frozenset({
    "created_at", "updated_at", "expires_at", "last_reviewed_at",
    "next_review_at", "started_at", "cancelled_at", "used_at",
})


def _str_to_dt(v: Any) -> Any:
    """Convert ISO string from Supabase into an aware datetime."""
    if v is None or isinstance(v, datetime):
        return v
    if isinstance(v, str):
        try:
            dt = datetime.fromisoformat(v.replace("Z", "+00:00"))
            return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        except ValueError:
            return v
    return v


def _dt_to_str(v: Any) -> Any:
    """Convert datetime to ISO string for Supabase insert/update."""
    if v is None:
        return None
    if isinstance(v, datetime):
        return v.isoformat()
    return v


def _normalize_doc(doc: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """Convert TIMESTAMPTZ strings to datetime objects in a returned doc."""
    if doc is None:
        return None
    return {
        k: _str_to_dt(v) if k in _DT_FIELDS else v
        for k, v in doc.items()
    }


_POSTGREST_RESERVED = re.compile(r'[,()"\\:*%_]')


def postgrest_search_term(search: Optional[str], max_len: int = 80) -> str:
    """A learner's search text made safe for a PostgREST `or=(...)` filter. Commas, brackets,
    quotes, backslashes and colons would change the filter itself (a search for "a,status.eq.DRAFT"
    must not add a condition); `*`, `%` and `_` are pattern wildcards. They are replaced with
    spaces, so the search still matches the rest of the text."""
    t = _POSTGREST_RESERVED.sub(" ", (search or "")[: max_len * 2])
    return " ".join(t.split())[:max_len]


def escape_like(value: str) -> str:
    """A value matched literally by LIKE / ILIKE (backslash, % and _ escaped)."""
    return str(value).replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def pgrst_quote(value: Any) -> str:
    """A value quoted for a PostgREST logic-tree filter (`or=(...)`, `in.(...)`), so a comma,
    bracket or dot inside a headword stays part of the value."""
    v = str(value).replace("\\", "\\\\").replace('"', '\\"')
    return f'"{v}"'


def _normalize_docs(docs: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return [_normalize_doc(d) for d in docs if d is not None]


def _serialize_doc(doc: Dict[str, Any]) -> Dict[str, Any]:
    """Prepare a doc for Supabase insert/update: convert datetimes to ISO strings."""
    result = {}
    for k, v in doc.items():
        if isinstance(v, datetime):
            result[k] = v.isoformat()
        elif isinstance(v, _date) and not isinstance(v, datetime):
            result[k] = v.isoformat()
        else:
            result[k] = v
    return result


def start_new_word_params(user_id: str, word_id: str, learning_day: Any, daily_limit: Optional[int],
                          progress_doc: Dict[str, Any], answer_props: Dict[str, Any],
                          attempt_id: Optional[str]) -> Dict[str, Any]:
    """Arguments for public.start_new_word (migration 012), JSON-serialisable."""
    progress = _serialize_doc(progress_doc)
    progress.pop("id", None)
    return {
        "p_user_id": user_id,
        "p_word_id": word_id,
        "p_learning_day": learning_day.isoformat() if hasattr(learning_day, "isoformat") else str(learning_day),
        "p_daily_limit": None if daily_limit is None else int(daily_limit),
        "p_progress": progress,
        "p_answer_props": _serialize_doc(answer_props),
        "p_attempt_id": attempt_id or None,
    }


def record_answer_params(user_id: str, word_id: str, attempt_id: Optional[str], learning_day: Any,
                         daily_limit: Optional[int], expected_times_seen: Optional[int],
                         progress_doc: Dict[str, Any], answer_props: Dict[str, Any],
                         xp_gain: int, just_mastered: bool) -> Dict[str, Any]:
    """Arguments for public.record_answer (migration 013), JSON-serialisable."""
    progress = _serialize_doc(progress_doc)
    progress.pop("id", None)
    return {
        "p_user_id": user_id,
        "p_word_id": word_id,
        "p_attempt_id": attempt_id or None,
        "p_learning_day": learning_day.isoformat() if hasattr(learning_day, "isoformat") else str(learning_day),
        "p_daily_limit": None if daily_limit is None else int(daily_limit),
        "p_expected_times_seen": None if expected_times_seen is None else int(expected_times_seen),
        "p_progress": progress,
        "p_answer_props": _serialize_doc(answer_props),
        "p_xp_gain": int(xp_gain),
        "p_just_mastered": bool(just_mastered),
    }


def daily_plan_params(user_id: str, plan_date: Any, plan: Dict[str, Any]) -> Dict[str, Any]:
    """Arguments for public.get_or_create_daily_plan (migration 013)."""
    return {"p_user_id": user_id,
            "p_plan_date": plan_date.isoformat() if hasattr(plan_date, "isoformat") else str(plan_date),
            "p_plan": plan}


def complete_session_params(user_id: str, session_id: str, learning_day: Any, counted: bool, answered: int,
                            correct: int, duration_ms: int, source: str, result: Dict[str, Any]) -> Dict[str, Any]:
    """Arguments for public.complete_session (migration 014)."""
    return {
        "p_user_id": user_id,
        "p_session_id": session_id,
        "p_learning_day": learning_day.isoformat() if hasattr(learning_day, "isoformat") else str(learning_day),
        "p_counted": bool(counted),
        "p_answered": int(answered),
        "p_correct": int(correct),
        "p_duration_ms": max(0, min(int(duration_ms or 0), 2_000_000_000)),
        "p_source": str(source or "mission")[:40],
        "p_result": _serialize_doc(result),
    }


def _day(v: Any) -> Optional[str]:
    if v is None:
        return None
    return v.isoformat() if hasattr(v, "isoformat") else str(v)


def create_learning_session_params(user_id, session_id, idempotency_key, source, ref, mode, plan_date,
                                   learning_day, timezone_label, questions) -> Dict[str, Any]:
    """Arguments for public.create_learning_session (migration 015)."""
    return {"p_user_id": user_id, "p_session_id": session_id, "p_idempotency_key": idempotency_key or None,
            "p_source": source, "p_ref": ref, "p_mode": mode, "p_plan_date": _day(plan_date),
            "p_learning_day": _day(learning_day), "p_timezone": timezone_label, "p_questions": questions}


def record_session_answer_params(user_id, session_id, position, word_id, attempt_id, learning_day, daily_limit,
                                 expected_times_seen, progress_doc, answer_props, xp_gain, just_mastered) -> Dict[str, Any]:
    """Arguments for public.record_session_answer (migration 015)."""
    p = record_answer_params(user_id, word_id, attempt_id, learning_day, daily_limit, expected_times_seen,
                             progress_doc, answer_props, xp_gain, just_mastered)
    return {"p_user_id": p["p_user_id"], "p_session_id": session_id, "p_position": int(position),
            "p_word_id": p["p_word_id"], "p_attempt_id": p["p_attempt_id"], "p_learning_day": p["p_learning_day"],
            "p_daily_limit": p["p_daily_limit"], "p_expected_times_seen": p["p_expected_times_seen"],
            "p_progress": p["p_progress"], "p_answer_props": p["p_answer_props"], "p_xp_gain": p["p_xp_gain"],
            "p_just_mastered": p["p_just_mastered"]}


def _rpc_object(r: Any, name: str) -> Dict[str, Any]:
    data = r.data if r is not None else None
    if isinstance(data, list):          # some PostgREST versions wrap scalar results
        data = data[0] if data else None
    if not isinstance(data, dict) or "status" not in data:
        raise RuntimeError(f"{name} returned no decision")
    return data


# ------------------------------------------------------------------ #
# BYTEA helpers
# ------------------------------------------------------------------ #

def _bytes_to_pg(b: bytes) -> str:
    """Convert Python bytes to PostgreSQL hex literal string for BYTEA insert."""
    return "\\x" + b.hex()


def _pg_to_bytes(v: Any) -> Optional[bytes]:
    """Convert a PostgreSQL BYTEA value (hex string or bytes) to Python bytes."""
    if v is None:
        return None
    if isinstance(v, (bytes, bytearray)):
        return bytes(v)
    if isinstance(v, str):
        s = v.strip()
        if s.startswith("\\x"):
            try:
                return bytes.fromhex(s[2:])
            except ValueError:
                pass
        # Fallback: try base64 (PostgREST may base64-encode in some versions)
        try:
            return base64.b64decode(s + "==")
        except Exception:
            pass
    return None


def _now() -> datetime:
    return datetime.now(timezone.utc)


class SupabaseRepository(DatabaseRepository):
    def __init__(self):
        # Read at construction (not only at module import) so runtimes that
        # inject configuration late — e.g. Cloudflare Workers bindings copied
        # into os.environ by the Worker entry point — are honoured.
        self._url = os.environ.get("SUPABASE_URL", "") or SUPABASE_URL
        self._key = os.environ.get("SUPABASE_SERVICE_ROLE_KEY", "") or SUPABASE_SERVICE_ROLE_KEY
        if not self._url or not self._key:
            raise RuntimeError(
                "SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY must be set "
                "when DB_BACKEND=supabase."
            )
        self._sb: Optional[AsyncClient] = None
        self._sb_lock = asyncio.Lock()

    async def _client(self) -> AsyncClient:
        """Lazily create (and cache, once per process/isolate) the async Supabase client."""
        if self._sb is None:
            async with self._sb_lock:
                if self._sb is None:
                    self._sb = await create_async_client(self._url, self._key)
        return self._sb

    # ------------------------------------------------------------------ #
    # AUTH
    # ------------------------------------------------------------------ #
    async def get_session(self, token: str) -> Optional[Dict[str, Any]]:
        sb = await self._client()
        r = await sb.table("user_sessions").select("*").eq(
            "session_token", token
        ).maybe_single().execute()
        return _normalize_doc(r.data if r is not None else None)

    async def create_session(self, doc: Dict[str, Any]) -> None:
        sb = await self._client()
        await sb.table("user_sessions").insert(_serialize_doc(doc)).execute()

    async def delete_user_sessions_except(self, user_id: str, keep_token: str) -> None:
        sb = await self._client()
        await sb.table("user_sessions").delete().eq("user_id", user_id).neq(
            "session_token", keep_token).execute()

    async def rehash_session(self, raw_token: str, hashed: str) -> None:
        """Replace a legacy raw token by its hash (one conditional UPDATE; a concurrent
        second upgrade matches no row)."""
        sb = await self._client()
        await sb.table("user_sessions").update({"session_token": hashed}).eq(
            "session_token", raw_token
        ).execute()

    async def delete_session(self, token: str) -> None:
        sb = await self._client()
        await sb.table("user_sessions").delete().eq(
            "session_token", token
        ).execute()

    async def get_user_by_email(self, email: str) -> Optional[Dict[str, Any]]:
        sb = await self._client()
        r = await sb.table("users").select("*").eq(
            "email", email
        ).maybe_single().execute()
        doc = _normalize_doc(r.data if r is not None else None)
        if doc is not None:
            return doc
        # The app stores emails in lower case, but rows migrated from MongoDB or edited by hand
        # may differ in case. Fall back to a case-insensitive match (wildcards escaped), and use
        # it only when exactly one account matches.
        rows = (await sb.table("users").select("*").ilike("email", escape_like(email)).limit(2).execute()).data or []
        if len(rows) == 1:
            return _normalize_doc(rows[0])
        if len(rows) > 1:
            logging.getLogger("vocabist").warning("get_user_by_email: %d accounts differ only in case", len(rows))
        return None

    async def find_users_by_email_ci(self, email: str) -> List[Dict[str, Any]]:
        """Operator diagnostics (tools/admin_account.py): every account whose email equals this
        one ignoring case and surrounding spaces."""
        sb = await self._client()
        rows = (await sb.table("users").select("*").ilike("email", f"%{escape_like(email.strip())}%").limit(20).execute()).data or []
        want = email.strip().lower()
        return [_normalize_doc(d) for d in rows if (d.get("email") or "").strip().lower() == want]

    async def get_user_by_id(self, user_id: str) -> Optional[Dict[str, Any]]:
        sb = await self._client()
        r = await sb.table("users").select("*").eq(
            "user_id", user_id
        ).maybe_single().execute()
        return _normalize_doc(r.data if r is not None else None)

    async def create_user(self, doc: Dict[str, Any]) -> None:
        sb = await self._client()
        await sb.table("users").insert(_serialize_doc(doc)).execute()

    async def update_user(self, user_id: str, updates: Dict[str, Any]) -> None:
        sb = await self._client()
        await sb.table("users").update(
            _serialize_doc(updates)
        ).eq("user_id", user_id).execute()

    async def delete_user_sessions(self, user_id: str) -> None:
        sb = await self._client()
        await sb.table("user_sessions").delete().eq("user_id", user_id).execute()

    # ---- password reset (table password_reset_tokens, migration 010) ----
    async def create_password_reset(self, doc: Dict[str, Any]) -> None:
        sb = await self._client()
        await sb.table("password_reset_tokens").insert(_serialize_doc(doc)).execute()

    async def get_password_reset(self, token_hash: str) -> Optional[Dict[str, Any]]:
        sb = await self._client()
        r = await sb.table("password_reset_tokens").select("*").eq(
            "token_hash", token_hash
        ).maybe_single().execute()
        return _normalize_doc(r.data if r is not None else None)

    async def consume_password_reset(self, token_hash: str, now: Any) -> Optional[Dict[str, Any]]:
        # One conditional UPDATE: only an unused, unexpired row matches, so two
        # concurrent attempts cannot both succeed.
        sb = await self._client()
        ts = now.isoformat() if hasattr(now, "isoformat") else str(now)
        r = await (
            sb.table("password_reset_tokens")
            .update({"used_at": ts})
            .eq("token_hash", token_hash)
            .is_("used_at", "null")
            .gt("expires_at", ts)
            .execute()
        )
        rows = (r.data if r is not None else None) or []
        return _normalize_doc(rows[0]) if rows else None

    async def invalidate_password_resets(self, user_id: str, now: Any) -> None:
        sb = await self._client()
        ts = now.isoformat() if hasattr(now, "isoformat") else str(now)
        await (
            sb.table("password_reset_tokens")
            .update({"used_at": ts})
            .eq("user_id", user_id)
            .is_("used_at", "null")
            .execute()
        )

    # ---- email verification & shared rate limits (migration 031) ----
    async def create_email_verification(self, doc: Dict[str, Any]) -> None:
        sb = await self._client()
        await sb.table("email_verification_tokens").insert(_serialize_doc(doc)).execute()

    async def consume_email_verification(self, token_hash: str, now: Any) -> Optional[Dict[str, Any]]:
        sb = await self._client()
        ts = now.isoformat() if hasattr(now, "isoformat") else str(now)
        r = await (
            sb.table("email_verification_tokens")
            .update({"used_at": ts})
            .eq("token_hash", token_hash)
            .is_("used_at", "null")
            .gt("expires_at", ts)
            .execute()
        )
        rows = (r.data if r is not None else None) or []
        return _normalize_doc(rows[0]) if rows else None

    async def invalidate_email_verifications(self, user_id: str, now: Any) -> None:
        sb = await self._client()
        ts = now.isoformat() if hasattr(now, "isoformat") else str(now)
        await (
            sb.table("email_verification_tokens")
            .update({"used_at": ts})
            .eq("user_id", user_id)
            .is_("used_at", "null")
            .execute()
        )

    async def rate_limit_hit(self, key: str, limit: int, window_s: int, cost: int = 1) -> Dict[str, Any]:
        sb = await self._client()
        r = await sb.rpc("rate_limit_hit", {
            "p_key": key,
            "p_limit": int(limit),
            "p_window_s": int(window_s),
            "p_cost": int(cost),
        }).execute()
        return dict(r.data or {}) if isinstance(r.data, dict) else {}

    # ------------------------------------------------------------------ #
    # PROFILE
    # ------------------------------------------------------------------ #
    async def get_profile(self, user_id: str) -> Optional[Dict[str, Any]]:
        sb = await self._client()
        r = await sb.table("profiles").select("*").eq(
            "user_id", user_id
        ).maybe_single().execute()
        return _normalize_doc(r.data if r is not None else None)

    async def create_profile(self, doc: Dict[str, Any]) -> None:
        sb = await self._client()
        # Use upsert with ignore_duplicates to handle race conditions
        await sb.table("profiles").upsert(
            _serialize_doc(doc), on_conflict="user_id", ignore_duplicates=True
        ).execute()

    async def update_profile(self, user_id: str, updates: Dict[str, Any]) -> None:
        sb = await self._client()
        await sb.table("profiles").update(
            _serialize_doc(updates)
        ).eq("user_id", user_id).execute()

    # ------------------------------------------------------------------ #
    # WORDS
    # ------------------------------------------------------------------ #
    async def get_word(self, word_id: str) -> Optional[Dict[str, Any]]:
        sb = await self._client()
        r = await sb.table("words").select("*").eq(
            "id", word_id
        ).maybe_single().execute()
        return _normalize_doc(r.data if r is not None else None)

    async def get_word_by_headword(self, headword: str) -> Optional[Dict[str, Any]]:
        sb = await self._client()
        r = await sb.table("words").select("*").eq(
            "headword", headword
        ).maybe_single().execute()
        return _normalize_doc(r.data if r is not None else None)

    async def get_word_by_canonical_or_headword(
        self, canonical_key: str, norm: str
    ) -> Optional[Dict[str, Any]]:
        sb = await self._client()
        r = await sb.table("words").select("id").or_(
            f"canonical_key.eq.{pgrst_quote(canonical_key)},headword.eq.{pgrst_quote(norm)}"
        ).limit(1).execute()
        docs = r.data or []
        return _normalize_doc(docs[0]) if docs else None

    async def word_exists(self, word_id: str) -> bool:
        sb = await self._client()
        r = await sb.table("words").select("id").eq(
            "id", word_id
        ).maybe_single().execute()
        return r is not None and r.data is not None

    async def list_words(
        self,
        search: Optional[str],
        topic: Optional[str],
        cefr: Optional[str],
        exam: Optional[str],
        offset: int,
        limit: int,
    ) -> Tuple[int, List[Dict[str, Any]]]:
        sb = await self._client()
        q = sb.table("words").select("*", count="exact").eq("status", "PUBLISHED")
        term = postgrest_search_term(search)
        if term:
            q = q.or_(
                f"headword.ilike.%{term}%,"
                f"simple_definition.ilike.%{term}%"
            )
        if topic:
            q = q.eq("topic", topic)
        if cefr:
            q = q.eq("cefr", cefr)
        if exam:
            q = q.contains("exam_relevance", [exam])
        end = offset + limit - 1
        r = await q.order("headword").range(offset, end).execute()
        return (r.count or 0), _normalize_docs(r.data or [])

    # An IN filter travels in the request URL and a response is capped at PostgREST's max-rows (often
    # 1000): a long list (the admin view of 1,152 Track B words) is asked for in chunks.
    IN_CHUNK = 150

    async def _words_in(self, column: str, values: List[str]) -> List[Dict[str, Any]]:
        values = list(dict.fromkeys(v for v in values if v))
        if not values:
            return []
        sb = await self._client()
        out: List[Dict[str, Any]] = []
        for i in range(0, len(values), self.IN_CHUNK):
            r = await sb.table("words").select("*").in_(column, values[i:i + self.IN_CHUNK]).execute()
            out += r.data or []
        return _normalize_docs(out)

    async def find_words_by_ids(self, ids: List[str]) -> List[Dict[str, Any]]:
        return await self._words_in("id", ids)

    async def find_words_by_headwords(self, headwords: List[str]) -> List[Dict[str, Any]]:
        return await self._words_in("headword", headwords)

    async def find_published_words_by_exam(self, exam_slug: str) -> List[Dict[str, Any]]:
        sb = await self._client()
        r = await sb.table("words").select("*").eq(
            "status", "PUBLISHED"
        ).contains("exam_relevance", [exam_slug]).execute()
        return _normalize_docs(r.data or [])

    async def find_published_words_by_exam_ids(self, exam_slug: str) -> List[str]:
        sb = await self._client()
        r = await sb.table("words").select("id").eq(
            "status", "PUBLISHED"
        ).contains("exam_relevance", [exam_slug]).execute()
        return [d["id"] for d in (r.data or [])]

    async def find_published_words_by_topic_ids(self, topic: str) -> List[str]:
        sb = await self._client()
        r = await sb.table("words").select("id").eq(
            "status", "PUBLISHED"
        ).eq("topic", topic).execute()
        return [d["id"] for d in (r.data or [])]

    async def count_words_by_topic(self, topic: str) -> int:
        sb = await self._client()
        r = await sb.table("words").select(
            "id", count="exact"
        ).eq("status", "PUBLISHED").eq("topic", topic).execute()
        return r.count or 0

    async def count_words_by_exam(self, exam_slug: str) -> int:
        sb = await self._client()
        r = await sb.table("words").select(
            "id", count="exact"
        ).eq("status", "PUBLISHED").contains("exam_relevance", [exam_slug]).execute()
        return r.count or 0

    async def find_published_words(self) -> List[Dict[str, Any]]:
        """All published words with a 60-second in-process TTL cache."""
        global _words_cache, _words_cache_ts
        now = time.monotonic()
        if (
            _words_cache is not None
            and _words_cache_ts is not None
            and (now - _words_cache_ts) < _WORDS_CACHE_TTL
        ):
            return _words_cache
        # paged: with the Track B collections published there are more than max-rows (1,000) published
        # words, and a single request would silently return only the first page
        _words_cache = _normalize_docs(await self._paged_words("*", status="PUBLISHED"))
        _words_cache_ts = now
        return _words_cache

    async def find_words_for_mission(
        self,
        seen_ids: Set[str],
        exam_slug: Optional[str],
    ) -> List[Dict[str, Any]]:
        """Use cached published words + Python-side filter to avoid $nin URL limits."""
        all_published = await self.find_published_words()
        candidates = [w for w in all_published if w["id"] not in seen_ids]
        if exam_slug:
            exam_candidates = [
                w for w in candidates
                if exam_slug in (w.get("exam_relevance") or [])
            ]
            if exam_candidates:
                return exam_candidates
        return candidates

    async def upsert_word(self, word_id: str, doc: Dict[str, Any]) -> None:
        sb = await self._client()
        clean = _serialize_doc({**doc, "id": word_id})
        # Remove None values that violate NOT NULL constraints with defaults
        # (Supabase upsert will use column defaults for absent fields)
        await sb.table("words").upsert(clean, on_conflict="id").execute()

    # ------------------------------------------------------------------ #
    # AI generation jobs (proposed migration 027; see generation_job_store.py)
    # ------------------------------------------------------------------ #
    @staticmethod
    def _ai_job_error(e: Exception) -> Exception:
        from generation_job_store import DuplicateActive, JobStoreUnavailable
        code = str(getattr(e, "code", "") or "")
        text = f"{code} {e}"
        if code in ("PGRST202", "PGRST205", "42883", "42P01") or "ai_job_" in text and "not find" in text:
            return JobStoreUnavailable("migration 027 (ai_generation_jobs) is not applied")
        if code == "23505" and "one_active_per_settings" in text:
            return DuplicateActive()
        return e

    async def ai_state_rpc(self, fn: str, args: Dict[str, Any]):
        """Durable AI operational state (proposed migration 029): one SECURITY DEFINER function per call.
        Errors are classified by ai/state_backend.classify (conflict, invalid input, unavailable)."""
        # API functions only: never an internal ai__ helper (the database refuses those to service_role as well)
        if not fn.startswith("ai_") or fn.startswith("ai__") or not fn.replace("_", "").isalnum():
            raise ValueError("not an AI state function")
        sb = await self._client()
        r = await sb.rpc(fn, args).execute()
        return r.data

    async def _ai_job_rpc(self, fn: str, args: Dict[str, Any]):
        sb = await self._client()
        try:
            r = await sb.rpc(fn, args).execute()
        except Exception as e:  # postgrest APIError
            raise self._ai_job_error(e) from e
        return r.data

    async def ai_job_get(self, job_id: str):
        rows = await self._ai_job_rpc("ai_job_get", {"p_id": job_id}) or []
        return (rows[0]["o_job"], int(rows[0]["o_version"])) if rows else None

    async def ai_job_status(self, job_id: str):
        rows = await self._ai_job_rpc("ai_job_status", {"p_id": job_id}) or []
        if not rows:
            return None
        r = rows[0]
        return {"status": r["o_status"], "worker_id": r["o_worker_id"], "version": int(r["o_version"]),
                "lease_expires_at": r.get("o_lease_expires_at")}

    async def ai_job_cas(self, job_id: str, version: int, job: Dict[str, Any]):
        rows = await self._ai_job_rpc("ai_job_cas", {"p_id": job_id, "p_expected_version": int(version),
                                                     "p_job": json.loads(json.dumps(job, default=str))}) or []
        return (rows[0]["o_job"], int(rows[0]["o_version"])) if rows else None

    async def ai_job_create(self, job: Dict[str, Any]):
        rows = await self._ai_job_rpc("ai_job_create", {"p_job": json.loads(json.dumps(job, default=str))}) or []
        if not rows:
            raise RuntimeError("ai_job_create returned no row")
        r = rows[0]
        return r["o_job"], int(r["o_version"]), bool(r["o_created"])

    async def ai_job_list(self, limit: int = 100, active_only: bool = False):
        rows = await self._ai_job_rpc("ai_job_list", {"p_limit": int(limit), "p_active_only": bool(active_only)}) or []
        return [r["o_job"] for r in rows]

    async def ai_job_import(self, job: Dict[str, Any]) -> bool:
        return bool(await self._ai_job_rpc("ai_job_import", {"p_job": json.loads(json.dumps(job, default=str))}))

    async def insert_word_if_absent(self, word_id: str, doc: Dict[str, Any]) -> bool:
        """Plain INSERT: never touches an existing row. A unique violation (same id, or
        same canonical_key under another id) means the word already exists -> False."""
        sb = await self._client()
        clean = _serialize_doc({**doc, "id": word_id})
        try:
            await sb.table("words").insert(clean).execute()
        except Exception as e:  # postgrest APIError
            if str(getattr(e, "code", "") or "") == "23505" or "23505" in str(e):
                return False
            raise
        return True

    async def update_word(self, word_id: str, updates: Dict[str, Any]) -> None:
        sb = await self._client()
        await sb.table("words").update(
            _serialize_doc(updates)
        ).eq("id", word_id).execute()

    # PostgREST returns at most `max-rows` (1,000 on Supabase) per request and truncates
    # silently. Word-index reads feed duplicate detection, so a truncated read would let
    # an existing word look new (and be overwritten by upsert_word). Fetch in pages.
    #
    # Keyset pagination (id > last id, ordered by id) that stops only on an EMPTY page: it
    # assumes nothing about the server's page size (a project max-rows of 500 or 1,000 both
    # work), and rows inserted or deleted while reading cannot shift later pages.
    WORDS_PAGE = 1000
    WORDS_MAX_ROWS = 1_000_000

    async def _paged_words(self, columns: str, status: Optional[str] = None) -> List[Dict[str, Any]]:
        sb = await self._client()
        cols = columns if columns == "*" or "id" in columns.split(",") else "id," + columns
        out: List[Dict[str, Any]] = []
        last: Optional[str] = None
        while len(out) < self.WORDS_MAX_ROWS:
            q = sb.table("words").select(cols).order("id")
            if status:
                q = q.eq("status", status)
            if last is not None:
                q = q.gt("id", last)
            r = await q.limit(self.WORDS_PAGE).execute()
            rows = r.data or []
            if not rows:
                return out
            nxt = rows[-1].get("id")
            if nxt is None or nxt == last:      # equality only: DB collation order != Python's
                raise RuntimeError("word index pagination did not advance")   # never a silent partial read
            out.extend(rows)
            last = nxt
        raise RuntimeError(f"word index exceeds {self.WORDS_MAX_ROWS} rows")

    async def load_all_words_minimal(self) -> List[Dict[str, Any]]:
        return await self._paged_words("id,headword")

    async def load_words_lexical_index(self) -> List[Dict[str, Any]]:
        """id, headword, part_of_speech, cefr for every word (duplicate checks and
        relevant exclusion lists for AI generation). Paged like load_all_words_minimal."""
        return await self._paged_words("id,headword,part_of_speech,cefr")

    async def load_all_word_ids(self) -> Set[str]:
        """Paged bulk read — avoids N individual HTTP round-trips."""
        rows = await self._paged_words("id")
        return {row["id"] for row in rows if row.get("id")}

    async def load_all_words_full(self) -> List[Dict[str, Any]]:
        sb = await self._client()
        r = await sb.table("words").select("*").execute()
        return _normalize_docs(r.data or [])

    # ------------------------------------------------------------------ #
    # GRAPH BATCH  (single query instead of N individual lookups)
    # ------------------------------------------------------------------ #
    async def load_words_for_graph_batch(
        self,
        ref_ids: List[str],
        hw_keys: List[str],
        headwords_lower: List[str],
    ) -> Dict[str, Dict[str, Any]]:
        if not ref_ids and not hw_keys and not headwords_lower:
            return {}
        sb = await self._client()

        # Build PostgREST OR filter string
        parts = []
        if ref_ids:
            parts.append("id.in.({})".format(",".join(pgrst_quote(x) for x in ref_ids)))
        if hw_keys:
            parts.append("canonical_key.in.({})".format(",".join(pgrst_quote(x) for x in hw_keys)))
        if headwords_lower:
            parts.append("headword.in.({})".format(",".join(pgrst_quote(x) for x in headwords_lower)))

        or_str = ",".join(parts)
        r = await sb.table("words").select(
            "id,headword,cefr,simple_definition,canonical_key"
        ).eq("status", "PUBLISHED").or_(or_str).execute()

        ref_id_set = set(ref_ids)
        hw_key_set = set(hw_keys)
        headword_set = set(headwords_lower)
        result: Dict[str, Dict[str, Any]] = {}
        for w in (r.data or []):
            if w.get("id") in ref_id_set:
                result[f"ref:{w['id']}"] = w
            canonical = normalize_headword(w.get("headword", ""))
            if canonical in hw_key_set:
                result[f"hw_key:{canonical}"] = w
            if w.get("headword", "").lower() in headword_set:
                result[f"hw:{w['headword'].lower()}"] = w
        return result

    async def find_words_with_relation_headword(
        self, canonical_key: str
    ) -> List[Dict[str, Any]]:
        """Use the find_words_with_relation_headword RPC for JSONB search.

        No migration in this repository defines that function (it may exist only on
        databases where it was created by hand). Where it is missing (PostgREST PGRST202),
        fall back to one JSONB containment query per relation field, so importing words
        never fails on a database built from the migrations (found by the 7.1 e2e stack)."""
        sb = await self._client()
        if not getattr(self, "_no_relation_rpc", False):
            try:
                r = await sb.rpc(
                    "find_words_with_relation_headword",
                    {"p_headword": canonical_key},
                ).execute()
                return _normalize_docs(r.data or [])
            except Exception as e:
                if "PGRST202" not in str(e):
                    raise
                self._no_relation_rpc = True
        from vocab_schema import WORD_RELATION_FIELDS
        seen: Dict[str, Dict[str, Any]] = {}
        for field in WORD_RELATION_FIELDS:
            r = await sb.table("words").select("*").filter(
                "relations", "cs", json.dumps({field: [{"headword": canonical_key}]})).execute()
            for d in r.data or []:
                seen.setdefault(d["id"], d)
        return _normalize_docs(list(seen.values()))

    async def find_words_needing_lifecycle(self) -> List[Dict[str, Any]]:
        sb = await self._client()
        r = await sb.table("words").select("*").neq("lifecycle_version", 1).execute()
        return _normalize_docs(r.data or [])

    # ------------------------------------------------------------------ #
    # SAVED WORDS
    # ------------------------------------------------------------------ #
    async def get_saved_word_ids(self, user_id: str) -> Set[str]:
        sb = await self._client()
        r = await sb.table("saved_words").select("word_id").eq(
            "user_id", user_id
        ).execute()
        return {d["word_id"] for d in (r.data or [])}

    async def get_saved_words_sorted(self, user_id: str) -> List[str]:
        sb = await self._client()
        r = await sb.table("saved_words").select("word_id").eq(
            "user_id", user_id
        ).order("created_at", desc=True).execute()
        return [d["word_id"] for d in (r.data or [])]

    async def find_saved_word(
        self, user_id: str, word_id: str
    ) -> Optional[Dict[str, Any]]:
        sb = await self._client()
        r = await sb.table("saved_words").select("*").eq(
            "user_id", user_id
        ).eq("word_id", word_id).maybe_single().execute()
        return _normalize_doc(r.data if r is not None else None)

    async def save_word(self, user_id: str, word_id: str) -> None:
        sb = await self._client()
        await sb.table("saved_words").upsert(
            {"user_id": user_id, "word_id": word_id,
             "created_at": _now().isoformat()},
            on_conflict="user_id,word_id",
        ).execute()

    async def unsave_word(self, user_id: str, word_id: str) -> None:
        sb = await self._client()
        await sb.table("saved_words").delete().eq(
            "user_id", user_id
        ).eq("word_id", word_id).execute()

    # ------------------------------------------------------------------ #
    # PROGRESS
    # ------------------------------------------------------------------ #
    async def get_word_progress(
        self, user_id: str, word_id: str
    ) -> Optional[Dict[str, Any]]:
        sb = await self._client()
        r = await sb.table("user_word_progress").select("*").eq(
            "user_id", user_id
        ).eq("word_id", word_id).maybe_single().execute()
        return _normalize_doc(r.data if r is not None else None)

    # PostgREST returns at most `max-rows` rows (1,000 on Supabase) per request and
    # truncates silently, so reads that must see every row are fetched in pages,
    # ordered by word_id so pages never overlap or skip.
    PROGRESS_PAGE = 1000
    PROGRESS_MAX_ROWS = 200_000

    async def _paged_progress(self, build) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        start = 0
        while start < self.PROGRESS_MAX_ROWS:
            r = await build().order("word_id").range(start, start + self.PROGRESS_PAGE - 1).execute()
            rows = r.data or []
            out.extend(rows)
            if len(rows) < self.PROGRESS_PAGE:
                break
            start += self.PROGRESS_PAGE
        return _normalize_docs(out)

    async def get_all_progress(self, user_id: str) -> List[Dict[str, Any]]:
        sb = await self._client()
        return await self._paged_progress(
            lambda: sb.table("user_word_progress").select("*").eq("user_id", user_id))

    async def get_progress_by_statuses(
        self, user_id: str, statuses: List[str]
    ) -> List[Dict[str, Any]]:
        sb = await self._client()
        return await self._paged_progress(
            lambda: sb.table("user_word_progress").select("*").eq("user_id", user_id).in_("status", statuses))

    # Content status changes and their audit rows in one transaction (migration 018).
    CONTENT_AUDIT_SQL = True

    async def set_word_status(self, word_id: str, to_status: str, actor: str, reason: Optional[str],
                              details: Dict[str, Any], expected_status: Optional[str] = None) -> Dict[str, Any]:
        sb = await self._client()
        r = await sb.rpc("set_word_status", {
            "p_word_id": word_id, "p_to_status": to_status, "p_actor": actor, "p_reason": reason,
            "p_details": json.loads(json.dumps(details or {}, default=str)),
            "p_expected_status": expected_status}).execute()
        return _rpc_object(r, "set_word_status")

    async def add_content_audit(self, subject_id: str, action: str, actor: str, reason: Optional[str],
                                details: Dict[str, Any]) -> None:
        sb = await self._client()
        await sb.table("content_audit_log").insert({
            "word_id": subject_id, "action": action, "actor": actor, "reason": (reason or None) and reason[:500],
            "details": json.loads(json.dumps(details or {}, default=str))}).execute()

    async def update_article(self, article_id: str, updates: Dict[str, Any]) -> None:
        sb = await self._client()
        await sb.table("articles").update(_serialize_doc(updates)).eq("id", article_id).execute()

    async def set_article_status(self, article_id: str, to_status: str, actor: str, reason: Optional[str],
                                 details: Dict[str, Any], expected_status: Optional[str] = None) -> Dict[str, Any]:
        sb = await self._client()
        r = await sb.rpc("set_article_status", {
            "p_article_id": article_id, "p_to_status": to_status, "p_actor": actor, "p_reason": reason,
            "p_details": json.loads(json.dumps(details or {}, default=str)),
            "p_expected_status": expected_status}).execute()
        return _rpc_object(r, "set_article_status")

    async def get_content_audit(self, word_id: str, limit: int = 50) -> Optional[List[Dict[str, Any]]]:
        sb = await self._client()
        r = await sb.table("content_audit_log").select("*").eq("word_id", word_id).order(
            "created_at", desc=True).limit(max(1, min(int(limit), 200))).execute()
        return _normalize_docs(r.data or [])

    # Learning paths (migration 022) ------------------------------------------
    LEARNING_PATHS_SQL = True

    async def create_learning_path(self, user_id: str, path_id: str, request_id: Optional[str],
                                   doc: Dict[str, Any]) -> Dict[str, Any]:
        sb = await self._client()
        r = await sb.rpc("create_learning_path", {
            "p_user_id": user_id, "p_path_id": path_id, "p_request_id": request_id or None,
            "p_goal": doc["goal"], "p_title": doc["title"], "p_description": doc.get("description") or "",
            "p_level": doc.get("level"), "p_stages": json.loads(json.dumps(doc["stages"], default=str)),
            "p_generator": doc.get("generator") or "rules",
            "p_personalization": [str(x)[:300] for x in (doc.get("personalization") or [])][:8]}).execute()
        return _rpc_object(r, "create_learning_path")

    async def list_learning_paths(self, user_id: str) -> List[Dict[str, Any]]:
        sb = await self._client()
        r = await sb.table("learning_paths").select("*").eq("user_id", user_id).order(
            "updated_at", desc=True).limit(50).execute()
        return _normalize_docs(r.data or [])

    async def get_learning_path(self, user_id: str, path_id: str) -> Optional[Dict[str, Any]]:
        sb = await self._client()
        r = await sb.table("learning_paths").select("*").eq("user_id", user_id).eq("id", path_id).limit(1).execute()
        rows = _normalize_docs(r.data or [])
        return rows[0] if rows else None

    async def set_learning_path_status(self, user_id: str, path_id: str, to_status: str,
                                       expected_status: Optional[str] = None) -> Dict[str, Any]:
        sb = await self._client()
        r = await sb.rpc("set_learning_path_status", {
            "p_user_id": user_id, "p_path_id": path_id, "p_to_status": to_status,
            "p_expected_status": expected_status}).execute()
        return _rpc_object(r, "set_learning_path_status")

    async def update_learning_path_stages(self, user_id: str, path_id: str, stages: List[Dict[str, Any]],
                                          expected_revision: int) -> bool:
        sb = await self._client()
        r = await sb.table("learning_paths").update({
            "stages": json.loads(json.dumps(stages, default=str)), "revision": int(expected_revision) + 1,
            "updated_at": datetime.now(timezone.utc).isoformat()}).eq("user_id", user_id).eq(
            "id", path_id).eq("revision", int(expected_revision)).execute()
        return bool(r.data)

    # Scenarios (migration 022) ------------------------------------------------
    SCENARIOS_SQL = True

    async def list_scenarios(self, status: Optional[str] = None) -> List[Dict[str, Any]]:
        sb = await self._client()
        q = sb.table("scenarios").select("*")
        if status:
            q = q.eq("status", status)
        r = await q.order("level").limit(2000).execute()   # the library holds 250+ records
        return _normalize_docs(r.data or [])

    async def get_scenario(self, scenario_id: str) -> Optional[Dict[str, Any]]:
        sb = await self._client()
        r = await sb.table("scenarios").select("*").eq("id", scenario_id).limit(1).execute()
        rows = _normalize_docs(r.data or [])
        return rows[0] if rows else None

    async def insert_scenario(self, doc: Dict[str, Any]) -> bool:
        sb = await self._client()
        r = await sb.table("scenarios").upsert(_serialize_doc(doc), on_conflict="id",
                                               ignore_duplicates=True).execute()
        return bool(r.data)

    async def update_scenario(self, scenario_id: str, updates: Dict[str, Any]) -> None:
        sb = await self._client()
        await sb.table("scenarios").update(_serialize_doc(updates)).eq("id", scenario_id).execute()

    async def set_scenario_status(self, scenario_id: str, to_status: str, actor: str, reason: Optional[str],
                                  details: Dict[str, Any], expected_status: Optional[str] = None) -> Dict[str, Any]:
        sb = await self._client()
        r = await sb.rpc("set_scenario_status", {
            "p_scenario_id": scenario_id, "p_to_status": to_status, "p_actor": actor, "p_reason": reason,
            "p_details": json.loads(json.dumps(details or {}, default=str)),
            "p_expected_status": expected_status}).execute()
        return _rpc_object(r, "set_scenario_status")

    # Listening exercises and pronunciation drills (migration 030) --------------
    CONTENT_V2_SQL = True
    _V2_TABLE = {"listening": "listening_exercises", "drills": "pronunciation_drills"}
    _V2_RPC = {"listening": "set_listening_status", "drills": "set_drill_status"}

    def _v2_table(self, kind: str) -> str:
        if kind not in self._V2_TABLE:
            raise ValueError("unknown content kind")
        return self._V2_TABLE[kind]

    async def list_content_v2(self, kind: str, status: Optional[str] = None) -> List[Dict[str, Any]]:
        """Every row (paged: PostgREST caps a response at its max-rows setting, often 1000)."""
        sb = await self._client()
        out: List[Dict[str, Any]] = []
        page = 1000
        for start in range(0, 20000, page):
            q = sb.table(self._v2_table(kind)).select("*")
            if status:
                q = q.eq("status", status)
            r = await q.order("id").range(start, start + page - 1).execute()
            rows = r.data or []
            out += rows
            if len(rows) < page:
                break
        return _normalize_docs(out)

    async def get_content_v2(self, kind: str, item_id: str) -> Optional[Dict[str, Any]]:
        sb = await self._client()
        r = await sb.table(self._v2_table(kind)).select("*").eq("id", item_id).limit(1).execute()
        rows = _normalize_docs(r.data or [])
        return rows[0] if rows else None

    async def update_content_v2(self, kind: str, item_id: str, updates: Dict[str, Any]) -> None:
        sb = await self._client()
        await sb.table(self._v2_table(kind)).update(_serialize_doc(updates)).eq("id", item_id).execute()

    async def set_content_v2_status(self, kind: str, item_id: str, to_status: str, actor: str, reason: Optional[str],
                                    details: Dict[str, Any], expected_status: Optional[str] = None) -> Dict[str, Any]:
        sb = await self._client()
        fn = self._V2_RPC[kind] if kind in self._V2_RPC else None
        if not fn:
            raise ValueError("unknown content kind")
        r = await sb.rpc(fn, {"p_id": item_id, "p_to_status": to_status, "p_actor": actor, "p_reason": reason,
                              "p_details": json.loads(json.dumps(details or {}, default=str)),
                              "p_expected_status": expected_status}).execute()
        return _rpc_object(r, fn)

    # Confused-word comparisons (migration 023) ---------------------------------
    COMPARISONS_SQL = True

    async def list_comparisons(self, status: Optional[str] = None) -> List[Dict[str, Any]]:
        sb = await self._client()
        q = sb.table("word_comparisons").select("*")
        if status:
            q = q.eq("status", status)
        r = await q.order("level").limit(2000).execute()   # the library holds 250+ records
        return _normalize_docs(r.data or [])

    async def get_comparison(self, comparison_id: str) -> Optional[Dict[str, Any]]:
        sb = await self._client()
        r = await sb.table("word_comparisons").select("*").eq("id", comparison_id).limit(1).execute()
        rows = _normalize_docs(r.data or [])
        return rows[0] if rows else None

    async def insert_comparison(self, doc: Dict[str, Any]) -> bool:
        sb = await self._client()
        r = await sb.table("word_comparisons").upsert(_serialize_doc(doc), on_conflict="id",
                                                      ignore_duplicates=True).execute()
        return bool(r.data)

    async def update_comparison(self, comparison_id: str, updates: Dict[str, Any]) -> None:
        sb = await self._client()
        await sb.table("word_comparisons").update(_serialize_doc(updates)).eq("id", comparison_id).execute()

    async def set_comparison_status(self, comparison_id: str, to_status: str, actor: str, reason: Optional[str],
                                    details: Dict[str, Any], expected_status: Optional[str] = None) -> Dict[str, Any]:
        sb = await self._client()
        r = await sb.rpc("set_comparison_status", {
            "p_comparison_id": comparison_id, "p_to_status": to_status, "p_actor": actor, "p_reason": reason,
            "p_details": json.loads(json.dumps(details or {}, default=str)),
            "p_expected_status": expected_status}).execute()
        return _rpc_object(r, "set_comparison_status")

    # Editorial pre-reviews (migration 024) ------------------------------------
    CONTENT_PREREVIEW_SQL = True

    async def save_prereview(self, doc: Dict[str, Any]) -> bool:
        sb = await self._client()
        row = {k: doc[k] for k in ("subject", "content_hash", "prompt_version", "outcome", "provider", "model",
                                   "created_by") if k in doc}
        row["result"] = json.loads(json.dumps(doc.get("result") or {}, default=str))
        r = await sb.table("content_prereviews").upsert(
            row, on_conflict="subject,content_hash,prompt_version", ignore_duplicates=True).execute()
        return bool(r.data)

    async def get_prereviews(self, subject: str, limit: int = 10) -> List[Dict[str, Any]]:
        sb = await self._client()
        r = await sb.table("content_prereviews").select("*").eq("subject", subject).order(
            "created_at", desc=True).limit(max(1, min(int(limit), 50))).execute()
        return _normalize_docs(r.data or [])

    async def list_prereviews(self, kind: Optional[str] = None, outcome: Optional[str] = None,
                              limit: int = 200) -> List[Dict[str, Any]]:
        sb = await self._client()
        q = sb.table("content_prereviews").select("id,subject,content_hash,prompt_version,outcome,provider,model,"
                                                  "created_by,created_at,result")
        if kind:
            q = q.like("subject", f"{kind}:%")
        if outcome:
            q = q.eq("outcome", outcome)
        r = await q.order("created_at", desc=True).limit(max(1, min(int(limit), 1000))).execute()
        return _normalize_docs(r.data or [])

    # Smart Review queue in SQL (migration 017): bounded, ordered by FSRS retrievability.
    REVIEW_QUEUE_SQL = True

    async def review_queue(self, user_id: str, now: datetime, limit: int, offset: int,
                           maintenance_cap: int) -> List[Dict[str, Any]]:
        sb = await self._client()
        r = await sb.rpc("review_queue", {
            "p_user_id": user_id, "p_now": now.isoformat(), "p_limit": int(limit),
            "p_offset": int(offset), "p_maintenance_cap": int(maintenance_cap)}).execute()
        return _normalize_docs(r.data or [])

    async def review_counts(self, user_id: str, now: datetime) -> Dict[str, int]:
        sb = await self._client()
        r = await sb.rpc("review_counts", {"p_user_id": user_id, "p_now": now.isoformat()}).execute()
        return _rpc_object(r, "review_counts")

    async def find_progress_by_words(
        self, user_id: str, word_ids: List[str]
    ) -> List[Dict[str, Any]]:
        if not word_ids:
            return []
        sb = await self._client()
        r = await sb.table("user_word_progress").select("*").eq(
            "user_id", user_id
        ).in_("word_id", word_ids).execute()
        return _normalize_docs(r.data or [])

    async def upsert_word_progress(
        self, user_id: str, word_id: str, doc: Dict[str, Any]
    ) -> None:
        sb = await self._client()
        clean = _serialize_doc(doc)
        # Ensure identity fields are present for the ON CONFLICT clause
        clean["user_id"] = user_id
        clean["word_id"] = word_id
        # Remove BIGSERIAL 'id' — never set it on upsert
        clean.pop("id", None)
        await sb.table("user_word_progress").upsert(
            clean, on_conflict="user_id,word_id"
        ).execute()

    # ------------------------------------------------------------------ #
    # DOMAIN: DAILY NEW-WORD ALLOWANCE (atomic in PostgreSQL, migration 012)
    # ------------------------------------------------------------------ #
    ATOMIC_NEW_WORDS = True

    async def start_new_word(
        self, user_id: str, word_id: str, learning_day: Any, daily_limit: Optional[int],
        progress_doc: Dict[str, Any], answer_props: Dict[str, Any], attempt_id: Optional[str],
    ) -> Dict[str, Any]:
        """public.start_new_word: one RPC = one transaction (allowance check, progress
        row and answer event together, under a per-user advisory lock). Errors are
        raised to the caller, which refuses the answer; nothing is retried here."""
        sb = await self._client()
        r = await sb.rpc("start_new_word", start_new_word_params(
            user_id, word_id, learning_day, daily_limit, progress_doc, answer_props, attempt_id)).execute()
        return _rpc_object(r, "start_new_word")

    # Every scored answer and its XP in one transaction; one plan per learning day (013).
    ATOMIC_ANSWERS = True
    ATOMIC_PLANS = True

    async def record_answer(
        self, user_id: str, word_id: str, attempt_id: Optional[str], learning_day: Any,
        daily_limit: Optional[int], expected_times_seen: Optional[int], progress_doc: Dict[str, Any],
        answer_props: Dict[str, Any], xp_gain: int, just_mastered: bool,
    ) -> Dict[str, Any]:
        sb = await self._client()
        r = await sb.rpc("record_answer", record_answer_params(
            user_id, word_id, attempt_id, learning_day, daily_limit, expected_times_seen,
            progress_doc, answer_props, xp_gain, just_mastered)).execute()
        return _rpc_object(r, "record_answer")

    async def get_or_create_daily_plan(self, user_id: str, plan_date: Any, plan: Dict[str, Any]) -> Dict[str, Any]:
        sb = await self._client()
        r = await sb.rpc("get_or_create_daily_plan", daily_plan_params(user_id, plan_date, plan)).execute()
        return _rpc_object(r, "get_or_create_daily_plan")

    # Session completion once per (user, session id), in one transaction (014).
    ATOMIC_COMPLETION = True

    # Entitlements (016).
    ENTITLEMENT_GRANTS = True
    # Admin 2.0 admin_action_log and admin_step_up_grants (proposed migration 045): admin_store.SupabaseAdminStore
    ADMIN_V2_SQL = True

    async def admin_grant_entitlement(self, user_id, admin_id, days, reason):
        sb = await self._client()
        r = await sb.rpc("admin_grant_entitlement", {"p_user_id": user_id, "p_admin_id": admin_id,
                                                      "p_days": int(days), "p_reason": reason}).execute()
        return _rpc_object(r, "admin_grant_entitlement")

    async def admin_revoke_entitlement(self, user_id, admin_id, reason):
        sb = await self._client()
        r = await sb.rpc("admin_revoke_entitlement", {"p_user_id": user_id, "p_admin_id": admin_id,
                                                       "p_reason": reason}).execute()
        return _rpc_object(r, "admin_revoke_entitlement")

    async def apply_provider_entitlement(self, user_id, provider, event_id, event_type, active, expires_at, reference):
        sb = await self._client()
        r = await sb.rpc("apply_provider_entitlement", {
            "p_user_id": user_id, "p_provider": provider, "p_event_id": event_id, "p_event_type": event_type,
            "p_active": bool(active), "p_expires_at": _day(expires_at) if expires_at else None,
            "p_reference": reference}).execute()
        return _rpc_object(r, "apply_provider_entitlement")

    async def get_entitlement_history(self, user_id):
        sb = await self._client()
        g = await sb.table("entitlement_grants").select("*").eq("user_id", user_id).order(
            "created_at", desc=True).limit(50).execute()
        a = await sb.table("entitlement_audit_log").select("*").eq("user_id", user_id).order(
            "created_at", desc=True).limit(100).execute()
        return {"grants": g.data or [], "audit": a.data or []}

    # Resumable sessions (015).
    ATOMIC_SESSIONS = True

    async def create_learning_session(self, user_id, session_id, idempotency_key, source, ref, mode, plan_date,
                                      learning_day, timezone_label, questions):
        sb = await self._client()
        r = await sb.rpc("create_learning_session", create_learning_session_params(
            user_id, session_id, idempotency_key, source, ref, mode, plan_date, learning_day,
            timezone_label, questions)).execute()
        return _rpc_object(r, "create_learning_session")

    async def record_session_answer(self, user_id, session_id, position, word_id, attempt_id, learning_day,
                                    daily_limit, expected_times_seen, progress_doc, answer_props, xp_gain,
                                    just_mastered):
        sb = await self._client()
        r = await sb.rpc("record_session_answer", record_session_answer_params(
            user_id, session_id, position, word_id, attempt_id, learning_day, daily_limit, expected_times_seen,
            progress_doc, answer_props, xp_gain, just_mastered)).execute()
        return _rpc_object(r, "record_session_answer")

    async def skip_session_item(self, user_id, session_id, position):
        sb = await self._client()
        r = await sb.rpc("skip_session_item", {"p_user_id": user_id, "p_session_id": session_id,
                                               "p_position": int(position)}).execute()
        return _rpc_object(r, "skip_session_item")

    async def abandon_learning_session(self, user_id, session_id, expected_revision):
        sb = await self._client()
        r = await sb.rpc("abandon_learning_session", {
            "p_user_id": user_id, "p_session_id": session_id,
            "p_expected_revision": None if expected_revision is None else int(expected_revision)}).execute()
        return _rpc_object(r, "abandon_learning_session")

    async def complete_learning_session(self, user_id, session_id, learning_day, counted, answered, correct,
                                        duration_ms, source, result):
        sb = await self._client()
        r = await sb.rpc("complete_learning_session", complete_session_params(
            user_id, session_id, learning_day, counted, answered, correct, duration_ms, source, result)).execute()
        return _rpc_object(r, "complete_learning_session")

    async def touch_learning_session(self, user_id, session_id):
        sb = await self._client()
        r = await sb.rpc("touch_learning_session", {"p_user_id": user_id, "p_session_id": session_id}).execute()
        return _rpc_object(r, "touch_learning_session")

    async def get_learning_session(self, user_id, session_id):
        sb = await self._client()
        r = await sb.table("learning_sessions").select("*").eq("user_id", user_id).eq(
            "session_id", session_id).limit(1).execute()
        rows = r.data or []
        return rows[0] if rows else None

    async def find_learning_session_by_request(self, user_id, request_id):
        sb = await self._client()
        r = await sb.table("learning_sessions").select("*").eq("user_id", user_id).eq(
            "idempotency_key", request_id).limit(1).execute()
        rows = r.data or []
        return rows[0] if rows else None

    async def get_active_learning_session(self, user_id):
        sb = await self._client()
        r = await sb.table("learning_sessions").select("*").eq("user_id", user_id).eq(
            "status", "active").gte("answered_count", 1).order("last_activity_at", desc=True).limit(1).execute()
        rows = r.data or []
        return rows[0] if rows else None

    async def complete_session(
        self, user_id: str, session_id: str, learning_day: Any, counted: bool, answered: int,
        correct: int, duration_ms: int, source: str, result: Dict[str, Any],
    ) -> Dict[str, Any]:
        sb = await self._client()
        r = await sb.rpc("complete_session", complete_session_params(
            user_id, session_id, learning_day, counted, answered, correct, duration_ms, source, result)).execute()
        return _rpc_object(r, "complete_session")

    # ------------------------------------------------------------------ #
    # DOMAIN: ATOMIC XP  (single RPC — prevents dual-write divergence)
    # ------------------------------------------------------------------ #
    async def increment_user_xp(self, user_id: str, amount: int) -> None:
        sb = await self._client()
        await sb.rpc(
            "increment_user_xp",
            {"p_user_id": user_id, "p_amount": amount},
        ).execute()

    async def award_xp_idempotent(
        self, user_id: str, amount: int, attempt_id: Optional[str]
    ) -> Dict[str, Any]:
        if not attempt_id:
            await self.increment_user_xp(user_id, amount)
            return {"ok": True, "xp_awarded": amount, "xp_gain": amount, "duplicate": False}
        sb = await self._client()
        try:
            r = await sb.rpc(
                "award_xp_idempotent",
                {"p_attempt_id": attempt_id, "p_user_id": user_id, "p_amount": amount},
            ).execute()
        except Exception as exc:
            code = getattr(exc, "code", None)
            msg = str(exc)
            if code == "22023" or "22023" in msg or "already bound to different user or amount" in msg:
                raise ValueError("attempt_id already bound to different user or amount") from exc
            raise
        data = r.data if r is not None else None
        if isinstance(data, list):
            data = data[0] if data else None
        if not isinstance(data, dict) or not data.get("ok"):
            raise RuntimeError("award_xp_idempotent returned no valid decision")
        return data

    # ------------------------------------------------------------------ #
    # DOMAIN: PRACTICE SESSION COMPLETION
    # ------------------------------------------------------------------ #
    async def complete_practice_session(
        self,
        user_id: str,
        streak: int,
        longest_streak: int,
        last_active_date: str,
        session_doc: Dict[str, Any],
    ) -> None:
        sb = await self._client()
        await sb.table("profiles").update({
            "streak": streak,
            "longest_streak": longest_streak,
            "last_active_date": last_active_date,
        }).eq("user_id", user_id).execute()
        await sb.table("users").update(
            {"streak": streak}
        ).eq("user_id", user_id).execute()
        clean = _serialize_doc(session_doc)
        clean.pop("id", None)
        await sb.table("study_sessions").insert(clean).execute()

    async def get_study_sessions(self, user_id: str) -> List[Dict[str, Any]]:
        sb = await self._client()
        r = await sb.table("study_sessions").select("*").eq(
            "user_id", user_id
        ).execute()
        return _normalize_docs(r.data or [])

    # ------------------------------------------------------------------ #
    # ANALYTICS
    # ------------------------------------------------------------------ #
    async def log_event(
        self, user_id: str, event: str, props: Dict[str, Any]
    ) -> None:
        try:
            sb = await self._client()
            await sb.table("analytics_events").insert({
                "user_id": user_id,
                "event": event,
                "props": props,
                "created_at": _now().isoformat(),
            }).execute()
        except Exception:
            pass

    async def get_answer_events_since(
        self, user_id: str, since: datetime
    ) -> List[Dict[str, Any]]:
        return await self.get_events_since(user_id, "answer_submitted", since)

    # PostgREST returns at most `max-rows` per request (1000 on Supabase by default), whatever
    # .limit() asks for, and without ORDER BY the rows it keeps are arbitrary. Events are read
    # in id order (BIGSERIAL), one keyset page at a time, so callers (learning day, new-word
    # allowance, duplicate-attempt checks, progress charts) see every event in the window.
    EVENTS_PAGE = 1000
    EVENTS_MAX_ROWS = 50_000

    async def get_events_since(
        self, user_id: str, event: str, since: datetime
    ) -> List[Dict[str, Any]]:
        sb = await self._client()
        out: List[Dict[str, Any]] = []
        last_id = None
        while len(out) < self.EVENTS_MAX_ROWS:
            q = sb.table("analytics_events").select("id,props,created_at").eq(
                "user_id", user_id
            ).eq("event", event).gte("created_at", since.isoformat())
            if last_id is not None:
                q = q.gt("id", last_id)
            r = await q.order("id").limit(self.EVENTS_PAGE).execute()
            rows = r.data or []
            out.extend(rows)
            if len(rows) < self.EVENTS_PAGE:
                break
            last_id = rows[-1]["id"]
        else:
            logging.getLogger("vocabist").warning("get_events_since: %s capped at %d rows", event, self.EVENTS_MAX_ROWS)
        return _normalize_docs(out)

    async def delete_user_account(self, user_id: str) -> Dict[str, int]:
        if not user_id or not isinstance(user_id, str):
            raise ValueError("user_id required")
        sb = await self._client()
        removed: Dict[str, int] = {}
        for table in self.USER_DATA_TABLES + ("users",):
            r = await sb.table(table).delete().eq("user_id", user_id).execute()
            removed[table] = len(r.data or [])
        return removed

    async def count_ai_coach_today(self, user_id: str, day_iso: Optional[str] = None) -> int:
        today = day_iso or _date.today().isoformat()
        sb = await self._client()
        r = await sb.table("ai_coach_usage").select(
            "id", count="exact"
        ).eq("user_id", user_id).eq("date", today).execute()
        return r.count or 0

    # ------------------------------------------------------------------ #
    # AI COACH
    # ------------------------------------------------------------------ #
    async def get_ai_coach_content(
        self, word_id: str
    ) -> Optional[Dict[str, Any]]:
        sb = await self._client()
        r = await sb.table("ai_coach_content").select("*").eq(
            "word_id", word_id
        ).maybe_single().execute()
        return _normalize_doc(r.data if r is not None else None)

    async def insert_ai_coach_content(self, doc: Dict[str, Any]) -> None:
        sb = await self._client()
        clean = _serialize_doc(doc)
        clean.pop("id", None)
        await sb.table("ai_coach_content").insert(clean).execute()

    async def insert_ai_coach_usage(self, doc: Dict[str, Any]) -> None:
        sb = await self._client()
        clean = _serialize_doc(doc)
        clean.pop("id", None)
        await sb.table("ai_coach_usage").insert(clean).execute()

    # ------------------------------------------------------------------ #
    # TTS CACHE — explicit BYTEA hex encoding for PostgREST JSON layer
    # ------------------------------------------------------------------ #
    async def tts_cache_exists(self, key: str) -> bool:
        sb = await self._client()
        r = await sb.table("tts_cache").select("key").eq(
            "key", key
        ).maybe_single().execute()
        return r is not None and r.data is not None

    async def get_tts_audio(self, key: str) -> Optional[bytes]:
        sb = await self._client()
        r = await sb.table("tts_cache").select("audio").eq(
            "key", key
        ).maybe_single().execute()
        if r is None or not r.data:
            return None
        return _pg_to_bytes(r.data.get("audio"))

    async def get_tts_meta(self, key: str) -> Optional[Dict[str, Any]]:
        sb = await self._client()
        r = await sb.table("tts_cache").select("*").eq(
            "key", key
        ).maybe_single().execute()
        if r is None or not r.data:
            return None
        row = dict(r.data)
        row["audio"] = _pg_to_bytes(row.get("audio"))
        return row

    async def insert_tts_cache(
        self,
        key: str,
        audio: Optional[bytes],
        *,
        object_key: Optional[str] = None,
        fmt: Optional[str] = None,
        voice: Optional[str] = None,
        byte_size: Optional[int] = None,
        sha256: Optional[str] = None,
    ) -> None:
        sb = await self._client()
        row: Dict[str, Any] = {
            "key": key,
            "audio": _bytes_to_pg(audio) if audio is not None else None,
            "created_at": _now().isoformat(),
        }
        if object_key is not None:
            row["object_key"] = object_key
            row["format"] = fmt or "mp3"
            row["voice"] = voice
            row["byte_size"] = byte_size
            row["sha256"] = sha256
        await sb.table("tts_cache").insert(row).execute()

    async def update_tts_cache_r2(
        self,
        key: str,
        object_key: str,
        fmt: str,
        voice: str,
        byte_size: int,
        sha256: str,
        clear_audio: bool = False,
    ) -> None:
        sb = await self._client()
        updates: Dict[str, Any] = {
            "object_key": object_key,
            "format": fmt,
            "voice": voice,
            "byte_size": byte_size,
            "sha256": sha256,
        }
        if clear_audio:
            updates["audio"] = None
        await sb.table("tts_cache").update(updates).eq("key", key).execute()

    # ------------------------------------------------------------------ #
    # PROFILE PHOTOS (proposed migration 025)
    # ------------------------------------------------------------------ #
    async def get_avatar(self, user_id: str) -> Optional[Dict[str, Any]]:
        sb = await self._client()
        r = await sb.table("user_avatars").select("*").eq("user_id", user_id).limit(1).execute()
        rows = r.data or []
        if not rows:
            return None
        doc = dict(rows[0])
        doc["image"] = _pg_to_bytes(doc.get("image"))
        return doc

    async def put_avatar(self, user_id: str, doc: Dict[str, Any]) -> None:
        sb = await self._client()
        row = {"user_id": user_id, "content_type": doc["content_type"], "image": _bytes_to_pg(doc["image"]),
               "byte_size": doc["byte_size"], "width": doc["width"], "height": doc["height"],
               "sha256": doc["sha256"], "updated_at": _now().isoformat()}
        await sb.table("user_avatars").upsert(row, on_conflict="user_id").execute()

    async def delete_avatar(self, user_id: str) -> None:
        sb = await self._client()
        await sb.table("user_avatars").delete().eq("user_id", user_id).execute()

    # ------------------------------------------------------------------ #
    # TOPICS / EXAMS / ARTICLES
    # ------------------------------------------------------------------ #
    async def get_topics(self) -> List[Dict[str, Any]]:
        sb = await self._client()
        r = await sb.table("topics").select("*").execute()
        return r.data or []

    async def get_exams(self) -> List[Dict[str, Any]]:
        sb = await self._client()
        r = await sb.table("exams").select("*").execute()
        return r.data or []

    async def get_exam_by_slug(self, slug: str) -> Optional[Dict[str, Any]]:
        sb = await self._client()
        r = await sb.table("exams").select("*").eq(
            "slug", slug
        ).maybe_single().execute()
        return r.data if r is not None else None

    async def find_exams_by_slugs(self, slugs: List[str]) -> List[Dict[str, Any]]:
        if not slugs:
            return []
        sb = await self._client()
        r = await sb.table("exams").select("*").in_("slug", slugs).execute()
        return r.data or []

    async def get_articles(
        self, level: Optional[str], topic: Optional[str]
    ) -> List[Dict[str, Any]]:
        sb = await self._client()
        q = sb.table("articles").select(
            "id,title,level,topic,minutes,excerpt,created_at,status"
        )
        if level:
            q = q.eq("level", level)
        if topic:
            q = q.eq("topic", topic)
        r = await q.execute()
        return r.data or []

    async def get_article_by_id(self, article_id: str) -> Optional[Dict[str, Any]]:
        sb = await self._client()
        r = await sb.table("articles").select("*").eq(
            "id", article_id
        ).maybe_single().execute()
        return r.data if r is not None else None

    async def get_exam_slugs(self) -> Set[str]:
        sb = await self._client()
        r = await sb.table("exams").select("slug").execute()
        return {d["slug"] for d in (r.data or [])}

    # ------------------------------------------------------------------ #
    # SUBSCRIPTIONS
    # ------------------------------------------------------------------ #
    async def activate_subscription(
        self, user_id: str, plan: str, started_at: Any
    ) -> None:
        sb = await self._client()
        await sb.table("users").update(
            {"tier": "pro"}
        ).eq("user_id", user_id).execute()
        started_str = started_at.isoformat() if isinstance(started_at, datetime) else str(started_at)
        await sb.table("subscriptions").upsert({
            "user_id": user_id,
            "plan": plan,
            "status": "active",
            "platform": "mock",
            "started_at": started_str,
        }, on_conflict="user_id").execute()

    async def cancel_subscription(self, user_id: str) -> None:
        sb = await self._client()
        await sb.table("users").update(
            {"tier": "free"}
        ).eq("user_id", user_id).execute()
        await sb.table("subscriptions").update(
            {"status": "cancelled"}
        ).eq("user_id", user_id).execute()

    async def get_subscription(self, user_id: str) -> Optional[Dict[str, Any]]:
        sb = await self._client()
        r = await (
            sb.table("subscriptions")
            .select("*")
            .eq("user_id", user_id)
            .order("started_at", desc=True)
            .limit(1)
            .maybe_single()
            .execute()
        )
        return _normalize_doc(r.data if r is not None else None)

    # ------------------------------------------------------------------ #
    # SEED / STARTUP
    # ------------------------------------------------------------------ #
    async def count_collection(self, collection: str) -> int:
        sb = await self._client()
        r = await sb.table(collection).select("*", count="exact").limit(1).execute()
        return r.count or 0

    async def seed_words(self, docs: List[Dict[str, Any]]) -> None:
        if not docs:
            return
        sb = await self._client()
        clean = [_serialize_doc(d) for d in docs]
        # Upsert by id to be idempotent
        await sb.table("words").upsert(clean, on_conflict="id").execute()

    async def seed_topics(self, docs: List[Dict[str, Any]]) -> None:
        if not docs:
            return
        sb = await self._client()
        await sb.table("topics").upsert(
            [_serialize_doc(d) for d in docs], on_conflict="slug"
        ).execute()

    async def seed_exams(self, docs: List[Dict[str, Any]]) -> None:
        if not docs:
            return
        sb = await self._client()
        await sb.table("exams").upsert(
            [_serialize_doc(d) for d in docs], on_conflict="slug"
        ).execute()

    async def seed_articles(self, docs: List[Dict[str, Any]]) -> None:
        if not docs:
            return
        sb = await self._client()
        await sb.table("articles").upsert(
            [_serialize_doc(d) for d in docs], on_conflict="id"
        ).execute()

    async def setup_indexes(self) -> None:
        """No-op for Supabase — indexes are created by migration SQL files."""
        pass

    # ------------------------------------------------------------------ #
    # ADMIN — content counts + review queue
    # ------------------------------------------------------------------ #
    async def count_words_by_status(self, status: str) -> int:
        sb = await self._client()
        r = await sb.table("words").select("id", count="exact").eq(
            "status", status
        ).limit(1).execute()
        return r.count or 0

    async def count_words_by_provenance(self, provenance: str) -> int:
        sb = await self._client()
        r = await sb.table("words").select("id", count="exact").eq(
            "provenance", provenance
        ).limit(1).execute()
        return r.count or 0

    async def list_words_by_status(
        self,
        status: str,
        provenance: Optional[str] = None,
        search: Optional[str] = None,
        offset: int = 0,
        limit: int = 50,
        cefr: Optional[str] = None,
        part_of_speech: Optional[str] = None,
        content_collection: Optional[str] = None,
        entry_type: Optional[str] = None,
        quality_code: Optional[str] = None,
    ) -> Tuple[int, List[Dict[str, Any]]]:
        sb = await self._client()
        q = sb.table("words").select("*", count="exact").eq("status", status)
        if provenance:
            q = q.eq("provenance", provenance)
        if cefr:
            q = q.eq("cefr", cefr)
        if part_of_speech:
            q = q.eq("part_of_speech", part_of_speech)
        if content_collection:                      # migration 030 (words_collection_status index)
            q = q.eq("content_collection", content_collection)
        if entry_type:                              # migration 023 / 048 (words_status_entry_type_created_id_idx)
            q = q.eq("entry_type", entry_type)
        if quality_code:                            # migration 048 (words_quality_codes_gin_idx)
            q = q.contains("quality_codes", [quality_code])
        if search:
            q = q.ilike("headword", f"%{escape_like(search)}%")
        end = offset + limit - 1
        try:
            r = await q.order("created_at", desc=True).order("id", desc=True).range(offset, end).execute()
        except Exception as exc:
            if quality_code and "quality_codes" in str(exc) and ("42703" in str(exc) or "does not exist" in str(exc)):
                raise RuntimeError("QUALITY_CODES_COLUMN_MISSING") from exc
            raise
        return (r.count or 0), _normalize_docs(r.data or [])

    # ------------------------------------------------------------------ #
    # TARGETED INDEXED WORD LOOKUPS (CR-03)
    # ------------------------------------------------------------------ #
    async def find_word_ids_by_canonical_keys(self, canonical_keys: List[str]) -> Dict[str, str]:
        keys = list(dict.fromkeys(k for k in canonical_keys if k))
        if not keys:
            return {}
        sb = await self._client()
        out: Dict[str, str] = {}
        for i in range(0, len(keys), self.IN_CHUNK):
            r = await (
                sb.table("words")
                .select("id,canonical_key")
                .in_("canonical_key", keys[i:i + self.IN_CHUNK])
                .order("id")
                .execute()
            )
            for row in r.data or []:
                ck = row.get("canonical_key")
                wid = row.get("id")
                if ck and wid and ck not in out:
                    out[ck] = wid
        return out

    async def find_word_ids_by_ids(self, ids: List[str]) -> List[str]:
        clean = list(dict.fromkeys(v for v in ids if v))
        if not clean:
            return []
        sb = await self._client()
        out: List[str] = []
        for i in range(0, len(clean), self.IN_CHUNK):
            r = await (
                sb.table("words")
                .select("id")
                .in_("id", clean[i:i + self.IN_CHUNK])
                .execute()
            )
            out.extend(row["id"] for row in (r.data or []) if row.get("id"))
        return out



    # ------------------------------------------------------------------ #
    # EMBEDDINGS — pgvector semantic search
    # ------------------------------------------------------------------ #
    async def get_word_embedding(
        self, word_id: str, model: str, version: str
    ) -> Optional[Dict[str, Any]]:
        try:
            sb = await self._client()
            r = await sb.table("word_embeddings").select(
                "word_id,embedding_model,embedding_version,content_hash"
            ).eq("word_id", word_id).eq(
                "embedding_model", model
            ).eq("embedding_version", version).maybe_single().execute()
            return r.data if r is not None else None
        except Exception:
            return None

    async def upsert_word_embedding(
        self, word_id: str, embedding: list, model: str, version: str, hash_val: str
    ) -> None:
        sb = await self._client()
        # Convert embedding list to string format for pgvector
        vec_str = "[" + ",".join(str(v) for v in embedding) + "]"
        await sb.table("word_embeddings").upsert({
            "word_id": word_id,
            "embedding": vec_str,
            "embedding_model": model,
            "embedding_version": version,
            "content_hash": hash_val,
            "updated_at": _now().isoformat(),
        }, on_conflict="word_id,embedding_model,embedding_version").execute()

    async def get_embedded_word_ids(self, model: str, version: str) -> set:
        try:
            sb = await self._client()
            r = await sb.table("word_embeddings").select("word_id").eq(
                "embedding_model", model
            ).eq("embedding_version", version).execute()
            return {d["word_id"] for d in (r.data or [])}
        except Exception:
            return set()

    async def get_all_embedding_hashes(
        self, model: str, version: str
    ) -> List[Dict[str, Any]]:
        try:
            sb = await self._client()
            r = await sb.table("word_embeddings").select(
                "word_id,content_hash"
            ).eq("embedding_model", model).eq("embedding_version", version).execute()
            return r.data or []
        except Exception:
            return []

    async def get_embedding_stats(
        self, model: str = "nemotron-embed", version: str = "v1"
    ) -> Dict[str, Any]:
        """Get embedding coverage stats."""
        try:
            sb = await self._client()
            total_pub = await self.count_words_by_status("PUBLISHED")
            r = await sb.table("word_embeddings").select(
                "word_id", count="exact"
            ).eq("embedding_model", model).eq("embedding_version", version).execute()
            embedded = r.count or 0
            return {
                "total_published": total_pub,
                "embedded": embedded,
                "missing": max(0, total_pub - embedded),
                "coverage_percent": round(embedded / total_pub * 100, 1) if total_pub else 0,
                "embedding_model": model,
                "embedding_version": version,
            }
        except Exception:
            return {
                "total_published": 0, "embedded": 0, "missing": 0,
                "coverage_percent": 0, "embedding_model": model,
                "embedding_version": version, "error": "word_embeddings table not available",
            }

    async def semantic_search(
        self,
        query_vector: list,
        *,
        threshold: float = 0.3,
        limit: int = 20,
        cefr: Optional[str] = None,
        model: str,
        version: str,
    ) -> List[Dict[str, Any]]:
        """Perform vector similarity search using the match_word_embeddings RPC.

        ``model``/``version`` (the embedding identity of ``query_vector``) are
        REQUIRED: the RPC's own defaults point at the retired v1 identity, and
        comparing a vector against another model's vectors gives meaningless scores.
        """
        if not model or not version:
            raise ValueError("semantic_search requires the embedding model and version")
        try:
            sb = await self._client()
            vec_str = "[" + ",".join(str(v) for v in query_vector) + "]"
            params = {
                "query_embedding": vec_str,
                "match_threshold": threshold,
                "match_count": limit,
                "p_model": model,
                "p_version": version,
            }
            r = await sb.rpc("match_word_embeddings", params).execute()
            word_ids = [d["word_id"] for d in (r.data or [])]
            sims = {d["word_id"]: d["similarity"] for d in (r.data or [])}
            if not word_ids:
                return []
            # Fetch full word data
            words = await self.find_words_by_ids(word_ids)
            # Filter by cefr if specified
            if cefr:
                words = [w for w in words if w.get("cefr") == cefr]
            # Attach similarity scores and sort
            for w in words:
                w["similarity"] = sims.get(w["id"], 0)
            words.sort(key=lambda w: -w.get("similarity", 0))
            return words
        except Exception:
            return []

    async def delete_word_embedding(self, word_id: str) -> None:
        try:
            sb = await self._client()
            await sb.table("word_embeddings").delete().eq("word_id", word_id).execute()
        except Exception:
            pass

    # ------------------------------------------------------------------ #
    # EMBEDDING JOBS (Supabase-backed)
    # ------------------------------------------------------------------ #
    async def create_embedding_job(self, job: Dict[str, Any]) -> None:
        try:
            sb = await self._client()
            clean = _serialize_doc(job)
            await sb.table("embedding_jobs").insert(clean).execute()
        except Exception as exc:
            log.warning("create_embedding_job failed: job=%s err=%s", job.get("id"), type(exc).__name__)
            raise

    async def update_embedding_job(self, job_id: str, patch: Dict[str, Any]) -> None:
        try:
            sb = await self._client()
            await sb.table("embedding_jobs").update(
                _serialize_doc(patch)
            ).eq("id", job_id).execute()
        except Exception as exc:
            log.warning("update_embedding_job failed: job=%s err=%s", job_id, type(exc).__name__)

    async def get_embedding_job(self, job_id: str) -> Optional[Dict[str, Any]]:
        try:
            sb = await self._client()
            r = await sb.table("embedding_jobs").select("*").eq(
                "id", job_id
            ).maybe_single().execute()
            return _normalize_doc(r.data if r is not None else None)
        except Exception as exc:
            log.warning("get_embedding_job failed: job=%s err=%s", job_id, type(exc).__name__)
            return None

    async def list_embedding_jobs(self, limit: int = 50) -> List[Dict[str, Any]]:
        try:
            sb = await self._client()
            r = await sb.table("embedding_jobs").select("*").order(
                "created_at", desc=True
            ).limit(limit).execute()
            return _normalize_docs(r.data or [])
        except Exception as exc:
            log.warning("list_embedding_jobs failed: err=%s", type(exc).__name__)
            return []

    async def create_durable_embedding_job(self, job: Dict[str, Any]) -> Tuple[Dict[str, Any], bool]:
        try:
            sb = await self._client()
            r = await sb.rpc("embedding_job_create", {"p_job": _serialize_doc(job)}).execute()
            row = (r.data or [None])[0] if isinstance(r.data, list) else r.data
            if not isinstance(row, dict):
                raise RuntimeError("embedding_job_create returned empty result")
            return _normalize_doc(row.get("o_job") or {}), bool(row.get("o_created", False))
        except Exception as exc:
            log.warning("create_durable_embedding_job failed: job=%s err=%s", job.get("id"), type(exc).__name__)
            raise

    async def claim_embedding_job(
        self,
        worker_id: str,
        lease_seconds: int = 120,
        now: Any = None,
        job_id: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        try:
            sb = await self._client()
            params: Dict[str, Any] = {
                "p_worker_id": worker_id,
                "p_lease_seconds": int(lease_seconds),
                "p_job_id": job_id,
            }
            if now is not None:
                params["p_now"] = now.isoformat() if hasattr(now, "isoformat") else str(now)
            r = await sb.rpc("embedding_job_claim", params).execute()
            rows = r.data if isinstance(r.data, list) else ([r.data] if r.data else [])
            return _normalize_doc(rows[0]) if rows else None
        except Exception as exc:
            log.warning("claim_embedding_job failed: worker=%s err=%s", worker_id, type(exc).__name__)
            raise

    async def heartbeat_embedding_job(
        self,
        job_id: str,
        worker_id: str,
        expected_version: int,
        lease_seconds: int = 120,
        patch: Optional[Dict[str, Any]] = None,
        now: Any = None,
    ) -> Tuple[bool, Optional[int]]:
        try:
            sb = await self._client()
            params: Dict[str, Any] = {
                "p_job_id": job_id,
                "p_worker_id": worker_id,
                "p_expected_version": int(expected_version),
                "p_lease_seconds": int(lease_seconds),
                "p_patch": _serialize_doc(patch or {}),
            }
            if now is not None:
                params["p_now"] = now.isoformat() if hasattr(now, "isoformat") else str(now)
            r = await sb.rpc("embedding_job_heartbeat", params).execute()
            row = (r.data or [None])[0] if isinstance(r.data, list) else r.data
            if not isinstance(row, dict):
                return False, None
            return bool(row.get("o_ok", False)), row.get("o_version")
        except Exception as exc:
            log.warning("heartbeat_embedding_job failed: job=%s err=%s", job_id, type(exc).__name__)
            raise

    async def finish_embedding_job(
        self,
        job_id: str,
        worker_id: str,
        expected_version: int,
        status: str,
        patch: Optional[Dict[str, Any]] = None,
        now: Any = None,
    ) -> Tuple[bool, Optional[int]]:
        try:
            sb = await self._client()
            params: Dict[str, Any] = {
                "p_job_id": job_id,
                "p_worker_id": worker_id,
                "p_expected_version": int(expected_version),
                "p_status": status,
                "p_patch": _serialize_doc(patch or {}),
            }
            if now is not None:
                params["p_now"] = now.isoformat() if hasattr(now, "isoformat") else str(now)
            r = await sb.rpc("embedding_job_finish", params).execute()
            row = (r.data or [None])[0] if isinstance(r.data, list) else r.data
            if not isinstance(row, dict):
                return False, None
            return bool(row.get("o_ok", False)), row.get("o_version")
        except Exception as exc:
            log.warning("finish_embedding_job failed: job=%s err=%s", job_id, type(exc).__name__)
            raise

    async def recover_expired_embedding_jobs(self, now: Any = None) -> int:
        try:
            sb = await self._client()
            params: Dict[str, Any] = {}
            if now is not None:
                params["p_now"] = now.isoformat() if hasattr(now, "isoformat") else str(now)
            r = await sb.rpc("embedding_job_recover_expired", params).execute()
            return int(r.data or 0)
        except Exception as exc:
            log.warning("recover_expired_embedding_jobs failed: err=%s", type(exc).__name__)
            raise

