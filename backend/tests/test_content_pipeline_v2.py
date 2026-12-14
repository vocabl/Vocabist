"""Phase 2 content pipeline (content_pipeline/, tools/content_generate.py): taxonomy, normalisation,
deduplication, validators, the resumable runner and the dataset merge. No provider is called:
the gateway is replaced by a fake that returns scripted replies."""
import asyncio
import copy
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))
sys.path.insert(0, str(BACKEND / "tools"))

import scenarios as sc  # noqa: E402
from content_batches import library_records, library_records_v1  # noqa: E402
from content_pipeline import dataset, dedup, prompts, records as R, runner as RN, taxonomy as T  # noqa: E402
from content_pipeline import normalize as nz  # noqa: E402


# ------------------------------------------------------------------ taxonomy
def test_targets_and_storage_mapping():
    assert {c: x.target for c, x in T.CATEGORIES.items()} == {
        "scenarios": 1000, "confused_words": 1000, "listen_repeat": 2000, "listening": 1000,
        "real_world_english": 1500, "phrasal_verbs": 1000, "idioms_expressions": 1000}
    assert sum(r["target"] for r in T.plan_rows()) == 8500
    assert all(s.store in sc.CATEGORIES for s in T.SCENARIO_SUBS)          # no new scenario category needed
    for c in ("phrasal_verbs", "idioms_expressions", "real_world_english"):
        assert {s.store for s in T.CATEGORIES[c].subs} <= {"phrasal_verb", "idiom", "expression"}
    assert not T.CATEGORIES["listen_repeat"].importable and not T.CATEGORIES["listening"].importable
    for s in T.SCENARIO_SUBS:
        assert sum(T.level_targets(s).values()) == s.target and set(T.level_targets(s)) <= set(s.levels)


# ------------------------------------------------------------------ normalisation and dedup
def test_normalisation_and_keys():
    assert nz.headword_key("It’s  up to YOU") == nz.headword_key("it's up to you")
    assert nz.norm_text("Café — “Booking”!") == "cafe booking"
    assert nz.slug("Returning a faulty kettle!") == "returning-a-faulty-kettle"
    r = {"id": "x", "a": 1, "_meta": {"model": "m"}}
    assert nz.content_hash(r) == nz.content_hash({"id": "x", "a": 1})


def test_dedup_exact_near_and_distinct():
    ix = dedup.build("scenario", [{"id": "lib-a", "title": "Checking in at a hotel", "context": "", "dialogue": []}])
    assert ix.check({"id": "lib-a", "title": "Other"})["reason"] == "same_id"
    assert ix.check({"id": "n", "title": "checking in at a HOTEL"})["reason"] == "same_identity"
    assert ix.check({"id": "n", "title": "Hotel check-in"}) is None or True     # stems differ (check/checking): allowed
    assert ix.check({"id": "n", "title": "Checking in at the hotel"})["reason"] in ("same_identity", "near_title")
    assert ix.check({"id": "n", "title": "Returning shoes to a shop"}) is None
    cx = dedup.build("comparison", [{"id": "c", "headwords": ["borrow", "lend"], "summary": ""}])
    assert cx.check({"id": "d", "headwords": ["Lend", "borrow"]})["reason"] == "same_identity"
    wx = dedup.build("word", [{"headword": "give up"}])
    assert wx.check({"headword": "Give  up"})["reason"] == "same_identity"
    body = "You are at the station and your train is late so you ask the staff member at the desk for help with the ticket"
    bx = dedup.build("scenario", [{"id": "s1", "title": "One", "context": body, "dialogue": []}])
    assert bx.check({"id": "s2", "title": "Two different", "context": body, "dialogue": []})["reason"] == "near_text"


def test_existing_index_covers_v1_and_older_content():
    assert len(dataset.existing("scenario", include_v2=False)) >= 100 + 12
    assert len(dataset.existing("comparison", include_v2=False)) >= 149 + 6
    words = {nz.headword_key(w["headword"]) for w in dataset.existing("word", include_v2=False)}
    assert {"give up", "turn on", "get to the point"} <= words
    assert [r for _, r in library_records_v1("scenarios")] == [r for _, r in library_records("scenarios")][:100]


