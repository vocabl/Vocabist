"""Audio container helpers shared by the speech provider and the TTS cache."""
from __future__ import annotations

import io
import wave
from typing import Optional


def is_mp3(data: bytes) -> bool:
    """MP3 container check: ID3 tag or an MPEG frame-sync header."""
    if not data or len(data) < 4:
        return False
    return data[:3] == b"ID3" or (data[0] == 0xFF and (data[1] & 0xE0) == 0xE0)


def is_wav(data: bytes) -> bool:
    return bool(data) and len(data) >= 44 and data[:4] == b"RIFF" and data[8:12] == b"WAVE"


def audio_media_type(data: bytes) -> Optional[str]:
    """Media type for playable audio, or None if the bytes are not audio we serve."""
    if is_wav(data):
        return "audio/wav"
    if is_mp3(data):
        return "audio/mpeg"
    return None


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
