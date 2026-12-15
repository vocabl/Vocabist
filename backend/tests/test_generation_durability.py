"""Durability, concurrency, recovery, Unicode, retry and token-accounting tests for AI
vocabulary generation.

What is real here and what is mocked:
  * REAL: the job store code (generation_job_store.CasJobStore over FileJobBackend: real
    files, real OS file locks, two real OS processes), the engine, content ingestion and
    validation, vocab_schema normalisation, practice answer checking.
  * MOCKED: the AI model (scripted generate functions) and the word repository (in-memory).
  * Gateway / NVIDIA provider tests (Retry-After, cut-off output, fallback token
    accounting, rate-limit skipping) need pydantic/httpx and run in CI.
  * Real PostgreSQL (migration 027 functions, words table constraints) is in
    tests/test_pg_generation_jobs.py (CI postgres job).
"""
import asyncio
import json
import multiprocessing as mp
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import pytest  # noqa: E402

import generation_job_store as gjs  # noqa: E402
import vocab_generation as vg  # noqa: E402
from test_vocab_generation import (  # noqa: E402
    Clock, Counter, Crash, FakeRepo, ProviderError, Script, Sleeps, entry, run, synth,
)
from vocab_schema import (  # noqa: E402
    accent_folded_key, canonical_id, legacy_normalize_headword, normalize_headword,
)


def file_store(tmp_path):
    return gjs.CasJobStore(gjs.FileJobBackend(str(tmp_path / "jobs")), name="file")


def mem_store():
    return gjs.CasJobStore(gjs.MemoryJobBackend(), name="memory")


def seed(store, requested, job_id="job_t", params=None, clock=None, **extra):
    p = {"count": requested, "cefr": "A1", "part_of_speech": "noun"}
    p.update(params or {})
    job = vg.new_job_record(job_id, p, "admin-1", (clock or time.time)(), signature=f"sig-{job_id}")
    job.update(extra)
    run(store.create(job))
    return job


def engine(store, repo, gen, clock=None, cfg=None, sleeps=None, worker_id=None):
    return vg.GenerationEngine(store=store, repo=repo, generate_fn=gen, config=cfg or vg.GenerationConfig(),
                               sleep=sleeps or Sleeps(), clock=clock or Clock(), worker_id=worker_id)


# --------------------------------------------------------------------------- #
# Store semantics (real files)
# --------------------------------------------------------------------------- #
def test_file_store_compare_and_swap_rejects_a_stale_version(tmp_path):
    b = gjs.FileJobBackend(str(tmp_path / "jobs"))
    job = vg.new_job_record("job_a", {"count": 5}, "a", 1000.0, signature="s1")
    j, v, created = run(b.create(job))
    assert created and v == 1
    assert run(b.cas("job_a", 1, {**j, "valid_count": 1}))[1] == 2
    assert run(b.cas("job_a", 1, {**j, "valid_count": 3})) is None          # stale writer loses
    assert run(b.get("job_a"))[0]["valid_count"] == 1


def test_file_store_enforces_one_active_job_per_settings_and_idempotency(tmp_path):
    store = file_store(tmp_path)
    seed(store, 5, "job_a")
    with pytest.raises(gjs.DuplicateActive):
        run(store.create(vg.new_job_record("job_b", {"count": 5}, "a", 1.0, signature="sig-job_a")))
    k = vg.new_job_record("job_c", {"count": 5}, "a", 1.0, signature="other", idempotency_key="key-1")
    j1, c1 = run(store.create(k))
    j2, c2 = run(store.create(dict(k, id="job_d")))
    assert c1 and not c2 and j2["id"] == "job_c"


def test_terminal_status_is_immutable_in_the_store(tmp_path):
    for store in (file_store(tmp_path), mem_store()):
        seed(store, 1, "job_x", status=vg.COMPLETED, valid_count=1)
        with pytest.raises(gjs.JobStoreConflict):
            run(store.mutate("job_x", lambda j: j.update({"status": vg.PARTIAL}) or j))
        assert run(store.get("job_x"))["status"] == vg.COMPLETED


