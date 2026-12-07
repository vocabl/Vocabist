"""Publish readiness rules (content_quality.py), the pronunciation backfill, the
repository seed content and the ingestion status rule. Pure: no database, no network."""
import copy
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest  # noqa: E402

from content_quality import publish_readiness, uses_word, ipa_problems  # noqa: E402
from content_validation import validate_word  # noqa: E402
from content_ingest import resolve_status  # noqa: E402
from seed_data import WORDS, EXAMS, SEED_COLLOCATIONS, SEED_CONTEXTUAL_EXAMPLES  # noqa: E402
from vocab_schema import build_pronunciation  # noqa: E402

BANK = json.load(open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "word_bank.json")))

GOOD = {
    "headword": "abate", "simple_definition": "to become less strong", "example": "The storm abated by noon.",
    "easy_example": "The rain started to abate.", "phonetic_us": "/əˈbeɪt/", "phonetic_uk": "/əˈbeɪt/",
    "collocations": ["the storm abated"], "synonyms": ["lessen"], "antonyms": ["intensify"],
    "provenance": "CURATED",
}


def codes(r, kind):
    return {x["code"] for x in r[kind]}


def test_a_complete_word_is_ready():
    r = publish_readiness(GOOD)
    assert r["ready"] and not r["blocking"]


@pytest.mark.parametrize("change, code", [
    ({"example": ""}, "MISSING_EXAMPLE"),
    ({"example": "The weather got better by noon."}, "EXAMPLE_LACKS_WORD"),
    ({"phonetic_us": "abate"}, "INVALID_IPA"),
    ({"phonetic_uk": "/əˈbeɪt1/"}, "INVALID_IPA"),
    ({"collocations": ["abate"]}, "MALFORMED_COLLOCATIONS"),                       # one word is not a collocation
    ({"collocations": ["make a decision"]}, "MALFORMED_COLLOCATIONS"),             # does not contain the word
    ({"contextual_examples": [{"sentence": "Nothing here.", "context": "news"}]}, "MALFORMED_CONTEXTUAL_EXAMPLES"),
    ({"contextual_examples": ["The storm abated."]}, "MALFORMED_CONTEXTUAL_EXAMPLES"),
    ({"antonyms": ["lessen"]}, "RELATION_CONFLICT"),
    ({"provenance": "AI_GENERATED"}, "AI_NOT_REVIEWED"),
])
def test_blocking_rules(change, code):
    r = publish_readiness({**GOOD, **change})
    assert not r["ready"] and code in codes(r, "blocking")


def test_ai_content_publishes_only_after_an_explicit_review():
    w = {**GOOD, "provenance": "AI_GENERATED"}
    assert publish_readiness(w, reviewed=True)["ready"]
    assert publish_readiness({**w, "human_reviewed": True})["ready"]


def test_warnings_do_not_block():
    w = {**GOOD, "collocations": [], "easy_example": "", "phonetic_us": None, "phonetic_uk": None,
         "phonetic": "/əˈbeɪt/", "confusing_words": ["lessen"]}
    r = publish_readiness(w, known_headwords={"abate"})
    assert r["ready"]
    assert {"MISSING_COLLOCATIONS", "FEW_EXAMPLES", "PRONUNCIATION_ACCENT_UNVERIFIED",
            "RELATION_OVERLAP", "RELATION_UNRESOLVED"} <= codes(r, "warnings")


def test_word_forms_and_circular_definitions():
    assert uses_word("Prices are abating.", "abate") and uses_word("She studied hard.", "study")
    assert uses_word("They stopped early.", "stop") and uses_word("Take off your shoes.", "take off")
    assert not uses_word("The weather improved.", "abate")
    r = publish_readiness({**GOOD, "simple_definition": "to make something abate or abate less"})
    assert "CIRCULAR_DEFINITION" in codes(r, "warnings")
    for hw, d in (("study", "To study means to spend time learning."), ("class", "A class is a group of students."),
                  ("calm", "Someone who is calm feels peaceful.")):        # COBUILD style: not circular
        w = {**GOOD, "headword": hw, "simple_definition": d, "example": f"I {hw} a lot.", "collocations": []}
        assert "CIRCULAR_DEFINITION" not in codes(publish_readiness(w), "warnings")


def test_ipa_checks():
    assert ipa_problems("/ˈwɔːtər/") is None and ipa_problems("[ˈwɔːɾɚ]") is None and ipa_problems(None) is None
    assert ipa_problems("water") and ipa_problems("/WAter/") and ipa_problems("/ab/cd/")


def test_flat_phonetic_is_no_longer_copied_into_both_accents():
    p = build_pronunciation({"phonetic": "/klɑːs/"})          # a British form; US is /klæs/
    assert p["ipa"] == "/klɑːs/" and p["us"]["ipa"] is None and p["uk"]["ipa"] is None
    p = build_pronunciation({"phonetic": "/x/", "phonetic_us": "/klæs/", "phonetic_uk": "/klɑːs/"})
    assert p["us"]["ipa"] == "/klæs/" and p["uk"]["ipa"] == "/klɑːs/"


