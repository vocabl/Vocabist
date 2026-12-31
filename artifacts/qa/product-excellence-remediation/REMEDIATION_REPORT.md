# Vocabist — Complete Product Excellence, UX, Functional QA & Remediation Report

**Branch:** `fix/product-excellence-remediation` (based on `main` commit `5727e6818f91df32370da5b95703ad31f0514f26`)
**Date:** 2026-12-31
**Scope:** End-to-end audit and code remediation across Sections 0–17. No production database edits, no credential rotations, no backend deployments, no Google Play publishing, and no changes to FSRS-6, XP rules (`+10`/`+2`), or TTS (`CONTENT_AUDIO_TTS` remains `False`).

> **Evidence Transparency Notice**
> - No uploaded screen recording or screenshot files from 31 December 2026 were present in `/home/antigravity/upload` in this remote environment; audit and fixes were performed directly against the live repository codebase.
> - No physical Android device was connected. Verification consisted of automated Node/Python unit and contract tests, TypeScript typechecking, ESLint, Expo dependency checks, Android/Web bundle exports, and secret scanning.
> - Because `vocabist-api-staging.onrender.com` connects to production Supabase, no live production writes, migrations, or role changes were performed.

---

## Workstream Status Summary

| Workstream | Status | Notes |
| --- | --- | --- |
| 0. Approved Design Direction | **COMPLETE** | Preserved Playful Intelligence palette (`#FAF8F4` / `#0C141D`, Deep Lagoon Teal `#0E6B6E`, Coral-Tangerine, Honey Gold, Mint, `Outfit` + `DM Sans`). |
| 1. Home Page Redesign | **COMPLETE** | Removed `todayLabel()` date heading; moved `WordSpotlight` (now with real IPA phonetics) & `ContinueCard` above compact `DailyGoalCard`; preserved all daily metrics and goal invariants. |
| 2. Reading Experience (`How Language Shapes Thought`) | **COMPLETE** | Added editorial `FeaturedReadingCard` with CEFR badge, reading time, clean title hierarchy, excerpt/reason, and device reading progress bar; softened article lookup scrim and increased line height. |
| 3. Pronunciation & Audio Performance | **PARTIAL** | Tightened server/client timeouts, added negative metadata TTL, monotonic overlap guard, `prefetchWordAudio` (reusing `prepareWords`), and latency telemetry. Cold/cached physical-device ms timings require device testing; TTS remains disabled by policy. |
| 4. Raman AI Markdown Rendering | **COMPLETE** | Built zero-dependency safe AST parser (`markdown.ts`) + native `<MarkdownMessage>` renderer handling headings, bold/italic/strike, lists, quotes, rules, inline/fenced code, math vs currency, and streaming stabilization. |
| 5. Raman AI Learning Quality & Question Validation | **COMPLETE** | Added `validate_exercise` (detecting `"grow"` transitive/intransitive multi-valid-answer MCQs and converting to `multi_select`), deterministic option shuffling, `close_unbalanced_markdown`, `extract_word_candidates` grounding, and message metadata persistence. |
| 6. Paragraph Word Lookup (`navigate`, `growing`, etc.) | **COMPLETE** | Fixed silent-e lemmatization ordering (`navigating` → `navigate` before `navigat`), added irregular lemmas (`better`→`good`, `grew`→`grow`, etc.), checked up to 4 candidates, surfaced `lookup_status: "unavailable"` vs `"not_found"`, skipped caching unavailable responses. Note: seeded `"How Language Shapes Thought"` body does not actually contain the word `"navigate"`; both lookup path and missing-word handling are verified. |
| 7. Word Detail Screen | **COMPLETE** | Fixed sticky CTA overlap using measured `scrollViewportH` & `stickyH` + safe `bottomPad`; added scrolled `topBar` headword + divider; replaced raw `AI_GENERATED`, `%` meter, `"pending verified source"`, `"FSRS-6 review status:"`, and `"low evidence"` with learner-friendly labels while preserving `testID`s and provenance honesty. |
| 8. Community (7 Tabs) | **PARTIAL** | Fixed critical double-`JSON.stringify()` HTTP 422 bug, added `GET /feed/{id}/comments`, aligned all 9 `ALLOWED_GAMES` IDs across UI/backend/SQL, upgraded all 7 tabs with onboarding blurbs, error handling, comments, discussions, follow/join/copy, challenge creation, clickable alerts, and privacy/username validation. **Blocked on prod DB persistence**: `backend/migrations/proposed/041_social_learning_communities.sql` is not yet applied on Supabase (returns HTTP `503` until owner applies it). |
| 9. Notifications & Reminders | **BLOCKED (Native Module)** | Added pure reminder planner (`src/utils/reminders.ts`) with channels, timezone-aware schedules, deduping, and deep links; added honest roadmap copy in Preferences (`es`/`fr`/`de`/`en`). Toggles remain `value={false} disabled` per policy and existing `phase1`/`phase72` tests because `expo-notifications` and `POST_NOTIFICATIONS` are not linked in the current Android build. |
| 10. Admin Panel Missing for Admin Account | **PARTIAL** | Fixed email `.strip().lower()` normalization in `admin_routes.py`, added non-leaking server-side warning logs on denial, keyed `useIsAdmin()` by `user?.user_id` with retry and `refetch`, and wired Profile pull-to-refresh. **Owner verification required**: if the production account is an unverified password account or missing from `ADMIN_EMAILS`/`ADMIN_USER_IDS` on Render, owner must verify email or update server env vars (security invariant preserved; no client-side bypass added). |
| 11. Loading, Empty States & Navigation | **COMPLETE** | Added `Skeleton` loading and retry `EmptyState` views to Library Collections & Tags tabs; verified `Scrollable` scroll-reset wrapper across all screens (including `social/index.tsx`). |
| 12. Data Consistency & Learning Integrity | **COMPLETE** | Fixed stale streak reporting in `/mission`, `/progress`, and `/progress/overview` via `daily_plan.current_streak(...)`; forwarded IPA phonetics in `discover_overview._card()`. FSRS-6, XP (`+10`/`+2`), and pending-review publication gates untouched. |
| 13. Performance & Reliability | **PARTIAL** | Eliminated redundant download checks, tightened timeouts (`word_audio` `4s -> 3s`, `audio.ts` meta `25s -> 7s`, start `8s -> 4.5s`, `wordLookup` `20s -> 12s`), added `prefetchWordAudio` and negative meta TTL. Physical-device timing benchmarks remain pending on-device run. |
| 14. Dark Mode & Visual Polish | **COMPLETE (code-level)** | All new components (`FeaturedReadingCard`, `MarkdownMessage`, compacted `DailyGoalCard`, `WordSpotlight`, upgraded `social/index.tsx`) consume `useTheme()` / `stageTones` tokens only — zero hardcoded theme palettes. Visual verification on API 34 emulator/device remains pending. |
| 15. Testing & Verification | **PARTIAL** | Added `markdown.test.mjs`, `remediation.test.mjs`, and `backend/tests/test_product_remediation.py`. All 468/468 frontend tests, typecheck, lint, `expo install --check`, Android/Web exports, backend pure-module tests, and secret scan pass. Live emulator screenshots and full FastAPI `pytest` run with `httpx` installed require CI/emulator execution. |

