-- Rollback for proposed migration 034: Exam Vocabulary Intelligence.
DROP TABLE IF EXISTS public.learner_exam_enrollments;
DROP TABLE IF EXISTS public.exam_assessment_items;
DROP TABLE IF EXISTS public.exam_word_links;
