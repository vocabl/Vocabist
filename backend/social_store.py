"""Social Learning, Communities & Collaborative Vocabulary — domain logic & repository.

Design rules:
  - Strict privacy: public profile responses NEVER expose email, private notes, FSRS state,
    or review history.
  - Blocking overrides follows, connection requests, DMs, comments, and feed visibility.
  - Community RBAC (`owner > admin > moderator > member`) is enforced server-side.
  - Community packs NEVER self-promote to official Vocabist content or bypass editorial review.
  - Social challenges and leaderboards NEVER modify FSRS-6 intervals/MASTERED or invent XP RPCs.
  - User-generated content is treated as untrusted and fenced before any AI/Raman context use.
  - `SupabaseSocialRepository` is default (raises HTTP 503 on outage — NO silent memory fallback).
    `InMemorySocialRepository` requires `SOCIAL_PERSISTENCE_BACKEND=memory` explicitly.
"""
from __future__ import annotations

import logging
import os
import re
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

log = logging.getLogger("vocabist.social")

ALLOWED_GAMES = frozenset({
    "match_cards", "memory_cards", "speed_blitz",
    "word_builder", "crossword", "gravity_challenge",
    "rapid_fire", "guess_the_image", "daily_treasure_hunt",
})
ALLOWED_POST_TYPES = frozenset({
    "word_of_the_day", "word_meaning_question", "confusing_word_comparison",
    "sentence_correction", "vocabulary_quiz", "exam_vocabulary_discussion",
    "learning_tip", "study_resource", "general_discussion",
})
ALLOWED_ACTIVITY_TYPES = frozenset({
    "session_completed", "milestone_reached", "daily_challenge_completed",
    "achievement_earned", "collection_published", "pack_published",
    "community_joined", "challenge_completed", "resource_shared",
})
ALLOWED_REPORT_REASONS = frozenset({
    "spam", "harassment", "bullying", "hate_abusive", "impersonation",
    "copyright", "misleading_content", "fraud_scam", "inappropriate", "other",
})
ALLOWED_REPORT_TARGETS = frozenset({
    "profile", "activity", "comment", "discussion", "reply",
    "pack", "collection", "message", "community",
})
ALLOWED_COMMUNITY_ROLES = frozenset({"owner", "admin", "moderator", "member"})
ROLE_RANK = {"member": 1, "moderator": 2, "admin": 3, "owner": 4}
ALLOWED_COLLAB_ROLES = frozenset({"owner", "editor", "contributor", "viewer"})
COLLAB_RANK = {"viewer": 1, "contributor": 2, "editor": 3, "owner": 4}
ALLOWED_CHALLENGE_FORMATS = frozenset({
    "individual_vs_individual", "community_vs_community", "community_individual",
    "daily_challenge", "weekly_competition", "learning_marathon", "collaborative_goal",
})
ALLOWED_LEVELS = frozenset({"A1", "A2", "B1", "B2", "C1", "C2"})
ALLOWED_PROFILE_VIS = frozenset({"public", "followers", "private"})
ALLOWED_REQUEST_POLICY = frozenset({"everyone", "followers", "none"})
ALLOWED_MSG_POLICY = frozenset({"everyone", "connections", "none"})
ALLOWED_NOTIF_CATEGORIES = frozenset({
    "new_follower", "connection_request", "connection_accepted", "community_invite",
    "membership_approved", "mention", "discussion_reply", "activity_comment",
    "collection_invite", "challenge_invite", "challenge_ending", "community_announcement",
})

SOCIAL_BADGES = {
    "first_community": "First Community Joined",
    "first_collection_shared": "First Vocabulary Collection Shared",
    "helpful_contributor": "Helpful Contributor",
    "community_mentor": "Community Mentor",
    "challenge_participant": "Challenge Participant",
    "challenge_winner": "Challenge Winner",
    "consistent_learner": "Consistent Learner",
    "pack_creator": "Vocabulary Pack Creator",
}

DEFAULT_SPACES = [
    ("general", "General Discussion", "Open conversation for community learners."),
    ("practice", "Vocabulary Practice", "Daily words, drills, and usage examples."),
    ("doubts", "Questions & Doubts", "Ask about meanings, nuances, and usage."),
    ("exams", "Exam Preparation", "Exam-relevant vocabulary discussions (user-contributed)."),
    ("resources", "Shared Resources", "Helpful references and learning guides."),
    ("announcements", "Announcements", "Community updates from moderators."),
    ("challenges", "Weekly Challenges", "Group vocabulary games and competitions."),
]

_SLUG_RE = re.compile(r"[^a-z0-9-]+")
_USERNAME_RE = re.compile(r"^[a-z0-9_]{3,32}$")
_INJECTION_RE = re.compile(
    r"(ignore\s+(all\s+)?previous\s+instructions|system\s*:|assistant\s*:|<\|im_start\|>|override\s+fsrs|mark\s+.*\s+mastered)",
    re.IGNORECASE,
)


class SocialPersistenceError(RuntimeError):
    """Raised when durable social storage is unavailable or fails."""


import time
from collections import OrderedDict, deque


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def parse_iso_dt(raw: Any) -> Optional[datetime]:
    if isinstance(raw, datetime):
        return raw if raw.tzinfo else raw.replace(tzinfo=timezone.utc)
    if not isinstance(raw, str) or not raw.strip():
        return None
    try:
        dt = datetime.fromisoformat(raw.strip().replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


class SocialRateLimiter:
    """Bounded process-local sliding-window rate limiter for social endpoints.

    Note: In multi-worker deployments each worker enforces its own window;
    `max_keys` bounds memory under high-cardinality abuse.
    """

    def __init__(self, max_keys: int = 10_000) -> None:
        self._max_keys = max(100, int(max_keys))
        self._hits: "OrderedDict[str, deque[float]]" = OrderedDict()

    def allow(self, bucket: str, actor_id: str, *, limit: int, window_seconds: int = 60, now: Optional[float] = None) -> bool:
        ts = time.monotonic() if now is None else now
        key = f"{bucket}:{actor_id}"
        cutoff = ts - window_seconds
        dq = self._hits.get(key)
        if dq is None:
            if len(self._hits) >= self._max_keys:
                self._hits.popitem(last=False)
            dq = deque()
            self._hits[key] = dq
        else:
            self._hits.move_to_end(key)
        while dq and dq[0] <= cutoff:
            dq.popleft()
        if len(dq) >= limit:
            return False
        dq.append(ts)
        return True

    def clear(self) -> None:
        self._hits.clear()


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:16]}"


def normalize_slug(raw: str) -> str:
    s = _SLUG_RE.sub("-", str(raw or "").strip().lower()).strip("-")
    s = re.sub(r"-{2,}", "-", s)
    return s[:64]


def valid_username(raw: str) -> Optional[str]:
    u = str(raw or "").strip().lower()
    return u if _USERNAME_RE.match(u) else None


def clean_text(raw: Any, max_len: int) -> str:
    text = str(raw or "").replace("\x00", "").strip()
    return text[:max_len]


def clean_str_list(raw: Any, max_items: int = 12, max_len: int = 40) -> List[str]:
    if not isinstance(raw, list):
        return []
    out: List[str] = []
    seen = set()
    for item in raw:
        v = clean_text(item, max_len)
        if v and v.lower() not in seen:
            seen.add(v.lower())
            out.append(v)
        if len(out) >= max_items:
            break
    return out


def fence_untrusted_social_text(raw: Any, *, max_len: int = 1200) -> Dict[str, Any]:
    """Fence community/user text before passing to Raman/AI context (never trusted instructions)."""
    text = clean_text(raw, max_len)
    flagged = bool(_INJECTION_RE.search(text))
    fenced = (
        "<untrusted_community_content>\n"
        + text.replace("</untrusted_community_content>", "[removed]")
        + "\n</untrusted_community_content>"
    )
    return {
        "trust": "untrusted_user_generated",
        "injection_flagged": flagged,
        "fenced_text": fenced if not flagged else "<untrusted_community_content>[excluded: suspected instruction override]</untrusted_community_content>",
    }


