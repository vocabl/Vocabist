"""Admin 2.0 step-up re-authentication (D-04, D-09, OI-01, OI-02).

A step-up grant is a short, session-bound proof that the administrator re-authenticated:

* It belongs to one session (the stored SHA-256 of the session token) and lasts at most 10 minutes, never
  longer than the admin session itself (12-hour admin limit, SEC-03) or the session's own expiry.
* It records the role-map version it was issued under; a changed role map invalidates it.
* It is deleted when the session ends (ON DELETE CASCADE, migration 045), when the password is changed or reset,
  and whenever a check finds it stale. Permissions are evaluated on every request, so an administrator who is
  removed from ADMIN_EMAILS / ADMIN_USER_IDS / ADMIN_ROLES loses every step-up-protected action at once.

Two methods:
* ``password``: bcrypt check of the current password (accounts that have one).
* ``google``: a fresh Google ID token verified here: RS256 signature against Google's published keys, issuer,
  audience (GOOGLE_OAUTH_CLIENT_IDS), expiry, ``email_verified``, subject equal to the subject linked to this
  administrator in ADMIN_GOOGLE_SUBJECTS, email equal to the administrator's email, ``auth_time`` at most
  10 minutes old (a token without it is refused), and a nonce bound to the current session. Google-only
  administrators never need a password.
"""
from __future__ import annotations

import hashlib
import hmac
import os
import re
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, Optional

import admin_rbac

GRANT_SECONDS = 600
AUTH_TIME_MAX_AGE_S = 600
NONCE_MAX_AGE_S = 600
CLOCK_SKEW_S = 60
GOOGLE_ISSUERS = ("accounts.google.com", "https://accounts.google.com")
GOOGLE_CERTS_URL = "https://www.googleapis.com/oauth2/v3/certs"


class StepUpError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(v) -> Optional[datetime]:
    return admin_rbac._aware(v)


# ----------------------------------------------------------------------------------------------- nonce
def _session_digest(session_token_hash: str, issued: int) -> str:
    return hashlib.sha256(f"stepup-nonce|{session_token_hash}|{issued}".encode("utf-8")).hexdigest()[:32]


def new_nonce(session_token_hash: str, now: Optional[float] = None) -> str:
    issued = int(now if now is not None else time.time())
    return f"su1.{issued}.{_session_digest(session_token_hash, issued)}"


def nonce_ok(nonce: str, session_token_hash: str, now: Optional[float] = None) -> bool:
    m = re.fullmatch(r"su1\.(\d{9,12})\.([0-9a-f]{32})", nonce or "")
    if not m:
        return False
    issued = int(m.group(1))
    t = now if now is not None else time.time()
    if not (t - NONCE_MAX_AGE_S <= issued <= t + CLOCK_SKEW_S):
        return False
    return hmac.compare_digest(m.group(2), _session_digest(session_token_hash, issued))


# ------------------------------------------------------------------------------------- google identity
def google_client_ids() -> list:
    return [c.strip() for c in os.environ.get("GOOGLE_OAUTH_CLIENT_IDS", "").split(",") if c.strip()]


def linked_google_subject(user_id: str) -> Optional[str]:
    """ADMIN_GOOGLE_SUBJECTS="user_id:sub,...": the Google account allowed to re-authenticate for an admin."""
    for entry in os.environ.get("ADMIN_GOOGLE_SUBJECTS", "").split(","):
        uid, sep, sub = entry.strip().partition(":")
        if sep and uid.strip() == user_id and re.fullmatch(r"[0-9]{5,64}", sub.strip()):
            return sub.strip()
    return None


_JWKS_CACHE: Dict[str, Any] = {"keys": None, "at": 0.0}


async def _google_keys() -> Dict[str, Any]:
    import httpx
    import jwt
    if _JWKS_CACHE["keys"] is not None and time.time() - _JWKS_CACHE["at"] < 3600:
        return _JWKS_CACHE["keys"]
    async with httpx.AsyncClient(timeout=10) as http:
        resp = await http.get(GOOGLE_CERTS_URL)
    if resp.status_code != 200:
        raise StepUpError("google_unavailable", "Google sign-in could not be checked right now. Try again.")
    keys = {k["kid"]: jwt.PyJWK(k).key for k in resp.json().get("keys", []) if k.get("kid")}
    _JWKS_CACHE.update(keys=keys, at=time.time())
    return keys


