"""Which external providers are configured, and what the app can do without them.

Only the presence of settings is inspected: no value, prefix, length or hash of a secret
is ever returned. Nothing here calls a provider, so the answer says "configured", not
"working"; the admin AI screen's model ping checks that a configured model answers.

admin_readiness()      -> GET /api/admin/providers/readiness (administrators)
learner_capabilities() -> GET /api/capabilities (signed-in learners; booleans only)
"""
from __future__ import annotations

import importlib.util
import os
import shutil
from typing import Any, Dict, List


def _set(name: str) -> bool:
    return bool((os.environ.get(name) or "").strip())


def _missing(*names: str) -> List[str]:
    return [n for n in names if not _set(n)]


def _riva_client_installed() -> bool:
    try:
        return importlib.util.find_spec("riva.client") is not None
    except (ImportError, ValueError):
        return False


def _ffmpeg() -> bool:
    return shutil.which("ffmpeg") is not None


def _email_missing() -> List[str]:
    out = []
    if (os.environ.get("EMAIL_PROVIDER") or "").strip().lower() != "resend":
        out.append("EMAIL_PROVIDER")
    return out + _missing("RESEND_API_KEY", "EMAIL_FROM")


def admin_readiness() -> Dict[str, Any]:
    nvidia = _missing("NVIDIA_API_KEY")
    riva_pkg = _riva_client_installed()
    azure = _missing("AZURE_SPEECH_KEY", "AZURE_SPEECH_REGION")
    ff = _ffmpeg()
    rc = _missing("REVENUECAT_SECRET_API_KEY")
    rc_hook = _missing("REVENUECAT_WEBHOOK_AUTH")
    email = _email_missing()
    google = _missing("GOOGLE_OAUTH_CLIENT_IDS")
    admins = _missing("ADMIN_EMAILS")

    def item(pid, label, missing, affects, without, extra=None):
        return {"id": pid, "label": label, "configured": not missing and not (extra or []),
                "missing": missing, "requirements": extra or [], "affects": affects, "without_it": without}

    providers = [
        item("nvidia", "NVIDIA API (AI models)", nvidia,
             ["AI Coach", "AI sentence and reply feedback", "translation", "semantic search",
              "Learn From Anything (photo)", "admin content generation"],
             "Verified checks only for sentences and replies, rule-based learning path copy, text search, "
             "no translation, no AI Coach. Every other learning feature works."),
        item("nvidia_tts", "NVIDIA Riva speech synthesis (generated audio)", nvidia,
             ["generated pronunciation audio"],
             "Dictionary audio where it exists, otherwise the device's own speech voice.",
             extra=[] if riva_pkg else ["the nvidia-riva-client Python package"]),
        item("azure_speech", "Azure AI Speech (pronunciation assessment)", azure,
             ["pronunciation scores in Speaking Studio and scenario spoken replies"],
             "Speaking Studio still offers listen-and-repeat with model audio. No recording is made and "
             "no score is shown.",
             extra=[] if ff else ["ffmpeg on the server (converts recordings to WAV)"]),
        item("revenuecat", "RevenueCat (purchases)", rc,
             ["verifying Pro purchases"],
             "Purchases cannot be verified. Administrator grants still give Pro access."),
        item("revenuecat_webhook", "RevenueCat webhook", rc + rc_hook,
             ["automatic renewal and cancellation updates"],
             "Entitlements update only when the app asks the server to check a purchase."),
        item("email", "Email delivery (Resend)", email,
             ["password reset emails"],
             "Reset emails are not sent; the server logs that sending is disabled (no content)."),
        item("google_oauth", "Google sign-in", google,
             ["Sign in with Google"],
             "Email and password sign-in works."),
        item("admin_allowlist", "Administrator allowlist", admins,
             ["admin screens"],
             "No one can use the admin screens."),
    ]
    # Admin 2.0 (SEC-04, SEC-12, D-08): role assignment, ADMIN_USER_IDS and CORS, as counts and problems only
    import admin_rbac
    diag = admin_rbac.diagnostics()
    providers.append(item(
        "admin_roles", "Administrator roles (ADMIN_ROLES, ADMIN_USER_IDS)",
        [] if diag["roles_configured"] else ["ADMIN_ROLES"],
        ["every admin permission"],
        "Roles fail closed: without a valid ADMIN_ROLES entry an administrator can sign in but holds no permission.",
        extra=[p for p in diag["problems"] if "CORS" not in p]))
    providers.append(item(
        "cors_origins", "Explicit CORS origins (CORS_ORIGINS)",
        [] if os.environ.get("CORS_ORIGINS", "*").strip() not in ("", "*") else ["CORS_ORIGINS"],
        ["browser access to the API"],
        "Every origin may call the API from a browser. Sessions are Bearer tokens, so this is a hardening gap, not a bypass."))
    return {"providers": providers, "admin": diag,
            "summary": {"configured": sum(p["configured"] for p in providers), "total": len(providers)},
            "note": "Shows which settings are present, never their values. A configured provider can still "
                    "fail; use the model ping on the AI screen to test NVIDIA models."}


def learner_capabilities() -> Dict[str, bool]:
    """What the app should offer. False means the app shows an honest 'not available' state
    and the fallback; it never hides the feature's entry point."""
    nvidia = _set("NVIDIA_API_KEY")
    return {
        "ai_coach": nvidia,
        "ai_feedback": nvidia,
        "translation": nvidia,
        "generated_audio": nvidia and _riva_client_installed(),
        # Same rule as GET /speaking/status. Android recordings also need ffmpeg on the server;
        # the admin readiness view lists that requirement separately.
        "speaking_assessment": not _missing("AZURE_SPEECH_KEY", "AZURE_SPEECH_REGION"),
        "semantic_search": nvidia,
        "visual_capture_ai": nvidia,
        "purchases": _set("REVENUECAT_SECRET_API_KEY"),
        "google_sign_in": _set("GOOGLE_OAUTH_CLIENT_IDS"),
        "password_reset_email": not _email_missing(),
    }
