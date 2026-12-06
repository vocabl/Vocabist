"""Pro entitlements: who has Pro, decided only by the server (migration 016).

Sources of Pro access, and nothing else:
  * provider  - a purchase confirmed server-to-server with the payment provider
                (RevenueCat REST API). A webhook only triggers that check: its body
                is never trusted for the grant itself.
  * admin     - an administrator grant with a reason and a duration (audit-logged).
  * legacy    - users.tier = 'pro' with no expiry, from the former preview
                activation. Kept as it is; an administrator can revoke it.

A client can never grant itself Pro: no request field (is_pro, plan, status,
transaction ids, "payment succeeded" payloads) is read for that decision.
"""
from __future__ import annotations

import hmac
import os
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional, Tuple

PROVIDER = "revenuecat"
REVENUECAT_API = "https://api.revenuecat.com/v1"
_USER_ID = re.compile(r"^user_[0-9a-f]{12}$")
# A lifetime purchase has no expiry at the provider; access is recorded for 10 years
# and re-confirmed on every sync.
LIFETIME = timedelta(days=3650)


def _aware(v: Any) -> Optional[datetime]:
    if v is None:
        return None
    if isinstance(v, str):
        try:
            v = datetime.fromisoformat(v.replace("Z", "+00:00"))
        except ValueError:
            return None
    if isinstance(v, datetime):
        return v if v.tzinfo else v.replace(tzinfo=timezone.utc)
    return None


def effective_tier(user: Dict[str, Any], now: Optional[datetime] = None) -> str:
    """'pro' only while grant-based access has not passed `pro_until`, or for legacy
    Pro (no `pro_until`). Expired access reads as free immediately, without a write."""
    if (user or {}).get("tier") != "pro":
        return "free"
    until = _aware(user.get("pro_until"))
    if until is not None and until <= (now or datetime.now(timezone.utc)):
        return "free"
    return "pro"


def access_source(user: Dict[str, Any], now: Optional[datetime] = None) -> str:
    if effective_tier(user, now) != "pro":
        return "none"
    return "grant" if user.get("pro_until") else "legacy"


# ---------------------------------------------------------------------------- configuration

def provider_configured() -> bool:
    """Purchases can be verified: the provider's secret API key is set."""
    return bool(os.environ.get("REVENUECAT_SECRET_API_KEY"))


def webhook_configured() -> bool:
    return provider_configured() and bool(os.environ.get("REVENUECAT_WEBHOOK_AUTH"))


def entitlement_id() -> str:
    return os.environ.get("REVENUECAT_ENTITLEMENT_ID", "pro")


def dev_mock_payments() -> bool:
    """Preview purchases without payment: development and test only, never on Render
    (both variables must be set; render.yaml sets neither)."""
    return (os.environ.get("VOCABIST_DEV_MOCK_PAYMENTS") == "1"
            and os.environ.get("VOCABIST_ENV", "").lower() in ("development", "test"))


def webhook_authorized(header_value: Optional[str]) -> bool:
    """RevenueCat sends the Authorization header value configured in its dashboard.
    Compared in constant time; any mismatch (or no secret configured) is refused."""
    expected = os.environ.get("REVENUECAT_WEBHOOK_AUTH") or ""
    if not expected or not header_value:
        return False
    return hmac.compare_digest(header_value.encode(), expected.encode())


def valid_app_user_id(v: Any) -> bool:
    """The app identifies purchasers to the provider with the Vocabist user id."""
    return isinstance(v, str) and bool(_USER_ID.match(v))


# ---------------------------------------------------------------------------- provider check

def parse_subscriber(data: Dict[str, Any], entitlement: str,
                     now: Optional[datetime] = None) -> Tuple[bool, Optional[datetime], Optional[str]]:
    """(active, expires_at, reference) from a RevenueCat GET /subscribers response."""
    now = now or datetime.now(timezone.utc)
    ent = (((data or {}).get("subscriber") or {}).get("entitlements") or {}).get(entitlement)
    if not isinstance(ent, dict):
        return False, None, None
    reference = ent.get("product_identifier")
    raw = ent.get("expires_date")
    if raw is None:
        return True, now + LIFETIME, reference
    expires = _aware(raw)
    if expires is None or expires <= now:
        return False, expires, reference
    return True, expires, reference


async def fetch_provider_entitlement(user_id: str) -> Tuple[bool, Optional[datetime], Optional[str]]:
    """Ask the provider, server-to-server, whether this student has Pro. Raises on
    any transport or HTTP error (the caller answers 503; nothing changes)."""
    import httpx
    key = os.environ.get("REVENUECAT_SECRET_API_KEY") or ""
    if not key:
        raise RuntimeError("payment provider not configured")
    async with httpx.AsyncClient(timeout=10) as http:
        r = await http.get(f"{REVENUECAT_API}/subscribers/{user_id}",
                           headers={"Authorization": f"Bearer {key}", "Accept": "application/json"})
    if r.status_code != 200:
        raise RuntimeError(f"provider answered {r.status_code}")
    return parse_subscriber(r.json(), entitlement_id())
