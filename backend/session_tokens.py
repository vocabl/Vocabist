"""Session tokens: random bearer tokens for the app, only their SHA-256 in the database.

Format
  token (sent to the app once, kept in the device keystore): secrets.token_urlsafe(32),
        256 bits of randomness, 43 characters of [A-Za-z0-9_-].
  stored (user_sessions.session_token): "h1:" + hex(SHA-256(token)), 67 characters.

Why a plain SHA-256 and no secret key: the token is 256 random bits, so the hash cannot
be reversed or guessed; a server-side key (HMAC) would add a secret to manage without
adding protection. A database leak then no longer hands out working sessions.

Compatibility: sessions created before this change hold the raw token in the same
column. They keep working: a raw value is accepted once, then replaced by its hash
(lookup_session). Migration 020 hashes all remaining raw rows at once; see
docs/SESSION_TOKEN_SECURITY.md for the order and for removing the legacy path.
"""
from __future__ import annotations

import hashlib
import secrets
from typing import Any, Dict, Optional

PREFIX = "h1:"


def new_token() -> str:
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    return PREFIX + hashlib.sha256(token.encode("utf-8")).hexdigest()


def is_hashed(stored: Optional[str]) -> bool:
    return isinstance(stored, str) and stored.startswith(PREFIX)


def plausible_token(token: str) -> bool:
    """Reject empty or oversized bearer values before touching the database, and any
    value in the stored-hash format: otherwise a leaked hash could be presented as a
    legacy raw token and match its own row."""
    return 1 <= len(token) <= 512 and not token.startswith(PREFIX)


async def lookup_session(repo, token: str) -> Optional[Dict[str, Any]]:
    """The session for a presented bearer token, or None.

    Order: hashed row, then a legacy raw row (upgraded in place to its hash), then the
    hashed row again. The last step covers a concurrent request that upgraded the row
    between our first two reads, so parallel requests with one legacy token never
    fail. The upgrade is a single conditional UPDATE (raw -> hash); doing it twice is
    harmless."""
    if not plausible_token(token):
        return None
    hashed = hash_token(token)
    session = await repo.get_session(hashed)
    if session:
        return session
    session = await repo.get_session(token)
    if session:
        upgrade = getattr(repo, "rehash_session", None)
        if upgrade is not None:
            try:
                await upgrade(token, hashed)
            except Exception:   # the session is valid either way; next request retries
                pass
        return {**session, "session_token": hashed}
    return await repo.get_session(hashed)
