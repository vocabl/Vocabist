"""Regression tests for the December 2026 vocabulary-generation regression
(docs/ai/VOCABULARY_GENERATION_REGRESSION.md).

Observed jobs (admin screenshots, production):
  job 1: 50 requested -> 250 candidates, 25 new, 225 duplicates (202 already in the bank, 23 repeated in the job),
         12 batches, PARTIAL candidate_budget_exhausted; Bolt failed 5 of 5 calls (degraded), Inkling 4 of 5
         (timeouts), Super VL 5 of 14, Lightning 2 of 4 (malformed output); 56,701 of 109,617 tokens on failed calls.
  job 2: 100 requested -> 104 candidates, 14 new, 5 batches, PARTIAL provider_configuration (bad_request)
         after one Super VL failure and one Bolt failure in the same batch.

Engine tests run against the real engine, the real persistence/dedup and an in-memory repository (helpers of
tests/test_vocab_generation.py). The model is simulated deterministically: it knows a frequency-ordered
vocabulary, proposes the commonest words that fit the constraints and are not in the "do not repeat" list, and
ignores the instructions for a share of its answers. Router / gateway tests need pydantic (skipped without it).
No network, no provider, no database."""
import asyncio
import os
import random
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

import pytest  # noqa: E402

import vocab_generation as vg  # noqa: E402
from test_vocab_generation import Clock, FakeRepo, ProviderError, entry, make, run  # noqa: E402

# Approximate initial-letter shares of English dictionary headwords (percent). A uniform synthetic alphabet hides
# the problem: real banks are dense under s-, c-, p-, so the old fixed letter groups overflow the exclusion list.
_FREQ = dict(s=11, c=9.5, p=8, d=6, m=5.5, b=5.5, r=5.5, a=6, e=4, f=4.5, t=5, g=3.5, h=3.5, l=3.5, i=3.5, o=2.5,
             u=2, n=2, w=2.5, j=1, k=1, q=.5, v=1.5, x=.1, y=.4, z=.3)


def _pool(n, tag, seed=1):
    """n distinct synthetic lemmas, English-like initial letters, in a fixed frequency order (index 0 = commonest).
    Never inflection-like (no -s, -ed, -ing, -er, -ly endings)."""
    rng = random.Random(f"{seed}:{tag}")
    letters = list(_FREQ)
    weights = [_FREQ[x] for x in letters]
    out, seen = [], set()
    while len(out) < n:
        w = rng.choices(letters, weights)[0] + "".join(rng.choice("aeioubcdfghlmnprt")
                                                         for _ in range(rng.randint(3, 7))) + tag
        if w not in seen and not w.endswith(("s", "ed", "ing", "er", "ly")):
            seen.add(w)
            out.append(w)
    return out


class Err(ProviderError):
    """A gateway NoModelAvailable as the engine sees it: code, per-model attempts, per-call token usage."""

    def __init__(self, attempts, code="no_model_available"):
        super().__init__(code, attempts=[{"model": m, "reason": r} for m, r in attempts])
        self.calls = [{"model": m, "ok": False, "reason": r,
                       "usage": {"prompt": 1200, "completion": 3500 if r == "malformed_output" else 0,
                                 "total": 1200 + (3500 if r == "malformed_output" else 0),
                                 "estimated": r == "timeout"}}
                      for m, r in attempts if r in ("malformed_output", "timeout")]


