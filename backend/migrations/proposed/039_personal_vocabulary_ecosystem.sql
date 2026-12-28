-- Migration 039 (proposed): Personal Vocabulary Ecosystem.
-- Additive, idempotent, backward-compatible. Do NOT apply to production or shared staging without owner authorization.
-- Depends: 002 (public.words), 003 (public.users)
--
-- Auth/RLS convention: matches migrations 003/004/019/033-038 (service_role only; direct anon/authenticated revoked).
-- Integrity: Personal entries reference canonical public.words(id) without duplicating or mutating shared Word DNA.
-- FSRS-6 authority: Saving/organising words never creates or modifies FSRS scheduling or MASTERED status.

CREATE TABLE IF NOT EXISTS public.personal_vocab_entries (
    id                  text PRIMARY KEY,
    user_id             text NOT NULL REFERENCES public.users(user_id) ON DELETE CASCADE,
    word_id             text REFERENCES public.words(id) ON DELETE SET NULL,
    headword            text NOT NULL CHECK (char_length(headword) BETWEEN 1 AND 120),
    normalized_key      text NOT NULL CHECK (char_length(normalized_key) BETWEEN 1 AND 120),
    source              text NOT NULL DEFAULT 'manual' CHECK (source IN (
        'canonical_save', 'manual', 'raman', 'game', 'discovery', 'import_text', 'import_csv'
    )),
    personal_meaning    text CHECK (personal_meaning IS NULL OR char_length(personal_meaning) <= 1000),
    personal_notes      text CHECK (personal_notes IS NULL OR char_length(personal_notes) <= 2000),
    personal_example    text CHECK (personal_example IS NULL OR char_length(personal_example) <= 1000),
    mnemonic            text CHECK (mnemonic IS NULL OR char_length(mnemonic) <= 500),
    is_favourite        boolean NOT NULL DEFAULT false,
    is_archived         boolean NOT NULL DEFAULT false,
    last_accessed_at    timestamptz,
    created_at          timestamptz NOT NULL DEFAULT now(),
    updated_at          timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT personal_vocab_entries_user_norm_uidx UNIQUE (user_id, normalized_key)
);

CREATE INDEX IF NOT EXISTS personal_vocab_entries_user_updated_idx
    ON public.personal_vocab_entries (user_id, updated_at DESC);
CREATE INDEX IF NOT EXISTS personal_vocab_entries_user_word_idx
    ON public.personal_vocab_entries (user_id, word_id)
    WHERE word_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS personal_vocab_entries_user_fav_idx
    ON public.personal_vocab_entries (user_id, is_favourite)
    WHERE is_favourite = true;

CREATE TABLE IF NOT EXISTS public.personal_collections (
    id                  text PRIMARY KEY,
    user_id             text NOT NULL REFERENCES public.users(user_id) ON DELETE CASCADE,
    name                text NOT NULL CHECK (char_length(name) BETWEEN 1 AND 80),
    description         text NOT NULL DEFAULT '' CHECK (char_length(description) <= 500),
    kind                text NOT NULL DEFAULT 'collection' CHECK (kind IN ('collection', 'list')),
    icon                text NOT NULL DEFAULT 'bookmark-outline' CHECK (char_length(icon) <= 48),
    color               text NOT NULL DEFAULT '#B8974B' CHECK (char_length(color) <= 24),
    is_archived         boolean NOT NULL DEFAULT false,
    is_private          boolean NOT NULL DEFAULT true,
    share_token         text UNIQUE,
    share_include_notes boolean NOT NULL DEFAULT false,
    created_at          timestamptz NOT NULL DEFAULT now(),
    updated_at          timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS personal_collections_user_updated_idx
    ON public.personal_collections (user_id, is_archived, updated_at DESC);

CREATE TABLE IF NOT EXISTS public.personal_collection_items (
    collection_id       text NOT NULL REFERENCES public.personal_collections(id) ON DELETE CASCADE,
    entry_id            text NOT NULL REFERENCES public.personal_vocab_entries(id) ON DELETE CASCADE,
    user_id             text NOT NULL REFERENCES public.users(user_id) ON DELETE CASCADE,
    position            integer NOT NULL DEFAULT 0 CHECK (position >= 0),
    added_at            timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (collection_id, entry_id)
);

CREATE INDEX IF NOT EXISTS personal_collection_items_pos_idx
    ON public.personal_collection_items (collection_id, position ASC);

CREATE TABLE IF NOT EXISTS public.personal_tags (
    id                  text PRIMARY KEY,
    user_id             text NOT NULL REFERENCES public.users(user_id) ON DELETE CASCADE,
    name                text NOT NULL CHECK (char_length(name) BETWEEN 1 AND 40),
    normalized_name     text NOT NULL CHECK (char_length(normalized_name) BETWEEN 1 AND 40),
    color               text NOT NULL DEFAULT '#B8974B' CHECK (char_length(color) <= 24),
    icon                text NOT NULL DEFAULT 'tag-outline' CHECK (char_length(icon) <= 48),
    created_at          timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT personal_tags_user_norm_uidx UNIQUE (user_id, normalized_name)
);

CREATE TABLE IF NOT EXISTS public.personal_entry_tags (
    entry_id            text NOT NULL REFERENCES public.personal_vocab_entries(id) ON DELETE CASCADE,
    tag_id              text NOT NULL REFERENCES public.personal_tags(id) ON DELETE CASCADE,
    user_id             text NOT NULL REFERENCES public.users(user_id) ON DELETE CASCADE,
    created_at          timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (entry_id, tag_id)
);

CREATE INDEX IF NOT EXISTS personal_entry_tags_tag_idx
    ON public.personal_entry_tags (tag_id, user_id);

CREATE TABLE IF NOT EXISTS public.personal_import_jobs (
    id                  text PRIMARY KEY,
    user_id             text NOT NULL REFERENCES public.users(user_id) ON DELETE CASCADE,
    source_type         text NOT NULL CHECK (source_type IN ('text', 'csv')),
    status              text NOT NULL DEFAULT 'previewed' CHECK (status IN ('previewed', 'confirmed', 'cancelled', 'failed')),
    total_candidates    integer NOT NULL DEFAULT 0 CHECK (total_candidates >= 0),
    duplicate_count     integer NOT NULL DEFAULT 0 CHECK (duplicate_count >= 0),
    invalid_count       integer NOT NULL DEFAULT 0 CHECK (invalid_count >= 0),
    imported_count      integer NOT NULL DEFAULT 0 CHECK (imported_count >= 0),
    summary             jsonb NOT NULL DEFAULT '{}'::jsonb CHECK (jsonb_typeof(summary) = 'object'),
    created_at          timestamptz NOT NULL DEFAULT now(),
    confirmed_at        timestamptz
);

CREATE INDEX IF NOT EXISTS personal_import_jobs_user_created_idx
    ON public.personal_import_jobs (user_id, created_at DESC);

-- Strict service_role-only RLS across all personal vocabulary tables.
DO $$
DECLARE
    t text;
BEGIN
    FOREACH t IN ARRAY ARRAY[
        'personal_vocab_entries',
        'personal_collections',
        'personal_collection_items',
        'personal_tags',
        'personal_entry_tags',
        'personal_import_jobs'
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
