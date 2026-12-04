"""Deployment-mode switches used by the Cloudflare Workers build.

All default to the existing (Cloud Run / local) behaviour when unset.
"""
import asyncio
import base64
import os
import sys

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import server  # noqa: E402
from ai import state_store, jobs, embedding_jobs  # noqa: E402

JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 60


def _data_url(raw: bytes, mime="image/jpeg") -> str:
    return f"data:{mime};base64," + base64.b64encode(raw).decode()


# ------------------------------------------------------------ visual capture
def test_visual_capture_accepts_small_jpeg(monkeypatch):
    monkeypatch.delenv("VISUAL_CAPTURE_MAX_IMAGE_BYTES", raising=False)
    server.check_visual_capture_image(_data_url(JPEG))


def test_visual_capture_default_limit_is_unchanged(monkeypatch):
    monkeypatch.delenv("VISUAL_CAPTURE_MAX_IMAGE_BYTES", raising=False)
    assert server.visual_capture_max_bytes() == 7_864_320


def test_visual_capture_workers_limit_rejects_oversized(monkeypatch):
    monkeypatch.setenv("VISUAL_CAPTURE_MAX_IMAGE_BYTES", str(3 * 1024 * 1024))
    big = JPEG + b"\x00" * (3 * 1024 * 1024)
    with pytest.raises(HTTPException) as e:
        server.check_visual_capture_image(_data_url(big))
    assert e.value.status_code == 413 and "3.0 MB" in e.value.detail
    server.check_visual_capture_image(_data_url(JPEG + b"\x00" * (2 * 1024 * 1024)))


@pytest.mark.parametrize("url,code", [
    ("not a data url", 400),
    ("data:image/jpeg,rawnotbase64", 400),
    ("data:image/gif;base64," + base64.b64encode(JPEG).decode(), 415),
    ("data:image/svg+xml;base64," + base64.b64encode(b"<svg/>" * 20).decode(), 415),
    ("data:image/png;base64,!!!!" + "A" * 100, 400),
    ("data:image/png;base64," + base64.b64encode(b"MZ" + b"\x00" * 100).decode(), 400),
])
def test_visual_capture_rejects_bad_input(url, code):
    with pytest.raises(HTTPException) as e:
        server.check_visual_capture_image(url)
    assert e.value.status_code == code


# ------------------------------------------------------------ AI state mode
def test_state_is_persistent_by_default(monkeypatch):
    monkeypatch.delenv("VOCABIST_AI_STATE_MODE", raising=False)
    assert state_store.is_persistent()
    state_store.require_persistent("x")  # no raise


def test_ephemeral_mode_refuses_persistent_writes_and_skips_usage(monkeypatch, tmp_path):
    monkeypatch.setenv("VOCABIST_AI_STATE_MODE", "ephemeral")
    state_store.configure(str(tmp_path))
    try:
        with pytest.raises(state_store.FeatureUnavailable):
            state_store.require_persistent("Changing AI routing")
        asyncio.run(state_store.append_usage({"task": "t", "user_id": "u"}))
        assert asyncio.run(state_store.read_usage()) == []
        with pytest.raises(state_store.FeatureUnavailable):
            asyncio.run(state_store.save_job({"id": "j1"}))
    finally:
        state_store.configure()


def test_background_jobs_disabled_refuses_before_scheduling(monkeypatch):
    monkeypatch.setenv("VOCABIST_BACKGROUND_JOBS", "disabled")
    with pytest.raises(state_store.FeatureUnavailable):
        asyncio.run(jobs.create_generation_job(object(), {"count": 1}, "admin"))
    with pytest.raises(state_store.FeatureUnavailable):
        asyncio.run(embedding_jobs.create_embedding_job(object(), admin_id="admin"))


def test_feature_unavailable_maps_to_503(monkeypatch):
    @server.app.get("/__test_feature_unavailable")
    async def _boom():
        raise state_store.FeatureUnavailable("Vocabulary generation jobs is not available on this deployment")
    r = TestClient(server.app).get("/__test_feature_unavailable")
    assert r.status_code == 503 and r.json()["code"] == "feature_unavailable"


# ------------------------------------------------------------ TTS switch
def test_tts_generation_disabled_serves_cache_only(monkeypatch):
    class Repo:
        def __init__(self, cached):
            self.cached = cached

        async def tts_cache_exists(self, key):
            return self.cached

    monkeypatch.setenv("TTS_GENERATION", "disabled")
    monkeypatch.setattr(server, "repo", Repo(cached=True))
    key = asyncio.run(server.make_tts("hello"))
    assert len(key) == 64
    monkeypatch.setattr(server, "repo", Repo(cached=False))
    with pytest.raises(RuntimeError):
        asyncio.run(server.make_tts("hello"))
