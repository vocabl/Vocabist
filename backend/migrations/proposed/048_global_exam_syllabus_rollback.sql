-- ============================================================
-- ROLLBACK for Migration 048 (Global English exam syllabus library and content architecture)
-- ============================================================
-- Drops only the five tables migration 048 created, in dependency order (links, then topics and
-- sections, then exams and vocabulary sets). Nothing outside these objects is touched: public.exams,
-- public.words, every existing exam content table from migrations 035 and 047, learner data, FSRS
-- columns and all privileges are left exactly as they were.
--
-- There is no evidence to preserve here. Every row in these tables is derived from the versioned
-- repository dataset backend/data/global_exam_syllabus_v1.json and its HTTP verification log
-- backend/data/global_exam_syllabus_v1.sources.log.json, both of which live in git and survive the
-- rollback. Human review decisions are NOT stored here; they live in public.exam_review_decisions
-- and the append-only public.exam_review_events (migration 047), which this rollback does not touch.
--
-- After rollback the API falls back to reading the repository dataset directly, exactly as
-- exam_syllabus_library.py does today.
-- ============================================================

DROP TABLE IF EXISTS public.exam_syllabus_word_links;
DROP TABLE IF EXISTS public.exam_syllabus_topics;
DROP TABLE IF EXISTS public.exam_syllabus_sections;
DROP TABLE IF EXISTS public.exam_syllabus_vocabulary_sets;
DROP TABLE IF EXISTS public.exam_syllabus_exams;
