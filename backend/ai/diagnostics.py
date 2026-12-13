"""Model diagnostics for the admin panels: five separate facts per model, never one generic "unavailable".

  enabled     the admin's choice (and the registry default)
  configured  the provider has credentials (NVIDIA_API_KEY) on this server
  available   what the PROVIDER last answered: available, unavailable, or answering but refusing/failing the request
  healthy     the model-health monitor's latest result (only when the monitor has checked it)
  retired     the registry lifecycle: the provider ended the model (HTTP 410); never selectable again

The runtime error of a failed call is stored as one sanitised line "<code> HTTP <status>: <message> (<detail>)"
(`error_text`), so the reason survives in PostgreSQL (ai_model_runtime.last_error, 200 characters) without a schema
change, and `parse_error` turns it back into fields. Nothing here ever contains a key, header or request body: the
provider's own error snippet is already redacted in ai/providers/nvidia.py and is redacted again here.
"""
from __future__ import annotations

import re
from typing import Any, Dict, Optional, Tuple

from . import state_backend

_LINE = re.compile(r"^(?P<code>[a-z_]+)(?: HTTP (?P<http>\d{3}))?: (?P<msg>.*)$", re.S)

# provider-side answer classes
AVAILABLE = "available"
UNAVAILABLE = "unavailable"
REJECTED = "request_rejected"         # the endpoint exists but refused this request (400/422, unsupported shape)
LIMITED = "rate_limited"
OUTPUT = "output_rejected"            # the model answered; Vocabist's validation refused the output
CREDENTIALS = "credentials_rejected"
UNKNOWN = "unknown"

# failures after which the model DID answer (or the provider said "slow down"): not an availability failure
NOT_AVAILABILITY = {"malformed_output", "rate_limited", "bad_request", "token_budget_exhausted"}


def _clean(text: Any, limit: int) -> str:
    s = re.sub(r"\s+", " ", str(text or "")).strip()
    s = state_backend.redact(s) or ""
    # never pass on anything shaped like an Authorization header or a key, even partially
    s = re.sub(r"(?i)(authorization|api[-_ ]?key|bearer)\s*[:=]?\s*\S+", r"\1 [redacted]", s)
    return s[:limit]


def error_text(err: Optional[BaseException]) -> str:
    """The stored runtime error line for one failed attempt (at most 200 characters, sanitised)."""
    if err is None:
        return ""
    code = str(getattr(err, "code", "") or type(err).__name__.lower())
    code = re.sub(r"[^a-z_]", "_", code.lower())[:40] or "error"
    status = getattr(err, "http_status", None)
    msg = _clean(getattr(err, "message", "") or str(err), 120)
    detail = _clean(getattr(err, "detail", ""), 200)
    head = f"{code}" + (f" HTTP {int(status)}" if isinstance(status, int) else "") + f": {msg}"
    if detail and detail not in msg:
        head = f"{head} ({detail})"
    return head[:200]


def parse_error(text: Optional[str]) -> Tuple[Optional[str], Optional[int], str]:
    """(code, http status, message) from a stored line; an older free-text line gives (None, None, text)."""
    t = (text or "").strip()
    m = _LINE.match(t)
    if not m:
        return None, None, t
    return m.group("code"), (int(m.group("http")) if m.group("http") else None), m.group("msg")


