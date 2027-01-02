"""Migration 049 (global English exam syllabus library) on a real PostgreSQL: apply, re-apply, the
functional check, privileges and RLS, the provenance and verification CHECKs that must refuse a bad row,
the topic hierarchy, the word-link de-duplication against public.words, and a rollback that leaves
public.words and the review tables alone.
Throwaway databases only (VOCABIST_PG_TEST_DSN)."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest  # noqa: E402

from tests import pg_migrated_db as pgdb  # noqa: E402

pytestmark = pytest.mark.skipif(not pgdb.DSN, reason="VOCABIST_PG_TEST_DSN not set (PostgreSQL tests run in CI)")

P = pgdb.MIGRATIONS / "proposed"
M049 = P / "049_global_exam_syllabus.sql"
R049 = P / "049_global_exam_syllabus_rollback.sql"
V049 = pgdb.MIGRATIONS / "verify" / "049_functional_check.sql"

TABLES = ("exam_syllabus_exams", "exam_syllabus_sections", "exam_syllabus_topics",
          "exam_syllabus_vocabulary_sets", "exam_syllabus_word_links")

EXAM = ("INSERT INTO public.exam_syllabus_exams (exam_id, official_name, country_region, exam_category, "
        "exam_authority, official_source_url, source_verification_date, source_http_status, source_verified, "
        "provenance_class, review_status, notes) VALUES ('{eid}', 'PG Check', 'international', "
        "'international_english_proficiency', 'PG Authority', '{url}', DATE '2027-01-02', {status}, {verified}, "
        "'{prov}', '{review}', '{notes}')")


@pytest.fixture(scope="module")
def db():
    name = pgdb.create("global_exam_syllabus_test", proposed=("026", "049"))
    yield name
    pgdb.drop(name)


def q(db, sql, check=True):
    return pgdb.psql(db, sql, check=check)


def seed_exam(db, eid="pg_exam", *, url="https://example.invalid/syllabus", status="200", verified="true",
              prov="official_format_description", review="pending_review", notes="Fetched and read.",
              check=True):
    return q(db, EXAM.format(eid=eid, url=url, status=status, verified=verified, prov=prov, review=review,
                             notes=notes), check=check)


def test_apply_is_idempotent_and_the_functional_check_passes(db):
    pgdb.psql(db, file=M049, one_tx=True)          # re-apply over the fixture's own apply
    assert "M049_FUNCTIONAL_OK" in pgdb.psql(db, file=V049)
    for t in TABLES:
        assert q(db, f"SELECT count(*) FROM public.{t}") == "0"    # the check rolled back


def test_049_needs_the_reference_tables():
    name = pgdb.create("global_exam_syllabus_no001_test", proposed=())
    try:
        q(name, "ALTER TABLE public.words RENAME TO words_hidden_for_test")
        assert "apply 002 first" in pgdb.psql(name, file=M049, one_tx=True, check=False)
        q(name, "ALTER TABLE public.words_hidden_for_test RENAME TO words")
        pgdb.psql(name, file=M049, one_tx=True)
    finally:
        pgdb.drop(name)


def test_rls_is_on_and_only_service_role_can_reach_the_tables(db):
    for t in TABLES:
        assert q(db, f"SELECT relrowsecurity FROM pg_class WHERE oid = 'public.{t}'::regclass") == "t", t
        for role in ("anon", "authenticated"):
            for priv in ("SELECT", "INSERT", "UPDATE", "DELETE"):
                assert q(db, f"SELECT has_table_privilege('{role}', 'public.{t}', '{priv}')") == "f", (t, role, priv)
        assert q(db, f"SELECT has_table_privilege('service_role', 'public.{t}', 'SELECT')") == "t", t
        assert q(db, "SELECT count(*) FROM pg_policies WHERE schemaname='public' AND tablename='" + t + "'") == "1", t
    # the registry and the vocabulary sets are not deletable by the service role
    for t in ("exam_syllabus_exams", "exam_syllabus_vocabulary_sets"):
        assert q(db, f"SELECT has_table_privilege('service_role', 'public.{t}', 'DELETE')") == "f", t
    for t in ("exam_syllabus_sections", "exam_syllabus_topics", "exam_syllabus_word_links"):
        assert q(db, f"SELECT has_table_privilege('service_role', 'public.{t}', 'DELETE')") == "t", t


def test_verification_cannot_be_claimed_without_a_real_recorded_status(db):
    for status, verified in (("NULL", "true"), ("403", "true"), ("404", "true"), ("500", "true"), ("599", "true")):
        err = seed_exam(db, "pg_bad_status", status=status, verified=verified, check=False)
        assert "violates check constraint" in err, (status, verified)
    # an out-of-range status is refused outright
    assert "violates check constraint" in seed_exam(db, "pg_bad_range", status="99", check=False)
    # and an unverified record must explain itself
    assert "violates check constraint" in seed_exam(
        db, "pg_no_reason", status="NULL", verified="false", prov="expert_curated_exam_aligned",
        review="research", notes="   ", check=False)
    # a non-http URL is not a source
    assert "violates check constraint" in seed_exam(db, "pg_bad_url", url="ftp://example.invalid/x", check=False)
    # the happy paths
    seed_exam(db, "pg_verified")
    seed_exam(db, "pg_unreachable", status="NULL", verified="false", prov="expert_curated_exam_aligned",
              review="research", notes="Portal timed out; nothing retrieved.")
    assert q(db, "SELECT count(*) FROM public.exam_syllabus_exams") == "2"


def test_generated_drafts_and_unverified_sources_can_never_be_approved(db):
    seed_exam(db, "pg_approval", review="pending_review")
    err = q(db, "UPDATE public.exam_syllabus_exams SET provenance_class='ai_generated_draft_pending_review', "
                "review_status='approved' WHERE exam_id='pg_approval'", check=False)
    assert "violates check constraint" in err
    err = q(db, "UPDATE public.exam_syllabus_exams SET source_verified=false, source_http_status=NULL, "
                "review_status='approved' WHERE exam_id='pg_approval'", check=False)
    assert "violates check constraint" in err
    # an unknown provenance label or review status is refused everywhere
    assert "violates check constraint" in seed_exam(db, "pg_bad_prov", prov="official_sounding", check=False)
    assert "violates check constraint" in seed_exam(db, "pg_bad_review", review="published", check=False)
    # a vocabulary set may never be labelled an official published syllabus
    assert "violates check constraint" in q(
        db, "INSERT INTO public.exam_syllabus_vocabulary_sets (set_id, title, cefr_level, provenance_class) "
            "VALUES ('vset_pg_bad', 'Bad', 'B2', 'official_published_syllabus')", check=False)
    assert "violates check constraint" in q(
        db, "INSERT INTO public.exam_syllabus_vocabulary_sets (set_id, title, cefr_level, provenance_class) "
            "VALUES ('vset_pg_bad', 'Bad', 'Z9', 'expert_curated_exam_aligned')", check=False)
    q(db, "INSERT INTO public.exam_syllabus_vocabulary_sets (set_id, title, cefr_level, provenance_class) "
          "VALUES ('vset_pg_ok', 'Curated set', 'C1', 'expert_curated_exam_aligned')")


def test_the_topic_hierarchy_resolves_and_refuses_a_self_parent(db):
    seed_exam(db, "pg_topics")
    q(db, "INSERT INTO public.exam_syllabus_sections (exam_id, section_id, name, section_position, "
          "provenance_class, review_status) VALUES ('pg_topics', 'reading', 'Reading', 1, "
          "'official_format_description', 'pending_review')")
    # a section_id that does not belong to the exam is refused
    assert "violates foreign key constraint" in q(
        db, "INSERT INTO public.exam_syllabus_topics (topic_id, exam_id, section_id, section, skill, title, "
            "provenance_class, review_status) VALUES ('tp_pg_orphan', 'pg_topics', 'writing', 'Writing', "
            "'written_production', 'Writing', 'official_format_description', 'pending_review')", check=False)
    q(db, "INSERT INTO public.exam_syllabus_topics (topic_id, exam_id, section_id, section, skill, title, "
          "provenance_class, review_status) VALUES ('tp_pg_root', 'pg_topics', 'reading', 'Reading', "
          "'reading_comprehension', 'Reading', 'official_format_description', 'pending_review')")
    assert "violates check constraint" in q(
        db, "UPDATE public.exam_syllabus_topics SET parent_topic_id='tp_pg_root' WHERE topic_id='tp_pg_root'",
        check=False)
    assert "violates foreign key constraint" in q(
        db, "INSERT INTO public.exam_syllabus_topics (topic_id, exam_id, section_id, section, skill, title, "
            "parent_topic_id, provenance_class, review_status) VALUES ('tp_pg_child', 'pg_topics', 'reading', "
            "'Reading', 'reading_comprehension', 'Child', 'tp_nope', 'expert_curated_exam_aligned', "
            "'pending_review')", check=False)
    q(db, "INSERT INTO public.exam_syllabus_topics (topic_id, exam_id, section_id, section, skill, title, "
          "parent_topic_id, provenance_class, review_status) VALUES ('tp_pg_child', 'pg_topics', 'reading', "
          "'Reading', 'reading_comprehension', 'Child', 'tp_pg_root', 'expert_curated_exam_aligned', "
          "'pending_review')")
    assert q(db, "SELECT parent_topic_id FROM public.exam_syllabus_topics WHERE topic_id='tp_pg_child'") \
        == "tp_pg_root"


def test_a_word_is_linked_to_an_exam_and_never_duplicated(db):
    q(db, "INSERT INTO public.words (id, headword, canonical_key) VALUES ('pg-lemma', 'pglemma', 'pglemma') "
          "ON CONFLICT DO NOTHING")
    link = ("INSERT INTO public.exam_syllabus_word_links (word_id, exam_id, topic_id, set_id, relevance_basis) "
            "VALUES ('{wid}', 'pg_topics', 'tp_pg_child', 'vset_pg_ok', '{basis}')")
    assert "violates foreign key constraint" in q(db, link.format(wid="pg-unknown", basis="curated"), check=False)
    assert "violates check constraint" in q(db, link.format(wid="pg-lemma", basis="no"), check=False)
    q(db, link.format(wid="pg-lemma", basis="Curated alignment awaiting human review."))
    assert "duplicate key value" in q(db, link.format(wid="pg-lemma", basis="A second copy of the same link."),
                                      check=False)
    # the same word may reach a second exam through a second link, which is the point of the link table
    seed_exam(db, "pg_topics_two")
    q(db, "INSERT INTO public.exam_syllabus_sections (exam_id, section_id, name, provenance_class) "
          "VALUES ('pg_topics_two', 'reading', 'Reading', 'official_format_description')")
    q(db, "INSERT INTO public.exam_syllabus_topics (topic_id, exam_id, section_id, section, skill, title, "
          "provenance_class) VALUES ('tp_pg_two', 'pg_topics_two', 'reading', 'Reading', "
          "'reading_comprehension', 'Reading', 'expert_curated_exam_aligned')")
    q(db, "INSERT INTO public.exam_syllabus_word_links (word_id, exam_id, topic_id, set_id, relevance_basis) "
          "VALUES ('pg-lemma', 'pg_topics_two', 'tp_pg_two', 'vset_pg_ok', 'Curated alignment, second exam.')")
    assert q(db, "SELECT count(DISTINCT exam_id) FROM public.exam_syllabus_word_links WHERE word_id='pg-lemma'") \
        == "2"
    assert q(db, "SELECT count(*) FROM public.words WHERE id='pg-lemma'") == "1", "one word, one record"


def test_removing_an_exam_removes_its_rows_and_keeps_the_canonical_word(db):
    q(db, "DELETE FROM public.exam_syllabus_exams WHERE exam_id='pg_topics_two'")
    assert q(db, "SELECT count(*) FROM public.exam_syllabus_topics WHERE exam_id='pg_topics_two'") == "0"
    assert q(db, "SELECT count(*) FROM public.exam_syllabus_word_links WHERE exam_id='pg_topics_two'") == "0"
    assert q(db, "SELECT count(*) FROM public.words WHERE id='pg-lemma'") == "1"
    assert q(db, "SELECT count(*) FROM public.exam_syllabus_vocabulary_sets WHERE set_id='vset_pg_ok'") == "1"


def test_catalog_slug_is_an_optional_fk_to_the_seeded_exam_list(db):
    q(db, "INSERT INTO public.exams (slug, name) VALUES ('ielts', 'IELTS') ON CONFLICT DO NOTHING")
    seed_exam(db, "pg_catalog")
    q(db, "UPDATE public.exam_syllabus_exams SET catalog_exam_slug='ielts' WHERE exam_id='pg_catalog'")
    assert "violates foreign key constraint" in q(
        db, "UPDATE public.exam_syllabus_exams SET catalog_exam_slug='not_a_slug' WHERE exam_id='pg_catalog'",
        check=False)
    # a finer-grained exam_id with no catalog row is still registrable, which is why exam_id has no FK
    seed_exam(db, "pg_no_catalog")
    assert q(db, "SELECT catalog_exam_slug IS NULL FROM public.exam_syllabus_exams WHERE exam_id='pg_no_catalog'") \
        == "t"


def test_rollback_drops_only_the_049_tables(db):
    pgdb.psql(db, file=R049, one_tx=True)
    assert q(db, "SELECT count(*) FROM pg_class WHERE relname LIKE 'exam_syllabus\\_%' AND relkind='r'") == "0"
    assert q(db, "SELECT to_regclass('public.words') IS NOT NULL") == "t"
    assert q(db, "SELECT to_regclass('public.exams') IS NOT NULL") == "t"
    assert q(db, "SELECT count(*) FROM public.words WHERE id='pg-lemma'") == "1"
    # and it re-applies cleanly afterwards
    pgdb.psql(db, file=M049, one_tx=True)
    for t in TABLES:
        assert q(db, f"SELECT to_regclass('public.{t}') IS NOT NULL") == "t", t
