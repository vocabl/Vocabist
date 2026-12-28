# Vocabist — Games & Interactive Learning Ecosystem (Hardened)

- **Games branch (PR #24, untouched):** `feat/vocabist-games-learning` (`495543889010d2caed246632f9a51a442cd4207c`)
- **Hardening branch:** `fix/games-persistence-hardening`

## Persistent Repository Architecture (`backend/games_repo.py`)
- **`SupabaseGameRepository`** is the production/staging default (no silent fallback to in-memory storage). If Supabase is unavailable or a write fails, APIs return **HTTP `503`** (`GamePersistenceError`) instead of falsely reporting durable persistence.
- **`InMemoryGameRepository`** is an explicit test/local-dev adapter activated only when `GAMES_PERSISTENCE_BACKEND=memory` is explicitly set.
- **Multi-worker & restart safety:**
  - Full client `payload` and server-only `answer_key` are persisted in `public.game_sessions` (Migration 038). Any worker can load, resume, validate, or complete a session after a backend restart.
  - `answer_key` is strictly stripped from all public API responses.
  - **Optimistic concurrency control (`version`):** Updates require `.eq("version", cur_ver)`, retrying once on conflict and returning **HTTP `409`** (`GameConflictError`) if contended.
  - **Idempotency keys (`idempotency_key`):** Duplicate retries on `POST /api/games/sessions/{id}/attempt` return the persisted `response_payload` (`idempotent_replay: true`) without re-scoring or logging duplicate adaptive events. Enforced by unique partial index `game_attempts_session_idempotency_uidx`.
  - **Session expiration (`expires_at`):** Default 24-hour TTL; expired sessions reject attempts and resumes cleanly.
  - **Replay lineage (`replayed_from_session_id`):** Links replayed sessions to their source session without duplicating previous records.
  - **Bounded pagination:** `GET /api/games/history?limit=&offset=` caps page size at 100; stats use a bounded 200-session window.

## Database Schema (Proposed Migrations 037 + 038)
- `037_vocabist_games.sql` — untouched (preserves PR #24 evidence). Creates `game_sessions`, `game_attempts`, `game_daily_challenges` with RLS (`service_role` only; `anon`/`authenticated` revoked).
- `038_games_persistence_hardening.sql` — additive extension adding:
  - `game_sessions`: `current_streak`, `completed_item_ids` (jsonb array CHECK), `payload` (jsonb object CHECK), `answer_key` (jsonb object CHECK), `version` (`>= 1`), `replayed_from_session_id` (FK ON DELETE SET NULL), `expires_at`.
  - `game_attempts`: `idempotency_key`, `response_payload` (jsonb object CHECK), unique partial index `game_attempts_session_idempotency_uidx`.
  - Index `game_sessions_user_status_completed_idx` for stats/history queries.
- Both validated live on disposable `postgres:17` (**PostgreSQL 17.12**), including optimistic locking, duplicate `idempotency_key` rejection, JSONB CHECKs, replay FK `ON DELETE SET NULL`, transactional `anon`/`authenticated` blocks, `service_role` reads, cascade delete, rollback (`038` → `037`), and reinstall.
- **Neither migration has been applied to staging or production.**

## Session Lifecycle & Resume Rules
- `active` ↔ `paused` (resumable across workers/restarts until `expires_at`).
- `completed` (idempotent summary return; no further attempts).
- `abandoned` (terminal; must start a new session or replay).
- Expired sessions (`expires_at < now()` while not finished) must be restarted via a new session.

## FSRS-6 & XP Integrity
- **FSRS-6 sole authority:** Games never modify FSRS intervals or promote words to `MASTERED` (`fsrs_mastery_modified: false`). Validated answers emit `game_attempt_answered` and `game_session_completed` via `repo.log_event`.
- **XP RPC dependency:** The historical owner-only `public.increment_user_xp` SQL issue (migration 031) remains unresolved. Games do **not** invent or modify it; summaries honestly report `xp_awarded: 0`, `xp_status: "deferred_owner_rpc_pending"`.

## Offline Limitations
- Vocabist does not have a dedicated offline game sync queue. When offline or during a DB outage (`503`), the UI surfaces retryable error states rather than claiming server persistence. Attempt requests carry `idempotency_key` so retries after transient disconnects are safe against duplicate scoring.