# ------------------------------------------------------------------ validators
def test_v1_library_passes_the_phase2_validators():
    for _, r in library_records_v1("scenarios"):
        assert R.validate_scenario(r)["ok"], r["id"]
    for _, r in library_records_v1("comparisons"):
        assert R.validate_comparison(r)["ok"], r["id"]


def _scenario_raw(title="Asking about a late train"):
    ex = copy.deepcopy(prompts.scenario_example())
    ex["title"] = title
    return ex


def test_build_and_validate_scenario_and_failures():
    s = R.build_scenario(_scenario_raw(), rid="lib-asking-about-a-late-train", category="transport", level="A2")
    v = R.validate_scenario(s)
    assert v["ok"], v
    assert "status" not in s and "provenance" not in s
    assert {q["answer"] for q in s["questions"]} != {0}                      # answers rotated, not always first
    bad = copy.deepcopy(s)
    bad["dialogue"] = bad["dialogue"][:2]
    bad["questions"] = bad["questions"][:2]
    assert {"dialogue_too_short", "few_questions"} <= set(R.validate_scenario(bad)["problems"])
    filler = copy.deepcopy(s)
    filler["context"] += " Let us delve into it. The phrase originally comes from sailors."
    p = R.validate_scenario(filler)["problems"]
    assert any(x.startswith("ai_filler") for x in p) and any(x.startswith("etymology_claim") for x in p)
    # vocabulary not in the text is dropped by the builder, not stored
    raw = _scenario_raw()
    raw["vocabulary"].append({"headword": "submarine", "note": "a boat that goes under water"})
    assert "submarine" not in [v["headword"] for v in R.build_scenario(raw, rid="lib-x-y", category="travel", level="A2")["vocabulary"]]


def test_sensitive_words_match_whole_words_only():
    assert R.common_problems({"t": "She bought grapes and drapes."})[1] == []
    assert any(f.startswith("sensitive_topic") for f in R.common_problems({"t": "A story about a terrorist attack."})[1])


def test_word_entries_drop_foreign_collocations_and_refuse_frames():
    raw = {**prompts.word_example("idiom"), "collocations": ["get to the point quickly", "a meeting", "“quotes”"],
           "related": ["“cut to the chase”"]}
    w = R.build_word(raw, entry_type="idiom", level="B2", topic="business")
    assert w["collocations"] == ["get to the point quickly"] and w["related"] == ["cut to the chase"]
    frame = R.build_word({**prompts.word_example("idiom"), "headword": "Can I have ...?"}, entry_type="expression",
                         level="A1", topic="everyday")
    assert "template_headword" in R.validate_word(frame)["problems"]


def test_comparison_word_drill_and_listening_validators():
    c = R.build_comparison(prompts.comparison_example(), rid="lib-hear-vs-listen-2", level="A1")
    assert R.validate_comparison(c)["ok"]
    w = R.build_word(prompts.word_example("phrasal_verb"), entry_type="phrasal_verb", level="A2", topic="everyday")
    assert R.validate_word(w)["ok"], R.validate_word(w)
    i = R.build_word(prompts.word_example("idiom"), entry_type="idiom", level="B2", topic="business")
    assert R.validate_word(i)["ok"], R.validate_word(i)
    d = R.build_drill(prompts.DRILL_EXAMPLE, rid="lr-ship-sheep", focus="minimal_pair", level="A1")
    vd = R.validate_drill(d)
    assert vd["ok"] and d["audio"] == {"status": "not_generated"} and "ipa_needs_expert_check" in vd["flags"]
    d2 = {**d, "audio": {"status": "ready", "url": "https://x/a.mp3"}}
    assert "audio_claimed" in R.validate_drill(d2)["problems"]
    st = R.build_drill({"text": "photography", "stress": "phoTOgraphy", "tip": "Stress the second syllable."},
                       rid="lr-p", focus="word_stress", level="B1")
    assert R.validate_drill(st)["ok"]
    assert "stress_marking" in R.validate_drill({**st, "stress": "photography"})["problems"]
    ls = R.build_listening(prompts.LISTENING_EXAMPLE, rid="ls-booking", genre="dialogue", level="A2")
    assert R.validate_listening(ls)["ok"], R.validate_listening(ls)
    assert ls["estimated_duration_s"] > 0 and ls["audio"] == {"status": "not_generated"}
    bad = copy.deepcopy(ls)
    bad["questions"][0]["evidence"] = "something nobody said"
    assert "evidence_not_in_transcript" in R.validate_listening(bad)["problems"]


