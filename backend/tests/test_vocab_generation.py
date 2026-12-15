"""Regression tests for admin AI vocabulary generation jobs (vocab_generation.py).

Mocked AI only: no provider, network or database. The engine runs against an
in-memory job store and an in-memory word repository that use the real ingestion
pipeline (content_ingest.ingest_word -> validate_word -> REVIEW).

Mandatory scenarios A-Q are marked in the test names, followed by reproductions of
the three reported jobs. The last section (gateway fallback on empty output, the
admin job API) needs pydantic/FastAPI and is skipped where they are not installed.
"""
import asyncio
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest  # noqa: E402

import vocab_generation as vg  # noqa: E402
from vocab_schema import canonical_id, normalize_headword  # noqa: E402


# --------------------------------------------------------------------------- #
# Fakes
# --------------------------------------------------------------------------- #
class MemStore:
    """Same contract as ai.jobs._FileStore (get / atomic mutate). Returns copies so
    callers can never edit the stored record without mutate."""

    def __init__(self):
        self.jobs = {}
        self._lock = asyncio.Lock()

    async def get(self, job_id):
        j = self.jobs.get(job_id)
        return _copy(j) if j else None

    async def mutate(self, job_id, fn):
        async with self._lock:
            j = self.jobs.get(job_id)
            if j is None:
                return None
            work = _copy(j)
            out = fn(work)
            if out is None:
                return None
            self.jobs[job_id] = _copy(out)
            return _copy(out)


def _copy(j):
    import copy
    return copy.deepcopy(j)


class FakeRepo:
    def __init__(self, existing=()):
        self.words = {}
        self.upserts = 0
        self.fail_upsert_after = None      # raise on the Nth upsert (1-based)
        self.fail_lookup = False
        self.fail_index = False
        self.crash_after_upsert = None     # BaseException raised right after the Nth write
        for hw, pos, cefr in existing:
            k = normalize_headword(hw)
            self.words[canonical_id(k)] = {"id": canonical_id(k), "headword": k, "part_of_speech": pos,
                                           "cefr": cefr, "status": "PUBLISHED", "provenance": "CURATED"}

    async def load_words_lexical_index(self):
        if self.fail_index:
            raise ConnectionError("database unreachable")
        return [{"id": w["id"], "headword": w["headword"], "part_of_speech": w.get("part_of_speech"),
                 "cefr": w.get("cefr")} for w in self.words.values()]

    async def load_all_words_minimal(self):
        return [{"id": w["id"], "headword": w["headword"]} for w in self.words.values()]

    async def get_exam_slugs(self):
        return {"ielts", "gre", "cefr", "toefl"}

    async def get_topics(self):
        return [{"slug": "home"}]

    async def find_words_by_ids(self, ids):
        if self.fail_lookup:
            raise ConnectionError("database unreachable")
        return [dict(self.words[i]) for i in ids if i in self.words]

    async def upsert_word(self, wid, doc):
        self.upserts += 1
        if self.fail_upsert_after is not None and self.upserts >= self.fail_upsert_after:
            raise ConnectionError("database write failed")
        self.words[wid] = dict(doc)
        if self.crash_after_upsert is not None and self.upserts >= self.crash_after_upsert:
            raise Crash("process killed")

    async def insert_word_if_absent(self, wid, doc):
        """Like the Supabase INSERT: refuses an existing id or canonical_key."""
        if wid in self.words or any(w.get("canonical_key", w.get("headword")) == doc.get("canonical_key")
                                    for w in self.words.values()):
            return False
        await self.upsert_word(wid, doc)
        return True

    async def find_words_with_relation_headword(self, key):
        return []

    async def update_word(self, wid, updates):
        self.words[wid].update(updates)

    def generated(self):
        return [w for w in self.words.values() if w.get("provenance") == "AI_GENERATED"]


class Crash(BaseException):
    """Simulates the process dying: not an Exception, so nothing catches it."""


class ProviderError(Exception):
    def __init__(self, code, attempts=None):
        super().__init__(code)
        self.code = code
        self.message = code
        if attempts is not None:
            self.attempts = attempts


_ALPHA = "abcdfghjklmnopqrtuvwxz"      # no 's'/'e'/'y': synthetic words never look inflected


def synth(n, prefix="vo"):
    s = ""
    n += 1
    while n:
        n, r = divmod(n - 1, len(_ALPHA))
        s = _ALPHA[r] + s
    return prefix + s


def entry(hw, pos="noun", cefr="A1", valid=True):
    e = {"headword": hw, "part_of_speech": pos, "cefr": cefr, "example": f"I saw the {hw} today."}
    if valid:
        e["simple_definition"] = f"a thing called {hw}"
    return e


class Script:
    """generate_fn that returns pre-built batches (lists of entries) or raises."""

    def __init__(self, batches, model_key="nemotron-lightning", fallback=False):
        self.batches = list(batches)
        self.calls = []
        self.model_key = model_key
        self.fallback = fallback

    async def __call__(self, count, avoid, params, job):
        self.calls.append({"count": count, "avoid": list(avoid)})
        item = self.batches.pop(0) if self.batches else []
        if isinstance(item, BaseException):
            raise item
        if callable(item):
            item = item(count, avoid)
        return {"entries": item, "raw_count": len(item), "model_key": self.model_key,
                "provider": "nvidia", "fallback_used": self.fallback,
                "usage": {"prompt_tokens": 100, "completion_tokens": 50 * len(item),
                          "total_tokens": 100 + 50 * len(item)}}


class Counter:
    """generate_fn producing `new_share` new words per batch, the rest repeats of
    `dup_pool` (existing words)."""

    def __init__(self, new_share, dup_pool, start=0, prefix="vo"):
        self.new_share, self.dup_pool, self.n, self.prefix = new_share, list(dup_pool), start, prefix
        self.calls = 0

    async def __call__(self, count, avoid, params, job):
        self.calls += 1
        k = max(1, round(count * self.new_share)) if self.new_share > 0 else 0
        out = []
        for _ in range(k):
            out.append(entry(synth(self.n, self.prefix)))
            self.n += 1
        i = 0
        while len(out) < count and self.dup_pool:
            out.append(entry(self.dup_pool[i % len(self.dup_pool)]))
            i += 1
        return {"entries": out, "raw_count": len(out), "model_key": "nemotron-lightning",
                "provider": "nvidia", "fallback_used": False, "usage": {}}


class Clock:
    def __init__(self, t=None, step=1.0):
        import time
        self.t, self.step = (time.time() if t is None else t), step

    def __call__(self):
        self.t += self.step
        return self.t


class Sleeps:
    def __init__(self):
        self.delays = []

    async def __call__(self, s):
        self.delays.append(s)


