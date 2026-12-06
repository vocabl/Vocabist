"""Entitlement functions (migration 016) in a real PostgreSQL database: grants,
revocations, provider syncs, replayed events, expiry, legacy access, permissions and
concurrent updates. Runs only against a local *_test database (CI)."""
import json
import os
import sys
import threading
import time
from collections import Counter
from datetime import datetime, timedelta, timezone

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

from test_pg_new_word_allowance import DSN, _safe_dsn, in_processes, new_user, one  # noqa: E402

pytestmark = pytest.mark.skipif(not DSN, reason="VOCABIST_PG_TEST_DSN not set (PostgreSQL tests run in CI)")
MIGRATION = os.path.join(os.path.dirname(HERE), "migrations", "016_entitlement_security.sql")


@pytest.fixture(scope="module")
def pg():
    from pg_allowance_worker import connect
    conn = connect(_safe_dsn())
    with conn.cursor() as c:
        c.execute(open(MIGRATION).read())
    yield conn
    conn.close()


def fn(conn, name, *args):
    with conn.cursor() as c:
        c.execute(f"SELECT public.{name}({', '.join(['%s'] * len(args))})", args)
        return c.fetchone()[0]


def tier(pg, uid):
    with pg.cursor() as c:
        c.execute("SELECT tier, pro_until FROM public.users WHERE user_id = %s", (uid,))
        return c.fetchone()


def audit(pg, uid):
    with pg.cursor() as c:
        c.execute("SELECT action, actor FROM public.entitlement_audit_log WHERE user_id = %s ORDER BY id", (uid,))
        return c.fetchall()


def later(days):
    return datetime.now(timezone.utc) + timedelta(days=days)


def test_migration_is_idempotent_and_server_only(pg):
    with pg.cursor() as c:
        c.execute(open(MIGRATION).read())
    for sig in ("public.admin_grant_entitlement(text, text, integer, text)",
                "public.admin_revoke_entitlement(text, text, text)",
                "public.apply_provider_entitlement(text, text, text, text, boolean, timestamptz, text)",
                "public.refresh_user_entitlement(text)"):
        assert one(pg, "SELECT has_function_privilege('anon', %s, 'EXECUTE')", sig) is False
        assert one(pg, "SELECT has_function_privilege('authenticated', %s, 'EXECUTE')", sig) is False
        assert one(pg, "SELECT has_function_privilege('service_role', %s, 'EXECUTE')", sig) is True
    for t in ("entitlement_grants", "billing_events", "entitlement_audit_log"):
        assert one(pg, "SELECT relrowsecurity FROM pg_class WHERE relname = %s", t) is True
        assert one(pg, "SELECT has_table_privilege('anon', %s, 'SELECT')", f"public.{t}") is False


def test_admin_grant_and_revoke_are_audited(pg):
    uid = new_user(pg)
    r = fn(pg, "admin_grant_entitlement", uid, "user_admin00000", 30, "Support goodwill")
    assert r["status"] == "granted" and r["tier"] == "pro"
    t, until = tier(pg, uid)
    assert t == "pro" and timedelta(days=29) < until - datetime.now(timezone.utc) <= timedelta(days=30)
    r = fn(pg, "admin_revoke_entitlement", uid, "user_admin00000", "Ended early")
    assert r["status"] == "revoked" and r["grants_revoked"] == 1 and tier(pg, uid) == ("free", None)
    assert audit(pg, uid) == [("admin_grant", "user_admin00000"), ("admin_revoke", "user_admin00000")]
    assert one(pg, "SELECT revoked_by FROM public.entitlement_grants WHERE user_id = %s", uid) == "user_admin00000"


def test_grants_require_reason_actor_and_bounds(pg):
    import psycopg2
    uid = new_user(pg)
    for args in ((uid, "", 30, "reason"), (uid, "user_admin00000", 0, "reason"),
                 (uid, "user_admin00000", 400, "reason"), (uid, "user_admin00000", 30, "x")):
        with pytest.raises(psycopg2.Error) as e:
            fn(pg, "admin_grant_entitlement", *args)
        assert e.value.pgcode == "22023"
    assert fn(pg, "admin_grant_entitlement", "user_nobody0000", "user_admin00000", 3, "abc")["status"] == "no_user"
    assert tier(pg, uid) == ("free", None)


