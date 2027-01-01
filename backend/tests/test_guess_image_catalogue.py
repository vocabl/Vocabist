"""Regression tests for the 100-asset Guess the Image catalogue & Daily Treasure Hunt."""
from __future__ import annotations

import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

import games  # noqa: E402
from games import (  # noqa: E402
    GAME_REGISTRY,
    GameStore,
    _clue_contains_word,
    _words_collide_as_synonyms,
    generate_game_payload,
    generate_validated_game_payload,
    load_guess_image_catalogue,
    load_word_bank_fallback,
    validate_game_pairs,
)

CATALOGUE_PATH = BACKEND / "data" / "guess_image_catalogue.json"
MIGRATION_042 = BACKEND / "migrations" / "proposed" / "042_games_expansion.sql"
ROLLBACK_042 = BACKEND / "migrations" / "proposed" / "042_games_expansion_rollback.sql"

FORBIDDEN_LICENCE_TOKENS = ("nc", "nd", "noncommercial", "noderivs", "fair use", "non-free", "copyrighted", "gfdl")


def _load_catalogue():
    return json.loads(CATALOGUE_PATH.read_text(encoding="utf-8"))


def test_catalogue_has_100_unique_verified_assets():
    data = _load_catalogue()
    assert data["asset_count"] == 100
    assets = data["assets"]
    assert len(assets) == 100

    seen_ids, seen_hw, seen_shas = set(), set(), set()
    pool = {w["headword_lower"]: w for w in load_word_bank_fallback()}

    for entry in assets:
        aid = entry["asset_id"]
        hw = entry["headword_lower"]
        assert aid not in seen_ids, f"Duplicate asset_id: {aid}"
        assert hw not in seen_hw, f"Duplicate headword: {hw}"
        seen_ids.add(aid)
        seen_hw.add(hw)

        # Canonical vocabulary membership
        assert hw in pool, f"Missing from canonical fallback pool: {hw}"
        assert entry["definition"].strip(), f"Empty definition for {hw}"
        assert entry["part_of_speech"].strip(), f"Empty POS for {hw}"

        # File existence, WebP magic bytes, dimensions, SHA-256 uniqueness
        path = ROOT / entry["local_asset_path"]
        assert path.exists(), f"Missing asset file: {path}"
        raw = path.read_bytes()
        assert raw[:4] == b"RIFF" and raw[8:12] == b"WEBP", f"Not valid WebP: {path}"
        assert len(raw) == entry["bytes"], f"Byte count mismatch for {aid}"
        sha = hashlib.sha256(raw).hexdigest()
        assert sha == entry["sha256"], f"SHA-256 mismatch for {aid}"
        assert sha not in seen_shas, f"Duplicate SHA-256 for {aid}"
        seen_shas.add(sha)

        # Strict provenance & commercial-use licence check
        lic = str(entry.get("licence") or "").strip()
        assert lic, f"Missing licence for {aid}"
        lic_low = lic.lower()
        for tok in FORBIDDEN_LICENCE_TOKENS:
            # avoid matching 'nd' inside 'original'/'ground' by checking token boundaries for short tags
            if len(tok) <= 2:
                parts = [p.strip() for p in lic_low.replace("-", " ").replace("/", " ").split()]
                assert tok not in parts, f"Forbidden licence token '{tok}' in {aid}: {lic}"
            else:
                assert tok not in lic_low, f"Forbidden licence token '{tok}' in {aid}: {lic}"
        assert entry.get("attribution"), f"Missing attribution for {aid}"
        assert entry.get("retrieved_date"), f"Missing retrieved_date for {aid}"
        if entry["source"] == "original_generated":
            assert entry.get("generation_workflow"), f"Missing generation_workflow for {aid}"
        elif entry["source"] == "wikimedia_commons":
            assert str(entry.get("source_url") or "").startswith("https://commons.wikimedia.org/"), aid
            assert entry.get("creator"), f"Missing creator for {aid}"
        else:
            pytest.fail(f"Unknown asset source for {aid}: {entry['source']}")

        # Distractor hygiene: no self-collision, no synonym collision
        target_w = pool[hw]
        for d in entry.get("distractor_candidates") or []:
            assert d != hw, f"Self-distractor in {hw}"
            if d in pool:
                assert not _words_collide_as_synonyms(target_w, pool[d]), f"Synonym distractor {d} for {hw}"


def test_guess_the_image_30_seed_sweep_uses_verified_assets():
    cat = load_guess_image_catalogue()
    assert len(cat) == 100
    for seed in range(30):
        payload, key = generate_validated_game_payload("guess_the_image", difficulty="medium", seed=seed)
        assert payload["total_items"] >= 1
        for card in payload["cards"]:
            meta = key["items"][card["item_id"]]
            assert card["image_status"] == "verified_asset"
            assert card["image_asset_id"] == cat[meta["headword"].lower()]["asset_id"]
            assert card["image_attribution"]
            assert meta["headword"] in card["options"]
            assert len(set(card["options"])) == len(card["options"])
            for opt in card["options"]:
                if opt.lower() != meta["headword"].lower():
                    assert not _clue_contains_word(card["contextual_clue"], opt)