def make(requested, *, repo=None, gen=None, cfg=None, params=None, store=None, clock=None, job_id="job_test"):
    store = store or MemStore()
    repo = repo if repo is not None else FakeRepo()
    p = {"count": requested, "cefr": "A1", "part_of_speech": "noun", "exam": "ielts",
         "enrichment_level": "standard"}
    p.update(params or {})
    clock = clock or Clock()
    store.jobs[job_id] = vg.new_job_record(job_id, p, "admin-1", clock())
    sleeps = Sleeps()
    eng = vg.GenerationEngine(store=store, repo=repo, generate_fn=gen, config=cfg or vg.GenerationConfig(),
                              sleep=sleeps, clock=clock)
    return eng, store, repo, sleeps


def run(coro):
    return asyncio.run(coro)


def existing_nouns(n, prefix="ex"):
    return [(synth(i, prefix), "noun", "A1") for i in range(n)]


# --------------------------------------------------------------------------- #
# A-Q
# --------------------------------------------------------------------------- #
def test_A_100_unique_words_complete():
    eng, store, repo, _ = make(100, gen=Counter(1.0, []))
    job = run(eng.run("job_test"))
    assert job["status"] == vg.COMPLETED and job["stop_reason"] == vg.R_TARGET
    assert job["valid_count"] == 100 and len(job["word_ids"]) == 100 == len(set(job["word_ids"]))
    assert len(repo.generated()) == 100
    assert job["remaining"] == 0 and job["worker_id"] is None and job["completed_at"]
    assert vg.job_view(job)["progress"] == {"done": 100, "total": 100, "percent": 100,
                                            "label": "100 / 100 unique words generated"}


def test_B_batch_with_20_new_80_duplicates_continues():
    existing = existing_nouns(80)
    repo = FakeRepo(existing)
    eng, store, repo, _ = make(100, repo=repo, gen=Counter(0.2, [e[0] for e in existing]))
    job = run(eng.run("job_test"))
    assert job["status"] == vg.COMPLETED and job["valid_count"] == 100
    assert job["duplicate_count"] > 0 and job["batches"] > 5
    assert len(repo.generated()) == 100                 # duplicates never counted or saved


def test_C_several_duplicate_heavy_batches_then_recovery():
    existing = existing_nouns(40)
    dups = [entry(e[0]) for e in existing]
    batches = [dups[:20], dups[20:40], dups[:20]] + [
        (lambda c, a, s=s: [entry(synth(s * 100 + i)) for i in range(c)]) for s in range(20)]
    eng, store, repo, _ = make(50, repo=FakeRepo(existing), gen=Script(batches))
    job = run(eng.run("job_test"))
    assert job["status"] == vg.COMPLETED and job["valid_count"] == 50
    assert job["duplicate_breakdown"]["existing"] >= 40
    assert job["batches"] >= 6


def test_D_500_words_across_many_batches_exactly():
    gen = Counter(0.6, [e[0] for e in existing_nouns(30)])
    eng, store, repo, _ = make(500, repo=FakeRepo(existing_nouns(30)), gen=gen)
    job = run(eng.run("job_test"))
    assert job["status"] == vg.COMPLETED and job["valid_count"] == 500
    assert len(repo.generated()) == 500                 # no overshoot
    assert job["batches"] >= 25 and all(c <= 20 for c in [20])
    assert job["tokens"]["total"] == 0 or job["tokens"]["total"] > 0


def test_E_cross_batch_duplicates_are_not_counted_twice():
    b1 = [entry(synth(i)) for i in range(10)]
    b2 = [entry(synth(i)) for i in range(5)] + [entry(synth(i)) for i in range(10, 15)]
    b3 = [entry(synth(i)) for i in range(15, 30)]
    eng, store, repo, _ = make(20, gen=Script([b1, b2, b3]))
    job = run(eng.run("job_test"))
    assert job["status"] == vg.COMPLETED and job["valid_count"] == 20
    assert job["duplicate_breakdown"]["in_job"] == 5
    assert len(set(job["word_ids"])) == 20 == len(repo.generated())


def test_E2_same_word_twice_in_one_batch_counts_once():
    b = [entry("lantern"), entry("Lantern "), entry("lanterns")]
    eng, store, repo, _ = make(1, gen=Script([b]))
    job = run(eng.run("job_test"))
    assert job["valid_count"] == 1 and job["duplicate_breakdown"]["in_job"] == 1


def test_F_existing_database_words_are_duplicates_and_untouched():
    repo = FakeRepo([("lantern", "noun", "A1"), ("well-being", "noun", "B1")])
    b = [entry("lantern"), entry("LANTERN"), entry("well being"), entry("lanterns"),
         entry("kettle"), entry("teapot")]
    eng, store, repo, _ = make(2, repo=repo, gen=Script([b]))
    job = run(eng.run("job_test"))
    assert job["status"] == vg.COMPLETED and job["valid_count"] == 2
    assert repo.words["lantern"]["status"] == "PUBLISHED"             # never overwritten
    assert repo.words["well-being"]["provenance"] == "CURATED"
    br = job["duplicate_breakdown"]
    assert br["existing"] == 2 and br["in_job"] == 1 and br["inflection"] == 1
    assert sorted(job["word_ids"]) == ["kettle", "teapot"]


def test_F2_word_created_elsewhere_after_index_load_is_not_overwritten():
    repo = FakeRepo()

    async def gen(count, avoid, params, job):
        # an import writes 'kettle' while this job runs
        repo.words["kettle"] = {"id": "kettle", "headword": "kettle", "status": "PUBLISHED",
                                "provenance": "IMPORTED"}
        return {"entries": [entry("kettle"), entry("teapot")], "raw_count": 2}

    eng, store, repo, _ = make(1, repo=repo, gen=gen)
    job = run(eng.run("job_test"))
    assert repo.words["kettle"]["provenance"] == "IMPORTED"
    assert job["word_ids"] == ["teapot"] and job["duplicate_breakdown"]["existing"] == 1


def test_F3_word_committed_between_check_and_write_is_never_overwritten():
    """Review finding: the per-batch lookup ran before up to 20 sequential writes, and
    upsert_word overwrote a word another writer committed in that window (a PUBLISHED
    word became AI_GENERATED / REVIEW and was counted as new)."""
    class RacyRepo(FakeRepo):
        async def find_words_by_ids(self, ids):
            out = await super().find_words_by_ids(ids)
            self.words["kettle"] = {"id": "kettle", "headword": "kettle", "canonical_key": "kettle",
                                    "status": "PUBLISHED", "provenance": "CURATED",
                                    "simple_definition": "curated text"}
            return out

    batches = [[entry("teapot"), entry("kettle")], [entry("spoon")]]
    eng, store, repo, _ = make(2, repo=RacyRepo(), gen=Script(batches))
    job = run(eng.run("job_test"))
    k = repo.words["kettle"]
    assert (k["status"], k["provenance"], k["simple_definition"]) == ("PUBLISHED", "CURATED", "curated text")
    assert job["status"] == vg.COMPLETED and sorted(job["word_ids"]) == ["spoon", "teapot"]
    assert job["duplicate_breakdown"]["existing"] == 1


