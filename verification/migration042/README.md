# Migration 042: local execution evidence

Disposable database only: PGlite 0.6.4 (PostgreSQL 19 compiled to WASM, in-memory, inside Node).
Not Supabase, not production, nothing persisted. Supabase runs PostgreSQL 15/17; CHECK-constraint
behaviour used here is the same.

Setup per run: roles `anon`, `authenticated`, `service_role`; stub `public.users` and `public.words`;
the real `037_vocabist_games.sql` and `038_games_persistence_hardening.sql`; a `public.social_challenges`
table with the exact `game_id` CHECK from `041_social_learning_communities.sql`.

Run (needs `npm install @electric-sql/pglite` in a scratch directory, not in the app):

```bash
node pg042_check.mjs  <repo>/backend/migrations/proposed
EXTRA_LEGACY=1 node pg042_check.mjs <repo>/backend/migrations/proposed
node pg042_verify.mjs <repo>/backend/migrations/proposed <repo>/backend/migrations/verify
```

Results: `local_pglite_results.txt`. With the original files from `main` (e988329) two defects showed:
a second legacy CHECK survived the forward migration (`legacy_game_id_chk=6` after 042), and the
rollback narrowed `social_challenges` to six games, failing on a `guess_the_image` row that 041 allows.
Both are fixed in this branch.
