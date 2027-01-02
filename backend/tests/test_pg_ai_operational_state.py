"""Migration 029 (durable AI operational state, H-1) against REAL PostgreSQL, plus the Python state layer, the budget
ledger, the gateway, the monitor and the admin API running on it.

Real: PostgreSQL (CI service), the migration SQL and its SECURITY DEFINER functions, concurrent connections from
threads (each thread = one API instance), ai/state_backend.PostgresBackend called through a psycopg adapter that
uses the same named-argument calls PostgREST makes. Mocked: only the AI provider.
Runs only in CI (VOCABIST_PG_TEST_DSN)."""
import asyncio
import json
import os
import sys
import threading
import time
import uuid
import warnings
from datetime import datetime, timedelta, timezone

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
BACKEND = os.path.dirname(HERE)
sys.path.insert(0, BACKEND)
sys.path.insert(0, HERE)

from test_pg_new_word_allowance import DSN, _safe_dsn  # noqa: E402

pytestmark = pytest.mark.skipif(not DSN, reason="VOCABIST_PG_TEST_DSN not set (PostgreSQL tests run in CI)")
MIG = os.path.join(BACKEND, "migrations", "proposed")
M029 = os.path.join(MIG, "029_ai_operational_state.sql")
M029_RB = os.path.join(MIG, "029_ai_operational_state_rollback.sql")
CHECK = os.path.join(BACKEND, "migrations", "verify", "029_functional_check.sql")
TABLES = ["ai_settings", "ai_settings_audit", "ai_usage_events", "ai_budget_days", "ai_budget_reservations",
          "ai_model_runtime", "ai_monitor_state", "ai_monitor_history", "ai_leases"]


def _connect():
    from pg_allowance_worker import connect
    return connect(_safe_dsn())


def q(conn, sql, *args):
    with conn.cursor() as c:
        c.execute(sql, args or None)
        return c.fetchall() if c.description else None


def one(conn, sql, *args):
    r = q(conn, sql, *args)
    return r[0][0] if r else None


def rid():
    return str(uuid.uuid4())


@pytest.fixture(scope="module")
def pg():
    conn = _connect()
    q(conn, """DO $$ BEGIN
        IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN CREATE ROLE anon NOLOGIN; END IF;
        IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN CREATE ROLE authenticated NOLOGIN; END IF;
        IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'service_role') THEN CREATE ROLE service_role NOLOGIN BYPASSRLS; END IF;
        END $$""")
    q(conn, "GRANT USAGE ON SCHEMA public TO anon, authenticated, service_role")
    # Supabase grants new objects to the client roles by default: the migration must take that back
    q(conn, "ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT ALL ON TABLES TO anon, authenticated, service_role")
    q(conn, "ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT EXECUTE ON FUNCTIONS TO anon, authenticated, service_role")
    q(conn, "ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT ALL ON SEQUENCES TO anon, authenticated, service_role")
    for _ in range(2):                                          # idempotent
        q(conn, open(M029).read())
    yield conn
    conn.close()


def as_role(conn, role, sql, *args):
    import psycopg2
    conn.autocommit = False
    try:
        with conn.cursor() as c:
            c.execute(f"SET LOCAL ROLE {role}")
            c.execute(sql, args or None)
            return "ok"
    except psycopg2.Error as e:
        return "denied" if e.pgcode == "42501" else f"error:{e.pgcode}"
    finally:
        conn.rollback()
        conn.autocommit = True


def reserve(conn, task, tokens, *, fallback=None, src=None, ttl=60, req=None, id_=None, day=None):
    import psycopg2.extras
    with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as c:
        c.execute("SELECT * FROM public.ai_budget_reserve(p_id => %s, p_task => %s, p_tokens => %s, "
                  "p_fallback_limit => %s, p_fallback_source => %s, p_ttl_s => %s, p_request_id => %s, p_day => %s)",
                  (id_ or rid(), task, tokens, fallback, src, ttl, req or "req-" + uuid.uuid4().hex[:8], day))
        return dict(c.fetchone())


def finalize(conn, id_, outcome, actual=None, estimated=None, event=None):
    import psycopg2.extras
    with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as c:
        c.execute("SELECT * FROM public.ai_budget_finalize(%s, %s, %s, %s, %s)",
                  (id_, outcome, actual, estimated, json.dumps(event) if event is not None else None))
        return dict(c.fetchone())


def day_row(conn, task):
    r = q(conn, "SELECT reserved, consumed FROM public.ai_budget_days WHERE task = %s AND day = (timezone('UTC', now()))::date", task)
    return r[0] if r else (0, 0)


# =========================================================================== SQL level
def test_schema_rls_and_least_privilege(pg):
    for t in TABLES:
        assert one(pg, "SELECT relrowsecurity FROM pg_class WHERE oid = to_regclass(%s)", f"public.{t}") is True, t
        assert one(pg, "SELECT count(*) FROM pg_policies WHERE schemaname = 'public' AND tablename = %s", t) == 0
        assert as_role(pg, "anon", f"SELECT * FROM public.{t}") == "denied", t
        assert as_role(pg, "authenticated", f"SELECT * FROM public.{t}") == "denied", t
        assert as_role(pg, "service_role", f"SELECT * FROM public.{t}") == "ok", t
    # service_role cannot write any protected table directly: only through the functions
    assert as_role(pg, "service_role", "INSERT INTO public.ai_settings (key, value, updated_by) VALUES "
                                       "('routing:x', '{}', 'x')") == "denied"
    assert as_role(pg, "service_role", "UPDATE public.ai_budget_days SET consumed = 0") == "denied"
    assert as_role(pg, "service_role", "DELETE FROM public.ai_settings_audit") == "denied"
    assert as_role(pg, "service_role", "INSERT INTO public.ai_usage_events (id, ts, scope, task, provider, model, "
                                       "success, event) VALUES (gen_random_uuid(), now(), 'app', 't', 'p', 'm', true, '{}')") == "denied"
    # functions: service_role only; internal helpers: nobody
    assert as_role(pg, "service_role", "SELECT * FROM public.ai_state_probe()") == "ok"
    assert as_role(pg, "anon", "SELECT * FROM public.ai_state_probe()") == "denied"
    assert as_role(pg, "authenticated", "SELECT * FROM public.ai_settings_list('')") == "denied"
    assert as_role(pg, "service_role", "SELECT public.ai__today()") == "denied"
    assert as_role(pg, "service_role", "SELECT public.ai__usage_insert('{}'::jsonb, 0, NULL)") == "denied"
    sys.path.insert(0, os.path.join(BACKEND, "tools"))
    import prod_migrate as pm
    names = list(pm.M029_FUNCTIONS + pm.M029_HELPERS)
    rows = q(pg, """SELECT p.proname, p.prosecdef, array_to_string(p.proconfig, ',') FROM pg_proc p
                    JOIN pg_namespace n ON n.oid = p.pronamespace WHERE n.nspname = 'public' AND p.proname = ANY (%s)""",
             names)
    assert sorted(r[0] for r in rows) == sorted(names)
    for seq in ("ai_settings_audit", "ai_monitor_history"):
        s = one(pg, "SELECT pg_get_serial_sequence(%s, 'id')", f"public.{seq}")
        assert as_role(pg, "service_role", f"SELECT nextval('{s}')") == "denied"
    for name, definer, cfg in rows:
        assert "search_path=public, pg_temp" in (cfg or "").replace('"', ""), name
        assert definer is (not name.startswith("ai__")), name


