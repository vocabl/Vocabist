"""Centralized AI usage tracking + aggregation.

Never records API keys, passwords, session tokens, or raw sensitive content.

One event per provider attempt (a retried call and a fallback each produce their own event):

    provider, model (registry key), served_model (the id the provider says answered), task, success,
    latency_ms, http_status, error_code, fallback (attempt > 0), retries (same-model retries before
    this attempt), rate_limited, and the tokens of the call in two separate groups:

      prompt_tokens / completion_tokens / total_tokens      REPORTED by the provider (None when it
                                                            reported nothing)
      est_prompt_tokens / est_completion_tokens / est_total_tokens, tokens_estimated=True
                                                            the gateway's estimate (~4 chars/token),
                                                            only when nothing was reported
      tokens_used                                           what counts against a budget: reported,
                                                            else estimated

Reported and estimated figures are never added together silently: the aggregate keeps them apart.
Cost is not stored here (see ai/pricing.py).
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone, timedelta
from typing import Any, Dict, List, Optional

from . import state_store, pricing


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _num(v: Any) -> Optional[int]:
    return int(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


async def record(
    *,
    task: str,
    provider: str,
    model: str,
    success: bool,
    latency_ms: int,
    fallback: bool = False,
    attempt: int = 0,
    error_code: Optional[str] = None,
    usage: Optional[Dict[str, Any]] = None,
    tokens: Optional[Dict[str, Any]] = None,
    http_status: Optional[int] = None,
    retries: int = 0,
    served_model: Optional[str] = None,
    user_id: Optional[str] = None,
    admin_id: Optional[str] = None,
    job_id: Optional[str] = None,
    request_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Append one usage event and return it.

    `usage` is the provider's raw usage object (prompt_tokens, completion_tokens, total_tokens).
    `tokens` is the gateway's normalized view {prompt, completion, total, estimated}; when it says
    estimated=True its numbers are stored as estimates, never as provider-reported figures.
    """
    usage = usage or {}
    rep_p, rep_c, rep_t = (_num(usage.get("prompt_tokens")), _num(usage.get("completion_tokens")),
                           _num(usage.get("total_tokens")))
    est_p = est_c = est_t = None
    estimated = False
    if tokens:
        if tokens.get("estimated"):
            estimated = True
            est_p, est_c, est_t = _num(tokens.get("prompt")), _num(tokens.get("completion")), _num(tokens.get("total"))
        elif rep_p is None and rep_c is None and rep_t is None and (_num(tokens.get("total")) or 0) > 0:
            # a call refused before inference reports zero tokens: that is "nothing used", not a reported figure
            rep_p, rep_c, rep_t = _num(tokens.get("prompt")), _num(tokens.get("completion")), _num(tokens.get("total"))
    used = rep_t if rep_t else (est_t or 0)
    event = {
        "request_id": request_id or uuid.uuid4().hex,
        "ts": _now().isoformat(),
        "task": task,
        "provider": provider,
        "model": model,
        "served_model": served_model,
        "success": bool(success),
        "fallback": bool(fallback),
        "attempt": attempt,
        "retries": int(retries or 0),
        "latency_ms": int(latency_ms),
        "http_status": http_status,
        "error_code": error_code,
        "rate_limited": error_code == "rate_limited" or http_status == 429,
        "prompt_tokens": rep_p,
        "completion_tokens": rep_c,
        "total_tokens": rep_t,
        "tokens_estimated": estimated,
        "est_prompt_tokens": est_p,
        "est_completion_tokens": est_c,
        "est_total_tokens": est_t,
        "tokens_used": used or None,
        "user_id": user_id,
        "admin_id": admin_id,
        "job_id": job_id,
    }
    await state_store.append_usage(event)
    return event


def _parse_ts(v: Any) -> Optional[datetime]:
    if not v:
        return None
    try:
        dt = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except Exception:
        return None


def _bucket() -> Dict[str, Any]:
    return {"calls": 0, "success": 0, "failed": 0, "fallback_calls": 0, "retries": 0, "rate_limit_events": 0,
            "latency_sum": 0, "latency_n": 0, "prompt_tokens_reported": 0, "completion_tokens_reported": 0,
            "total_tokens_reported": 0, "tokens_estimated": 0, "calls_estimated": 0, "last_ts": None}


def _add(b: Dict[str, Any], e: Dict[str, Any], ts: Optional[datetime]) -> None:
    b["calls"] += 1
    b["success" if e.get("success") else "failed"] += 1
    if e.get("fallback"):
        b["fallback_calls"] += 1
    b["retries"] += int(e.get("retries") or 0)
    if e.get("rate_limited"):
        b["rate_limit_events"] += 1
    lm = e.get("latency_ms")
    if isinstance(lm, (int, float)):
        b["latency_sum"] += lm
        b["latency_n"] += 1
    b["prompt_tokens_reported"] += _num(e.get("prompt_tokens")) or 0
    b["completion_tokens_reported"] += _num(e.get("completion_tokens")) or 0
    b["total_tokens_reported"] += _num(e.get("total_tokens")) or 0
    if e.get("tokens_estimated"):
        b["tokens_estimated"] += _num(e.get("est_total_tokens")) or 0
        b["calls_estimated"] += 1
    if ts and (b["last_ts"] is None or ts.isoformat() > b["last_ts"]):
        b["last_ts"] = ts.isoformat()


