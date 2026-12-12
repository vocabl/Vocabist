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

from . import budget, state_backend, state_store, pricing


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
    reservation: Optional["budget.Reservation"] = None,
) -> Dict[str, Any]:
    """Record one usage event and return it. With a budget reservation the event is written by the ledger in the
    same transaction that settles, charges (uncertain outcome) or releases the reservation (ai/budget.decide).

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
        "id": str(uuid.uuid4()),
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
    if reservation is not None:
        d = budget.decide(bool(success), error_code, tokens)
        out = await budget.finalize(reservation, d["outcome"], d["actual"], d["estimated"],
                                    dict(event, charged_tokens=None, reservation_id=reservation.id,
                                         budget_outcome=d["outcome"]))
        event["charged_tokens"] = out.get("charged")
        event["budget_outcome"] = d["outcome"]
        event["reservation_id"] = reservation.id
        return event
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


def _rows_from_events(events: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Local mode: group events the way ai_usage_summary does in PostgreSQL."""
    now = _now()
    today, week_ago = now.date(), now - timedelta(days=7)
    rows: Dict[tuple, Dict[str, Any]] = {}
    for e in events:
        k = (e.get("task", "?"), e.get("provider", "?"), e.get("model", "?"))
        r = rows.setdefault(k, {"task": k[0], "provider": k[1], "model": k[2], "n": 0, "success": 0, "fallback": 0,
                                "rate_limited": 0, "retries": 0, "latency_sum": 0, "latency_n": 0, "prompt_rep": 0,
                                "completion_rep": 0, "total_rep": 0, "total_rep_n": 0, "est_total": 0, "est_n": 0,
                                "today": 0, "week": 0, "last_ts": None, "charged": 0})
        ts = _parse_ts(e.get("ts"))
        r["n"] += 1
        r["success"] += 1 if e.get("success") else 0
        r["fallback"] += 1 if e.get("fallback") else 0
        r["rate_limited"] += 1 if e.get("rate_limited") else 0
        r["retries"] += int(e.get("retries") or 0)
        lm = e.get("latency_ms")
        if isinstance(lm, (int, float)):
            r["latency_sum"] += int(lm)
            r["latency_n"] += 1
        r["prompt_rep"] += _num(e.get("prompt_tokens")) or 0
        r["completion_rep"] += _num(e.get("completion_tokens")) or 0
        if isinstance(e.get("total_tokens"), (int, float)):
            r["total_rep"] += int(e["total_tokens"])
            r["total_rep_n"] += 1
        if e.get("tokens_estimated"):
            r["est_total"] += _num(e.get("est_total_tokens")) or 0
            r["est_n"] += 1
        r["charged"] += _num(e.get("charged_tokens")) or 0
        if ts:
            r["today"] += 1 if ts.date() == today else 0
            r["week"] += 1 if ts >= week_ago else 0
            if r["last_ts"] is None or ts.isoformat() > r["last_ts"]:
                r["last_ts"] = ts.isoformat()
    return list(rows.values())


