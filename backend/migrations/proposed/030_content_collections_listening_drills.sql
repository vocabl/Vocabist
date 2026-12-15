-- ============================================================
-- MIGRATION 030 (PROPOSED, needs owner approval): content collections, listening exercises,
--            pronunciation drills
-- Project  : Vocabist -> Supabase (PostgreSQL 17)
-- Purpose  : * words.content_collection: which learner collection a word entry belongs to
--              (real_world_english, idioms_expressions, phrasal_verbs), so the three Phase 2
--              collections can be filtered independently. NULL for every existing word.
--            * listening_exercises: transcript (speaker turns) + comprehension questions, with
--              the scenario review lifecycle (DRAFT / REVIEW / PUBLISHED / ARCHIVED).
--            * pronunciation_drills: Listen and Repeat items (target text, focus, IPA when known,
--              stress / intonation / reduced-form details), same lifecycle.
--            * set_listening_status / set_drill_status: status change + audit row in one
--              transaction (same contract as set_scenario_status).
--            No audio column: audio is generated on demand from the stored text and cached by
--            text hash (public.tts_cache), so no row can claim audio that does not exist.
-- Safety   : Additive. One nullable column with a CHECK, two new tables, two functions, three
--            indexes. No existing row is changed. Safe to run more than once.
-- Depends  : 002 (words), 018 (content_audit_log), 019 (RLS baseline), 023 (words.entry_type)
-- Run via  : tools/prod_migrate.py m030 (prod-db-migrations.yml, stage m030), after owner
--            approval; never by hand on production.
-- Rollback : proposed/030_content_collections_listening_drills_rollback.sql (only while no
--            row uses the new objects; it refuses otherwise).
-- ============================================================

DO $$
BEGIN
    IF to_regclass('public.content_audit_log') IS NULL OR to_regclass('public.words') IS NULL THEN
        RAISE EXCEPTION 'migration 030: run 002 and 018 first' USING ERRCODE = '55000';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM information_schema.columns
                   WHERE table_schema = 'public' AND table_name = 'words' AND column_name = 'entry_type') THEN
        RAISE EXCEPTION 'migration 030: run 023 first (words.entry_type is missing)' USING ERRCODE = '55000';
    END IF;
END
$$;

-- ------------------------------------------------------------
-- 030a. words.content_collection
-- ------------------------------------------------------------
ALTER TABLE public.words ADD COLUMN IF NOT EXISTS content_collection TEXT;
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'words_content_collection_check'
                   AND conrelid = 'public.words'::regclass) THEN
        ALTER TABLE public.words ADD CONSTRAINT words_content_collection_check CHECK (
            content_collection IS NULL OR content_collection IN ('real_world_english', 'idioms_expressions', 'phrasal_verbs'));
    END IF;
END
$$;
COMMENT ON COLUMN public.words.content_collection IS
    'Learner collection of a Phase 2 word entry (migration 030); NULL for ordinary vocabulary.';
CREATE INDEX IF NOT EXISTS words_collection_status ON public.words (content_collection, status)
    WHERE content_collection IS NOT NULL;