def test_store_refuses_overshoot(tmp_path):
    store = file_store(tmp_path)
    seed(store, 3, "job_o")
    with pytest.raises(gjs.InvariantViolation):
        run(store.mutate("job_o", lambda j: j.update({"valid_count": 4}) or j))


def test_legacy_job_files_without_versions_are_readable_and_writable(tmp_path):
    d = tmp_path / "jobs"
    d.mkdir()
    legacy = {"id": "job_legacy01", "status": "PARTIAL", "requested_count": 500, "valid_count": 47,
              "params": {"count": 500, "cefr": "A1"}, "created_at": "2026-12-01T00:00:00+00:00"}
    (d / "job_legacy01.json").write_text(json.dumps(legacy))
    store = gjs.CasJobStore(gjs.FileJobBackend(str(d)))
    assert run(store.get("job_legacy01"))["valid_count"] == 47
    out = run(store.mutate("job_legacy01", lambda j: vg.prepare_resume(j, 5.0, 5) is None and j))
    assert out["status"] == vg.QUEUED and json.loads((d / "job_legacy01.json").read_text())["_version"] == 1


def test_file_store_rejects_path_like_ids(tmp_path):
    b = gjs.FileJobBackend(str(tmp_path / "jobs"))
    assert run(b.get("../../etc/passwd")) is None


# --------------------------------------------------------------------------- #
# Two OS processes on the real file store
# --------------------------------------------------------------------------- #
def _proc_increment(directory, job_id, n, barrier):
    store = gjs.CasJobStore(gjs.FileJobBackend(directory), max_attempts=10_000)
    barrier.wait()

    def inc(j):
        j["valid_count"] = int(j["valid_count"]) + 1
        return j
    for _ in range(n):
        asyncio.run(store.mutate(job_id, inc))


def _proc_worker(directory, job_id, prefix, barrier, out_q):
    store = gjs.CasJobStore(gjs.FileJobBackend(directory))
    eng = vg.GenerationEngine(store=store, repo=FakeRepo(), generate_fn=Counter(1.0, [], prefix=prefix),
                              sleep=Sleeps(), clock=time.time)
    barrier.wait()
    res = asyncio.run(eng.run(job_id))
    out_q.put((prefix, None if res is None else res.get("status")))


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX file locks")
def test_two_processes_never_lose_an_update(tmp_path):
    store = file_store(tmp_path)
    seed(store, 1000, "job_cnt")
    ctx = mp.get_context("fork")
    barrier = ctx.Barrier(2)
    ps = [ctx.Process(target=_proc_increment, args=(str(tmp_path / "jobs"), "job_cnt", 150, barrier)) for _ in range(2)]
    for p in ps:
        p.start()
    for p in ps:
        p.join(60)
    assert all(p.exitcode == 0 for p in ps)
    assert run(store.get("job_cnt"))["valid_count"] == 300


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX file locks")
def test_two_worker_processes_claim_a_job_exactly_once(tmp_path):
    store = file_store(tmp_path)
    seed(store, 30, "job_two")
    ctx = mp.get_context("fork")
    barrier, q = ctx.Barrier(2), ctx.Queue()
    ps = [ctx.Process(target=_proc_worker, args=(str(tmp_path / "jobs"), "job_two", pre, barrier, q))
          for pre in ("va", "vb")]
    for p in ps:
        p.start()
    for p in ps:
        p.join(60)
    results = dict(q.get(timeout=5) for _ in ps)
    assert sorted(v for v in results.values() if v) == [vg.COMPLETED]     # one ran, the other was refused
    job = run(store.get("job_two"))
    assert job["valid_count"] == 30 == len(job["word_ids"]) and job["claim_count"] == 1


