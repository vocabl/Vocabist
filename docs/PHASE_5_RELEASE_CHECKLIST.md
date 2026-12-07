# Phase 5 release checklist: Personal Learning Intelligence

Nothing here was deployed. No production migration was applied and no production data was changed. All commits
carry `[skip render]`.

## What ships

| Area | Docs |
|---|---|
| Vocabulary knowledge graph (connected words with learner states) | `VOCABULARY_KNOWLEDGE_GRAPH.md` |
| Personal learning paths | `PERSONAL_LEARNING_PATHS.md` |
| Adaptive practice: recommendations, confusion evidence, per-question "why" | `ADAPTIVE_PRACTICE.md` |
| Contextual English scenarios with editorial review | `CONTEXTUAL_ENGLISH.md` |
| Personalised reading and after-reading vocabulary | `READING_INTELLIGENCE.md` |
| Pronunciation and speaking capability audit (not implemented) | `PRONUNCIATION_STUDIO.md` |
| Home: recommendation, learning path, read next (`GET /home/next`) | this file |

New publish rule: `SELF_RELATION` (blocking). The word bank was fixed for 4 self-references and 1 inflection;
its 210 words remain in REVIEW.

## Database: migration 022

`backend/migrations/022_learning_paths_and_scenarios.sql`

- **Adds** the tables `learning_paths` and `scenarios`, with RLS enabled and no client-role privileges.
- **Adds** the functions `create_learning_path`, `set_learning_path_status` and `set_scenario_status`. They are
  SECURITY INVOKER with a pinned search_path and are executable by `service_role` only.
- **Additive.** No existing row changes. It is safe to run twice, and it requires 018.
- **Previous API.** The previous API ignores the new tables, so 022 is safe before the deploy.
- **New API without 022.** Paths and scenarios report "not available" (HTTP 503, or `available: false`). Everything
  else works.

Order for this release (full order in `SECURITY_RELEASE_CHECKLIST.md`): 010-019, 021 and 022 before the deploy
(skip those already applied); 020 after.

## Manual steps (need your access)

1. Supabase: back up, or note the point-in-time-recovery window.
2. Supabase SQL editor: run `022_learning_paths_and_scenarios.sql` (and 021 if it is not applied yet), then
   `NOTIFY pgrst, 'reload schema';`.
3. Verify:
   `SELECT relname, relrowsecurity FROM pg_class WHERE relname IN ('learning_paths','scenarios');` should return true
   for both. Re-run queries 1-6 of `SUPABASE_SECURITY_VERIFICATION.md`; they should return no rows.
4. Render: manual deploy of the final `main` commit. No new environment variable is needed.
5. Smoke tests with a test account:
   - `GET /api/paths` returns `available: true`. Creating a path twice with the same `request_id` returns one path.
   - `GET /api/words/<id>/connections` returns 200.
   - `GET /api/practice/recommendations` returns 200.
   - `GET /api/articles/recommended` returns 200.
   - `GET /api/home/next` returns 200.
6. Scenarios (editorial):
   - In Admin, open Scenarios and choose "Import curated scenarios (as REVIEW)".
   - Read each one and publish the ones you approve. Learners see none until you publish.
7. App: install the CI APK, then open a word, then "Explore connected words"; create a path from Practice, then
   Learning paths; open Real-world English after step 6.

## Rollback

Roll the API back on Render. Migration 022 can stay; the old API does not use it. To remove it after the rollback,
drop the three functions and the two tables. Nothing else depends on them.

## Known limitations

- **Small published vocabulary.** In a fresh database the 20 seed words have no editorial edges between them, so
  their connections are only same-topic words. Paths broaden to other topics when a goal has fewer than 3 unmastered
  words. Production has more published words, but the 210-word bank is still unreviewed.
- **Not in the relationship data.** Phrasal verbs, related expressions and "similar contexts" are not stored, so
  they are not shown.
- **Confusion evidence starts with this release.** Answers recorded before it carry no `confused_with`.
- **Speaking is not implemented** (no ASR or assessment provider): see `PRONUNCIATION_STUDIO.md`.
- **Mongo backend.** Paths and scenarios need PostgreSQL. On `DB_BACKEND=mongo` they report unavailable.
- **Testing.** Emulator smoke test only; no physical-device test.
