# Safe Operator Runbooks — Community Migration 041, Admin Access & Local Reminders

These actions require explicit owner approval because they touch production-connected Supabase (`vocabist-api-staging.onrender.com` shares production Supabase), Render environment variables, or a native Android rebuild.

---

## 1. Community Migration `041_social_learning_communities.sql` — Schema Audit & Apply Procedure

### Independent Static Audit Summary (`backend/migrations/proposed/041_social_learning_communities.sql`)
- **Tables:** 26 additive tables (`CREATE TABLE IF NOT EXISTS`), all referencing `public.users(user_id) ON DELETE CASCADE` and (where applicable) `public.personal_collections(id) ON DELETE SET NULL` (depends on migrations `003` and `039`).
- **RLS & Privileges:** All 26 tables enable Row Level Security, execute `REVOKE ALL ... FROM PUBLIC, anon, authenticated`, grant CRUD solely to `service_role`, and attach a `service_role`-only `FOR ALL` policy. Matches repo security convention.
- **XP & FSRS-6 Invariants:** Does **not** touch `public.increment_user_xp` or FSRS-6 review tables. `social_challenge_results.xp_status` defaults to `'deferred_owner_rpc_pending'`. `community_packs.review_status` defaults to `'pending_review'`.
- **Game ID Parity:** All 9 `ALLOWED_GAMES` in `backend/social_store.py` match the SQL `CHECK` constraint on `public.social_challenges.game_id` (`match_cards`, `memory_cards`, `speed_blitz`, `word_builder`, `crossword`, `gravity_challenge`, `rapid_fire`, `guess_the_image`, `daily_treasure_hunt`).
- **Minor Schema Notes Discovered (Non-Blocking for Apply):**
  1. `social_activities.community_id text` lacks a foreign key constraint to `public.communities(id)` because `communities` is defined later in the file. Consider adding a follow-up `ALTER TABLE ... ADD CONSTRAINT ... FOREIGN KEY` migration later.
  2. `community_discussions.accepted_reply_id text` lacks a foreign key constraint to `public.community_replies(id)`.
  3. `social_profiles.allow_requests` and `allow_messages` are `text` enums (`'everyone'|'followers'|'none'` and `'everyone'|'connections'|'none'`), not booleans.
  4. `shared_collections.visibility` allows `('private','friends','community','public')` — **fixed in `frontend/app/social/index.tsx`** (changed `'followers'` to `'friends'`).
  5. `social_profiles.show_in_rankings` defaults to `true` in SQL vs `false` in the frontend create-profile form (UI is more privacy-conservative).

### Safe Owner Apply & Verify Procedure (Manual Only)
1. **Fresh Backup First:** Run GitHub Actions workflow `.github/workflows/prod-full-db-backup.yml` and confirm green artifact.
2. **Read-Only Precheck:** Run `.github/workflows/prod-db-031-044.yml` with `stage=precheck`. Verify:
   - `public.users` and `public.personal_collections` exist.
   - Baseline `users_total_xp` and `profiles_total_xp` recorded.
   - `to_regclass('public.social_profiles') IS NULL`.
3. **Apply in Transaction (once approved):**
   ```bash
   psql "$DB_URI" -X -v ON_ERROR_STOP=1 --single-transaction \
     -f backend/migrations/proposed/041_social_learning_communities.sql
   ```
4. **Post-Apply Verification Queries:**
   ```sql
   SELECT count(*) AS social_tables
   FROM pg_tables
   WHERE schemaname = 'public'
     AND tablename IN (
       'social_profiles','social_follows','social_connections','social_blocks','social_mutes',
       'social_activities','social_activity_reactions','social_activity_comments',
       'communities','community_members','community_invites','community_spaces',
       'community_discussions','community_replies','shared_collections',
       'shared_collection_collaborators','community_packs','social_challenges',
       'social_challenge_participants','social_challenge_results','social_notifications',
       'social_achievements','social_mentorships','social_direct_messages',
       'social_reports','social_moderation_audit'
     ); -- expect 26

   SELECT count(*) AS rls_enabled
   FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
   WHERE n.nspname = 'public' AND c.relrowsecurity = true
     AND c.relname LIKE 'social_%' OR c.relname IN ('communities','community_members','community_invites','community_spaces','community_discussions','community_replies','shared_collections','shared_collection_collaborators','community_packs');

   -- Confirm XP unchanged:
   SELECT count(*) AS users_rows, coalesce(sum(xp), 0) AS users_total_xp FROM public.users;
   ```
5. **API Smoke Verification:** Confirm authenticated `GET /api/social/feed` returns HTTP `200` (not `503`), `PUT /api/social/profile` persists cleanly, and a second user cannot read private profiles/communities.

---

## 2. Admin Panel Render Environment Configuration

### Exact Env Vars (`backend/admin_routes.py`, `render.yaml`)
- **`ADMIN_EMAILS` (Required):** Comma-separated admin email addresses (trimmed & lowercased automatically). If unset or empty, `is_admin_user()` always returns `False`.
- **`ADMIN_USER_IDS` (Optional extra lock):** Comma-separated `user_id` values.
  - If **set**: account must match **both** `ADMIN_EMAILS` and `ADMIN_USER_IDS`.
  - If **unset**: password accounts with `email_verified = false` are explicitly **denied** (security invariant — do not disable).

### Verification Checklist for Owner
1. In Render dashboard → `vocabist-api-staging` → **Environment**, verify `ADMIN_EMAILS` includes the exact admin email.
2. Check Render logs for `"Admin email allowlist matched but access denied..."` (added in `backend/admin_routes.py`, never leaks allowlists to clients).
3. If denied for unverified password account: either complete email verification (`email_verified = true`) or set `ADMIN_USER_IDS` to the admin's verified `user_id`.
4. Confirm security: sign in as a regular learner and verify:
   - `GET /api/admin/me` returns `{"is_admin": false, ...}`.
   - `GET /api/admin/dashboard` returns HTTP `403`.
   - Navigating directly to `/admin` redirects back to `/(tabs)/profile`.

---

## 3. Native Local Reminders (`expo-notifications` SDK 57)

### Required Config Changes (Dedicated Native Build PR)
1. Install exact SDK-57 bundled version in `frontend/package.json`:
   ```bash
   npx expo install expo-notifications
   ```
   (Resolved in `node_modules/expo/bundledNativeModules.json:73`: `"expo-notifications": "~57.0.26"`.)
2. Update `frontend/app.json`:
   - Add `"expo-notifications"` to `expo.plugins` (with monochrome notification icon + teal accent `#0E6B6E`).
   - Add `"POST_NOTIFICATIONS"` to `expo.android.permissions` (required on Android 13+ / API 33+).
3. Implement `LocalNotificationDriver` wrapping `expo-notifications` and pass it into the already-built, tested `syncLocalReminders(driver, prefs)` in [reminderScheduler.ts](file:///home/antigravity/vocabl/Vocabist/frontend/src/utils/reminderScheduler.ts).
4. Only after the native build ships, flip `nativeRemindersAvailable()` to `true` and update `app/preferences.tsx` + `tests/phase1.test.mjs` / `tests/phase72.test.mjs`.
