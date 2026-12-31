-- Migration 041 (proposed): Social Learning, Communities & Collaborative Vocabulary.
-- Additive, idempotent, backward-compatible. Do NOT apply to staging or production without owner authorization.
-- Depends: 003 (public.users), 039 (public.personal_collections)
--
-- Auth/RLS convention: matches migrations 003/004/019/033-040 (service_role only; direct anon/authenticated revoked).
-- FSRS-6 authority: Social challenges, leaderboards, and achievements NEVER modify FSRS intervals or MASTERED status.
-- XP boundary: Does NOT modify public.increment_user_xp (unresolved owner-only RPC noted in migration 031).

CREATE TABLE IF NOT EXISTS public.social_profiles (
    user_id             text PRIMARY KEY REFERENCES public.users(user_id) ON DELETE CASCADE,
    username            text NOT NULL UNIQUE CHECK (char_length(username) BETWEEN 3 AND 32),
    display_name        text NOT NULL CHECK (char_length(display_name) BETWEEN 1 AND 80),
    bio                 text NOT NULL DEFAULT '' CHECK (char_length(bio) <= 400),
    avatar_url          text,
    interests           jsonb NOT NULL DEFAULT '[]'::jsonb CHECK (jsonb_typeof(interests) = 'array'),
    languages           jsonb NOT NULL DEFAULT '[]'::jsonb CHECK (jsonb_typeof(languages) = 'array'),
    exam_interests      jsonb NOT NULL DEFAULT '[]'::jsonb CHECK (jsonb_typeof(exam_interests) = 'array'),
    learning_level      text CHECK (learning_level IS NULL OR learning_level IN ('A1','A2','B1','B2','C1','C2')),
    is_mentor           boolean NOT NULL DEFAULT false,
    mentor_bio          text NOT NULL DEFAULT '' CHECK (char_length(mentor_bio) <= 400),
    profile_visibility  text NOT NULL DEFAULT 'public' CHECK (profile_visibility IN ('public','followers','private')),
    show_activity       boolean NOT NULL DEFAULT true,
    show_achievements   boolean NOT NULL DEFAULT true,
    show_collections    boolean NOT NULL DEFAULT true,
    show_stats          boolean NOT NULL DEFAULT true,
    show_in_rankings    boolean NOT NULL DEFAULT true,
    allow_requests      text NOT NULL DEFAULT 'everyone' CHECK (allow_requests IN ('everyone','followers','none')),
    allow_messages      text NOT NULL DEFAULT 'connections' CHECK (allow_messages IN ('everyone','connections','none')),
    created_at          timestamptz NOT NULL DEFAULT now(),
    updated_at          timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS social_profiles_level_idx ON public.social_profiles (learning_level, profile_visibility);
CREATE INDEX IF NOT EXISTS social_profiles_mentor_idx ON public.social_profiles (is_mentor) WHERE is_mentor = true;

CREATE TABLE IF NOT EXISTS public.social_follows (
    id              text PRIMARY KEY,
    follower_id     text NOT NULL REFERENCES public.users(user_id) ON DELETE CASCADE,
    followee_id     text NOT NULL REFERENCES public.users(user_id) ON DELETE CASCADE,
    created_at      timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT social_follows_no_self CHECK (follower_id <> followee_id),
    CONSTRAINT social_follows_pair_uidx UNIQUE (follower_id, followee_id)
);
CREATE INDEX IF NOT EXISTS social_follows_followee_idx ON public.social_follows (followee_id, created_at DESC);

CREATE TABLE IF NOT EXISTS public.social_connections (
    id              text PRIMARY KEY,
    requester_id    text NOT NULL REFERENCES public.users(user_id) ON DELETE CASCADE,
    addressee_id    text NOT NULL REFERENCES public.users(user_id) ON DELETE CASCADE,
    status          text NOT NULL CHECK (status IN ('pending','accepted','rejected','cancelled')),
    created_at      timestamptz NOT NULL DEFAULT now(),
    updated_at      timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT social_connections_no_self CHECK (requester_id <> addressee_id),
    CONSTRAINT social_connections_pair_uidx UNIQUE (requester_id, addressee_id)
);
CREATE INDEX IF NOT EXISTS social_connections_addressee_idx ON public.social_connections (addressee_id, status);

CREATE TABLE IF NOT EXISTS public.social_blocks (
    id              text PRIMARY KEY,
    blocker_id      text NOT NULL REFERENCES public.users(user_id) ON DELETE CASCADE,
    blocked_id      text NOT NULL REFERENCES public.users(user_id) ON DELETE CASCADE,
    created_at      timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT social_blocks_no_self CHECK (blocker_id <> blocked_id),
    CONSTRAINT social_blocks_pair_uidx UNIQUE (blocker_id, blocked_id)
);
CREATE INDEX IF NOT EXISTS social_blocks_blocked_idx ON public.social_blocks (blocked_id);

CREATE TABLE IF NOT EXISTS public.social_mutes (
    id              text PRIMARY KEY,
    muter_id        text NOT NULL REFERENCES public.users(user_id) ON DELETE CASCADE,
    muted_id        text NOT NULL REFERENCES public.users(user_id) ON DELETE CASCADE,
    created_at      timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT social_mutes_no_self CHECK (muter_id <> muted_id),
    CONSTRAINT social_mutes_pair_uidx UNIQUE (muter_id, muted_id)
);

CREATE TABLE IF NOT EXISTS public.social_activities (
    id              text PRIMARY KEY,
    actor_id        text NOT NULL REFERENCES public.users(user_id) ON DELETE CASCADE,
    community_id    text,
    activity_type   text NOT NULL CHECK (activity_type IN (
        'session_completed','milestone_reached','daily_challenge_completed',
        'achievement_earned','collection_published','pack_published',
        'community_joined','challenge_completed','resource_shared'
    )),
    visibility      text NOT NULL DEFAULT 'public' CHECK (visibility IN ('public','followers','community','private')),
    summary         text NOT NULL CHECK (char_length(summary) BETWEEN 1 AND 280),
    payload         jsonb NOT NULL DEFAULT '{}'::jsonb CHECK (jsonb_typeof(payload) = 'object'),
    is_removed      boolean NOT NULL DEFAULT false,
    created_at      timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS social_activities_actor_ts_idx ON public.social_activities (actor_id, created_at DESC);
CREATE INDEX IF NOT EXISTS social_activities_comm_ts_idx ON public.social_activities (community_id, created_at DESC);

CREATE TABLE IF NOT EXISTS public.social_activity_reactions (
    id              text PRIMARY KEY,
    activity_id     text NOT NULL REFERENCES public.social_activities(id) ON DELETE CASCADE,
    user_id         text NOT NULL REFERENCES public.users(user_id) ON DELETE CASCADE,
    reaction        text NOT NULL DEFAULT 'like' CHECK (reaction IN ('like','celebrate','helpful')),
    created_at      timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT social_activity_reactions_uidx UNIQUE (activity_id, user_id)
);

CREATE TABLE IF NOT EXISTS public.social_activity_comments (
    id              text PRIMARY KEY,
    activity_id     text NOT NULL REFERENCES public.social_activities(id) ON DELETE CASCADE,
    author_id       text NOT NULL REFERENCES public.users(user_id) ON DELETE CASCADE,
    body            text NOT NULL CHECK (char_length(body) BETWEEN 1 AND 600),
    is_removed      boolean NOT NULL DEFAULT false,
    created_at      timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS social_activity_comments_act_idx ON public.social_activity_comments (activity_id, created_at ASC);

CREATE TABLE IF NOT EXISTS public.communities (
    id              text PRIMARY KEY,
    slug            text NOT NULL UNIQUE CHECK (char_length(slug) BETWEEN 3 AND 64),
    name            text NOT NULL CHECK (char_length(name) BETWEEN 3 AND 80),
    description     text NOT NULL DEFAULT '' CHECK (char_length(description) <= 600),
    cover_image     text,
    category        text NOT NULL DEFAULT 'general' CHECK (char_length(category) <= 48),
    language        text NOT NULL DEFAULT 'en' CHECK (char_length(language) <= 16),
    learning_level  text CHECK (learning_level IS NULL OR learning_level IN ('A1','A2','B1','B2','C1','C2','all')),
    tags            jsonb NOT NULL DEFAULT '[]'::jsonb CHECK (jsonb_typeof(tags) = 'array'),
    visibility      text NOT NULL DEFAULT 'public' CHECK (visibility IN ('public','private')),
    join_policy     text NOT NULL DEFAULT 'open' CHECK (join_policy IN ('open','approval')),
    rules           text NOT NULL DEFAULT '' CHECK (char_length(rules) <= 1000),
    creator_id      text NOT NULL REFERENCES public.users(user_id) ON DELETE CASCADE,
    is_archived     boolean NOT NULL DEFAULT false,
    created_at      timestamptz NOT NULL DEFAULT now(),
    updated_at      timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS communities_cat_vis_idx ON public.communities (category, visibility, created_at DESC);

CREATE TABLE IF NOT EXISTS public.community_members (
    id              text PRIMARY KEY,
    community_id    text NOT NULL REFERENCES public.communities(id) ON DELETE CASCADE,
    user_id         text NOT NULL REFERENCES public.users(user_id) ON DELETE CASCADE,
    role            text NOT NULL DEFAULT 'member' CHECK (role IN ('owner','admin','moderator','member')),
    status          text NOT NULL DEFAULT 'active' CHECK (status IN ('active','pending','banned','left')),
    notifications_muted boolean NOT NULL DEFAULT false,
    joined_at       timestamptz NOT NULL DEFAULT now(),
    updated_at      timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT community_members_uidx UNIQUE (community_id, user_id)
);
CREATE INDEX IF NOT EXISTS community_members_user_idx ON public.community_members (user_id, status);

CREATE TABLE IF NOT EXISTS public.community_invites (
    id              text PRIMARY KEY,
    community_id    text NOT NULL REFERENCES public.communities(id) ON DELETE CASCADE,
    inviter_id      text NOT NULL REFERENCES public.users(user_id) ON DELETE CASCADE,
    invitee_id      text NOT NULL REFERENCES public.users(user_id) ON DELETE CASCADE,
    status          text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','accepted','declined','revoked')),
    created_at      timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT community_invites_uidx UNIQUE (community_id, invitee_id)
);

CREATE TABLE IF NOT EXISTS public.community_spaces (
    id              text PRIMARY KEY,
    community_id    text NOT NULL REFERENCES public.communities(id) ON DELETE CASCADE,
    slug            text NOT NULL CHECK (char_length(slug) BETWEEN 2 AND 48),
    name            text NOT NULL CHECK (char_length(name) BETWEEN 2 AND 60),
    description     text NOT NULL DEFAULT '' CHECK (char_length(description) <= 300),
    is_archived     boolean NOT NULL DEFAULT false,
    created_at      timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT community_spaces_uidx UNIQUE (community_id, slug)
);

CREATE TABLE IF NOT EXISTS public.community_discussions (
    id                  text PRIMARY KEY,
    community_id        text NOT NULL REFERENCES public.communities(id) ON DELETE CASCADE,
    space_id            text REFERENCES public.community_spaces(id) ON DELETE SET NULL,
    author_id           text NOT NULL REFERENCES public.users(user_id) ON DELETE CASCADE,
    post_type           text NOT NULL DEFAULT 'general_discussion' CHECK (post_type IN (
        'word_of_the_day','word_meaning_question','confusing_word_comparison',
        'sentence_correction','vocabulary_quiz','exam_vocabulary_discussion',
        'learning_tip','study_resource','general_discussion'
    )),
    title               text NOT NULL CHECK (char_length(title) BETWEEN 3 AND 160),
    body                text NOT NULL CHECK (char_length(body) BETWEEN 1 AND 3000),
    linked_word_ids     jsonb NOT NULL DEFAULT '[]'::jsonb CHECK (jsonb_typeof(linked_word_ids) = 'array'),
    is_pinned           boolean NOT NULL DEFAULT false,
    is_locked           boolean NOT NULL DEFAULT false,
    accepted_reply_id   text,
    likes_count         integer NOT NULL DEFAULT 0 CHECK (likes_count >= 0),
    is_removed          boolean NOT NULL DEFAULT false,
    created_at          timestamptz NOT NULL DEFAULT now(),
    updated_at          timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS community_discussions_comm_idx ON public.community_discussions (community_id, is_pinned DESC, created_at DESC);

CREATE TABLE IF NOT EXISTS public.community_replies (
    id              text PRIMARY KEY,
    discussion_id   text NOT NULL REFERENCES public.community_discussions(id) ON DELETE CASCADE,
    parent_reply_id text REFERENCES public.community_replies(id) ON DELETE CASCADE,
    author_id       text NOT NULL REFERENCES public.users(user_id) ON DELETE CASCADE,
    body            text NOT NULL CHECK (char_length(body) BETWEEN 1 AND 2000),
    likes_count     integer NOT NULL DEFAULT 0 CHECK (likes_count >= 0),
    is_removed      boolean NOT NULL DEFAULT false,
    created_at      timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS community_replies_disc_idx ON public.community_replies (discussion_id, created_at ASC);

CREATE TABLE IF NOT EXISTS public.shared_collections (
    id                  text PRIMARY KEY,
    owner_id            text NOT NULL REFERENCES public.users(user_id) ON DELETE CASCADE,
    source_collection_id text REFERENCES public.personal_collections(id) ON DELETE SET NULL,
    community_id        text REFERENCES public.communities(id) ON DELETE SET NULL,
    title               text NOT NULL CHECK (char_length(title) BETWEEN 2 AND 100),
    description         text NOT NULL DEFAULT '' CHECK (char_length(description) <= 600),
    visibility          text NOT NULL DEFAULT 'public' CHECK (visibility IN ('private','friends','community','public')),
    word_items          jsonb NOT NULL DEFAULT '[]'::jsonb CHECK (jsonb_typeof(word_items) = 'array'),
    subscriber_count    integer NOT NULL DEFAULT 0 CHECK (subscriber_count >= 0),
    is_published        boolean NOT NULL DEFAULT true,
    created_at          timestamptz NOT NULL DEFAULT now(),
    updated_at          timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS shared_collections_vis_idx ON public.shared_collections (visibility, is_published, updated_at DESC);

CREATE TABLE IF NOT EXISTS public.shared_collection_collaborators (
    id              text PRIMARY KEY,
    collection_id   text NOT NULL REFERENCES public.shared_collections(id) ON DELETE CASCADE,
    user_id         text NOT NULL REFERENCES public.users(user_id) ON DELETE CASCADE,
    role            text NOT NULL CHECK (role IN ('owner','editor','contributor','viewer')),
    subscribed      boolean NOT NULL DEFAULT true,
    created_at      timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT shared_col_collab_uidx UNIQUE (collection_id, user_id)
);

CREATE TABLE IF NOT EXISTS public.community_packs (
    id              text PRIMARY KEY,
    community_id    text NOT NULL REFERENCES public.communities(id) ON DELETE CASCADE,
    slug            text NOT NULL CHECK (char_length(slug) BETWEEN 3 AND 64),
    title           text NOT NULL CHECK (char_length(title) BETWEEN 3 AND 100),
    description     text NOT NULL DEFAULT '' CHECK (char_length(description) <= 600),
    version         integer NOT NULL DEFAULT 1 CHECK (version >= 1),
    provenance      text NOT NULL DEFAULT 'community_contributed' CHECK (provenance IN ('community_contributed','editorial_curated','official_exam_verified')),
    review_status   text NOT NULL DEFAULT 'pending_review' CHECK (review_status IN ('draft','pending_review','published','unpublished')),
    word_items      jsonb NOT NULL DEFAULT '[]'::jsonb CHECK (jsonb_typeof(word_items) = 'array'),
    created_by      text NOT NULL REFERENCES public.users(user_id) ON DELETE CASCADE,
    created_at      timestamptz NOT NULL DEFAULT now(),
    updated_at      timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT community_packs_uidx UNIQUE (community_id, slug)
);

CREATE TABLE IF NOT EXISTS public.social_challenges (
    id              text PRIMARY KEY,
    title           text NOT NULL CHECK (char_length(title) BETWEEN 3 AND 100),
    game_id         text NOT NULL CHECK (game_id IN (
        'match_cards','memory_cards','speed_blitz','word_builder','crossword','gravity_challenge',
        'rapid_fire','guess_the_image','daily_treasure_hunt'
    )),
    challenge_format text NOT NULL DEFAULT 'community_individual' CHECK (challenge_format IN (
        'individual_vs_individual','community_vs_community','community_individual',
        'daily_challenge','weekly_competition','learning_marathon','collaborative_goal'
    )),
    community_id    text REFERENCES public.communities(id) ON DELETE SET NULL,
    word_ids        jsonb NOT NULL DEFAULT '[]'::jsonb CHECK (jsonb_typeof(word_ids) = 'array'),
    starts_at       timestamptz NOT NULL DEFAULT now(),
    ends_at         timestamptz NOT NULL,
    status          text NOT NULL DEFAULT 'active' CHECK (status IN ('draft','active','completed','cancelled')),
    created_by      text NOT NULL REFERENCES public.users(user_id) ON DELETE CASCADE,
    created_at      timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS social_challenges_status_idx ON public.social_challenges (status, ends_at ASC);

CREATE TABLE IF NOT EXISTS public.social_challenge_participants (
    id              text PRIMARY KEY,
    challenge_id    text NOT NULL REFERENCES public.social_challenges(id) ON DELETE CASCADE,
    user_id         text NOT NULL REFERENCES public.users(user_id) ON DELETE CASCADE,
    community_id    text REFERENCES public.communities(id) ON DELETE SET NULL,
    joined_at       timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT social_challenge_part_uidx UNIQUE (challenge_id, user_id)
);

CREATE TABLE IF NOT EXISTS public.social_challenge_results (
    id              text PRIMARY KEY,
    challenge_id    text NOT NULL REFERENCES public.social_challenges(id) ON DELETE CASCADE,
    user_id         text NOT NULL REFERENCES public.users(user_id) ON DELETE CASCADE,
    idempotency_key text NOT NULL CHECK (char_length(idempotency_key) BETWEEN 8 AND 160),
    correct_count   integer NOT NULL DEFAULT 0 CHECK (correct_count >= 0),
    total_count     integer NOT NULL DEFAULT 0 CHECK (total_count >= 0),
    duration_ms     integer NOT NULL DEFAULT 0 CHECK (duration_ms >= 0),
    server_score    integer NOT NULL DEFAULT 0 CHECK (server_score >= 0),
    xp_status       text NOT NULL DEFAULT 'deferred_owner_rpc_pending',
    submitted_at    timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT social_challenge_res_idem_uidx UNIQUE (challenge_id, user_id, idempotency_key)
);
CREATE INDEX IF NOT EXISTS social_challenge_res_board_idx ON public.social_challenge_results (challenge_id, server_score DESC);

CREATE TABLE IF NOT EXISTS public.social_notifications (
    id              text PRIMARY KEY,
    recipient_id    text NOT NULL REFERENCES public.users(user_id) ON DELETE CASCADE,
    actor_id        text REFERENCES public.users(user_id) ON DELETE SET NULL,
    category        text NOT NULL CHECK (category IN (
        'new_follower','connection_request','connection_accepted','community_invite',
        'membership_approved','mention','discussion_reply','activity_comment',
        'collection_invite','challenge_invite','challenge_ending','community_announcement'
    )),
    title           text NOT NULL CHECK (char_length(title) <= 120),
    body            text NOT NULL DEFAULT '' CHECK (char_length(body) <= 300),
    entity_type     text,
    entity_id       text,
    is_read         boolean NOT NULL DEFAULT false,
    created_at      timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS social_notif_recipient_idx ON public.social_notifications (recipient_id, is_read, created_at DESC);

CREATE TABLE IF NOT EXISTS public.social_achievements (
    id              text PRIMARY KEY,
    user_id         text NOT NULL REFERENCES public.users(user_id) ON DELETE CASCADE,
    badge_key       text NOT NULL CHECK (char_length(badge_key) BETWEEN 2 AND 64),
    awarded_at      timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT social_achievements_uidx UNIQUE (user_id, badge_key)
);

CREATE TABLE IF NOT EXISTS public.social_mentorships (
    id                      text PRIMARY KEY,
    mentor_id               text NOT NULL REFERENCES public.users(user_id) ON DELETE CASCADE,
    learner_id              text NOT NULL REFERENCES public.users(user_id) ON DELETE CASCADE,
    status                  text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','accepted','rejected','ended')),
    share_progress_consent  boolean NOT NULL DEFAULT false,
    note                    text NOT NULL DEFAULT '' CHECK (char_length(note) <= 300),
    created_at              timestamptz NOT NULL DEFAULT now(),
    updated_at              timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT social_mentorships_no_self CHECK (mentor_id <> learner_id),
    CONSTRAINT social_mentorships_uidx UNIQUE (mentor_id, learner_id)
);

CREATE TABLE IF NOT EXISTS public.social_direct_messages (
    id              text PRIMARY KEY,
    sender_id       text NOT NULL REFERENCES public.users(user_id) ON DELETE CASCADE,
    recipient_id    text NOT NULL REFERENCES public.users(user_id) ON DELETE CASCADE,
    body            text NOT NULL CHECK (char_length(body) BETWEEN 1 AND 1000),
    read_at         timestamptz,
    created_at      timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT social_dm_no_self CHECK (sender_id <> recipient_id)
);
CREATE INDEX IF NOT EXISTS social_dm_pair_ts_idx ON public.social_direct_messages (sender_id, recipient_id, created_at DESC);

CREATE TABLE IF NOT EXISTS public.social_reports (
    id              text PRIMARY KEY,
    reporter_id     text NOT NULL REFERENCES public.users(user_id) ON DELETE CASCADE,
    target_type     text NOT NULL CHECK (target_type IN (
        'profile','activity','comment','discussion','reply','pack','collection','message','community'
    )),
    target_id       text NOT NULL,
    reason          text NOT NULL CHECK (reason IN (
        'spam','harassment','bullying','hate_abusive','impersonation',
        'copyright','misleading_content','fraud_scam','inappropriate','other'
    )),
    context         text NOT NULL DEFAULT '' CHECK (char_length(context) <= 1000),
    status          text NOT NULL DEFAULT 'pending' CHECK (status IN (
        'pending','assigned','dismissed','actioned','escalated'
    )),
    assigned_to     text REFERENCES public.users(user_id) ON DELETE SET NULL,
    resolution_note text,
    created_at      timestamptz NOT NULL DEFAULT now(),
    updated_at      timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS social_reports_status_idx ON public.social_reports (status, created_at DESC);

CREATE TABLE IF NOT EXISTS public.social_moderation_audit (
    id              text PRIMARY KEY,
    report_id       text REFERENCES public.social_reports(id) ON DELETE SET NULL,
    moderator_id    text NOT NULL REFERENCES public.users(user_id) ON DELETE CASCADE,
    action          text NOT NULL CHECK (char_length(action) BETWEEN 2 AND 64),
    target_type     text NOT NULL,
    target_id       text NOT NULL,
    note            text NOT NULL DEFAULT '' CHECK (char_length(note) <= 500),
    created_at      timestamptz NOT NULL DEFAULT now()
);

-- Strict service_role-only RLS across all social tables.
DO $$
DECLARE
    t text;
BEGIN
    FOREACH t IN ARRAY ARRAY[
        'social_profiles', 'social_follows', 'social_connections',
        'social_blocks', 'social_mutes', 'social_activities',
        'social_activity_reactions', 'social_activity_comments',
        'communities', 'community_members', 'community_invites',
        'community_spaces', 'community_discussions', 'community_replies',
        'shared_collections', 'shared_collection_collaborators',
        'community_packs', 'social_challenges', 'social_challenge_participants',
        'social_challenge_results', 'social_notifications',
        'social_achievements', 'social_mentorships', 'social_direct_messages',
        'social_reports', 'social_moderation_audit'
    ] LOOP
        EXECUTE format('ALTER TABLE public.%I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('REVOKE ALL ON TABLE public.%I FROM PUBLIC, anon, authenticated', t);
        EXECUTE format('GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public.%I TO service_role', t);
        EXECUTE format('DROP POLICY IF EXISTS %I ON public.%I', t || '_service_role_all', t);
        EXECUTE format(
            'CREATE POLICY %I ON public.%I FOR ALL TO service_role USING (true) WITH CHECK (true)',
            t || '_service_role_all', t
        );
    END LOOP;
END $$;