# --------------------------------------------------------------------------- #
# Leases, lost claims, recovery after restart
# --------------------------------------------------------------------------- #
def test_live_lease_is_respected_and_an_expired_one_is_taken_over(tmp_path):
    clock = Clock(t=10_000.0)
    store = file_store(tmp_path)
    seed(store, 10, "job_l", clock=clock)
    first = run(store.mutate("job_l", lambda j: vg.try_claim(j, "w_first", clock(), 900)))
    assert first["lease_expires_ts"] > clock.t
    late = engine(store, FakeRepo(), Counter(1.0, []), clock=clock, worker_id="w_second")
    assert run(late.run("job_l")) is None                        # lease still valid: refused
    clock.t += 1000                                              # the first worker died
    done = run(late.run("job_l"))
    assert done["status"] == vg.COMPLETED and done["recoveries"] == 1


def test_worker_that_lost_its_claim_stops_without_writing(tmp_path):
    clock = Clock(t=20_000.0)
    store = file_store(tmp_path)
    seed(store, 40, "job_lost", clock=clock)
    repo = FakeRepo()
    calls = {"n": 0}

    async def slow_gen(count, avoid, params, job):
        calls["n"] += 1
        if calls["n"] == 2:                                      # stalls past its lease; someone takes over
            clock.t += 2000
            await store.mutate("job_lost", lambda j: vg.try_claim(j, "w_other", clock(), 900))
        return {"entries": [entry(synth(calls["n"] * 100 + i)) for i in range(count)], "raw_count": count}

    eng = engine(store, repo, slow_gen, clock=clock, worker_id="w_slow")
    run(eng.run("job_lost"))
    job = run(store.get("job_lost"))
    assert job["worker_id"] == "w_other" and job["status"] == vg.RUNNING
    # the slow worker's second batch was neither counted nor recorded
    assert job["valid_count"] == 20 and job["batches"] == 1


def test_recovery_after_restart_completes_without_double_counting(tmp_path):
    clock = Clock(t=30_000.0)
    store = file_store(tmp_path)
    seed(store, 30, "job_r", clock=clock)
    repo = FakeRepo()
    repo.crash_after_upsert = 13                                 # the process dies mid-batch
    with pytest.raises(Crash):
        run(engine(store, repo, Counter(1.0, []), clock=clock, worker_id="w_dead").run("job_r"))
    repo.crash_after_upsert = None
    # "restart": a brand-new engine/store object on the same files, after the lease ran out
    store2 = file_store(tmp_path)
    clock.t += 1000
    done = run(engine(store2, repo, Counter(1.0, [], start=500), clock=clock, worker_id="w_new").run("job_r"))
    assert done["status"] == vg.COMPLETED and done["valid_count"] == 30
    assert len(repo.generated()) == 30 == len(set(done["word_ids"]))
    assert any("recovered" in line for line in done["log"])


def test_graceful_release_lets_another_worker_continue_at_once(tmp_path):
    clock = Clock(t=40_000.0)
    store = file_store(tmp_path)
    seed(store, 10, "job_rel", clock=clock)
    holder = engine(store, FakeRepo(), Counter(1.0, []), clock=clock, worker_id="w_hold")
    run(store.mutate("job_rel", lambda j: vg.try_claim(j, "w_hold", clock(), 900)))
    run(holder.release("job_rel"))
    nxt = engine(store, FakeRepo(), Counter(1.0, []), clock=clock, worker_id="w_next")
    done = run(nxt.run("job_rel"))                                # no 15-minute wait
    assert done["status"] == vg.COMPLETED and done["recoveries"] == 0


def test_store_outage_during_a_write_is_retried(tmp_path):
    store = mem_store()
    seed(store, 10, "job_flaky")
    real = store.mutate
    fails = {"n": 0}

    async def flaky(job_id, fn):
        fails["n"] += 1
        if fails["n"] in (3, 4):
            raise ConnectionError("store unreachable")
        return await real(job_id, fn)

    store.mutate = flaky
    done = run(engine(store, FakeRepo(), Counter(1.0, [])).run("job_flaky"))
    assert done["status"] == vg.COMPLETED