def test_guess_the_image_tampered_asset_id_rejected():
    payload, key = generate_validated_game_payload("guess_the_image", difficulty="easy", seed=7)
    bad = json.loads(json.dumps(payload))
    bad["cards"][0]["image_asset_id"] = "gi_nonexistent_wrong"
    res = validate_game_pairs("guess_the_image", bad, key)
    assert not res["ok"]
    assert any(i.startswith("image_asset_mismatch:") for i in res["issues"])


def test_guess_the_image_uncatalogued_fallback_is_honest():
    synthetic_words = [
        {"id": f"u{i}", "headword": hw, "headword_lower": hw, "definition": f"test meaning {i}",
         "example": "", "part_of_speech": "noun", "cefr": "B1", "topic": "general", "synonyms": [], "antonyms": []}
        for i, hw in enumerate(["quasarx", "nebulax", "zephyrx", "solsticex", "equinoxx", "aurorax", "vortexx", "prismx"])
    ]
    payload, key = generate_game_payload("guess_the_image", difficulty="easy", raw_words=synthetic_words, seed=1)
    assert payload["total_items"] >= 1
    cat = load_guess_image_catalogue()
    uncat_seen = 0
    for card in payload["cards"]:
        hw = key["items"][card["item_id"]]["headword"].lower()
        if hw not in cat:
            uncat_seen += 1
            assert card["image_status"] == "unavailable_fallback"
            assert card["image_asset_id"] is None
            assert card["image_url"] is None
    assert uncat_seen >= 1, "Expected at least one uncatalogued synthetic word in fallback session"


def test_daily_treasure_hunt_rotation_reset_and_idempotency():
    p1, k1 = generate_validated_game_payload("daily_treasure_hunt", difficulty="medium")
    p2, k2 = generate_validated_game_payload("daily_treasure_hunt", difficulty="medium")
    # Deterministic same-day UTC challenge across restarts/retries
    assert p1["daily_key_utc"] == p2["daily_key_utc"]
    assert [t["word_id"] for t in p1["treasures"]] == [t["word_id"] for t in p2["treasures"]]
    # Valid next-midnight UTC reset timestamp
    reset_dt = datetime.strptime(p1["reset_at_utc"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    assert reset_dt.hour == 0 and reset_dt.minute == 0 and reset_dt.second == 0
    assert reset_dt > datetime.now(timezone.utc)

    # Full session lifecycle: exact case/whitespace norm, no substring acceptance, idempotent replay, 0 XP
    store = GameStore()
    session = store.create_session("user-dth-1", "daily_treasure_hunt", difficulty="medium")
    first = session["payload"]["treasures"][0]
    expected_hw = store._answer_keys[session["id"]]["items"][first["item_id"]]["headword"]

    # Substring / prefix rejected
    bad = store.submit_attempt("user-dth-1", session["id"], item_id=first["item_id"], answer=expected_hw[:2], response_ms=500)
    assert bad["correct"] is False
    assert bad.get("xp_awarded", 0) == 0

    # Duplicate submission hard-rejected server-side (prevents duplicate rewards)
    try:
        store.submit_attempt("user-dth-1", session["id"], item_id=first["item_id"], answer=f"  {expected_hw.upper()}  ", response_ms=500)
        raise AssertionError("Expected duplicate_item_submission")
    except ValueError as exc:
        assert "duplicate_item_submission" in str(exc)

    # Exact case-insensitive trimmed answer on second word accepted
    second = session["payload"]["treasures"][1]
    hw2 = store._answer_keys[session["id"]]["items"][second["item_id"]]["headword"]
    ok = store.submit_attempt("user-dth-1", session["id"], item_id=second["item_id"], answer=f"  {hw2.upper()}  ", response_ms=800)
    assert ok["correct"] is True
    assert ok.get("xp_awarded", 0) == 0
    assert session["fsrs_mastery_modified"] is False


def test_migration_042_forward_and_rollback_cover_all_three_tables():
    fwd = MIGRATION_042.read_text(encoding="utf-8")
    rb = ROLLBACK_042.read_text(encoding="utf-8")
    for tbl in ("public.game_sessions", "public.social_challenges", "public.game_daily_challenges"):
        assert tbl in fwd, f"Forward migration missing {tbl}"
        assert tbl in rb, f"Rollback migration missing {tbl}"
    for gid in GAME_REGISTRY:
        assert f"'{gid}'" in fwd, f"Forward migration missing game_id {gid}"
