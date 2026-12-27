-- Migration 034 (proposed): Exam Vocabulary Intelligence metadata, assessments & enrollments.
-- Additive, idempotent, backward-compatible. Do NOT apply to production or shared staging without owner authorization.
-- Depends: 001 (public.exams), 002 (public.words), 003 (public.users)
-- Optional note: Runtime adaptive features degrade gracefully if Migration 033 is not yet applied.
--
-- Auth/RLS convention: matches migrations 003/004/019/033 (service_role only; direct anon/authenticated revoked).

CREATE TABLE IF NOT EXISTS public.exam_word_links (
    exam_slug           text NOT NULL REFERENCES public.exams(slug) ON DELETE CASCADE,
    word_id             text NOT NULL REFERENCES public.words(id) ON DELETE CASCADE,
    relevance_score     integer NOT NULL DEFAULT 0 CHECK (relevance_score >= 0 AND relevance_score <= 100),
    domain              text,
    provenance          text NOT NULL CHECK (provenance IN ('verified_tag', 'estimated_unverified')),
    verification_status text NOT NULL CHECK (verification_status IN ('verified', 'review', 'estimated', 'unverified')),
    source_name         text,
    source_ref          text,
    verified_at         timestamptz,
    updated_at          timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (exam_slug, word_id)
);

CREATE TABLE IF NOT EXISTS public.exam_assessment_items (
    id                  text PRIMARY KEY,
    exam_slug           text NOT NULL REFERENCES public.exams(slug) ON DELETE CASCADE,
    word_id             text REFERENCES public.words(id) ON DELETE SET NULL,
    format              text NOT NULL CHECK (length(trim(format)) > 0),
    difficulty          text,
    prompt              text NOT NULL CHECK (length(trim(prompt)) >= 10),
    options             jsonb NOT NULL,
    answer_index        integer NOT NULL CHECK (answer_index >= 0),
    explanation         text NOT NULL CHECK (length(trim(explanation)) > 0),
    source_name         text NOT NULL CHECK (length(trim(source_name)) > 0),
    source_ref          text NOT NULL CHECK (length(trim(source_ref)) > 0),
    license_status      text NOT NULL CHECK (length(trim(license_status)) > 0),
    is_official_pyq     boolean NOT NULL DEFAULT false,
    verification_status text NOT NULL CHECK (verification_status IN ('verified', 'review', 'estimated', 'unverified')),
    retrieved_at        timestamptz NOT NULL DEFAULT now(),
    CHECK (NOT is_official_pyq OR verification_status = 'verified')
);

CREATE INDEX IF NOT EXISTS exam_assessment_items_exam_idx
    ON public.exam_assessment_items (exam_slug, verification_status);

CREATE TABLE IF NOT EXISTS public.learner_exam_enrollments (
    user_id             text NOT NULL REFERENCES public.users(user_id) ON DELETE CASCADE,
    exam_slug           text NOT NULL REFERENCES public.exams(slug) ON DELETE CASCADE,
    target_date         date,
    daily_minutes       integer NOT NULL DEFAULT 10 CHECK (daily_minutes >= 5 AND daily_minutes <= 60),
    enrolled_at         timestamptz NOT NULL DEFAULT now(),
    updated_at          timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (user_id, exam_slug)
);

ALTER TABLE public.exam_word_links ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.exam_assessment_items ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.learner_exam_enrollments ENABLE ROW LEVEL SECURITY;

REVOKE ALL ON public.exam_word_links FROM anon, authenticated;
REVOKE ALL ON public.exam_assessment_items FROM anon, authenticated;
REVOKE ALL ON public.learner_exam_enrollments FROM anon, authenticated;

GRANT SELECT, INSERT, UPDATE, DELETE ON public.exam_word_links TO service_role;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.exam_assessment_items TO service_role;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.learner_exam_enrollments TO service_role;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE schemaname = 'public' AND tablename = 'exam_word_links' AND policyname = 'exam_word_links_service_role') THEN
        CREATE POLICY exam_word_links_service_role ON public.exam_word_links
            FOR ALL TO service_role USING (true) WITH CHECK (true);
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE schemaname = 'public' AND tablename = 'exam_assessment_items' AND policyname = 'exam_assessment_items_service_role') THEN
        CREATE POLICY exam_assessment_items_service_role ON public.exam_assessment_items
            FOR ALL TO service_role USING (true) WITH CHECK (true);
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE schemaname = 'public' AND tablename = 'learner_exam_enrollments' AND policyname = 'learner_exam_enrollments_service_role') THEN
        CREATE POLICY learner_exam_enrollments_service_role ON public.learner_exam_enrollments
            FOR ALL TO service_role USING (true) WITH CHECK (true);
    END IF;
END $$;