def test_seed_words_are_ready_with_collocations_and_context():
    known = {w["headword"] for w in WORDS}
    assert set(SEED_COLLOCATIONS) == known and set(SEED_CONTEXTUAL_EXAMPLES) == known
    for w in WORDS:
        r = publish_readiness(w)
        assert r["ready"], (w["headword"], r["blocking"])
        assert "MISSING_COLLOCATIONS" not in codes(r, "warnings") and "FEW_EXAMPLES" not in codes(r, "warnings")
        assert len(w["collocations"]) >= 3 and w["contextual_examples"][0]["context"]


def test_word_bank_has_no_blocking_issue_and_stays_review():
    assert len(BANK) == 210
    blocked = {w["headword"]: codes(publish_readiness(w), "blocking") for w in BANK}
    assert not {k: v for k, v in blocked.items() if v}


def test_ingest_downgrades_a_word_that_is_not_ready_to_review():
    slugs = {e["slug"] for e in EXAMS}
    ok = validate_word(copy.deepcopy(WORDS[0]), known_exam_slugs=slugs)
    assert resolve_status("CURATED", ok, "PUBLISHED", ok.normalized_data) == "PUBLISHED"
    bad_raw = {**copy.deepcopy(WORDS[0]), "example": "No usage of the word here."}
    bad = validate_word(bad_raw, known_exam_slugs=slugs)
    assert bad.valid and resolve_status("CURATED", bad, "PUBLISHED", bad.normalized_data) == "REVIEW"
    assert resolve_status("AI_GENERATED", ok, "PUBLISHED", ok.normalized_data) == "REVIEW"


def test_reading_articles_cover_every_level_with_valid_topics():
    from seed_data import ARTICLES, TOPICS
    slugs = {t["slug"] for t in TOPICS}
    assert len({a["id"] for a in ARTICLES}) == len(ARTICLES)
    assert {a["level"] for a in ARTICLES} == {"A1", "A2", "B1", "B2", "C1", "C2"}
    for a in ARTICLES:
        n = len(a["body"].split())
        assert a["topic"] in slugs and a["title"] and a["excerpt"] and 60 <= n <= 200, a["id"]
        assert 1 <= a["minutes"] <= max(1, round(n / 40) + 1), a["id"]        # reading time is plausible


def test_family_and_relation_rules():
    w = {**GOOD, "headword": "corollary", "part_of_speech": "noun", "example": "A corollary follows.",
         "collocations": ["a natural corollary"], "word_family": ["corollary"], "antonyms": ["cause"]}
    r = publish_readiness(w)
    assert not r["ready"] and "FAMILY_INCLUDES_WORD" in codes(r, "blocking")       # the word is not its own family
    assert "CHECK_NOUN_ANTONYMS" in codes(r, "warnings")
    assert "CHECK_NOUN_ANTONYMS" not in codes(publish_readiness(GOOD), "warnings")  # a verb
    infl = publish_readiness({**GOOD, "part_of_speech": "verb", "word_family": ["abated", "abatement"]})
    assert infl["ready"] and "FAMILY_INFLECTION" in codes(infl, "warnings")
    assert "abatement" not in next(x["message"] for x in infl["warnings"] if x["code"] == "FAMILY_INFLECTION")
    noun = publish_readiness({**GOOD, "headword": "class", "part_of_speech": "noun", "example": "Our class meets.",
                              "collocations": ["a large class"], "word_family": ["classes", "classroom"]})
    assert "FAMILY_INFLECTION" in codes(noun, "warnings")
    assert "NON_ENGLISH_TEXT" in codes(publish_readiness({**GOOD, "synonyms": ["lessen", "幅"]}), "blocking")
    assert "SELF_SYNONYM" in codes(publish_readiness({**GOOD, "synonyms": ["abate"]}), "blocking")
    for fld in ("antonyms", "related", "confusing_words"):
        assert "SELF_RELATION" in codes(publish_readiness({**GOOD, fld: ["Abate"]}), "blocking"), fld
    approx = {**GOOD, "relations": {"synonyms": [{"headword": "lessen", "approximate": True}]}}
    assert publish_readiness(approx)["ready"]                                        # near-synonyms may be labelled


def test_word_bank_has_no_family_self_references_or_forced_noun_antonyms():
    for w in BANK:
        r = publish_readiness(w)
        assert not {"FAMILY_INCLUDES_WORD", "NON_ENGLISH_TEXT", "SELF_SYNONYM", "SELF_RELATION"} & codes(r, "blocking"), w["headword"]
        assert "FAMILY_INFLECTION" not in codes(r, "warnings"), w["headword"]
    nouns_with_antonyms = [w["headword"] for w in BANK if w["part_of_speech"] == "noun" and w.get("antonyms")]
    assert len(nouns_with_antonyms) == 22                                            # reviewed true opposites only
