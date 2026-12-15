-- Functional check of migration 030, run by tools/prod_migrate.py m030 AFTER the migration.
-- Everything happens inside one transaction that ends in ROLLBACK: no row is left behind and no existing row is
-- read or changed (every id used here starts with "m030-check"). Any failed expectation raises and aborts.
BEGIN;
SET LOCAL statement_timeout = '30s';
SET LOCAL lock_timeout = '5s';
DO $$
DECLARE
    r JSONB;
    n INTEGER;
BEGIN
    INSERT INTO public.listening_exercises (id, title, genre, topic, level, transcript, questions, word_count, estimated_duration_s)
    VALUES ('m030-check-listening', 'Check', 'story', 'check', 'B1', '[{"speaker": "A", "text": "Hi."}]',
            '[{"prompt": "x"}]', 1, 1);
    INSERT INTO public.pronunciation_drills (id, focus, level, text, tip, pair)
    VALUES ('m030-check-drill', 'minimal_pair', 'A1', 'ship / sheep', 'Short and long vowel.', '["ship", "sheep"]');

    PERFORM 1 FROM public.listening_exercises WHERE id = 'm030-check-listening' AND status = 'REVIEW' AND provenance = 'CURATED';
    IF NOT FOUND THEN RAISE EXCEPTION 'M030_CHECK listening defaults'; END IF;

    r := public.set_listening_status('m030-check-listening', 'PUBLISHED', 'm030-check', 'check', '{}'::jsonb, 'REVIEW');
    IF r->>'status' <> 'changed' THEN RAISE EXCEPTION 'M030_CHECK listening status'; END IF;
    r := public.set_listening_status('m030-check-listening', 'ARCHIVED', 'm030-check', 'check', '{}'::jsonb, 'REVIEW');
    IF r->>'status' <> 'conflict' THEN RAISE EXCEPTION 'M030_CHECK listening conflict'; END IF;
    r := public.set_drill_status('m030-check-drill', 'ARCHIVED', 'm030-check', 'rejected: check', '{}'::jsonb, 'REVIEW');
    IF r->>'status' <> 'changed' THEN RAISE EXCEPTION 'M030_CHECK drill status'; END IF;
    r := public.set_drill_status('m030-check-missing', 'ARCHIVED', 'm030-check', NULL, NULL, NULL);
    IF r->>'status' <> 'not_found' THEN RAISE EXCEPTION 'M030_CHECK drill not found'; END IF;

    SELECT count(*) INTO n FROM public.content_audit_log
    WHERE actor = 'm030-check' AND word_id IN ('listening:m030-check-listening', 'drill:m030-check-drill');
    IF n <> 2 THEN RAISE EXCEPTION 'M030_CHECK audit rows %', n; END IF;
    PERFORM 1 FROM public.listening_exercises WHERE id = 'm030-check-listening' AND reviewed_by = 'm030-check';
    IF NOT FOUND THEN RAISE EXCEPTION 'M030_CHECK reviewed_by'; END IF;

    BEGIN
        INSERT INTO public.pronunciation_drills (id, focus, level, text, tip, pair)
        VALUES ('m030-check-bad', 'word', 'A1', 'think', 'x', '["a", "b"]');
        RAISE EXCEPTION 'M030_CHECK pair accepted on a word drill';
    EXCEPTION WHEN check_violation THEN NULL;
    END;
    BEGIN
        INSERT INTO public.words (id, headword, canonical_key, content_collection) VALUES
            ('m030-check-word', 'm030 check word', 'm030 check word', 'not_a_collection');
        RAISE EXCEPTION 'M030_CHECK unknown collection accepted';
    EXCEPTION WHEN check_violation THEN NULL;
    END;

    RAISE NOTICE 'M030_FUNCTIONAL_OK';
END
$$;
ROLLBACK;