def classify(code: Optional[str], http: Optional[int]) -> Tuple[str, str, Optional[str]]:
    """(provider availability, explanation, recommendation) for the last failure."""
    if code == "model_degraded":
        return (UNAVAILABLE, "The provider reports its hosted deployment of this model as degraded and refuses every "
                             "request (NVIDIA HTTP 400 \"function cannot be invoked\"). This is a provider outage, "
                             "not a problem with Vocabist's request.",
                "Requests fall back to the next model in each chain meanwhile. Keep the model out of primary "
                "routing until the provider restores it; nothing needs to change in Vocabist.")
    if code == "model_unavailable" and http == 410:
        return (UNAVAILABLE, "The provider reports this model ID as retired (HTTP 410 Gone).",
                "Disable the model and remove it from routing; it will not come back.")
    if code == "model_unavailable" and http == 404:
        return (UNAVAILABLE, "The provider has no endpoint for this model ID at the URL used (HTTP 404).",
                "Check the model ID and endpoint against the provider catalogue; disable the model until it answers.")
    if code == "model_unavailable":
        return (REJECTED, f"The provider refused the request (HTTP {http or 'error'}): the endpoint exists but did not "
                          f"accept this request shape or parameters.",
                "Compare the request parameters with the provider's API reference; disable the model until fixed.")
    if code == "bad_request":
        return (REJECTED, "The provider refused the request as invalid (HTTP 400).",
                "Check the request parameters for this model; other requests may still work.")
    if code == "auth_error":
        return (CREDENTIALS, f"The provider rejected the credentials for this model (HTTP {http or '401/403'}). The key "
                             f"may be invalid, or this model may need access the account does not have.",
                "Check the provider key and the model's access terms on the provider's site.")
    if code == "configuration_error":
        return (CREDENTIALS, "The provider is not configured on this server (no API key).",
                "Set the provider key on the server.")
    if code == "rate_limited":
        return (LIMITED, "The provider answered with a rate limit (HTTP 429): the model exists and is reachable.",
                "Nothing to fix in the model; reduce traffic or wait for the limit window.")
    if code == "malformed_output":
        return (OUTPUT, "The model answered, but the answer failed Vocabist's validation (for example invalid JSON, "
                        "a translation in the wrong language, or output cut off at the token limit).",
                "The endpoint works; review the task's prompt or move the model lower in that task's chain.")
    if code == "timeout":
        return (UNAVAILABLE, "The provider did not answer within the model's timeout.",
                "Usually transient; if it persists, disable the model or raise its timeout.")
    if code == "connection_error":
        return (UNAVAILABLE, "The connection to the provider failed.", "Usually transient; check provider status.")
    if code == "provider_server_error":
        return (UNAVAILABLE, f"The provider failed with a server error (HTTP {http or '5xx'}).",
                "Usually transient; disable the model if it persists.")
    if code == "token_budget_exhausted":
        return (AVAILABLE, "Vocabist's own daily token budget refused the call; the provider was not asked.",
                "Raise the task's budget in AI Budgets if this is expected traffic.")
    return (UNKNOWN, "The last call failed for a reason the gateway did not classify.", None)


def model_diagnosis(merged: Dict[str, Any], *, configured: bool, retired: Optional[str],
                    blockers: Optional[list] = None, monitor: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """The five facts and one sentence for one model (input: registry.merge_state output)."""
    code, http, msg = parse_error(merged.get("last_error") or merged.get("status_reason_raw") or "")
    raw_status = merged.get("runtime_status") or merged.get("status")
    if retired:
        available, reason, rec = UNAVAILABLE, f"Retired by the provider: {retired}.", "Not selectable; kept for history."
    elif not configured:
        available, reason, rec = UNKNOWN, "The provider has no API key on this server.", "Set the provider key."
    elif raw_status == "AVAILABLE":
        available, reason, rec = AVAILABLE, "The last call succeeded.", None
    elif code or (raw_status == "UNAVAILABLE" and msg):
        available, reason, rec = classify(code, http)
        if not code:
            reason = f"The last call failed: {_clean(msg, 160)}"
    else:
        available, reason, rec = UNKNOWN, "No call has been recorded since the state was created.", None
    healthy = None
    if monitor and monitor.get("status") and monitor.get("status") != "UNKNOWN":
        healthy = monitor.get("status") == "AVAILABLE"
    if blockers and not retired:
        rec = "Cannot be enabled: " + "; ".join(blockers)
    return {"enabled": bool(merged.get("enabled")), "configured": configured, "available": available,
            "healthy": healthy, "monitor_status": (monitor or {}).get("status"), "retired": bool(retired),
            "retired_reason": retired or None, "last_error_code": code, "last_http_status": http,
            "last_error": _clean(msg, 200) if (code or msg) and raw_status != "AVAILABLE" else "",
            "reason": reason, "recommendation": rec, "failure_count": int(merged.get("failure_count") or 0)}
