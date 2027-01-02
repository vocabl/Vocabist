"""Password reset for email accounts (database-backed, no JWT, no Supabase Auth).

Flow
----
1. POST /api/auth/password-reset/request {email}
   Always answers 200 with the same body, whether or not the address is
   registered. The lookup, token creation and email run in a background task, so
   the response time does not depend on the account either.
2. The email links to GET /reset-password#token=<token> on this API. The token is
   in the URL *fragment*, which browsers never send to a server, so it cannot
   appear in Render or proxy request logs. That page opens the app
   (vocabist://reset-password?token=...) or lets the user set the password there.
3. POST /api/auth/password-reset/validate {token} -> {"valid": bool}
4. POST /api/auth/password-reset/confirm {token, new_password}
   Consumes the token atomically (single use), sets the new bcrypt hash, signs out
   every session of that user, and cancels any other outstanding reset links.

Tokens: secrets.token_urlsafe(32) (256 bits). Only SHA-256(token) is stored.
Lifetime: PASSWORD_RESET_TTL_MINUTES (default 30). A new request cancels earlier
unused links for that user.

Rate limits are in-process (the API runs as one uvicorn process). They reset on
restart and would need a shared store if the service is ever scaled out.

Never log tokens, token hashes, passwords or full email addresses.
"""
from __future__ import annotations

import hashlib
import html
import json
import logging
import math
import os
import secrets
import time
from collections import deque
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Deque, Dict, Optional

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, EmailStr, Field, field_validator

from email_delivery import EmailMessage, EmailNotConfigured, get_email_sender
from passwords import check_password_length, hash_password_async

log = logging.getLogger("vocabist.password_reset")

GENERIC_REQUEST_MESSAGE = (
    "If an account exists for that email, we've sent instructions to reset the password."
)
INVALID_TOKEN_MESSAGE = "This reset link is invalid or has expired. Request a new one."
APP_RESET_URL = "vocabist://reset-password"


def ttl_minutes() -> int:
    try:
        return max(5, min(120, int(os.environ.get("PASSWORD_RESET_TTL_MINUTES", "30"))))
    except ValueError:
        return 30


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def as_aware(dt: Any) -> Optional[datetime]:
    if dt is None:
        return None
    if isinstance(dt, str):
        try:
            dt = datetime.fromisoformat(dt.replace("Z", "+00:00"))
        except ValueError:
            return None
    if isinstance(dt, datetime) and dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt if isinstance(dt, datetime) else None


def new_token() -> str:
    return secrets.token_urlsafe(32)


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _key(value: str) -> str:
    """Rate-limit key: a hash, so limiter memory holds no addresses."""
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:32]


# ---------------------------------------------------------------------------
# rate limiting
# ---------------------------------------------------------------------------


class SlidingWindowLimiter:
    """At most `limit` hits per `window_s` seconds per key."""

    def __init__(self, limit: int, window_s: float, clock: Callable[[], float] = time.monotonic):
        self.limit = limit
        self.window_s = window_s
        self.clock = clock
        self._hits: Dict[str, Deque[float]] = {}

    def hit(self, key: str) -> Optional[int]:
        """Record a hit. Returns None if allowed, else seconds until the next allowed hit."""
        now = self.clock()
        q = self._hits.setdefault(key, deque())
        while q and now - q[0] >= self.window_s:
            q.popleft()
        if len(q) >= self.limit:
            return max(1, math.ceil(self.window_s - (now - q[0])))
        q.append(now)
        if len(self._hits) > 50_000:  # bound memory under abuse
            for k in [k for k, v in self._hits.items() if not v or now - v[-1] >= self.window_s]:
                self._hits.pop(k, None)
        return None

    def peek(self, key: str) -> Optional[int]:
        """Like hit() without recording: seconds until allowed, or None."""
        now = self.clock()
        q = self._hits.get(key)
        while q and now - q[0] >= self.window_s:
            q.popleft()
        if q and len(q) >= self.limit:
            return max(1, math.ceil(self.window_s - (now - q[0])))
        return None

    def reset(self) -> None:
        self._hits.clear()


LIMITS = {
    # Requests: per address (whether or not registered) and per client IP.
    "request_email": SlidingWindowLimiter(3, 30 * 60),
    "request_ip": SlidingWindowLimiter(10, 60 * 60),
    # Token checks and completions: per client IP (guessing a 256-bit token is
    # infeasible anyway; this bounds load and noise).
    "validate_ip": SlidingWindowLimiter(30, 15 * 60),
    "confirm_ip": SlidingWindowLimiter(10, 15 * 60),
    # Failed sign-ins (server.login): per address and per client IP. Only failures
    # count, so a student who signs in correctly is never slowed down.
    "login_fail_email": SlidingWindowLimiter(10, 15 * 60),
    "login_fail_ip": SlidingWindowLimiter(50, 15 * 60),
}


