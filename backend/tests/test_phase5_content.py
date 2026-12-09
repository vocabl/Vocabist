"""Phase 5: content audit rules, reviewable corrections, and the corrected repository content."""
import asyncio
import copy
import json
import os
import sys
import types

import pytest

BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BACKEND)
sys.path.insert(0, os.path.join(BACKEND, "tools"))

import content_audit_rules as R  # noqa: E402
import content_corrections as cc  # noqa: E402
import practice_engine as pe  # noqa: E402
from content_audit import load_sources  # noqa: E402
from vocab_schema import canonical_id, normalize_headword  # noqa: E402

CORRECTIONS = os.path.join(BACKEND, "content_corrections_data", "phase5_corrections.json")


def W(**kw):
    base = {"headword": "calm", "part_of_speech": "adjective", "cefr": "A2",
            "simple_definition": "Peaceful and not worried or excited.", "example": "She stayed calm during the test."}
    return {**base, **kw}


def codes(w, **kw):
    return {f["code"] for f in R.entry_findings("t", w, **kw)}


# --------------------------------------------------------------------------- audit rules
def test_a_complete_entry_has_no_findings():
    assert codes(W()) == set()


def test_empty_and_missing_fields():
    assert "MISSING_DEFINITION" in codes(W(simple_definition=""))
    assert "MISSING_EXAMPLE" in codes(W(example="  "))
    assert "BLANK_TEXT" in codes(W(usage_notes="   "))
    assert "WHITESPACE" in codes(W(simple_definition="Peaceful  and calm-looking."))
    assert "MISSING_HEADWORD" in codes(W(headword=""))


def test_invalid_labels():
    assert "INVALID_CEFR" in codes(W(cefr="B3"))
    assert "MISSING_CEFR" in codes(W(cefr=None))
    assert "INVALID_POS" in codes(W(part_of_speech="adjectiv"))
    f = codes(W(meanings=[{"part_of_speech": "noun", "definition": "Peaceful and not worried or excited."}]))
    assert "FIRST_SENSE_POS_DIFFERS" in f


def test_definition_checks_and_sentence_frames():
    # a real circular definition is caught ...
    assert "CIRCULAR_DEFINITION" in codes(W(simple_definition="Calm means being calm and quiet."))
    # ... but a full-sentence frame that names the word is not ("Someone who is calm feels ...")
    assert "CIRCULAR_DEFINITION" not in codes(W(simple_definition="Someone who is calm feels peaceful and relaxed."))
    assert "CIRCULAR_DEFINITION" not in codes(W(headword="afford", part_of_speech="verb", example="We can't afford it.",
                                               simple_definition="To afford something means to have enough money for it."))
    assert "NON_VERB_DEFINED_AS_VERB" in codes(W(simple_definition="To stay peaceful and quiet."))
    assert "VERB_DEFINED_AS_NON_VERB" in codes(W(headword="relax", part_of_speech="verb", example="Relax for a minute.",
                                                simple_definition="A state of rest."))
    assert "DEFINITION_TOO_SHORT" in codes(W(simple_definition="Not worried."))


def test_example_checks():
    assert "EXAMPLE_LACKS_WORD" in codes(W(example="She stayed quiet during the test."))
    assert "EXAMPLE_NOT_A_SENTENCE" in codes(W(example="She stayed calm"))
    assert "EXAMPLE_LOWERCASE_START" in codes(W(example="she stayed calm."))
    assert "EASY_EXAMPLE_SAME_AS_EXAMPLE" in codes(W(easy_example="She stayed calm during the test."))


def test_relation_checks():
    assert "SELF_RELATION" in codes(W(synonyms=["calm", "peaceful"]))
    assert "SELF_RELATION" in codes(W(word_family=["calm", "calmly"]))
    assert "DUPLICATE_RELATION" in codes(W(synonyms=["peaceful", "Peaceful"]))
    assert "DUPLICATE_RELATION" in codes(W(word_family=["calmly", "calmly"]))
    assert "SYNONYM_ALSO_ANTONYM" in codes(W(synonyms=["quiet"], antonyms=["quiet", "tense"]))
    assert "RELATION_TARGET_NOT_IN_CONTENT" in codes(W(synonyms=["tranquil"]), all_keys={"calm"})
    assert "RELATION_TARGET_NOT_IN_CONTENT" not in codes(W(synonyms=["tranquil"]), all_keys={"calm", "tranquil"})