def test_provider_sync_active_inactive_and_replay(pg):
    uid = new_user(pg)
    exp = later(30)
    r = fn(pg, "apply_provider_entitlement", uid, "revenuecat", "evt-1", "INITIAL_PURCHASE", True, exp, "pro_monthly")
    assert r["status"] == "active" and tier(pg, uid)[0] == "pro"
    assert fn(pg, "apply_provider_entitlement", uid, "revenuecat", "evt-1", "INITIAL_PURCHASE", True, later(300), "x")["status"] == "duplicate"
    assert abs((tier(pg, uid)[1] - exp).total_seconds()) < 1                     # the replay changed nothing
    renewed = later(60)
    fn(pg, "apply_provider_entitlement", uid, "revenuecat", "evt-2", "RENEWAL", True, renewed, "pro_monthly")
    assert one(pg, "SELECT count(*) FROM public.entitlement_grants WHERE user_id = %s AND source = 'provider'", uid) == 1
    fn(pg, "apply_provider_entitlement", uid, "revenuecat", "evt-3", "EXPIRATION", False, None, None)
    assert tier(pg, uid) == ("free", None)
    assert one(pg, "SELECT count(*) FROM public.billing_events WHERE user_id = %s", uid) == 3


def test_active_without_future_expiry_is_refused(pg):
    import psycopg2
    uid = new_user(pg)
    for exp in (None, datetime.now(timezone.utc) - timedelta(days=1)):
        with pytest.raises(psycopg2.Error):
            fn(pg, "apply_provider_entitlement", uid, "revenuecat", None, "X", True, exp, None)
    assert tier(pg, uid) == ("free", None)


def test_legacy_access_is_preserved_until_revoked(pg):
    uid = new_user(pg)
    with pg.cursor() as c:                                   # a former preview activation
        c.execute("UPDATE public.users SET tier = 'pro' WHERE user_id = %s", (uid,))
        c.execute("INSERT INTO public.subscriptions (user_id, plan, status, platform) VALUES (%s, 'monthly', 'active', 'mock')", (uid,))
    fn(pg, "refresh_user_entitlement", uid)
    fn(pg, "apply_provider_entitlement", uid, "revenuecat", None, "CHECK", False, None, None)
    assert tier(pg, uid) == ("pro", None)                    # nothing legitimate was taken away
    fn(pg, "admin_revoke_entitlement", uid, "user_admin00000", "Preview ended")
    assert tier(pg, uid) == ("free", None)
    assert one(pg, "SELECT status FROM public.subscriptions WHERE user_id = %s", uid) == "cancelled"
    assert ("legacy_revoke", "user_admin00000") in audit(pg, uid)


def test_expired_grant_ends_access_on_refresh(pg):
    uid = new_user(pg)
    with pg.cursor() as c:
        c.execute("INSERT INTO public.entitlement_grants (user_id, source, starts_at, expires_at, granted_by, reason) "
                  "VALUES (%s, 'admin', now() - interval '2 days', now() + interval '1 second', 'user_admin00000', 'short')", (uid,))
    fn(pg, "refresh_user_entitlement", uid)
    assert tier(pg, uid)[0] == "pro"
    time.sleep(1.5)
    fn(pg, "refresh_user_entitlement", uid)
    assert tier(pg, uid) == ("free", None)


def test_concurrent_updates_for_one_user_are_serialised(pg):
    from pg_allowance_worker import connect
    uid = new_user(pg)
    barrier = threading.Barrier(20)
    out = [None] * 20

    def run(i):
        conn = connect(DSN)
        try:
            barrier.wait(timeout=60)
            if i % 2:
                out[i] = fn(conn, "apply_provider_entitlement", uid, "revenuecat", f"c-{i}", "RENEWAL", True,
                            later(30 + i), "p")["status"]
            else:
                out[i] = fn(conn, "admin_grant_entitlement", uid, "user_admin00000", 10 + i, "Concurrent")["status"]
        except Exception as e:
            out[i] = f"error:{type(e).__name__}"
        finally:
            conn.close()
    ts = [threading.Thread(target=run, args=(i,)) for i in range(20)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert Counter(out) == {"active": 10, "granted": 10}, out
    assert one(pg, "SELECT count(*) FROM public.entitlement_grants WHERE user_id = %s AND source = 'provider' "
                   "AND revoked_at IS NULL", uid) == 1                           # one live provider grant
    t, until = tier(pg, uid)
    newest = one(pg, "SELECT max(expires_at) FROM public.entitlement_grants WHERE user_id = %s AND revoked_at IS NULL", uid)
    assert t == "pro" and until == newest
    assert one(pg, "SELECT count(*) FROM public.entitlement_audit_log WHERE user_id = %s", uid) == 20


def test_replayed_event_from_two_processes_is_applied_once(pg):
    from pg_allowance_worker import entitlement_worker
    uid = new_user(pg)
    jobs = [{"user_id": uid, "event_id": "evt-shared", "days": 30} for _ in range(10)]
    res = [r for g in in_processes([jobs, jobs], entitlement_worker) for r in g]
    assert Counter(res) == {"active": 1, "duplicate": 19}, res
    assert one(pg, "SELECT count(*) FROM public.billing_events WHERE event_id = 'evt-shared'") == 1
    assert tier(pg, uid)[0] == "pro"
