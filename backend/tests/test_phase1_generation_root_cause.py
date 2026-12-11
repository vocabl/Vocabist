"""Phase 1 root cause of the reported PARTIAL generation jobs, reproduced in isolation.

OLD_RUN_JOB below is the job loop from `main` (backend/ai/jobs.py::_run_job before
f3bb76d), copied line for line except that persistence and the model call are injected.
The old prompt builder sent `avoid[:60]`. A scripted model reproduces the three reported
jobs; nothing here calls a provider or a database (MOCKED).

Reported:
  Job 1  500 requested, 201 candidates, 47 new, 154 duplicates, 8 batches, PARTIAL
  Job 2  100 requested, 124 candidates, 14 new, 110 duplicates, PARTIAL
  Job 3  100 requested, 192 candidates, 79 new, 112 duplicates, 1 rejected, PARTIAL
"""
import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from content_ingest import bulk_ingest  # noqa: E402
from test_vocab_generation import FakeRepo, entry, synth  # noqa: E402


class AIError(Exception):
    code = "no_model_available"


async def OLD_RUN_JOB(repo, params, generate):
    """main:backend/ai/jobs.py::_run_job (state writes replaced by a returned dict)."""
    requested = params["count"]
    existing = await repo.load_all_words_minimal()
    avoid = [w.get("headword", "") for w in existing if w.get("headword")]
    created_ids, log = [], []
    generated = valid = invalid = dup = 0
    batch_size = min(25, max(1, requested))
    max_batches = 8
    batch = 0
    while valid < requested and batch < max_batches:
        batch += 1
        need = min(batch_size, requested - valid + 3)  # slight over-ask to absorb dupes/rejects
        try:
            gen = await generate(need, avoid[:60])      # the old prompt: ", ".join(avoid[:60])
        except AIError as e:
            log.append(f"batch {batch}: generation failed ({e.code})")
            break
        entries = gen.get("entries", [])
        generated += len(entries)
        if not entries:
            log.append(f"batch {batch}: no usable entries")
            continue
        result = await bulk_ingest(repo, entries, provenance="AI_GENERATED")
        valid += result.get("created", 0)
        dup += result.get("exists", 0)
        invalid += result.get("rejected", 0)
        for item in result.get("results", []):
            if item.get("action") == "created" and item.get("id"):
                created_ids.append(item["id"])
                avoid.append(item.get("headword", ""))
    status = "FAILED" if valid == 0 else "PARTIAL" if valid < requested else "COMPLETED"
    return {"status": status, "generated": generated, "valid": valid, "dup": dup, "invalid": invalid,
            "batches": batch, "log": log, "avoid_len": len(avoid)}


class FavouritesModel:
    """Proposes its favourite (most common) words first and skips only what the prompt
    excludes - the behaviour behind the duplicate rates. `new_per_batch` new words, the rest
    repeats of words it already proposed in earlier batches or bank words."""

    def __init__(self, bank_words, new_per_batch, fail_on=(), bad_every=0):
        self.bank, self.k, self.fail_on, self.bad_every = list(bank_words), new_per_batch, set(fail_on), bad_every
        self.history, self.n, self.calls, self.prompts = [], 0, 0, []

    async def __call__(self, need, avoid_in_prompt):
        self.calls += 1
        self.prompts.append(list(avoid_in_prompt))
        if self.calls in self.fail_on:
            raise AIError()
        favourites = [w for w in self.history + self.bank if w not in avoid_in_prompt]
        out = [synth(self.n + i, "rc") for i in range(min(self.k, need))]
        self.n += len(out)
        out += favourites[: need - len(out)]
        self.history = list(dict.fromkeys(self.history + out))
        es = [entry(w, valid=not (self.bad_every and i % self.bad_every == self.bad_every - 1)) for i, w in enumerate(out)]
        return {"entries": es}


def bank(n=300):
    return [(synth(i, "bk"), "noun", "A1") for i in range(n)]


def run(c):
    return asyncio.run(c)


def test_job1_stops_at_the_eight_batch_cap_with_about_200_candidates():
    b = bank()
    repo = FakeRepo(b)
    model = FavouritesModel([w for w, _, _ in b][60:], new_per_batch=6)
    r = run(OLD_RUN_JOB(repo, {"count": 500}, model))
    assert r["status"] == "PARTIAL" and r["batches"] == 8                   # hard cap, regardless of duplicates
    assert r["generated"] == 200 and r["valid"] == 48 and r["dup"] == 152    # reported: 201 / 47 / 154
    # the job's own new words were appended after the 300 bank words and never reached the prompt
    created = {w for w in model.history if w.startswith("rc")}
    assert all(not (created & set(p)) for p in model.prompts)


def test_job2_first_provider_error_ends_the_job():
    b = bank()
    repo = FakeRepo(b)
    model = FavouritesModel([w for w, _, _ in b][60:], new_per_batch=3, fail_on={6})
    r = run(OLD_RUN_JOB(repo, {"count": 100}, model))
    assert r["status"] == "PARTIAL" and r["batches"] == 6 and model.calls == 6
    assert r["generated"] == 125 and r["valid"] == 15 and r["log"][-1].startswith("batch 6: generation failed")
    # reported: 124 candidates, 14 new; the loop broke on the first AIError (no retry)


def test_job3_duplicates_and_rejects_never_count_but_the_cap_still_stops_it():
    b = bank()
    repo = FakeRepo(b)
    model = FavouritesModel([w for w, _, _ in b][60:], new_per_batch=10, bad_every=9)
    r = run(OLD_RUN_JOB(repo, {"count": 100}, model))
    assert r["status"] == "PARTIAL" and r["batches"] == 8
    assert r["generated"] == 200 and r["invalid"] >= 1 and r["valid"] + r["dup"] + r["invalid"] == r["generated"]
    # reported: 192 candidates, 79 new, 112 duplicates, 1 rejected


def test_over_ask_could_overshoot():
    repo = FakeRepo([])
    model = FavouritesModel([], new_per_batch=25)
    r = run(OLD_RUN_JOB(repo, {"count": 30}, model))
    assert r["valid"] == 33 > 30            # batch 2 asks min(25, remaining + 3) = 8 for 5 needed; all are saved
