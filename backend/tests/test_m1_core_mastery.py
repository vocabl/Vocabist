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


def test_word_dna_field_provenance_validation_and_8_stage_path():
    word = {
        "id": "w_prog",
        "headword": "concise",
        "part_of_speech": "adjective",
        "cefr": "B2",
        "phonetic": "/kənˈsaɪs/",
        "simple_definition": "Giving information clearly in few words.",
        "example": "Keep your summary concise.",
        "usage_notes": "Positive tone compared to curt.",
        "status": "PUBLISHED",
        "provenance": {"source": "curated"},
    }
    prog = {
        "status": "RECALLING",
        "mastery_score": 68,
        "srs_stability": 12.5,
        "srs_difficulty": 4.2,
        "srs_state": "review",
        "skills": {"recognition": 3, "recall": 2, "context": 2, "listening": 1},
    }
    dna = build_word_dna(word, progress=prog, saved=True)
    assert dna["validation"]["ok"] is True
    assert dna["validation"]["publish_allowed"] is True
    assert dna["provenance"]["fields"]["meaning"]["verification_status"] == "verified"
    assert dna["provenance"]["fields"]["etymology"]["verification_status"] == "missing"
    assert dna["learner_context"]["saved"] is True
    assert dna["learner_context"]["status"] == "RECALLING"
    assert dna["layers"]["identity"]["syllables"] == 2
    assert dna["layers"]["identity"]["stress"] == "marked_in_ipa"
    assert len(dna["learning_stages"]) == 8
    by_stage = {s["key"]: s["state"] for s in dna["learning_stages"]}
    assert by_stage["recognition"] == "done"
    assert by_stage["recall"] == "done"
    assert by_stage["long_term_retention"] == "ready"

    ai_bad = {**word, "provenance": {"source": "ai_generated"}, "etymology": "From Latin concidere."}
    dna_bad = build_word_dna(ai_bad)
    assert dna_bad["validation"]["publish_allowed"] is False
    assert "unverified_etymology_claim" in dna_bad["validation"]["issues"]
    assert dna_bad["provenance"]["fields"]["etymology"]["verification_status"] == "blocked_unverified"


def test_m1_300_word_gold_eval_dataset_and_measured_results():
    import json
    from pathlib import Path
    from tools import run_m1_eval

    dataset_path = Path(__file__).resolve().parent.parent / "benchmarks" / "m1_gold_eval_300.json"
    results_path = Path(__file__).resolve().parent.parent / "benchmarks" / "m1_gold_eval_300_results.json"
    assert dataset_path.exists()
    assert results_path.exists()

    ds = json.loads(dataset_path.read_text(encoding="utf-8"))
    assert ds["total_entries"] == 300
    assert ds["human_review_status"] == "pending_owner_review"
    assert len(ds["entries"]) == 300
    assert len(ds["questions"]) == 300
    assert len(ds["tutor_grounding_cases"]) == 300

    res = run_m1_eval.run_evaluation(ds)
    assert res["total_entries"] == 300
    assert res["gate_summary"]["human_review_complete"] is False
    assert res["gate_summary"]["word_validation_meets_95pct"] is True
    assert res["gate_summary"]["question_integrity_meets_95pct"] is True
    assert res["gate_summary"]["tutor_grounding_meets_95pct"] is True
    assert res["results"]["word_pass_rate_pct"] >= 98.0
    assert res["results"]["question_pass_rate_pct"] == 100.0
    assert res["results"]["tutor_grounding_pass_rate_pct"] == 100.0
    assert all("review_package" in e for e in ds["entries"])

