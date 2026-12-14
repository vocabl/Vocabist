"""Phase 2 content generation, validation and merge (offline; never touches a database).

    python tools/content_generate.py plan
    python tools/content_generate.py generate --out DIR [--categories scenarios,phrasal_verbs] [--max-calls N]
                                              [--max-tokens N] [--time-limit-min M] [--min-interval S] [--run-id ID]
    python tools/content_generate.py report   --run DIR
    python tools/content_generate.py merge    --run DIR [--categories ...]      # into backend/content_library/v2
    python tools/content_generate.py validate                                   # the committed dataset (CI)
    python tools/content_generate.py prune                                      # drop records the current rules reject

`generate` calls the AI gateway (Task.PRACTICE_GENERATION) and needs NVIDIA_API_KEY; it stops
with exit code 3 when the key is missing. It writes candidates under DIR only. `merge`
re-validates and re-deduplicates them before appending to the committed dataset, so a candidate
that slipped through a stale index is still caught. `validate` fails (exit 1) if any committed
record no longer passes its validator or duplicates another; CI runs it.

Output never includes keys or connection details; reports show counts, categories, model keys
and reasons.
"""
from __future__ import annotations

import argparse
import asyncio
import collections
import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from content_pipeline import dataset, dedup, records as R  # noqa: E402
from content_pipeline import normalize as nz  # noqa: E402
from content_pipeline.runner import Caps, Runner, gateway_call, review_call  # noqa: E402
from content_pipeline.taxonomy import CATEGORIES, level_targets  # noqa: E402


def _cats(arg: str):
    cats = [c.strip() for c in (arg or "").split(",") if c.strip()] or list(CATEGORIES)
    bad = [c for c in cats if c not in CATEGORIES]
    if bad:
        raise SystemExit(f"unknown categories: {bad}; choose from {list(CATEGORIES)}")
    return cats


def cmd_plan(a) -> int:
    for slug, c in CATEGORIES.items():
        print(f"{c.label} ({slug}, {c.kind}{'' if c.importable else ', no table yet'}): target {c.target}")
        for s in c.subs:
            print(f"    {s.label:<44} {s.target:>4}  -> {s.store:<16} {level_targets(s)}")
    print(f"total target: {sum(c.target for c in CATEGORIES.values())}")
    return 0


def cmd_generate(a) -> int:
    if not os.environ.get("NVIDIA_API_KEY"):
        print("NVIDIA_API_KEY is not set: no generation possible here (run the content-generation workflow)")
        return 3
    caps = Caps(max_calls=a.max_calls, max_tokens=a.max_tokens, time_limit_s=a.time_limit_min * 60,
                min_interval_s=a.min_interval, verify=not a.no_verify)
    runner = Runner(Path(a.out), _cats(a.categories), call=gateway_call(a.prefer_model), caps=caps, run_id=a.run_id,
                    review_call=review_call())
    rep = asyncio.run(runner.run())
    (Path(a.out) / "report.json").write_text(json.dumps(rep, indent=2))
    print(json.dumps(rep, indent=2))
    return 0


def _run_files(run: Path, sub: str, cats):
    for c in cats:
        p = run / sub / f"{c}.jsonl"
        if p.is_file():
            yield c, [json.loads(x) for x in p.read_text().splitlines() if x.strip()]


def cmd_report(a) -> int:
    run = Path(a.run)
    lines = ["### Content generation run", ""]
    st = json.loads((run / "state.json").read_text()) if (run / "state.json").is_file() else {}
    if st:
        lines.append(f"- calls: {st.get('calls')} (failed {st.get('failed_calls')}); stopped: `{st.get('stopped')}`")
        lines.append(f"- tokens (provider-reported): {st.get('tokens', {}).get('total')}; estimated where not reported: "
                     f"{st.get('tokens', {}).get('estimated_total')}; cost: unavailable (no published per-token price)")
        lines.append(f"- models: {json.dumps(st.get('models'))}")
    cats = list(CATEGORIES)
    acc = dict(_run_files(run, "accepted", cats))
    rej = dict(_run_files(run, "rejected", cats))
    for c in cats:
        if c not in acc and c not in rej:
            continue
        reasons = collections.Counter(p.split(":")[0] + ":" + p.split(":")[1] if p.count(":") else p
                                      for e in rej.get(c, []) for p in (e.get("problems") or ["duplicate"]))
        dups = sum(1 for e in rej.get(c, []) if e.get("duplicate"))
        lines.append(f"- {c}: accepted {len(acc.get(c, []))}, rejected {len(rej.get(c, []))} "
                     f"(duplicates {dups}); top reasons {reasons.most_common(6)}")
    md = "\n".join(lines) + "\n"
    print(md)
    (run / "report.md").write_text(md)
    return 0


