-- Rollback for proposed migration 035: Indian Exam Sources & Review Audit.
DROP TABLE IF EXISTS public.exam_content_review_audit;
DROP TABLE IF EXISTS public.exam_content_items;
DROP TABLE IF EXISTS public.exam_sources;
