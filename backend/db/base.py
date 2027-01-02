"""
DatabaseRepository base class — domain-level interface that both
MongoRepository and SupabaseRepository must satisfy (duck-typing).
All methods are async coroutines.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Set, Tuple


class DatabaseRepository:
    """All methods raise NotImplementedError if not overridden."""

    # True when start_new_word decides the daily new-word allowance in the database
    # (atomic across API instances). False: the API uses an in-process lock instead,
    # which is only correct for a single API process.
    ATOMIC_NEW_WORDS = False
    # True when record_answer records every scored answer (progress, answer event with
    # its XP, XP balance, allowance) in one database transaction, unique per attempt id
    # (migration 013); and when get_or_create_daily_plan stores one plan per learning day.
    ATOMIC_ANSWERS = False
    ATOMIC_PLANS = False
    # True when complete_session finishes a practice session once per (user, session id)
    # in one database transaction (migration 014).
    ATOMIC_COMPLETION = False
    # True when practice sessions are stored and resumable on the server (migration 015):
    # create/record/skip/abandon/complete/touch_learning_session and the two reads below.
    ATOMIC_SESSIONS = False
    # True when Pro access is managed by the migration 016 functions (grants, provider
    # syncs, audit log). False: entitlements cannot be granted through the API.
    ENTITLEMENT_GRANTS = False
    # Smart Review queue and counts in SQL (migration 017): review_queue / review_counts.
    REVIEW_QUEUE_SQL = False

    # ------------------------------------------------------------------ #
    # AUTH — sessions + users
    # ------------------------------------------------------------------ #
    async def get_session(self, token: str) -> Optional[Dict[str, Any]]:
        raise NotImplementedError

    async def create_session(self, doc: Dict[str, Any]) -> None:
        raise NotImplementedError

    async def delete_user_sessions_except(self, user_id: str, keep_token: str) -> None:
        """End every session of the user except the stored token `keep_token`."""
        raise NotImplementedError

    async def rehash_session(self, raw_token: str, hashed: str) -> None:
        """Store a legacy raw session token as its hash (session_tokens.lookup_session)."""
        raise NotImplementedError

    async def delete_session(self, token: str) -> None:
        raise NotImplementedError

    async def get_user_by_email(self, email: str) -> Optional[Dict[str, Any]]:
        raise NotImplementedError

    async def get_user_by_id(self, user_id: str) -> Optional[Dict[str, Any]]:
        raise NotImplementedError

    async def create_user(self, doc: Dict[str, Any]) -> None:
        raise NotImplementedError

    async def update_user(self, user_id: str, updates: Dict[str, Any]) -> None:
        raise NotImplementedError

    async def delete_user_sessions(self, user_id: str) -> None:
        """Delete every session of a user (sign out on all devices)."""
        raise NotImplementedError

    # ------------------------------------------------------------------ #
    # PASSWORD RESET — only SHA-256 hashes of tokens are stored
    # ------------------------------------------------------------------ #
    async def create_password_reset(self, doc: Dict[str, Any]) -> None:
        """doc: token_hash, user_id, created_at, expires_at, used_at=None."""
        raise NotImplementedError

    async def get_password_reset(self, token_hash: str) -> Optional[Dict[str, Any]]:
        raise NotImplementedError

    async def consume_password_reset(self, token_hash: str, now: Any) -> Optional[Dict[str, Any]]:
        """Atomically mark an unused, unexpired token used. Returns it, or None."""
        raise NotImplementedError

    async def invalidate_password_resets(self, user_id: str, now: Any) -> None:
        """Mark every unused token of the user as used."""
        raise NotImplementedError

    # ------------------------------------------------------------------ #
    # PROFILE
    # ------------------------------------------------------------------ #
    async def get_profile(self, user_id: str) -> Optional[Dict[str, Any]]:
        raise NotImplementedError

    async def create_profile(self, doc: Dict[str, Any]) -> None:
        raise NotImplementedError

    async def update_profile(self, user_id: str, updates: Dict[str, Any]) -> None:
        raise NotImplementedError

    # ------------------------------------------------------------------ #
    # WORDS
    # ------------------------------------------------------------------ #
    async def get_word(self, word_id: str) -> Optional[Dict[str, Any]]:
        raise NotImplementedError

    async def get_word_by_headword(self, headword: str) -> Optional[Dict[str, Any]]:
        raise NotImplementedError

    async def get_word_by_canonical_or_headword(
        self, canonical_key: str, norm: str
    ) -> Optional[Dict[str, Any]]:
        raise NotImplementedError

    async def word_exists(self, word_id: str) -> bool:
        raise NotImplementedError

    async def list_words(
        self,
        search: Optional[str],
        topic: Optional[str],
        cefr: Optional[str],
        exam: Optional[str],
        offset: int,
        limit: int,
    ) -> Tuple[int, List[Dict[str, Any]]]:
        raise NotImplementedError

    async def find_words_by_ids(self, ids: List[str]) -> List[Dict[str, Any]]:
        raise NotImplementedError

    async def find_words_by_headwords(self, headwords: List[str]) -> List[Dict[str, Any]]:
        raise NotImplementedError

    async def find_published_words_by_exam(self, exam_slug: str) -> List[Dict[str, Any]]:
        raise NotImplementedError

    async def find_published_words_by_exam_ids(self, exam_slug: str) -> List[str]:
        """Return word IDs for published words in an exam."""
        raise NotImplementedError

    async def find_published_words_by_topic_ids(self, topic: str) -> List[str]:
        """Return word IDs for published words in a topic."""
        raise NotImplementedError

    async def count_words_by_topic(self, topic: str) -> int:
        raise NotImplementedError

    async def count_words_by_exam(self, exam_slug: str) -> int:
        raise NotImplementedError

    async def find_published_words(self) -> List[Dict[str, Any]]:
        """All published words — used by all_words_cache()."""
        raise NotImplementedError

    async def find_words_for_mission(
        self,
        seen_ids: Set[str],
        exam_slug: Optional[str],
    ) -> List[Dict[str, Any]]:
        """Published words not yet seen by user, optionally filtered by exam."""
        raise NotImplementedError

    async def upsert_word(self, word_id: str, doc: Dict[str, Any]) -> None:
        raise NotImplementedError

    async def insert_word_if_absent(self, word_id: str, doc: Dict[str, Any]) -> bool:
        """Create the word only if no row with this id (or canonical_key) exists; never
        modify an existing row. Returns True when inserted. Must be atomic in the store."""
        raise NotImplementedError

    async def update_word(self, word_id: str, updates: Dict[str, Any]) -> None:
        raise NotImplementedError

    # Content status changes with an audit trail (migration 018: one transaction in
    # public.set_word_status). This default, for MongoDB and test repositories, is not
    # atomic: read, compare, update, then an audit event in analytics_events.
    CONTENT_AUDIT_SQL = False

    async def set_word_status(self, word_id: str, to_status: str, actor: str, reason: Optional[str],
                              details: Dict[str, Any], expected_status: Optional[str] = None) -> Dict[str, Any]:
        from datetime import datetime, timezone
        w = await self.get_word(word_id)
        if not w:
            return {"status": "not_found"}
        cur = w.get("status")
        if expected_status is not None and cur != expected_status:
            return {"status": "conflict", "current": cur}
        if cur == to_status:
            return {"status": "unchanged", "current": cur}
        now = datetime.now(timezone.utc).isoformat()
        upd = {"status": to_status, "updated_at": now}
        if to_status == "PUBLISHED":
            upd.update({"reviewed_by": actor, "reviewed_at": now})   # as set_word_status (021)
        await self.update_word(word_id, upd)
        await self.log_event(actor, "content_status_changed", {
            "word_id": word_id, "from_status": cur, "to_status": to_status,
            "reason": (reason or None) and reason[:500], "details": details})
        return {"status": "changed", "from": cur, "to": to_status}

    async def add_content_audit(self, subject_id: str, action: str, actor: str, reason: Optional[str],
                                details: Dict[str, Any]) -> None:
        """An audit entry that is not a status change (an edit). Default: analytics event."""
        await self.log_event(actor, "content_" + action, {"subject": subject_id, "reason": reason, "details": details})

    async def update_article(self, article_id: str, updates: Dict[str, Any]) -> None:
        raise NotImplementedError

    async def set_article_status(self, article_id: str, to_status: str, actor: str, reason: Optional[str],
                                 details: Dict[str, Any], expected_status: Optional[str] = None) -> Dict[str, Any]:
        """Like set_word_status (migration 021: one transaction). Default, not atomic."""
        from datetime import datetime, timezone
        a = await self.get_article_by_id(article_id)
        if not a:
            return {"status": "not_found"}
        cur = a.get("status") or "PUBLISHED"
        if expected_status is not None and cur != expected_status:
            return {"status": "conflict", "current": cur}
        if cur == to_status:
            return {"status": "unchanged", "current": cur}
        now = datetime.now(timezone.utc).isoformat()
        upd = {"status": to_status, "updated_at": now}
        if to_status == "PUBLISHED":
            upd.update({"reviewed_by": actor, "reviewed_at": now})
        await self.update_article(article_id, upd)
        await self.log_event(actor, "content_status_changed", {
            "word_id": "article:" + article_id, "from_status": cur, "to_status": to_status,
            "reason": (reason or None) and reason[:500], "details": details})
        return {"status": "changed", "from": cur, "to": to_status}

    async def get_content_audit(self, word_id: str, limit: int = 50) -> Optional[List[Dict[str, Any]]]:
        """Status history of a word, newest first; None when this backend keeps it only
        in analytics events."""
        return None

    # ------------------------------------------------------------------ #
    # Learning paths (migration 022). Server-authoritative; PostgreSQL only.
    # ------------------------------------------------------------------ #
    LEARNING_PATHS_SQL = False

    async def create_learning_path(self, user_id: str, path_id: str, request_id: Optional[str],
                                   doc: Dict[str, Any]) -> Dict[str, Any]:
        """{"status": "created" | "existing", "path": row}; the new path is the only active one."""
        raise NotImplementedError

    async def list_learning_paths(self, user_id: str) -> List[Dict[str, Any]]:
        raise NotImplementedError

    async def get_learning_path(self, user_id: str, path_id: str) -> Optional[Dict[str, Any]]:
        raise NotImplementedError

    async def set_learning_path_status(self, user_id: str, path_id: str, to_status: str,
                                       expected_status: Optional[str] = None) -> Dict[str, Any]:
        raise NotImplementedError

    async def update_learning_path_stages(self, user_id: str, path_id: str, stages: List[Dict[str, Any]],
                                          expected_revision: int) -> bool:
        """Optimistic update; False when the revision changed meanwhile."""
        raise NotImplementedError

    # ------------------------------------------------------------------ #
    # Scenarios (migration 022): editorial content, article lifecycle.
    # ------------------------------------------------------------------ #
    SCENARIOS_SQL = False

    async def list_scenarios(self, status: Optional[str] = None) -> List[Dict[str, Any]]:
        raise NotImplementedError

    async def get_scenario(self, scenario_id: str) -> Optional[Dict[str, Any]]:
        raise NotImplementedError

    async def insert_scenario(self, doc: Dict[str, Any]) -> bool:
        """Insert if the id is new; False when it already exists (never overwrites)."""
        raise NotImplementedError

    async def update_scenario(self, scenario_id: str, updates: Dict[str, Any]) -> None:
        raise NotImplementedError

    async def set_scenario_status(self, scenario_id: str, to_status: str, actor: str, reason: Optional[str],
                                  details: Dict[str, Any], expected_status: Optional[str] = None) -> Dict[str, Any]:
        raise NotImplementedError

    # ------------------------------------------------------------------ #
    # Confused-word comparisons (migration 023): editorial content.
    # ------------------------------------------------------------------ #
    COMPARISONS_SQL = False

    async def list_comparisons(self, status: Optional[str] = None) -> List[Dict[str, Any]]:
        raise NotImplementedError

    async def get_comparison(self, comparison_id: str) -> Optional[Dict[str, Any]]:
        raise NotImplementedError

    async def insert_comparison(self, doc: Dict[str, Any]) -> bool:
        """Insert if the id is new; False when it already exists (never overwrites)."""
        raise NotImplementedError

    async def update_comparison(self, comparison_id: str, updates: Dict[str, Any]) -> None:
        raise NotImplementedError

    async def set_comparison_status(self, comparison_id: str, to_status: str, actor: str, reason: Optional[str],
                                    details: Dict[str, Any], expected_status: Optional[str] = None) -> Dict[str, Any]:
        raise NotImplementedError

    # ------------------------------------------------------------------ #
    # Listening exercises and pronunciation drills (migration 030): editorial content,
    # scenario lifecycle. kind is "listening" or "drills".
    # ------------------------------------------------------------------ #
    CONTENT_V2_SQL = False

    async def list_content_v2(self, kind: str, status: Optional[str] = None) -> List[Dict[str, Any]]:
        raise NotImplementedError

    async def get_content_v2(self, kind: str, item_id: str) -> Optional[Dict[str, Any]]:
        raise NotImplementedError

    async def update_content_v2(self, kind: str, item_id: str, updates: Dict[str, Any]) -> None:
        raise NotImplementedError

    async def set_content_v2_status(self, kind: str, item_id: str, to_status: str, actor: str, reason: Optional[str],
                                    details: Dict[str, Any], expected_status: Optional[str] = None) -> Dict[str, Any]:
        raise NotImplementedError

    # ------------------------------------------------------------------ #
    # Editorial pre-reviews (migration 024): AI advice stored apart from content.
    # ------------------------------------------------------------------ #
    CONTENT_PREREVIEW_SQL = False

    async def save_prereview(self, doc: Dict[str, Any]) -> bool:
        """Insert one pre-review; False when (subject, content_hash, prompt_version) exists."""
        raise NotImplementedError

    async def get_prereviews(self, subject: str, limit: int = 10) -> List[Dict[str, Any]]:
        """Newest first."""
        raise NotImplementedError

    async def list_prereviews(self, kind: Optional[str] = None, outcome: Optional[str] = None,
                              limit: int = 200) -> List[Dict[str, Any]]:
        """Newest first; `kind` filters on the subject prefix."""
        raise NotImplementedError

    async def load_all_words_minimal(self) -> List[Dict[str, Any]]:
        """All words with id + headword — for index building."""
        raise NotImplementedError

    async def load_words_lexical_index(self) -> List[Dict[str, Any]]:
        """All words with id, headword, part_of_speech, cefr. Default: the minimal index
        (no part of speech / level), so callers degrade to headword-only checks."""
        return await self.load_all_words_minimal()

    async def load_all_word_ids(self) -> Set[str]:
        """Return set of all word IDs — single bulk query for existence checks."""
        raise NotImplementedError

    async def load_all_words_full(self) -> List[Dict[str, Any]]:
        """All words with all fields — for migration/resolve passes."""
        raise NotImplementedError

    # ------------------------------------------------------------------ #
    # KNOWLEDGE GRAPH BATCH HELPERS
    # ------------------------------------------------------------------ #
    async def load_words_for_graph_batch(
        self,
        ref_ids: List[str],
        hw_keys: List[str],
        headwords_lower: List[str],
    ) -> Dict[str, Dict[str, Any]]:
        """Batch-load graph candidates to eliminate N+1 per word detail.
        Returns dict keyed by 'ref:{id}', 'hw_key:{key}', 'hw:{headword}'.
        """
        raise NotImplementedError

    async def find_words_with_relation_headword(
        self, canonical_key: str
    ) -> List[Dict[str, Any]]:
        """Words referencing canonical_key in any relations field."""
        raise NotImplementedError

    async def find_words_needing_lifecycle(self) -> List[Dict[str, Any]]:
        raise NotImplementedError

    # ------------------------------------------------------------------ #
    # SAVED WORDS
    # ------------------------------------------------------------------ #
    async def get_saved_word_ids(self, user_id: str) -> Set[str]:
        raise NotImplementedError

    async def get_saved_words_sorted(self, user_id: str) -> List[str]:
        """Return word_ids sorted newest-first."""
        raise NotImplementedError

    async def find_saved_word(
        self, user_id: str, word_id: str
    ) -> Optional[Dict[str, Any]]:
        raise NotImplementedError

    async def save_word(self, user_id: str, word_id: str) -> None:
        raise NotImplementedError

    async def unsave_word(self, user_id: str, word_id: str) -> None:
        raise NotImplementedError

    # ------------------------------------------------------------------ #
    # PROGRESS
    # ------------------------------------------------------------------ #
    async def get_word_progress(
        self, user_id: str, word_id: str
    ) -> Optional[Dict[str, Any]]:
        raise NotImplementedError

    async def get_all_progress(self, user_id: str) -> List[Dict[str, Any]]:
        raise NotImplementedError

    async def get_progress_by_statuses(
        self, user_id: str, statuses: List[str]
    ) -> List[Dict[str, Any]]:
        raise NotImplementedError

    async def find_progress_by_words(
        self, user_id: str, word_ids: List[str]
    ) -> List[Dict[str, Any]]:
        raise NotImplementedError

    async def upsert_word_progress(
        self, user_id: str, word_id: str, doc: Dict[str, Any]
    ) -> None:
        raise NotImplementedError

    async def start_new_word(
        self, user_id: str, word_id: str, learning_day: Any, daily_limit: Optional[int],
        progress_doc: Dict[str, Any], answer_props: Dict[str, Any], attempt_id: Optional[str],
    ) -> Dict[str, Any]:
        """First scored answer on a word with no progress row, decided atomically:
        {"status": "started" | "limit" | "exists" | "duplicate", ...}. Only for
        repositories with ATOMIC_NEW_WORDS = True (see migration 012)."""
        raise NotImplementedError

    async def record_answer(
        self, user_id: str, word_id: str, attempt_id: Optional[str], learning_day: Any,
        daily_limit: Optional[int], expected_times_seen: Optional[int], progress_doc: Dict[str, Any],
        answer_props: Dict[str, Any], xp_gain: int, just_mastered: bool,
    ) -> Dict[str, Any]:
        """{"status": "recorded" | "duplicate" | "stale" | "limit", ...} (migration 013)."""
        raise NotImplementedError

    async def get_or_create_daily_plan(self, user_id: str, plan_date: Any, plan: Dict[str, Any]) -> Dict[str, Any]:
        """{"status": "created" | "existing", "plan_id", "plan", ...} (migration 013)."""
        raise NotImplementedError

    async def complete_session(
        self, user_id: str, session_id: str, learning_day: Any, counted: bool, answered: int,
        correct: int, duration_ms: int, source: str, result: Dict[str, Any],
    ) -> Dict[str, Any]:
        """{"status": "completed", "result"} or {"status": "duplicate", "prior"} (migration 014)."""
        raise NotImplementedError

    # ---- entitlements (migration 016) ----
    async def admin_grant_entitlement(self, user_id: str, admin_id: str, days: int, reason: str) -> Dict[str, Any]:
        raise NotImplementedError

    async def admin_revoke_entitlement(self, user_id: str, admin_id: str, reason: str) -> Dict[str, Any]:
        raise NotImplementedError

    async def apply_provider_entitlement(self, user_id: str, provider: str, event_id: Optional[str],
                                         event_type: Optional[str], active: bool, expires_at: Any,
                                         reference: Optional[str]) -> Dict[str, Any]:
        raise NotImplementedError

    async def get_entitlement_history(self, user_id: str) -> Dict[str, Any]:
        """{"grants": [...], "audit": [...]} newest first."""
        raise NotImplementedError

    # ---- resumable sessions (migration 015) ----
    async def create_learning_session(self, user_id: str, session_id: str, idempotency_key: Optional[str],
                                      source: str, ref: Optional[str], mode: Optional[str], plan_date: Any,
                                      learning_day: Any, timezone_label: Optional[str],
                                      questions: List[Dict[str, Any]]) -> Dict[str, Any]:
        raise NotImplementedError

    async def record_session_answer(self, user_id: str, session_id: str, position: int, word_id: str,
                                    attempt_id: str, learning_day: Any, daily_limit: Optional[int],
                                    expected_times_seen: Optional[int], progress_doc: Dict[str, Any],
                                    answer_props: Dict[str, Any], xp_gain: int, just_mastered: bool) -> Dict[str, Any]:
        raise NotImplementedError

    async def skip_session_item(self, user_id: str, session_id: str, position: int) -> Dict[str, Any]:
        raise NotImplementedError

    async def abandon_learning_session(self, user_id: str, session_id: str,
                                       expected_revision: Optional[int]) -> Dict[str, Any]:
        raise NotImplementedError

    async def complete_learning_session(self, user_id: str, session_id: str, learning_day: Any, counted: bool,
                                        answered: int, correct: int, duration_ms: int, source: str,
                                        result: Dict[str, Any]) -> Dict[str, Any]:
        raise NotImplementedError

    async def touch_learning_session(self, user_id: str, session_id: str) -> Dict[str, Any]:
        raise NotImplementedError

    async def get_learning_session(self, user_id: str, session_id: str) -> Optional[Dict[str, Any]]:
        """The stored row (with `questions`) if it belongs to user_id, else None."""
        raise NotImplementedError

    async def find_learning_session_by_request(self, user_id: str, request_id: str) -> Optional[Dict[str, Any]]:
        """The session a /practice/start with this request id created, if any."""
        raise NotImplementedError

    async def get_active_learning_session(self, user_id: str) -> Optional[Dict[str, Any]]:
        """The most recently active, unfinished session with at least one answer."""
        raise NotImplementedError

    # ------------------------------------------------------------------ #
    # DOMAIN: ATOMIC XP  (users.xp + profiles.xp together)
    # ------------------------------------------------------------------ #
    async def increment_user_xp(self, user_id: str, amount: int) -> None:
        raise NotImplementedError

    async def award_xp_idempotent(
        self, user_id: str, amount: int, attempt_id: Optional[str]
    ) -> Dict[str, Any]:
        """Award XP once per attempt_id; defaults to increment_user_xp when attempt_id is None."""
        if not attempt_id:
            await self.increment_user_xp(user_id, amount)
            return {"ok": True, "xp_awarded": amount, "xp_gain": amount, "duplicate": False}
        ledger = getattr(self, "_in_memory_xp_ledger", None)
        if ledger is None:
            ledger = {}
            setattr(self, "_in_memory_xp_ledger", ledger)
        prior = ledger.get(attempt_id)
        if prior is not None:
            if prior["user_id"] != user_id or prior["amount"] != amount:
                raise ValueError("attempt_id already bound to different user or amount")
            return {**prior["result"], "duplicate": True, "xp_gain": 0}
        await self.increment_user_xp(user_id, amount)
        res = {"ok": True, "attempt_id": attempt_id, "xp_awarded": amount, "xp_gain": amount, "duplicate": False}
        ledger[attempt_id] = {"user_id": user_id, "amount": amount, "result": res}
        return res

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
        raise NotImplementedError

    async def get_study_sessions(self, user_id: str) -> List[Dict[str, Any]]:
        raise NotImplementedError

    # ------------------------------------------------------------------ #
    # ANALYTICS
    # ------------------------------------------------------------------ #
    async def log_event(
        self, user_id: str, event: str, props: Dict[str, Any]
    ) -> None:
        raise NotImplementedError

    async def get_answer_events_since(
        self, user_id: str, since: Any
    ) -> List[Dict[str, Any]]:
        """`answer_submitted` events (props, created_at) at or after `since` (aware datetime)."""
        return await self.get_events_since(user_id, "answer_submitted", since)

    async def get_events_since(
        self, user_id: str, event: str, since: Any
    ) -> List[Dict[str, Any]]:
        """Analytics events of one type (props, created_at) at or after `since`."""
        raise NotImplementedError

    async def count_ai_coach_today(self, user_id: str, day_iso: Optional[str] = None) -> int:
        raise NotImplementedError

    # ---- email verification & shared rate limits (migration 031) ----
    async def create_email_verification(self, doc: Dict[str, Any]) -> None:
        raise NotImplementedError

    async def consume_email_verification(self, token_hash: str, now: Any) -> Optional[Dict[str, Any]]:
        raise NotImplementedError

    async def invalidate_email_verifications(self, user_id: str, now: Any) -> None:
        raise NotImplementedError

    async def rate_limit_hit(self, key: str, limit: int, window_s: int, cost: int = 1) -> Dict[str, Any]:
        raise NotImplementedError

    async def get_subscription(self, user_id: str) -> Optional[Dict[str, Any]]:
        raise NotImplementedError

    # Every table/collection holding data that belongs to one user. The user row
    # is removed last, so an interrupted deletion can simply be run again.
    USER_DATA_TABLES = ("user_sessions", "ai_coach_usage", "analytics_events", "study_sessions",
                        "saved_words", "user_word_progress", "subscriptions", "profiles")

    async def delete_user_account(self, user_id: str) -> Dict[str, int]:
        """Delete all rows owned by `user_id` (only that user). Returns rows removed per table."""
        raise NotImplementedError

    # ------------------------------------------------------------------ #
    # AI COACH
    # ------------------------------------------------------------------ #
    async def get_ai_coach_content(
        self, word_id: str
    ) -> Optional[Dict[str, Any]]:
        raise NotImplementedError

    async def insert_ai_coach_content(self, doc: Dict[str, Any]) -> None:
        raise NotImplementedError

    async def insert_ai_coach_usage(self, doc: Dict[str, Any]) -> None:
        raise NotImplementedError

    # ------------------------------------------------------------------ #
    # TTS CACHE
    # ------------------------------------------------------------------ #
    async def tts_cache_exists(self, key: str) -> bool:
        raise NotImplementedError

    async def get_tts_audio(self, key: str) -> Optional[bytes]:
        """Return raw audio bytes, or None if not cached."""
        raise NotImplementedError

    async def get_tts_meta(self, key: str) -> Optional[Dict[str, Any]]:
        """Return {key, audio, object_key, format, voice, byte_size, sha256} or None."""
        audio = await self.get_tts_audio(key)
        return {"key": key, "audio": audio, "object_key": None, "format": "wav"} if audio else None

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
        raise NotImplementedError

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
        raise NotImplementedError

    # Profile photos (proposed migration 025, user_avatars). One row per account, read and
    # written only for the signed-in owner. NotImplementedError = not available on this backend.
    async def get_avatar(self, user_id: str) -> Optional[Dict[str, Any]]:
        raise NotImplementedError

    async def put_avatar(self, user_id: str, doc: Dict[str, Any]) -> None:
        raise NotImplementedError

    async def delete_avatar(self, user_id: str) -> None:
        raise NotImplementedError

    # ------------------------------------------------------------------ #
    # TOPICS / EXAMS / ARTICLES
    # ------------------------------------------------------------------ #
    async def get_topics(self) -> List[Dict[str, Any]]:
        raise NotImplementedError

    async def get_exams(self) -> List[Dict[str, Any]]:
        raise NotImplementedError

    async def get_exam_by_slug(self, slug: str) -> Optional[Dict[str, Any]]:
        raise NotImplementedError

    async def find_exams_by_slugs(self, slugs: List[str]) -> List[Dict[str, Any]]:
        raise NotImplementedError

    async def get_articles(
        self, level: Optional[str], topic: Optional[str]
    ) -> List[Dict[str, Any]]:
        raise NotImplementedError

    async def get_article_by_id(self, article_id: str) -> Optional[Dict[str, Any]]:
        raise NotImplementedError

    async def get_exam_slugs(self) -> Set[str]:
        raise NotImplementedError

    # ------------------------------------------------------------------ #
    # SUBSCRIPTIONS  (domain — touches users + subscriptions)
    # ------------------------------------------------------------------ #
    async def activate_subscription(
        self, user_id: str, plan: str, started_at: Any
    ) -> None:
        raise NotImplementedError

    async def cancel_subscription(self, user_id: str) -> None:
        raise NotImplementedError

    # ------------------------------------------------------------------ #
    # SEED / STARTUP
    # ------------------------------------------------------------------ #
    async def count_collection(self, collection: str) -> int:
        raise NotImplementedError

    async def seed_words(self, docs: List[Dict[str, Any]]) -> None:
        raise NotImplementedError

    async def seed_topics(self, docs: List[Dict[str, Any]]) -> None:
        raise NotImplementedError

    async def seed_exams(self, docs: List[Dict[str, Any]]) -> None:
        raise NotImplementedError

    async def seed_articles(self, docs: List[Dict[str, Any]]) -> None:
        raise NotImplementedError

    async def setup_indexes(self) -> None:
        """Create DB-specific indexes. No-op for Supabase (indexes are in migrations)."""
        raise NotImplementedError

    # ------------------------------------------------------------------ #
    # ADMIN — content counts + review queue
    # ------------------------------------------------------------------ #
    async def count_words_by_status(self, status: str) -> int:
        raise NotImplementedError

    async def count_words_by_provenance(self, provenance: str) -> int:
        raise NotImplementedError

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
        raise NotImplementedError

    # ------------------------------------------------------------------ #
    # Targeted indexed lookups (CR-03)
    # ------------------------------------------------------------------ #
    async def find_word_ids_by_canonical_keys(self, canonical_keys: List[str]) -> Dict[str, str]:
        raise NotImplementedError

    async def find_word_ids_by_ids(self, ids: List[str]) -> List[str]:
        raise NotImplementedError

    # ------------------------------------------------------------------ #
    # Durable embedding jobs (JOB-01, migration 048)
    # ------------------------------------------------------------------ #
    async def create_durable_embedding_job(self, job: Dict[str, Any]) -> Tuple[Dict[str, Any], bool]:
        raise NotImplementedError

    async def claim_embedding_job(
        self,
        worker_id: str,
        lease_seconds: int = 120,
        now: Any = None,
        job_id: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        raise NotImplementedError

    async def heartbeat_embedding_job(
        self,
        job_id: str,
        worker_id: str,
        expected_version: int,
        lease_seconds: int = 120,
        patch: Optional[Dict[str, Any]] = None,
        now: Any = None,
    ) -> Tuple[bool, Optional[int]]:
        raise NotImplementedError

    async def finish_embedding_job(
        self,
        job_id: str,
        worker_id: str,
        expected_version: int,
        status: str,
        patch: Optional[Dict[str, Any]] = None,
        now: Any = None,
    ) -> Tuple[bool, Optional[int]]:
        raise NotImplementedError

    async def recover_expired_embedding_jobs(self, now: Any = None) -> int:
        raise NotImplementedError

