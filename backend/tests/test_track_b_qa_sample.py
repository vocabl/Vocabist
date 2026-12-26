"""The 25-item Track B manual QA sample is reproducible, representative, and never decides anything."""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE.parent / "tools"))

import track_b_qa_sample as S  # noqa: E402

DOC = HERE.parent.parent / "docs" / "TRACK_B_QA_SAMPLE.md"


def test_the_sample_is_25_items_in_the_requested_mix_and_reproducible():
    a, b = S.checklist(), S.checklist()
    assert a == b and a["counts"] == {"words": 10, "listening": 8, "drills": 7}
    ids = [i["id"] for i in a["items"]]
    assert len(ids) == len(set(ids)) == 25
    by = {}
    for i in a["items"]:
        by.setdefault(i["collection"], []).append(i)
    assert {k: len(v) for k, v in by.items()} == {"real_world_english": 4, "idioms_expressions": 3, "phrasal_verbs": 3,
                                                    "listening": 8, "listen_repeat": 7}
    assert S.checklist("another-seed")["items"] != a["items"]


def test_the_sample_spreads_over_levels_and_content_types_and_uses_real_records():
    s = S.checklist()
    recs = S._records()
    known = {r["id"] for v in recs.values() for r in v}
    assert all(i["id"] in known for i in s["items"])
    for coll in ("listening", "listen_repeat"):
        items = [i for i in s["items"] if i["collection"] == coll]
        assert len({i["content_type"] for i in items}) == len(items)          # one per genre / focus
        assert len({i["level"] for i in items}) >= 4
    words = [i for i in s["items"] if i["content_type"].startswith("word")]
    assert len({i["level"] for i in words}) >= 4 and len({i["content_type"] for i in words}) >= 3


def test_every_item_has_checks_and_empty_decision_fields():
    for i in S.checklist()["items"]:
        assert i["checks"] and i["decision"] == "" and i["notes"] == ""
        kind = i["content_type"].split(":")[0]
        assert i["checks"] == S.CHECKS[kind]
    drills = [i for i in S.checklist()["items"] if i["collection"] == "listen_repeat"]
    assert all(any("pronunciation_detail_needs_expert_check" in w for w in i["warnings"]) for i in drills)


def test_the_committed_checklist_matches_the_generator():
    assert DOC.read_text(encoding="utf-8") == S.markdown(S.checklist()), \
        "docs/TRACK_B_QA_SAMPLE.md is stale: run python tools/track_b_qa_sample.py --out ../docs/TRACK_B_QA_SAMPLE.md"
    text = DOC.read_text(encoding="utf-8")
    assert "Nothing here approves, rejects or publishes" in text
