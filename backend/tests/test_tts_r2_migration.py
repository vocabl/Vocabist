"""TTS R2 Migration, Compression, Integrity & PG Fallback Tests (feat/m0-tts-r2)."""
import os
import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import server  # noqa: E402
from ai import audio as ai_audio  # noqa: E402
from ai import r2_storage  # noqa: E402
from tools.migrate_tts_to_r2 import migrate_row  # noqa: E402


def _fake_wav(samples: int = 8000) -> bytes:
    pcm = b"\x01\x00" * samples
    return ai_audio.pcm16_to_wav(pcm, sample_rate=22050, channels=1)


def test_sigv4_signing_excludes_secret_from_headers(monkeypatch):
    monkeypatch.setenv("R2_ENDPOINT", "https://acct.r2.cloudflarestorage.com")
    monkeypatch.setenv("R2_BUCKET", "vocabist-audio")
    monkeypatch.setenv("R2_ACCESS_KEY_ID", "AKIA_TEST_KEY")
    monkeypatch.setenv("R2_SECRET_ACCESS_KEY", "SUPER_SECRET_SHOULD_NOT_APPEAR")
    cfg = r2_storage.load_config()
    assert cfg is not None
    url, hdrs = r2_storage._sign_headers(cfg, "PUT", "tts/sofia/abc.mp3", b"mp3bytes")
    assert url == "https://acct.r2.cloudflarestorage.com/vocabist-audio/tts/sofia/abc.mp3"
    assert "SUPER_SECRET_SHOULD_NOT_APPEAR" not in str(hdrs)
    assert "AWS4-HMAC-SHA256" in hdrs["authorization"]


def test_audio_container_detection():
    assert ai_audio.audio_media_type(_fake_wav(100)) == "audio/wav"
    assert ai_audio.audio_media_type(b"ID3\x03\x00\x00\x00") == "audio/mpeg"
    assert ai_audio.audio_media_type(b"OggS\x00\x02" + b"\x00" * 22 + b"OpusHead\x01") == "audio/ogg"
    assert ai_audio.audio_media_type(b"not-audio") is None


