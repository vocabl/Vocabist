"""Email ownership: verification links and the helpers that depend on them (SEC-04).

Why this exists
---------------
Registration accepts any address. Without proof of ownership
  * whoever registers an address on the admin allow-list first would become an administrator;
  * an attacker could register a victim's address with a password they know, and keep that
    password after the real owner later signs in with Google.

Rules
-----
  * `email_is_verified(user)`: verified by a link (users.email_verified), by Google (accounts
    created by Google sign-in have no password), or by completing a password reset.
  * Administrators must have a verified email, or be pinned by ADMIN_USER_IDS (admin_routes).
  * Google sign-in into an existing account that has a password but an UNVERIFIED email:
    the Google user is the proven owner of the address, so the unproven password and every
    session of that account are discarded (see claim_unverified_account in server.py).
  * Existing students are NOT locked out: password sign-in works without verification.
    Verification gates privileges (admin) and account linking, not learning.

Flow
----
1. Registration (and POST /api/auth/email/resend) emails
   GET {base}/verify-email#token=<token>. The token is in the URL *fragment*, so it never
   reaches a server or proxy log. The page posts it to POST /api/auth/email/verify.
2. The token is 256 bits (secrets.token_urlsafe(32)); only its SHA-256 is stored; single use;
   valid EMAIL_VERIFICATION_TTL_HOURS (default 48); a new request cancels earlier links.
3. A token proves one address: if the account's email no longer matches, it is refused.

Never log tokens, token hashes or full email addresses.
"""
from __future__ import annotations

import hashlib
import html
import json
import logging
import os
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

import rate_limit
from email_delivery import EmailMessage, EmailNotConfigured, get_email_sender

log = logging.getLogger("vocabist.email_verification")

INVALID_LINK_MESSAGE = "This verification link is invalid or has expired. Request a new one in the app."


def email_is_verified(user: Optional[Dict[str, Any]]) -> bool:
    """True when this account's email address has been proven to belong to its owner."""
    if not user:
        return False
    if user.get("email_verified") is True:
        return True
    # Accounts created by Google sign-in carry no password: Google verified the address.
    return not user.get("password_hash")


def ttl_hours() -> int:
    try:
        return max(1, min(168, int(os.environ.get("EMAIL_VERIFICATION_TTL_HOURS", "48"))))
    except ValueError:
        return 48


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _as_aware(v: Any) -> Optional[datetime]:
    if isinstance(v, str):
        try:
            v = datetime.fromisoformat(v.replace("Z", "+00:00"))
        except ValueError:
            return None
    if isinstance(v, datetime):
        return v if v.tzinfo else v.replace(tzinfo=timezone.utc)
    return None


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def verification_email(to: str, link: str, hours: int) -> EmailMessage:
    text = (
        "Welcome to Vocabist. Please confirm that this is your email address.\n\n"
        f"Open this link (valid for {hours} hours):\n{link}\n\n"
        "If you didn't create a Vocabist account, ignore this email.\n"
    )
    safe = html.escape(link, quote=True)
    body = f"""<!doctype html><html><body style="font-family:Arial,sans-serif;color:#1A1A18;background:#FDFDFB;padding:24px">
<h2 style="margin:0 0 12px">Confirm your email</h2>
<p>Welcome to Vocabist. Please confirm that this is your email address.</p>
<p><a href="{safe}" style="display:inline-block;background:#4A7C59;color:#ffffff;padding:12px 20px;border-radius:10px;text-decoration:none;font-weight:bold">Confirm email</a></p>
<p style="color:#73736E;font-size:14px">This link works once and expires in {hours} hours.<br>If you didn't create a Vocabist account, ignore this email.</p>
</body></html>"""
    return EmailMessage(to=to, subject="Confirm your Vocabist email", text=text, html=body)


async def issue_verification(repo: Any, user: Dict[str, Any], base_url: str) -> str:
    """Create a token and email it. Outcome label for the log, never the token:
    already_verified | sent | not_configured | send_failed | store_unavailable."""
    if email_is_verified(user):
        return "already_verified"
    now = _now()
    token = secrets.token_urlsafe(32)
    hours = ttl_hours()
    try:
        await repo.invalidate_email_verifications(user["user_id"], now)
        await repo.create_email_verification({
            "token_hash": token_hash(token), "user_id": user["user_id"], "email": user["email"],
            "created_at": now, "expires_at": now + timedelta(hours=hours), "used_at": None,
        })
    except Exception as e:     # migration 023 not applied, or the database is down
        log.warning(json.dumps({"event": "verification_store_unavailable", "error": type(e).__name__}))
        return "store_unavailable"
    try:
        await get_email_sender().send(verification_email(user["email"], f"{base_url}/verify-email#token={token}", hours))
    except EmailNotConfigured:
        return "not_configured"
    except Exception:
        return "send_failed"
    return "sent"