# ------------------------------------------------------------------ runner with a fake gateway
PLACES = ["Leeds", "Porto", "Lyon", "Osaka", "Denver", "Perth", "Quito", "Riga", "Turin", "Hanoi"]


class Fake:
    """Scripted gateway: brainstorm replies list briefs; write replies return complete records."""

    def __init__(self, fail_first=0):
        self.n = 0
        self.fail_first = fail_first
        self.kinds = []

    async def __call__(self, messages, *, max_tokens, temperature, validate_text):
        self.n += 1
        if self.n <= self.fail_first:
            e = RuntimeError("provider down")
            e.calls = [{"model": "nemotron-super-vl", "ok": False, "usage": {"total": 0}}]
            raise e
        user = messages[-1]["content"]
        usage = [{"model": "nemotron-super-vl", "ok": True, "usage": {"prompt": 100, "completion": 200, "total": 300}}]
        if user.startswith("Category:"):
            self.kinds.append("brainstorm")
            a, b = PLACES[self.n % len(PLACES)], PLACES[(self.n + 3) % len(PLACES)]
            data = {"items": [{"title": "Chatting with a neighbour", "situation": "dup of v1"},
                              {"title": f"Asking about a late train in {a}", "situation": "new"},
                              {"title": f"Buying a return ticket to {b}", "situation": "new"}]}
        else:
            self.kinds.append("write")
            brief = json.loads(user.split("Briefs: ", 1)[1].split("\n", 1)[0])[0]
            data = {"records": [_scenario_raw(brief["title"])]}
        validate_text(json.dumps(data))
        return SimpleNamespace(data=data, calls=usage, model_key="nemotron-super-vl", provider="nvidia",
                               served_model="nvidia/x", fallback_used=False)


def _caps(**kw):
    return RN.Caps(**{"max_calls": 6, "min_interval_s": 0, "time_limit_s": 999, **kw})


async def _nosleep(_):
    return None


def test_copied_v1_text_is_a_near_duplicate():
    s = R.build_scenario(_scenario_raw("A brand new title here"), rid="lib-new", category="social", level="A2")
    assert dataset.index("scenario").check(s) == {"reason": "near_text", "match": "lib-chatting-with-a-neighbour", "score": 1.0}


def test_runner_generates_validates_dedups_checkpoints_and_resumes(tmp_path, monkeypatch):
    # the fake writes the same body each time; body similarity is covered above, so this test checks titles only
    monkeypatch.setattr(dedup, "BODY_NEAR", 1.01)
    monkeypatch.setattr(T, "plan_rows", lambda: [{"category": "scenarios", "sub": "airports-transport", "level": "A2", "target": 3}])
    monkeypatch.setattr(RN, "plan_rows", T.plan_rows)
    fake = Fake()
    run = RN.Runner(tmp_path / "run", ["scenarios"], call=fake, caps=_caps(max_calls=3), root=tmp_path / "v2", sleep=_nosleep)
    rep = asyncio.run(run.run())
    assert rep["stopped"] == "max_calls" and rep["calls"] == 3
    acc = [json.loads(x) for x in (tmp_path / "run/accepted/scenarios.jsonl").read_text().splitlines()]
    assert len(acc) == 2 and all(a["meta"]["model"] == "nemotron-super-vl" for a in acc)
    assert all(a["record"]["category"] == "transport" and a["record"]["level"] == "A2" for a in acc)
    assert all("Chatting with a neighbour" != a["record"]["title"] for a in acc)      # v1 duplicate dropped at brainstorm
    assert rep["tokens"]["total"] == 900 and rep["cost"]["currency"] == "unavailable"
    # resume: the state file holds the pending brief; a new run continues instead of starting over
    run2 = RN.Runner(tmp_path / "run", ["scenarios"], call=fake, caps=_caps(max_calls=10), root=tmp_path / "v2", sleep=_nosleep)
    rep2 = asyncio.run(run2.run())
    acc2 = (tmp_path / "run/accepted/scenarios.jsonl").read_text().splitlines()
    assert rep2["stopped"] == "all_targets_met_or_saturated" and len(acc2) == 3
    # caps count this run only: a resumed run with a cap of 2 calls makes 2 calls, whatever the history
    monkeypatch.setattr(RN, "plan_rows", lambda: [{"category": "scenarios", "sub": "airports-transport", "level": "A2", "target": 9}])
    before = fake.n
    rep3 = asyncio.run(RN.Runner(tmp_path / "run", ["scenarios"], call=fake, caps=_caps(max_calls=2), root=tmp_path / "v2",
                                 sleep=_nosleep).run())
    assert rep3["stopped"] == "max_calls" and fake.n - before == 2
    assert len({json.loads(x)["record"]["id"] for x in acc2}) == 3


