-- Rollback for proposed migration 033: Adaptive Vocabulary Intelligence.
DROP TABLE IF EXISTS public.learner_remediation_history;
DROP TABLE IF EXISTS public.learner_confusion_pairs;
DROP TABLE IF EXISTS public.learner_error_events;
