# Vocabist — Personal Vocabulary Ecosystem

- **Base branch:** `ci/pr-quality-gates-hardening` (`ac3fe05933629d83106ca3d2b7114882abd66884`)
- **Feature branch:** `feat/personal-vocabulary-ecosystem`

## Overview
Provides every Vocabist learner with a persistent, private-by-default personal vocabulary home (`/(tabs)/saved` preserving the 5-tab navigation invariant) integrated with canonical Word DNA, FSRS-6, Adaptive Intelligence, Raman AI Companion, and all six Games.

## Data Model (Proposed Migration 039 — NOT applied to staging/prod)
- `public.personal_vocab_entries` — user-scoped entries referencing canonical `public.words(id) ON DELETE SET NULL`; unique `(user_id, normalized_key)` using NFKC + whitespace + lowercase normalization.
- `public.personal_collections` — unified flexible model for both collections and custom lists (`kind IN ('collection', 'list')`), `is_private = true` by default, optional revocable `share_token`.
- `public.personal_collection_items` — ordered membership (`position`).
- `public.personal_tags` & `public.personal_entry_tags` — user-scoped tags with normalized uniqueness.
- `public.personal_import_jobs` — preview/confirm audit records for text and CSV imports.
- Strict `service_role`-only RLS across all 6 tables (`anon`/`authenticated` revoked).
- Files: `backend/migrations/proposed/039_personal_vocabulary_ecosystem.sql`, `_rollback.sql`, `backend/migrations/verify/039_functional_check.sql`.
- Verified on disposable **PostgreSQL 17** (`ALL_PG17_M039_CHECKS_PASSED`).

## API Contracts (`/api/library/*`)
- `GET /overview` — honest counts (`saved`, `practised`, `reviewed`, `mastered`), weekly growth, smart folders, recent activity, suggested next step.
- `GET /words`, `POST /words`, `GET/PATCH/DELETE /words/{entry_id}`, `POST/DELETE /words/{entry_id}/tags[/{tag_id}]` — lazy sync of legacy `/api/saved` bookmarks, duplicate detection, read-only canonical Word DNA snapshot separated from private personal notes.
- `GET/POST /collections`, `GET/PATCH/DELETE /collections/{cid}`, `POST /collections/{cid}/duplicate`, `POST/DELETE /collections/{cid}/items[/{entry_id}]`, `PUT /collections/{cid}/reorder`.
- `POST/DELETE /collections/{cid}/share`, `GET /shared/{token}` — explicit opt-in, read-only, revocable; hides private notes by default; never exposes `user_id`, FSRS progress, or analytics.
- `GET/POST /tags`, `PATCH/DELETE /tags/{tid}`.
- `GET /discover` — recommends unsaved canonical words from related Word DNA, level, and adaptive gaps.
- `POST /import/preview`, `POST /import/confirm` — text/paragraph and CSV import with 64 KB / 200 item caps, duplicate & invalid row detection, and explicit user confirmation.
- `GET /export` — RFC 4180 CSV export with formula-injection neutralization (CWE-1236).
- `POST /collections/{cid}/game` — validates eligible canonical words and per-game minimum counts before starting a server-authoritative game session.

## Security & Authority Boundaries
- **FSRS-6 sole authority:** saving, tagging, importing, organising, or playing games never alters FSRS scheduling or promotes `MASTERED`.
- **Word DNA integrity:** personal notes/meanings/examples/mnemonics live strictly in `personal_vocab_entries` and never overwrite `public.words`.
- **Raman integration:** passing `entry_id` or `collection_id` to `POST /api/raman/chat` injects sanitized, untrusted learner notes separately from verified canonical Word DNA (strictly owner-scoped).
- **Persistence outage safety:** `SupabasePersonalVocabRepository` raises HTTP `503` on DB failures with zero silent fallback to in-memory storage.
- **Sharing limitations:** read-only token links only (no collaborative editing or public indexing).
