"""Tests for tools/ai_review_validate.py (AI preliminary review of the similarity-floor sample). Offline, stdlib only.

Synthetic workbooks are built in the test (an .xlsx is a zip of XML), so the checks run whether or not the real
workbook is committed. The unblinding file is never opened: a guard makes any attempt fail the test."""
import builtins
import copy
import hashlib
import io
import json
import os
import sys
import zipfile
from xml.sax.saxutils import escape

BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BACKEND, "tools"))

import pytest  # noqa: E402

import ai_review_validate as V  # noqa: E402

SAMPLE = json.load(open(V.ITEMS, encoding="utf-8"))["items"]
ASSESS = json.load(open(V.ASSESSMENT, encoding="utf-8"))


def col(i):
    s = ""
    i += 1
    while i:
        i, r = divmod(i - 1, 26)
        s = chr(65 + r) + s
    return s


def make_xlsx(path, rows, sheet="AI Preliminary Review", shared=False, extra_sheet=True):
    strings, sheet_rows = [], []
    for ri, row in enumerate(rows, 1):
        cells = []
        for ci, v in enumerate(row):
            ref = f"{col(ci)}{ri}"
            if isinstance(v, (int, float)):
                cells.append(f'<c r="{ref}"><v>{v}</v></c>')
            elif shared:
                strings.append(v)
                cells.append(f'<c r="{ref}" t="s"><v>{len(strings) - 1}</v></c>')
            else:
                cells.append(f'<c r="{ref}" t="inlineStr"><is><t>{escape(v)}</t></is></c>')
        sheet_rows.append(f'<row r="{ri}">{"".join(cells)}</row>')
    ns = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
    rns = 'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
    sheets = [("Read me", "rId1", "worksheets/sheet1.xml")] if extra_sheet else []
    sheets.append((sheet, "rId2", "worksheets/sheet2.xml"))
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("xl/workbook.xml", f'<workbook {ns} {rns}><sheets>' + "".join(
            f'<sheet name="{escape(n)}" sheetId="{i + 1}" r:id="{r}"/>' for i, (n, r, _) in enumerate(sheets))
            + "</sheets></workbook>")
        z.writestr("xl/_rels/workbook.xml.rels",
                   '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">' + "".join(
                       f'<Relationship Id="{r}" Type="worksheet" Target="{t}"/>' for _, r, t in sheets)
                   + "</Relationships>")
        z.writestr("xl/worksheets/sheet1.xml", f'<worksheet {ns}><sheetData><row r="1"><c r="A1" t="inlineStr">'
                   f'<is><t>notes</t></is></c></row></sheetData></worksheet>')
        z.writestr("xl/worksheets/sheet2.xml", f'<worksheet {ns}><sheetData>{"".join(sheet_rows)}</sheetData></worksheet>')
        if shared:
            z.writestr("xl/sharedStrings.xml", f'<sst {ns}>' + "".join(f"<si><t>{escape(s)}</t></si>" for s in strings)
                       + "</sst>")


def rows_from(labels=None, mutate=None):
    lab = {a["item"]: a["label"] for a in ASSESS["items"]}
    lab.update(labels or {})
    rows = [["Item ID", "Query", "Candidate word", "AI label", "AI rationale", "Confidence"]]
    for s in SAMPLE:
        v = lab[s["item"]]
        rows.append([s["item"], s["query"], s["word"], int(v) if v.isdigit() else v, f"note {s['item']}", "medium"])
    if mutate:
        mutate(rows)
    return rows


def run_build(tmp_path, rows, **kw):
    p = tmp_path / "wb.xlsx"
    make_xlsx(str(p), rows, **kw)
    return V.build(str(p))


@pytest.fixture(autouse=True)
def never_unblind(monkeypatch):
    real_open, real_zip = builtins.open, zipfile.ZipFile

    def guarded_open(f, *a, **k):
        assert "unblinding" not in str(f), "the unblinding file must never be opened"
        return real_open(f, *a, **k)

    class GuardedZip(real_zip):
        def __init__(self, f, *a, **k):
            assert "unblinding" not in str(f)
            super().__init__(f, *a, **k)
    monkeypatch.setattr(builtins, "open", guarded_open)
    monkeypatch.setattr(zipfile, "ZipFile", GuardedZip)


def test_assessment_covers_the_sample_with_item_specific_reasoning():
    items = ASSESS["items"]
    assert [a["item"] for a in items] == sorted(s["item"] for s in SAMPLE) and len(items) == 200
    assert all(a["label"] in V.LABELS and a["confidence"] in ("high", "medium", "low") for a in items)
    reasons = [a["reason"] for a in items]
    assert all(len(r) > 20 for r in reasons) and len(set(reasons)) == 200
    assert "NOT a human rating" in ASSESS["about"] and "unblinding.json" in ASSESS["about"]


def test_sample_is_unchanged():
    m = json.load(open(os.path.join(V.RESULTS, "MANIFEST.json")))
    assert V.sha256_file(V.ITEMS) == m["outputs"]["human_review/items.json"]


