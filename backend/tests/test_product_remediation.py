"""Regression tests for the Dec 2026 Vocabist product excellence remediation."""

from __future__ import annotations

import os
import sys

os.environ.setdefault("DB_BACKEND", "mongo")
os.environ.setdefault("VOCABIST_ALLOW_LEGACY_DB", "1")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import raman
import reading_tools
import discover_overview
import admin_routes


# ---- Raman Markdown & question-generation quality -----------------------------------------------

def test_raman_detects_ambiguous_grow_sentence_mcq_and_converts_to_multi_select():
    bad_mcq = {
        "kind": "mcq",
        "prompt": "Choose the correct sentence using 'grow':",
        "options": [
            "The farmer grows corn every summer.",
            "Corn grows faster when it gets enough sunlight.",
            "Corn growed very fast last summer.",
        ],
        "answer_index": 1,
        "explanation": "'Corn grows' uses the intransitive form.",
        "source_type": "editorial_practice",
        "is_official_pyq": False,
    }
    res = raman.validate_exercise(bad_mcq)
    assert res["ok"] is False
    assert "ambiguous_multiple_valid_answers" in res["issues"]
    assert res["recommended_kind"] == "multi_select"
    sanitized = res["sanitized_exercise"]
    assert sanitized["kind"] == "multi_select"
    assert sanitized["answer_indices"] == [0, 1]

    # Answering only B is incomplete; answering [0, 1] is marked correct without mutating FSRS-6.
    incomplete = raman.validate_exercise_answer(sanitized, selected_indices=[1])
    assert incomplete["correct"] is False
    assert incomplete["fsrs_mastery_modified"] is False

    complete = raman.validate_exercise_answer(sanitized, selected_indices=[0, 1])
    assert complete["correct"] is True
    assert complete["fsrs_mastery_modified"] is False


def test_raman_validator_rejects_duplicates_invalid_key_and_fake_pyq():
    ex = {
        "kind": "mcq",
        "prompt": "Pick the synonym of 'brief':",
        "options": ["short", "Short", "long"],
        "answer_index": 9,
        "explanation": "",
        "is_official_pyq": True,
        "source_type": "ai_generated",
    }
    res = raman.validate_exercise(ex)
    assert res["ok"] is False
    for issue in ("duplicate_options", "invalid_answer_index", "missing_explanation", "unverified_official_pyq_claim"):
        assert issue in res["issues"]


def test_raman_close_unbalanced_markdown_closes_truncated_delimiters():
    assert raman.close_unbalanced_markdown("**bold start") == "**bold start**"
    assert raman.close_unbalanced_markdown("Try `grow") == "Try `grow`"
    assert raman.close_unbalanced_markdown("```text\nhello").endswith("\n```")


def test_raman_extract_word_candidates_handles_quoted_and_inline_prompts():
    assert "grow" in raman.extract_word_candidates('Explain "grow" with examples')
    assert "navigate" in raman.extract_word_candidates("What does 'navigate' mean?")
    assert raman.extract_word_candidates("hi") == []


def test_raman_deterministic_exercise_shuffles_and_validates():
    grounding = {
        "found": True,
        "verified_facts": {
            "word_id": "w_grow",
            "headword": "grow",
            "simple_definition": "to increase in size or develop naturally",
            "synonyms": ["expand"],
            "antonyms": ["shrink"],
            "example": "Plants grow faster in bright morning sunlight.",
        },
    }
    ex = raman.generate_deterministic_exercise(grounding, mode="practice")
    assert ex is not None
    check = raman.validate_exercise(ex)
    assert check["ok"] is True
    assert len(set(o.lower() for o in ex["options"])) == len(ex["options"])


# ---- Reading Tools: silent-e & irregular lemmatization ------------------------------------------