class Model:
    """Deterministic stand-in for a chat model asked for vocabulary.

    Knows `pool` in frequency order. For each requested word: with probability `respect` it takes the next
    commonest word that starts with an allowed letter/prefix and is not in the avoid list; otherwise it answers one
    of its 60 favourite (commonest) words that fit the prefix, excluded or not. `plan` maps a call number to an
    exception to raise instead."""

    def __init__(self, pool, *, respect=0.9, seed=3, plan=None, model_key="nemotron-super-vl", pos="noun"):
        self.pool = list(pool)
        self.respect = respect
        self.rng = random.Random(seed)
        self.plan = dict(plan or {})
        self.calls = []
        self.model_key = model_key
        self.pos = pos

    async def __call__(self, count, avoid, params, job):
        n = len(self.calls) + 1
        self.calls.append({"count": count, "avoid": list(avoid), "letters": params.get("initial_letters"),
                           "prefixes": params.get("initial_prefixes"),
                           "exclude_models": list(params.get("exclude_models") or [])})
        if n in self.plan:
            item = self.plan[n]
            if callable(item):
                item = item(params)
            if isinstance(item, BaseException):
                raise item
        allowed_p = tuple(params.get("initial_prefixes") or ()) or tuple(params.get("initial_letters") or "")
        fits = [w for w in self.pool if not allowed_p or w.startswith(allowed_p)]
        avoid_set = set(avoid)
        fresh = iter([w for w in fits if w not in avoid_set])
        fav = fits[:60] or self.pool[:60]
        out = []
        for _ in range(count):
            w = next(fresh, None) if self.rng.random() < self.respect else None
            if w is None:
                w = fav[self.rng.randrange(len(fav))]
            out.append(entry(w, self.pos))
        return {"entries": out, "raw_count": len(out), "model_key": self.model_key, "provider": "nvidia",
                "fallback_used": False,
                "calls": [{"model": self.model_key, "ok": True, "reason": None,
                           "usage": {"prompt": 1200, "completion": 160 * len(out), "total": 1200 + 160 * len(out),
                                     "estimated": False}}]}


def bank(pool, n, pos="noun", cefr="A1"):
    return [(w, pos, cefr) for w in pool[:n]]


def old_behaviour(monkeypatch, cfg=None):
    """The engine as deployed before this fix: a 5x hard candidate budget and the fixed letter groups."""
    monkeypatch.setattr(vg, "focus_groups", lambda keys, limit: [tuple(g) for g in vg.LETTER_GROUPS])
    c = cfg or vg.GenerationConfig()
    c.max_candidate_factor = c.candidate_factor
    return c


# --------------------------------------------------------------------------- 1, 2, 17: the observed jobs
def test_job1_50_words_duplicate_heavy_old_behaviour_stops_at_250_candidates(monkeypatch):
    pool = _pool(6000, "an")
    cfg = old_behaviour(monkeypatch)
    eng, store, repo, _ = make(50, repo=FakeRepo(bank(pool, 3000)), gen=Model(pool, respect=0.6), cfg=cfg)
    job = run(eng.run("job_test"))
    # the exact calculation: max(min_candidate_budget 60, ceil(50 x candidate_factor 5)) = 250
    assert job["status"] == vg.PARTIAL and job["stop_reason"] == vg.R_BUDGET
    assert job["generated_count"] == 250 and job["valid_count"] < 50
    assert job["duplicate_breakdown"]["existing"] > job["valid_count"]


def test_1_job1_50_words_duplicate_heavy_completes():
    pool = _pool(6000, "an")
    eng, store, repo, _ = make(50, repo=FakeRepo(bank(pool, 3000)), gen=Model(pool, respect=0.6))
    job = run(eng.run("job_test"))
    assert job["status"] == vg.COMPLETED and job["stop_reason"] == vg.R_TARGET
    assert job["valid_count"] == 50 == len(repo.generated()) == len(set(job["word_ids"]))


def test_2_100_words_duplicate_heavy_completes_and_beats_the_old_duplicate_rate(monkeypatch):
    pool = _pool(6000, "on")
    eng, store, repo, _ = make(100, repo=FakeRepo(bank(pool, 3000)), gen=Model(pool, respect=0.6))
    new = run(eng.run("job_test"))
    assert new["status"] == vg.COMPLETED and new["valid_count"] == 100
    with monkeypatch.context() as m:
        cfg = old_behaviour(m)
        eng, store, repo, _ = make(100, repo=FakeRepo(bank(pool, 3000)), gen=Model(pool, respect=0.6), cfg=cfg)
        old = run(eng.run("job_test"))
    rate = lambda j: j["duplicate_count"] / j["generated_count"]
    assert rate(new) < rate(old) - 0.25, (rate(new), rate(old))
    assert old["valid_count"] < 100 and old["stop_reason"] == vg.R_BUDGET


