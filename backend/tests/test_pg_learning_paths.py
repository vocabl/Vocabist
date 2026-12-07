"""Migration 022 in real PostgreSQL: learning_paths and scenarios tables (constraints, RLS,
no client-role access), create_learning_path (idempotent retries, one active path, concurrent
creates from several devices), set_learning_path_status (final states, ownership) and
set_scenario_status (status + audit in one transaction). Runs only in CI."""
import json
import os
import sys
import threading
import uuid

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

from test_pg_new_word_allowance import DSN, _safe_dsn, one  # noqa: E402

pytestmark = pytest.mark.skipif(not DSN, reason="VOCABIST_PG_TEST_DSN not set (PostgreSQL tests run in CI)")
MIGRATION = os.path.join(os.path.dirname(HERE), "migrations", "022_learning_paths_and_scenarios.sql")
CREATE_SIG = "public.create_learning_path(text, text, text, text, text, text, text, jsonb, text, jsonb)"
STATUS_SIG = "public.set_learning_path_status(text, text, text, text)"
SCEN_SIG = "public.set_scenario_status(text, text, text, text, jsonb, text)"
STAGES = json.dumps([{"key": "s1", "kind": "learn", "word_ids": ["abate"]}])


@pytest.fixture(scope="module")
def pg():
    from pg_allowance_worker import connect
    conn = connect(_safe_dsn())
    with conn.cursor() as c:
        c.execute(open(MIGRATION).read())
    yield conn
    conn.close()


def new_user(pg):
    uid = "user_pg_" + uuid.uuid4().hex[:10]
    with pg.cursor() as c:
        c.execute("INSERT INTO public.users (user_id, email) VALUES (%s, %s)", (uid, f"{uid}@example.test"))
    return uid


def create(conn, uid, rid=None, pid=None, goal="everyday"):
    pid = pid or "lp_" + uuid.uuid4().hex[:16]
    with conn.cursor() as c:
        c.execute(f"SELECT {CREATE_SIG.split('(')[0]}(%s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s, %s::jsonb)",
                  (uid, pid, rid, goal, "Everyday English", "desc", "B1", STAGES, "rules", json.dumps(["Goal: x"])))
        return c.fetchone()[0]


def set_status(conn, uid, pid, to, expected=None):
    with conn.cursor() as c:
        c.execute("SELECT public.set_learning_path_status(%s, %s, %s, %s)", (uid, pid, to, expected))
        return c.fetchone()[0]


def active(pg, uid):
    return one(pg, "SELECT count(*) FROM public.learning_paths WHERE user_id = %s AND status = 'active'", uid)


def test_idempotent_rls_and_server_only(pg):
    snap = lambda: (one(pg, "SELECT count(*) FROM pg_proc WHERE proname IN "  # noqa: E731
                            "('create_learning_path','set_learning_path_status','set_scenario_status')"),
                    one(pg, "SELECT count(*) FROM pg_indexes WHERE tablename IN ('learning_paths','scenarios')"))
    before = snap()
    with pg.cursor() as c:
        c.execute(open(MIGRATION).read())
    assert snap() == before and before[0] == 3
    for t in ("learning_paths", "scenarios"):
        assert one(pg, "SELECT relrowsecurity FROM pg_class WHERE relname = %s", t) is True
        for role in ("anon", "authenticated"):
            for priv in ("SELECT", "INSERT", "UPDATE", "DELETE"):
                assert one(pg, "SELECT has_table_privilege(%s, %s, %s)", role, "public." + t, priv) is False
        assert one(pg, "SELECT has_table_privilege('service_role', %s, 'UPDATE')", "public." + t) is True
    for sig in (CREATE_SIG, STATUS_SIG, SCEN_SIG):
        assert one(pg, "SELECT has_function_privilege('service_role', %s, 'EXECUTE')", sig) is True
        assert one(pg, "SELECT has_function_privilege('anon', %s, 'EXECUTE')", sig) is False
        assert one(pg, "SELECT has_function_privilege('authenticated', %s, 'EXECUTE')", sig) is False


def test_constraints(pg):
    import psycopg2
    uid = new_user(pg)
    for bad in ({"goal": "astrology"}, {"pid": "not-a-path-id"}, {"rid": "x"}):
        with pytest.raises(psycopg2.Error):
            create(pg, uid, rid=bad.get("rid"), pid=bad.get("pid"), goal=bad.get("goal", "everyday"))
    with pytest.raises(psycopg2.Error):
        with pg.cursor() as c:
            c.execute("INSERT INTO public.learning_paths (id, user_id, goal, title, stages) "
                      "VALUES (%s, %s, 'everyday', 'T', '[]'::jsonb)", ("lp_" + uuid.uuid4().hex[:12], uid))
    with pytest.raises(psycopg2.Error):
        with pg.cursor() as c:
            c.execute("INSERT INTO public.scenarios (id, title, category, level, objective, context) "
                      "VALUES ('bad-cat', 'T', 'astrology', 'B1', 'objective text', 'context')")
    assert one(pg, "SELECT column_default FROM information_schema.columns WHERE table_name = 'scenarios' "
                   "AND column_name = 'status'") == "'REVIEW'::text"


