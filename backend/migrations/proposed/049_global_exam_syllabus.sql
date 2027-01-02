-- ============================================================
-- MIGRATION 049 (PROPOSED): Global English exam syllabus library and content architecture
-- Project  : Vocabist -> Supabase (STAGING/PROD ONLY WITH OWNER APPROVAL)
-- Blueprint: PHASE 3/4 - global English exam syllabus library + content architecture
--
-- Creates:
--   1. public.exam_syllabus_exams: one row per registered examination, carrying the verified
--      issuing-authority source (URL, the real HTTP status recorded at verification time, and
--      whether the authority actually served its content), the provenance class and the review
--      status. The CHECKs encode the provenance policy the dataset follows:
--        * nothing may be approved while its provenance is ai_generated_draft_pending_review
--          (the same shape as migration 035's approval CHECKs);
--        * nothing may be approved unless its source was verified;
--        * source_verified may not be true without a real recorded 2xx/3xx status, so a record
--          can never claim verification it does not have;
--        * an unverified source must carry a note explaining why (timeout, 403, firewall page).
--      exam_id is the natural TEXT primary key. It is NOT a foreign key to public.exams(slug):
--      this library registers exams at finer granularity than the 6 seeded catalog slugs
--      (for example ielts_academic and ielts_general_training, where public.exams has only
--      'ielts'), so most exam_ids have no matching row and a FK could not be satisfied. The
--      optional catalog_exam_slug column carries the FK for exactly the rows where a matching
--      public.exams row does exist; it stays NULL otherwise.
--   2. public.exam_syllabus_sections: the published section structure per exam, keyed on
--      (exam_id, section_id). Empty for an exam whose authority published no section structure.
--   3. public.exam_syllabus_topics: Exam -> Section -> Skill -> Topic -> Subtopic. parent_topic_id
--      is a self-reference (NULL at the top level) and may not point at the row itself.
--   4. public.exam_syllabus_vocabulary_sets: canonical groupings of lemmas. A vocabulary set may
--      never claim official_published_syllabus provenance (CHECK): no issuing authority in this
--      library publishes a vocabulary list, so a set is always editorial.
--   5. public.exam_syllabus_word_links: the de-duplication table. A word is linked to an exam and
--      a topic, never copied per exam. word_id references public.words(id) - the canonical Word DNA
--      record stays the single source of truth for the word itself - and the primary key
--      (word_id, exam_id, topic_id) makes a duplicate link impossible.
--
-- Safety   : Additive. Creates five new tables and their indexes, policies and comments and nothing
--            else. Changes no existing table, row, function, policy or privilege. Contains no DROP,
--            TRUNCATE, DELETE or UPDATE of existing data. Does not touch users.xp, users.tier, FSRS
--            columns, entitlements, AI settings, learner data or any existing exam content table.
--            FSRS-6 remains the sole authority for review scheduling.
-- Depends  : 001 (public.exams), 002 (public.words)
-- Rollback : backend/migrations/proposed/049_global_exam_syllabus_rollback.sql
-- Verify   : backend/migrations/verify/049_functional_check.sql
-- ============================================================

DO $$
BEGIN
    IF to_regclass('public.exams') IS NULL THEN
        RAISE EXCEPTION 'migration 049: public.exams missing (apply 001 first)' USING ERRCODE = '55000';
    END IF;
    IF to_regclass('public.words') IS NULL THEN
        RAISE EXCEPTION 'migration 049: public.words missing (apply 002 first)' USING ERRCODE = '55000';
    END IF;
END
$$;

-- ------------------------------------------------------------------ exam_syllabus_exams
CREATE TABLE IF NOT EXISTS public.exam_syllabus_exams (
    exam_id                  text        PRIMARY KEY CHECK (exam_id ~ '^[a-z0-9_]{2,60}$'),
    official_name            text        NOT NULL CHECK (length(trim(official_name)) > 0),
    country_region           text        NOT NULL CHECK (length(trim(country_region)) > 0),
    exam_category            text        NOT NULL CHECK (length(trim(exam_category)) > 0),
    exam_authority           text        NOT NULL CHECK (length(trim(exam_authority)) > 0),
    catalog_exam_slug        text        REFERENCES public.exams (slug) ON DELETE SET NULL,
    official_source_url      text        NOT NULL CHECK (official_source_url ~ '^https?://'),
    source_verification_date date        NOT NULL,
    source_http_status       integer     CHECK (source_http_status IS NULL
                                                OR (source_http_status BETWEEN 100 AND 599)),
    source_verified          boolean     NOT NULL DEFAULT false,
    syllabus_version         text,
    sections                 jsonb       NOT NULL DEFAULT '[]'::jsonb
                                         CHECK (jsonb_typeof(sections) = 'array'),
    vocabulary_topics        jsonb       NOT NULL DEFAULT '[]'::jsonb
                                         CHECK (jsonb_typeof(vocabulary_topics) = 'array'),
    grammar_topics           text[]      NOT NULL DEFAULT ARRAY[]::text[],
    reading_skills           text[]      NOT NULL DEFAULT ARRAY[]::text[],
    question_types           text[]      NOT NULL DEFAULT ARRAY[]::text[],
    difficulty_levels        text[]      NOT NULL DEFAULT ARRAY[]::text[],
    cefr_mapping             jsonb,
    preparation_objectives   text[]      NOT NULL DEFAULT ARRAY[]::text[],
    word_categories          text[]      NOT NULL DEFAULT ARRAY[]::text[],
    provenance_class         text        NOT NULL CHECK (provenance_class IN (
        'official_published_syllabus',
        'official_format_description',
        'expert_curated_exam_aligned',
        'ai_generated_draft_pending_review'
    )),
    review_status            text        NOT NULL DEFAULT 'research' CHECK (review_status IN (
        'research', 'pending_review', 'approved', 'rejected', 'needs_correction', 'archived'
    )),
    last_verified            date,
    notes                    text        NOT NULL DEFAULT '',
    version                  integer     NOT NULL DEFAULT 1 CHECK (version >= 1),
    updated_at               timestamptz NOT NULL DEFAULT now(),
    created_at               timestamptz NOT NULL DEFAULT now(),
    -- generated content can never be approved, as in migration 035
    CHECK (review_status <> 'approved' OR provenance_class <> 'ai_generated_draft_pending_review'),
    -- approval requires a source the authority actually served
    CHECK (review_status <> 'approved' OR source_verified),
    -- verification cannot be claimed without a real recorded status
    CHECK (NOT source_verified OR (source_http_status IS NOT NULL
                                   AND source_http_status BETWEEN 200 AND 399)),
    -- an unverified source must say why
    CHECK (source_verified OR length(trim(notes)) > 0)
);

CREATE INDEX IF NOT EXISTS exam_syllabus_exams_category_review_idx
    ON public.exam_syllabus_exams (exam_category, review_status);
CREATE INDEX IF NOT EXISTS exam_syllabus_exams_country_idx
    ON public.exam_syllabus_exams (country_region);
CREATE INDEX IF NOT EXISTS exam_syllabus_exams_provenance_idx
    ON public.exam_syllabus_exams (provenance_class, review_status);

-- ------------------------------------------------------------------ exam_syllabus_sections
CREATE TABLE IF NOT EXISTS public.exam_syllabus_sections (
    exam_id          text        NOT NULL REFERENCES public.exam_syllabus_exams (exam_id) ON DELETE CASCADE,
    section_id       text        NOT NULL CHECK (section_id ~ '^[a-z0-9_]{1,80}$'),
    name             text        NOT NULL CHECK (length(trim(name)) > 0),
    section_position integer     NOT NULL DEFAULT 1 CHECK (section_position >= 1),
    skills_assessed  text[]      NOT NULL DEFAULT ARRAY[]::text[],
    duration_text    text,
    parts            integer     CHECK (parts IS NULL OR parts >= 1),
    questions        integer     CHECK (questions IS NULL OR questions >= 1),
    task_types       text[]      NOT NULL DEFAULT ARRAY[]::text[],
    purpose          text,
    provenance_class text        NOT NULL CHECK (provenance_class IN (
        'official_published_syllabus',
        'official_format_description',
        'expert_curated_exam_aligned',
        'ai_generated_draft_pending_review'
    )),
    review_status    text        NOT NULL DEFAULT 'research' CHECK (review_status IN (
        'research', 'pending_review', 'approved', 'rejected', 'needs_correction', 'archived'
    )),
    created_at       timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (exam_id, section_id),
    CHECK (review_status <> 'approved' OR provenance_class <> 'ai_generated_draft_pending_review')
);

CREATE INDEX IF NOT EXISTS exam_syllabus_sections_exam_position_idx
    ON public.exam_syllabus_sections (exam_id, section_position);

-- ------------------------------------------------------------------ exam_syllabus_topics
CREATE TABLE IF NOT EXISTS public.exam_syllabus_topics (
    topic_id            text        PRIMARY KEY CHECK (length(trim(topic_id)) BETWEEN 1 AND 160),
    exam_id             text        NOT NULL REFERENCES public.exam_syllabus_exams (exam_id) ON DELETE CASCADE,
    section_id          text,
    section             text,
    skill               text,
    title               text        NOT NULL CHECK (length(trim(title)) > 0),
    description         text        NOT NULL DEFAULT '',
    -- NO ACTION (not RESTRICT) so that the ON DELETE CASCADE from exam_syllabus_exams can remove a
    -- parent and its children in the same statement; the check still runs at statement end.
    parent_topic_id     text        REFERENCES public.exam_syllabus_topics (topic_id),
    difficulty          text,
    learning_objectives text[]      NOT NULL DEFAULT ARRAY[]::text[],
    question_types      text[]      NOT NULL DEFAULT ARRAY[]::text[],
    source_references   text[]      NOT NULL DEFAULT ARRAY[]::text[],
    provenance_class    text        NOT NULL CHECK (provenance_class IN (
        'official_published_syllabus',
        'official_format_description',
        'expert_curated_exam_aligned',
        'ai_generated_draft_pending_review'
    )),
    review_status       text        NOT NULL DEFAULT 'research' CHECK (review_status IN (
        'research', 'pending_review', 'approved', 'rejected', 'needs_correction', 'archived'
    )),
    created_at          timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (exam_id, section_id)
        REFERENCES public.exam_syllabus_sections (exam_id, section_id) ON DELETE CASCADE,
    CHECK (parent_topic_id IS NULL OR parent_topic_id <> topic_id),
    CHECK (review_status <> 'approved' OR provenance_class <> 'ai_generated_draft_pending_review')
);

CREATE INDEX IF NOT EXISTS exam_syllabus_topics_exam_section_idx
    ON public.exam_syllabus_topics (exam_id, section_id);
CREATE INDEX IF NOT EXISTS exam_syllabus_topics_parent_idx
    ON public.exam_syllabus_topics (parent_topic_id);
CREATE INDEX IF NOT EXISTS exam_syllabus_topics_review_idx
    ON public.exam_syllabus_topics (exam_id, review_status);

-- ------------------------------------------------------------------ exam_syllabus_vocabulary_sets
CREATE TABLE IF NOT EXISTS public.exam_syllabus_vocabulary_sets (
    set_id           text        PRIMARY KEY CHECK (set_id ~ '^[a-z0-9_]{2,80}$'),
    title            text        NOT NULL CHECK (length(trim(title)) > 0),
    description      text        NOT NULL DEFAULT '',
    cefr_level       text        CHECK (cefr_level IS NULL OR cefr_level IN ('A1','A2','B1','B2','C1','C2')),
    word_categories  text[]      NOT NULL DEFAULT ARRAY[]::text[],
    provenance_class text        NOT NULL CHECK (provenance_class IN (
        'official_format_description',
        'expert_curated_exam_aligned',
        'ai_generated_draft_pending_review'
    )),
    review_status    text        NOT NULL DEFAULT 'research' CHECK (review_status IN (
        'research', 'pending_review', 'approved', 'rejected', 'needs_correction', 'archived'
    )),
    created_at       timestamptz NOT NULL DEFAULT now(),
    -- no issuing authority in this library publishes a vocabulary list, so a set is never an
    -- official syllabus document and may never be labelled as one
    CHECK (provenance_class <> 'official_published_syllabus'),
    CHECK (review_status <> 'approved' OR provenance_class <> 'ai_generated_draft_pending_review')
);

CREATE INDEX IF NOT EXISTS exam_syllabus_vocabulary_sets_review_idx
    ON public.exam_syllabus_vocabulary_sets (review_status, cefr_level);

-- ------------------------------------------------------------------ exam_syllabus_word_links
CREATE TABLE IF NOT EXISTS public.exam_syllabus_word_links (
    word_id          text        NOT NULL REFERENCES public.words (id) ON DELETE CASCADE,
    exam_id          text        NOT NULL REFERENCES public.exam_syllabus_exams (exam_id) ON DELETE CASCADE,
    topic_id         text        NOT NULL REFERENCES public.exam_syllabus_topics (topic_id) ON DELETE CASCADE,
    set_id           text        REFERENCES public.exam_syllabus_vocabulary_sets (set_id) ON DELETE SET NULL,
    relevance_basis  text        NOT NULL CHECK (length(trim(relevance_basis)) BETWEEN 3 AND 1000),
    provenance_class text        NOT NULL DEFAULT 'expert_curated_exam_aligned'
                                 CHECK (provenance_class IN (
        'official_published_syllabus',
        'official_format_description',
        'expert_curated_exam_aligned',
        'ai_generated_draft_pending_review'
    )),
    review_status    text        NOT NULL DEFAULT 'research' CHECK (review_status IN (
        'research', 'pending_review', 'approved', 'rejected', 'needs_correction', 'archived'
    )),
    created_at       timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (word_id, exam_id, topic_id),
    CHECK (review_status <> 'approved' OR provenance_class <> 'ai_generated_draft_pending_review')
);

CREATE INDEX IF NOT EXISTS exam_syllabus_word_links_exam_idx
    ON public.exam_syllabus_word_links (exam_id, review_status);
CREATE INDEX IF NOT EXISTS exam_syllabus_word_links_word_idx
    ON public.exam_syllabus_word_links (word_id);
CREATE INDEX IF NOT EXISTS exam_syllabus_word_links_topic_idx
    ON public.exam_syllabus_word_links (topic_id);
CREATE INDEX IF NOT EXISTS exam_syllabus_word_links_set_idx
    ON public.exam_syllabus_word_links (set_id);

-- ------------------------------------------------------------------ row level security
ALTER TABLE public.exam_syllabus_exams            ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.exam_syllabus_sections         ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.exam_syllabus_topics           ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.exam_syllabus_vocabulary_sets  ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.exam_syllabus_word_links       ENABLE ROW LEVEL SECURITY;

REVOKE ALL ON TABLE public.exam_syllabus_exams           FROM PUBLIC;
REVOKE ALL ON TABLE public.exam_syllabus_sections        FROM PUBLIC;
REVOKE ALL ON TABLE public.exam_syllabus_topics          FROM PUBLIC;
REVOKE ALL ON TABLE public.exam_syllabus_vocabulary_sets FROM PUBLIC;
REVOKE ALL ON TABLE public.exam_syllabus_word_links      FROM PUBLIC;

-- ------------------------------------------------------------------ privileges (service_role only)
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN
        REVOKE ALL ON TABLE public.exam_syllabus_exams, public.exam_syllabus_sections,
                            public.exam_syllabus_topics, public.exam_syllabus_vocabulary_sets,
                            public.exam_syllabus_word_links FROM anon;
    END IF;
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN
        REVOKE ALL ON TABLE public.exam_syllabus_exams, public.exam_syllabus_sections,
                            public.exam_syllabus_topics, public.exam_syllabus_vocabulary_sets,
                            public.exam_syllabus_word_links FROM authenticated;
    END IF;
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'service_role') THEN
        REVOKE ALL ON TABLE public.exam_syllabus_exams, public.exam_syllabus_sections,
                            public.exam_syllabus_topics, public.exam_syllabus_vocabulary_sets,
                            public.exam_syllabus_word_links FROM service_role;
        GRANT SELECT, INSERT, UPDATE ON TABLE public.exam_syllabus_exams           TO service_role;
        GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public.exam_syllabus_sections        TO service_role;
        GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public.exam_syllabus_topics          TO service_role;
        GRANT SELECT, INSERT, UPDATE ON TABLE public.exam_syllabus_vocabulary_sets TO service_role;
        GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public.exam_syllabus_word_links      TO service_role;
    END IF;
