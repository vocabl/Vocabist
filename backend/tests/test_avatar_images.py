"""Profile photo checks (avatar_images.py): type from the file header, pixel size, byte size,
square shape. Pure; the API is tested in tests/test_avatars.py."""
import base64
import os
import struct
import sys
import zlib

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import pytest  # noqa: E402

import avatar_images as av  # noqa: E402


def png(w=512, h=512, pad=0):
    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    raw = zlib.compress(b"\x00" * (w // 8 + 1) * 1)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", raw) + chunk(b"tEXt", b"x" * pad) + chunk(b"IEND", b""))


def jpeg(w=512, h=512):
    app0 = b"\xff\xe0" + struct.pack(">H", 16) + b"JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"
    sof = b"\xff\xc0" + struct.pack(">HBHHB", 11, 8, h, w, 1) + b"\x01\x11\x00"
    return b"\xff\xd8" + app0 + sof + b"\xff\xda\x00\x02" + b"\x00" * 50 + b"\xff\xd9"


def webp(w=512, h=512):
    body = b"VP8X" + struct.pack("<I", 10) + b"\x00\x00\x00\x00" + (w - 1).to_bytes(3, "little") + (h - 1).to_bytes(3, "little")
    return b"RIFF" + struct.pack("<I", 4 + len(body)) + b"WEBP" + body


def url(b, mime="image/jpeg"):
    return f"data:{mime};base64," + base64.b64encode(b).decode()


# --------------------------------------------------------------------------- validation
def test_header_sniffing_reads_type_and_pixel_size():
    assert av.sniff(png(300, 300)) == ("image/png", 300, 300)
    assert av.sniff(jpeg(512, 510)) == ("image/jpeg", 512, 510)
    assert av.sniff(webp(256, 256)) == ("image/webp", 256, 256)
    assert av.sniff(b"GIF89a" + b"\x00" * 40) is None
    assert av.sniff(b"<svg xmlns='http://www.w3.org/2000/svg'/>") is None


def test_uploads_are_validated_by_content_not_by_the_declared_type():
    ok = av.parse_upload(url(jpeg()))
    assert ok["content_type"] == "image/jpeg" and ok["width"] == 512 and len(ok["sha256"]) == 64
    assert av.parse_upload(url(png(), "image/jpeg"))["content_type"] == "image/png"   # header wins
    for bad, status in [
        ("not a data url", 415), ("data:image/gif;base64,R0lGODlh", 415), ("data:image/png;base64,@@@", 415),
        (url(b"GIF89a" + b"\x00" * 60, "image/png"), 415),
        (url(b"<?xml version='1.0'?><svg/>" + b" " * 60, "image/png"), 415),
        (url(png(32, 32), "image/png"), 422),                 # too small
        (url(png(2048, 2048), "image/png"), 422),             # too many pixels (the app resizes to 512)
        (url(png(512, 256), "image/png"), 422),               # not square
        (url(png(512, 512, pad=310 * 1024), "image/png"), 413),
    ]:
        with pytest.raises(av.AvatarError) as e:
            av.parse_upload(bad)
        assert e.value.status == status, bad[:40]


def test_the_stored_picture_is_a_version_marker_not_a_url():
    m = av.picture_marker("a" * 64)
    assert m == "vocabist-avatar:" + "a" * 16 and "http" not in m