# --------------------------------------------------------------------------- #
# Cancellation during a provider wait and during a database save
# --------------------------------------------------------------------------- #
def test_cancellation_during_a_provider_wait(tmp_path):
    store = file_store(tmp_path)
    seed(store, 10, "job_cw")
    sleeps = Sleeps()

    async def sleep(s):
        await sleeps(s)
        if len(sleeps.delays) == 2:                              # admin cancels 10 s into a 120 s wait
            await store.mutate("job_cw", lambda j: j.update({"status": vg.CANCELLED}) or j)

    gen = Script([ProviderError("rate_limited")] + [[entry(synth(i)) for i in range(10)]])
    gen.batches[0].retry_after = 120.0
    eng = vg.GenerationEngine(store=store, repo=FakeRepo(), generate_fn=gen, config=vg.GenerationConfig(),
                              sleep=sleep, clock=Clock())
    job = run(eng.run("job_cw"))
    assert job["status"] == vg.CANCELLED and job["stop_reason"] == vg.R_CANCELLED
    assert sum(sleeps.delays) == 10.0 and len(gen.calls) == 1   # stopped waiting; no further model call


def test_cancellation_during_a_database_save(tmp_path):
    store = file_store(tmp_path)
    seed(store, 20, "job_cs")
    repo = FakeRepo()
    real_insert = repo.insert_word_if_absent

    async def insert(wid, doc):
        ok = await real_insert(wid, doc)
        if repo.upserts == 3:
            await store.mutate("job_cs", lambda j: j.update({"status": vg.CANCELLED}) or j)
        return ok

    repo.insert_word_if_absent = insert
    cfg = vg.GenerationConfig(stop_check_interval_s=0)
    job = run(engine(store, repo, Counter(1.0, []), cfg=cfg).run("job_cs"))
    assert job["status"] == vg.CANCELLED and job["valid_count"] == 3 == len(repo.generated())
    assert job["pending_ids"] and all(p not in repo.words for p in job["pending_ids"])


# --------------------------------------------------------------------------- #
# Retry-After, budgets, token accounting
# --------------------------------------------------------------------------- #
def test_retry_after_is_honoured_and_capped():
    store = mem_store()
    seed(store, 10, "job_ra")
    e1 = ProviderError("rate_limited")
    e1.retry_after = 30.0
    e2 = ProviderError("no_model_available", attempts=[{"model": "a", "reason": "rate_limited"}])
    e2.retry_after = 10_000.0
    gen = Script([e1, e2, [entry(synth(i)) for i in range(10)]])
    job = run(engine(store, FakeRepo(), gen).run("job_ra"))
    assert job["status"] == vg.COMPLETED
    assert job["retry_waits_s"] == [30.0, 300.0]                 # Retry-After 30 s; 10,000 s capped at 300 s


def test_failed_fallback_calls_count_towards_tokens_and_models():
    store = mem_store()
    seed(store, 5, "job_tok")
    words = [entry(synth(i)) for i in range(5)]
    calls = [
        {"model": "nemotron-lightning", "ok": False, "reason": "malformed_output",
         "usage": {"prompt": 900, "completion": 3500, "total": 4400, "estimated": False}},
        {"model": "nemotron-super-vl", "ok": False, "reason": "timeout",
         "usage": {"prompt": 225, "completion": 0, "total": 225, "estimated": True}},
        {"model": "nemotron-bolt", "ok": True, "reason": None,
         "usage": {"prompt": 900, "completion": 700, "total": 1600, "estimated": False}},
    ]

    async def gen(count, avoid, params, job):
        return {"entries": words, "raw_count": 5, "model_key": "nemotron-bolt", "fallback_used": True,
                "calls": calls, "retries": [{"model": "nemotron-lightning", "reason": "rate_limited"}]}

    job = run(engine(store, FakeRepo(), gen).run("job_tok"))
    t = job["tokens"]
    assert (t["total"], t["failed_calls_total"], t["estimated_total"]) == (6225, 4625, 225)
    assert job["model_calls"]["nemotron-lightning"] == {"calls": 1, "failures": 1, "tokens": 4400}
    assert job["model_calls"]["nemotron-bolt"]["failures"] == 0 and job["retry_count"] == 1
    assert job["models_used"] == {"nemotron-bolt": 1} and job["fallback_batches"] == 1