-- ------------------------------------------------------------
-- 030b. listening_exercises
-- ------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.listening_exercises (
    id                   TEXT PRIMARY KEY CHECK (id ~ '^[a-z0-9][a-z0-9-]{2,79}$'),
    title                TEXT NOT NULL CHECK (length(title) BETWEEN 1 AND 120),
    genre                TEXT NOT NULL CHECK (genre IN ('dialogue', 'conversation', 'announcement', 'story', 'interview',
                                                        'workplace', 'lecture', 'travel', 'news')),
    topic                TEXT NOT NULL CHECK (topic ~ '^[a-z0-9][a-z0-9-]{1,40}$'),
    level                TEXT NOT NULL CHECK (level IN ('A1', 'A2', 'B1', 'B2', 'C1', 'C2')),
    context              TEXT NOT NULL DEFAULT '' CHECK (length(context) <= 400),
    speakers             JSONB NOT NULL DEFAULT '[]'::jsonb CHECK (jsonb_typeof(speakers) = 'array'),
    transcript           JSONB NOT NULL CHECK (jsonb_typeof(transcript) = 'array' AND jsonb_array_length(transcript) BETWEEN 1 AND 60),
    questions            JSONB NOT NULL CHECK (jsonb_typeof(questions) = 'array' AND jsonb_array_length(questions) BETWEEN 1 AND 12),
    word_count           INTEGER NOT NULL CHECK (word_count BETWEEN 1 AND 2000),
    estimated_duration_s INTEGER NOT NULL CHECK (estimated_duration_s BETWEEN 1 AND 1200),
    variant              TEXT NOT NULL DEFAULT 'international'
                         CHECK (variant IN ('american', 'british', 'canadian', 'australian', 'international')),
    status               TEXT NOT NULL DEFAULT 'REVIEW' CHECK (status IN ('DRAFT', 'REVIEW', 'PUBLISHED', 'ARCHIVED')),
    provenance           TEXT NOT NULL DEFAULT 'CURATED' CHECK (provenance IN ('CURATED', 'ADMIN', 'AI_GENERATED')),
    reviewed_by          TEXT,
    reviewed_at          TIMESTAMPTZ,
    created_at           TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at           TIMESTAMPTZ NOT NULL DEFAULT now()
);
COMMENT ON TABLE public.listening_exercises IS
    'Listening comprehension exercises (migration 030). New rows start in REVIEW; only PUBLISHED rows reach learners.';
CREATE INDEX IF NOT EXISTS listening_exercises_status_level ON public.listening_exercises (status, level);
ALTER TABLE public.listening_exercises ENABLE ROW LEVEL SECURITY;    -- no policies: API (service_role) only

-- ------------------------------------------------------------
-- 030c. pronunciation_drills (Listen and Repeat)
-- ------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.pronunciation_drills (
    id            TEXT PRIMARY KEY CHECK (id ~ '^[a-z0-9][a-z0-9-]{2,79}$'),
    focus         TEXT NOT NULL CHECK (focus IN ('word', 'minimal_pair', 'consonant', 'vowel', 'word_stress', 'sentence_stress',
                                                 'intonation', 'connected_speech', 'linking', 'reduced_form', 'sentence',
                                                 'long_sentence')),
    level         TEXT NOT NULL CHECK (level IN ('A1', 'A2', 'B1', 'B2', 'C1', 'C2')),
    text          TEXT NOT NULL CHECK (length(text) BETWEEN 1 AND 300),     -- the TTS limit (server.clean_for_tts)
    tip           TEXT NOT NULL CHECK (length(tip) BETWEEN 1 AND 240),
    sound         TEXT CHECK (sound IS NULL OR length(sound) <= 80),       -- IPA as written by the author: unverified
    pair          JSONB CHECK (pair IS NULL OR (jsonb_typeof(pair) = 'array' AND jsonb_array_length(pair) = 2)),
    stress        TEXT CHECK (stress IS NULL OR length(stress) <= 300),
    pattern       TEXT CHECK (pattern IS NULL OR pattern IN ('rising', 'falling', 'rise-fall', 'fall-rise')),
    full_form     TEXT CHECK (full_form IS NULL OR length(full_form) <= 120),
    reduced_form  TEXT CHECK (reduced_form IS NULL OR length(reduced_form) <= 120),
    examples      JSONB NOT NULL DEFAULT '[]'::jsonb CHECK (jsonb_typeof(examples) = 'array'),
    syllables     INTEGER CHECK (syllables IS NULL OR syllables BETWEEN 1 AND 40),
    variant       TEXT NOT NULL DEFAULT 'international'
                  CHECK (variant IN ('american', 'british', 'canadian', 'australian', 'international')),
    status        TEXT NOT NULL DEFAULT 'REVIEW' CHECK (status IN ('DRAFT', 'REVIEW', 'PUBLISHED', 'ARCHIVED')),
    provenance    TEXT NOT NULL DEFAULT 'CURATED' CHECK (provenance IN ('CURATED', 'ADMIN', 'AI_GENERATED')),
    reviewed_by   TEXT,
    reviewed_at   TIMESTAMPTZ,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT pronunciation_drills_pair_only_for_pairs CHECK (pair IS NULL OR focus = 'minimal_pair'),
    CONSTRAINT pronunciation_drills_pattern_only_for_intonation CHECK (pattern IS NULL OR focus = 'intonation')
);
COMMENT ON TABLE public.pronunciation_drills IS
    'Listen and Repeat drills (migration 030). IPA in "sound" is unverified author text. New rows start in REVIEW.';