def test_17_candidate_budget_detail_is_accurate_at_the_checkpoint_and_the_hard_limit():
    pool = _pool(2000, "ik")
    # a model that only ever repeats bank words after its first few: yield collapses -> stop at the checkpoint
    cfg = vg.GenerationConfig(max_zero_yield_batches=1000)
    eng, store, repo, _ = make(20, repo=FakeRepo(bank(pool, 1990)), gen=Model(pool, respect=0.0), cfg=cfg)
    job = run(eng.run("job_test"))
    assert job["stop_reason"] == vg.R_BUDGET and job["generated_count"] == 100        # max(60, 5 x 20)
    assert "yielded 0.0% new words, below the 5.0% needed to continue" in job["stop_detail"]
    # a steady 10% yield continues past the checkpoint up to the hard limit (here 8x)
    cfg = vg.GenerationConfig(max_candidate_factor=8.0, max_zero_yield_batches=1000)

    async def ten_percent(count, avoid, params, job, n=[0]):
        out = []
        for i in range(count):
            n[0] += 1
            out.append(entry(f"zz{n[0]:05d}x" if n[0] % 10 == 0 else pool[i % 50]))
        return {"entries": out, "raw_count": len(out), "model_key": "nemotron-super-vl"}
    eng, store, repo, _ = make(100, repo=FakeRepo(bank(pool, 60)), gen=ten_percent, cfg=cfg)
    job = run(eng.run("job_test"))
    assert job["stop_reason"] == vg.R_BUDGET and job["generated_count"] == 800      # 8 x 100
    assert "hard candidate limit of this run: 800 candidate words (800 allowed: the smaller of 8x the 100 needed" \
        in job["stop_detail"]
    assert any("continuing: last batches yielded 10.0% new words" in line for line in job["log"])


# --------------------------------------------------------------------------- 3, 4, 5, 20: many batches, limits
def test_3_500_words_across_many_batches():
    pool = _pool(9000, "en")
    model = Model(pool, respect=0.7)
    eng, store, repo, _ = make(500, repo=FakeRepo(bank(pool, 3000)), gen=model)
    job = run(eng.run("job_test"))
    assert job["status"] == vg.COMPLETED and job["valid_count"] == 500 == len(repo.generated())
    assert job["batches"] > 25 and len(model.calls) == job["batches"]


def test_4_continues_beyond_five_batches_and_past_the_5x_checkpoint():
    pool = _pool(6000, "ul")
    eng, store, repo, _ = make(20, repo=FakeRepo(bank(pool, 3000)), gen=Model(pool, respect=0.3))
    job = run(eng.run("job_test"))
    assert job["status"] == vg.COMPLETED and job["batches"] > 5
    assert job["generated_count"] > 100                     # the old hard stop: max(60, 5 x 20) = 100


@pytest.mark.parametrize("cfg,reason", [
    (vg.GenerationConfig(max_batches_per_run=7, max_zero_yield_batches=1000), vg.R_BATCH_LIMIT),
    (vg.GenerationConfig(max_tokens_per_job=20000, max_zero_yield_batches=1000), vg.R_TOKEN_BUDGET),
    (vg.GenerationConfig(max_candidates_per_run=150, max_zero_yield_batches=1000), vg.R_BUDGET),
])
def test_5_stops_at_each_configured_safety_limit(cfg, reason):
    pool = _pool(6000, "ab")
    eng, store, repo, _ = make(500, repo=FakeRepo(bank(pool, 3000)), gen=Model(pool, respect=0.3), cfg=cfg)
    job = run(eng.run("job_test"))
    assert job["status"] == vg.PARTIAL and job["stop_reason"] == reason
    assert job["valid_count"] < 500
    if reason == vg.R_BATCH_LIMIT:
        assert job["batches"] + job["failed_batches"] == 7
    if reason == vg.R_TOKEN_BUDGET:
        assert job["tokens"]["total"] <= 20000
    if reason == vg.R_BUDGET:
        assert job["generated_count"] <= 150


