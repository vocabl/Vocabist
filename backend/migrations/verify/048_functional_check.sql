-- ============================================================
-- Functional & security verification for Migration 048. One transaction, ROLLED BACK at the end.
-- ============================================================
BEGIN;

DO $$
DECLARE
    v_caught  boolean;
    v_exam    text := 'verify048_exam';
    v_word    text := 'verify048-word';
    v_topic   text := 'tp_verify048_root';
    v_child   text := 'tp_verify048_child';
    t         text;
BEGIN
    -- structure, RLS and direct-access privileges
    FOREACH t IN ARRAY ARRAY['exam_syllabus_exams', 'exam_syllabus_sections', 'exam_syllabus_topics',
                             'exam_syllabus_vocabulary_sets', 'exam_syllabus_word_links'] LOOP
        IF to_regclass('public.' || t) IS NULL THEN RAISE EXCEPTION '048 check FAIL: % missing', t; END IF;
        IF NOT (SELECT relrowsecurity FROM pg_class WHERE oid = ('public.' || t)::regclass) THEN
            RAISE EXCEPTION '048 check FAIL: RLS off on %', t; END IF;
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon')
           AND has_table_privilege('anon', 'public.' || t, 'SELECT') THEN
            RAISE EXCEPTION '048 check FAIL: anon can read %', t; END IF;
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated')
           AND has_table_privilege('authenticated', 'public.' || t, 'SELECT') THEN
            RAISE EXCEPTION '048 check FAIL: authenticated can read %', t; END IF;
    END LOOP;
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'service_role') THEN
        IF has_table_privilege('service_role', 'public.exam_syllabus_exams', 'DELETE') THEN
            RAISE EXCEPTION '048 check FAIL: service_role may delete registered exams'; END IF;
        IF has_table_privilege('service_role', 'public.exam_syllabus_vocabulary_sets', 'DELETE') THEN
            RAISE EXCEPTION '048 check FAIL: service_role may delete vocabulary sets'; END IF;
        IF NOT has_table_privilege('service_role', 'public.exam_syllabus_word_links', 'INSERT') THEN
            RAISE EXCEPTION '048 check FAIL: service_role cannot write word links'; END IF;
    END IF;

    -- source_verified cannot be claimed without a real recorded 2xx/3xx status
    v_caught := false;
    BEGIN
        INSERT INTO public.exam_syllabus_exams
            (exam_id, official_name, country_region, exam_category, exam_authority, official_source_url,
             source_verification_date, source_http_status, source_verified, provenance_class, review_status, notes)
        VALUES (v_exam, 'Verify 048', 'international', 'international_english_proficiency', 'Verify Authority',
                'https://example.invalid/syllabus', DATE '2027-01-02', NULL, true,
                'official_format_description', 'pending_review', '');
    EXCEPTION WHEN check_violation THEN v_caught := true; END;
    IF NOT v_caught THEN RAISE EXCEPTION '048 check FAIL: verification claimed with no status'; END IF;

    v_caught := false;
    BEGIN
        INSERT INTO public.exam_syllabus_exams
            (exam_id, official_name, country_region, exam_category, exam_authority, official_source_url,
             source_verification_date, source_http_status, source_verified, provenance_class, review_status, notes)
        VALUES (v_exam, 'Verify 048', 'international', 'international_english_proficiency', 'Verify Authority',
                'https://example.invalid/syllabus', DATE '2027-01-02', 403, true,
                'official_format_description', 'pending_review', '');
    EXCEPTION WHEN check_violation THEN v_caught := true; END;
    IF NOT v_caught THEN RAISE EXCEPTION '048 check FAIL: HTTP 403 accepted as verified'; END IF;

    -- an unverified source must explain itself
    v_caught := false;
    BEGIN
        INSERT INTO public.exam_syllabus_exams
            (exam_id, official_name, country_region, exam_category, exam_authority, official_source_url,
             source_verification_date, source_http_status, source_verified, provenance_class, review_status, notes)
        VALUES (v_exam, 'Verify 048', 'international', 'international_english_proficiency', 'Verify Authority',
                'https://example.invalid/syllabus', DATE '2027-01-02', NULL, false,
                'expert_curated_exam_aligned', 'research', '   ');
    EXCEPTION WHEN check_violation THEN v_caught := true; END;
    IF NOT v_caught THEN RAISE EXCEPTION '048 check FAIL: unverified source needs no explanation'; END IF;

    -- a non-http source URL is refused
    v_caught := false;
    BEGIN
        INSERT INTO public.exam_syllabus_exams
            (exam_id, official_name, country_region, exam_category, exam_authority, official_source_url,
             source_verification_date, source_http_status, source_verified, provenance_class, review_status, notes)
        VALUES (v_exam, 'Verify 048', 'international', 'international_english_proficiency', 'Verify Authority',
                'ftp://example.invalid/syllabus', DATE '2027-01-02', 200, true,
                'official_format_description', 'pending_review', 'n/a');
    EXCEPTION WHEN check_violation THEN v_caught := true; END;
    IF NOT v_caught THEN RAISE EXCEPTION '048 check FAIL: non-http source URL accepted'; END IF;

    INSERT INTO public.exam_syllabus_exams
        (exam_id, official_name, country_region, exam_category, exam_authority, official_source_url,
         source_verification_date, source_http_status, source_verified, provenance_class, review_status, notes)
    VALUES (v_exam, 'Verify 048', 'international', 'international_english_proficiency', 'Verify Authority',
            'https://example.invalid/syllabus', DATE '2027-01-02', 200, true,
            'official_format_description', 'pending_review', 'Fetched and read.');

    -- generated drafts can never be approved (same policy as migration 035)
    v_caught := false;
    BEGIN
        UPDATE public.exam_syllabus_exams
           SET provenance_class = 'ai_generated_draft_pending_review', review_status = 'approved'
         WHERE exam_id = v_exam;
    EXCEPTION WHEN check_violation THEN v_caught := true; END;
    IF NOT v_caught THEN RAISE EXCEPTION '048 check FAIL: generated draft approved'; END IF;

    -- approval requires a verified source
    v_caught := false;
    BEGIN
        UPDATE public.exam_syllabus_exams
           SET source_verified = false, source_http_status = NULL, review_status = 'approved'
         WHERE exam_id = v_exam;
    EXCEPTION WHEN check_violation THEN v_caught := true; END;
    IF NOT v_caught THEN RAISE EXCEPTION '048 check FAIL: unverified source approved'; END IF;

    -- sections, then the topic hierarchy
    INSERT INTO public.exam_syllabus_sections
        (exam_id, section_id, name, section_position, skills_assessed, provenance_class, review_status)
    VALUES (v_exam, 'reading', 'Reading', 1, ARRAY['reading_comprehension'],
            'official_format_description', 'pending_review');

    INSERT INTO public.exam_syllabus_topics
        (topic_id, exam_id, section_id, section, skill, title, parent_topic_id, provenance_class, review_status)
    VALUES (v_topic, v_exam, 'reading', 'Reading', 'reading_comprehension', 'Reading', NULL,
            'official_format_description', 'pending_review');

    v_caught := false;
    BEGIN
        UPDATE public.exam_syllabus_topics SET parent_topic_id = v_topic WHERE topic_id = v_topic;
    EXCEPTION WHEN check_violation THEN v_caught := true; END;
    IF NOT v_caught THEN RAISE EXCEPTION '048 check FAIL: topic became its own parent'; END IF;

    v_caught := false;
    BEGIN
        INSERT INTO public.exam_syllabus_topics
            (topic_id, exam_id, section_id, section, skill, title, parent_topic_id, provenance_class, review_status)
        VALUES (v_child, v_exam, 'reading', 'Reading', 'reading_comprehension', 'Child',
                'tp_does_not_exist', 'expert_curated_exam_aligned', 'pending_review');
    EXCEPTION WHEN foreign_key_violation THEN v_caught := true; END;
    IF NOT v_caught THEN RAISE EXCEPTION '048 check FAIL: unresolved parent accepted'; END IF;

    INSERT INTO public.exam_syllabus_topics
        (topic_id, exam_id, section_id, section, skill, title, parent_topic_id, provenance_class, review_status)
    VALUES (v_child, v_exam, 'reading', 'Reading', 'reading_comprehension', 'Child', v_topic,
            'expert_curated_exam_aligned', 'pending_review');

    -- a vocabulary set may never claim an official published syllabus
    v_caught := false;
    BEGIN
        INSERT INTO public.exam_syllabus_vocabulary_sets (set_id, title, cefr_level, provenance_class, review_status)
        VALUES ('vset_verify048', 'Verify set', 'B2', 'official_published_syllabus', 'research');
    EXCEPTION WHEN check_violation THEN v_caught := true; END;
    IF NOT v_caught THEN RAISE EXCEPTION '048 check FAIL: vocabulary set claimed an official syllabus'; END IF;

    INSERT INTO public.exam_syllabus_vocabulary_sets (set_id, title, cefr_level, provenance_class, review_status)
    VALUES ('vset_verify048', 'Verify set', 'B2', 'expert_curated_exam_aligned', 'research');

    -- word links reference the canonical Word DNA row and cannot be duplicated per exam
    INSERT INTO public.words (id, headword, canonical_key) VALUES (v_word, 'verify048', 'verify048');

    v_caught := false;
    BEGIN
        INSERT INTO public.exam_syllabus_word_links (word_id, exam_id, topic_id, set_id, relevance_basis)
        VALUES ('word_does_not_exist', v_exam, v_child, 'vset_verify048', 'verification');
    EXCEPTION WHEN foreign_key_violation THEN v_caught := true; END;
    IF NOT v_caught THEN RAISE EXCEPTION '048 check FAIL: link to an unknown word accepted'; END IF;

    v_caught := false;
    BEGIN
        INSERT INTO public.exam_syllabus_word_links (word_id, exam_id, topic_id, set_id, relevance_basis)
        VALUES (v_word, v_exam, v_child, 'vset_verify048', 'no');
    EXCEPTION WHEN check_violation THEN v_caught := true; END;
    IF NOT v_caught THEN RAISE EXCEPTION '048 check FAIL: link accepted with no relevance basis'; END IF;

    INSERT INTO public.exam_syllabus_word_links (word_id, exam_id, topic_id, set_id, relevance_basis)
    VALUES (v_word, v_exam, v_child, 'vset_verify048', 'Curated alignment awaiting human review.');

    v_caught := false;
    BEGIN
        INSERT INTO public.exam_syllabus_word_links (word_id, exam_id, topic_id, set_id, relevance_basis)
        VALUES (v_word, v_exam, v_child, 'vset_verify048', 'Duplicate of the same link.');
    EXCEPTION WHEN unique_violation THEN v_caught := true; END;
    IF NOT v_caught THEN RAISE EXCEPTION '048 check FAIL: a word was duplicated for one exam topic'; END IF;

    -- removing the exam removes its derived rows (parent and child topics in one statement) and
    -- leaves the canonical Word DNA row untouched
    DELETE FROM public.exam_syllabus_exams WHERE exam_id = v_exam;
    IF EXISTS (SELECT 1 FROM public.exam_syllabus_sections WHERE exam_id = v_exam) THEN
        RAISE EXCEPTION '048 check FAIL: sections survived the exam'; END IF;
    IF EXISTS (SELECT 1 FROM public.exam_syllabus_topics WHERE exam_id = v_exam) THEN
        RAISE EXCEPTION '048 check FAIL: topics survived the exam'; END IF;
    IF EXISTS (SELECT 1 FROM public.exam_syllabus_word_links WHERE exam_id = v_exam) THEN
        RAISE EXCEPTION '048 check FAIL: word links survived the exam'; END IF;
    IF NOT EXISTS (SELECT 1 FROM public.words WHERE id = v_word) THEN
        RAISE EXCEPTION '048 check FAIL: the canonical word row was removed with the link'; END IF;
    IF NOT EXISTS (SELECT 1 FROM public.exam_syllabus_vocabulary_sets WHERE set_id = 'vset_verify048') THEN
        RAISE EXCEPTION '048 check FAIL: the vocabulary set was removed with the exam'; END IF;
END
$$;

SELECT 'M048_FUNCTIONAL_OK' AS result;
ROLLBACK;
