"""Regression tests verifying /home/next deduplicates profile/path queries while keeping failure isolation."""
import asyncio
import os
import sys

BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BACKEND not in sys.path:
    sys.path.insert(0, BACKEND)

import server  # noqa: E402


def test_home_next_fetches_profile_paths_and_context_once(monkeypatch):
    calls = {"profile": 0, "paths": 0, "context": 0}
    monkeypatch.setattr(server.repo, "LEARNING_PATHS_SQL", True, raising=False)

    async def fake_profile(uid):
        calls["profile"] += 1
        return {"user_id": uid, "daily_minutes": 10, "level": "B1"}

    async def fake_words():
        return []

    async def fake_progress(uid):
        return []

    async def fake_events(uid, since):
        return []

    async def fake_event_ids(uid, kind, field, where=None):
        return set()

    async def fake_paths(uid):
        calls["paths"] += 1
        return [{
            "id": "p1",
            "title": "Academic",
            "goal_name": "B2",
            "status": "active",
            "stages_done": 1,
            "stages_total": 4,
            "target_words": 20,
        }]

    async def fake_ctx(uid):
        calls["context"] += 1
        return {"progress": {}, "due_ids": set(), "words": {}}

    def fake_view(active, ctx, minutes):
        return {
            "id": active["id"],
            "title": active["title"],
            "goal_name": active["goal_name"],
            "progress": 25,
            "stages_done": 1,
            "stages_total": 4,
            "next_activity": {"kind": "lesson", "href": "/paths/p1"},
            "review_due": 0,
        }

    async def fake_articles(user=None):
        return {"articles": [{"id": "a1", "title": "Read"}]}

    monkeypatch.setattr(server, "get_or_create_profile", fake_profile)
    monkeypatch.setattr(server, "all_words_cache", fake_words)
    monkeypatch.setattr(server.repo, "get_all_progress", fake_progress)
    monkeypatch.setattr(server.repo, "get_answer_events_since", fake_events)
    monkeypatch.setattr(server, "_event_ids", fake_event_ids)
    monkeypatch.setattr(server.repo, "list_learning_paths", fake_paths)
    monkeypatch.setattr(server, "_path_context", fake_ctx)
    monkeypatch.setattr(server, "_path_view", fake_view)
    monkeypatch.setattr(server, "recommended_articles", fake_articles)

    res = asyncio.run(server.home_next(user={"user_id": "u-test"}))
    assert calls == {"profile": 1, "paths": 1, "context": 1}
    assert res["path"]["id"] == "p1"
    assert res["reading"]["id"] == "a1"


def test_home_next_isolates_recommendation_failure_and_still_returns_path(monkeypatch):
    monkeypatch.setattr(server.repo, "LEARNING_PATHS_SQL", True, raising=False)

    async def fake_profile(uid):
        return {"user_id": uid, "daily_minutes": 10}

    async def boom(*args, **kwargs):
        raise RuntimeError("boom")

    async def fake_paths(uid):
        return [{"id": "p2", "title": "Daily", "goal_name": "B1", "status": "active"}]

    async def fake_ctx(uid):
        return {"progress": {}, "due_ids": set(), "words": {}}

    def fake_view(active, ctx, minutes):
        return {
            "id": "p2",
            "title": "Daily",
            "goal_name": "B1",
            "progress": 0,
            "stages_done": 0,
            "stages_total": 3,
            "next_activity": None,
            "review_due": 0,
        }

    async def fake_articles(user=None):
        return {"articles": []}

    monkeypatch.setattr(server, "get_or_create_profile", fake_profile)
    monkeypatch.setattr(server, "_practice_recommendations_bundle", boom)
    monkeypatch.setattr(server.repo, "list_learning_paths", fake_paths)
    monkeypatch.setattr(server, "_path_context", fake_ctx)
    monkeypatch.setattr(server, "_path_view", fake_view)
    monkeypatch.setattr(server, "recommended_articles", fake_articles)

    res = asyncio.run(server.home_next(user={"user_id": "u-test"}))
    assert res["recommendation"] is None
    assert res["path"]["id"] == "p2"
    assert res["reading"] is None
