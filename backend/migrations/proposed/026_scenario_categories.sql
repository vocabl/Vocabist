-- ============================================================
-- MIGRATION 026 (PROPOSED, needs owner approval): more situation categories
-- Project  : Vocabist -> Supabase
-- Purpose  : The Real-world English library (backend/content_batches/rwe_*.py) uses twelve
--            categories that migration 023's CHECK does not list: dining, hotels, transport,
--            health, job_interviews, telephone, directions, requests, disagreements,
--            emergencies, services, online. This widens the CHECK to the 13 existing plus
--            these 12. No row is read or changed; every existing value stays valid.
-- Safety   : Replaces one CHECK constraint with a wider one, in one transaction. Safe to run
--            more than once.
-- Depends  : 023 (the current scenarios_category_check)
-- Run via  : Supabase SQL editor (one transaction), after owner approval. Kept outside the
--            reviewed production sequence (tools/prod_migrate.py) until the owner adds it.
--            Without it, importing those situations reports them as needs_migration and
--            nothing else changes.
-- Rollback : only while no row uses a new category: re-run migration 023's constraint block.
-- ============================================================

ALTER TABLE public.scenarios DROP CONSTRAINT IF EXISTS scenarios_category_check;
ALTER TABLE public.scenarios ADD CONSTRAINT scenarios_category_check CHECK (category IN (
    'everyday', 'meeting_people', 'workplace', 'meetings', 'presentations', 'travel', 'shopping', 'social',
    'education', 'reading_writing', 'correspondence', 'problem_solving', 'technology',
    'dining', 'hotels', 'transport', 'health', 'job_interviews', 'telephone', 'directions', 'requests',
    'disagreements', 'emergencies', 'services', 'online'
));