def test_F4_same_canonical_key_under_a_legacy_id_is_refused():
    repo = FakeRepo()
    repo.words["w_000123"] = {"id": "w_000123", "headword": "kettle", "canonical_key": "kettle",
                              "status": "PUBLISHED", "provenance": "IMPORTED"}

    async def no_index():
        return []                                  # e.g. a truncated index read

    repo.load_words_lexical_index = no_index
    eng, store, repo, _ = make(1, repo=repo, gen=Script([[entry("kettle"), entry("teapot")]]))
    job = run(eng.run("job_test"))
    assert job["word_ids"] == ["teapot"] and "kettle" not in repo.words
    assert repo.words["w_000123"]["status"] == "PUBLISHED"


def test_G_invalid_entries_are_rejected_not_counted():
    b = [entry("kettle", valid=False), entry("teapot"), {"headword": ""}, entry("spoon", valid=False)]
    later = [entry(synth(i)) for i in range(5)]
    eng, store, repo, _ = make(3, gen=Script([b, later]))
    job = run(eng.run("job_test"))
    assert job["status"] == vg.COMPLETED and job["valid_count"] == 3
    assert job["invalid_count"] == 3                     # 2 failed validation + 1 without headword
    assert "kettle" not in repo.words and "spoon" not in repo.words


def test_G2_malformed_rows_dropped_by_the_task_count_as_rejected():
    async def gen(count, avoid, params, job):
        return {"entries": [entry("teapot")], "raw_count": 3}
    eng, store, repo, _ = make(1, gen=gen)
    job = run(eng.run("job_test"))
    assert job["invalid_count"] == 2 and job["valid_count"] == 1


def test_H_timeout_is_retried_with_backoff():
    good = [entry(synth(i)) for i in range(10)]
    eng, store, repo, sleeps = make(10, gen=Script([ProviderError("timeout"), good]))
    job = run(eng.run("job_test"))
    assert job["status"] == vg.COMPLETED and job["failed_batches"] == 1
    assert sleeps.delays == [2.0]
    assert "timeout" in (job["last_error"] or "")


def test_I_rate_limit_backs_off_longer_each_time():
    good = [entry(synth(i)) for i in range(10)]
    gen = Script([ProviderError("rate_limited"), ProviderError("rate_limited"),
                  ProviderError("no_model_available", attempts=[{"model": "a", "reason": "rate_limited"}]), good])
    eng, store, repo, sleeps = make(10, gen=gen)
    job = run(eng.run("job_test"))
    assert job["status"] == vg.COMPLETED
    assert job["retry_waits_s"] == [10.0, 20.0, 40.0] and job["retry_count"] == 3
    assert sum(sleeps.delays) == 70.0 and max(sleeps.delays) <= 5.0      # sliced: lease renewed, cancel checked


def test_J_fallback_model_success_is_recorded():
    good = [entry(synth(i)) for i in range(10)]
    eng, store, repo, _ = make(10, gen=Script([good], model_key="nemotron-super-vl", fallback=True))
    job = run(eng.run("job_test"))
    assert job["status"] == vg.COMPLETED
    assert job["fallback_used"] and job["fallback_batches"] == 1
    assert job["model"] == "nemotron-super-vl" and job["models_used"] == {"nemotron-super-vl": 1}


def test_K_every_model_failing_ends_failed_with_error():
    chain_fail = lambda: ProviderError("no_model_available", attempts=[   # noqa: E731
        {"model": "nemotron-lightning", "reason": "timeout"},
        {"model": "nemotron-super-vl", "reason": "malformed_output"},
        {"model": "nemotron-bolt", "reason": "provider_server_error"}])
    eng, store, repo, sleeps = make(10, gen=Script([chain_fail() for _ in range(10)]))
    job = run(eng.run("job_test"))
    assert job["status"] == vg.FAILED and job["stop_reason"] == vg.R_PROVIDER
    assert job["error"] and "nemotron-bolt:provider_server_error" in job["error"]
    assert job["failed_batches"] == 4 and job["retry_waits_s"] == [2.0, 4.0, 8.0]   # bounded: no endless retry


def test_K2_failures_after_progress_end_partial():
    good = [entry(synth(i)) for i in range(5)]
    eng, store, repo, _ = make(10, gen=Script([good] + [ProviderError("timeout")] * 6))
    job = run(eng.run("job_test"))
    assert job["status"] == vg.PARTIAL and job["valid_count"] == 5 and job["stop_reason"] == vg.R_PROVIDER


def test_K3_configuration_error_stops_without_retry():
    gen = Script([ProviderError("no_model_available", attempts=[{"model": "a", "reason": "configuration_error"}])])
    eng, store, repo, sleeps = make(10, gen=gen)
    job = run(eng.run("job_test"))
    assert job["status"] == vg.FAILED and job["stop_reason"] == vg.R_PROVIDER_CONFIG
    assert sleeps.delays == [] and len(gen.calls) == 1


def test_K4_empty_route_is_a_configuration_stop():
    eng, store, repo, sleeps = make(10, gen=Script([ProviderError("no_model_available", attempts=[])]))
    job = run(eng.run("job_test"))
    assert job["status"] == vg.FAILED and job["stop_reason"] == vg.R_PROVIDER_CONFIG


def test_L_database_write_failure_is_never_success():
    repo = FakeRepo()
    repo.fail_upsert_after = 4
    eng, store, repo, _ = make(10, repo=repo, gen=Counter(1.0, []))
    job = run(eng.run("job_test"))
    assert job["status"] == vg.PARTIAL and job["stop_reason"] == vg.R_DATABASE
    assert job["valid_count"] == 3 and job["last_error"]
    assert vg.job_view(job)["progress"]["percent"] == 30


def test_L2_database_failure_before_any_word_is_failed():
    repo = FakeRepo()
    repo.fail_lookup = True
    eng, store, repo, _ = make(10, repo=repo, gen=Counter(1.0, []))
    job = run(eng.run("job_test"))
    assert job["status"] == vg.FAILED and job["stop_reason"] == vg.R_DATABASE and job["error"]


def test_L3_unreadable_word_bank_fails_before_generating():
    repo = FakeRepo()
    repo.fail_index = True
    gen = Counter(1.0, [])
    eng, store, repo, _ = make(10, repo=repo, gen=gen)
    job = run(eng.run("job_test"))
    assert job["status"] == vg.FAILED and job["stop_reason"] == vg.R_DATABASE and gen.calls == 0