def test_tokens_of_a_fully_failed_batch_are_counted():
    store = mem_store()
    seed(store, 5, "job_ff")
    e = ProviderError("no_model_available", attempts=[{"model": "a", "reason": "malformed_output"}])
    e.calls = [{"model": "a", "ok": False, "reason": "malformed_output",
                "usage": {"prompt": 800, "completion": 3500, "total": 4300, "estimated": False}}]
    gen = Script([e, [entry(synth(i)) for i in range(5)]])
    job = run(engine(store, FakeRepo(), gen).run("job_ff"))
    assert job["tokens"]["failed_calls_total"] == 4300


def test_token_budget_stops_safely_and_resume_with_a_larger_budget_continues():
    store = mem_store()
    seed(store, 100, "job_b", budgets={"tokens": 12_000, "cost": None})
    big = {"total_tokens": 4000, "prompt_tokens": 1000, "completion_tokens": 3000}

    async def gen(count, avoid, params, job, n=[0]):
        n[0] += 1
        return {"entries": [entry(synth(n[0] * 100 + i)) for i in range(count)], "raw_count": count,
                "usage": big, "model_key": "m"}

    job = run(engine(store, FakeRepo(), gen).run("job_b"))
    assert job["status"] == vg.PARTIAL and job["stop_reason"] == vg.R_TOKEN_BUDGET
    assert job["tokens"]["total"] <= 12_000 and job["valid_count"] == 40
    run(store.mutate("job_b", lambda j: vg.prepare_resume(j, 0, 5, budgets={"tokens": 100_000}) is None and j))
    done = run(engine(store, FakeRepo(), gen).run("job_b"))
    assert done["status"] == vg.COMPLETED


def test_cost_budget_needs_a_price_and_stops_when_reached():
    store = mem_store()
    seed(store, 100, "job_c", budgets={"tokens": None, "cost": 0.05})
    cfg = vg.GenerationConfig(cost_per_1k_tokens=0.002, max_tokens_per_job=0)

    async def gen(count, avoid, params, job, n=[0]):
        n[0] += 1
        return {"entries": [entry(synth(n[0] * 100 + i)) for i in range(count)], "raw_count": count,
                "usage": {"total_tokens": 10_000}, "model_key": "m"}

    job = run(engine(store, FakeRepo(), gen, cfg=cfg).run("job_c"))
    assert job["stop_reason"] == vg.R_COST_BUDGET and job["estimated_cost"] <= 0.05


# --------------------------------------------------------------------------- #
# Supabase / PostgreSQL timestamp formats
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("text,expected", [
    ("2026-12-06T14:03:59.123456+00:00", 1796565839.123456),
    ("2026-12-06 14:03:59.123456+00", 1796565839.123456),      # PostgreSQL timestamptz::text
    ("2026-12-06T14:03:59Z", 1796565839.0),
    ("2026-12-06T14:03:59.1234567+00:00", 1796565839.123456),  # 7 fractional digits
    ("2026-12-06T15:03:59+01:00", 1796565839.0),
    ("2026-12-06T19:33:59+0530", 1796565839.0),
    ("2026-12-06T14:03:59", 1796565839.0),                     # naive = UTC
    ("2026-12-06 14:03", 1796565780.0),
    ("2026-12-06", 1796515200.0),
])
def test_timestamp_parsing(text, expected):
    assert vg._parse_ts(text) == pytest.approx(expected, abs=1e-5)


