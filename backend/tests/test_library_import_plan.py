"""Library import plan (library_import_plan.py) and the dry-run tool's repository mode (pure)."""
import copy
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools"))

import library_import_plan as lp  # noqa: E402
import scenarios as sc  # noqa: E402
from content_batches import library_records  # noqa: E402

SCEN = library_records("scenarios")
COMP = library_records("comparisons")


def test_empty_database_inserts_everything_and_never_updates():
    p = lp.plan("scenarios", SCEN, [], sc.CATEGORIES)
    assert p["counts"] == {"insert": 100, "skip_identical": 0, "skip_existing": 0, "duplicate": 0, "blocked": 0,
                           "update": 0}
    q = lp.plan("comparisons", COMP, [])
    assert q["counts"]["insert"] == 149 and q["counts"]["update"] == 0
    assert p["import_status"] == "REVIEW" and p["import_provenance"] == "AI_GENERATED"


def test_stored_rows_are_never_overwritten():
    _, s0 = SCEN[0]
    _, s1 = SCEN[1]
    edited = {**copy.deepcopy(s1), "title": s1["title"] + " (edited)", "status": "PUBLISHED", "reviewed": True}
    p = lp.plan("scenarios", SCEN, [{**copy.deepcopy(s0), "status": "REVIEW"}, edited], sc.CATEGORIES)
    by = {i["id"]: i for i in p["items"]}
    assert by[s0["id"]]["action"] == "skip_identical"
    assert by[s1["id"]]["action"] == "skip_existing" and by[s1["id"]]["stored_status"] == "PUBLISHED"
    assert by[s1["id"]]["stored_reviewed"] is True
    assert p["counts"]["insert"] == 98 and p["counts"]["update"] == 0


def test_duplicates_by_title_and_by_headwords():
    _, s = SCEN[2]
    other = {**copy.deepcopy(s), "id": "older-situation", "title": s["title"].upper() + "!", "status": "PUBLISHED"}
    p = lp.plan("scenarios", SCEN, [other], sc.CATEGORIES)
    d = next(i for i in p["items"] if i["id"] == s["id"])
    assert d["action"] == "duplicate" and d["matches"] == [{"id": "older-situation", "status": "PUBLISHED"}]
    _, c = next((b, x) for b, x in COMP if x["id"] == "lib-lie-vs-lay")
    stored = {"id": "lay-or-lie", "title": "Different title", "headwords": ["Lay", "lie"], "status": "REVIEW"}
    q = lp.plan("comparisons", COMP, [stored])
    d = next(i for i in q["items"] if i["id"] == "lib-lie-vs-lay")
    assert d["action"] == "duplicate" and d["reason"] == "same headwords"
    assert q["counts"]["duplicate"] == 1 and q["counts"]["insert"] == 148


def test_categories_the_live_table_rejects_are_blocked():
    p = lp.plan("scenarios", SCEN, [], sc.STORED_CATEGORIES)        # as before migration 026
    assert p["counts"]["blocked"] == 60 and p["counts"]["insert"] == 40
    b = next(i for i in p["items"] if i["action"] == "blocked")
    assert "not accepted by the live table" in b["problems"][0]


def test_table_checks_and_gate():
    _, c = COMP[0]
    assert lp.table_check_problems("comparisons", c, None) == []
    bad = {**c, "id": "Bad Id", "summary": "short", "headwords": ["one"]}
    assert set(lp.table_check_problems("comparisons", bad, None)) == {"id format", "summary length", "headwords"}
    p = lp.plan("comparisons", [("x", {**c, "questions": []})], [])
    assert p["items"][0]["action"] == "blocked" and any(x.startswith("gate ") for x in p["items"][0]["problems"])


def test_schema_check_matches_migrations_022_023_026():
    cols = {t: dict(c) for t, c in lp.REQUIRED_COLUMNS.items()}
    sql = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "migrations", "proposed",
                            "026_scenario_categories.sql")).read()
    defn = "CHECK ((category = ANY (ARRAY[" + sql.split("CHECK (category IN (")[1].split("))")[0] + "])))"
    checks = {"scenarios_category_check": defn,
              "scenarios_status_check": "CHECK ((status = ANY (ARRAY['DRAFT'::text, 'REVIEW'::text])))",
              "scenarios_provenance_check": "CHECK ((provenance = ANY (ARRAY['CURATED'::text, 'AI_GENERATED'::text])))"}
    fns = ["set_scenario_status", "set_comparison_status"]
    assert lp.schema_problems(cols, checks, fns, sc.CATEGORIES) == []
    assert len(lp.constraint_values(defn)) == 25
    old = {**checks, "scenarios_category_check": "CHECK ((category = ANY (ARRAY['everyday'::text])))"}
    assert any("lacks" in x for x in lp.schema_problems(cols, old, fns, sc.CATEGORIES))
    broken = {**cols, "scenarios": {k: v for k, v in cols["scenarios"].items() if k != "response_tasks"}}
    assert "scenarios.response_tasks missing" in lp.schema_problems(broken, checks, fns, sc.CATEGORIES)
    assert any("set_comparison_status" in x for x in lp.schema_problems(cols, checks, fns[:1], sc.CATEGORIES))


def test_hash_ignores_key_order_and_status():
    _, c = COMP[0]
    reordered = json.loads(json.dumps({**c, "status": "PUBLISHED"}, sort_keys=True))
    assert lp.content_hash("comparisons", reordered) == lp.content_hash("comparisons", c)


def test_repo_only_dryrun_has_no_duplicates(tmp_path):
    import library_import as tool
    assert tool.main(["dryrun", "--repo-only", "--out", str(tmp_path)]) == 0
    r = json.loads((tmp_path / "library-dryrun.json").read_text())
    assert r["plans"]["scenarios"]["counts"]["insert"] == 100
    assert r["plans"]["comparisons"]["counts"]["insert"] == 149
    assert "| scenarios | 100 |" in (tmp_path / "library-dryrun.md").read_text()


def test_dryrun_has_no_write_statements():
    src = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools",
                            "library_import.py")).read()
    sql = src[src.index("def read_live"):src.index("def repo_stand_in")].upper()    # every query the tool runs
    for word in ("INSERT ", "UPDATE ", "DELETE ", "ALTER ", "DROP ", "TRUNCATE "):
        assert word not in sql, word
    assert "CREATE TEMP TABLE LIBRARY_DRYRUN_WRITE_PROBE" in sql      # the only one, expected to be refused
    assert "write=True" not in src
