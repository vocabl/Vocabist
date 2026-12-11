"""Proposed migrations 027 (durable generation jobs) and 028 (word key repair backups)
against REAL PostgreSQL, plus the generation engine end to end on the real `words` table.

Real: PostgreSQL 16 (CI service), the migration SQL and its functions, the words table
with its unique canonical_key index, concurrent connections from several threads (each
thread = one "API instance" with its own connection and event loop), the job store code
(generation_job_store.CasJobStore), the engine and content ingestion.
Mocked: only the AI model (scripted generate functions).
Runs only in CI (VOCABIST_PG_TEST_DSN)."""
import asyncio
import os
import sys
import threading
import time
import unicodedata
import uuid

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "tools"))

from test_pg_new_word_allowance import DSN, _safe_dsn, one  # noqa: E402

pytestmark = pytest.mark.skipif(not DSN, reason="VOCABIST_PG_TEST_DSN not set (PostgreSQL tests run in CI)")
MIG = os.path.join(os.path.dirname(HERE), "migrations", "proposed")
M027 = os.path.join(MIG, "027_ai_generation_jobs.sql")
M027_RB = os.path.join(MIG, "027_ai_generation_jobs_rollback.sql")
M028 = os.path.join(MIG, "028_word_key_repairs.sql")
M028_RB = os.path.join(MIG, "028_word_key_repairs_rollback.sql")
FUNCS = ["ai_job_create(jsonb)", "ai_job_cas(text,bigint,jsonb)", "ai_job_get(text)", "ai_job_status(text)",
         "ai_job_list(integer,boolean)", "ai_job_import(jsonb)"]


def _connect():
    from pg_allowance_worker import connect
    return connect(_safe_dsn())


def _exec(conn, sql, *args):
    with conn.cursor() as c:
        c.execute(sql, args or None)
        return c.fetchall() if c.description else None


@pytest.fixture(scope="module")
def pg():
    conn = _connect()
    for f in (M027, M027, M028, M028):                       # each twice: idempotent
        with conn.cursor() as c:
            c.execute(open(f).read())
    yield conn
    conn.close()


# --------------------------------------------------------------------------- #
# Backends over psycopg2 (one connection per "instance")
# --------------------------------------------------------------------------- #
class PgJobBackend:
    """The generation_job_store backend contract, calling migration 027's SQL functions
    (the Supabase adapter calls the same functions over PostgREST RPC)."""

    def __init__(self):
        self.conn = _connect()
        self.lock = threading.Lock()

    def _q(self, sql, args):
        import psycopg2
        from generation_job_store import DuplicateActive
        with self.lock, self.conn.cursor() as c:
            try:
                c.execute(sql, args)
            except psycopg2.errors.UniqueViolation as e:
                if "one_active_per_settings" in (e.diag.constraint_name or ""):
                    raise DuplicateActive()
                raise
            return c.fetchall() if c.description else None

    async def _a(self, sql, *args):
        return await asyncio.to_thread(self._q, sql, args)

    async def get(self, job_id):
        rows = await self._a("SELECT o_job, o_version FROM public.ai_job_get(%s)", job_id)
        return (rows[0][0], rows[0][1]) if rows else None

    async def get_status(self, job_id):
        rows = await self._a("SELECT o_status, o_worker_id, o_version FROM public.ai_job_status(%s)", job_id)
        return {"status": rows[0][0], "worker_id": rows[0][1], "version": rows[0][2]} if rows else None

    async def cas(self, job_id, version, job):
        from psycopg2.extras import Json
        rows = await self._a("SELECT o_job, o_version FROM public.ai_job_cas(%s, %s, %s)", job_id, version, Json(job))
        return (rows[0][0], rows[0][1]) if rows else None

    async def create(self, job):
        from psycopg2.extras import Json
        r = (await self._a("SELECT o_job, o_version, o_created FROM public.ai_job_create(%s)", Json(job)))[0]
        return r[0], r[1], r[2]

    async def list(self, limit, active_only):
        rows = await self._a("SELECT o_job FROM public.ai_job_list(%s, %s)", limit, active_only)
        return [r[0] for r in rows]

    async def import_record(self, job):
        from psycopg2.extras import Json
        return (await self._a("SELECT public.ai_job_import(%s)", Json(job)))[0][0]

    def close(self):
        self.conn.close()