def test_reading_tools_lemmatizes_silent_e_and_irregular_forms():
    assert "navigate" in reading_tools._lemma_variants("navigating")
    assert "navigate" in reading_tools._lemma_variants("navigated")
    nav_cands = reading_tools._lemma_variants("navigating")
    assert nav_cands.index("navigate") < nav_cands.index("navigat") if "navigat" in nav_cands else True

    assert "grow" in reading_tools._lemma_variants("growing")
    assert "grow" in reading_tools._lemma_variants("grows")
    assert "grow" in reading_tools._lemma_variants("grew")
    assert "grow" in reading_tools._lemma_variants("grown")

    assert "study" in reading_tools._lemma_variants("studies")
    assert "good" in reading_tools._lemma_variants("better")
    assert "good" in reading_tools._lemma_variants("best")
    assert "bad" in reading_tools._lemma_variants("worse")


# ---- Discover Overview: IPA phonetics forwarded to Home WordSpotlight ---------------------------

def test_discover_overview_card_includes_phonetics():
    card = discover_overview._card(
        {
            "id": "w1",
            "headword": "resilient",
            "simple_definition": "able to recover quickly",
            "cefr": "B2",
            "part_of_speech": "adjective",
            "phonetic": "/rɪˈzɪliənt/",
            "phonetic_us": "/rɪˈzɪljənt/",
            "phonetic_uk": "/rɪˈzɪliənt/",
        }
    )
    assert card["phonetic"] == "/rɪˈzɪliənt/"
    assert card["phonetic_us"] == "/rɪˈzɪljənt/"
    assert card["phonetic_uk"] == "/rɪˈzɪliənt/"


# ---- Admin access control: strips whitespace while preserving security invariants ---------------

def test_admin_email_matching_strips_whitespace_and_blocks_unverified(monkeypatch):
    # admin_routes reads ADMIN_EMAILS / ADMIN_USER_IDS from the environment on every check
    # (_admin_emails / _admin_user_ids); the old version of this test patched module constants
    # that no longer exist. User records are shaped like repo.get_user_by_id rows: password
    # accounts carry password_hash, Google accounts do not.
    monkeypatch.setenv("ADMIN_EMAILS", " Admin@Vocabist.app , other-admin@vocabist.app ")
    monkeypatch.delenv("ADMIN_USER_IDS", raising=False)
    hashed = "$2b$12$abcdefghijklmnopqrstuuJ0Kq7l1m2n3o4p5q6r7s8t9u0v1w2x3y"

    assert admin_routes.is_admin_user({
        "user_id": "u1", "email": "  Admin@Vocabist.app ", "email_verified": True, "password_hash": hashed,
    }) is True
    # Security invariant: an unverified password account must be denied, even when listed.
    assert admin_routes.is_admin_user({
        "user_id": "u2", "email": "admin@vocabist.app", "email_verified": False, "password_hash": hashed,
    }) is False
    # Normal learner must always be denied.
    assert admin_routes.is_admin_user({
        "user_id": "u3", "email": "learner@example.com", "email_verified": True, "password_hash": hashed,
    }) is False
    assert admin_routes.is_admin_user({"user_id": "u4", "email": "", "email_verified": True}) is False

    # With ADMIN_USER_IDS set, the email AND the user id must both be listed.
    monkeypatch.setenv("ADMIN_USER_IDS", "u1")
    assert admin_routes.is_admin_user({"user_id": "u1", "email": "admin@vocabist.app", "email_verified": True,
                                       "password_hash": hashed}) is True
    assert admin_routes.is_admin_user({"user_id": "u9", "email": "other-admin@vocabist.app",
                                       "email_verified": True, "password_hash": hashed}) is False
    # No allowlist at all: nobody is an administrator.
    monkeypatch.delenv("ADMIN_EMAILS", raising=False)
    monkeypatch.delenv("ADMIN_USER_IDS", raising=False)
    assert admin_routes.is_admin_user({"user_id": "u1", "email": "admin@vocabist.app", "email_verified": True}) is False