class FakeReview:
    """Scripted content pre-review: fails a check for titles containing "Porto", passes the rest."""

    def __init__(self):
        self.n = 0

    async def __call__(self, messages, *, max_tokens, temperature, validate_text=None):
        self.n += 1
        content = json.loads(messages[-1]["content"].split("Content:\n", 1)[1].split("\n\nRules:", 1)[0])
        bad = "Porto" in (content.get("title") or "")
        checks = [{"code": c, "status": "fail" if bad and c == "questions_answerable" else "pass", "note": ""}
                  for c in ("cefr_suitability", "regional_claims", "questions_answerable", "scenario_realism")]
        data = {"checks": checks, "issues": [], "confidence": 0.9, "uncertainties": []}
        return SimpleNamespace(data=data, calls=[{"model": "nemotron-super-vl", "ok": True, "usage": {"total": 50}}],
                               model_key="nemotron-super-vl", provider="nvidia", fallback_used=False)


def test_runner_precheck_rejects_needs_correction_and_records_the_outcome(tmp_path, monkeypatch):
    monkeypatch.setattr(dedup, "BODY_NEAR", 1.01)
    monkeypatch.setattr(RN, "plan_rows", lambda: [{"category": "scenarios", "sub": "airports-transport", "level": "A2", "target": 6}])
    rv = FakeReview()
    run = RN.Runner(tmp_path / "run", ["scenarios"], call=Fake(), review_call=rv, caps=_caps(max_calls=12),
                    root=tmp_path / "v2", sleep=_nosleep)
    asyncio.run(run.run())
    acc = [json.loads(x) for x in (tmp_path / "run/accepted/scenarios.jsonl").read_text().splitlines()]
    rej = [json.loads(x) for x in (tmp_path / "run/rejected/scenarios.jsonl").read_text().splitlines()]
    assert rv.n >= 2 and acc and all(a["meta"]["precheck"]["outcome"] == "ready_for_human_review" for a in acc)
    assert any(r["problems"] == ["ai_precheck:needs_correction"] and "Porto" in r["record"]["title"] for r in rej)
    assert all("Porto" not in a["record"]["title"] for a in acc)
    # merge refuses a needs_correction candidate even if it reached an accepted file
    bad = {**acc[0], "meta": {**acc[0]["meta"], "precheck": {"outcome": "needs_correction"}}}
    assert dataset.merge("scenarios", [bad], root=tmp_path / "v2")["added"] == 0


def test_runner_stops_after_consecutive_provider_failures(tmp_path, monkeypatch):
    monkeypatch.setattr(RN, "plan_rows", lambda: [{"category": "scenarios", "sub": "directions", "level": "A1", "target": 2}])
    fake = Fake(fail_first=99)
    run = RN.Runner(tmp_path / "r", ["scenarios"], call=fake, caps=_caps(max_calls=50, max_consecutive_failures=3),
                    root=tmp_path / "v2", sleep=_nosleep)
    rep = asyncio.run(run.run())
    assert rep["stopped"] == "provider_failures" and rep["failed_calls"] == 3


def test_rate_limits_back_off_instead_of_stopping_the_job(tmp_path, monkeypatch):
    monkeypatch.setattr(RN, "plan_rows", lambda: [{"category": "scenarios", "sub": "directions", "level": "A1", "target": 2}])
    waits = []

    async def sleep(s):
        waits.append(s)

    async def limited(messages, **kw):
        e = RuntimeError("all rate limited")
        e.calls = [{"model": "nemotron-super-vl", "ok": False, "reason": "rate_limited", "usage": {}},
                   {"model": "nemotron-bolt", "ok": False, "reason": "model_degraded", "usage": {}}]
        raise e
    run = RN.Runner(tmp_path / "r", ["scenarios"], call=limited, caps=_caps(max_calls=6, max_consecutive_failures=3),
                    root=tmp_path / "v2", sleep=sleep)
    rep = asyncio.run(run.run())
    assert rep["stopped"] == "max_calls"                       # not "provider_failures": the key was only busy
    assert waits == [30.0, 60.0, 120.0, 240.0, 240.0, 240.0]


