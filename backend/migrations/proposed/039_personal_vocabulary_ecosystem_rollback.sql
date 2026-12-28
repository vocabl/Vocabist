-- Rollback for proposed Migration 039 (Personal Vocabulary Ecosystem).
DROP TABLE IF EXISTS public.personal_import_jobs;
DROP TABLE IF EXISTS public.personal_entry_tags;
DROP TABLE IF EXISTS public.personal_tags;
DROP TABLE IF EXISTS public.personal_collection_items;
DROP TABLE IF EXISTS public.personal_collections;
DROP TABLE IF EXISTS public.personal_vocab_entries;
