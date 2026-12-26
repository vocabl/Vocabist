"""M0 verification tests for Track B committed corrections and Wave 1 distractor rebalancing."""
import copy
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
BACKEND = os.path.dirname(HERE)
sys.path.insert(0, BACKEND)
sys.path.insert(0, os.path.join(BACKEND, "tools"))

import content_v2_import as imp  # noqa: E402
from content_pipeline import dataset, records as R  # noqa: E402

CORRECTIONS_DIR = os.path.join(BACKEND, "content_library", "v2", "corrections")
TRACK_B_42 = os.path.join(CORRECTIONS_DIR, "track-b-2026-12-15.json")
WAVE1_CUES = os.path.join(CORRECTIONS_DIR, "track-b-wave1-length-cues-2026-12-25.json")


def _apply_corrections(rows_by_id: dict, corrections: list) -> dict:
    updated = copy.deepcopy(rows_by_id)
    for c in corrections:
        row = updated[c["id"]]
        if "index" in c:
            q = row[c["field"]][c["index"]]
            assert q[c["key"]] in (c["from"], c["to"]), (c["id"], c["index"], c["key"], q[c["key"]])
            q[c["key"]] = copy.deepcopy(c["to"])
        else:
            assert row[c["field"]] in (c["from"], c["to"]), (c["id"], c["field"], row[c["field"]])
            row[c["field"]] = copy.deepcopy(c["to"])
    return updated


def test_committed_42_track_b_corrections_are_valid_and_review_only():
    doc = json.loads(open(TRACK_B_42, encoding="utf-8").read())
    assert doc["status_after"] == "REVIEW"
    assert len(doc["corrections"]) == 42

    drills_corr, _ = imp.load_corrections("drills", imp.Path(TRACK_B_42))
    listening_corr, _ = imp.load_corrections("listening", imp.Path(TRACK_B_42))
    assert len(drills_corr) == 24
    assert len(listening_corr) == 18
    assert len({c["id"] for c in drills_corr}) == 16
    assert len({c["id"] for c in listening_corr}) == 18

    drills = {r["id"]: r for r in dataset.records("listen_repeat")}
    updated_drills = _apply_corrections(drills, drills_corr)
    for cid in {c["id"] for c in drills_corr}:
        res = R.validate_drill(updated_drills[cid])
        assert res["ok"], (cid, res)

    listening = {r["id"]: r for r in dataset.records("listening")}
    updated_listening = _apply_corrections(listening, listening_corr)
    for cid in {c["id"] for c in listening_corr}:
        res = R.validate_listening(updated_listening[cid])
        assert res["ok"], (cid, res)


def test_wave1_length_cue_rebalancing_eliminates_cues_without_publishing():
    doc = json.loads(open(WAVE1_CUES, encoding="utf-8").read())
    assert doc["status_after"] == "REVIEW"
    corr, _ = imp.load_corrections("listening", imp.Path(WAVE1_CUES))
    assert len(corr) == 101
    target_ids = {c["id"] for c in corr}
    assert len(target_ids) == 50

    listening = {r["id"]: r for r in dataset.records("listening")}
    before_cues = sum(len(R.answer_length_cues(listening[rid]["questions"])) for rid in target_ids)
    assert before_cues == 101

    updated = _apply_corrections(listening, corr)
    for rid in target_ids:
        orig_qs = listening[rid]["questions"]
        new_qs = updated[rid]["questions"]
        assert len(orig_qs) == len(new_qs)
        for oq, nq in zip(orig_qs, new_qs):
            assert oq["answer"] == nq["answer"]
            assert oq["options"][oq["answer"]] == nq["options"][nq["answer"]]
        assert R.answer_length_cues(new_qs) == [], rid
        res = R.validate_listening(updated[rid])
        assert res["ok"], (rid, res)
        assert "answer_length_cue" not in res["flags"], (rid, res["flags"])
