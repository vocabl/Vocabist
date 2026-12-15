"""Summarize the vocabulary_generation routing experiment (.github/workflows/vocab-routing-experiment.yml).

Usage: python summarize.py results/run-<id>/rep1 results/run-<id>/rep2 > results/run-<id>/summary.md
Reads jobs_<CFG>_rep<N>.json written by tools/vocab_generation_validation.py run. Prints one row per job and one
aggregate row per configuration (both repetitions). Provider calls are usage events (every HTTP attempt, retries
included); 429 / malformed counts come from the per-model by_code reconciliation of those events.
"""
import glob
import json
import os
import sys
from collections import defaultdict

FIELDS = ["cfg", "rep", "target", "status", "saved", "runs", "batches", "failed_b", "fallback_b", "calls", "429",
          "malformed", "timeout", "other_fail", "skipped_cooling", "seconds", "tokens", "tok_per_word", "failed_tok"]


def code_counts(rec):
    out = defaultdict(int)
    for m in (rec.get("by_model") or {}).values():
        for code, v in (m.get("by_code") or {}).items():
            out[code] += int(v.get("n") or 0)
    return out


def row(cfg, rep, job):
    f = job.get("final") or {}
    rec = job.get("reconciliation") or {}
    codes = code_counts(rec)
    saved = int(f.get("valid_count") or 0)
    tokens = int(rec.get("job_tokens_total") or (f.get("tokens") or {}).get("total") or 0)
    log = f.get("log") or []
    failed_tok = int(rec.get("job_failed_calls_total") or 0) + int(rec.get("job_estimated_total") or 0)
    malformed = codes.get("malformed_output", 0)
    timeout = codes.get("timeout", 0)
    r429 = codes.get("rate_limited", 0)
    other = sum(n for c, n in codes.items() if c not in ("ok", "rate_limited", "malformed_output", "timeout"))
    return {"cfg": cfg, "rep": rep, "target": int(f.get("requested_count") or 0), "status": f.get("status"),
            "saved": saved, "runs": len(job.get("runs") or [f]), "batches": int(f.get("batches") or 0),
            "failed_b": int(f.get("failed_batches") or 0), "fallback_b": int(f.get("fallback_batches") or 0),
            "calls": int(rec.get("usage_events") or 0), "429": r429, "malformed": malformed, "timeout": timeout,
            "other_fail": other, "skipped_cooling": sum("skipped while cooling" in str(x) for x in log),
            "seconds": float(f.get("seconds") or 0), "tokens": tokens,
            "tok_per_word": round(tokens / saved) if saved else None, "failed_tok": failed_tok}


def main(dirs):
    rows = []
    for d in dirs:
        for p in sorted(glob.glob(os.path.join(d, "jobs_*_rep*.json"))):
            cfg, rep = os.path.basename(p)[5:-5].split("_rep")
            for job in json.load(open(p)).get("jobs") or []:
                rows.append(row(cfg, int(rep), job))
    rows.sort(key=lambda r: (r["cfg"], r["rep"], r["target"]))
    print("| " + " | ".join(FIELDS) + " |")
    print("|" + "---|" * len(FIELDS))
    for r in rows:
        print("| " + " | ".join(str(r[k]) for k in FIELDS) + " |")
    print()
    agg = ["cfg", "jobs", "completed", "saved/target", "batches", "failed_b", "fallback_b", "calls", "429",
           "429_share", "malformed", "seconds", "tokens", "tok_per_word", "failed_tok"]
    print("| " + " | ".join(agg) + " |")
    print("|" + "---|" * len(agg))
    for cfg in sorted({r["cfg"] for r in rows}):
        rs = [r for r in rows if r["cfg"] == cfg]
        s = lambda k: sum(r[k] for r in rs)  # noqa: E731
        print("| " + " | ".join(str(x) for x in [
            cfg, len(rs), sum(r["status"] == "COMPLETED" for r in rs), f"{s('saved')}/{s('target')}", s("batches"),
            s("failed_b"), s("fallback_b"), s("calls"), s("429"), f"{s('429') / max(1, s('calls')):.0%}",
            s("malformed"), round(s("seconds")), s("tokens"), round(s("tokens") / max(1, s("saved"))),
            s("failed_tok")]) + " |")


if __name__ == "__main__":
    main(sys.argv[1:])
