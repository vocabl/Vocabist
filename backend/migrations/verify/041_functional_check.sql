-- Functional verification for proposed Migration 041 (Social Learning, Communities & Collaborative Vocabulary).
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
        IF to_regclass('public.' || t) IS NULL THEN
            RAISE EXCEPTION 'Missing table public.%', t;
        END IF;
        IF NOT (SELECT relrowsecurity FROM pg_class WHERE oid = ('public.' || t)::regclass) THEN
            RAISE EXCEPTION 'RLS not enabled on public.%', t;
        END IF;
        IF has_table_privilege('anon', 'public.' || t, 'SELECT')
           OR has_table_privilege('authenticated', 'public.' || t, 'SELECT') THEN
            RAISE EXCEPTION 'anon/authenticated must not have SELECT on public.%', t;
        END IF;
        IF NOT has_table_privilege('service_role', 'public.' || t, 'SELECT') THEN
            RAISE EXCEPTION 'service_role missing SELECT on public.%', t;
        END IF;
    END LOOP;
END $$;
