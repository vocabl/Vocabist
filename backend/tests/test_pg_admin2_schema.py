"""Migration 045 (Admin 2.0 security foundation) on a real PostgreSQL: apply, re-apply, verify, roll back,
re-apply; append-only audit log; step-up grants cascade with sessions; least-privilege grants; the unified audit
view includes only audit tables that exist. Throwaway databases only (VOCABIST_PG_TEST_DSN), never production."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest  # noqa: E402

from tests import pg_migrated_db as pgdb  # noqa: E402

pytestmark = pytest.mark.skipif(not pgdb.DSN, reason="VOCABIST_PG_TEST_DSN not set (PostgreSQL tests run in CI)")

M045 = pgdb.MIGRATIONS / "proposed" / "045_admin_security_foundation.sql"
R045 = pgdb.MIGRATIONS / "proposed" / "045_admin_security_foundation_rollback.sql"
V045 = pgdb.MIGRATIONS / "verify" / "045_functional_check.sql"


@pytest.fixture(scope="module")
def db():
    name = pgdb.create("admin2_schema_test", proposed=("026", "029", "045"))
    yield name
    pgdb.drop(name)


def q(db, sql):
    return pgdb.psql(db, sql)


def test_apply_is_idempotent_and_the_functional_check_passes(db):
    pgdb.psql(db, file=M045, one_tx=True)                      # second application changes nothing
    assert "M045_FUNCTIONAL_OK" in pgdb.psql(db, file=V045)
    assert q(db, "SELECT count(*) FROM public.admin_action_log") == "0"   # the check rolled its rows back


def test_the_log_is_append_only_for_the_owner_and_service_role(db):
    q(db, "INSERT INTO public.admin_action_log (actor_user_id, action, subject_type, result, source, content_hash) "
          "VALUES ('t', 'test.append', 'none', 'succeeded', 'system', 'ah1:' || repeat('b', 64))")
    for stmt in ("UPDATE public.admin_action_log SET reason = 'x'", "DELETE FROM public.admin_action_log",
                 "TRUNCATE public.admin_action_log"):
        err = pgdb.psql(db, stmt, check=False)
        assert "append-only" in err, stmt
    as_service = "SET ROLE service_role; "
    assert "permission denied" in pgdb.psql(db, as_service + "UPDATE public.admin_action_log SET reason = 'x'", check=False)
    assert "permission denied" in pgdb.psql(db, as_service + "DELETE FROM public.admin_action_log", check=False)
    pgdb.psql(db, as_service + "INSERT INTO public.admin_action_log (actor_user_id, action, subject_type, result, "
                  "source, content_hash) VALUES ('svc', 'test.append', 'none', 'succeeded', 'api', "
                  "'ah1:' || repeat('c', 64))")
    for role in ("anon", "authenticated"):
        assert "permission denied" in pgdb.psql(db, f"SET ROLE {role}; SELECT 1 FROM public.admin_action_log", check=False)
        assert "permission denied" in pgdb.psql(db, f"SET ROLE {role}; SELECT 1 FROM public.admin_step_up_grants", check=False)
        assert "permission denied" in pgdb.psql(db, f"SET ROLE {role}; SELECT 1 FROM public.admin_audit_unified", check=False)


def test_invalid_rows_are_refused(db):
    bad = [
        "('t', 'Not Valid', 'none', 'succeeded', 'system', 'ah1:' || repeat('d', 64))",
        "('t', 'test.ok', 'none', 'maybe', 'system', 'ah1:' || repeat('d', 64))",
        "('t', 'test.ok', 'none', 'succeeded', 'elsewhere', 'ah1:' || repeat('d', 64))",
        "('t', 'test.ok', 'none', 'succeeded', 'system', 'not-a-hash')",
    ]
    for values in bad:
        err = pgdb.psql(db, "INSERT INTO public.admin_action_log (actor_user_id, action, subject_type, result, source, "
                            f"content_hash) VALUES {values}", check=False)
        assert "violates check constraint" in err, values


def test_step_up_grants_follow_their_session_and_user(db):
    q(db, "INSERT INTO public.users (user_id, email) VALUES ('u_pg', 'pg@example.invalid') ON CONFLICT DO NOTHING")
    q(db, "INSERT INTO public.user_sessions (session_token, user_id, expires_at) VALUES ('h1:pg', 'u_pg', now() + interval '1 day')")
    q(db, "INSERT INTO public.admin_step_up_grants (session_token, user_id, method, role_map_version, expires_at) "
          "VALUES ('h1:pg', 'u_pg', 'google', 'rm1:x', now() + interval '10 minutes')")
    assert "violates check constraint" in pgdb.psql(
        db, "INSERT INTO public.admin_step_up_grants (session_token, user_id, method, role_map_version, expires_at) "
            "VALUES ('h1:pg', 'u_pg', 'sms', 'rm1:x', now() + interval '1 minute')", check=False)
    q(db, "DELETE FROM public.user_sessions WHERE session_token = 'h1:pg'")        # sign-out
    assert q(db, "SELECT count(*) FROM public.admin_step_up_grants WHERE user_id = 'u_pg'") == "0"
    assert "violates foreign key" in pgdb.psql(
        db, "INSERT INTO public.admin_step_up_grants (session_token, user_id, method, role_map_version, expires_at) "
            "VALUES ('h1:nosession', 'u_pg', 'password', 'rm1:x', now() + interval '1 minute')", check=False)


def test_unified_view_reads_the_existing_audit_tables(db):
    q(db, "INSERT INTO public.content_audit_log (word_id, action, actor, from_status, to_status) "
          "VALUES ('w_pg', 'edit', 'u_pg', 'REVIEW', 'REVIEW')")
    q(db, "INSERT INTO public.entitlement_audit_log (user_id, action, actor) VALUES ('u_pg', 'admin_grant', 'u_admin')")
    sources = set(q(db, "SELECT DISTINCT source FROM public.admin_audit_unified").split())
    assert {"admin", "content", "billing"} <= sources
    definition = q(db, "SELECT pg_get_viewdef('public.admin_audit_unified'::regclass)")
    assert "ai_settings_audit" in definition                     # 029 is applied in this database
    assert "social_moderation_audit" not in definition           # 041 is not, so it is not claimed


def test_rollback_keeps_the_audit_evidence_and_re_apply_works():
    name = pgdb.create("admin2_rollback_test", proposed=("026", "045"))
    try:
        q(name, "INSERT INTO public.admin_action_log (actor_user_id, action, subject_type, result, source, content_hash) "
                "VALUES ('t', 'test.keep', 'none', 'succeeded', 'system', 'ah1:' || repeat('e', 64))")
        pgdb.psql(name, file=R045, one_tx=True)
        assert q(name, "SELECT to_regclass('public.admin_step_up_grants') IS NULL") == "t"
        assert q(name, "SELECT to_regclass('public.admin_audit_unified') IS NULL") == "t"
        assert q(name, "SELECT count(*) FROM public.admin_action_log_rolled_back_045") == "1"
        assert "append-only" in pgdb.psql(name, "DELETE FROM public.admin_action_log_rolled_back_045", check=False)
        assert "permission denied" in pgdb.psql(
            name, "SET ROLE service_role; INSERT INTO public.admin_action_log_rolled_back_045 (actor_user_id, action, "
                  "subject_type, result, source, content_hash) VALUES ('s', 'test.x', 'none', 'succeeded', 'api', "
                  "'ah1:' || repeat('f', 64))", check=False)
        pgdb.psql(name, file=M045, one_tx=True)
        assert "M045_FUNCTIONAL_OK" in pgdb.psql(name, file=V045)
        assert q(name, "SELECT count(*) FROM public.admin_action_log") == "0"
        assert "already exists" in pgdb.psql(name, file=R045, one_tx=True, check=False)   # never overwrites evidence
    finally:
        pgdb.drop(name)


def test_migration_touches_no_existing_object():
    name = pgdb.create("admin2_untouched_test", proposed=("026",))
    try:
        snapshot = ("SELECT md5(string_agg(table_name || ':' || column_name || ':' || data_type, ',' ORDER BY 1)) "
                    "FROM information_schema.columns WHERE table_schema = 'public'")
        funcs = ("SELECT md5(string_agg(p.proname || md5(p.prosrc) || coalesce(array_to_string(p.proacl, ','), ''), ',' "
                 "ORDER BY 1)) FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace WHERE n.nspname = 'public'")
        before = (q(name, snapshot), q(name, funcs))
        pgdb.psql(name, file=M045, one_tx=True)
        after_cols = q(name, snapshot.replace("WHERE table_schema = 'public'",
                                             "WHERE table_schema = 'public' AND table_name NOT IN "
                                             "('admin_action_log', 'admin_step_up_grants', 'admin_audit_unified')"))
        after_funcs = q(name, funcs.replace("WHERE n.nspname = 'public'",
                                            "WHERE n.nspname = 'public' AND p.proname <> 'admin_action_log_append_only'"))
        assert (after_cols, after_funcs) == before
    finally:
        pgdb.drop(name)
