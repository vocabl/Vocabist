"""Vocabist backend — FastAPI + Repository pattern (MongoDB/Supabase).

Implements Phase 1–3: auth (email/password + native Google ID token), profile /
onboarding, vocabulary engine, word detail + knowledge graph, saved words,
daily mission, adaptive spaced-review practice engine, progress / streak / XP,
entitlements and analytics events.

DB_BACKEND=supabase → SupabaseRepository (supabase-py AsyncClient). This is the only supported value and
it must be set: an unset or legacy value fails at startup (see db/__init__.py).
"""
import asyncio
import base64
import contextvars
import os
import re
import json
import secrets
import hashlib
import time
from urllib.parse import quote
from datetime import datetime, timezone, timedelta, date
from typing import Optional, List, Any, Dict, Literal

import httpx
from contextlib import asynccontextmanager as _asynccontextmanager
from fastapi import FastAPI, APIRouter, BackgroundTasks, HTTPException, Depends, Request, Query, Response, UploadFile, File, Body
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, ConfigDict, EmailStr, Field, PrivateAttr
from pydantic import field_validator
from passwords import hash_password, verify_password, check_password_length, hash_password_async, verify_password_async, dummy_verify_password_async  # noqa: F401  (sync names: used by tests and tools)
from dotenv import load_dotenv

from seed_data import WORDS, TOPICS, EXAMS, ARTICLES
from vocab_schema import normalize_headword
from content_ingest import ingest_word, bulk_ingest
from graph_service import build_word_graph
from reading_tools import extract_candidates, lookup_candidates, normalize_lookup, pick_sense
from db import get_db

ROOT_DIR = os.path.dirname(os.path.abspath(__file__))
load_dotenv(os.path.join(ROOT_DIR, ".env"))

CORS_ORIGINS = os.environ.get("CORS_ORIGINS", "*")
# Public base URL of this API (e.g. the Cloud Run service URL). Used only to build
# absolute audio URLs; when unset, relative /api/... paths are returned.
APP_URL = (os.environ.get("PUBLIC_API_URL") or os.environ.get("APP_URL", "")).rstrip("/")

# ---- entitlements (centralized; do not scatter tier checks) ----
ENTITLEMENTS = {
    "free": {"daily_new_words": 8, "ai_coach_per_day": 3, "locked_exams": ["gre", "gmat"], "unlimited": False},
    "pro": {"daily_new_words": 9999, "ai_coach_per_day": 9999, "locked_exams": [], "unlimited": True},
}


def entitlements_for(tier: str) -> dict:
    return ENTITLEMENTS.get(tier or "free", ENTITLEMENTS["free"])


# Repository singleton — initialized at module load time (synchronous).
# The concrete client (Motor / supabase-py) is created lazily on first use.
repo = get_db()

# Passwords: direct bcrypt, cost 12 (see passwords.py; existing $2b$12$ hashes stay valid).

@_asynccontextmanager
async def _lifespan(_app):
    # Starlette 1.0 removed on_event; FastAPI keeps it only as a deprecated shim.
    await startup()
    # AI generation jobs: resume jobs whose worker lease expired (restart / deploy) and,
    # on shutdown, release this instance's leases so another instance continues at once.
    from ai import jobs as _generation_jobs
    from ai import state_backend as _ai_state
    # H-1: AI settings, budgets, usage, breaker and monitor state live in PostgreSQL (migration 029) when the
    # repository supports it. Unavailable -> AI features fail closed (503); never a fallback to /tmp files.
    _ai_state.configure(repo)
    await _ai_state.startup_probe()
    _generation_jobs.start_background(repo)
    # AI model health monitor: starts only on the one instance that sets AI_MONITOR_SCHEDULER=1
    from ai import deployment as _ai_deployment, monitor as _ai_monitor
    _ai_deployment.enforce()
    _ai_monitor.start_background()
    try:
        yield
    finally:
        await _ai_monitor.stop_background()
        await _generation_jobs.stop_background()


# max_body_size: FastAPI/Starlette enforce it while the body streams in (chunked uploads
# included). Visual capture sends images of up to ~10 MB as JSON; /extract-pdf has its own
# lower limit. body_limit_error() below also refuses early on Content-Length.
app = FastAPI(title="Vocabist API", lifespan=_lifespan, max_body_size=12 * 1024 * 1024)
api = APIRouter(prefix="/api")

# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def make_user_id() -> str:
    return "user_" + secrets.token_hex(6)


def make_token() -> str:
    import session_tokens
    return session_tokens.new_token()


