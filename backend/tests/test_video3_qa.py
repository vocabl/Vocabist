"""Regression tests for Historical Video 3 feature-wide QA fixes."""

from __future__ import annotations

import os
import sys

os.environ.setdefault("DB_BACKEND", "mongo")
os.environ.setdefault("VOCABIST_ALLOW_LEGACY_DB", "1")
BACKEND = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, BACKEND)

import expressions
import indian_exam_content as iec
import reading_tools as rt
from word_dna import build_word_dna


def _read_backend(name: str) -> str:
    with open(os.path.join(BACKEND, name), encoding="utf-8") as fh:
        return fh.read()


def test_word_dna_accepts_uppercase_curated_and_respects_fsrs_mastery():
    w = {
        "id": "pragmatic",
        "headword": "pragmatic",
        "part_of_speech": "adjective",
        "cefr": "B2",
        "phonetic": "/præɡˈmætɪk/",
        "simple_definition": "Dealing with problems sensibly and practically.",
        "example": "She took a pragmatic approach to the budget.",
        "provenance": {"source": "CURATED"},
        "status": "PUBLISHED",
        "etymology": "From Greek pragma (deed).",
    }
    dna = build_word_dna(w, progress={"status": "RECALLING", "srs_stability": 30.0, "skills": {"recall": 2}})
    assert dna["provenance"]["etymology_status"] == "verified"
    assert dna["validation"]["publish_allowed"] is True
    assert dna["provenance"]["fields"]["meaning"]["verification_status"] == "verified"
    retention = next(s for s in dna["learning_stages"] if s["key"] == "long_term_retention")
    assert retention["state"] == "ready"  # status != MASTERED even when stability >= 21


def test_score_comparison_rejects_out_of_range_and_bool_answers():
    comp = {
        "id": "during-vs-while",
        "questions": [
            {"prompt": "Q1", "options": ["while", "during"], "answer": 1, "explanation": "ok"},
        ],
    }
    assert expressions.score_comparison(comp, [1])["correct"] == 1
    for bad in (-1, 2, 99, True):
        try:
            expressions.score_comparison(comp, [bad])
            raise AssertionError(f"expected ValueError for {bad!r}")
        except ValueError:
            pass


def test_exam_coverage_does_not_claim_partially_verified_without_approved_content():
    cov = iec.compute_exam_coverage("gre", sources=[], content_items=[], published_word_count=50)
    assert cov["coverage_label"] != "partially_verified"


def test_broad_lookup_candidates_and_server_video3_fixes():
    assert rt.normalize_lookup("broad") == "broad"
    cands = rt.lookup_candidates("broad")
    assert "broad" in cands

    srv = _read_backend("server.py")
    assert "d, _available = await dictionary_lookup(norm)" in srv
    assert "if wid not in pool_by_id:" in srv
    assert 'if str(w.get("status") or "PUBLISHED").upper() == "PUBLISHED"' in srv
    assert "pages_truncated = len(reader.pages) > 20" in srv
    assert "if pdf_truncated:" in srv
    assert "if h.endswith(\"ic\"):" in srv
    assert 'forms.add(h + "ally")' in srv
    assert "seen_hw: set = set()" in srv
