"""Admin 2.0 platform data (proposed migration 046 plus existing tables): feature flags, announcements, support
cases, aggregate metrics, user search and the support view of an account.

``SupabasePlatformStore`` uses the service-role client the API already uses; before migration 046 is applied the
new tables are missing and every such call raises ``AdminStoreUnavailable`` (HTTP 503). Reads of existing tables
(users, analytics_events, user_word_progress, billing_events) work without 046.

``MemoryPlatformStore`` has the same semantics over in-memory data, for tests and local development. Its metrics
use the same definitions as ``public.admin_metrics`` (046), so both can be checked against hand-computed values.

Nothing here writes learning data: no XP, no FSRS state, no entitlement, no users.tier.
"""
from __future__ import annotations

import hashlib
import json
import re
import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from admin_store import AdminStoreUnavailable

SUPPORT_EVENT_ALLOWLIST = (
    "password_reset_requested", "password_reset_completed", "password_changed", "account_recovery_link_issued",
    "subscription_started", "subscription_cancelled", "onboarding_completed", "email_verified",
)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(v) -> Optional[datetime]:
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


def mask_email(email: Optional[str]) -> Optional[str]:
    if not email or "@" not in email:
        return email
    local, _, domain = email.partition("@")
    return (local[:2] if len(local) > 2 else local[:1]) + "***@" + domain


def event_ref(event_id: str) -> str:
    return hashlib.sha256(str(event_id).encode("utf-8")).hexdigest()[:12]


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:16]}"


# ------------------------------------------------------------------------------------------ metrics maths
def compute_metrics(users: List[dict], events: List[dict], progress: List[dict], words: List[dict],
                    game_sessions: Optional[List[dict]], jobs: Optional[List[dict]], p_from: date, p_to: date,
                    now: Optional[datetime] = None) -> Dict[str, Any]:
    """Python twin of public.admin_metrics (migration 046): same definitions, UTC days."""
    now = now or _now()
    start = datetime(p_from.year, p_from.month, p_from.day, tzinfo=timezone.utc)
    end = datetime(p_to.year, p_to.month, p_to.day, tzinfo=timezone.utc) + timedelta(days=1)
    answers = []
    for e in events:
        at = _aware(e.get("created_at"))
        if e.get("event") == "answer_submitted" and at:
            answers.append((e.get("user_id"), at, bool((e.get("props") or {}).get("new_word")),
                            bool((e.get("props") or {}).get("correct"))))

    def active_between(a: datetime, b: datetime) -> int:
        return len({u for u, at, *_ in answers if a <= at < b})

    daily = []
    d = p_from
    while d <= p_to:
        a = datetime(d.year, d.month, d.day, tzinfo=timezone.utc)
        b = a + timedelta(days=1)
        day_answers = [x for x in answers if a <= x[1] < b]
        daily.append({
            "date": d.isoformat(),
            "registrations": sum(1 for u in users if (_aware(u.get("created_at")) or now).date() == d),
            "active_users": len({x[0] for x in day_answers}),
            "answers": len(day_answers),
            "correct_answers": sum(1 for x in day_answers if x[3]),
            "new_word_answers": sum(1 for x in day_answers if x[2]),
            "review_answers": sum(1 for x in day_answers if not x[2]),
        })
        d += timedelta(days=1)
    to_start = datetime(p_to.year, p_to.month, p_to.day, tzinfo=timezone.utc)
    cohorts: Dict[datetime, List[str]] = {}
    for u in users:
        at = _aware(u.get("created_at"))
        if at and start <= at < end:
            wk = datetime(at.year, at.month, at.day, tzinfo=timezone.utc) - timedelta(days=at.weekday())
            cohorts.setdefault(wk, []).append(u["user_id"])
    retention = []
    for wk in sorted(cohorts):
        ids = cohorts[wk]

        def returned(k0: int, k1: int) -> int:
            return sum(1 for uid in ids if any(u == uid and wk + timedelta(days=k0) <= at < wk + timedelta(days=k1)
                                               for u, at, *_ in answers))
        retention.append({"cohort_week": wk.isoformat(), "size": len(ids), "returned_week_1": returned(7, 14),
                          "returned_week_4": returned(28, 35)})
    status_counts: Dict[str, int] = {}
    for w in words:
        status_counts[w.get("status") or "PUBLISHED"] = status_counts.get(w.get("status") or "PUBLISHED", 0) + 1
    out: Dict[str, Any] = {
        "range": {"from": p_from.isoformat(), "to": p_to.isoformat(), "timezone": "UTC"},
        "users_total": len(users),
        "registrations_in_range": sum(x["registrations"] for x in daily),
        "active_users": {
            "dau": active_between(to_start, end), "wau": active_between(to_start - timedelta(days=6), end),
            "mau": active_between(to_start - timedelta(days=29), end),
            "definition": 'distinct accounts with at least one answer_submitted event in the UTC window ending on "to"'},
        "daily": daily,
        "vocabulary_progress": {
            "learners_with_progress": len({p.get("user_id") for p in progress}),
            "words_in_progress": sum(1 for p in progress if p.get("status") in ("LEARNING", "RECALLING", "MASTERED")),
            "words_mastered": sum(1 for p in progress if p.get("status") == "MASTERED"),
            "reviews_due_now": sum(1 for p in progress if _aware(p.get("next_review_at")) and _aware(p.get("next_review_at")) <= now),
            "mastered_in_range": sum(1 for p in progress if _aware(p.get("first_mastered_at"))
                                     and start <= _aware(p.get("first_mastered_at")) < end),
        },
        "retention": retention,
        "content_status": status_counts,
    }
    if game_sessions is None:
        out["games"] = {"available": False}
    else:
        rows = [g for g in game_sessions if _aware(g.get("started_at")) and start <= _aware(g.get("started_at")) < end]
        by: Dict[str, int] = {}
        for g in rows:
            by[g["game_id"]] = by.get(g["game_id"], 0) + 1
        out["games"] = {"sessions": len(rows), "completed": sum(1 for g in rows if g.get("status") == "completed"),
                        "players": len({g.get("user_id") for g in rows}), "by_game": by}
    if jobs is None:
        out["generation_jobs"] = {"available": False}
    else:
        js: Dict[str, int] = {}
        for j in jobs:
            at = _aware(j.get("created_at"))
            if at and start <= at < end:
                js[j["status"]] = js.get(j["status"], 0) + 1
        out["generation_jobs"] = js
    return out