def ensure_aware(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    if isinstance(dt, str):
        try:
            dt = datetime.fromisoformat(dt.replace("Z", "+00:00"))
        except ValueError:
            return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


def public_user(u: dict) -> dict:
    return {
        "user_id": u["user_id"],
        "email": u.get("email"),
        "name": u.get("name"),
        "picture": u.get("picture"),
        "created_at": u.get("created_at"),
        "onboarded": u.get("onboarded", False),
        "tier": u.get("tier", "free"),
    }


_CURRENT_SESSION: "contextvars.ContextVar[Optional[dict]]" = contextvars.ContextVar("vocabist_session", default=None)


async def get_current_user(request: Request) -> dict:
    auth = request.headers.get("Authorization", "")
    if not auth.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Not authenticated")
    import session_tokens
    token = auth[7:].strip()
    # Only the token's SHA-256 is stored; sessions from before that are upgraded on use.
    session = await session_tokens.lookup_session(repo, token)
    if not session:
        raise HTTPException(status_code=401, detail="Invalid session")
    if ensure_aware(session.get("expires_at")) < now_utc():
        raise HTTPException(status_code=401, detail="Session expired")
    user = await repo.get_user_by_id(session["user_id"])
    if not user:
        raise HTTPException(status_code=401, detail="User not found")
    # Grant-based Pro that has passed pro_until reads as free at once (migration 016).
    from entitlements import effective_tier
    user["tier"] = effective_tier(user, now_utc())
    # Admin 2.0: the admin router reads the session (12-hour admin limit, session-bound step-up grants).
    # Only the stored hash, created_at and expires_at are kept; the raw token never leaves this function.
    _admin_session = {k: session.get(k) for k in ("session_token", "created_at", "expires_at", "user_id")}
    try:
        request.state.session = _admin_session
    except AttributeError:
        pass
    _CURRENT_SESSION.set(_admin_session)
    return user


async def create_session(user_id: str) -> str:
    token = make_token()
    import session_tokens
    await repo.create_session({
        "session_token": session_tokens.hash_token(token),   # the raw token is never stored
        "user_id": user_id,
        "created_at": now_utc(),
        "expires_at": now_utc() + timedelta(days=7),
    })
    return token

# ---------------------------------------------------------------------------
# models
# ---------------------------------------------------------------------------


class RegisterBody(BaseModel):
    email: EmailStr
    password: str = Field(min_length=6)
    name: str = Field(min_length=1)

    @field_validator("password")
    @classmethod
    def _password_bytes(cls, v: str) -> str:
        return check_password_length(v)


class LoginBody(BaseModel):
    email: EmailStr
    password: str


class GoogleSignInBody(BaseModel):
    id_token: str = Field(min_length=20, max_length=4096)


class OnboardingBody(BaseModel):
    reason: str
    level: str
    daily_minutes: int
    exam_slug: Optional[str] = None
    exam_date: Optional[str] = None
    target_score: Optional[float] = None
    # Choices from the pre-sign-up onboarding (country, languages, English, goals, ...),
    # validated by preferences.validate_patch. Optional: older apps do not send it.
    preferences: Optional[Dict[str, Any]] = None


class AnswerBody(BaseModel):
    word_id: str
    mode: str
    # Legacy: client-judged result. New clients send `answer` and the server scores it.
    correct: Optional[bool] = None
    answer: Optional[str] = Field(default=None, max_length=500)
    response_time_ms: int = 0
    session_id: Optional[str] = None
    # one id per question attempt; a repeated id is answered from the record, not re-applied
    attempt_id: Optional[str] = None
    # Student's clock (IANA zone, plus getTimezoneOffset() fallback) for the daily new-word limit.
    tz: Optional[str] = Field(default=None, max_length=64)
    tz_offset: Optional[int] = Field(default=None, ge=-840, le=840)
    # Smart Review rating inputs (smart_review.rating_for). Optional; older apps send none.
    hint_used: bool = False
    # Only the learner's own statement can make an answer "easy" (never speed alone);
    # "hard" lets them say a correct answer was a struggle. Ignored on wrong answers.
    self_rating: Optional[Literal["hard", "easy"]] = None
    # Set by the server (never by the client): the published word whose headword the learner
    # chose instead of the right answer, for "often confused" evidence.
    _confused_with: Optional[str] = PrivateAttr(default=None)


class SessionCompleteBody(BaseModel):
    answered: int = 0
    correct: int = 0
    duration_ms: int = 0
    source: str = "mission"
    session_id: Optional[str] = None
    # App's Date.getTimezoneOffset(). Sent by current apps: the streak then uses the
    # student's local day and counts only days with enough real practice.
    tz_offset: Optional[int] = Field(default=None, ge=-840, le=840)
    tz: Optional[str] = Field(default=None, max_length=64)


class AnalyticsBody(BaseModel):
    event: str = Field(min_length=3, max_length=40)
    props: dict = {}


# Telemetry the app may send. Everything else in analytics_events is written by the
# server (answers, plans, completions, XP...) and feeds learning decisions, so a client
# must never be able to add such rows. App-defined events use the "client_" prefix.
CLIENT_ANALYTICS_EVENTS = {"paywall_viewed"}
_CLIENT_EVENT = re.compile(r"^client_[a-z0-9_]{1,33}$")


class ExamGoalBody(BaseModel):
    exam_slug: str
    exam_date: Optional[str] = None
    target_score: Optional[float] = None
    daily_minutes: Optional[int] = None

# ---------------------------------------------------------------------------
# spaced review engine — delegated to the pure adaptive learning engine
# (see backend/adaptive_learning.py). Kept deterministic and explainable.
# ---------------------------------------------------------------------------
from adaptive_learning import calculate_slipping
# Smart Review (FSRS-6): when a word is due and its mastery stage. The scores above
# (mastery, confidence) are still computed by adaptive_learning for display.
import smart_review  # noqa: E402

# ---------------------------------------------------------------------------
# question generation
# ---------------------------------------------------------------------------

from practice_engine import generate_question
from process_state import bounded_put, prune_unlocked, record_hits  # noqa: E402
from practice_recommendations import question_why  # noqa: E402


async def all_words_cache() -> List[dict]:
    return await repo.find_published_words()

# ---------------------------------------------------------------------------
# auth routes
# ---------------------------------------------------------------------------


@api.post("/auth/register")
async def register(body: RegisterBody, request: Request = None, background: BackgroundTasks = None):
    import email_verification as ev
    import rate_limit
    if request is not None:
        await rate_limit.consume(repo, "register_ip", rate_limit.client_ip(request))
        await rate_limit.consume(repo, "register_global", "global")
    existing = await repo.get_user_by_email(body.email.lower())
    if existing:
        raise HTTPException(status_code=409, detail="Email already registered")
    user_id = make_user_id()
    await repo.create_user({
        "user_id": user_id,
        "email": body.email.lower(),
        "name": body.name,
        "password_hash": await hash_password_async(body.password),
        "picture": None,
        "onboarded": False,
        "tier": "free",
        "xp": 0,
        "streak": 0,
        "email_verified": False,
        "email_verified_at": None,
        "created_at": now_utc(),
    })
    token = await create_session(user_id)
    user = await repo.get_user_by_id(user_id)
    if request is not None and background is not None and user:
        import password_reset as pr
        background.add_task(ev.issue_in_background, lambda: repo, user, pr.public_base_url(request))
    return {"token": token, "user": public_user(user)}


@api.post("/auth/login")
async def login(body: LoginBody, request: Request):
    """Email sign-in. Repeated failures are limited per address (10 per 15 minutes) and
    per client IP (50 per 15 minutes): 429 with Retry-After."""
    import rate_limit
    email = body.email.lower()
    ip = rate_limit.client_ip(request)
    checks = (("login_fail_email", email), ("login_fail_ip", ip))
    for name, key in checks:
        retry = await rate_limit.blocked_for(repo, name, key)
        if retry is not None:
            minutes = max(1, -(-retry // 60))
            raise HTTPException(status_code=429, headers={"Retry-After": str(retry)},
                                detail=f"Too many sign-in attempts. Try again in {minutes} minute{'s' if minutes != 1 else ''}.")
    user = await repo.get_user_by_email(email)
    stored_hash = (user or {}).get("password_hash")
    if not stored_hash:
        # Constant-time dummy bcrypt check prevents timing-based email enumeration.
        ok = await dummy_verify_password_async(body.password)
    else:
        ok = await verify_password_async(body.password, stored_hash)
    if not user or not ok:
        for name, key in checks:
            await rate_limit.record(repo, name, key)
        raise HTTPException(status_code=401, detail="Invalid email or password")
    token = await create_session(user["user_id"])
    return {"token": token, "user": public_user(user)}


def google_client_ids() -> List[str]:
    """OAuth client IDs (iOS / Android / web) whose ID tokens this backend accepts."""
    raw = os.environ.get("GOOGLE_OAUTH_CLIENT_IDS", "")
    return [c.strip() for c in raw.split(",") if c.strip()]


async def verify_google_id_token(id_token: str) -> dict:
    """Verify a Google ID token with Google and return its claims.

    Checks issuer, audience (one of GOOGLE_OAUTH_CLIENT_IDS), expiry (done by
    Google's tokeninfo endpoint) and that the email is verified.
    """
    allowed = google_client_ids()
    if not allowed:
        raise HTTPException(status_code=503, detail="Google sign-in is not configured")
    try:
        async with httpx.AsyncClient(timeout=10) as http:
            resp = await http.get("https://oauth2.googleapis.com/tokeninfo", params={"id_token": id_token})
    except httpx.HTTPError:
        raise HTTPException(status_code=503, detail="Google sign-in is temporarily unavailable")
    if resp.status_code != 200:
        raise HTTPException(status_code=401, detail="Invalid Google token")
    claims = resp.json()
    if claims.get("iss") not in ("accounts.google.com", "https://accounts.google.com"):
        raise HTTPException(status_code=401, detail="Invalid Google token issuer")
    if claims.get("aud") not in allowed:
        raise HTTPException(status_code=401, detail="Google token was issued for another app")
    if str(claims.get("email_verified")).lower() != "true":
        raise HTTPException(status_code=401, detail="Google email is not verified")
    return claims


@api.get("/auth/providers")
async def auth_providers():
    """Which sign-in methods this deployment supports (the app hides the rest)."""
    return {"email": True, "google": bool(google_client_ids())}


@api.post("/auth/google")
async def google_sign_in(body: GoogleSignInBody, request: Request = None):
    """Native Google sign-in. Verified Google ownership reclaims any unverified
    password account on the same email (discarding unproven password and sessions)."""
    import email_verification as ev
    import rate_limit
    if request is not None:
        await rate_limit.consume(repo, "google_ip", rate_limit.client_ip(request))
    try:
        data = await verify_google_id_token(body.id_token)
    except HTTPException as exc:
        if request is not None and exc.status_code == 401:
            await rate_limit.record(repo, "google_fail_ip", rate_limit.client_ip(request))
        raise
    email = (data.get("email") or "").lower()
    if not email:
        raise HTTPException(status_code=401, detail="No email in Google token")
    user = await repo.get_user_by_email(email)
    if not user:
        user_id = make_user_id()
        await repo.create_user({
            "user_id": user_id,
            "email": email,
            "name": data.get("name"),
            "picture": data.get("picture"),
            "password_hash": None,
            "onboarded": False,
            "tier": "free",
            "xp": 0,
            "streak": 0,
            "email_verified": True,
            "email_verified_at": now_utc(),
            "created_at": now_utc(),
        })
        user = await repo.get_user_by_id(user_id)
    elif user.get("password_hash") and not ev.email_is_verified(user):
        # Pre-hijack protection: discard unproven password & prior sessions before issuing Google session.
        now = now_utc()
        await repo.update_user(user["user_id"], {
            "password_hash": None,
            "email_verified": True,
            "email_verified_at": now,
        })
        await repo.delete_user_sessions(user["user_id"])
        user = await repo.get_user_by_id(user["user_id"]) or user
    token = await create_session(user["user_id"])
    return {"token": token, "user": public_user(user)}


class AdminGoogleSignInBody(BaseModel):
    id_token: str = Field(min_length=20, max_length=8192)
    nonce: str = Field(min_length=22, max_length=128)


@api.post("/auth/google/admin")
async def admin_google_sign_in(body: AdminGoogleSignInBody, request: Request):
    """Admin console sign-in for Google-only administrators (admin-web; OI-01 keeps them password-free).

    Unlike /auth/google it never creates or changes an account: the token must be valid (RS256 signature against
    Google's keys, issuer, audience, expiry, verified email), carry the nonce the admin site issued to this
    browser, belong to an existing allowlisted administrator (is_admin_user), and its subject must be the one
    linked to that administrator in ADMIN_GOOGLE_SUBJECTS. Every refusal looks the same, so the endpoint does not
    reveal which accounts are administrators. Roles and the 12-hour admin limit still apply per request."""
    import hmac
    import logging
    import admin_stepup
    import rate_limit
    from admin_routes import is_admin_user as _admin_allowed
    ip = rate_limit.client_ip(request)
    await rate_limit.consume(repo, "google_ip", ip)
    retry = await rate_limit.blocked_for(repo, "admin_google_login_fail_ip", ip)
    if retry is not None:
        raise HTTPException(status_code=429, headers={"Retry-After": str(retry)},
                            detail="Too many attempts. Try again later.")

    async def refuse(code: str):
        await rate_limit.record(repo, "admin_google_login_fail_ip", ip)
        logging.getLogger("vocabist.admin").warning("admin google sign-in refused: %s", code)
        raise HTTPException(status_code=403, detail={
            "code": "not_admin", "message": "This Google account does not have administrator access."})

    try:
        claims = await admin_stepup.verify_google_admin_login(body.id_token, expected_nonce=body.nonce)
    except admin_stepup.StepUpError as e:
        if e.code in ("google_unconfigured", "google_unavailable"):
            raise HTTPException(status_code=503, detail={"code": e.code, "message": e.message})
        await refuse(e.code)
    user = await repo.get_user_by_email(str(claims.get("email") or "").strip().lower())
    if not user or not _admin_allowed(user):
        await refuse("not_allowlisted")
    linked = admin_stepup.linked_google_subject(str(user.get("user_id") or ""))
    if not linked or not hmac.compare_digest(linked, str(claims.get("sub") or "")):
        await refuse("subject_not_linked")
    token = await create_session(user["user_id"])
    return {"token": token, "user": public_user(user)}


@api.get("/auth/me")
async def me(user: dict = Depends(get_current_user)):
    return {"user": public_user(user)}


@api.post("/auth/logout")
async def logout(request: Request, user: dict = Depends(get_current_user)):
    auth = request.headers.get("Authorization", "")
    if auth.startswith("Bearer "):
        import session_tokens
        token = auth[7:].strip()
        await repo.delete_session(session_tokens.hash_token(token))
        await repo.delete_session(token)        # a session from before hashing, if any
    return {"ok": True}

# ---------------------------------------------------------------------------
# profile / onboarding
# ---------------------------------------------------------------------------


async def get_or_create_profile(user_id: str) -> dict:
    prof = await repo.get_profile(user_id)
    if not prof:
        prof = {
            "user_id": user_id,
            "reason": None,
            "level": None,
            "daily_minutes": 10,
            "exam_slug": None,
            "exam_date": None,
            "target_score": None,
            "streak": 0,
            "longest_streak": 0,
            "xp": 0,
            "last_active_date": None,
            "created_at": now_utc(),
        }
        await repo.create_profile(dict(prof))
    return prof


@api.get("/profile")
async def get_profile(user: dict = Depends(get_current_user)):
    prof = await get_or_create_profile(user["user_id"])
    return {"user": public_user(user), "profile": prof}


@api.post("/onboarding")
async def onboarding(body: OnboardingBody, user: dict = Depends(get_current_user)):
    import preferences as prefs_mod
    prof0 = await get_or_create_profile(user["user_id"])
    extra: Dict[str, Any] = {}
    if body.preferences is not None:
        try:
            patch = prefs_mod.validate_patch(body.preferences)
        except prefs_mod.PreferenceError as e:
            raise HTTPException(status_code=422, detail=e.message if e.field == "preferences" else str(e))
        patch.setdefault("regional_confirmed", True)
        patch.setdefault("onboarding_version", 2)
        extra["preferences"] = {**(prof0.get("preferences") or {}), **patch}
    await repo.update_profile(user["user_id"], {
        **extra,
        "reason": body.reason,
        "level": body.level,
        "daily_minutes": body.daily_minutes,
        "exam_slug": body.exam_slug,
        "exam_date": body.exam_date,
        "target_score": body.target_score,
        "updated_at": now_utc(),
    })
    await repo.update_user(user["user_id"], {"onboarded": True})
    await repo.log_event(user["user_id"], "onboarding_completed", {"reason": body.reason, "level": body.level})
    prof = await repo.get_profile(user["user_id"])
    return {"profile": prof}


@api.post("/profile/exam-goal")
async def set_exam_goal(body: ExamGoalBody, user: dict = Depends(get_current_user)):
    slug = body.exam_slug.strip().lower()
    exam = await repo.get_exam_by_slug(slug)
    if not exam:
        raise HTTPException(status_code=404, detail="Exam not found")
    if slug in entitlements_for(user.get("tier"))["locked_exams"]:
        raise HTTPException(status_code=403, detail="This exam requires Pro access")
    await get_or_create_profile(user["user_id"])
    update = {"exam_slug": slug, "updated_at": now_utc()}
    if body.exam_date is not None:
        update["exam_date"] = body.exam_date
    if body.target_score is not None:
        update["target_score"] = body.target_score
    if body.daily_minutes is not None:
        update["daily_minutes"] = body.daily_minutes
    await repo.update_profile(user["user_id"], update)
    prof = await repo.get_profile(user["user_id"])
    return {"profile": prof}

# ---------------------------------------------------------------------------
# words / knowledge graph
# ---------------------------------------------------------------------------


# Editorial fields learners never need (admin ids, review flags, migration bookkeeping).
_INTERNAL_WORD_FIELDS = {"_id", "reviewed_by", "reviewed_at", "human_reviewed", "provenance_original",
                         "source_mongo_id", "lifecycle_version"}


def word_public(w: dict) -> dict:
    return {k: v for k, v in w.items() if k not in _INTERNAL_WORD_FIELDS}


@api.get("/words")
async def list_words(
    search: Optional[str] = None,
    topic: Optional[str] = None,
    cefr: Optional[str] = None,
    exam: Optional[str] = None,
    limit: int = Query(30, le=100),
    offset: int = 0,
    user: dict = Depends(get_current_user),
):
    total, words = await repo.list_words(search, topic, cefr, exam, offset, limit)
    # attach saved + progress status
    saved = await repo.get_saved_word_ids(user["user_id"])
    # status for this page only (at most `limit` rows), not a scan of all the learner's progress
    ids = [w["id"] for w in words if w.get("id")]
    prog = {p["word_id"]: p.get("status", "NEW")
            for p in (await repo.find_progress_by_words(user["user_id"], ids) if ids else [])}
    for w in words:
        w["saved"] = w["id"] in saved
        w["status"] = prog.get(w["id"], "NEW")
    return {"total": total, "words": words, "offset": offset, "limit": limit}


@api.get("/words/{word_id}")
async def word_detail(word_id: str, user: dict = Depends(get_current_user)):
    w = await repo.get_word(word_id)
    if not w:
        raise HTTPException(status_code=404, detail="Word not found")
    saved = await repo.find_saved_word(user["user_id"], word_id)
    prog = await repo.get_word_progress(user["user_id"], word_id)
    # Unreviewed or archived content is not public: only a student who already learned or
    # saved the word (before it was archived) still sees it.
    if (w.get("status") or "PUBLISHED") != "PUBLISHED" and not (saved or prog):
        raise HTTPException(status_code=404, detail="Word not found")

    from word_lesson import family_headwords, resolve_family, word_examples

    graph = await build_word_graph(repo, w)
    exams = await repo.find_exams_by_slugs(w.get("exam_relevance") or [])
    fam = family_headwords(w)
    try:
        fam_found = await repo.find_words_by_headwords(fam + [h.lower() for h in fam]) if fam else []
    except Exception:
        fam_found = []
    await repo.log_event(user["user_id"], "word_viewed", {"word_id": word_id})
    import english_variants
    import expressions as _expr
    from word_dna import build_word_dna
    examples = word_examples(w)
    family = resolve_family(fam, fam_found)
    comparisons = _expr.comparisons_for(w.get("headword"), await _published_comparisons())
    adaptive_context = None
    try:
        import adaptive_intelligence as _ai
        _now = now_utc()
        _events = await repo.get_answer_events_since(user["user_id"], _now - timedelta(days=30))
        _word_map = {word_id: w}
        for _rel in (graph or {}).values():
            if isinstance(_rel, list):
                for _item in _rel:
                    if isinstance(_item, dict) and isinstance(_item.get("id"), str):
                        _word_map.setdefault(_item["id"], _item)
        adaptive_context = _ai.build_word_adaptive_context(
            word_id, w, prog, _events or [], _word_map, _now,
        )
    except Exception as _e:
        logging.getLogger("vocabist").warning("word detail: adaptive context unavailable: %s", type(_e).__name__)
    import exam_intelligence as _ei
    return {"word": word_public(w), "graph": graph, "exams": exams,
            "regional": english_variants.regional_info(w.get("headword")),
            "saved": bool(saved), "progress": prog,
            # additive, read-only presentation fields
            "examples": examples, "family": family,
            # phrasal verbs / expressions (migration 023) and confused-word comparisons
            "phrasal_grammar": _expr.phrasal_summary(w),
            "comparisons": comparisons,
            # M1.0 structured, provenance-tagged Word DNA profile
            "word_dna": build_word_dna(
                w, graph=graph, exams=exams, comparisons=comparisons, examples=examples, family=family,
                progress=prog, saved=bool(saved),
            ),
            # M1.3 unified FSRS-authoritative adaptive context for this word
            "adaptive_context": adaptive_context,
            # M1.4 provenance-tagged exam relevance context
            "exam_context": _ei.word_exam_context(w)}


@api.get("/words/{word_id}/dna")
async def word_dna_detail(word_id: str, user: dict = Depends(get_current_user)):
    """Structured Word DNA profile with completeness and provenance metadata (M1.0)."""
    w = await repo.get_word(word_id)
    if not w:
        raise HTTPException(status_code=404, detail="Word not found")
    saved = await repo.find_saved_word(user["user_id"], word_id)
    prog = await repo.get_word_progress(user["user_id"], word_id)
    if (w.get("status") or "PUBLISHED") != "PUBLISHED" and not (saved or prog):
        raise HTTPException(status_code=404, detail="Word not found")
    from word_lesson import family_headwords, resolve_family, word_examples
    from word_dna import build_word_dna
    import expressions as _expr
    graph = await build_word_graph(repo, w)
    exams = await repo.find_exams_by_slugs(w.get("exam_relevance") or [])
    fam = family_headwords(w)
    try:
        fam_found = await repo.find_words_by_headwords(fam + [h.lower() for h in fam]) if fam else []
    except Exception:
        fam_found = []
    return build_word_dna(
        w,
        graph=graph,
        exams=exams,
        comparisons=_expr.comparisons_for(w.get("headword"), await _published_comparisons()),
        examples=word_examples(w),
        family=resolve_family(fam, fam_found),
        progress=prog,
        saved=bool(saved),
    )


@api.get("/words/{word_id}/connections")
async def word_connections(word_id: str, user: dict = Depends(get_current_user)):
    """Personal knowledge graph for one word: validated editorial relationships and same-topic
    words (published only), each with the learner's own state from their progress, saved
    words and recent word views. Read-only."""
    import knowledge_graph as kg
    uid = user["user_id"]
    w = await repo.get_word(word_id)
    if not w:
        raise HTTPException(status_code=404, detail="Word not found")
    saved_ids = set(await repo.get_saved_words_sorted(uid))
    progresses = await repo.get_all_progress(uid)
    prog = {p["word_id"]: p for p in progresses if p.get("word_id")}
    if (w.get("status") or "PUBLISHED") != "PUBLISHED" and not (word_id in saved_ids or word_id in prog):
        raise HTTPException(status_code=404, detail="Word not found")
    try:
        viewed = {(e.get("props") or {}).get("word_id")
                  for e in await repo.get_events_since(uid, "word_viewed", now_utc() - timedelta(days=90))}
    except Exception:
        viewed = set()
    try:
        topic_names = {t.get("slug"): t.get("name") for t in await repo.get_topics()}
    except Exception:
        topic_names = {}
    import expressions as ex
    out = kg.word_connections(w, await all_words_cache(), prog, saved_ids, viewed, now_utc(), topic_names)
    out["comparisons"] = ex.comparisons_for(w.get("headword"), await _published_comparisons())
    return out


@api.post("/words/{word_id}/save")
async def save_word(word_id: str, user: dict = Depends(get_current_user)):
    w = await repo.get_word(word_id)
    if not w:
        raise HTTPException(status_code=404, detail="Word not found")
    await repo.save_word(user["user_id"], word_id)
    await repo.log_event(user["user_id"], "word_saved", {"word_id": word_id})
    return {"saved": True}


@api.delete("/words/{word_id}/save")
async def unsave_word(word_id: str, user: dict = Depends(get_current_user)):
    await repo.unsave_word(user["user_id"], word_id)
    return {"saved": False}


@api.get("/saved")
async def saved_words(user: dict = Depends(get_current_user)):
    ids = await repo.get_saved_words_sorted(user["user_id"])
    words = await repo.find_words_by_ids(ids)
    order = {wid: i for i, wid in enumerate(ids)}
    words.sort(key=lambda w: order.get(w["id"], 999))
    for w in words:
        w["saved"] = True
    return {"words": words}

# ---------------------------------------------------------------------------
# topics / exams
# ---------------------------------------------------------------------------


@api.get("/topics")
async def get_topics(user: dict = Depends(get_current_user)):
    topics = await repo.get_topics()
    for t in topics:
        t["word_count"] = await repo.count_words_by_topic(t["slug"])
    return {"topics": topics}


@api.get("/exams")
async def get_exams(user: dict = Depends(get_current_user)):
    import exam_intelligence as _ei
    exams = await repo.get_exams()
    prof = await get_or_create_profile(user["user_id"])
    for e in exams:
        e["word_count"] = await repo.count_words_by_exam(e["slug"])
        e["active"] = prof.get("exam_slug") == e["slug"]
        e["metadata"] = _ei.get_exam_metadata(e["slug"], e, word_count=e["word_count"])
    return {"exams": exams, "active_exam": prof.get("exam_slug"), "exam_date": prof.get("exam_date"),
            "target_score": prof.get("target_score")}


@api.get("/discover/overview")
async def discover_overview(user: dict = Depends(get_current_user)):
    """Level counts, topic progress and recommended words for the Discover screen.
    Read-only; computed from published words and the student's own progress."""
    from discover_overview import build_discover_overview, build_suggestions

    uid = user["user_id"]
    prof = await get_or_create_profile(uid)
    published = await all_words_cache()
    progresses = await repo.get_all_progress(uid)
    saved_recent = await repo.get_saved_words_sorted(uid)
    out = build_discover_overview(prof, published, progresses, await repo.get_topics(), await repo.get_exams(),
                                  saved_recent)
    # Articles the student finished, newest first (at most 5 are looked up).
    done = sorted(await repo.get_events_since(uid, "article_completed", now_utc() - timedelta(days=90)),
                  key=lambda e: e.get("created_at") or 0, reverse=True)
    read = []
    for aid in list(dict.fromkeys((e.get("props") or {}).get("article_id") for e in done))[:5]:
        art = await repo.get_article_by_id(aid) if aid else None
        if _article_published(art):
            read.append(art)
    out["suggestions"] = build_suggestions(prof, published, progresses, saved_recent, read)
    return out


async def _load_exam_events_safe(user_id: str, now: datetime) -> Optional[list]:
    try:
        return await repo.get_answer_events_since(user_id, now - timedelta(days=30))
    except Exception as _e:
        logging.getLogger("vocabist").warning("exam intelligence: events unavailable: %s", type(_e).__name__)
        return None


@api.get("/exams/{slug}")
async def exam_detail(slug: str, user: dict = Depends(get_current_user)):
    import exam_intelligence as _ei
    exam = await repo.get_exam_by_slug(slug)
    if not exam:
        raise HTTPException(status_code=404, detail="Exam not found")
    words = await repo.find_published_words_by_exam(slug)
    all_prog = await repo.get_all_progress(user["user_id"])
    prog = {p["word_id"]: p for p in all_prog}
    mastered = sum(1 for w in words if prog.get(w["id"], {}).get("status") == "MASTERED")
    learning = sum(1 for w in words if prog.get(w["id"], {}).get("status") in ("LEARNING", "RECALLING", "SEEN"))
    prof = await get_or_create_profile(user["user_id"])
    days_left = None
    if prof.get("exam_slug") == slug and prof.get("exam_date"):
        try:
            ed = date.fromisoformat(prof["exam_date"])
            days_left = (ed - date.today()).days
        except Exception:
            days_left = None
    for w in words:
        w["status"] = prog.get(w["id"], {}).get("status", "NEW")
    now = now_utc()
    events = await _load_exam_events_safe(user["user_id"], now)
    readiness = None
    pathway = None
    study_plan = None
    if events is not None:
        readiness = _ei.compute_exam_readiness(slug, words, all_prog, events, now)
        pathway = _ei.build_exam_pathway(slug, words, all_prog, events, now, daily_minutes=prof.get("daily_minutes", 10))
        study_plan = _ei.build_exam_study_plan(
            slug, len(words), readiness["coverage"]["encountered"], readiness["retention"]["due_words"],
            daily_minutes=prof.get("daily_minutes", 10),
            exam_date=prof.get("exam_date") if prof.get("exam_slug") == slug else None,
        )
    norm_slug = slug.strip().lower()
    locked = norm_slug in entitlements_for(user.get("tier"))["locked_exams"]
    return {
        "exam": exam,
        "metadata": _ei.get_exam_metadata(slug, exam, word_count=len(words)),
        "words": [] if locked else words,
        "total_words": len(words),
        "mastered": mastered,
        "learning": learning,
        "days_left": days_left,
        "is_active": prof.get("exam_slug") == slug,
        "target_score": prof.get("target_score") if prof.get("exam_slug") == slug else None,
        "words_per_day": max(5, round(prof.get("daily_minutes", 10) * 1.2)) if prof.get("exam_slug") == slug else None,
        "locked": locked,
        "readiness": readiness,
        "pathway": None if locked else pathway,
        "study_plan": study_plan,
        "coverage": _load_exam_coverage(slug, len(words)),
    }


def _load_exam_coverage(slug: str, published_word_count: int) -> dict:
    import indian_exam_content as _iec
    return _iec.compute_exam_coverage(slug, content_items=_iec.get_all_populated_items(slug), published_word_count=published_word_count)


@api.get("/exams/{slug}/sources")
async def exam_sources(slug: str, user: dict = Depends(get_current_user)):
    """Official issuing-authority source registry for an examination (M1.5)."""
    import indian_exam_content as _iec
    exam = await repo.get_exam_by_slug(slug)
    if not exam and slug not in _iec.OFFICIAL_DOMAINS:
        raise HTTPException(status_code=404, detail="Exam not found")
    sources = _iec.get_sources_for_exam(slug)
    documents = _iec.get_populated_sources_for_exam(slug)
    now = now_utc()
    enriched = [
        {**s, "freshness": _iec.check_source_freshness(s, now=now)}
        for s in sources
    ]
    enriched_docs = [
        {**d, "freshness": _iec.check_source_freshness(d, now=now)}
        for d in documents
    ]
    return {"exam_slug": slug, "sources": enriched, "documents": enriched_docs}


@api.get("/exams/{slug}/coverage")
async def exam_coverage(slug: str, user: dict = Depends(get_current_user)):
    """Honest, denominator-backed verification and coverage summary for an exam (M1.5/M1.6)."""
    import indian_exam_content as _iec
    exam = await repo.get_exam_by_slug(slug)
    if not exam and slug not in _iec.OFFICIAL_DOMAINS:
        raise HTTPException(status_code=404, detail="Exam not found")
    words = await repo.find_published_words_by_exam(slug) if exam else []
    items = _iec.get_all_populated_items(slug)
    return _iec.compute_exam_coverage(slug, content_items=items, published_word_count=len(words), now=now_utc())


@api.get("/exams/{slug}/syllabus")
async def exam_syllabus(slug: str, user: dict = Depends(get_current_user)):
    """Structured examination syllabus topics with explicit topic_origin and review_status (M1.6)."""
    import indian_exam_content as _iec
    exam = await repo.get_exam_by_slug(slug)
    if not exam and slug not in _iec.OFFICIAL_DOMAINS:
        raise HTTPException(status_code=404, detail="Exam not found")
    topics = _iec.get_syllabus_for_exam(slug)
    return {
        "exam_slug": slug,
        "total_topics": len(topics),
        "topics": topics,
    }


@api.get("/exams/{slug}/content")
async def exam_content(slug: str, user: dict = Depends(get_current_user)):
    """Learner-facing verified exam content — STRICTLY approved items only (M1.6)."""
    import indian_exam_content as _iec
    exam = await repo.get_exam_by_slug(slug)
    if not exam and slug not in _iec.OFFICIAL_DOMAINS:
        raise HTTPException(status_code=404, detail="Exam not found")
    return _iec.get_learner_exam_content(slug)


@api.get("/exams/{slug}/readiness")
async def exam_readiness(slug: str, user: dict = Depends(get_current_user)):
    """Transparent, FSRS-authoritative exam vocabulary readiness breakdown (M1.4)."""
    import exam_intelligence as _ei
    exam = await repo.get_exam_by_slug(slug)
    if not exam:
        raise HTTPException(status_code=404, detail="Exam not found")
    words = await repo.find_published_words_by_exam(slug)
    all_prog = await repo.get_all_progress(user["user_id"])
    now = now_utc()
    events = await _load_exam_events_safe(user["user_id"], now) or []
    return _ei.compute_exam_readiness(slug, words, all_prog, events, now)


@api.get("/exams/{slug}/assessment")
async def exam_assessment(
    slug: str,
    limit: int = Query(default=5, ge=1, le=20),
    user: dict = Depends(get_current_user),
):
    """Deterministic exam-style practice questions generated from published Word DNA.

    Always labelled `is_official_pyq=False`. Never exposes answer keys.
    """
    import exam_intelligence as _ei
    exam = await repo.get_exam_by_slug(slug)
    if not exam:
        raise HTTPException(status_code=404, detail="Exam not found")
    if slug in entitlements_for(user.get("tier"))["locked_exams"]:
        raise HTTPException(status_code=403, detail="This exam requires Pro access")
    words = await repo.find_published_words_by_exam(slug)
    return _ei.build_exam_assessment(slug, words, limit=limit, include_answers=False)


class ExamAssessmentSubmitBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    item_id: str = Field(..., min_length=3, max_length=128)
    selected_index: int = Field(..., ge=0, le=9)
    attempt_id: str = Field(..., min_length=3, max_length=128)
    response_ms: Optional[int] = Field(default=None, ge=0, le=600_000)


@api.post("/exams/{slug}/assessment/submit")
async def exam_assessment_submit(
    slug: str,
    body: ExamAssessmentSubmitBody,
    user: dict = Depends(get_current_user),
):
    """Grade one exam practice item server-side against authoritative Word DNA.

    Does NOT directly mutate FSRS review intervals or MASTERED status.
    """
    import exam_intelligence as _ei
    exam = await repo.get_exam_by_slug(slug)
    if not exam:
        raise HTTPException(status_code=404, detail="Exam not found")
    if slug in entitlements_for(user.get("tier"))["locked_exams"]:
        raise HTTPException(status_code=403, detail="This exam requires Pro access")
    words = await repo.find_published_words_by_exam(slug)
    built = _ei.build_exam_assessment(slug, words, limit=20, include_answers=True)
    item = next((i for i in built["items"] if i["item_id"] == body.item_id), None)
    if item is None:
        raise HTTPException(status_code=404, detail="Assessment item not found")
    if body.selected_index >= len(item["options"]):
        raise HTTPException(status_code=422, detail="selected_index out of range")
    correct = body.selected_index == item["answer_index"]
    await repo.log_event(user["user_id"], "answer_submitted", {
        "attempt_id": body.attempt_id,
        "word_id": item["word_id"],
        "exam_slug": slug,
        "item_id": item["item_id"],
        "mode": "multiple_choice",
        "question_type": item["format"],
        "correct": correct,
        "response_ms": body.response_ms,
        "is_official_pyq": False,
    })
    return {
        "item_id": item["item_id"],
        "word_id": item["word_id"],
        "correct": correct,
        "answer_index": item["answer_index"],
        "explanation": item["explanation"],
        "is_official_pyq": False,
        "fsrs_authoritative": True,
    }

# ---------------------------------------------------------------------------
# mission + practice
# ---------------------------------------------------------------------------


async def _clock_for(user: dict, tz: Optional[str], tz_offset: Optional[int]):
    """The learning-day clock for this user and request (preferences.learning_clock):
    a manual zone from Settings wins; otherwise the device zone sent by the app, then the
    last known zone, then the offset, then UTC. In device mode a new device zone is
    remembered (travel), so other devices and server-side jobs use it too."""
    import daily_plan as dp
    import preferences as prefs_mod
    prof = await get_or_create_profile(user["user_id"])
    stored = prof.get("preferences") or {}
    p = prefs_mod.merged(stored)
    source, zone, offset, _ = prefs_mod.learning_clock(p, tz, tz_offset)
    change = prefs_mod.device_zone_update(p, tz, now_utc())
    if change:
        try:
            await repo.update_profile(user["user_id"], {"preferences": {**stored, **change}})
        except Exception:
            logging.getLogger("vocabist").warning("could not store the device time zone")
    return dp.resolve_tz(zone, offset)[0]


async def user_clock(
    user: dict = Depends(get_current_user),
    tz: Optional[str] = Query(None, max_length=64, description="IANA time zone, e.g. Europe/London"),
    tz_offset: Optional[int] = Query(None, ge=-840, le=840, description="Date.getTimezoneOffset()"),
):
    return await _clock_for(user, tz, tz_offset)


async def body_clock(user: dict, body) -> Any:
    """Same clock, from a request body's optional `tz` / `tz_offset` fields."""
    return await _clock_for(user, getattr(body, "tz", None), getattr(body, "tz_offset", None))


def _public_preferences(prof: dict) -> dict:
    import preferences as prefs_mod
    p = prefs_mod.merged(prof.get("preferences") or {})
    if not p["learning_goals"]:
        p["learning_goals"] = prefs_mod.goals_from_reason(prof.get("reason"))   # existing users
    return p


@api.get("/preferences")
async def get_preferences(user: dict = Depends(get_current_user)):
    """Regional, display, learning and notification preferences (defaults filled in)."""
    import preferences as prefs_mod
    try:
        prof = await get_or_create_profile(user["user_id"])
    except Exception:
        logging.getLogger("vocabist").warning("preferences: profile read failed")
        raise HTTPException(status_code=503, detail="Your preferences could not be loaded right now. Please try again.")
    p = _public_preferences(prof)
    return {"preferences": p, "daily_minutes": int(prof.get("daily_minutes") or 10),
            "needs_regional_setup": prefs_mod.needs_regional_setup(p)}


PREFS_SAVE_FAILED = "Your preferences could not be saved right now. Nothing was changed. Please try again."


@api.patch("/preferences")
async def patch_preferences(body: Dict[str, Any] = Body(...), user: dict = Depends(get_current_user)):
    """Update some preferences. Body: {"preferences": {...}, "daily_minutes": 10}. Only the
    preference record (and the daily goal) changes: progress, streaks and plans stay."""
    import preferences as prefs_mod
    if not isinstance(body, dict) or set(body) - {"preferences", "daily_minutes"}:
        raise HTTPException(status_code=422, detail="Send {\"preferences\": {...}} and/or {\"daily_minutes\": n}.")
    try:
        patch = prefs_mod.validate_patch(body.get("preferences") or {})
    except prefs_mod.PreferenceError as e:
        raise HTTPException(status_code=422, detail=str(e))
    update: Dict[str, Any] = {"updated_at": now_utc()}
    if "daily_minutes" in body:
        if body["daily_minutes"] not in prefs_mod.DAILY_MINUTES:
            raise HTTPException(status_code=422, detail="daily_minutes: must be one of 5, 10, 15, 20, 30")
        update["daily_minutes"] = int(body["daily_minutes"])
    try:
        prof = await get_or_create_profile(user["user_id"])
    except Exception:
        raise HTTPException(status_code=503, detail=PREFS_SAVE_FAILED)
    stored = prof.get("preferences") or {}
    if patch:
        new = {**stored, **patch}
        if "notifications" in patch:
            new["notifications"] = {**(stored.get("notifications") or {}), **patch["notifications"]}
        if patch.get("timezone_mode") == "manual" and not prefs_mod.valid_timezone(new.get("timezone")):
            raise HTTPException(status_code=422, detail="timezone: choose a time zone for manual mode")
        if "timezone" in patch or "timezone_mode" in patch:
            new["timezone_updated_at"] = now_utc().isoformat()
        update["preferences"] = new
    try:
        await repo.update_profile(user["user_id"], update)
    except Exception:
        logging.getLogger("vocabist").warning("preferences: profile update failed")
        raise HTTPException(status_code=503, detail=PREFS_SAVE_FAILED)
    await repo.log_event(user["user_id"], "preferences_updated", {"fields": sorted(patch) + (["daily_minutes"] if "daily_minutes" in body else [])})
    prof = await repo.get_profile(user["user_id"]) or {**prof, **update}
    p = _public_preferences(prof)
    return {"preferences": p, "daily_minutes": int(prof.get("daily_minutes") or 10),
            "needs_regional_setup": prefs_mod.needs_regional_setup(p)}


def client_clock(
    tz: Optional[str] = Query(None, max_length=64, description="IANA time zone, e.g. Asia/Kolkata"),
    tz_offset: Optional[int] = Query(None, ge=-840, le=840, description="Date.getTimezoneOffset()"),
):
    """The student's clock for local days (see daily_plan.resolve_tz). UTC only if the app sent nothing."""
    import daily_plan as dp
    return dp.resolve_tz(tz, tz_offset)[0]


def new_word_limit(user: dict) -> Optional[int]:
    """Daily new-word allowance for the user's plan; None = unlimited."""
    ent = entitlements_for(user.get("tier"))
    return None if ent.get("unlimited") else int(ent["daily_new_words"])


EVENT_WINDOW = timedelta(days=8)   # recent events read for learning-day decisions


async def learning_day(uid: str, clock, now: datetime, answers: Optional[List[dict]] = None,
                       plans: Optional[List[dict]] = None):
    """Today's learning day for this user (daily_plan.effective_learning_day): the clock's
    date, never earlier than a learning day already recorded. Returns (day, answers, plans)
    so callers can reuse the events (read since now - EVENT_WINDOW)."""
    import daily_plan as dp
    since = now - EVENT_WINDOW
    if answers is None:
        answers = await repo.get_answer_events_since(uid, since)
    if plans is None:
        plans = await repo.get_events_since(uid, "daily_plan_created", since)
    day = dp.effective_learning_day(dp.local_day(now, clock), dp.recorded_learning_days(answers, plans))
    return day, answers, plans


async def new_words_left(user: dict, progresses: List[dict], clock, now: Optional[datetime] = None,
                         day=None, answers: Optional[List[dict]] = None) -> Optional[int]:
    """New words the user may still start on today's learning day. None = unlimited.
    Counted by the learning day stamped on each word's first answer (daily_plan.new_words_started)."""
    import daily_plan as dp
    limit = new_word_limit(user)
    if limit is None:
        return None
    now = now or now_utc()
    if day is None or answers is None:
        day, answers, _ = await learning_day(user["user_id"], clock, now, answers=answers)
    return max(0, limit - dp.new_words_started(day, answers, progresses, clock))


def cap_new_words(word_ids: List[str], seen_ids: set, left: Optional[int]) -> tuple:
    """See daily_plan.cap_new_words."""
    import daily_plan as dp
    return dp.cap_new_words(word_ids, seen_ids, left)


_CEFR_RANK = {"A1": 0, "A2": 1, "B1": 2, "B2": 3, "C1": 4, "C2": 5}


def _mission_candidate_key(w: dict, level: Optional[str], goal_topics: set) -> tuple:
    """Rank new vocabulary candidates for the learner's saved level and goals.

    Never affects FSRS-6 due reviews (which always come first). When level or goals
    are unset, falls back cleanly to academic importance, frequency and id.
    """
    target_rank = _CEFR_RANK.get((level or "").upper())
    word_rank = _CEFR_RANK.get((w.get("cefr") or "").upper())
    if target_rank is not None and word_rank is not None:
        dist = abs(word_rank - target_rank)
        level_band = 0 if dist == 0 else 1 if dist == 1 else dist
    elif target_rank is not None:
        level_band = 2
    else:
        level_band = 0
    topic = (w.get("topic") or "").lower()
    topic_miss = 0 if (goal_topics and topic in goal_topics) else (1 if goal_topics else 0)
    return (
        level_band,
        topic_miss,
        -(w.get("academic_importance") or 0),
        -(w.get("frequency") or 0),
        w.get("id") or "",
    )


def _goal_topics_for_profile(prof: dict) -> set:
    import learning_paths as lp
    goals = (prof.get("preferences") or {}).get("learning_goals") or []
    return {t.lower() for g in goals for t in lp.GOALS.get(g, {}).get("topics", [])}


async def select_mission_words(user: dict, clock) -> dict:
    """Due reviews and new words for a mission. `clock` is required (user_clock /
    body_clock): today's new-word allowance depends on the user's learning day."""
    prof = await get_or_create_profile(user["user_id"])
    target = max(5, round(prof.get("daily_minutes", 10) * 1.2))
    now = now_utc()

    progresses = await repo.get_all_progress(user["user_id"])
    seen_ids = {p["word_id"] for p in progresses}

    # due for review — ranked by the adaptive priority engine
    # due for review: Smart Review order (lowest predicted recall first), mastered
    # words included as capped maintenance (smart_review.build_queue)
    due = smart_review.build_queue(progresses, now, limit=target)
    due_ids = [p["word_id"] for p in due][:target]

    # new words filtered by exam and personalised by CEFR level and learning goals
    candidates = await repo.find_words_for_mission(seen_ids, prof.get("exam_slug"))
    goal_topics = _goal_topics_for_profile(prof)
    level = prof.get("level")
    # Imported / AI words may store NULL for these fields; treat missing as 0.
    candidates.sort(key=lambda w: _mission_candidate_key(w, level, goal_topics))
    remaining = max(0, target - len(due_ids))
    new_ids = [w["id"] for w in candidates][:max(remaining, min(5, len(candidates)))]
    # Today's remaining allowance (local day), not the raw daily cap: learning new
    # words elsewhere today uses the same allowance.
    left = await new_words_left(user, progresses, clock, now)
    held_back = 0
    if left is not None:
        held_back = max(0, len(new_ids) - left)
        new_ids = new_ids[:left]

    return {"target": target, "due_ids": due_ids, "new_ids": new_ids,
            "new_held_back": held_back,
            "review_count": len(due_ids), "new_count": len(new_ids),
            "estimated_minutes": prof.get("daily_minutes", 10)}


@api.get("/mission")
async def mission(user: dict = Depends(get_current_user), clock=Depends(user_clock)):
    sel = await select_mission_words(user, clock)
    prof = await get_or_create_profile(user["user_id"])
    total = sel["review_count"] + sel["new_count"]
    # continue card = most recent LEARNING/RECALLING word
    recent = await repo.get_progress_by_statuses(
        user["user_id"], ["LEARNING", "RECALLING"]
    )
    # Sort by last_reviewed_at descending
    recent_sorted = sorted(
        [p for p in recent if p.get("last_reviewed_at")],
        key=lambda p: ensure_aware(p["last_reviewed_at"]) or now_utc(),
        reverse=True,
    )
    continue_word = None
    if recent_sorted:
        cw = await repo.get_word(recent_sorted[0]["word_id"])
        if cw:
            continue_word = {"id": cw["id"], "headword": cw["headword"],
                             "simple_definition": cw["simple_definition"], "cefr": cw.get("cefr")}
    import daily_plan as _dp
    _mission_day = date.today()
    return {
        "total_words": total,
        "review_count": sel["review_count"],
        "new_count": sel["new_count"],
        "estimated_minutes": max(1, round(total * 0.6)) if total else 0,
        "streak": _dp.current_streak(prof.get("streak"), prof.get("last_active_date"), _mission_day),
        "xp": prof.get("xp", 0),
        "daily_minutes": prof.get("daily_minutes", 10),
        "continue_word": continue_word,
    }


PRACTICE_SET_SIZE = 15


async def rank_due(progresses: List[dict], prof: dict, now: datetime) -> List[dict]:
    """Due rows in Smart Review order (lowest FSRS-6 predicted recall first); mastered
    words are included as maintenance, at most smart_review.MAINTENANCE_MAX."""
    return smart_review.build_queue(progresses, now)


async def smart_queue(user_id: str, limit: int, offset: int = 0) -> List[dict]:
    """The Smart Review queue: in SQL when the database has migration 017
    (public.review_queue, bounded, no full progress read), else the same order in Python."""
    now = now_utc()
    cap = smart_review.maintenance_cap(limit)
    if getattr(repo, "REVIEW_QUEUE_SQL", False):
        try:
            return await repo.review_queue(user_id, now, limit, offset, cap)
        except Exception as e:
            logging.getLogger("vocabist").warning("review_queue failed, using the Python queue: %s",
                                                  type(e).__name__)
    return smart_review.build_queue(await repo.get_all_progress(user_id), now, limit, offset, cap)


async def smart_counts(user_id: str, progresses: Optional[List[dict]] = None) -> Dict[str, int]:
    now = now_utc()
    if progresses is None and getattr(repo, "REVIEW_QUEUE_SQL", False):
        try:
            r = await repo.review_counts(user_id, now)
            return {k: int(r.get(k) or 0) for k in
                    ("due", "learning_due", "maintenance_due", "maintenance_today", "overdue")}
        except Exception as e:
            logging.getLogger("vocabist").warning("review_counts failed, counting in Python: %s",
                                                  type(e).__name__)
    if progresses is None:
        progresses = await repo.get_all_progress(user_id)
    return smart_review.breakdown(progresses, now)


def rank_weak(progresses: List[dict]) -> List[dict]:
    """Practised, not-yet-mastered rows with the most recent misses / lowest mastery first."""
    rows = [p for p in progresses
            if p.get("status") in ("SEEN", "LEARNING", "RECALLING") and int(p.get("times_seen", 0) or 0) > 0]

    def rank(p):
        recent = list(p.get("recent_results") or [])[-3:]
        return (-recent.count(0), float(p.get("mastery_score", 0) or 0))
    rows.sort(key=rank)
    return rows


async def due_review_ids(user: dict, limit: int = PRACTICE_SET_SIZE) -> List[str]:
    """Due words in Smart Review order (see smart_queue)."""
    return [p["word_id"] for p in await smart_queue(user["user_id"], limit)][:limit]


async def listening_word_ids(user_id: str, limit: int = PRACTICE_SET_SIZE) -> List[str]:
    """Due words (Smart Review order), then the most recently practised ones."""
    ids = [p["word_id"] for p in await smart_queue(user_id, limit)]
    if len(ids) < limit:
        rest = [p for p in await repo.get_all_progress(user_id)
                if int(p.get("times_seen", 0) or 0) > 0 and p["word_id"] not in ids]
        rest.sort(key=lambda p: ensure_aware(p.get("last_reviewed_at")) or datetime.min.replace(tzinfo=timezone.utc),
                  reverse=True)
        ids += [p["word_id"] for p in rest][:limit - len(ids)]
    return ids[:limit]


async def weak_word_ids(user_id: str, limit: int = PRACTICE_SET_SIZE) -> List[str]:
    """Practised, not-yet-mastered words with the lowest mastery / recent misses."""
    return [p["word_id"] for p in rank_weak(await repo.get_all_progress(user_id))][:limit]


# ---------------------------------------------------------------------------
# daily learning plan (daily_plan.py holds the rules; this is the I/O)
# ---------------------------------------------------------------------------


_PLAN_LOCKS: dict = {}   # (user_id, local date) -> lock: one stored plan per day


async def _compose_plan(user: dict, prof: dict, progresses: List[dict], day, now: datetime, tz,
                        started_today: Optional[int] = None) -> dict:
    """Compose today's plan from current data (deterministic for the same data)."""
    import daily_plan as dp
    seen_ids = {p["word_id"] for p in progresses}
    candidates = await repo.find_words_for_mission(seen_ids, prof.get("exam_slug"))
    goal_topics = _goal_topics_for_profile(prof)
    level = prof.get("level")
    candidates.sort(key=lambda w: _mission_candidate_key(w, level, goal_topics))
    limit = new_word_limit(user)
    return dp.compose_plan(
        day=day, now=now, tz=tz, daily_minutes=prof.get("daily_minutes"),
        due_ranked=await rank_due(progresses, prof, now), weak_ranked=rank_weak(progresses),
        progresses=progresses, new_candidates=candidates,
        daily_new_allowance=limit if limit is not None else 10**6,
        new_started=started_today,
    )


async def _create_plan(user: dict, prof: dict, progresses: List[dict], day, now: datetime, tz,
                       started_today: Optional[int] = None) -> dict:
    """Compose today's plan and store it (daily_plan_created event). Repositories without
    get_or_create_daily_plan only; see today_plan_state."""
    plan = await _compose_plan(user, prof, progresses, day, now, tz, started_today)
    await repo.log_event(user["user_id"], "daily_plan_created", {"plan_date": day.isoformat(), "plan": plan})
    return plan


PLAN_NOT_LOADED_MESSAGE = "Today's plan could not be loaded right now. Please try again."


async def _get_or_create_plan_atomic(user: dict, prof: dict, progresses: List[dict], day, now: datetime, tz,
                                     started_today: int):
    """One plan per (student, learning day), decided by PostgreSQL (migration 013): the
    plan is composed here, outside any transaction, and get_or_create_daily_plan stores
    it unless a plan already exists; every caller gets the stored plan. Returns
    (plan, plan_id). If the database cannot answer, the request fails (503) rather than
    showing a plan that might differ from the stored one."""
    import daily_plan as dp
    composed = await _compose_plan(user, prof, progresses, day, now, tz, started_today)
    try:
        r = await repo.get_or_create_daily_plan(user["user_id"], day, composed)
    except Exception as e:
        logging.getLogger("vocabist").warning("get_or_create_daily_plan failed: %s", type(e).__name__)
        raise HTTPException(status_code=503, detail=PLAN_NOT_LOADED_MESSAGE)
    stored = (r or {}).get("plan")
    if not isinstance(stored, dict) or stored.get("version") != dp.PLAN_VERSION \
            or not isinstance(stored.get("activities"), list):
        # A plan from an older plan format holds today's slot: show a fresh one, unstored.
        logging.getLogger("vocabist").warning("stored plan for %s has another format", day.isoformat())
        return composed, None
    return stored, (r or {}).get("plan_id")


async def today_plan_state(user: dict, clock, create: bool = True) -> dict:
    """Today's frozen plan with progress. Creates (and stores) the plan on first use.

    The plan is stored as a `daily_plan_created` analytics event (no new table). With
    PostgreSQL (repo.ATOMIC_PLANS) the database keeps exactly one per learning day.
    Other repositories use an in-process lock (one API process only); if storing fails
    there, the plan is rebuilt on the next call."""
    import daily_plan as dp

    uid = user["user_id"]
    tz = clock
    now = now_utc()
    since = now - EVENT_WINDOW
    prof = await get_or_create_profile(uid)
    progresses = await repo.get_all_progress(uid)
    day, answers_week, plan_events = await learning_day(uid, tz, now)
    stored_event = dp.pick_stored_plan_event(plan_events, day)
    plan = (stored_event or {}).get("props", {}).get("plan") if stored_event else None
    plan_id = (stored_event or {}).get("id")
    if plan is None and create and getattr(repo, "ATOMIC_PLANS", False):
        started_today = dp.new_words_started(day, answers_week, progresses, tz)
        plan, plan_id = await _get_or_create_plan_atomic(user, prof, progresses, day, now, tz, started_today)
        plan_events = await repo.get_events_since(uid, "daily_plan_created", since)
    elif plan is None and create:
        lock = _PLAN_LOCKS.setdefault((uid, day.isoformat()), _asyncio.Lock())
        if len(_PLAN_LOCKS) > 5000:
            for k, lk in list(_PLAN_LOCKS.items()):
                if not lk.locked() and k != (uid, day.isoformat()):
                    _PLAN_LOCKS.pop(k, None)
        async with lock:
            # Another request may have stored today's plan while this one waited.
            plan_events = await repo.get_events_since(uid, "daily_plan_created", since)
            plan = dp.pick_stored_plan(plan_events, day)
            if plan is None:
                started_today = dp.new_words_started(day, answers_week, progresses, tz)
                plan = await _create_plan(user, prof, progresses, day, now, tz, started_today)
                plan_events = await repo.get_events_since(uid, "daily_plan_created", since)
                stored_event = dp.pick_stored_plan_event(plan_events, day)
                plan = (stored_event or {}).get("props", {}).get("plan") or plan
                plan_id = (stored_event or {}).get("id")
    if plan is None:
        return {"day": day, "tz": tz, "plan": None, "plan_id": None, "progress": None, "prof": prof,
                "progresses": progresses, "plan_events": plan_events, "answers_week": answers_week,
                "new_words_left": await new_words_left(user, progresses, tz, now, day, answers_week)}

    plan = dp.drop_unavailable_words(plan, {w["id"] for w in await all_words_cache()})
    # plan_sessions() keeps only sessions started for this plan date.
    started = await repo.get_events_since(uid, "learning_session_started", since)
    left = await new_words_left(user, progresses, tz, now, day, answers_week)
    progress = dp.plan_progress(plan, answers_week, dp.plan_sessions(started, day), tz,
                                seen_ids={p["word_id"] for p in progresses}, new_allowance_left=left)
    return {"day": day, "tz": tz, "plan": plan, "plan_id": plan_id, "progress": progress, "prof": prof,
            "progresses": progresses, "plan_events": plan_events, "answers_week": answers_week,
            "new_words_left": left}


def _plan_totals(plan_events: List[dict]) -> Dict[str, int]:
    import daily_plan as dp
    totals: Dict[str, int] = {}
    for d in {(e.get("props") or {}).get("plan_date") for e in plan_events} - {None}:
        try:
            p = dp.pick_stored_plan(plan_events, date.fromisoformat(d))
        except ValueError:
            continue
        if p:
            totals[d] = sum(len(a.get("word_ids", [])) for a in p.get("activities", []))
    return totals


@api.get("/plan/today")
async def plan_today(
    user: dict = Depends(get_current_user),
    clock=Depends(user_clock),
):
    """Today's personal plan: activities, progress, streak and weekly consistency.
    Send `tz` (IANA zone) and `tz_offset` (Date.getTimezoneOffset()); see client_clock."""
    import daily_plan as dp

    st = await today_plan_state(user, clock)
    day, prof, progresses, plan, prog = st["day"], st["prof"], st["progresses"], st["plan"], st["progress"]
    now = now_utc()
    learned = sum(1 for p in progresses if p.get("status") in ("LEARNING", "RECALLING", "MASTERED"))
    mastered = sum(1 for p in progresses if p.get("status") == "MASTERED")
    review_breakdown = smart_review.breakdown(progresses, now)
    due_total = review_breakdown["due"]
    streak = dp.current_streak(prof.get("streak"), prof.get("last_active_date"), day)
    longest = int(prof.get("longest_streak") or 0)
    achievements = compute_achievements(learned, mastered, longest)
    next_milestone = next((a for a in achievements if not a["unlocked"]), None)
    week = dp.week_consistency(st["answers_week"], _plan_totals(st["plan_events"]), day, st["tz"])
    return {
        "date": day.isoformat(),
        # The stored plan's id (the same for every request on this learning day); null
        # when the repository does not expose one.
        "plan_id": str(st["plan_id"]) if st.get("plan_id") is not None else None,
        "timezone": dp.tz_label(st["tz"]),
        "is_new_student": len(progresses) == 0,
        "target": plan["target"] if plan else dp.daily_target(prof.get("daily_minutes")),
        "estimated_minutes": plan["estimated_minutes"] if plan else 0,
        "review_backlog": plan["review_backlog"] if plan else 0,
        "activities": prog["activities"] if prog else [],
        "done_items": prog["done_items"] if prog else 0,
        "total_items": prog["total_items"] if prog else 0,
        "completed": bool(prog and prog["completed"]),
        "deferred_items": prog["deferred_items"] if prog else 0,
        "new_words_left": st["new_words_left"],
        "next_activity": prog["next_activity"] if prog else None,
        "minutes_left": prog["minutes_left"] if prog else 0,
        "accuracy": prog["accuracy"] if prog else None,
        "reviews_due": due_total,
        # Smart Review split: words still being learned vs mastered words in maintenance
        "review_breakdown": review_breakdown,
        "streak": {"current": streak, "longest": max(longest, streak),
                   "today_counted": dp._as_date(prof.get("last_active_date")) == day,
                   "min_words": dp.STREAK_MIN_WORDS},
        "week": week,
        "mastery": {"learned": learned, "mastered": mastered},
        "next_milestone": next_milestone,
    }


SESSION_SOURCES = {"mission", "new", "review", "smart", "listening", "slipping", "weak", "saved", "topic", "level", "plan",
                   "exam", "word", "list", "path"}
TEACH_SOURCES = {"mission", "new", "exam", "topic", "level", "plan", "path"}
STRENGTHEN_SOURCES = {"saved", "topic", "level", "weak", "word", "list", "exam"}


SESSION_NOT_STARTED_MESSAGE = "Your session could not be started right now. Please try again."


def _start_response_from_row(row: dict, questions: List[dict], include_answers: bool) -> dict:
    """/practice/start response for a session already stored (a retried start)."""
    import learning_sessions as ls
    qs = questions if include_answers else ls.strip_answers(questions)
    st = ls.public_session(row)
    return {"questions": qs, "count": len(qs), "source": row.get("source"), "session_id": row.get("session_id"),
            "scored_count": sum(1 for q in qs if q.get("mode") != "sentence_usage"), "new_limit_reached": False,
            "revision": st["revision"], "session_status": st["status"], "next_position": st["next_position"],
            "already_started": True}


@api.post("/practice/start")
async def practice_start(
    source: str = Query("mission"),
    ref: Optional[str] = None,
    mode: Optional[str] = None,
    audio: bool = Query(True),
    request_id: Optional[str] = Query(None, max_length=64,
                                      description="Client id for this start; a retry returns the same session"),
    include_answers: bool = Query(True, description="Older apps: true. Current apps send false."),
    user: dict = Depends(get_current_user),
    clock=Depends(user_clock),
):
    """Build a practice set. Starting (or abandoning) a session never changes
    progress; only answers submitted to /practice/answer do.

    With PostgreSQL (repo.ATOMIC_SESSIONS, migration 015) the session is stored with its
    ordered questions so it can be resumed on any device (/practice/sessions/...). A
    retry with the same `request_id` returns the stored session instead of a new one.
    `include_answers=false` leaves the correct answers out of the questions (the answer
    response carries them)."""
    import learning_sessions as ls
    from practice_session import new_session_id
    sessions_on = getattr(repo, "ATOMIC_SESSIONS", False)
    request_id = request_id if ls.valid_request_id(request_id) else None
    if sessions_on and request_id:
        try:
            prior = await repo.find_learning_session_by_request(user["user_id"], request_id)
        except Exception as e:
            logging.getLogger("vocabist").warning("start: session lookup failed: %s", type(e).__name__)
            raise HTTPException(status_code=503, detail=SESSION_NOT_STARTED_MESSAGE)
        if prior:
            return _start_response_from_row(prior, prior.get("questions") or [], include_answers)
    pool = await all_words_cache()
    pool_by_id = {w["id"]: w for w in pool}
    plan_date = None
    mission_held_back = 0     # new words select_mission_words already left out (allowance)

    if source == "plan":
        # One activity of today's plan: only its items not yet done, in its own mode.
        st = await today_plan_state(user, clock)
        act = next((a for a in (st["progress"] or {}).get("activities", []) if a["id"] == ref), None)
        if ref and act is None and st["progress"]:
            raise HTTPException(status_code=404, detail="That activity is not in today's plan.")
        word_ids = (act["remaining_word_ids"] if act else [])[:PRACTICE_SET_SIZE]
        mode = (act or {}).get("mode") or mode
        plan_date = st["day"].isoformat()
    elif source == "path":
        # One stage of a learning path ("lp_<id>:<stage>"; default: the current stage),
        # unfinished words first, in the stage's mode. New words still count against
        # today's allowance below.
        import learning_paths as lp
        if not getattr(repo, "LEARNING_PATHS_SQL", False):
            raise HTTPException(status_code=503, detail=PATHS_UNAVAILABLE)
        path_id, _, stage_key = (ref or "").partition(":")
        row = await _owned_path(user["user_id"], path_id)
        if row.get("status") in lp.FINAL_STATUSES:
            raise HTTPException(status_code=409, detail="This path is finished.")
        sentence_ids = await _event_ids(user["user_id"], "sentence_written", "word_id",
                                        where=lambda p: p.get("uses_word"))
        prog_all = {p["word_id"]: p for p in await repo.get_all_progress(user["user_id"]) if p.get("word_id")}
        pick = lp.stage_practice_ids(row, stage_key or None, set(pool_by_id), prog_all, sentence_ids)
        if stage_key and pick["stage"] is None:
            raise HTTPException(status_code=404, detail="That stage has no practice.")
        word_ids = pick["word_ids"][:PRACTICE_SET_SIZE]
        mode = mode or pick["mode"]
    elif source == "new":
        sel = await select_mission_words(user, clock)
        word_ids = sel["new_ids"]          # already capped by today's remaining allowance
        mission_held_back = sel["new_held_back"]
    elif source in ("review", "smart"):
        # Smart Review: due words, lowest predicted recall first, maintenance capped
        word_ids = await due_review_ids(user)
    elif source == "listening":
        # Listening practice: words already met (never new ones: there is no lesson card),
        # due words first, then the most recently practised. Needs audio on the device.
        word_ids = await listening_word_ids(user["user_id"]) if audio else []
    elif source == "weak":
        word_ids = await weak_word_ids(user["user_id"])
    elif source == "level" and ref and ref.upper() in ("A1", "A2", "B1", "B2", "C1", "C2"):
        lvl = ref.upper()
        prog_all = {p["word_id"]: p for p in await repo.get_all_progress(user["user_id"])}
        at_level = [w for w in pool if (w.get("cefr") or "").upper() == lvl]
        practised = sorted([w for w in at_level if w["id"] in prog_all and prog_all[w["id"]].get("status") != "MASTERED"],
                           key=lambda w: float(prog_all[w["id"]].get("mastery_score", 0) or 0))
        fresh = sorted([w for w in at_level if w["id"] not in prog_all],
                       key=lambda w: (-(w.get("academic_importance") or 0), -(w.get("frequency") or 0), w["headword"]))
        word_ids = ([w["id"] for w in practised] + [w["id"] for w in fresh])[:PRACTICE_SET_SIZE]
    elif source == "mission":
        sel = await select_mission_words(user, clock)
        word_ids = sel["due_ids"] + sel["new_ids"]
        mission_held_back = sel["new_held_back"]
    elif source == "exam" and ref:
        if ref in entitlements_for(user.get("tier"))["locked_exams"]:
            raise HTTPException(status_code=402, detail="Upgrade to Pro to practice this exam")
        word_ids = (await repo.find_published_words_by_exam_ids(ref))[:15]
    elif source == "topic" and ref:
        word_ids = (await repo.find_published_words_by_topic_ids(ref))[:15]
    elif source == "word" and ref:
        word_ids = [ref]
    elif source == "list" and ref:
        tokens = [x for x in ref.split(",") if x][:15]
        word_ids = []
        for tk in tokens:
            wid = tk if await repo.word_exists(tk) else await ensure_word(tk)
            if wid:
                if wid not in pool_by_id:
                    fresh = await repo.get_word(wid)
                    if fresh:
                        pool_by_id[wid] = fresh
                word_ids.append(wid)
    elif source == "slipping":
        word_ids = await slipping_word_ids(user["user_id"])
    elif source == "saved":
        saved_list = await repo.get_saved_words_sorted(user["user_id"])
        word_ids = saved_list[:15]
    else:
        sel = await select_mission_words(user, clock)
        word_ids = sel["due_ids"] + sel["new_ids"]
        mission_held_back = sel["new_held_back"]

    # Daily new-word limit for every source (topic, exam, list, word, saved, ...): unseen
    # words beyond today's remaining allowance are left out of the session.
    all_progress = await repo.get_all_progress(user["user_id"])
    word_ids, held_back = cap_new_words(
        word_ids, {p["word_id"] for p in all_progress}, await new_words_left(user, all_progress, clock))
    held_back += mission_held_back

    session_id = new_session_id()
    if not word_ids:
        return {"questions": [], "count": 0, "source": source, "session_id": session_id,
                "new_limit_reached": held_back > 0}

    progresses = {p["word_id"]: p for p in await repo.find_progress_by_words(
        user["user_id"], word_ids
    )}

    from practice_engine import build_question as _build_question
    now = now_utc()
    questions = []
    session_modes: List[str] = []
    unrecalled_n = 0                 # listening: words not yet recalled, to alternate their question kind
    for wid in word_ids:
        w = pool_by_id.get(wid)
        if not w:
            continue
        prog = progresses.get(wid)
        req_mode = mode
        if source == "listening" and not mode:
            # hear and spell once the word is recalled; before that, alternate between hearing
            # the word alone and hearing it in one of its stored example sentences (a word with
            # no usable sentence gets the single-word question instead)
            if (prog or {}).get("status") in ("RECALLING", "MASTERED"):
                req_mode = "listening_spelling"
            else:
                req_mode = "listening_sentence" if unrecalled_n % 2 == 1 else "listening_choice"
                unrecalled_n += 1
        q = generate_question(w, pool, prog, requested_mode=req_mode, session_modes=session_modes,
                              allow_audio=audio, now=now)
        if req_mode == "listening_sentence" and (not q or q["mode"] != "listening_sentence"):
            # no stored sentence can be used for this word: stay a listening question
            q = generate_question(w, pool, prog, requested_mode="listening_choice", session_modes=session_modes,
                                  allow_audio=audio, now=now)
        if not q:
            continue  # graceful skip: no reliable question for this word
        session_modes.append(q["mode"])
        status = (prog or {}).get("status", "NEW")
        # short lesson card first: new words in learning sessions, or words missed repeatedly
        q["teach"] = (status == "NEW" and source in TEACH_SOURCES) or bool(q.get("reinforce"))
        q["status"] = status
        # why this kind of question (adaptive choice only; never reveals the answer)
        q["why"] = question_why((q.get("metadata") or {}).get("reason_codes") or [])
        q["card"] = {
            "headword": w["headword"], "phonetic": w.get("phonetic"),
            "simple_definition": w.get("simple_definition"), "easy_meaning": w.get("easy_meaning"),
            "example": w.get("example"), "cefr": w.get("cefr"),
            "part_of_speech": w.get("part_of_speech"),
            "synonyms": w.get("synonyms", [])[:3],
        }
        questions.append(q)

    # One optional, unscored "use it" step in strengthen sessions, for a word the
    # student already recalls (writing never changes progress).
    if source in STRENGTHEN_SOURCES and questions:
        target = next((q for q in questions if q.get("status") in ("RECALLING", "MASTERED")), None)
        if target is None and source == "word":
            target = questions[0]
        if target:
            su = _build_question(pool_by_id[target["word_id"]], "sentence_usage", pool)
            if su:
                su.update({"teach": False, "status": target.get("status"), "card": target["card"]})
                questions.append(su)

    for i, q in enumerate(questions):
        q["attempt_key"] = f"{session_id}:{i}"
    extra: Dict[str, Any] = {}
    if sessions_on and questions:
        import daily_plan as dp
        questions = json.loads(json.dumps(questions, default=str))      # the stored snapshot, JSON only
        try:
            day = date.fromisoformat(plan_date) if plan_date else (await learning_day(user["user_id"], clock, now_utc()))[0]
            r = await repo.create_learning_session(
                user["user_id"], session_id, request_id, source[:40], (ref or None) and ref[:2000],
                (mode or None) and str(mode)[:40], plan_date, day, dp.tz_label(clock), questions[:ls.MAX_ITEMS])
        except Exception as e:
            logging.getLogger("vocabist").warning("create_learning_session failed: %s", type(e).__name__)
            raise HTTPException(status_code=503, detail=SESSION_NOT_STARTED_MESSAGE)
        if (r or {}).get("status") == "existing":       # a concurrent retry stored its session first
            return _start_response_from_row(r["session"], r.get("questions") or [], include_answers)
        if (r or {}).get("status") != "created":
            raise HTTPException(status_code=503, detail=SESSION_NOT_STARTED_MESSAGE)
        st = ls.public_session(r["session"])
        extra = {"revision": st["revision"], "session_status": st["status"], "next_position": st["next_position"]}
    started = {"source": source, "count": len(questions), "session_id": session_id}
    if plan_date:
        started.update({"ref": ref, "plan_date": plan_date})
    await repo.log_event(user["user_id"], "learning_session_started", started)
    out_questions = questions if include_answers else ls.strip_answers(questions)
    return {"questions": out_questions, "count": len(questions), "source": source, "session_id": session_id,
            "scored_count": sum(1 for q in questions if q["mode"] != "sentence_usage"),
            "new_limit_reached": held_back > 0, **extra}


_RECENT_ATTEMPTS: dict = {}     # (user_id, attempt_id) -> response; first line of duplicate defence
_RECENT_ATTEMPTS_MAX = 5000
# Ceilings for the other in-process dicts (process_state.py). One worker per instance today.
_COMPLETED_SESSIONS_MAX = 5000
_AUDIO_CHECK_CACHE_MAX = 5000
_HITS_MAX_USERS = 10000          # hourly-limit dicts: users with a hit in the last hour
_SPEAK_RESULTS_MAX = 2000


async def _practice_recommendations_bundle(
    uid: str, *, minutes: Optional[int], audio: bool = True, prof: Optional[Dict[str, Any]] = None,
) -> tuple[Dict[str, Any], Optional[Dict[str, Any]]]:
    """Compute practice recommendations once and return (response_payload, active_path_view)."""
    import practice_recommendations as pr
    import progress_insights as pi

    now = now_utc()
    published = await all_words_cache()
    words = {w["id"]: w for w in published if w.get("id")}
    progresses = await repo.get_all_progress(uid)
    try:
        events = pi.dedupe_answers(await repo.get_answer_events_since(uid, now - timedelta(days=30)))
    except Exception:
        events = []
    path_view = None
    if getattr(repo, "LEARNING_PATHS_SQL", False):
        try:
            active = next((r for r in await repo.list_learning_paths(uid) if r.get("status") == "active"), None)
            if active:
                if prof is None:
                    prof = await get_or_create_profile(uid)
                path_view = _path_view(active, await _path_context(uid), prof.get("daily_minutes") or 10)
        except Exception as e:
            logging.getLogger("vocabist").warning("recommendations: path unavailable: %s", type(e).__name__)
    sentence_ids = await _event_ids(uid, "sentence_written", "word_id", where=lambda p: p.get("uses_word"))
    recs = pr.recommendations(
        progresses, events, words, now, sentence_ids=sentence_ids, path=path_view,
        minutes=minutes, audio=audio,
    )
    payload = {
        "recommendations": recs[:6],
        "primary": pr.primary(recs),
        "note": "Based on your answers and reviews. Smart Review still schedules every word.",
    }
    return payload, path_view


@api.get("/home/next")
async def home_next(user: dict = Depends(get_current_user)):
    """The learning-intelligence part of Home: one evidence-based recommendation, the active
    path (if any) and one article to read next. Each part fails independently (null)."""
    log = logging.getLogger("vocabist")
    uid = user["user_id"]
    prof = await get_or_create_profile(uid)
    out: Dict[str, Any] = {"recommendation": None, "path": None, "reading": None}
    path_view: Optional[Dict[str, Any]] = None
    recs_failed = False
    try:
        recs, path_view = await _practice_recommendations_bundle(
            uid, minutes=prof.get("daily_minutes") or 10, audio=True, prof=prof,
        )
        # the active path has its own card on Home, so the recommendation is something else
        out["recommendation"] = next((r for r in recs["recommendations"] if r["kind"] != "path"), None)
    except Exception as e:
        recs_failed = True
        log.warning("home next: recommendations unavailable: %s", type(e).__name__)
    if path_view is not None:
        out["path"] = {k: path_view[k] for k in ("id", "title", "goal_name", "progress", "stages_done",
                                                "stages_total", "next_activity", "review_due")}
    elif recs_failed and getattr(repo, "LEARNING_PATHS_SQL", False):
        try:
            active = next((r for r in await repo.list_learning_paths(uid) if r.get("status") == "active"), None)
            if active:
                v = _path_view(active, await _path_context(uid), prof.get("daily_minutes") or 10)
                out["path"] = {k: v[k] for k in ("id", "title", "goal_name", "progress", "stages_done",
                                                "stages_total", "next_activity", "review_due")}
        except Exception as e:
            log.warning("home next: path unavailable: %s", type(e).__name__)
    try:
        arts = (await recommended_articles(user=user))["articles"]
        out["reading"] = arts[0] if arts else None
    except Exception as e:
        log.warning("home next: reading unavailable: %s", type(e).__name__)
    return out


@api.get("/practice/recommendations")
async def practice_recommendations(minutes: Optional[int] = Query(None, ge=1, le=120), audio: bool = True,
                                   user: dict = Depends(get_current_user)):
    """What to practise next and why, from this learner's own evidence (progress, answer
    events, Smart Review due dates, active path). Read-only; never changes progress."""
    payload, _ = await _practice_recommendations_bundle(user["user_id"], minutes=minutes, audio=audio)
    return payload


def _with_headwords(insights: dict, by_id: dict) -> dict:
    """Replace the word id lists of review_insights with small word cards."""
    out = dict(insights)
    for key in ("needs_attention", "recently_mastered", "forget_soon"):
        if "word_ids" in out.get(key, {}):
            sec = dict(out[key])
            sec["words"] = [{"word_id": wid, "headword": (by_id.get(wid) or {}).get("headword") or wid}
                            for wid in sec.pop("word_ids")]
            out[key] = sec
    return out


@api.get("/practice/overview")
async def practice_overview(user: dict = Depends(get_current_user), clock=Depends(user_clock)):
    """Counts for the Practice tab (read-only, real data only)."""
    sel = await select_mission_words(user, clock)
    progresses = await repo.get_all_progress(user["user_id"])
    now = now_utc()
    bd = smart_review.breakdown(progresses, now)
    ins = smart_review.review_insights(progresses, now)
    weak = await weak_word_ids(user["user_id"], limit=1000)
    saved = await repo.get_saved_words_sorted(user["user_id"])
    return {
        "new_available": sel["new_count"],
        "reviews": {"due": bd["due"], "overdue": bd["overdue"], "learning_due": bd["learning_due"],
                    "maintenance_due": bd["maintenance_due"], "maintenance_today": bd["maintenance_today"],
                    # model estimates for the review card (Smart Review)
                    "estimated_minutes": ins["estimated_minutes"],
                    "needs_attention": ins["needs_attention"]["count"],
                    "forget_soon": ins["forget_soon"]["count"]},
        "weak_count": len(weak),
        "saved_count": len(saved),
        "practised_count": sum(1 for p in progresses if int(p.get("times_seen", 0) or 0) > 0),
    }


@api.post("/practice/answer")
async def practice_answer(body: AnswerBody, user: dict = Depends(get_current_user)):
    """Record one answer through the existing adaptive engine.

    * Scored on the server when `answer` is sent (question rebuilt
      deterministically); the legacy `correct` flag is used only otherwise.
    * A repeated `attempt_id` returns the recorded result without touching
      progress or XP again (in-process cache, then the persisted answer events).
    """
    from practice_engine import UNSCORED_MODES, rebuild_question, score_answer
    from practice_session import find_attempt, session_started_at, valid_attempt_id, valid_session_id

    if body.mode in UNSCORED_MODES:
        raise HTTPException(status_code=400, detail="This exercise is not scored")
    uid = user["user_id"]
    sid = body.session_id if valid_session_id(body.session_id) else None
    aid = body.attempt_id if valid_attempt_id(body.attempt_id) else None
    now = now_utc()

    if aid:
        cached = _RECENT_ATTEMPTS.get((uid, aid))
        if cached:
            return {**cached, "duplicate": True}
        if sid and not getattr(repo, "ATOMIC_ANSWERS", False):   # the database checks attempts itself
            since = session_started_at(sid, now)
            try:
                prior = find_attempt(await repo.get_answer_events_since(uid, since), sid, aid) if since else None
            except Exception:
                prior = None
            if prior:
                return await _recorded_result(uid, body.word_id, prior.get("props") or {})

    word_meta = await repo.get_word(body.word_id)
    if not word_meta:
        raise HTTPException(status_code=404, detail="Word not found")

    # The server always decides correctness. A client-sent `correct` flag is
    # ignored (older app versions that only send it are asked to update).
    if body.answer is None:
        raise HTTPException(status_code=422, detail="Please update Vocabist to keep practising.")
    if not body.answer.strip():
        # an empty or whitespace-only submission is not an answer: nothing is scored or recorded
        raise HTTPException(status_code=422, detail="Type an answer first.")
    q = rebuild_question(word_meta, body.mode, await all_words_cache())
    if not q:
        raise HTTPException(status_code=409, detail="This question can no longer be checked. It was skipped.")
    correct = score_answer(q, body.answer, body.response_time_ms)["correct"]
    correct_answer = q["answer"]
    if not correct and body.answer in (q.get("options") or []):
        body._confused_with = await _confused_word_id(body.answer, body.word_id, correct_answer)
    clock = await body_clock(user, body)
    day, _, _ = await learning_day(uid, clock, now)

    if aid and not getattr(repo, "ATOMIC_ANSWERS", False):
        # Two identical requests in flight: the second waits and gets the recorded result.
        # (Repositories without record_answer only: with PostgreSQL the database
        # serialises them and answers the second from the record.)
        lock = _ATTEMPT_LOCKS.setdefault((uid, aid), _asyncio.Lock())
        async with lock:
            cached = _RECENT_ATTEMPTS.get((uid, aid))
            if cached:
                return {**cached, "duplicate": True}
            return await _record_answer(uid, body, word_meta, correct, correct_answer, sid, aid, now,
                                        limit=new_word_limit(user), clock=clock, day=day)
    return await _record_answer(uid, body, word_meta, correct, correct_answer, sid, aid, now,
                                limit=new_word_limit(user), clock=clock, day=day)


_ATTEMPT_LOCKS: dict = {}
_NEW_WORD_LOCKS: dict = {}    # user_id -> lock (repositories without start_new_word only; one process)
NEW_WORD_LIMIT_MESSAGE = "You've reached today's new-word limit. This word will be waiting for you tomorrow."
ANSWER_NOT_SAVED_MESSAGE = "Your answer could not be saved right now. Please try again."


def _new_word_lock(uid: str):
    if len(_NEW_WORD_LOCKS) > 5000:
        for k, lk in list(_NEW_WORD_LOCKS.items()):
            if not lk.locked():
                _NEW_WORD_LOCKS.pop(k, None)
    return _NEW_WORD_LOCKS.setdefault(uid, _asyncio.Lock())


async def _recorded_result(uid: str, word_id: str, p: dict) -> dict:
    """Response for an attempt that was already recorded (retry / double submit).
    `xp_gain` is the XP added by this request (0); `xp_awarded` is the XP the attempt
    earned when it was recorded (null if it was recorded before XP was stored with it)."""
    cur = await repo.get_word_progress(uid, word_id) or {}
    xp = p.get("xp_gain")
    return {"duplicate": True, "correct": bool(p.get("correct")), "correct_answer": p.get("correct_answer"),
            "xp_awarded": int(xp) if isinstance(xp, (int, float)) else None,
            "status": cur.get("status", p.get("status_after")),
            "mastery_score": cur.get("mastery_score", p.get("mastery_after")),
            "confidence_score": cur.get("confidence_score"), "difficulty": cur.get("difficulty"),
            "xp_gain": 0, "just_mastered": False, "reason_codes": [],
            "next_review_at": ensure_aware(cur["next_review_at"]).isoformat() if cur.get("next_review_at") else None,
            "rating": p.get("rating"), "stage": smart_review.stage_of(cur) if cur else None}


def _progress_update(uid, body, prev, correct, word_meta, now, aid) -> dict:
    """One answer's progress update (smart_review.review_update). The fuzz key makes a
    retried attempt get the same due date on every instance."""
    return smart_review.review_update(
        prev, correct, body.response_time_ms, word_meta, now, mode=body.mode,
        hint_used=bool(getattr(body, "hint_used", False)), self_rating=getattr(body, "self_rating", None),
        fuzz_key=f"{uid}:{body.word_id}:{aid or now.isoformat()}")


async def _confused_word_id(chosen: str, word_id: str, correct_answer: Any) -> Optional[str]:
    """The published word whose headword is the option the learner chose by mistake
    (only option questions whose options are words; definitions never match)."""
    key = normalize_headword(chosen)
    if not key or key == normalize_headword(str(correct_answer or "")):
        return None
    for w in await all_words_cache():
        if w.get("id") != word_id and normalize_headword(w.get("headword")) == key:
            return w["id"]
    return None


def _answer_props(body, correct, correct_answer, sid, aid, prev, updated, day, clock) -> dict:
    """The answer_submitted event payload (same fields on every path)."""
    import daily_plan as dp
    return {
        "word_id": body.word_id, "correct": correct, "mode": body.mode,
        "session_id": sid, "attempt_id": aid, "correct_answer": correct_answer,
        "mastery_before": round(float((prev or {}).get("mastery_score", 0) or 0), 1),
        "mastery_after": round(float(updated["mastery_score"]), 1),
        "status_before": (prev or {}).get("status", "NEW"), "status_after": updated["status"],
        # Recorded for future analysis (e.g. implausibly fast answers); not used for decisions yet.
        "response_time_ms": max(0, min(int(body.response_time_ms or 0), 600_000)),
        # The learning day of this answer (kept if they later travel); see daily_plan.event_local_day.
        "local_date": day.isoformat(),
        # The clock it was given in, for its calendar day (daily_plan.event_calendar_day).
        "tz": dp.tz_label(clock),
        # First answer on this word = a new word started on that learning day (allowance).
        "new_word": prev is None,
        # Smart Review: the FSRS rating this answer was given and the skill it showed
        "rating": updated.get("srs_rating"), "skill": smart_review.skill_of(body.mode),
        **({"confused_with": body._confused_with} if getattr(body, "_confused_with", None) else {}),
    }


def _answer_result(correct, correct_answer, updated, xp_gain, just_mastered) -> dict:
    return {"correct": correct, "correct_answer": correct_answer,
            "status": updated["status"], "mastery_score": updated["mastery_score"],
            "confidence_score": updated["confidence_score"], "difficulty": updated["difficulty"],
            "xp_gain": xp_gain, "xp_awarded": xp_gain, "just_mastered": just_mastered,
            "reason_codes": updated["last_reason_codes"],
            "next_review_at": updated["next_review_at"].isoformat(), "duplicate": False,
            "rating": updated.get("srs_rating"), "stage": smart_review.stage_of(updated)}


def _remember_attempt(uid, aid, result) -> None:
    if aid:
        # oldest entries go first; the rest keep protecting retries (the database unique index
        # on the attempt id stays the authority)
        bounded_put(_RECENT_ATTEMPTS, (uid, aid), {**result, "xp_gain": 0, "just_mastered": False},
                    _RECENT_ATTEMPTS_MAX)
        prune_unlocked(_ATTEMPT_LOCKS, _RECENT_ATTEMPTS_MAX)


async def _record_answer(uid, body, word_meta, correct, correct_answer, sid, aid, now,
                         limit: Optional[int] = None, clock=0, day=None) -> dict:
    """First answer on an unseen word makes it a new word for today.

    PostgreSQL repositories (repo.ATOMIC_NEW_WORDS) decide that in the database:
    public.start_new_word checks the allowance and writes the progress row and the answer
    in one transaction under a per-user lock, so several API instances cannot exceed it
    (migration 012). If the database cannot decide, the answer is refused (503) and no
    slot is granted. Other repositories (MongoDB, tests) use an in-process lock, which is
    correct for one API process only."""
    import daily_plan as dp
    if day is None:
        day = dp.local_day(now, clock)
    if getattr(repo, "ATOMIC_ANSWERS", False):
        return await _record_answer_atomic(uid, body, word_meta, correct, correct_answer, sid, aid, now,
                                           limit, clock, day)
    prev = await repo.get_word_progress(uid, body.word_id)
    if prev is None and getattr(repo, "ATOMIC_NEW_WORDS", False):
        return await _start_new_word_atomic(uid, body, word_meta, correct, correct_answer, sid, aid, now,
                                            limit, clock, day)
    if prev is None and limit is not None:
        async with _new_word_lock(uid):
            prev = await repo.get_word_progress(uid, body.word_id)
            if prev is None:
                # Same rule as every other endpoint: words started on this learning day
                # (daily_plan.first_learning_days).
                used = dp.new_words_started(day, await repo.get_answer_events_since(uid, now - EVENT_WINDOW),
                                            await repo.get_all_progress(uid), clock)
                if used >= limit:
                    raise HTTPException(status_code=409, detail=NEW_WORD_LIMIT_MESSAGE)
            return await _apply_answer(uid, body, word_meta, correct, correct_answer, sid, aid, now, prev, clock, day)
    return await _apply_answer(uid, body, word_meta, correct, correct_answer, sid, aid, now, prev, clock, day)


ANSWER_ATTEMPTS = 5   # re-read and recompute when another answer on the word landed first
SESSION_ITEM_MISMATCH_MESSAGE = "This question is not part of this session any more. Please reopen the session."
SESSION_CLOSED_MESSAGE = "This session is already finished."


async def _record_answer_atomic(uid, body, word_meta, correct, correct_answer, sid, aid, now,
                                limit, clock, day) -> dict:
    """Every scored answer through public.record_answer (migration 013): the progress
    update, the answer event with its XP (the ledger row, unique per attempt id), the XP
    balance and, for a new word, the daily allowance, in one transaction.

    The update is computed here from the progress row just read; the database applies it
    only if the row still has the same number of answers, otherwise ('stale') it is read
    and computed again. A repeated attempt id is answered from the recorded event on
    every instance. If the database cannot decide, nothing is recorded and the request
    fails with 503 (retrying the same attempt is safe)."""
    import learning_sessions as ls
    log = logging.getLogger("vocabist")
    # A stored session (migration 015): the answer also marks its item, in the same
    # transaction. Sessions from before 015 have no row and use record_answer alone.
    position = ls.position_of(sid, aid) if getattr(repo, "ATOMIC_SESSIONS", False) else None
    for _ in range(ANSWER_ATTEMPTS):
        try:
            prev = await repo.get_word_progress(uid, body.word_id)
        except Exception as e:
            log.warning("record_answer: progress read failed: %s", type(e).__name__)
            raise HTTPException(status_code=503, detail=ANSWER_NOT_SAVED_MESSAGE)
        updated = _progress_update(uid, body, prev, correct, word_meta, now, aid)
        doc = {"user_id": uid, "word_id": body.word_id, **smart_review.storable(updated)}
        if not prev:
            doc["created_at"] = now
        just_mastered = updated["status"] == "MASTERED" and not (prev and prev.get("status") == "MASTERED")
        xp_gain = 10 if correct else 2
        props = _answer_props(body, correct, correct_answer, sid, aid, prev, updated, day, clock)
        expected = int(prev.get("times_seen") or 0) if prev else None
        try:
            r = None
            if position is not None:
                r = await repo.record_session_answer(uid, sid, position, body.word_id, aid, day, limit, expected,
                                                     doc, props, xp_gain, just_mastered)
                if (r or {}).get("status") == "no_session":
                    position, r = None, None
            if r is None:
                r = await repo.record_answer(uid, body.word_id, aid, day, limit, expected, doc, props,
                                             xp_gain, just_mastered)
        except Exception as e:
            log.warning("record_answer failed: %s", type(e).__name__)
            raise HTTPException(status_code=503, detail=ANSWER_NOT_SAVED_MESSAGE)
        status = (r or {}).get("status")
        session_state = ls.public_session(r["session"]) if isinstance((r or {}).get("session"), dict) else None
        if status == "mismatch":
            raise HTTPException(status_code=409, detail=SESSION_ITEM_MISMATCH_MESSAGE)
        if status == "session_closed":
            raise HTTPException(status_code=409, detail=SESSION_CLOSED_MESSAGE)
        if status == "recorded":
            result = _answer_result(correct, correct_answer, updated, xp_gain, just_mastered)
            if session_state:
                result["session"] = session_state
            _remember_attempt(uid, aid, result)
            return result
        if status == "duplicate":
            out = await _recorded_result(uid, body.word_id, (r or {}).get("prior") or {})
            if session_state:
                out["session"] = session_state
            return out
        if status == "limit":
            raise HTTPException(status_code=409, detail=NEW_WORD_LIMIT_MESSAGE)
        if status != "stale":
            log.warning("record_answer: unexpected result")
            raise HTTPException(status_code=503, detail=ANSWER_NOT_SAVED_MESSAGE)
    log.warning("record_answer: still stale after %d attempts", ANSWER_ATTEMPTS)
    raise HTTPException(status_code=503, detail=ANSWER_NOT_SAVED_MESSAGE)


async def _start_new_word_atomic(uid, body, word_meta, correct, correct_answer, sid, aid, now,
                                 limit, clock, day) -> dict:
    log = logging.getLogger("vocabist")
    updated = _progress_update(uid, body, None, correct, word_meta, now, aid)
    doc = {"user_id": uid, "word_id": body.word_id, **smart_review.storable(updated), "created_at": now}
    props = _answer_props(body, correct, correct_answer, sid, aid, None, updated, day, clock)
    try:
        r = await repo.start_new_word(uid, body.word_id, day, limit, doc, props, aid)
    except Exception as e:
        log.warning("start_new_word failed: %s", type(e).__name__)
        raise HTTPException(status_code=503, detail=ANSWER_NOT_SAVED_MESSAGE)
    status = (r or {}).get("status")
    if status == "limit":
        raise HTTPException(status_code=409, detail=NEW_WORD_LIMIT_MESSAGE)
    if status == "duplicate":
        return await _recorded_result(uid, body.word_id, (r or {}).get("prior") or {})
    if status == "exists":
        # Started meanwhile (another request or instance): an ordinary answer now.
        prev = await repo.get_word_progress(uid, body.word_id)
        if prev is None:
            raise HTTPException(status_code=503, detail=ANSWER_NOT_SAVED_MESSAGE)
        return await _apply_answer(uid, body, word_meta, correct, correct_answer, sid, aid, now, prev, clock, day)
    if status != "started":
        log.warning("start_new_word: unexpected result")
        raise HTTPException(status_code=503, detail=ANSWER_NOT_SAVED_MESSAGE)
    xp_gain = 10 if correct else 2
    dup_xp = False
    xp_failed = False
    try:
        if aid and hasattr(repo, "award_xp_idempotent"):
            xp_res = await repo.award_xp_idempotent(uid, xp_gain, aid)
            dup_xp = bool((xp_res or {}).get("duplicate"))
        else:
            await repo.increment_user_xp(uid, xp_gain)      # after the commit; the answer is already saved
    except ValueError as e:
        raise HTTPException(status_code=409, detail="Attempt ID conflict") from e
    except Exception as e:
        xp_failed = True
        log.warning("xp increment failed after a new word was saved: %s", type(e).__name__)
    result = _answer_result(correct, correct_answer, updated, 0 if (dup_xp or xp_failed) else xp_gain, False)
    if xp_failed:
        result["xp_pending"] = True
        return result
    if dup_xp:
        result["duplicate"] = True
        result["xp_awarded"] = xp_gain
    _remember_attempt(uid, aid, result)
    return result


async def _apply_answer(uid, body, word_meta, correct, correct_answer, sid, aid, now, prev, clock=0, day=None) -> dict:
    import daily_plan as dp
    day = day or dp.local_day(now, clock)
    updated = _progress_update(uid, body, prev, correct, word_meta, now, aid)
    updated_full = {"user_id": uid, "word_id": body.word_id, **smart_review.storable(updated)}
    if not prev:
        updated_full["created_at"] = now
        updated_full["first_learning_day"] = day.isoformat()     # the word's new-word day, set once
    elif prev.get("first_learning_day"):
        updated_full["first_learning_day"] = str(prev["first_learning_day"])[:10]   # kept as recorded
    was_mastered = bool(prev and prev.get("status") == "MASTERED")
    await repo.upsert_word_progress(uid, body.word_id, updated_full)
    xp_gain = 10 if correct else 2
    dup_xp = False
    if aid and hasattr(repo, "award_xp_idempotent"):
        try:
            xp_res = await repo.award_xp_idempotent(uid, xp_gain, aid)
        except ValueError as e:
            raise HTTPException(status_code=409, detail="Attempt ID conflict") from e
        dup_xp = bool((xp_res or {}).get("duplicate"))
    else:
        await repo.increment_user_xp(uid, xp_gain)

    if dup_xp:
        result = _answer_result(correct, correct_answer, updated, 0, False)
        result["duplicate"] = True
        result["xp_awarded"] = xp_gain
        _remember_attempt(uid, aid, result)
        return result

    just_mastered = updated["status"] == "MASTERED" and not was_mastered
    if just_mastered:
        await repo.log_event(uid, "word_mastered", {"word_id": body.word_id})
    await repo.log_event(uid, "answer_submitted",
                         _answer_props(body, correct, correct_answer, sid, aid, prev, updated, day, clock))

    result = _answer_result(correct, correct_answer, updated, xp_gain, just_mastered)
    _remember_attempt(uid, aid, result)
    return result


_COMPLETED_SESSIONS: dict = {}   # (user_id, session_id) -> response


_COMPLETE_LOCKS: dict = {}


@api.post("/practice/complete")
async def practice_complete(body: SessionCompleteBody, user: dict = Depends(get_current_user)):
    """Finish a session. The summary and the stored study session use only
    answers the server recorded for that session; completing the same session
    twice does not count it twice. Without a valid session id nothing is
    recorded (client-sent counts are never trusted)."""
    from practice_session import valid_session_id
    uid = user["user_id"]
    sid = body.session_id if valid_session_id(body.session_id) else None
    if not sid:
        prof = await get_or_create_profile(uid)
        return {"streak": prof.get("streak", 0), "longest_streak": prof.get("longest_streak", 0),
                "summary": None, "recorded": False}
    if getattr(repo, "ATOMIC_COMPLETION", False):
        return await _complete_session_atomic(body, user, uid, sid)
    prune_unlocked(_COMPLETE_LOCKS, _COMPLETED_SESSIONS_MAX)
    lock = _COMPLETE_LOCKS.setdefault((uid, sid), _asyncio.Lock())
    async with lock:
        return await _complete_session(body, user, uid, sid)


COMPLETION_NOT_SAVED_MESSAGE = "Your session could not be finished right now. Please try again."


def _completion_response(res: dict, already: bool) -> dict:
    out = {"streak": int(res.get("streak") or 0), "longest_streak": int(res.get("longest_streak") or 0),
           "summary": res.get("summary"), "recorded": True, "completed_at": res.get("completed_at")}
    if "day_counted" in res:
        out["day_counted"] = bool(res["day_counted"])
    if already:
        out["already_completed"] = True
    return out


async def _complete_session_atomic(body: SessionCompleteBody, user: dict, uid: str, sid: str) -> dict:
    """Finish a session through public.complete_session (migration 014): the streak,
    the study_sessions row and the completion event are written once per (student,
    session id), in one transaction, on every API instance. A retry (any instance, after
    a restart or an unknown response) returns the stored result, with its original
    completed_at. Eligibility and the learning day are decided here, from this
    student's recorded answers only (never client counts); if they cannot be read, or
    the database cannot decide, nothing is written and the request fails with 503."""
    import daily_plan as dp
    from practice_session import session_events, session_started_at, summarize_session
    log = logging.getLogger("vocabist")
    now = now_utc()
    since = session_started_at(sid, now)
    try:
        events = session_events(await repo.get_answer_events_since(uid, since), sid) if since else []
        words = {w["id"]: w for w in await repo.find_words_by_ids(
            list({(e.get("props") or {}).get("word_id") for e in events} - {None}))} if events else {}
        prof = await get_or_create_profile(uid)
    except Exception as e:
        log.warning("complete_session: answers unavailable: %s", type(e).__name__)
        raise HTTPException(status_code=503, detail=COMPLETION_NOT_SAVED_MESSAGE)
    summary = summarize_session(events, words)
    if summary["answered"] == 0:
        # Nothing recorded by this student in this session (not started, empty, expired
        # or someone else's id): not a study session, nothing is written.
        return {"streak": prof.get("streak", 0), "longest_streak": prof.get("longest_streak", 0),
                "summary": summary, "recorded": False}

    result: Dict[str, Any] = {"summary": summary}
    if body.tz_offset is None and body.tz is None:
        # Older apps: server date, any recorded session counts (unchanged rule).
        day, counted = date.today(), True
    else:
        tz = await body_clock(user, body)
        try:
            day, answers, plans = await learning_day(uid, tz, now)
        except Exception as e:
            log.warning("complete_session: learning day unavailable: %s", type(e).__name__)
            raise HTTPException(status_code=503, detail=COMPLETION_NOT_SAVED_MESSAGE)
        todays_plan = dp.pick_stored_plan(plans, day)
        plan_total = sum(len(a.get("word_ids", [])) for a in todays_plan["activities"]) if todays_plan else None
        counted = dp.day_qualifies(dp.distinct_words_by_day(answers, tz).get(day, 0), plan_total)
        result["day_counted"] = counted
    import learning_sessions as ls
    try:
        if getattr(repo, "ATOMIC_SESSIONS", False):   # also closes the stored session (015)
            r = await repo.complete_learning_session(uid, sid, day, counted, summary["answered"], summary["correct"],
                                                     body.duration_ms, body.source, result)
        else:
            r = await repo.complete_session(uid, sid, day, counted, summary["answered"], summary["correct"],
                                            body.duration_ms, body.source, result)
    except Exception as e:
        log.warning("complete_session failed: %s", type(e).__name__)
        raise HTTPException(status_code=503, detail=COMPLETION_NOT_SAVED_MESSAGE)
    status = (r or {}).get("status")
    stored = ls.public_session(r["session"]) if isinstance((r or {}).get("session"), dict) else None
    if status == "completed" and isinstance(r.get("result"), dict):
        return {**_completion_response(r["result"], already=False), **({"session": stored} if stored else {})}
    if status == "duplicate":
        prior = (r or {}).get("prior") or {}
        if isinstance(prior.get("result"), dict):
            return {**_completion_response(prior["result"], already=True), **({"session": stored} if stored else {})}
        # Completed before migration 014 (no stored result): report the current streak.
        prof = await get_or_create_profile(uid)
        return {"streak": prof.get("streak", 0), "longest_streak": prof.get("longest_streak", 0),
                "summary": summary, "recorded": True, "already_completed": True}
    log.warning("complete_session: unexpected result")
    raise HTTPException(status_code=503, detail=COMPLETION_NOT_SAVED_MESSAGE)


# ---------------------------------------------------------------------------
# resumable sessions (migration 015): continue on any device
# ---------------------------------------------------------------------------

SESSION_NOT_LOADED_MESSAGE = "Your session could not be loaded right now. Please try again."
SESSION_NOT_FOUND_MESSAGE = "This session could not be found."


class SessionSkipBody(BaseModel):
    position: int = Field(ge=0, le=99)
    # Informational: skips commute (an item is skipped once; an answered item is kept).
    expected_revision: Optional[int] = Field(default=None, ge=1)


class SessionAbandonBody(BaseModel):
    # Required to discard: the revision the student last saw. A newer revision means
    # progress was made elsewhere, and the request is refused (409) with the state.
    expected_revision: Optional[int] = Field(default=None, ge=1)


def _sessions_on() -> bool:
    return bool(getattr(repo, "ATOMIC_SESSIONS", False))


def _checked_session_id(session_id: str) -> str:
    from practice_session import valid_session_id
    if not _sessions_on() or not valid_session_id(session_id):
        raise HTTPException(status_code=404, detail=SESSION_NOT_FOUND_MESSAGE)
    return session_id


async def _session_call(coro):
    try:
        return await coro
    except HTTPException:
        raise
    except Exception as e:
        logging.getLogger("vocabist").warning("learning session call failed: %s", type(e).__name__)
        raise HTTPException(status_code=503, detail=SESSION_NOT_LOADED_MESSAGE)


@api.get("/practice/sessions/active")
async def practice_session_active(user: dict = Depends(get_current_user)):
    """The student's most recently used unfinished session with at least one answer
    (null if none). Items not answered yet come without their answers."""
    import learning_sessions as ls
    if not _sessions_on():
        return {"session": None, "stored_sessions": False}
    row = await _session_call(repo.get_active_learning_session(user["user_id"]))
    return {"session": ls.public_session(row, row.get("questions") or []) if row else None, "stored_sessions": True}


@api.get("/practice/sessions/{session_id}")
async def practice_session_get(session_id: str, user: dict = Depends(get_current_user)):
    """One of the student's sessions (any status). Another student's id is not found."""
    import learning_sessions as ls
    sid = _checked_session_id(session_id)
    row = await _session_call(repo.get_learning_session(user["user_id"], sid))
    if not row:
        raise HTTPException(status_code=404, detail=SESSION_NOT_FOUND_MESSAGE)
    return {"session": ls.public_session(row, row.get("questions") or [])}


@api.post("/practice/sessions/{session_id}/resume")
async def practice_session_resume(session_id: str, user: dict = Depends(get_current_user)):
    """Continue a session: the original questions in their order, the recorded answers
    and the next unanswered item. Records activity (server time, at most once a
    minute); never changes answers, XP or streaks. A finished session comes back with
    its status and stored completion result."""
    import learning_sessions as ls
    sid = _checked_session_id(session_id)
    r = await _session_call(repo.touch_learning_session(user["user_id"], sid))
    if (r or {}).get("status") != "ok":
        raise HTTPException(status_code=404, detail=SESSION_NOT_FOUND_MESSAGE)
    return {"session": ls.public_session(r["session"], r.get("questions") or [])}


@api.post("/practice/sessions/{session_id}/skip")
async def practice_session_skip(session_id: str, body: SessionSkipBody, user: dict = Depends(get_current_user)):
    """Pass an item without an answer (an unscored step, or a question the app skipped).
    Idempotent; an answered item stays answered. Awards nothing."""
    import learning_sessions as ls
    sid = _checked_session_id(session_id)
    r = await _session_call(repo.skip_session_item(user["user_id"], sid, body.position))
    status = (r or {}).get("status")
    if status == "no_session":
        raise HTTPException(status_code=404, detail=SESSION_NOT_FOUND_MESSAGE)
    if status == "mismatch":
        raise HTTPException(status_code=422, detail="That question is not part of this session.")
    if status == "session_closed":
        raise HTTPException(status_code=409, detail={"message": SESSION_CLOSED_MESSAGE,
                                                     "session": ls.public_session(r["session"])})
    if status != "ok":
        raise HTTPException(status_code=503, detail=SESSION_NOT_LOADED_MESSAGE)
    return {"session": ls.public_session(r["session"])}


@api.post("/practice/sessions/{session_id}/abandon")
async def practice_session_abandon(session_id: str, body: SessionAbandonBody, user: dict = Depends(get_current_user)):
    """Discard an unfinished session (it is no longer offered to continue). Answers, XP
    and streaks already recorded stay. Needs the current revision (409 otherwise)."""
    import learning_sessions as ls
    sid = _checked_session_id(session_id)
    r = await _session_call(repo.abandon_learning_session(user["user_id"], sid, body.expected_revision))
    status = (r or {}).get("status")
    if status == "no_session":
        raise HTTPException(status_code=404, detail=SESSION_NOT_FOUND_MESSAGE)
    if status == "abandoned":
        return {"session": ls.public_session(r["session"])}
    if status == "conflict":
        raise HTTPException(status_code=409, detail={
            "message": "This session changed on another device. Refresh to see it.",
            "session": ls.public_session(r["session"])})
    if status == "completed":
        raise HTTPException(status_code=409, detail={"message": SESSION_CLOSED_MESSAGE,
                                                     "session": ls.public_session(r["session"])})
    raise HTTPException(status_code=503, detail=SESSION_NOT_LOADED_MESSAGE)


async def _complete_session(body: SessionCompleteBody, user: dict, uid: str, sid: str) -> dict:
    from practice_session import session_events, session_started_at, summarize_session
    summary = None
    if sid:
        done = _COMPLETED_SESSIONS.get((uid, sid))
        if done:
            return {**done, "already_completed": True}
        since = session_started_at(sid, now_utc())
        try:
            if since:
                completed = [e for e in await repo.get_events_since(uid, "learning_session_completed", since)
                             if (e.get("props") or {}).get("session_id") == sid]
                events = session_events(await repo.get_answer_events_since(uid, since), sid)
            else:
                completed, events = [], []
        except Exception:
            completed, events = [], None
        if events is not None:
            words = {w["id"]: w for w in await repo.find_words_by_ids(
                list({(e.get("props") or {}).get("word_id") for e in events} - {None}))} if events else {}
            summary = summarize_session(events, words)
        if completed:
            prof = await get_or_create_profile(uid)
            res = {"streak": prof.get("streak", 0), "longest_streak": prof.get("longest_streak", 0),
                   "summary": summary, "already_completed": True}
            bounded_put(_COMPLETED_SESSIONS, (uid, sid), res, _COMPLETED_SESSIONS_MAX)
            return res
        if summary is None:
            # recorded answers could not be read: never fall back to client counts
            raise HTTPException(status_code=503, detail="Your session could not be finished right now. Please try again.")
        if summary is not None:
            if summary["answered"] == 0:
                # nothing was recorded: not a study session, streak untouched
                prof = await get_or_create_profile(uid)
                return {"streak": prof.get("streak", 0), "longest_streak": prof.get("longest_streak", 0),
                        "summary": summary, "recorded": False}
            body.answered, body.correct = summary["answered"], summary["correct"]
    result = await _complete_session_legacy(body, user)
    result["recorded"] = True
    if sid:
        result["summary"] = summary
        bounded_put(_COMPLETED_SESSIONS, (uid, sid), {**result}, _COMPLETED_SESSIONS_MAX)
    return result


async def _complete_session_legacy(body: SessionCompleteBody, user: dict) -> dict:
    import daily_plan as dp
    prof = await get_or_create_profile(user["user_id"])
    counted = None
    if body.tz_offset is None and body.tz is None:
        # Older apps: unchanged behaviour (server date, any recorded session counts).
        today = date.today().isoformat()
        last = prof.get("last_active_date")
        # last_active_date might come back as a date object or string
        if hasattr(last, "isoformat"):
            last = last.isoformat()
        streak = prof.get("streak", 0)
        if last != today:
            yesterday = (date.today() - timedelta(days=1)).isoformat()
            streak = streak + 1 if last == yesterday else 1
        longest = max(prof.get("longest_streak", 0), streak)
    else:
        tz = await body_clock(user, body)
        try:
            day, answers, plans = await learning_day(user["user_id"], tz, now_utc())
            words_today = dp.distinct_words_by_day(answers, tz).get(day, 0)
            todays_plan = dp.pick_stored_plan(plans, day)
        except Exception:
            day = dp.local_day(now_utc(), tz)
            words_today, todays_plan = 0, None
        plan_total = sum(len(a.get("word_ids", [])) for a in todays_plan["activities"]) if todays_plan else None
        counted = dp.day_qualifies(words_today, plan_total)
        streak, longest, today = dp.next_streak(prof.get("streak", 0), prof.get("longest_streak", 0),
                                                prof.get("last_active_date"), day, counted)
    session_doc = {
        "user_id": user["user_id"], "answered": body.answered, "correct": body.correct,
        "duration_ms": body.duration_ms, "source": body.source, "created_at": now_utc(),
    }
    await repo.complete_practice_session(
        user["user_id"], streak, longest, today, session_doc
    )
    await repo.log_event(user["user_id"], "learning_session_completed",
                    {"answered": body.answered, "correct": body.correct, "source": body.source,
                     "session_id": body.session_id})
    out = {"streak": streak, "longest_streak": longest}
    if counted is not None:
        out["day_counted"] = counted
    return out

# ---------------------------------------------------------------------------
# progress
# ---------------------------------------------------------------------------

XP_PER_LEVEL = 500


@api.get("/progress")
async def progress(user: dict = Depends(get_current_user)):
    prof = await get_or_create_profile(user["user_id"])
    progresses = await repo.get_all_progress(user["user_id"])

    # Mastery distribution — real counts from user_word_progress
    dist = {"SEEN": 0, "LEARNING": 0, "RECALLING": 0, "MASTERED": 0}
    for p in progresses:
        s = p.get("status")
        if s in dist:
            dist[s] += 1

    learned = dist["LEARNING"] + dist["RECALLING"] + dist["MASTERED"]
    mastered = dist["MASTERED"]
    in_progress = dist["SEEN"] + dist["LEARNING"] + dist["RECALLING"]
    total_correct = sum(p.get("times_correct", 0) for p in progresses)
    total_answered = sum(p.get("times_correct", 0) + p.get("times_wrong", 0) for p in progresses)
    accuracy = round(100 * total_correct / total_answered) if total_answered else 0

    # Recently mastered — up to 5 most-recently mastered words
    mastered_progs = [
        p for p in progresses
        if p.get("status") == "MASTERED" and p.get("updated_at")
    ]
    mastered_progs.sort(
        key=lambda p: ensure_aware(p["updated_at"]) or now_utc(), reverse=True,
    )
    mastered_ids = [p["word_id"] for p in mastered_progs[:5]]
    mastered_words = {w["id"]: w for w in await repo.find_words_by_ids(mastered_ids)} if mastered_ids else {}
    recently_mastered = []
    for p in mastered_progs[:5]:
        w = mastered_words.get(p["word_id"])
        if w:
            recently_mastered.append({
                "word_id": w["id"],
                "headword": w["headword"],
                "cefr": w.get("cefr"),
                "mastery_score": round(float(p.get("mastery_score", 0))),
                "mastered_at": (ensure_aware(p["updated_at"]) or now_utc()).isoformat(),
            })

    # Weak areas — real per-topic breakdown with counts
    words = await repo.load_all_words_minimal()
    word_topics = {w["id"]: w.get("topic") for w in words}
    topic_data: dict = {}  # topic -> {scores, mastered, total}
    for p in progresses:
        t = word_topics.get(p["word_id"])
        if not t:
            continue
        td = topic_data.setdefault(t, {"scores": [], "mastered": 0, "total": 0})
        td["scores"].append(float(p.get("mastery_score", 0)))
        td["total"] += 1
        if p.get("status") == "MASTERED":
            td["mastered"] += 1
    topics_list = await repo.get_topics()
    topic_names = {t["slug"]: t["name"] for t in topics_list}
    weak_areas = []
    for t, td in topic_data.items():
        if td["scores"]:
            weak_areas.append({
                "topic": t,
                "name": topic_names.get(t, t.title()),
                "avg_mastery": round(sum(td["scores"]) / len(td["scores"])),
                "mastered_count": td["mastered"],
                "total_count": td["total"],
                "mastery_percent": round(100 * td["mastered"] / td["total"]) if td["total"] else 0,
            })
    weak_areas.sort(key=lambda x: x["avg_mastery"])
    # Keep top 3 weakest for weak_areas; also return all for the full picture
    weak = weak_areas[:3]

    xp = prof.get("xp", 0)
    level = xp // XP_PER_LEVEL + 1
    sessions = await repo.get_study_sessions(user["user_id"])
    study_minutes = round(sum(s.get("duration_ms", 0) for s in sessions) / 60000)

    return {
        "words_learned": learned,
        "words_mastered": mastered,
        "in_progress": in_progress,
        "accuracy": accuracy,
        "retention": accuracy,
        "streak": prof.get("streak", 0),
        "longest_streak": prof.get("longest_streak", 0),
        "xp": xp,
        "level": level,
        "xp_into_level": xp % XP_PER_LEVEL,
        "xp_per_level": XP_PER_LEVEL,
        "study_minutes": study_minutes,
        "total_sessions": len(sessions),
        "mastery_distribution": dist,
        "recently_mastered": recently_mastered,
        "weak_areas": weak,
        "cefr_level": prof.get("level"),
        "achievements": compute_achievements(learned, mastered, prof.get("longest_streak", 0)),
    }


@api.get("/home/summary")
async def home_summary(
    user: dict = Depends(get_current_user),
    clock=Depends(user_clock),
):
    """Today's goal, reviews due and the last 7 days for the Home screen.
    `tz_offset` is the app's Date.getTimezoneOffset() (minutes, UTC minus local).
    `new_words_left` is today's remaining new-word allowance (null = unlimited), the same
    value as /plan/today; it is omitted when the activity log cannot be read."""
    from home_summary import build_home_summary

    prof = await get_or_create_profile(user["user_id"])
    progresses = await repo.get_all_progress(user["user_id"])
    now = now_utc()
    try:
        day, events, _ = await learning_day(user["user_id"], clock, now)
    except Exception as e:  # activity log unavailable: say so instead of reporting zeros
        logging.getLogger("vocabist").warning("home summary: answer events unavailable: %s", type(e).__name__)   # the message can echo query values
        events, day = None, None
    out = build_home_summary(prof, progresses, events, now, clock, today=day)
    if day is not None:
        out["new_words_left"] = await new_words_left(user, progresses, clock, now, day, events)
    return out


@api.get("/progress/overview")
async def progress_overview(
    user: dict = Depends(get_current_user),
    clock=Depends(user_clock),
):
    """Everything the Progress screen shows, in one request for the signed-in student
    only. Each section degrades on its own: if the answer log cannot be read,
    activity/recall/sessions come back null instead of zero.

    The clock is the shared learning clock (user_clock: `tz` and/or `tz_offset`, as on
    /plan/today), so today's new-word allowance (`new_words_left`, null = unlimited,
    omitted when unknown) is the one /plan/today, /home/summary and practice use.
    Charts are per learning day in that clock (IANA zone: each date's own offset); see
    progress_insights for the historical time-zone rules."""
    import progress_insights as pi
    uid = user["user_id"]
    now = now_utc()
    prof = await get_or_create_profile(uid)
    progresses = await repo.get_all_progress(uid)
    published = await all_words_cache()
    by_id = {w["id"]: w for w in published}
    try:
        day, recent_answers, _ = await learning_day(uid, clock, now)
    except Exception as e:
        logging.getLogger("vocabist").warning("progress overview: learning day unavailable: %s", type(e).__name__)
        day, recent_answers = None, None
    since = pi.window_start(now, clock, today=day)

    try:
        # Two extra days: an answer's stamped learning day can be later than its
        # calendar day (travel policy), so it may sit in the first chart day.
        events = pi.dedupe_answers(await repo.get_answer_events_since(uid, since - timedelta(days=2)))
        completed = await repo.get_events_since(uid, "learning_session_completed", since)
    except Exception as e:
        logging.getLogger("vocabist").warning("progress overview: events unavailable: %s", type(e).__name__)
        events, completed = None, []
    window_events = [e for e in events or [] if (ensure_aware(e.get("created_at")) or now) >= since]
    try:
        sessions = await repo.get_study_sessions(uid)
    except Exception:
        sessions = None
    try:
        topics = await repo.get_topics()
    except Exception:
        topics = None

    try:
        reading = pi.reading_activity(await repo.get_events_since(uid, "article_completed", since))
    except Exception as e:
        logging.getLogger("vocabist").warning("progress overview: reading events unavailable: %s", type(e).__name__)
        reading = None

    counts = pi.vocabulary_counts(progresses, now)
    weak = []
    for wid in await weak_word_ids(uid, limit=6):
        p = next((x for x in progresses if x.get("word_id") == wid), None)
        w = by_id.get(wid) or {}
        if p:
            weak.append({"word_id": wid, "headword": w.get("headword") or wid, "cefr": w.get("cefr"),
                         "simple_definition": w.get("simple_definition"),
                         "reasons": pi.strengthen_reasons(p, now)})
    left_known, left = False, None
    try:
        if day is None:
            raise RuntimeError("answer log unavailable")
        left, left_known = await new_words_left(user, progresses, clock, now, day, recent_answers), True
        new_available = (await select_mission_words(user, clock))["new_count"]
    except Exception as e:
        logging.getLogger("vocabist").warning("progress overview: new-word allowance unavailable: %s", type(e).__name__)
        new_available = 0

    out = {
        "is_new_student": counts["encountered"] == 0,
        "counts": counts,
        "activity": pi.activity(events, progresses, now, clock, today=day) if events is not None else None,
        "recall": pi.recall(window_events, progresses, since, now, clock) if events is not None else None,
        "levels": pi.by_level(published, progresses),
        "topics": pi.by_topic(published, progresses, topics, now) if topics is not None else None,
        "strengthen": weak,
        "sessions": pi.recent_sessions(sessions, completed, events or [], clock) if sessions is not None else None,
        "next_step": pi.next_step(counts, weak, new_available, (prof.get("level") or "").upper()),
        "streak": {
            "current": __import__("daily_plan").current_streak(prof.get("streak"), prof.get("last_active_date"), day or date.today()),
            "longest": prof.get("longest_streak", 0),
        },
        "student_level": prof.get("level"),
        # Smart Review model estimates (labelled as such): recall chance, stages, upcoming reviews
        "memory": smart_review.memory_summary(progresses, now),
        "memory_insights": _with_headwords(smart_review.review_insights(progresses, now), by_id),
        # recognition / recall / context / listening accuracy over the same window
        "skills": pi.skill_accuracy(window_events) if events is not None else None,
        "reading": reading,
        # M1.0 milestones, XP & authoritative FSRS mastery stages (persisted by smart_review.review_update)
        "mastery_stages": {
            "SEEN": sum(1 for p in progresses if str(p.get("status") or "SEEN").upper() == "SEEN"),
            "LEARNING": sum(1 for p in progresses if str(p.get("status") or "").upper() == "LEARNING"),
            "RECALLING": sum(1 for p in progresses if str(p.get("status") or "").upper() == "RECALLING"),
            "MASTERED": sum(1 for p in progresses if str(p.get("status") or "").upper() == "MASTERED"),
        },
        "xp": int(prof.get("xp", 0) or 0),
        "achievements": compute_achievements(counts["learned"], counts["mastered"], prof.get("streak", 0)),
    }
    try:
        import adaptive_intelligence as _ai
        if events is not None:
            _adp = _ai.build_adaptive_insights(progresses, events, by_id, now)
            out["adaptive_summary"] = {
                "fsrs_authoritative": True,
                "confusion_pairs": _adp["confusion_pairs"][:5],
                "weakest_skills": _adp["weakness_model"]["weakest_skills"],
                "weak_words_count": len(_adp["weakness_model"]["weak_words"]),
                "weak_words": _adp["weakness_model"]["weak_words"][:3],
                "recommendations": _adp["recommendations"][:5],
                "insufficient_data": _adp["weakness_model"]["insufficient_data"],
                "response_time": _adp["error_summary"]["response_time"],
            }
        else:
            out["adaptive_summary"] = None
    except Exception as _e:
        logging.getLogger("vocabist").warning("progress overview: adaptive summary unavailable: %s", type(_e).__name__)
        out["adaptive_summary"] = None
    if left_known:
        out["new_words_left"] = left
    return out


# ---------------------------------------------------------------------------
# Adaptive Vocabulary Intelligence APIs (M1.1 — deterministic, FSRS-authoritative)
# ---------------------------------------------------------------------------

async def _load_adaptive_payload(user_id: str, *, minutes: int = 10, remediation_started_at: Optional[datetime] = None) -> dict:
    import adaptive_intelligence as _ai
    now = now_utc()
    since = now - timedelta(days=30)
    progresses = await repo.get_all_progress(user_id)
    published = await all_words_cache()
    by_id = {w["id"]: w for w in published}
    events = await repo.get_answer_events_since(user_id, since)
    return _ai.build_adaptive_insights(
        progresses,
        events,
        by_id,
        now,
        remediation_started_at=remediation_started_at,
        minutes=minutes,
    )


@api.get("/adaptive/insights")
async def adaptive_insights(
    minutes: int = Query(default=10, ge=3, le=60),
    user: dict = Depends(get_current_user),
):
    """Complete deterministic Adaptive Vocabulary Intelligence payload for the signed-in learner."""
    return await _load_adaptive_payload(user["user_id"], minutes=minutes)


@api.get("/adaptive/confusion-pairs")
async def adaptive_confusion_pairs(
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=20, ge=1, le=100),
    user: dict = Depends(get_current_user),
):
    """Paginated confusion pairs detected from repeated substitution history."""
    data = await _load_adaptive_payload(user["user_id"])
    pairs = data["confusion_pairs"]
    return {"total": len(pairs), "offset": offset, "limit": limit, "pairs": pairs[offset:offset + limit]}


@api.get("/adaptive/weak-words")
async def adaptive_weak_words(user: dict = Depends(get_current_user)):
    """Weak words with transparent reasons and evidence sufficiency."""
    data = await _load_adaptive_payload(user["user_id"])
    return {
        "fsrs_authoritative": True,
        "weak_words": data["weakness_model"]["weak_words"],
        "insufficient_data": data["weakness_model"]["insufficient_data"],
    }


@api.get("/adaptive/remediation")
async def adaptive_remediation(
    minutes: int = Query(default=10, ge=3, le=60),
    user: dict = Depends(get_current_user),
):
    """Personalised remediation plan pointing directly to working /session practice flows."""
    data = await _load_adaptive_payload(user["user_id"], minutes=minutes)
    return {
        "fsrs_authoritative": True,
        "recommendations": data["recommendations"],
    }


class AdaptiveSessionBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    minutes: int = Field(default=10, ge=3, le=60)
    kind: Optional[str] = Field(default=None, min_length=1, max_length=64)


@api.post("/adaptive/session/start")
async def adaptive_session_start(body: AdaptiveSessionBody, user: dict = Depends(get_current_user)):
    """Select the highest-priority deterministic mixed_adaptive practice session.

    When `kind` is explicitly provided, it must match an available recommendation
    for the signed-in learner; otherwise 404 is returned (no silent fallback).
    """
    data = await _load_adaptive_payload(user["user_id"], minutes=body.minutes)
    recs = data["recommendations"]
    if body.kind is not None:
        chosen = next((r for r in recs if r.get("kind") == body.kind), None)
        if chosen is None:
            raise HTTPException(
                status_code=404,
                detail=f"Requested remediation kind '{body.kind}' is not currently available",
            )
    else:
        chosen = recs[0] if recs else None
    if chosen is None:
        return {
            "fsrs_authoritative": True,
            "kind": "review",
            "mode": "mixed_adaptive",
            "word_ids": [],
            "href": "/session?source=smart",
            "reason": "No targeted weakness found yet; continue with Smart Review.",
        }
    return {
        "fsrs_authoritative": True,
        "kind": chosen["kind"],
        "title": chosen["title"],
        "mode": chosen.get("mode") or "mixed_adaptive",
        "word_ids": chosen.get("word_ids") or [],
        "href": chosen.get("href") or "/session?source=smart",
        "reason": chosen.get("reason"),
        "priority_reason": chosen.get("priority_reason"),
    }


@api.get("/adaptive/effectiveness")
async def adaptive_effectiveness(
    started_at: Optional[str] = None,
    user: dict = Depends(get_current_user),
):
    """Measure pre/post remediation effectiveness over a 7-day window."""
    dt = None
    if started_at is not None:
        raw = started_at.strip()
        if not raw:
            raise HTTPException(status_code=422, detail="Invalid started_at ISO timestamp")
        try:
            dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError:
            raise HTTPException(status_code=422, detail="Invalid started_at ISO timestamp")
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        if dt > now_utc():
            raise HTTPException(status_code=422, detail="started_at cannot be in the future")
    data = await _load_adaptive_payload(user["user_id"], remediation_started_at=dt)
    return data["effectiveness"]


DAILY_MINUTE_CHOICES = (5, 10, 15, 20, 30)
CEFR_CHOICES = ("A1", "A2", "B1", "B2", "C1", "C2")
REASON_CHOICES = ("School", "English test", "Competitive exams", "IELTS", "TOEFL", "SAT", "GRE", "Study abroad",
                  "Career", "Everyday English", "Academic English")


class ProfileUpdateBody(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=60)
    daily_minutes: Optional[int] = None
    level: Optional[str] = None
    reason: Optional[str] = None


# ---------------------------------------------------------------------------
# Profile photo (proposed migration 025, user_avatars). Only the signed-in owner can read,
# replace or remove their photo: no route takes a user id, and there is no public URL.
# ---------------------------------------------------------------------------
AVATAR_UNAVAILABLE = "Profile photos are not available yet. Your initials are shown instead."


class AvatarBody(BaseModel):
    image: str = Field(min_length=32, max_length=420_000)        # data URL; 300 KB decoded


def _avatar_store_missing(e: Exception) -> bool:
    text = f"{getattr(e, 'code', '')} {getattr(e, 'message', '')} {e}"
    return isinstance(e, NotImplementedError) or "user_avatars" in text or "42P01" in text or "PGRST205" in text


async def _avatar_call(fn, *args):
    try:
        return await fn(*args)
    except Exception as e:
        if _avatar_store_missing(e):
            raise HTTPException(status_code=503, detail=AVATAR_UNAVAILABLE)
        logging.getLogger("vocabist").warning("avatar store failed: %s", type(e).__name__)
        raise HTTPException(status_code=503, detail="Your photo could not be saved right now. Please try again.")


@api.get("/profile/avatar")
async def get_avatar(user: dict = Depends(get_current_user)):
    """The signed-in learner's own photo, as a data URL (the app caches it by version)."""
    import avatar_images as av
    doc = await _avatar_call(repo.get_avatar, user["user_id"])
    if not doc or not doc.get("image"):
        raise HTTPException(status_code=404, detail="No profile photo")
    b64 = base64.b64encode(doc["image"]).decode("ascii")
    return Response(
        content=json.dumps({"image": f"data:{doc['content_type']};base64,{b64}",
                            "version": av.picture_marker(doc["sha256"])}),
        media_type="application/json", headers={"Cache-Control": "private, no-store"})


@api.put("/profile/avatar", max_body_size=512 * 1024)
async def put_avatar(body: AvatarBody, user: dict = Depends(get_current_user)):
    """Replace the photo. The app sends a square JPEG/PNG/WebP (at most 1024 px, 300 KB); the bytes
    are checked here (type from the file header, size, pixel size) and stored as they are."""
    import avatar_images as av
    try:
        doc = av.parse_upload(body.image)
    except av.AvatarError as e:
        raise HTTPException(status_code=e.status, detail=str(e))
    uid = user["user_id"]
    await _avatar_call(repo.put_avatar, uid, doc)
    marker = av.picture_marker(doc["sha256"])
    await repo.update_user(uid, {"picture": marker})
    fresh = await repo.get_user_by_id(uid)
    return {"user": public_user(fresh or {**user, "picture": marker}), "version": marker}


@api.delete("/profile/avatar")
async def delete_avatar(user: dict = Depends(get_current_user)):
    """Remove the photo; initials are shown again. Repeating it is harmless."""
    uid = user["user_id"]
    try:
        await _avatar_call(repo.delete_avatar, uid)
    except HTTPException as e:
        if e.detail != AVATAR_UNAVAILABLE:
            raise
        # no photo store on this server: a Google picture can still be removed
    await repo.update_user(uid, {"picture": None})
    fresh = await repo.get_user_by_id(uid)
    return {"user": public_user(fresh or {**user, "picture": None})}


@api.patch("/profile")
async def update_profile_endpoint(body: ProfileUpdateBody, user: dict = Depends(get_current_user)):
    """Update the signed-in student's own name and learning preferences.
    Only the listed fields are accepted; plan limits are not affected."""
    uid = user["user_id"]
    prof_update: dict = {}
    if body.daily_minutes is not None:
        if body.daily_minutes not in DAILY_MINUTE_CHOICES:
            raise HTTPException(status_code=422, detail="Choose 5, 10, 15, 20 or 30 minutes")
        prof_update["daily_minutes"] = body.daily_minutes
    if body.level is not None:
        if body.level.upper() not in CEFR_CHOICES:
            raise HTTPException(status_code=422, detail="Choose a level from A1 to C2")
        prof_update["level"] = body.level.upper()
    if body.reason is not None:
        if body.reason not in REASON_CHOICES:
            raise HTTPException(status_code=422, detail="Unknown learning goal")
        prof_update["reason"] = body.reason
    name = " ".join(body.name.split()) if body.name is not None else None
    if body.name is not None and not name:
        raise HTTPException(status_code=422, detail="Name cannot be empty")
    await get_or_create_profile(uid)
    if prof_update:
        await repo.update_profile(uid, {**prof_update, "updated_at": now_utc()})
    if name:
        await repo.update_user(uid, {"name": name})
    fresh_user = await repo.get_user_by_id(uid) or user
    return {"user": public_user(fresh_user), "profile": await repo.get_profile(uid)}


class AccountDeleteBody(BaseModel):
    # Email accounts re-enter their password; Google accounts (no password)
    # type their email address instead.
    password: Optional[str] = Field(default=None, max_length=200)
    confirm_email: Optional[str] = Field(default=None, max_length=320)


@api.post("/account/delete")
async def delete_account(body: AccountDeleteBody, user: dict = Depends(get_current_user)):
    """Permanently delete the signed-in student's account and learning data.
    Ownership comes only from the session token; no other id is accepted.
    Removes: sessions, profile, subscription record, word progress, saved words,
    study sessions, analytics events, AI Coach usage, then the user; and blanks
    the user id in the local AI usage log. Vocabulary and other users are untouched."""
    import hashlib
    import rate_limit
    uid = user["user_id"]
    await rate_limit.consume(repo, "account_delete_user", uid)
    if user.get("password_hash"):
        if not body.password or not await verify_password_async(body.password, user["password_hash"]):
            raise HTTPException(status_code=403, detail="Your password is not correct.")
    else:
        if (body.confirm_email or "").strip().lower() != (user.get("email") or "").lower():
            raise HTTPException(status_code=403, detail="Type your account email to confirm.")
    audit = logging.getLogger("vocabist.audit")
    ref = hashlib.sha256(uid.encode()).hexdigest()[:16]
    try:
        removed = await repo.delete_user_account(uid)
    except Exception as e:
        audit.error('{"event": "account_delete_failed", "user_ref": "%s", "error": "%s"}', ref, type(e).__name__)
        raise HTTPException(status_code=500, detail="Your account could not be fully deleted. Please try again.")
    if await repo.get_user_by_id(uid):
        audit.error('{"event": "account_delete_incomplete", "user_ref": "%s"}', ref)
        raise HTTPException(status_code=500, detail="Your account could not be fully deleted. Please try again.")
    try:
        from ai import state_store
        removed["ai_usage_log_anonymised"] = await state_store.forget_user_usage(uid)
    except Exception as e:
        removed["ai_usage_log_anonymised"] = -1
        # the account is gone; the AI usage rows keep the user id until anonymised (ai_usage_forget_user) or pruned
        # after 90 days: logged so an operator can repeat the anonymisation
        audit.error('{"event": "ai_usage_anonymise_failed", "user_ref": "%s", "error": "%s"}', ref, type(e).__name__)
    for cache in (_RECENT_ATTEMPTS, _COMPLETED_SESSIONS, _ATTEMPT_LOCKS, _COMPLETE_LOCKS):
        for k in [k for k in cache if k and k[0] == uid]:
            cache.pop(k, None)
    for hit_map in (_sentence_hits, _translate_hits, _reply_hits, _speak_hits, _content_audio_hits):
        hit_map.pop(uid, None)
    for k in [k for k in _speak_results if k and k[0] == uid]:
        _speak_results.pop(k, None)
    audit.info('{"event": "account_deleted", "user_ref": "%s", "removed": %s}', ref, json.dumps(removed))
    return {"deleted": True, "removed": removed}


class PasswordChangeBody(BaseModel):
    current_password: str = Field(min_length=1, max_length=200)
    new_password: str = Field(min_length=6, max_length=200)

    @field_validator("new_password")
    @classmethod
    def _new_password_bytes(cls, v: str) -> str:
        return check_password_length(v)


@api.post("/auth/password")
async def change_password(body: PasswordChangeBody, request: Request, user: dict = Depends(get_current_user)):
    """Change the password of an email account (requires the current password). Every
    other session of the account is ended; this device stays signed in."""
    import rate_limit
    await rate_limit.consume(repo, "password_change_user", user["user_id"])
    if not user.get("password_hash"):
        raise HTTPException(status_code=400, detail="This account signs in with Google, so it has no password to change.")
    if not await verify_password_async(body.current_password, user["password_hash"]):
        raise HTTPException(status_code=400, detail="Your current password is not correct.")
    if body.new_password == body.current_password:
        raise HTTPException(status_code=400, detail="Choose a password you haven't used here.")
    await repo.update_user(user["user_id"], {"password_hash": await hash_password_async(body.new_password)})
    import session_tokens
    keep = session_tokens.hash_token(request.headers.get("Authorization", "")[7:].strip())
    try:
        await repo.delete_user_sessions_except(user["user_id"], keep)
    except Exception as e:      # the password is changed; report it without failing the change
        logging.getLogger("vocabist").warning("password change: other sessions not ended: %s", type(e).__name__)
    await _end_admin_step_up(user["user_id"], "password_changed")
    await repo.log_event(user["user_id"], "password_changed", {})
    return {"ok": True}


async def _end_admin_step_up(user_id: str, why: str) -> None:
    """D-09: a password change or reset ends every admin step-up grant of the account, including the
    current session's (which a password change keeps signed in). Best effort: a grant that cannot be
    deleted here is also refused later, because the store that holds it is then unavailable."""
    try:
        import admin_store
        n = await admin_store.store_for(repo).delete_user_grants(user_id)
        if n:
            logging.getLogger("vocabist.admin").info("step-up grants ended: user=%s count=%s reason=%s", user_id, n, why)
    except Exception as e:  # noqa: BLE001
        logging.getLogger("vocabist.admin").warning("step-up grants not ended (%s): %s", why, type(e).__name__)


def compute_achievements(learned: int, mastered: int, streak: int) -> List[dict]:
    defs = [
        {"key": "first_word", "title": "First Word", "desc": "Learn your first word", "goal": 1, "value": learned},
        {"key": "words_100", "title": "100 Words", "desc": "Learn 100 words", "goal": 100, "value": learned},
        {"key": "words_500", "title": "500 Words", "desc": "Learn 500 words", "goal": 500, "value": learned},
        {"key": "master_50", "title": "50 Mastered", "desc": "Master 50 words", "goal": 50, "value": mastered},
        {"key": "streak_7", "title": "7-Day Streak", "desc": "Study 7 days in a row", "goal": 7, "value": streak},
        {"key": "streak_30", "title": "30-Day Streak", "desc": "Study 30 days in a row", "goal": 30, "value": streak},
    ]
    for d in defs:
        d["unlocked"] = d["value"] >= d["goal"]
        d["progress"] = min(100, round(100 * d["value"] / d["goal"]))
    return defs

# ---------------------------------------------------------------------------
# analytics
# ---------------------------------------------------------------------------


@api.post("/analytics")
async def analytics(body: AnalyticsBody, user: dict = Depends(get_current_user)):
    if body.event not in CLIENT_ANALYTICS_EVENTS and not _CLIENT_EVENT.match(body.event):
        raise HTTPException(status_code=422, detail="Unknown analytics event")
    if len(json.dumps(body.props, default=str)) > 2000:
        raise HTTPException(status_code=422, detail="Analytics properties are too large")
    await repo.log_event(user["user_id"], body.event, {**body.props, "client": True})
    return {"ok": True}


# ---------------------------------------------------------------------------
# entitlements / subscription
# ---------------------------------------------------------------------------

# Pricing configuration — single source of truth.
# Placeholder values until a real payment provider is connected.
PRICING = {
    "monthly": {"price_display": "$7.99", "period": "month", "interval_months": 1},
    "annual":  {"price_display": "$49.99", "period": "year", "interval_months": 12},
}
class SubscribeBody(BaseModel):
    # Accepted for older apps and ignored: Pro is never granted from request fields.
    plan: str = "monthly"


PAYMENT_UNAVAILABLE = {"code": "PAYMENT_UNAVAILABLE",
                       "message": "Purchases are not available yet. Nothing was charged and nothing changed."}


async def get_subscription_state(user_id: str) -> dict:
    """Canonical server-side entitlement state. Pro comes only from verified provider
    purchases, administrator grants or legacy access (see entitlements.py)."""
    import entitlements as ents
    user = await repo.get_user_by_id(user_id) or {}
    now = now_utc()
    tier = ents.effective_tier(user, now)
    source = ents.access_source(user, now)
    sub_record = None
    try:
        sub_record = await repo.get_subscription(user_id)
    except NotImplementedError:
        sub_record = None
    except Exception:
        sub_record = None
    is_pro = tier == "pro"
    return {
        "plan": "pro" if is_pro else "free",
        "tier": tier,
        "is_pro": is_pro,
        "status": "active" if is_pro else ((sub_record or {}).get("status") or "none"),
        "source": source if source != "legacy" else ((sub_record or {}).get("platform") or "legacy"),
        "pro_until": user.get("pro_until") if is_pro else None,
        "subscription_plan": (sub_record or {}).get("plan") if is_pro else None,
        "started_at": (sub_record or {}).get("started_at"),
        "cancelled_at": (sub_record or {}).get("cancelled_at"),
        "provider_connected": ents.provider_configured() or ents.dev_mock_payments(),
    }


@api.get("/entitlements")
async def get_entitlements(user: dict = Depends(get_current_user)):
    state = await get_subscription_state(user["user_id"])
    ent = entitlements_for("pro" if state["is_pro"] else "free")
    return {
        **state,
        "limits": ent,
        "ai_coach_used_today": await repo.count_ai_coach_today(user["user_id"]),
        "pricing": PRICING,
    }


async def _sync_provider_entitlement(user_id: str, event_id: Optional[str] = None,
                                     event_type: Optional[str] = None) -> dict:
    """Ask the payment provider (server-to-server) and record what it says."""
    import entitlements as ents
    try:
        active, expires_at, reference = await ents.fetch_provider_entitlement(user_id)
    except Exception as e:
        logging.getLogger("vocabist").warning("provider entitlement check failed: %s", type(e).__name__)
        raise HTTPException(status_code=503, detail={"code": "PROVIDER_UNAVAILABLE",
                                                     "message": "Your purchase could not be checked right now. Please try again."})
    try:
        return await repo.apply_provider_entitlement(user_id, ents.PROVIDER, event_id, event_type,
                                                     active, expires_at, reference)
    except Exception as e:
        logging.getLogger("vocabist").warning("apply_provider_entitlement failed: %s", type(e).__name__)
        raise HTTPException(status_code=503, detail={"code": "ENTITLEMENT_UNAVAILABLE",
                                                     "message": "Your access could not be updated right now. Please try again."})


@api.post("/subscription/activate")
async def activate_subscription_endpoint(body: SubscribeBody, user: dict = Depends(get_current_user)):
    """Older apps call this after a purchase. Nothing in the request is trusted: with a
    payment provider the purchase is checked with the provider (same as /sync);
    without one, 503 and nothing changes."""
    import entitlements as ents
    if ents.provider_configured() and getattr(repo, "ENTITLEMENT_GRANTS", False):
        r = await _sync_provider_entitlement(user["user_id"])
        state = await get_subscription_state(user["user_id"])
        return {"tier": state["tier"], "source": state["source"], "verified": True, "status": r.get("status")}
    if ents.dev_mock_payments():
        plan = body.plan if body.plan in PRICING else "monthly"
        await repo.activate_subscription(user["user_id"], plan, now_utc())
        await repo.log_event(user["user_id"], "subscription_started", {"plan": plan, "source": "dev_mock"})
        return {"tier": "pro", "source": "dev_mock", "verified": False}
    raise HTTPException(status_code=503, detail=PAYMENT_UNAVAILABLE)


@api.post("/subscription/sync")
async def sync_subscription(user: dict = Depends(get_current_user)):
    """Re-check the signed-in student's purchase with the payment provider."""
    import entitlements as ents
    if not (ents.provider_configured() and getattr(repo, "ENTITLEMENT_GRANTS", False)):
        raise HTTPException(status_code=503, detail=PAYMENT_UNAVAILABLE)
    r = await _sync_provider_entitlement(user["user_id"])
    state = await get_subscription_state(user["user_id"])
    return {"tier": state["tier"], "is_pro": state["is_pro"], "pro_until": state["pro_until"],
            "status": r.get("status")}


@api.post("/subscription/cancel")
async def cancel_subscription_endpoint(user: dict = Depends(get_current_user)):
    """Ends legacy (preview) access only. Paid subscriptions are cancelled in the app
    store and end at the provider's expiry; administrator grants by an administrator."""
    if user.get("pro_until"):
        raise HTTPException(status_code=409, detail={
            "code": "MANAGED_ELSEWHERE",
            "message": "Manage your subscription in the App Store or Google Play. Access stays until it ends."})
    await repo.cancel_subscription(user["user_id"])
    await repo.log_event(user["user_id"], "subscription_cancelled", {})
    return {"tier": "free"}


@api.post("/subscription/restore")
async def restore_subscription(user: dict = Depends(get_current_user)):
    import entitlements as ents
    if not (ents.provider_configured() and getattr(repo, "ENTITLEMENT_GRANTS", False)):
        return {"restored": False, "message": "Payment provider is not connected yet. Purchases will be restorable once billing is configured."}
    r = await _sync_provider_entitlement(user["user_id"])
    if r.get("status") == "active":
        return {"restored": True, "message": "Your Pro access is active."}
    return {"restored": False, "message": "No active subscription found."}


@api.post("/billing/revenuecat/webhook")
async def revenuecat_webhook(request: Request):
    """RevenueCat notification. Authorised by the configured Authorization header;
    the event only triggers a server-to-server check of that customer (its body is
    never trusted for the grant). Each event id is handled once."""
    import entitlements as ents
    if not (ents.webhook_configured() and getattr(repo, "ENTITLEMENT_GRANTS", False)):
        raise HTTPException(status_code=503, detail="Billing webhooks are not configured")
    if not ents.webhook_authorized(request.headers.get("Authorization")):
        raise HTTPException(status_code=401, detail="Unauthorized")
    try:
        payload = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid JSON")
    event = (payload or {}).get("event") if isinstance(payload, dict) else None
    if not isinstance(event, dict):
        raise HTTPException(status_code=400, detail="Missing event")
    event_id = str(event.get("id") or "")[:200]
    event_type = str(event.get("type") or "")[:60] or None
    app_user_id = event.get("app_user_id")
    if not event_id:
        raise HTTPException(status_code=400, detail="Missing event id")
    if not ents.valid_app_user_id(app_user_id):
        # Anonymous or foreign ids cannot be matched to a Vocabist account: acknowledge, change nothing.
        return {"ok": True, "applied": False, "reason": "unknown_user"}
    r = await _sync_provider_entitlement(app_user_id, event_id=event_id, event_type=event_type)
    return {"ok": True, "applied": r.get("status") not in ("duplicate", "no_user"), "status": r.get("status")}


# ---------------------------------------------------------------------------
# pronunciation audio (Free Dictionary API → NVIDIA Magpie TTS → device speech)
# ---------------------------------------------------------------------------


def clean_for_tts(text: str) -> str:
    text = re.sub(r"https?://\S+", "", text)
    text = re.sub(r"[*_#>~|`]", "", text)
    return re.sub(r"\s+", " ", text).strip()[:300]


TTS_VOICE = os.environ.get("TTS_VOICE", "Magpie-Multilingual.EN-US.Sofia")
TTS_MODEL_TAG = "magpie-tts"


def tts_cache_key(text: str, voice: str = TTS_VOICE) -> str:
    # Distinct from the legacy tts-1/mp3 key format, so old cached MP3s stay valid
    # under their own keys and new Magpie audio never collides with them.
    return hashlib.sha256(f"{text}|{voice}|{TTS_MODEL_TAG}|wav".encode()).hexdigest()


def tts_path(key: str, ext: str = "wav") -> str:
    """URL for a cached clip: absolute when PUBLIC_API_URL is set, else /tts/... (the
    app prefixes relative paths with its API base, which already ends in /api)."""
    return f"{APP_URL}/api/tts/{key}.{ext}" if APP_URL else f"/tts/{key}.{ext}"


def normalize_tts_url(url: Optional[str]) -> Optional[str]:
    """Rewrite stored TTS URLs (which may embed an old host) to this deployment."""
    if not url:
        return url
    m = re.search(r"/tts/([0-9a-f]{64})\.(mp3|wav)$", url)
    return tts_path(m.group(1), m.group(2)) if m else url


async def make_tts(text: str) -> str:
    """Generate (or reuse) cached speech for text; return its /api/tts key.

    When Cloudflare R2 is configured, WAV audio is transcoded to compressed MP3/Opus,
    uploaded to R2 with SHA-256 checksum & existence verification, and only metadata is
    stored in PostgreSQL (orphan objects are cleaned up on DB failure). When R2 is not
    configured, falls back to storing WAV bytes in PostgreSQL tts_cache.
    """
    from ai.gateway import gateway as ai_gateway
    from ai.audio import is_wav, sha256_hex, transcode_wav_async
    from ai import r2_storage
    clean = clean_for_tts(text)
    key = tts_cache_key(clean)
    if not await repo.tts_cache_exists(key):
        res = await ai_gateway.run_speech(clean, voice=TTS_VOICE)
        audio = res.data or b""
        if not is_wav(audio):
            raise ValueError("speech provider returned no playable audio")
        if r2_storage.is_configured():
            target_fmt = (os.environ.get("TTS_AUDIO_FORMAT") or "mp3").strip().lower()
            if target_fmt not in ("mp3", "opus"):
                target_fmt = "mp3"
            compressed = await transcode_wav_async(audio, fmt=target_fmt)
            digest = sha256_hex(compressed)
            obj_key = r2_storage.object_key_for(key, fmt=target_fmt, voice=TTS_VOICE)
            ctype = "audio/mpeg" if target_fmt == "mp3" else "audio/ogg"
            existing = await r2_storage.head_object(obj_key)
            if not existing or existing.get("sha256") != digest:
                await r2_storage.put_object(obj_key, compressed, ctype, sha256_hex=digest)
                verified = await r2_storage.head_object(obj_key)
                if not verified:
                    raise RuntimeError("R2 object verification failed after upload")
            try:
                await repo.insert_tts_cache(
                    key,
                    None,
                    object_key=obj_key,
                    fmt=target_fmt,
                    voice=TTS_VOICE,
                    byte_size=len(compressed),
                    sha256=digest,
                )
            except Exception:
                await r2_storage.delete_object(obj_key)
                raise
        else:
            await repo.insert_tts_cache(key, audio)
    return key


@api.get("/tts/{key}.{ext}")
async def serve_tts(key: str, ext: str):
    from fastapi.responses import RedirectResponse
    from ai.audio import audio_media_type, sha256_hex
    from ai import r2_storage
    if ext not in ("mp3", "wav", "ogg", "opus") or not re.fullmatch(r"[0-9a-f]{64}", key):
        raise HTTPException(status_code=404, detail="Not found")
    meta = await repo.get_tts_meta(key) if hasattr(repo, "get_tts_meta") else None
    audio = (meta or {}).get("audio")
    if not audio and meta is None:
        audio = await repo.get_tts_audio(key)
    if audio:
        media = audio_media_type(audio)
        if not media:
            raise HTTPException(status_code=404, detail="Not found")
        return Response(content=audio, media_type=media,
                        headers={"Cache-Control": "public, max-age=31536000, immutable"})
    obj_key = (meta or {}).get("object_key")
    if obj_key and r2_storage.is_configured():
        pub = r2_storage.public_url(obj_key)
        if pub:
            return RedirectResponse(url=pub, status_code=307,
                                    headers={"Cache-Control": "public, max-age=31536000, immutable"})
        fetched = await r2_storage.get_object(obj_key)
        if fetched:
            expected_sha = (meta or {}).get("sha256")
            if expected_sha and sha256_hex(fetched) != expected_sha:
                raise HTTPException(status_code=502, detail="Audio integrity check failed")
            media = audio_media_type(fetched)
            if media:
                return Response(content=fetched, media_type=media,
                                headers={"Cache-Control": "public, max-age=31536000, immutable"})
    raise HTTPException(status_code=404, detail="Not found")


@api.get("/words/{word_id}/example-audio")
async def word_example_audio(
    word_id: str,
    index: int = Query(0, ge=0, le=10),
    user: dict = Depends(get_current_user),
):
    """Generated audio for one of the word's STORED example sentences (`index` into
    the same list the word page shows; no free-form text, so this cannot be used as
    a general TTS service). 503 → app uses device speech."""
    from word_lesson import word_examples
    w = await repo.get_word(word_id)
    if not w:
        raise HTTPException(status_code=404, detail="Word not found")
    examples = word_examples(w)
    if index >= len(examples):
        raise HTTPException(status_code=404, detail="This word has no example sentence")
    example = examples[index]
    try:
        key = await make_tts(example)
    except Exception:
        raise HTTPException(status_code=503, detail="Generated audio is unavailable")
    return {"url": tts_path(key), "text": example, "source": "generated"}


_AUDIO_URL_CHECKS: dict = {}           # url -> (ok, checked_at); in-process cache
_AUDIO_URL_TTL_S = 24 * 3600


async def audio_url_ok(url: Optional[str]) -> bool:
    """True if `url` really serves audio (dictionary links can go dead: 404/403
    HTML pages). Cached per process so playback is not slowed on every request."""
    import time as _t
    from ai.audio import audio_media_type
    if not url or not url.startswith("https://"):
        return False
    hit = _AUDIO_URL_CHECKS.get(url)
    if hit and _t.monotonic() - hit[1] < _AUDIO_URL_TTL_S:
        return hit[0]
    ok = False
    try:
        async with httpx.AsyncClient(timeout=3.0, follow_redirects=True) as http:
            r = await http.get(url, headers={"Range": "bytes=0-1023", "User-Agent": "Vocabist/1.0"})
        ctype = (r.headers.get("content-type") or "").lower()
        ok = r.status_code in (200, 206) and (ctype.startswith("audio/") or audio_media_type(r.content) is not None)
    except Exception:
        ok = False
    bounded_put(_AUDIO_URL_CHECKS, url, (ok, _t.monotonic()), _AUDIO_CHECK_CACHE_MAX)
    return ok


AUDIO_KEYS = ("us_url", "uk_url", "url", "tts_url")


@api.get("/words/{word_id}/audio")
async def word_audio(word_id: str, user: dict = Depends(get_current_user)):
    """Pronunciation sources, best first: dictionary recordings, then generated speech
    (tts_url, en-US voice). `us_url` / `uk_url` are recordings the source labels with that
    accent; `url` is a recording of unknown accent and must not be shown as US or UK.
    Recording links are checked to really serve audio; dead ones are dropped and replaced
    by generated speech. When nothing is available `available` is false and the app falls
    back to on-device speech; that outcome is not persisted, so a later request can
    still succeed."""
    import asyncio as _aio
    from english_variants import classify_recordings
    w = await repo.get_word(word_id)
    if not w:
        raise HTTPException(status_code=404, detail="Word not found")
    stored = dict(w.get("audio") or {})

    if any(stored.get(k) for k in AUDIO_KEYS):
        # Re-label stored recordings (rows saved before `url` existed kept unknown accents as us_url).
        rec = classify_recordings([stored.get("us_url"), stored.get("uk_url"), stored.get("url")])
        oks = await _aio.gather(*(audio_url_ok(rec[k]) for k in ("us_url", "uk_url", "url")))
        audio = {k: (rec[k] if ok else None) for k, ok in zip(("us_url", "uk_url", "url"), oks)}
        audio["tts_url"] = normalize_tts_url(stored.get("tts_url"))
    else:
        urls = []
        try:
            async with httpx.AsyncClient(timeout=3.0) as http:
                r = await http.get(f"https://api.dictionaryapi.dev/api/v2/entries/en/{w['headword']}")
            if r.status_code == 200:
                urls = [ph.get("audio") for entry in r.json() for ph in entry.get("phonetics", [])]
        except Exception:
            urls = []
        rec = classify_recordings(urls)
        if any(rec.values()):
            oks = await _aio.gather(*(audio_url_ok(rec[k]) for k in ("us_url", "uk_url", "url")))
            rec = {k: (rec[k] if ok else None) for k, ok in zip(("us_url", "uk_url", "url"), oks)}
        audio = {**rec, "tts_url": None}

    recorded = audio["us_url"] or audio["uk_url"] or audio["url"]
    if not recorded and not audio["tts_url"]:
        try:
            audio["tts_url"] = tts_path(await make_tts(w["headword"]))
        except Exception:
            audio["tts_url"] = None
    available = bool(recorded or audio["tts_url"])
    if available and any(audio[k] != stored.get(k) for k in AUDIO_KEYS):
        await repo.update_word(word_id, {"audio": {k: audio[k] for k in AUDIO_KEYS}})
    return {**audio, "available": available}


# ---------------------------------------------------------------------------
# AI Coach (gateway AI_COACH task) — supplementary, never overwrites canonical content
# ---------------------------------------------------------------------------


@api.post("/words/{word_id}/ai-coach")
async def ai_coach(
    word_id: str,
    tz_offset: Optional[int] = Query(default=None),
    tz: Optional[str] = Query(default=None),
    user: dict = Depends(get_current_user),
):
    import daily_plan as dp
    w = await repo.get_word(word_id)
    if not w:
        raise HTTPException(status_code=404, detail="Word not found")

    cached = await repo.get_ai_coach_content(word_id)
    if cached:
        return {"content": cached["content"], "provenance": "ai_generated", "cached": True}

    local_tz, _ = dp.resolve_tz(tz, tz_offset)
    day_iso = (dp.local_day(now_utc(), local_tz) or date.today()).isoformat()
    tier = user.get("tier", "free")
    ent = entitlements_for(tier)
    try:
        used = await repo.count_ai_coach_today(user["user_id"], day_iso)
    except TypeError:
        used = await repo.count_ai_coach_today(user["user_id"])
    if used >= ent["ai_coach_per_day"]:
        raise HTTPException(status_code=402, detail="Daily AI Coach limit reached. Upgrade to Pro for unlimited.")

    if not os.environ.get("NVIDIA_API_KEY"):
        raise HTTPException(status_code=503, detail="AI is not configured")

    # Route through the centralized AI Gateway (usage tracked; NVIDIA fallbacks).
    from ai.gateway import gateway as ai_gateway
    from ai.schemas import Task as AITask
    from ai.errors import AIError as _AIError
    prompt = (
        f'For the English word "{w["headword"]}" (meaning: {w.get("simple_definition")}), '
        'return ONLY JSON: {"explanation":"a warm 2-sentence plain-English explanation a learner will remember",'
        '"example":"one fresh natural example sentence using the word","mnemonic":"a short vivid memory hook"}'
    )
    messages = [
        {"role": "system", "content": "You are a friendly, concise English vocabulary coach. Always return strict JSON."},
        {"role": "user", "content": prompt},
    ]
    try:
        res = await ai_gateway.run_json(AITask.AI_COACH, messages, max_tokens=600,
                                        user_id=user["user_id"])
    except _AIError:
        raise HTTPException(status_code=502, detail="AI Coach is busy, try again")
    except Exception:
        raise HTTPException(status_code=502, detail="AI Coach is busy, try again")

    parsed = res.data if isinstance(res.data, dict) else {}
    content = None
    if all(isinstance(parsed.get(k), str) and parsed[k].strip() for k in ("explanation", "example", "mnemonic")):
        content = {k: parsed[k].strip() for k in ("explanation", "example", "mnemonic")}
    if not content:
        raise HTTPException(status_code=502, detail="Could not generate a good explanation, try again")

    await repo.insert_ai_coach_content({"word_id": word_id, "content": content,
                                        "provenance": "ai_generated", "status": "PUBLISHED",
                                        "created_at": now_utc()})
    await repo.insert_ai_coach_usage({"user_id": user["user_id"], "word_id": word_id,
                                      "date": day_iso, "created_at": now_utc()})
    await repo.log_event(user["user_id"], "ai_coach_generated", {"word_id": word_id})
    return {"content": content, "provenance": "ai_generated", "cached": False}


# ---------------------------------------------------------------------------
# Read & Learn / Learn From Anything / Smart Review Nudges
# ---------------------------------------------------------------------------

STOPWORDS = set("""a an the and or but if then than that this these those of to in on at by for with about
into over after before between out against during without within along across around is are was were be been
being have has had do does did will would shall should can could may might must not no nor so as it its it's
he she they them his her their our your you i we me my mine ours yours who whom whose which what when where why
how all any both each few more most other some such only own same too very just also from up down off out very
one two three there here their they're you're we're i'm""".split())


class TextBody(BaseModel):
    text: str


class ImportBody(BaseModel):
    headword: str


class BuildBody(BaseModel):
    word_ids: List[str]
    tz: Optional[str] = Field(default=None, max_length=64)
    tz_offset: Optional[int] = Field(default=None, ge=-840, le=840)


async def slipping_word_ids(user_id: str) -> List[str]:
    now = now_utc()
    horizon = now + timedelta(days=2)
    progresses = await repo.get_progress_by_statuses(user_id, ["SEEN", "LEARNING", "RECALLING"])
    candidates = [p for p in progresses
                  if ensure_aware(p.get("next_review_at")) and ensure_aware(p["next_review_at"]) <= horizon
                  and p.get("mastery_score", 0) < 90]

    def rank(p):
        s = calculate_slipping(p, now)["slipping_score"]
        overdue = (now - ensure_aware(p["next_review_at"])).total_seconds()
        return (-s, -overdue, float(p.get("mastery_score", 0)))
    candidates.sort(key=rank)
    return [p["word_id"] for p in candidates][:20]


@api.get("/review/slipping")
async def review_slipping(user: dict = Depends(get_current_user)):
    ids = await slipping_word_ids(user["user_id"])
    prog = {p["word_id"]: p for p in await repo.find_progress_by_words(user["user_id"], ids)}
    words = {w["id"]: w for w in await repo.find_words_by_ids(ids)}
    items = []
    for wid in ids:
        w = words.get(wid)
        if not w:
            continue
        p = prog.get(wid, {})
        nr = ensure_aware(p.get("next_review_at"))
        overdue_days = max(0, round((now_utc() - nr).total_seconds() / 86400)) if nr else 0
        items.append({
            "id": wid, "headword": w["headword"], "cefr": w.get("cefr"),
            "simple_definition": w["simple_definition"],
            "status": p.get("status", "SEEN"),
            "mastery_score": round(float(p.get("mastery_score", 0))),
            "overdue_days": overdue_days,
        })
    return {"count": len(items), "words": items}


REVIEW_QUEUE_MAX = 100


@api.get("/review/queue")
async def review_queue(limit: int = Query(20, ge=1, le=REVIEW_QUEUE_MAX),
                       offset: int = Query(0, ge=0, le=10_000),
                       user: dict = Depends(get_current_user)):
    """Smart Review: the words due now, lowest predicted recall first (FSRS-6), one page.
    Mastered words appear as maintenance review, capped per page. `retrievability` is the
    model's estimate of the chance of recalling the word now, not a measurement."""
    uid = user["user_id"]
    rows = await smart_queue(uid, limit, offset)
    counts = await smart_counts(uid)
    now = now_utc()
    words = {w["id"]: w for w in await repo.find_words_by_ids([p["word_id"] for p in rows])} if rows else {}
    items = []
    for p in rows:
        w = words.get(p["word_id"])
        if not w:
            continue
        nr = ensure_aware(p.get("next_review_at"))
        items.append({
            "id": p["word_id"], "headword": w.get("headword"), "cefr": w.get("cefr"),
            "simple_definition": w.get("simple_definition"),
            "status": p.get("status", "SEEN"), "stage": smart_review.stage_of(p),
            "maintenance": smart_review.is_maintenance(p),
            "retrievability": round(smart_review.retrievability(p, now), 3),
            "due_since": nr.isoformat() if nr else None,
        })
    return {"items": items, "count": len(items), "limit": limit, "offset": offset,
            "has_more": len(rows) == limit, "counts": counts, "estimate_note":
            "Recall chances are model estimates (FSRS-6), not test results."}


def _article_published(a: Optional[dict]) -> bool:
    # Articles from before migration 021 have no status: they were all published.
    return bool(a) and (a.get("status") or "PUBLISHED") == "PUBLISHED"


@api.get("/articles")
async def list_articles(level: Optional[str] = None, topic: Optional[str] = None,
                        user: dict = Depends(get_current_user)):
    """Published reading articles. `read` marks those the student has finished
    (comprehension check submitted), from their own answer events."""
    arts = [a for a in await repo.get_articles(level, topic) if _article_published(a)]
    done = {e.get("props", {}).get("article_id")
            for e in await repo.get_events_since(user["user_id"], "article_completed", now_utc() - timedelta(days=365))}
    for a in arts:
        a["read"] = a.get("id") in done
    order = {lvl: i for i, lvl in enumerate(("A1", "A2", "B1", "B2", "C1", "C2"))}
    arts.sort(key=lambda a: (order.get(a.get("level"), 9), a.get("title") or ""))
    return {"articles": arts}


@api.get("/articles/recommended")
async def recommended_articles(user: dict = Depends(get_current_user)):
    """Up to three unread published articles for this learner (level, goals, words they are
    learning, not too many unknown words), each with the reasons it was chosen."""
    import learning_paths as lp
    import reading_intelligence as ri
    uid = user["user_id"]
    prof = await get_or_create_profile(uid)
    goals = (prof.get("preferences") or {}).get("learning_goals") or []
    topics = sorted({t for g in goals for t in lp.GOALS.get(g, {}).get("article_topics", [])})
    full = []
    for a in [a for a in await repo.get_articles(None, None) if _article_published(a)][:40]:
        d = await repo.get_article_by_id(a["id"])
        if _article_published(d):
            full.append(d)
    prog = {p["word_id"]: p for p in await repo.get_all_progress(uid) if p.get("word_id")}
    read = await _event_ids(uid, "article_completed", "article_id")
    return {"articles": ri.recommend_articles(full, await all_words_cache(), prog,
                                              (prof.get("level") or "").upper() or None, topics, read)}


@api.get("/articles/{article_id}/words")
async def article_vocabulary(article_id: str, user: dict = Depends(get_current_user)):
    """Published words in this article split into new / learning / known for this learner,
    with a practice link. Read-only: nothing is added to the dictionary or to progress."""
    import reading_intelligence as ri
    uid = user["user_id"]
    art = await repo.get_article_by_id(article_id)
    if not _article_published(art):
        raise HTTPException(status_code=404, detail="Article not found")
    prog = {p["word_id"]: p for p in await repo.get_all_progress(uid) if p.get("word_id")}
    saved = set(await repo.get_saved_words_sorted(uid))
    return ri.article_words(art, await all_words_cache(), prog, saved)


@api.get("/articles/{article_id}")
async def get_article(article_id: str, user: dict = Depends(get_current_user)):
    """One published article. Comprehension questions come without their answers
    (checked by POST /articles/{id}/check); vocabulary notes link to published words."""
    art = await repo.get_article_by_id(article_id)
    if not _article_published(art):
        raise HTTPException(status_code=404, detail="Article not found")
    art = {k: v for k, v in art.items() if k not in ("reviewed_by", "human_reviewed")}
    art["questions"] = [{"question": q.get("question"), "options": q.get("options")}
                        for q in (art.get("questions") or []) if isinstance(q, dict)]
    by_key = {normalize_headword(w["headword"]): w["id"] for w in await all_words_cache()}
    art["vocabulary"] = [{**v, "word_id": by_key.get(normalize_headword(v.get("headword")))}
                         for v in (art.get("vocabulary") or []) if isinstance(v, dict)]
    return {"article": art}


class ArticleCheckBody(BaseModel):
    answers: List[int] = Field(min_length=1, max_length=20)


@api.post("/articles/{article_id}/check")
async def check_article(article_id: str, body: ArticleCheckBody, user: dict = Depends(get_current_user)):
    """Score the comprehension questions. Reading never changes word progress or XP;
    the result is recorded as reading activity (article_completed) for Progress."""
    art = await repo.get_article_by_id(article_id)
    if not _article_published(art):
        raise HTTPException(status_code=404, detail="Article not found")
    qs = [q for q in (art.get("questions") or []) if isinstance(q, dict)]
    if not qs:
        raise HTTPException(status_code=400, detail="This article has no questions")
    if len(body.answers) != len(qs):
        raise HTTPException(status_code=422, detail=f"Send one answer per question ({len(qs)})")
    results = [{"correct": a == q.get("answer"), "answer": q.get("answer"), "explanation": q.get("explanation")}
               for a, q in zip(body.answers, qs)]
    correct = sum(r["correct"] for r in results)
    # One completion per article: trying the questions again scores them, but is not a second
    # article read (Progress counts reading activity from these events).
    done = await repo.get_events_since(user["user_id"], "article_completed", now_utc() - timedelta(days=365))
    already = any((e.get("props") or {}).get("article_id") == article_id for e in done)
    if not already:
        await repo.log_event(user["user_id"], "article_completed", {
            "article_id": article_id, "level": art.get("level"), "correct": correct, "total": len(qs)})
    return {"results": results, "correct": correct, "total": len(qs), "first_completion": not already}


# ---------------------------------------------------------------------------
# Personal learning paths (migration 022; learning_paths.py). Server-authoritative:
# stage completion is derived from progress and events, never sent by the client.
# ---------------------------------------------------------------------------

PATH_REQUEST_ID = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
PATHS_PER_DAY = 10
PATHS_UNAVAILABLE = "Learning paths are not available on this server yet."


def _paths_on() -> None:
    if not getattr(repo, "LEARNING_PATHS_SQL", False):
        raise HTTPException(status_code=503, detail=PATHS_UNAVAILABLE)


async def _event_ids(uid: str, event: str, key: str, days: int = 365, where=None) -> set:
    try:
        evs = await repo.get_events_since(uid, event, now_utc() - timedelta(days=days))
    except Exception:
        return set()
    return {(e.get("props") or {}).get(key) for e in evs
            if (e.get("props") or {}).get(key) and (where is None or where(e.get("props") or {}))}


async def _published_scenarios() -> List[dict]:
    if not getattr(repo, "SCENARIOS_SQL", False):
        return []
    try:
        return [s for s in await repo.list_scenarios("PUBLISHED") if s.get("status") == "PUBLISHED"]
    except Exception as e:
        logging.getLogger("vocabist").warning("scenarios unavailable: %s", type(e).__name__)
        return []


async def _path_context(uid: str) -> dict:
    published = await all_words_cache()
    progresses = await repo.get_all_progress(uid)
    articles = [a for a in await repo.get_articles(None, None) if _article_published(a)]
    return {
        "published": published,
        "published_ids": {w["id"] for w in published if w.get("id")},
        "by_id": {w["id"]: w for w in published if w.get("id")},
        "progresses": progresses,
        "prog": {p["word_id"]: p for p in progresses if p.get("word_id")},
        "saved": await repo.get_saved_words_sorted(uid),
        "articles": articles,
        "article_ids": {a["id"] for a in articles if a.get("id")},
        "scenarios": await _published_scenarios(),
        "read_ids": await _event_ids(uid, "article_completed", "article_id"),
        "scenarios_done": await _event_ids(uid, "scenario_completed", "scenario_id"),
        "sentence_ids": await _event_ids(uid, "sentence_written", "word_id", where=lambda p: p.get("uses_word")),
    }


def _path_view(row: dict, ctx: dict, daily_minutes: int = 10) -> dict:
    import knowledge_graph as kg
    import learning_paths as lp
    ev = lp.evaluate(row, ctx["published_ids"], ctx["prog"], ctx["read_ids"], ctx["scenarios_done"],
                     ctx["sentence_ids"], ctx["article_ids"], {s["id"] for s in ctx["scenarios"]})
    now = now_utc()
    saved = set(ctx["saved"])
    words = {}
    for st in ev["stages"]:
        for wid in st.get("word_ids") or []:
            w = ctx["by_id"].get(wid)
            if w and wid not in words:
                state = kg.learner_state(ctx["prog"].get(wid), wid in saved, False, now)
                words[wid] = {"id": wid, "headword": w.get("headword"), "cefr": w.get("cefr"),
                              "simple_definition": w.get("simple_definition"), "state": state,
                              "state_label": kg.STATE_LABELS[state]}
    left = [s for s in ev["stages"] if s["state"] in ("current", "todo")]
    minutes = lp.estimate_minutes(left)
    review_due = sum(1 for wid in words if smart_review.is_due(ctx["prog"].get(wid) or {}, now))
    return {
        "id": row.get("id"), "goal": row.get("goal"), "goal_name": lp.GOALS.get(row.get("goal"), {}).get("name"),
        "title": row.get("title"), "description": row.get("description"), "level": row.get("level"),
        "status": row.get("status"), "generator": row.get("generator"),
        "personalization": row.get("personalization") or [],
        "created_at": row.get("created_at"), "updated_at": row.get("updated_at"),
        "completed_at": row.get("completed_at"), "revision": row.get("revision"),
        **ev, "words": list(words.values()), "review_due": review_due,
        "estimated_minutes_left": minutes,
        "estimated_days_left": max(1, -(-minutes // max(5, daily_minutes))) if minutes else 0,
    }


async def _finish_if_complete(uid: str, row: dict, view: dict) -> dict:
    """A path whose every available stage is done becomes 'completed' (server decision, once)."""
    if view["complete"] and row.get("status") in ("active", "paused"):
        r = await repo.set_learning_path_status(uid, row["id"], "completed", row.get("status"))
        if r.get("status") == "changed":
            await repo.log_event(uid, "learning_path_completed", {"path_id": row["id"], "goal": row.get("goal")})
            view["status"] = "completed"
    return view


@api.get("/paths")
async def list_paths(user: dict = Depends(get_current_user)):
    """The learner's paths (newest first), the active one and the goals a path can be built for."""
    import learning_paths as lp
    goals = [{"goal": g, "name": v["name"]} for g, v in lp.GOALS.items()]
    if not getattr(repo, "LEARNING_PATHS_SQL", False):
        return {"available": False, "paths": [], "active_id": None, "goals": goals}
    uid = user["user_id"]
    rows = await repo.list_learning_paths(uid)
    ctx = await _path_context(uid) if rows else None
    prof = await get_or_create_profile(uid)
    out = []
    for row in rows:
        v = await _finish_if_complete(uid, row, _path_view(row, ctx, prof.get("daily_minutes") or 10))
        out.append({k: v[k] for k in ("id", "goal", "goal_name", "title", "level", "status", "progress",
                                      "stages_done", "stages_total", "next_activity", "estimated_minutes_left",
                                      "updated_at")})
    active = next((p["id"] for p in out if p["status"] == "active"), None)
    prefs = (prof.get("preferences") or {}).get("learning_goals") or []
    return {"available": True, "paths": out, "active_id": active, "goals": goals, "your_goals": prefs}


class PathCreateBody(BaseModel):
    goal: str = Field(min_length=2, max_length=40)
    request_id: str = Field(min_length=8, max_length=64)
    use_ai: bool = True


@api.post("/paths")
async def create_path(body: PathCreateBody, user: dict = Depends(get_current_user)):
    """Build a path for one goal from published content and the learner's progress, then
    store it as their active path. Retrying with the same request_id returns the same path."""
    import learning_paths as lp
    _paths_on()
    uid = user["user_id"]
    if body.goal not in lp.GOALS:
        raise HTTPException(status_code=422, detail="Unknown learning goal")
    if not PATH_REQUEST_ID.fullmatch(body.request_id):
        raise HTTPException(status_code=422, detail="Invalid request id")
    rows = await repo.list_learning_paths(uid)
    same = next((r for r in rows if r.get("request_id") == body.request_id), None)
    prof = await get_or_create_profile(uid)
    if same:
        return {"path": _path_view(same, await _path_context(uid), prof.get("daily_minutes") or 10), "created": False}
    recent = [r for r in rows if (ensure_aware(r.get("created_at")) or now_utc()) > now_utc() - timedelta(days=1)]
    if len(recent) >= PATHS_PER_DAY:
        raise HTTPException(status_code=429, detail="You have created many paths today. Try again tomorrow.")
    ctx = await _path_context(uid)
    try:
        doc = lp.build_path(body.goal, prof, ctx["published"], ctx["progresses"], ctx["saved"], ctx["articles"],
                            ctx["scenarios"], ctx["read_ids"], ctx["scenarios_done"])
    except ValueError as e:
        raise HTTPException(status_code=409, detail=f"We can't build this path yet: {e}.")
    if body.use_ai:
        doc = await _path_ai_copy(uid, doc, ctx)
    r = await repo.create_learning_path(uid, "lp_" + secrets.token_hex(8), body.request_id, doc)
    if r.get("status") not in ("created", "existing") or not isinstance(r.get("path"), dict):
        raise HTTPException(status_code=503, detail="The path could not be saved. Please try again.")
    if r["status"] == "created":
        await repo.log_event(uid, "learning_path_created", {"path_id": r["path"]["id"], "goal": body.goal,
                                                            "generator": doc["generator"]})
    return {"path": _path_view(r["path"], ctx, prof.get("daily_minutes") or 10), "created": r["status"] == "created"}


async def _path_ai_copy(uid: str, doc: dict, ctx: dict) -> dict:
    """Optional AI-written title, description and stage explanations (AI Gateway, AI_COACH
    route). Validated; words and stages never change; any failure keeps the rule-based copy."""
    import learning_paths as lp
    try:
        from ai.gateway import gateway as ai_gateway
        from ai.schemas import Task as AITask
        headwords = {wid: (ctx["by_id"].get(wid) or {}).get("headword") or "" for s in doc["stages"]
                     for wid in s.get("word_ids") or []}
        res = await ai_gateway.run_json(AITask.AI_COACH, lp.ai_prompt(doc["goal"], doc.get("level"), doc["stages"],
                                                                      headwords), max_tokens=500, user_id=uid)
        ai = lp.validate_ai_texts(res.data, [s["key"] for s in doc["stages"]], doc.get("goal"))
        return lp.apply_ai_texts(doc, ai) if ai else doc
    except Exception as e:
        logging.getLogger("vocabist").info("path copy: rule-based (%s)", type(e).__name__)
        return doc


async def _owned_path(uid: str, path_id: str) -> dict:
    if not re.fullmatch(r"lp_[a-z0-9]{8,40}", path_id or ""):
        raise HTTPException(status_code=404, detail="Path not found")
    row = await repo.get_learning_path(uid, path_id)
    if not row:
        raise HTTPException(status_code=404, detail="Path not found")
    return row


@api.get("/paths/{path_id}")
async def get_path(path_id: str, user: dict = Depends(get_current_user)):
    _paths_on()
    uid = user["user_id"]
    row = await _owned_path(uid, path_id)
    prof = await get_or_create_profile(uid)
    view = _path_view(row, await _path_context(uid), prof.get("daily_minutes") or 10)
    return {"path": await _finish_if_complete(uid, row, view)}


class PathStatusBody(BaseModel):
    status: Literal["active", "paused", "abandoned"]


@api.post("/paths/{path_id}/status")
async def set_path_status(path_id: str, body: PathStatusBody, user: dict = Depends(get_current_user)):
    """Pause, resume (makes it the active path) or abandon. Word progress is never touched."""
    _paths_on()
    uid = user["user_id"]
    row = await _owned_path(uid, path_id)
    r = await repo.set_learning_path_status(uid, path_id, body.status)
    st = r.get("status")
    if st == "not_found":
        raise HTTPException(status_code=404, detail="Path not found")
    if st == "conflict":
        raise HTTPException(status_code=409, detail=f"This path is {r.get('current')} and cannot change.")
    if st not in ("changed", "unchanged"):
        raise HTTPException(status_code=503, detail="The path could not be updated. Please try again.")
    if st == "changed":
        event = {"active": "learning_path_resumed", "paused": "learning_path_paused",
                 "abandoned": "learning_path_abandoned"}[body.status]
        await repo.log_event(uid, event, {"path_id": path_id, "goal": row.get("goal")})
    row = await repo.get_learning_path(uid, path_id) or row
    prof = await get_or_create_profile(uid)
    return {"path": _path_view(row, await _path_context(uid), prof.get("daily_minutes") or 10)}


class PathWordBody(BaseModel):
    word_id: str = Field(min_length=1, max_length=200)


@api.post("/paths/{path_id}/words")
async def add_path_word(path_id: str, body: PathWordBody, user: dict = Depends(get_current_user)):
    """Add a published word (e.g. from connected words) to the path's 'Words you added' stage."""
    import learning_paths as lp
    _paths_on()
    uid = user["user_id"]
    row = await _owned_path(uid, path_id)
    if row.get("status") in lp.FINAL_STATUSES:
        raise HTTPException(status_code=409, detail="This path is finished.")
    w = await repo.get_word(body.word_id)
    if not w or (w.get("status") or "PUBLISHED") != "PUBLISHED":
        raise HTTPException(status_code=404, detail="Word not found")
    try:
        stages = lp.add_custom_word(row.get("stages") or [], body.word_id)
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e))
    if not await repo.update_learning_path_stages(uid, path_id, stages, int(row.get("revision") or 1)):
        raise HTTPException(status_code=409, detail="The path changed on another device. Reload and try again.")
    await repo.log_event(uid, "learning_path_word_added", {"path_id": path_id, "word_id": body.word_id})
    row = await repo.get_learning_path(uid, path_id) or row
    prof = await get_or_create_profile(uid)
    return {"path": _path_view(row, await _path_context(uid), prof.get("daily_minutes") or 10)}


# ---------------------------------------------------------------------------
# Contextual English scenarios (migration 022; scenarios.py). Published only.
# ---------------------------------------------------------------------------

@api.get("/scenarios")
async def list_scenarios(category: Optional[str] = None, q: Optional[str] = None, level: Optional[str] = None,
                         offset: Optional[int] = None, limit: Optional[int] = None,
                         user: dict = Depends(get_current_user)):
    """Published situations, recommended order. Optional search (q), category and CEFR level
    filters and pagination (offset/limit; without limit every match is returned, as before)."""
    import content_listing as cl
    import learning_paths as lp
    import scenarios as sc
    uid = user["user_id"]
    all_pub = await _published_scenarios()
    pub = cl.filter_rows(all_pub, text=cl.scenario_text, category_of=lambda s: s.get("category"),
                         q=q, category=category, level=level)
    done = await _event_ids(uid, "scenario_completed", "scenario_id")
    prof = await get_or_create_profile(uid)
    goals = (prof.get("preferences") or {}).get("learning_goals") or []
    cats = [c for g in goals for c in lp.GOALS.get(g, {}).get("scenarios", [])]
    ordered = sc.recommend(pub, (prof.get("level") or "").upper() or None, cats, done)
    pg = cl.clamp_page(offset, limit)
    page = cl.paginate(ordered, pg["offset"], pg["limit"])
    counts = cl.facet(all_pub, lambda s: s.get("category"))
    return {"available": getattr(repo, "SCENARIOS_SQL", False),
            "scenarios": [{**sc.summary(s), "done": s["id"] in done,
                           "for_your_goals": s.get("category") in cats} for s in page["items"]],
            "total": page["total"], "offset": page["offset"], "has_more": page["has_more"],
            "categories": [{"slug": k, "name": v, "count": counts[k]} for k, v in sc.CATEGORIES.items() if k in counts],
            "levels": cl.level_facet(all_pub)}


@api.get("/scenarios/{scenario_id}")
async def get_scenario(scenario_id: str, user: dict = Depends(get_current_user)):
    import scenarios as sc
    s = await repo.get_scenario(scenario_id) if getattr(repo, "SCENARIOS_SQL", False) else None
    if not s or s.get("status") != "PUBLISHED":
        raise HTTPException(status_code=404, detail="Scenario not found")
    by_key = {normalize_headword(w["headword"]): w["id"] for w in await all_words_cache()}
    view = sc.public_view(s, by_key)
    done = await _event_ids(user["user_id"], "scenario_completed", "scenario_id")
    return {"scenario": {**view, "done": scenario_id in done}}


@api.post("/scenarios/{scenario_id}/check")
async def check_scenario(scenario_id: str, body: ArticleCheckBody, user: dict = Depends(get_current_user)):
    """Score on the server; recorded as scenario_completed. No XP, no word progress."""
    import scenarios as sc
    s = await repo.get_scenario(scenario_id) if getattr(repo, "SCENARIOS_SQL", False) else None
    if not s or s.get("status") != "PUBLISHED":
        raise HTTPException(status_code=404, detail="Scenario not found")
    try:
        out = sc.score(s, body.answers)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    await repo.log_event(user["user_id"], "scenario_completed", {
        "scenario_id": scenario_id, "level": s.get("level"), "category": s.get("category"),
        "correct": out["correct"], "total": out["total"]})
    return out


class ScenarioReplyBody(BaseModel):
    task: int = Field(ge=0, le=20)
    text: str = Field(min_length=1, max_length=400)


SCENARIO_REPLY_LIMIT = {"free": 30, "pro": 120}      # AI-checked replies per user per hour
_reply_hits: dict = {}


@api.post("/scenarios/{scenario_id}/respond")
async def scenario_reply(scenario_id: str, body: ScenarioReplyBody, user: dict = Depends(get_current_user)):
    """The learner's own reply to a conversation turn. The server verifies what it can (the
    target expression is used, a full sentence, not the model answer copied, capitals and
    punctuation); an AI opinion on meaning and naturalness is added through the AI Gateway
    and labelled as such. Never changes progress or XP; the reply text is not stored."""
    import time as _t
    import scenarios as sc
    import sentence_feedback as sf
    s = await repo.get_scenario(scenario_id) if getattr(repo, "SCENARIOS_SQL", False) else None
    if not s or s.get("status") != "PUBLISHED":
        raise HTTPException(status_code=404, detail="Scenario not found")
    tasks = [t for t in s.get("response_tasks") or [] if isinstance(t, dict)]
    if body.task >= len(tasks):
        raise HTTPException(status_code=404, detail="Reply task not found")
    task = tasks[body.task]
    text = " ".join(body.text.split())
    verified = sc.response_checks(task, text)
    uses = next(c for c in verified if c["category"] == "target_word")["status"] == "ok"
    target = {"headword": task.get("target"), "example": task.get("model_answer")}
    out = {"verified": {"uses_target": uses}, "ai": None, "categories": verified + sf.ai_categories(None),
           "feedback": sf.structured_feedback(text, target, verified, None, allow_paraphrase=True),
           "model_answer": task.get("model_answer")}
    uid = user["user_id"]
    by_key = {normalize_headword(w["headword"]): w["id"] for w in await all_words_cache()}
    wid = by_key.get(normalize_headword(task.get("target")))
    if sf.should_ask_ai(verified, allow_missing_target=True):
        now = _t.monotonic()
        hits = [t for t in _reply_hits.get(uid, []) if now - t < 3600]
        if len(hits) >= SCENARIO_REPLY_LIMIT.get(user.get("tier", "free"), SCENARIO_REPLY_LIMIT["free"]):
            out["ai_unavailable_reason"] = "Hourly feedback limit reached"
        else:
            record_hits(_reply_hits, uid, hits + [now], _HITS_MAX_USERS, now)
            try:
                from ai.gateway import gateway as ai_gateway
                from ai.schemas import Task as AITask
                msgs = [
                    {"role": "system", "content": "You are a careful, encouraging English teacher. Return ONLY JSON."},
                    {"role": "user", "content": (
                        f"Situation: {s.get('context')}\nThe other person says: {task.get('turn')}\n"
                        f"Task for the learner: {task.get('prompt')}\nTarget expression: \"{task.get('target')}\"\n"
                        f"Learner reply: \"{text}\"\n"
                        "Judge whether the reply fits the situation and sounds natural. "
                        "A natural paraphrase that fits the situation is valid even if it does not use the exact target expression; "
                        "mark meaning_fits=true when it responds naturally and appropriately. "
                        "Give at most ONE improvement. Do not invent problems.\n"
                        'Return JSON {"meaning_fits": true|false, "grammar_ok": true|false, "did_well": "...", '
                        '"improvement": "... or empty", "natural_version": "...", "why": "... or empty"}')},
                ]
                res = await ai_gateway.run_json(AITask.AI_COACH, msgs, max_tokens=400, user_id=uid)
                ai = sf.parse_ai_feedback(res.data, text)
                if ai:
                    out["ai"] = ai
                    out["categories"] = verified + sf.ai_categories(ai)
                    out["feedback"] = sf.structured_feedback(text, target, verified, ai, allow_paraphrase=True)
                else:
                    out["ai_unavailable_reason"] = "AI feedback was not usable this time"
            except Exception as e:
                logging.getLogger("vocabist").info("scenario reply: no AI feedback (%s)", type(e).__name__)
                out["ai_unavailable_reason"] = "AI feedback is unavailable right now"
    await repo.log_event(uid, "scenario_response", {"scenario_id": scenario_id, "task": body.task, "uses_target": uses})
    ai_rejected = bool(out["ai"] and (not out["ai"].get("meaning_fits") or not out["ai"].get("grammar_ok")))
    if wid and uses and not ai_rejected:
        # same evidence as writing on the word page ("Write your own sentences" path stage)
        await repo.log_event(uid, "sentence_written", {"word_id": wid, "uses_word": True, "source": "scenario"})
    return out


# ---------------------------------------------------------------------------
# Phrasal verbs, idioms and expressions (rows in words, migration 023)
# ---------------------------------------------------------------------------

@api.get("/expressions")
async def list_expressions(type: Optional[str] = Query(None, pattern="^(phrasal_verb|idiom|expression)$"),
                           collection: Optional[str] = Query(None, pattern="^(real_world_english|idioms_expressions|phrasal_verbs)$"),
                           user: dict = Depends(get_current_user)):
    """Published phrasal verbs, idioms and expressions with this learner's state. collection: one of the
    Phase 2 collections (migration 030: words.content_collection)."""
    import expressions as ex
    import knowledge_graph as kg
    uid = user["user_id"]
    prog = {p["word_id"]: p for p in await repo.get_all_progress(uid) if p.get("word_id")}
    saved = set(await repo.get_saved_words_sorted(uid))
    now = now_utc()
    items = []
    for w in await all_words_cache():
        et = w.get("entry_type") or "word"
        if et not in ex.EXPRESSION_TYPES or (type and et != type):
            continue
        if collection and w.get("content_collection") != collection:
            continue
        st = kg.learner_state(prog.get(w["id"]), w["id"] in saved, False, now)
        items.append({"id": w["id"], "headword": w["headword"], "entry_type": et, "cefr": w.get("cefr"),
                      "register": w.get("register"), "simple_definition": w.get("simple_definition"),
                      "grammar": ex.phrasal_summary(w), "state": st, "state_label": kg.STATE_LABELS[st],
                      "collection": w.get("content_collection")})
    order = {c: i for i, c in enumerate(("A1", "A2", "B1", "B2", "C1", "C2"))}
    items.sort(key=lambda x: (order.get(x["cefr"], 9), x["headword"]))
    import content_v2 as cv
    return {"expressions": items, "counts": {t: sum(1 for i in items if i["entry_type"] == t)
                                             for t in ex.EXPRESSION_TYPES},
            "collections": [{"slug": k, "name": v, "count": sum(1 for i in items if i["collection"] == k)}
                            for k, v in cv.COLLECTIONS.items()]}


# ---------------------------------------------------------------------------
# Confused-word comparisons (migration 023). Published only.
# ---------------------------------------------------------------------------

async def _published_comparisons() -> List[dict]:
    if not getattr(repo, "COMPARISONS_SQL", False):
        return []
    try:
        return [c for c in await repo.list_comparisons("PUBLISHED") if c.get("status") == "PUBLISHED"]
    except Exception as e:
        logging.getLogger("vocabist").warning("comparisons unavailable: %s", type(e).__name__)
        return []


@api.get("/comparisons")
async def list_comparisons(q: Optional[str] = None, category: Optional[str] = None, level: Optional[str] = None,
                           offset: Optional[int] = None, limit: Optional[int] = None,
                           user: dict = Depends(get_current_user)):
    """Published comparisons: not done first, then by level. Optional search (q), category
    (verbs, nouns, ... from content_batches.library.COMPARISON_CATEGORIES) and CEFR level
    filters and pagination (without limit every match is returned, as before)."""
    import content_listing as cl
    import expressions as ex
    from content_batches.library import COMPARISON_CATEGORIES, comparison_category
    done = await _event_ids(user["user_id"], "comparison_completed", "comparison_id")
    all_rows = await _published_comparisons()
    rows = cl.filter_rows(all_rows, text=cl.comparison_text, category_of=comparison_category,
                          q=q, category=category, level=level)
    order = {c: i for i, c in enumerate(cl.LEVELS)}
    rows.sort(key=lambda c: (c["id"] in done, order.get(c.get("level"), 9), c["id"]))
    pg = cl.clamp_page(offset, limit)
    page = cl.paginate(rows, pg["offset"], pg["limit"])
    counts = cl.facet(all_rows, comparison_category)
    return {"available": getattr(repo, "COMPARISONS_SQL", False),
            "comparisons": [{**ex.comparison_summary(c), "category": comparison_category(c), "done": c["id"] in done}
                            for c in page["items"]],
            "total": page["total"], "offset": page["offset"], "has_more": page["has_more"],
            "categories": [{"slug": k, "name": v, "count": counts[k]} for k, v in COMPARISON_CATEGORIES.items()
                           if k in counts],
            "levels": cl.level_facet(all_rows)}


@api.get("/comparisons/{comparison_id}")
async def get_comparison(comparison_id: str, user: dict = Depends(get_current_user)):
    import expressions as ex
    c = await repo.get_comparison(comparison_id) if getattr(repo, "COMPARISONS_SQL", False) else None
    if not c or c.get("status") != "PUBLISHED":
        raise HTTPException(status_code=404, detail="Comparison not found")
    by_key = {normalize_headword(w["headword"]): w["id"] for w in await all_words_cache()}
    return {"comparison": ex.comparison_view(c, by_key)}


@api.post("/comparisons/{comparison_id}/check")
async def check_comparison(comparison_id: str, body: ArticleCheckBody, user: dict = Depends(get_current_user)):
    """Scored on the server; recorded as comparison_completed. No XP, no word progress."""
    import expressions as ex
    c = await repo.get_comparison(comparison_id) if getattr(repo, "COMPARISONS_SQL", False) else None
    if not c or c.get("status") != "PUBLISHED":
        raise HTTPException(status_code=404, detail="Comparison not found")
    try:
        out = ex.score_comparison(c, body.answers)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    await repo.log_event(user["user_id"], "comparison_completed", {
        "comparison_id": comparison_id, "correct": out["correct"], "total": out["total"]})
    return out


# ---------------------------------------------------------------------------
# Speaking studio (ai/speech_assessment.py). Assessment only when a provider is configured.
# ---------------------------------------------------------------------------

SPEAKING_LIMIT = {"free": 20, "pro": 100}      # assessed recordings per user per hour (provider cost)
SPEAKING_CACHE_S = 600                         # a retried request_id returns the stored result, no second charge
_speak_hits: dict = {}
_speak_results: dict = {}


async def _speaking_variant(uid: str) -> Optional[str]:
    try:
        prof = await get_or_create_profile(uid)
        return (prof.get("preferences") or {}).get("english_variant")
    except Exception:
        return None


# ---------------------------------------------------------------------------
# Listening exercises and Listen and Repeat drills (migration 030; content_v2.py). Published only.
# Audio: generated on demand from the stored text and cached by text hash, only when
# CONTENT_AUDIO_TTS=on (owner decision after the audio benchmark); otherwise the app uses device speech.
# ---------------------------------------------------------------------------
CONTENT_AUDIO_LIMIT = {"free": 60, "pro": 240}      # generated-audio requests per user per hour (provider cost)
_content_audio_hits: dict = {}


def content_audio_on() -> bool:
    return os.environ.get("CONTENT_AUDIO_TTS", "").strip().lower() in ("1", "on", "true", "yes")


async def _published_v2(kind: str) -> List[dict]:
    if not getattr(repo, "CONTENT_V2_SQL", False):
        return []
    try:
        return [x for x in await repo.list_content_v2(kind, "PUBLISHED") if x.get("status") == "PUBLISHED"]
    except Exception as e:
        logging.getLogger("vocabist").warning("%s unavailable: %s", kind, type(e).__name__)
        return []


async def _one_published_v2(kind: str, item_id: str) -> dict:
    x = await repo.get_content_v2(kind, item_id) if getattr(repo, "CONTENT_V2_SQL", False) else None
    if not x or x.get("status") != "PUBLISHED":
        raise HTTPException(status_code=404, detail="Not found")
    return x


async def _content_audio(user: dict, text: str) -> dict:
    """One clip for a fixed piece of published text; never free text from the client."""
    import time as _t
    if not content_audio_on():
        raise HTTPException(status_code=503, detail="Generated audio is not switched on; use device speech")
    uid = user["user_id"]
    now = _t.monotonic()
    hits = [t for t in _content_audio_hits.get(uid, []) if now - t < 3600]
    if len(hits) >= CONTENT_AUDIO_LIMIT.get(user.get("tier", "free"), CONTENT_AUDIO_LIMIT["free"]):
        raise HTTPException(status_code=429, detail="Hourly audio limit reached; use device speech")
    record_hits(_content_audio_hits, uid, hits + [now], _HITS_MAX_USERS, now)
    try:
        key = await make_tts(text)
    except Exception as e:
        logging.getLogger("vocabist").warning("content audio failed: %s", type(e).__name__)
        raise HTTPException(status_code=503, detail="Generated audio is unavailable")
    return {"url": tts_path(key), "text": clean_for_tts(text), "source": "generated"}


@api.get("/listening")
async def list_listening(q: Optional[str] = None, level: Optional[str] = None, genre: Optional[str] = None,
                         topic: Optional[str] = None, offset: Optional[int] = None, limit: Optional[int] = None,
                         user: dict = Depends(get_current_user)):
    """Published listening exercises: not done first, then by level. Search, level, type and topic filters."""
    import content_listing as cl
    import content_v2 as cv
    pub = await _published_v2("listening")
    rows = cv.filter_rows(pub, q=q, level=level, field="genre" if genre else ("topic" if topic else None),
                          value=genre or topic, text_of=cv.listening_text)
    if genre and topic:
        rows = [r for r in rows if r.get("topic") == topic]
    done = await _event_ids(user["user_id"], "listening_completed", "listening_id")
    order = {lv: i for i, lv in enumerate(cv.LEVELS)}
    rows.sort(key=lambda r: (r.get("id") in done, order.get(r.get("level"), 9), r.get("id") or ""))
    pg = cl.clamp_page(offset, limit, default_limit=20)
    page = cl.paginate(rows, pg["offset"], pg["limit"])
    genres = cl.facet(pub, lambda r: r.get("genre"))
    return {"available": getattr(repo, "CONTENT_V2_SQL", False), "audio_available": content_audio_on(),
            "items": [{**cv.listening_summary(r), "done": r.get("id") in done} for r in page["items"]],
            "total": page["total"], "offset": page["offset"], "has_more": page["has_more"],
            "genres": [{"slug": k, "name": v, "count": genres[k]} for k, v in cv.GENRES.items() if k in genres],
            "topics": cl.facet(pub, lambda r: r.get("topic")), "levels": cl.level_facet(pub)}


@api.get("/listening/{listening_id}")
async def get_listening(listening_id: str, user: dict = Depends(get_current_user)):
    import content_v2 as cv
    x = await _one_published_v2("listening", listening_id)
    done = await _event_ids(user["user_id"], "listening_completed", "listening_id")
    return {"exercise": {**cv.listening_view(x, content_audio_on()), "done": listening_id in done}}


@api.get("/listening/{listening_id}/transcript")
async def get_listening_transcript(listening_id: str, user: dict = Depends(get_current_user)):
    """The transcript, when the learner chooses to reveal it."""
    import content_v2 as cv
    return {"transcript": cv.transcript(await _one_published_v2("listening", listening_id))}


@api.get("/listening/{listening_id}/audio")
async def get_listening_audio(listening_id: str, turn: int = Query(0, ge=0, le=59), chunk: int = Query(0, ge=0, le=19),
                              user: dict = Depends(get_current_user)):
    """Generated audio for one transcript turn (by index; no free text). A turn longer than one clip
    (300 characters) is split at sentence ends: `chunks` says how many, `chunk` picks one."""
    import content_v2 as cv
    tr = cv.transcript(await _one_published_v2("listening", listening_id))
    if turn >= len(tr):
        raise HTTPException(status_code=404, detail="No such turn")
    parts = cv.tts_chunks(tr[turn]["text"])
    if chunk >= len(parts):
        raise HTTPException(status_code=404, detail="No such chunk")
    return {**await _content_audio(user, parts[chunk]), "turn": turn, "speaker": tr[turn]["speaker"],
            "chunk": chunk, "chunks": len(parts)}


@api.post("/listening/{listening_id}/check")
async def check_listening(listening_id: str, body: ArticleCheckBody, user: dict = Depends(get_current_user)):
    """Score on the server; recorded as listening_completed. No XP, no word progress."""
    import content_v2 as cv
    x = await _one_published_v2("listening", listening_id)
    try:
        out = cv.score_listening(x, body.answers)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    await repo.log_event(user["user_id"], "listening_completed", {
        "listening_id": listening_id, "level": x.get("level"), "genre": x.get("genre"),
        "correct": out["correct"], "total": out["total"]})
    return out


@api.get("/drills")
async def list_drills(q: Optional[str] = None, level: Optional[str] = None, focus: Optional[str] = None,
                      offset: Optional[int] = None, limit: Optional[int] = None, user: dict = Depends(get_current_user)):
    """Published Listen and Repeat drills: not practised first, then by level. Search, level and focus filters."""
    import content_listing as cl
    import content_v2 as cv
    pub = await _published_v2("drills")
    rows = cv.filter_rows(pub, q=q, level=level, field="focus" if focus else None, value=focus, text_of=cv.drill_text)
    done = await _event_ids(user["user_id"], "drill_practised", "drill_id")
    order = {lv: i for i, lv in enumerate(cv.LEVELS)}
    rows.sort(key=lambda r: (r.get("id") in done, order.get(r.get("level"), 9), r.get("focus") or "", r.get("id") or ""))
    pg = cl.clamp_page(offset, limit, default_limit=20)
    page = cl.paginate(rows, pg["offset"], pg["limit"])
    focus_counts = cl.facet(pub, lambda r: r.get("focus"))
    return {"available": getattr(repo, "CONTENT_V2_SQL", False), "audio_available": content_audio_on(),
            "items": [{**cv.drill_view(r, content_audio_on()), "done": r.get("id") in done} for r in page["items"]],
            "total": page["total"], "offset": page["offset"], "has_more": page["has_more"],
            "focus": [{"slug": k, "name": v, "count": focus_counts[k]} for k, v in cv.FOCUS.items() if k in focus_counts],
            "levels": cl.level_facet(pub)}


@api.get("/drills/{drill_id}")
async def get_drill(drill_id: str, user: dict = Depends(get_current_user)):
    import content_v2 as cv
    d = await _one_published_v2("drills", drill_id)
    done = await _event_ids(user["user_id"], "drill_practised", "drill_id")
    return {"drill": {**cv.drill_view(d, content_audio_on()), "parts": cv.drill_parts(d), "done": drill_id in done}}


@api.get("/drills/{drill_id}/audio")
async def get_drill_audio(drill_id: str, part: int = Query(0, ge=0, le=8), user: dict = Depends(get_current_user)):
    """Generated audio for one part of a drill (the target, a pair word or an example; by index)."""
    import content_v2 as cv
    parts = cv.drill_parts(await _one_published_v2("drills", drill_id))
    if part >= len(parts):
        raise HTTPException(status_code=404, detail="No such part")
    return {**await _content_audio(user, parts[part]), "part": part}


class DrillPractisedBody(BaseModel):
    repeats: int = Field(default=1, ge=1, le=50)
    recorded: bool = False


@api.post("/drills/{drill_id}/practised")
async def drill_practised(drill_id: str, body: DrillPractisedBody, user: dict = Depends(get_current_user)):
    """Records that the learner practised the drill (repeats, whether they recorded themselves).
    No audio is sent or stored here. No XP, no word progress, not part of the daily goal."""
    d = await _one_published_v2("drills", drill_id)
    await repo.log_event(user["user_id"], "drill_practised", {
        "drill_id": drill_id, "focus": d.get("focus"), "level": d.get("level"), "repeats": body.repeats,
        "recorded": body.recorded})
    return {"ok": True}


@api.get("/capabilities")
async def capabilities(user: dict = Depends(get_current_user)):
    """Which provider-backed features are available, so the app can show an honest state
    and its fallback instead of failing. Booleans only; no configuration details."""
    import provider_readiness
    return {"capabilities": provider_readiness.learner_capabilities()}


@api.get("/config")
async def learner_config(platform: Optional[str] = Query(None, pattern="^(ios|android|web)$"),
                         user: dict = Depends(get_current_user)):
    """Admin 2.0 feature flags as the app sees them: booleans for learner-visible flags only, evaluated on the
    server (stable per-account rollout). Protected areas (XP, FSRS, entitlements, TTS, AI models) are never flags."""
    import admin_platform as ap
    from admin_platform_store import platform_store_for
    rows = await ap.cached_flags(platform_store_for(repo))
    return {"flags": {k: ap.learner_flag_on(rows, k, user["user_id"], platform)
                      for k, spec in ap.FLAG_CATALOGUE.items() if spec["learner_visible"]}}


@api.get("/announcements/active")
async def active_announcements(platform: Optional[str] = Query(None, pattern="^(ios|android|web)$"),
                               user: dict = Depends(get_current_user)):
    """Published announcements for this learner: flag learner_announcements on, published (or scheduled and
    started), not ended, matching the learner's tier and platform. At most 3, plain text. No notification is sent."""
    import admin_platform as ap
    from admin_platform_store import platform_store_for
    from admin_store import AdminStoreUnavailable
    store = platform_store_for(repo)
    rows = await ap.cached_flags(store)
    if not ap.learner_flag_on(rows, "learner_announcements", user["user_id"], platform):
        return {"announcements": []}
    try:
        items = await store.list_announcements(None)
    except AdminStoreUnavailable:
        return {"announcements": []}
    now = now_utc()
    tier = user.get("tier") or "free"
    out = []
    for a in items:
        starts, ends = ensure_aware(a.get("starts_at")), ensure_aware(a.get("ends_at"))
        live = a.get("status") == "PUBLISHED" or (a.get("status") == "SCHEDULED" and starts and starts <= now)
        if not live or (starts and starts > now) or (ends and ends <= now):
            continue
        if a.get("audience") not in ("all", tier):
            continue
        if a.get("platforms") and platform not in a["platforms"]:
            continue
        out.append({"id": a["id"], "title": a["title"], "body": a["body"]})
    return {"announcements": out[:3]}


@api.get("/speaking/status")
async def speaking_status(user: dict = Depends(get_current_user)):
    """Whether pronunciation feedback is available, and which English model would be used."""
    from ai import speech_assessment as spa
    lang = spa.language_for(await _speaking_variant(user["user_id"]))
    return {"available": spa.available(), "provider": spa.PROVIDER if spa.available() else None,
            "max_seconds": spa.MAX_SECONDS, **lang,
            # Android records AAC; the server can check it only when it can convert it (ffmpeg)
            "accepts_compressed": spa.accepts_compressed(),
            "metrics": ["pronunciation", "accuracy", "fluency", "completeness"] if spa.available() else [],
            "note": "Your recording is sent to the speech service, checked and not stored by Vocabist."}


class SpeakingBody(BaseModel):
    kind: Literal["word", "sentence", "reply", "drill"]
    drill_id: Optional[str] = Field(default=None, max_length=80)
    part: Optional[int] = Field(default=None, ge=0, le=8)
    word_id: Optional[str] = Field(default=None, max_length=200)
    scenario_id: Optional[str] = Field(default=None, max_length=80)
    task: Optional[int] = Field(default=None, ge=0, le=20)
    text: Optional[str] = Field(default=None, max_length=300)     # reply: the learner's own written reply
    audio: str = Field(min_length=16, max_length=2_100_000)
    request_id: str = Field(min_length=8, max_length=64)


async def _speaking_reference(uid: str, body: SpeakingBody) -> Dict[str, Any]:
    """The text the recording is compared with. Only published content (a word or its own
    example sentence) or the learner's own written reply to a published scenario task, so
    the endpoint can't be used as a free transcription service."""
    if body.kind in ("word", "sentence"):
        w = await repo.get_word(body.word_id or "") if body.word_id else None
        if not w or (w.get("status") or "PUBLISHED") != "PUBLISHED":
            raise HTTPException(status_code=404, detail="Word not found")
        if body.kind == "word":
            return {"text": w["headword"], "word_id": w["id"]}
        sentence = (w.get("easy_example") or w.get("example") or "").strip()
        if not sentence:
            raise HTTPException(status_code=409, detail="This word has no example sentence to read.")
        return {"text": sentence, "word_id": w["id"]}
    if body.kind == "drill":
        import content_v2 as cv
        d = await repo.get_content_v2("drills", body.drill_id or "") if body.drill_id and getattr(repo, "CONTENT_V2_SQL", False) else None
        if not d or d.get("status") != "PUBLISHED":
            raise HTTPException(status_code=404, detail="Drill not found")
        parts = cv.drill_parts(d)
        i = body.part or 0
        if i >= len(parts):
            raise HTTPException(status_code=404, detail="No such part")
        return {"text": parts[i], "word_id": None, "drill_id": d["id"]}
    s = await repo.get_scenario(body.scenario_id or "") if body.scenario_id and getattr(repo, "SCENARIOS_SQL", False) else None
    if not s or s.get("status") != "PUBLISHED":
        raise HTTPException(status_code=404, detail="Scenario not found")
    tasks = [t for t in s.get("response_tasks") or [] if isinstance(t, dict)]
    if body.task is None or body.task >= len(tasks):
        raise HTTPException(status_code=404, detail="Reply task not found")
    text = " ".join((body.text or "").split())
    if len(text.split()) < 2:
        raise HTTPException(status_code=422, detail="Write your reply first, then read it aloud.")
    return {"text": text, "word_id": None}


@api.post("/speaking/assess")
async def speaking_assess(body: SpeakingBody, user: dict = Depends(get_current_user)):
    """Pronunciation feedback on one short recording (max 30 s). Returns only the metrics
    the provider measured. The audio is processed in memory and never stored or logged;
    the recognised text is returned to the learner and not stored either."""
    from ai import speech_assessment as spa
    uid = user["user_id"]
    if not spa.available():
        raise HTTPException(status_code=503, detail="Speaking feedback is not available yet.")
    if not re.fullmatch(r"[A-Za-z0-9_-]{8,64}", body.request_id):
        raise HTTPException(status_code=422, detail="Invalid request id")
    key = (uid, body.request_id)
    now = _time.monotonic()
    for k, (t, _) in list(_speak_results.items()):
        if now - t > SPEAKING_CACHE_S:
            _speak_results.pop(k, None)
    if key in _speak_results:
        return {**_speak_results[key][1], "duplicate": True}
    hits = [t for t in _speak_hits.get(uid, []) if now - t < 3600]
    if len(hits) >= SPEAKING_LIMIT.get(user.get("tier", "free"), SPEAKING_LIMIT["free"]):
        raise HTTPException(status_code=429, detail="You've reached this hour's speaking limit. Try again later.")
    ref = await _speaking_reference(uid, body)
    lang = spa.language_for(await _speaking_variant(uid))
    try:
        raw = spa.decode_data_url(body.audio)
        # ffmpeg conversion can take seconds: run it off the event loop
        audio = await asyncio.to_thread(spa.prepare_audio, raw["bytes"], raw["mime"])
    except spa.SpeechError as e:
        raise HTTPException(status_code=413 if e.code == "too_long" else 415, detail=str(e))
    record_hits(_speak_hits, uid, hits + [now], _HITS_MAX_USERS, now)
    try:
        result = await spa.assess(audio, ref["text"], lang["language"], user_id=uid)
    except spa.SpeechError as e:
        if e.code != "no_speech":
            # the service did not check the recording (timeout, outage, error): the learner's
            # hourly allowance is not used up by an attempt that gave no feedback
            left = _speak_hits.get(uid) or []
            if now in left:
                left.remove(now)
        status = {"no_speech": 422, "timeout": 504, "unavailable": 503}.get(e.code, 502)
        raise HTTPException(status_code=status, detail=str(e))
    out = {"reference_text": ref["text"], **lang, **result, "duplicate": False,
           "note": "Scores come from the speech service and describe pronunciation against this text, "
                   "not how native you sound."}
    bounded_put(_speak_results, key, (now, out), _SPEAK_RESULTS_MAX)
    await repo.log_event(uid, "speaking_attempt", {"kind": body.kind, "word_id": ref["word_id"],
                                                   "scenario_id": body.scenario_id, "language": lang["language"],
                                                   "scores": result["scores"]})
    return out


AI_DEFINE_TIMEOUT_S = 12.0


# Small in-process caches for words that are not in the dictionary, so repeated taps on the
# same word do not repeat network or AI calls. Bounded; entries expire.
_LOOKUP_CACHE_MAX = 1000
_LOOKUP_TTL_S = 24 * 3600
_dict_cache: Dict[str, tuple] = {}
_ai_cache: Dict[tuple, tuple] = {}


def _cache_get(cache: dict, key):
    hit = cache.get(key)
    if hit and time.time() - hit[0] < _LOOKUP_TTL_S:
        return True, hit[1]
    return False, None


def _cache_put(cache: dict, key, value) -> None:
    if len(cache) >= _LOOKUP_CACHE_MAX:
        cache.pop(next(iter(cache)))
    cache[key] = (time.time(), value)


async def ai_define(word: str, context: Optional[str] = None) -> Optional[dict]:
    """AI dictionary fallback, routed through the centralized AI Gateway
    (vocabulary_enrichment chain: usage-tracked, retired models excluded). With a sentence,
    the model is asked for the meaning in that sentence. The result is labelled source "ai"."""
    ctx = " ".join((context or "").split())[:300]
    try:
        from ai.gateway import gateway as ai_gateway
        from ai.schemas import Task as AITask
        # No pronunciation is asked for: an AI-written IPA cannot be verified (Phase 7.2).
        where = (f' as it is used in this sentence: "{ctx}". Define only that meaning' if ctx else "")
        prompt = (f'Define the English word "{word}"{where}. Return ONLY JSON: '
                  '{"simple_definition":"one clear sentence",'
                  '"example":"one natural example sentence","part_of_speech":"noun|verb|adjective|adverb"}. '
                  'If it is not a real English word, return {"invalid":true}.')
        # Bounded: the gateway's fallback chain can take minutes, longer than the app waits.
        res = await asyncio.wait_for(ai_gateway.run_json(AITask.VOCABULARY_ENRICHMENT, [
            {"role": "system", "content": "You are a concise English dictionary. Return strict JSON only."},
            {"role": "user", "content": prompt},
        ], max_tokens=400), timeout=AI_DEFINE_TIMEOUT_S)
        parsed = res.data if isinstance(res.data, dict) else {}
        if parsed.get("invalid") or not isinstance(parsed.get("simple_definition"), str) \
                or not parsed["simple_definition"].strip():
            return None
        return {"simple_definition": parsed["simple_definition"].strip()[:400],
                "phonetic": "",
                "example": str(parsed.get("example") or "").strip()[:300],
                "part_of_speech": str(parsed.get("part_of_speech") or "").strip()[:30],
                "source": "ai", "in_context": bool(ctx)}
    except Exception:
        return None


async def _ai_define_cached(word: str, context: Optional[str]) -> Optional[dict]:
    """ai_define with the lookup cache (successful answers only: a timeout may pass)."""
    key = (word, " ".join((context or "").split())[:300])
    found, cached = _cache_get(_ai_cache, key)
    if found:
        return cached
    out = await ai_define(word, context) if context else await ai_define(word)
    if out:
        _cache_put(_ai_cache, key, out)
    return out


async def _dictionary_senses(word: str) -> Optional[dict]:
    """{phonetic, senses:[{part_of_speech, definition, example}]} from the Free Dictionary API,
    or None if it has no entry. Cached per word (including "no entry"); errors are not cached."""
    found, cached = _cache_get(_dict_cache, word)
    if found:
        return cached
    async with httpx.AsyncClient(timeout=4) as http:
        r = await http.get(f"https://api.dictionaryapi.dev/api/v2/entries/en/{quote(word)}")
    if r.status_code == 404:
        _cache_put(_dict_cache, word, None)
        return None
    r.raise_for_status()
    entries = r.json() if isinstance(r.json(), list) else []
    senses = []
    for entry in entries:
        for m in entry.get("meanings", []) or []:
            for d in m.get("definitions", []) or []:
                if d.get("definition"):
                    senses.append({"part_of_speech": m.get("partOfSpeech", ""), "definition": d["definition"],
                                   "example": d.get("example", "")})
    out = {"phonetic": (entries[0].get("phonetic") if entries else "") or "", "senses": senses[:12]} if senses else None
    _cache_put(_dict_cache, word, out)
    return out


async def dictionary_lookup(word: str, context: Optional[str] = None) -> tuple[Optional[dict], bool]:
    """The dictionary meaning, the one that best fits `context` when given (else the first);
    the AI definition (labelled "ai") when the dictionary has none.
    Returns (result_or_none, had_upstream_error)."""
    had_error = False
    try:
        d = await _dictionary_senses(word)
    except Exception:
        d = None
        had_error = True
    if not d:
        ai_res = await _ai_define_cached(word, context)
        if ai_res:
            return ai_res, False
        return None, had_error
    idx, score = pick_sense(d["senses"], context, word)
    s = d["senses"][idx]
    return {"phonetic": d["phonetic"], "simple_definition": s["definition"], "example": s["example"],
            "part_of_speech": s["part_of_speech"], "source": "dictionary",
            "meaning_count": len(d["senses"]), "in_context": idx > 0 and score > 0}, False


async def _published_word_for(candidates: List[str]) -> Optional[Dict[str, Any]]:
    """The first PUBLISHED dictionary word for these forms (the tapped form, then base forms)."""
    for c in candidates:
        try:
            w = await repo.get_word_by_headword(c)
            if not w:
                # canonical key match (spacing, case); this method returns only the id
                hit = await repo.get_word_by_canonical_or_headword(normalize_headword(c), c)
                w = await repo.get_word(hit["id"]) if hit and hit.get("id") else None
        except Exception:      # e.g. several rows with this headword; try the next form
            w = None
        # Only published words: drafts and AI content waiting for review never reach learners.
        if w and (w.get("status") or "PUBLISHED") == "PUBLISHED":
            return w
    return None


def _relation_headwords(w: Dict[str, Any], field: str, n: int = 4) -> List[str]:
    out = []
    for v in w.get(field) or []:
        h = v.get("headword") if isinstance(v, dict) else v
        if isinstance(h, str) and h.strip() and h not in out:
            out.append(h.strip())
    return out[:n]


@api.get("/lookup")
async def lookup(word: str = Query(..., max_length=80), context: Optional[str] = Query(None, max_length=600),
                 user: dict = Depends(get_current_user)):
    """A word tapped while reading. `context` is the sentence it was read in (optional): it is
    used only to choose which stored meaning to show first. Read-only for progress: looking a
    word up never creates progress or counts as practice."""
    norm = normalize_lookup(word)
    if not norm:
        raise HTTPException(status_code=400, detail="Invalid word")
    candidates = lookup_candidates(norm)
    w = await _published_word_for(candidates)
    if w:
        saved = await repo.find_saved_word(user["user_id"], w["id"])
        out = {"in_bank": True, "found": True, "source": "vocabist", "id": w["id"], "headword": w["headword"],
               "phonetic": w.get("phonetic"), "phonetic_us": w.get("phonetic_us"), "phonetic_uk": w.get("phonetic_uk"),
               "simple_definition": w["simple_definition"], "example": w.get("example"), "cefr": w.get("cefr"),
               "part_of_speech": w.get("part_of_speech"), "saved": bool(saved),
               "synonyms": _relation_headwords(w, "synonyms")}
        if normalize_headword(w["headword"]) != normalize_headword(norm):
            out["tapped"] = norm                       # "studies" -> the entry for "study"
        senses = [m for m in (w.get("meanings") or []) if isinstance(m, dict) and m.get("definition")]
        out["meaning_count"] = max(1, len(senses))
        if len(senses) > 1:
            idx, score = pick_sense(senses, context, w["headword"])
            if idx > 0 and score > 0:
                m = senses[idx]
                out["context_sense"] = {"definition": m["definition"], "example": m.get("example") or None,
                                        "part_of_speech": m.get("part_of_speech") or w.get("part_of_speech")}
        return out

    async def _dict(wd: str) -> tuple[Optional[dict], bool]:
        res = await (dictionary_lookup(wd, context) if context else dictionary_lookup(wd))
        # Backward compatibility if a test monkeypatches dictionary_lookup to return dict | None.
        if isinstance(res, tuple):
            return res
        return res, False

    d = None
    matched_form = norm
    any_error = False
    for cand in candidates[:4]:
        d, had_err = await _dict(cand)
        if had_err:
            any_error = True
        if d:
            matched_form = cand
            break
    if not d:
        return {
            "in_bank": False,
            "headword": norm,
            "simple_definition": None,
            "found": False,
            "lookup_status": "unavailable" if any_error else "not_found",
        }
    out = {"in_bank": False, "found": True, "headword": matched_form, **d, "saved": False}
    if matched_form != norm:
        out["tapped"] = norm
    return out


async def ensure_word(headword: str) -> Optional[str]:
    """Return a word id for `headword`, creating an imported entry if needed.
    Apostrophes and hyphens inside a word are kept ("well-known"); base forms of a published
    word are reused ("studies" -> "study") instead of creating a second entry."""
    norm = normalize_lookup(headword)
    if not norm:
        return None
    base = await _published_word_for(lookup_candidates(norm)[1:])
    if base:
        return base["id"]
    ckey = normalize_headword(headword)
    existing = await repo.get_word_by_canonical_or_headword(ckey, norm)
    if existing:
        return existing["id"]
    d, _available = await dictionary_lookup(norm)
    if not d:
        return None
    raw = {"headword": norm, "cefr": "B1", "topic": "everyday", "frequency": 3,
           "academic_importance": 2, "easy_meaning": d.get("simple_definition"), **d}
    outcome = await ingest_word(repo, raw, provenance="IMPORTED")
    return outcome.get("id")


@api.post("/words/import")
async def import_word(body: ImportBody, user: dict = Depends(get_current_user)):
    wid = await ensure_word(body.headword)
    if not wid:
        raise HTTPException(status_code=404, detail="No definition found for that word")
    return {"id": wid}


EXTRACT_MAX_CHARS = 50_000


def tokenize_vocab(text: str) -> List[str]:
    """Candidate vocabulary in text order (reading_tools.extract_candidates)."""
    return extract_candidates(text, STOPWORDS, limit=60)["words"]


async def classify_words(user_id: str, candidates: List[str]) -> dict:
    # Base forms too ("studies" -> "study"), in the same single query.
    forms = {hw: lookup_candidates(hw) for hw in candidates}
    wanted = list(dict.fromkeys(f for fs in forms.values() for f in fs))
    bank_list = [
        w for w in await repo.find_words_by_headwords(wanted)
        if str(w.get("status") or "PUBLISHED").upper() == "PUBLISHED"
    ]
    bank = {w["headword"]: w for w in bank_list}
    ids = [w["id"] for w in bank.values()]
    prog = {p["word_id"]: p.get("status", "NEW")
            for p in await repo.find_progress_by_words(user_id, ids)}
    known, learning, new = [], [], []
    seen_ids: set = set()
    for hw in candidates:
        b = next((bank[f] for f in forms[hw] if f in bank), None)
        if b and b["id"] in seen_ids:
            continue                                   # "walks" and "walked" are one entry
        if b:
            seen_ids.add(b["id"])
            status = prog.get(b["id"], "NEW")
            item = {"headword": b["headword"], "in_bank": True, "id": b["id"],
                    "simple_definition": b.get("simple_definition"), "cefr": b.get("cefr")}
            if b["headword"] != hw:
                item["form"] = hw
            if status in ("MASTERED", "RECALLING"):
                known.append(item)
            elif status in ("LEARNING", "SEEN"):
                learning.append(item)
            else:
                new.append(item)
        else:
            new.append({"headword": hw, "in_bank": False, "id": None})
    return {"known": known, "learning": learning, "new": new,
            "counts": {"known": len(known), "learning": len(learning), "new": len(new)}}


@api.post("/extract")
async def extract_text(body: TextBody, user: dict = Depends(get_current_user)):
    """Words to learn from pasted text. Read-only: nothing is saved and no progress is created
    until the learner starts a session with the words they choose."""
    if not body.text or not body.text.strip():
        raise HTTPException(status_code=400, detail="Please paste some text")
    if len(body.text) > EXTRACT_MAX_CHARS:
        raise HTTPException(status_code=413, detail=f"That text is too long. Paste up to {EXTRACT_MAX_CHARS:,} characters.")
    return await _extract_response(user["user_id"], body.text)


async def _extract_response(user_id: str, text: str) -> dict:
    ex = extract_candidates(text, STOPWORDS, limit=60)
    out = await classify_words(user_id, ex["words"])
    for group in ("known", "learning", "new"):
        for item in out[group]:
            item["context"] = ex["contexts"].get(item.get("form") or item["headword"])
    out["skipped_names"] = ex["skipped_names"]
    out["truncated"] = ex["truncated"]
    return out


PDF_PARSE_TIMEOUT_S = 25.0


@api.post("/extract-pdf", max_body_size=9 * 1024 * 1024)
async def extract_pdf(file: UploadFile = File(...), user: dict = Depends(get_current_user)):
    from pypdf import PdfReader
    import io
    data = await file.read()
    if len(data) > 8 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="PDF too large (max 8MB)")
    if not data.lstrip().startswith(b"%PDF-"):
        raise HTTPException(status_code=400, detail="Could not read that PDF")
    def _pdf_text() -> tuple[str, bool]:
        reader = PdfReader(io.BytesIO(data))
        pages_truncated = len(reader.pages) > 20
        joined = " ".join((page.extract_text() or "") for page in reader.pages[:20])
        return joined, pages_truncated or len(joined) > EXTRACT_MAX_CHARS
    try:
        # parsing up to 20 pages of an 8 MB PDF is CPU work: keep it off the event loop
        text, pdf_truncated = await asyncio.wait_for(asyncio.to_thread(_pdf_text), timeout=PDF_PARSE_TIMEOUT_S)
    except asyncio.TimeoutError:
        raise HTTPException(status_code=422, detail="That PDF took too long to read. Try a shorter file or paste the text.")
    except Exception:
        raise HTTPException(status_code=400, detail="Could not read that PDF")
    if not text.strip():
        raise HTTPException(status_code=422, detail="No readable text found in the PDF")
    out = await _extract_response(user["user_id"], text[:EXTRACT_MAX_CHARS])
    if pdf_truncated:
        out["truncated"] = True
    return out


@api.post("/practice/build")
async def practice_build(body: BuildBody, user: dict = Depends(get_current_user)):
    resolved: List[str] = []
    for token in body.word_ids[:20]:
        wid = token if await repo.word_exists(token) else await ensure_word(token)
        if wid:
            resolved.append(wid)
    if not resolved:
        return {"questions": [], "count": 0}
    all_progress = await repo.get_all_progress(user["user_id"])
    resolved, held_back = cap_new_words(
        resolved, {p["word_id"] for p in all_progress}, await new_words_left(user, all_progress, await body_clock(user, body)))
    if not resolved:
        return {"questions": [], "count": 0, "new_limit_reached": True}
    pool = await all_words_cache()
    pool_by_id = {w["id"]: w for w in pool}
    progresses = {p["word_id"]: p for p in await repo.find_progress_by_words(
        user["user_id"], resolved
    )}
    questions = []
    session_modes: List[str] = []
    for wid in resolved:
        w = pool_by_id.get(wid)
        if not w:
            continue
        q = generate_question(w, pool, progresses.get(wid), session_modes=session_modes)
        if not q:
            continue
        session_modes.append(q["mode"])
        q["teach"] = progresses.get(wid, {}).get("status", "NEW") == "NEW"
        q["card"] = {"headword": w["headword"], "phonetic": w.get("phonetic"),
                     "simple_definition": w.get("simple_definition"), "easy_meaning": w.get("easy_meaning"),
                     "example": w.get("example"), "cefr": w.get("cefr"),
                     "part_of_speech": w.get("part_of_speech"), "synonyms": w.get("synonyms", [])[:3]}
        questions.append(q)
    await repo.log_event(user["user_id"], "learning_session_started", {"source": "import", "count": len(questions)})
    return {"questions": questions, "count": len(questions), "source": "import"}


@api.get("/")
async def root():
    return {"service": "vocabist", "status": "ok"}

# ---------------------------------------------------------------------------
# Semantic Search — hybrid exact + semantic (student-facing)
# ---------------------------------------------------------------------------

@api.get("/search/hybrid")
async def hybrid_search(
    q: str = Query(..., min_length=1),
    cefr: Optional[str] = None,
    limit: int = Query(20, le=50),
    user: dict = Depends(get_current_user),
):
    """Hybrid search: exact text + semantic meaning search."""
    from ai.tasks.semantic_search import hybrid_search as do_hybrid_search
    try:
        result = await do_hybrid_search(
            repo, q.strip(), limit=limit, cefr=cefr, user_id=user["user_id"],
        )
        # Attach saved status
        saved_ids = await repo.get_saved_word_ids(user["user_id"])
        prog = {p["word_id"]: p.get("status", "NEW")
                for p in await repo.get_all_progress(user["user_id"])}
        for w in result.get("words", []):
            w["saved"] = w.get("id", "") in saved_ids
            w["progress_status"] = prog.get(w.get("id", ""), "NEW")
        return result
    except Exception as e:
        # If semantic fails, fall back to pure text search
        total, words = await repo.list_words(q, None, cefr, None, 0, limit)
        saved_ids = await repo.get_saved_word_ids(user["user_id"])
        for w in words:
            w["saved"] = w["id"] in saved_ids
        return {"words": words, "total": total, "search_types": ["exact"], "semantic_available": False}


# ---------------------------------------------------------------------------
# Visual Capture — image → vocabulary extraction (student-facing)
# ---------------------------------------------------------------------------

class VisualExtractBody(BaseModel):
    image: str = Field(max_length=10 * 1024 * 1024 + 64)
    max_words: int = Field(default=15, ge=1, le=30)
    instruction: str = Field(default="", max_length=500)


class CapturedWord(BaseModel):
    headword: str = Field(min_length=1, max_length=80)
    simple_definition: Optional[str] = Field(default=None, max_length=500)
    cefr: Optional[str] = Field(default=None, max_length=4)
    part_of_speech: Optional[str] = Field(default=None, max_length=30)
    example: Optional[str] = Field(default=None, max_length=500)
    detected_context: Optional[str] = Field(default=None, max_length=500)


class VisualImportBody(BaseModel):
    words: List[CapturedWord] = Field(min_length=1, max_length=50)


@api.post("/visual-capture/extract")
async def visual_capture_extract(
    body: VisualExtractBody,
    user: dict = Depends(get_current_user),
):
    """Extract vocabulary from an image (vision model routed by the AI Gateway).

    Deduplication pipeline:
        1) Exact headword match            -> already_exists (authoritative)
        2) Canonical-key match             -> already_exists (authoritative)
        3) Semantic embedding similarity   -> similar_word hint ONLY (never a duplicate)
    Images are never stored or logged.
    """
    from ai.tasks.multimodal import extract_from_image, apply_semantic_hints
    from ai.errors import AIError as _AIError

    image = body.image.strip()
    if not image.startswith("data:image"):
        raise HTTPException(status_code=400, detail="Image must be a data URL (data:image/...)")

    # Rough base64 size guard (~10 MB encoded ≈ ~7.5 MB raw)
    if len(image) > 10 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="Image is too large (max ~7 MB)")

    max_words = body.max_words
    instruction = body.instruction
    if not os.environ.get("NVIDIA_API_KEY"):
        # same honest state as /capabilities (visual_capture_ai: false); no provider call
        raise HTTPException(status_code=503, detail="Reading words from photos is not available: AI is not configured")

    try:
        out = await extract_from_image(
            image, max_words=max_words, instruction=instruction,
            user_id=user["user_id"],
        )
    except _AIError as e:
        code = (e.code or "").lower()
        msg = (e.message or "").lower()
        if "auth" in code or "key" in msg:
            detail = "AI service authentication failed"
        elif "timeout" in code:
            detail = "Image analysis timed out — try a smaller or clearer image"
        elif "rate" in code:
            detail = "Service is busy — please try again in a moment"
        else:
            detail = "Visual extraction is temporarily unavailable"
        raise HTTPException(status_code=502, detail=detail)
    except Exception:
        raise HTTPException(status_code=502, detail="Visual extraction is temporarily unavailable")

    entries = out.get("entries", [])
    if not entries:
        return {
            "candidates": [],
            "total_extracted": 0,
            "model": out.get("model_key"),
            "provider": out.get("provider"),
            "fallback_used": out.get("fallback_used", False),
        }

    # ---- Phase 1: Exact + canonical headword deduplication ----
    all_words = await repo.load_all_words_minimal()
    headword_map: dict = {}    # lowercase headword → word dict
    canonical_map: dict = {}   # canonical_key → word dict
    for w in all_words:
        hw = (w.get("headword") or "").lower()
        if hw:
            headword_map[hw] = w
        ck = normalize_headword(hw)
        if ck and ck not in canonical_map:
            canonical_map[ck] = w

    candidates: list = []
    unmatched_indices: list = []  # indices into candidates[] needing semantic check
    seen_hw: set = set()

    for entry in entries:
        hw = (entry.get("headword") or "").strip().lower()
        if not hw or hw in seen_hw:
            continue
        seen_hw.add(hw)

        existing = headword_map.get(hw)
        match_type = "exact" if existing else None

        if not existing:
            ck = normalize_headword(hw)
            existing = canonical_map.get(ck) if ck else None
            match_type = "canonical" if existing else None

        if existing:
            entry["already_exists"] = True
            entry["existing_id"] = existing["id"]
            entry["match_type"] = match_type
        else:
            entry["already_exists"] = False
            unmatched_indices.append(len(candidates))

        candidates.append(entry)

    # ---- Phase 2: Semantic similarity hints for unmatched candidates ----
    semantic = {"checked": 0, "hinted": 0, "available": True}
    if unmatched_indices:
        try:
            semantic = await apply_semantic_hints(
                repo, candidates, unmatched_indices, user_id=user["user_id"],
            )
        except Exception:
            # Exact/canonical dedup still applied; report that hints are missing.
            semantic = {"checked": 0, "hinted": 0, "available": False}

    await repo.log_event(user["user_id"], "visual_capture_extracted", {
        "count": len(candidates),
        "model": out.get("model_key"),
    })

    return {
        "candidates": candidates,
        "total_extracted": len(candidates),
        "model": out.get("model_key"),
        "provider": out.get("provider"),
        "fallback_used": out.get("fallback_used", False),
        "semantic": semantic,
    }


