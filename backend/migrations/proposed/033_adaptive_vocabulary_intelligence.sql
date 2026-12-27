-- Migration 033 (proposed): Adaptive Vocabulary Intelligence tables & RLS.
-- Additive, idempotent, backward-compatible. Do NOT apply to production without owner authorization.
-- Depends: 002, 003, 017

CREATE TABLE IF NOT EXISTS public.learner_error_events (
    id                bigserial PRIMARY KEY,
    user_id           text NOT NULL REFERENCES public.users(user_id) ON DELETE CASCADE,
    word_id           text NOT NULL,
    session_id        text,
    attempt_id        text,
    practice_mode     text,
    question_type     text,
    correct           boolean NOT NULL,
    error_category    text NOT NULL,
    confused_with     text,
    response_ms       integer,
    timing_status     text,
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
    word_a_id           text NOT NULL,
    word_b_id           text NOT NULL,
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
    kind                text NOT NULL,
    target_word_ids     text[] NOT NULL DEFAULT '{}'::text[],
    mode                text,
    pre_accuracy        integer,
    post_accuracy       integer,
    outcome             text,
    started_at          timestamptz NOT NULL DEFAULT now(),
    completed_at        timestamptz
);

CREATE INDEX IF NOT EXISTS learner_remediation_history_user_started_idx
    ON public.learner_remediation_history (user_id, started_at DESC);

-- Enable Row Level Security (user-scoped isolation + service_role access)
ALTER TABLE public.learner_error_events ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.learner_confusion_pairs ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.learner_remediation_history ENABLE ROW LEVEL SECURITY;

REVOKE ALL ON public.learner_error_events FROM anon, authenticated;
REVOKE ALL ON public.learner_confusion_pairs FROM anon, authenticated;
REVOKE ALL ON public.learner_remediation_history FROM anon, authenticated;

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
