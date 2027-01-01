"""Automated tests for Vocabist Games Expansion: Rapid Fire, Guess the Image, and Daily Treasure Hunt."""
from __future__ import annotations

import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import games
import social_store as ss


def test_nine_games_registered_and_backlog_accurate():
    expected = {
        "match_cards", "memory_cards", "speed_blitz",
        "word_builder", "crossword", "gravity_challenge",
        "rapid_fire", "guess_the_image", "daily_treasure_hunt",
    }
    assert expected.issubset(set(games.GAME_REGISTRY.keys()))
    assert expected == set(ss.ALLOWED_GAMES)
    backlog_ids = {b["id"] for b in games.FUTURE_GAME_BACKLOG}
    assert "rapid_fire" not in backlog_ids
    assert "guess_the_image" not in backlog_ids
    assert "daily_treasure_hunt" not in backlog_ids
    assert "raman_quest" in backlog_ids


def test_rapid_fire_session_scoring_and_fsrs_xp_boundary():
    store = games.GameStore()
    s = store.create_session("u_rf", "rapid_fire", difficulty="easy", relaxed=False)
    assert s["total_items"] >= 4
    assert s["fsrs_mastery_modified"] is False
    assert s["xp_status"] == "deferred_owner_rpc_pending"
    rounds = s["payload"]["rounds"]
    assert len(rounds) == s["total_items"]
    assert all(len(r["options"]) == 4 for r in rounds)

    item_id = rounds[0]["item_id"]
    correct_idx = store._answer_keys[s["id"]]["items"][item_id]["correct_index"]
    res = store.submit_attempt("u_rf", s["id"], item_id=item_id, answer=correct_idx, response_ms=2200)
    assert res["correct"] is True
    assert res["score"] > 0

    # Duplicate submission rejected
    try:
        store.submit_attempt("u_rf", s["id"], item_id=item_id, answer=correct_idx, response_ms=1000)
        raise AssertionError("Expected duplicate_item_submission")
    except ValueError as exc:
        assert "duplicate_item_submission" in str(exc)


def test_guess_the_image_uses_honest_fallback_never_fabricates_urls():
    store = games.GameStore()
    s = store.create_session("u_gi", "guess_the_image", difficulty="easy")
    cards = s["payload"]["cards"]
    assert len(cards) >= 4
    assert s["payload"]["image_fallback_mode"] == "verified_asset_with_clue_fallback"
    for c in cards:
        assert c["image_status"] in ("verified_asset", "unavailable_fallback")
        if c["image_status"] == "unavailable_fallback":
            assert c["image_url"] is None
            assert c.get("image_asset_id") is None
        else:
            assert bool(c.get("image_asset_id")) or (c["image_url"] and str(c["image_url"]).startswith("https://"))
        assert len(c["options"]) == 4
        assert c["hint"]

    first = cards[0]
    correct_idx = store._answer_keys[s["id"]]["items"][first["item_id"]]["correct_index"]
    res = store.submit_attempt("u_gi", s["id"], item_id=first["item_id"], answer=correct_idx, response_ms=3000)
    assert res["correct"] is True


def test_daily_treasure_hunt_is_deterministic_with_progressive_hints():
    p1, k1 = games.generate_game_payload("daily_treasure_hunt", difficulty="easy", seed=20261228)
    p2, k2 = games.generate_game_payload("daily_treasure_hunt", difficulty="easy", seed=20261228)
    assert p1["daily_key_utc"] == p2["daily_key_utc"]
    assert [t["item_id"] for t in p1["treasures"]] == [t["item_id"] for t in p2["treasures"]]
    assert all(len(t["hints"]) == 3 for t in p1["treasures"])

    store = games.GameStore()
    s = store.create_session("u_th", "daily_treasure_hunt", difficulty="easy")
    first = s["payload"]["treasures"][0]
    answer = store._answer_keys[s["id"]]["items"][first["item_id"]]["answer"]
    res = store.submit_attempt("u_th", s["id"], item_id=first["item_id"], answer=answer.lower(), response_ms=4000)
    assert res["correct"] is True
    assert s["fsrs_mastery_modified"] is False
    assert s["xp_status"] == "deferred_owner_rpc_pending"