---

## Defect-by-Defect Remediation Summary

### A. Home Screen Redesign
- **Defect:** Prominent `todayLabel()` date line consumed top viewport space; oversized `DailyGoalCard` pushed vocabulary discovery and Continue Learning below the fold; `WordSpotlight` lacked IPA phonetics.
- **Root Cause:** `home.tsx` placed `DailyGoalCard` first with `todayLabel()` in header; `discover_overview._card()` omitted `phonetic`, `phonetic_us`, `phonetic_uk`.
- **Files Changed:** `frontend/app/(tabs)/home.tsx`, `frontend/src/components/learning/DailyGoalCard.tsx`, `frontend/src/components/learning/WordSpotlight.tsx`, `backend/discover_overview.py`.
- **Fix:** Removed `todayLabel()` from Home header; reordered first screen to **Greeting + StreakPill + Avatar → `WordSpotlight` (with IPA pill) → `ContinueCard` → compact `DailyGoalCard`** (smaller 68px ring, inline streak, interactive milestone stepper, compact actions row, preserved `<DayMetrics today={today} explain />`).
- **Regression Tests:** `frontend/tests/home.test.mjs`, `frontend/tests/remediation.test.mjs` (#6), `backend/tests/test_product_remediation.py` (`discover_overview._card`).

### B. Reading Experience & Paragraph Word Lookup
- **Defect 1:** `"How Language Shapes Thought"` was cramped inside a half-width bento card on Home.
- **Fix 1:** Created `frontend/src/components/learning/FeaturedReadingCard.tsx` (editorial accent rail, CEFR badge, reading time pill, full title wrapping, excerpt/reason, saved reading progress bar) and adopted it full-width on Home (`sideBySide={hasReviewsDue && !(!rec && reading)}`) and in `frontend/app/read/index.tsx`.
- **Defect 2:** Paragraph lookup showed `"No definition found for 'navigate'"` for silent-e inflections, missing words, or upstream dictionary timeouts.
- **Root Cause:** `_lemma_variants` returned `navigat` before `navigate` and `/lookup` checked only `candidates[:2]`; upstream exceptions returned `{found: false}` identically to genuinely absent words; client cached failed lookups.
- **Files Changed:** `backend/reading_tools.py`, `backend/server.py`, `frontend/src/utils/wordLookup.ts`, `frontend/app/read/[id].tsx`.
- **Fix 2:** Added `IRREGULAR_LEMMAS` (`better`→`good`, `grew`→`grow`, etc.) and `_SILENT_E_TAIL_RE` (`navigating`→`navigate` first); expanded `/lookup` candidate check to `candidates[:4]`; distinguished `lookup_status: "unavailable"` vs `"not_found"`; skipped caching unavailable results; tightened timeout `20s -> 12s`; softened modal scrim (`rgba(11,37,69,0.16)`) and highlighted tapped words.
- **Regression Tests:** `frontend/tests/remediation.test.mjs` (#2, #8), `backend/tests/test_product_remediation.py` (`test_reading_tools_lemmatizes_silent_e_and_irregular_forms`).

### C. Raman AI Markdown & Question-Generation Quality
- **Defect 1:** Assistant responses displayed raw Markdown (`**`, `##`, `-`, `---`, dangling delimiters when truncated).
- **Fix 1:** Created pure safe AST parser `frontend/src/utils/markdown.ts` and native RN renderer `frontend/src/components/raman/MarkdownMessage.tsx` (no HTML/WebView). Wired into `frontend/app/raman.tsx` for both live and history messages. Raised `RAMAN_MODES` `max_tokens` (`700–900`) and added `close_unbalanced_markdown` on the backend.
- **Defect 2:** `"Choose the correct sentence"` MCQ for `"grow"` marked only `"Corn grows faster..."` as correct when `"The farmer grows corn every summer."` is also valid English. `answer_index` defaulted to `0`. `/raman/chat` didn't auto-ground words without `word_id` or persist `exercise`/`follow_ups`.
- **Files Changed:** `backend/raman.py`, `backend/server.py`, `frontend/app/raman.tsx`, `frontend/src/utils/markdown.ts`, `frontend/src/components/raman/MarkdownMessage.tsx`.
- **Fix 2:** Added `validate_exercise` (flags duplicate options, invalid keys, missing explanations, unverified PYQ claims, and converts multi-valid-answer sentence MCQs to `multi_select` with `answer_indices`), deterministic SHA-256 option shuffling, `multi_select` UI checkboxes + `"Check answers"` submit, `extract_word_candidates` auto-grounding, and metadata persistence.
- **Regression Tests:** `frontend/tests/markdown.test.mjs` (8 tests), `backend/tests/test_product_remediation.py` (5 Raman tests).

### D. Audio Performance Report
- **Root Cause:** `word_audio` waited up to `4s` on external `dictionaryapi.dev`/HEAD checks; client waited up to `25s` on metadata and `8s` on start with no prefetch, no negative cache TTL, and no rapid-tap overlap guard.
- **Files Changed:** `backend/server.py`, `frontend/src/utils/audio.ts`, `frontend/src/components/word/PronunciationControls.tsx`.
- **Fix:** Tightened `word_audio` probe/dictionary timeouts (`4s -> 3.0s`), client metadata timeout (`25s -> 7s`), start timeout (`8s -> 4.5s`), speech start timeout (`5s -> 4s`); added `NEGATIVE_META_TTL_MS = 30_000`, monotonic `playSeq` overlap guard, `getLastAudioMetric()` telemetry, and `prefetchWordAudio(wordId)` (delegating disk cache warming to `prepareWords` to keep `saveGeneratedAudio` at its 3 canonical call sites). TTS remains disabled (`CONTENT_AUDIO_TTS = False`).
- **Remaining Limitations:** Real cold-start vs cached millisecond measurements must be captured on a physical Android device against live audio URLs.

### E. Community Implementation Report
- **Critical Defect Found:** `frontend/src/api/social.ts` double-stringified JSON payloads (`JSON.stringify(...)` passed into `api()`, which already calls `JSON.stringify(body)`), breaking `upsertProfile`, `postActivity`, `reactActivity`, `createCommunity`, and `createReport` with HTTP `422`. Also `social_challenges.game_id` SQL `CHECK` constraint only listed 6 of the 9 `ALLOWED_GAMES`, and `GET /feed/{activity_id}/comments` was missing.
- **Files Changed:** `frontend/src/api/social.ts`, `frontend/app/social/index.tsx`, `backend/social_routes.py`, `backend/migrations/proposed/041_social_learning_communities.sql`.
- **Fix:** Removed double-serialization; added `GET /feed/{activity_id}/comments` with block/visibility/private-community checks; synced SQL `CHECK` and UI `CHALLENGE_GAMES` to all 9 real `ALLOWED_GAMES` IDs; upgraded all 7 tabs (`Feed`, `Discover`, `Communities`, `Shared`, `Challenges`, `Alerts`, `Profile`) with onboarding blurbs, toast error handling, comments UI, discussions drawer, follow/join/copy, challenge creation, clickable alerts, username validation (`^[a-z0-9_]{3,32}$`), and privacy toggles. Used reset-aware `ScrollView` from `@/src/components/Scrollable` and avoided `setState` in `useEffect`.
- **Remaining Blocker:** `backend/migrations/proposed/041_social_learning_communities.sql` (26 tables) is not applied to production Supabase yet; backend returns HTTP `503` until the owner approves and applies it.

### F. Notifications & Reminders Report
- **Working Today:** Backend `GET/PATCH /api/preferences` persists notification preferences. Pure planner `frontend/src/utils/reminders.ts` defines Android channels, timezone-aware schedules, deduping, and deep links.
- **Remaining Blocker:** `expo-notifications` is NOT installed in `frontend/package.json`, and `POST_NOTIFICATIONS` is not declared in `frontend/app.json`. Per project policy and `phase1`/`phase72` tests, UI toggles remain honestly disabled (`value={false} disabled`) with clear roadmap copy (`prefs.notifyRoadmap` in `en`/`es`/`fr`/`de`).
- **Next Step to Enable:** Add `expo-notifications` + Android notification icon/channel config + `POST_NOTIFICATIONS` permission in a dedicated native build PR, request permission only when a user enables a reminder, and wire `buildReminderPlan(...)`.

### G. Admin Access Report
- **Root Causes Found:**
  1. `useIsAdmin()` was not keyed by `user?.user_id`, had `retry: false`, `staleTime: 5m`, and was not refreshed on Profile pull-to-refresh.
  2. `admin_routes.is_admin_user` did not `.strip()` email whitespace before matching `ADMIN_EMAILS`.
  3. **Security invariant:** `is_admin_user` intentionally rejects unverified password accounts when `ADMIN_USER_IDS` is unset — preserved untouched.
- **Files Changed:** `frontend/src/api/admin.ts`, `frontend/app/(tabs)/profile.tsx`, `backend/admin_routes.py`.
- **Fix:** Keyed `useIsAdmin()` by `['admin-me', user?.user_id ?? null]` with `retry: 1`, `staleTime: 60_000`, and `refetch` wired to Profile pull-to-refresh; added `.strip().lower()` and non-leaking server-side warning logs when an `ADMIN_EMAILS`-listed user is denied.
- **Owner Verification Needed:** Confirm the admin account's email is verified (`email_verified = true`) or its `user_id` is listed in `ADMIN_USER_IDS` on Render.

### H. Release Readiness & Verification Results
- **Frontend Unit & Contract Tests:** `468 / 468` passed (`0` failed, `0` skipped).
- **TypeScript (`tsc --noEmit`):** Passed (`0` errors).
- **ESLint (`eslint .`):** Passed (`0` errors, `0` warnings).
- **Expo Dependency Check (`expo install --check`):** Passed (`Dependencies are up to date`).
- **Expo Web Export:** Passed (`entry-f726c4576ecd6c9c0844eb5436ad3256.js`, 4 MB).
- **Expo Android Export:** Passed (`entry-3d929594163480cd9bb0853a10e3270d.hbc`, 6.3 MB Hermes bytecode).
- **Backend `py_compile` & Pure Module Tests:** All 8 verification checks passed (including `raman`, `reading_tools`, `discover_overview`, `admin_routes`, `social_store` / `041` SQL parity). Full `pytest` suite requires `httpx` in the Python environment (not installed in default VM `python3`; covered by GitHub Actions CI).
- **Secret Scan (`scripts/secret_check.py`):** Clean (`SECRET_CHECK CLEAN`).
- **Ready for Next Preview Build?** **YES** for preview APK QA once CI passes on `fix/product-excellence-remediation`, with explicit expectations that Community persistence awaits migration `041` and local OS reminders await adding `expo-notifications`.

---

## Invariants Confirmed Untouched
- `backend/fsrs_scheduler.py` — unchanged (FSRS-6 remains sole scheduling/mastery authority).
- `backend/adaptive_learning.py` — unchanged.
- `render.yaml` — unchanged.
- XP rules (`+10` correct / `+2` incorrect) — unchanged.
- `CONTENT_AUDIO_TTS` — remains `False` (no paid TTS introduced).
- Only `backend/migrations/proposed/041_social_learning_communities.sql` (unapplied proposed migration) was edited to match the 9 real `ALLOWED_GAMES` IDs.
