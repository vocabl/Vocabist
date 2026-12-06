"""Helpers for tests/test_pg_new_word_allowance.py: a real PostgreSQL connection per
thread, and "API instance" processes.

Each instance is a separate OS process (multiprocessing, spawn) with its own database
connections, like two Render instances. In API mode it runs the real FastAPI routes
(/practice/start, /practice/answer) with progress rows and answer events stored in
PostgreSQL; only profile, XP and word content stay in process memory.
"""
from __future__ import annotations

import copy
import json
import os
import sys
import threading
from datetime import date, datetime
from decimal import Decimal
from typing import Optional

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)


def connect(dsn: str):
    import psycopg2
    conn = psycopg2.connect(dsn)
    conn.autocommit = True          # one statement = one transaction, as PostgREST RPC calls
    return conn


def call_start_new_word(conn, params: dict) -> dict:
    with conn.cursor() as c:
        c.execute("SELECT public.start_new_word(%s, %s, %s, %s, %s::jsonb, %s::jsonb, %s)", (
            params["p_user_id"], params["p_word_id"], params["p_learning_day"], params["p_daily_limit"],
            json.dumps(params["p_progress"]), json.dumps(params["p_answer_props"]), params["p_attempt_id"]))
        return c.fetchone()[0]


def call_record_answer(conn, p: dict) -> dict:
    with conn.cursor() as c:
        c.execute("SELECT public.record_answer(%s, %s, %s, %s, %s, %s, %s::jsonb, %s::jsonb, %s, %s)", (
            p["p_user_id"], p["p_word_id"], p["p_attempt_id"], p["p_learning_day"], p["p_daily_limit"],
            p["p_expected_times_seen"], json.dumps(p["p_progress"]), json.dumps(p["p_answer_props"]),
            p["p_xp_gain"], p["p_just_mastered"]))
        return c.fetchone()[0]


def call_named(conn, fn: str, params: dict, jsonb=()) -> dict:
    """SELECT public.<fn>(p_x => ..., ...) with JSON arguments cast to jsonb."""
    parts, vals = [], {}
    for k, v in params.items():
        if k in jsonb:
            parts.append(f"{k} => %({k})s::jsonb")
            vals[k] = json.dumps(v)
        else:
            parts.append(f"{k} => %({k})s")
            vals[k] = v
    with conn.cursor() as c:
        c.execute(f"SELECT public.{fn}({', '.join(parts)})", vals)
        return c.fetchone()[0]


def session_answer_once(conn, user_id, session_id, position, word_id, mode="meaning_mcq", correct=True,
                        limit=None, retries=60):
    """What the API does for one answer in a stored session (record_session_answer)."""
    from adaptive_learning import update_progress
    from db.supabase_repo import record_session_answer_params
    from psycopg2.extras import RealDictCursor
    from datetime import timezone
    aid = f"{session_id}:{position}"
    day = datetime.now(timezone.utc).date()
    for _ in range(retries):
        with conn.cursor(cursor_factory=RealDictCursor) as c:
            c.execute("SELECT * FROM public.user_word_progress WHERE user_id = %s AND word_id = %s", (user_id, word_id))
            r = c.fetchone()
        prev = {k: _plain(v) for k, v in r.items()} if r else None
        now = datetime.now(timezone.utc)
        upd = update_progress(prev, correct, 3000, {"cefr": "B1"}, now)
        doc = {"user_id": user_id, "word_id": word_id, **upd}
        if not prev:
            doc["created_at"] = now
        props = {"word_id": word_id, "correct": correct, "mode": mode, "attempt_id": aid, "session_id": session_id,
                 "local_date": str(day), "tz": "UTC", "new_word": prev is None}
        res = call_named(conn, "record_session_answer", record_session_answer_params(
            user_id, session_id, position, word_id, aid, day, limit, int(prev["times_seen"]) if prev else None,
            doc, props, 10 if correct else 2, False), jsonb=("p_progress", "p_answer_props"))
        if res["status"] != "stale":
            return res
    return {"status": "gave-up"}