@pytest.mark.asyncio
async def test_make_tts_falls_back_to_postgres_when_r2_unconfigured(monkeypatch):
    for k in ("R2_ENDPOINT", "R2_BUCKET", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY"):
        monkeypatch.delenv(k, raising=False)
    wav = _fake_wav(500)
    inserted = []
    fake_repo = SimpleNamespace(
        tts_cache_exists=AsyncMock(return_value=False),
        insert_tts_cache=AsyncMock(side_effect=lambda k, a, **kw: inserted.append((k, a, kw))),
    )
    monkeypatch.setattr(server, "repo", fake_repo)
    with patch("ai.gateway.gateway.run_speech", AsyncMock(return_value=SimpleNamespace(data=wav))):
        key = await server.make_tts("hello world")
    assert len(key) == 64
    assert inserted and inserted[0][1] == wav and inserted[0][2] == {}


@pytest.mark.asyncio
async def test_make_tts_r2_uploads_compressed_and_cleans_orphan_on_db_error(monkeypatch):
    monkeypatch.setenv("R2_ENDPOINT", "https://acct.r2.cloudflarestorage.com")
    monkeypatch.setenv("R2_BUCKET", "vocabist-audio")
    monkeypatch.setenv("R2_ACCESS_KEY_ID", "ak")
    monkeypatch.setenv("R2_SECRET_ACCESS_KEY", "sk")
    wav = _fake_wav(500)
    mp3_bytes = b"ID3\x03\x00\x00\x00" + b"\xff\xfb\x90\x00" * 20

    fake_repo = SimpleNamespace(
        tts_cache_exists=AsyncMock(return_value=False),
        insert_tts_cache=AsyncMock(side_effect=RuntimeError("db down")),
    )
    monkeypatch.setattr(server, "repo", fake_repo)

    del_mock = AsyncMock(return_value=True)
    head_mock = AsyncMock(side_effect=[None, {"sha256": ai_audio.sha256_hex(mp3_bytes)}])
    put_mock = AsyncMock(return_value=ai_audio.sha256_hex(mp3_bytes))

    with patch("ai.gateway.gateway.run_speech", AsyncMock(return_value=SimpleNamespace(data=wav))), \
         patch("ai.audio.transcode_wav_async", AsyncMock(return_value=mp3_bytes)), \
         patch("ai.r2_storage.head_object", head_mock), \
         patch("ai.r2_storage.put_object", put_mock), \
         patch("ai.r2_storage.delete_object", del_mock):
        with pytest.raises(RuntimeError, match="db down"):
            await server.make_tts("orphan test")
    assert put_mock.await_count == 1
    assert del_mock.await_count == 1


def test_serve_tts_supports_legacy_pg_and_r2_redirect_and_integrity(monkeypatch):
    key = "a" * 64
    mp3_bytes = b"ID3\x03\x00\x00\x00" + b"\xff\xfb\x90\x00" * 10
    digest = ai_audio.sha256_hex(mp3_bytes)

    # 1. Legacy PG BYTEA served directly
    monkeypatch.setattr(server, "repo", SimpleNamespace(
        get_tts_meta=AsyncMock(return_value={"key": key, "audio": _fake_wav(100), "object_key": None}),
    ))
    client = TestClient(server.app)
    r1 = client.get(f"/api/tts/{key}.wav")
    assert r1.status_code == 200
    assert r1.headers["content-type"] == "audio/wav"

    # 2. R2 public URL redirects 307
    monkeypatch.setenv("R2_ENDPOINT", "https://acct.r2.cloudflarestorage.com")
    monkeypatch.setenv("R2_BUCKET", "vocabist-audio")
    monkeypatch.setenv("R2_ACCESS_KEY_ID", "ak")
    monkeypatch.setenv("R2_SECRET_ACCESS_KEY", "sk")
    monkeypatch.setenv("R2_PUBLIC_BASE_URL", "https://audio.vocabist.app")
    monkeypatch.setattr(server, "repo", SimpleNamespace(
        get_tts_meta=AsyncMock(return_value={"key": key, "audio": None, "object_key": f"tts/s/{key}.mp3", "sha256": digest}),
    ))
    r2 = client.get(f"/api/tts/{key}.mp3", follow_redirects=False)
    assert r2.status_code == 307
    assert r2.headers["location"] == f"https://audio.vocabist.app/tts/s/{key}.mp3"

    # 3. Private R2 fetch verifies SHA-256 checksum
    monkeypatch.delenv("R2_PUBLIC_BASE_URL", raising=False)
    with patch("ai.r2_storage.get_object", AsyncMock(return_value=b"corrupted")):
        r3 = client.get(f"/api/tts/{key}.mp3")
        assert r3.status_code == 502


@pytest.mark.asyncio
async def test_migrate_row_dry_run_and_apply(monkeypatch):
    key = "b" * 64
    wav = _fake_wav(200)
    mp3_bytes = b"ID3\x03\x00\x00\x00" + b"\xff\xfb\x90\x00" * 10
    digest = ai_audio.sha256_hex(mp3_bytes)
    row = {"key": key, "audio": wav, "object_key": None}
    fake_repo = SimpleNamespace(update_tts_cache_r2=AsyncMock())

    with patch("tools.migrate_tts_to_r2.transcode_wav_async", AsyncMock(return_value=mp3_bytes)):
        dry = await migrate_row(fake_repo, row, apply=False)
        assert dry["status"] == "dry_run_would_migrate"
        assert fake_repo.update_tts_cache_r2.await_count == 0

        with patch("ai.r2_storage.head_object", AsyncMock(side_effect=[None, {"sha256": digest}])), \
             patch("ai.r2_storage.put_object", AsyncMock(return_value=digest)):
            applied = await migrate_row(fake_repo, row, apply=True, clear_pg_audio=True)
            assert applied["status"] == "migrated"
            assert applied["cleared_pg"] is True
            assert fake_repo.update_tts_cache_r2.await_count == 1


def test_content_audio_tts_remains_disabled_by_default(monkeypatch):
    monkeypatch.delenv("CONTENT_AUDIO_TTS", raising=False)
    assert server.content_audio_on() is False