@pytest.mark.parametrize("bad", ["", "yesterday", "2026-13-01", None, True, "2026-12-06T25:00:00Z"])
def test_unparseable_timestamps_are_none(bad):
    assert vg._parse_ts(bad) is None


# --------------------------------------------------------------------------- #
# Unicode
# --------------------------------------------------------------------------- #
def test_ascii_keys_and_ids_are_unchanged():
    import random
    import re
    import string
    rng = random.Random(7)
    for _ in range(20_000):
        s = "".join(rng.choice(string.printable) for _ in range(rng.randrange(0, 16)))
        assert normalize_headword(s) == legacy_normalize_headword(s)
        assert canonical_id(s) == re.sub(r"[^a-z0-9]+", "-", legacy_normalize_headword(s)).strip("-")


def test_accents_are_kept_composed_and_distinct():
    assert normalize_headword("Résumé") == "résumé"
    assert normalize_headword("Re\u0301sume\u0301") == "résumé"                  # NFD -> NFC
    assert normalize_headword("naïve") == "naïve" and normalize_headword("café") == "café"
    assert normalize_headword("o\u2019clock") == "o'clock"
    assert normalize_headword("crème\u00a0brûlée") == "crème brûlée"
    assert normalize_headword("résumé") != normalize_headword("resume")
    assert accent_folded_key("naïve") == "naive"
    assert legacy_normalize_headword("résumé") == "rsum"                         # the old corruption


def test_accented_ids_never_collide_with_the_plain_word():
    assert canonical_id("resume") == "resume"
    assert canonical_id("résumé").startswith("resume-u") and canonical_id("résumé") != canonical_id("resumé")
    assert canonical_id("Re\u0301sume\u0301") == canonical_id("résumé")
    assert canonical_id("日本").startswith("u")


def test_generation_keeps_accented_words_and_avoids_false_duplicates():
    repo = FakeRepo([("resume", "verb", "C1"), ("cafe", "noun", "A2"), ("nave", "noun", "C2")])
    batch = [entry("résumé", "noun", "C1"), entry("Re\u0301sume\u0301", "noun", "C1"),   # NFD repeat
             entry("café", "noun", "A2"), entry("naïve", "adjective", "C1")]
    store = mem_store()
    seed(store, 2, "job_u", params={"cefr": "C1", "part_of_speech": "mixed"})
    job = run(engine(store, repo, Script([batch])).run("job_u"))
    saved = {w["headword"] for w in repo.generated()}
    assert saved == {"résumé", "naïve"}                       # accents preserved in the stored headword
    assert job["duplicate_breakdown"]["in_job"] == 1           # the NFD spelling of the same word
    assert job["duplicate_breakdown"]["variant"] == 1          # 'café' vs existing noun 'cafe'
    assert "nave" in repo.words and repo.words["nave"]["status"] == "PUBLISHED"


def test_learner_answers_accept_accents_either_way():
    from practice_engine import _norm_text
    assert _norm_text("Café") == _norm_text("cafe") == "cafe"
    assert _norm_text("naïve") == "naive" and _norm_text("Hello, world!") == "hello world"


def test_unicode_repair_plan_is_evidence_based():
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools"))
    from word_key_repair import plan_repairs
    rows = [
        {"id": "rsum", "headword": "rsum", "canonical_key": "rsum", "example": "Send your résumé."},
        {"id": "caf", "headword": "café", "canonical_key": "caf"},
        {"id": "nave", "headword": "nave", "canonical_key": "nave", "example": "The nave of a church."},
        {"id": "resume", "headword": "resume", "canonical_key": "resume", "example": "Resume work."},
        {"id": "cafe-u1", "headword": "café", "canonical_key": "café"},   # already holds the key 'caf' would get
    ]
    plan = plan_repairs(rows)
    by = {p["id"]: p for p in plan["repairs"]}
    assert by["rsum"]["new_headword"] == "résumé" and by["rsum"]["reason"] == "restore_accents"
    assert "nave" not in by and "resume" not in by
    assert {c["id"] for c in plan["conflicts"]} == {"caf"}