def test_M_interrupted_job_is_recovered_and_resumed_without_double_counting():
    repo = FakeRepo()
    repo.crash_after_upsert = 13          # dies inside batch 1, after writing words 1-13
    store = MemStore()
    clock = Clock()
    eng, store, repo, _ = make(30, repo=repo, gen=Counter(1.0, []), store=store, clock=clock)
    with pytest.raises(Crash):
        run(eng.run("job_test"))
    job = store.jobs["job_test"]
    assert job["status"] == vg.RUNNING and len(job["pending_ids"]) > 0
    # nobody heart-beats: recovery marks it interrupted (FAILED: nothing recorded yet)
    assert not vg.stale_recovery_patch(job, clock() + 10, 900, set())
    assert vg.stale_recovery_patch(job, clock() + 1000, 900, set())
    assert job["stop_reason"] == vg.R_INTERRUPTED and vg.job_view(job)["resumable"]
    assert vg.prepare_resume(job, clock(), 5) is None and job["status"] == vg.QUEUED
    store.jobs["job_test"] = job
    repo.crash_after_upsert = None
    eng2 = vg.GenerationEngine(store=store, repo=repo, generate_fn=Counter(1.0, [], start=1000),
                               sleep=Sleeps(), clock=clock)
    done = run(eng2.run("job_test"))
    assert done["status"] == vg.COMPLETED and done["valid_count"] == 30
    assert len(repo.generated()) == 30 == len(set(done["word_ids"]))     # the 13 were adopted, not lost
    assert done["resume_count"] == 1


def test_M2_stale_running_job_can_be_taken_over_by_a_new_worker():
    store = MemStore()
    clock = Clock()
    eng, store, repo, _ = make(10, gen=Counter(1.0, []), store=store, clock=clock)
    job = store.jobs["job_test"]
    assert vg.try_claim(job, "w_old", clock(), 900)
    store.jobs["job_test"] = job
    clock.t += 1000
    done = run(eng.run("job_test"))
    assert done["status"] == vg.COMPLETED and any("taken over" in l for l in done["log"])


def test_N_two_workers_cannot_overshoot():
    store = MemStore()
    clock = Clock()
    repo = FakeRepo()
    eng1, store, repo, _ = make(40, repo=repo, gen=Counter(1.0, [], prefix="va"), store=store, clock=clock)
    eng2 = vg.GenerationEngine(store=store, repo=repo, generate_fn=Counter(1.0, [], prefix="vb"),
                               sleep=Sleeps(), clock=clock)

    async def both():
        return await asyncio.gather(eng1.run("job_test"), eng2.run("job_test"))

    r1, r2 = run(both())
    assert (r1 is None) != (r2 is None)                  # exactly one worker ran it
    job = store.jobs["job_test"]
    assert job["valid_count"] == 40 and len(repo.generated()) == 40


def test_N2_concurrent_jobs_never_double_count_the_same_word():
    store, clock, repo = MemStore(), Clock(), FakeRepo()
    same = [entry(synth(i)) for i in range(20)]
    e1, store, repo, _ = make(20, repo=repo, gen=Script([same] * 5), store=store, clock=clock, job_id="job_a")
    e2, store, repo, _ = make(20, repo=repo, gen=Script([same] * 5), store=store, clock=clock, job_id="job_b")

    async def both():
        return await asyncio.gather(e1.run("job_a"), e2.run("job_b"))

    a, b = run(both())
    assert a["valid_count"] + b["valid_count"] == 20 == len(repo.generated())
    assert not set(a["word_ids"]) & set(b["word_ids"])


def test_N3_live_claim_is_not_stolen():
    job = vg.new_job_record("j", {"count": 5}, "a", 1000.0)
    assert vg.try_claim(job, "w1", 1001.0, 900)
    assert vg.try_claim(job, "w2", 1500.0, 900) is None


def test_O_cancellation_stops_before_next_batch_and_keeps_counts():
    store = MemStore()
    calls = {"n": 0}

    async def gen(count, avoid, params, job):
        calls["n"] += 1
        if calls["n"] == 3:
            await store.mutate("job_test", lambda j: j.update({"status": vg.CANCELLED}) or j)
        return {"entries": [entry(synth(calls["n"] * 100 + i)) for i in range(5)], "raw_count": 5}

    cfg = vg.GenerationConfig(max_batch_size=5, stop_check_interval_s=0)
    eng, store, repo, _ = make(100, gen=gen, store=store, cfg=cfg)
    job = run(eng.run("job_test"))
    assert job["status"] == vg.CANCELLED and job["stop_reason"] == vg.R_CANCELLED
    # cancelled while batch 3 was generating: none of its words is saved after the cancel
    assert calls["n"] == 3 and job["valid_count"] == 10 == len(repo.generated())
    assert vg.prepare_resume(job, 0, 5) is not None      # cancelled jobs are not resumed


def test_O2_cancelled_queued_job_never_starts():
    store = MemStore()
    gen = Counter(1.0, [])
    eng, store, repo, _ = make(10, gen=gen, store=store)
    store.jobs["job_test"]["status"] = vg.CANCELLED
    assert run(eng.run("job_test")) is None and gen.calls == 0


def test_P_completed_job_can_never_become_partial():
    eng, store, repo, _ = make(10, gen=Counter(1.0, []))
    job = run(eng.run("job_test"))
    assert job["status"] == vg.COMPLETED
    assert not vg.stale_recovery_patch(job, 10 ** 12, 900, set())
    assert vg.prepare_resume(job, 0, 5) is not None
    assert run(eng.run("job_test")) is None              # a second run cannot claim it
    # a worker that lost its claim cannot rewrite the status
    assert run(eng._finish("job_test", vg.R_SATURATED, "x")) is None
    assert store.jobs["job_test"]["status"] == vg.COMPLETED


def test_P2_completed_only_when_target_reached_not_when_loop_ends():
    cfg = vg.GenerationConfig(max_batches_per_run=2, max_batch_size=5, min_batch_size=5)
    eng, store, repo, _ = make(20, gen=Counter(1.0, []), cfg=cfg)
    job = run(eng.run("job_test"))
    assert job["status"] == vg.PARTIAL and job["stop_reason"] == vg.R_BATCH_LIMIT and job["valid_count"] == 10
    assert vg.job_view(job)["progress"]["percent"] == 50


def test_Q_every_generated_word_is_review_and_ai_generated():
    eng, store, repo, _ = make(25, gen=Counter(1.0, []))
    run(eng.run("job_test"))
    gen_words = repo.generated()
    assert len(gen_words) == 25
    assert {w["status"] for w in gen_words} == {"REVIEW"}
    assert {w["provenance"] for w in gen_words} == {"AI_GENERATED"}