def test_ipa_exam_and_frequency_checks():
    assert "MALFORMED_IPA" in codes(W(phonetic="kahm"))
    assert "MALFORMED_IPA" not in codes(W(phonetic="/kɑːm/"))
    assert "BASIC_WORD_TAGGED_ADVANCED_EXAM" in codes(W(exam_relevance=["gre", "ielts"]))
    assert "BASIC_WORD_TAGGED_ADVANCED_EXAM" not in codes(W(cefr="C1", exam_relevance=["gre"]))
    assert "BASIC_LEVEL_BUT_RARE" in codes(W(), frequency_rank={"the": 1})
    assert "ADVANCED_LEVEL_BUT_VERY_COMMON" in codes(W(cefr="C2"), frequency_rank={"calm": 900})


def test_collection_checks_never_merge_homonyms():
    src = {"a": [W(), W(headword="Calm", part_of_speech="verb", example="Calm down, please.")],
           "b": [W(headword="tests", example="She stayed calm during the test."), W(headword="test", example="A test.")]}
    f = R.collection_findings(src)
    dup = [x for x in f if x["code"] == "DUPLICATE_HEADWORD"]
    assert len(dup) == 2 and all(x["confidence"] == "medium" for x in dup)        # different POS: maybe a homonym
    assert all(not x["automatable"] for x in dup)
    assert any(x["code"] == "DUPLICATE_EXAMPLE" for x in f)
    assert any(x["code"] == "INFLECTED_HEADWORD" and x["headword"] == "tests" for x in f)


def test_audit_is_read_only():
    w = W(synonyms=["calm"], exam_relevance=["gre"])
    before = copy.deepcopy(w)
    R.entry_findings("t", w)
    R.collection_findings({"t": [w]})
    assert w == before


def test_every_finding_has_the_evidence_fields():
    keys = {"source", "id", "canonical_key", "headword", "field", "code", "excerpt", "problem", "why", "evidence",
            "suggestion", "confidence", "severity", "automatable"}
    for x in R.entry_findings("t", W(simple_definition="", synonyms=["calm"], cefr="Z9")):
        assert set(x) == keys
        assert x["confidence"] in ("high", "medium", "low")
        assert x["severity"] in R.SEVERITY_ORDER


# --------------------------------------------------------------------------- corrections
def test_corrections_cannot_touch_identity_or_status():
    assert cc.check({"op": "set", "field": "id", "canonical_key": "x", "before": 1, "after": 2})
    assert cc.check({"op": "set", "field": "status", "canonical_key": "x", "before": "REVIEW", "after": "PUBLISHED"})
    assert cc.check({"op": "set", "field": "headword", "canonical_key": "x", "before": "cat", "after": "dog"})
    assert cc.check({"op": "set", "field": "headword", "canonical_key": "i see", "before": "i see", "after": "I see"}) is None
    assert cc.check({"op": "drop", "field": "synonyms", "canonical_key": "x"})


def test_plan_is_compare_and_set():
    e = {"k": {"headword": "k", "synonyms": ["a", "b"], "simple_definition": "old"}}
    rm = {"id": "1", "op": "remove_items", "field": "synonyms", "canonical_key": "k", "items": ["b"]}
    st = {"id": "2", "op": "set", "field": "simple_definition", "canonical_key": "k", "before": "old", "after": "new"}
    stale = {**st, "id": "3", "before": "something else", "after": "newer"}
    miss = {**rm, "id": "4", "canonical_key": "nope"}
    assert [s for _, s in cc.plan(e, [rm, st, stale, miss])] == ["apply", "apply", "conflict", "missing"]
    out = cc.apply(e, [rm, st, stale])
    assert out["k"]["synonyms"] == ["a"] and out["k"]["simple_definition"] == "new"
    assert e["k"]["synonyms"] == ["a", "b"]                                     # input untouched
    assert [s for _, s in cc.plan(out, [rm, st])] == ["done", "done"]           # idempotent
    note = {"id": "5", "op": "add_note", "field": "regional_notes", "canonical_key": "k",
            "note": {"variant": "british", "note": "x"}}
    twice = cc.apply(cc.apply(e, [note]), [note])
    assert twice["k"]["regional_notes"] == [{"variant": "british", "note": "x"}]


def _repo_entries():
    src = load_sources()
    ent = {}
    for items in src.values():
        for w in items:
            ent[normalize_headword(w["headword"])] = w
    return src, ent


