"""Personal knowledge graph (knowledge_graph.py): learner states from existing progress,
validated editorial edges, published-only targets. Pure: no database, no network."""
import copy
import json
import os
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import knowledge_graph as kg  # noqa: E402

NOW = datetime(2026, 12, 6, 12, 0, tzinfo=timezone.utc)
BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def W(i, topic="everyday", status="PUBLISHED", **rel):
    return {"id": i, "headword": i, "cefr": "B1", "topic": topic, "status": status,
            "simple_definition": f"def {i}", "relations": {f: [{"ref": None, "headword": h} for h in hs]
                                                           for f, hs in rel.items()}}


def P(status, recent=(1,), wrong=0, nr_days=5):
    return {"status": status, "times_seen": 3, "recent_results": list(recent), "times_wrong": wrong,
            "next_review_at": NOW + timedelta(days=nr_days)}


def test_learner_state_comes_from_existing_progress():
    s = kg.learner_state
    assert s(None, False, False, NOW) == "new" and s(None, False, True, NOW) == "discovered"
    assert s(None, True, True, NOW) == "saved"
    assert s(P("LEARNING"), False, False, NOW) == "learning"
    assert s(P("LEARNING", recent=(0, 1, 0)), False, False, NOW) == "struggling"
    assert s(P("RECALLING"), False, False, NOW) == "approaching_mastery"
    assert s(P("MASTERED"), False, False, NOW) == "mastered"
    assert s(P("MASTERED", nr_days=-1), False, False, NOW) == "maintenance"     # FSRS due date passed
    assert s({"status": "SEEN", "times_seen": 0}, False, False, NOW) == "new"   # never answered
    assert set(kg.STATE_LABELS) == set(kg.STATES)


def test_edges_are_validated_published_only_and_never_invented():
    calm = W("calm", synonyms=["peaceful", "calm", "peaceful"], antonyms=["anxious", "draft"],
             related=["missing"], confusing_words=["clam"])
    pub = [calm, W("peaceful"), W("anxious"), W("clam")]
    by_id = {w["id"]: w for w in pub}
    by_key = {w["id"]: w for w in pub}
    r = kg.resolve_edges(calm, by_id, by_key)
    assert {t: [x["id"] for x in xs] for t, xs in r["edges"].items()} == {
        "synonyms": ["peaceful"], "antonyms": ["anxious"], "confusing_words": ["clam"]}
    # "draft" (unpublished) and "missing" are unresolved; the self entry and the repeat are reported
    assert r["issues"] == {"self_reference": 1, "duplicate": 1, "unresolved": 2, "conflicting_type": 0}


def test_similar_and_opposite_at_once_is_dropped_as_a_conflict():
    a = W("a", synonyms=["b"], antonyms=["b"])
    pub = [a, W("b")]
    r = kg.resolve_edges(a, {w["id"]: w for w in pub}, {w["id"]: w for w in pub})
    assert r["edges"] == {} and r["issues"]["conflicting_type"] == 1


def test_connections_view_has_reasons_states_and_topic_neighbours():
    calm = {**W("calm", synonyms=["peaceful"], antonyms=["anxious"]), "collocations": ["stay calm", "calm down"]}
    pub = [calm, W("peaceful"), W("anxious"), W("relaxed"), W("tense"), W("quark", topic="science")]
    prog = {"anxious": P("LEARNING", recent=(0, 0)), "relaxed": P("MASTERED")}
    out = kg.word_connections(calm, pub, prog, {"peaceful"}, set(), NOW, {"everyday": "Everyday English"})
    g = {x["type"]: x for x in out["groups"]}
    assert [x["type"] for x in out["groups"]] == ["synonyms", "antonyms", "topic"]
    assert g["synonyms"]["items"][0]["state"] == "saved"
    assert g["antonyms"]["items"][0]["state"] == "struggling"
    assert g["antonyms"]["items"][0]["reason"] == "“anxious” means the opposite of “calm”."
    topic_ids = [x["id"] for x in g["topic"]["items"]]
    assert topic_ids == ["tense", "relaxed"]                 # new before mastered; no repeats, no other topic
    assert g["topic"]["label"] == "Same topic: Everyday English" and g["topic"]["source"] == "topic"
    assert out["collocations"] == ["stay calm", "calm down"]
    assert out["suggested_next"]["id"] == "peaceful"
    assert out["state_counts"]["struggling"] == 1


def test_repository_vocabulary_has_no_self_references_or_conflicts():
    from seed_data import WORDS
    bank = json.load(open(os.path.join(BACKEND, "word_bank.json")))
    words = [{**copy.deepcopy(w), "id": w["headword"]} for w in WORDS] + [{**w, "id": w["headword"]} for w in bank]
    r = kg.graph_integrity(words)
    assert r["self_reference"] == 0 and r["conflicting_type"] == 0 and r["contradicting_pairs"] == 0
    assert r["family_includes_word"] == 0


def test_reviewed_near_synonyms_are_labelled_as_such():
    a = {"id": "big", "headword": "big", "topic": None,
         "relations": {"synonyms": [{"headword": "huge", "approximate": True}, {"headword": "large"}]}}
    pub = [a, W("huge"), W("large")]
    g = kg.word_connections(a, pub, {}, set(), set(), NOW)["groups"][0]["items"]
    assert g[0]["near_synonym"] is True and "not always interchangeable" in g[0]["reason"]
    assert "near_synonym" not in g[1]
