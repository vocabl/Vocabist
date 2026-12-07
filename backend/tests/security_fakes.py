"""In-memory stand-ins shared by the security regression tests (no database, no network)."""
import asyncio
import copy
import math
import time
from datetime import datetime, timezone

import email_delivery
from passwords import hash_password


class SharedCounters:
    """Same contract as public.rate_limit_hit (migration 023): atomic fixed-window counter,
    windows aligned to the epoch, cost 0 reads, negative cost refunds."""

    def __init__(self):
        self.rows = {}
        self.calls = 0
        self.fail = False          # simulate an unreachable store

    async def rate_limit_hit(self, key, limit, window_s, cost=1):
        self.calls += 1
        await asyncio.sleep(0)       # a real round trip yields; atomicity must not depend on not yielding
        if self.fail:
            raise ConnectionError("store down")
        now = time.time()
        start = math.floor(now / window_s) * window_s
        k = (key, start)
        if cost == 0:
            hits = self.rows.get(k, 0)
        else:
            hits = max(self.rows.get(k, 0) + cost, 0)
            self.rows[k] = hits
        return {"allowed": hits <= limit, "hits": hits, "limit": limit,
                "retry_after": max(1, math.ceil(start + window_s - now))}


class MemRepo(SharedCounters):
    """Users, sessions, reset and verification tokens in memory."""

    def __init__(self):
        super().__init__()
        self.users = {}
        self.sessions = {}
        self.resets = {}
        self.verifs = {}
        self.events = []
        self.profiles = {}
        self.purged = 0

    # ---- users / sessions
    def add_user(self, uid, email, password=None, tier="free", verified=None, **extra):
        u = {"user_id": uid, "email": email, "name": uid, "tier": tier, "onboarded": True,
             "password_hash": hash_password(password) if password else None}
        if verified is not None:
            u["email_verified"] = verified
        u.update(extra)
        self.users[uid] = u
        return u

    async def get_user_by_email(self, email):
        return copy.deepcopy(next((u for u in self.users.values() if u["email"] == email), None))

    async def get_user_by_id(self, uid):
        return copy.deepcopy(self.users.get(uid))

    async def create_user(self, doc):
        assert not any(u["email"] == doc["email"] for u in self.users.values()), "duplicate email"
        self.users[doc["user_id"]] = dict(doc)

    async def update_user(self, uid, upd):
        self.users[uid].update(upd)

    async def create_session(self, doc):
        self.sessions[doc["session_token"]] = dict(doc)

    async def get_session(self, token):
        return copy.deepcopy(self.sessions.get(token))

    async def delete_session(self, token):
        self.sessions.pop(token, None)

    async def delete_user_sessions(self, uid):
        for t in [t for t, s in self.sessions.items() if s["user_id"] == uid]:
            del self.sessions[t]

    async def delete_user_sessions_except(self, uid, keep):
        for t in [t for t, s in self.sessions.items() if s["user_id"] == uid and t != keep]:
            del self.sessions[t]

    async def get_profile(self, uid):
        return copy.deepcopy(self.profiles.get(uid))

    async def create_profile(self, doc):
        self.profiles[doc["user_id"]] = dict(doc)

    async def update_profile(self, uid, upd):
        self.profiles.setdefault(uid, {"user_id": uid}).update(upd)

    async def log_event(self, uid, ev, props):
        self.events.append((uid, ev))

    # ---- password reset
    async def create_password_reset(self, doc):
        self.resets[doc["token_hash"]] = dict(doc)

    async def get_password_reset(self, h):
        return copy.deepcopy(self.resets.get(h))

    async def consume_password_reset(self, h, now):
        d = self.resets.get(h)
        if not d or d["used_at"] is not None or d["expires_at"] <= now:
            return None
        d["used_at"] = now
        return copy.deepcopy(d)

    async def invalidate_password_resets(self, uid, now):
        for d in self.resets.values():
            if d["user_id"] == uid and d["used_at"] is None:
                d["used_at"] = now

    # ---- email verification
    async def create_email_verification(self, doc):
        self.verifs[doc["token_hash"]] = dict(doc)

    async def consume_email_verification(self, h, now):
        d = self.verifs.get(h)
        if not d or d["used_at"] is not None or d["expires_at"] <= now:
            return None
        d["used_at"] = now
        return copy.deepcopy(d)

    async def invalidate_email_verifications(self, uid, now):
        for d in self.verifs.values():
            if d["user_id"] == uid and d["used_at"] is None:
                d["used_at"] = now

    async def purge_expired_security_rows(self):
        self.purged += 1
        return {}


