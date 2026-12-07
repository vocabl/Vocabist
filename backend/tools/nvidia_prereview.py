"""NVIDIA editorial pre-review of the repository content batches. No database is read or written.

    python tools/nvidia_prereview.py --dry-run                 # rules + publish gate only, no AI calls
    python tools/nvidia_prereview.py --limit 40                # pre-review the next 40 items
    python tools/nvidia_prereview.py --report report.md        # write the review report

Content: backend/content_batches/ (Phase 7) and, with --include-phase6, the Phase 6
expressions, comparisons and scenarios. Results go to a local state file (default
content_review_state.json in the working directory, not tracked by Git). Items whose
content and prompt version are unchanged are skipped, so a run can stop at any time and
continue later. Provider failures are recorded as "not processed" and retried on the next
run. Needs NVIDIA_API_KEY in the environment for real reviews; the key is never written.

A pre-review is advice for a person. Nothing here approves, edits or publishes content.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
from collections import Counter
from typing import Any, Dict, List, Tuple

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))


def load_items(include_phase6: bool) -> List[Tuple[str, str, Dict[str, Any]]]:
    """(source, kind, item) for every item, with the provenance it is stored under."""
    from content_batches import WORD_BATCHES
    from content_batches.articles_p7 import ARTICLES_P7
    from content_batches.scenarios_p7 import SCENARIOS_P7
    out: List[Tuple[str, str, Dict[str, Any]]] = []
    for name, batch in WORD_BATCHES.items():
        out += [(name, "word", {**e, "provenance": "AI_GENERATED", "status": "REVIEW"}) for e in batch]
    out += [("p7-articles", "article", {**a, "provenance": "AI_GENERATED", "status": "REVIEW"}) for a in ARTICLES_P7]
    out += [("p7-scenarios", "scenario", {**s, "provenance": "AI_GENERATED", "status": "REVIEW"}) for s in SCENARIOS_P7]
    if include_phase6:
        from expression_content import COMPARISONS, EXPRESSIONS
        from scenario_content import SCENARIOS
        out += [("p6-expressions", "word", {**e, "provenance": "AI_GENERATED", "status": "REVIEW"}) for e in EXPRESSIONS]
        out += [("p6-comparisons", "comparison", {**c, "provenance": "AI_GENERATED", "status": "REVIEW"}) for c in COMPARISONS]
        out += [("p5-scenarios", "scenario", {**s, "provenance": "AI_GENERATED", "status": "REVIEW"}) for s in SCENARIOS]
    return out


def _pool(items):
    from ai.tasks import content_review as cr
    from seed_data import WORDS
    pools: Dict[str, list] = {}
    for _, kind, it in items:
        pools.setdefault(kind, []).append((cr.item_key(kind, it), it))
    pools.setdefault("word", []).extend((cr.item_key("word", w), w) for w in WORDS)
    return pools


def rules_only(kind, it, pool):
    from ai.tasks import content_review as cr
    checks = cr.rule_checks(kind, it, pool)
    blocking = cr.gate_blocking(kind, it)
    return {"item_id": cr.item_key(kind, it), "kind": kind, "outcome_rules": cr.decide(checks, [], blocking, [], None),
            "checks": checks, "gate_blocking": blocking, "content_hash": cr.content_hash(kind, it)}


async def run(args) -> int:
    from ai.errors import AIError
    from ai.tasks import content_review as cr
    items = load_items(args.include_phase6)
    pools = _pool(items)
    state: Dict[str, Any] = {"prompt_version": cr.PROMPT_VERSION, "items": {}, "failures": {}}
    if os.path.exists(args.state):
        with open(args.state, encoding="utf-8") as f:
            state = json.load(f)
        state.setdefault("items", {})
        state.setdefault("failures", {})

    def save():
        tmp = args.state + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False, indent=1, sort_keys=True)
        os.replace(tmp, args.state)

    todo = []
    for src, kind, it in items:
        key = f"{kind}:{cr.item_key(kind, it)}"
        prev = state["items"].get(key)
        if prev and prev.get("content_hash") == cr.content_hash(kind, it) and prev.get("prompt_version") == cr.PROMPT_VERSION:
            continue
        todo.append((src, kind, it, key))
    print(f"items: {len(items)}; already pre-reviewed and unchanged: {len(items) - len(todo)}; to do: {len(todo)}")

    if args.dry_run:
        rules = {f"{k}:{cr.item_key(k, it)}": {**rules_only(k, it, pools[k]), "source": s} for s, k, it in items}
        state["dry_run"] = rules
        save()
        c = Counter(r["outcome_rules"] for r in rules.values())
        print("rules-only outcome (no AI):", dict(c))
        return 0

    if not os.environ.get("NVIDIA_API_KEY"):
        print("NVIDIA_API_KEY is not set: no pre-review was run (use --dry-run for the rules-only check).")
        return 3

    from ai.gateway import gateway
    streak = 0
    for n, (src, kind, it, key) in enumerate(todo[: args.limit]):
        t0 = time.monotonic()
        try:
            res = await asyncio.wait_for(cr.review_item(gateway, kind, it, pool=pools[kind], admin_id="cli"),
                                         timeout=args.item_timeout)
        except (AIError, asyncio.TimeoutError) as e:
            code = getattr(e, "code", "timeout")
            state["failures"][key] = {"source": src, "reason": code, "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
            save()
            streak += 1
            print(f"[{n + 1}] {key}: FAILED ({code})")
            if streak >= args.max_failures:
                print(f"stopping after {streak} consecutive provider failures; run again later to continue")
                break
            await asyncio.sleep(args.sleep * 4)
            continue
        streak = 0
        res["source"] = src
        state["items"][key] = res
        state["failures"].pop(key, None)
        save()
        print(f"[{n + 1}] {key}: {res['outcome']} ({res['model']}, {time.monotonic() - t0:.1f}s, "
              f"{len(res['suggestions'])} suggestions)")
        await asyncio.sleep(args.sleep)
    return 0


def report(state_path: str, out_path: str, include_phase6: bool) -> None:
    from ai.tasks import content_review as cr
    with open(state_path, encoding="utf-8") as f:
        state = json.load(f)
    items = load_items(include_phase6)
    done = state.get("items", {})
    fails = state.get("failures", {})
    rows, missing = [], []
    for src, kind, it in items:
        key = f"{kind}:{cr.item_key(kind, it)}"
        r = done.get(key)
        if r and r.get("content_hash") == cr.content_hash(kind, it) and r.get("prompt_version") == cr.PROMPT_VERSION:
            rows.append((src, key, r))
        else:
            missing.append((src, key, (fails.get(key) or {}).get("reason", "not run yet")))
    by = Counter(r["outcome"] for _, _, r in rows)
    models = Counter(r.get("model") for _, _, r in rows)
    lines = ["# NVIDIA pre-review results (generated)", "",
             f"Prompt version `{cr.PROMPT_VERSION}`. Items: {len(items)}; pre-reviewed: {len(rows)}; "
             f"not processed: {len(missing)}.", "",
             "A pre-review is advice for a person. Every item still needs human review before publishing.", "",
             "| Outcome | Items |", "|---|---|"]
    lines += [f"| {o} | {by.get(o, 0)} |" for o in cr.OUTCOMES] + [f"| not processed | {len(missing)} |", ""]
    if models:
        lines += ["Models: " + ", ".join(f"`{m}` {n}" for m, n in models.most_common()), ""]
    for o, title in (("needs_correction", "Items needing correction"), ("uncertain", "Items with uncertain facts"),
                     ("blocked", "Items blocked by quality issues"), ("ready_for_human_review", "Items ready for human review")):
        sel = [(s, k, r) for s, k, r in rows if r["outcome"] == o]
        lines += [f"## {title} ({len(sel)})", ""]
        if not sel:
            lines += ["None.", ""]
            continue
        lines += ["| Item | Source | Main points |", "|---|---|---|"]
        for s, k, r in sel:
            pts = [f"{i['severity']}: {i['problem']}" for i in r.get("issues", [])[:2]] + \
                  [f"check {c['code']}: {c.get('note', '')}" for c in r.get("checks", []) if c["status"] in ("fail", "uncertain")][:2] + \
                  [f"verify: {u}" for u in r.get("uncertainties", [])[:1]] + \
                  [f"gate: {', '.join(x for x in r.get('gate_blocking', []) if x != 'AI_NOT_REVIEWED')}"] * \
                  bool([x for x in r.get("gate_blocking", []) if x != "AI_NOT_REVIEWED"])
            txt = "; ".join(p.replace("|", "/") for p in pts)[:400] or "no issues reported"
            lines.append(f"| `{k}` | {s} | {txt} |")
        lines.append("")
    dry = state.get("dry_run") or {}
    if dry:
        dc = Counter(r["outcome_rules"] for r in dry.values())
        lines += ["## Rules-only checks (no AI)", "",
                  "Duplicates, self-referential relations and the publish gate, for every item:", "",
                  "| Rules outcome | Items |", "|---|---|"] + [f"| {k} | {v} |" for k, v in sorted(dc.items())] + [""]
        flagged = [(k, r) for k, r in sorted(dry.items()) if r["outcome_rules"] != "ready_for_human_review"]
        lines += [f"- `{k}`: " + "; ".join([f"{c}: {v['note']}" for c, v in r["checks"].items() if v["status"] == "fail"]
                                           + ([f"gate {', '.join(x for x in r['gate_blocking'] if x != 'AI_NOT_REVIEWED')}"]
                                              if [x for x in r['gate_blocking'] if x != 'AI_NOT_REVIEWED'] else []))
                  for k, r in flagged] + ([""] if flagged else ["No item flagged by the rules.", ""])
    lines += [f"## Not processed ({len(missing)})", ""]
    lines += [f"- `{k}` ({s}): {why}" for s, k, why in missing] or ["None."]
    with open(out_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    print(f"wrote {out_path}")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--state", default="content_review_state.json")
    ap.add_argument("--dry-run", action="store_true", help="rules and publish gate only; no AI calls")
    ap.add_argument("--limit", type=int, default=50, help="items to pre-review in this run")
    ap.add_argument("--sleep", type=float, default=1.0, help="seconds between AI calls (rate limits)")
    ap.add_argument("--item-timeout", type=float, default=180.0)
    ap.add_argument("--max-failures", type=int, default=3, help="stop after this many consecutive failures")
    ap.add_argument("--include-phase6", action="store_true")
    ap.add_argument("--report", help="write a Markdown report from the state file")
    ap.add_argument("--report-only", action="store_true", help="only write the report")
    args = ap.parse_args()
    code = 0 if args.report_only else asyncio.run(run(args))
    if args.report and os.path.exists(args.state):
        report(args.state, args.report, args.include_phase6)
    return code


if __name__ == "__main__":
    sys.exit(main())