def test_functional_check_script_passes_and_leaves_nothing(pg):
    before = {t: one(pg, f"SELECT count(*) FROM public.{t}") for t in TABLES}
    import subprocess
    p = subprocess.run(["psql", _safe_dsn(), "-X", "-q", "-v", "ON_ERROR_STOP=1", "-f", CHECK],
                       capture_output=True, text=True)
    assert p.returncode == 0, p.stderr[-800:]
    assert "M029_FUNCTIONAL_OK" in p.stderr + p.stdout
    assert {t: one(pg, f"SELECT count(*) FROM public.{t}") for t in TABLES} == before


def test_settings_compare_and_swap_audit_actor_and_credentials(pg):
    k = "routing:pg_cas_" + uuid.uuid4().hex[:6]
    assert one(pg, "SELECT o_version FROM public.ai_setting_put(%s, '{\"chain\": [\"a\"], \"enabled\": true}', 0, 'admin-1')", k) == 1
    assert one(pg, "SELECT o_version FROM public.ai_setting_put(%s, '{\"chain\": [\"b\"], \"enabled\": true}', 1, 'admin-2')", k) == 2
    import psycopg2
    for bad in ("SELECT public.ai_setting_put(%s, '{\"chain\": []}', 1, 'admin-3')",       # stale version
                "SELECT public.ai_setting_put(%s, '{\"chain\": []}', 0, 'admin-3')"):      # create over existing
        with pytest.raises(psycopg2.Error) as ei:
            q(pg, bad, k)
        assert ei.value.pgcode == "VS409"
    for value in ('{"k": "nvapi-0123456789abcdef"}', '{"k": "Bearer abcdefghijkl"}', '{"k": "postgresql://u:p@h/d"}'):
        with pytest.raises(psycopg2.Error) as ei:
            q(pg, "SELECT public.ai_setting_put('routing:pg_secret', %s, 0, 'admin-1')", value)
        assert ei.value.pgcode == "22023"
    with pytest.raises(psycopg2.Error):
        q(pg, "SELECT public.ai_setting_put(%s, '{}', 2, 'evil actor; drop')", k)           # actor validated
    audit = q(pg, "SELECT o_action, o_actor, o_old_version, o_new_version FROM public.ai_settings_audit_list(%s, 10)", k)
    assert audit == [("update", "admin-2", 1, 2), ("create", "admin-1", None, 1)]
    assert one(pg, "SELECT public.ai_setting_delete(%s, 2, 'admin-1')", k) == 2
    assert q(pg, "SELECT o_action FROM public.ai_settings_audit_list(%s, 1)", k) == [("delete",)]


def test_reservation_idempotency_and_conflicting_reuse(pg):
    import psycopg2
    i, req = rid(), "req-idem"
    a = reserve(pg, "pg_idem", 100, fallback=1000, src="environment", id_=i, req=req)
    b = reserve(pg, "pg_idem", 100, fallback=1000, src="environment", id_=i, req=req)
    assert a["o_granted"] and b["o_granted"] and a["o_reserved"] == b["o_reserved"] == 100
    for kw in ({"task": "pg_other"}, {"tokens": 101}, {"req": "req-other"}, {"day": (datetime.now(timezone.utc) - timedelta(days=1)).date()}):
        task, tokens = kw.get("task", "pg_idem"), kw.get("tokens", 100)
        with pytest.raises(psycopg2.Error) as ei:
            reserve(pg, task, tokens, fallback=1000, src="environment", id_=i, req=kw.get("req", req), day=kw.get("day"))
        assert ei.value.pgcode == "VS409", kw
    assert day_row(pg, "pg_idem") == (100, 0)


def test_fifty_concurrent_reservations_never_exceed_the_limit(pg):
    task, limit, each = "pg_conc_" + uuid.uuid4().hex[:6], 1000, 37
    results, lock = [], threading.Lock()

    def worker():
        c = _connect()
        try:
            r = reserve(c, task, each, fallback=limit, src="environment")
            with lock:
                results.append(r["o_granted"])
        finally:
            c.close()
    ts = [threading.Thread(target=worker) for _ in range(50)]
    t0 = time.monotonic()
    [t.start() for t in ts]
    [t.join() for t in ts]
    warnings.warn(f"Measurement: 50 concurrent ai_budget_reserve calls in {(time.monotonic() - t0) * 1000:.0f} ms (local PostgreSQL)")
    assert results.count(True) == limit // each == 27 and results.count(False) == 23
    reserved, consumed = day_row(pg, task)
    assert reserved == 27 * each <= limit and consumed == 0


def test_lowering_the_admin_budget_applies_to_every_later_reservation(pg):
    task = "pg_change_" + uuid.uuid4().hex[:6]
    k = f"budget:{task}"
    q(pg, "SELECT public.ai_setting_put(%s, '{\"daily_tokens\": 100000, \"enabled\": true}', 0, 'admin-1')", k)
    stop, granted, lock = threading.Event(), [], threading.Lock()

    def worker():
        c = _connect()
        try:
            while not stop.is_set():
                r = reserve(c, task, 100, fallback=50_000_000, src="environment")   # the fallback must never win
                with lock:
                    granted.append((r["o_granted"], r["o_limit"], r["o_limit_version"]))
        finally:
            c.close()
    ts = [threading.Thread(target=worker) for _ in range(8)]
    [t.start() for t in ts]
    while True:
        with lock:
            if sum(1 for g in granted if g[0]) >= 40:
                break
        time.sleep(0.01)
    reserved_now = day_row(pg, task)[0]
    q(pg, "SELECT public.ai_setting_put(%s, %s, 1, 'admin-2')", k, json.dumps({"daily_tokens": 2000, "enabled": True}))
    with lock:
        mark = len(granted)
    time.sleep(0.3)
    stop.set()
    [t.join() for t in ts]
    after = granted[mark:]
    # a reservation whose transaction read the old setting before the change committed may still report afterwards
    # (at most one per worker); every reservation that read version 2 was refused, since nothing fits under 2,000
    in_flight = [g for g in after if g[0]]
    assert len(in_flight) <= len(ts) and all(g[2] == 1 for g in in_flight)
    assert all(not g[0] for g in granted if g[2] == 2)
    assert after and all(not g[0] and g[1] == 2000 and g[2] == 2 for g in after[-20:])
    assert all(g[1] in (100000, 2000) for g in granted)             # the 50,000,000 fallback was never used
    assert day_row(pg, task)[0] >= reserved_now