CREATE INDEX IF NOT EXISTS pronunciation_drills_status_level ON public.pronunciation_drills (status, focus, level);
ALTER TABLE public.pronunciation_drills ENABLE ROW LEVEL SECURITY;   -- no policies: API (service_role) only

DO $$
DECLARE
    t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY['public.listening_exercises', 'public.pronunciation_drills'] LOOP
        EXECUTE 'REVOKE ALL ON ' || t || ' FROM PUBLIC';
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN
            EXECUTE 'REVOKE ALL ON ' || t || ' FROM anon';
        END IF;
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN
            EXECUTE 'REVOKE ALL ON ' || t || ' FROM authenticated';
        END IF;
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'service_role') THEN
            -- Supabase's default privileges give service_role ALL on new tables: the API never deletes
            -- content (rejecting archives it), so DELETE and TRUNCATE are taken away
            EXECUTE 'REVOKE ALL ON ' || t || ' FROM service_role';
            EXECUTE 'GRANT SELECT, INSERT, UPDATE ON ' || t || ' TO service_role';
        END IF;
    END LOOP;
END
$$;

-- ------------------------------------------------------------
-- 030d. status functions (same contract as set_scenario_status)
-- ------------------------------------------------------------
CREATE OR REPLACE FUNCTION public.set_listening_status(
    p_id TEXT, p_to_status TEXT, p_actor TEXT, p_reason TEXT, p_details JSONB, p_expected_status TEXT DEFAULT NULL
) RETURNS JSONB
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = public, pg_temp
SET lock_timeout = '5s'
AS $$
DECLARE
    v_from  TEXT;
    v_audit BIGINT;
BEGIN
    IF p_to_status IS NULL OR p_to_status NOT IN ('DRAFT', 'REVIEW', 'PUBLISHED', 'ARCHIVED') THEN
        RAISE EXCEPTION 'set_listening_status: invalid status %', p_to_status USING ERRCODE = '22023';
    END IF;
    IF p_actor IS NULL OR p_actor = '' THEN
        RAISE EXCEPTION 'set_listening_status: actor is required' USING ERRCODE = '22023';
    END IF;
    IF p_details IS NOT NULL AND jsonb_typeof(p_details) <> 'object' THEN
        RAISE EXCEPTION 'set_listening_status: details must be an object' USING ERRCODE = '22023';
    END IF;
    SELECT status INTO v_from FROM public.listening_exercises WHERE id = p_id FOR UPDATE;
    IF NOT FOUND THEN
        RETURN jsonb_build_object('status', 'not_found');
    END IF;
    IF p_expected_status IS NOT NULL AND v_from IS DISTINCT FROM p_expected_status THEN
        RETURN jsonb_build_object('status', 'conflict', 'current', v_from);
    END IF;
    IF v_from = p_to_status THEN
        RETURN jsonb_build_object('status', 'unchanged', 'current', v_from);
    END IF;
    UPDATE public.listening_exercises SET status = p_to_status, updated_at = now(),
           reviewed_by = CASE WHEN p_to_status = 'PUBLISHED' THEN p_actor ELSE reviewed_by END,
           reviewed_at = CASE WHEN p_to_status = 'PUBLISHED' THEN now() ELSE reviewed_at END
    WHERE id = p_id;
    INSERT INTO public.content_audit_log (word_id, action, actor, from_status, to_status, reason, details)
    VALUES ('listening:' || p_id, 'listening_status_change', p_actor, v_from, p_to_status,
            left(p_reason, 500), COALESCE(p_details, '{}'::jsonb))
    RETURNING id INTO v_audit;
    RETURN jsonb_build_object('status', 'changed', 'from', v_from, 'to', p_to_status, 'audit_id', v_audit);