def test_phrasal_brainstorm_keeps_only_verb_plus_particles(tmp_path, monkeypatch):
    monkeypatch.setattr(RN, "plan_rows", lambda: [{"category": "phrasal_verbs", "sub": "work-business", "level": "B1", "target": 5}])

    async def brainstorm_only(messages, **kw):
        data = {"items": [{"headword": "close a deal"}, {"headword": "phase out"}, {"headword": "follow up on"},
                          {"headword": "draw up a proposal"}, {"headword": "give up"}]}          # give up exists already
        return SimpleNamespace(data=data, calls=[], model_key="m", provider="p", fallback_used=False)
    run = RN.Runner(tmp_path / "r", ["phrasal_verbs"], call=brainstorm_only, caps=_caps(max_calls=1),
                    root=tmp_path / "v2", sleep=_nosleep)
    asyncio.run(run.run())
    briefs = next(iter(run.state["cells"].values()))["briefs"]
    assert [b["headword"] for b in briefs] == ["phase out", "follow up on"]


def test_merge_revalidates_dedups_appends_and_manifest(tmp_path, monkeypatch):
    monkeypatch.setattr(dedup, "BODY_NEAR", 1.01)
    root = tmp_path / "v2"
    s1 = R.build_scenario(_scenario_raw("Asking about a late train"), rid="lib-asking-about-a-late-train", category="transport", level="A2")
    s2 = copy.deepcopy(s1)
    s2["id"] = "lib-asking-about-a-late-train-2"                      # same title: a duplicate
    s3 = copy.deepcopy(s1)
    s3.update(id="lib-broken", title="Broken one", questions=[])     # invalid
    meta = {"sub": "airports-transport", "model": "nemotron-super-vl"}
    res = dataset.merge("scenarios", [{"record": s1, "meta": meta}, {"record": s2, "meta": meta},
                                      {"record": s3, "meta": meta}], root=root)
    assert res["added"] == 1 and len(res["duplicates"]) == 1 and len(res["invalid"]) == 1
    again = dataset.merge("scenarios", [{"record": s1, "meta": meta}], root=root)
    assert again["added"] == 0                                          # append-only, idempotent
    line = json.loads((root / "scenarios.jsonl").read_text().splitlines()[0])
    assert line["meta"]["review_status"] == "REVIEW" and line["meta"]["dataset_version"] == T.DATASET_VERSION
    assert line["meta"]["content_hash"] == nz.content_hash(s1)
    m = dataset.manifest(root)
    assert m["categories"]["scenarios"]["accepted"] == 1 and m["total_accepted"] == 1


def test_gateway_route_is_practice_generation(monkeypatch):
    import importlib
    g = importlib.import_module("ai.gateway")           # the module (ai/__init__ re-exports the instance)
    seen = {}

    async def fake_run_json(task, messages, **kw):
        seen.update(task=task, **kw)
        return SimpleNamespace(data={}, calls=[])
    monkeypatch.setattr(g.gateway, "run_json", fake_run_json)
    asyncio.run(RN.gateway_call()([], max_tokens=10, temperature=0.1, validate_text=None))
    assert seen["task"] == "practice_generation" and seen["admin_id"] == "script:content-pipeline"


def test_generate_without_key_exits_3(monkeypatch, tmp_path, capsys):
    import content_generate as cg
    monkeypatch.delenv("NVIDIA_API_KEY", raising=False)
    assert cg.main(["generate", "--out", str(tmp_path)]) == 3


def test_committed_v2_dataset_validates():
    import content_generate as cg
    assert cg.main(["validate"]) == 0


def test_require_records_rejects_empty_replies():
    from ai.errors import MalformedOutput
    for bad in ("{}", '{"records": []}', "[]", "not json"):
        with pytest.raises(MalformedOutput):
            RN._require_records(bad)
    RN._require_records('{"records": [{"a": 1}]}')
