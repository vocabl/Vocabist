"""Real-world English and Easily Confused Words library (content_batches/library.py): every
record passes the publish gates and the library quality checks, the requested volume,
categories, CEFR spread and pairs are present, nothing is published or claims verification,
and search / filters / pagination behave at this size (content_listing.py). Pure: no server."""
import os
import re
import sys
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import answer_leak  # noqa: E402
import content_listing as cl  # noqa: E402
import expressions as ex  # noqa: E402
import library_quality as lq  # noqa: E402
import scenarios as sc  # noqa: E402
from content_batches import (COMPARISON_LIBRARY, LIBRARY_VERSION, PROVENANCE, SCENARIO_LIBRARY,  # noqa: E402
                             library_records)
from content_batches.library import COMPARISON_CATEGORIES, comparison_category  # noqa: E402
from content_batches.scenarios_p7 import SCENARIOS_P7  # noqa: E402
from expression_content import COMPARISONS  # noqa: E402
from scenario_content import SCENARIOS  # noqa: E402

SCEN = [r for _, r in library_records("scenarios")]
COMP = [r for _, r in library_records("comparisons")]
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_volume_meets_the_targets():
    assert len(SCEN) >= 100
    assert len(COMP) + len(COMPARISONS) >= 150
    assert LIBRARY_VERSION.startswith("library-") and PROVENANCE == "AI_GENERATED"


def test_every_record_passes_the_gates_and_the_quality_checks():
    assert lq.summarize(SCEN, "scenarios")["problems"] == {}
    assert lq.summarize(COMP, "comparisons")["problems"] == {}
    for s in SCEN:
        assert sc.readiness({**s, "provenance": "AI_GENERATED"}, reviewed=True)["ready"], s["id"]
        # unreviewed AI drafts can never be published
        assert "AI_NOT_REVIEWED" in {b["code"] for b in sc.readiness({**s, "provenance": "AI_GENERATED"})["blocking"]}
    for c in COMP:
        assert ex.comparison_readiness({**c, "provenance": "AI_GENERATED"}, reviewed=True)["ready"], c["id"]
        assert "AI_NOT_REVIEWED" in {b["code"] for b in
                                     ex.comparison_readiness({**c, "provenance": "AI_GENERATED"})["blocking"]}


def test_records_carry_no_status_or_verification_claims():
    for r in SCEN + COMP:
        assert "status" not in r and "provenance" not in r and "reviewed_by" not in r, r["id"]
    blob = repr(SCEN + COMP).lower()
    for claim in ("verified by", "reviewed by an editor", "native speaker checked", "audio recorded", "source: oxford",
                  "cambridge dictionary says"):
        assert claim not in blob


def test_ids_are_unique_and_do_not_clash_with_older_content():
    ids = [r["id"] for r in SCEN + COMP]
    assert len(ids) == len(set(ids))
    assert all(i.startswith("lib-") and re.match(r"^[a-z0-9][a-z0-9-]{2,79}$", i) for i in ids)
    older = {r["id"] for r in SCENARIOS + SCENARIOS_P7 + COMPARISONS}
    assert not set(ids) & older


def test_no_comparison_repeats_a_pair_or_takes_over_lend():
    pairs = Counter(tuple(sorted(h.lower() for h in c["headwords"])) for c in COMP + COMPARISONS)
    assert [p for p, n in pairs.items() if n > 1] == [("at", "in", "on")]     # time and place: two different sets
    assert len({c["title"] for c in COMP}) == len(COMP)
    # word pages link "lend" to the curated borrow-vs-lend set only (test_expressions)
    assert [x["id"] for x in ex.comparisons_for("Lend", COMPARISONS + COMP)] == ["borrow-vs-lend"]


def test_required_situation_categories_and_fields():
    cats = Counter(s["category"] for s in SCEN)
    required = {"everyday", "shopping", "dining", "travel", "hotels", "transport", "health", "education",
                "workplace", "job_interviews", "telephone", "correspondence", "directions", "requests",
                "disagreements", "meeting_people", "emergencies", "services", "online"}
    assert required <= set(cats)
    assert cats["meetings"] + cats["presentations"] >= 5
    assert set(cats) <= set(sc.CATEGORIES)
    for s in SCEN:
        assert s["title"] and s["objective"] and s["context"] and len(s["dialogue"]) >= 4, s["id"]
        assert s["key_expressions"] and s["vocabulary"] and s["response_tasks"] and s["writing_task"], s["id"]
        assert len(s["questions"]) >= 4 and all(q.get("explanation") for q in s["questions"]), s["id"]
        assert all(len(q["options"]) >= 2 for q in s["questions"]), s["id"]


