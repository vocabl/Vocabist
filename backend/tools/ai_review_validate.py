"""Validate the AI preliminary review workbook for the similarity-floor human-review sample.

docs/ai/SIMILARITY_FLOOR_RECALIBRATION.md, section 9 defines the 200-item blinded sample
(backend/benchmarks/similarity_floor/results/human_review/items.json) and the rubric (2 / 1 / 0 / X). This tool:

  1. reads the workbook's "AI Preliminary Review" sheet (stdlib only: .xlsx is a zip of XML), preserving every
     original value;
  2. verifies it holds exactly the 200 sample items: no missing, extra or duplicate item ids, and identical query and
     candidate word for every item;
  3. validates every AI label against the rubric (allowed values, X needs a note);
  4. applies the independent rubric assessment in ai_review/validator_assessment.json (item-specific reasoning,
     confidence, adjudication flag). Where it differs from the original AI label, the validated label replaces it
     and the change is recorded. The original labels are kept unchanged in original_ai_labels.csv;
  5. writes annotations.json, annotations.csv, original_ai_labels.csv and validation_report.md, deterministically
     (no timestamps; input sha256 recorded).

Everything produced is an AI-assisted PRELIMINARY annotation, not a human rating. The tool computes no agreement
statistic (no Cohen's or Fleiss' kappa): two AI passes are not independent human reviewers.

Blinding: the tool never opens the unblinding file, does not import the study module and refuses any input path
whose name contains "unblinding". Inputs are the workbook, items.json and the assessment only.

  python tools/ai_review_validate.py            # write the outputs
  python tools/ai_review_validate.py --check    # fail unless the committed outputs are reproduced exactly
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import os
import re
import sys
import zipfile
from collections import Counter
from typing import Any, Dict, List, Optional, Tuple
from xml.etree import ElementTree as ET

BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO = os.path.dirname(BACKEND)
RESULTS = os.path.join(BACKEND, "benchmarks", "similarity_floor", "results")
ITEMS = os.path.join(RESULTS, "human_review", "items.json")
OUT = os.path.join(RESULTS, "ai_review")
ASSESSMENT = os.path.join(OUT, "validator_assessment.json")
WORKBOOK = os.path.join(REPO, "docs", "ai", "reviews", "Vocabist_AI_Preliminary_Review_200_Items.xlsx")
SHEET = "ai preliminary review"
VERSION = "1.0.0"
LABELS = ("0", "1", "2", "X")
LABEL_NAMES = {"2": "Correct", "1": "Useful", "0": "Not useful", "X": "Cannot judge"}
CLASSIFICATION = "AI-assisted preliminary annotation (not a human rating; not human-review evidence)"

NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
      "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
      "pr": "http://schemas.openxmlformats.org/package/2006/relationships"}
HEADERS = {
    "item": {"item", "item id", "item_id", "itemid", "id", "review item", "item no", "item #"},
    "query": {"query", "search query", "query text"},
    "word": {"word", "candidate", "candidate word", "candidate_word", "returned word", "result", "term"},
    "label": {"label", "ai label", "ai_label", "ai preliminary label", "preliminary label", "rating", "ai rating",
              "score", "ai score", "relevance", "judgement", "judgment", "ai judgement", "ai judgment"},
    "notes": {"notes", "note", "reason", "reasoning", "rationale", "comment", "comments", "ai notes", "ai reasoning",
              "ai rationale", "explanation"},
    "confidence": {"confidence", "ai confidence"},
}


class Invalid(Exception):
    pass


def _guard(path: str) -> str:
    if "unblinding" in os.path.basename(path).lower():
        raise Invalid(f"refusing to read {os.path.basename(path)}: the unblinding file must stay closed")
    return path


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(_guard(path), "rb") as f:
        for b in iter(lambda: f.read(1 << 16), b""):
            h.update(b)
    return h.hexdigest()


# --------------------------------------------------------------------------- xlsx (stdlib)
def _col(ref: str) -> int:
    n = 0
    for ch in re.match(r"[A-Z]+", ref).group(0):
        n = n * 26 + (ord(ch) - 64)
    return n - 1


def read_sheet(path: str, wanted: str = SHEET) -> Tuple[str, List[List[str]]]:
    """Rows of the sheet whose normalised name contains `wanted`, every cell as text (numbers as written)."""
    with zipfile.ZipFile(_guard(path)) as z:
        wb = ET.fromstring(z.read("xl/workbook.xml"))
        rels = ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))
        target = {r.get("Id"): r.get("Target") for r in rels.findall("pr:Relationship", NS)}
        sheets = [(s.get("name"), s.get(f"{{{NS['r']}}}id")) for s in wb.findall("m:sheets/m:sheet", NS)]
        match = [s for s in sheets if wanted in " ".join(s[0].lower().replace("_", " ").split())]
        if len(match) != 1:
            raise Invalid(f"expected one sheet named like '{wanted}', found {[s[0] for s in sheets]}")
        name, rid = match[0]
        t = target[rid].lstrip("/")
        t = t if t.startswith("xl/") else "xl/" + t
        shared: List[str] = []
        if "xl/sharedStrings.xml" in z.namelist():
            for si in ET.fromstring(z.read("xl/sharedStrings.xml")).findall("m:si", NS):
                shared.append("".join(x.text or "" for x in si.iter(f"{{{NS['m']}}}t")))
        root = ET.fromstring(z.read(t))
    rows: List[List[str]] = []
    for row in root.findall("m:sheetData/m:row", NS):
        cells: Dict[int, str] = {}
        for c in row.findall("m:c", NS):
            typ, v = c.get("t"), c.find("m:v", NS)
            if typ == "s":
                val = shared[int(v.text)] if v is not None else ""
            elif typ == "inlineStr":
                val = "".join(x.text or "" for x in c.iter(f"{{{NS['m']}}}t"))
            elif typ == "b":
                val = "TRUE" if (v is not None and v.text == "1") else "FALSE"
            else:
                val = v.text if v is not None and v.text is not None else ""
                if typ in (None, "n") and re.fullmatch(r"-?\d+\.0+", val):
                    val = val.split(".")[0]                      # 2.0 -> 2
            cells[_col(c.get("r"))] = val
        if cells:
            rows.append([cells.get(i, "") for i in range(max(cells) + 1)])
    return name, rows


def _norm_header(h: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9#_ ]", " ", (h or "").lower()).replace("_", " ").split())


def parse_workbook(path: str) -> Dict[str, Any]:
    name, rows = read_sheet(path)
    for hi, row in enumerate(rows):
        heads = [_norm_header(h) for h in row]
        cols = {}
        for key, names in HEADERS.items():
            names_n = {_norm_header(n) for n in names}
            hits = [i for i, h in enumerate(heads) if h in names_n]
            if hits:
                cols[key] = hits[0]
        if {"item", "query", "word", "label"} <= set(cols):
            break
    else:
        raise Invalid(f"sheet '{name}': no header row with item, query, word and label columns "
                      f"(first rows: {rows[:3]})")
    header = rows[hi]
    records = []
    for r in rows[hi + 1:]:
        if not any(x.strip() for x in r):
            continue
        get = lambda k: (r[cols[k]] if k in cols and cols[k] < len(r) else "")
        records.append({"item": get("item").strip(), "query": get("query"), "word": get("word"),
                        "label_raw": get("label"), "notes": get("notes"), "confidence": get("confidence"),
                        "raw": {header[i] or f"col{i + 1}": (r[i] if i < len(r) else "") for i in range(len(header))}})
    return {"sheet": name, "header": header, "columns": cols, "records": records}


def norm_label(raw: str) -> Optional[str]:
    s = (raw or "").strip()
    m = re.fullmatch(r"([012]|[xX])(?:\s*[-–:.(].*)?", s)
    if m:
        return m.group(1).upper()
    low = s.lower()
    for k, v in (("cannot judge", "X"), ("not useful", "0"), ("useful", "1"), ("correct", "2")):
        if low.startswith(k):
            return v
    return None


# --------------------------------------------------------------------------- validation
def load_inputs(workbook: str, items: str = ITEMS, assessment: str = ASSESSMENT):
    for p in (workbook, items, assessment):
        _guard(p)
        if not os.path.isfile(p):
            raise Invalid(f"input missing: {os.path.relpath(p, REPO)}")
    sample = json.load(open(items, encoding="utf-8"))["items"]
    ass = json.load(open(assessment, encoding="utf-8"))
    return parse_workbook(workbook), sample, ass


def check_assessment(sample, ass) -> Dict[str, Dict[str, Any]]:
    by = {}
    for a in ass["items"]:
        if a["item"] in by:
            raise Invalid(f"assessment: duplicate item {a['item']}")
        if a["label"] not in LABELS or a["confidence"] not in ("high", "medium", "low") or not a["reason"].strip():
            raise Invalid(f"assessment: invalid entry for {a['item']}")
        by[a["item"]] = a
    if set(by) != {s["item"] for s in sample}:
        raise Invalid("assessment does not cover exactly the sample items")
    return by


def check_workbook(wb, sample) -> Dict[str, Any]:
    ids = [r["item"] for r in wb["records"]]
    want = {s["item"]: s for s in sample}
    dup = sorted(k for k, n in Counter(ids).items() if n > 1)
    missing = sorted(set(want) - set(ids))
    extra = sorted(set(ids) - set(want))
    mism = []
    for r in wb["records"]:
        s = want.get(r["item"])
        if not s:
            continue
        for f in ("query", "word"):
            if r[f] != s[f]:
                kind = "whitespace/case only" if r[f].strip().lower() == s[f].strip().lower() else "different"
                mism.append({"item": r["item"], "field": f, "workbook": r[f], "sample": s[f], "kind": kind})
    labels = []
    for r in wb["records"]:
        lab = norm_label(r["label_raw"])
        problem = None
        if lab is None:
            problem = f"label '{r['label_raw']}' is not one of 2 / 1 / 0 / X"
        elif lab == "X" and not (r["notes"] or "").strip():
            problem = "X (cannot judge) without the required note"
        labels.append({"item": r["item"], "label": lab, "problem": problem})
    return {"records": len(ids), "unique_ids": len(set(ids)), "duplicates": dup, "missing": missing, "extra": extra,
            "mismatches": mism, "labels": labels}


def build(workbook: str = WORKBOOK, items: str = ITEMS, assessment: str = ASSESSMENT) -> Dict[str, Any]:
    wb, sample, ass = load_inputs(workbook, items, assessment)
    by_ass = check_assessment(sample, ass)
    chk = check_workbook(wb, sample)
    if chk["duplicates"] or chk["missing"] or chk["extra"] or chk["mismatches"] or chk["records"] != len(sample):
        raise Invalid("workbook does not match the 200-item sample: " + json.dumps(
            {k: chk[k] for k in ("records", "duplicates", "missing", "extra")} | {"mismatches": chk["mismatches"][:10]}))
    lab = {x["item"]: x for x in chk["labels"]}
    rec = {r["item"]: r for r in wb["records"]}
    out = []
    for s in sorted(sample, key=lambda x: x["item"]):
        i, a, r, o = s["item"], by_ass[s["item"]], rec[s["item"]], lab[s["item"]]
        orig, final = o["label"], a["label"]
        changed = orig != final
        reasons = []
        if o["problem"]:
            reasons.append(f"original label invalid under the rubric ({o['problem']})")
        if changed and orig is not None:
            reasons.append(f"rubric re-assessment: {LABEL_NAMES[orig]} ({orig}) -> {LABEL_NAMES[final]} ({final})")
        adj = bool(a["needs_adjudication"])
        why_adj = ["borderline under the rubric"] if adj else []
        if changed and orig in ("0", "2") and final in ("0", "2"):
            adj, why_adj = True, why_adj + ["original and validated labels are 0 vs 2 (rubric: adjudicate)"]
        if changed and a["confidence"] != "high":
            adj, why_adj = True, why_adj + [f"label changed at {a['confidence']} confidence"]
        if orig == "X" or final == "X":
            adj, why_adj = True, why_adj + ["cannot judge"]
        out.append({"item": i, "query": s["query"], "word": s["word"],
                    "original_ai_label": orig, "original_ai_label_raw": r["label_raw"],
                    "original_ai_notes": r["notes"], "original_ai_confidence": r["confidence"],
                    "validated_label": final, "validated_label_name": LABEL_NAMES[final], "changed": changed,
                    "change_reason": "; ".join(reasons), "confidence": a["confidence"],
                    "needs_human_adjudication": adj, "adjudication_reason": "; ".join(why_adj),
                    "flags": a["flags"], "reasoning": a["reason"], "annotation_type": "ai_preliminary"})
    return {"wb": wb, "chk": chk, "items": out, "ass": ass,
            "inputs": {"workbook": os.path.relpath(workbook, REPO), "workbook_sha256": sha256_file(workbook),
                       "workbook_sheet": wb["sheet"], "workbook_header": wb["header"],
                       "items_json": os.path.relpath(items, REPO), "items_sha256": sha256_file(items),
                       "assessment": os.path.relpath(assessment, REPO), "assessment_sha256": sha256_file(assessment),
                       "rubric": "docs/ai/SIMILARITY_FLOOR_RECALIBRATION.md, section 9"}}


# --------------------------------------------------------------------------- outputs
def _csv(rows: List[Dict[str, Any]], fields: List[str]) -> str:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=fields, lineterminator="\n", extrasaction="ignore")
    w.writeheader()
    for r in rows:
        w.writerow({k: (";".join(r[k]) if isinstance(r.get(k), list) else ("" if r.get(k) is None else r[k]))
                    for k in fields})
    return buf.getvalue()


def dist(xs) -> Dict[str, int]:
    c = Counter("invalid" if x is None else x for x in xs)
    return {k: c.get(k, 0) for k in list(LABELS) + (["invalid"] if c.get("invalid") else [])}


def report(B: Dict[str, Any]) -> str:
    it, chk, inp = B["items"], B["chk"], B["inputs"]
    before = dist(x["original_ai_label"] for x in it)
    after = dist(x["validated_label"] for x in it)
    conf = Counter(x["confidence"] for x in it)
    changed = [x for x in it if x["changed"]]
    trans = Counter((x["original_ai_label"] or "invalid", x["validated_label"]) for x in changed)
    adj = [x for x in it if x["needs_human_adjudication"]]
    border = [x for x in it if x["confidence"] == "low" or "open_cloze" in x["flags"]]
    invalid = [x for x in chk["labels"] if x["problem"]]
    L = ["# AI preliminary review: validation report", "",
         f"> **{CLASSIFICATION}.** These labels come from AI models (the original workbook labels and an independent "
         "AI re-assessment against the rubric). They are not human ratings, they are not evidence for the human-review "
         "step in docs/ai/SIMILARITY_FLOOR_RECALIBRATION.md section 9, and no reviewer identity or agreement "
         "statistic is reported. The floor decision still requires the blinded human review.", "",
         f"Generated by `backend/tools/ai_review_validate.py` {VERSION}. The unblinding file was not opened, and no "
         "bucket, policy, score or benchmark-judgement information was used.", "",
         "## Inputs", "",
         "| Input | Path | sha256 |", "|---|---|---|",
         f"| Workbook (sheet `{inp['workbook_sheet']}`) | `{inp['workbook']}` | `{inp['workbook_sha256']}` |",
         f"| Original sample | `{inp['items_json']}` | `{inp['items_sha256']}` |",
         f"| Independent rubric assessment | `{inp['assessment']}` | `{inp['assessment_sha256']}` |",
         f"| Rubric | {inp['rubric']} | |", "",
         "Workbook columns found: " + ", ".join(f"{k} = `{inp['workbook_header'][v]}`"
                                                for k, v in sorted(B["wb"]["columns"].items())) + ".",
         "", "## Record checks", "",
         f"* Records checked: **{chk['records']}** (sample: 200), unique item ids: {chk['unique_ids']}.",
         f"* Missing item ids: {len(chk['missing'])}. Extra item ids: {len(chk['extra'])}. "
         f"Duplicate item ids: {len(chk['duplicates'])}.",
         f"* Query or candidate word different from the sample: {len(chk['mismatches'])}.",
         f"* Original labels outside the rubric (not 2 / 1 / 0 / X, or X without a note): {len(invalid)}"
         + (": " + ", ".join(f"{x['item']} ({x['problem']})" for x in invalid) if invalid else "."), "",
         "## Label distribution", "",
         "| Label | Original AI labels | After rubric validation |", "|---|---|---|"]
    for k in list(after) + [k for k in before if k not in after]:
        L.append(f"| {k} {LABEL_NAMES.get(k, '')} | {before.get(k, 0)} | {after.get(k, 0)} |")
    L += ["", f"Labels changed by validation: **{len(changed)}** of {len(it)}.", ""]
    if changed:
        L += ["| Original → validated | Items |", "|---|---|"]
        for (a, b), n in sorted(trans.items()):
            L.append(f"| {a} → {b} | {n} |")
        L += ["", "### Every correction", "", "| Item | Query | Word | Original | Validated | Confidence | Reasoning |",
              "|---|---|---|---|---|---|---|"]
        for x in changed:
            L.append(f"| {x['item']} | {x['query']} | {x['word']} | {x['original_ai_label_raw']} | "
                     f"{x['validated_label']} | {x['confidence']} | {x['reasoning']} |")
    L += ["", "## Confidence of the validated labels", "", "| Confidence | Items |", "|---|---|"]
    for k in ("high", "medium", "low"):
        L.append(f"| {k} | {conf.get(k, 0)} |")
    L += ["", f"## Items that need human adjudication ({len(adj)})", "",
          "| Item | Query | Word | Validated | Confidence | Why | Reasoning |", "|---|---|---|---|---|---|---|"]
    for x in adj:
        L.append(f"| {x['item']} | {x['query']} | {x['word']} | {x['validated_label']} | {x['confidence']} | "
                 f"{x['adjudication_reason']} | {x['reasoning']} |")
    L += ["", f"## Other borderline items ({len([x for x in border if not x['needs_human_adjudication']])})", "",
          "Low confidence or an open cloze blank, not flagged for adjudication.", "",
          "| Item | Query | Word | Validated | Confidence | Flags |", "|---|---|---|---|---|---|"]
    for x in border:
        if not x["needs_human_adjudication"]:
            L.append(f"| {x['item']} | {x['query']} | {x['word']} | {x['validated_label']} | {x['confidence']} | "
                     f"{', '.join(x['flags'])} |")
    ri = B["ass"]["rubric_interpretation"]
    L += ["", "## Rubric interpretation applied", "",
          f"* **Cloze queries (with `___`).** {ri['cloze']}",
          f"* **Description queries.** {ri['description']}",
          f"* **Candidates that repeat a query word.** {ri['query_word']}", "",
          "## Limitations and unresolved rubric ambiguities", "",
          "* **Not human evidence.** Both label sets are AI output. Section 9 requires at least two independent human "
          "reviewers, an agreement measure on their labels and adjudication. None of that is replaced by this file, "
          "and no kappa or agreement figure is computed here.",
          "* **Open cloze blanks.** The rubric's \"the word the query describes\" assumes one intended word. A blank "
          "such as \"I don't have a ___.\" admits many natural completions, and the rubric does not say whether each "
          "counts as an \"equally good answer\". This assessment rates any natural completion 2; human reviewers "
          "should confirm or replace that reading before reviewing.",
          "* **Word class.** Candidates are shown in their dictionary form. Whether an inflected or derived form "
          "(\"interviewing\", \"acknowledged\") counts as \"same word family\" (1) or as not fitting (0) is a judgement "
          "call; such items are rated 1 and flagged.",
          "* **Query words repeated as candidates.** The rubric does not address a candidate that repeats a word of "
          "the query (\"exhausted\" for \"worn out and exhausted after work\"). Such items are flagged.",
          "* **Assessor bias.** The validating assistant also wrote the 64 description queries in PR #11 and knows "
          "the study design, although it did not look up which word each query targets. Human reviewers should not "
          "see these labels before rating.",
          "* **Single pass.** The independent assessment is one AI pass with no repeat-run consistency check.", "",
          "## Outputs", "",
          "* `annotations.json` / `annotations.csv`: one row per item with the original AI label, the validated label, "
          "confidence, adjudication flag and item-specific reasoning.",
          "* `original_ai_labels.csv`: the workbook's AI Preliminary Review sheet as read, unchanged.",
          "* `validator_assessment.json`: the independent rubric assessment (input).", ""]
    return "\n".join(L)


def render(B: Dict[str, Any]) -> Dict[str, str]:
    fields = ["item", "query", "word", "original_ai_label", "original_ai_label_raw", "validated_label",
              "validated_label_name", "changed", "change_reason", "confidence", "needs_human_adjudication",
              "adjudication_reason", "flags", "reasoning", "original_ai_notes", "original_ai_confidence",
              "annotation_type"]
    raw_fields = list(B["wb"]["records"][0]["raw"].keys()) if B["wb"]["records"] else []
    orig_rows = [dict(r["raw"]) for r in sorted(B["wb"]["records"], key=lambda r: r["item"])]
    meta = {"classification": CLASSIFICATION, "tool_version": VERSION, "inputs": B["inputs"],
            "rubric_interpretation": B["ass"]["rubric_interpretation"],
            "counts": {"records": B["chk"]["records"], "changed": sum(x["changed"] for x in B["items"]),
                       "needs_human_adjudication": sum(x["needs_human_adjudication"] for x in B["items"]),
                       "original_labels": dist(x["original_ai_label"] for x in B["items"]),
                       "validated_labels": dist(x["validated_label"] for x in B["items"]),
                       "confidence": dict(sorted(Counter(x["confidence"] for x in B["items"]).items()))},
            "agreement_statistics": "none computed: AI annotations are not independent human reviewers",
            "items": B["items"]}
    return {"annotations.json": json.dumps(meta, indent=1, sort_keys=True, ensure_ascii=False) + "\n",
            "annotations.csv": _csv(B["items"], fields),
            "original_ai_labels.csv": _csv(orig_rows, raw_fields),
            "validation_report.md": report(B) + "\n"}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Validate the AI preliminary review workbook (offline).")
    ap.add_argument("--workbook", default=WORKBOOK)
    ap.add_argument("--items", default=ITEMS)
    ap.add_argument("--assessment", default=ASSESSMENT)
    ap.add_argument("--out", default=OUT)
    ap.add_argument("--check", action="store_true", help="fail unless the files in --out are reproduced exactly")
    a = ap.parse_args(argv)
    try:
        files = render(build(a.workbook, a.items, a.assessment))
    except Invalid as e:
        print(f"INVALID: {e}", file=sys.stderr)
        return 3
    if a.check:
        diff = [k for k, v in files.items()
                if not os.path.isfile(os.path.join(a.out, k)) or open(os.path.join(a.out, k), encoding="utf-8").read() != v]
        if diff:
            print("outputs differ from the committed files: " + ", ".join(diff), file=sys.stderr)
            return 4
        print("committed outputs reproduced exactly")
        return 0
    os.makedirs(a.out, exist_ok=True)
    for k, v in files.items():
        with open(os.path.join(a.out, k), "w", encoding="utf-8", newline="") as f:
            f.write(v)
    print("wrote " + ", ".join(sorted(files)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