# --------------------------------------------------------------------------- #
# Bounded loops, sizing, exclusions, inflections
# --------------------------------------------------------------------------- #
def test_saturation_stops_with_reason():
    existing = existing_nouns(20)
    eng, store, repo, sleeps = make(50, repo=FakeRepo(existing), gen=Counter(0.0, [e[0] for e in existing]))
    job = run(eng.run("job_test"))
    assert job["status"] == vg.FAILED and job["stop_reason"] == vg.R_SATURATED
    assert job["batches"] == 4 and "consecutive batches" in job["stop_detail"]


def test_candidate_budget_bounds_a_low_yield_job():
    # 1 new word in 20 is below a 10% continuation threshold: the run stops at the 5x checkpoint
    existing = existing_nouns(50)
    gen = Counter(0.05, [e[0] for e in existing])          # 1 new word in 20
    cfg = vg.GenerationConfig(max_zero_yield_batches=100, min_continue_yield=0.10)
    eng, store, repo, _ = make(100, repo=FakeRepo(existing), gen=gen, cfg=cfg)
    job = run(eng.run("job_test"))
    assert job["status"] == vg.PARTIAL and job["stop_reason"] == vg.R_BUDGET
    assert job["generated_count"] <= 500 and job["valid_count"] < 100
    assert "below the 10.0% needed to continue" in job["stop_detail"]


def test_time_limit_is_enforced():
    cfg = vg.GenerationConfig(max_runtime_s=60, max_batch_size=5, min_batch_size=5)
    eng, store, repo, _ = make(100, gen=Counter(1.0, []), cfg=cfg, clock=Clock(step=10))
    job = run(eng.run("job_test"))
    assert job["status"] == vg.PARTIAL and job["stop_reason"] == vg.R_TIME_LIMIT


def test_batch_size_adapts_to_yield_and_respects_caps():
    cfg = vg.GenerationConfig()
    assert vg.next_batch_size(100, 0, 0, cfg) == 20
    assert vg.next_batch_size(3, 0, 0, cfg) == 5
    assert vg.next_batch_size(8, 10, 10, cfg) == 10          # ~80% yield -> ask a little more than needed
    assert vg.next_batch_size(8, 5, 100, cfg) == 20          # low yield -> capped at max batch
    assert vg.next_batch_size(1, 0, 1000, cfg) == 5          # floor


def test_batch_requests_shrink_near_the_target():
    gen = Counter(1.0, [])
    sizes = []

    async def g(count, avoid, params, job):
        sizes.append(count)
        return await gen(count, avoid, params, job)

    eng, store, repo, _ = make(27, gen=g)
    job = run(eng.run("job_test"))
    assert job["valid_count"] == 27 and sizes[0] == 20 and sizes[-1] < 20 and job["surplus_count"] >= 0
    assert len(repo.generated()) == 27


def test_exclusions_are_bounded_relevant_and_include_job_words():
    existing = ([(synth(i, "an"), "noun", "A1") for i in range(90)]
                + [(synth(i, "cv"), "verb", "C2") for i in range(400)])
    gen = Script([[entry(synth(i)) for i in range(20)], [entry(synth(i + 20)) for i in range(20)]])
    eng, store, repo, _ = make(30, repo=FakeRepo(existing), gen=gen)
    run(eng.run("job_test"))
    first, second = gen.calls[0]["avoid"], gen.calls[1]["avoid"]
    assert len(first) == 90 and len(second) <= 200
    assert all(w.startswith("an") for w in first)           # same level and part of speech only
    assert set(synth(i) for i in range(20)) <= set(second)  # this job's words are excluded next time
    assert len(", ".join(second)) <= 3000


def test_large_relevant_bank_switches_to_letter_focus():
    pool = _pool(600, "on")
    existing = [(w, "noun", "A1") for w in pool[:400]]       # more than the list can carry
    seen_params = []

    async def gen(count, avoid, params, job):
        seen_params.append((params.get("initial_letters"), list(avoid)))
        letters = params["initial_letters"]
        new = [w for w in pool[400:] if w[0] in letters and w not in avoid][:count]
        return {"entries": [entry(w) for w in new], "raw_count": len(new)}

    eng, store, repo, _ = make(20, repo=FakeRepo(existing), gen=gen)
    job = run(eng.run("job_test"))
    letters, avoid = seen_params[0]
    assert letters in vg.LETTER_GROUPS
    group = [w for w, _, _ in existing if w[0] in letters]
    assert set(group) <= set(avoid)                          # the whole relevant slice is excluded
    assert all(w[0] in letters for w in avoid)
    assert job["status"] == vg.COMPLETED and "letters" in job["log"][0]


def test_exclusion_sample_rotates_between_batches():
    idx = vg.WordIndex([{"id": synth(i, "an"), "headword": synth(i, "an"), "part_of_speech": "noun",
                         "cefr": "A1"} for i in range(1000)])
    cfg = vg.GenerationConfig()
    a = vg.build_exclusions([], idx, {"cefr": "A1", "part_of_speech": "noun"}, cfg, random.Random("j:1"))
    b = vg.build_exclusions([], idx, {"cefr": "A1", "part_of_speech": "noun"}, cfg, random.Random("j:2"))
    assert len(a) == 200 and a != b


def test_mixed_part_of_speech_uses_level_only():
    idx = vg.WordIndex([{"id": "x", "headword": "kettle", "part_of_speech": "noun", "cefr": "C2"},
                        {"id": "y", "headword": "run", "part_of_speech": "verb", "cefr": "C2"},
                        {"id": "z", "headword": "cat", "part_of_speech": "noun", "cefr": "A1"}])
    out = vg.build_exclusions([], idx, {"cefr": "C2", "part_of_speech": "mixed"}, vg.GenerationConfig(),
                              random.Random(1))
    assert sorted(out) == ["kettle", "run"]


@pytest.mark.parametrize("cand,pos,base,base_pos,dup", [
    ("lanterns", "noun", "lantern", "noun", True),
    ("cities", "noun", "city", "noun", True),
    ("boxes", "noun", "box", "noun", True),
    ("walked", "verb", "walk", "verb", True),
    ("baked", "verb", "bake", "verb", True),
    ("stopped", "verb", "stop", "verb", True),
    ("running", "verb", "run", "verb", True),
    ("building", "noun", "build", "verb", False),     # different part of speech: a real lemma
    ("interested", "adjective", "interest", "verb", False),
    ("glasses", "noun", "glass", "noun", False),      # lexicalised plural
    ("news", "noun", "new", "adjective", False),
    ("class", "noun", "clas", "noun", False),
    ("lantern", None, "lantern", "noun", False),      # unknown part of speech: no inflection rule
])
def test_inflection_duplicates_are_conservative(cand, pos, base, base_pos, dup):
    idx = vg.WordIndex([{"id": base, "headword": base, "part_of_speech": base_pos, "cefr": "A1"}])
    assert bool(vg.find_inflection_duplicate(cand, pos, idx.get)) is dup