def test_happy_path_records_corrections_and_keeps_originals(tmp_path):
    first = ASSESS["items"][0]
    flip = {"0": "2", "2": "0", "1": "2", "X": "1"}[first["label"]]
    one = next(a for a in ASSESS["items"] if a["label"] == "1")
    rows = rows_from({first["item"]: flip, one["item"]: "3"})
    B = run_build(tmp_path, rows)
    files = V.render(B)
    ann = json.loads(files["annotations.json"])
    assert ann["classification"].startswith("AI-assisted preliminary")
    assert ann["agreement_statistics"].startswith("none computed")
    by = {x["item"]: x for x in ann["items"]}
    a = by[first["item"]]
    assert a["changed"] and a["original_ai_label"] == flip and a["validated_label"] == first["label"]
    b = by[one["item"]]
    assert b["original_ai_label"] is None and b["original_ai_label_raw"] == "3" and b["validated_label"] == "1"
    assert "invalid under the rubric" in b["change_reason"]
    assert ann["counts"]["changed"] == 2 and ann["counts"]["original_labels"]["invalid"] == 1
    if {flip, first["label"]} == {"0", "2"}:
        assert a["needs_human_adjudication"] and "0 vs 2" in a["adjudication_reason"]
    assert all(x["annotation_type"] == "ai_preliminary" and x["reasoning"] for x in ann["items"])
    orig = files["original_ai_labels.csv"].splitlines()
    assert orig[0] == "Item ID,Query,Candidate word,AI label,AI rationale,Confidence" and len(orig) == 201
    assert any(line.startswith(one["item"] + ",") and ",3," in line for line in orig)
    rep = files["validation_report.md"]
    assert "not human-review evidence" in rep and "Records checked: **200**" in rep
    assert "κ =" not in rep and "kappa =" not in rep.lower()


def test_numeric_labels_shared_strings_and_label_names(tmp_path):
    rows = rows_from()
    rows[1][3] = "2 - Correct" if rows[1][3] == 2 else rows[1][3]
    B = run_build(tmp_path, rows, shared=True, extra_sheet=False)
    assert B["chk"]["records"] == 200 and not [x for x in B["chk"]["labels"] if x["problem"]]
    assert V.norm_label("2.0") == "2" and V.norm_label("3") is None and V.norm_label("12") is None and V.norm_label("Useful") == "1" and V.norm_label("x") == "X"


@pytest.mark.parametrize("mutate,field", [
    (lambda r: r.pop(5), "missing"),
    (lambda r: r.append(list(r[3])), "duplicates"),
    (lambda r: r.__setitem__(4, [r[4][0], r[4][1] + " ", *r[4][2:]]), "mismatches"),
    (lambda r: r.__setitem__(6, [r[6][0], r[6][1], "other", *r[6][3:]]), "mismatches"),
    (lambda r: r.append(["R999", "q", "w", 0, "", ""]), "extra"),
])
def test_workbook_must_match_the_sample_exactly(tmp_path, mutate, field):
    p = tmp_path / "wb.xlsx"
    make_xlsx(str(p), rows_from(mutate=mutate))
    chk = V.check_workbook(V.parse_workbook(str(p)), SAMPLE)
    assert chk[field], chk
    others = {"missing", "duplicates", "mismatches", "extra"} - {field}
    assert not any(chk[k] for k in others if not (field == "duplicates" and k == "mismatches"))
    with pytest.raises(V.Invalid, match="does not match the 200-item sample"):
        V.build(str(p))


def test_x_without_a_note_is_a_rubric_violation(tmp_path):
    item = SAMPLE[0]["item"]

    def m(r):
        row = next(x for x in r if x[0] == item)
        row[3], row[4] = "X", ""
    B = run_build(tmp_path, rows_from(mutate=m))
    assert any(x["item"] == item and "without the required note" in x["problem"] for x in B["chk"]["labels"])


def test_wrong_or_missing_sheet_and_headers(tmp_path):
    with pytest.raises(V.Invalid, match="sheet"):
        run_build(tmp_path, rows_from(), sheet="Summary")
    with pytest.raises(V.Invalid, match="header"):
        run_build(tmp_path, [["a", "b"], ["c", "d"]])


def test_refuses_the_unblinding_file(tmp_path):
    p = tmp_path / "unblinding.json"
    with pytest.raises(V.Invalid, match="unblinding"):
        V.build(str(p))
    src = open(V.__file__, encoding="utf-8").read()
    assert "similarity_floor_study" not in src and "human_review/unblinding" not in src


def test_outputs_are_deterministic_and_check_mode(tmp_path):
    rows = rows_from({ASSESS["items"][3]["item"]: "X"})
    p = tmp_path / "wb.xlsx"
    make_xlsx(str(p), rows)
    out = tmp_path / "out"
    assert V.main(["--workbook", str(p), "--out", str(out)]) == 0
    first = {f: open(out / f, encoding="utf-8").read() for f in os.listdir(out)}
    assert V.main(["--workbook", str(p), "--out", str(out), "--check"]) == 0
    assert V.main(["--workbook", str(p), "--out", str(out)]) == 0
    assert first == {f: open(out / f, encoding="utf-8").read() for f in os.listdir(out)}
    (out / "annotations.csv").write_text("tampered")
    assert V.main(["--workbook", str(p), "--out", str(out), "--check"]) == 4
    assert V.main(["--workbook", str(tmp_path / "missing.xlsx"), "--out", str(out)]) == 3


@pytest.mark.skipif(not os.path.isfile(V.WORKBOOK), reason="workbook not committed yet")
def test_committed_outputs_are_reproduced():
    assert V.main(["--check"]) == 0
