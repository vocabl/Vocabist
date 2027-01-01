"""Editorial content completion: source-data audits and the reviewed 30-drill collection.

These are source-data checks only. They never claim anything about the production database,
which is not reachable here: the production import/review/publish workflow is exercised in
tests/test_content_v2_api.py with an in-memory repository.
"""
import collections
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from content_pipeline import dataset, records as R  # noqa: E402
import content_v2 as cv  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
LEDGER = os.path.join(HERE, "..", "content_library", "v2", "editorial", "listen_repeat_initial_review.json")


def test_source_counts_and_review_status_are_honest():
    expected = {"listen_repeat": 1031, "listening": 385, "phrasal_verbs": 195,
                "idioms_expressions": 350, "real_world_english": 607, "confused_words": 278}
    for cat, n in expected.items():
        entries = dataset.load(cat)
        assert len(entries) == n, cat
        # every source record is an unreviewed AI draft; nothing in this repo is "published"
        assert {e["meta"]["review_status"] for e in entries} == {"REVIEW"}, cat


def test_all_drills_validate_after_editorial_corrections():
    bad = []
    for r in dataset.records("listen_repeat"):
        v = R.validate_drill({**r, "audio": R.NO_AUDIO, "pair": r.get("pair") or None,
                              "examples": r.get("examples") or []})
        if not v["ok"]:
            bad.append((r["id"], v["problems"]))
    assert bad == []
    assert cv.drill_readiness(next(r for r in dataset.records("listen_repeat") if r["id"] == "lr-cant-can"),
                              reviewed=True)["ready"]
    corrected = {r["id"]: r for r in dataset.records("listen_repeat")}
    assert corrected["lr-bit-beat"]["examples"] == ["It is a bit cold.", "Clap to the beat of the music."]
    assert corrected["lr-bet-bat"]["examples"] == ["I bet ten dollars.", "He hit the ball with a bat."]
    assert corrected["lr-ship-sheep"]["pair"] == ["ship", "sheep"]
    assert "lr-ship-sheap" not in corrected


def test_initial_collection_is_complete_and_ready_for_human_publish():
    doc = json.load(open(LEDGER))
    entries = doc["entries"]
    assert len(entries) == 30
    assert len({e["id"] for e in entries}) == 30
    assert doc["counts"] == {"reviewed": 30, "approved": 30, "published": 0,
                             "blocked_pending_human_publish_approval": 30}
    by_id = {r["id"]: r for r in dataset.records("listen_repeat")}
    focuses = collections.Counter(e["focus"] for e in entries)
    levels = collections.Counter(e["level"] for e in entries)
    assert set(focuses) == set(cv.FOCUS)
    assert levels == {"A1": 5, "A2": 8, "B1": 7, "B2": 6, "C1": 4}
    for e in entries:
        assert e["verdict"] == "approved_for_publication"
        r = by_id[e["id"]]
        assert cv.drill_readiness(r, reviewed=True)["ready"], e["id"]
        assert e["checks"]["audio_asset"].startswith("none:")
        assert e["checks"]["publish_validation"] == "pass (drill_readiness reviewed=True)"


def test_exam_source_counts_are_source_only():
    """word_bank.json is an opt-in REVIEW seed; these are not published exam counts."""
    bank = json.load(open(os.path.join(HERE, "..", "word_bank.json")))
    counts = collections.Counter()
    for w in bank:
        for e in (w.get("exam_relevance") or []):
            counts[e] += 1
    assert counts == {"ielts": 206, "toefl": 210, "sat": 102, "gre": 96, "gmat": 86}
    assert all(not w.get("status") for w in bank)      # source records carry no published status
