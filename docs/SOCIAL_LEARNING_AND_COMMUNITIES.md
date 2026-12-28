# Vocabist — Social Learning, Communities & Collaborative Vocabulary

- **Base branch:** `fix/offline-learning-reliability` (`32801c759257d00b27cb5ed1b68ea06b2101cee8`, Draft PR #31)
- **Feature branch:** `feat/social-learning-communities`

## Architecture
- **Database (Proposed Migration 041):** `backend/migrations/proposed/041_social_learning_communities.sql` (+ rollback + `verify/041_functional_check.sql`). Defines 26 normalized tables with strict `service_role`-only RLS (`PUBLIC`, `anon`, `authenticated` revoked).
- **Backend:**
  - `backend/social_store.py` — domain enums/validators, `fence_untrusted_social_text`, `sanitize_public_profile`, `compute_server_challenge_score`, `BaseSocialRepository`, `InMemorySocialRepository` (`SOCIAL_PERSISTENCE_BACKEND=memory` for tests only), `SupabaseSocialRepository` (default; HTTP `503` on outage, zero silent memory fallback).
  - `backend/social_routes.py` — mounted under `/api/social/*` in `backend/server.py`, reusing `admin_routes.is_admin_user` for moderation endpoints.
- **Frontend:**
  - `frontend/src/api/social.ts` — typed API client.
  - `frontend/app/social/index.tsx` — dedicated Social Hub (`/social`) with nested sections (`Feed`, `Discover`, `Communities`, `Shared`, `Challenges`, `Alerts`, `Profile`), linked from Profile (`frontend/app/(tabs)/profile.tsx`) so the 5-tab bar stays uncrowded.

## Core Security & Integrity Boundaries
- **Profile Privacy:** Public profile APIs never return `email`, private vocabulary notes, review history, or FSRS-6 state. `private` and `followers` visibility levels are enforced server-side.
- **Blocking:** Bidirectional block overrides following, connection requests, DMs, feed visibility, reactions, comments, and profile lookups.
- **Community RBAC:** `owner > admin > moderator > member` enforced server-side; owners cannot be demoted or banned; moderators cannot assign equal/higher roles.
- **Community Packs Provenance:** User-created packs always start as `provenance="community_contributed"` and `review_status="pending_review"` and cannot self-verify as official Vocabist/exam content.
- **Challenges & Leaderboards:** Restricted to the 6 existing Vocabist games; scores are computed server-side (`compute_server_challenge_score`); duplicate submissions are deduplicated by `(challenge_id, user_id, idempotency_key)`; `xp_status="deferred_owner_rpc_pending"`; `fsrs_modified=false`; `show_in_rankings=false` opts out cleanly.
- **Mentorships:** `share_progress_consent` defaults to `false`; only the learner may grant or revoke consent.
- **Raman Safety:** Community discussion text is fenced inside `<untrusted_community_content>` and flagged when prompt-injection patterns appear.
- **Direct Messaging:** Minimal 1:1 thread foundation with block + `allow_messages` privacy checks. Explicitly reports `e2ee: false` (no custom encryption claims).
- **Moderation:** Admin-only report queue (`GET /api/social/moderation/reports`, `POST /api/social/moderation/reports/{id}/resolve`) with immutable `social_moderation_audit` log.

## API Inventory (`/api/social/*`)
- Profiles: `PUT /profile`, `GET /profiles/me`, `GET /profiles/{id_or_username}`
- Relationships: `POST/DELETE /follow/{id}`, `POST /connections/request/{id}`, `POST /connections/{id}/respond`, `DELETE /connections/{id}`, `GET /connections`, `POST/DELETE /block/{id}`, `POST/DELETE /mute/{id}`
- Feed: `POST /feed`, `GET /feed`, `POST /feed/{id}/react`, `POST /feed/{id}/comments`, `DELETE /feed/{id}`
- Communities & Discussions: `POST/GET /communities`, `GET /communities/{id}`, `POST /communities/{id}/join`, `POST /communities/{id}/members/{uid}/role`, `POST /communities/{id}/spaces`, `POST/GET /communities/{id}/discussions`, `POST /discussions/{id}/replies`, `PATCH /discussions/{id}/moderate`
- Collaborative Vocab & Packs: `POST/GET /collections`, `POST /collections/{id}/collaborators`, `POST /collections/{id}/copy`, `POST/GET /communities/{id}/packs`
- Challenges & Leaderboards: `POST/GET /challenges`, `POST /challenges/{id}/join`, `POST /challenges/{id}/results`, `GET /leaderboards`
- Notifications, Mentorships & DMs: `GET /notifications`, `POST /notifications/{id}/read`, `POST /notifications/read-all`, `POST /mentorships/request/{mentor_id}`, `PATCH /mentorships/{id}`, `POST/GET /messages/{peer_id}`
- Safety & Discovery: `POST /reports`, `GET /moderation/reports`, `POST /moderation/reports/{id}/resolve`, `GET /discover`

## Known Limitations & Owner Actions
- Native push notifications require EAS/FCM/APNs configuration (in-app notifications implemented).
- No E2EE for DMs (`e2ee: false`).
- `public.increment_user_xp` (Migration 031) remains untouched/deferred.
- Proposed Migration 041 has not been applied to staging or production.
- Upstream `react-native-svg@15.15.4` npm audit (`css-what` / `domutils`) remains unchanged and documented.

## Security & Privacy Hardening (`fix/social-learning-security-hardening`)
1. **Private community pack access & offline revocation:** `GET /api/social/communities/{cid}/packs` now enforces active membership for private communities and rejects banned users (`403`). Added `GET /api/social/communities/{cid}/packs/{pack_id}/access` so offline clients check authorization on reconnect (`authorized`, `reason`, `invalidate_cached`). Does not claim remote erasure while offline.
2. **Community role-overwrite prevention:** `POST /api/social/communities/{cid}/join` returns existing active/pending membership without overwriting `owner`/`admin`/`moderator` roles to `member`.
3. **Feed privacy enforcement:** Posting with `community_id` requires active community membership; discovery/community feeds hide private-community and `visibility="community"` items from non-members.
4. **Shared collection ownership & revocation:** `POST /api/social/collections` verifies ownership of `source_collection_id` via the personal vocabulary repo (`403` on IDOR). Added `DELETE /api/social/collections/{cid}/collaborators/{target_uid}` for immediate collaborator revocation (owner protected). Blocked owners' collections are filtered out.
5. **Challenge integrity:** `POST /api/social/challenges/{chid}/results` now requires `is_challenge_participant` (`403`), rejects expired/inactive challenges (`409`), checks private-community membership, and rejects boolean integers (`422`).
6. **Supabase block parity:** `SupabaseSocialRepository.add_block` now deletes `social_connections` rows in both directions alongside `social_follows`, matching `InMemorySocialRepository`.
7. **Abuse protection:** Bounded LRU sliding-window `SocialRateLimiter` (`max_keys=10_000`) applied to feed posts, joins, collection invites, challenges, DMs, and reports. Duplicate pending reports from the same reporter on the same target are rejected (`409`). Note: limiter is process-local per worker.

## Final Security Verification (`fix/social-ecosystem-final-readiness`)
- **Shared rate limiting (`backend/rate_limit.py` + Migration 031 `public.rate_limit_hit`):** Added `social_*` policies wired via `get_rate_limit_repo=lambda: repo` in `backend/server.py`. Returns HTTP `429` with `Retry-After` header. Falls back to bounded local LRU (`SocialRateLimiter`) only when Migration 031 is unavailable or DB is unreachable. Does NOT modify `public.increment_user_xp`.
- **Additional guards verified:**
  - `POST /api/social/feed/{id}/react` and `/comments`: enforce `private`/`followers` visibility and private-community membership.
  - `GET /api/social/communities/{cid}/discussions` and `POST /api/social/discussions/{did}/replies`: enforce archived check and bidirectional block filtering.
  - `POST /api/social/moderation/reports/{id}/resolve`: rejects re-resolving already-`dismissed`/`actioned` reports (`409`).
  - `GET /api/social/discover`: filters blocked collection owners and private-community challenges, and enforces `social_discover` rate limit.

### Community RBAC Permission Matrix
| Operation | Owner | Admin | Moderator | Active Member | Pending/Banned | Non-Member | Unauth |
|---|---|---|---|---|---|---|---|
| View public community | Yes | Yes | Yes | Yes | Banned: No (packs) | Yes | 401 |
| View private community / packs | Yes | Yes | Yes | Yes | 403 | 403 | 401 |
| Create discussion / post in community | Yes | Yes | Yes | Yes | 403 | 403 | 401 |
| Pin / lock / remove discussion | Yes | Yes | Yes | 403 | 403 | 403 | 401 |
| Create space | Yes | Yes | Yes | 403 | 403 | 403 | 401 |
| Change member role (lower than self) | Yes | Yes | Yes | 403 | 403 | 403 | 401 |
| Demote / ban owner | Blocked (422) | 403 | 403 | 403 | 403 | 403 | 401 |
| Platform-wide moderation queue | 403 (unless platform admin) | 403 | 403 | 403 | 403 | 403 | 401 |

### Direct Messaging Disclosure
- `e2ee: false` is returned explicitly on DM send and list responses. Messages are protected by authentication, participant scoping, bidirectional block checks, `allow_messages` privacy, and rate limiting — **not** end-to-end encryption.