END
$$;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE schemaname = 'public'
                   AND tablename = 'exam_syllabus_exams' AND policyname = 'exam_syllabus_exams_service_role') THEN
        CREATE POLICY exam_syllabus_exams_service_role ON public.exam_syllabus_exams
            FOR ALL TO service_role USING (true) WITH CHECK (true);
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE schemaname = 'public'
                   AND tablename = 'exam_syllabus_sections' AND policyname = 'exam_syllabus_sections_service_role') THEN
        CREATE POLICY exam_syllabus_sections_service_role ON public.exam_syllabus_sections
            FOR ALL TO service_role USING (true) WITH CHECK (true);
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE schemaname = 'public'
                   AND tablename = 'exam_syllabus_topics' AND policyname = 'exam_syllabus_topics_service_role') THEN
        CREATE POLICY exam_syllabus_topics_service_role ON public.exam_syllabus_topics
            FOR ALL TO service_role USING (true) WITH CHECK (true);
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE schemaname = 'public'
                   AND tablename = 'exam_syllabus_vocabulary_sets'
                   AND policyname = 'exam_syllabus_vocabulary_sets_service_role') THEN
        CREATE POLICY exam_syllabus_vocabulary_sets_service_role ON public.exam_syllabus_vocabulary_sets
            FOR ALL TO service_role USING (true) WITH CHECK (true);
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE schemaname = 'public'
                   AND tablename = 'exam_syllabus_word_links'
                   AND policyname = 'exam_syllabus_word_links_service_role') THEN
        CREATE POLICY exam_syllabus_word_links_service_role ON public.exam_syllabus_word_links
            FOR ALL TO service_role USING (true) WITH CHECK (true);
    END IF;
