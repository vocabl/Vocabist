"""Migration 047 (Admin 2.0 in-app roles and persisted exam review) on a real PostgreSQL: apply, re-apply, the
functional check, privileges, the rules the API relies on (never super_admin, never self-assigned, no approval of
AI practice or non-approvable licences, append-only history), and a rollback that keeps the review evidence.
Throwaway databases only (VOCABIST_PG_TEST_DSN)."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest  # noqa: E402

from tests import pg_migrated_db as pgdb  # noqa: E402

pytestmark = pytest.mark.skipif(not pgdb.DSN, reason="VOCABIST_PG_TEST_DSN not set (PostgreSQL tests run in CI)")

P = pgdb.MIGRATIONS / "proposed"
M047 = P / "047_admin_roles_and_exam_review.sql"
R047 = P / "047_admin_roles_and_exam_review_rollback.sql"
V047 = pgdb.MIGRATIONS / "verify" / "047_functional_check.sql"
FP = "a" * 24
H = "eh1:" + "b" * 64


@pytest.fixture(scope="module")
def db():
    name = pgdb.create("admin2_completion_test", proposed=("026", "045", "047"))
    yield name
    pgdb.drop(name)


def q(db, sql, check=True):
    return pgdb.psql(db, sql, check=check)


def test_apply_is_idempotent_and_the_functional_check_passes(db):
    pgdb.psql(db, file=M047, one_tx=True)
    assert "M047_FUNCTIONAL_OK" in pgdb.psql(db, file=V047)
    assert q(db, "SELECT count(*) FROM public.exam_review_events") == "0"       # the check rolled back


def test_047_needs_045():
    name = pgdb.create("admin2_completion_no045_test", proposed=("026",))
    try:
        assert "apply 045 first" in pgdb.psql(name, file=M047, one_tx=True, check=False)
    finally:
        pgdb.drop(name)


def test_role_assignments_never_hold_super_admin_or_a_self_grant(db):
    q(db, "INSERT INTO public.users (user_id, email) VALUES ('u_pg_a', 'a@example.invalid'), ('u_pg_b', 'b@example.invalid') "
          "ON CONFLICT DO NOTHING")
    for roles, actor in (("ARRAY['super_admin']", "u_pg_b"), ("ARRAY['support','super_admin']", "u_pg_b"),
                         ("ARRAY['nope']", "u_pg_b"), ("ARRAY[]::text[]", "u_pg_b"), ("ARRAY['support']", "u_pg_a")):
        err = q(db, f"INSERT INTO public.admin_role_assignments (user_id, roles, assigned_by, reason) "
                    f"VALUES ('u_pg_a', {roles}, '{actor}', 'a reason')", check=False)
        assert "violates check constraint" in err, (roles, actor)
    q(db, "SET ROLE service_role; INSERT INTO public.admin_role_assignments (user_id, roles, assigned_by, reason) "
          "VALUES ('u_pg_a', ARRAY['support','analyst'], 'u_pg_b', 'Covering support')")
    # optimistic concurrency: an update for a stale version changes nothing
    assert q(db, "SET ROLE service_role; UPDATE public.admin_role_assignments SET roles = ARRAY['analyst'], version = 2 "
                 "WHERE user_id = 'u_pg_a' AND version = 5 RETURNING user_id") == ""
    q(db, "DELETE FROM public.users WHERE user_id = 'u_pg_a'")
    assert q(db, "SELECT count(*) FROM public.admin_role_assignments WHERE user_id = 'u_pg_a'") == "0"


def test_exam_decisions_refuse_non_approvable_records_and_events_are_append_only(db):
    base = ("INSERT INTO public.exam_review_decisions (fingerprint, dataset_id, content_hash, exam_slug, source_id, source_type, "
            "license_status, review_status, reviewed_by, reason) VALUES ('{fp}', 'ds', '{h}', 'ssc_cgl', 'src', '{st}', '{lic}', "
            "'approved', 'u_rev', 'checked')")
    for st, lic in (("ai_generated_practice", "owned"), ("unverified_research_lead", "owned"), ("editorial_practice", "reference_only"),
                    ("editorial_practice", "restricted"), ("editorial_practice", "unclear")):
        assert "violates check constraint" in q(db, base.format(fp=FP, h=H, st=st, lic=lic), check=False), (st, lic)
    q(db, "SET ROLE service_role; " + base.format(fp=FP, h=H, st="editorial_practice", lic="owned"))
    assert "permission denied" in q(db, f"SET ROLE service_role; DELETE FROM public.exam_review_decisions WHERE fingerprint = '{FP}'",
                                    check=False)
    q(db, f"SET ROLE service_role; INSERT INTO public.exam_review_events (fingerprint, content_hash, from_status, to_status, "
          f"reviewer_id, reason) VALUES ('{FP}', '{H}', 'pending_review', 'approved', 'u_rev', 'checked')")
    for stmt in ("UPDATE public.exam_review_events SET reason = 'x'", "DELETE FROM public.exam_review_events",
                 "TRUNCATE public.exam_review_events"):
        assert "append-only" in q(db, stmt, check=False), stmt
    assert "permission denied" in q(db, "SET ROLE service_role; UPDATE public.exam_review_events SET reason = 'x'", check=False)
    for role in ("anon", "authenticated"):
        for t in ("admin_role_assignments", "exam_review_decisions", "exam_review_events"):
            assert "permission denied" in q(db, f"SET ROLE {role}; SELECT 1 FROM public.{t}", check=False), (role, t)


def test_rollback_keeps_the_review_history_and_reapply_works():
    name = pgdb.create("admin2_completion_rollback_test", proposed=("026", "045", "047"))
    try:
        q(name, f"INSERT INTO public.exam_review_events (fingerprint, content_hash, from_status, to_status, reviewer_id, reason) "
                f"VALUES ('{FP}', '{H}', 'pending_review', 'rejected', 'u_rev', 'duplicate')")
        pgdb.psql(name, file=R047, one_tx=True)
        assert q(name, "SELECT to_regclass('public.admin_role_assignments') IS NULL AND to_regclass('public.exam_review_decisions') IS NULL") == "t"
        assert q(name, "SELECT count(*) FROM public.exam_review_events_rolled_back_047") == "1"
        assert "append-only" in q(name, "DELETE FROM public.exam_review_events_rolled_back_047", check=False)
        assert "permission denied" in q(name, f"SET ROLE service_role; INSERT INTO public.exam_review_events_rolled_back_047 "
                                              f"(fingerprint, content_hash, from_status, to_status, reviewer_id, reason) VALUES "
                                              f"('{FP}', '{H}', 'a', 'approved', 'x', 'xyz')", check=False)
        pgdb.psql(name, file=M047, one_tx=True)
        assert "M047_FUNCTIONAL_OK" in pgdb.psql(name, file=V047)
        assert "already exists" in pgdb.psql(name, file=R047, one_tx=True, check=False)      # never overwrites evidence
    finally:
        pgdb.drop(name)


def test_047_changes_no_existing_object():
    name = pgdb.create("admin2_completion_untouched_test", proposed=("026", "045"))
    try:
        snap = ("SELECT string_agg(c.relname || ':' || c.relkind::text, ',' ORDER BY c.relname) FROM pg_class c "
                "JOIN pg_namespace n ON n.oid = c.relnamespace WHERE n.nspname = 'public'")
        grants = ("SELECT string_agg(table_name || ':' || grantee || ':' || privilege_type, ',' ORDER BY 1) "
                  "FROM information_schema.role_table_grants WHERE table_schema = 'public'")
        before, before_g = q(name, snap), q(name, grants)
        pgdb.psql(name, file=M047, one_tx=True)
        new = set(q(name, snap).split(",")) - set(before.split(","))
        assert {x.split(":")[0] for x in new} <= {
            "admin_role_assignments", "admin_role_assignments_pkey", "exam_review_decisions", "exam_review_decisions_pkey",
            "exam_review_decisions_exam_idx", "exam_review_events", "exam_review_events_pkey", "exam_review_events_fp_idx",
            "exam_review_events_id_seq"}, new
        old_g = set(before_g.split(","))
        assert old_g <= set(q(name, grants).split(","))                                        # no privilege removed
    finally:
        pgdb.drop(name)
