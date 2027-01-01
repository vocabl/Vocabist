"""Per-id reconciliation of the Listen & Repeat source against what production was given (read-only).

    python tools/drills_reconcile.py --imported-ref 15fbc34 [--markdown]

Production's drill rows were written by the gated import (prod-content-v2.yml, stage import,
run 49563185031 on commit 15fbc34) exactly as the dataset at that commit, and the post-import audit
(run 49579918237) found every row stored as written and none updated after insert. So the dataset
at `--imported-ref` is what production holds, unless a later correction or admin edit changed a row
(the workflow dry run and audit are the live check; they report aggregates only).

This tool compares that dataset with the current one (no database access) and lists, per id:
identical, changed (and which fields), only in the source (missing in production), only in
production (obsolete), plus the review ledger's ids and their state.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List

HERE = Path(__file__).resolve().parent
BACKEND = HERE.parent
DATASET = "backend/content_library/v2/listen_repeat.jsonl"
LEDGER = BACKEND / "content_library" / "v2" / "editorial" / "listen_repeat_initial_review.json"


def _rows(text: str) -> List[Dict[str, Any]]:
    return [json.loads(l) for l in text.splitlines() if l.strip()]


def load_at(ref: str) -> List[Dict[str, Any]]:
    out = subprocess.run(["git", "show", f"{ref}:{DATASET}"], cwd=BACKEND.parent, check=True,
                         capture_output=True, text=True).stdout
    return _rows(out)


def reconcile(imported: List[Dict[str, Any]], source: List[Dict[str, Any]], ledger_ids: List[str]) -> Dict[str, Any]:
    def by_id(rows):
        d: Dict[str, Dict[str, Any]] = {}
        dup = []
        for r in rows:
            rid = r["record"]["id"]
            if rid in d:
                dup.append(rid)
            d[rid] = r
        return d, dup
    a, dup_a = by_id(imported)
    b, dup_b = by_id(source)
    changed = {}
    for rid in sorted(set(a) & set(b)):
        ra, rb = a[rid]["record"], b[rid]["record"]
        if ra != rb:
            changed[rid] = {"fields": sorted(k for k in set(ra) | set(rb) if ra.get(k) != rb.get(k)),
                            "production": {k: ra.get(k) for k in set(ra) | set(rb) if ra.get(k) != rb.get(k)},
                            "source": {k: rb.get(k) for k in set(ra) | set(rb) if ra.get(k) != rb.get(k)}}
    identical = [rid for rid in set(a) & set(b) if rid not in changed]
    return {
        "production_rows_expected": len(imported), "source_records": len(source),
        "identical": len(identical), "changed": changed,
        "missing_in_production": sorted(set(b) - set(a)), "only_in_production": sorted(set(a) - set(b)),
        "duplicate_ids": {"production": dup_a, "source": dup_b},
        "source_review_status": sorted({r["meta"].get("review_status") for r in source}),
        "ledger": {"ids": len(ledger_ids), "identical_in_production": sum(1 for i in ledger_ids if i in identical),
                   "changed": sorted(set(ledger_ids) & set(changed)),
                   "missing_in_production": sorted(set(ledger_ids) - set(a))},
        "expected_dry_run": {"insert": len(set(b) - set(a)), "skip_identical": len(identical),
                             "same_id_content_differs": len(changed), "invalid": None},
    }


def markdown(r: Dict[str, Any]) -> str:
    lines = ["| Measure | Count |", "|---|---:|"]
    for k in ("production_rows_expected", "source_records", "identical"):
        lines.append(f"| {k.replace('_', ' ')} | {r[k]} |")
    lines.append(f"| changed (same id, different content) | {len(r['changed'])} |")
    lines.append(f"| missing in production | {len(r['missing_in_production'])} |")
    lines.append(f"| only in production | {len(r['only_in_production'])} |")
    lines.append(f"| duplicate ids (production / source) | {len(r['duplicate_ids']['production'])} / {len(r['duplicate_ids']['source'])} |")
    for rid, c in r["changed"].items():
        lines.append(f"\n`{rid}` changed {c['fields']}: production {json.dumps(c['production'], ensure_ascii=False)} "
                     f"→ source {json.dumps(c['source'], ensure_ascii=False)}")
    lines.append(f"\nOnly in production: {', '.join(r['only_in_production']) or 'none'}")
    lg = r["ledger"]
    lines.append(f"\nLedger: {lg['ids']} ids, {lg['identical_in_production']} identical in production, "
                 f"changed {lg['changed'] or 'none'}, missing {lg['missing_in_production'] or 'none'}")
    return "\n".join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--imported-ref", required=True, help="commit whose dataset the production import used")
    ap.add_argument("--markdown", action="store_true")
    a = ap.parse_args(argv)
    source = _rows((BACKEND.parent / DATASET).read_text(encoding="utf-8"))
    ledger_ids = [e["id"] for e in json.loads(LEDGER.read_text(encoding="utf-8"))["entries"]]
    r = reconcile(load_at(a.imported_ref), source, ledger_ids)
    print(markdown(r) if a.markdown else json.dumps(r, indent=1, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
