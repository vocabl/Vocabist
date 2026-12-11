"""Deployment topology check for the AI platform.

Budgets, the circuit breaker, the usage log, saved routing overrides, model status, the model-health monitor and (without
migration 027) generation job files are kept per backend instance, in memory or in files of the instance's own disk. None
of it is distributed, and a file lock only protects workers that share one disk. This module makes that restriction explicit
at startup instead of leaving it to documentation:

  * the deployment descriptors declare their scaling in VOCABIST_MAX_INSTANCES and VOCABIST_MIN_INSTANCES
    (deploy/cloud-run/deploy.ps1 sets both; render.yaml runs one instance);
  * the model-health SCHEDULER starts only when the topology is known to be a single always-on instance;
  * AI_REQUIRE_SINGLE_INSTANCE=1 turns a multi-instance or undeclared Cloud Run topology into a startup error;
  * otherwise the service still starts (user-facing features do not depend on this state) and says so in the log and in
    GET /api/admin/ai/health and /ai/budgets.

Nothing here detects the real instance count (a process cannot see it); it validates what the deployment declares.
"""
from __future__ import annotations

import logging
import os
from typing import Any, Dict, List, Optional

log = logging.getLogger("vocabist.ai.deployment")

SUPPORTED_MAX_INSTANCES = 1


def _int(name: str) -> Optional[int]:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return None
    try:
        return int(raw.strip())
    except ValueError:
        return -1                      # present but unusable: reported as a finding, never silently ignored


def platform() -> str:
    if os.environ.get("K_SERVICE"):
        return "cloud_run"
    if os.environ.get("RENDER"):
        return "render"
    return "other"


def assess() -> Dict[str, Any]:
    plat = platform()
    mx, mn = _int("VOCABIST_MAX_INSTANCES"), _int("VOCABIST_MIN_INSTANCES")
    findings: List[str] = []
    if mx == -1 or mn == -1:
        findings.append("VOCABIST_MAX_INSTANCES / VOCABIST_MIN_INSTANCES is not a whole number")
        mx = mn = None
    if mx is None and plat == "render":
        mx, mn = 1, 1                  # render.yaml declares no scaling: one always-on instance
    if mx is None and plat == "cloud_run":
        findings.append("the Cloud Run instance limits are not declared (VOCABIST_MAX_INSTANCES); the topology is unknown")
    single = mx == SUPPORTED_MAX_INSTANCES if mx is not None else (plat == "other")
    if mx is not None and mx > SUPPORTED_MAX_INSTANCES:
        findings.append(f"up to {mx} instances: budgets, circuit breaker, usage log, saved overrides, model health state and job "
                        "files are per instance and not shared")
    always_on = (mn is not None and mn >= 1) or plat == "other"
    if plat == "cloud_run" and not always_on:
        findings.append("min-instances is 0: the instance (and its state directory) can disappear when idle")
    reason = None
    if not single:
        reason = "the topology is not a declared single instance"
    elif not always_on:
        reason = "the instance can scale to zero, so a background scheduler would not run between requests"
    return {"platform": plat, "declared_max_instances": mx, "declared_min_instances": mn,
            "supported_max_instances": SUPPORTED_MAX_INSTANCES, "single_instance": bool(single), "always_on": bool(always_on),
            "state_scope": "per instance", "findings": findings,
            "scheduler_allowed": reason is None, "scheduler_refusal": reason}


def enforce() -> Dict[str, Any]:
    """Log the findings; raise when AI_REQUIRE_SINGLE_INSTANCE=1 and the topology is not a declared single instance."""
    a = assess()
    for f in a["findings"]:
        log.warning("AI platform deployment: %s (see docs/ai/ARCHITECTURE.md, 'Deployment scope')", f)
    strict = os.environ.get("AI_REQUIRE_SINGLE_INSTANCE", "").strip().lower() in ("1", "true", "yes")
    if strict and not a["single_instance"]:
        raise RuntimeError("AI_REQUIRE_SINGLE_INSTANCE=1 but the deployment is not a declared single instance: "
                           + "; ".join(a["findings"] or ["topology unknown"]))
    return a
