"""Apply reviewed vocabulary corrections to a database. DRY RUN unless --apply is given.

    python tools/apply_content_corrections.py                       # dry run: what would change
    python tools/apply_content_corrections.py --apply               # write the "apply" rows only
    python tools/apply_content_corrections.py --file other.json --only P5-001,P5-002

Uses the database the API is configured for (DB_BACKEND / SUPABASE_URL ...). For the owner:
nothing here runs automatically, and it is not run by CI or on deploy.

Safety:
* Words are found by canonical_key; ids, status, provenance, review flags and learner data
  (progress, saved words, reviews) are never touched.
* A field is written only if its current value still matches the correction ("before" for
  set, the items still present for remove_items). A changed entry is reported as a conflict
  and left alone.
* Only the corrected field is updated (repo.update_word), one word at a time.
* Exam corrections are printed, not written: the repository layer has no exam update, so the
  owner changes them through SQL or the admin tools.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from typing import Any, Dict, List

HERE = os.path.dirname(os.path.abspath(__file__))
BACKEND = os.path.dirname(HERE)
sys.path.insert(0, BACKEND)

import content_corrections as cc  # noqa: E402

DEFAULT_FILE = os.path.join(BACKEND, "content_corrections_data", "phase5_corrections.json")


def load(path: str, only: List[str]) -> List[Dict[str, Any]]:
    with open(path, encoding="utf-8") as fh:
        rows = json.load(fh)["corrections"]
    return [c for c in rows if not only or c["id"] in only]


async def run(corrections: List[Dict[str, Any]], write: bool) -> Dict[str, Any]:
    from db import get_db
    repo = get_db()
    report: Dict[str, List[str]] = {"apply": [], "applied": [], "done": [], "conflict": [], "missing": [],
                                     "exam (manual)": [], "invalid": []}
    for c in corrections:
        bad = cc.check(c)
        if bad:
            report["invalid"].append(f"{c['id']}: {bad}")
            continue
        if c.get("table") == "exams":
            report["exam (manual)"].append(f"{c['id']}: exams.{c['field']} of '{c['canonical_key']}': "
                                           f"{c.get('before')!r} -> {c.get('after')!r}")
            continue
        word = await repo.get_word_by_canonical_or_headword(c["canonical_key"], c["canonical_key"])
        if not word:
            report["missing"].append(f"{c['id']}: {c['canonical_key']}")
            continue
        state = cc.outcome(word, c)
        line = f"{c['id']}: {word.get('id')} ({c['canonical_key']}) {c['field']} {c['op']}"
        if state != "apply":
            report[state].append(line)
            continue
        if write:
            new = cc.apply_one(word, c)
            await repo.update_word(word["id"], {c["field"]: new[c["field"]]})
            report["applied"].append(line)
        else:
            report["apply"].append(line)
    return report


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--file", default=DEFAULT_FILE)
    ap.add_argument("--only", default="", help="comma-separated correction ids")
    ap.add_argument("--apply", action="store_true", help="write changes (default: dry run)")
    a = ap.parse_args()
    rows = load(a.file, [x for x in a.only.split(",") if x])
    report = asyncio.run(run(rows, a.apply))
    print(json.dumps({"mode": "apply" if a.apply else "dry run", **{k: v for k, v in report.items() if v}},
                     indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
