"""Profile photo checks (pure; tested in tests/test_avatars.py).

The app crops the photo to a square and resizes it before upload, so the API never decodes
or re-encodes images (no Pillow, no decompression-bomb risk). It only accepts bytes whose
header says JPEG, PNG or WebP, reads the pixel size from that header, and enforces limits.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import re
import struct
from typing import Dict, Optional, Tuple

MAX_BYTES = 300 * 1024
MIN_SIDE = 64
MAX_SIDE = 1024
MAX_ASPECT = 1.25            # the app sends a square; allow a little rounding
DATA_URL = re.compile(r"^data:(image/(?:jpeg|jpg|png|webp));base64,([A-Za-z0-9+/=\s]+)$")


class AvatarError(ValueError):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


def _png_size(b: bytes) -> Optional[Tuple[int, int]]:
    if b[:8] == b"\x89PNG\r\n\x1a\n" and b[12:16] == b"IHDR" and len(b) >= 24:
        return struct.unpack(">II", b[16:24])
    return None


def _jpeg_size(b: bytes) -> Optional[Tuple[int, int]]:
    if b[:3] != b"\xff\xd8\xff":
        return None
    i = 2
    n = len(b)
    while i + 9 < n:
        if b[i] != 0xFF:
            i += 1
            continue
        marker = b[i + 1]
        if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
            i += 2
            continue
        if marker == 0xD9:
            return None
        seg = struct.unpack(">H", b[i + 2:i + 4])[0]
        # start-of-frame markers (baseline, progressive, ...), not DHT/JPG/DAC
        if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
            h, w = struct.unpack(">HH", b[i + 5:i + 9])
            return w, h
        if seg < 2:
            return None
        i += 2 + seg
    return None


def _webp_size(b: bytes) -> Optional[Tuple[int, int]]:
    if len(b) < 30 or b[:4] != b"RIFF" or b[8:12] != b"WEBP":
        return None
    chunk = b[12:16]
    if chunk == b"VP8X":
        w = 1 + int.from_bytes(b[24:27], "little")
        h = 1 + int.from_bytes(b[27:30], "little")
        return w, h
    if chunk == b"VP8 " and b[23:26] == b"\x9d\x01\x2a":
        w, h = struct.unpack("<HH", b[26:30])
        return w & 0x3FFF, h & 0x3FFF
    if chunk == b"VP8L" and b[20] == 0x2F:
        bits = int.from_bytes(b[21:25], "little")
        return (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1
    return None


def sniff(b: bytes) -> Optional[Tuple[str, int, int]]:
    """(content type, width, height) from the file header, or None if it is not JPEG/PNG/WebP."""
    for mime, fn in (("image/png", _png_size), ("image/jpeg", _jpeg_size), ("image/webp", _webp_size)):
        size = fn(b)
        if size:
            return mime, int(size[0]), int(size[1])
    return None


def parse_upload(data_url: str) -> Dict[str, object]:
    """Validate an uploaded photo (a base64 data URL). Raises AvatarError(status, message)."""
    m = DATA_URL.match((data_url or "").strip())
    if not m:
        raise AvatarError(415, "Send a JPEG, PNG or WebP photo.")
    try:
        raw = base64.b64decode(re.sub(r"\s+", "", m.group(2)), validate=True)
    except (binascii.Error, ValueError):
        raise AvatarError(415, "The photo could not be read.")
    if not raw:
        raise AvatarError(415, "The photo is empty.")
    if len(raw) > MAX_BYTES:
        raise AvatarError(413, "That photo is too large. Choose another or try again.")
    info = sniff(raw)
    if not info:
        raise AvatarError(415, "Send a JPEG, PNG or WebP photo.")
    mime, w, h = info
    if min(w, h) < MIN_SIDE:
        raise AvatarError(422, "That photo is too small. Choose one at least 64 pixels wide.")
    if max(w, h) > MAX_SIDE:
        raise AvatarError(422, "That photo is too large in pixels. Update the app and try again.")
    if max(w, h) / min(w, h) > MAX_ASPECT:
        raise AvatarError(422, "Crop the photo to a square first.")
    return {"content_type": mime, "image": raw, "byte_size": len(raw), "width": w, "height": h,
            "sha256": hashlib.sha256(raw).hexdigest()}


PICTURE_PREFIX = "vocabist-avatar:"


def picture_marker(sha256: str) -> str:
    """What users.picture holds for an uploaded photo: a version, never a URL anyone can open."""
    return PICTURE_PREFIX + sha256[:16]