class PgWordsRepo:
    """The repository methods the generation engine uses, on the real words table."""

    PAGE = 700                                              # several keyset pages for 2,500+ words

    def __init__(self, crash_after=None, after_lookup=None):
        self.conn = _connect()
        self.lock = threading.Lock()
        self.crash_after = crash_after
        self.after_lookup = after_lookup
        self.inserts = 0
        with self.conn.cursor() as c:
            c.execute("SELECT column_name, data_type, udt_name FROM information_schema.columns "
                      "WHERE table_schema = 'public' AND table_name = 'words'")
            self.cols = {r[0]: (r[1], r[2]) for r in c.fetchall()}

    def _q(self, sql, args=None):
        with self.lock, self.conn.cursor() as c:
            c.execute(sql, args)
            return c.fetchall() if c.description else None

    async def load_words_lexical_index(self):
        out, last = [], None
        while True:
            rows = await asyncio.to_thread(
                self._q, "SELECT id, headword, part_of_speech, cefr FROM public.words "
                         + ("WHERE id > %s " if last is not None else "") + "ORDER BY id LIMIT %s",
                ((last, self.PAGE) if last is not None else (self.PAGE,)))
            if not rows:
                return out
            out.extend({"id": r[0], "headword": r[1], "part_of_speech": r[2], "cefr": r[3]} for r in rows)
            last = rows[-1][0]

    async def load_all_words_minimal(self):
        return [{"id": r["id"], "headword": r["headword"]} for r in await self.load_words_lexical_index()]

    async def get_exam_slugs(self):
        return {r[0] for r in await asyncio.to_thread(self._q, "SELECT slug FROM public.exams")}

    async def get_topics(self):
        return [{"slug": r[0]} for r in await asyncio.to_thread(self._q, "SELECT slug FROM public.topics")]

    async def find_words_by_ids(self, ids):
        rows = await asyncio.to_thread(
            self._q, "SELECT id, headword, part_of_speech, cefr, provenance, status, created_at::text "
                     "FROM public.words WHERE id = ANY(%s)", (list(ids),))
        out = [{"id": r[0], "headword": r[1], "part_of_speech": r[2], "cefr": r[3], "provenance": r[4],
                "status": r[5], "created_at": r[6]} for r in rows]        # timestamptz as PostgreSQL text
        if self.after_lookup:
            self.after_lookup(ids)
        return out

    def _adapt(self, doc):
        import json as _json
        from psycopg2.extras import Json
        cols, vals = [], []
        for k, v in doc.items():
            if k not in self.cols:
                continue
            dtype, udt = self.cols[k]
            if udt == "jsonb" or udt == "json":
                v = Json(v)
            elif dtype == "ARRAY" and v is not None:
                v = [x if isinstance(x, str) else _json.dumps(x, ensure_ascii=False) for x in (v or [])]
            cols.append(k)
            vals.append(v)
        return cols, vals

    async def insert_word_if_absent(self, wid, doc):
        import psycopg2
        cols, vals = self._adapt({**doc, "id": wid})

        def op():
            with self.lock, self.conn.cursor() as c:
                try:
                    c.execute(f"INSERT INTO public.words ({', '.join(cols)}) VALUES ({', '.join(['%s'] * len(cols))})",
                              vals)
                    return True
                except psycopg2.errors.UniqueViolation:
                    return False
        ok = await asyncio.to_thread(op)
        if ok:
            self.inserts += 1
            if self.crash_after is not None and self.inserts >= self.crash_after:
                raise Crash("process killed")
        return ok

    async def find_words_with_relation_headword(self, key):
        return []

    async def update_word(self, wid, updates):
        return None

    def close(self):
        self.conn.close()


class Crash(BaseException):
    pass


def _entry(hw, pos="noun", cefr="A1", valid=True):
    e = {"headword": hw, "part_of_speech": pos, "cefr": cefr, "example": f"I saw the {hw} today."}
    if valid:
        e["simple_definition"] = f"a thing called {hw}"
    return e


def _tag():
    """Letters only: digits would split words like 'résumé' into several tokens."""
    return uuid.uuid4().hex[:6].translate(str.maketrans("0123456789", "ghijklmnop"))


def _words(prefix, n):
    alpha = "bcdfghjklmnpqrtvwxz"
    out = []
    for i in range(n):
        s, k = "", i
        for _ in range(4):
            k, r = divmod(k, len(alpha))
            s = alpha[r] + s
        out.append(f"{prefix}{s}on")
    return out