def test_new_categories_match_proposed_migration_026():
    sql = open(os.path.join(ROOT, "migrations", "proposed", "026_scenario_categories.sql")).read()
    listed = set(re.findall(r"'([a-z_]+)'", sql.split("CHECK (category IN (")[1]))
    assert listed == set(sc.CATEGORIES)
    assert sc.STORED_CATEGORIES < set(sc.CATEGORIES)
    new = set(sc.CATEGORIES) - sc.STORED_CATEGORIES
    assert new == {"dining", "hotels", "transport", "health", "job_interviews", "telephone", "directions",
                   "requests", "disagreements", "emergencies", "services", "online"}


def test_cefr_spread():
    for rows in (SCEN, COMP):
        levels = Counter(r["level"] for r in rows)
        assert set(levels) <= set(cl.LEVELS)
        assert {"A1", "A2", "B1", "B2", "C1"} <= set(levels)


def test_required_confusion_pairs_are_present():
    sets = {frozenset(h.lower() for h in c["headwords"]) for c in COMP + COMPARISONS}
    required = [("borrow", "lend"), ("say", "tell"), ("accept", "except"), ("advice", "advise"),
                ("affect", "effect"), ("its", "it's"), ("your", "you're"), ("then", "than"), ("fewer", "less"),
                ("bring", "take"), ("make", "do"), ("hear", "listen"), ("look", "see", "watch"), ("job", "work"),
                ("fun", "funny"), ("economic", "economical"), ("sensible", "sensitive"), ("beside", "besides"),
                ("rise", "raise"), ("lie", "lay")]
    missing = [r for r in required if frozenset(r) not in sets]
    assert missing == []


def test_comparison_categories_cover_every_requested_group():
    cats = Counter(comparison_category(c) for c in COMP + COMPARISONS)
    assert set(cats) == set(COMPARISON_CATEGORIES)
    assert all(n >= 10 for n in cats.values()), cats
    # older curated rows (no part of speech) still get a category
    assert {comparison_category(c) for c in COMPARISONS} <= set(COMPARISON_CATEGORIES)


def test_comparison_fields_and_exercises():
    for c in COMP:
        assert 2 <= len(c["headwords"]) <= 4 and c["summary"] and len(c["typical_errors"]) >= 2, c["id"]
        for it in c["items"]:
            assert it["part_of_speech"] and it["meaning"] and it["use"] and len(it["examples"]) >= 2, (c["id"], it)
        assert len(c["questions"]) >= 3, c["id"]
        for q in c["questions"]:
            assert q["prompt"].count("____") == 1 and q["explanation"], c["id"]
            assert len(set(o.lower() for o in q["options"])) == len(q["options"]), c["id"]
            # the right option is never printed in the prompt (answer-leakage rule)
            right = answer_leak.tokens(q["options"][q["answer"]])
            stem = answer_leak.tokens(q["prompt"])
            assert not (right and any(stem[i:i + len(right)] == right for i in range(len(stem)))
                        and not (len(right) == 1 and right[0] in answer_leak._STOP)), (c["id"], q["prompt"])
    pos = Counter(q["answer"] for c in COMP for q in c["questions"])
    assert pos[0] < 0.6 * sum(pos.values())                       # the right option is not always first


def test_scenario_answers_are_spread_and_not_leaked():
    pos = Counter(q["answer"] for s in SCEN for q in s["questions"])
    assert len(pos) >= 3 and max(pos.values()) < 0.5 * sum(pos.values())


def test_quality_checker_catches_typical_faults():
    assert lq.sentence_problems("the the end.", "x")
    assert "x: does not end with sentence punctuation" in lq.sentence_problems("No full stop", "x")
    assert "x: does not start with a capital letter" in lq.sentence_problems("lower case.", "x")
    assert "x: unbalanced brackets" in lq.sentence_problems("(Open.", "x")
    assert lq.sentence_problems("Kind regards, Ravi.", "x") == []
    bad = dict(COMP[0])
    bad["questions"] = [{"prompt": "“I ____ the borrow.”", "options": ["borrow", "lend"], "answer": 0,
                         "explanation": "Because."}] * 3
    assert any("printed in the prompt" in p for p in lq.comparison_problems(bad))