# ------------------------------------------------------------------------------------------------ memory
class MemoryPlatformStore:
    """In-memory twin of the PostgreSQL store (tests and local development only)."""

    kind = "memory"

    def __init__(self) -> None:
        self.flags: Dict[str, Dict[str, Any]] = {}
        self.announcements: Dict[str, Dict[str, Any]] = {}
        self.cases: Dict[str, Dict[str, Any]] = {}
        self.notes: List[Dict[str, Any]] = []
        self.users: List[dict] = []
        self.events: List[dict] = []
        self.progress: List[dict] = []
        self.words: List[dict] = []
        self.game_sessions: Optional[List[dict]] = None
        self.jobs: Optional[List[dict]] = None
        self.billing: List[dict] = []
        self.sessions: List[dict] = []
        self.unavailable = False

    def _check(self):
        if self.unavailable:
            raise AdminStoreUnavailable("simulated")

    # flags
    async def list_flags(self) -> Dict[str, Dict[str, Any]]:
        self._check()
        return {k: dict(v) for k, v in self.flags.items()}

    async def put_flag(self, key: str, value: Dict[str, Any], actor: str, expected_version: Optional[int]) -> Dict[str, Any]:
        self._check()
        cur = self.flags.get(key)
        version = int((cur or {}).get("version") or 0)
        if expected_version is not None and expected_version != version:
            raise ConflictError(version)
        row = {"key": key, **value, "version": version + 1, "updated_by": actor, "updated_at": _now().isoformat()}
        self.flags[key] = row
        return dict(row)

    # announcements
    async def list_announcements(self, status: Optional[str] = None) -> List[Dict[str, Any]]:
        self._check()
        rows = [dict(a) for a in self.announcements.values() if not status or a["status"] == status]
        return sorted(rows, key=lambda a: a["updated_at"], reverse=True)

    async def get_announcement(self, aid: str) -> Optional[Dict[str, Any]]:
        self._check()
        a = self.announcements.get(aid)
        return dict(a) if a else None

    async def insert_announcement(self, row: Dict[str, Any]) -> Dict[str, Any]:
        self._check()
        self.announcements[row["id"]] = dict(row)
        return dict(row)

    async def update_announcement(self, aid: str, patch: Dict[str, Any], expected_version: int) -> Dict[str, Any]:
        self._check()
        cur = self.announcements.get(aid)
        if not cur:
            raise KeyError(aid)
        if int(cur["version"]) != int(expected_version):
            raise ConflictError(int(cur["version"]))
        cur.update(patch, version=int(cur["version"]) + 1, updated_at=_now().isoformat())
        return dict(cur)

    # support cases
    async def list_cases(self, status: Optional[str], user_id: Optional[str], limit: int) -> List[Dict[str, Any]]:
        self._check()
        rows = [dict(c) for c in self.cases.values() if (not status or c["status"] == status)
                and (not user_id or c["user_id"] == user_id)]
        return sorted(rows, key=lambda c: c["updated_at"], reverse=True)[:limit]

    async def get_case(self, cid: str) -> Optional[Dict[str, Any]]:
        self._check()
        c = self.cases.get(cid)
        return dict(c) if c else None

    async def insert_case(self, row: Dict[str, Any]) -> Dict[str, Any]:
        self._check()
        self.cases[row["id"]] = dict(row)
        return dict(row)

    async def update_case(self, cid: str, patch: Dict[str, Any], expected_version: int) -> Dict[str, Any]:
        self._check()
        cur = self.cases.get(cid)
        if not cur:
            raise KeyError(cid)
        if int(cur["version"]) != int(expected_version):
            raise ConflictError(int(cur["version"]))
        cur.update(patch, version=int(cur["version"]) + 1, updated_at=_now().isoformat())
        return dict(cur)

    async def add_note(self, case_id: str, author: str, body: str) -> Dict[str, Any]:
        self._check()
        row = {"id": len(self.notes) + 1, "case_id": case_id, "author": author, "body": body,
               "created_at": _now().isoformat()}
        self.notes.append(row)
        return dict(row)

    async def list_notes(self, case_id: str) -> List[Dict[str, Any]]:
        self._check()
        return [dict(n) for n in self.notes if n["case_id"] == case_id]

    # metrics and users (existing tables)
    async def metrics(self, p_from: date, p_to: date) -> Dict[str, Any]:
        self._check()
        return compute_metrics(self.users, self.events, self.progress, self.words, self.game_sessions, self.jobs,
                               p_from, p_to)

    async def search_users(self, q: Optional[str], offset: int, limit: int) -> Tuple[int, List[dict]]:
        rows = self.users
        if q:
            ql = q.lower()
            rows = [u for u in rows if u["user_id"] == q or (u.get("email") or "").lower().startswith(ql)
                    or ql in (u.get("name") or "").lower()]
        rows = sorted(rows, key=lambda u: str(u.get("created_at") or ""), reverse=True)
        return len(rows), [dict(u) for u in rows[offset:offset + limit]]

    async def user_activity(self, user_id: str, days: int = 30) -> Dict[str, Any]:
        since = _now() - timedelta(days=days)
        ev = [e for e in self.events if e.get("user_id") == user_id]
        answers = [e for e in ev if e.get("event") == "answer_submitted" and (_aware(e.get("created_at")) or since) >= since]
        last = max((_aware(e.get("created_at")) for e in ev if _aware(e.get("created_at"))), default=None)
        prog = [p for p in self.progress if p.get("user_id") == user_id]
        games = None if self.game_sessions is None else [g for g in self.game_sessions if g.get("user_id") == user_id]
        history = sorted(({"event": e["event"], "created_at": e.get("created_at")} for e in ev
                          if e.get("event") in SUPPORT_EVENT_ALLOWLIST), key=lambda x: str(x["created_at"]),
                         reverse=True)[:50]
        sessions = [s for s in self.sessions if s.get("user_id") == user_id
                    and (_aware(s.get("expires_at")) or _now()) > _now()]
        return _activity(answers, last, prog, games, history, len(sessions))

    async def billing_events(self, user_id: str) -> List[dict]:
        self._check()
        return sorted((dict(b) for b in self.billing if b.get("user_id") == user_id),
                      key=lambda b: str(b.get("received_at")), reverse=True)[:50]


