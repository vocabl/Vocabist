"""Track B QA tool (tools/content_v2_qa.py): read-only, deterministic, and the committed report
matches the dataset."""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
BACKEND = os.path.dirname(HERE)
sys.path.insert(0, BACKEND)
sys.path.insert(0, os.path.join(BACKEND, "tools"))

import content_v2_qa as qa  # noqa: E402

REPORT = os.path.join(os.path.dirname(BACKEND), "docs", "CONTENT_QA_TRACK_B.md")


def test_every_record_passes_and_nothing_is_duplicated():
    rep = qa.run()
    assert rep["total_records"] == sum(c["records"] for c in rep["categories"].values())
    for c in rep["categories"].values():
        assert c["validator"]["failing"] == 0, (c["category"], c["validator"]["examples"])
        assert c["duplicates"]["count"] == 0, (c["category"], c["duplicates"]["items"])
    assert rep["cross_collection_headwords"] == []
    a = rep["categories"]["listening"]["answers"]
    assert a["answer_index_out_of_range"] == [] and a["evidence_not_in_transcript"] == []
    assert a["position_bias"] is False
    ipa = rep["categories"]["listen_repeat"]["ipa"]
    assert ipa["non_ipa_count"] == 0 and ipa["verified_by_phonetician"] == 0 and ipa["syllables_present"] == 0


def test_ipa_check_rejects_letters_outside_the_set():
    out = qa._ipa([{"id": "a", "sound": "/θ/"}, {"id": "b", "sound": "th sound"}, {"id": "c", "sound": "/əʊ/"}])
    assert out["with_ipa"] == 3
    assert [b["id"] for b in out["non_ipa_characters"]] == ["b"]
    assert out["uk_markers"] == 1


def test_answer_position_bias_is_reported():
    recs = [{"id": f"x{i}", "transcript": [{"speaker": "A", "text": "The shop opens at nine."}],
             "questions": [{"answer": 0, "options": ["a", "b", "c"], "evidence": "opens at nine"}]} for i in range(5)]
    a = qa._listening_answers(recs)
    assert a["position_bias"] is True and a["answer_position_share"] == {"0": 1.0}
    recs[0]["questions"][0]["answer"] = 7
    recs[1]["questions"][0]["evidence"] = "closes at ten"
    a = qa._listening_answers(recs)
    assert a["answer_index_out_of_range"] == ["x0#0"] and a["evidence_not_in_transcript"] == ["x1#0"]


def test_committed_report_is_current():
    with open(REPORT, encoding="utf-8") as f:
        assert f.read() == qa.markdown(qa.run()), "regenerate: python backend/tools/content_v2_qa.py --markdown --out docs/CONTENT_QA_TRACK_B.md"
