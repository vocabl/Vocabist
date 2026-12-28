"""Password hashing with bcrypt, called directly (no passlib).

passlib 1.7.4 is unmaintained and breaks with bcrypt >= 5 (its backend
self-test hashes a >72-byte secret, which bcrypt 5 rejects). Cloudflare's
Python Workers only ship bcrypt 5, so Vocabist calls bcrypt itself.

Compatibility guarantees:
  * Existing hashes created by passlib's bcrypt handler ("$2b$12$...") verify
    unchanged; bcrypt.checkpw also accepts "$2a$"/"$2y$".
  * New hashes keep the same format and cost factor ("$2b$12$").
  * bcrypt only reads the first 72 bytes of its input. Passwords are NEVER
    truncated: hashing a longer password raises PasswordTooLong (the API
    validates this first and answers 422), and verifying one returns False.
  * Malformed or empty stored hashes fail verification instead of raising.
"""
from __future__ import annotations

import re
from typing import Optional

import bcrypt

BCRYPT_ROUNDS = 12
MAX_PASSWORD_BYTES = 72


class PasswordTooLong(ValueError):
    """Raised when a password exceeds bcrypt's 72-byte input limit."""


def password_byte_length(password: str) -> int:
    return len(password.encode("utf-8"))


def check_password_length(password: str) -> str:
    """Pydantic-friendly validator: returns the password or raises ValueError."""
    if password_byte_length(password) > MAX_PASSWORD_BYTES:
        raise ValueError(f"Password must be at most {MAX_PASSWORD_BYTES} bytes (shorter, or fewer special characters).")
    return password


def hash_password(password: str) -> str:
    raw = password.encode("utf-8")
    if len(raw) > MAX_PASSWORD_BYTES:
        raise PasswordTooLong(f"password exceeds {MAX_PASSWORD_BYTES} bytes")
    return bcrypt.hashpw(raw, bcrypt.gensalt(BCRYPT_ROUNDS)).decode("ascii")


# Modular-crypt bcrypt hash: $2a$/$2b$/$2y$, two-digit cost, 22-char salt + 31-char digest.
_BCRYPT_HASH = re.compile(r"^\$2[aby]\$(0[4-9]|[12][0-9]|3[01])\$[./A-Za-z0-9]{53}$")


def verify_password(password: Optional[str], hashed: Optional[str]) -> bool:
    if not password or not isinstance(password, str) or not isinstance(hashed, str):
        return False
    # Malformed hashes are rejected before reaching bcrypt: some bcrypt builds
    # raise a non-Exception panic on garbage input instead of ValueError.
    if not _BCRYPT_HASH.match(hashed):
        return False
    raw = password.encode("utf-8")
    if len(raw) > MAX_PASSWORD_BYTES:
        return False  # could only "match" by truncating, which we never do
    try:
        return bcrypt.checkpw(raw, hashed.encode("ascii"))
    except (ValueError, TypeError):
        return False


# bcrypt at cost 12 takes a few hundred milliseconds of CPU. Called directly from an async
# handler it stops the event loop, so every other request on the worker waits. These run the
# same functions in a worker thread (bcrypt releases the GIL while hashing).
async def hash_password_async(password: str) -> str:
    import asyncio
    return await asyncio.to_thread(hash_password, password)


async def verify_password_async(password: Optional[str], hashed: Optional[str]) -> bool:
    import asyncio
    return await asyncio.to_thread(verify_password, password, hashed)


_DUMMY_BCRYPT_HASH = hash_password("vocabist-constant-time-dummy-password")


async def dummy_verify_password_async(password: Optional[str]) -> bool:
    await verify_password_async(password, _DUMMY_BCRYPT_HASH)
    return False