def test_20_candidate_limits_are_computed_from_the_remaining_target():
    c = vg.GenerationConfig()
    for remaining, soft, hard in ((50, 250, 1250), (100, 500, 2500), (250, 1250, 4000), (500, 2500, 4000), (5, 60, 125)):
        assert max(c.min_candidate_budget, -(-remaining * int(c.candidate_factor) // 1)) == soft
        assert min(c.max_candidates_per_run, max(soft, int(remaining * c.max_candidate_factor))) == hard
    os.environ["VOCAB_GEN_MAX_CANDIDATE_FACTOR"] = "2"          # never below the checkpoint factor
    try:
        assert vg.GenerationConfig.from_env().max_candidate_factor == c.candidate_factor
    finally:
        del os.environ["VOCAB_GEN_MAX_CANDIDATE_FACTOR"]


# --------------------------------------------------------------------------- 8, 9, 10, 11, 18: provider failures
def test_8_a_fallbacks_bad_request_skips_that_model_instead_of_ending_the_job():
    """Job 2: Super VL failed, then Bolt answered 400 bad_request in the same batch, and the whole job stopped as
    provider_configuration. The primary did not reject the request: only that model is skipped."""
    pool = _pool(3000, "ob")
    model = Model(pool, plan={3: Err([("nemotron-super-vl", "malformed_output"), ("nemotron-bolt", "bad_request")])})
    eng, store, repo, sleeps = make(100, repo=FakeRepo(bank(pool, 300)), gen=model)
    job = run(eng.run("job_test"))
    assert job["status"] == vg.COMPLETED and job["failed_batches"] == 1
    assert "nemotron-bolt" in model.calls[3]["exclude_models"] and sleeps.delays == []
    assert any("model nemotron-bolt skipped for the rest of this run (bad_request)" in x for x in job["log"])
    assert vg.classify_error(Err([("nemotron-super-vl", "malformed_output"), ("nemotron-bolt", "bad_request")])) \
        == ("transient", "all_models_failed")


def test_18_a_primary_bad_request_is_reported_as_provider_configuration_without_retry():
    pool = _pool(500, "ub")
    model = Model(pool, plan={2: Err([("nemotron-super-vl", "bad_request")])})
    eng, store, repo, sleeps = make(100, repo=FakeRepo(), gen=model)
    job = run(eng.run("job_test"))
    assert job["status"] == vg.PARTIAL and job["stop_reason"] == vg.R_PROVIDER_CONFIG
    assert "bad_request" in job["stop_detail"] and len(model.calls) == 2 and sleeps.delays == []
    for attempts in ([("m", "configuration_error")], [("m", "auth_error")]):
        assert vg.classify_error(Err(attempts))[0] == "fatal"


def test_9_a_degraded_model_is_skipped_for_the_run_and_tried_again_after_resume():
    pool = _pool(3000, "ad")
    degraded = Err([("nemotron-super-vl", "timeout"), ("nemotron-bolt", "model_degraded"),
                    ("inkling-2-mini", "timeout")])
    model = Model(pool, plan={1: degraded})
    cfg = vg.GenerationConfig(max_batches_per_run=3)
    eng, store, repo, _ = make(200, repo=FakeRepo(bank(pool, 300)), gen=model, cfg=cfg)
    job = run(eng.run("job_test"))
    assert job["excluded_models"] == {"nemotron-bolt": "model_degraded"}
    assert all("nemotron-bolt" in c["exclude_models"] for c in model.calls[1:])
    assert job["stop_reason"] == vg.R_BATCH_LIMIT
    err = vg.prepare_resume(store.jobs["job_test"], 0, 5)
    assert err is None and store.jobs["job_test"]["excluded_models"] == {}
    n = len(model.calls)
    run(eng.run("job_test"))
    assert model.calls[n]["exclude_models"] == []              # a temporary outage does not poison the job


def test_9b_every_model_skipped_ends_as_provider_unavailable_not_configuration():
    pool = _pool(500, "eb")
    plan = {1: Err([("nemotron-super-vl", "model_degraded")]),
            2: ProviderError("no_model_available", attempts=[])}
    eng, store, repo, _ = make(20, repo=FakeRepo(), gen=Model(pool, plan=plan))
    job = run(eng.run("job_test"))
    assert job["stop_reason"] == vg.R_PROVIDER and "skipped in this run" in job["stop_detail"]
    assert "Resume later" in job["stop_detail"]


def test_10_malformed_output_shrinks_the_next_batch_and_its_tokens_are_counted_as_failed():
    pool = _pool(3000, "md")
    model = Model(pool, plan={2: Err([("nemotron-super-vl", "malformed_output"),
                                      ("nemotron-lightning", "malformed_output")])})
    eng, store, repo, _ = make(100, repo=FakeRepo(bank(pool, 300)), gen=model)
    job = run(eng.run("job_test"))
    assert job["status"] == vg.COMPLETED
    assert model.calls[1]["count"] == 20 and model.calls[2]["count"] == 10       # halved after the truncation
    assert model.calls[3]["count"] > model.calls[2]["count"]                     # and grows back
    assert job["tokens"]["failed_calls_total"] == 2 * (1200 + 3500)
    assert job["model_calls"]["nemotron-lightning"] == {"calls": 1, "failures": 1, "tokens": 4700}


def test_11_timeouts_back_off_fall_back_and_never_count_as_candidates():
    pool = _pool(3000, "tm")
    model = Model(pool, plan={1: Err([("nemotron-super-vl", "timeout"), ("inkling-2-mini", "timeout")])})
    eng, store, repo, sleeps = make(40, repo=FakeRepo(bank(pool, 300)), gen=model)
    job = run(eng.run("job_test"))
    assert job["status"] == vg.COMPLETED and job["failed_batches"] == 1 and sleeps.delays == [2.0]
    assert job["generated_count"] == sum(c["count"] for c in model.calls[1:])
    assert job["tokens"]["estimated_total"] == 2 * 1200          # prompt estimate only, flagged estimated


# --------------------------------------------------------------------------- 13, 14: duplicate exclusion
def test_13_focus_groups_make_the_exclusion_list_complete_for_the_requested_prefixes():
    pool = _pool(5000, "ex")
    idx = vg.WordIndex([{"id": w, "headword": w, "part_of_speech": "noun", "cefr": "A1"} for w in pool[:3000]])
    cfg = vg.GenerationConfig()
    params = {"cefr": "A1", "part_of_speech": "noun"}
    limit = cfg.exclusion_cap - int(cfg.exclusion_cap * cfg.exclusion_job_share)
    groups = vg.focus_groups(vg.relevant_keys(idx, params), limit)
    covered = set()
    for g in groups:
        slice_ = [k for k in vg.relevant_keys(idx, params) if k.startswith(g)]
        assert len(slice_) <= limit
        avoid = vg.build_exclusions([], idx, params, cfg, random.Random(1), prefixes=g)
        assert set(slice_) <= set(avoid)                      # every bank word the batch could repeat
        covered |= set(slice_)
    assert covered == set(vg.relevant_keys(idx, params))      # the groups cover the whole bank slice
    assert vg.focus_groups(["apple", "bear"], limit) == [tuple(g) for g in vg.LETTER_GROUPS]   # small bank: unchanged


def test_13b_no_new_word_duplicates_the_bank_whatever_the_model_answers():
    pool = _pool(3000, "dx")
    existing = bank(pool, 1500)
    eng, store, repo, _ = make(80, repo=FakeRepo(existing), gen=Model(pool, respect=0.5))
    job = run(eng.run("job_test"))
    bank_keys = {w for w, _, _ in existing}
    assert job["status"] == vg.COMPLETED
    assert not ({w["headword"] for w in repo.generated()} & bank_keys)
    assert job["duplicate_count"] == sum(job["duplicate_breakdown"].values())


def test_14_words_of_earlier_batches_are_excluded_and_never_saved_twice():
    pool = _pool(2000, "jb")
    model = Model(pool, respect=0.7)
    eng, store, repo, _ = make(120, repo=FakeRepo(bank(pool, 200)), gen=model)
    job = run(eng.run("job_test"))
    saved = [w["headword"] for w in repo.generated()]
    assert len(saved) == len(set(saved)) == 120
    later = model.calls[-1]["avoid"]
    first_batch_words = set(saved[:10])
    focus = model.calls[-1]["prefixes"] or list(model.calls[-1]["letters"] or "")
    assert {w for w in first_batch_words if not focus or w.startswith(tuple(focus))} <= set(later)


# --------------------------------------------------------------------------- 15, 16, 19: resume, status, determinism
def test_15_16_resume_continues_without_duplication_and_status_is_accurate():
    pool = _pool(4000, "rk")
    cfg = vg.GenerationConfig(max_batches_per_run=4)
    model = Model(pool, respect=0.8)
    eng, store, repo, _ = make(150, repo=FakeRepo(bank(pool, 400)), gen=model, cfg=cfg)
    job = run(eng.run("job_test"))
    assert job["status"] == vg.PARTIAL and job["stop_reason"] == vg.R_BATCH_LIMIT and 0 < job["valid_count"] < 150
    first = list(job["word_ids"])
    gen_before = job["generated_count"]
    for _ in range(5):
        if store.jobs["job_test"]["status"] == vg.COMPLETED:
            break
        assert vg.prepare_resume(store.jobs["job_test"], 0, 5) is None
        job = run(eng.run("job_test"))
    assert job["status"] == vg.COMPLETED and job["stop_reason"] == vg.R_TARGET and job["valid_count"] == 150
    assert job["word_ids"][:len(first)] == first and len(set(job["word_ids"])) == 150 == len(repo.generated())
    assert job["generated_count"] > gen_before                 # resume adds to, never re-counts, the candidates
    assert vg.final_status({"valid_count": 149, "requested_count": 150}) == vg.PARTIAL
    assert vg.final_status({"valid_count": 0, "requested_count": 150}) == vg.FAILED


def test_19_generation_and_deduplication_are_deterministic():
    pool = _pool(3000, "dt")

    def once():
        eng, store, repo, _ = make(60, repo=FakeRepo(bank(pool, 1500)), gen=Model(pool, respect=0.6, seed=11))
        j = run(eng.run("job_test"))
        return j["word_ids"], j["generated_count"], j["duplicate_breakdown"], j["log"]
    assert once() == once()


# --------------------------------------------------------------------------- 6, 7, 12: routing and budget (pydantic)
def _router(monkeypatch):
    pytest.importorskip("pydantic")
    monkeypatch.setenv("NVIDIA_API_KEY", "test-key-not-real")        # resolve_chain drops providers without a key
    from ai import router
    from ai.schemas import Task
    return router, Task


def test_6_bolt_is_never_selected_for_vocabulary_generation(monkeypatch):
    router, Task = _router(monkeypatch)
    T = Task.VOCABULARY_GENERATION
    keys = lambda c: [s.key for s in c]
    assert "nemotron-bolt" not in router.DEFAULT_ROUTING[T]
    assert "nemotron-bolt" not in keys(router.resolve_chain(T, {}))
    override = {"routing": {T: {"chain": ["nemotron-bolt", "nemotron-super-vl"], "enabled": True}},
                "models": {"nemotron-bolt": {"enabled": True}}}
    assert keys(router.resolve_chain(T, override)) == ["nemotron-super-vl"]          # an old admin override
    assert keys(router.resolve_chain(T, override, prefer_model="nemotron-bolt")) == ["nemotron-super-vl"]
    problems = router.validate_chain(T, ["nemotron-super-vl", "nemotron-bolt"])
    assert any("quarantined for vocabulary_generation" in p for p in problems)
    view = {r["task"]: r for r in router.routing_view(override)}[T]
    assert "nemotron-bolt" in view["quarantined_models"] and "degraded" in view["quarantined_models"]["nemotron-bolt"].lower()
    assert any("never called" in w for w in view["warnings"])


def test_7_bolt_remains_available_for_unrelated_tasks(monkeypatch):
    router, Task = _router(monkeypatch)
    for t in (Task.VOCABULARY_ENRICHMENT, Task.CLASSIFICATION, Task.TRANSLATION, Task.AI_COACH,
              Task.CONTENT_REVIEW, Task.PRACTICE_GENERATION):
        assert "nemotron-bolt" in [s.key for s in router.resolve_chain(t, {})], t
        assert router.validate_chain(t, ["nemotron-bolt"]) == [], t
    assert set(router.TASK_QUARANTINE) == {Task.VOCABULARY_GENERATION}


# The default chains of every other task, exactly as in the production image before PR #13 (6e56fcd). PR #13
# changes vocabulary_generation only; a change to any row below is a separate, reviewed routing decision.
OTHER_TASK_ROUTES_BEFORE_PR13 = {
    "vocabulary_enrichment": ["nemotron-bolt", "nemotron-super-vl", "nemotron-lightning"],
    "advanced_vocabulary_analysis": ["nemotron-super-vl", "nemotron-bolt"],
    "practice_generation": ["nemotron-super-vl", "nemotron-bolt", "nemotron-lightning"],
    "classification": ["nemotron-bolt", "nemotron-lightning"],
    "semantic_embedding": ["nemotron-embed-v2"],
    "translation": ["riva-translate", "nemotron-super-vl", "nemotron-bolt"],
    "multimodal_learning": ["nemotron-super-vl"],
    "long_document_analysis": ["nemotron-super-vl", "nemotron-lightning"],
    "advanced_agentic_task": ["nemotron-super-vl", "nemotron-bolt"],
    "ai_coach_advanced": ["nemotron-super-vl", "nemotron-lightning"],
    "ai_coach": ["nemotron-super-vl", "nemotron-lightning", "nemotron-bolt"],
    "speech_synthesis": ["magpie-tts"],
    "content_review": ["nemotron-super-vl", "nemotron-lightning", "nemotron-bolt"],
}


def test_7b_pr13_changes_the_vocabulary_route_only(monkeypatch):
    router, Task = _router(monkeypatch)
    assert router.DEFAULT_ROUTING[Task.VOCABULARY_GENERATION] == ["inkling-2-mini", "nemotron-lightning",
                                                                 "nemotron-super-vl"]
    others = {str(t): list(c) for t, c in router.DEFAULT_ROUTING.items() if t != Task.VOCABULARY_GENERATION}
    assert others == OTHER_TASK_ROUTES_BEFORE_PR13
    for t, chain in OTHER_TASK_ROUTES_BEFORE_PR13.items():
        # nothing is quarantined outside vocabulary_generation, so each default chain resolves unfiltered by it
        assert not any(router.quarantined(t, k) for k in chain), t


def test_12_fallback_reservations_are_settled_or_released_exactly_once(monkeypatch, tmp_path):
    pytest.importorskip("pydantic")
    import importlib
    from ai import budget, errors, health, state_store
    from ai.schemas import Task
    gw = importlib.import_module("ai.gateway")
    state_store.configure(str(tmp_path / "state"))
    monkeypatch.setenv("NVIDIA_API_KEY", "test-key-not-real")
    monkeypatch.setenv("AI_TOKEN_BUDGET_VOCABULARY_GENERATION", "100000")
    monkeypatch.setattr(gw, "RETRY_BACKOFF_S", 0.0)
    health.breaker.reset()
    budget.reset()
    calls = []
    from ai import router
    first, second, third = router.DEFAULT_ROUTING[Task.VOCABULARY_GENERATION]

    class Prov:
        async def chat(self, spec, messages, **kw):
            calls.append(spec.key)
            if spec.key == first:
                raise errors.MalformedOutput("cut off", usage={"prompt_tokens": 900, "completion_tokens": 3500,
                                                               "total_tokens": 4400})
            if spec.key == second:
                raise errors.ModelDegraded("degraded", http_status=400)
            return {"text": '{"words":[{"headword":"kettle"}]}',
                    "usage": {"prompt_tokens": 900, "completion_tokens": 200, "total_tokens": 1100}}
    monkeypatch.setattr(gw, "get_provider", lambda name: Prov())
    try:
        res = run(gw.gateway.run_json(Task.VOCABULARY_GENERATION, [{"role": "user", "content": "x"}],
                                      max_tokens=3500))
        assert calls == [first, second, third]
        assert res.model_key == third
        st = {r["task"]: r for r in run(budget.status({}, [Task.VOCABULARY_GENERATION]))}[Task.VOCABULARY_GENERATION]
        assert st["reserved_now"] == 0                         # every reservation finished
        assert st["used_today"] == 4400 + 1100                 # malformed answer billed, degraded call released
        assert [c["usage"]["total"] for c in res.calls] == [4400, 0, 1100]
        # an excluded model is not called and reserves nothing
        calls.clear()
        run(gw.gateway.run_json(Task.VOCABULARY_GENERATION, [{"role": "user", "content": "x"}], max_tokens=3500,
                                exclude_models=[first, second]))
        assert calls == [third]
    finally:
        state_store.configure()
        budget.reset()


# --------------------------------------------------------------------------- rate-limit-aware routing (config C)
class Throttled:
    """Super VL answers 429 for the first `limited` calls it receives (Retry-After `ra`), Inkling always serves."""

    def __init__(self, pool, limited=3, ra=None, all_cooling_once=False):
        self.pool, self.limited, self.ra = list(pool), limited, ra
        self.calls, self.svl_calls, self.n = [], 0, 0
        self.all_cooling_once = all_cooling_once

    async def __call__(self, count, avoid, params, job):
        ex = list(params.get("exclude_models") or [])
        self.calls.append(ex)
        if self.all_cooling_once and "nemotron-super-vl" in ex and "inkling-2-mini" in ex:
            self.all_cooling_once = False
            raise ProviderError("no_model_available", attempts=[])      # every model of the route excluded
        attempts = []
        if "nemotron-super-vl" not in ex:
            self.svl_calls += 1
            if self.svl_calls <= self.limited:
                attempts.append({"model": "nemotron-super-vl", "reason": "rate_limited", "retry_after": self.ra})
            else:
                return self._ok(count, "nemotron-super-vl", attempts)
        return self._ok(count, "inkling-2-mini", attempts)

    def _ok(self, count, model, attempts):
        out = []
        for _ in range(count):
            out.append(entry(self.pool[self.n]))
            self.n += 1
        return {"entries": out, "raw_count": len(out), "model_key": model, "attempts": attempts,
                "fallback_used": bool(attempts)}


def test_rate_limit_cooldown_is_off_by_default():
    pool = _pool(400, "rl")
    gen = Throttled(pool, limited=100)
    eng, store, repo, _ = make(60, repo=FakeRepo(), gen=gen)
    job = run(eng.run("job_test"))
    assert job["status"] == vg.COMPLETED
    assert all(c == [] for c in gen.calls)                     # Super VL is tried on every batch


def test_rate_limit_cooldown_skips_a_429_model_then_tries_it_again():
    pool = _pool(600, "rc")
    gen = Throttled(pool, limited=2)
    cfg = vg.GenerationConfig(rate_limit_cooldown_s=30.0)
    clock = Clock(step=1.0)                                     # every clock read advances 1 s
    eng, store, repo, _ = make(200, repo=FakeRepo(), gen=gen, cfg=cfg, clock=clock)
    job = run(eng.run("job_test"))
    assert job["status"] == vg.COMPLETED
    assert gen.calls[0] == [] and "nemotron-super-vl" in gen.calls[1]          # skipped after its 429
    tried_again = [i for i, c in enumerate(gen.calls) if i > 0 and "nemotron-super-vl" not in c]
    assert tried_again, "the cooldown expires and the model is tried again"
    assert gen.svl_calls >= 3 and job["models_used"].get("nemotron-super-vl")  # it serves once it recovers
    assert any("skipped while cooling down: nemotron-super-vl" in x for x in job["log"])


def test_rate_limit_cooldown_honours_retry_after_and_never_empties_the_route():
    pool = _pool(600, "ra")
    gen = Throttled(pool, limited=1, ra=10_000.0, all_cooling_once=False)
    cfg = vg.GenerationConfig(rate_limit_cooldown_s=5.0, rate_limit_cooldown_max_s=600.0)
    eng, store, repo, _ = make(100, repo=FakeRepo(), gen=gen, cfg=cfg, clock=Clock(step=1.0))
    job = run(eng.run("job_test"))
    assert job["status"] == vg.COMPLETED and gen.svl_calls == 1                # capped Retry-After (600 s) covers the job
    # every model cooling at once: the cooldowns are dropped and the batch retried, never a failed or ended job
    gen = Throttled(_pool(300, "rb"), limited=1, all_cooling_once=True)

    async def both_cool(count, avoid, params, job, g=gen):
        if "nemotron-super-vl" in (params.get("exclude_models") or []):
            params = dict(params, exclude_models=["nemotron-super-vl", "inkling-2-mini"])
        return await g(count, avoid, params, job)
    eng, store, repo, _ = make(40, repo=FakeRepo(), gen=both_cool, cfg=vg.GenerationConfig(rate_limit_cooldown_s=60.0),
                               clock=Clock(step=1.0))
    job = run(eng.run("job_test"))
    assert job["status"] == vg.COMPLETED and job["failed_batches"] == 0
    assert vg.GenerationConfig.from_env().rate_limit_cooldown_s == 0.0
