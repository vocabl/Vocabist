# Vocabist — Offline Learning & Cross-Device Synchronisation

- **Base branch:** `fix/personal-vocab-final-gate` (`29e9a8ec70c7b6a610ae830af365c9edfb0b83dd`, Draft PR #29)
- **Feature branch:** `feat/offline-learning-sync`

## Architecture Overview
- **Local storage (`frontend/src/offline/engine.ts`, `adapter.ts`):** User-scoped partitioned storage (`vocabist_offline_v1:{user_id}:{bucket}`) keeping packs, outbox, cursor, and conflicts strictly isolated per account. Uses atomic staging-and-verify pack replacement so interrupted downloads never corrupt the last known valid pack.
- **Persistent Outbox:** Stable `operation_id`, deterministic `idempotency_key`, `local_seq`, exponential backoff + jitter (`MAX_OUTBOX_RETRIES = 6`), transient vs permanent classification, auth-expiry pause, and dead-letter visibility. Clearing cached packs never removes pending operations.
- **SyncCoordinator:** Single-flight concurrency lock prevents overlapping syncs; bounded batches (`<= 50`), strict `user_id` filter on push, incremental cursor pull, never reports `synced` while pending operations remain.
- **Backend & Proposed Migration 040 (`backend/offline_sync.py`, `backend/offline_sync_routes.py`):**
  - `user_devices`, `sync_operations`, `sync_conflicts`, `offline_review_events` with strict `service_role`-only RLS and sequence grants.
  - Endpoints: `POST/GET/DELETE /api/sync/devices[/{id}]`, `GET /api/sync/packs[/{id}]`, `POST /api/sync/push`, `GET /api/sync/pull`, `GET /api/sync/conflicts`, `POST /api/sync/conflicts/{id}/resolve`, `GET /api/sync/status`.
  - `SupabaseSyncRepository` raises HTTP `503` on DB failures (zero silent memory fallback).
- **Offline Raman & Games:** `buildOfflineRamanReply` returns honest `offline_deterministic` summaries from downloaded Word DNA (never fakes live AI). `checkOfflineGameEligibility` validates all 6 games against downloaded packs.

## Sync Lifecycle
```mermaid
sequenceDiagram
  participant A as Device A
  participant API as FastAPI /api/sync
  participant DB as PostgreSQL (M040)
  participant B as Device B
  A->>API: POST /devices/register (auth user)
  A->>API: GET /packs/core_canonical (SHA-256 hash)
  A->>A: Study/review offline -> enqueue outbox op
  A->>API: POST /push (batch<=50, idempotency_key)
  API->>DB: Dedupe (user_id, idempotency_key), ignore FSRS/MASTERED/XP overrides
  DB-->>API: applied | duplicate | conflict | rejected
  API-->>A: acks + conflicts + server_time
  B->>API: GET /pull?device_id=B&cursor=0
  API->>DB: List sync_operations > cursor for user_id
  DB-->>API: Incremental delta + next_cursor
```

## Authority & Security Boundaries
- **FSRS-6 sole authority:** Client-supplied `next_review_at`, `interval`, `srs_stability`, `srs_difficulty`, `status: MASTERED`, `xp_awarded`, and `user_id` are stripped and reported in `ignored_fields`.
- **XP RPC dependency:** `public.increment_user_xp` (Migration 031) remains untouched; sync acks report `xp_status: "deferred_owner_rpc_pending"`.
- **Revoked devices:** Revocation immediately blocks `/push`, `/pull`, and automatic re-registration (`403`).
- **Residual local storage limitation:** Uses partitioned `AsyncStorage` (no new native SQLite/encryption package added); passwords/tokens remain solely in secure auth storage.

## Reliability Hardening (`fix/offline-learning-reliability`)

### Authoritative FSRS-6 Offline Review Reconciliation
- Policy: `fsrs6_deterministic_event_replay_v1` (`backend/offline_sync.py:reconcile_offline_reviews`, wired into `POST /api/sync/push` for `op_type == "review_event"`).
- Events for `(user_id, word_id)` are deterministically sorted by `(client_ts ASC, client_seq ASC, idempotency_key ASC)` and replayed through `fsrs_scheduler.Scheduler(enable_fuzzing=True).review_card(...)` with a caller-derived deterministic `fuzz_key = f"{user_id}:{word_id}:{client_ts}:{idempotency_key}"`.
- Because replay is deterministic and commutative across arrival orders, two devices reviewing the same word offline converge to the exact same `card_state`, `stability`, `difficulty`, `due`, and `next_interval_days` regardless of sync order.
- Client timestamps more than `300s` in the future (or unparseable) are clamped to server time (`clock_skew_clamped: true`).
- Invalid ratings (outside `1..4` or boolean), negative/non-numeric `response_ms`/`client_seq`, and missing `word_id` are rejected cleanly without crashing.
- The reconciliation audit record is stored in `sync_operations.ack_payload["fsrs_reconciliation"]` and returned on both initial and duplicate acks — keeping proposed Migration 040 schema constraints unchanged (`offline_review_events.reconciliation_status` stays within `'accepted' | 'deferred_out_of_order' | 'duplicate'`).

### Download Integrity, Game Session Recovery & Sync Cursor
- `OfflineDatabase.savePackAtomic` verifies `local_checksum` when provided, rejects mismatched/corrupted updates while preserving the last known-good pack, and tracks/cleans `pack_tmp_*` staging keys in `finally` plus `cleanupStagingPacks(userId)`.
- Offline game sessions for all 6 games (`match_cards`, `memory_cards`, `speed_blitz`, `word_builder`, `crossword`, `gravity_challenge`) persist per `user_id` with explicit statuses (`active`, `paused`, `interrupted`, `completed`, `abandoned`). `markActiveGameSessionsInterrupted(userId)` flags interrupted sessions on relaunch; `clearCachedPacksOnly` preserves pending outbox operations and interrupted game sessions.
- `SyncCoordinator.syncNow` enforces monotonic cursor progression (`Math.max(cursor, pullRes.next_cursor)`) and leaves cursor untouched on push failure.

### Local Storage Evaluation: Partitioned AsyncStorage vs. Expo SQLite
- **Decision:** Retain partitioned `AsyncStorage` (`vocabist_offline_v1:{user_id}:{bucket}`) for this milestone rather than adding `expo-sqlite`.
- **Rationale:** Adding a new native dependency (`expo-sqlite`) requires updating `package-lock.json` and rebuilding native iOS/Android binaries (not buildable/verifiable in this Linux CI environment). With strict per-user key partitioning, atomic staging-and-verify pack writes, checksum verification, staging cleanup, and bounded outbox batches, reliability guarantees are satisfied without introducing native build risk.
- **Honest limitations:** Non-credential offline data is **not** encrypted at rest (auth tokens remain in secure storage), and very large multi-thousand-word libraries would eventually benefit from migrating the local index to `expo-sqlite` once native EAS/Xcode/Android build verification is part of CI.

