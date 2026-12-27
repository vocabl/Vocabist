-- Migration 035 (proposed): Verified Indian Exam Sources, Content Items & Review Audit.
-- Additive, idempotent, backward-compatible. Do NOT apply to production or shared staging without owner authorization.
-- Depends: 001 (public.exams), 002 (public.words), 003 (public.users)
-- Optional note: Independent of unapplied proposed Migration 034 (no hard FK dependency on 034).
--
-- Auth/RLS convention: matches migrations 003/004/019/033/034 (service_role only; direct anon/authenticated revoked).

CREATE TABLE IF NOT EXISTS public.exam_sources (
    source_id           text PRIMARY KEY,
    title               text NOT NULL CHECK (length(trim(title)) > 0),
    publisher           text NOT NULL CHECK (length(trim(publisher)) > 0),
    exam_slug           text NOT NULL REFERENCES public.exams(slug) ON DELETE CASCADE,
    exam_category       text NOT NULL,
    year                integer CHECK (year IS NULL OR (year >= 1990 AND year <= 2100)),
    section             text,
    source_url          text NOT NULL CHECK (source_url ~ '^https?://'),
    retrieved_at        timestamptz NOT NULL DEFAULT now(),
    source_type         text NOT NULL CHECK (source_type IN (
        'official_syllabus',
        'official_historical_paper',
        'licensed_material',
        'editorial_practice',
        'ai_generated_practice',
        'unverified_research_lead'
    )),
    license_status      text NOT NULL CHECK (license_status IN (
        'public_domain', 'government_open', 'owned', 'licensed',
        'reference_only', 'restricted', 'unclear'
    )),
    verification_status text NOT NULL DEFAULT 'research' CHECK (verification_status IN (
        'research', 'pending_review', 'approved', 'rejected', 'needs_correction', 'archived'
    )),
    reviewer_id         text REFERENCES public.users(user_id) ON DELETE SET NULL,
    version             integer NOT NULL DEFAULT 1 CHECK (version >= 1),
    notes               text,
    updated_at          timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS exam_sources_exam_status_idx
    ON public.exam_sources (exam_slug, verification_status);

CREATE TABLE IF NOT EXISTS public.exam_content_items (
    fingerprint         text PRIMARY KEY,
    exam_slug           text NOT NULL REFERENCES public.exams(slug) ON DELETE CASCADE,
    source_id           text NOT NULL REFERENCES public.exam_sources(source_id) ON DELETE RESTRICT,
    record_kind         text NOT NULL CHECK (record_kind IN ('vocab', 'pyq', 'practice', 'syllabus_topic')),
    vocabulary_kind     text NOT NULL DEFAULT 'exam_english' CHECK (vocabulary_kind IN (
        'general_english', 'exam_english', 'technical_terminology', 'ai_practice'
    )),
    word_id             text REFERENCES public.words(id) ON DELETE SET NULL,
    section             text,
    year                integer CHECK (year IS NULL OR (year >= 1990 AND year <= 2100)),
    source_type         text NOT NULL CHECK (source_type IN (
        'official_syllabus',
        'official_historical_paper',
        'licensed_material',
        'editorial_practice',
        'ai_generated_practice',
        'unverified_research_lead'
    )),
    license_status      text NOT NULL CHECK (license_status IN (
        'public_domain', 'government_open', 'owned', 'licensed',
        'reference_only', 'restricted', 'unclear'
    )),
    metadata_only       boolean NOT NULL DEFAULT false,
    is_official_pyq     boolean NOT NULL DEFAULT false,
    review_status       text NOT NULL DEFAULT 'research' CHECK (review_status IN (
        'research', 'pending_review', 'approved', 'rejected', 'needs_correction', 'archived'
    )),
    payload             jsonb NOT NULL DEFAULT '{}'::jsonb,
    version             integer NOT NULL DEFAULT 1 CHECK (version >= 1),
    reviewer_id         text REFERENCES public.users(user_id) ON DELETE SET NULL,
    reviewed_at         timestamptz,
    created_at          timestamptz NOT NULL DEFAULT now(),
    CHECK (NOT is_official_pyq OR source_type = 'official_historical_paper'),
    CHECK (review_status <> 'approved' OR source_type NOT IN ('ai_generated_practice', 'unverified_research_lead')),
    CHECK (review_status <> 'approved' OR license_status IN ('public_domain', 'government_open', 'owned', 'licensed'))
);

CREATE INDEX IF NOT EXISTS exam_content_items_exam_review_idx
    ON public.exam_content_items (exam_slug, review_status);

CREATE TABLE IF NOT EXISTS public.exam_content_review_audit (
    id                  bigserial PRIMARY KEY,
    fingerprint         text NOT NULL REFERENCES public.exam_content_items(fingerprint) ON DELETE CASCADE,
    from_status         text NOT NULL,
    to_status           text NOT NULL,
    reviewer_id         text NOT NULL REFERENCES public.users(user_id) ON DELETE RESTRICT,
    reason              text NOT NULL DEFAULT '',
    decided_at          timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS exam_content_review_audit_fp_idx
    ON public.exam_content_review_audit (fingerprint, decided_at DESC);

ALTER TABLE public.exam_sources ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.exam_content_items ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.exam_content_review_audit ENABLE ROW LEVEL SECURITY;

REVOKE ALL ON public.exam_sources FROM anon, authenticated;
REVOKE ALL ON public.exam_content_items FROM anon, authenticated;
REVOKE ALL ON public.exam_content_review_audit FROM anon, authenticated;
REVOKE ALL ON SEQUENCE public.exam_content_review_audit_id_seq FROM anon, authenticated;

GRANT SELECT, INSERT, UPDATE, DELETE ON public.exam_sources TO service_role;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.exam_content_items TO service_role;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.exam_content_review_audit TO service_role;
GRANT USAGE, SELECT ON SEQUENCE public.exam_content_review_audit_id_seq TO service_role;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE schemaname = 'public' AND tablename = 'exam_sources' AND policyname = 'exam_sources_service_role') THEN
        CREATE POLICY exam_sources_service_role ON public.exam_sources
            FOR ALL TO service_role USING (true) WITH CHECK (true);
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE schemaname = 'public' AND tablename = 'exam_content_items' AND policyname = 'exam_content_items_service_role') THEN
        CREATE POLICY exam_content_items_service_role ON public.exam_content_items
            FOR ALL TO service_role USING (true) WITH CHECK (true);
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE schemaname = 'public' AND tablename = 'exam_content_review_audit' AND policyname = 'exam_content_review_audit_service_role') THEN
        CREATE POLICY exam_content_review_audit_service_role ON public.exam_content_review_audit
            FOR ALL TO service_role USING (true) WITH CHECK (true);
    END IF;
END $$;
