"""Operator tool: diagnose an account that cannot sign in, and issue a one-time reset link.

Run by the owner (or an operator the owner trusts) on their own machine, with the API's
database settings in the environment (DB_BACKEND, SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY).
It is never run by the API or by CI against production.

    python tools/admin_account.py diagnose someone@example.com
    python tools/admin_account.py reset-link someone@example.com --confirm someone@example.com \\
        --base-url https://api.example.com

What it never does:

- print or log a password, a password hash, a session token or a reset token's hash;
- set a password itself, create an account, or change a role. Administrator access is
  decided only by the server's ADMIN_EMAILS / ADMIN_USER_IDS settings (admin_routes.py),
  which are changed in the hosting dashboard, not here.

`reset-link` creates a normal single-use reset link (same table, 30-minute default lifetime,
only its hash stored, earlier links cancelled, every session signed out when it is used) and
prints it once to this terminal: the operator's terminal is the owner-controlled channel when
email delivery is not configured. It records an `account_recovery_link_issued` event for the
account (no link, token or credential in it).

To check administrator status, export the values of ADMIN_EMAILS and ADMIN_USER_IDS from the
hosting dashboard into the same shell before `diagnose`; they are read, not printed.
"""
from __future__ import annotations

import argparse
import asyncio
import os
import sys
from typing import Any, Dict, List, Optional

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))


def describe(email: str, matches: List[Dict[str, Any]], exact: Optional[Dict[str, Any]],
             active_sessions: Optional[int], env: Dict[str, str]) -> Dict[str, Any]:
    """The diagnosis, as plain facts. No secret value is ever part of it."""
    from passwords import _BCRYPT_HASH
    want = email.strip().lower()
    admin_emails = {e.strip().lower() for e in (env.get("ADMIN_EMAILS") or "").split(",") if e.strip()}
    admin_ids = {e.strip() for e in (env.get("ADMIN_USER_IDS") or "").split(",") if e.strip()}
    out: Dict[str, Any] = {
        "email_checked": want,
        "accounts_found_ignoring_case": len(matches),
        "exact_lowercase_match": exact is not None,
        "admin_env_supplied": bool(admin_emails),
        "email_in_ADMIN_EMAILS": (want in admin_emails) if admin_emails else None,
        "ADMIN_USER_IDS_set": bool(admin_ids),
        "accounts": [],
        "findings": [],
    }
    for u in matches:
        h = u.get("password_hash")
        info = {
            "user_id": u.get("user_id"),
            "stored_email_differs_from_lowercase": (u.get("email") or "") != want,
            "has_password": bool(h),
            "password_hash_format_ok": bool(h) and isinstance(h, str) and bool(_BCRYPT_HASH.match(h)),
            "google_only": not h,
            "tier": u.get("tier"),
            "created_at": str(u.get("created_at") or ""),
            "user_id_in_ADMIN_USER_IDS": (u.get("user_id") in admin_ids) if admin_ids else None,
        }
        out["accounts"].append(info)
    f = out["findings"]
    if not matches:
        f.append("No account uses this email: it was never registered in this database, was deleted, or "
                 "belongs to another environment. A listed ADMIN_EMAILS address without ADMIN_USER_IDS could be "
                 "registered by anyone: set ADMIN_USER_IDS before re-creating it.")
    if len(matches) > 1:
        f.append("Several accounts differ only in case or spaces; sign-in cannot choose. Decide which one to keep.")
    for a in out["accounts"]:
        if a["google_only"]:
            f.append(f"{a['user_id']}: no password (created with Google). Email sign-in always fails; use Google, "
                     "or issue a reset link to add a password.")
        elif not a["password_hash_format_ok"]:
            f.append(f"{a['user_id']}: the stored password hash is not a bcrypt hash this server accepts "
                     "(changed by a migration or by hand). Issue a reset link.")
        if a["stored_email_differs_from_lowercase"]:
            f.append(f"{a['user_id']}: stored email differs in case or spaces; sign-in now matches it ignoring case "
                     "(Phase 9), older servers did not.")
        if admin_emails and want not in admin_emails:
            f.append("The email is not in ADMIN_EMAILS: sign-in works but the admin screens answer 403.")
        if admin_ids and a["user_id_in_ADMIN_USER_IDS"] is False:
            f.append(f"{a['user_id']} is not in ADMIN_USER_IDS: the admin screens answer 403.")
    if active_sessions is not None:
        out["active_sessions"] = active_sessions
    if not f:
        f.append("The account looks valid: the password being typed is most likely not the stored one. "
                 "Also check for 429 'Too many sign-in attempts' (10 failures in 15 minutes per address).")
    return out


async def _active_sessions(repo: Any, user_id: str) -> Optional[int]:
    try:
        sb = await repo._client()
        from datetime import datetime, timezone
        r = await sb.table("user_sessions").select("user_id", count="exact").eq("user_id", user_id).gt(
            "expires_at", datetime.now(timezone.utc).isoformat()).limit(1).execute()
        return r.count or 0
    except Exception:
        return None


async def diagnose(email: str) -> int:
    from db import get_db
    repo = get_db()
    finder = getattr(repo, "find_users_by_email_ci", None)
    matches = await finder(email) if finder else [u for u in [await repo.get_user_by_email(email.strip().lower())] if u]
    exact = await repo.get_user_by_email(email.strip().lower())
    sessions = await _active_sessions(repo, matches[0]["user_id"]) if len(matches) == 1 else None
    report = describe(email, matches, exact, sessions, dict(os.environ))
    for k, v in report.items():
        if k in ("accounts", "findings"):
            continue
        print(f"{k}: {v}")
    for a in report["accounts"]:
        print("account: " + ", ".join(f"{k}={v}" for k, v in a.items()))
    for line in report["findings"]:
        print(f"finding: {line}")
    return 0


async def reset_link(email: str, confirm: str, base_url: str) -> int:
    import password_reset as pr
    from db import get_db
    if email.strip().lower() != confirm.strip().lower():
        print("refusing: --confirm must repeat the same email")
        return 2
    if not base_url.startswith("https://") and "localhost" not in base_url and "127.0.0.1" not in base_url:
        print("refusing: --base-url must be the API's https address")
        return 2
    repo = get_db()
    user = await repo.get_user_by_email(email.strip().lower())
    if not user:
        print("refusing: no account uses this email (run diagnose)")
        return 3
    link, minutes = await pr.create_reset_link(repo, user["user_id"], base_url.rstrip("/"))
    try:
        await repo.log_event(user["user_id"], "account_recovery_link_issued", {"via": "operator_tool"})
    except Exception:
        pass
    print(f"Reset link for account {user['user_id']} (valid {minutes} minutes, single use).")
    print("Open it on the account owner's phone or browser. Do not paste it into chat, email or tickets.")
    print(link)
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("diagnose")
    d.add_argument("email")
    r = sub.add_parser("reset-link")
    r.add_argument("email")
    r.add_argument("--confirm", required=True)
    r.add_argument("--base-url", default=os.environ.get("PASSWORD_RESET_URL_BASE") or os.environ.get("PUBLIC_API_URL") or "")
    a = ap.parse_args(argv)
    if a.cmd == "diagnose":
        return asyncio.run(diagnose(a.email))
    return asyncio.run(reset_link(a.email, a.confirm, a.base_url))


if __name__ == "__main__":
    sys.exit(main())
