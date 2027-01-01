"""Learning paths (learning_paths.py): personalised building from published content and
progress, server-derived stage completion, AI copy validation. Pure."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest  # noqa: E402

import learning_paths as lp  # noqa: E402


def W(i, topic="business", cefr="B1", status="PUBLISHED", colls=(), imp=0):
    return {"id": i, "headword": i, "topic": topic, "cefr": cefr, "status": status,
            "collocations": list(colls), "academic_importance": imp}


PUB = [W("budget", colls=["a tight budget"], imp=5), W("deadline", colls=["meet a deadline"], imp=4),
       W("invoice", imp=3), W("negotiate", cefr="B2", imp=2), W("profit", cefr="C2", imp=9),
       W("agenda", colls=["set the agenda"], imp=1), W("draft", status="REVIEW", imp=99),
       W("forest", topic="science", imp=50), W("client", imp=0), W("merger", cefr="C1")]
ARTS = [{"id": "working-from-home", "topic": "business", "level": "B2", "status": "PUBLISHED", "minutes": 4,
         "title": "Working from home"},
        {"id": "hidden", "topic": "business", "level": "B1", "status": "REVIEW"}]
SCEN = [{"id": "rescheduling-a-meeting", "category": "meetings", "level": "B1", "status": "PUBLISHED",
         "title": "Rescheduling a meeting"},
        {"id": "returning-an-item", "category": "shopping", "level": "A2", "status": "PUBLISHED"}]


def build(goal="professional", level="B1", progresses=(), saved=(), read=(), done=()):
    return lp.build_path(goal, {"level": level}, PUB, list(progresses), list(saved), ARTS, SCEN, set(read), set(done))


def test_path_is_personal_and_published_only():
    prog = [{"word_id": "invoice", "times_seen": 2, "status": "LEARNING", "mastery_score": 20},
            {"word_id": "budget", "times_seen": 9, "status": "MASTERED"}]
    p = build(progresses=prog, saved=["merger"])
    ids = [w for s in p["stages"] if s["kind"] == "learn" for w in s["word_ids"]]
    assert ids[0] == "invoice"                       # started but not mastered comes first
    assert ids[1] == "merger"                        # then a saved word
    assert "budget" not in ids                       # mastered words are left out
    assert "draft" not in ids and "forest" not in ids  # unpublished / other topic
    assert ids.index("deadline") < ids.index("profit")  # B1-B2 before C2 for a B1 learner
    kinds = [s["kind"] for s in p["stages"]]
    assert kinds == ["learn", "learn", "partners", "scenario", "read", "use", "review"]   # 7 words: 6 + 1
    sc = next(s for s in p["stages"] if s["kind"] == "scenario")
    assert sc["scenario_id"] == "rescheduling-a-meeting"   # goal category, not shopping
    assert next(s for s in p["stages"] if s["kind"] == "read")["article_id"] == "working-from-home"
    assert any("started but have not mastered" in x for x in p["personalization"])
    assert any("already mastered" in x for x in p["personalization"])
    assert p["generator"] == "rules" and p["level"] in lp.CEFR


def test_goals_differ_and_unknown_or_empty_goals_fail():
    acad = lp.build_path("academic", {"level": "B1"}, PUB, [], [], ARTS, SCEN, set(), set())
    assert any("other topics are included" in x for x in acad["personalization"])  # only 1 science word: broadened
    assert not any(s["kind"] == "use" for s in acad["stages"])                      # academic: no writing stage
    with pytest.raises(ValueError):
        lp.build_path("nonsense", {}, PUB, [], [], [], [], set(), set())
    with pytest.raises(ValueError):
        lp.build_path("professional", {}, [W("a")], [], [], [], [], set(), set())


def _eval(p, prog=None, read=(), done=(), sentences=(), pub=None):
    pub_ids = {w["id"] for w in PUB if w["status"] == "PUBLISHED"} if pub is None else pub
    return lp.evaluate({**p, "id": "lp_abcdefgh"}, pub_ids, prog or {}, set(read), set(done), set(sentences),
                       {"working-from-home"}, {"rescheduling-a-meeting"})


def test_completion_is_derived_from_evidence_not_claims():
    p = build()
    ev = _eval(p)
    assert ev["current_stage"] == "s1" and ev["progress"]["done"] == 0 and not ev["complete"]
    assert ev["next_activity"]["href"] == "/session?source=path&ref=lp_abcdefgh:s1"
    learn = p["stages"][0]["word_ids"]
    prog = {w: {"times_correct": 1, "status": "LEARNING", "skills": {}} for w in learn}
    ev = _eval(p, prog)
    assert ev["stages"][0]["state"] == "done" and ev["current_stage"] == "s2"
    # everything done: partners need context evidence, review needs RECALLING/MASTERED
    every = {w for s in p["stages"] for w in s.get("word_ids") or []}
    prog = {w: {"times_correct": 3, "status": "RECALLING", "skills": {"context": 1}} for w in every}
    use = next(s for s in p["stages"] if s["kind"] == "use")["word_ids"]
    ev = _eval(p, prog, read={"working-from-home"}, done={"rescheduling-a-meeting"}, sentences=set(use))
    assert ev["complete"] and ev["progress"]["percent"] == 100 and ev["next_activity"] is None


def test_unpublished_content_leaves_the_path_view():
    p = build()
    ev = lp.evaluate({**p, "id": "lp_abcdefgh"}, {"budget"}, {}, set(), set(), set(), set(), set())
    states = {s["kind"]: s["state"] for s in ev["stages"]}
    assert states["read"] == "unavailable" and states["scenario"] == "unavailable"
    assert all(set(s["word_ids"]) <= {"budget"} for s in ev["stages"])


def test_stage_practice_and_custom_words():
    p = {**build(), "id": "lp_abcdefgh"}
    pub = {w["id"] for w in PUB}
    first = p["stages"][0]["word_ids"]
    pick = lp.stage_practice_ids(p, None, pub, {first[0]: {"times_correct": 1}}, set())
    assert pick["stage"] == "s1" and pick["word_ids"][-1] == first[0]          # unfinished first
    partners = lp.stage_practice_ids(p, "s3", pub, {}, set())
    assert partners["mode"] == "collocation"
    assert lp.stage_practice_ids(p, "s9", pub, {}, set())["stage"] is None
    assert lp.stage_practice_ids(p, "s4", pub, {}, set())["word_ids"] == []      # scenario stage
    stages = lp.add_custom_word(p["stages"], "forest")
    custom = next(s for s in stages if s["kind"] == "custom")
    assert custom["word_ids"] == ["forest"] and stages[-1]["kind"] == "review"
    with pytest.raises(ValueError):
        lp.add_custom_word(stages, "forest")
    assert len({s["key"] for s in stages}) == len(stages)


def test_ai_copy_is_validated_and_never_changes_words():
    p = build()
    keys = [s["key"] for s in p["stages"]]
    good = {"title": "Sound confident at work", "description": "Short, practical steps.",
            "why": {k: f"Reason {k}." for k in keys}, "word_ids": ["injected"]}
    ai = lp.validate_ai_texts(good, keys)
    assert set(ai) == {"title", "description", "why"}
    out = lp.apply_ai_texts(p, ai)
    assert [s["word_ids"] for s in out["stages"] if "word_ids" in s] == \
           [s["word_ids"] for s in p["stages"] if "word_ids" in s]
    assert out["generator"] == "rules+ai" and out["stages"][0]["why"] == "Reason s1."
    assert lp.validate_ai_texts({**good, "why": {keys[0]: "only one"}}, keys) is None   # missing stages
    assert lp.validate_ai_texts("text", keys) is None
    dirty = lp.validate_ai_texts({**good, "title": "<script>x</script>" + "a" * 200}, keys)
    assert "<" not in dirty["title"] and len(dirty["title"]) <= lp.AI_LIMITS["title"]


def test_estimates():
    p = build()
    assert lp.estimate_minutes(p["stages"]) > 0
    assert lp.estimate_minutes([{"kind": "read", "minutes": 4}, {"kind": "scenario"}]) == 12


def test_ai_title_cannot_move_the_path_away_from_the_selected_goal():
    """Historical: 'English for studying abroad' became 'Advanced Academic English' with advanced
    vocabulary. The rule-based title always names the goal; an AI title must keep that meaning."""
    p = build(goal="study_abroad")
    keys = [s["key"] for s in p["stages"]]
    why = {k: f"Reason {k}." for k in keys}
    ai = lp.validate_ai_texts({"title": "Advanced Academic English", "description": "d", "why": why}, keys, "study_abroad")
    assert ai is not None and ai["title"] == ""             # rejected
    out = lp.apply_ai_texts(p, ai)
    assert out["title"] == "English for studying abroad"
    assert out["description"] == "d" and out["generator"] == "rules+ai"
    ok = lp.validate_ai_texts({"title": "Study English abroad", "description": "d", "why": why}, keys, "study_abroad")
    assert lp.apply_ai_texts(p, ok)["title"] == "Study English abroad"
    # the deterministic title is always the goal name
    assert p["title"] == "English for studying abroad"
