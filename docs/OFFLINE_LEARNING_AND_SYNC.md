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