@api.post("/visual-capture/import")
async def visual_capture_import(
    body: VisualImportBody,
    user: dict = Depends(get_current_user),
):
    """Import selected visual capture candidates into the vocabulary bank.

    All go to REVIEW status (never auto-published).
    Source context (detected_context) is preserved as the example if no better
    example was generated.
    """
    # Only the known fields reach ingestion; anything else in the request is ignored.
    words = [w.model_dump(exclude_none=True) for w in body.words]

    # Preserve detected_context → example if example is absent
    for w in words:
        ctx = w.pop("detected_context", None)
        if ctx and not w.get("example"):
            w["example"] = ctx

    results = await bulk_ingest(repo, words, provenance="AI_GENERATED")
    await repo.log_event(user["user_id"], "visual_capture_imported", {
        "count": results.get("created", 0),
        "total_submitted": len(words),
    })
    return results

# ---------------------------------------------------------------------------
# startup: indexes + seed
# ---------------------------------------------------------------------------


async def seed_content():
    # Topics and exams first: words.topic references topics.slug (PostgreSQL foreign key),
    # so seeding words into an empty database before the topics failed (found by the
    # Phase 7.1 end-to-end stack; production was migrated, not seeded, and never hit it).
    if await repo.count_collection("topics") == 0:
        await repo.seed_topics([dict(t) for t in TOPICS])
    if await repo.count_collection("exams") == 0:
        await repo.seed_exams([dict(e) for e in EXAMS])
    if await repo.count_collection("words") == 0:
        docs = []
        for w in WORDS:
            wid = slugify(w["headword"])
            docs.append({**w, "id": wid, "headword": w["headword"].lower(),
                         # unique key of words (both backends); missing it broke seeding of
                         # an empty MongoDB (duplicate null canonical_key)
                         "canonical_key": normalize_headword(w["headword"]),
                         "status": "PUBLISHED", "provenance": "CURATED", "created_at": now_utc()})
        if docs:
            await repo.seed_words(docs)
    if await repo.count_collection("articles") == 0:
        await repo.seed_articles([dict(a) for a in ARTICLES])

    # Merge AI-generated, validated word bank (idempotent upsert by id).
    # Use a single bulk query to fetch all existing IDs to avoid N individual
    # round-trips per word (critical for Supabase HTTP latency).
    # Opt-in only (SEED_WORD_BANK=1), and new entries go to REVIEW: AI-generated
    # vocabulary is never published automatically on deploy/restart.
    bank_path = os.path.join(ROOT_DIR, "word_bank.json")
    if os.environ.get("SEED_WORD_BANK", "").lower() in ("1", "true", "yes") and os.path.exists(bank_path):
        try:
            with open(bank_path) as f:
                bank = json.load(f)
        except Exception:
            bank = []
        if bank:
            existing_ids = await repo.load_all_word_ids()
            for w in bank:
                hw = str(w.get("headword", "")).strip().lower()
                if not hw:
                    continue
                wid = slugify(hw)
                if wid in existing_ids:
                    continue
                await repo.upsert_word(wid, {
                    **w,
                    "id": wid,
                    "headword": hw,
                    "canonical_key": normalize_headword(hw),
                    "status": "REVIEW",
                    "provenance": "AI_GENERATED",
                    "created_at": now_utc(),
                })