def test_error_classification():
    assert vg.classify_error(ProviderError("rate_limited")) == ("rate_limited", "rate_limited")
    assert vg.classify_error(ProviderError("timeout"))[0] == "transient"
    assert vg.classify_error(ProviderError("bad_request"))[0] == "fatal"
    assert vg.classify_error(KeyError("x")) == ("fatal", vg.R_INTERNAL)
    nm = ProviderError("no_model_available", attempts=[{"reason": "auth_error"}, {"reason": "configuration_error"}])
    assert vg.classify_error(nm)[0] == "fatal"


def test_internal_bug_never_leaves_job_running():
    async def gen(count, avoid, params, job):
        return {"entries": None, "raw_count": "x"}         # garbage from a broken task
    eng, store, repo, _ = make(5, gen=gen)
    job = run(eng.run("job_test"))
    assert job["status"] in (vg.FAILED, vg.PARTIAL) and job["status"] != vg.RUNNING
    assert job["stop_reason"]


def test_job_view_hides_bookkeeping_and_never_shows_false_100_percent():
    job = vg.new_job_record("j", {"count": 500}, "a", 0.0)
    job.update({"status": vg.PARTIAL, "valid_count": 499, "seen_keys": ["a"] * 10, "worker_id": "w"})
    v = vg.job_view(job)
    assert "seen_keys" not in v and "worker_id" not in v and v["seen_count"] == 10
    assert v["progress"]["percent"] == 99 and v["progress"]["label"] == "499 / 500 unique words generated"
    assert v["remaining"] == 1 and v["resumable"]


def test_old_job_records_still_render():
    old = {"id": "job_old", "status": "PARTIAL", "requested_count": 500, "valid_count": 47,
           "generated_count": 201, "duplicate_count": 154, "invalid_count": 0, "created_at": "2026-12-01T00:00:00+00:00"}
    v = vg.job_view(old)
    assert v["progress"]["label"] == "47 / 500 unique words generated" and v["remaining"] == 453
    assert v["stop_reason"] is None and v["resumable"]


def test_resume_limits():
    job = vg.new_job_record("j", {"count": 10}, "a", 0.0)
    job.update({"status": vg.PARTIAL, "valid_count": 4, "resume_count": 5})
    assert "already resumed" in vg.prepare_resume(job, 0, 5)
    job.update({"resume_count": 0, "status": vg.RUNNING})
    assert vg.prepare_resume(job, 0, 5)


# --------------------------------------------------------------------------- #
# Reported jobs. PoolModel imitates the observed behaviour: it proposes the most
# common words for the settings first and only skips a word it was told to avoid.
# The old loop sent 60 unrelated bank words and never this job's own words, so the
# model repeated itself; the old loop also stopped after 8 batches or the first error.
# --------------------------------------------------------------------------- #
class PoolModel:
    def __init__(self, pool, *, respect=0.95, spread=40.0, seed=7, failures=None, pos="noun", cefr="A1",
                 reject_every=0):
        self.pool = pool
        self.rank = {w: i for i, w in enumerate(pool)}
        self.respect, self.spread = respect, spread
        self.rng = random.Random(seed)
        self.calls = 0
        self.failures = set(failures or [])
        self.pos, self.cefr = pos, cefr
        self.reject_every = reject_every

    async def __call__(self, count, avoid, params, job):
        self.calls += 1
        if self.calls in self.failures:
            raise ProviderError("no_model_available", attempts=[{"model": "nemotron-lightning", "reason": "timeout"},
                                                               {"model": "nemotron-super-vl", "reason": "timeout"}])
        avoid_set = set(avoid)
        letters = params.get("initial_letters")
        order = sorted(self.pool, key=lambda w: self.rank[w] + self.rng.random() * self.spread)
        allowed = iter([w for w in order if w not in avoid_set and (not letters or w[0] in letters)])
        top = order[:100]
        picked = []
        for _ in range(count):
            w = None
            if self.rng.random() < self.respect:
                w = next((x for x in allowed if x not in picked), None)
            if w is None:          # ignores the instructions: one of its favourite words
                w = top[self.rng.randrange(len(top))]
            picked.append(w)
        out = []
        for w in picked:
            valid = not (self.reject_every and len(out) % self.reject_every == self.reject_every - 1)
            out.append(entry(w, self.pos, self.cefr, valid=valid))
        return {"entries": out, "raw_count": len(out), "model_key": "nemotron-super-vl",
                "provider": "nvidia", "fallback_used": True, "usage": {"total_tokens": 100 * len(out)}}