def test_settle_uncertain_release_expiry_and_late_reconciliation(pg):
    task = "pg_life_" + uuid.uuid4().hex[:6]
    a, b, c, d = rid(), rid(), rid(), rid()
    reserve(pg, task, 500, fallback=10000, src="environment", id_=a)
    reserve(pg, task, 500, fallback=10000, src="environment", id_=b)
    reserve(pg, task, 500, fallback=10000, src="environment", id_=c)
    reserve(pg, task, 500, fallback=10000, src="environment", id_=d, ttl=30)
    assert day_row(pg, task) == (2000, 0)
    assert finalize(pg, a, "settle", 120, False)["o_charged"] == 120
    assert finalize(pg, a, "settle", 999, False)["o_applied"] is False            # double settle: no-op
    assert finalize(pg, b, "uncertain")["o_charged"] == 500                       # timeout: charged in full
    assert finalize(pg, b, "release")["o_applied"] is False                       # never released
    assert finalize(pg, c, "release")["o_charged"] == 0
    assert day_row(pg, task) == (500, 620)
    q(pg, "UPDATE public.ai_budget_reservations SET expires_at = now() - interval '1 second' WHERE id = %s", d)
    assert one(pg, "SELECT public.ai_budget_expire(100)") >= 1                    # a crashed process
    assert one(pg, "SELECT status FROM public.ai_budget_reservations WHERE id = %s", d) == "EXPIRED"
    assert day_row(pg, task) == (0, 1120)
    assert finalize(pg, b, "settle", 70, False)["o_applied"] is True              # late exact reconciliation
    assert finalize(pg, d, "settle", 30, True)["o_applied"] is False              # an estimate never lowers it
    assert day_row(pg, task) == (0, 690)                                          # 120 + 70 + 500
    assert finalize(pg, d, "settle", 30, False)["o_applied"] is True              # reported usage reconciles
    assert finalize(pg, d, "settle", 30, False)["o_applied"] is False             # exactly once
    assert day_row(pg, task) == (0, 220)                                          # 120 + 70 + 30, never negative


def test_a_reservation_keeps_its_utc_day_across_midnight(pg):
    task = "pg_midnight_" + uuid.uuid4().hex[:6]
    i = rid()
    reserve(pg, task, 300, fallback=None, id_=i)
    # simulate "reserved at 23:59:59 yesterday": move the reservation and its counter to the previous day
    q(pg, """INSERT INTO public.ai_budget_days (day, task, reserved)
             VALUES ((timezone('UTC', now()))::date - 1, %s, 300)""", task)
    q(pg, "UPDATE public.ai_budget_reservations SET day = day - 1 WHERE id = %s", i)
    q(pg, "UPDATE public.ai_budget_days SET reserved = reserved - 300 WHERE task = %s AND day = (timezone('UTC', now()))::date", task)
    finalize(pg, i, "settle", 120, False)
    assert day_row(pg, task) == (0, 0)                                            # today untouched
    assert q(pg, "SELECT reserved, consumed FROM public.ai_budget_days WHERE task = %s AND day = (timezone('UTC', now()))::date - 1",
             task) == [(0, 120)]


def test_usage_events_are_idempotent_scoped_and_summarised(pg):
    ev = {"id": rid(), "ts": datetime.now(timezone.utc).isoformat(), "task": "model_health_check", "provider": "nvidia",
          "model": "pg-model", "success": True, "total_tokens": 9}
    assert one(pg, "SELECT public.ai_usage_record(%s)", json.dumps(ev)) is True
    assert one(pg, "SELECT public.ai_usage_record(%s)", json.dumps(ev)) is False
    app = dict(ev, id=rid(), task="classification", total_tokens=11, latency_ms=40, user_id="user_forget_me")
    one(pg, "SELECT public.ai_usage_record(%s)", json.dumps(app))
    mon = q(pg, "SELECT o_task, o_n FROM public.ai_usage_summary('monitor', now() - interval '1 hour') WHERE o_model = 'pg-model'")
    appr = q(pg, "SELECT o_task, o_n, o_total_rep FROM public.ai_usage_summary('app', now() - interval '1 hour') WHERE o_model = 'pg-model'")
    assert mon == [("model_health_check", 1)] and appr == [("classification", 1, 11)]
    assert one(pg, "SELECT public.ai_usage_forget_user('user_forget_me')") == 1
    assert one(pg, "SELECT count(*) FROM public.ai_usage_events WHERE user_id = 'user_forget_me'") == 0
    import psycopg2
    with pytest.raises(psycopg2.Error):
        q(pg, "SELECT public.ai_usage_record(%s)", json.dumps(dict(ev, id=rid(), error="token nvapi-abcdefghijklmnop")))


def test_retention_prunes_only_the_window(pg):
    old = (datetime.now(timezone.utc) - timedelta(days=95)).isoformat()
    mid = (datetime.now(timezone.utc) - timedelta(days=10)).isoformat()
    for ts, task in ((old, "classification"), (mid, "classification"), (mid, "model_health_check")):
        one(pg, "SELECT public.ai_usage_record(%s)", json.dumps({"id": rid(), "ts": ts, "task": task, "provider": "nvidia",
                                                                 "model": "pg-ret", "success": True}))
    one(pg, "SELECT public.ai_usage_prune(90, 7)")
    left = q(pg, "SELECT task FROM public.ai_usage_events WHERE model = 'pg-ret' ORDER BY task")
    assert left == [("classification",)]                       # 10-day app event kept; 95-day app and 10-day probe gone
    for i in range(30):
        q(pg, "SELECT public.ai_monitor_history_add(%s)", json.dumps({"ts": (datetime.now(timezone.utc) - timedelta(minutes=i)).isoformat(),
                                                                     "model": "pg-hist", "status": "AVAILABLE"}))
    q(pg, "SELECT public.ai_monitor_history_add(%s)", json.dumps({"ts": (datetime.now(timezone.utc) - timedelta(days=9)).isoformat(),
                                                                 "model": "pg-hist2", "status": "AVAILABLE"}))
    one(pg, "SELECT public.ai_monitor_prune(7, 10)")
    assert one(pg, "SELECT count(*) FROM public.ai_monitor_history WHERE model_key = 'pg-hist'") == 10
    assert one(pg, "SELECT count(*) FROM public.ai_monitor_history WHERE model_key = 'pg-hist2'") == 0


