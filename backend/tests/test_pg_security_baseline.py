"""Database-wide checks after migrations 001-019, in a CI database set up with
Supabase's default privileges (anon / authenticated receive ALL on new tables and
EXECUTE on new functions, as on a Supabase project):

  * every application table has RLS enabled and gives anon / authenticated nothing;
  * no application function can be executed by anon / authenticated / PUBLIC;
  * contract: every RPC the API sends (db/supabase_repo.py, driven through a
    recording client) names an existing function whose argument names match.

Runs only against a local *_test database (CI)."""
import asyncio
import os
import sys
from datetime import date, datetime, timezone

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

from test_pg_new_word_allowance import DSN, _safe_dsn, one  # noqa: E402

pytestmark = pytest.mark.skipif(not DSN, reason="VOCABIST_PG_TEST_DSN not set (PostgreSQL tests run in CI)")

EXTENSION_OWNED = """
    NOT EXISTS (SELECT 1 FROM pg_depend d WHERE d.objid = {oid} AND d.deptype = 'e')
"""


@pytest.fixture(scope="module")
def pg():
    from pg_allowance_worker import connect
    conn = connect(_safe_dsn())
    yield conn
    conn.close()


def fetch(conn, sql, *args):
    with conn.cursor() as c:
        c.execute(sql, args)
        return c.fetchall()


def app_tables(pg):
    return [r[0] for r in fetch(pg, f"""
        SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE n.nspname = 'public' AND c.relkind = 'r' AND {EXTENSION_OWNED.format(oid='c.oid')}
        ORDER BY 1""")]


def app_functions(pg):
    return [r[0] for r in fetch(pg, f"""
        SELECT p.oid::regprocedure::text FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
        WHERE n.nspname = 'public' AND {EXTENSION_OWNED.format(oid='p.oid')}
        ORDER BY 1""")]


def test_ci_database_has_supabase_default_grants(pg):
    """Otherwise the checks below would pass for the wrong reason."""
    assert fetch(pg, "SELECT count(*) FROM pg_default_acl WHERE defaclacl::text LIKE '%%anon=%%'")[0][0] > 0


def test_every_table_has_rls_and_no_client_role_access(pg):
    tables = app_tables(pg)
    assert {"users", "user_sessions", "user_word_progress", "learning_sessions", "content_audit_log"} <= set(tables)
    for t in tables:
        assert one(pg, "SELECT relrowsecurity FROM pg_class WHERE oid = %s::regclass", f"public.{t}") is True, t
        for role in ("anon", "authenticated"):
            for priv in ("SELECT", "INSERT", "UPDATE", "DELETE"):
                assert one(pg, "SELECT has_table_privilege(%s, %s, %s)", role, f"public.{t}", priv) is False, \
                    (t, role, priv)
        assert one(pg, "SELECT has_table_privilege('service_role', %s, 'SELECT')", f"public.{t}") is True, t


def test_no_function_is_callable_by_client_roles(pg):
    fns = app_functions(pg)
    assert any(f.startswith("record_answer(") for f in fns) and any(f.startswith("review_queue(") for f in fns)
    for f in fns:
        for role in ("anon", "authenticated"):
            assert one(pg, "SELECT has_function_privilege(%s, %s, 'EXECUTE')", role, f"public.{f}") is False, (f, role)


# ---------------------------------------------------------------------------- RPC contract

class _Result:
    def __init__(self, data):
        self.data = data


class _Call:
    def __init__(self, data):
        self._data = data

    async def execute(self):
        return _Result(self._data)


class RecordingClient:
    def __init__(self):
        self.calls = []

    def rpc(self, name, params):
        self.calls.append((name, dict(params)))
        if name == "review_queue" or name == "match_word_embeddings":
            return _Call([])
        return _Call({"status": "ok", "session": {}})


def _drive_repository():
    from db.supabase_repo import SupabaseRepository
    repo = SupabaseRepository.__new__(SupabaseRepository)
    client = RecordingClient()
    repo._sb = client
    now, day = datetime.now(timezone.utc), date.today()

    async def quietly(coro):
        try:
            await coro
        except Exception:
            pass  # the call is recorded before its result is parsed

    async def run():
        await quietly(repo.set_word_status("w", "PUBLISHED", "admin", "reason", {}, "REVIEW"))
        await quietly(repo.review_queue("u", now, 20, 0, 5))
        await quietly(repo.review_counts("u", now))
        await quietly(repo.start_new_word("u", "w", day, 8, {"times_seen": 1}, {}, "att-000001"))
        await quietly(repo.record_answer("u", "w", "att-000001", day, 8, None, {"times_seen": 1}, {}, 10, False))
        await quietly(repo.get_or_create_daily_plan("u", day, {"version": 1}))
        await quietly(repo.admin_grant_entitlement("u", "admin", 30, "reason"))
        await quietly(repo.admin_revoke_entitlement("u", "admin", "reason"))
        await quietly(repo.apply_provider_entitlement("u", "revenuecat", "evt", "RENEWAL", True, now, "ref"))
        await quietly(repo.create_learning_session("u", "s1", "req", "mission", None, None, None, day, "UTC", []))
        await quietly(repo.record_session_answer("u", "s1", 0, "w", "att-000001", day, 8, None, {"times_seen": 1}, {}, 10, False))
        await quietly(repo.skip_session_item("u", "s1", 0))
        await quietly(repo.abandon_learning_session("u", "s1", 1))
        await quietly(repo.complete_learning_session("u", "s1", day, True, 5, 4, 60000, "mission", {}))
        await quietly(repo.touch_learning_session("u", "s1"))
        await quietly(repo.complete_session("u", "s1", day, True, 5, 4, 60000, "mission", {}))
        await quietly(repo.semantic_search([0.1, 0.2], model="m", version="v"))
    asyncio.run(run())
    return client.calls


def test_every_rpc_the_api_sends_matches_a_database_function(pg):
    calls = _drive_repository()
    names = {n for n, _ in calls}
    assert len(names) >= 16, names
    for name, params in calls:
        sigs = fetch(pg, """
            SELECT p.proargnames, p.proargmodes, p.pronargs, p.pronargdefaults
            FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
            WHERE n.nspname = 'public' AND p.proname = %s""", name)
        assert sigs, f"{name}: no such function"
        ok = False
        for argnames, modes, nargs, ndefaults in sigs:
            if isinstance(modes, str):
                modes = modes.strip("{}").split(",")
            inputs = [a for i, a in enumerate(argnames or []) if not modes or modes[i] in ("i", "b", "v")][:nargs]
            required = set(inputs[:nargs - ndefaults])
            if set(params) <= set(inputs) and required <= set(params):
                ok = True
        assert ok, (name, sorted(params), sigs)