class CapturingSender(email_delivery.EmailSender):
    name = "capture"

    def __init__(self):
        self.sent = []

    async def send(self, message):
        self.sent.append(message)


def utcnow():
    return datetime.now(timezone.utc)


class ContentRepo(MemRepo):
    """MemRepo plus a small word bank, exams and the reads the content endpoints make."""

    def __init__(self):
        super().__init__()
        self.words = {}
        for i in range(1, 13):
            self.words[f"w{i}"] = {
                "id": f"w{i}", "headword": f"word{chr(96 + i)}", "simple_definition": f"meaning {i}",
                "cefr": "B2", "topic": "everyday", "status": "PUBLISHED", "frequency": 3, "academic_importance": 2,
                "exam_relevance": ["gre"] if i <= 6 else (["toefl"] if i <= 9 else []), "synonyms": [], "antonyms": []}
        self.exams = [{"slug": "gre", "name": "GRE"}, {"slug": "toefl", "name": "TOEFL"}, {"slug": "gmat", "name": "GMAT"}]
        self.coach = {}
        self.coach_usage = []
        self.saved = set()
        self.progress = []

    # words
    async def get_word(self, wid):
        return copy.deepcopy(self.words.get(wid))

    async def word_exists(self, wid):
        return wid in self.words

    async def get_word_by_headword(self, hw):
        return next((copy.deepcopy(w) for w in self.words.values() if w["headword"] == hw), None)

    async def get_word_by_canonical_or_headword(self, ckey, hw):
        return await self.get_word_by_headword(hw)

    async def find_published_words(self):
        return [copy.deepcopy(w) for w in self.words.values() if w["status"] == "PUBLISHED"]

    async def find_published_words_by_exam(self, slug):
        return [w for w in await self.find_published_words() if slug in w["exam_relevance"]]

    async def find_published_words_by_exam_ids(self, slug):
        return [w["id"] for w in await self.find_published_words_by_exam(slug)]

    async def count_words_by_exam(self, slug):
        return len(await self.find_published_words_by_exam(slug))

    async def list_words(self, search, topic, cefr, exam, offset, limit):
        rows = await self.find_published_words()
        if exam:
            rows = [w for w in rows if exam in w["exam_relevance"]]
        if search:
            rows = [w for w in rows if search.lower() in w["headword"]]
        rows.sort(key=lambda w: w["headword"])
        return len(rows), rows[offset:offset + limit]

    async def find_words_for_mission(self, seen_ids, exam_slug):
        c = [w for w in await self.find_published_words() if w["id"] not in seen_ids]
        if exam_slug:
            e = [w for w in c if exam_slug in w["exam_relevance"]]
            if e:
                return e
        return c

    async def find_words_by_headwords(self, hws):
        return [copy.deepcopy(w) for w in self.words.values() if w["headword"] in hws]

    async def find_progress_by_words(self, uid, ids):
        return []

    async def load_all_words_minimal(self):
        return [{"id": w["id"], "headword": w["headword"]} for w in self.words.values()]

    # exams / topics / progress
    async def get_exam_by_slug(self, slug):
        return next((dict(e) for e in self.exams if e["slug"] == slug), None)

    async def get_exams(self):
        return [dict(e) for e in self.exams]

    async def get_topics(self):
        return [{"slug": "everyday", "name": "Everyday"}]

    async def get_all_progress(self, uid):
        return list(self.progress)

    async def find_saved_word(self, uid, wid):
        return {"user_id": uid, "word_id": wid} if wid in self.saved else None

    async def get_saved_word_ids(self, uid):
        return set(self.saved)

    async def get_saved_words_sorted(self, uid):
        return list(self.saved)

    async def get_events_since(self, uid, ev, since):
        return []

    # AI coach
    async def get_ai_coach_content(self, wid):
        return self.coach.get(wid)

    async def insert_ai_coach_content(self, doc):
        self.coach[doc["word_id"]] = doc

    async def insert_ai_coach_usage(self, doc):
        self.coach_usage.append(doc)

    async def count_ai_coach_today(self, uid):
        return len(self.coach_usage)
