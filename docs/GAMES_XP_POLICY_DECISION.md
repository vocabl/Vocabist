# Games XP policy — product decision

**Status: PENDING OWNER APPROVAL.** Nothing in this document is implemented. No XP policy,
XP balance, RPC or FSRS behaviour was changed.

## Current behaviour (verified 2027-01-01, `main` bba212f plus this branch)

| Surface | What it does |
|---|---|
| `POST /api/games/sessions/{id}/attempt` | Scores the answer for the game only. Response has `fsrs_mastery_modified: false`; no `xp_awarded` (treated as 0). |
| `POST /api/games/sessions/{id}/complete` | Returns `xp_awarded: 0`, `xp_status: "deferred_owner_rpc_pending"`, `fsrs_mastery_modified: false`. |
| `GET /api/games/stats` | `xp_status: "deferred_owner_rpc_pending"`, `fsrs_mastery_modified: false`. |
| Tables written by games (`games_repo.py`) | Only `game_sessions`, `game_attempts`, `game_daily_challenges`. |
| Repository calls from game routes (`server.py`) | Reads `find_published_words` and `get_all_progress` (to choose words); writes only two analytics events (`game_attempt_answered`, `game_session_completed`). No code reads those events to award XP. |
| XP writers | `increment_user_xp`, `award_xp_idempotent` and `upsert_word_progress` are never called from game code. |
| Frontend | No client-side XP calculation for games. |

Evidence: `backend/tests/test_games_xp_policy.py`.
- It plays all nine games through the HTTP API (create session, attempt, complete, then stats). The XP and progress writers are replaced with tripwires that fail the test if called.
- It asserts `xp_awarded == 0`, `fsrs_mastery_modified == false`, no tripwire call, and an unchanged XP balance.
- It also checks statically that `games.py` and `games_repo.py` contain no XP or progress writer.

Vocabulary practice XP is unchanged: +10 for a correct answer, +2 for an incorrect one, through `award_xp_idempotent` (migrations 043 and 044).

## Option A — games stay non-rewarding practice (current)

- **Pros:**
  - No risk of XP inflation or farming, and nothing new to maintain.
  - The XP leaderboard and streaks keep meaning "studied vocabulary".
- **Cons:**
  - Learners may feel that game time "does not count".
- **Work needed:**
  - Make the message explicit in the app, e.g. "Games are practice: they don't add XP or change your review schedule".
  - Remove the `deferred_owner_rpc_pending` wording once decided (rename it to `not_rewarded`).

## Option B — games award XP under an owner-approved policy

Everything below is a proposal for discussion; none of it is implemented.

- **Reward amounts:** keep games below vocabulary practice so games are not the cheapest XP source. Example: +2 for each correct first-try answer and +0 for a wrong one. Alternatively, a flat completion reward scaled by accuracy (e.g. 5 XP at ≥ 75 % accuracy).
- **Completion vs correct answers:**
  - Per-answer rewards are finer but easier to farm with the easy difficulty.
  - A completion reward needs a minimum number of items and a minimum duration.
  - Recommendation: a completion reward only, computed on the server from stored attempts.
- **Idempotency and replay:**
  - Award through the existing `award_xp_idempotent` with a key per session (`game:{session_id}:complete`), so retries, double taps and `/replay` cannot award twice.
  - A replayed session gets a new session id and counts against the cap.
- **Daily caps and abuse prevention:**
  - A daily game-XP cap per user (e.g. 30 XP).
  - No XP for `relaxed` sessions or hints-only solves.
  - The existing per-minute session and attempt rate limits stay in place.
  - Server timing is already recorded (`response_ms`); reject implausible response times.
- **Server ownership:** only the backend decides and writes XP. The client displays the returned `xp_awarded`. No client-side calculation.
- **FSRS:** **No.** Games keep `fsrs_mastery_modified: false`, and FSRS-6 stays the only scheduling and mastery authority. Game results may keep feeding the adaptive practice signals they already emit.
- **Analytics and user explanation:**
  - Log `game_xp_awarded` with amount, session and cap state.
  - Show "+N XP (daily game limit: X/30)" on the summary screen, and explain the cap in Help.
- **Subscriptions:** no change to entitlements or pricing; game XP would be the same for every tier.
- **Rollout:** behind a server flag, default off; a migration is needed only if a cap table is added.

## Decision

- [ ] Option A: keep 0 XP (and update the wording)
- [ ] Option B: implement with the amounts, cap and completion rule chosen above

Owner: ____________  Date: ____________
