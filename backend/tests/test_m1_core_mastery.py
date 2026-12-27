"""Tests for M1.0 Core Vocabulary Mastery (Word DNA, eval harness, achievements API)."""
from __future__ import annotations

import os
import sys
from unittest.mock import AsyncMock

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from ai import eval_harness  # noqa: E402
from word_dna import build_word_dna  # noqa: E402


def test_word_dna_blocks_unverified_etymology_and_scores_completeness():
    raw_ai_word = {
        "id": "w1",
        "headword": "lucid",
        "part_of_speech": "adjective",
        "cefr": "C1",
        "phonetic": "/ˈluːsɪd/",
        "simple_definition": "Clear and easy to understand.",
        "example": "Her explanation was lucid.",
        "provenance": {"source": "ai_generated"},
        "etymology": "Comes from Latin lucidus.",
    }
    dna = build_word_dna(raw_ai_word)
    assert dna["version"] == 1
    assert dna["provenance"]["source"] == "ai_generated"
    assert dna["provenance"]["etymology_status"] == "blocked_unverified"
    assert dna["layers"]["morphology"]["etymology"] is None
    assert dna["completeness"]["populated"] == 3
    assert dna["completeness"]["total"] == 12
    assert dna["completeness"]["score"] == 25
    assert "collocations" in dna["completeness"]["missing"]


def test_word_dna_accepts_curated_etymology_and_full_layers():
    curated_word = {
        "id": "w2",
        "headword": "ubiquitous",
        "part_of_speech": "adjective",
        "cefr": "C1",
        "phonetic": "/juːˈbɪkwɪtəs/",
        "simple_definition": "Present everywhere at once.",
        "detailed_definition": "Seeming to be seen everywhere in modern life.",
        "example": "Smartphones are ubiquitous.",
        "collocations": ["ubiquitous presence"],
        "grammar_patterns": ["be ubiquitous in + noun"],
        "register": "formal",
        "usage_notes": "Often used in academic or media writing.",
        "common_mistakes": "Avoid spelling as 'ubiqitous'.",
        "roots": ["ubique"],
        "provenance": {"source": "curated"},
        "etymology": "From Latin ubique meaning everywhere.",
    }
    dna = build_word_dna(
        curated_word,
        graph={"synonyms": [{"id": "s1", "headword": "pervasive"}], "confusing_words": [{"id": "c1", "headword": "common"}]},
        exams=[{"slug": "gre", "name": "GRE"}],
    )
    assert dna["provenance"]["etymology_status"] == "verified"
    assert dna["layers"]["morphology"]["etymology"] == "From Latin ubique meaning everywhere."
    assert dna["completeness"]["populated"] == 12
    assert dna["completeness"]["score"] == 100
    assert dna["completeness"]["missing"] == []


def test_eval_harness_detects_length_cues_and_unverified_etymology():
    assert eval_harness.has_answer_length_cue(
        ["short", "brief", "tiny", "an extraordinarily detailed explanation of the term"],
        "an extraordinarily detailed explanation of the term",
    ) is True
    assert eval_harness.has_answer_length_cue(["clear", "sharp", "vivid", "plain"], "clear") is False

    bad_word = {
        "headword": "candid",
        "simple_definition": "Truthful and straightforward.",
        "usage_notes": "Derived from the Latin word candidus meaning white.",
        "provenance": {"source": "ai_generated"},
    }
    res = eval_harness.evaluate_word_entry(bad_word)
    assert res["passed"] is False
    assert "missing_pronunciation" in res["issues"]
    assert "unverified_etymology_claim" in res["issues"]

    tutor_bad = eval_harness.evaluate_tutor_grounding("It comes from the Latin word for light.", bad_word)
    assert tutor_bad["passed"] is False
    assert "missing_target_headword" in tutor_bad["issues"]
    assert "unverified_etymology_claim" in tutor_bad["issues"]

    tutor_ok = eval_harness.evaluate_tutor_grounding("Candid means honest and direct in speech.", bad_word)
    assert tutor_ok["passed"] is True

    batch = eval_harness.evaluate_batch(
        [bad_word],
        [{"id": "q1", "prompt": "Pick the synonym for fast", "options": ["quick", "slow", "cold", "tall"], "answer": "quick"}],
    )
    assert batch["words_evaluated"] == 1
    assert batch["questions_evaluated"] == 1


@pytest.mark.asyncio
async def test_word_dna_endpoint_and_progress_achievements(monkeypatch):
    import server

    sample_word = {
        "id": "w_test",
        "headword": "pragmatic",
        "part_of_speech": "adjective",
        "cefr": "C1",
        "phonetic": "/præɡˈmætɪk/",
        "simple_definition": "Practical and realistic.",
        "example": "A pragmatic solution.",
        "status": "PUBLISHED",
        "provenance": {"source": "editorial"},
    }
    fake_repo = server.repo
    monkeypatch.setattr(fake_repo, "get_word", AsyncMock(return_value=sample_word))
    monkeypatch.setattr(fake_repo, "find_saved_word", AsyncMock(return_value=None))
    monkeypatch.setattr(fake_repo, "get_word_progress", AsyncMock(return_value=None))
    monkeypatch.setattr(fake_repo, "find_exams_by_slugs", AsyncMock(return_value=[]))
    monkeypatch.setattr(fake_repo, "find_words_by_headwords", AsyncMock(return_value=[]))
    monkeypatch.setattr(fake_repo, "log_event", AsyncMock(return_value=None))
    monkeypatch.setattr(server, "build_word_graph", AsyncMock(return_value={}))
    monkeypatch.setattr(server, "_published_comparisons", AsyncMock(return_value=[]))

    user = {"user_id": "user_000000000001"}
    dna = await server.word_dna_detail("w_test", user=user)
    assert dna["headword"] == "pragmatic"
    assert dna["completeness"]["populated"] == 3

    detail = await server.word_detail("w_test", user=user)
    assert detail["word_dna"]["word_id"] == "w_test"

    ach = server.compute_achievements(learned=12, mastered=3, streak=7)
    by_key = {a["key"]: a for a in ach}
    assert by_key["first_word"]["unlocked"] is True
    assert by_key["streak_7"]["unlocked"] is True
    assert by_key["words_100"]["unlocked"] is False