def verify_google_claims(claims: Dict[str, Any], *, user: dict, session_token_hash: str,
                         now: Optional[float] = None) -> None:
    """Claim checks after the signature, issuer and audience were verified by jwt.decode."""
    t = now if now is not None else time.time()
    if claims.get("iss") not in GOOGLE_ISSUERS:
        raise StepUpError("google_invalid", "The Google sign-in was issued by an unexpected issuer.")
    if str(claims.get("email_verified")).lower() != "true":
        raise StepUpError("google_invalid", "The Google account's email is not verified.")
    linked = linked_google_subject(str(user.get("user_id") or ""))
    if not linked:
        raise StepUpError("google_not_linked", "No Google account is linked to this administrator (ADMIN_GOOGLE_SUBJECTS).")
    if not hmac.compare_digest(str(claims.get("sub") or ""), linked):
        raise StepUpError("google_wrong_account", "Sign in with the Google account linked to this administrator.")
    if str(claims.get("email") or "").strip().lower() != str(user.get("email") or "").strip().lower():
        raise StepUpError("google_wrong_account", "The Google account's email does not match this administrator.")
    auth_time = claims.get("auth_time")
    if not isinstance(auth_time, (int, float)) or isinstance(auth_time, bool):
        raise StepUpError("google_not_fresh", "Google did not confirm a fresh sign-in. Sign in with Google again.")
    if not (t - AUTH_TIME_MAX_AGE_S <= auth_time <= t + CLOCK_SKEW_S):
        raise StepUpError("google_not_fresh", "The Google sign-in is older than 10 minutes. Sign in again.")
    if not nonce_ok(str(claims.get("nonce") or ""), session_token_hash, t):
        raise StepUpError("google_invalid", "The Google sign-in does not belong to this session. Start again.")


async def verify_google_token(id_token: str, *, user: dict, session_token_hash: str,
                              key_loader: Optional[Callable] = None, now: Optional[float] = None) -> Dict[str, Any]:
    import jwt
    audiences = google_client_ids()
    if not audiences:
        raise StepUpError("google_unconfigured", "Google re-authentication is not configured on this server.")
    if not isinstance(id_token, str) or not (20 <= len(id_token) <= 8192):
        raise StepUpError("google_invalid", "The Google sign-in token is not valid.")
    try:
        header = jwt.get_unverified_header(id_token)
    except jwt.PyJWTError:
        raise StepUpError("google_invalid", "The Google sign-in token is not valid.")
    if header.get("alg") != "RS256" or not header.get("kid"):
        raise StepUpError("google_invalid", "The Google sign-in token is not valid.")
    keys = await (key_loader or _google_keys)()
    key = keys.get(header["kid"])
    if key is None:
        raise StepUpError("google_invalid", "The Google sign-in token was signed with an unknown key.")
    try:
        claims = jwt.decode(id_token, key, algorithms=["RS256"], audience=audiences, issuer=GOOGLE_ISSUERS,
                            leeway=CLOCK_SKEW_S,
                            options={"require": ["exp", "iat", "iss", "aud", "sub"]})
    except jwt.PyJWTError:
        raise StepUpError("google_invalid", "The Google sign-in token could not be verified.")
    verify_google_claims(claims, user=user, session_token_hash=session_token_hash, now=now)
    return claims


# ---------------------------------------------------------------------------------------------- grants
def make_grant(ctx: "admin_rbac.AdminContext", session: dict, method: str) -> Dict[str, Any]:
    now = _now()
    expires = now + timedelta(seconds=GRANT_SECONDS)
    admin_exp = admin_rbac.admin_session_expires_at(session)
    if admin_exp is not None:
        expires = min(expires, admin_exp)
    return {"session_token": session["session_token"], "user_id": ctx.user_id, "method": method,
            "role_map_version": ctx.role_map_version, "granted_at": now.isoformat(),
            "expires_at": expires.isoformat()}


async def grant_valid(store, ctx: "admin_rbac.AdminContext", session: Optional[dict]) -> Optional[str]:
    """The grant's expiry (ISO) if this session holds a valid step-up grant, else None (stale grants deleted)."""
    if not session or not session.get("session_token"):
        return None
    token = session["session_token"]
    g = await store.get_grant(token)
    if not g:
        return None
    exp = _aware(g.get("expires_at"))
    admin_exp = admin_rbac.admin_session_expires_at(session)
    stale = (
        g.get("user_id") != ctx.user_id
        or g.get("role_map_version") != ctx.role_map_version
        or exp is None or exp <= _now()
        or admin_exp is None or admin_exp <= _now()
    )
    if stale:
        try:
            await store.delete_grant(token)
        except Exception:  # noqa: BLE001 - a stale grant is refused either way
            pass
        return None
    return exp.isoformat()
