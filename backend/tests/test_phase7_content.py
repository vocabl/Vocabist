"""Phase 7 content batches (pure, no database): level counts, provenance, no duplicates
against existing content, every entry passes the publish gate once a person has reviewed it
and is blocked until then, phrasal-verb grammar, no invented IPA, and articles/scenarios."""
import json
import os
import sys
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import scenarios as sc  # noqa: E402
from content_batches import PROVENANCE, WORD_BATCHES, all_entries  # noqa: E402
from content_batches.articles_p7 import ARTICLES_P7  # noqa: E402
from content_batches.scenarios_p7 import SCENARIOS_P7  # noqa: E402
from content_quality import article_readiness, publish_readiness  # noqa: E402
from content_validation import validate_word  # noqa: E402
from expression_content import EXPRESSIONS  # noqa: E402
from scenario_content import SCENARIOS  # noqa: E402
from seed_data import ARTICLES, TOPICS, WORDS  # noqa: E402
from vocab_schema import normalize_headword  # noqa: E402

TOPIC_SLUGS = {t["slug"] for t in TOPICS}


def _key(e):
    return normalize_headword(e["headword"])


def test_level_targets():
    cefr = Counter(e["cefr"] for n, b in WORD_BATCHES.items() if n != "p7-expressions" for e in b)
    assert cefr["A1"] + cefr["A2"] >= 100
    assert cefr["B1"] >= 75 and cefr["B2"] >= 50 and cefr["C1"] + cefr["C2"] >= 25
    assert all(e["cefr"] in {"A1", "A2", "B1", "B2", "C1", "C2"} for e in all_entries())


def test_provenance_is_honest():
    assert PROVENANCE == "AI_GENERATED"
    assert all(a["provenance"] == "AI_GENERATED" and a["status"] == "REVIEW" for a in ARTICLES_P7)


def test_no_duplicates_within_batches_or_against_existing_content():
    keys = [_key(e) for e in all_entries()]
    assert len(keys) == len(set(keys))
    with open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "word_bank.json"),
              encoding="utf-8") as f:
        bank = json.load(f)
    existing = {_key(w) for w in WORDS} | {_key(e) for e in EXPRESSIONS} | {_key(w) for w in bank}
    assert not set(keys) & existing
    assert not {a["id"] for a in ARTICLES_P7} & {a["id"] for a in ARTICLES}
    assert not {s["id"] for s in SCENARIOS_P7} & {s["id"] for s in SCENARIOS}


def test_every_entry_is_blocked_until_reviewed_then_passes():
    known = {_key(e) for e in all_entries()} | {_key(w) for w in WORDS}
    for e in all_entries():
        doc = {**e, "provenance": PROVENANCE, "status": "REVIEW"}
        assert validate_word(doc).valid, e["headword"]
        before = publish_readiness(doc, known_headwords=known)
        assert "AI_NOT_REVIEWED" in {b["code"] for b in before["blocking"]}, e["headword"]
        after = publish_readiness(doc, known_headwords=known, reviewed=True)
        assert after["ready"], (e["headword"], after["blocking"])


def test_topics_are_existing_slugs_and_no_invented_ipa():
    for e in all_entries():
        assert e.get("topic") in TOPIC_SLUGS, e["headword"]
        assert not e.get("ipa_us") and not e.get("ipa_uk") and not e.get("ipa"), e["headword"]


def test_phrasal_verbs_state_separability_and_idioms_have_no_antonyms():
    exprs = WORD_BATCHES["p7-expressions"]
    pvs = [e for e in exprs if e["entry_type"] == "phrasal_verb"]
    assert len(pvs) >= 10
    for e in pvs:
        p = e["phrasal"]
        assert p["verb"] and p["particles"], e["headword"]
        # an intransitive phrasal verb has no object to move, so separability does not apply
        assert (p["separable"] is None) if p["transitivity"] == "intransitive" else isinstance(p["separable"], bool)
    for e in exprs:
        if e["entry_type"] in ("idiom", "expression"):
            assert not e.get("antonyms"), e["headword"]


def test_articles_and_scenarios_pass_their_gates_only_after_review():
    for a in ARTICLES_P7:
        assert a["topic"] in TOPIC_SLUGS
        assert not article_readiness(a, topics=TOPIC_SLUGS)["ready"]
        assert article_readiness(a, topics=TOPIC_SLUGS, reviewed=True)["ready"], a["id"]
    assert {a["level"] for a in ARTICLES_P7} == {"A1", "A2", "B1", "B2", "C1", "C2"}
    for s in SCENARIOS_P7:
        doc = {**s, "provenance": "AI_GENERATED"}
        assert not sc.readiness(doc)["ready"], s["id"]
        assert sc.readiness(doc, reviewed=True)["ready"], s["id"]
        assert s.get("response_tasks"), s["id"]


def test_answer_positions_are_varied():
    pos = Counter(q["answer"] for a in ARTICLES_P7 for q in a["questions"])
    assert len(pos) >= 2 and max(pos.values()) < sum(pos.values())
