"""Audio container helpers, checksums, and ffmpeg transcoding for TTS cache."""
from __future__ import annotations

import asyncio
import hashlib
import io
import shutil
import subprocess
import wave
from typing import Optional

_TRANSCODE_SEM: Optional[asyncio.Semaphore] = None


def _sem() -> asyncio.Semaphore:
    global _TRANSCODE_SEM
    if _TRANSCODE_SEM is None:
        _TRANSCODE_SEM = asyncio.Semaphore(2)
    return _TRANSCODE_SEM


def is_mp3(data: bytes) -> bool:
    """MP3 container check: ID3 tag or an MPEG frame-sync header."""
    if not data or len(data) < 4:
        return False
    return data[:3] == b"ID3" or (data[0] == 0xFF and (data[1] & 0xE0) == 0xE0)


def is_wav(data: bytes) -> bool:
    return bool(data) and len(data) >= 44 and data[:4] == b"RIFF" and data[8:12] == b"WAVE"


def is_opus(data: bytes) -> bool:
    """OGG/Opus container check."""
    return bool(data) and len(data) >= 36 and data[:4] == b"OggS" and b"OpusHead" in data[:64]


def audio_media_type(data: bytes) -> Optional[str]:
    """Media type for playable audio, or None if the bytes are not audio we serve."""
    if is_wav(data):
        return "audio/wav"
    if is_mp3(data):
        return "audio/mpeg"
    if is_opus(data):
        return "audio/ogg"
    return None


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def pcm16_to_wav(pcm: bytes, sample_rate: int, channels: int = 1) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(2)
        w.setframerate(sample_rate)
        w.writeframes(pcm)
    return buf.getvalue()


def pcm16_peak(pcm: bytes) -> int:
    """Largest absolute 16-bit sample; 0 means silence."""
    import array
    a = array.array("h")
    a.frombytes(pcm[: len(pcm) - (len(pcm) % 2)])
    return max((abs(x) for x in a), default=0)


def transcode_wav(wav_bytes: bytes, fmt: str = "mp3", bitrate: str = "64k") -> bytes:
    """Transcode WAV bytes to compressed 'mp3' or 'opus' via ffmpeg pipe."""
    if not is_wav(wav_bytes):
        raise ValueError("input is not valid WAV audio")
    fmt_l = fmt.lower()
    if fmt_l not in ("mp3", "opus"):
        raise ValueError(f"unsupported target audio format: {fmt}")
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("ffmpeg binary is not installed")

    if fmt_l == "mp3":
        out_args = ["-acodec", "libmp3lame", "-b:a", bitrate, "-ac", "1", "-f", "mp3", "pipe:1"]
    else:
        out_args = ["-acodec", "libopus", "-b:a", "32k", "-ac", "1", "-f", "ogg", "pipe:1"]

    proc = subprocess.run(
        [ffmpeg, "-hide_banner", "-loglevel", "error", "-i", "pipe:0", *out_args],
        input=wav_bytes,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=20,
        check=False,
    )
    if proc.returncode != 0 or not proc.stdout:
        raise RuntimeError(f"ffmpeg transcode failed ({proc.returncode})")
    return proc.stdout


async def transcode_wav_async(wav_bytes: bytes, fmt: str = "mp3", bitrate: str = "64k") -> bytes:
    async with _sem():
        return await asyncio.to_thread(transcode_wav, wav_bytes, fmt, bitrate)
