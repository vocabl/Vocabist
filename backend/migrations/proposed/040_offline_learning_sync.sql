-- Migration 040 (proposed): Offline Learning & Cross-Device Synchronisation.
-- Additive, idempotent, backward-compatible. Do NOT apply to staging or production without owner authorization.
-- Depends: 002 (public.words), 003 (public.users), 039 (public.personal_vocab_entries, personal_collections, personal_tags)
--
-- Auth/RLS convention: matches migrations 003/004/019/033-039 (service_role only; direct anon/authenticated revoked).
-- FSRS-6 authority: offline_review_events stores append-only evidence only; client-supplied intervals/MASTERED are ignored.
-- XP boundary: Does NOT modify public.increment_user_xp (unresolved owner-only RPC noted in migration 031).

CREATE TABLE IF NOT EXISTS public.user_devices (
    id                  text PRIMARY KEY,
    user_id             text NOT NULL REFERENCES public.users(user_id) ON DELETE CASCADE,
    device_id           text NOT NULL CHECK (char_length(device_id) BETWEEN 8 AND 128),
    device_name         text NOT NULL DEFAULT 'Vocabist Device' CHECK (char_length(device_name) <= 80),
    platform            text NOT NULL DEFAULT 'unknown' CHECK (platform IN ('ios', 'android', 'web', 'unknown')),
    app_version         text CHECK (app_version IS NULL OR char_length(app_version) <= 32),
    status              text NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'revoked')),
    last_seen_at        timestamptz NOT NULL DEFAULT now(),
    last_sync_at        timestamptz,
    last_sync_cursor    text,
    revoked_at          timestamptz,
    created_at          timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT user_devices_user_device_uidx UNIQUE (user_id, device_id)
);

CREATE INDEX IF NOT EXISTS user_devices_user_status_idx
    ON public.user_devices (user_id, status, last_seen_at DESC);

CREATE TABLE IF NOT EXISTS public.sync_operations (
    id                  text PRIMARY KEY,
    user_id             text NOT NULL REFERENCES public.users(user_id) ON DELETE CASCADE,
    device_id           text NOT NULL,
    operation_id        text NOT NULL,
    idempotency_key     text NOT NULL CHECK (char_length(idempotency_key) BETWEEN 8 AND 160),
    op_type             text NOT NULL CHECK (op_type IN (
        'review_event', 'game_attempt',
        'personal_vocab_upsert', 'personal_vocab_delete',
        'collection_upsert', 'collection_item_add', 'collection_item_remove',
        'tag_upsert', 'tag_assign', 'tag_remove',
        'raman_feedback'
    )),
    entity_id           text,
    payload_version     integer NOT NULL DEFAULT 1 CHECK (payload_version >= 1),
    status              text NOT NULL CHECK (status IN ('applied', 'duplicate', 'conflict', 'rejected')),
    client_ts           timestamptz,
    server_ts           timestamptz NOT NULL DEFAULT now(),
    server_seq          bigserial NOT NULL,
    ack_payload         jsonb NOT NULL DEFAULT '{}'::jsonb CHECK (jsonb_typeof(ack_payload) = 'object'),
    CONSTRAINT sync_operations_user_idempotency_uidx UNIQUE (user_id, idempotency_key)
);

CREATE INDEX IF NOT EXISTS sync_operations_user_seq_idx
    ON public.sync_operations (user_id, server_seq ASC);
CREATE INDEX IF NOT EXISTS sync_operations_user_type_ts_idx
    ON public.sync_operations (user_id, op_type, server_ts DESC);

CREATE TABLE IF NOT EXISTS public.sync_conflicts (
    id                  text PRIMARY KEY,
    user_id             text NOT NULL REFERENCES public.users(user_id) ON DELETE CASCADE,
    entity_type         text NOT NULL CHECK (entity_type IN (
        'personal_vocab_entry', 'personal_collection', 'personal_tag', 'review_event'
    )),
    entity_id           text NOT NULL,
    operation_id        text NOT NULL,
    device_id           text NOT NULL,
    reason              text NOT NULL CHECK (char_length(reason) BETWEEN 1 AND 200),
    local_payload       jsonb NOT NULL DEFAULT '{}'::jsonb CHECK (jsonb_typeof(local_payload) = 'object'),
    server_payload      jsonb NOT NULL DEFAULT '{}'::jsonb CHECK (jsonb_typeof(server_payload) = 'object'),
    status              text NOT NULL DEFAULT 'open' CHECK (status IN (
        'open', 'resolved_server', 'resolved_local', 'resolved_merged'
    )),
    created_at          timestamptz NOT NULL DEFAULT now(),
    resolved_at         timestamptz
);

CREATE INDEX IF NOT EXISTS sync_conflicts_user_status_idx
    ON public.sync_conflicts (user_id, status, created_at DESC);

CREATE TABLE IF NOT EXISTS public.offline_review_events (
    id                      text PRIMARY KEY,
    user_id                 text NOT NULL REFERENCES public.users(user_id) ON DELETE CASCADE,
    word_id                 text NOT NULL REFERENCES public.words(id) ON DELETE CASCADE,
    device_id               text NOT NULL,
    session_id              text,
    event_type              text NOT NULL DEFAULT 'review' CHECK (event_type IN ('review', 'practice_answer', 'mistake')),
    rating                  integer CHECK (rating IS NULL OR rating BETWEEN 1 AND 4),
    correct                 boolean,
    response_ms             integer CHECK (response_ms IS NULL OR response_ms >= 0),
    client_seq              integer NOT NULL DEFAULT 0 CHECK (client_seq >= 0),
    client_ts               timestamptz NOT NULL,
    server_ts               timestamptz NOT NULL DEFAULT now(),
    idempotency_key         text NOT NULL CHECK (char_length(idempotency_key) BETWEEN 8 AND 160),
    reconciliation_status   text NOT NULL DEFAULT 'accepted' CHECK (reconciliation_status IN (
        'accepted', 'deferred_out_of_order', 'duplicate'
    )),
    CONSTRAINT offline_review_events_user_idempotency_uidx UNIQUE (user_id, idempotency_key)
);

CREATE INDEX IF NOT EXISTS offline_review_events_user_word_ts_idx
    ON public.offline_review_events (user_id, word_id, client_ts ASC);

-- Strict service_role-only RLS across all sync tables.
DO $$
DECLARE
    t text;
BEGIN
    FOREACH t IN ARRAY ARRAY[
        'user_devices',
        'sync_operations',
        'sync_conflicts',
        'offline_review_events'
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

GRANT USAGE, SELECT ON SEQUENCE public.sync_operations_server_seq_seq TO service_role;
REVOKE ALL ON SEQUENCE public.sync_operations_server_seq_seq FROM PUBLIC, anon, authenticated;