def test_retried_create_returns_the_same_path_and_one_path_is_active(pg):
    uid = new_user(pg)
    a = create(pg, uid, rid="req_aaaaaaaa")
    b = create(pg, uid, rid="req_aaaaaaaa")
    assert a["status"] == "created" and b["status"] == "existing" and a["path"]["id"] == b["path"]["id"]
    assert a["path"]["personalization"] == ["Goal: x"]
    c2 = create(pg, uid, rid="req_bbbbbbbb", goal="professional")
    assert c2["paused_others"] == 1 and active(pg, uid) == 1
    assert one(pg, "SELECT status FROM public.learning_paths WHERE id = %s", a["path"]["id"]) == "paused"
    assert one(pg, "SELECT count(*) FROM public.learning_paths WHERE user_id = %s", uid) == 2


def test_concurrent_creates_from_several_devices(pg):
    from pg_allowance_worker import connect
    uid = new_user(pg)
    barrier, out, errs = threading.Barrier(8), [None] * 8, []

    def run(i):
        conn = connect(DSN)
        try:
            barrier.wait()
            out[i] = create(conn, uid, rid="req_same_000" if i < 4 else f"req_other_{i:03d}")
        except Exception as e:                 # pragma: no cover - reported below
            errs.append(repr(e))
        finally:
            conn.close()
    ts = [threading.Thread(target=run, args=(i,)) for i in range(8)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert not errs, errs
    same = {o["path"]["id"] for o in out[:4]}
    assert len(same) == 1                                    # one row for the retried request
    assert active(pg, uid) == 1                              # never two active paths
    assert one(pg, "SELECT count(*) FROM public.learning_paths WHERE user_id = %s", uid) == 5


def test_status_changes_ownership_and_final_states(pg):
    uid, other = new_user(pg), new_user(pg)
    p1 = create(pg, uid, rid="req_s1111111")["path"]["id"]
    p2 = create(pg, uid, rid="req_s2222222")["path"]["id"]
    assert set_status(pg, other, p1, "active")["status"] == "not_found"       # not the owner
    r = set_status(pg, uid, p1, "active")
    assert r["status"] == "changed" and active(pg, uid) == 1
    assert one(pg, "SELECT status FROM public.learning_paths WHERE id = %s", p2) == "paused"
    assert set_status(pg, uid, p1, "active")["status"] == "unchanged"
    assert set_status(pg, uid, p1, "paused", "active")["status"] == "changed"
    assert set_status(pg, uid, p1, "active", "active")["status"] == "conflict"   # stale expectation
    assert set_status(pg, uid, p1, "completed")["status"] == "changed"
    assert one(pg, "SELECT completed_at IS NOT NULL FROM public.learning_paths WHERE id = %s", p1) is True
    assert set_status(pg, uid, p1, "active")["status"] == "conflict"             # final
    assert set_status(pg, uid, p2, "abandoned")["status"] == "changed"
    assert set_status(pg, uid, p2, "paused")["status"] == "conflict"
    rev = one(pg, "SELECT revision FROM public.learning_paths WHERE id = %s", p2)
    assert rev >= 2


def test_deleting_a_user_removes_their_paths(pg):
    uid = new_user(pg)
    create(pg, uid, rid="req_del00000")
    with pg.cursor() as c:
        c.execute("DELETE FROM public.users WHERE user_id = %s", (uid,))
    assert one(pg, "SELECT count(*) FROM public.learning_paths WHERE user_id = %s", uid) == 0


def test_scenario_status_and_audit(pg):
    sid = "scen-" + uuid.uuid4().hex[:8]
    with pg.cursor() as c:
        c.execute("INSERT INTO public.scenarios (id, title, category, level, objective, context) "
                  "VALUES (%s, 'T', 'travel', 'B1', 'objective text', 'context text')", (sid,))
    assert one(pg, "SELECT status FROM public.scenarios WHERE id = %s", sid) == "REVIEW"

    def st(to, expected=None, actor="admin-1"):
        with pg.cursor() as c:
            c.execute(f"SELECT {SCEN_SIG.split('(')[0]}(%s, %s, %s, %s, %s::jsonb, %s)",
                      (sid, to, actor, "ok", json.dumps({"reviewed": True}), expected))
            return c.fetchone()[0]
    r = st("PUBLISHED", "REVIEW")
    assert r["status"] == "changed" and r["audit_id"]
    assert one(pg, "SELECT reviewed_by FROM public.scenarios WHERE id = %s", sid) == "admin-1"
    assert one(pg, "SELECT to_status FROM public.content_audit_log WHERE word_id = %s ORDER BY id DESC LIMIT 1",
               "scenario:" + sid) == "PUBLISHED"
    assert st("ARCHIVED", "REVIEW")["status"] == "conflict"
    assert st("PUBLISHED")["status"] == "unchanged"
    assert st("ARCHIVED")["status"] == "changed"
    assert st("ARCHIVED", None)["status"] == "unchanged"
    assert one(pg, "SELECT count(*) FROM public.content_audit_log WHERE word_id = %s", "scenario:" + sid) == 2