def reset_rate_limits() -> None:
    for limiter in LIMITS.values():
        limiter.reset()
    import rate_limit
    rate_limit.reset_local()


def _enforce(name: str, key: str) -> None:
    retry = LIMITS[name].hit(_key(key))
    if retry is not None:
        minutes = max(1, math.ceil(retry / 60))
        raise HTTPException(
            status_code=429,
            detail=f"Too many attempts. Try again in {minutes} minute{'s' if minutes != 1 else ''}.",
            headers={"Retry-After": str(retry)},
        )


def client_ip(request: Request) -> str:
    import rate_limit
    return rate_limit.client_ip(request)


# ---------------------------------------------------------------------------
# request bodies
# ---------------------------------------------------------------------------


class ResetRequestBody(BaseModel):
    email: EmailStr


class ResetValidateBody(BaseModel):
    token: str = Field(min_length=1, max_length=512)


class ResetConfirmBody(BaseModel):
    token: str = Field(min_length=1, max_length=512)
    new_password: str = Field(min_length=6)

    @field_validator("new_password")
    @classmethod
    def _password_bytes(cls, v: str) -> str:
        return check_password_length(v)


# ---------------------------------------------------------------------------
# email content
# ---------------------------------------------------------------------------


def public_base_url(request: Optional[Request]) -> str:
    for name in ("PASSWORD_RESET_URL_BASE", "PUBLIC_API_URL"):
        v = (os.environ.get(name) or "").strip().rstrip("/")
        if v:
            return v[:-4] if v.endswith("/api") else v
    if request is not None:
        return str(request.base_url).rstrip("/")
    return ""


def reset_email(to: str, link: str, minutes: int) -> EmailMessage:
    text = (
        "Someone asked to reset the password for your Vocabist account.\n\n"
        f"Open this link on your phone to choose a new password (valid for {minutes} minutes):\n"
        f"{link}\n\n"
        "If you didn't ask for this, ignore this email. Your password stays the same.\n"
    )
    safe = html.escape(link, quote=True)
    body = f"""<!doctype html><html><body style="font-family:Arial,sans-serif;color:#1A1A18;background:#FDFDFB;padding:24px">
<h2 style="margin:0 0 12px">Reset your Vocabist password</h2>
<p>Someone asked to reset the password for your Vocabist account.</p>
<p><a href="{safe}" style="display:inline-block;background:#4A7C59;color:#ffffff;padding:12px 20px;border-radius:10px;text-decoration:none;font-weight:bold">Choose a new password</a></p>
<p style="color:#73736E;font-size:14px">This link works once and expires in {minutes} minutes.<br>If you didn't ask for this, ignore this email. Your password stays the same.</p>
</body></html>"""
    return EmailMessage(to=to, subject="Reset your Vocabist password", text=text, html=body)


def google_account_email(to: str) -> EmailMessage:
    text = (
        "Someone asked to reset the password for your Vocabist account.\n\n"
        "Your account signs in with Google, so it has no Vocabist password. Open the app and "
        "choose \"Continue with Google\".\n\n"
        "If you didn't ask for this, you can ignore this email.\n"
    )
    body = """<!doctype html><html><body style="font-family:Arial,sans-serif;color:#1A1A18;background:#FDFDFB;padding:24px">
<h2 style="margin:0 0 12px">Your Vocabist account uses Google</h2>
<p>Someone asked to reset the password for your Vocabist account. Your account signs in with Google, so it has no Vocabist password.</p>
<p>Open the app and choose <b>Continue with Google</b>.</p>
<p style="color:#73736E;font-size:14px">If you didn't ask for this, you can ignore this email.</p>
</body></html>"""
    return EmailMessage(to=to, subject="Signing in to Vocabist", text=text, html=body)


# ---------------------------------------------------------------------------
# core operations (repo is the app's DatabaseRepository)
# ---------------------------------------------------------------------------