# ---------------------------------------------------------------------------
# "Use it": learner writes a sentence with the word → verified + AI feedback
# ---------------------------------------------------------------------------

class SentenceBody(BaseModel):
    sentence: str = Field(min_length=3, max_length=400)


SENTENCE_LIMIT = {"free": 20, "pro": 200}   # AI feedback requests per user per rolling hour
_sentence_hits: dict = {}


def word_forms(headword: str) -> List[str]:
    """Simple inflection set for the deterministic 'did you use the word' check."""
    h = headword.lower().strip()
    forms = {h, h + "s", h + "es", h + "ed", h + "d", h + "ing", h + "ly", h + "er", h + "est"}
    if h.endswith("ic"):
        forms.add(h + "ally")
    if h.endswith("e"):
        forms |= {h[:-1] + "ing", h[:-1] + "ed"}
    if h.endswith("y"):
        forms |= {h[:-1] + "ies", h[:-1] + "ied", h[:-1] + "ily"}
    if len(h) > 2 and h[-1] not in "aeiouwyc" and h[-2] in "aeiou":
        forms |= {h + h[-1] + "ed", h + h[-1] + "ing"}
    return sorted(forms)


def sentence_uses_word(sentence: str, headword: str, pos: Optional[str] = None) -> bool:
    """Shared with Raman's Sentence Coach (sentence_feedback.uses_word): inflected and
    irregular forms ("went" for "go") and separated phrasal verbs ("gave it up") count;
    a derivative ("developer" for "develop") does not."""
    import sentence_feedback as sf
    return sf.uses_word(sentence, headword, pos=pos)


