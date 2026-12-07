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

import asyncio
import os
import re
import weakref
from typing import Optional

import bcrypt

# Work factor 12 (~0.25 s on a modern core). OWASP's floor for bcrypt is 10, so this stays.
# New hashes use it; verification honours whatever cost a stored hash carries, so existing
# hashes keep working. Raise it only after measuring login latency on the real instance.
BCRYPT_ROUNDS = 12
MAX_PASSWORD_BYTES = 72
# Passwords shorter than this are refused when they are CHOSEN (register, change, reset).
# Existing shorter passwords still verify: sign-in never applies this rule.
MIN_PASSWORD_LENGTH = 8
# Passwords that are always refused when chosen (top of the common-password lists).
COMMON_PASSWORDS = frozenset("""
12345678 123456789 1234567890 11111111 00000000 87654321 password password1 password12
password123 passw0rd p@ssw0rd p@ssword qwertyui qwerty123 qwertyuiop 1q2w3e4r 1qaz2wsx
iloveyou abc12345 abcd1234 letmein1 welcome1 welcome123 admin123 vocabist vocabist1
vocabist123 changeme monkey123 dragon123 football1 baseball1 superman1 987654321 12341234
""".split())


class PasswordTooLong(ValueError):
    """Raised when a password exceeds bcrypt's 72-byte input limit."""


def password_byte_length(password: str) -> int:
    return len(password.encode("utf-8"))


def check_password_length(password: str) -> str:
    """Pydantic-friendly validator for a password being CHOSEN: returns it or raises
    ValueError (minimum length, bcrypt's 72-byte limit, common passwords)."""
    if len(password) < MIN_PASSWORD_LENGTH:
        raise ValueError(f"Use at least {MIN_PASSWORD_LENGTH} characters.")
    if password_byte_length(password) > MAX_PASSWORD_BYTES:
        raise ValueError(f"Password must be at most {MAX_PASSWORD_BYTES} bytes (shorter, or fewer special characters).")
    if password.lower() in COMMON_PASSWORDS:
        raise ValueError("That password is too common. Choose a different one.")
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


# ---------------------------------------------------------------------------
# Non-blocking use from async handlers (SEC-05)
#
# bcrypt takes ~0.25 s of CPU and releases the GIL, so it runs in a worker thread: the event
# loop keeps serving other requests. A semaphore caps how many run at once (default 2), so a
# burst of sign-ins cannot occupy every thread or starve the CPU of a 0.5 vCPU instance;
# extra attempts wait their turn instead of failing.
# ---------------------------------------------------------------------------

_semaphores: "weakref.WeakKeyDictionary" = weakref.WeakKeyDictionary()


def _semaphore() -> asyncio.Semaphore:
    loop = asyncio.get_running_loop()
    sem = _semaphores.get(loop)
    if sem is None:
        try:
            n = max(1, min(int(os.environ.get("BCRYPT_CONCURRENCY", "2")), 8))
        except ValueError:
            n = 2
        sem = _semaphores[loop] = asyncio.Semaphore(n)
    return sem


async def hash_password_async(password: str) -> str:
    async with _semaphore():
        return await asyncio.to_thread(hash_password, password)


async def verify_password_async(password: Optional[str], hashed: Optional[str]) -> bool:
    async with _semaphore():
        return await asyncio.to_thread(verify_password, password, hashed)


_dummy_hash: Optional[str] = None


async def burn_verification(password: Optional[str]) -> None:
    """Spend the same time as a real verification (unknown email, Google-only account), so
    response time does not reveal whether an address has a password (SEC-03 enumeration)."""
    global _dummy_hash
    if _dummy_hash is None:
        _dummy_hash = await hash_password_async("vocabist-timing-equaliser")
    await verify_password_async(password or "x", _dummy_hash)