class Gen:
    """Scripted model: `count` new words each call (optionally mixed with given repeats)."""

    def __init__(self, prefix, repeats=(), share_new=1.0):
        self.pool = _words(prefix, 4000)
        self.i = 0
        self.repeats, self.share = list(repeats), share_new
        self.r = 0
        self.calls = 0

    async def __call__(self, count, avoid, params, job):
        self.calls += 1
        k = max(1, round(count * self.share))
        out = [_entry(w) for w in self.pool[self.i:self.i + k]]
        self.i += k
        rep = self.repeats[self.r:self.r + (count - k)]          # different existing words each batch
        self.r += len(rep)
        out += [_entry(w) for w in rep]
        return {"entries": out, "raw_count": len(out), "model_key": "nemotron-lightning", "provider": "nvidia",
                "calls": [{"model": "nemotron-lightning", "ok": True, "reason": None,
                           "usage": {"prompt": 900, "completion": 100 * len(out), "total": 900 + 100 * len(out),
                                     "estimated": False}}]}


def _new_job(store, requested, sig=None, **extra):
    import vocab_generation as vg
    job = vg.new_job_record("job_" + uuid.uuid4().hex[:12], {"count": requested, "cefr": "A1", "part_of_speech": "noun"},
                            "admin-pg", time.time(), signature=sig or ("sig-" + _tag()))
    job.update(extra)
    saved, created = asyncio.run(store.create(job))
    assert created
    return saved


def _engine(store, repo, gen, worker_id=None, clock=time.time, cfg=None):
    import vocab_generation as vg

    async def no_sleep(s):
        return None
    return vg.GenerationEngine(store=store, repo=repo, generate_fn=gen, config=cfg or vg.GenerationConfig(),
                               sleep=no_sleep, clock=clock, worker_id=worker_id)


def _store():
    import generation_job_store as gjs
    b = PgJobBackend()
    return gjs.CasJobStore(b, name="database"), b


# --------------------------------------------------------------------------- #
# Schema, privileges, RPC contract
# --------------------------------------------------------------------------- #
def test_tables_are_server_only(pg):
    for t in ("ai_generation_jobs", "word_key_repairs"):
        assert one(pg, "SELECT relrowsecurity FROM pg_class WHERE oid = %s::regclass", f"public.{t}") is True
        assert one(pg, "SELECT count(*) FROM pg_policies WHERE tablename = %s", t) == 0
        for role in ("anon", "authenticated"):
            for priv in ("SELECT", "INSERT", "UPDATE", "DELETE"):
                assert one(pg, "SELECT has_table_privilege(%s, %s, %s)", role, f"public.{t}", priv) is False
        assert one(pg, "SELECT has_table_privilege('service_role', %s, 'SELECT')", f"public.{t}") is True
    assert one(pg, "SELECT has_table_privilege('service_role', 'public.ai_generation_jobs', 'DELETE')") is False
    for f in FUNCS:
        for role in ("anon", "authenticated"):
            assert one(pg, "SELECT has_function_privilege(%s, %s, 'EXECUTE')", role, f"public.{f}") is False, (f, role)
        assert one(pg, "SELECT has_function_privilege('service_role', %s, 'EXECUTE')", f"public.{f}") is True
        assert one(pg, "SELECT prosecdef FROM pg_proc WHERE oid = %s::regprocedure", f"public.{f}") is False
        assert "search_path=public, pg_temp" in str(one(
            pg, "SELECT proconfig FROM pg_proc WHERE oid = %s::regprocedure", f"public.{f}"))


def test_supabase_adapter_rpc_parameters_match_the_functions(pg):
    """The Supabase repository's ai_job_* calls (recorded, not sent) use exactly the
    parameter names of migration 027's functions."""
    from db.supabase_repo import SupabaseRepository
    calls = []

    class Call:
        def __init__(self, data):
            self.data = data

        async def execute(self):
            return type("R", (), {"data": self.data})()

    class Client:
        def rpc(self, name, params):
            calls.append((name, dict(params)))
            return Call([])

    repo = SupabaseRepository.__new__(SupabaseRepository)
    repo._sb = Client()

    async def drive():
        for coro in (repo.ai_job_get("j"), repo.ai_job_status("j"), repo.ai_job_cas("j", 1, {"id": "j"}),
                     repo.ai_job_list(5, True), repo.ai_job_import({"id": "j"}), repo.ai_job_create({"id": "j"})):
            try:
                await coro
            except Exception:
                pass
    asyncio.run(drive())
    assert {n for n, _ in calls} == {"ai_job_get", "ai_job_status", "ai_job_cas", "ai_job_list", "ai_job_import",
                                     "ai_job_create"}
    for name, params in calls:
        argnames = one(pg, "SELECT proargnames FROM pg_proc WHERE proname = %s AND pronamespace = "
                           "'public'::regnamespace", name)
        inputs = {a for a in argnames if a.startswith("p_")}
        assert set(params) == inputs, (name, params, argnames)


