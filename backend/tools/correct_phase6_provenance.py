"""Correct the provenance of AI-drafted Phase 5/6 content in a database: CURATED -> AI_GENERATED.

    python tools/correct_phase6_provenance.py            # dry run: list what would change
    python tools/correct_phase6_provenance.py --apply    # change provenance, with an audit row each

Records (identified by the repository source files, both added by "Kiro Agent"):
  * words created from expression_content.EXPRESSIONS (20 phrasal verbs, idioms, expressions; 707dbf5)
  * word_comparisons from expression_content.COMPARISONS (6; 707dbf5)
  * scenarios from scenario_content.SCENARIOS (12; 5f055bb)

Only rows whose provenance is exactly CURATED are changed, and only the provenance column
(plus updated_at). Status, content, human_reviewed, reviewed_by/at, learner progress and
XP are not touched: a published item stays published, an item in review stays in review.
Every change gets a content_audit_log row (action "provenance_correct", from/to). Running
it again changes nothing. It uses the database the API is configured for (DB_BACKEND,
SUPABASE_URL, ...): run it deliberately against the intended database; it is not run on
deploy. Do not run it against production without a backup and an explicit decision.
"""
from __future__ import annotations

import argparse
import asyncio
import os
import sys
from datetime import datetime, timezone
from typing import Any, Dict, List

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

ACTOR = "tool:correct_phase6_provenance"


def targets() -> List[Dict[str, str]]:
    from expression_content import COMPARISONS, EXPRESSIONS
    from scenario_content import SCENARIOS
    from vocab_schema import canonical_id
    out = [{"kind": "word", "id": canonical_id(e["headword"]), "label": e["headword"]} for e in EXPRESSIONS]
    out += [{"kind": "comparison", "id": c["id"], "label": c["title"]} for c in COMPARISONS]
    out += [{"kind": "scenario", "id": s["id"], "label": s["title"]} for s in SCENARIOS]
    return out


async def plan_and_apply(repo, apply: bool) -> Dict[str, List[Dict[str, Any]]]:
    res: Dict[str, List[Dict[str, Any]]] = {"changed": [], "would_change": [], "already": [], "absent": [], "other": []}
    now = datetime.now(timezone.utc).isoformat()
    for t in targets():
        k, i = t["kind"], t["id"]
        if k == "word":
            row = await repo.get_word(i)
        elif k == "comparison":
            row = await repo.get_comparison(i) if getattr(repo, "COMPARISONS_SQL", False) else None
        else:
            row = await repo.get_scenario(i) if getattr(repo, "SCENARIOS_SQL", False) else None
        if not row:
            res["absent"].append(t)
            continue
        prov, status = row.get("provenance"), row.get("status")
        entry = {**t, "status": status, "provenance": prov}
        if prov == "AI_GENERATED":
            res["already"].append(entry)
            continue
        if prov != "CURATED":
            res["other"].append(entry)          # ADMIN or something unexpected: leave it
            continue
        if not apply:
            res["would_change"].append(entry)
            continue
        upd = {"provenance": "AI_GENERATED", "updated_at": now}
        if k == "word":
            await repo.update_word(i, upd)
            subject = i
        elif k == "comparison":
            await repo.update_comparison(i, upd)
            subject = "comparison:" + i
        else:
            await repo.update_scenario(i, upd)
            subject = "scenario:" + i
        await repo.add_content_audit(subject, "provenance_correct", ACTOR, "AI-drafted content was labelled CURATED",
                                     {"from": "CURATED", "to": "AI_GENERATED", "status_unchanged": status})
        res["changed"].append(entry)
    return res


async def main(apply: bool) -> int:
    from db import get_db
    res = await plan_and_apply(get_db(), apply)
    for key in ("changed", "would_change", "already", "other", "absent"):
        for e in res[key]:
            print(f"{key:12} {e['kind']:10} {e['id']:32} {e.get('status') or '-':10} {e.get('provenance') or '-'}")
    print({k: len(v) for k, v in res.items()})
    if not apply and res["would_change"]:
        print("dry run: re-run with --apply to change these rows")
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--apply", action="store_true")
    sys.exit(asyncio.run(main(ap.parse_args().apply)))
