-- Rollback for proposed migration 036: Raman AI Learning Companion.
DROP TABLE IF EXISTS public.raman_feedback;
DROP TABLE IF EXISTS public.raman_messages;
DROP TABLE IF EXISTS public.raman_conversations;