def _finish(b: Dict[str, Any]) -> Dict[str, Any]:
    out = {k: v for k, v in b.items() if k not in ("latency_sum", "latency_n")}
    out["avg_latency_ms"] = round(b["latency_sum"] / b["latency_n"]) if b["latency_n"] else None
    out["success_rate"] = round(100 * b["success"] / b["calls"], 1) if b["calls"] else 0.0
    return out


MONITOR_TASK = "model_health_check"        # the availability monitor's probes (ai/monitor.py)


async def aggregate() -> Dict[str, Any]:
    # Health-check probes are real provider calls with real tokens, but they are not application traffic:
    # they are stored apart (state_store) and reported on their own under "monitoring". The filter below also
    # drops probe lines written to usage.jsonl by a release before the split.
    events = [e for e in await state_store.read_usage(limit=8000) if e.get("task") != MONITOR_TASK]
    probes = [e for e in await state_store.read_usage(limit=20000, monitor=True) if e.get("task") == MONITOR_TASK]
    now = _now()
    today = now.date()
    week_ago = now - timedelta(days=7)

    total = len(events)
    today_events = 0
    week_events = 0
    success = 0
    failure = 0
    fallback = 0
    by_model: Dict[str, int] = {}
    by_task: Dict[str, int] = {}
    by_provider: Dict[str, int] = {}
    detail_model: Dict[str, Dict[str, Any]] = {}
    detail_provider: Dict[str, Dict[str, Any]] = {}
    detail_task: Dict[str, Dict[str, Any]] = {}
    latency_sum = 0
    latency_n = 0
    tokens_total = 0
    tokens_known = False
    rate_limit_events = 0
    retries_total = 0
    rep_prompt = rep_completion = est_total = 0
    calls_reported = calls_estimated = 0

    for e in events:
        ts = _parse_ts(e.get("ts"))
        if ts:
            if ts.date() == today:
                today_events += 1
            if ts >= week_ago:
                week_events += 1
        if e.get("success"):
            success += 1
        else:
            failure += 1
        if e.get("fallback"):
            fallback += 1
        if e.get("rate_limited"):
            rate_limit_events += 1
        retries_total += int(e.get("retries") or 0)
        m, t, p = e.get("model", "?"), e.get("task", "?"), e.get("provider", "?")
        by_model[m] = by_model.get(m, 0) + 1
        by_task[t] = by_task.get(t, 0) + 1
        by_provider[p] = by_provider.get(p, 0) + 1
        _add(detail_model.setdefault(m, _bucket()), e, ts)
        _add(detail_provider.setdefault(p, _bucket()), e, ts)
        _add(detail_task.setdefault(t, _bucket()), e, ts)
        lm = e.get("latency_ms")
        if isinstance(lm, (int, float)):
            latency_sum += lm
            latency_n += 1
        tt = e.get("total_tokens")
        if isinstance(tt, (int, float)):
            tokens_total += tt
            tokens_known = True
            calls_reported += 1
        rep_prompt += _num(e.get("prompt_tokens")) or 0
        rep_completion += _num(e.get("completion_tokens")) or 0
        if e.get("tokens_estimated"):
            est_total += _num(e.get("est_total_tokens")) or 0
            calls_estimated += 1

    def rate(n: int) -> float:
        return round((n / total) * 100, 1) if total else 0.0

    counted = calls_reported + calls_estimated
    price = pricing.pricing_summary()
    return {
        "requests_total": total,
        "requests_today": today_events,
        "requests_week": week_events,
        "success": success,
        "failure": failure,
        "fallback_events": fallback,
        "success_rate": rate(success),
        "failure_rate": rate(failure),
        "fallback_rate": rate(fallback),
        "avg_latency_ms": round(latency_sum / latency_n) if latency_n else None,
        "by_model": by_model,
        "by_task": by_task,
        "by_provider": by_provider,
        "total_tokens": tokens_total if tokens_known else None,
        "token_info": "Available" if tokens_known else "Unavailable",
        "estimated_cost": "Unavailable" if price["estimated_cost"] == "unavailable" else "Partial",
        # --- added in the Phase 2 usage system (all additive; the keys above are unchanged) ---
        "rate_limit_events": rate_limit_events,
        "retries_total": retries_total,
        "tokens": {
            "reported": {"prompt": rep_prompt, "completion": rep_completion, "total": tokens_total,
                         "calls": calls_reported},
            "estimated": {"total": est_total, "calls": calls_estimated},
            "estimated_call_share_pct": round(100 * calls_estimated / counted, 1) if counted else 0.0,
            "note": "reported = provider usage object; estimated = ~4 characters per token when the provider "
                    "reported nothing. The two are never added together.",
        },
        "by_model_detail": {k: _finish(v) for k, v in sorted(detail_model.items())},
        "by_provider_detail": {k: _finish(v) for k, v in sorted(detail_provider.items())},
        "by_task_detail": {k: _finish(v) for k, v in sorted(detail_task.items())},
        "monitoring": {
            "probes": len(probes), "failed": sum(1 for e in probes if not e.get("success")),
            "tokens_reported": sum(_num(e.get("total_tokens")) or 0 for e in probes),
            "tokens_estimated": sum(_num(e.get("est_total_tokens")) or 0 for e in probes if e.get("tokens_estimated")),
            "note": "Availability probes (ai/monitor.py): real provider calls, counted here and against the "
                    "model_health_check budget, never in the statistics above.",
        },
        "pricing": price,
    }