@api.post("/words/{word_id}/sentence-feedback")
async def sentence_feedback(word_id: str, body: SentenceBody, user: dict = Depends(get_current_user)):
    """Checks a learner's own sentence. `categories` lists each check with its source:
    "verified" (target word, length, originality, mechanics: decided by the server) or
    "ai" (meaning, grammar: a language model's opinion, labelled as such). Feedback
    never changes mastery or progress."""
    import time as _t
    import sentence_feedback as sf
    from ai.gateway import gateway as ai_gateway
    from ai.schemas import Task as AITask
    from ai.errors import AIError as _AIError
    w = await repo.get_word(word_id)
    if not w:
        raise HTTPException(status_code=404, detail="Word not found")
    sentence = " ".join(body.sentence.split())
    uses = sentence_uses_word(sentence, w["headword"], w.get("part_of_speech"))
    verified = sf.verified_categories(sentence, w, uses)
    result = {"verified": {"uses_word": uses}, "ai": None, "categories": verified + sf.ai_categories(None),
              "feedback": sf.structured_feedback(sentence, w, verified, None)}
    if not sf.should_ask_ai(verified):
        return result
    now = _t.monotonic()
    hits = [t for t in _sentence_hits.get(user["user_id"], []) if now - t < 3600]
    if len(hits) >= SENTENCE_LIMIT.get(user.get("tier", "free"), SENTENCE_LIMIT["free"]):
        record_hits(_sentence_hits, user["user_id"], hits, _HITS_MAX_USERS, now)
        result["ai_unavailable_reason"] = "Hourly feedback limit reached"
        return result
    record_hits(_sentence_hits, user["user_id"], hits + [now], _HITS_MAX_USERS, now)
    messages = [
        {"role": "system", "content": "You are a careful, encouraging English teacher. Return ONLY JSON."},
        {"role": "user", "content": (
            f'Target word: "{w["headword"]}" ({w.get("part_of_speech") or ""}; meaning: {w.get("simple_definition") or ""}).\n'
            f'Learner sentence: "{sentence}"\n'
            "Judge only this sentence. Give at most ONE improvement, the most useful one. "
            "Do not invent problems: if the sentence is already correct and natural, set improvement to \"\" "
            "and natural_version to the learner sentence unchanged. Accept any grammatical, natural sentence, "
            "even if you would phrase it differently.\n"
            "Classify the improvement with issue_type: \"grammar_error\" (the sentence is not grammatical), "
            "\"word_usage\" (a word is used with the wrong meaning or partner), \"unnatural\" (understandable "
            "but a fluent speaker would say it differently), \"style\" (optional polish only), or \"none\". "
            "Never call an optional style change a grammar error, and set grammar_ok to true unless "
            "issue_type is grammar_error.\n"
            'Return JSON {"meaning_fits": true|false, "grammar_ok": true|false, '
            '"issue_type": "grammar_error|word_usage|unnatural|style|none", '
            '"did_well": "one short sentence on something specific the learner did well", '
            '"improvement": "one short, specific improvement, or empty", '
            '"natural_version": "a corrected or more natural version that keeps the learner\'s idea", '
            '"why": "one short sentence explaining why the change is needed or recommended, or empty", '
            '"alternatives": ["up to two other natural ways to say the same idea"]}'
        )},
    ]
    try:
        res = await ai_gateway.run_json(AITask.AI_COACH, messages, max_tokens=400, user_id=user["user_id"])
        ai = sf.parse_ai_feedback(res.data, sentence)
        if ai:
            result["ai"] = ai
            result["categories"] = verified + sf.ai_categories(ai)
            result["feedback"] = sf.structured_feedback(sentence, w, verified, ai)
        else:
            result["ai_unavailable_reason"] = "AI feedback was not usable this time"
    except _AIError:
        result["ai_unavailable_reason"] = "AI feedback is unavailable right now"
    await repo.log_event(user["user_id"], "sentence_written", {"word_id": word_id, "uses_word": uses})
    return result