def _bucket_from(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    b = _bucket()
    for r in rows:
        b["calls"] += r["n"]
        b["success"] += r["success"]
        b["failed"] += r["n"] - r["success"]
        b["fallback_calls"] += r["fallback"]
        b["retries"] += r["retries"]
        b["rate_limit_events"] += r["rate_limited"]
        b["latency_sum"] += r["latency_sum"]
        b["latency_n"] += r["latency_n"]
        b["prompt_tokens_reported"] += r["prompt_rep"]
        b["completion_tokens_reported"] += r["completion_rep"]
        b["total_tokens_reported"] += r["total_rep"]
        b["tokens_estimated"] += r["est_total"]
        b["calls_estimated"] += r["est_n"]
        lt = r.get("last_ts")
        if lt and (b["last_ts"] is None or str(lt) > b["last_ts"]):
            b["last_ts"] = str(lt)
    return b


async def _summary_rows(scope: str) -> List[Dict[str, Any]]:
    db = await state_backend.ensure()
    if db is not None:
        since = _now() - timedelta(days=state_store.APP_USAGE_DAYS)
        return [{k: (int(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else v) for k, v in r.items()}
                for r in await db.usage_summary(scope, since)]
    if scope == "monitor":
        probes = [e for e in await state_store.read_usage(limit=20000, monitor=True) if e.get("task") == MONITOR_TASK]
        return _rows_from_events(probes)
    # Probe lines written to usage.jsonl by a release before the split stay out of the application statistics.
    return _rows_from_events([e for e in await state_store.read_usage(limit=8000) if e.get("task") != MONITOR_TASK])


async def aggregate() -> Dict[str, Any]:
    """Usage statistics. Database mode: aggregated in PostgreSQL over the 90-day retention window (no event limit).
    Health-check probes are real provider calls with real tokens but not application traffic: they are stored with
    scope 'monitor' and reported only under "monitoring"."""
    rows = await _summary_rows("app")
    probes = await _summary_rows("monitor")
    total = sum(r["n"] for r in rows)
    success = sum(r["success"] for r in rows)
    failure = total - success
    fallback = sum(r["fallback"] for r in rows)
    by_model: Dict[str, int] = {}
    by_task: Dict[str, int] = {}
    by_provider: Dict[str, int] = {}
    for r in rows:
        by_model[r["model"]] = by_model.get(r["model"], 0) + r["n"]
        by_task[r["task"]] = by_task.get(r["task"], 0) + r["n"]
        by_provider[r["provider"]] = by_provider.get(r["provider"], 0) + r["n"]

    def detail(field: str) -> Dict[str, Dict[str, Any]]:
        groups: Dict[str, List[Dict[str, Any]]] = {}
        for r in rows:
            groups.setdefault(r[field], []).append(r)
        return {k: _finish(_bucket_from(v)) for k, v in sorted(groups.items())}

    latency_sum = sum(r["latency_sum"] for r in rows)
    latency_n = sum(r["latency_n"] for r in rows)
    calls_reported = sum(r["total_rep_n"] for r in rows)
    tokens_total = sum(r["total_rep"] for r in rows)
    tokens_known = calls_reported > 0
    rep_prompt = sum(r["prompt_rep"] for r in rows)
    rep_completion = sum(r["completion_rep"] for r in rows)
    est_total = sum(r["est_total"] for r in rows)
    calls_estimated = sum(r["est_n"] for r in rows)

    def rate(n: int) -> float:
        return round((n / total) * 100, 1) if total else 0.0

    counted = calls_reported + calls_estimated
    price = pricing.pricing_summary()
    return {
        "requests_total": total,
        "requests_today": sum(r["today"] for r in rows),
        "requests_week": sum(r["week"] for r in rows),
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
        "rate_limit_events": sum(r["rate_limited"] for r in rows),
        "retries_total": sum(r["retries"] for r in rows),
        "tokens": {
            "reported": {"prompt": rep_prompt, "completion": rep_completion, "total": tokens_total,
                         "calls": calls_reported},
            "estimated": {"total": est_total, "calls": calls_estimated},
            "estimated_call_share_pct": round(100 * calls_estimated / counted, 1) if counted else 0.0,
            "charged_to_budgets": sum(r.get("charged") or 0 for r in rows),
            "note": "reported = provider usage object; estimated = ~4 characters per token when the provider "
                    "reported nothing. The two are never added together. charged_to_budgets is what the budget "
                    "ledger charged (uncertain outcomes are charged in full).",
        },
        "by_model_detail": detail("model"),
        "by_provider_detail": detail("provider"),
        "by_task_detail": detail("task"),
        "monitoring": {
            "probes": sum(r["n"] for r in probes), "failed": sum(r["n"] - r["success"] for r in probes),
            "tokens_reported": sum(r["total_rep"] for r in probes),
            "tokens_estimated": sum(r["est_total"] for r in probes),
            "note": "Availability probes (ai/monitor.py): real provider calls, counted here and against the "
                    "model_health_check budget, never in the statistics above.",
        },
        "source": "database" if state_backend.mode() == "database" else "local",
        "pricing": price,
    }