# ---------------------------------------------------------------------- listing
def test_search_filters_and_pagination_at_library_size():
    rows = sorted(COMP, key=lambda c: c["id"])
    assert len(cl.filter_rows(rows, text=cl.comparison_text, category_of=comparison_category)) == len(rows)
    verbs = cl.filter_rows(rows, text=cl.comparison_text, category_of=comparison_category, category="verbs")
    assert verbs and all(comparison_category(c) == "verbs" for c in verbs)
    b1 = cl.filter_rows(rows, text=cl.comparison_text, category_of=comparison_category, level="b1")
    assert b1 and all(c["level"] == "B1" for c in b1)
    hit = cl.filter_rows(rows, text=cl.comparison_text, category_of=comparison_category, q="  Sensible ")
    assert "lib-sensible-vs-sensitive" in [c["id"] for c in hit]
    assert all("sensible" in cl.comparison_text(c).lower() for c in hit) and len(hit) < len(COMP)
    assert cl.filter_rows(rows, text=cl.comparison_text, category_of=comparison_category, q="zzzz-nothing") == []
    both = cl.filter_rows(rows, text=cl.comparison_text, category_of=comparison_category, q="lie lay")
    assert [c["id"] for c in both] == ["lib-lie-vs-lay"]
    # pages cover every row exactly once
    seen, off = [], 0
    while True:
        p = cl.paginate(rows, off, 20)
        seen += [c["id"] for c in p["items"]]
        if not p["has_more"]:
            break
        off += 20
    assert seen == [c["id"] for c in rows] and p["total"] == len(rows)
    assert cl.paginate(rows, 10_000, 20) == {"items": [], "total": len(rows), "offset": 10_000, "limit": 20,
                                             "has_more": False}


def test_scenario_search_and_category_filter():
    hotels = cl.filter_rows(SCEN, text=cl.scenario_text, category_of=lambda s: s["category"], category="hotels")
    assert len(hotels) == sum(1 for s in SCEN if s["category"] == "hotels") >= 5
    found = cl.filter_rows(SCEN, text=cl.scenario_text, category_of=lambda s: s["category"], q="check-in")
    assert found and len(found) < len(SCEN)
    a2 = cl.filter_rows(SCEN, text=cl.scenario_text, category_of=lambda s: s["category"], level="A2",
                        category="shopping")
    assert all(s["level"] == "A2" and s["category"] == "shopping" for s in a2)


def test_page_values_are_clamped():
    assert cl.clamp_page(None, None) == {"offset": 0, "limit": None}
    assert cl.clamp_page("-5", "1000") == {"offset": 0, "limit": cl.MAX_LIMIT}
    assert cl.clamp_page("x", "y", default_limit=20) == {"offset": 0, "limit": 20}
    assert cl.clamp_page(40, 0) == {"offset": 40, "limit": 1}
    assert cl.query_terms("“Its” or it’s?  " + "a " * 50) == ["its", "or", "it's", "a", "a", "a", "a", "a"]


def test_facets():
    by_level = cl.level_facet(COMP)
    assert list(by_level) == [lv for lv in cl.LEVELS if lv in by_level] and sum(by_level.values()) == len(COMP)
    assert sum(cl.facet(SCEN, lambda s: s["category"]).values()) == len(SCEN)


def test_registry_batches_are_named_and_disjoint():
    assert set(SCENARIO_LIBRARY) and set(COMPARISON_LIBRARY)
    assert all(n.startswith("lib-") for n in list(SCENARIO_LIBRARY) + list(COMPARISON_LIBRARY))
    assert sum(len(b) for b in SCENARIO_LIBRARY.values()) == len(SCEN)
    assert sum(len(b) for b in COMPARISON_LIBRARY.values()) == len(COMP)


def test_first_edition_is_unchanged_and_second_edition_follows_it():
    """The first edition (imported to production in run 49227503197) stays exactly as imported, so
    a re-import reports it skip_identical; second-edition batches come after it and never reuse an id."""
    import hashlib
    import json as _json
    from content_batches import LIBRARIES_V1, library_records_v1
    v1s, v1c = library_records_v1("scenarios"), library_records_v1("comparisons")
    assert len(v1s) == 100 and len(v1c) == 149
    assert list(SCENARIO_LIBRARY)[:len(LIBRARIES_V1["scenarios"])] == list(LIBRARIES_V1["scenarios"])
    assert [r for _, r in library_records("scenarios")][:100] == [r for _, r in v1s]
    assert [r for _, r in library_records("comparisons")][:149] == [r for _, r in v1c]
    v2 = [n for n in list(SCENARIO_LIBRARY) + list(COMPARISON_LIBRARY) if n.startswith("lib-v2-")]
    assert all(n not in LIBRARIES_V1["scenarios"] and n not in LIBRARIES_V1["comparisons"] for n in v2)