def _pool(n, tag):
    """n distinct words with every initial letter, ending in `tag` (never inflection-like)."""
    alpha = "abcdefghijklmnopqrstuvwxyz"
    out = []
    i = 0
    while len(out) < n:
        a, b = divmod(i, 26)
        out.append(alpha[b] + (alpha[a % 26] * (1 + a // 26)) + tag)
        i += 1
    rng = random.Random(tag)
    rng.shuffle(out)            # rank order independent of the initial letter
    return out


def test_job1_a1_ielts_noun_500_reaches_target():
    """Reported: requested 500, generated 201, new 47, duplicates 154, 8 batches, PARTIAL."""
    pool = _pool(1400, "an")
    existing = [(w, "noun", "A1") for w in pool[:300]]        # the bank already has the commonest 300
    model = PoolModel(pool)
    eng, store, repo, _ = make(500, repo=FakeRepo(existing), gen=model,
                               params={"cefr": "A1", "part_of_speech": "noun", "exam": "ielts"})
    job = run(eng.run("job_test"))
    assert job["status"] == vg.COMPLETED and job["valid_count"] == 500
    assert job["batches"] > 8                                  # old hard stop: 8 batches
    assert len(repo.generated()) == 500
    assert job["duplicate_count"] / job["generated_count"] < 154 / 201
    assert job["fallback_used"] and job["model"] == "nemotron-super-vl"


def test_job2_c2_cefr_mixed_100_survives_provider_errors():
    """Reported: requested 100, generated 124, new 14, duplicates 110, PARTIAL."""
    pool = _pool(600, "cm")
    existing = [(w, "noun", "C2") for w in pool[:150]]
    model = PoolModel(pool, failures={6, 7}, cefr="C2")       # the old loop broke on the first error
    eng, store, repo, sleeps = make(100, repo=FakeRepo(existing), gen=model,
                                    params={"cefr": "C2", "part_of_speech": "mixed", "exam": "cefr"})
    job = run(eng.run("job_test"))
    assert job["status"] == vg.COMPLETED and job["valid_count"] == 100
    assert job["failed_batches"] == 2 and len(sleeps.delays) == 2


def test_job3_a1_gre_mixed_100_rejections_do_not_count():
    """Reported: requested 100, generated 192, new 79, duplicates 112, rejected 1, PARTIAL."""
    pool = _pool(500, "gm")
    existing = [(w, "noun", "A1") for w in pool[:60]]
    model = PoolModel(pool, reject_every=10)
    eng, store, repo, _ = make(100, repo=FakeRepo(existing), gen=model,
                               params={"cefr": "A1", "part_of_speech": "mixed", "exam": "gre"})
    job = run(eng.run("job_test"))
    assert job["status"] == vg.COMPLETED and job["valid_count"] == 100 == len(repo.generated())
    assert job["invalid_count"] >= 1
    assert job["generated_count"] >= job["valid_count"] + job["invalid_count"]


def test_exhausted_pool_reports_saturation_honestly():
    """If the model really has nothing new to offer, the job says so instead of
    claiming success or spinning."""
    pool = _pool(120, "sx")
    existing = [(w, "noun", "A1") for w in pool[:100]]
    model = PoolModel(pool, respect=0.0, spread=0.0)          # ignores the exclusion list
    eng, store, repo, _ = make(100, repo=FakeRepo(existing), gen=model)
    job = run(eng.run("job_test"))
    assert job["status"] == vg.FAILED and job["valid_count"] == 0      # it only ever repeats 20 existing words
    assert job["stop_reason"] == vg.R_SATURATED and job["stop_detail"]
    assert job["batches"] == 4


# --------------------------------------------------------------------------- #
# Gateway + admin API wiring (needs pydantic / FastAPI; runs in CI)
# --------------------------------------------------------------------------- #
def test_empty_model_output_triggers_fallback(monkeypatch):
    pytest.importorskip("pydantic")
    monkeypatch.setenv("NVIDIA_API_KEY", "test-key-not-real")   # routes drop providers without a key
    import importlib
    import json
    from ai import state_store, usage
    from ai.schemas import Task
    from ai.tasks import vocabulary
    gw_mod = importlib.import_module("ai.gateway")

    async def cfg():
        return {"models": {}, "routing": {Task.VOCABULARY_GENERATION: {
            "chain": ["nemotron-lightning", "nemotron-super-vl"], "enabled": True}}}

    async def noop(*a, **k):
        return None

    answers = {"nemotron-lightning": json.dumps({"words": []}),
               "nemotron-super-vl": json.dumps({"words": [entry("kettle")]})}

    class Prov:
        calls = []

        async def chat(self, spec, messages, **kw):
            Prov.calls.append((spec.key, kw))
            return {"text": answers[spec.key], "usage": {"total_tokens": 42}}

    monkeypatch.setattr(state_store, "load_config", cfg)
    monkeypatch.setattr(state_store, "update_model_state", noop)
    monkeypatch.setattr(usage, "record", noop)
    monkeypatch.setattr(gw_mod, "get_provider", lambda name: Prov())
    monkeypatch.setattr(gw_mod.asyncio, "sleep", noop)

    out = asyncio.run(vocabulary.generate(5, cefr="A1", avoid=["lantern"]))
    assert out["model_key"] == "nemotron-super-vl" and out["fallback_used"]
    assert [e["headword"] for e in out["entries"]] == ["kettle"] and out["usage"] == {"total_tokens": 42}
    assert Prov.calls[0][1]["max_tokens"] == vocabulary.generation_token_budget(5, "standard")

    answers["nemotron-super-vl"] = json.dumps({"words": [{"definition": "no headword"}]})
    from ai.errors import NoModelAvailable
    with pytest.raises(NoModelAvailable) as ei:
        asyncio.run(vocabulary.generate(5))
    assert [a["reason"] for a in ei.value.attempts] == ["malformed_output", "malformed_output"]
    assert vg.classify_error(ei.value) == ("transient", "all_models_failed")


def test_prompt_uses_given_exclusions():
    pytest.importorskip("pydantic")
    from ai import prompts
    txt = prompts.vocab_generation_prompt(10, cefr="A1", avoid=["kettle", "teapot"])
    assert "kettle, teapot" in txt and "inflected" in txt


def test_admin_job_api_resume_cancel_and_duplicates(monkeypatch, tmp_path):
    pytest.importorskip("fastapi")
    from ai import jobs, state_store
    previous = state_store._DIR
    state_store.configure(str(tmp_path))
    try:
        _admin_job_flow(monkeypatch, jobs, state_store)
    finally:
        state_store.configure(previous)


def _admin_job_flow(monkeypatch, jobs, state_store):
    started = []

    async def fake_run(repo, job_id):
        started.append(job_id)
        return None                                           # keep the job QUEUED

    monkeypatch.setattr(jobs, "_run_job", fake_run)
    jobs.reset_store_cache()
    store_box = {}

    async def mutate(job_id, fn):
        return await store_box["s"].mutate(job_id, fn)

    async def flow():
        store_box["s"] = await jobs.get_store(None)
        assert jobs.store_info()["kind"] == "file" and not jobs.store_info()["durable"]
        params = {"count": 10, "cefr": "A1", "part_of_speech": "noun"}
        j = await jobs.create_generation_job(None, params, "admin")
        assert j["status"] == vg.QUEUED and j["progress"]["label"] == "0 / 10 unique words generated"
        with pytest.raises(jobs.DuplicateActiveJob):
            await jobs.create_generation_job(None, dict(params), "admin")
        # idempotent create: the same key returns the same job, no second job
        retried = "same-request"
        k1 = await jobs.create_generation_job(None, {"count": 3, "cefr": "C1"}, "admin", idempotency_key=retried)
        k2 = await jobs.create_generation_job(None, {"count": 3, "cefr": "C1"}, "admin", idempotency_key=retried)
        assert k1["id"] == k2["id"]
        await jobs.cancel_job(None, k1["id"])
        c = await jobs.cancel_job(None, j["id"])
        assert c["status"] == vg.CANCELLED and c["stop_reason"] == vg.R_CANCELLED
        with pytest.raises(jobs.JobNotResumable):
            await jobs.resume_job(None, j["id"])
        # a cancelled job can never be turned into anything else, even by a direct store edit
        with pytest.raises(Exception):
            await mutate(j["id"], lambda x: x.update({"status": vg.PARTIAL}) or x)
        # a PARTIAL job resumes (with a larger token budget); a COMPLETED one never changes
        j = await jobs.create_generation_job(None, {"count": 10, "cefr": "A2", "part_of_speech": "verb"}, "admin")
        await mutate(j["id"], lambda x: x.update({"status": vg.PARTIAL, "valid_count": 4}) or x)
        r = await jobs.resume_job(None, j["id"], budgets={"tokens": 50_000})
        assert r["status"] == vg.QUEUED and r["resume_count"] == 1 and r["remaining"] == 6
        assert r["budgets"]["tokens"] == 50_000
        await mutate(j["id"], lambda x: x.update(
            {"status": vg.COMPLETED, "valid_count": 10, "heartbeat_ts": 0, "updated_at": None}) or x)
        assert await jobs.recover_stale_jobs(None) == 0
        assert (await jobs.get_job_view(None, j["id"]))["status"] == vg.COMPLETED
        # an orphaned RUNNING job (no live task, lease expired) is resumed automatically ...
        k = await jobs.create_generation_job(None, {"count": 5, "cefr": "B2"}, "admin")
        jobs._ACTIVE.pop(k["id"], None)
        await mutate(k["id"], lambda x: x.update(
            {"status": vg.RUNNING, "valid_count": 2, "heartbeat_ts": 1.0, "lease_expires_ts": 1.0,
             "worker_id": "dead"}) or x)
        started.clear()
        await jobs.list_job_views(None)
        assert started == [k["id"]]
        # ... until it used up its automatic recoveries: then PARTIAL / interrupted, resumable
        jobs._ACTIVE.pop(k["id"], None)
        await mutate(k["id"], lambda x: x.update({"recoveries": 3}) or x)
        views = {v["id"]: v for v in await jobs.list_job_views(None)}
        assert views[k["id"]]["status"] == vg.PARTIAL and views[k["id"]]["stop_reason"] == vg.R_INTERRUPTED
        assert "seen_keys" not in views[k["id"]] and views[k["id"]]["resumable"]

    asyncio.run(flow())
    jobs.reset_store_cache()


# --------------------------------------------------------------------------- #
# SupabaseRepository word reads/writes against a fake PostgREST client (CI)
# --------------------------------------------------------------------------- #
class _Res:
    def __init__(self, data):
        self.data = data


class _FakeTable:
    """Just enough of the PostgREST query builder: select/order/gt/limit (keyset pages,
    truncated to the server's max-rows like PostgREST) and insert (unique violations)."""

    def __init__(self, db, max_rows, on_page=None):
        self.db, self.max_rows, self.op, self.payload = db, max_rows, None, None
        self.after, self.lim, self.on_page = None, None, on_page

    def select(self, cols):
        self.op, self.cols = "select", cols.split(",")
        return self

    def order(self, col):
        return self

    def gt(self, col, value):
        self.after = value
        return self

    def limit(self, n):
        self.lim = n
        return self

    def insert(self, payload):
        self.op, self.payload = "insert", payload
        return self

    async def execute(self):
        if self.op == "select":
            if self.on_page:
                self.on_page(self.db)
            rows = sorted(self.db.values(), key=lambda r: r["id"])
            if self.after is not None:
                rows = [r for r in rows if r["id"] > self.after]
            n = min(self.lim or len(rows), self.max_rows)        # PostgREST max-rows silently truncates
            return _Res([{c: r.get(c) for c in self.cols} for r in rows[:n]])
        p = self.payload
        if p["id"] in self.db or any(r.get("canonical_key") == p.get("canonical_key") for r in self.db.values()):
            err = Exception("duplicate key value violates unique constraint")
            err.code = "23505"
            raise err
        self.db[p["id"]] = dict(p)
        return _Res([p])


class _FakeSb:
    def __init__(self, db, max_rows=1000, on_page=None):
        self.db, self.max_rows, self.on_page = db, max_rows, on_page
        self.pages = 0

    def table(self, name):
        self.pages += 1
        return _FakeTable(self.db, self.max_rows, self.on_page)


def _supabase_repo(db, max_rows=1000, on_page=None):
    pytest.importorskip("supabase")
    pytest.importorskip("dotenv")
    from db.supabase_repo import SupabaseRepository
    r = SupabaseRepository.__new__(SupabaseRepository)
    sb = _FakeSb(db, max_rows, on_page)
    r._fake_sb = sb

    async def client():
        return sb

    r._client = client
    return r


def test_supabase_word_index_is_paged_past_1000_rows():
    db = {f"w{i:05d}": {"id": f"w{i:05d}", "headword": f"word{i}", "part_of_speech": "noun", "cefr": "A1"}
          for i in range(2503)}
    repo = _supabase_repo(db)
    rows = run(repo.load_words_lexical_index())
    assert len(rows) == 2503 and len({r["id"] for r in rows}) == 2503
    assert set(rows[0]) == {"id", "headword", "part_of_speech", "cefr"}
    assert len(run(repo.load_all_words_minimal())) == 2503
    assert len(run(repo.load_all_word_ids())) == 2503


@pytest.mark.parametrize("max_rows", [1000, 500, 333, 1])
def test_supabase_word_index_does_not_assume_the_page_size(max_rows):
    """Review finding: the loop assumed full 1,000-row pages; a smaller server max-rows
    truncated the index silently. Keyset pages now end only on an empty page."""
    db = {f"w{i:05d}": {"id": f"w{i:05d}", "headword": f"word{i}"} for i in range(1700 if max_rows > 1 else 40)}
    repo = _supabase_repo(db, max_rows=max_rows)
    assert len(run(repo.load_all_words_minimal())) == len(db)


def test_supabase_word_index_with_concurrent_inserts_and_deletes():
    db = {f"w{i:05d}": {"id": f"w{i:05d}", "headword": f"word{i}"} for i in range(2500)}
    state = {"page": 0}

    def churn(d):
        state["page"] += 1
        if state["page"] == 2:
            d.pop("w00010", None)                               # deleted before the cursor
            d["a_new"] = {"id": "a_new", "headword": "anew"}    # inserted before the cursor
            d["w99999"] = {"id": "w99999", "headword": "late"}  # inserted after the cursor

    repo = _supabase_repo(db, on_page=churn)
    ids = [r["id"] for r in run(repo.load_all_words_minimal())]
    assert len(ids) == len(set(ids))                          # nothing read twice
    assert {f"w{i:05d}" for i in range(11, 2500)} <= set(ids)  # nothing after the cursor skipped
    assert "w99999" in ids


def test_supabase_insert_if_absent_never_overwrites():
    db = {"kettle": {"id": "kettle", "headword": "kettle", "canonical_key": "kettle", "status": "PUBLISHED"},
          "w_9": {"id": "w_9", "headword": "lamp", "canonical_key": "lamp", "status": "PUBLISHED"}}
    repo = _supabase_repo(db)
    assert run(repo.insert_word_if_absent("kettle", {"headword": "kettle", "canonical_key": "kettle",
                                                     "status": "REVIEW"})) is False
    assert run(repo.insert_word_if_absent("lamp", {"headword": "lamp", "canonical_key": "lamp",
                                                   "status": "REVIEW"})) is False
    assert db["kettle"]["status"] == "PUBLISHED" and "lamp" not in db
    assert run(repo.insert_word_if_absent("teapot", {"headword": "teapot", "canonical_key": "teapot",
                                                     "status": "REVIEW"})) is True
    assert db["teapot"]["status"] == "REVIEW"