async def issue_in_background(get_repo: Callable[[], Any], user: Dict[str, Any], base_url: str) -> None:
    try:
        outcome = await issue_verification(get_repo(), user, base_url)
    except Exception as e:
        outcome = f"error:{type(e).__name__}"
    log.info(json.dumps({"event": "email_verification_request", "outcome": outcome}))


async def confirm(repo: Any, token: str) -> Dict[str, Any]:
    """Consume the token and mark the address verified. Raises 400 for any invalid token."""
    now = _now()
    try:
        doc = await repo.consume_email_verification(token_hash(token), now)
    except NotImplementedError:
        doc = None
    if not doc:
        raise HTTPException(status_code=400, detail=INVALID_LINK_MESSAGE)
    user = await repo.get_user_by_id(doc["user_id"])
    if not user or (user.get("email") or "").lower() != (doc.get("email") or "").lower():
        raise HTTPException(status_code=400, detail=INVALID_LINK_MESSAGE)
    await repo.update_user(user["user_id"], {"email_verified": True, "email_verified_at": now})
    try:
        await repo.log_event(user["user_id"], "email_verified", {})
    except Exception:
        pass
    return user


class VerifyBody(BaseModel):
    token: str = Field(min_length=1, max_length=512)


def build_email_verification_router(get_repo: Callable[[], Any], get_current_user: Callable) -> APIRouter:
    router = APIRouter()

    @router.post("/api/auth/email/resend")
    async def resend(request: Request, background: BackgroundTasks, user: dict = Depends(get_current_user)):
        if email_is_verified(user):
            return {"ok": True, "verified": True}
        await rate_limit.consume(get_repo(), "verify_resend_user", user["user_id"])
        from password_reset import public_base_url
        background.add_task(issue_in_background, get_repo, user, public_base_url(request))
        return {"ok": True, "verified": False,
                "message": "If your address is valid, a confirmation email is on its way."}

    @router.post("/api/auth/email/verify")
    async def verify(body: VerifyBody, request: Request):
        await rate_limit.consume(get_repo(), "verify_ip", rate_limit.client_ip(request))
        await confirm(get_repo(), body.token)
        return {"ok": True, "verified": True}

    @router.get("/verify-email", include_in_schema=False)
    async def verify_page():
        nonce = secrets.token_urlsafe(16)
        return HTMLResponse(
            VERIFY_PAGE.replace("{{NONCE}}", nonce),
            headers={
                "Cache-Control": "no-store", "Referrer-Policy": "no-referrer",
                "X-Frame-Options": "DENY", "X-Content-Type-Options": "nosniff",
                "Content-Security-Policy": (
                    f"default-src 'none'; script-src 'nonce-{nonce}'; style-src 'nonce-{nonce}'; "
                    "connect-src 'self'; form-action 'none'; base-uri 'none'; frame-ancestors 'none'"),
            },
        )

    return router


VERIFY_PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex">
<title>Confirm your Vocabist email</title>
<style nonce="{{NONCE}}">
body{margin:0;font-family:system-ui,-apple-system,Roboto,Arial,sans-serif;background:#FDFDFB;color:#1A1A18}
main{max-width:420px;margin:0 auto;padding:40px 24px}h1{font-size:26px;margin:0 0 8px}p{color:#73736E;line-height:1.5}
.err{color:#B54D4D}.ok{color:#3E7B51}
</style></head><body><main>
<h1>Confirm your email</h1>
<p id="msg" role="status">Checking your link...</p>
</main>
<script nonce="{{NONCE}}">
(function(){
  var m=/(?:^|[#&])token=([^&]+)/.exec(location.hash||'');
  var token=m?decodeURIComponent(m[1]):'';
  try{history.replaceState(null,'',location.pathname);}catch(e){}
  var msg=document.getElementById('msg');
  if(!token){msg.className='err';msg.textContent='This link is incomplete. Open the newest email again.';return;}
  fetch('/api/auth/email/verify',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({token:token})})
    .then(function(r){return r.json().then(function(j){return {ok:r.ok,j:j};},function(){return {ok:r.ok,j:{}};});})
    .then(function(x){
      if(x.ok){msg.className='ok';msg.textContent='Your email is confirmed. You can return to Vocabist.';return;}
      var d=x.j&&x.j.detail;msg.className='err';msg.textContent=typeof d==='string'?d:'Could not confirm this link.';
    },function(){msg.className='err';msg.textContent='No connection. Try the link again.';});
})();
</script></body></html>
"""
