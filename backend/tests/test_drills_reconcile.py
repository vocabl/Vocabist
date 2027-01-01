"""tools/drills_reconcile.py (offline, no database) and the proposed drill correction plan."""
import json
import os
import sys

BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BACKEND, "tools"))

import drills_reconcile as R  # noqa: E402


def _row(rid, **rec):
    return {"meta": {"review_status": "REVIEW"}, "record": {"id": rid, "text": rid, **rec}}


def test_reconcile_classifies_every_id():
    prod = [_row("a"), _row("b", examples=["old"]), _row("gone")]
    src = [_row("a"), _row("b", examples=["new"]), _row("new")]
    r = R.reconcile(prod, src, ["a", "b"])
    assert r["identical"] == 1 and list(r["changed"]) == ["b"] and r["changed"]["b"]["fields"] == ["examples"]
    assert r["missing_in_production"] == ["new"] and r["only_in_production"] == ["gone"]
    assert r["ledger"] == {"ids": 2, "identical_in_production": 1, "changed": ["b"], "missing_in_production": []}
    assert r["expected_dry_run"]["insert"] == 1 and r["expected_dry_run"]["same_id_content_differs"] == 1


def test_proposed_corrections_match_the_source_dataset():
    plan = json.load(open(os.path.join(BACKEND, "content_library", "v2", "corrections", "proposed",
                                       "drill-examples-2027-01-01.json")))
    src = {json.loads(l)["record"]["id"]: json.loads(l)["record"]
           for l in open(os.path.join(BACKEND, "content_library", "v2", "listen_repeat.jsonl")) if l.strip()}
    for c in plan["corrections"]:
        assert src[c["id"]][c["field"]] == c["to"] and c["from"] != c["to"]
    assert "lr-ship-sheap" not in src
    ledger = {e["id"] for e in json.load(open(os.path.join(BACKEND, "content_library", "v2", "editorial",
                                                           "listen_repeat_initial_review.json")))["entries"]}
    assert not ledger & ({c["id"] for c in plan["corrections"]} | {"lr-ship-sheap"})