async def create_reset_link(repo: Any, user_id: str, base_url: str) -> tuple:
    """A new single-use reset link for one account (only its hash is stored), and its lifetime
    in minutes. Earlier unused links of the account stop working. Used by the email flow and by
    the operator tool (tools/admin_account.py), which shows the link once to the operator."""
    now = now_utc()
    token = new_token()
    minutes = ttl_minutes()
    # Only the newest link works: cancel earlier unused ones first.
    await repo.invalidate_password_resets(user_id, now)
    await repo.create_password_reset({
        "token_hash": token_hash(token),
        "user_id": user_id,
        "created_at": now,
        "expires_at": now + timedelta(minutes=minutes),
        "used_at": None,
    })
    return f"{base_url}/reset-password#token={token}", minutes


async def issue_reset(repo: Any, email: str, base_url: str) -> str:
    """Create a token and send the email if the account is eligible.

    Returns an outcome label for the log: no_account | google_account | sent |
    not_configured | send_failed. Never the token.
    """
    user = await repo.get_user_by_email(email)
    if not user:
        return "no_account"
    sender = get_email_sender()
    if not user.get("password_hash"):
        try:
            await sender.send(google_account_email(user["email"]))
            return "google_account"
        except EmailNotConfigured:
            return "not_configured"
        except Exception:
            return "send_failed"
    link, minutes = await create_reset_link(repo, user["user_id"], base_url)
    try:
        await sender.send(reset_email(user["email"], link, minutes))
    except EmailNotConfigured:
        return "not_configured"
    except Exception:
        return "send_failed"
    try:
        await repo.log_event(user["user_id"], "password_reset_requested", {})
    except Exception:
        pass
    return "sent"


async def token_is_valid(repo: Any, token: str) -> bool:
    doc = await repo.get_password_reset(token_hash(token))
    if not doc or doc.get("used_at"):
        return False
    expires = as_aware(doc.get("expires_at"))
    return bool(expires and expires > now_utc())


async def complete_reset(repo: Any, token: str, new_password: str) -> str:
    """Consume the token, set the password, end all sessions. Returns the user_id.

    Raises HTTPException(400) for an unknown, used or expired token.
    """
    now = now_utc()
    doc = await repo.consume_password_reset(token_hash(token), now)
    if not doc:
        raise HTTPException(status_code=400, detail=INVALID_TOKEN_MESSAGE)
    user_id = doc["user_id"]
    user = await repo.get_user_by_id(user_id)
    if not user:
        raise HTTPException(status_code=400, detail=INVALID_TOKEN_MESSAGE)
    await repo.update_user(user_id, {
        "password_hash": await hash_password_async(new_password),
        "email_verified": True,
        "email_verified_at": now,
    })
    # Whoever had the old password may hold a session: sign out everywhere.
    await repo.delete_user_sessions(user_id)
    try:   # Admin 2.0 D-09: step-up grants end with the sessions (ON DELETE CASCADE in PostgreSQL)
        import admin_store
        await admin_store.store_for(repo).delete_user_grants(user_id)
    except Exception:  # noqa: BLE001
        pass
    await repo.invalidate_password_resets(user_id, now)
    try:
        await repo.log_event(user_id, "password_reset_completed", {})
    except Exception:
        pass
    return user_id


# ---------------------------------------------------------------------------
# router
# ---------------------------------------------------------------------------


def build_password_reset_router(get_repo: Callable[[], Any]) -> APIRouter:
    router = APIRouter()

    async def _issue_in_background(email: str, base_url: str) -> None:
        try:
            outcome = await issue_reset(get_repo(), email, base_url)
        except Exception as e:
            outcome = f"error:{type(e).__name__}"
        log.info(json.dumps({"event": "password_reset_request", "outcome": outcome}))

    @router.post("/api/auth/password-reset/request")
    async def request_reset(body: ResetRequestBody, request: Request, background: BackgroundTasks):
        email = body.email.lower().strip()
        _enforce("request_ip", client_ip(request))
        _enforce("request_email", email)
        background.add_task(_issue_in_background, email, public_base_url(request))
        return {"ok": True, "message": GENERIC_REQUEST_MESSAGE}

    @router.post("/api/auth/password-reset/validate")
    async def validate_reset(body: ResetValidateBody, request: Request):
        _enforce("validate_ip", client_ip(request))
        return {"valid": await token_is_valid(get_repo(), body.token)}

    @router.post("/api/auth/password-reset/confirm")
    async def confirm_reset(body: ResetConfirmBody, request: Request):
        _enforce("confirm_ip", client_ip(request))
        await complete_reset(get_repo(), body.token, body.new_password)
        log.info(json.dumps({"event": "password_reset_completed"}))
        return {"ok": True}

    @router.get("/reset-password", include_in_schema=False)
    async def reset_page():
        nonce = secrets.token_urlsafe(16)
        return HTMLResponse(
            RESET_PAGE.replace("{{NONCE}}", nonce).replace("{{APP_URL}}", APP_RESET_URL),
            headers={
                "Cache-Control": "no-store",
                "Referrer-Policy": "no-referrer",
                "X-Frame-Options": "DENY",
                "X-Content-Type-Options": "nosniff",
                "Content-Security-Policy": (
                    f"default-src 'none'; script-src 'nonce-{nonce}'; style-src 'nonce-{nonce}'; "
                    "connect-src 'self'; form-action 'none'; base-uri 'none'; frame-ancestors 'none'"
                ),
            },
        )

    return router