# ---------------------------------------------------------------------------
# translation for learners (gateway TRANSLATION task; Riva → Nemotron fallback)
# ---------------------------------------------------------------------------

class TranslateRequest(BaseModel):
    text: str = Field(min_length=1, max_length=500)
    target_language: str = Field(min_length=2, max_length=20)
    source_language: str = "auto"


TRANSLATE_LIMIT = {"free": 40, "pro": 400}   # requests per user per rolling hour
_translate_hits: dict = {}


def _translate_allowed(user_id: str, tier: str) -> bool:
    import time as _t
    now = _t.monotonic()
    window = [t for t in _translate_hits.get(user_id, []) if now - t < 3600]
    if len(window) >= TRANSLATE_LIMIT.get(tier or "free", TRANSLATE_LIMIT["free"]):
        record_hits(_translate_hits, user_id, window, _HITS_MAX_USERS, now)
        return False
    window.append(now)
    record_hits(_translate_hits, user_id, window, _HITS_MAX_USERS, now)
    return True


@api.post("/translate")
async def translate_text(body: TranslateRequest, user: dict = Depends(get_current_user)):
    from ai.tasks import translation as t_translation
    from ai.errors import AIError as _AIError, BadRequest as _BadRequest
    if not _translate_allowed(user["user_id"], user.get("tier", "free")):
        raise HTTPException(status_code=429, detail="Translation limit reached for this hour")
    try:
        out = await t_translation.translate(
            body.text, source_language=body.source_language,
            target_language=body.target_language, user_id=user["user_id"],
        )
    except _BadRequest as e:
        raise HTTPException(status_code=400, detail=e.message)
    except _AIError:
        raise HTTPException(status_code=503, detail="Translation is unavailable right now")
    return {k: out[k] for k in ("translation", "source_language", "detected_source_language",
                                "target_language", "cached")}


