-- Migration 033 (proposed): Adaptive Vocabulary Intelligence tables & RLS.
-- Additive, idempotent, backward-compatible. Do NOT apply to production without owner authorization.
-- Depends: 002 (public.words), 003 (public.users), 017 (FSRS state on user_word_progress)
--
-- Auth/RLS convention: matches migrations 003/004/019 (custom user_id TEXT keys,
-- accessed strictly via backend service_role; direct anon/authenticated access revoked).

CREATE TABLE IF NOT EXISTS public.learner_error_events (
    id                bigserial PRIMARY KEY,
    user_id           text NOT NULL REFERENCES public.users(user_id) ON DELETE CASCADE,
    word_id           text NOT NULL REFERENCES public.words(id) ON DELETE CASCADE,
    session_id        text,
    attempt_id        text,
    practice_mode     text,
    question_type     text,
    correct           boolean NOT NULL,
    error_category    text NOT NULL CHECK (error_category IN (
        'meaning_confusion',
        'confusable_word_substitution',
        'incorrect_contextual_usage',
        'collocation_mistake',
        'spelling_error',
        'pronunciation_mistake',
        'recall_failure',
        'recognition_failure',
        'sentence_construction_error',
        'slow_uncertain_response',
        'repeated_mistake'
    )),
    confused_with     text REFERENCES public.words(id) ON DELETE SET NULL,
    response_ms       integer CHECK (response_ms IS NULL OR (response_ms >= 0 AND response_ms <= 600000)),
    timing_status     text CHECK (timing_status IS NULL OR timing_status IN (
        'timing_missing',
        'timing_invalid',
        'normal_correct',
        'normal_incorrect',
        'slow_correct_hesitation',
        'slow_incorrect'
    )),
    fsrs_status       text,
    created_at        timestamptz NOT NULL DEFAULT now()
);

CREATE UNIQUE INDEX IF NOT EXISTS learner_error_events_user_attempt_cat_uidx
    ON public.learner_error_events (user_id, attempt_id, error_category)
    WHERE attempt_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS learner_error_events_user_created_idx
    ON public.learner_error_events (user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS learner_error_events_user_word_idx
    ON public.learner_error_events (user_id, word_id);
CREATE INDEX IF NOT EXISTS learner_error_events_user_category_idx
    ON public.learner_error_events (user_id, error_category);

CREATE TABLE IF NOT EXISTS public.learner_confusion_pairs (
    user_id             text NOT NULL REFERENCES public.users(user_id) ON DELETE CASCADE,
    word_a_id           text NOT NULL REFERENCES public.words(id) ON DELETE CASCADE,
    word_b_id           text NOT NULL REFERENCES public.words(id) ON DELETE CASCADE,
    frequency           integer NOT NULL DEFAULT 0 CHECK (frequency >= 0),
    cross_mode          boolean NOT NULL DEFAULT false,
    modes               text[] NOT NULL DEFAULT '{}'::text[],
    verified_relation   boolean NOT NULL DEFAULT false,
    last_confused_at    timestamptz NOT NULL DEFAULT now(),
    updated_at          timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (user_id, word_a_id, word_b_id),
    CHECK (word_a_id < word_b_id)
);

CREATE INDEX IF NOT EXISTS learner_confusion_pairs_user_freq_idx
    ON public.learner_confusion_pairs (user_id, frequency DESC);

CREATE TABLE IF NOT EXISTS public.learner_remediation_history (
    id                  bigserial PRIMARY KEY,
    user_id             text NOT NULL REFERENCES public.users(user_id) ON DELETE CASCADE,
    kind                text NOT NULL CHECK (length(trim(kind)) > 0),
    target_word_ids     text[] NOT NULL DEFAULT '{}'::text[],
    mode                text,
    pre_accuracy        integer CHECK (pre_accuracy IS NULL OR (pre_accuracy >= 0 AND pre_accuracy <= 100)),
    post_accuracy       integer CHECK (post_accuracy IS NULL OR (post_accuracy >= 0 AND post_accuracy <= 100)),
    outcome             text CHECK (outcome IS NULL OR outcome IN (
        'improved',
        'declined',
        'no_clear_change',
        'insufficient_data'
    )),
    started_at          timestamptz NOT NULL DEFAULT now(),
    completed_at        timestamptz,
    CHECK (completed_at IS NULL OR completed_at >= started_at)
);

CREATE INDEX IF NOT EXISTS learner_remediation_history_user_started_idx
    ON public.learner_remediation_history (user_id, started_at DESC);

-- Enable Row Level Security (matches Vocabist custom-auth convention: service_role only)
ALTER TABLE public.learner_error_events ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.learner_confusion_pairs ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.learner_remediation_history ENABLE ROW LEVEL SECURITY;

REVOKE ALL ON public.learner_error_events FROM anon, authenticated;
REVOKE ALL ON public.learner_confusion_pairs FROM anon, authenticated;
REVOKE ALL ON public.learner_remediation_history FROM anon, authenticated;
REVOKE ALL ON SEQUENCE public.learner_error_events_id_seq FROM anon, authenticated;
REVOKE ALL ON SEQUENCE public.learner_remediation_history_id_seq FROM anon, authenticated;

GRANT SELECT, INSERT, UPDATE, DELETE ON public.learner_error_events TO service_role;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.learner_confusion_pairs TO service_role;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.learner_remediation_history TO service_role;
GRANT USAGE, SELECT ON SEQUENCE public.learner_error_events_id_seq TO service_role;
GRANT USAGE, SELECT ON SEQUENCE public.learner_remediation_history_id_seq TO service_role;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE schemaname = 'public' AND tablename = 'learner_error_events' AND policyname = 'learner_error_events_service_role') THEN
        CREATE POLICY learner_error_events_service_role ON public.learner_error_events
            FOR ALL TO service_role USING (true) WITH CHECK (true);
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE schemaname = 'public' AND tablename = 'learner_confusion_pairs' AND policyname = 'learner_confusion_pairs_service_role') THEN
        CREATE POLICY learner_confusion_pairs_service_role ON public.learner_confusion_pairs
            FOR ALL TO service_role USING (true) WITH CHECK (true);
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE schemaname = 'public' AND tablename = 'learner_remediation_history' AND policyname = 'learner_remediation_history_service_role') THEN
        CREATE POLICY learner_remediation_history_service_role ON public.learner_remediation_history
            FOR ALL TO service_role USING (true) WITH CHECK (true);
    END IF;
END $$;
