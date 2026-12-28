# Vocabist — Games & Interactive Learning Ecosystem

Branch: `feat/vocabist-games-learning` (base: `feat/raman-ai-learning-companion` at `0429f5947a4e98dc90dabcd331144af9f43edc36`).

## Overview
A mobile-first Games Hub integrated into Vocabist's navigation (`Practice → Games`, `/games`) with **six fully playable vocabulary games** sharing a single registry, word-selection pipeline, authoritative server-side scoring engine, adaptive signal logging, and Vocabist design tokens (Midnight Navy, Warm Ivory, Muted Gold, Cormorant Garamond, DM Sans).

## Six Playable Games
1. **Match Cards (`match_cards`)** — Shuffled word ↔ definition pairs (synonym mode at Hard), unambiguous 1-to-1 matching, hints, immediate feedback.
2. **Memory Cards (`memory_cards`)** — Face-down pair matching across compact mobile grids (4/6/8 pairs) with anti-exploit `max_open_cards = 2` lock, reduced-motion respect, and hints.
3. **Speed Blitz (`speed_blitz`)** — Single-word recognition with configurable countdown timer, timeout handling, streaks, and an untimed **Relaxed** toggle.
4. **Word Builder (`word_builder`)** — Construct target words from shuffled letter tiles with undo/clear, hints, and length progression by difficulty.
5. **Crossword (`crossword`)** — Real intersection-based crossword generator (`build_crossword_grid`) with strict grid validation (no collisions, no duplicates, no unintended touching words) and controlled fallback retry.
6. **Gravity Challenge (`gravity_challenge`)** — Real falling-word game loop with gradual speed ramp, lives, pause/resume, timer cleanup, and reduced-motion fallback.

## Shared Architecture & Learning Intelligence
- **Backend engine:** `backend/games.py` (`GAME_REGISTRY`, `FUTURE_GAME_BACKLOG`, `select_eligible_words`, `recommend_difficulty`, `build_crossword_grid`, `GameStore`).
- **Word selection:** Uses canonical Word DNA (`public.words`, validated `backend/word_bank.json` fallback when DB is empty). Prioritizes due/weak words from learner progress. Pending-review M1.6 Indian exam content is never auto-approved.
- **Adaptive difficulty:** Uses multi-session accuracy & hint history (`recommend_difficulty`); never jumps from a single error.
- **FSRS-6 authority:** Games **never** modify FSRS intervals or promote a word to `MASTERED` (`fsrs_mastery_modified: false`). Validated answers emit `game_attempt_answered` and `game_session_completed` via `repo.log_event`.
- **XP RPC dependency:** The historical owner-only `public.increment_user_xp` SQL issue (see migration 031) remains unresolved. Games do **not** invent or modify it; summaries honestly report `xp_awarded: 0` and `xp_status: "deferred_owner_rpc_pending"`.

## API Endpoints (all authenticated, user-scoped)
- `GET /api/games/registry` — 6 playable games + future backlog
- `GET /api/games/hub` — featured game of the day, daily challenge, categories, recent sessions, stats, backlog
- `GET /api/games/stats` — personal bests, accuracy trend, favourite game, areas needing improvement, recommended difficulty
- `GET /api/games/history` — authenticated user's own session history
- `POST /api/games/sessions` — create server-validated session (rate limited 20/min)
- `GET /api/games/sessions/{session_id}` — owner-only (404 for other users)
- `POST /api/games/sessions/{session_id}/attempt` — authoritative server-side validation, duplicate rejection, adaptive event
- `POST /api/games/sessions/{session_id}/hint` — tracked hint with score penalty
- `POST /api/games/sessions/{session_id}/state` — `pause` / `resume` / `abandon`
- `POST /api/games/sessions/{session_id}/complete` — server-computed summary (ignores client-submitted scores)
- `POST /api/games/sessions/{session_id}/replay` — fresh session matching previous game & difficulty

## Proposed Migration 037 — Live PostgreSQL 17.12 Validation
- Files: `037_vocabist_games.sql`, `037_vocabist_games_rollback.sql`, `verify/037_functional_check.sql`.
- Validated live on a fresh disposable `postgres:17` container (**PostgreSQL 17.12**) after `001`–`003` and proposed `036`: clean install, functional check, idempotency, CHECK constraints (`game_id`, `completed_at`, `accuracy`), transactional `anon`/`authenticated` privilege blocks, `service_role` read, cascade delete, rollback, and reinstall.
- **Remains proposed and unapplied in staging/production.**

## Future Game Backlog (preserved, not implemented)
- Rapid Fire (`rapid_fire`)
- Guess the Image (`guess_the_image`)
- AI Escape Room (`ai_escape_room`)
- Daily Treasure Hunt (`daily_treasure_hunt`)
- Diagram Labeling (`diagram_labeling`)
- Timeline Builder (`timeline_builder`)
- Map Challenge (`map_challenge`)
- Sudoku-style Logic (`sudoku_logic`)
- **Raman Quest** (`raman_quest`) — marked `proposed_requires_product_confirmation` (not formally approved).

## Known Limitations
- `public.increment_user_xp` remains an owner-controlled production RPC dependency.
- Live DB persistence uses `GameStore` in-memory until proposed Migration 037 is approved and wired to Supabase repositories.
- Full offline sync queue for games is outside the existing architecture; network errors show retryable states cleanly.
- `frontend/node_modules` is not preinstalled in this VM; TypeScript (`tsc --noEmit`) and ESLint run in CI.
