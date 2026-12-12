"""Turn a capture of the running (pre-H-1) production admin API into the H-1 settings import payload. OFFLINE.

Runbook: docs/ai/H1_PRODUCTION_MIGRATION_AND_ROLLBACK_RUNBOOK.md, steps 2, 3 and 7. Before H-1 the AI admin settings
lived in /tmp/config.json on the Render instance and are erased by the deploy that ships H-1, so they are captured
from the API first (four read-only GETs), converted here, reviewed, and after the deploy imported with
POST /api/admin/ai/state/import-legacy (dry run first; insert-only).

    python tools/ai_settings_capture.py capture-routing.json capture-models.json capture-budgets.json \
        capture-monitor.json --out import-config.json

Writes import-config.json ({"dry_run": true, "config": {...}}, the request body) and prints, for review: every
setting that will be proposed, everything that was skipped and why, and the opening balances (used_today per task)
for the release-day budget step. Nothing here contacts any server; the files hold no secrets.

Only values that differ from the code default are proposed: a saved row would otherwise pin today's default and
hide a later change of the default.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from typing import Any, Dict, List, Tuple

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from ai import registry  # noqa: E402
from ai.monitor import DEFAULT_INTERVAL_S, monitorable  # noqa: E402
from ai.router import DEFAULT_ROUTING  # noqa: E402


def _rows(doc: Any, key: str) -> List[Dict[str, Any]]:
    rows = (doc or {}).get(key) if isinstance(doc, dict) else None
    if not isinstance(rows, list):
        raise ValueError(f"capture has no '{key}' list (is it the right file?)")
    return [r for r in rows if isinstance(r, dict)]


def convert(routing: Any, models: Any, budgets: Any, monitor: Any) -> Tuple[Dict[str, Any], List[str], Dict[str, int]]:
    """-> (config in the legacy config.json shape, notes for the operator, opening balances {task: used_today})."""
    cfg: Dict[str, Any] = {"routing": {}, "models": {}, "budgets": {}, "monitor": {"models": {}}}
    notes: List[str] = []
    for r in _rows(routing, "routing"):
        task = r.get("task")
        chain = r.get("chain") if isinstance(r.get("chain"), list) else []
        enabled = r.get("enabled", True) is not False
        # a disabled override routes exactly like the default chain (router.configured_chain): nothing to keep
        if r.get("is_override") and enabled and chain and chain != list(DEFAULT_ROUTING.get(task, [])):
            cfg["routing"][task] = {"chain": list(chain), "enabled": True}
            if r.get("invalid_models"):
                notes.append(f"routing:{task}: chain holds invalid/retired models {r['invalid_models']}: the import "
                             f"will refuse it; decide by hand")
    for r in _rows(models, "models"):
        spec = registry.get_model(str(r.get("key")))
        if spec is None:
            notes.append(f"model:{r.get('key')}: not in this registry: skipped")
            continue
        if not isinstance(r.get("enabled"), bool):
            continue
        if not spec.routable:
            continue                                   # always shown as disabled; not an admin choice
        if r["enabled"] != bool(spec.enabled):
            cfg["models"][spec.key] = {"enabled": r["enabled"]}
    opening: Dict[str, int] = {}
    for r in _rows(budgets, "budgets"):
        task = r.get("task")
        used = r.get("used_today")
        if isinstance(used, int) and used > 0:
            opening[task] = used
        if r.get("source") != "admin":
            continue                                   # environment / none: nothing saved by an admin
        lim = r.get("daily_limit")
        if isinstance(lim, int) and not isinstance(lim, bool) and lim > 0:
            cfg["budgets"][task] = {"daily_tokens": lim, "enabled": True}
        else:
            notes.append(f"budget:{task}: an admin budget exists but is disabled or 0 (no limit): nothing to import")
    if isinstance(monitor, dict):
        s = monitor.get("settings") or {}
        if s.get("enabled") is False:
            cfg["monitor"]["enabled"] = False
        default_interval = s.get("default_interval_s", DEFAULT_INTERVAL_S)
        if default_interval != DEFAULT_INTERVAL_S:
            cfg["monitor"]["default_interval_s"] = default_interval
        enabled_models = {k for k, v in cfg["models"].items() if v["enabled"]}
        disabled_models = {k for k, v in cfg["models"].items() if not v["enabled"]}
        for r in _rows(monitor, "models"):
            spec = registry.get_model(str(r.get("model")))
            if spec is None or not monitorable(spec):
                continue
            model_on = (spec.key in enabled_models) or (spec.enabled and spec.key not in disabled_models)
            default_on = (not spec.experimental) and model_on
            own: Dict[str, Any] = {}
            if isinstance(r.get("monitoring_enabled"), bool) and r["monitoring_enabled"] != default_on:
                own["enabled"] = r["monitoring_enabled"]
            if isinstance(r.get("interval_s"), int) and r["interval_s"] != default_interval:
                own["interval_s"] = r["interval_s"]
            if own:
                cfg["monitor"]["models"][spec.key] = own
        sched = monitor.get("scheduler") or {}
        if sched.get("running"):
            notes.append("the monitor scheduler was RUNNING on the captured instance: this release keeps it as "
                         "configured by AI_MONITOR_SCHEDULER (the runbook does not change it)")
    else:
        raise ValueError("monitor capture is not an object")
    if not cfg["monitor"]["models"]:
        cfg["monitor"].pop("models")
    return cfg, notes, opening


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("routing")
    ap.add_argument("models")
    ap.add_argument("budgets")
    ap.add_argument("monitor")
    ap.add_argument("--out", required=True, help="where to write the import request body")
    args = ap.parse_args(argv)
    docs = []
    for path in (args.routing, args.models, args.budgets, args.monitor):
        with open(path) as f:
            docs.append(json.load(f))
    try:
        cfg, notes, opening = convert(*docs)
    except ValueError as e:
        print(f"STOP: {e}")
        return 1
    with open(args.out, "w") as f:
        json.dump({"dry_run": True, "config": cfg}, f, indent=2, sort_keys=True)
    n = (len(cfg["routing"]) + len(cfg["models"]) + len(cfg["budgets"])
         + len([k for k in cfg["monitor"] if k != "models"]) + len(cfg["monitor"].get("models", {})))
    print(f"{n} setting(s) differ from the code defaults and are proposed for import ({args.out}):")
    print(json.dumps(cfg, indent=2, sort_keys=True))
    for line in notes:
        print("NOTE: " + line)
    print("opening balances (used_today, tokens) for the release-day budget step: "
          + (json.dumps(opening, sort_keys=True) if opening else "none"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
