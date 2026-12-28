-- Migration 036 (proposed): Raman AI Learning Companion Conversations, Messages & Feedback.
-- Additive, idempotent, backward-compatible. Do NOT apply to production or shared staging without owner authorization.
-- Depends: 001 (public.exams), 002 (public.words), 003 (public.users)
--
-- Auth/RLS convention: matches migrations 003/004/019/033/034/035 (service_role only; direct anon/authenticated revoked).

CREATE TABLE IF NOT EXISTS public.raman_conversations (
    id              text PRIMARY KEY,
    user_id         text NOT NULL REFERENCES public.users(user_id) ON DELETE CASCADE,
    title           text NOT NULL CHECK (length(trim(title)) > 0 AND length(title) <= 160),
    mode            text NOT NULL DEFAULT 'conversation' CHECK (mode IN (
        'learning', 'practice', 'conversation', 'exam_prep',
        'sentence_coach', 'revision', 'challenge'
    )),
    word_id         text REFERENCES public.words(id) ON DELETE SET NULL,
    exam_slug       text REFERENCES public.exams(slug) ON DELETE SET NULL,
    message_count   integer NOT NULL DEFAULT 0 CHECK (message_count >= 0),
    created_at      timestamptz NOT NULL DEFAULT now(),
    updated_at      timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS raman_conversations_user_updated_idx
    ON public.raman_conversations (user_id, updated_at DESC);

CREATE TABLE IF NOT EXISTS public.raman_messages (
    id                  text PRIMARY KEY,
    conversation_id     text NOT NULL REFERENCES public.raman_conversations(id) ON DELETE CASCADE,
    user_id             text NOT NULL REFERENCES public.users(user_id) ON DELETE CASCADE,
    role                text NOT NULL CHECK (role IN ('user', 'assistant')),
    content             text NOT NULL CHECK (length(content) <= 8000),
    source              text CHECK (source IS NULL OR source IN ('user', 'ai_gateway', 'deterministic_grounded', 'safety_guard')),
    model_key           text,
    provider            text,
    fallback_used       boolean NOT NULL DEFAULT false,
    token_count         integer CHECK (token_count IS NULL OR token_count >= 0),
    metadata            jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at          timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS raman_messages_conv_created_idx
    ON public.raman_messages (conversation_id, created_at ASC);
CREATE INDEX IF NOT EXISTS raman_messages_user_idx
    ON public.raman_messages (user_id, created_at DESC);

CREATE TABLE IF NOT EXISTS public.raman_feedback (
    id                  text PRIMARY KEY,
    conversation_id     text NOT NULL REFERENCES public.raman_conversations(id) ON DELETE CASCADE,
    message_id          text NOT NULL REFERENCES public.raman_messages(id) ON DELETE CASCADE,
    user_id             text NOT NULL REFERENCES public.users(user_id) ON DELETE CASCADE,
    rating              text NOT NULL CHECK (rating IN ('helpful', 'not_helpful')),
    comment             text NOT NULL DEFAULT '' CHECK (length(comment) <= 500),
    created_at          timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS raman_feedback_user_idx
    ON public.raman_feedback (user_id, created_at DESC);

ALTER TABLE public.raman_conversations ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.raman_messages ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.raman_feedback ENABLE ROW LEVEL SECURITY;

REVOKE ALL ON public.raman_conversations FROM anon, authenticated;
REVOKE ALL ON public.raman_messages FROM anon, authenticated;
REVOKE ALL ON public.raman_feedback FROM anon, authenticated;

GRANT SELECT, INSERT, UPDATE, DELETE ON public.raman_conversations TO service_role;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.raman_messages TO service_role;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.raman_feedback TO service_role;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE schemaname = 'public' AND tablename = 'raman_conversations' AND policyname = 'raman_conversations_service_role') THEN
        CREATE POLICY raman_conversations_service_role ON public.raman_conversations
            FOR ALL TO service_role USING (true) WITH CHECK (true);
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE schemaname = 'public' AND tablename = 'raman_messages' AND policyname = 'raman_messages_service_role') THEN
        CREATE POLICY raman_messages_service_role ON public.raman_messages
            FOR ALL TO service_role USING (true) WITH CHECK (true);
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE schemaname = 'public' AND tablename = 'raman_feedback' AND policyname = 'raman_feedback_service_role') THEN
        CREATE POLICY raman_feedback_service_role ON public.raman_feedback
            FOR ALL TO service_role USING (true) WITH CHECK (true);
    END IF;
END $$;