def test_database_enforces_job_invariants(pg):
    import psycopg2
    store, b = _store()
    try:
        j = _new_job(store, 5, sig="sig-inv-" + _tag())
        same = dict(j, id="job_" + uuid.uuid4().hex[:12])
        import generation_job_store as gjs
        with pytest.raises(gjs.DuplicateActive):                          # one active job per settings
            asyncio.run(b.create(same))
        # idempotency key: the second create returns the first job
        k = dict(j, id="job_" + uuid.uuid4().hex[:12], settings_signature="sig-idem-" + _tag(), idempotency_key="k-" + _tag())
        first = asyncio.run(b.create(k))
        second = asyncio.run(b.create(dict(k, id="job_" + uuid.uuid4().hex[:12])))
        assert first[2] is True and second[2] is False and second[0]["id"] == k["id"]
        # stale version loses; overshoot and RUNNING-without-worker are refused by the database
        cur, v = asyncio.run(b.get(j["id"]))
        assert asyncio.run(b.cas(j["id"], v, dict(cur, valid_count=1)))[1] == v + 1
        assert asyncio.run(b.cas(j["id"], v, dict(cur, valid_count=2))) is None
        cur, v = asyncio.run(b.get(j["id"]))
        with pytest.raises(psycopg2.errors.CheckViolation):
            asyncio.run(b.cas(j["id"], v, dict(cur, valid_count=6)))
        with pytest.raises(psycopg2.errors.CheckViolation):
            asyncio.run(b.cas(j["id"], v, dict(cur, status="RUNNING", worker_id=None)))
        # COMPLETED never changes status again
        assert asyncio.run(b.cas(j["id"], v, dict(cur, status="COMPLETED", valid_count=5)))
        cur, v = asyncio.run(b.get(j["id"]))
        assert asyncio.run(b.cas(j["id"], v, dict(cur, status="PARTIAL"))) is None
        assert one(pg, "SELECT status FROM public.ai_generation_jobs WHERE id = %s", j["id"]) == "COMPLETED"
        # the list hides the in-job dedupe memory
        listed = [x for x in asyncio.run(b.list(1000, False)) if x["id"] == j["id"]][0]
        assert "seen_keys" not in listed and "seen_count" in listed
    finally:
        b.close()


# --------------------------------------------------------------------------- #
# Concurrency across "instances" (threads with their own connections and loops)
# --------------------------------------------------------------------------- #
def _in_threads(fns):
    out, errs = [None] * len(fns), []
    barrier = threading.Barrier(len(fns))

    def wrap(i, f):
        try:
            barrier.wait()
            out[i] = f()
        except BaseException as e:  # noqa: BLE001
            errs.append(e)
    ts = [threading.Thread(target=wrap, args=(i, f)) for i, f in enumerate(fns)]
    for t in ts:
        t.start()
    for t in ts:
        t.join(120)
    assert not errs, errs
    return out


def test_parallel_compare_and_swap_never_loses_an_update(pg):
    import generation_job_store as gjs
    store0, b0 = _store()
    j = _new_job(store0, 1000)
    b0.close()

    def worker():
        b = PgJobBackend()
        s = gjs.CasJobStore(b, max_attempts=10_000)

        def inc(x):
            x["valid_count"] = int(x["valid_count"]) + 1
            return x
        try:
            for _ in range(60):
                asyncio.run(s.mutate(j["id"], inc))
        finally:
            b.close()

    _in_threads([worker] * 4)
    assert one(pg, "SELECT valid_count FROM public.ai_generation_jobs WHERE id = %s", j["id"]) == 240
    assert one(pg, "SELECT (job->>'valid_count')::int FROM public.ai_generation_jobs WHERE id = %s", j["id"]) == 240