# --------------------------------------------------------------------------- #
# Gateway + NVIDIA provider (CI: needs pydantic / httpx)
# --------------------------------------------------------------------------- #
def _gw_env(monkeypatch, chain, chat):
    pytest.importorskip("pydantic")
    import importlib
    from ai import state_store, usage
    from ai.schemas import Task
    gw = importlib.import_module("ai.gateway")
    monkeypatch.setenv("NVIDIA_API_KEY", "test-key-not-real")

    async def cfg():
        return {"models": {}, "routing": {Task.VOCABULARY_GENERATION: {"chain": chain, "enabled": True}}}

    async def noop(*a, **k):
        return None

    sleeps = []

    async def sleep(s):
        sleeps.append(s)

    class Prov:
        calls = []

        async def chat(self, spec, messages, **kw):
            Prov.calls.append(spec.key)
            return chat(spec, len([c for c in Prov.calls if c == spec.key]))

    monkeypatch.setattr(state_store, "load_config", cfg)
    monkeypatch.setattr(state_store, "update_model_state", noop)
    monkeypatch.setattr(usage, "record", noop)
    monkeypatch.setattr(gw, "get_provider", lambda name: Prov())
    monkeypatch.setattr(gw.asyncio, "sleep", sleep)
    return gw, Prov, sleeps


def test_retry_after_header_parsing():
    pytest.importorskip("httpx")
    pytest.importorskip("pydantic")
    from ai.providers.nvidia import parse_retry_after
    assert parse_retry_after("7") == 7.0 and parse_retry_after(" 1.5 ") == 1.5
    assert parse_retry_after("-3") == 0.0 and parse_retry_after("999999") == 3600.0
    assert parse_retry_after(None) is None and parse_retry_after("soon") is None
    assert parse_retry_after("Sun, 06 Dec 2026 14:04:29 GMT", now=1796565839.0) == pytest.approx(30.0)


def test_provider_reports_retry_after_and_cut_off_usage(monkeypatch):
    pytest.importorskip("httpx")
    pytest.importorskip("pydantic")
    import httpx
    from ai.errors import MalformedOutput, RateLimited
    from ai.providers import nvidia as nv
    from ai.registry import get_model
    monkeypatch.setenv("NVIDIA_API_KEY", "test-key-not-real")
    replies = []

    class C:
        def __init__(self, *a, **k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, url, headers=None, json=None):
            return replies.pop(0)

    monkeypatch.setattr(nv.httpx, "AsyncClient", C)
    spec = get_model("nemotron-lightning")
    replies.append(httpx.Response(429, text="slow down", headers={"Retry-After": "12"}))
    with pytest.raises(RateLimited) as ei:
        asyncio.run(nv.NvidiaProvider().chat(spec, [{"role": "user", "content": "x"}], expect_json=True))
    assert ei.value.retry_after == 12.0
    usage = {"prompt_tokens": 800, "completion_tokens": 3500, "total_tokens": 4300}
    replies.append(httpx.Response(200, json={"choices": [{"message": {"content": '{"words": [{"head'},
                                                           "finish_reason": "length"}], "usage": usage}))
    with pytest.raises(MalformedOutput) as ei:
        asyncio.run(nv.NvidiaProvider().chat(spec, [{"role": "user", "content": "x"}], expect_json=True))
    assert ei.value.usage == usage