def cmd_merge(a) -> int:
    run = Path(a.run)
    out = {}
    for c, entries in _run_files(run, "accepted", _cats(a.categories)):
        res = dataset.merge(c, entries)
        out[c] = {"candidates": len(entries), "added": res["added"], "duplicates": len(res["duplicates"]),
                  "invalid": len(res["invalid"])}
    m = dataset.write_manifest()
    print(json.dumps({"merged": out, "total_accepted": m["total_accepted"]}, indent=2))
    return 0


def cmd_prune(a) -> int:
    """Remove committed records that no longer pass the current validators or duplicate earlier
    ones (a reviewed change: run it, inspect the diff, commit). Prints the removed ids."""
    out = {}
    for slug, c in CATEGORIES.items():
        entries = dataset.load(slug)
        if not entries:
            continue
        ix = dedup.build(c.kind, dataset.existing(c.kind, include_v2=False))
        known = {nz.headword_key(w.get("headword")) for w in dataset.existing("word", include_v2=False)} if c.kind == "word" else None
        keep, removed, changed = [], [], 0
        for e in entries:
            r = e["record"]
            v = R.validate_word(r, known_headwords=known) if c.kind == "word" else R.VALIDATORS[c.kind](r)
            d = ix.check(r)
            if not v["ok"] or d:
                removed.append({"id": r.get("id") or r.get("headword"), "problems": v["problems"], "duplicate": d})
                continue
            ix.add(r)
            old = (e.get("meta") or {}).get("validation", {}).get("flags") or []
            flags = sorted(set(v["flags"]) | {f for f in old if f.startswith("ai_precheck_")})
            if flags != old:
                e = {**e, "meta": {**e["meta"], "validation": {**e["meta"].get("validation", {}), "flags": flags}}}
                changed += 1
            keep.append(e)
        if removed or changed:
            dataset.path(slug).write_text("".join(json.dumps(e, ensure_ascii=False, sort_keys=True) + "\n" for e in keep))
            out[slug] = removed
    dataset.write_manifest()
    print(json.dumps(out, indent=2))
    return 0


def cmd_validate(a) -> int:
    bad = 0
    summary = {}
    for slug, c in CATEGORIES.items():
        entries = dataset.load(slug)
        ix = dedup.Index(c.kind)
        others = dataset.existing(c.kind, include_v2=False)
        base = dedup.build(c.kind, others)
        known = {nz.headword_key(w.get("headword")) for w in dataset.existing("word")} if c.kind == "word" else None
        problems = collections.Counter()
        for e in entries:
            r = e["record"]
            v = R.validate_word(r, known_headwords=known) if c.kind == "word" else R.VALIDATORS[c.kind](r)
            if not v["ok"]:
                problems["invalid"] += 1
            if base.check(r):
                problems["duplicates_existing_content"] += 1
            if ix.check(r):
                problems["duplicate_within_v2"] += 1
            ix.add(r)
            if e.get("meta", {}).get("review_status") != "REVIEW" or "status" in r or "provenance" in r:
                problems["status_or_provenance_in_record"] += 1
            if e.get("meta", {}).get("content_hash") != nz.content_hash(r):
                problems["content_hash_mismatch"] += 1
        summary[slug] = {"records": len(entries), **problems}
        bad += sum(problems.values())
    m = dataset.manifest()
    stale = [s for s, v in m["categories"].items() if dataset.MANIFEST.is_file()
             and json.loads(dataset.MANIFEST.read_text())["categories"].get(s, {}).get("file_sha256") != v["file_sha256"]]
    if stale:
        summary["manifest_out_of_date"] = stale
        bad += 1
    print(json.dumps(summary, indent=2))
    return 1 if bad else 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("plan")
    g = sub.add_parser("generate")
    g.add_argument("--out", required=True)
    g.add_argument("--categories", default="")
    g.add_argument("--max-calls", type=int, default=200)
    g.add_argument("--max-tokens", type=int, default=3_000_000)
    g.add_argument("--time-limit-min", type=float, default=300)
    g.add_argument("--min-interval", type=float, default=4.0)
    g.add_argument("--prefer-model", default=None)
    g.add_argument("--run-id", default="local")
    g.add_argument("--no-verify", action="store_true", help="skip the second model check (not recommended)")
    r = sub.add_parser("report")
    r.add_argument("--run", required=True)
    m = sub.add_parser("merge")
    m.add_argument("--run", required=True)
    m.add_argument("--categories", default="")
    sub.add_parser("validate")
    sub.add_parser("prune")
    a = ap.parse_args(argv)
    return {"plan": cmd_plan, "generate": cmd_generate, "report": cmd_report, "merge": cmd_merge,
            "validate": cmd_validate, "prune": cmd_prune}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