def test_two_instances_run_a_job_exactly_once(pg):
    store0, b0 = _store()
    j = _new_job(store0, 40)
    b0.close()
    tag = "p" + _tag()[:3]

    def instance(prefix):
        import generation_job_store as gjs
        b, repo = PgJobBackend(), PgWordsRepo()
        try:
            res = asyncio.run(_engine(gjs.CasJobStore(b), repo, Gen(prefix)).run(j["id"]))
            return None if res is None else res["status"]
        finally:
            b.close()
            repo.close()

    results = _in_threads([lambda: instance(tag + "a"), lambda: instance(tag + "b")])
    assert sorted(r for r in results if r) == ["COMPLETED"]
    assert one(pg, "SELECT valid_count FROM public.ai_generation_jobs WHERE id = %s", j["id"]) == 40
    assert one(pg, "SELECT (job->>'claim_count')::int FROM public.ai_generation_jobs WHERE id = %s", j["id"]) == 1
    assert one(pg, "SELECT count(*) FROM public.words WHERE id LIKE %s AND provenance = 'AI_GENERATED' "
                   "AND status = 'REVIEW'", tag + "%") == 40


def test_lease_expiry_takeover_and_the_stale_worker_cannot_write(pg):
    import vocab_generation as vg
    store, b = _store()
    try:
        j = _new_job(store, 10)
        t0 = time.time()
        claimed = asyncio.run(store.mutate(j["id"], lambda x: vg.try_claim(x, "w_old", t0, 900)))
        assert claimed["worker_id"] == "w_old"
        lease = one(pg, "SELECT extract(epoch FROM lease_expires_at) FROM public.ai_generation_jobs WHERE id = %s", j["id"])
        assert abs(float(lease) - (t0 + 900)) < 1
        # a second instance before expiry is refused; after expiry it takes over and completes
        repo = PgWordsRepo()
        assert asyncio.run(_engine(store, repo, Gen("lx" + _tag()[:3]), worker_id="w_new",
                                   clock=lambda: t0 + 10).run(j["id"])) is None
        done = asyncio.run(_engine(store, repo, Gen("ly" + _tag()[:3]), worker_id="w_new",
                                   clock=lambda: t0 + 1000).run(j["id"]))
        repo.close()
        assert done["status"] == "COMPLETED" and done["recoveries"] == 1
        # the old worker's guarded write is refused
        old = _engine(store, None, None, worker_id="w_old", clock=lambda: t0 + 1001)
        assert asyncio.run(old._write(j["id"], lambda x: x.update({"valid_count": 0}))) is None
        assert one(pg, "SELECT valid_count FROM public.ai_generation_jobs WHERE id = %s", j["id"]) == 10
    finally:
        b.close()


def test_restart_recovery_adopts_words_saved_before_the_crash(pg):
    """The process dies after writing words but before recording them; after the lease
    expires a new instance adopts them (real timestamptz text from PostgreSQL)."""
    store, b = _store()
    try:
        j = _new_job(store, 30)
        tag = "rc" + _tag()[:3]
        repo = PgWordsRepo(crash_after=13)
        t0 = time.time()
        with pytest.raises(Crash):
            asyncio.run(_engine(store, repo, Gen(tag), worker_id="w_dead", clock=lambda: t0).run(j["id"]))
        repo.close()
        assert one(pg, "SELECT status FROM public.ai_generation_jobs WHERE id = %s", j["id"]) == "RUNNING"
        repo2 = PgWordsRepo()
        done = asyncio.run(_engine(store, repo2, Gen(tag + "z"), worker_id="w_new",
                                   clock=lambda: t0 + 1000).run(j["id"]))
        repo2.close()
        assert done["status"] == "COMPLETED" and done["valid_count"] == 30
        assert any("recovered 13 word(s)" in line for line in done["log"])
        n = one(pg, "SELECT count(*) FROM public.words WHERE id = ANY(%s)", done["word_ids"])
        assert n == 30 == len(set(done["word_ids"]))
    finally:
        b.close()