END;
$$;

CREATE OR REPLACE FUNCTION public.set_drill_status(
    p_id TEXT, p_to_status TEXT, p_actor TEXT, p_reason TEXT, p_details JSONB, p_expected_status TEXT DEFAULT NULL
) RETURNS JSONB
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = public, pg_temp
SET lock_timeout = '5s'
AS $$
DECLARE
    v_from  TEXT;
    v_audit BIGINT;
BEGIN
    IF p_to_status IS NULL OR p_to_status NOT IN ('DRAFT', 'REVIEW', 'PUBLISHED', 'ARCHIVED') THEN
        RAISE EXCEPTION 'set_drill_status: invalid status %', p_to_status USING ERRCODE = '22023';
    END IF;
    IF p_actor IS NULL OR p_actor = '' THEN
        RAISE EXCEPTION 'set_drill_status: actor is required' USING ERRCODE = '22023';
    END IF;
    IF p_details IS NOT NULL AND jsonb_typeof(p_details) <> 'object' THEN
        RAISE EXCEPTION 'set_drill_status: details must be an object' USING ERRCODE = '22023';
    END IF;
    SELECT status INTO v_from FROM public.pronunciation_drills WHERE id = p_id FOR UPDATE;
    IF NOT FOUND THEN
        RETURN jsonb_build_object('status', 'not_found');
    END IF;
    IF p_expected_status IS NOT NULL AND v_from IS DISTINCT FROM p_expected_status THEN
        RETURN jsonb_build_object('status', 'conflict', 'current', v_from);
    END IF;
    IF v_from = p_to_status THEN
        RETURN jsonb_build_object('status', 'unchanged', 'current', v_from);
    END IF;
    UPDATE public.pronunciation_drills SET status = p_to_status, updated_at = now(),
           reviewed_by = CASE WHEN p_to_status = 'PUBLISHED' THEN p_actor ELSE reviewed_by END,
           reviewed_at = CASE WHEN p_to_status = 'PUBLISHED' THEN now() ELSE reviewed_at END
    WHERE id = p_id;
    INSERT INTO public.content_audit_log (word_id, action, actor, from_status, to_status, reason, details)
    VALUES ('drill:' || p_id, 'drill_status_change', p_actor, v_from, p_to_status,
            left(p_reason, 500), COALESCE(p_details, '{}'::jsonb))
    RETURNING id INTO v_audit;
    RETURN jsonb_build_object('status', 'changed', 'from', v_from, 'to', p_to_status, 'audit_id', v_audit);
END;
$$;

DO $$
DECLARE
    f TEXT;
BEGIN
    FOREACH f IN ARRAY ARRAY[
        'public.set_listening_status(TEXT, TEXT, TEXT, TEXT, JSONB, TEXT)',
        'public.set_drill_status(TEXT, TEXT, TEXT, TEXT, JSONB, TEXT)']
    LOOP
        EXECUTE 'REVOKE EXECUTE ON FUNCTION ' || f || ' FROM PUBLIC';
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN
            EXECUTE 'REVOKE EXECUTE ON FUNCTION ' || f || ' FROM anon';
        END IF;
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN
            EXECUTE 'REVOKE EXECUTE ON FUNCTION ' || f || ' FROM authenticated';
        END IF;
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'service_role') THEN
            EXECUTE 'GRANT EXECUTE ON FUNCTION ' || f || ' TO service_role';
        END IF;
    END LOOP;
END
$$;

NOTIFY pgrst, 'reload schema';