# ---------------------------------------------------------------------------
# health checks (Cloud Run liveness/readiness)
# ---------------------------------------------------------------------------

@app.get("/healthz", include_in_schema=False)
async def healthz():
    """Liveness: the process is serving. No external calls."""
    return {"status": "ok"}


@app.get("/readyz", include_in_schema=False)
async def readyz():
    """Readiness: database reachable and the AI key configured. No secrets returned."""
    import asyncio as _asyncio
    from ai import state_backend as _ai_state
    checks = {"database": False, "nvidia_configured": bool(os.environ.get("NVIDIA_API_KEY")),
              "ai_state": False, "ai_state_mode": _ai_state.mode()}
    try:
        # reported, not gating: non-AI features keep serving while AI is paused (fail closed)
        checks["ai_state"] = await _asyncio.wait_for(_ai_state.ready(), timeout=5)
    except Exception:
        pass
    try:
        await _asyncio.wait_for(repo.count_collection("topics"), timeout=5)
        checks["database"] = True
    except Exception:
        pass
    ok = checks["database"]
    return Response(content=json.dumps({"status": "ok" if ok else "degraded", "checks": checks}),
                    media_type="application/json", status_code=200 if ok else 503)


async def startup():
    """Lightweight startup: index creation + conditional seed only.

    migrate_canonical(), migrate_content_lifecycle(), and
    resolve_all_relationship_refs() are MAINTENANCE operations and must be
    invoked explicitly via:

        python backend/maintenance.py [all | canonical | lifecycle | resolve_refs]

    They are intentionally NOT run here to avoid:
    - ~15 s startup overhead under DB_BACKEND=supabase
    - accidental re-execution on every process restart
    - unexpected schema mutations during rolling deploys
    """
    await repo.setup_indexes()
    await seed_content()


# ---------------------------------------------------------------------------
# Raman AI Learning Companion (grounded, user-scoped, existing AI Gateway)
# ---------------------------------------------------------------------------
@api.get("/raman/modes")
async def raman_modes(user: dict = Depends(get_current_user)):
    """Return Raman's 7 distinct learning modes."""
    import raman as _raman
    return {"modes": _raman.list_modes_metadata()}


@api.get("/raman/confusion-pairs")
async def raman_confusion_pairs(user: dict = Depends(get_current_user)):
    """Return verified classic confusion pairs for the Word Difference Coach."""
    import raman as _raman
    return {
        "pairs": [
            {k: v for k, v in p.items() if k != "exercise"}
            for p in _raman.CLASSIC_CONFUSION_PAIRS.values()
        ]
    }