# --------------------------------------------------------------------------- #
# Words: >1,000 rows, concurrent admin insert, Unicode
# --------------------------------------------------------------------------- #
def test_generation_against_2500_existing_words(pg):
    from psycopg2.extras import execute_values
    tag = "bk" + _tag()[:3]
    existing = _words(tag + "e", 2500)
    with pg.cursor() as c:
        execute_values(c, "INSERT INTO public.words (id, headword, canonical_key, part_of_speech, cefr, status, "
                          "provenance) VALUES %s",
                       [(w, w, w, "noun", "A1", "PUBLISHED", "CURATED") for w in existing])
    store, b = _store()
    repo = PgWordsRepo()
    try:
        total = one(pg, "SELECT count(*) FROM public.words")
        assert len(asyncio.run(repo.load_words_lexical_index())) == total > 2500      # several keyset pages
        j = _new_job(store, 50)
        # every batch is half existing words (from the end of the bank, well past row 1,000)
        done = asyncio.run(_engine(store, repo, Gen(tag + "n", repeats=existing[-400:], share_new=0.5)).run(j["id"]))
        assert done["status"] == "COMPLETED" and done["valid_count"] == 50
        assert done["duplicate_breakdown"]["existing"] >= 40
        assert one(pg, "SELECT count(*) FROM public.words WHERE id = ANY(%s) AND status = 'PUBLISHED' "
                       "AND provenance = 'CURATED'", existing) == 2500                 # none overwritten
    finally:
        b.close()
        repo.close()


def test_word_committed_by_an_admin_during_the_save_is_refused_by_postgres(pg):
    tag = "ad" + _tag()[:3]
    racer = _connect()

    def admin_inserts(ids):
        for wid in ids[:1]:
            with racer.cursor() as c:
                c.execute("INSERT INTO public.words (id, headword, canonical_key, status, provenance, simple_definition) "
                          "VALUES (%s, %s, %s, 'PUBLISHED', 'CURATED', 'curated text') ON CONFLICT DO NOTHING",
                          (wid, wid, wid))
    store, b = _store()
    repo = PgWordsRepo(after_lookup=admin_inserts)
    try:
        j = _new_job(store, 5)
        done = asyncio.run(_engine(store, repo, Gen(tag)).run(j["id"]))
        assert done["status"] == "COMPLETED"
        assert done["duplicate_breakdown"]["existing"] >= 1
        row = _exec(pg, "SELECT status, provenance, simple_definition FROM public.words WHERE id = %s",
                    _words(tag, 1)[0])
        assert row == [("PUBLISHED", "CURATED", "curated text")]
    finally:
        b.close()
        repo.close()
        racer.close()


def test_accented_words_round_trip_and_stay_distinct(pg):
    store, b = _store()
    repo = PgWordsRepo()
    t = _tag()[:4]
    try:
        hw = [f"résumé{t}", f"naïve{t}", f"resume{t}"]
        batch = [_entry(hw[0], "noun", "C1"), _entry(unicodedata.normalize("NFD", hw[0]), "noun", "C1"),
                 _entry(hw[1], "adjective", "C1"), _entry(hw[2], "verb", "C1")]

        async def gen(count, avoid, params, job):
            return {"entries": batch, "raw_count": len(batch)}
        j = _new_job(store, 3)
        done = asyncio.run(_engine(store, repo, gen).run(j["id"]))
        assert done["status"] == "COMPLETED" and done["duplicate_breakdown"]["in_job"] == 1
        rows = dict(_exec(pg, "SELECT canonical_key, headword FROM public.words WHERE id = ANY(%s)", done["word_ids"]))
        assert set(rows) == set(hw) and rows[hw[0]] == hw[0]                       # stored composed, accents kept
        assert all(unicodedata.is_normalized("NFC", h) for h in rows.values())
        # the database itself keeps 'résumé' and 'resume' apart and refuses a second 'résumé'
        import psycopg2
        with pytest.raises(psycopg2.errors.UniqueViolation):
            _exec(pg, "INSERT INTO public.words (id, headword, canonical_key) VALUES (%s, %s, %s)",
                  "dupe-" + t, hw[0], hw[0])
    finally:
        b.close()
        repo.close()


# --------------------------------------------------------------------------- #
# Legacy import, rollback, Unicode repair tool
# --------------------------------------------------------------------------- #
def test_legacy_import_is_insert_only(pg):
    import generation_job_store as gjs
    store, b = _store()
    try:
        rec = {"id": "job_legacy" + _tag(), "status": "PARTIAL", "requested_count": 500, "valid_count": 47,
               "params": {"count": 500}, "created_at": "2026-12-01T00:00:00+00:00", "log": ["old"]}
        assert asyncio.run(store.import_record(rec)) is True
        assert asyncio.run(store.import_record(dict(rec, valid_count=0))) is False   # never overwrites
        assert one(pg, "SELECT valid_count FROM public.ai_generation_jobs WHERE id = %s", rec["id"]) == 47
        assert isinstance(store, gjs.CasJobStore)
    finally:
        b.close()