def session_answer_worker(dsn, barrier, jobs, out):
    """Process entry: each job = one answer in a stored session, on its own connection."""
    results = [None] * len(jobs)

    def run(i, j):
        conn = connect(dsn)
        try:
            barrier.wait(timeout=60)
            results[i] = session_answer_once(conn, j["user_id"], j["session_id"], j["position"], j["word_id"],
                                             correct=j.get("correct", True))["status"]
        except Exception as e:
            results[i] = f"error:{type(e).__name__}:{e}"
        finally:
            conn.close()
    threads = [threading.Thread(target=run, args=(i, j)) for i, j in enumerate(jobs)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    out.put(results)


def device_worker(dsn, user_id, steps, out):
    """Process entry: one device (a fresh process: no local state at all) running the
    real routes step by step. Steps: {"op": "start", "params"}, {"op": "active"},
    {"op": "resume"}, {"op": "get"}, {"op": "answer", "n", "correct"}, {"op": "complete"},
    {"op": "abandon", "revision"}. Returns [(op, status_code, json)]."""
    try:
        server, TestClient = _api_client(dsn, user_id, True)
        c = TestClient(server.app)
        clock = {"tz": "Asia/Kolkata", "tz_offset": -330}
        sid, questions, nxt, log = None, [], None, []
        for st in steps:
            op = st["op"]
            if op == "start":
                r = c.post("/api/practice/start", params={**clock, **st["params"]})
                j = r.json()
                sid, questions, nxt = j.get("session_id"), j.get("questions") or [], j.get("next_position", 0)
            elif op in ("active", "resume", "get"):
                if op == "active":
                    r = c.get("/api/practice/sessions/active")
                elif op == "resume":
                    r = c.post(f"/api/practice/sessions/{st.get('sid', sid)}/resume")
                else:
                    r = c.get(f"/api/practice/sessions/{st.get('sid', sid)}")
                j = r.json()
                s = j.get("session") if isinstance(j, dict) else None
                if s:
                    sid, questions, nxt = s["session_id"], s.get("questions") or questions, s["next_position"]
            elif op == "answer":
                j, r = None, None
                for _ in range(st.get("n", 1)):
                    if nxt is None:
                        break
                    q = questions[nxt]
                    if q["mode"] == "sentence_usage":
                        r = c.post(f"/api/practice/sessions/{sid}/skip", json={"position": nxt})
                    else:
                        given = q.get("answer") if st.get("correct", True) and q.get("answer") else "definitely-wrong"
                        r = c.post("/api/practice/answer", json={
                            "word_id": q["word_id"], "mode": q["mode"], "answer": given, "response_time_ms": 3000,
                            "session_id": sid, "attempt_id": q["attempt_key"], **clock})
                    j = r.json()
                    if r.status_code != 200 or "session" not in j:
                        break
                    nxt = j["session"]["next_position"]          # the server decides what comes next
                log.append((op, r.status_code if r is not None else None, j))
                continue
            elif op == "complete":
                r = c.post("/api/practice/complete", json={"session_id": sid, "source": "list", "duration_ms": 1000, **clock})
                j = r.json()
            elif op == "abandon":
                r = c.post(f"/api/practice/sessions/{sid}/abandon", json={"expected_revision": st.get("revision")})
                j = r.json()
            log.append((op, r.status_code, j))
        out.put(log)
    except Exception as e:
        out.put([("error", 0, f"{type(e).__name__}:{e}")])


def call_complete_session(conn, p: dict) -> dict:
    with conn.cursor() as c:
        c.execute("SELECT public.complete_session(%s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb)", (
            p["p_user_id"], p["p_session_id"], p["p_learning_day"], p["p_counted"], p["p_answered"],
            p["p_correct"], p["p_duration_ms"], p["p_source"], json.dumps(p["p_result"])))
        return c.fetchone()[0]


def completion_worker(dsn, barrier, jobs, out):
    """Process entry: each job = one complete_session call on its own connection."""
    from db.supabase_repo import complete_session_params
    results = [None] * len(jobs)

    def run(i, j):
        conn = connect(dsn)
        try:
            p = complete_session_params(j["user_id"], j["session_id"], date.fromisoformat(j["day"]),
                                        j.get("counted", True), j.get("answered", 3), j.get("correct", 2),
                                        1000, "word", {"summary": {"answered": j.get("answered", 3)}})
            barrier.wait(timeout=60)
            r = call_complete_session(conn, p)
            res = r.get("result") or (r.get("prior") or {}).get("result") or {}
            results[i] = {"status": r["status"], "completed_at": res.get("completed_at"), "streak": res.get("streak")}
        except Exception as e:
            results[i] = {"status": f"error:{type(e).__name__}:{e}"}
        finally:
            conn.close()
    threads = [threading.Thread(target=run, args=(i, j)) for i, j in enumerate(jobs)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    out.put(results)


def complete_api_worker(dsn, barrier, user_id, bodies, out):
    """Process entry: one API instance (migration 013/014 mode) posting the given
    /practice/complete bodies at once, one thread each. Returns [(status_code, json)]."""
    try:
        server, TestClient = _api_client(dsn, user_id, True)
        res = [None] * len(bodies)

        def run(i, body):
            c = TestClient(server.app)
            barrier.wait(timeout=60)
            r = c.post("/api/practice/complete", json=copy.deepcopy(body))
            res[i] = (r.status_code, r.json())
        threads = [threading.Thread(target=run, args=(i, b)) for i, b in enumerate(bodies)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        out.put(res)
    except Exception as e:
        out.put([(0, f"error:{type(e).__name__}:{e}")])


def call_daily_plan(conn, p: dict) -> dict:
    with conn.cursor() as c:
        c.execute("SELECT public.get_or_create_daily_plan(%s, %s, %s::jsonb)",
                  (p["p_user_id"], p["p_plan_date"], json.dumps(p["p_plan"])))
        return c.fetchone()[0]


def answer_once(conn, user_id, word_id, attempt_id, day, correct=True, limit=None, retries=60):
    """What the API does for one answer (server._record_answer_atomic): read the row,
    compute the update with the real engine, record it; recompute on 'stale'."""
    from adaptive_learning import update_progress
    from db.supabase_repo import record_answer_params
    from psycopg2.extras import RealDictCursor
    from datetime import timezone
    for _ in range(retries):
        with conn.cursor(cursor_factory=RealDictCursor) as c:
            c.execute("SELECT * FROM public.user_word_progress WHERE user_id = %s AND word_id = %s", (user_id, word_id))
            r = c.fetchone()
        prev = {k: _plain(v) for k, v in r.items()} if r else None
        now = datetime.now(timezone.utc)
        upd = update_progress(prev, correct, 3000, {"cefr": "B1"}, now)
        doc = {"user_id": user_id, "word_id": word_id, **upd}
        if not prev:
            doc["created_at"] = now
        props = {"word_id": word_id, "correct": correct, "mode": "meaning_mcq", "attempt_id": attempt_id,
                 "local_date": str(day), "tz": "UTC", "new_word": prev is None}
        res = call_record_answer(conn, record_answer_params(
            user_id, word_id, attempt_id, day, limit, int(prev["times_seen"]) if prev else None, doc, props,
            10 if correct else 2, False))
        if res["status"] != "stale":
            return res
    return {"status": "gave-up"}


def answer_worker(dsn, barrier, jobs, out):
    """Process entry: each job = one answer (answer_once) on its own connection."""
    results = [None] * len(jobs)

    def run(i, job):
        conn = connect(dsn)
        try:
            barrier.wait(timeout=60)
            results[i] = answer_once(conn, job["user_id"], job["word_id"], job.get("attempt_id"),
                                     date.fromisoformat(job["day"]), job.get("correct", True), job.get("limit"))["status"]
        except Exception as e:
            results[i] = f"error:{type(e).__name__}:{e}"
        finally:
            conn.close()
    threads = [threading.Thread(target=run, args=(i, j)) for i, j in enumerate(jobs)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    out.put(results)


def plan_worker(dsn, barrier, jobs, out):
    """Process entry: each job = one get_or_create_daily_plan call on its own connection."""
    results = [None] * len(jobs)

    def run(i, job):
        conn = connect(dsn)
        try:
            barrier.wait(timeout=60)
            r = call_daily_plan(conn, {"p_user_id": job["user_id"], "p_plan_date": job["day"], "p_plan": job["plan"]})
            results[i] = {"status": r["status"], "plan_id": r["plan_id"], "plan": r["plan"]}
        except Exception as e:
            results[i] = {"status": f"error:{type(e).__name__}:{e}"}
        finally:
            conn.close()
    threads = [threading.Thread(target=run, args=(i, j)) for i, j in enumerate(jobs)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    out.put(results)


def sql_params(user_id, word_id, day, limit, attempt_id=None, now=None, props=None) -> dict:
    """The arguments the API sends (db.supabase_repo.start_new_word_params), with a real
    first-answer progress row from the adaptive engine."""
    from adaptive_learning import update_progress
    from db.supabase_repo import start_new_word_params
    from datetime import timezone
    now = now or datetime.now(timezone.utc)
    upd = update_progress(None, True, 3000, {"cefr": "B1"}, now)
    doc = {"user_id": user_id, "word_id": word_id, **upd, "created_at": now}
    answer = {"word_id": word_id, "correct": True, "mode": "meaning_mcq", "session_id": None,
              "attempt_id": attempt_id, "local_date": str(day), "tz": "UTC", "new_word": True, **(props or {})}
    return start_new_word_params(user_id, word_id, day, limit, doc, answer, attempt_id)


def sql_worker(dsn, barrier, jobs, out):
    """Process entry: one connection per job thread; all threads start together."""
    results = [None] * len(jobs)

    def run(i, job):
        conn = connect(dsn)
        try:
            p = sql_params(job["user_id"], job["word_id"], date.fromisoformat(job["day"]), job["limit"],
                           job.get("attempt_id"))
            barrier.wait(timeout=60)
            results[i] = call_start_new_word(conn, p)["status"]
        except Exception as e:  # report, the test decides
            results[i] = f"error:{type(e).__name__}:{e}"
        finally:
            conn.close()

    threads = [threading.Thread(target=run, args=(i, j)) for i, j in enumerate(jobs)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    out.put(results)


# ---------------------------------------------------------------------------- API instance

def _plain(v):
    if isinstance(v, Decimal):
        return float(v)
    if isinstance(v, list):
        return [_plain(x) for x in v]
    return v


def make_pg_repo(dsn: str, atomic_answers: bool = False, sessions: Optional[bool] = None):
    """FakeRepo (words and profile in memory) whose progress rows, answer events and
    daily plans live in PostgreSQL. atomic_answers=False: public.start_new_word for new
    words (migration 012). True: public.record_answer and get_or_create_daily_plan for
    everything, like SupabaseRepository (migration 013)."""
    from psycopg2.extras import RealDictCursor
    from test_practice_flow import FakeRepo
    from db.supabase_repo import start_new_word_params

    local = threading.local()

    def conn():
        c = getattr(local, "conn", None)
        if c is None or c.closed:
            c = local.conn = connect(dsn)
        return c

    def rows(sql, args):
        with conn().cursor(cursor_factory=RealDictCursor) as c:
            c.execute(sql, args)
            return [{k: _plain(v) for k, v in r.items()} for r in c.fetchall()]

    class PgRepo(FakeRepo):
        ATOMIC_NEW_WORDS = True
        ATOMIC_ANSWERS = atomic_answers
        ATOMIC_PLANS = atomic_answers
        ATOMIC_COMPLETION = atomic_answers
        ATOMIC_SESSIONS = atomic_answers if sessions is None else sessions

        def __init__(self, user_id):
            super().__init__()
            self.user_id = user_id
            self.profile["user_id"] = user_id

        async def get_word_progress(self, uid, wid):
            r = rows("SELECT * FROM public.user_word_progress WHERE user_id = %s AND word_id = %s", (uid, wid))
            return r[0] if r else None

        async def get_all_progress(self, uid):
            return rows("SELECT * FROM public.user_word_progress WHERE user_id = %s", (uid,))

        async def find_progress_by_words(self, uid, ids):
            return rows("SELECT * FROM public.user_word_progress WHERE user_id = %s AND word_id = ANY(%s)",
                        (uid, list(ids)))

        async def get_progress_by_statuses(self, uid, statuses):
            return rows("SELECT * FROM public.user_word_progress WHERE user_id = %s AND status = ANY(%s)",
                        (uid, list(statuses)))

        async def upsert_word_progress(self, uid, wid, doc):
            from db.supabase_repo import _serialize_doc
            d = _serialize_doc({k: v for k, v in doc.items() if k != "id"})
            with conn().cursor() as c:
                c.execute("""
                    UPDATE public.user_word_progress p SET
                      status = r.status, mastery_score = r.mastery_score, confidence_score = r.confidence_score,
                      difficulty = r.difficulty, times_seen = r.times_seen, times_correct = r.times_correct,
                      times_wrong = r.times_wrong, consecutive_correct = r.consecutive_correct,
                      review_interval = r.review_interval, last_reviewed_at = r.last_reviewed_at,
                      next_review_at = r.next_review_at, average_response_time = r.average_response_time,
                      recent_results = r.recent_results, last_reason_codes = r.last_reason_codes
                    FROM jsonb_populate_record(NULL::public.user_word_progress, %s::jsonb) r
                    WHERE p.user_id = %s AND p.word_id = %s""", (json.dumps(d), uid, wid))
                if c.rowcount != 1:
                    raise RuntimeError("upsert of a missing progress row")

        async def start_new_word(self, uid, wid, day, limit, doc, props, aid):
            return call_start_new_word(conn(), start_new_word_params(uid, wid, day, limit, doc, props, aid))

        async def record_answer(self, uid, wid, aid, day, limit, expected, doc, props, xp, mastered):
            from db.supabase_repo import record_answer_params
            return call_record_answer(conn(), record_answer_params(uid, wid, aid, day, limit, expected, doc,
                                                                   props, xp, mastered))

        async def complete_session(self, uid, sid, day, counted, answered, correct, dur, source, result):
            from db.supabase_repo import complete_session_params
            return call_complete_session(conn(), complete_session_params(
                uid, sid, day, counted, answered, correct, dur, source, result))

        # ---- migration 015 ----
        async def create_learning_session(self, uid, sid, key, source, ref, mode, plan_date, day, tzl, questions):
            from db.supabase_repo import create_learning_session_params
            return call_named(conn(), "create_learning_session", create_learning_session_params(
                uid, sid, key, source, ref, mode, plan_date, day, tzl, questions), jsonb=("p_questions",))

        async def record_session_answer(self, uid, sid, pos, wid, aid, day, limit, expected, doc, props, xp, mastered):
            from db.supabase_repo import record_session_answer_params
            return call_named(conn(), "record_session_answer", record_session_answer_params(
                uid, sid, pos, wid, aid, day, limit, expected, doc, props, xp, mastered),
                jsonb=("p_progress", "p_answer_props"))

        async def skip_session_item(self, uid, sid, pos):
            return call_named(conn(), "skip_session_item", {"p_user_id": uid, "p_session_id": sid, "p_position": pos})

        async def abandon_learning_session(self, uid, sid, rev):
            return call_named(conn(), "abandon_learning_session",
                              {"p_user_id": uid, "p_session_id": sid, "p_expected_revision": rev})

        async def complete_learning_session(self, uid, sid, day, counted, answered, correct, dur, source, result):
            from db.supabase_repo import complete_session_params
            return call_named(conn(), "complete_learning_session", complete_session_params(
                uid, sid, day, counted, answered, correct, dur, source, result), jsonb=("p_result",))

        async def touch_learning_session(self, uid, sid):
            return call_named(conn(), "touch_learning_session", {"p_user_id": uid, "p_session_id": sid})

        async def get_learning_session(self, uid, sid):
            r = rows("SELECT * FROM public.learning_sessions WHERE user_id = %s AND session_id = %s", (uid, sid))
            return r[0] if r else None

        async def find_learning_session_by_request(self, uid, key):
            r = rows("SELECT * FROM public.learning_sessions WHERE user_id = %s AND idempotency_key = %s", (uid, key))
            return r[0] if r else None

        async def get_active_learning_session(self, uid):
            r = rows("SELECT * FROM public.learning_sessions WHERE user_id = %s AND status = 'active' "
                     "AND answered_count >= 1 ORDER BY last_activity_at DESC LIMIT 1", (uid,))
            return r[0] if r else None

        async def get_or_create_daily_plan(self, uid, day, plan):
            from db.supabase_repo import daily_plan_params
            return call_daily_plan(conn(), daily_plan_params(uid, day, plan))

        async def log_event(self, uid, event, props):
            if event in ("answer_submitted", "daily_plan_created"):
                with conn().cursor() as c:
                    c.execute("INSERT INTO public.analytics_events (user_id, event, props) VALUES (%s, %s, %s::jsonb)",
                              (uid, event, json.dumps(props, default=str)))
            else:
                await super().log_event(uid, event, props)

        async def get_answer_events_since(self, uid, since):
            return rows("SELECT props, created_at FROM public.analytics_events WHERE user_id = %s "
                        "AND event = 'answer_submitted' AND created_at >= %s", (uid, since))

        async def get_events_since(self, uid, event, since):
            if event in ("answer_submitted", "daily_plan_created"):
                return rows("SELECT id, props, created_at FROM public.analytics_events WHERE user_id = %s "
                            "AND event = %s AND created_at >= %s", (uid, event, since))
            return await super().get_events_since(uid, event, since)

    return PgRepo


def _api_client(dsn, user_id, atomic_answers):
    from fastapi.testclient import TestClient
    import server
    from test_practice_flow import USER
    server.repo = make_pg_repo(dsn, atomic_answers)(user_id)
    server.app.dependency_overrides[server.get_current_user] = lambda: {**USER, "user_id": user_id}
    return server, TestClient


def answer_bodies_worker(dsn, barrier, user_id, bodies, out):
    """Process entry: one API instance (migration 013 mode) submitting the given answer
    bodies at once, one thread each. Returns [(status_code, json)]."""
    try:
        server, TestClient = _api_client(dsn, user_id, True)
        res = [None] * len(bodies)

        def run(i, body):
            c = TestClient(server.app)
            barrier.wait(timeout=60)
            r = c.post("/api/practice/answer", json=copy.deepcopy(body))
            res[i] = (r.status_code, r.json())
        threads = [threading.Thread(target=run, args=(i, b)) for i, b in enumerate(bodies)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        out.put(res)
    except Exception as e:
        out.put([(0, f"error:{type(e).__name__}:{e}")])


def plan_api_worker(dsn, barrier, user_id, clocks, out):
    """Process entry: one API instance (migration 013 mode) requesting /plan/today at
    once from one thread per clock. Returns [(status_code, plan_id, date, activities)]."""
    try:
        server, TestClient = _api_client(dsn, user_id, True)
        res = [None] * len(clocks)

        def run(i, clock):
            c = TestClient(server.app)
            barrier.wait(timeout=60)
            r = c.get("/api/plan/today", params=clock)
            j = r.json()
            res[i] = (r.status_code, j.get("plan_id"), j.get("date"), j.get("activities"))
        threads = [threading.Thread(target=run, args=(i, k)) for i, k in enumerate(clocks)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        out.put(res)
    except Exception as e:
        out.put([(0, f"error:{type(e).__name__}:{e}", None, None)])


def api_worker(dsn, barrier, user_id, word_ids, tz, out):
    """Process entry: one API instance. Starts one session per word, then answers all of
    them at once from separate threads (each with its own TestClient and connection)."""
    try:
        from fastapi.testclient import TestClient
        import server
        from test_practice_flow import USER

        repo = make_pg_repo(dsn)(user_id)
        server.repo = repo
        server.app.dependency_overrides[server.get_current_user] = lambda: {**USER, "user_id": user_id}
        clock = {"tz": tz}
        client = TestClient(server.app)          # no lifespan: nothing else is contacted
        bodies = []
        for wid in word_ids:
            s = client.post("/api/practice/start", params={"source": "word", "ref": wid, **clock}).json()
            qs = [q for q in s.get("questions", []) if q["mode"] != "sentence_usage"]
            if not qs:
                bodies.append(None)
                continue
            q = qs[0]
            bodies.append({"word_id": q["word_id"], "mode": q["mode"], "answer": q["answer"],
                           "response_time_ms": 3000, "session_id": s["session_id"],
                           "attempt_id": q["attempt_key"], **clock})
        codes = [None] * len(bodies)

        def run(i, body):
            c = TestClient(server.app)
            barrier.wait(timeout=60)
            if body is None:
                codes[i] = "no-question"
                return
            codes[i] = c.post("/api/practice/answer", json=copy.deepcopy(body)).status_code

        threads = [threading.Thread(target=run, args=(i, b)) for i, b in enumerate(bodies)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        out.put(codes)
    except Exception as e:
        out.put([f"error:{type(e).__name__}:{e}"])


def entitlement_worker(dsn, barrier, jobs, out):
    """Process entry: each job = one apply_provider_entitlement call (migration 016)."""
    from datetime import timedelta, timezone
    results = [None] * len(jobs)

    def run(i, j):
        conn = connect(dsn)
        try:
            barrier.wait(timeout=60)
            with conn.cursor() as c:
                c.execute("SELECT public.apply_provider_entitlement(%s, 'revenuecat', %s, 'RENEWAL', TRUE, %s, 'p')",
                          (j["user_id"], j["event_id"], datetime.now(timezone.utc) + timedelta(days=j["days"])))
                results[i] = c.fetchone()[0]["status"]
        except Exception as e:
            results[i] = f"error:{type(e).__name__}:{e}"
        finally:
            conn.close()
    threads = [threading.Thread(target=run, args=(i, j)) for i, j in enumerate(jobs)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    out.put(results)