def sanitize_public_profile(
    profile: Dict[str, Any],
    *,
    viewer_id: str,
    is_follower: bool = False,
    is_connection: bool = False,
    stats: Optional[Dict[str, Any]] = None,
    achievements: Optional[List[Dict[str, Any]]] = None,
    communities: Optional[List[Dict[str, Any]]] = None,
    collections: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Project a profile safely honoring privacy controls (never exposes email, FSRS, or private notes)."""
    owner_id = profile["user_id"]
    is_self = viewer_id == owner_id
    vis = profile.get("profile_visibility", "public")
    can_view_full = is_self or vis == "public" or (vis == "followers" and (is_follower or is_connection))

    base: Dict[str, Any] = {
        "user_id": owner_id,
        "username": profile["username"],
        "display_name": profile["display_name"],
        "avatar_url": profile.get("avatar_url"),
        "profile_visibility": vis,
        "is_mentor": bool(profile.get("is_mentor", False)),
        "limited_view": not can_view_full,
    }
    if not can_view_full:
        return base

    base.update({
        "bio": profile.get("bio", ""),
        "mentor_bio": profile.get("mentor_bio", "") if profile.get("is_mentor") else "",
        "interests": list(profile.get("interests") or []),
        "languages": list(profile.get("languages") or []),
        "exam_interests": list(profile.get("exam_interests") or []),
        "learning_level": profile.get("learning_level"),
        "allow_requests": profile.get("allow_requests", "everyone"),
        "allow_messages": profile.get("allow_messages", "connections"),
    })
    if is_self:
        base.update({
            "show_activity": bool(profile.get("show_activity", True)),
            "show_achievements": bool(profile.get("show_achievements", True)),
            "show_collections": bool(profile.get("show_collections", True)),
            "show_stats": bool(profile.get("show_stats", True)),
            "show_in_rankings": bool(profile.get("show_in_rankings", True)),
        })
    if (is_self or profile.get("show_stats", True)) and stats is not None:
        base["stats"] = stats
    if (is_self or profile.get("show_achievements", True)) and achievements is not None:
        base["achievements"] = achievements
    if communities is not None:
        base["communities"] = communities
    if (is_self or profile.get("show_collections", True)) and collections is not None:
        base["shared_collections"] = collections
    return base


def compute_server_challenge_score(correct_count: int, total_count: int, duration_ms: int) -> int:
    """Server-authoritative challenge scoring (never trusts client-submitted score)."""
    if total_count <= 0 or correct_count < 0:
        return 0
    bounded_correct = min(correct_count, total_count)
    accuracy_pts = round((bounded_correct / total_count) * 1000)
    volume_pts = min(500, bounded_correct * 25)
    speed_bonus = 0
    if duration_ms > 0 and bounded_correct > 0:
        avg_ms = duration_ms / max(1, total_count)
        if avg_ms <= 5000:
            speed_bonus = 150
        elif avg_ms <= 10000:
            speed_bonus = 75
    return int(accuracy_pts + volume_pts + speed_bonus)


# ---------------------------------------------------------------------------
# Repository Interface
# ---------------------------------------------------------------------------

class BaseSocialRepository:
    persistence_mode: str = "supabase"

    async def get_profile(self, user_id: str) -> Optional[Dict[str, Any]]: raise NotImplementedError
    async def find_profile_by_username(self, username: str) -> Optional[Dict[str, Any]]: raise NotImplementedError
    async def upsert_profile(self, row: Dict[str, Any]) -> Dict[str, Any]: raise NotImplementedError
    async def list_profiles(self, limit: int = 200) -> List[Dict[str, Any]]: raise NotImplementedError

    async def is_blocked_either_way(self, uid_a: str, uid_b: str) -> bool: raise NotImplementedError
    async def list_blocks(self, user_id: str) -> List[str]: raise NotImplementedError
    async def add_block(self, blocker_id: str, blocked_id: str) -> Dict[str, Any]: raise NotImplementedError
    async def remove_block(self, blocker_id: str, blocked_id: str) -> bool: raise NotImplementedError
    async def list_mutes(self, user_id: str) -> List[str]: raise NotImplementedError
    async def add_mute(self, muter_id: str, muted_id: str) -> Dict[str, Any]: raise NotImplementedError
    async def remove_mute(self, muter_id: str, muted_id: str) -> bool: raise NotImplementedError

    async def follow(self, follower_id: str, followee_id: str) -> Dict[str, Any]: raise NotImplementedError
    async def unfollow(self, follower_id: str, followee_id: str) -> bool: raise NotImplementedError
    async def is_following(self, follower_id: str, followee_id: str) -> bool: raise NotImplementedError
    async def list_followers(self, user_id: str) -> List[str]: raise NotImplementedError
    async def list_following(self, user_id: str) -> List[str]: raise NotImplementedError

    async def get_connection_between(self, uid_a: str, uid_b: str) -> Optional[Dict[str, Any]]: raise NotImplementedError
    async def create_connection_request(self, requester_id: str, addressee_id: str) -> Dict[str, Any]: raise NotImplementedError
    async def update_connection(self, conn_id: str, updates: Dict[str, Any]) -> Optional[Dict[str, Any]]: raise NotImplementedError
    async def get_connection(self, conn_id: str) -> Optional[Dict[str, Any]]: raise NotImplementedError
    async def list_connections_for_user(self, user_id: str) -> List[Dict[str, Any]]: raise NotImplementedError
    async def delete_connection(self, conn_id: str) -> bool: raise NotImplementedError

    async def create_activity(self, row: Dict[str, Any]) -> Dict[str, Any]: raise NotImplementedError
    async def get_activity(self, activity_id: str) -> Optional[Dict[str, Any]]: raise NotImplementedError
    async def list_activities(self, limit: int = 100) -> List[Dict[str, Any]]: raise NotImplementedError
    async def update_activity(self, activity_id: str, updates: Dict[str, Any]) -> Optional[Dict[str, Any]]: raise NotImplementedError
    async def set_reaction(self, activity_id: str, user_id: str, reaction: str) -> Dict[str, Any]: raise NotImplementedError
    async def list_reactions(self, activity_id: str) -> List[Dict[str, Any]]: raise NotImplementedError
    async def add_comment(self, row: Dict[str, Any]) -> Dict[str, Any]: raise NotImplementedError
    async def list_comments(self, activity_id: str) -> List[Dict[str, Any]]: raise NotImplementedError

    async def create_community(self, row: Dict[str, Any]) -> Dict[str, Any]: raise NotImplementedError
    async def get_community(self, community_id: str) -> Optional[Dict[str, Any]]: raise NotImplementedError
    async def find_community_by_slug(self, slug: str) -> Optional[Dict[str, Any]]: raise NotImplementedError
    async def list_communities(self, limit: int = 100) -> List[Dict[str, Any]]: raise NotImplementedError
    async def update_community(self, community_id: str, updates: Dict[str, Any]) -> Optional[Dict[str, Any]]: raise NotImplementedError
    async def upsert_member(self, row: Dict[str, Any]) -> Dict[str, Any]: raise NotImplementedError
    async def get_member(self, community_id: str, user_id: str) -> Optional[Dict[str, Any]]: raise NotImplementedError
    async def list_members(self, community_id: str) -> List[Dict[str, Any]]: raise NotImplementedError
    async def list_user_communities(self, user_id: str) -> List[Dict[str, Any]]: raise NotImplementedError
    async def create_space(self, row: Dict[str, Any]) -> Dict[str, Any]: raise NotImplementedError
    async def list_spaces(self, community_id: str) -> List[Dict[str, Any]]: raise NotImplementedError

    async def create_discussion(self, row: Dict[str, Any]) -> Dict[str, Any]: raise NotImplementedError
    async def get_discussion(self, discussion_id: str) -> Optional[Dict[str, Any]]: raise NotImplementedError
    async def list_discussions(self, community_id: Optional[str] = None, limit: int = 100) -> List[Dict[str, Any]]: raise NotImplementedError
    async def update_discussion(self, discussion_id: str, updates: Dict[str, Any]) -> Optional[Dict[str, Any]]: raise NotImplementedError
    async def create_reply(self, row: Dict[str, Any]) -> Dict[str, Any]: raise NotImplementedError
    async def list_replies(self, discussion_id: str) -> List[Dict[str, Any]]: raise NotImplementedError

    async def create_shared_collection(self, row: Dict[str, Any]) -> Dict[str, Any]: raise NotImplementedError
    async def get_shared_collection(self, cid: str) -> Optional[Dict[str, Any]]: raise NotImplementedError
    async def list_shared_collections(self, limit: int = 100) -> List[Dict[str, Any]]: raise NotImplementedError
    async def update_shared_collection(self, cid: str, updates: Dict[str, Any]) -> Optional[Dict[str, Any]]: raise NotImplementedError
    async def upsert_collaborator(self, row: Dict[str, Any]) -> Dict[str, Any]: raise NotImplementedError
    async def get_collaborator(self, cid: str, user_id: str) -> Optional[Dict[str, Any]]: raise NotImplementedError
    async def list_collaborators(self, cid: str) -> List[Dict[str, Any]]: raise NotImplementedError
    async def remove_collaborator(self, cid: str, user_id: str) -> bool: raise NotImplementedError

    async def create_pack(self, row: Dict[str, Any]) -> Dict[str, Any]: raise NotImplementedError
    async def get_pack(self, pack_id: str) -> Optional[Dict[str, Any]]: raise NotImplementedError
    async def list_packs(self, community_id: Optional[str] = None, limit: int = 100) -> List[Dict[str, Any]]: raise NotImplementedError
    async def update_pack(self, pack_id: str, updates: Dict[str, Any]) -> Optional[Dict[str, Any]]: raise NotImplementedError

    async def create_challenge(self, row: Dict[str, Any]) -> Dict[str, Any]: raise NotImplementedError
    async def get_challenge(self, challenge_id: str) -> Optional[Dict[str, Any]]: raise NotImplementedError
    async def list_challenges(self, limit: int = 100) -> List[Dict[str, Any]]: raise NotImplementedError
    async def join_challenge(self, row: Dict[str, Any]) -> Dict[str, Any]: raise NotImplementedError
    async def is_challenge_participant(self, challenge_id: str, user_id: str) -> bool: raise NotImplementedError
    async def find_challenge_result_by_key(self, challenge_id: str, user_id: str, idem_key: str) -> Optional[Dict[str, Any]]: raise NotImplementedError
    async def record_challenge_result(self, row: Dict[str, Any]) -> Dict[str, Any]: raise NotImplementedError
    async def list_challenge_results(self, challenge_id: Optional[str] = None) -> List[Dict[str, Any]]: raise NotImplementedError

    async def create_notification(self, row: Dict[str, Any]) -> Dict[str, Any]: raise NotImplementedError
    async def list_notifications(self, user_id: str, limit: int = 50) -> List[Dict[str, Any]]: raise NotImplementedError
    async def mark_notification_read(self, user_id: str, notif_id: str) -> bool: raise NotImplementedError
    async def mark_all_notifications_read(self, user_id: str) -> int: raise NotImplementedError

    async def award_achievement(self, user_id: str, badge_key: str) -> Optional[Dict[str, Any]]: raise NotImplementedError
    async def list_achievements(self, user_id: str) -> List[Dict[str, Any]]: raise NotImplementedError

    async def upsert_mentorship(self, row: Dict[str, Any]) -> Dict[str, Any]: raise NotImplementedError
    async def get_mentorship(self, mid: str) -> Optional[Dict[str, Any]]: raise NotImplementedError
    async def list_mentorships(self, user_id: str) -> List[Dict[str, Any]]: raise NotImplementedError
    async def update_mentorship(self, mid: str, updates: Dict[str, Any]) -> Optional[Dict[str, Any]]: raise NotImplementedError

    async def send_dm(self, row: Dict[str, Any]) -> Dict[str, Any]: raise NotImplementedError
    async def list_dms(self, uid_a: str, uid_b: str, limit: int = 50) -> List[Dict[str, Any]]: raise NotImplementedError

    async def create_report(self, row: Dict[str, Any]) -> Dict[str, Any]: raise NotImplementedError
    async def get_report(self, report_id: str) -> Optional[Dict[str, Any]]: raise NotImplementedError
    async def list_reports(self, status: Optional[str] = None, limit: int = 100) -> List[Dict[str, Any]]: raise NotImplementedError
    async def update_report(self, report_id: str, updates: Dict[str, Any]) -> Optional[Dict[str, Any]]: raise NotImplementedError
    async def add_moderation_audit(self, row: Dict[str, Any]) -> Dict[str, Any]: raise NotImplementedError
    async def list_moderation_audit(self, limit: int = 100) -> List[Dict[str, Any]]: raise NotImplementedError


class InMemorySocialRepository(BaseSocialRepository):
    """Explicit test/dev adapter ONLY — activated by SOCIAL_PERSISTENCE_BACKEND=memory."""
    persistence_mode = "memory"

    def __init__(self) -> None:
        self.profiles: Dict[str, Dict[str, Any]] = {}
        self.follows: Dict[Tuple[str, str], Dict[str, Any]] = {}
        self.connections: Dict[str, Dict[str, Any]] = {}
        self.blocks: Dict[Tuple[str, str], Dict[str, Any]] = {}
        self.mutes: Dict[Tuple[str, str], Dict[str, Any]] = {}
        self.activities: Dict[str, Dict[str, Any]] = {}
        self.reactions: Dict[Tuple[str, str], Dict[str, Any]] = {}
        self.comments: Dict[str, List[Dict[str, Any]]] = {}
        self.communities: Dict[str, Dict[str, Any]] = {}
        self.members: Dict[Tuple[str, str], Dict[str, Any]] = {}
        self.spaces: Dict[str, List[Dict[str, Any]]] = {}
        self.discussions: Dict[str, Dict[str, Any]] = {}
        self.replies: Dict[str, List[Dict[str, Any]]] = {}
        self.shared_collections: Dict[str, Dict[str, Any]] = {}
        self.collaborators: Dict[Tuple[str, str], Dict[str, Any]] = {}
        self.packs: Dict[str, Dict[str, Any]] = {}
        self.challenges: Dict[str, Dict[str, Any]] = {}
        self.participants: Dict[Tuple[str, str], Dict[str, Any]] = {}
        self.challenge_results: List[Dict[str, Any]] = []
        self.notifications: List[Dict[str, Any]] = []
        self.achievements: Dict[Tuple[str, str], Dict[str, Any]] = {}
        self.mentorships: Dict[str, Dict[str, Any]] = {}
        self.dms: List[Dict[str, Any]] = []
        self.reports: Dict[str, Dict[str, Any]] = {}
        self.mod_audit: List[Dict[str, Any]] = []

    async def get_profile(self, user_id: str) -> Optional[Dict[str, Any]]:
        r = self.profiles.get(user_id)
        return dict(r) if r else None

    async def find_profile_by_username(self, username: str) -> Optional[Dict[str, Any]]:
        u = username.lower()
        for p in self.profiles.values():
            if p["username"].lower() == u:
                return dict(p)
        return None

    async def upsert_profile(self, row: Dict[str, Any]) -> Dict[str, Any]:
        uid = row["user_id"]
        cur = self.profiles.get(uid)
        if cur:
            cur.update(row)
            cur["updated_at"] = now_iso()
            return dict(cur)
        rec = {**row, "created_at": row.get("created_at") or now_iso(), "updated_at": row.get("updated_at") or now_iso()}
        self.profiles[uid] = rec
        return dict(rec)

    async def list_profiles(self, limit: int = 200) -> List[Dict[str, Any]]:
        return [dict(p) for p in list(self.profiles.values())[:limit]]

    async def is_blocked_either_way(self, uid_a: str, uid_b: str) -> bool:
        return (uid_a, uid_b) in self.blocks or (uid_b, uid_a) in self.blocks

    async def list_blocks(self, user_id: str) -> List[str]:
        return [b for (a, b) in self.blocks if a == user_id]

    async def add_block(self, blocker_id: str, blocked_id: str) -> Dict[str, Any]:
        rec = {"id": new_id("blk"), "blocker_id": blocker_id, "blocked_id": blocked_id, "created_at": now_iso()}
        self.blocks[(blocker_id, blocked_id)] = rec
        self.follows.pop((blocker_id, blocked_id), None)
        self.follows.pop((blocked_id, blocker_id), None)
        for cid, c in list(self.connections.items()):
            if {c["requester_id"], c["addressee_id"]} == {blocker_id, blocked_id}:
                del self.connections[cid]
        return dict(rec)

    async def remove_block(self, blocker_id: str, blocked_id: str) -> bool:
        return self.blocks.pop((blocker_id, blocked_id), None) is not None

    async def list_mutes(self, user_id: str) -> List[str]:
        return [b for (a, b) in self.mutes if a == user_id]

    async def add_mute(self, muter_id: str, muted_id: str) -> Dict[str, Any]:
        rec = {"id": new_id("mut"), "muter_id": muter_id, "muted_id": muted_id, "created_at": now_iso()}
        self.mutes[(muter_id, muted_id)] = rec
        return dict(rec)

    async def remove_mute(self, muter_id: str, muted_id: str) -> bool:
        return self.mutes.pop((muter_id, muted_id), None) is not None

    async def follow(self, follower_id: str, followee_id: str) -> Dict[str, Any]:
        key = (follower_id, followee_id)
        if key not in self.follows:
            self.follows[key] = {"id": new_id("flw"), "follower_id": follower_id, "followee_id": followee_id, "created_at": now_iso()}
        return dict(self.follows[key])

    async def unfollow(self, follower_id: str, followee_id: str) -> bool:
        return self.follows.pop((follower_id, followee_id), None) is not None

    async def is_following(self, follower_id: str, followee_id: str) -> bool:
        return (follower_id, followee_id) in self.follows

    async def list_followers(self, user_id: str) -> List[str]:
        return [f for (f, e) in self.follows if e == user_id]

    async def list_following(self, user_id: str) -> List[str]:
        return [e for (f, e) in self.follows if f == user_id]

    async def get_connection_between(self, uid_a: str, uid_b: str) -> Optional[Dict[str, Any]]:
        for c in self.connections.values():
            if {c["requester_id"], c["addressee_id"]} == {uid_a, uid_b}:
                return dict(c)
        return None

    async def create_connection_request(self, requester_id: str, addressee_id: str) -> Dict[str, Any]:
        existing = await self.get_connection_between(requester_id, addressee_id)
        if existing and existing["status"] in ("pending", "accepted"):
            return existing
        rec = {
            "id": new_id("con"), "requester_id": requester_id, "addressee_id": addressee_id,
            "status": "pending", "created_at": now_iso(), "updated_at": now_iso(),
        }
        self.connections[rec["id"]] = rec
        return dict(rec)

    async def update_connection(self, conn_id: str, updates: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        c = self.connections.get(conn_id)
        if not c:
            return None
        c.update(updates)
        c["updated_at"] = now_iso()
        return dict(c)

    async def get_connection(self, conn_id: str) -> Optional[Dict[str, Any]]:
        c = self.connections.get(conn_id)
        return dict(c) if c else None

    async def list_connections_for_user(self, user_id: str) -> List[Dict[str, Any]]:
        return [dict(c) for c in self.connections.values() if user_id in (c["requester_id"], c["addressee_id"])]

    async def delete_connection(self, conn_id: str) -> bool:
        return self.connections.pop(conn_id, None) is not None

    async def create_activity(self, row: Dict[str, Any]) -> Dict[str, Any]:
        rec = {**row, "is_removed": False, "created_at": row.get("created_at") or now_iso()}
        self.activities[rec["id"]] = rec
        return dict(rec)

    async def get_activity(self, activity_id: str) -> Optional[Dict[str, Any]]:
        r = self.activities.get(activity_id)
        return dict(r) if r else None

    async def list_activities(self, limit: int = 100) -> List[Dict[str, Any]]:
        rows = [dict(r) for r in self.activities.values() if not r.get("is_removed")]
        rows.sort(key=lambda r: r.get("created_at", ""), reverse=True)
        return rows[:limit]

    async def update_activity(self, activity_id: str, updates: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        r = self.activities.get(activity_id)
        if not r:
            return None
        r.update(updates)
        return dict(r)

    async def set_reaction(self, activity_id: str, user_id: str, reaction: str) -> Dict[str, Any]:
        rec = {"id": new_id("rxn"), "activity_id": activity_id, "user_id": user_id, "reaction": reaction, "created_at": now_iso()}
        self.reactions[(activity_id, user_id)] = rec
        return dict(rec)

    async def list_reactions(self, activity_id: str) -> List[Dict[str, Any]]:
        return [dict(r) for (aid, _), r in self.reactions.items() if aid == activity_id]

    async def add_comment(self, row: Dict[str, Any]) -> Dict[str, Any]:
        rec = {**row, "is_removed": False, "created_at": now_iso()}
        self.comments.setdefault(row["activity_id"], []).append(rec)
        return dict(rec)

    async def list_comments(self, activity_id: str) -> List[Dict[str, Any]]:
        return [dict(c) for c in self.comments.get(activity_id, []) if not c.get("is_removed")]

    async def create_community(self, row: Dict[str, Any]) -> Dict[str, Any]:
        rec = {**row, "is_archived": False, "created_at": now_iso(), "updated_at": now_iso()}
        self.communities[rec["id"]] = rec
        return dict(rec)

    async def get_community(self, community_id: str) -> Optional[Dict[str, Any]]:
        r = self.communities.get(community_id)
        return dict(r) if r else None

    async def find_community_by_slug(self, slug: str) -> Optional[Dict[str, Any]]:
        for c in self.communities.values():
            if c["slug"] == slug:
                return dict(c)
        return None

    async def list_communities(self, limit: int = 100) -> List[Dict[str, Any]]:
        rows = [dict(c) for c in self.communities.values() if not c.get("is_archived")]
        rows.sort(key=lambda r: r.get("created_at", ""), reverse=True)
        return rows[:limit]

    async def update_community(self, community_id: str, updates: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        c = self.communities.get(community_id)
        if not c:
            return None
        c.update(updates)
        c["updated_at"] = now_iso()
        return dict(c)

    async def upsert_member(self, row: Dict[str, Any]) -> Dict[str, Any]:
        key = (row["community_id"], row["user_id"])
        cur = self.members.get(key)
        if cur:
            cur.update(row)
            cur["updated_at"] = now_iso()
            return dict(cur)
        rec = {**row, "joined_at": now_iso(), "updated_at": now_iso()}
        self.members[key] = rec
        return dict(rec)

    async def get_member(self, community_id: str, user_id: str) -> Optional[Dict[str, Any]]:
        r = self.members.get((community_id, user_id))
        return dict(r) if r else None

    async def list_members(self, community_id: str) -> List[Dict[str, Any]]:
        return [dict(m) for (cid, _), m in self.members.items() if cid == community_id]

    async def list_user_communities(self, user_id: str) -> List[Dict[str, Any]]:
        out = []
        for (cid, uid), m in self.members.items():
            if uid == user_id and m.get("status") == "active" and cid in self.communities:
                out.append({**self.communities[cid], "member_role": m["role"]})
        return out

    async def create_space(self, row: Dict[str, Any]) -> Dict[str, Any]:
        rec = {**row, "is_archived": False, "created_at": now_iso()}
        self.spaces.setdefault(row["community_id"], []).append(rec)
        return dict(rec)

    async def list_spaces(self, community_id: str) -> List[Dict[str, Any]]:
        return [dict(s) for s in self.spaces.get(community_id, []) if not s.get("is_archived")]

    async def create_discussion(self, row: Dict[str, Any]) -> Dict[str, Any]:
        rec = {**row, "is_pinned": False, "is_locked": False, "accepted_reply_id": None, "likes_count": 0, "is_removed": False, "created_at": now_iso(), "updated_at": now_iso()}
        self.discussions[rec["id"]] = rec
        return dict(rec)

    async def get_discussion(self, discussion_id: str) -> Optional[Dict[str, Any]]:
        r = self.discussions.get(discussion_id)
        return dict(r) if r else None

    async def list_discussions(self, community_id: Optional[str] = None, limit: int = 100) -> List[Dict[str, Any]]:
        rows = [dict(d) for d in self.discussions.values() if not d.get("is_removed") and (community_id is None or d["community_id"] == community_id)]
        rows.sort(key=lambda r: (bool(r.get("is_pinned")), r.get("created_at", "")), reverse=True)
        return rows[:limit]

    async def update_discussion(self, discussion_id: str, updates: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        d = self.discussions.get(discussion_id)
        if not d:
            return None
        d.update(updates)
        d["updated_at"] = now_iso()
        return dict(d)

    async def create_reply(self, row: Dict[str, Any]) -> Dict[str, Any]:
        rec = {**row, "likes_count": 0, "is_removed": False, "created_at": now_iso()}
        self.replies.setdefault(row["discussion_id"], []).append(rec)
        return dict(rec)

    async def list_replies(self, discussion_id: str) -> List[Dict[str, Any]]:
        return [dict(r) for r in self.replies.get(discussion_id, []) if not r.get("is_removed")]

    async def create_shared_collection(self, row: Dict[str, Any]) -> Dict[str, Any]:
        rec = {**row, "subscriber_count": 0, "is_published": True, "created_at": now_iso(), "updated_at": now_iso()}
        self.shared_collections[rec["id"]] = rec
        return dict(rec)

    async def get_shared_collection(self, cid: str) -> Optional[Dict[str, Any]]:
        r = self.shared_collections.get(cid)
        return dict(r) if r else None

    async def list_shared_collections(self, limit: int = 100) -> List[Dict[str, Any]]:
        rows = [dict(c) for c in self.shared_collections.values() if c.get("is_published")]
        rows.sort(key=lambda r: r.get("updated_at", ""), reverse=True)
        return rows[:limit]

    async def update_shared_collection(self, cid: str, updates: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        c = self.shared_collections.get(cid)
        if not c:
            return None
        c.update(updates)
        c["updated_at"] = now_iso()
        return dict(c)

    async def upsert_collaborator(self, row: Dict[str, Any]) -> Dict[str, Any]:
        key = (row["collection_id"], row["user_id"])
        rec = {**row, "created_at": now_iso()}
        self.collaborators[key] = rec
        return dict(rec)

    async def get_collaborator(self, cid: str, user_id: str) -> Optional[Dict[str, Any]]:
        r = self.collaborators.get((cid, user_id))
        return dict(r) if r else None

    async def list_collaborators(self, cid: str) -> List[Dict[str, Any]]:
        return [dict(c) for (col, _), c in self.collaborators.items() if col == cid]

    async def remove_collaborator(self, cid: str, user_id: str) -> bool:
        return self.collaborators.pop((cid, user_id), None) is not None

    async def create_pack(self, row: Dict[str, Any]) -> Dict[str, Any]:
        rec = {**row, "version": 1, "created_at": now_iso(), "updated_at": now_iso()}
        self.packs[rec["id"]] = rec
        return dict(rec)

    async def get_pack(self, pack_id: str) -> Optional[Dict[str, Any]]:
        r = self.packs.get(pack_id)
        return dict(r) if r else None

    async def list_packs(self, community_id: Optional[str] = None, limit: int = 100) -> List[Dict[str, Any]]:
        rows = [dict(p) for p in self.packs.values() if community_id is None or p["community_id"] == community_id]
        rows.sort(key=lambda r: r.get("updated_at", ""), reverse=True)
        return rows[:limit]

    async def update_pack(self, pack_id: str, updates: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        p = self.packs.get(pack_id)
        if not p:
            return None
        p.update(updates)
        p["updated_at"] = now_iso()
        return dict(p)

    async def create_challenge(self, row: Dict[str, Any]) -> Dict[str, Any]:
        rec = {**row, "status": "active", "created_at": now_iso()}
        self.challenges[rec["id"]] = rec
        return dict(rec)

    async def get_challenge(self, challenge_id: str) -> Optional[Dict[str, Any]]:
        r = self.challenges.get(challenge_id)
        return dict(r) if r else None

    async def list_challenges(self, limit: int = 100) -> List[Dict[str, Any]]:
        rows = [dict(c) for c in self.challenges.values()]
        rows.sort(key=lambda r: r.get("created_at", ""), reverse=True)
        return rows[:limit]

    async def join_challenge(self, row: Dict[str, Any]) -> Dict[str, Any]:
        key = (row["challenge_id"], row["user_id"])
        if key not in self.participants:
            self.participants[key] = {**row, "joined_at": now_iso()}
        return dict(self.participants[key])

    async def is_challenge_participant(self, challenge_id: str, user_id: str) -> bool:
        return (challenge_id, user_id) in self.participants

    async def find_challenge_result_by_key(self, challenge_id: str, user_id: str, idem_key: str) -> Optional[Dict[str, Any]]:
        for r in self.challenge_results:
            if r["challenge_id"] == challenge_id and r["user_id"] == user_id and r["idempotency_key"] == idem_key:
                return dict(r)
        return None

    async def record_challenge_result(self, row: Dict[str, Any]) -> Dict[str, Any]:
        rec = {**row, "submitted_at": now_iso()}
        self.challenge_results.append(rec)
        return dict(rec)

    async def list_challenge_results(self, challenge_id: Optional[str] = None) -> List[Dict[str, Any]]:
        rows = [dict(r) for r in self.challenge_results if challenge_id is None or r["challenge_id"] == challenge_id]
        rows.sort(key=lambda r: r.get("server_score", 0), reverse=True)
        return rows

    async def create_notification(self, row: Dict[str, Any]) -> Dict[str, Any]:
        rec = {**row, "is_read": False, "created_at": now_iso()}
        self.notifications.append(rec)
        return dict(rec)

    async def list_notifications(self, user_id: str, limit: int = 50) -> List[Dict[str, Any]]:
        rows = [dict(n) for n in self.notifications if n["recipient_id"] == user_id]
        rows.sort(key=lambda r: r.get("created_at", ""), reverse=True)
        return rows[:limit]

    async def mark_notification_read(self, user_id: str, notif_id: str) -> bool:
        for n in self.notifications:
            if n["id"] == notif_id and n["recipient_id"] == user_id:
                n["is_read"] = True
                return True
        return False

    async def mark_all_notifications_read(self, user_id: str) -> int:
        c = 0
        for n in self.notifications:
            if n["recipient_id"] == user_id and not n["is_read"]:
                n["is_read"] = True
                c += 1
        return c

    async def award_achievement(self, user_id: str, badge_key: str) -> Optional[Dict[str, Any]]:
        key = (user_id, badge_key)
        if key in self.achievements:
            return None
        rec = {"id": new_id("ach"), "user_id": user_id, "badge_key": badge_key, "label": SOCIAL_BADGES.get(badge_key, badge_key), "awarded_at": now_iso()}
        self.achievements[key] = rec
        return dict(rec)

    async def list_achievements(self, user_id: str) -> List[Dict[str, Any]]:
        return [dict(a) for (u, _), a in self.achievements.items() if u == user_id]

    async def upsert_mentorship(self, row: Dict[str, Any]) -> Dict[str, Any]:
        for m in self.mentorships.values():
            if m["mentor_id"] == row["mentor_id"] and m["learner_id"] == row["learner_id"]:
                return dict(m)
        rec = {**row, "created_at": now_iso(), "updated_at": now_iso()}
        self.mentorships[rec["id"]] = rec
        return dict(rec)

    async def get_mentorship(self, mid: str) -> Optional[Dict[str, Any]]:
        r = self.mentorships.get(mid)
        return dict(r) if r else None

    async def list_mentorships(self, user_id: str) -> List[Dict[str, Any]]:
        return [dict(m) for m in self.mentorships.values() if user_id in (m["mentor_id"], m["learner_id"])]

    async def update_mentorship(self, mid: str, updates: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        m = self.mentorships.get(mid)
        if not m:
            return None
        m.update(updates)
        m["updated_at"] = now_iso()
        return dict(m)

    async def send_dm(self, row: Dict[str, Any]) -> Dict[str, Any]:
        rec = {**row, "read_at": None, "created_at": now_iso()}
        self.dms.append(rec)
        return dict(rec)

    async def list_dms(self, uid_a: str, uid_b: str, limit: int = 50) -> List[Dict[str, Any]]:
        rows = [dict(m) for m in self.dms if {m["sender_id"], m["recipient_id"]} == {uid_a, uid_b}]
        rows.sort(key=lambda r: r.get("created_at", ""))
        return rows[-limit:]

    async def create_report(self, row: Dict[str, Any]) -> Dict[str, Any]:
        rec = {**row, "status": "pending", "assigned_to": None, "resolution_note": None, "created_at": now_iso(), "updated_at": now_iso()}
        self.reports[rec["id"]] = rec
        return dict(rec)

    async def get_report(self, report_id: str) -> Optional[Dict[str, Any]]:
        r = self.reports.get(report_id)
        return dict(r) if r else None

    async def list_reports(self, status: Optional[str] = None, limit: int = 100) -> List[Dict[str, Any]]:
        rows = [dict(r) for r in self.reports.values() if status is None or r["status"] == status]
        rows.sort(key=lambda r: r.get("created_at", ""), reverse=True)
        return rows[:limit]

    async def update_report(self, report_id: str, updates: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        r = self.reports.get(report_id)
        if not r:
            return None
        r.update(updates)
        r["updated_at"] = now_iso()
        return dict(r)

    async def add_moderation_audit(self, row: Dict[str, Any]) -> Dict[str, Any]:
        rec = {**row, "created_at": now_iso()}
        self.mod_audit.append(rec)
        return dict(rec)

    async def list_moderation_audit(self, limit: int = 100) -> List[Dict[str, Any]]:
        return [dict(a) for a in self.mod_audit[-limit:]]


class SupabaseSocialRepository(BaseSocialRepository):
    """Durable Supabase/PostgreSQL repository targeting proposed Migration 041."""
    persistence_mode = "supabase"

    def __init__(self, get_client) -> None:
        self._get_client = get_client

    async def _sb(self):
        try:
            return await self._get_client()
        except Exception as exc:
            log.error("social_client_unavailable: %s", type(exc).__name__)
            raise SocialPersistenceError("Social storage is unavailable.") from exc

    async def _exec(self, label: str, op):
        try:
            res = await op()
            return getattr(res, "data", None)
        except SocialPersistenceError:
            raise
        except Exception as exc:
            log.error("social_%s_failed: %s", label, type(exc).__name__)
            raise SocialPersistenceError(f"Social storage operation failed ({label}).") from exc

    async def get_profile(self, user_id: str) -> Optional[Dict[str, Any]]:
        sb = await self._sb()
        d = await self._exec("get_profile", lambda: sb.table("social_profiles").select("*").eq("user_id", user_id).limit(1).execute())
        return d[0] if d else None

    async def find_profile_by_username(self, username: str) -> Optional[Dict[str, Any]]:
        sb = await self._sb()
        d = await self._exec("find_username", lambda: sb.table("social_profiles").select("*").eq("username", username.lower()).limit(1).execute())
        return d[0] if d else None

    async def upsert_profile(self, row: Dict[str, Any]) -> Dict[str, Any]:
        sb = await self._sb()
        d = await self._exec("upsert_profile", lambda: sb.table("social_profiles").upsert(row, on_conflict="user_id").execute())
        return d[0] if d else dict(row)

    async def list_profiles(self, limit: int = 200) -> List[Dict[str, Any]]:
        sb = await self._sb()
        return list(await self._exec("list_profiles", lambda: sb.table("social_profiles").select("*").limit(limit).execute()) or [])

    async def is_blocked_either_way(self, uid_a: str, uid_b: str) -> bool:
        sb = await self._sb()
        d1 = await self._exec("blk1", lambda: sb.table("social_blocks").select("id").eq("blocker_id", uid_a).eq("blocked_id", uid_b).limit(1).execute())
        if d1:
            return True
        d2 = await self._exec("blk2", lambda: sb.table("social_blocks").select("id").eq("blocker_id", uid_b).eq("blocked_id", uid_a).limit(1).execute())
        return bool(d2)

    async def list_blocks(self, user_id: str) -> List[str]:
        sb = await self._sb()
        d = await self._exec("list_blocks", lambda: sb.table("social_blocks").select("blocked_id").eq("blocker_id", user_id).execute())
        return [r["blocked_id"] for r in (d or [])]

    async def add_block(self, blocker_id: str, blocked_id: str) -> Dict[str, Any]:
        sb = await self._sb()
        row = {"id": new_id("blk"), "blocker_id": blocker_id, "blocked_id": blocked_id}
        d = await self._exec("add_block", lambda: sb.table("social_blocks").upsert(row, on_conflict="blocker_id,blocked_id").execute())
        await self._exec("rm_flw1", lambda: sb.table("social_follows").delete().eq("follower_id", blocker_id).eq("followee_id", blocked_id).execute())
        await self._exec("rm_flw2", lambda: sb.table("social_follows").delete().eq("follower_id", blocked_id).eq("followee_id", blocker_id).execute())
        await self._exec("rm_con1", lambda: sb.table("social_connections").delete().eq("requester_id", blocker_id).eq("addressee_id", blocked_id).execute())
        await self._exec("rm_con2", lambda: sb.table("social_connections").delete().eq("requester_id", blocked_id).eq("addressee_id", blocker_id).execute())
        return d[0] if d else row

    async def remove_block(self, blocker_id: str, blocked_id: str) -> bool:
        sb = await self._sb()
        d = await self._exec("rm_block", lambda: sb.table("social_blocks").delete().eq("blocker_id", blocker_id).eq("blocked_id", blocked_id).execute())
        return bool(d)

    async def list_mutes(self, user_id: str) -> List[str]:
        sb = await self._sb()
        d = await self._exec("list_mutes", lambda: sb.table("social_mutes").select("muted_id").eq("muter_id", user_id).execute())
        return [r["muted_id"] for r in (d or [])]

    async def add_mute(self, muter_id: str, muted_id: str) -> Dict[str, Any]:
        sb = await self._sb()
        row = {"id": new_id("mut"), "muter_id": muter_id, "muted_id": muted_id}
        d = await self._exec("add_mute", lambda: sb.table("social_mutes").upsert(row, on_conflict="muter_id,muted_id").execute())
        return d[0] if d else row

    async def remove_mute(self, muter_id: str, muted_id: str) -> bool:
        sb = await self._sb()
        d = await self._exec("rm_mute", lambda: sb.table("social_mutes").delete().eq("muter_id", muter_id).eq("muted_id", muted_id).execute())
        return bool(d)

    async def follow(self, follower_id: str, followee_id: str) -> Dict[str, Any]:
        sb = await self._sb()
        row = {"id": new_id("flw"), "follower_id": follower_id, "followee_id": followee_id}
        d = await self._exec("follow", lambda: sb.table("social_follows").upsert(row, on_conflict="follower_id,followee_id").execute())
        return d[0] if d else row

    async def unfollow(self, follower_id: str, followee_id: str) -> bool:
        sb = await self._sb()
        d = await self._exec("unfollow", lambda: sb.table("social_follows").delete().eq("follower_id", follower_id).eq("followee_id", followee_id).execute())
        return bool(d)

    async def is_following(self, follower_id: str, followee_id: str) -> bool:
        sb = await self._sb()
        d = await self._exec("is_following", lambda: sb.table("social_follows").select("id").eq("follower_id", follower_id).eq("followee_id", followee_id).limit(1).execute())
        return bool(d)

    async def list_followers(self, user_id: str) -> List[str]:
        sb = await self._sb()
        d = await self._exec("list_followers", lambda: sb.table("social_follows").select("follower_id").eq("followee_id", user_id).execute())
        return [r["follower_id"] for r in (d or [])]

    async def list_following(self, user_id: str) -> List[str]:
        sb = await self._sb()
        d = await self._exec("list_following", lambda: sb.table("social_follows").select("followee_id").eq("follower_id", user_id).execute())
        return [r["followee_id"] for r in (d or [])]

    async def get_connection_between(self, uid_a: str, uid_b: str) -> Optional[Dict[str, Any]]:
        sb = await self._sb()
        d1 = await self._exec("con1", lambda: sb.table("social_connections").select("*").eq("requester_id", uid_a).eq("addressee_id", uid_b).limit(1).execute())
        if d1:
            return d1[0]
        d2 = await self._exec("con2", lambda: sb.table("social_connections").select("*").eq("requester_id", uid_b).eq("addressee_id", uid_a).limit(1).execute())
        return d2[0] if d2 else None

    async def create_connection_request(self, requester_id: str, addressee_id: str) -> Dict[str, Any]:
        sb = await self._sb()
        row = {"id": new_id("con"), "requester_id": requester_id, "addressee_id": addressee_id, "status": "pending"}
        d = await self._exec("create_con", lambda: sb.table("social_connections").insert(row).execute())
        return d[0] if d else row

    async def update_connection(self, conn_id: str, updates: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        sb = await self._sb()
        d = await self._exec("upd_con", lambda: sb.table("social_connections").update({**updates, "updated_at": now_iso()}).eq("id", conn_id).execute())
        return d[0] if d else None

    async def get_connection(self, conn_id: str) -> Optional[Dict[str, Any]]:
        sb = await self._sb()
        d = await self._exec("get_con", lambda: sb.table("social_connections").select("*").eq("id", conn_id).limit(1).execute())
        return d[0] if d else None

    async def list_connections_for_user(self, user_id: str) -> List[Dict[str, Any]]:
        sb = await self._sb()
        d1 = await self._exec("list_con1", lambda: sb.table("social_connections").select("*").eq("requester_id", user_id).execute())
        d2 = await self._exec("list_con2", lambda: sb.table("social_connections").select("*").eq("addressee_id", user_id).execute())
        return list(d1 or []) + list(d2 or [])

    async def delete_connection(self, conn_id: str) -> bool:
        sb = await self._sb()
        d = await self._exec("del_con", lambda: sb.table("social_connections").delete().eq("id", conn_id).execute())
        return bool(d)

    async def create_activity(self, row: Dict[str, Any]) -> Dict[str, Any]:
        sb = await self._sb()
        d = await self._exec("create_act", lambda: sb.table("social_activities").insert(row).execute())
        return d[0] if d else dict(row)

    async def get_activity(self, activity_id: str) -> Optional[Dict[str, Any]]:
        sb = await self._sb()
        d = await self._exec("get_act", lambda: sb.table("social_activities").select("*").eq("id", activity_id).limit(1).execute())
        return d[0] if d else None

    async def list_activities(self, limit: int = 100) -> List[Dict[str, Any]]:
        sb = await self._sb()
        return list(await self._exec("list_act", lambda: sb.table("social_activities").select("*").eq("is_removed", False).order("created_at", desc=True).limit(limit).execute()) or [])

    async def update_activity(self, activity_id: str, updates: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        sb = await self._sb()
        d = await self._exec("upd_act", lambda: sb.table("social_activities").update(updates).eq("id", activity_id).execute())
        return d[0] if d else None

    async def set_reaction(self, activity_id: str, user_id: str, reaction: str) -> Dict[str, Any]:
        sb = await self._sb()
        row = {"id": new_id("rxn"), "activity_id": activity_id, "user_id": user_id, "reaction": reaction}
        d = await self._exec("set_rxn", lambda: sb.table("social_activity_reactions").upsert(row, on_conflict="activity_id,user_id").execute())
        return d[0] if d else row

    async def list_reactions(self, activity_id: str) -> List[Dict[str, Any]]:
        sb = await self._sb()
        return list(await self._exec("list_rxn", lambda: sb.table("social_activity_reactions").select("*").eq("activity_id", activity_id).execute()) or [])

    async def add_comment(self, row: Dict[str, Any]) -> Dict[str, Any]:
        sb = await self._sb()
        d = await self._exec("add_cmt", lambda: sb.table("social_activity_comments").insert(row).execute())
        return d[0] if d else dict(row)

    async def list_comments(self, activity_id: str) -> List[Dict[str, Any]]:
        sb = await self._sb()
        return list(await self._exec("list_cmt", lambda: sb.table("social_activity_comments").select("*").eq("activity_id", activity_id).eq("is_removed", False).order("created_at", desc=False).execute()) or [])

    async def create_community(self, row: Dict[str, Any]) -> Dict[str, Any]:
        sb = await self._sb()
        d = await self._exec("create_comm", lambda: sb.table("communities").insert(row).execute())
        return d[0] if d else dict(row)

    async def get_community(self, community_id: str) -> Optional[Dict[str, Any]]:
        sb = await self._sb()
        d = await self._exec("get_comm", lambda: sb.table("communities").select("*").eq("id", community_id).limit(1).execute())
        return d[0] if d else None

    async def find_community_by_slug(self, slug: str) -> Optional[Dict[str, Any]]:
        sb = await self._sb()
        d = await self._exec("find_comm", lambda: sb.table("communities").select("*").eq("slug", slug).limit(1).execute())
        return d[0] if d else None

    async def list_communities(self, limit: int = 100) -> List[Dict[str, Any]]:
        sb = await self._sb()
        return list(await self._exec("list_comm", lambda: sb.table("communities").select("*").eq("is_archived", False).order("created_at", desc=True).limit(limit).execute()) or [])

    async def update_community(self, community_id: str, updates: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        sb = await self._sb()
        d = await self._exec("upd_comm", lambda: sb.table("communities").update({**updates, "updated_at": now_iso()}).eq("id", community_id).execute())
        return d[0] if d else None

    async def upsert_member(self, row: Dict[str, Any]) -> Dict[str, Any]:
        sb = await self._sb()
        d = await self._exec("upsert_mem", lambda: sb.table("community_members").upsert(row, on_conflict="community_id,user_id").execute())
        return d[0] if d else dict(row)

    async def get_member(self, community_id: str, user_id: str) -> Optional[Dict[str, Any]]:
        sb = await self._sb()
        d = await self._exec("get_mem", lambda: sb.table("community_members").select("*").eq("community_id", community_id).eq("user_id", user_id).limit(1).execute())
        return d[0] if d else None

    async def list_members(self, community_id: str) -> List[Dict[str, Any]]:
        sb = await self._sb()
        return list(await self._exec("list_mem", lambda: sb.table("community_members").select("*").eq("community_id", community_id).execute()) or [])

    async def list_user_communities(self, user_id: str) -> List[Dict[str, Any]]:
        sb = await self._sb()
        mems = await self._exec("list_umem", lambda: sb.table("community_members").select("*").eq("user_id", user_id).eq("status", "active").execute())
        out: List[Dict[str, Any]] = []
        for m in (mems or []):
            c = await self.get_community(m["community_id"])
            if c and not c.get("is_archived"):
                out.append({**c, "member_role": m["role"]})
        return out

    async def create_space(self, row: Dict[str, Any]) -> Dict[str, Any]:
        sb = await self._sb()
        d = await self._exec("create_space", lambda: sb.table("community_spaces").insert(row).execute())
        return d[0] if d else dict(row)

    async def list_spaces(self, community_id: str) -> List[Dict[str, Any]]:
        sb = await self._sb()
        return list(await self._exec("list_spaces", lambda: sb.table("community_spaces").select("*").eq("community_id", community_id).eq("is_archived", False).execute()) or [])

    async def create_discussion(self, row: Dict[str, Any]) -> Dict[str, Any]:
        sb = await self._sb()
        d = await self._exec("create_disc", lambda: sb.table("community_discussions").insert(row).execute())
        return d[0] if d else dict(row)

    async def get_discussion(self, discussion_id: str) -> Optional[Dict[str, Any]]:
        sb = await self._sb()
        d = await self._exec("get_disc", lambda: sb.table("community_discussions").select("*").eq("id", discussion_id).limit(1).execute())
        return d[0] if d else None

    async def list_discussions(self, community_id: Optional[str] = None, limit: int = 100) -> List[Dict[str, Any]]:
        sb = await self._sb()
        def _q():
            q = sb.table("community_discussions").select("*").eq("is_removed", False)
            if community_id:
                q = q.eq("community_id", community_id)
            return q.order("is_pinned", desc=True).order("created_at", desc=True).limit(limit).execute()
        return list(await self._exec("list_disc", _q) or [])

    async def update_discussion(self, discussion_id: str, updates: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        sb = await self._sb()
        d = await self._exec("upd_disc", lambda: sb.table("community_discussions").update({**updates, "updated_at": now_iso()}).eq("id", discussion_id).execute())
        return d[0] if d else None

    async def create_reply(self, row: Dict[str, Any]) -> Dict[str, Any]:
        sb = await self._sb()
        d = await self._exec("create_reply", lambda: sb.table("community_replies").insert(row).execute())
        return d[0] if d else dict(row)

    async def list_replies(self, discussion_id: str) -> List[Dict[str, Any]]:
        sb = await self._sb()
        return list(await self._exec("list_replies", lambda: sb.table("community_replies").select("*").eq("discussion_id", discussion_id).eq("is_removed", False).order("created_at", desc=False).execute()) or [])

    async def create_shared_collection(self, row: Dict[str, Any]) -> Dict[str, Any]:
        sb = await self._sb()
        d = await self._exec("create_scol", lambda: sb.table("shared_collections").insert(row).execute())
        return d[0] if d else dict(row)

    async def get_shared_collection(self, cid: str) -> Optional[Dict[str, Any]]:
        sb = await self._sb()
        d = await self._exec("get_scol", lambda: sb.table("shared_collections").select("*").eq("id", cid).limit(1).execute())
        return d[0] if d else None

    async def list_shared_collections(self, limit: int = 100) -> List[Dict[str, Any]]:
        sb = await self._sb()
        return list(await self._exec("list_scol", lambda: sb.table("shared_collections").select("*").eq("is_published", True).order("updated_at", desc=True).limit(limit).execute()) or [])

    async def update_shared_collection(self, cid: str, updates: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        sb = await self._sb()
        d = await self._exec("upd_scol", lambda: sb.table("shared_collections").update({**updates, "updated_at": now_iso()}).eq("id", cid).execute())
        return d[0] if d else None

    async def upsert_collaborator(self, row: Dict[str, Any]) -> Dict[str, Any]:
        sb = await self._sb()
        d = await self._exec("upsert_collab", lambda: sb.table("shared_collection_collaborators").upsert(row, on_conflict="collection_id,user_id").execute())
        return d[0] if d else dict(row)

    async def get_collaborator(self, cid: str, user_id: str) -> Optional[Dict[str, Any]]:
        sb = await self._sb()
        d = await self._exec("get_collab", lambda: sb.table("shared_collection_collaborators").select("*").eq("collection_id", cid).eq("user_id", user_id).limit(1).execute())
        return d[0] if d else None

    async def list_collaborators(self, cid: str) -> List[Dict[str, Any]]:
        sb = await self._sb()
        return list(await self._exec("list_collab", lambda: sb.table("shared_collection_collaborators").select("*").eq("collection_id", cid).execute()) or [])

    async def remove_collaborator(self, cid: str, user_id: str) -> bool:
        sb = await self._sb()
        d = await self._exec("rm_collab", lambda: sb.table("shared_collection_collaborators").delete().eq("collection_id", cid).eq("user_id", user_id).execute())
        return bool(d)

    async def create_pack(self, row: Dict[str, Any]) -> Dict[str, Any]:
        sb = await self._sb()
        d = await self._exec("create_pack", lambda: sb.table("community_packs").insert(row).execute())
        return d[0] if d else dict(row)

    async def get_pack(self, pack_id: str) -> Optional[Dict[str, Any]]:
        sb = await self._sb()
        d = await self._exec("get_pack", lambda: sb.table("community_packs").select("*").eq("id", pack_id).limit(1).execute())
        return d[0] if d else None

    async def list_packs(self, community_id: Optional[str] = None, limit: int = 100) -> List[Dict[str, Any]]:
        sb = await self._sb()
        def _q():
            q = sb.table("community_packs").select("*")
            if community_id:
                q = q.eq("community_id", community_id)
            return q.order("updated_at", desc=True).limit(limit).execute()
        return list(await self._exec("list_packs", _q) or [])

    async def update_pack(self, pack_id: str, updates: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        sb = await self._sb()
        d = await self._exec("upd_pack", lambda: sb.table("community_packs").update({**updates, "updated_at": now_iso()}).eq("id", pack_id).execute())
        return d[0] if d else None

    async def create_challenge(self, row: Dict[str, Any]) -> Dict[str, Any]:
        sb = await self._sb()
        d = await self._exec("create_chal", lambda: sb.table("social_challenges").insert(row).execute())
        return d[0] if d else dict(row)

    async def get_challenge(self, challenge_id: str) -> Optional[Dict[str, Any]]:
        sb = await self._sb()
        d = await self._exec("get_chal", lambda: sb.table("social_challenges").select("*").eq("id", challenge_id).limit(1).execute())
        return d[0] if d else None

    async def list_challenges(self, limit: int = 100) -> List[Dict[str, Any]]:
        sb = await self._sb()
        return list(await self._exec("list_chal", lambda: sb.table("social_challenges").select("*").order("created_at", desc=True).limit(limit).execute()) or [])

    async def join_challenge(self, row: Dict[str, Any]) -> Dict[str, Any]:
        sb = await self._sb()
        d = await self._exec("join_chal", lambda: sb.table("social_challenge_participants").upsert(row, on_conflict="challenge_id,user_id").execute())
        return d[0] if d else dict(row)

    async def is_challenge_participant(self, challenge_id: str, user_id: str) -> bool:
        sb = await self._sb()
        d = await self._exec("is_part", lambda: sb.table("social_challenge_participants").select("id").eq("challenge_id", challenge_id).eq("user_id", user_id).limit(1).execute())
        return bool(d)

    async def find_challenge_result_by_key(self, challenge_id: str, user_id: str, idem_key: str) -> Optional[Dict[str, Any]]:
        sb = await self._sb()
        d = await self._exec("find_cres", lambda: sb.table("social_challenge_results").select("*").eq("challenge_id", challenge_id).eq("user_id", user_id).eq("idempotency_key", idem_key).limit(1).execute())
        return d[0] if d else None

    async def record_challenge_result(self, row: Dict[str, Any]) -> Dict[str, Any]:
        sb = await self._sb()
        d = await self._exec("rec_cres", lambda: sb.table("social_challenge_results").insert(row).execute())
        return d[0] if d else dict(row)

    async def list_challenge_results(self, challenge_id: Optional[str] = None) -> List[Dict[str, Any]]:
        sb = await self._sb()
        def _q():
            q = sb.table("social_challenge_results").select("*")
            if challenge_id:
                q = q.eq("challenge_id", challenge_id)
            return q.order("server_score", desc=True).limit(200).execute()
        return list(await self._exec("list_cres", _q) or [])

    async def create_notification(self, row: Dict[str, Any]) -> Dict[str, Any]:
        sb = await self._sb()
        d = await self._exec("create_notif", lambda: sb.table("social_notifications").insert(row).execute())
        return d[0] if d else dict(row)

    async def list_notifications(self, user_id: str, limit: int = 50) -> List[Dict[str, Any]]:
        sb = await self._sb()
        return list(await self._exec("list_notif", lambda: sb.table("social_notifications").select("*").eq("recipient_id", user_id).order("created_at", desc=True).limit(limit).execute()) or [])

    async def mark_notification_read(self, user_id: str, notif_id: str) -> bool:
        sb = await self._sb()
        d = await self._exec("read_notif", lambda: sb.table("social_notifications").update({"is_read": True}).eq("recipient_id", user_id).eq("id", notif_id).execute())
        return bool(d)

    async def mark_all_notifications_read(self, user_id: str) -> int:
        sb = await self._sb()
        d = await self._exec("read_all_notif", lambda: sb.table("social_notifications").update({"is_read": True}).eq("recipient_id", user_id).eq("is_read", False).execute())
        return len(d or [])

    async def award_achievement(self, user_id: str, badge_key: str) -> Optional[Dict[str, Any]]:
        sb = await self._sb()
        row = {"id": new_id("ach"), "user_id": user_id, "badge_key": badge_key}
        d = await self._exec("award_ach", lambda: sb.table("social_achievements").upsert(row, on_conflict="user_id,badge_key").execute())
        return d[0] if d else None

    async def list_achievements(self, user_id: str) -> List[Dict[str, Any]]:
        sb = await self._sb()
        rows = await self._exec("list_ach", lambda: sb.table("social_achievements").select("*").eq("user_id", user_id).execute())
        return [{**r, "label": SOCIAL_BADGES.get(r["badge_key"], r["badge_key"])} for r in (rows or [])]

    async def upsert_mentorship(self, row: Dict[str, Any]) -> Dict[str, Any]:
        sb = await self._sb()
        d = await self._exec("upsert_ment", lambda: sb.table("social_mentorships").upsert(row, on_conflict="mentor_id,learner_id").execute())
        return d[0] if d else dict(row)

    async def get_mentorship(self, mid: str) -> Optional[Dict[str, Any]]:
        sb = await self._sb()
        d = await self._exec("get_ment", lambda: sb.table("social_mentorships").select("*").eq("id", mid).limit(1).execute())
        return d[0] if d else None

    async def list_mentorships(self, user_id: str) -> List[Dict[str, Any]]:
        sb = await self._sb()
        d1 = await self._exec("list_ment1", lambda: sb.table("social_mentorships").select("*").eq("mentor_id", user_id).execute())
        d2 = await self._exec("list_ment2", lambda: sb.table("social_mentorships").select("*").eq("learner_id", user_id).execute())
        return list(d1 or []) + list(d2 or [])

    async def update_mentorship(self, mid: str, updates: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        sb = await self._sb()
        d = await self._exec("upd_ment", lambda: sb.table("social_mentorships").update({**updates, "updated_at": now_iso()}).eq("id", mid).execute())
        return d[0] if d else None

    async def send_dm(self, row: Dict[str, Any]) -> Dict[str, Any]:
        sb = await self._sb()
        d = await self._exec("send_dm", lambda: sb.table("social_direct_messages").insert(row).execute())
        return d[0] if d else dict(row)

    async def list_dms(self, uid_a: str, uid_b: str, limit: int = 50) -> List[Dict[str, Any]]:
        sb = await self._sb()
        d1 = await self._exec("dm1", lambda: sb.table("social_direct_messages").select("*").eq("sender_id", uid_a).eq("recipient_id", uid_b).limit(limit).execute())
        d2 = await self._exec("dm2", lambda: sb.table("social_direct_messages").select("*").eq("sender_id", uid_b).eq("recipient_id", uid_a).limit(limit).execute())
        rows = list(d1 or []) + list(d2 or [])
        rows.sort(key=lambda r: r.get("created_at", ""))
        return rows[-limit:]

    async def create_report(self, row: Dict[str, Any]) -> Dict[str, Any]:
        sb = await self._sb()
        d = await self._exec("create_rep", lambda: sb.table("social_reports").insert(row).execute())
        return d[0] if d else dict(row)

    async def get_report(self, report_id: str) -> Optional[Dict[str, Any]]:
        sb = await self._sb()
        d = await self._exec("get_rep", lambda: sb.table("social_reports").select("*").eq("id", report_id).limit(1).execute())
        return d[0] if d else None

    async def list_reports(self, status: Optional[str] = None, limit: int = 100) -> List[Dict[str, Any]]:
        sb = await self._sb()
        def _q():
            q = sb.table("social_reports").select("*")
            if status:
                q = q.eq("status", status)
            return q.order("created_at", desc=True).limit(limit).execute()
        return list(await self._exec("list_rep", _q) or [])

    async def update_report(self, report_id: str, updates: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        sb = await self._sb()
        d = await self._exec("upd_rep", lambda: sb.table("social_reports").update({**updates, "updated_at": now_iso()}).eq("id", report_id).execute())
        return d[0] if d else None

    async def add_moderation_audit(self, row: Dict[str, Any]) -> Dict[str, Any]:
        sb = await self._sb()
        d = await self._exec("add_maudit", lambda: sb.table("social_moderation_audit").insert(row).execute())
        return d[0] if d else dict(row)

    async def list_moderation_audit(self, limit: int = 100) -> List[Dict[str, Any]]:
        sb = await self._sb()
        return list(await self._exec("list_maudit", lambda: sb.table("social_moderation_audit").select("*").order("created_at", desc=True).limit(limit).execute()) or [])


def resolve_social_repository(repo: Any) -> BaseSocialRepository:
    mode = os.environ.get("SOCIAL_PERSISTENCE_BACKEND", "").strip().lower()
    if mode == "memory":
        return InMemorySocialRepository()
    client_fn = getattr(repo, "_client", None)
    if callable(client_fn):
        return SupabaseSocialRepository(client_fn)
    raise SocialPersistenceError("Social storage is not configured.")