def test_word_key_repair_audit_apply_and_rollback(pg):
    import word_key_repair as wkr
    t = _tag()
    rows = [("rs" + t, "rsum" + t, "rsum" + t, f"Send your résumé{t} today."),
            ("cf" + t, "café" + t, "caf" + t, "A small café.")]
    for wid, hw, key, ex in rows:
        _exec(pg, "INSERT INTO public.words (id, headword, canonical_key, example, status, provenance) "
                  "VALUES (%s, %s, %s, %s, 'PUBLISHED', 'CURATED')", wid, hw, key, ex)
    conn = wkr.connect(_safe_dsn())
    try:
        plan = wkr.plan_repairs(wkr.read_words(conn))
        mine = {"repairs": [p for p in plan["repairs"] if p["id"] in {r[0] for r in rows}]}
        by = {p["id"]: p for p in mine["repairs"]}
        assert by["rs" + t]["new_headword"] == f"résumé{t}" and by["cf" + t]["new_canonical_key"] == f"café{t}"
        # a row changed after the audit: nothing is applied
        _exec(pg, "UPDATE public.words SET example = 'edited' WHERE id = %s", "cf" + t)
        _exec(pg, "UPDATE public.words SET headword = %s WHERE id = %s", "café" + t + "x", "cf" + t)
        with pytest.raises(RuntimeError):
            wkr.apply_plan(conn, mine, "test")
        assert one(pg, "SELECT headword FROM public.words WHERE id = %s", "rs" + t) == "rsum" + t
        _exec(pg, "UPDATE public.words SET headword = %s WHERE id = %s", "café" + t, "cf" + t)
        res = wkr.apply_plan(conn, mine, "test")
        assert res["applied"] == 2
        assert one(pg, "SELECT headword FROM public.words WHERE id = %s", "rs" + t) == f"résumé{t}"
        assert one(pg, "SELECT canonical_key FROM public.words WHERE id = %s", "cf" + t) == f"café{t}"
        assert one(pg, "SELECT status FROM public.words WHERE id = %s", "rs" + t) == "PUBLISHED"
        with pytest.raises(Exception):
            with pg.cursor() as c:
                c.execute(open(M028_RB).read())                  # refuses: repair not reverted
        back = wkr.rollback_batch(conn, res["batch_id"])
        assert back == {"batch_id": res["batch_id"], "restored": 2, "skipped_changed_since": 0}
        assert one(pg, "SELECT headword FROM public.words WHERE id = %s", "rs" + t) == "rsum" + t
        assert one(pg, "SELECT canonical_key FROM public.words WHERE id = %s", "cf" + t) == "caf" + t
    finally:
        conn.close()


def test_zz_rollback_027_keeps_rows_and_reapply_restores_them(pg):
    """Runs last in this module: rollback, then re-apply and restore."""
    import psycopg2
    before = one(pg, "SELECT count(*) FROM public.ai_generation_jobs")
    with pg.cursor() as c:
        c.execute(open(M027_RB).read())
    assert one(pg, "SELECT to_regclass('public.ai_generation_jobs')") is None
    assert one(pg, "SELECT count(*) FROM public.ai_generation_jobs_rolled_back_027") == before
    assert one(pg, "SELECT count(*) FROM pg_proc WHERE proname LIKE 'ai_job_%%'") == 0
    with pg.cursor() as c:
        c.execute(open(M027_RB).read())                           # nothing to do: no-op
        c.execute(open(M027).read())
        c.execute("INSERT INTO public.ai_generation_jobs SELECT * FROM public.ai_generation_jobs_rolled_back_027 "
                  "ON CONFLICT (id) DO NOTHING")
    assert one(pg, "SELECT count(*) FROM public.ai_generation_jobs") == before
    with pytest.raises(psycopg2.Error):
        with pg.cursor() as c:
            c.execute(open(M027_RB).read())                       # would overwrite the first rollback: refused
    with pg.cursor() as c:
        c.execute("DROP TABLE public.ai_generation_jobs_rolled_back_027")
    assert one(pg, "SELECT count(*) FROM pg_proc WHERE proname LIKE 'ai_job_%%'") == 6
