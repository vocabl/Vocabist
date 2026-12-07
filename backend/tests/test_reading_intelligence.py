"""Personalised reading (reading_intelligence.py). Pure."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import reading_intelligence as ri  # noqa: E402

PUB = [{"id": "w_calm", "headword": "calm", "cefr": "A2"}, {"id": "w_abate", "headword": "abate", "cefr": "C1"},
       {"id": "w_harbour", "headword": "harbour", "cefr": "B1"}, {"id": "w_by", "headword": "by the way"},
       {"id": "w_rest", "headword": "rest"}]
ART = {"id": "a1", "title": "A calm morning", "level": "B1", "topic": "everyday", "status": "PUBLISHED",
       "body": "The storm abated by noon. By the way, the harbour was quiet. We rested.",
       "vocabulary": [{"headword": "harbour", "note": "a place for boats"}, {"headword": "jetty", "note": "a pier"}]}


def test_article_words_split_by_learner_status_and_published_only():
    prog = {"w_calm": {"times_seen": 3, "status": "MASTERED"}, "w_abate": {"times_seen": 1, "status": "LEARNING"}}
    r = ri.article_words(ART, PUB, prog, {"w_harbour"})
    assert [x["id"] for x in r["new"]] == ["w_harbour", "w_by", "w_rest"]      # note first; phrase; "rested"
    assert r["new"][0]["saved"] is True and r["new"][0]["note"] == "a place for boats"
    assert [x["id"] for x in r["learning"]] == ["w_abate"]                     # "abated" matches its forms
    assert [x["id"] for x in r["known"]] == ["w_calm"]                          # from the title
    assert r["practice_ids"] == ["w_harbour", "w_by", "w_rest", "w_abate"] and "w_calm" not in r["practice_ids"]
    assert r["unlinked_notes"] == [{"headword": "jetty", "note": "a pier"}]   # not a dictionary word: no link


def test_recommendations_use_level_goals_history_and_avoid_overload():
    arts = [ART,
            {**ART, "id": "a2", "level": "C2", "topic": "everyday"},
            {**ART, "id": "a3", "level": "B2", "topic": "science"},
            {**ART, "id": "a4", "level": "B1", "status": "REVIEW"},
            {**ART, "id": "a5", "level": "B1"}]
    recs = ri.recommend_articles(arts, PUB, {"w_abate": {"times_seen": 1, "status": "LEARNING"}}, "B1",
                                 ["everyday"], {"a5"})
    ids = [a["id"] for a in recs]
    assert ids[0] == "a1" and "a4" not in ids and "a5" not in ids               # unpublished and read left out
    assert ids == ["a1", "a3", "a2"]                                             # B1 goal, B2 stretch, C2 last
    assert "At your level (B1)" in recs[0]["reasons"] and "Matches your learning goals" in recs[0]["reasons"]
    assert any("you are learning" in r for r in recs[0]["reasons"])
    hws = ["alpha", "bravo", "cedar", "delta", "ember", "fable", "gleam", "haven", "ivory", "jolly", "karma", "lunar"]
    many = [{"id": "x_" + h, "headword": h} for h in hws]
    heavy = {**ART, "id": "heavy", "body": " ".join(hws)}
    light = {**ART, "id": "light"}
    order = [a["id"] for a in ri.recommend_articles([heavy, light], PUB + many, {}, "B1", [], set())]
    assert order == ["light", "heavy"]                                           # too many new words ranks lower
    assert ri.recommend_articles([], PUB, {}, None, [], set()) == []