def test_gateway_counts_tokens_of_cut_off_fallbacks(monkeypatch):
    from_errors = pytest.importorskip("ai.errors")

    def chat(spec, n):
        if spec.key == "nemotron-lightning":
            raise from_errors.MalformedOutput("cut off", usage={"prompt_tokens": 900, "completion_tokens": 3500,
                                                                "total_tokens": 4400})
        return {"text": json.dumps({"words": [entry("kettle")]}),
                "usage": {"prompt_tokens": 900, "completion_tokens": 600, "total_tokens": 1500}}

    gw, Prov, _ = _gw_env(monkeypatch, ["nemotron-lightning", "nemotron-super-vl"], chat)
    from ai.tasks import vocabulary
    out = asyncio.run(vocabulary.generate(5, cefr="A1"))
    assert out["model_key"] == "nemotron-super-vl" and out["fallback_used"]
    assert [(c["model"], c["ok"], c["usage"]["total"]) for c in out["calls"]] == [
        ("nemotron-lightning", False, 4400), ("nemotron-super-vl", True, 1500)]
    job = vg.new_job_record("j", {"count": 5}, "a", 0.0)
    vg.account_calls(job, out["calls"], out["retries"], vg.GenerationConfig())
    assert job["tokens"]["total"] == 5900 and job["tokens"]["failed_calls_total"] == 4400


def test_gateway_estimates_tokens_when_usage_is_missing(monkeypatch):
    pytest.importorskip("pydantic")

    def chat(spec, n):
        return {"text": json.dumps({"words": [entry("kettle")]}), "usage": {}}

    gw, Prov, _ = _gw_env(monkeypatch, ["nemotron-lightning"], chat)
    from ai.tasks import vocabulary
    out = asyncio.run(vocabulary.generate(5, cefr="A1"))
    u = out["calls"][0]["usage"]
    assert u["estimated"] and u["prompt"] > 100 and u["completion"] > 10


def test_gateway_short_retry_after_is_waited_inline_long_one_is_raised(monkeypatch):
    errors = pytest.importorskip("ai.errors")

    def chat(spec, n):
        if n == 1:
            raise errors.RateLimited("429", retry_after=3.0)
        return {"text": json.dumps({"words": [entry("kettle")]}), "usage": {}}

    gw, Prov, sleeps = _gw_env(monkeypatch, ["nemotron-lightning"], chat)
    from ai.tasks import vocabulary
    out = asyncio.run(vocabulary.generate(5))
    assert Prov.calls == ["nemotron-lightning", "nemotron-lightning"] and sleeps == [3.0]
    assert out["retries"][0]["retry_after"] == 3.0

    def chat_long(spec, n):
        raise errors.RateLimited("429", retry_after=90.0)

    gw, Prov, sleeps = _gw_env(monkeypatch, ["nemotron-lightning"], chat_long)
    Prov.calls = []
    with pytest.raises(errors.NoModelAvailable) as ei:
        asyncio.run(vocabulary.generate(5))
    assert sleeps == [] and ei.value.retry_after == 90.0          # the job waits, not the request
    assert vg.classify_error(ei.value) == ("rate_limited", "all_models_failed")


@pytest.mark.parametrize("scope,expected_calls", [
    ("auto", ["nemotron-lightning", "nemotron-super-vl"]),        # two 429s from one key: stop there
    ("provider", ["nemotron-lightning"]),
    ("model", ["nemotron-lightning", "nemotron-super-vl", "inkling-2-mini"]),
])
def test_rate_limited_key_is_not_hammered_across_models(monkeypatch, scope, expected_calls):
    errors = pytest.importorskip("ai.errors")
    monkeypatch.setenv("AI_RATE_LIMIT_SCOPE", scope)

    def chat(spec, n):
        raise errors.RateLimited("429", retry_after=30.0)

    # (Bolt is quarantined for vocabulary_generation; Inkling is the third model of this override)
    gw, Prov, _ = _gw_env(monkeypatch, ["nemotron-lightning", "nemotron-super-vl", "inkling-2-mini"], chat)
    Prov.calls = []
    from ai.tasks import vocabulary
    with pytest.raises(errors.NoModelAvailable) as ei:
        asyncio.run(vocabulary.generate(5))
    assert Prov.calls == expected_calls
    assert len(ei.value.skipped) == 3 - len(expected_calls)