END
$$;

-- ------------------------------------------------------------------ comments
COMMENT ON TABLE public.exam_syllabus_exams IS
    'Global exam syllabus registry (migration 049). One row per examination with its verified issuing-authority '
    'source, the real HTTP status recorded at verification, provenance class and review status. exam_id has no FK '
    'to public.exams(slug) because this library registers exams more finely than the seeded catalog; '
    'catalog_exam_slug carries that FK only where a matching row exists.';
COMMENT ON COLUMN public.exam_syllabus_exams.source_verified IS
    'True only when the request succeeded AND the authority served its own content. A 2xx that returned a '
    'firewall challenge, an empty client-rendered shell or a portal index without a syllabus is false.';
COMMENT ON TABLE public.exam_syllabus_sections IS
    'Published section structure per exam (migration 049). Empty for an exam whose authority published none.';
COMMENT ON TABLE public.exam_syllabus_topics IS
    'Exam -> Section -> Skill -> Topic -> Subtopic hierarchy (migration 049). parent_topic_id is NULL at the top '
    'level and may never point at the row itself.';
COMMENT ON TABLE public.exam_syllabus_vocabulary_sets IS
    'Canonical lemma groupings (migration 049). Never an official exam wordlist: official_published_syllabus is '
    'refused by CHECK because no issuing authority in this library publishes a vocabulary list.';
COMMENT ON TABLE public.exam_syllabus_word_links IS
    'Word-to-exam de-duplication table (migration 049). A word is linked, never copied per exam: word_id '
    'references the canonical Word DNA row in public.words(id) and the primary key (word_id, exam_id, topic_id) '
    'makes duplicate links impossible.';
