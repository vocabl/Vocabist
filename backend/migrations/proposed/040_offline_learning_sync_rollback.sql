-- Rollback for proposed Migration 040 (Offline Learning & Cross-Device Synchronisation).
DROP TABLE IF EXISTS public.offline_review_events;
DROP TABLE IF EXISTS public.sync_conflicts;
DROP TABLE IF EXISTS public.sync_operations;
DROP TABLE IF EXISTS public.user_devices;