def _activity(answers: List[dict], last: Optional[datetime], prog: List[dict], games: Optional[List[dict]],
              history: List[dict], active_sessions: int) -> Dict[str, Any]:
    per_day: Dict[str, Dict[str, int]] = {}
    for e in answers:
        at = _aware(e.get("created_at"))
        if not at:
            continue
        d = per_day.setdefault(at.date().isoformat(), {"answers": 0, "correct": 0, "new_words": 0})
        d["answers"] += 1
        props = e.get("props") or {}
        if props.get("correct"):
            d["correct"] += 1
        if props.get("new_word"):
            d["new_words"] += 1
    now = _now()
    return {
        "last_active_at": last.isoformat() if last else None,
        "active_sessions": active_sessions,
        "last_30_days": [{"date": k, **v} for k, v in sorted(per_day.items())],
        "answers_30_days": sum(v["answers"] for v in per_day.values()),
        "vocabulary": {
            "words_started": len(prog),
            "words_learning": sum(1 for p in prog if p.get("status") in ("LEARNING", "RECALLING")),
            "words_mastered": sum(1 for p in prog if p.get("status") == "MASTERED"),
            "reviews_due": sum(1 for p in prog if _aware(p.get("next_review_at")) and _aware(p.get("next_review_at")) <= now),
        },
        "games": None if games is None else {
            "sessions": len(games), "completed": sum(1 for g in games if g.get("status") == "completed"),
            "last_played_at": max((str(g.get("started_at")) for g in games), default=None)},
        "support_history": history,
    }