def test_breaker_counts_exactly_and_admits_one_half_open_probe(pg):
    model = "pg-breaker-" + uuid.uuid4().hex[:6]

    def fail():
        c = _connect()
        try:
            q(c, "SELECT * FROM public.ai_model_record(%s, false, 10, 'timeout', 'timeout', true, 100)", model)
        finally:
            c.close()
    ts = [threading.Thread(target=fail) for _ in range(20)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert q(pg, "SELECT failure_count, cb_failures FROM public.ai_model_runtime WHERE model_key = %s", model) == [(20, 20)]
    q(pg, "SELECT * FROM public.ai_model_record(%s, false, 10, 'timeout', 'timeout', true, 5)", model)
    q(pg, "UPDATE public.ai_model_runtime SET cb_opened_at = now() - interval '2 minutes' WHERE model_key = %s", model)
    wins, lock = [], threading.Lock()

    def probe(i):
        c = _connect()
        try:
            got = one(c, "SELECT public.ai_circuit_try_probe(%s, %s, 60)", model, f"inst-{i}")
            with lock:
                wins.append(got)
        finally:
            c.close()
    ts = [threading.Thread(target=probe, args=(i,)) for i in range(10)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert wins.count(True) == 1
    q(pg, "UPDATE public.ai_model_runtime SET cb_probe_started = now() - interval '2 minutes' WHERE model_key = %s", model)
    assert one(pg, "SELECT public.ai_circuit_try_probe(%s, 'inst-late', 60)", model) is True   # a stale claim expires


def test_scheduler_lease_has_one_holder_and_expires_after_a_crash(pg):
    name = "pg-lease-" + uuid.uuid4().hex[:6]
    assert one(pg, "SELECT public.ai_lease_acquire(%s, 'a', 60)", name) is True
    assert one(pg, "SELECT public.ai_lease_acquire(%s, 'b', 60)", name) is False
    assert one(pg, "SELECT public.ai_lease_acquire(%s, 'a', 60)", name) is True         # renewal
    q(pg, "UPDATE public.ai_leases SET expires_at = now() - interval '1 second' WHERE name = %s", name)   # holder died
    assert one(pg, "SELECT public.ai_lease_acquire(%s, 'b', 60)", name) is True
    assert one(pg, "SELECT public.ai_lease_release(%s, 'a')", name) is False


# =========================================================================== Python layer on PostgreSQL
class PgRpc:
    """What PostgREST does for supabase-py's rpc(): one named-argument function call per request, autocommit."""

    def __init__(self):
        self.conn = _connect()
        self.lock = threading.Lock()
        self.down = False

    def _call(self, fn, args):
        import psycopg2
        import psycopg2.extras
        if self.down:
            raise psycopg2.OperationalError("could not connect to server")
        named = ", ".join(f"{k} => %({k})s" for k in args)
        vals = {k: (json.dumps(v) if isinstance(v, (dict, list)) else v) for k, v in args.items()}
        with self.lock, self.conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as c:
            try:
                c.execute(f"SELECT * FROM public.{fn}({named})", vals)
            except psycopg2.Error as e:
                class APIError(Exception):
                    pass
                err = APIError(str(e).split("\n")[0])
                err.code, err.message = e.pgcode, str(e).split("\n")[0]
                raise err
            return [dict(r) for r in c.fetchall()]

    async def __call__(self, fn, args):
        return await asyncio.to_thread(self._call, fn, args)


@pytest.fixture
def db_mode(pg, tmp_path, monkeypatch):
    from ai import budget, health, state_backend, state_store
    rpc = PgRpc()
    state_store.configure(str(tmp_path / "state"))
    state_backend.configure(backend=state_backend.PostgresBackend(rpc))
    state_store.invalidate_cache()
    health.reset_shared_cache()
    health.breaker.reset()
    budget.reset()
    monkeypatch.setenv("NVIDIA_API_KEY", "test-key-not-real")
    yield rpc
    state_backend.reset()
    state_store.invalidate_cache()
    health.reset_shared_cache()
    state_store.configure()
    rpc.conn.close()


def run(c):
    return asyncio.run(c)


def _restart(rpc):
    """A deploy: new process, empty /tmp, caches gone; the database stays."""
    from ai import budget, health, state_backend, state_store
    state_backend.configure(backend=state_backend.PostgresBackend(rpc))
    state_store.invalidate_cache()
    health.reset_shared_cache()
    health.breaker.reset()
    budget.reset()


def test_settings_survive_a_restart_and_defaults_never_overwrite_them(db_mode, tmp_path):
    from ai import router, state_store
    from ai.schemas import Task
    run(state_store.set_routing(Task.ADVANCED_AGENTIC_TASK, ["nemotron-bolt"], True, actor="admin-1"))
    run(state_store.set_model_enabled("nemotron-lightning", False, actor="admin-1"))
    run(state_store.set_budget(Task.ADVANCED_AGENTIC_TASK, 123456, True, actor="admin-1"))
    run(state_store.set_monitor_settings({"default_interval_s": 300}, actor="admin-1"))
    before = run(state_backend_rows())
    _restart(db_mode)
    cfg = run(state_store.load_config())
    assert router.configured_chain(Task.ADVANCED_AGENTIC_TASK, cfg) == ["nemotron-bolt"]
    assert cfg["models"]["nemotron-lightning"]["enabled"] is False
    assert cfg["budgets"][Task.ADVANCED_AGENTIC_TASK]["daily_tokens"] == 123456
    assert cfg["monitor"]["default_interval_s"] == 300
    assert run(state_backend_rows()) == before                         # reading wrote nothing back
    assert not os.path.exists(os.path.join(str(tmp_path / "state"), "config.json"))   # no file state at all
    run(state_store.set_model_enabled("nemotron-lightning", True, actor="admin-1"))   # leave the shared rows clean


async def state_backend_rows():
    from ai import state_backend
    return [(r["key"], r["version"]) for r in await state_backend.database().settings_list("")]


def test_stale_writes_conflict(db_mode):
    from ai import state_store
    from ai.schemas import Task
    v = run(state_store.set_routing(Task.LONG_DOCUMENT_ANALYSIS, ["nemotron-bolt"], True, actor="admin-1"))
    run(state_store.set_routing(Task.LONG_DOCUMENT_ANALYSIS, ["nemotron-super-vl"], True, actor="admin-2", expected_version=v))
    with pytest.raises(state_store.StateConflict):
        run(state_store.set_routing(Task.LONG_DOCUMENT_ANALYSIS, ["nemotron-bolt"], True, actor="admin-3", expected_version=v))


def test_daily_budget_survives_a_restart(db_mode, monkeypatch):
    from ai import budget, errors
    monkeypatch.setenv("AI_TOKEN_BUDGET_CONTENT_REVIEW", "1000")
    r = run(budget.reserve("content_review", 900))
    run(budget.finalize(r, "settle", 900, False, None))
    _restart(db_mode)
    with pytest.raises(errors.BudgetExceeded):
        run(budget.reserve("content_review", 200))                     # 900 + 200 > 1000 after the "deploy"
    run(budget.finalize(run(budget.reserve("content_review", 100)), "release", None, None, None))


class FakeProvider:
    def __init__(self, plan):
        self.plan, self.calls = plan, []

    async def chat(self, spec, messages, **kw):
        self.calls.append(spec.key)
        step = self.plan[spec.key].pop(0) if self.plan.get(spec.key) else "ok"
        if isinstance(step, BaseException):
            raise step
        return {"text": "ok", "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}}


def _reservations_for(pg, request_like):
    return q(pg, "SELECT r.status, r.charged FROM public.ai_budget_reservations r "
                 "JOIN public.ai_usage_events e ON e.reservation_id = r.id WHERE e.event ->> 'request_id' = %s "
                 "ORDER BY r.created_at", request_like)


def test_every_provider_attempt_has_its_own_reservation_and_outcome(db_mode, pg, monkeypatch):
    import importlib
    from ai import errors, state_store
    from ai.schemas import Task
    gw = importlib.import_module("ai.gateway")
    monkeypatch.setattr(gw, "RETRY_BACKOFF_S", 0.0)
    run(state_store.set_routing(Task.CLASSIFICATION, ["nemotron-bolt", "nemotron-super-vl"], True, actor="admin-1"))
    fake = FakeProvider({"nemotron-bolt": [errors.TimeoutError_("t")],
                         "nemotron-super-vl": [errors.RateLimited("slow", http_status=429)]})
    monkeypatch.setattr(gw, "get_provider", lambda name: fake)
    res = run(gw.gateway.run_chat(Task.CLASSIFICATION, [{"role": "user", "content": "x"}], max_tokens=50))
    assert res.ok and res.model_key == "nemotron-super-vl" and fake.calls == ["nemotron-bolt", "nemotron-super-vl",
                                                                               "nemotron-super-vl"]
    rows = _reservations_for(pg, res.request_id)
    # bolt: timeout (uncertain, charged in full); super-vl: 429 (released), retried, settled with the reported 15
    assert [s for s, _ in rows] == ["UNCERTAIN", "RELEASED", "SETTLED"]
    assert rows[0][1] > 50 and rows[1][1] == 0 and rows[2][1] == 15
    agg = run(importlib.import_module("ai.usage").aggregate())
    assert agg["source"] == "database" and agg["by_task_detail"]["classification"]["calls"] >= 4


def test_the_task_budget_stops_the_chain_before_another_provider_call(db_mode, monkeypatch):
    import importlib
    from ai import errors, state_store
    from ai.schemas import Task
    gw = importlib.import_module("ai.gateway")
    run(state_store.set_budget(Task.CLASSIFICATION, 10, True, actor="admin-1"))
    fake = FakeProvider({})
    monkeypatch.setattr(gw, "get_provider", lambda name: fake)
    with pytest.raises(errors.BudgetExceeded):
        run(gw.gateway.run_chat(Task.CLASSIFICATION, [{"role": "user", "content": "x"}], max_tokens=50))
    assert fake.calls == []
    run(state_store.set_budget(Task.CLASSIFICATION, 0, True, actor="admin-1"))


def test_shared_breaker_opens_for_every_instance(db_mode, monkeypatch):
    from ai import errors, health
    monkeypatch.setenv("AI_CIRCUIT_THRESHOLD", "2")
    for _ in range(2):
        run(health.record_async("nemotron-bolt", success=False, latency_ms=5, err=errors.TimeoutError_("t"), message="t"))
    _restart(db_mode)                                                 # another instance / a restart
    assert run(health.allow_async("nemotron-bolt")) is False
    run(health.record_async("nemotron-bolt", success=True, latency_ms=5))
    health.reset_shared_cache()
    assert run(health.allow_async("nemotron-bolt")) is True


def test_monitor_usage_is_isolated_and_has_its_own_budget(db_mode, monkeypatch):
    from ai import insights, monitor, state_store, usage
    monitor.monitor.__init__()

    async def probe(spec):
        return monitor.ProbeResult(True, 12, tokens={"prompt": 5, "completion": 2, "total": 7, "estimated": False},
                                   raw_usage={"total_tokens": 7})
    monkeypatch.setattr(monitor, "run_probe", probe)
    run(monitor.monitor.check_model("nemotron-bolt", "manual"))
    agg = run(usage.aggregate())
    assert agg["monitoring"]["probes"] >= 1
    assert "model_health_check" not in json.dumps(agg["by_task_detail"])
    assert "model_health_check" not in json.dumps(run(insights.model_insights()))
    run(state_store.set_budget("model_health_check", 1, True, actor="admin-1"))
    called = []

    async def probe2(spec):
        called.append(spec.key)
        return monitor.ProbeResult(True, 1)
    monkeypatch.setattr(monitor, "run_probe", probe2)
    rec = run(monitor.monitor.check_model("nemotron-lightning", "manual"))
    assert called == [] and "budget" in rec["paused_reason"]
    assert run(state_store.read_health("nemotron-lightning", 1))[0]["skipped"] == "budget_exhausted"
    run(state_store.set_budget("model_health_check", 0, True, actor="admin-1"))


def test_monitor_state_survives_a_restart_and_only_the_lease_holder_schedules(db_mode, monkeypatch):
    from ai import monitor, state_backend, state_store

    async def probe(spec):
        return monitor.ProbeResult(True, 100)
    monkeypatch.setattr(monitor, "run_probe", probe)
    monitor.monitor.__init__()
    run(monitor.monitor.check_model("nemotron-super-vl", "manual"))
    _restart(db_mode)
    rec = run(state_store.load_monitor_state())["models"]["nemotron-super-vl"]
    assert rec["status"] == monitor.HealthStatus.AVAILABLE and rec["next_due_ts"] > time.time()
    db = state_backend.database()
    assert run(db.lease_acquire(monitor.SCHEDULER_LEASE, "other-instance", 60)) is True
    m = monitor.Monitor()
    assert run(m._hold_lease()) is False                               # another instance holds it
    run(db.lease_release(monitor.SCHEDULER_LEASE, "other-instance"))
    assert run(m._hold_lease()) is True
    run(db.lease_release(monitor.SCHEDULER_LEASE, state_backend.instance_id()))


def test_admin_api_audits_the_session_admin_not_the_body(db_mode, pg, monkeypatch):
    from fastapi import FastAPI, HTTPException, Request
    from fastapi.testclient import TestClient
    import admin_routes

    async def user(request: Request):
        if request.headers.get("Authorization") != "Bearer admin-token":
            raise HTTPException(status_code=401)
        return {"user_id": "user_admin_pg", "email": "admin@example.com"}
    monkeypatch.setenv("ADMIN_EMAILS", "admin@example.com")

    class Repo:
        async def count_collection(self, name):
            return 0
    app = FastAPI()
    admin_routes.install_ai_state_handlers(app)
    app.include_router(admin_routes.build_admin_router(Repo(), user))
    h = {"Authorization": "Bearer admin-token"}
    with TestClient(app) as c:
        r = c.put("/api/admin/ai/routing", headers=h, json={"task": "ai_coach_advanced", "chain": ["nemotron-bolt"],
                                                             "enabled": True, "actor": "someone-else"})
        assert r.status_code in (200, 422)
        if r.status_code == 422:                                          # unknown fields refused outright
            r = c.put("/api/admin/ai/routing", headers=h, json={"task": "ai_coach_advanced", "chain": ["nemotron-bolt"],
                                                                 "enabled": True, "reason": "test: protected model change"})
        assert r.status_code == 200
        row = next(x for x in r.json()["routing"] if x["task"] == "ai_coach_advanced")
        assert row["version"] >= 1 and row["updated_by"] == "user_admin_pg"
        stale = c.put("/api/admin/ai/routing", headers=h, json={"task": "ai_coach_advanced", "chain": ["nemotron-super-vl"],
                                                                 "enabled": True, "expected_version": row["version"] - 1,
                                                                 "reason": "test: protected model change"})
        assert stale.status_code == 409 and stale.json()["detail"]["code"] == "ai_state_conflict"
        audit = c.get("/api/admin/ai/settings/audit?key=routing:ai_coach_advanced", headers=h).json()["audit"]
        assert audit and all(a["actor"] == "user_admin_pg" for a in audit)
        assert c.get("/api/admin/ai/settings/audit", headers={}).status_code == 401
        db_mode.down = True
        from ai import state_store
        state_store.invalidate_cache()
        r = c.put("/api/admin/ai/budgets", headers=h, json={"task": "classification", "daily_tokens": 5})
        assert r.status_code == 503 and r.json()["detail"]["code"] == "ai_state_unavailable"
        db_mode.down = False


def test_database_outage_fails_closed_without_files(db_mode, tmp_path, monkeypatch):
    import importlib
    from ai import state_backend, state_store
    from ai.schemas import Task
    gw = importlib.import_module("ai.gateway")
    fake = FakeProvider({})
    monkeypatch.setattr(gw, "get_provider", lambda name: fake)
    run(state_store.load_config())                                     # warm cache
    state_store._cache["at"] -= 30                                     # older than the 5 s read cache
    db_mode.down = True
    with pytest.raises(state_backend.StateUnavailable):
        run(gw.gateway.run_chat(Task.CLASSIFICATION, [{"role": "user", "content": "x"}], max_tokens=20))
    assert fake.calls == []                                            # no provider call without a reservation
    cfg = run(state_store.load_config())                               # settings: last good copy, marked stale
    assert cfg.get("_stale") is True
    assert not any(n.endswith((".json", ".jsonl")) for n in os.listdir(str(tmp_path / "state")))
    db_mode.down = False
    state_store.invalidate_cache()
    run(gw.gateway.run_chat(Task.CLASSIFICATION, [{"role": "user", "content": "x"}], max_tokens=20))
    assert fake.calls                                                   # recovered


def test_rpc_round_trip_latency(db_mode):
    from ai import budget
    n = 100
    t0 = time.monotonic()
    for _ in range(n):
        r = run(budget.reserve("latency_probe", 10))
        run(budget.finalize(r, "settle", 5, False, None))
    ms = (time.monotonic() - t0) * 1000 / n
    warnings.warn(f"Measurement: reserve + finalize = {ms:.1f} ms per provider attempt (local PostgreSQL, psycopg, "
                  f"including asyncio.to_thread); production adds the Render-Supabase HTTPS round trip twice")
    assert ms < 500


# =========================================================================== final audit regressions
def _secret():
    return "nv" + "api-" + "0123456789abcdef"            # assembled at runtime: no secret-shaped literal in the tree


def test_a_replayed_reservation_id_is_granted_only_while_it_is_open(pg):
    task = "pg_replay_" + uuid.uuid4().hex[:6]
    i, req = rid(), "req-replay"
    assert reserve(pg, task, 50, id_=i, req=req)["o_granted"] is True
    assert reserve(pg, task, 50, id_=i, req=req)["o_granted"] is True            # identical retry while open
    finalize(pg, i, "settle", 10, False)
    again = reserve(pg, task, 50, id_=i, req=req)
    assert again["o_granted"] is False and again["o_status"] == "SETTLED"        # never authorises another call
    j = rid()
    reserve(pg, task, 50, id_=j, req=req, ttl=30)
    q(pg, "UPDATE public.ai_budget_reservations SET expires_at = now() - interval '1 second' WHERE id = %s", j)
    assert reserve(pg, task, 50, id_=j, req=req)["o_granted"] is False           # expired: not granted
    assert day_row(pg, task) == (50, 10)                                         # replays reserved nothing


def test_an_estimate_never_lowers_an_expired_or_uncertain_charge_and_the_event_is_kept_once(pg):
    task = "pg_lateest_" + uuid.uuid4().hex[:6]
    a, b = rid(), rid()
    reserve(pg, task, 400, id_=a, ttl=30)
    reserve(pg, task, 400, id_=b)
    q(pg, "UPDATE public.ai_budget_reservations SET expires_at = now() - interval '1 second' WHERE id = %s", a)
    one(pg, "SELECT public.ai_budget_expire(100)")
    finalize(pg, b, "uncertain")
    assert day_row(pg, task) == (0, 800)
    ev = {"id": rid(), "ts": datetime.now(timezone.utc).isoformat(), "task": task, "provider": "nvidia",
          "model": "pg-late", "success": False, "error_code": "malformed_output"}
    out = finalize(pg, a, "settle", 30, True, ev)                                # estimate after expiry
    assert out["o_applied"] is False and out["o_charged"] == 400 and day_row(pg, task) == (0, 800)
    # the attempt's usage event is stored once, with the charge that stands, even though the ledger did not move
    assert q(pg, "SELECT charged_tokens FROM public.ai_usage_events WHERE id = %s", ev["id"]) == [(400,)]
    assert finalize(pg, a, "settle", 30, True, ev)["o_applied"] is False         # retried call: still one event
    assert one(pg, "SELECT count(*) FROM public.ai_usage_events WHERE reservation_id = %s", a) == 1
    assert finalize(pg, b, "settle", 30, True)["o_applied"] is False             # estimate after uncertain
    assert finalize(pg, b, "settle", 25, False)["o_applied"] is True             # reported usage reconciles once
    assert day_row(pg, task) == (0, 425)


def test_concurrent_recovery_on_every_instance_charges_an_abandoned_reservation_once(pg):
    task = "pg_recov_" + uuid.uuid4().hex[:6]
    ids = [rid() for _ in range(20)]
    for i in ids:
        reserve(pg, task, 10, id_=i, ttl=30)
    q(pg, "UPDATE public.ai_budget_reservations SET expires_at = now() - interval '1 second' WHERE task = %s", task)
    counts, lock = [], threading.Lock()

    def sweep():
        c = _connect()
        try:
            n = one(c, "SELECT public.ai_budget_expire(500)")
            with lock:
                counts.append(n)
        finally:
            c.close()
    ts = [threading.Thread(target=sweep) for _ in range(8)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert day_row(pg, task) == (0, 200)                                         # each charged exactly once
    assert one(pg, "SELECT count(*) FROM public.ai_budget_reservations WHERE task = %s AND status = 'EXPIRED'",
               task) == 20


def test_concurrent_scheduler_acquisition_has_exactly_one_winner(pg):
    name = "pg-sched-" + uuid.uuid4().hex[:6]
    wins, lock = [], threading.Lock()

    def acquire(i):
        c = _connect()
        try:
            got = one(c, "SELECT public.ai_lease_acquire(%s, %s, 60)", name, f"instance-{i}")
            with lock:
                wins.append((got, i))
        finally:
            c.close()
    ts = [threading.Thread(target=acquire, args=(i,)) for i in range(12)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    winners = [i for got, i in wins if got]
    assert len(winners) == 1
    assert one(pg, "SELECT holder FROM public.ai_leases WHERE name = %s", name) == f"instance-{winners[0]}"


def test_credentials_are_refused_in_delete_reasons_and_monitor_records(pg):
    import psycopg2
    k = "monitor:pg_secret_" + uuid.uuid4().hex[:6]
    q(pg, "SELECT public.ai_setting_put(%s, '{\"enabled\": true}', 0, 'admin-1')", k)
    with pytest.raises(psycopg2.Error) as ei:
        q(pg, "SELECT public.ai_setting_delete(%s, 1, 'admin-1', %s)", k, "token " + _secret())
    assert ei.value.pgcode == "22023"
    with pytest.raises(psycopg2.Error) as ei:
        q(pg, "SELECT public.ai_monitor_state_save(%s)", json.dumps({"pg-sec": {"last_error": _secret()}}))
    assert ei.value.pgcode == "22023"
    assert one(pg, "SELECT public.ai_setting_delete(%s, 1, 'admin-1', 'cleanup')", k) == 1


def test_a_lowered_budget_applies_immediately_despite_a_warm_settings_cache(db_mode, pg, monkeypatch):
    """Refinement A at the application layer: instance 1 holds a cached copy of the old budget; instance 2 (another
    connection) lowers it; the very next reservation on instance 1 is decided against the new limit."""
    from ai import budget, errors, state_store
    task = "classification"
    run(state_store.set_budget(task, 1_000_000, True, actor="admin-1"))
    cached = run(state_store.load_config())
    assert cached["budgets"][task]["daily_tokens"] == 1_000_000                  # warm 5 s cache on "instance 1"
    other = _connect()
    try:
        v = one(other, "SELECT version FROM public.ai_settings WHERE key = %s", f"budget:{task}")
        q(other, "SELECT public.ai_setting_put(%s, '{\"daily_tokens\": 5, \"enabled\": true}', %s, 'admin-2')",
          f"budget:{task}", v)
    finally:
        other.close()
    assert run(state_store.load_config())["budgets"][task]["daily_tokens"] == 1_000_000   # still the cached copy
    with pytest.raises(errors.BudgetExceeded):
        run(budget.reserve(task, 10))                                            # the database decides: 10 > 5
    state_store.invalidate_cache()
    run(state_store.set_budget(task, 0, True, actor="admin-1"))


def test_a_credential_like_provider_error_does_not_abort_the_fallback_chain(db_mode, pg, monkeypatch):
    import importlib
    from ai import errors, state_store
    from ai.schemas import Task
    gw = importlib.import_module("ai.gateway")
    monkeypatch.setattr(gw, "RETRY_BACKOFF_S", 0.0)
    run(state_store.set_routing(Task.PRACTICE_GENERATION, ["nemotron-bolt", "nemotron-super-vl"], True, actor="admin-1"))
    leak = errors.ProviderServerError("upstream said: invalid key " + _secret(), http_status=502)
    fake = FakeProvider({"nemotron-bolt": [leak, leak, leak, leak]})
    monkeypatch.setattr(gw, "get_provider", lambda name: fake)
    res = run(gw.gateway.run_chat(Task.PRACTICE_GENERATION, [{"role": "user", "content": "x"}], max_tokens=20))
    assert res.ok and res.model_key == "nemotron-super-vl"
    err = one(pg, "SELECT last_error FROM public.ai_model_runtime WHERE model_key = 'nemotron-bolt'")
    assert err.endswith("[redacted: credential-like text]") and err.startswith("provider_server_error HTTP 502")
    assert not one(pg, "SELECT count(*) FROM public.ai_model_runtime WHERE last_error ILIKE %s", "%" + "nv" + "api-%")
    run(state_store.set_routing(Task.PRACTICE_GENERATION, [], False, actor="admin-1"))


def test_two_instances_checking_different_models_never_lose_each_others_record(db_mode, monkeypatch):
    from ai import monitor, state_store

    async def probe(spec):
        return monitor.ProbeResult(True, 10)
    monkeypatch.setattr(monitor, "run_probe", probe)
    import copy
    a, b = monitor.Monitor(), monitor.Monitor()                                  # two API instances
    run(state_store.save_monitor_records({"nemotron-lightning": {"status": "UNKNOWN"}}))
    stale = run(state_store.load_monitor_state())                                # instance A's earlier read
    run(b.check_model("nemotron-lightning", "manual"))                           # instance B: model X is AVAILABLE
    real_load = state_store.load_monitor_state

    async def stale_once():                                                      # A works from its older snapshot
        monkeypatch.setattr(state_store, "load_monitor_state", real_load)
        return copy.deepcopy(stale)
    monkeypatch.setattr(state_store, "load_monitor_state", stale_once)
    run(a.check_model("nemotron-bolt", "manual"))                                # A saves model Y
    models = run(state_store.load_monitor_state())["models"]
    assert models["nemotron-bolt"]["status"] == monitor.HealthStatus.AVAILABLE
    # before the fix A saved its whole snapshot and put X back to UNKNOWN
    assert models["nemotron-lightning"]["status"] == monitor.HealthStatus.AVAILABLE


def test_settings_import_end_to_end_on_postgresql(db_mode, pg):
    import admin_routes
    from ai import state_store
    src = {"routing": {"vocabulary_enrichment": {"chain": ["nemotron-super-vl"], "enabled": True}},
           "budgets": {"vocabulary_enrichment": {"daily_tokens": 777, "enabled": True}},
           "monitor": {"default_interval_s": 300}}
    for k in ("routing:vocabulary_enrichment", "budget:vocabulary_enrichment", "monitor:global"):
        v = one(pg, "SELECT version FROM public.ai_settings WHERE key = %s", k)
        if v:
            one(pg, "SELECT public.ai_setting_delete(%s, %s, 'test-setup')", k, v)
    dry = run(state_store.import_legacy_settings("user_admin_pg", source=src,
                                                 validate=admin_routes.validate_import_setting))
    assert dry["would_import"] == 3 and one(pg, "SELECT count(*) FROM public.ai_settings WHERE key = 'budget:vocabulary_enrichment'") == 0
    out = run(state_store.import_legacy_settings("user_admin_pg", dry_run=False, source=src,
                                                 validate=admin_routes.validate_import_setting))
    assert out["imported"] == 3
    again = run(state_store.import_legacy_settings("user_admin_pg", dry_run=False, source=src,
                                                   validate=admin_routes.validate_import_setting))
    assert again["imported"] == 0 and again["already_saved"] == 3
    assert q(pg, "SELECT o_action, o_actor FROM public.ai_settings_audit_list('budget:vocabulary_enrichment', 10)") == [
        ("create", "user_admin_pg")]                                             # one audited create, no duplicate
    # the imported budget is the one the ledger enforces
    from ai import budget, errors
    with pytest.raises(errors.BudgetExceeded):
        run(budget.reserve("vocabulary_enrichment", 778))
    for k in ("routing:vocabulary_enrichment", "budget:vocabulary_enrichment", "monitor:global"):
        one(pg, "SELECT public.ai_setting_delete(%s, 1, 'test-cleanup')", k)
    state_store.invalidate_cache()


# =========================================================================== rollback (runs last)
def test_zz_rollback_keeps_rows_refuses_twice_and_reapply_restores(pg):
    n_settings = one(pg, "SELECT count(*) FROM public.ai_settings")
    assert n_settings > 0
    q(pg, open(M029_RB).read())
    for t in TABLES:
        assert one(pg, "SELECT to_regclass(%s) IS NULL", f"public.{t}") is True
        assert one(pg, "SELECT to_regclass(%s) IS NOT NULL", f"public.{t}_rolled_back_029") is True
    assert one(pg, "SELECT count(*) FROM pg_proc WHERE proname = 'ai_budget_reserve'") == 0
    assert one(pg, "SELECT count(*) FROM public.ai_settings_rolled_back_029") == n_settings
    q(pg, open(M029_RB).read())                                      # nothing to do: no-op
    assert one(pg, "SELECT to_regclass('public.ai_usage_events_scope_ts_rb029') IS NOT NULL") is True
    q(pg, open(M029).read())                                         # re-apply: empty tables, functions back
    # the re-applied schema is complete: every index recreated on the NEW tables (before the fix the old names were
    # still taken by the renamed tables, so CREATE INDEX IF NOT EXISTS silently created nothing)
    sys.path.insert(0, os.path.join(BACKEND, "tools"))
    import prod_migrate as pm

    class _Db:
        def one(self, sql):
            return json.dumps(one(pg, sql))
    assert pm.verify_m029_objects(_Db())["problems"] == []
    import psycopg2
    with pytest.raises(psycopg2.Error):
        q(pg, open(M029_RB).read())                                  # would overwrite the first rollback's rows
    pg.rollback() if not pg.autocommit else None
    q(pg, "INSERT INTO public.ai_settings SELECT * FROM public.ai_settings_rolled_back_029 ON CONFLICT DO NOTHING")
    assert one(pg, "SELECT count(*) FROM public.ai_settings") == n_settings
    # the runbook's restore of an identity table: rows back, then the sequence past the restored ids
    n_audit = one(pg, "SELECT count(*) FROM public.ai_settings_audit_rolled_back_029")
    assert n_audit > 0
    q(pg, "INSERT INTO public.ai_settings_audit SELECT * FROM public.ai_settings_audit_rolled_back_029 ON CONFLICT DO NOTHING")
    q(pg, "SELECT setval(pg_get_serial_sequence('public.ai_settings_audit', 'id'), coalesce(max(id), 1)) "
          "FROM public.ai_settings_audit")
    k = "routing:pg_after_restore"
    assert one(pg, "SELECT o_version FROM public.ai_setting_put(%s, '{\"chain\": [\"a\"], \"enabled\": true}', 0, 'admin-1')", k) == 1
    assert one(pg, "SELECT count(*) FROM public.ai_settings_audit") == n_audit + 1          # no id collision
    one(pg, "SELECT public.ai_setting_delete(%s, 1, 'admin-1')", k)
    for t in TABLES:
        q(pg, f"DROP TABLE IF EXISTS public.{t}_rolled_back_029 CASCADE")
