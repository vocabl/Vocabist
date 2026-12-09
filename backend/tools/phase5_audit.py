"""Phase 5 vocabulary audit (read-only). Runs content_audit_rules over every repository source.

    python tools/phase5_audit.py                                   # summary (JSON) to stdout
    python tools/phase5_audit.py --json out.json --markdown out.md # full findings + report
    python tools/phase5_audit.py --frequency-list words.txt        # adds level-vs-frequency signals
                                                                   # (one word per line, most frequent first)

Never writes to a database or to a content file. The output files are the only writes.
Repository content only: a database can differ (imports, edits); see content_inventory.py --database.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from typing import Any, Dict, List, Optional

HERE = os.path.dirname(os.path.abspath(__file__))
BACKEND = os.path.dirname(HERE)
sys.path.insert(0, BACKEND)
sys.path.insert(0, HERE)

from content_audit import load_sources  # noqa: E402
from content_audit_rules import SEVERITY_ORDER, collection_findings, entry_findings, summarize  # noqa: E402
from vocab_schema import normalize_headword  # noqa: E402


def run(frequency_list: Optional[str] = None) -> Dict[str, Any]:
    sources = load_sources()
    rank = None
    if frequency_list:
        with open(frequency_list, encoding="utf-8") as fh:
            rank = {}
            for i, line in enumerate(fh, 1):
                k = line.strip().lower()
                if k and k not in rank:
                    rank[k] = i
    keys = {normalize_headword(w.get("headword")) for items in sources.values() for w in items}
    findings: List[Dict[str, Any]] = []
    for src, items in sources.items():
        for w in items:
            findings += entry_findings(src, w, all_keys=keys, frequency_rank=rank)
    findings += collection_findings(sources)
    findings.sort(key=lambda x: (SEVERITY_ORDER[x["severity"]], x["code"], x["source"], x["canonical_key"]))
    totals = {src: len(items) for src, items in sources.items()}
    return {"scope": "repository content files (not a database)", "entries_by_source": totals,
            "entries_total": sum(totals.values()), "frequency_list_used": bool(frequency_list),
            "summary": summarize(findings), "findings": findings}


def markdown(r: Dict[str, Any]) -> str:
    s = r["summary"]
    lines = ["| Code | Severity | Confidence | Findings | Automatable |", "|---|---|---|---|---|"]
    meta = {}
    for x in r["findings"]:
        m = meta.setdefault(x["code"], [x["severity"], x["confidence"], 0, x["automatable"]])
        m[2] += 1
    for code, (sev, conf, n, auto) in sorted(meta.items(), key=lambda kv: (SEVERITY_ORDER[kv[1][0]], -kv[1][2])):
        lines.append(f"| `{code}` | {sev} | {conf} | {n} | {'yes' if auto else 'no'} |")
    head = [f"Entries audited: **{r['entries_total']}** ({', '.join(f'{k} {v}' for k, v in r['entries_by_source'].items())}).",
            f"Findings: **{s['findings']}** on **{s['entries_with_findings']}** entries.", ""]
    return "\n".join(head + lines) + "\n"


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--json")
    ap.add_argument("--markdown")
    ap.add_argument("--frequency-list")
    a = ap.parse_args()
    res = run(a.frequency_list)
    if a.json:
        with open(a.json, "w", encoding="utf-8") as fh:
            json.dump(res, fh, indent=1, ensure_ascii=False)
            fh.write("\n")
    if a.markdown:
        with open(a.markdown, "w", encoding="utf-8") as fh:
            fh.write(markdown(res))
    print(json.dumps({k: v for k, v in res.items() if k != "findings"}, indent=2))