def test_every_listed_correction_is_in_the_repository_content():
    import seed_data
    data = json.load(open(CORRECTIONS, encoding="utf-8"))
    _, ent = _repo_entries()
    exams = {e["slug"]: e for e in seed_data.EXAMS}
    assert data["corrections"], "no corrections"
    for c in data["corrections"]:
        assert cc.check(c) is None, c["id"]
        assert c["confidence"] == "high", f"{c['id']}: only high-confidence corrections are applied"
        assert c["evidence"]["method"], c["id"]
        target = exams.get(c["canonical_key"]) if c["table"] == "exams" else ent.get(c["canonical_key"])
        assert target is not None, c["id"]
        assert cc.outcome(target, c) == "done", c["id"]
    for p in data["proposals"]:                                                    # not applied, but documented
        assert p["suggestion"] and p["confidence"] in ("high", "medium", "low")


def test_ids_and_keys_are_stable_and_unique():
    src, _ = _repo_entries()
    keys = [normalize_headword(w["headword"]) for items in src.values() for w in items]
    assert len(keys) == len(set(keys)), "duplicate headwords across sources"
    # the one headword correction changed case only: the id and key are what they were
    assert canonical_id("I see what you mean") == canonical_id("i see what you mean") == "i-see-what-you-mean"
    import seed_data
    assert len(seed_data.WORDS) == 20
    assert {e["slug"] for e in seed_data.EXAMS} == {"ielts", "toefl", "gre", "sat", "gmat", "cefr"}


def test_no_medium_or_worse_deterministic_findings_remain():
    src, ent = _repo_entries()
    keys = set(ent)
    found = [f for name, items in src.items() for w in items for f in R.entry_findings(name, w, all_keys=keys)]
    found += R.collection_findings(src)
    serious = [f"{f['headword']}: {f['code']}" for f in found if R.SEVERITY_ORDER[f["severity"]] <= 2]
    assert serious == []


def test_corrected_pairs_are_never_graded_as_correct_answers():
    """A wrong synonym or antonym becomes the 'correct' answer of a quiz question."""
    data = json.load(open(CORRECTIONS, encoding="utf-8"))
    removed = {(c["canonical_key"], c["field"], normalize_headword(i)) for c in data["corrections"]
               if c["op"] == "remove_items" and c["field"] in ("synonyms", "antonyms") for i in c["items"]}
    src, _ = _repo_entries()
    words = [{**w, "id": canonical_id(w["headword"])} for items in src.values() for w in items
             if (w.get("entry_type") or "word") == "word"]
    for w in words:
        for mode, field in (("synonym_select", "synonyms"), ("antonym_select", "antonyms")):
            q = pe.build_question(w, mode, words)
            if q:
                assert (normalize_headword(w["headword"]), field, normalize_headword(q["answer"])) not in removed


def test_seed_corrections():
    import seed_data
    sat = next(e for e in seed_data.EXAMS if e["slug"] == "sat")
    assert "Scholastic" not in sat["full_name"]
    by = {w["headword"]: w for w in seed_data.WORDS}
    assert by["advocate"]["word_family"] == ["advocacy"]
    assert "novel" not in by["novice"]["word_family"]
    assert "a novice driver" in by["novice"]["common_mistakes"]


# --------------------------------------------------------------------------- database tool
class FakeRepo:
    def __init__(self, words):
        self.words = words
        self.updates = []

    async def get_word_by_canonical_or_headword(self, key, norm):
        return copy.deepcopy(self.words.get(key))

    async def update_word(self, wid, updates):
        self.updates.append((wid, updates))


@pytest.fixture
def tool(monkeypatch):
    import apply_content_corrections as tool
    repo = FakeRepo({"fail": {"id": "fail", "headword": "fail", "synonyms": ["lose", "flunk"], "status": "PUBLISHED"},
                     "solid": {"id": "solid", "headword": "solid", "simple_definition": "edited by an editor"}})
    monkeypatch.setitem(sys.modules, "db", types.SimpleNamespace(get_db=lambda: repo))
    return tool, repo


def _rows():
    return json.load(open(CORRECTIONS, encoding="utf-8"))["corrections"]


def test_database_tool_dry_run_writes_nothing(tool):
    t, repo = tool
    rep = asyncio.run(t.run(_rows(), write=False))
    assert repo.updates == []
    assert any(":" in x and "fail" in x for x in rep["apply"])
    assert any("solid" in x for x in rep["conflict"])                # changed since: left alone
    assert rep["exam (manual)"] and rep["missing"]


def test_database_tool_writes_only_the_corrected_field(tool):
    t, repo = tool
    asyncio.run(t.run(_rows(), write=True))
    assert repo.updates == [("fail", {"synonyms": ["flunk"]})]