# Landing page for the emailed link. The token lives in the fragment (never sent
# to the server); the script removes it from the address bar right away.
RESET_PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex">
<title>Reset your Vocabist password</title>
<style nonce="{{NONCE}}">
body{margin:0;font-family:system-ui,-apple-system,Roboto,Arial,sans-serif;background:#FDFDFB;color:#1A1A18}
main{max-width:420px;margin:0 auto;padding:40px 24px}
h1{font-size:26px;margin:0 0 8px}p{color:#73736E;line-height:1.5}
a.btn,button{display:block;width:100%;box-sizing:border-box;text-align:center;border:0;border-radius:12px;padding:14px;font-size:16px;font-weight:600;text-decoration:none;cursor:pointer}
a.btn{background:#4A7C59;color:#fff;margin:20px 0 8px}
button{background:#E7F0E9;color:#294A34;margin-top:16px}
label{display:block;font-size:13px;color:#3D3D3A;margin:16px 0 6px}
input{width:100%;box-sizing:border-box;padding:12px;border:1px solid #D6D6D2;border-radius:10px;font-size:16px}
.err{color:#B54D4D}.ok{color:#3E7B51}.hide{display:none}
</style></head><body><main>
<h1>Reset your password</h1>
<div id="noToken" class="hide"><p class="err">This link is incomplete. Open the newest reset email again, or request a new link in the app.</p></div>
<div id="withToken" class="hide">
<p>Open Vocabist on this phone to choose a new password.</p>
<a id="open" class="btn" href="#">Open in the Vocabist app</a>
<p>Or set it here:</p>
<form id="f">
<label for="p1">New password</label><input id="p1" type="password" autocomplete="new-password" minlength="6" required>
<label for="p2">Confirm new password</label><input id="p2" type="password" autocomplete="new-password" minlength="6" required>
<p id="msg" role="status"></p>
<button id="go" type="submit">Set new password</button>
</form></div>
<div id="done" class="hide"><p class="ok">Your password has been updated. Open Vocabist and log in with your new password.</p></div>
</main>
<script nonce="{{NONCE}}">
(function(){
  var m=/(?:^|[#&])token=([^&]+)/.exec(location.hash||'');
  var token=m?decodeURIComponent(m[1]):'';
  try{history.replaceState(null,'',location.pathname);}catch(e){}
  function show(id){['noToken','withToken','done'].forEach(function(x){document.getElementById(x).className=x===id?'':'hide';});}
  if(!token){show('noToken');return;}
  show('withToken');
  document.getElementById('open').href='{{APP_URL}}?token='+encodeURIComponent(token);
  var msg=document.getElementById('msg');
  document.getElementById('f').addEventListener('submit',function(ev){
    ev.preventDefault();
    var a=document.getElementById('p1').value,b=document.getElementById('p2').value;
    if(a.length<6){msg.className='err';msg.textContent='Use at least 6 characters.';return;}
    if(a!==b){msg.className='err';msg.textContent='The passwords do not match.';return;}
    var btn=document.getElementById('go');btn.disabled=true;msg.className='';msg.textContent='Saving...';
    fetch('/api/auth/password-reset/confirm',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({token:token,new_password:a})})
      .then(function(r){return r.json().then(function(j){return {ok:r.ok,j:j};},function(){return {ok:r.ok,j:{}};});})
      .then(function(x){
        if(x.ok){token='';show('done');return;}
        var d=x.j&&x.j.detail;msg.className='err';
        msg.textContent=typeof d==='string'?d:(Array.isArray(d)&&d[0]&&d[0].msg)||'Could not update the password.';
        btn.disabled=false;
      },function(){msg.className='err';msg.textContent='No connection. Try again.';btn.disabled=false;});
  });
})();
</script></body></html>
"""