class ConflictError(Exception):
    def __init__(self, version: int):
        super().__init__("version conflict")
        self.version = version


# ---------------------------------------------------------------------------------------------- supabase
_Q_RE = re.compile(r"^[A-Za-z0-9@._+\- ]{3,100}$")


class SupabasePlatformStore:
    kind = "database"

    def __init__(self, repo) -> None:
        self.repo = repo

    async def _sb(self):
        try:
            return await self.repo._client()
        except Exception as e:  # noqa: BLE001
            raise AdminStoreUnavailable(type(e).__name__)

    async def _run(self, q):
        try:
            return await q.execute()
        except Exception as e:  # noqa: BLE001 - includes a missing table before migration 046
            raise AdminStoreUnavailable(type(e).__name__)

    @staticmethod
    def _j(v):
        return json.loads(json.dumps(v, default=str))

    async def list_flags(self):
        sb = await self._sb()
        r = await self._run(sb.table("platform_flags").select("*"))
        return {x["key"]: x for x in (r.data or [])}

    async def put_flag(self, key, value, actor, expected_version):
        sb = await self._sb()
        cur = (await self.list_flags()).get(key)
        version = int((cur or {}).get("version") or 0)
        if expected_version is not None and expected_version != version:
            raise ConflictError(version)
        row = self._j({"key": key, **value, "version": version + 1, "updated_by": actor, "updated_at": _now()})
        if cur:
            r = await self._run(sb.table("platform_flags").update(row).eq("key", key).eq("version", version))
            if not r.data:
                raise ConflictError(version)
        else:
            r = await self._run(sb.table("platform_flags").insert(row))
        return (r.data or [row])[0]

    async def list_announcements(self, status=None):
        sb = await self._sb()
        q = sb.table("announcements").select("*")
        if status:
            q = q.eq("status", status)
        r = await self._run(q.order("updated_at", desc=True).limit(200))
        return list(r.data or [])

    async def get_announcement(self, aid):
        sb = await self._sb()
        r = await self._run(sb.table("announcements").select("*").eq("id", aid).limit(1))
        return (r.data or [None])[0]

    async def insert_announcement(self, row):
        sb = await self._sb()
        r = await self._run(sb.table("announcements").insert(self._j(row)))
        return (r.data or [row])[0]

    async def update_announcement(self, aid, patch, expected_version):
        sb = await self._sb()
        body = self._j({**patch, "version": int(expected_version) + 1, "updated_at": _now()})
        r = await self._run(sb.table("announcements").update(body).eq("id", aid).eq("version", int(expected_version)))
        if not r.data:
            cur = await self.get_announcement(aid)
            if not cur:
                raise KeyError(aid)
            raise ConflictError(int(cur["version"]))
        return r.data[0]

    async def list_cases(self, status, user_id, limit):
        sb = await self._sb()
        q = sb.table("support_cases").select("*")
        if status:
            q = q.eq("status", status)
        if user_id:
            q = q.eq("user_id", user_id)
        r = await self._run(q.order("updated_at", desc=True).limit(limit))
        return list(r.data or [])

    async def get_case(self, cid):
        sb = await self._sb()
        r = await self._run(sb.table("support_cases").select("*").eq("id", cid).limit(1))
        return (r.data or [None])[0]

    async def insert_case(self, row):
        sb = await self._sb()
        r = await self._run(sb.table("support_cases").insert(self._j(row)))
        return (r.data or [row])[0]

    async def update_case(self, cid, patch, expected_version):
        sb = await self._sb()
        body = self._j({**patch, "version": int(expected_version) + 1, "updated_at": _now()})
        r = await self._run(sb.table("support_cases").update(body).eq("id", cid).eq("version", int(expected_version)))
        if not r.data:
            cur = await self.get_case(cid)
            if not cur:
                raise KeyError(cid)
            raise ConflictError(int(cur["version"]))
        return r.data[0]

    async def add_note(self, case_id, author, body):
        sb = await self._sb()
        r = await self._run(sb.table("support_case_notes").insert({"case_id": case_id, "author": author, "body": body}))
        return (r.data or [{}])[0]

    async def list_notes(self, case_id):
        sb = await self._sb()
        r = await self._run(sb.table("support_case_notes").select("*").eq("case_id", case_id).order("id").limit(500))
        return list(r.data or [])

    async def metrics(self, p_from, p_to):
        sb = await self._sb()
        r = await self._run(sb.rpc("admin_metrics", {"p_from": p_from.isoformat(), "p_to": p_to.isoformat()}))
        data = r.data
        if isinstance(data, list):
            data = data[0] if data else {}
        if isinstance(data, dict) and "admin_metrics" in data and len(data) == 1:
            data = data["admin_metrics"]
        return data or {}

    async def search_users(self, q, offset, limit):
        sb = await self._sb()
        cols = "user_id,email,name,created_at,tier,pro_until,email_verified,onboarded,password_hash"
        query = sb.table("users").select(cols, count="exact")
        if q:
            if q.startswith("user_") and re.fullmatch(r"user_[A-Za-z0-9]{1,40}", q):
                query = query.eq("user_id", q)
            elif _Q_RE.match(q):
                query = query.or_(f"email.ilike.{q.lower()}*,name.ilike.*{q}*")
            else:
                return 0, []
        r = await self._run(query.order("created_at", desc=True).range(offset, offset + limit - 1))
        return int(getattr(r, "count", None) or 0), list(r.data or [])

    async def user_activity(self, user_id, days=30):
        sb = await self._sb()
        since = (_now() - timedelta(days=days)).isoformat()
        ans = await self._run(sb.table("analytics_events").select("created_at,props").eq("user_id", user_id)
                              .eq("event", "answer_submitted").gte("created_at", since)
                              .order("created_at", desc=True).limit(5000))
        last = await self._run(sb.table("analytics_events").select("created_at").eq("user_id", user_id)
                               .order("created_at", desc=True).limit(1))
        hist = await self._run(sb.table("analytics_events").select("event,created_at").eq("user_id", user_id)
                               .in_("event", list(SUPPORT_EVENT_ALLOWLIST)).order("created_at", desc=True).limit(50))
        prog = await self._run(sb.table("user_word_progress").select("status,next_review_at").eq("user_id", user_id)
                               .limit(20000))
        sess = await self._run(sb.table("user_sessions").select("id", count="exact").eq("user_id", user_id)
                               .gt("expires_at", _now().isoformat()).limit(1))
        games = None
        try:
            g = await sb.table("game_sessions").select("status,started_at").eq("user_id", user_id).order(
                "started_at", desc=True).limit(1000).execute()
            games = list(g.data or [])
        except Exception:  # noqa: BLE001 - migration 037 not applied: reported as not available
            games = None
        last_at = _aware(((last.data or [{}])[0] or {}).get("created_at"))
        answers = [{"created_at": x.get("created_at"), "props": x.get("props") or {}} for x in (ans.data or [])]
        return _activity(answers, last_at, list(prog.data or []), games, list(hist.data or []),
                         int(getattr(sess, "count", None) or 0))

    async def billing_events(self, user_id):
        sb = await self._sb()
        r = await self._run(sb.table("billing_events").select("provider,event_id,event_type,outcome,received_at")
                            .eq("user_id", user_id).order("received_at", desc=True).limit(50))
        return list(r.data or [])

    async def list_audit(self, *, sources, actor=None, action=None, subject_type=None, subject_id=None, since=None,
                         until=None, offset=0, limit=50):
        sb = await self._sb()
        q = sb.table("admin_audit_unified").select("*").in_("source", list(sources))
        if actor:
            q = q.eq("actor", actor)
        if action:
            escaped = action.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            q = q.like("action", f"{escaped}%")
        if subject_type:
            q = q.eq("subject_type", subject_type)
        if subject_id:
            q = q.eq("subject_id", subject_id)
        if since:
            q = q.gte("at", since)
        if until:
            q = q.lte("at", until)
        r = await self._run(q.order("at", desc=True).order("source_id", desc=True).range(offset, offset + limit - 1))
        return list(r.data or [])


_STORES: Dict[int, Any] = {}


def platform_store_for(repo):
    key = id(repo)
    st = _STORES.get(key)
    if st is None or getattr(st, "repo", repo) is not repo:
        st = SupabasePlatformStore(repo) if getattr(repo, "ADMIN_V2_SQL", False) else MemoryPlatformStore()
        st.repo = repo
        _STORES[key] = st
    return st