@api.post("/raman/chat")
async def raman_chat(body: Dict[str, Any] = Body(...), user: dict = Depends(get_current_user)):
    """Send a grounded tutoring turn to Raman using the existing AI Gateway."""
    import raman as _raman
    from ai.gateway import gateway as ai_gateway

    uid = user["user_id"]
    if not _raman.raman_store.check_rate_limit(uid):
        raise HTTPException(status_code=429, detail="Rate limit exceeded for Raman. Please wait a moment.")

    message = str(body.get("message") or "").strip()
    if not message:
        raise HTTPException(status_code=422, detail="'message' is required")
    if len(message) > _raman.MAX_MESSAGE_CHARS:
        raise HTTPException(status_code=422, detail=f"'message' exceeds {_raman.MAX_MESSAGE_CHARS} characters")

    mode = str(body.get("mode") or _raman.DEFAULT_MODE).strip().lower()
    if mode not in _raman.RAMAN_MODES:
        raise HTTPException(status_code=422, detail=f"Invalid mode '{mode}'")

    conv_id = body.get("conversation_id")
    word_id = body.get("word_id") or None
    exam_slug = body.get("exam_slug") or None

    is_new_conv = False
    if conv_id:
        conv = _raman.raman_store.get_conversation(uid, str(conv_id))
        if not conv:
            raise HTTPException(status_code=404, detail="Conversation not found")
        word_id = word_id or conv.get("word_id")
        exam_slug = exam_slug or conv.get("exam_slug")
        history = _raman.raman_store.get_messages(uid, str(conv_id)) or []
    else:
        is_new_conv = True
        history = []

    # Retrieve canonical Word DNA and learner progress (best-effort, never invents)
    word_doc = None
    prog_doc = None
    if not word_id:
        for cand in _raman.extract_word_candidates(message):
            try:
                found_w = await _published_word_for(lookup_candidates(cand))
            except Exception:
                found_w = None
            if found_w and found_w.get("id"):
                word_doc = found_w
                word_id = found_w["id"]
                break
    if word_id and word_doc is None:
        try:
            word_doc = await repo.get_word(str(word_id))
        except Exception:
            word_doc = None
    if word_id:
        try:
            all_prog = await repo.get_all_progress(uid)
            prog_doc = next((p for p in (all_prog or []) if p.get("word_id") == str(word_id)), None)
        except Exception:
            prog_doc = None

    # Minimal, non-sensitive learner context (never sends email/tokens/secrets)
    learner_ctx: Dict[str, Any] = {
        "mode": mode,
        "exam_goal": exam_slug,
        "has_word_progress": prog_doc is not None,
        "fsrs_status": (prog_doc or {}).get("status") if prog_doc else None,
    }
    collection_id = str(body.get("collection_id") or "").strip() or None
    entry_id = str(body.get("entry_id") or "").strip() or None
    if collection_id or entry_id:
        try:
            import personal_vocab as _pv
            pv_repo = _get_personal_vocab_repo()
            if entry_id:
                p_entry = await pv_repo.get_entry(uid, entry_id)
                if p_entry:
                    note = _pv.sanitize_note_for_prompt(p_entry.get("personal_notes"))
                    if note:
                        learner_ctx["personal_note_untrusted"] = note
                    if p_entry.get("mnemonic"):
                        learner_ctx["personal_mnemonic_untrusted"] = _pv.sanitize_note_for_prompt(p_entry.get("mnemonic"), 200)
            if collection_id:
                p_col = await pv_repo.get_collection(uid, collection_id)
                if p_col:
                    items = await pv_repo.list_collection_items(uid, collection_id)
                    all_entries = await pv_repo.list_entries(uid)
                    e_map = {e["id"]: e for e in all_entries}
                    words_in_col = [e_map[i["entry_id"]]["headword"] for i in items[:15] if i["entry_id"] in e_map]
                    learner_ctx["personal_collection_name"] = _pv.sanitize_note_for_prompt(p_col.get("name"), 80)
                    learner_ctx["personal_collection_words"] = words_in_col
        except Exception:
            pass

    result = await _raman.generate_raman_turn(
        user_id=uid,
        user_message=message,
        mode=mode,
        history=history,
        word=word_doc,
        progress=prog_doc,
        exam_slug=exam_slug,
        learner_context=learner_ctx,
        mistake_context=body.get("mistake_context") if isinstance(body.get("mistake_context"), dict) else None,
        ai_gateway=ai_gateway,
    )

    if is_new_conv:
        title = (message[:60] + "…") if len(message) > 60 else message
        conv = _raman.raman_store.create_conversation(
            uid, title=title, mode=mode, word_id=word_id, exam_slug=exam_slug,
        )
        conv_id = conv["id"]

    user_msg = _raman.raman_store.append_message(uid, conv_id, role="user", content=message, metadata={"mode": mode})
    asst_msg = _raman.raman_store.append_message(
        uid,
        conv_id,
        role="assistant",
        content=result["reply"],
        metadata={
            "source": result["source"],
            "model_key": result.get("model_key"),
            "provenance_label": result.get("provenance_label"),
            "blocked_by_guard": result.get("blocked_by_guard", False),
            "exercise": result.get("exercise"),
            "follow_ups": result.get("follow_ups") or [],
        },
    )

    return {
        "conversation_id": conv_id,
        "user_message": user_msg,
        "assistant_message": asst_msg,
        **result,
    }


@api.get("/raman/conversations")
async def raman_list_conversations(user: dict = Depends(get_current_user)):
    """List only the authenticated learner's own Raman conversations."""
    import raman as _raman
    convs = _raman.raman_store.list_conversations(user["user_id"])
    return {"total": len(convs), "conversations": convs}


@api.get("/raman/conversations/{conv_id}")
async def raman_get_conversation(conv_id: str, user: dict = Depends(get_current_user)):
    """Fetch a single Raman conversation and messages (strict owner isolation)."""
    import raman as _raman
    conv = _raman.raman_store.get_conversation(user["user_id"], conv_id)
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found")
    msgs = _raman.raman_store.get_messages(user["user_id"], conv_id) or []
    return {"conversation": conv, "messages": msgs}


@api.delete("/raman/conversations/{conv_id}")
async def raman_delete_conversation(conv_id: str, user: dict = Depends(get_current_user)):
    """Delete a learner's own Raman conversation (strict owner isolation)."""
    import raman as _raman
    ok = _raman.raman_store.delete_conversation(user["user_id"], conv_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Conversation not found")
    return {"deleted": True, "conversation_id": conv_id}


@api.post("/raman/conversations/{conv_id}/feedback")
async def raman_feedback(conv_id: str, body: Dict[str, Any] = Body(...), user: dict = Depends(get_current_user)):
    """Record learner quality feedback on a Raman message."""
    import raman as _raman
    rating = str(body.get("rating") or "").strip().lower()
    if rating not in ("helpful", "not_helpful"):
        raise HTTPException(status_code=422, detail="'rating' must be 'helpful' or 'not_helpful'")
    message_id = str(body.get("message_id") or "").strip()
    if not message_id:
        raise HTTPException(status_code=422, detail="'message_id' is required")
    entry = _raman.raman_store.record_feedback(
        user["user_id"], conv_id, message_id, rating, str(body.get("comment") or ""),
    )
    if not entry:
        raise HTTPException(status_code=404, detail="Conversation not found")
    return {"ok": True, "feedback": entry}


@api.post("/raman/exercise/answer")
async def raman_exercise_answer(body: Dict[str, Any] = Body(...), user: dict = Depends(get_current_user)):
    """Validate an interactive Raman exercise answer and log adaptive evidence (never mutates FSRS MASTERED)."""
    import raman as _raman
    exercise = body.get("exercise")
    selected_index = body.get("selected_index")
    selected_indices = body.get("selected_indices")
    has_single = isinstance(selected_index, int) and not isinstance(selected_index, bool)
    has_multi = isinstance(selected_indices, list) and all(isinstance(i, int) and not isinstance(i, bool) for i in selected_indices)
    if not isinstance(exercise, dict) or (not has_single and not has_multi):
        raise HTTPException(
            status_code=422,
            detail="'exercise' (dict) and 'selected_index' (int) or 'selected_indices' (int list) are required",
        )
    result = _raman.validate_exercise_answer(
        exercise,
        selected_index=selected_index if has_single else None,
        selected_indices=selected_indices if has_multi else None,
    )
    try:
        await repo.log_event(user["user_id"], "raman_exercise_answered", result["adaptive_event"])
    except Exception:
        pass
    return result


@api.post("/raman/mistake-explain")
async def raman_mistake_explain(body: Dict[str, Any] = Body(...), user: dict = Depends(get_current_user)):
    """Explain why an answer was incorrect using Word DNA and Adaptive Intelligence evidence."""
    import raman as _raman
    from ai.gateway import gateway as ai_gateway
    word_id = body.get("word_id")
    word_doc = None
    if word_id:
        try:
            word_doc = await repo.get_word(str(word_id))
        except Exception:
            word_doc = None
    mistake_ctx = {
        "why_incorrect": str(body.get("selected_answer") or "").strip() and f"'{body.get('selected_answer')}' does not match the target sense.",
        "why_correct": str(body.get("correct_answer") or "").strip() and f"'{body.get('correct_answer')}' best fits the meaning and context.",
        "weak_skill": body.get("weak_skill"),
    }
    msg = f"Explain why '{body.get('selected_answer')}' was wrong and '{body.get('correct_answer')}' is right."
    return await _raman.generate_raman_turn(
        user_id=user["user_id"],
        user_message=msg,
        mode="revision",
        word=word_doc,
        mistake_context=mistake_ctx,
        ai_gateway=ai_gateway,
    )


# ---------------------------------------------------------------------------
# Raman syllabus intelligence & quick actions (approved-only retrieval, no admin surface)
# ---------------------------------------------------------------------------
async def _raman_learner_snapshot(user: dict) -> Dict[str, Any]:
    """The learner's own exam goal, difficulty preference, FSRS-6 review state and progress.

    Every number here is read from the learner's real records. Nothing is estimated, and no
    scheduling happens: FSRS-6 (`smart_review` / `repo` progress) stays the sole authority.
    """
    import preferences as prefs_mod
    uid = user["user_id"]
    prof = await get_or_create_profile(uid)
    prefs = prefs_mod.merged(prof.get("preferences") or {})
    slug = prof.get("exam_slug")
    now = now_utc()
    try:
        all_prog = await repo.get_all_progress(uid)
    except Exception:
        all_prog = []
    words = await repo.find_published_words_by_exam(slug) if slug else []
    word_ids = {w["id"] for w in words if isinstance(w, dict) and w.get("id")}
    exam_prog = [p for p in (all_prog or []) if p.get("word_id") in word_ids]
    # FSRS-6 wrote `next_review_at`; this only counts what it already scheduled.
    reviews_due = sum(
        1 for p in (all_prog or [])
        if p.get("next_review_at") and ensure_aware(p["next_review_at"]) <= now
    )
    encountered = sum(1 for p in exam_prog if int(p.get("times_seen") or 0) > 0)
    return {
        "user_id": uid,
        "profile": prof,
        "target_exam_slug": slug,
        "exam_date": prof.get("exam_date"),
        "difficulty_preference": prefs.get("difficulty"),
        "level": prof.get("level"),
        "daily_minutes": prof.get("daily_minutes", 10),
        "all_progress": all_prog or [],
        "exam_words": words,
        "exam_words_total": len(words),
        "exam_words_encountered": encountered,
        "reviews_due": reviews_due,
        "now": now,
    }


def _raman_learner_facts(snap: Dict[str, Any]) -> Dict[str, Any]:
    """The subset of the learner snapshot that may be shown to the model (no identifiers)."""
    return {
        "target_exam_id": snap.get("target_exam_slug"),
        "exam_date_recorded_by_learner": snap.get("exam_date"),
        "difficulty_preference": snap.get("difficulty_preference"),
        "cefr_level": snap.get("level"),
        "daily_minutes": snap.get("daily_minutes"),
        "words_total_for_exam": snap.get("exam_words_total"),
        "words_encountered": snap.get("exam_words_encountered"),
        "reviews_due": snap.get("reviews_due"),
        "fsrs_authoritative": True,
        "source": "learner's own profile, progress and FSRS-6 review state",
    }


@api.get("/raman/syllabus/exams")
async def raman_syllabus_exams(user: dict = Depends(get_current_user)):
    """Catalogue of registered exams for Raman's syllabus navigation (registration ≠ syllabus)."""
    import exam_syllabus_library as _esl
    import raman_syllabus as _rsyl
    prof = await get_or_create_profile(user["user_id"])
    slug = prof.get("exam_slug")
    exams = [
        {
            "exam_id": e.get("exam_id"),
            "official_name": e.get("official_name"),
            "exam_authority": e.get("exam_authority"),
            "exam_category": e.get("exam_category"),
            "country_region": e.get("country_region"),
            "official_source_url": e.get("official_source_url"),
            "source_verified": bool(e.get("source_verified")),
            "review_status": e.get("review_status"),
            "has_verified_syllabus": False,
        }
        for e in _esl.list_exams()
    ]
    for item in exams:
        item["has_verified_syllabus"] = not _rsyl.retrieve_exam_syllabus(
            str(item["exam_id"]))["verified"]["is_empty"]
    status = _esl.library_status()
    return {
        "target_exam_slug": slug,
        "catalogue_candidates_for_target": _rsyl.catalogue_candidates(slug) if slug else [],
        "exams": exams,
        "exams_with_verified_syllabus": sum(1 for e in exams if e["has_verified_syllabus"]),
        "approved_records_in_dataset": status["approved_total"],
        "note": (
            "Registration is catalogue information. An exam appears here because its name, authority "
            "and official link are recorded, not because its syllabus has been reviewed."
        ),
    }


@api.get("/raman/syllabus/{exam_id}")
async def raman_syllabus_exam(exam_id: str, user: dict = Depends(get_current_user)):
    """Approved-only syllabus retrieval for one exam, with provenance labels and citations."""
    import raman_syllabus as _rsyl
    retrieval = _rsyl.retrieve_exam_syllabus(exam_id)
    if not retrieval["registered"]:
        raise HTTPException(status_code=404, detail="Exam not registered in the Vocabist exam catalogue")
    covered: List[str] = []
    remaining = _rsyl.remaining_syllabus(exam_id, covered_topic_ids=covered)
    return {
        **_rsyl.summarize_retrieval(retrieval),
        "verified_audit": retrieval["verified_audit"],
        "remaining_topics": remaining["remaining_topics"],
        "has_verified_syllabus": remaining["has_verified_syllabus"],
        "provenance_labels": _rsyl.CONTEXT_PROVENANCE_LABELS,
    }


@api.post("/raman/syllabus/ask")
async def raman_syllabus_ask(body: Dict[str, Any] = Body(...), user: dict = Depends(get_current_user)):
    """Answer an exam-syllabus question from approved-only content via the existing AI Gateway.

    Stateless by design: the question is not stored, not logged and not aggregated anywhere, so
    no administrator can ever read what a learner typed here.
    """
    import exam_intelligence as _ei
    import raman as _raman
    import raman_syllabus as _rsyl
    from ai.gateway import gateway as ai_gateway

    uid = user["user_id"]
    if not _raman.raman_store.check_rate_limit(uid):
        raise HTTPException(status_code=429, detail="Rate limit exceeded for Raman. Please wait a moment.")
    message = str(body.get("message") or "").strip()
    if not message:
        raise HTTPException(status_code=422, detail="'message' is required")
    if len(message) > _raman.MAX_MESSAGE_CHARS:
        raise HTTPException(status_code=422, detail=f"'message' exceeds {_raman.MAX_MESSAGE_CHARS} characters")

    snap = await _raman_learner_snapshot(user)
    facts = _raman_learner_facts(snap)
    exam_slug = str(body.get("exam_slug") or "").strip().lower() or snap["target_exam_slug"]
    plan = None
    if snap["target_exam_slug"]:
        plan = _ei.build_exam_study_plan(
            snap["target_exam_slug"],
            snap["exam_words_total"],
            snap["exam_words_encountered"],
            snap["reviews_due"],
            daily_minutes=snap["daily_minutes"],
            exam_date=snap["exam_date"],
        )
    syllabus = _raman.build_syllabus_turn_context(
        user_message=message, exam_slug=exam_slug, learner_facts=facts, plan=plan,
    )
    if syllabus is None:
        return {
            "is_syllabus_question": False,
            "reply": (
                "That does not look like an exam-syllabus question. Ask Raman directly for word "
                "explanations, confusion pairs or sentence checks."
            ),
            "quick_actions": _rsyl.build_quick_actions(
                target_exam_id=snap["target_exam_slug"],
                reviews_due=snap["reviews_due"],
            ),
        }
    result = await _raman.generate_raman_turn(
        user_id=uid,
        user_message=message,
        mode="exam_prep",
        word=None,
        exam_slug=syllabus["primary_exam_id"],
        learner_context={"mode": "exam_prep", "exam_goal": snap["target_exam_slug"]},
        learner_facts=facts,
        exam_plan=plan,
        ai_gateway=ai_gateway,
    )
    return {
        "is_syllabus_question": True,
        "conversation_stored": False,
        **result,
    }


@api.get("/raman/quick-actions")
async def raman_quick_actions(user: dict = Depends(get_current_user)):
    """Tappable Raman quick actions deep-linked to the screens that already do the job."""
    import exam_intelligence as _ei
    import raman_syllabus as _rsyl
    snap = await _raman_learner_snapshot(user)
    slug = snap["target_exam_slug"]
    weak_words = 0
    new_words = 0
    if slug:
        events = await _load_exam_events_safe(snap["user_id"], snap["now"]) or []
        readiness = _ei.compute_exam_readiness(slug, snap["exam_words"], snap["all_progress"], events, snap["now"])
        weak_words = readiness["adaptive_remediation"]["weak_words_count"]
        new_words = readiness["coverage"]["remaining"]
    retrieval = _rsyl.retrieve_exam_syllabus(slug) if slug else None
    return {
        "target_exam_slug": slug,
        "target_exam_name": _rsyl.exam_display_name(slug) if slug else None,
        "has_verified_syllabus": bool(retrieval and not retrieval["verified"]["is_empty"]),
        "syllabus_statement": retrieval["honest_statement"] if retrieval else None,
        "catalogue_candidates": _rsyl.catalogue_candidates(slug) if slug else [],
        "quick_actions": _rsyl.build_quick_actions(
            target_exam_id=slug,
            target_exam_name=_rsyl.exam_display_name(slug) if slug else None,
            reviews_due=snap["reviews_due"],
            new_words_available=new_words,
            weak_words=weak_words,
            has_verified_syllabus=bool(retrieval and not retrieval["verified"]["is_empty"]),
        ),
        "fsrs_authoritative": True,
    }


@api.get("/raman/study-plan")
async def raman_study_plan(
    horizon_days: int = Query(default=30, ge=1, le=365),
    user: dict = Depends(get_current_user),
):
    """Raman's daily/long-horizon plan, readiness, pathway and mistake analysis.

    Entirely delegated: `exam_intelligence.build_exam_study_plan` / `compute_exam_readiness` /
    `build_exam_pathway` for planning and `adaptive_intelligence.build_adaptive_insights` for
    mistake analysis. No second scheduler and no due-date arithmetic live here.
    """
    import adaptive_intelligence as _adapt
    import exam_intelligence as _ei
    import raman_syllabus as _rsyl
    snap = await _raman_learner_snapshot(user)
    slug = snap["target_exam_slug"]
    if not slug:
        return {
            "target_exam_slug": None,
            "note": "No target exam is set on your profile, so there is no exam plan to build.",
            "quick_actions": _rsyl.build_quick_actions(reviews_due=snap["reviews_due"]),
            "fsrs_authoritative": True,
        }
    events = await _load_exam_events_safe(snap["user_id"], snap["now"]) or []
    readiness = _ei.compute_exam_readiness(slug, snap["exam_words"], snap["all_progress"], events, snap["now"])
    pathway = _ei.build_exam_pathway(
        slug, snap["exam_words"], snap["all_progress"], events, snap["now"],
        daily_minutes=snap["daily_minutes"],
    )
    daily_plan = _ei.build_exam_study_plan(
        slug, snap["exam_words_total"], readiness["coverage"]["encountered"],
        readiness["retention"]["due_words"], daily_minutes=snap["daily_minutes"],
        exam_date=snap["exam_date"],
    )
    horizon_plan = _ei.build_exam_study_plan(
        slug, snap["exam_words_total"], readiness["coverage"]["encountered"],
        readiness["retention"]["due_words"], daily_minutes=snap["daily_minutes"],
        exam_date=(snap["now"].date() + timedelta(days=horizon_days)).isoformat(),
    )
    word_map = {w["id"]: w for w in snap["exam_words"] if isinstance(w, dict) and w.get("id")}
    insights = _adapt.build_adaptive_insights(
        snap["all_progress"], events, word_map, snap["now"], minutes=snap["daily_minutes"],
    )
    retrieval = _rsyl.retrieve_exam_syllabus(slug)
    return {
        "target_exam_slug": slug,
        "horizon_days": horizon_days,
        "readiness": readiness,
        "pathway": pathway,
        "daily_plan": daily_plan,
        "horizon_plan": horizon_plan,
        "mistake_analysis": {
            "error_summary": insights["error_summary"],
            "confusion_pairs": insights["confusion_pairs"][:5],
            "weak_words": insights["weakness_model"]["weak_words"][:5],
            "weakest_skills": insights["weakness_model"]["weakest_skills"],
            "recommendations": insights["recommendations"],
        },
        "syllabus": _rsyl.summarize_retrieval(retrieval),
        "planner": "exam_intelligence (reused) — Raman adds no scheduler of its own",
        "fsrs_authoritative": True,
    }


# ---------------------------------------------------------------------------
# Vocabist Games & Interactive Learning Ecosystem (Supabase-backed repository)
# ---------------------------------------------------------------------------
_games_repo_cache: Dict[str, Any] = {"repo_id": None, "instance": None}


def _get_games_repo():
    import games_repo as _gr
    if _games_repo_cache["instance"] is None or _games_repo_cache["repo_id"] != id(repo):
        _games_repo_cache["instance"] = _gr.resolve_game_repository(repo)
        _games_repo_cache["repo_id"] = id(repo)
    return _games_repo_cache["instance"]


@api.get("/games/registry")
async def games_registry(user: dict = Depends(get_current_user)):
    """Return all playable games plus the preserved future game roadmap."""
    import games as _games
    return {
        "categories": list(_games.GAME_CATEGORIES),
        "games": list(_games.GAME_REGISTRY.values()),
        "future_backlog": _games.FUTURE_GAME_BACKLOG,
    }


@api.get("/games/hub")
async def games_hub(user: dict = Depends(get_current_user)):
    """Return personalised Games Hub from persistent repository."""
    import games_repo as _gr
    try:
        return await _get_games_repo().get_hub(user["user_id"])
    except _gr.GamePersistenceError as exc:
        raise HTTPException(status_code=503, detail=str(exc))


@api.get("/games/stats")
async def games_stats(user: dict = Depends(get_current_user)):
    """Return personal game statistics and adaptive difficulty recommendation."""
    import games_repo as _gr
    try:
        return await _get_games_repo().get_stats(user["user_id"])
    except _gr.GamePersistenceError as exc:
        raise HTTPException(status_code=503, detail=str(exc))


@api.get("/games/history")
async def games_history(
    game_id: Optional[str] = None,
    limit: int = 25,
    offset: int = 0,
    user: dict = Depends(get_current_user),
):
    """List only the authenticated learner's own persisted game sessions."""
    import games as _games
    import games_repo as _gr
    safe_limit = max(1, min(int(limit or 25), 100))
    safe_offset = max(0, int(offset or 0))
    if game_id and game_id not in _games.GAME_REGISTRY:
        raise HTTPException(status_code=422, detail="Invalid game_id")
    try:
        sessions = await _get_games_repo().list_sessions(
            user["user_id"], game_id=game_id, limit=safe_limit, offset=safe_offset,
        )
        return {"total": len(sessions), "limit": safe_limit, "offset": safe_offset, "sessions": sessions}
    except _gr.GamePersistenceError as exc:
        raise HTTPException(status_code=503, detail=str(exc))


@api.post("/games/sessions")
async def games_create_session(body: Dict[str, Any] = Body(...), user: dict = Depends(get_current_user)):
    """Create a validated, persisted, server-scored game session."""
    import games as _games
    import games_repo as _gr
    game_id = str(body.get("game_id") or "").strip().lower()
    if game_id not in _games.GAME_REGISTRY:
        raise HTTPException(status_code=422, detail="Invalid game_id")
    difficulty = body.get("difficulty")
    if difficulty is not None:
        difficulty = str(difficulty).strip().lower()
        if difficulty not in _games.DIFFICULTIES:
            raise HTTPException(status_code=422, detail="Invalid difficulty")
    relaxed = bool(body.get("relaxed", False))

    uid = user["user_id"]
    raw_words: List[Dict[str, Any]] = []
    progress_rows: List[Dict[str, Any]] = []
    try:
        raw_words = await repo.find_published_words()
    except Exception:
        raw_words = []
    try:
        progress_rows = await repo.get_all_progress(uid)
    except Exception:
        progress_rows = []

    try:
        return await _get_games_repo().create_session(
            uid,
            game_id,
            difficulty=difficulty,
            relaxed=relaxed,
            raw_words=raw_words,
            progress_rows=progress_rows,
        )
    except _gr.GamePersistenceError as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    except RuntimeError:
        raise HTTPException(status_code=429, detail="Rate limit exceeded for games. Please wait a moment.")
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


@api.get("/games/sessions/{session_id}")
async def games_get_session(session_id: str, user: dict = Depends(get_current_user)):
    """Return a single persisted game session (strict owner isolation; answer_key stripped)."""
    import games_repo as _gr
    try:
        s = await _get_games_repo().get_session(user["user_id"], session_id)
    except _gr.GamePersistenceError as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    if not s:
        raise HTTPException(status_code=404, detail="Game session not found")
    return s


@api.post("/games/sessions/{session_id}/attempt")
async def games_submit_attempt(session_id: str, body: Dict[str, Any] = Body(...), user: dict = Depends(get_current_user)):
    """Validate a game answer server-side with optimistic concurrency & idempotency support."""
    import games_repo as _gr
    item_id = str(body.get("item_id") or "").strip()
    if not item_id:
        raise HTTPException(status_code=422, detail="'item_id' is required")
    if "answer" not in body:
        raise HTTPException(status_code=422, detail="'answer' is required")
    raw_ms = body.get("response_ms", 0)
    if isinstance(raw_ms, bool) or not isinstance(raw_ms, int):
        raise HTTPException(status_code=422, detail="'response_ms' must be an integer")
    response_ms = raw_ms
    idem_key = str(body.get("idempotency_key") or "").strip() or None
    if idem_key and len(idem_key) > 128:
        raise HTTPException(status_code=422, detail="'idempotency_key' too long")

    try:
        res = await _get_games_repo().submit_attempt(
            user["user_id"],
            session_id,
            item_id=item_id,
            answer=body.get("answer"),
            response_ms=response_ms,
            idempotency_key=idem_key,
        )
    except LookupError:
        raise HTTPException(status_code=404, detail="Game session not found")
    except _gr.GameConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except _gr.GamePersistenceError as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    except RuntimeError:
        raise HTTPException(status_code=429, detail="Too many attempts. Please slow down.")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    if not res.get("idempotent_replay"):
        try:
            await repo.log_event(user["user_id"], "game_attempt_answered", res["adaptive_event"])
        except Exception:
            pass
    return res


@api.post("/games/sessions/{session_id}/hint")
async def games_use_hint(session_id: str, body: Dict[str, Any] = Body(...), user: dict = Depends(get_current_user)):
    """Request a tracked hint for a specific item inside the learner's own session."""
    import games_repo as _gr
    item_id = str(body.get("item_id") or "").strip()
    if not item_id:
        raise HTTPException(status_code=422, detail="'item_id' is required")
    try:
        return await _get_games_repo().use_hint(user["user_id"], session_id, item_id)
    except LookupError:
        raise HTTPException(status_code=404, detail="Game session not found")
    except _gr.GameConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except _gr.GamePersistenceError as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@api.post("/games/sessions/{session_id}/state")
async def games_update_state(session_id: str, body: Dict[str, Any] = Body(...), user: dict = Depends(get_current_user)):
    """Pause, resume, or abandon an active game session."""
    import games_repo as _gr
    action = str(body.get("action") or "").strip().lower()
    if action not in ("pause", "resume", "abandon"):
        raise HTTPException(status_code=422, detail="'action' must be pause, resume, or abandon")
    try:
        return await _get_games_repo().update_state(user["user_id"], session_id, action)
    except LookupError:
        raise HTTPException(status_code=404, detail="Game session not found")
    except _gr.GameConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except _gr.GamePersistenceError as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@api.post("/games/sessions/{session_id}/complete")
async def games_complete_session(session_id: str, body: Dict[str, Any] = Body(default={}), user: dict = Depends(get_current_user)):
    """Finalize a session using authoritative server-side scoring (client score ignored)."""
    import games_repo as _gr
    dur = body.get("duration_ms") if isinstance(body, dict) else None
    duration_ms = int(dur) if isinstance(dur, int) and not isinstance(dur, bool) and dur >= 0 else None
    try:
        summary = await _get_games_repo().complete_session(user["user_id"], session_id, duration_ms=duration_ms)
    except LookupError:
        raise HTTPException(status_code=404, detail="Game session not found")
    except _gr.GameConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except _gr.GamePersistenceError as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    try:
        await repo.log_event(user["user_id"], "game_session_completed", {
            "session_id": summary["session_id"],
            "game_id": summary["game_id"],
            "difficulty": summary["difficulty"],
            "score": summary["score"],
            "accuracy": summary["accuracy"],
            "hints_used": summary["hints_used"],
            "fsrs_mastery_modified": False,
        })
    except Exception:
        pass
    return summary


@api.post("/games/sessions/{session_id}/replay")
async def games_replay_session(session_id: str, user: dict = Depends(get_current_user)):
    """Start a fresh session with lineage linking to the previous owned session."""
    import games_repo as _gr
    raw_words: List[Dict[str, Any]] = []
    progress_rows: List[Dict[str, Any]] = []
    try:
        raw_words = await repo.find_published_words()
    except Exception:
        raw_words = []
    try:
        progress_rows = await repo.get_all_progress(user["user_id"])
    except Exception:
        progress_rows = []
    try:
        return await _get_games_repo().replay_session(
            user["user_id"], session_id, raw_words=raw_words, progress_rows=progress_rows,
        )
    except LookupError:
        raise HTTPException(status_code=404, detail="Game session not found")
    except _gr.GamePersistenceError as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    except RuntimeError:
        raise HTTPException(status_code=429, detail="Rate limit exceeded for games. Please wait a moment.")


_pv_repo_cache: Dict[str, Any] = {"repo_id": None, "instance": None}


def _get_personal_vocab_repo():
    import personal_vocab as _pv
    if _pv_repo_cache["instance"] is None or _pv_repo_cache["repo_id"] != id(repo):
        _pv_repo_cache["instance"] = _pv.resolve_personal_vocab_repository(repo)
        _pv_repo_cache["repo_id"] = id(repo)
    return _pv_repo_cache["instance"]


from personal_vocab_routes import build_personal_vocab_router  # noqa: E402
api.include_router(build_personal_vocab_router(
    get_current_user=get_current_user,
    get_repo=lambda: repo,
    get_pv_repo=_get_personal_vocab_repo,
    get_games_repo=_get_games_repo,
))

_sync_repo_cache: Dict[str, Any] = {"repo_id": None, "instance": None}


def _get_sync_repo():
    import offline_sync as _osync
    if _sync_repo_cache["instance"] is None or _sync_repo_cache["repo_id"] != id(repo):
        _sync_repo_cache["instance"] = _osync.resolve_sync_repository(repo)
        _sync_repo_cache["repo_id"] = id(repo)
    return _sync_repo_cache["instance"]


from offline_sync_routes import build_offline_sync_router  # noqa: E402
api.include_router(build_offline_sync_router(
    get_current_user=get_current_user,
    get_repo=lambda: repo,
    get_sync_repo=_get_sync_repo,
    get_pv_repo=_get_personal_vocab_repo,
    get_games_repo=_get_games_repo,
))

_social_repo_cache: Dict[str, Any] = {"repo_id": None, "instance": None}


def _get_social_repo():
    import social_store as _ss
    if _social_repo_cache["instance"] is None or _social_repo_cache["repo_id"] != id(repo):
        _social_repo_cache["instance"] = _ss.resolve_social_repository(repo)
        _social_repo_cache["repo_id"] = id(repo)
    return _social_repo_cache["instance"]


from admin_routes import is_admin_user as _is_admin_user  # noqa: E402


async def _social_is_admin_user(user: dict) -> bool:
    """Social moderation (social_routes.py): the moderation.act permission of Admin 2.0 (environment and in-app
    roles), with the same 12-hour admin session limit as /api/admin, instead of the bare administrator allowlist."""
    import admin_rbac
    import admin_store
    if not _is_admin_user(user):
        return False
    if not admin_rbac.session_age_ok(_CURRENT_SESSION.get()):
        return False
    ctx = await admin_rbac.context_for_async(user, admin_store.store_for(repo))
    return "moderation.act" in ctx.permissions
from social_routes import build_social_router  # noqa: E402
api.include_router(build_social_router(
    get_current_user=get_current_user,
    get_social_repo=_get_social_repo,
    get_pv_repo=_get_personal_vocab_repo,
    is_admin_user=_social_is_admin_user,
    get_rate_limit_repo=lambda: repo,
))

app.include_router(api)

# Password reset (backend/password_reset.py). The getter reads the module-level
# repo at call time, so tests that replace server.repo also cover these routes.
from password_reset import build_password_reset_router  # noqa: E402
from email_verification import build_email_verification_router  # noqa: E402

app.include_router(build_password_reset_router(lambda: repo))
app.include_router(build_email_verification_router(lambda: repo, get_current_user))

# Internal Admin API — server-side protected (mounted after repo + auth are defined).
from admin_routes import build_admin_router, install_ai_state_handlers  # noqa: E402
install_ai_state_handlers(app)   # AI state: 503 unavailable (fail closed), 409 conflict, 400 invalid
app.include_router(build_admin_router(repo, get_current_user))

# ---------------------------------------------------------------------------
# production middleware: request timeout, structured access log, error handler
# ---------------------------------------------------------------------------
import asyncio as _asyncio  # noqa: E402
import logging  # noqa: E402
import time as _time  # noqa: E402
import uuid as _uuid  # noqa: E402

from fastapi.responses import JSONResponse  # noqa: E402

_log = logging.getLogger("vocabist")
if not _log.handlers:
    _h = logging.StreamHandler()
    _h.setFormatter(logging.Formatter("%(message)s"))
    _log.addHandler(_h)
    _log.setLevel(os.environ.get("LOG_LEVEL", "INFO").upper())
    _log.propagate = False

REQUEST_TIMEOUT_S = float(os.environ.get("REQUEST_TIMEOUT_S", "60"))
# Visual Capture runs a vision model on a full page (observed up to ~67 s).
LONG_REQUEST_TIMEOUT_S = float(os.environ.get("LONG_REQUEST_TIMEOUT_S", "150"))
_LONG_PATHS = ("/api/visual-capture", "/api/admin/")

_FORM_TYPES = ("multipart/form-data", "application/x-www-form-urlencoded")
_FORM_PATHS = ("/api/extract-pdf",)
MAX_FORM_BYTES = 9 * 1024 * 1024        # extract-pdf accepts 8 MB files
MAX_BODY_BYTES = 12 * 1024 * 1024       # visual capture sends images up to ~10 MB as JSON
_SAFE_REQUEST_ID = re.compile(r"^[A-Za-z0-9._-]{1,64}$")


def body_limit_error(method: str, path: str, headers) -> Optional[tuple]:
    """(status, message) when a request must be refused before its body is read."""
    if method in ("GET", "HEAD", "OPTIONS", "DELETE"):
        return None
    ctype = (headers.get("content-type") or "").split(";")[0].strip().lower()
    is_form = ctype in _FORM_TYPES
    if is_form and path not in _FORM_PATHS:
        return 415, "Send JSON to this endpoint."
    raw = headers.get("content-length")
    if raw is not None:
        try:
            size = int(raw)
        except ValueError:
            return 400, "Invalid Content-Length."
        if size > (MAX_FORM_BYTES if is_form else MAX_BODY_BYTES):
            return 413, "Request is too large."
    return None


def _apply_security_headers(response, rid: str) -> None:
    response.headers["X-Request-ID"] = rid
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "no-referrer")


@app.middleware("http")
async def request_context(request: Request, call_next):
    raw_rid = (request.headers.get("X-Request-ID") or "").strip()
    rid = raw_rid if _SAFE_REQUEST_ID.match(raw_rid) else _uuid.uuid4().hex[:16]
    start = _time.monotonic()
    path = request.url.path
    limit = LONG_REQUEST_TIMEOUT_S if path.startswith(_LONG_PATHS) else REQUEST_TIMEOUT_S
    status = 500
    refused = body_limit_error(request.method, path, request.headers)
    if refused:
        status = refused[0]
        response = JSONResponse({"detail": refused[1], "request_id": rid}, status_code=status)
        _apply_security_headers(response, rid)
        _log.info(json.dumps({"event": "request", "request_id": rid, "method": request.method,
                              "path": path, "status": status, "latency_ms": 0}))
        return response
    try:
        response = await _asyncio.wait_for(call_next(request), timeout=limit)
        status = response.status_code
    except _asyncio.TimeoutError:
        status = 504
        response = JSONResponse({"detail": "Request timed out", "request_id": rid}, status_code=504)
    except Exception:
        _log.exception(json.dumps({"event": "unhandled_error", "request_id": rid, "path": path}))
        response = JSONResponse({"detail": "Internal server error", "request_id": rid}, status_code=500)
    _apply_security_headers(response, rid)
    if path not in ("/healthz",):
        # Path + status + latency only: no headers, bodies, tokens or query strings.
        _log.info(json.dumps({"event": "request", "request_id": rid, "method": request.method,
                              "path": path, "status": status,
                              "latency_ms": int((_time.monotonic() - start) * 1000)}))
    return response


# Native iOS/Android clients do not use CORS; it matters only for the Expo web
# build and the admin web view. Auth uses Bearer tokens (no cookies), so
# credentials are not allowed with the wildcard origin.
_cors_origins = [o.strip() for o in CORS_ORIGINS.split(",") if o.strip()] or ["*"]
app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_credentials="*" not in _cors_origins,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-Request-ID"],
    expose_headers=["X-Request-ID"],
    max_age=600,
)
