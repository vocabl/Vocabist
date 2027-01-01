"""Vocabist Games & Interactive Learning Ecosystem.

Shared game registry, adaptive word selection, 6 validated game generators,
authoritative server-side session & scoring engine, and personal analytics.

Integrates with:
  - Canonical Word DNA (`public.words` / validated `word_bank.json` fallback)
  - Adaptive Vocabulary Intelligence (prioritises weak/due/confused words)
  - FSRS-6 remains the SOLE authority for review scheduling and MASTERED promotion.
    Game answers NEVER promote a word to MASTERED or override FSRS intervals.
  - Existing XP RPC (`public.increment_user_xp`) is unresolved/owner-only in
    production (see migration 031); games do NOT invent or call a replacement RPC.
"""
from __future__ import annotations

import json
import os
import random
import re
import time
import uuid
from collections import Counter, defaultdict, deque
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Deque, Dict, List, Optional, Sequence, Tuple

DIFFICULTIES = ("easy", "medium", "hard")
SESSION_STATUSES = ("active", "paused", "completed", "abandoned")
CEFR_ORDER = {"A1": 1, "A2": 2, "B1": 3, "B2": 4, "C1": 5, "C2": 6}
DIFFICULTY_CEFR: Dict[str, Tuple[str, ...]] = {
    "easy": ("A1", "A2", "B1"),
    "medium": ("A2", "B1", "B2"),
    "hard": ("B2", "C1", "C2"),
}

MAX_SESSIONS_PER_MINUTE = 20
MAX_ATTEMPTS_PER_MINUTE = 180

# ---------------------------------------------------------------------------
# Game Registry (6 playable games)
# ---------------------------------------------------------------------------
GAME_REGISTRY: Dict[str, Dict[str, Any]] = {
    "match_cards": {
        "id": "match_cards",
        "name": "Match Cards",
        "tagline": "Pair words with precise meanings",
        "description": "Match shuffled vocabulary cards with their exact definitions, synonyms, or contextual clues.",
        "category": "Recognition",
        "icon": "card-multiple-outline",
        "accent_token": "brand",
        "difficulty_levels": list(DIFFICULTIES),
        "question_types": ["definition_match", "synonym_match"],
        "availability": "available",
        "estimated_minutes": 2,
        "config": {
            "pairs_by_difficulty": {"easy": 4, "medium": 6, "hard": 8},
            "supports_hints": True,
        },
        "scoring": {
            "correct_base": 100,
            "wrong_penalty": 20,
            "hint_penalty": 25,
            "time_bonus_max": 120,
            "difficulty_multiplier": {"easy": 1.0, "medium": 1.25, "hard": 1.5},
        },
    },
    "memory_cards": {
        "id": "memory_cards",
        "name": "Memory Cards",
        "tagline": "Recall hidden pairs under focus",
        "description": "Flip face-down cards to uncover matching word-and-definition pairs across compact mobile grids.",
        "category": "Recall",
        "icon": "grid",
        "accent_token": "accent",
        "difficulty_levels": list(DIFFICULTIES),
        "question_types": ["pair_memory"],
        "availability": "available",
        "estimated_minutes": 3,
        "config": {
            "pairs_by_difficulty": {"easy": 4, "medium": 6, "hard": 8},
            "max_open_cards": 2,
            "supports_hints": True,
        },
        "scoring": {
            "correct_base": 120,
            "wrong_penalty": 15,
            "hint_penalty": 30,
            "time_bonus_max": 150,
            "difficulty_multiplier": {"easy": 1.0, "medium": 1.25, "hard": 1.5},
        },
    },
    "speed_blitz": {
        "id": "speed_blitz",
        "name": "Speed Blitz",
        "tagline": "Quick recognition — timed or relaxed",
        "description": "Identify the right meaning quickly against a countdown, or toggle relaxed untimed mode to focus on accuracy.",
        "category": "Fluency",
        "icon": "lightning-bolt-outline",
        "accent_token": "accent",
        "difficulty_levels": list(DIFFICULTIES),
        "question_types": ["meaning_mcq", "contextual_mcq"],
        "availability": "available",
        "estimated_minutes": 2,
        "config": {
            "questions_by_difficulty": {"easy": 8, "medium": 10, "hard": 12},
            "seconds_per_question": {"easy": 15, "medium": 12, "hard": 9},
            "supports_relaxed_mode": True,
            "supports_hints": False,
        },
        "scoring": {
            "correct_base": 100,
            "streak_bonus": 20,
            "wrong_penalty": 0,
            "time_bonus_max": 50,
            "difficulty_multiplier": {"easy": 1.0, "medium": 1.25, "hard": 1.5},
        },
    },
    "word_builder": {
        "id": "word_builder",
        "name": "Word Builder",
        "tagline": "Assemble words from shuffled letters",
        "description": "Read a definition clue and arrange scrambled letter tiles to construct the exact target word.",
        "category": "Spelling",
        "icon": "alphabetical",
        "accent_token": "brand",
        "difficulty_levels": list(DIFFICULTIES),
        "question_types": ["anagram_build"],
        "availability": "available",
        "estimated_minutes": 3,
        "config": {
            "words_by_difficulty": {"easy": 5, "medium": 6, "hard": 7},
            "length_range": {"easy": [3, 6], "medium": [5, 8], "hard": [7, 13]},
            "supports_hints": True,
        },
        "scoring": {
            "correct_base": 130,
            "wrong_penalty": 15,
            "hint_penalty": 35,
            "time_bonus_max": 80,
            "difficulty_multiplier": {"easy": 1.0, "medium": 1.25, "hard": 1.5},
        },
    },
    "crossword": {
        "id": "crossword",
        "name": "Crossword",
        "tagline": "Fresh generated vocabulary puzzles",
        "description": "Solve dynamically generated intersecting across and down puzzles built from validated Vocabist words.",
        "category": "Deep Practice",
        "icon": "puzzle-outline",
        "accent_token": "brand",
        "difficulty_levels": list(DIFFICULTIES),
        "question_types": ["crossword_clue"],
        "availability": "available",
        "estimated_minutes": 5,
        "config": {
            "words_by_difficulty": {"easy": 4, "medium": 5, "hard": 6},
            "supports_hints": True,
        },
        "scoring": {
            "correct_base": 150,
            "wrong_penalty": 10,
            "hint_penalty": 30,
            "time_bonus_max": 180,
            "difficulty_multiplier": {"easy": 1.0, "medium": 1.3, "hard": 1.6},
        },
    },
    "gravity_challenge": {
        "id": "gravity_challenge",
        "name": "Gravity Challenge",
        "tagline": "Catch falling meanings before landing",
        "description": "Match descending vocabulary prompts before they reach the baseline in a smooth, pause-friendly loop.",
        "category": "Fluency",
        "icon": "arrow-down-bold-circle-outline",
        "accent_token": "accent",
        "difficulty_levels": list(DIFFICULTIES),
        "question_types": ["falling_match"],
        "availability": "available",
        "estimated_minutes": 3,
        "config": {
            "words_by_difficulty": {"easy": 8, "medium": 10, "hard": 12},
            "lives_by_difficulty": {"easy": 4, "medium": 3, "hard": 3},
            "fall_duration_ms": {"easy": 11000, "medium": 8500, "hard": 6500},
            "supports_reduced_motion": True,
            "supports_hints": False,
        },
        "scoring": {
            "correct_base": 110,
            "streak_bonus": 25,
            "wrong_penalty": 0,
            "time_bonus_max": 40,
            "difficulty_multiplier": {"easy": 1.0, "medium": 1.25, "hard": 1.5},
        },
    },
    "rapid_fire": {
        "id": "rapid_fire",
        "name": "Rapid Fire",
        "tagline": "Meaning, synonym & context blitz",
        "description": "Fast-paced timed rounds mixing meaning-to-word, synonym/antonym recognition, and contextual vocabulary prompts.",
        "category": "Fluency",
        "icon": "fire",
        "accent_token": "accent",
        "difficulty_levels": list(DIFFICULTIES),
        "question_types": ["meaning_to_word", "synonym_antonym", "contextual_mcq"],
        "availability": "available",
        "estimated_minutes": 2,
        "config": {
            "questions_by_difficulty": {"easy": 8, "medium": 10, "hard": 12},
            "seconds_per_question": {"easy": 12, "medium": 9, "hard": 7},
            "supports_relaxed_mode": True,
            "supports_hints": False,
        },
        "scoring": {
            "correct_base": 110,
            "streak_bonus": 30,
            "wrong_penalty": 0,
            "time_bonus_max": 60,
            "difficulty_multiplier": {"easy": 1.0, "medium": 1.25, "hard": 1.5},
        },
    },
    "guess_the_image": {
        "id": "guess_the_image",
        "name": "Guess the Image",
        "tagline": "Identify words from visual & context clues",
        "description": "Match vocabulary words to verified visual cues with honest fallback clues when licensed imagery is unavailable.",
        "category": "Visual",
        "icon": "image-search-outline",
        "accent_token": "brand",
        "difficulty_levels": list(DIFFICULTIES),
        "question_types": ["image_to_word"],
        "availability": "available",
        "estimated_minutes": 3,
        "config": {
            "questions_by_difficulty": {"easy": 6, "medium": 8, "hard": 10},
            "supports_hints": True,
            "image_fallback_mode": "verified_clue_icon_fallback",
        },
        "scoring": {
            "correct_base": 115,
            "streak_bonus": 20,
            "wrong_penalty": 0,
            "hint_penalty": 20,
            "time_bonus_max": 50,
            "difficulty_multiplier": {"easy": 1.0, "medium": 1.25, "hard": 1.5},
        },
    },
    "daily_treasure_hunt": {
        "id": "daily_treasure_hunt",
        "name": "Daily Treasure Hunt",
        "tagline": "Daily clue-based word discovery",
        "description": "Uncover today's vocabulary words using progressive meaning, synonym, and contextual usage clues.",
        "category": "Daily",
        "icon": "treasure-chest-outline",
        "accent_token": "accent",
        "difficulty_levels": list(DIFFICULTIES),
        "question_types": ["clue_discovery"],
        "availability": "available",
        "estimated_minutes": 3,
        "config": {
            "words_by_difficulty": {"easy": 3, "medium": 4, "hard": 5},
            "max_hints_per_word": 3,
            "supports_hints": True,
            "timezone_aware_daily_seed": True,
        },
        "scoring": {
            "correct_base": 140,
            "streak_bonus": 25,
            "wrong_penalty": 10,
            "hint_penalty": 20,
            "time_bonus_max": 60,
            "difficulty_multiplier": {"easy": 1.0, "medium": 1.25, "hard": 1.5},
        },
    },
}

GAME_CATEGORIES = ("All", "Recognition", "Recall", "Fluency", "Spelling", "Deep Practice", "Visual", "Daily")

# Explicitly preserved future roadmap (NOT implemented in this assignment).
FUTURE_GAME_BACKLOG: List[Dict[str, Any]] = [
    {"id": "ai_escape_room", "name": "AI Escape Room", "status": "backlog", "category": "Adventure"},
    {"id": "diagram_labeling", "name": "Diagram Labeling", "status": "backlog", "category": "Visual"},
    {"id": "timeline_builder", "name": "Timeline Builder", "status": "backlog", "category": "Context"},
    {"id": "map_challenge", "name": "Map Challenge", "status": "backlog", "category": "Context"},
    {"id": "sudoku_logic", "name": "Sudoku-style Logic", "status": "backlog", "category": "Logic"},
    {
        "id": "raman_quest",
        "name": "Raman Quest (Adventure Layer)",
        "status": "proposed_requires_product_confirmation",
        "category": "Adventure",
        "note": "Proposed quest/adventure learning layer; NOT formally approved for product launch.",
    },
]

_WORD_BANK_CACHE: Optional[List[Dict[str, Any]]] = None
_ALPHA_RE = re.compile(r"^[a-z]+$")


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _normalize_word(raw: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Validate and normalize a Word DNA record for game eligibility."""
    if not isinstance(raw, dict):
        return None
    headword = str(raw.get("headword") or raw.get("word") or "").strip()
    # Prefer the simplest definition that does not name the word itself; a self-naming
    # definition is masked ("To pass an exam…" → "To ____ an exam…"), never returned empty,
    # so personal-library and legacy words stay playable without leaking the answer.
    hw0 = str(raw.get("headword") or raw.get("word") or "").strip()
    defn = ""
    for cand in (raw.get("simple_definition"), raw.get("easy_meaning"), raw.get("detailed_definition")):
        cand = str(cand or "").strip()
        if not cand:
            continue
        try:
            import answer_leak
            if answer_leak.clean_definition(cand, hw0):
                defn = cand
                break
        except Exception:
            defn = cand
            break
    if not defn:
        defn = str(raw.get("simple_definition") or raw.get("easy_meaning") or "").strip()
    if not headword or not defn:
        return None
    # Skip unreviewed drafts if status is explicitly non-published
    status = raw.get("status")
    if status and str(status).upper() not in ("PUBLISHED", "ACTIVE"):
        return None
    wid = str(raw.get("id") or re.sub(r"\s+", "_", headword.lower())).strip()
    syns = [str(s).strip() for s in (raw.get("synonyms") or []) if isinstance(s, str) and s.strip()]
    ants = [str(a).strip() for a in (raw.get("antonyms") or []) if isinstance(a, str) and a.strip()]
    rels = raw.get("relations") if isinstance(raw.get("relations"), dict) else {}
    for r in (rels.get("synonyms") or []):
        hw = r.get("headword") if isinstance(r, dict) else r
        if hw and str(hw).strip() and str(hw).strip().lower() not in {x.lower() for x in syns}:
            syns.append(str(hw).strip())
    for r in (rels.get("antonyms") or []):
        hw = r.get("headword") if isinstance(r, dict) else r
        if hw and str(hw).strip() and str(hw).strip().lower() not in {x.lower() for x in ants}:
            ants.append(str(hw).strip())
    return {
        "id": wid,
        "headword": headword,
        "headword_lower": headword.lower(),
        "definition": defn,
        "example": str(raw.get("example") or raw.get("easy_example") or "").strip() or None,
        "part_of_speech": str(raw.get("part_of_speech") or "").strip() or None,
        "cefr": str(raw.get("cefr") or "B1").strip().upper(),
        "topic": str(raw.get("topic") or "general").strip().lower(),
        "synonyms": syns,
        "antonyms": ants,
        "provenance": str(raw.get("source") or "canonical_word_dna"),
    }


def load_word_bank_fallback() -> List[Dict[str, Any]]:
    """Validated canonical words when the DB list is unavailable: `word_bank.json`, then the
    canonical seed vocabulary and the reviewed content batches (same sources Smart Review uses)."""
    global _WORD_BANK_CACHE
    if _WORD_BANK_CACHE is not None:
        return [dict(w) for w in _WORD_BANK_CACHE]
    loaded: List[Dict[str, Any]] = []
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "word_bank.json")
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        for item in data if isinstance(data, list) else []:
            norm = _normalize_word(item)
            if norm:
                loaded.append(norm)
    except Exception:
        loaded = []
    try:                                                    # canonical seed vocabulary (used to seed the DB)
        from seed_data import WORDS as _SEED_WORDS
        loaded.extend(w for w in (_normalize_word(x) for x in _SEED_WORDS) if w)
    except Exception:
        pass
    try:                                                    # reviewed content batches
        from content_batches.words_a1_a2 import WORDS_A1_A2
        from content_batches.words_b1 import WORDS_B1
        from content_batches.words_b2_c2 import WORDS_B2, WORDS_C1_C2
        for batch in (WORDS_A1_A2, WORDS_B1, WORDS_B2, WORDS_C1_C2):
            loaded.extend(w for w in (_normalize_word(x) for x in batch) if w)
    except Exception:
        pass
    try:                                                    # curated canonical supplement (data/game_vocabulary.py)
        from data.game_vocabulary import GAME_VOCABULARY_SUPPLEMENT
        loaded.extend(w for w in (_normalize_word(x) for x in GAME_VOCABULARY_SUPPLEMENT) if w)
    except Exception:
        pass
    _WORD_BANK_CACHE = _unique_by_headword_and_def(loaded)
    return [dict(w) for w in _WORD_BANK_CACHE]


_DEF_GAME_CACHE: Dict[Tuple[str, str], str] = {}


def _definition_for_game(w: Dict[str, Any]) -> str:
    """The definition shown in games: answer_leak's clean version when the stored definition is
    safe; otherwise the definition with its own word masked ("To ____ an exam means…"), so the
    clue is never empty and never leaks the answer."""
    defn = str(w.get("definition") or "")
    hw = str(w.get("headword") or "")
    ck = (hw.lower(), defn)
    hit = _DEF_GAME_CACHE.get(ck)
    if hit is not None:
        return hit
    try:
        import answer_leak
        cleaned = answer_leak.clean_definition(defn, hw)
        res = cleaned if cleaned else _mask_word_in_text(defn, hw)
    except Exception:
        res = _mask_word_in_text(defn, hw)
    if len(_DEF_GAME_CACHE) > 4096:
        _DEF_GAME_CACHE.clear()
    _DEF_GAME_CACHE[ck] = res
    return res


def _mask_word_in_text(text: str, word: str) -> str:
    """Prevent target word from leaking verbatim inside clues or definitions."""
    if not text or not word:
        return text
    pat = re.compile(rf"\b{re.escape(word)}\w*\b", re.IGNORECASE)
    return pat.sub("____", text)


def _unique_by_headword_and_def(words: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Deduplicate words; avoid ambiguous identical definitions. Comparison uses the stored
    definition text (unmasked), so 'clear meaning of lucid' and 'clear meaning of candid' stay
    distinct; the masked clue shown to the player is disambiguated at pair-build time."""
    seen_hw = set()
    seen_def = set()
    out: List[Dict[str, Any]] = []
    for w in words:
        hw = w["headword_lower"]
        df = re.sub(r"\s+", " ", w["definition"].lower()).strip(" .")
        if hw in seen_hw or (df and df in seen_def):
            continue
        seen_hw.add(hw)
        if df:
            seen_def.add(df)
        out.append(w)
    return out


def _game_ready(w: Dict[str, Any]) -> bool:
    """The word can take part in any game: it has a definition or a synonym the player can be
    shown. Self-naming definitions are masked by _definition_for_game, so every normalized word
    with a non-empty definition qualifies."""
    return bool(_definition_for_game(w) or w.get("synonyms"))


def select_eligible_words(
    raw_words: Optional[Sequence[Dict[str, Any]]] = None,
    *,
    difficulty: str = "medium",
    count: int = 8,
    progress_rows: Optional[Sequence[Dict[str, Any]]] = None,
    require_alpha_only: bool = False,
    min_len: int = 2,
    max_len: int = 20,
    now: Optional[datetime] = None,
    rng: Optional[random.Random] = None,
) -> List[Dict[str, Any]]:
    """Select validated, unambiguous words prioritised by adaptive need."""
    r = rng or random.Random()
    diff = difficulty if difficulty in DIFFICULTIES else "medium"
    source = [_normalize_word(w) for w in (raw_words or [])]
    normalized = [w for w in source if w is not None]
    if len(normalized) < max(count, 4):
        normalized.extend(load_word_bank_fallback())
    normalized = _unique_by_headword_and_def(normalized)

    def _ok(w: Dict[str, Any]) -> bool:
        hw = w["headword_lower"]
        if require_alpha_only and not _ALPHA_RE.match(hw):
            return False
        if not (min_len <= len(hw) <= max_len):
            return False
        return _game_ready(w)

    filtered = [w for w in normalized if _ok(w)]
    if len(filtered) < count and require_alpha_only:
        # Relax length window before failing
        filtered = [w for w in normalized if _ALPHA_RE.match(w["headword_lower"]) and 3 <= len(w["headword_lower"]) <= 12]

    # Adaptive prioritisation: due/weak words first, then matching CEFR, then rest
    due_or_weak: Dict[str, int] = {}
    now_dt = utc_instant(now)                 # "due" is judged at the request's instant
    for p in (progress_rows or []):
        wid = str(p.get("word_id") or "")
        if not wid:
            continue
        score = 0
        recent = p.get("recent_results") or []
        if isinstance(recent, list) and recent.count(0) > recent.count(1):
            score += 3
        st = str(p.get("status") or "").upper()
        if st in ("LEARNING", "RECALLING"):
            score += 2
        nxt = p.get("next_review_at")
        if isinstance(nxt, str):
            try:
                dt = datetime.fromisoformat(nxt.replace("Z", "+00:00"))
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                if dt <= now_dt:
                    score += 4
            except ValueError:
                pass
        if score > 0:
            due_or_weak[wid] = score

    preferred_cefr = set(DIFFICULTY_CEFR[diff])

    def _bucket_key(w: Dict[str, Any]) -> Tuple[int, int, float]:
        priority = -due_or_weak.get(w["id"], 0)
        cefr_match = 0 if w["cefr"] in preferred_cefr else 1
        return (priority, cefr_match, r.random())

    filtered.sort(key=_bucket_key)
    return filtered[:count]


def recommend_difficulty(recent_sessions: Sequence[Dict[str, Any]], fallback: str = "medium") -> str:
    """Evidence-based adaptive difficulty (never jumps from a single error)."""
    completed = [s for s in recent_sessions if s.get("status") == "completed"]
    if len(completed) < 2:
        return fallback if fallback in DIFFICULTIES else "medium"
    window = completed[:5]
    avg_acc = sum(float(s.get("accuracy") or 0.0) for s in window) / len(window)
    avg_hints = sum(int(s.get("hints_used") or 0) for s in window) / len(window)
    if avg_acc >= 85.0 and avg_hints <= 1.0:
        return "hard"
    if avg_acc < 55.0 or avg_hints >= 3.0:
        return "easy"
    return "medium"


def _syn_set(w: Dict[str, Any]) -> set:
    return {str(x).strip().lower() for x in (w.get("synonyms") or []) if str(x).strip()}


def _norm_pos(pos: Any) -> str:
    p = str(pos or "").strip().lower().rstrip(".")
    if p in ("v", "verb"):
        return "verb"
    if p in ("n", "noun"):
        return "noun"
    if p in ("adj", "adjective"):
        return "adjective"
    if p in ("adv", "adverb"):
        return "adverb"
    return p


def _words_collide_as_synonyms(wa: Dict[str, Any], wb: Dict[str, Any]) -> bool:
    """True when two words are direct synonyms or share a listed canonical synonym."""
    ha = str(wa.get("headword_lower") or wa.get("headword") or "").strip().lower()
    hb = str(wb.get("headword_lower") or wb.get("headword") or "").strip().lower()
    if not ha or not hb or ha == hb:
        return False
    sa = _syn_set(wa)
    sb = _syn_set(wb)
    if hb in sa or ha in sb:
        return True
    shared = sa & sb
    # Filter trivial 1-2 char tokens if any
    if any(len(s) >= 3 for s in shared):
        return True
    return False


def _clue_contains_word(clue: str, word: str) -> bool:
    cl = str(clue or "").lower()
    wl = str(word or "").strip().lower()
    if not cl or len(wl) < 3:
        return False
    return bool(re.search(rf"\b{re.escape(wl)}\b", cl))


_GUESS_IMAGE_CATALOGUE_CACHE: Optional[Dict[str, Dict[str, Any]]] = None


def load_guess_image_catalogue() -> Dict[str, Dict[str, Any]]:
    """Return cached mapping of lowercase headword -> verified Guess the Image asset metadata."""
    global _GUESS_IMAGE_CATALOGUE_CACHE
    if _GUESS_IMAGE_CATALOGUE_CACHE is not None:
        return _GUESS_IMAGE_CATALOGUE_CACHE
    cat_path = Path(__file__).resolve().parent / "data" / "guess_image_catalogue.json"
    if not cat_path.exists():
        _GUESS_IMAGE_CATALOGUE_CACHE = {}
        return _GUESS_IMAGE_CATALOGUE_CACHE
    raw = json.loads(cat_path.read_text(encoding="utf-8"))
    by_hw: Dict[str, Dict[str, Any]] = {}
    for entry in raw.get("assets") or []:
        hw = str(entry.get("headword_lower") or entry.get("headword") or "").strip().lower()
        if hw and entry.get("asset_id"):
            by_hw[hw] = entry
    _GUESS_IMAGE_CATALOGUE_CACHE = by_hw
    return _GUESS_IMAGE_CATALOGUE_CACHE


def validate_game_pairs(game_id: str, payload: Dict[str, Any], answer_key: Dict[str, Any]) -> Dict[str, Any]:
    """Verify every word↔meaning association the player will see before a session is published.

    * match/memory: every definition/synonym card maps to exactly one word card (stable pair id),
      and the association is the word's own canonical definition or listed synonym. No two words on
      the same board are direct synonyms or share a listed canonical synonym.
    * MCQ games: exactly one option can be correct — no distractor whose meaning is too close to
      the answer, and (synonym rounds) no distractor that is itself a listed synonym of the target.
    * guess_the_image: no distractor word appears verbatim inside the contextual clue.
    * no duplicate words or duplicate meanings among the pairs shown together.
    Returns {"ok": bool, "issues": [...]}.
    """
    issues: List[str] = []
    items = (answer_key or {}).get("items") or {}
    fb_by_hw = {w["headword_lower"]: w for w in load_word_bank_fallback()}

    def too_close(a: str, b: str) -> bool:
        ta = {t for t in re.findall(r"[a-z]+", (a or "").lower()) if len(t) > 2}
        tb = {t for t in re.findall(r"[a-z]+", (b or "").lower()) if len(t) > 2}
        return bool(ta and tb and len(ta & tb) / min(len(ta), len(tb)) >= 0.6)

    def _check_board_synonyms(word_entries: Sequence[Dict[str, Any]]) -> None:
        resolved: List[Dict[str, Any]] = []
        for entry in word_entries:
            hw = str(entry.get("headword") or entry.get("text") or "").strip().lower()
            meta = items.get(entry.get("pair_id") or "") or {}
            w = fb_by_hw.get(hw) or {
                "headword_lower": hw,
                "synonyms": meta.get("synonyms") or [],
                "definition": meta.get("definition") or "",
            }
            resolved.append(w)
        for i in range(len(resolved)):
            for j in range(i + 1, len(resolved)):
                if _words_collide_as_synonyms(resolved[i], resolved[j]):
                    issues.append(f"synonym_pair_collision:{resolved[i]['headword_lower']}<->{resolved[j]['headword_lower']}")

    if game_id == "match_cards":
        words = payload.get("words") or []
        defs = payload.get("definitions") or []
        wids = [c["pair_id"] for c in words]
        dids = [c["pair_id"] for c in defs]
        if sorted(wids) != sorted(dids):
            issues.append("pair_mismatch")
        if len(set(wids)) != len(wids):
            issues.append("duplicate_word")
        texts = [re.sub(r"\s+", " ", (c["text"] or "").lower()).strip(" .") for c in defs]
        if len(set(texts)) != len(texts):
            issues.append("duplicate_meaning")
        for c in words + defs:
            if not items.get(c["pair_id"]) or items[c["pair_id"]].get("headword") != (c["text"] if c["kind"] == "word" else items[c["pair_id"]]["headword"]):
                issues.append(f"unstable_pair:{c['pair_id']}")
        _check_board_synonyms(words)
    if game_id == "memory_cards":
        deck = payload.get("cards") or []
        wcards = [c for c in deck if c["kind"] == "word"]
        dcards = [c for c in deck if c["kind"] == "definition"]
        if sorted(c["pair_id"] for c in wcards) != sorted(c["pair_id"] for c in dcards):
            issues.append("pair_mismatch")
        if len({c["pair_id"] for c in wcards}) != len(wcards):
            issues.append("duplicate_word")
        texts = [re.sub(r"\s+", " ", (c["text"] or "").lower()).strip(" .") for c in dcards]
        if len(set(texts)) != len(texts):
            issues.append("duplicate_meaning")
        for c in deck:
            meta = items.get(c["pair_id"])
            if not meta or c["card_id"] not in (meta.get("card_ids") or []):
                issues.append(f"unstable_pair:{c['card_id']}")
            if c["kind"] == "word" and c["text"] != meta.get("headword"):
                issues.append(f"word_text_mismatch:{c['card_id']}")
        _check_board_synonyms(wcards)

    for gid, container_key in (("speed_blitz", "questions"), ("gravity_challenge", "waves"),
                               ("rapid_fire", "rounds"), ("guess_the_image", "cards")):
        if game_id != gid:
            continue
        for item in payload.get(container_key) or []:
            meta = items.get(item["item_id"])
            if not meta:
                issues.append(f"missing_answer_key:{item['item_id']}")
                continue
            ct = str(meta.get("correct_text") or "")
            options = list(item.get("options") or [])
            if meta.get("correct_index") is None or not (0 <= int(meta["correct_index"]) < len(options)):
                issues.append(f"bad_correct_index:{item['item_id']}")
            if gid != "guess_the_image" and gid != "rapid_fire" and ct not in options:
                issues.append(f"answer_not_in_options:{item['item_id']}")
            if gid in ("rapid_fire", "guess_the_image") and meta.get("headword") not in options:
                issues.append(f"answer_not_in_options:{item['item_id']}")
            if item.get("mode") == "synonym_antonym" and item.get("synset"):
                others = [o for o in options if o != meta.get("headword")]
                leaked = [o for o in others if o.lower() in item["synset"]]
                if leaked:
                    issues.append(f"synonym_distractor:{item['item_id']}:{','.join(leaked)}")
            if gid == "guess_the_image":
                clue = str(item.get("contextual_clue") or "")
                target_hw = str(meta.get("headword") or "").lower()
                for o in options:
                    if str(o).lower() != target_hw and _clue_contains_word(clue, str(o)):
                        issues.append(f"clue_leaks_distractor:{item['item_id']}:{o}")
                aid = item.get("image_asset_id")
                if aid:
                    cat_entry = load_guess_image_catalogue().get(target_hw)
                    if not cat_entry or cat_entry.get("asset_id") != aid:
                        issues.append(f"image_asset_mismatch:{item['item_id']}:{aid}")
            if gid in ("speed_blitz", "gravity_challenge"):
                for o in options:
                    if o != ct and too_close(o, ct):
                        issues.append(f"ambiguous_distractor:{item['item_id']}")
        # duplicate questions within one session (one question per word)
        keys = [str(i.get("prompt") or i.get("headword") or "").lower() or str(i.get("word_id") or "")
                for i in payload.get(container_key) or []]
        if len(set(keys)) != len(keys):
            issues.append("duplicate_prompt")

    if game_id in ("word_builder", "crossword", "daily_treasure_hunt"):
        key = {"word_builder": "items", "crossword": "entries", "daily_treasure_hunt": "treasures"}[game_id]
        heads = [str(i.get("word_id") or "").lower() for i in payload.get(key) or []]
        if len(set(heads)) != len(heads):
            issues.append("duplicate_word")
        if game_id == "word_builder":
            for it in payload.get("items") or []:
                meta = items.get(it["item_id"]) or {}
                target = str(meta.get("answer") or "")
                tiles = "".join(sorted(t["letter"] for t in it.get("tiles") or []))
                if tiles != "".join(sorted(target)):
                    issues.append(f"tiles_mismatch:{it['item_id']}")

    return {"ok": not issues, "issues": issues}


def _too_similar_text(a: str, b: str) -> bool:
    ta = {t for t in re.findall(r"[a-z]+", (a or "").lower()) if len(t) > 2}
    tb = {t for t in re.findall(r"[a-z]+", (b or "").lower()) if len(t) > 2}
    return bool(ta and tb and len(ta & tb) / min(len(ta), len(tb)) >= 0.6)


def _pick_distractors(target: Dict[str, Any], pool: Sequence[Dict[str, Any]], k: int, rng: random.Random) -> List[str]:
    """Pick genuinely distinct, unambiguous wrong meanings for MCQ games:
    * cleaned via `_definition_for_game` so self-naming templates never leak into distractors
    * never the target's own headword or a synonym / shared-synonym word
    * never a near-duplicate of the answer or of another distractor
    * prefers distractors matching the target's part of speech so grammar isn't a dead giveaway.
    """
    t_def = _definition_for_game(target).strip()
    t_norm = re.sub(r"\s+", " ", t_def.lower()).strip(" .")
    t_pos = _norm_pos(target.get("part_of_speech"))
    t_hw = target["headword_lower"]
    same_pos_pool: List[Dict[str, Any]] = []
    other_pos_pool: List[Dict[str, Any]] = []
    for w in pool:
        if w["headword_lower"] == t_hw:
            continue
        if t_pos and _norm_pos(w.get("part_of_speech")) == t_pos:
            same_pos_pool.append(w)
        else:
            other_pos_pool.append(w)
    rng.shuffle(same_pos_pool)
    rng.shuffle(other_pos_pool)

    chosen: List[str] = []
    seen = {t_norm}
    for w in same_pos_pool + other_pos_pool:
        if len(chosen) >= k:
            break
        if _words_collide_as_synonyms(target, w):
            continue
        d = _definition_for_game(w).strip()
        if not d or "____" in d:
            # Skip distractors that rely on blanking their own headword so options stay natural.
            continue
        dn = re.sub(r"\s+", " ", d.lower()).strip(" .")
        if dn in seen:
            continue
        if _too_similar_text(d, t_def) or any(_too_similar_text(d, o) for o in chosen):
            continue
        seen.add(dn)
        chosen.append(d)
    return chosen


# ---------------------------------------------------------------------------
# Crossword generator (real intersection placement + strict grid validator)
# ---------------------------------------------------------------------------
def _can_place(
    grid: Dict[Tuple[int, int], str],
    word: str,
    row: int,
    col: int,
    direction: str,
) -> Tuple[bool, int]:
    dr, dc = (0, 1) if direction == "across" else (1, 0)
    intersections = 0
    # Cell immediately before and after word must be empty
    before = (row - dr, col - dc)
    after = (row + dr * len(word), col + dc * len(word))
    if before in grid or after in grid:
        return (False, 0)
    for i, ch in enumerate(word):
        pos = (row + dr * i, col + dc * i)
        if pos in grid:
            if grid[pos] != ch:
                return (False, 0)
            intersections += 1
        else:
            # Perpendicular neighbours must be empty to prevent unintended touching words
            p1 = (pos[0] + dc, pos[1] + dr)
            p2 = (pos[0] - dc, pos[1] - dr)
            if p1 in grid or p2 in grid:
                return (False, 0)
    return (True, intersections)


def validate_crossword_puzzle(puzzle: Dict[str, Any]) -> Dict[str, Any]:
    """Validate grid integrity: no collisions, no duplicates, exact letter match."""
    entries = puzzle.get("entries") or []
    issues: List[str] = []
    if len(entries) < 2:
        issues.append("too_few_entries")
    seen_words = set()
    grid: Dict[Tuple[int, int], str] = {}
    rows = int(puzzle.get("rows") or 0)
    cols = int(puzzle.get("cols") or 0)
    for e in entries:
        ans = str(e.get("answer") or "").upper()
        if not ans or not ans.isalpha():
            issues.append(f"invalid_answer:{ans}")
            continue
        if ans in seen_words:
            issues.append(f"duplicate_word:{ans}")
        seen_words.add(ans)
        r, c = int(e["row"]), int(e["col"])
        d = e["direction"]
        dr, dc = (0, 1) if d == "across" else (1, 0)
        for i, ch in enumerate(ans):
            rr, cc = r + dr * i, c + dc * i
            if not (0 <= rr < rows and 0 <= cc < cols):
                issues.append(f"out_of_bounds:{ans}")
                break
            if (rr, cc) in grid and grid[(rr, cc)] != ch:
                issues.append(f"collision:{ans}@{rr},{cc}")
                break
            grid[(rr, cc)] = ch
    return {"ok": not issues, "issues": issues, "entry_count": len(entries)}


def build_crossword_grid(candidates: Sequence[Dict[str, Any]], target_count: int = 5, rng: Optional[random.Random] = None) -> Dict[str, Any]:
    """Generate a connected, validated crossword grid from eligible words."""
    r = rng or random.Random()
    words = [w for w in _unique_by_headword_and_def(candidates) if _ALPHA_RE.match(w["headword_lower"]) and 3 <= len(w["headword_lower"]) <= 10]
    # Try multiple shuffled orderings to maximize valid intersections
    best_entries: List[Dict[str, Any]] = []
    for attempt in range(12):
        ordered = list(words)
        if attempt == 0:
            ordered.sort(key=lambda w: len(w["headword_lower"]), reverse=True)
        else:
            r.shuffle(ordered)
        if not ordered:
            break
        grid: Dict[Tuple[int, int], str] = {}
        placed: List[Dict[str, Any]] = []
        first = ordered[0]
        fword = first["headword_lower"].upper()
        for i, ch in enumerate(fword):
            grid[(0, i)] = ch
        placed.append({"word": first, "answer": fword, "row": 0, "col": 0, "direction": "across"})

        for cand in ordered[1:]:
            if len(placed) >= target_count:
                break
            aword = cand["headword_lower"].upper()
            best_spot: Optional[Tuple[int, int, str, int]] = None
            for existing in placed:
                ew = existing["answer"]
                er, ec, ed = existing["row"], existing["col"], existing["direction"]
                new_dir = "down" if ed == "across" else "across"
                for ei, ech in enumerate(ew):
                    for ai, ach in enumerate(aword):
                        if ech != ach:
                            continue
                        if new_dir == "down":
                            sr = er - ai
                            sc = ec + ei
                        else:
                            sr = er + ei
                            sc = ec - ai
                        ok, hits = _can_place(grid, aword, sr, sc, new_dir)
                        if ok and hits >= 1:
                            if best_spot is None or hits > best_spot[3]:
                                best_spot = (sr, sc, new_dir, hits)
            if best_spot:
                sr, sc, new_dir, _ = best_spot
                dr, dc = (0, 1) if new_dir == "across" else (1, 0)
                for i, ch in enumerate(aword):
                    grid[(sr + dr * i, sc + dc * i)] = ch
                placed.append({"word": cand, "answer": aword, "row": sr, "col": sc, "direction": new_dir})
        if len(placed) > len(best_entries):
            best_entries = placed
        if len(best_entries) >= target_count:
            break

    # Controlled fallback: pair two words sharing a common letter if random pool missed
    if len(best_entries) < 2:
        fb = [w for w in load_word_bank_fallback() if _ALPHA_RE.match(w["headword_lower"]) and 3 <= len(w["headword_lower"]) <= 7]
        if len(fb) >= 2:
            return build_crossword_grid(fb, target_count=min(target_count, 4), rng=random.Random(42))

    min_r = min(e["row"] for e in best_entries)
    min_c = min(e["col"] for e in best_entries)
    max_r = max(e["row"] + (len(e["answer"]) - 1 if e["direction"] == "down" else 0) for e in best_entries)
    max_c = max(e["col"] + (len(e["answer"]) - 1 if e["direction"] == "across" else 0) for e in best_entries)
    rows = max_r - min_r + 1
    cols = max_c - min_c + 1

    # Number clues top-to-bottom, left-to-right
    normalized = []
    for e in best_entries:
        normalized.append({
            "word_id": e["word"]["id"],
            "answer": e["answer"],
            "clue": _definition_for_game(e["word"]),
            "part_of_speech": e["word"].get("part_of_speech"),
            "length": len(e["answer"]),
            "row": e["row"] - min_r,
            "col": e["col"] - min_c,
            "direction": e["direction"],
            "hint_letter": e["answer"][0],
        })
    normalized.sort(key=lambda x: (x["row"], x["col"], 0 if x["direction"] == "across" else 1))
    coord_num: Dict[Tuple[int, int], int] = {}
    nxt_num = 1
    entries = []
    for item in normalized:
        coord = (item["row"], item["col"])
        if coord not in coord_num:
            coord_num[coord] = nxt_num
            nxt_num += 1
        entries.append({
            "item_id": f"cw_{coord_num[coord]}_{item['direction']}",
            "number": coord_num[coord],
            **item,
        })

    active_cells = sorted({
        f"{e['row'] + (i if e['direction'] == 'down' else 0)},{e['col'] + (i if e['direction'] == 'across' else 0)}"
        for e in entries for i in range(len(e["answer"]))
    })
    puzzle = {"rows": rows, "cols": cols, "entries": entries, "active_cells": active_cells}
    check = validate_crossword_puzzle(puzzle)
    puzzle["validation"] = check
    return puzzle


# ---------------------------------------------------------------------------
# Six game generators
# ---------------------------------------------------------------------------
def utc_instant(now: Optional[datetime] = None) -> datetime:
    """One explicit UTC instant: the current time, or `now` converted to UTC (a naive value is
    taken as UTC). Read once per request so everything derived from it agrees."""
    if now is None:
        return datetime.now(timezone.utc)
    if now.tzinfo is None:
        return now.replace(tzinfo=timezone.utc)
    return now.astimezone(timezone.utc)


def daily_window_utc(now: Optional[datetime] = None) -> Tuple[str, str]:
    """(daily_key_utc, reset_at_utc) for the UTC day containing `now`: the key is that day
    (YYYY-MM-DD) and the reset is the following 00:00:00Z. Both come from the same instant, so
    a request at the midnight boundary can never pair one day's key with the next day's reset."""
    t = utc_instant(now)
    day = t.date()
    reset = datetime(day.year, day.month, day.day, tzinfo=timezone.utc) + timedelta(days=1)
    return day.isoformat(), reset.strftime("%Y-%m-%dT%H:%M:%SZ")


def generate_game_payload(
    game_id: str,
    *,
    difficulty: str = "medium",
    raw_words: Optional[Sequence[Dict[str, Any]]] = None,
    progress_rows: Optional[Sequence[Dict[str, Any]]] = None,
    relaxed: bool = False,
    seed: Optional[int] = None,
    now: Optional[datetime] = None,
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Return `(client_payload, server_answer_key)` — answers NEVER leak in client payload.

    `now`: the request's UTC instant (Daily Treasure Hunt day); read once if not given."""
    if game_id not in GAME_REGISTRY:
        raise ValueError(f"unknown_game:{game_id}")
    diff = difficulty if difficulty in DIFFICULTIES else "medium"
    rng = random.Random(seed)
    spec = GAME_REGISTRY[game_id]
    distractor_pool = _unique_by_headword_and_def(
        [w for w in ([_normalize_word(x) for x in (raw_words or [])] + load_word_bank_fallback()) if w is not None]
    )

    def _pick_pair_words(n: int) -> List[Dict[str, Any]]:
        primary = select_eligible_words(raw_words, difficulty=diff, count=n, progress_rows=progress_rows, rng=rng)
        chosen_list: List[Dict[str, Any]] = []
        for cand in primary:
            if len(chosen_list) >= n:
                break
            if any(_words_collide_as_synonyms(cand, ex) for ex in chosen_list):
                continue
            chosen_list.append(cand)
        if len(chosen_list) < n:
            seen_ids = {w["id"] for w in chosen_list}
            extras = select_eligible_words(raw_words, difficulty=diff, count=max(n * 3, 18), progress_rows=progress_rows, rng=rng)
            for cand in extras:
                if len(chosen_list) >= n:
                    break
                if cand["id"] in seen_ids:
                    continue
                if any(_words_collide_as_synonyms(cand, ex) for ex in chosen_list):
                    continue
                chosen_list.append(cand)
                seen_ids.add(cand["id"])
        return chosen_list

    if game_id == "match_cards":
        n = spec["config"]["pairs_by_difficulty"][diff]
        chosen = _pick_pair_words(n)
        word_cards = [{"card_id": f"w_{w['id']}", "pair_id": w["id"], "text": w["headword"], "kind": "word"} for w in chosen]
        def_cards = []
        answer_key: Dict[str, Any] = {"items": {}}
        used_clues = set()
        for w in chosen:
            # a clue must be unique within the session: another listed synonym, or skip the word
            options = [f"Synonym of: {x}" for x in w["synonyms"]] if diff == "hard" and w["synonyms"] else []
            options.append(_definition_for_game(w))
            options += [f"Synonym of: {x}" for x in w["synonyms"]]
            clue = next((c for c in options if c and c.lower() not in used_clues), None)
            if clue is None:
                continue
            used_clues.add(clue.lower())
            use_syn = clue.startswith("Synonym of:")
            def_cards.append({"card_id": f"d_{w['id']}", "pair_id": w["id"], "text": clue, "kind": "synonym" if use_syn else "definition"})
            answer_key["items"][w["id"]] = {"word_id": w["id"], "headword": w["headword"], "match_pair_id": w["id"], "synonyms": list(w["synonyms"])}
        rng.shuffle(word_cards)
        rng.shuffle(def_cards)
        word_cards = [c for c in word_cards if c["pair_id"] in answer_key["items"]]
        return (
            {"total_items": len(answer_key["items"]), "words": word_cards, "definitions": def_cards,
             "match_mode": "synonym" if diff == "hard" else "definition"},
            answer_key,
        )

    if game_id == "memory_cards":
        n = spec["config"]["pairs_by_difficulty"][diff]
        chosen = _pick_pair_words(n)
        deck: List[Dict[str, Any]] = []
        answer_key = {"items": {}}
        used_meanings = set()
        for w in chosen:
            # the meaning shown for a pair must be unique in the session: another listed
            # synonym ("Synonym of: X"), else the word is left out of this game
            meaning = next((c for c in [_definition_for_game(w)] + [f"Synonym of: {x}" for x in w["synonyms"]]
                            if c and c.lower() not in used_meanings), None)
            if meaning is None:
                continue
            used_meanings.add(meaning.lower())
            deck.append({"card_id": f"mw_{w['id']}", "pair_id": w["id"], "text": w["headword"], "kind": "word"})
            deck.append({"card_id": f"md_{w['id']}", "pair_id": w["id"], "text": meaning, "kind": "definition"})
            answer_key["items"][w["id"]] = {"word_id": w["id"], "headword": w["headword"], "card_ids": [f"mw_{w['id']}", f"md_{w['id']}"], "synonyms": list(w["synonyms"])}
        rng.shuffle(deck)
        cols = 4 if n >= 6 else 4
        return ({"total_items": len(answer_key["items"]), "grid_cols": cols, "max_open_cards": 2, "cards": deck}, answer_key)

    if game_id == "speed_blitz":
        n = spec["config"]["questions_by_difficulty"][diff]
        secs = None if relaxed else spec["config"]["seconds_per_question"][diff]
        chosen = select_eligible_words(raw_words, difficulty=diff, count=n, progress_rows=progress_rows, rng=rng)
        questions = []
        answer_key = {"items": {}}
        for idx, w in enumerate(chosen):
            item_id = f"sb_{idx}_{w['id']}"
            distractors = _pick_distractors(w, distractor_pool, 3, rng)
            if len(distractors) < 3:
                continue
            correct_text = _definition_for_game(w)
            options = [correct_text] + distractors
            rng.shuffle(options)
            correct_index = options.index(correct_text)
            questions.append({
                "item_id": item_id,
                "word_id": w["id"],
                "headword": w["headword"],
                "part_of_speech": w["part_of_speech"],
                "prompt": f"Choose the meaning of '{w['headword']}'",
                "options": options,
                "time_limit_s": secs,
            })
            answer_key["items"][item_id] = {
                "word_id": w["id"],
                "headword": w["headword"],
                "correct_index": correct_index,
                "correct_text": correct_text,
            }
        return ({"total_items": len(questions), "relaxed": bool(relaxed), "seconds_per_question": secs, "questions": questions}, answer_key)

    if game_id == "word_builder":
        n = spec["config"]["words_by_difficulty"][diff]
        lo, hi = spec["config"]["length_range"][diff]
        chosen = select_eligible_words(raw_words, difficulty=diff, count=n, progress_rows=progress_rows, require_alpha_only=True, min_len=lo, max_len=hi, rng=rng)
        items = []
        answer_key = {"items": {}}
        for idx, w in enumerate(chosen):
            item_id = f"wb_{idx}_{w['id']}"
            target = w["headword_lower"].upper()
            letters = list(target)
            # Ensure shuffled order differs from target when length > 1
            for _ in range(6):
                rng.shuffle(letters)
                if "".join(letters) != target or len(set(letters)) <= 1:
                    break
            tiles = [{"tile_id": f"{item_id}_t{i}", "letter": ch} for i, ch in enumerate(letters)]
            items.append({
                "item_id": item_id,
                "word_id": w["id"],
                "clue": _mask_word_in_text(w["definition"], w["headword"]),
                "part_of_speech": w["part_of_speech"],
                "length": len(target),
                "tiles": tiles,
            })
            answer_key["items"][item_id] = {
                "word_id": w["id"],
                "headword": w["headword"],
                "answer": target,
                "hint": f"Starts with '{target[0]}' and has {len(target)} letters.",
            }
        return ({"total_items": len(items), "items": items}, answer_key)

    if game_id == "crossword":
        n = spec["config"]["words_by_difficulty"][diff]
        pool = select_eligible_words(raw_words, difficulty=diff, count=max(n * 4, 24), progress_rows=progress_rows, require_alpha_only=True, min_len=3, max_len=10, rng=rng)
        puzzle = build_crossword_grid(pool, target_count=n, rng=rng)
        client_entries = [
            {k: v for k, v in e.items() if k not in ("answer", "hint_letter")}
            for e in puzzle["entries"]
        ]
        answer_key = {
            "items": {
                e["item_id"]: {
                    "word_id": e["word_id"],
                    "headword": e["answer"].lower(),
                    "answer": e["answer"],
                    "hint": f"Starts with '{e['hint_letter']}' ({e['length']} letters).",
                }
                for e in puzzle["entries"]
            }
        }
        return (
            {
                "total_items": len(client_entries),
                "rows": puzzle["rows"],
                "cols": puzzle["cols"],
                "active_cells": puzzle["active_cells"],
                "entries": client_entries,
                "grid_valid": puzzle["validation"]["ok"],
            },
            answer_key,
        )

    if game_id == "rapid_fire":
        n = spec["config"]["questions_by_difficulty"][diff]
        sec = spec["config"]["seconds_per_question"][diff]
        chosen = select_eligible_words(raw_words, difficulty=diff, count=n, progress_rows=progress_rows, rng=rng)
        rounds = []
        answer_key = {"items": {}}
        used_prompts: set = set()
        for idx, w in enumerate(chosen):
            item_id = f"rf_{idx}_{w['id']}"
            mode = ["meaning_to_word", "synonym_antonym", "contextual_mcq"][idx % 3]
            if mode == "synonym_antonym" and w["synonyms"]:
                prompt = f"Which word is closest in meaning to \"{w['synonyms'][0]}\"?"
            elif mode == "contextual_mcq" and w.get("example"):
                prompt = _mask_word_in_text(w["example"], w["headword"])
            else:
                mode = "meaning_to_word"
                prompt = _definition_for_game(w)
            if not prompt or prompt.lower() in used_prompts:
                mode = "meaning_to_word"
                prompt = _definition_for_game(w)
            if not prompt or prompt.lower() in used_prompts:
                continue
            used_prompts.add(prompt.lower())
            # Pick 3 distinct distractor headwords that don't collide as synonyms or leak into prompt
            w_pos = _norm_pos(w.get("part_of_speech"))
            same_pos_heads = []
            other_heads = []
            for d in distractor_pool:
                if d["headword_lower"] == w["headword_lower"]:
                    continue
                if _words_collide_as_synonyms(w, d):
                    continue
                if mode != "contextual_mcq" and _clue_contains_word(prompt, d["headword"]):
                    continue
                if w_pos and _norm_pos(d.get("part_of_speech")) == w_pos:
                    same_pos_heads.append(d["headword"])
                else:
                    other_heads.append(d["headword"])
            rng.shuffle(same_pos_heads)
            rng.shuffle(other_heads)
            merged_heads = (same_pos_heads + other_heads) if mode in ("contextual_mcq", "meaning_to_word") else (same_pos_heads + other_heads)
            if len(merged_heads) < 3:
                continue
            options = [w["headword"]] + merged_heads[:3]
            rng.shuffle(options)
            correct_index = options.index(w["headword"])
            syns = _syn_set(w)
            rounds.append({
                "item_id": item_id,
                "word_id": w["id"],
                "mode": mode,
                "prompt": prompt,
                "options": options,
                "seconds_limit": None if relaxed else sec,
                "synset": sorted(syns) if mode == "synonym_antonym" else None,
            })
            answer_key["items"][item_id] = {
                "word_id": w["id"],
                "headword": w["headword"],
                "correct_index": correct_index,
                "correct_text": w["headword"],
            }
        return ({"total_items": len(rounds), "relaxed": bool(relaxed), "seconds_per_question": None if relaxed else sec, "rounds": rounds}, answer_key)

    if game_id == "guess_the_image":
        n = spec["config"]["questions_by_difficulty"][diff]
        cat_by_hw = load_guess_image_catalogue()
        source_pool = (
            [w for w in (_normalize_word(x) for x in raw_words) if w is not None]
            if raw_words is not None
            else load_word_bank_fallback()
        )
        catalogued_pool = [w for w in source_pool if w["headword_lower"] in cat_by_hw]
        # Prioritise verified catalogued visual words so learners get genuine image-based gameplay;
        # fall back to remaining eligible words (marked unavailable_fallback) if fewer exist.
        if len(catalogued_pool) >= n:
            preferred = set(DIFFICULTY_CEFR.get(diff, ()))
            band = [w for w in catalogued_pool if w.get("cefr") in preferred]
            rest = [w for w in catalogued_pool if w.get("cefr") not in preferred]
            rng.shuffle(band)
            rng.shuffle(rest)
            chosen = (band + rest)[:n]
        else:
            chosen = select_eligible_words(raw_words, difficulty=diff, count=n, progress_rows=progress_rows, rng=rng)
        cards = []
        answer_key = {"items": {}}
        for idx, w in enumerate(chosen):
            item_id = f"gi_{idx}_{w['id']}"
            clue = _definition_for_game(w)
            w_pos = _norm_pos(w.get("part_of_speech"))
            same_pos_heads = []
            other_heads = []
            for d in distractor_pool:
                if d["headword_lower"] == w["headword_lower"]:
                    continue
                if _words_collide_as_synonyms(w, d):
                    continue
                if _clue_contains_word(clue, d["headword"]):
                    continue
                if w_pos and _norm_pos(d.get("part_of_speech")) == w_pos:
                    same_pos_heads.append(d["headword"])
                else:
                    other_heads.append(d["headword"])
            rng.shuffle(same_pos_heads)
            rng.shuffle(other_heads)
            merged_heads = same_pos_heads + other_heads
            if len(merged_heads) < 3:
                continue
            options = [w["headword"]] + merged_heads[:3]
            rng.shuffle(options)
            correct_index = options.index(w["headword"])
            cat_entry = cat_by_hw.get(w["headword_lower"])
            img_url = w.get("image_url") if isinstance(w, dict) else None
            has_local_asset = bool(cat_entry and cat_entry.get("asset_id"))
            has_remote_image = bool(img_url and str(img_url).startswith("https://"))
            has_verified_image = has_local_asset or has_remote_image
            cards.append({
                "item_id": item_id,
                "word_id": w["id"],
                "image_asset_id": cat_entry["asset_id"] if has_local_asset else None,
                "image_url": img_url if (has_remote_image and not has_local_asset) else None,
                "image_status": "verified_asset" if has_verified_image else "unavailable_fallback",
                "image_attribution": cat_entry.get("attribution") if has_local_asset else None,
                "image_licence": cat_entry.get("licence") if has_local_asset else None,
                "visual_cue_icon": "book-open-page-variant-outline",
                "contextual_clue": clue,
                "part_of_speech": w.get("part_of_speech") or "",
                "options": options,
                "hint": f"Starts with '{w['headword'][0].upper()}' ({len(w['headword'])} letters).",
            })
            answer_key["items"][item_id] = {
                "word_id": w["id"],
                "headword": w["headword"],
                "correct_index": correct_index,
                "correct_text": f"{w['headword']} — {clue or w['definition']}",
            }
        return (
            {
                "total_items": len(cards),
                "image_fallback_mode": "verified_asset_with_clue_fallback",
                "cards": cards,
            },
            answer_key,
        )

    if game_id == "daily_treasure_hunt":
        n = spec["config"]["words_by_difficulty"][diff]
        now_utc = utc_instant(now)                # one instant: key, reset and due words agree
        day_key, reset_at_utc = daily_window_utc(now_utc)
        daily_seed = seed if seed is not None else int(day_key.replace("-", ""))
        daily_rng = random.Random(daily_seed)
        chosen = select_eligible_words(raw_words, difficulty=diff, count=n, progress_rows=progress_rows, rng=daily_rng,
                                       now=now_utc)
        treasures = []
        answer_key = {"items": {}}
        for idx, w in enumerate(chosen):
            hw = w["headword"]
            item_id = f"th_{day_key}_{idx}_{w['id']}"
            syn_hint = f"Synonym: {w['synonyms'][0]}" if w["synonyms"] else f"Starts with '{hw[0].upper()}'"
            ex_hint = _mask_word_in_text(w["example"], hw) if w.get("example") else f"Length: {len(hw)} letters"
            treasures.append({
                "item_id": item_id,
                "word_id": w["id"],
                "clue": _definition_for_game(w),
                "letter_count": len(re.sub(r"[^A-Za-z]", "", hw)),
                "hints": [
                    f"Part of speech: {w.get('part_of_speech') or 'vocabulary word'} · {len(hw)} letters",
                    syn_hint,
                    ex_hint,
                ],
            })
            answer_key["items"][item_id] = {
                "word_id": w["id"],
                "headword": hw,
                "answer": re.sub(r"[^A-Za-z]", "", hw).upper(),
            }
        return (
            {
                "total_items": len(treasures),
                "daily_key_utc": day_key,
                "reset_at_utc": reset_at_utc,
                "treasures": treasures,
            },
            answer_key,
        )

    # gravity_challenge
    n = spec["config"]["words_by_difficulty"][diff]
    lives = spec["config"]["lives_by_difficulty"][diff]
    fall_ms = spec["config"]["fall_duration_ms"][diff]
    chosen = select_eligible_words(raw_words, difficulty=diff, count=n, progress_rows=progress_rows, rng=rng)
    waves = []
    answer_key = {"items": {}}
    for idx, w in enumerate(chosen):
        item_id = f"gr_{idx}_{w['id']}"
        distractors = _pick_distractors(w, distractor_pool, 3, rng)
        if len(distractors) < 3:
            continue
        correct_text = _definition_for_game(w)
        options = [correct_text] + distractors
        rng.shuffle(options)
        correct_index = options.index(correct_text)
        # Gradual speed ramp per wave (bounded fair floor)
        wave_ms = max(4200, fall_ms - idx * 300)
        waves.append({
            "item_id": item_id,
            "word_id": w["id"],
            "headword": w["headword"],
            "options": options,
            "fall_duration_ms": wave_ms,
        })
        answer_key["items"][item_id] = {
            "word_id": w["id"],
            "headword": w["headword"],
            "correct_index": correct_index,
            "correct_text": correct_text,
        }
    return ({"total_items": len(waves), "lives": lives, "waves": waves}, answer_key)


def generate_validated_game_payload(
    game_id: str,
    *,
    difficulty: str = "medium",
    raw_words: Optional[Sequence[Dict[str, Any]]] = None,
    progress_rows: Optional[Sequence[Dict[str, Any]]] = None,
    relaxed: bool = False,
    seed: Optional[int] = None,
    now: Optional[datetime] = None,
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """`generate_game_payload` plus an educational-correctness gate: every pair/option the player
    will see is validated (stable pair identity, unique words/meanings, unambiguous MCQs). A game
    that fails validation is retried with different seeds, and is never published while invalid."""
    last: Dict[str, Any] = {"ok": False, "issues": ["not_generated"]}
    base = seed
    is_daily = game_id == "daily_treasure_hunt"
    # one UTC instant for the whole request: every retry and the payload's key/reset use it
    now_utc = utc_instant(now)
    for attempt in range(6):
        if is_daily:
            day_seed = base if base is not None else int(daily_window_utc(now_utc)[0].replace("-", ""))
            eff_seed = day_seed + attempt
        else:
            eff_seed = base if base is not None and attempt == 0 else random.Random().randrange(1 << 30)
        payload, key = generate_game_payload(
            game_id, difficulty=difficulty, raw_words=raw_words, progress_rows=progress_rows, relaxed=relaxed,
            seed=eff_seed, now=now_utc,
        )
        if int(payload.get("total_items") or 0) < 1:
            last = {"ok": False, "issues": ["no_items"]}
            continue
        check = validate_game_pairs(game_id, payload, key)
        if check["ok"]:
            return payload, key
        last = check
    raise ValueError(f"invalid_game_content:{game_id}:{','.join(last['issues'][:6])}")


# ---------------------------------------------------------------------------
# Authoritative Server-Side Session Engine & Personal Analytics
# ---------------------------------------------------------------------------
class GameStore:
    """Thread-safe in-memory session & stats store enforcing strict owner isolation."""

    def __init__(self) -> None:
        self._sessions: Dict[str, Dict[str, Any]] = {}
        self._answer_keys: Dict[str, Dict[str, Any]] = {}
        self._attempts: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
        self._session_rates: Dict[str, Deque[float]] = defaultdict(deque)
        self._attempt_rates: Dict[str, Deque[float]] = defaultdict(deque)

    def _allow(self, bucket: Dict[str, Deque[float]], user_id: str, limit: int, now_ts: Optional[float] = None) -> bool:
        now = now_ts if now_ts is not None else time.time()
        dq = bucket[user_id]
        while dq and now - dq[0] > 60.0:
            dq.popleft()
        if len(dq) >= limit:
            return False
        dq.append(now)
        return True

    def create_session(
        self,
        user_id: str,
        game_id: str,
        *,
        difficulty: Optional[str] = None,
        relaxed: bool = False,
        raw_words: Optional[Sequence[Dict[str, Any]]] = None,
        progress_rows: Optional[Sequence[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        if game_id not in GAME_REGISTRY:
            raise ValueError(f"invalid_game_id:{game_id}")
        if not self._allow(self._session_rates, user_id, MAX_SESSIONS_PER_MINUTE):
            raise RuntimeError("rate_limited")
        recent = self.list_sessions(user_id, limit=10)
        eff_diff = difficulty if difficulty in DIFFICULTIES else recommend_difficulty(recent)
        started = utc_instant()
        payload, key = generate_validated_game_payload(
            game_id, difficulty=eff_diff, raw_words=raw_words, progress_rows=progress_rows, relaxed=relaxed,
            now=started,
        )
        sid = f"gs_{uuid.uuid4().hex[:16]}"
        now = started.isoformat()
        session = {
            "id": sid,
            "user_id": user_id,
            "game_id": game_id,
            "difficulty": eff_diff,
            "relaxed": bool(relaxed),
            "status": "active",
            "total_items": int(payload.get("total_items") or 0),
            "attempted_count": 0,
            "correct_count": 0,
            "incorrect_count": 0,
            "hints_used": 0,
            "current_streak": 0,
            "best_streak": 0,
            "score": 0,
            "accuracy": 0.0,
            "avg_response_ms": 0,
            "duration_ms": 0,
            "completed_item_ids": [],
            "started_at": now,
            "updated_at": now,
            "completed_at": None,
            "payload": payload,
            "fsrs_mastery_modified": False,
            "xp_status": "deferred_owner_rpc_pending",
        }
        self._sessions[sid] = session
        self._answer_keys[sid] = key
        return self._public_session(session)

    @staticmethod
    def _public_session(s: Dict[str, Any]) -> Dict[str, Any]:
        return {k: v for k, v in s.items()}

    def get_session(self, user_id: str, session_id: str) -> Optional[Dict[str, Any]]:
        s = self._sessions.get(session_id)
        if not s or s["user_id"] != user_id:
            return None
        return self._public_session(s)

    def list_sessions(self, user_id: str, *, game_id: Optional[str] = None, limit: int = 25) -> List[Dict[str, Any]]:
        rows = [
            {k: v for k, v in s.items() if k != "payload"}
            for s in self._sessions.values()
            if s["user_id"] == user_id and (game_id is None or s["game_id"] == game_id)
        ]
        rows.sort(key=lambda x: x["started_at"], reverse=True)
        return rows[:limit]

    def submit_attempt(
        self,
        user_id: str,
        session_id: str,
        *,
        item_id: str,
        answer: Any,
        response_ms: int = 0,
    ) -> Dict[str, Any]:
        s = self._sessions.get(session_id)
        if not s or s["user_id"] != user_id:
            raise LookupError("session_not_found")
        if s["status"] != "active":
            raise ValueError(f"session_not_playable:{s['status']}")
        if not self._allow(self._attempt_rates, user_id, MAX_ATTEMPTS_PER_MINUTE):
            raise RuntimeError("rate_limited")

        key = self._answer_keys.get(session_id, {}).get("items", {})
        if item_id not in key:
            raise ValueError("invalid_item_id")
        if item_id in s["completed_item_ids"]:
            raise ValueError("duplicate_item_submission")

        meta = key[item_id]
        gid = s["game_id"]
        correct = False
        expected_display: Any = None

        if gid in ("match_cards", "memory_cards"):
            # answer is the partner pair_id
            correct = str(answer or "").strip() == str(meta["match_pair_id"] if gid == "match_cards" else item_id)
            expected_display = meta["headword"]
        elif gid in ("speed_blitz", "gravity_challenge", "rapid_fire", "guess_the_image"):
            if isinstance(answer, int) and not isinstance(answer, bool):
                correct = answer == int(meta["correct_index"])
            expected_display = meta["correct_text"]
        elif gid in ("word_builder", "crossword", "daily_treasure_hunt"):
            cleaned = re.sub(r"[^A-Za-z]", "", str(answer or "")).upper()
            correct = cleaned == str(meta["answer"]).upper()
            expected_display = meta["answer"]

        client_ms = max(0, min(int(response_ms or 0), 120_000))
        try:
            last_dt = datetime.fromisoformat(str(s.get("updated_at") or s.get("started_at")).replace("Z", "+00:00"))
            if last_dt.tzinfo is None:
                last_dt = last_dt.replace(tzinfo=timezone.utc)
            server_ms = max(0, int((datetime.now(timezone.utc) - last_dt).total_seconds() * 1000))
        except Exception:
            server_ms = 0
        resp_ms = min(max(client_ms, min(server_ms, 120_000)), 120_000) if int(s.get("attempted_count") or 0) > 0 else client_ms
        spec = GAME_REGISTRY[gid]["scoring"]
        mult = float(spec["difficulty_multiplier"][s["difficulty"]])

        if correct:
            s["correct_count"] += 1
            s["current_streak"] += 1
            s["best_streak"] = max(s["best_streak"], s["current_streak"])
            streak_b = int(spec.get("streak_bonus", 0)) * max(0, s["current_streak"] - 1)
            time_b = 0
            if not s["relaxed"] and resp_ms > 0:
                time_b = max(0, int(spec.get("time_bonus_max", 0) * max(0.0, 1.0 - resp_ms / 15000.0)))
            delta = int(round((spec["correct_base"] + streak_b + time_b) * mult))
            s["score"] += delta
            s["completed_item_ids"].append(item_id)
        else:
            s["incorrect_count"] += 1
            s["current_streak"] = 0
            delta = -int(spec.get("wrong_penalty", 0))
            s["score"] = max(0, s["score"] + delta)
            # Single-try games advance item; match/memory let user retry the pair
            if gid not in ("match_cards", "memory_cards"):
                s["completed_item_ids"].append(item_id)

        s["attempted_count"] += 1
        s["accuracy"] = round(100.0 * s["correct_count"] / max(1, s["attempted_count"]), 1)
        prev_total_ms = s["avg_response_ms"] * max(0, s["attempted_count"] - 1)
        s["avg_response_ms"] = int(round((prev_total_ms + resp_ms) / max(1, s["attempted_count"])))
        s["updated_at"] = _now_iso()

        attempt_rec = {
            "id": f"ga_{uuid.uuid4().hex[:14]}",
            "session_id": session_id,
            "user_id": user_id,
            "item_id": item_id,
            "word_id": meta["word_id"],
            "correct": correct,
            "score_delta": delta,
            "response_ms": resp_ms,
            "created_at": s["updated_at"],
        }
        self._attempts[session_id].append(attempt_rec)

        return {
            "correct": correct,
            "score_delta": delta,
            "expected": expected_display if (correct or gid not in ("match_cards", "memory_cards")) else None,
            "item_resolved": item_id in s["completed_item_ids"],
            "score": s["score"],
            "correct_count": s["correct_count"],
            "incorrect_count": s["incorrect_count"],
            "current_streak": s["current_streak"],
            "accuracy": s["accuracy"],
            "completed_item_ids": list(s["completed_item_ids"]),
            "fsrs_mastery_modified": False,
            "adaptive_event": {
                "event_type": "game_attempt_answered",
                "game_id": gid,
                "word_id": meta["word_id"],
                "correct": correct,
                "response_ms": resp_ms,
                "difficulty": s["difficulty"],
                "error_type": None if correct else "game_recall_miss",
            },
        }

    def use_hint(self, user_id: str, session_id: str, item_id: str) -> Dict[str, Any]:
        s = self._sessions.get(session_id)
        if not s or s["user_id"] != user_id:
            raise LookupError("session_not_found")
        if s["status"] != "active":
            raise ValueError(f"session_not_active:{s['status']}")
        key = self._answer_keys.get(session_id, {}).get("items", {})
        if item_id not in key:
            raise ValueError("invalid_item_id")
        meta = key[item_id]
        pen = int(GAME_REGISTRY[s["game_id"]]["scoring"].get("hint_penalty", 20))
        s["hints_used"] += 1
        s["score"] = max(0, s["score"] - pen)
        s["updated_at"] = _now_iso()
        hint_text = meta.get("hint") or f"Match with '{meta.get('headword', '')[:1]}…'"
        return {"item_id": item_id, "hint": hint_text, "hint_penalty": pen, "hints_used": s["hints_used"], "score": s["score"]}

    def update_state(self, user_id: str, session_id: str, action: str) -> Dict[str, Any]:
        s = self._sessions.get(session_id)
        if not s or s["user_id"] != user_id:
            raise LookupError("session_not_found")
        if s["status"] in ("completed", "abandoned"):
            raise ValueError(f"session_already_finished:{s['status']}")
        if action == "pause":
            s["status"] = "paused"
        elif action == "resume":
            s["status"] = "active"
        elif action == "abandon":
            s["status"] = "abandoned"
            s["completed_at"] = _now_iso()
        else:
            raise ValueError(f"invalid_action:{action}")
        s["updated_at"] = _now_iso()
        return self._public_session(s)

    def complete_session(self, user_id: str, session_id: str, duration_ms: Optional[int] = None) -> Dict[str, Any]:
        s = self._sessions.get(session_id)
        if not s or s["user_id"] != user_id:
            raise LookupError("session_not_found")
        if s["status"] == "completed":
            # Idempotent return of server-computed summary
            return self._summary(s)
        if s["status"] == "abandoned":
            raise ValueError("session_already_abandoned")
        s["status"] = "completed"
        s["completed_at"] = _now_iso()
        s["updated_at"] = s["completed_at"]
        start = datetime.fromisoformat(s["started_at"].replace("Z", "+00:00"))
        end = datetime.fromisoformat(s["completed_at"].replace("Z", "+00:00"))
        server_dur = max(0, int((end - start).total_seconds() * 1000))
        if isinstance(duration_ms, int) and not isinstance(duration_ms, bool) and duration_ms >= 0:
            # Never allow client to claim a smaller duration than elapsed server time to inflate time bonuses
            s["duration_ms"] = min(max(duration_ms, min(server_dur, 3_600_000)), 3_600_000)
        else:
            s["duration_ms"] = min(server_dur, 3_600_000)
        # Authoritative completion time bonus only when all items solved AND at least one correct answer
        if s["total_items"] > 0 and len(s["completed_item_ids"]) >= s["total_items"] and int(s.get("correct_count") or 0) > 0 and not s["relaxed"]:
            spec = GAME_REGISTRY[s["game_id"]]["scoring"]
            tb = max(0, int(spec.get("time_bonus_max", 0) * max(0.0, 1.0 - s["duration_ms"] / 180000.0)))
            s["score"] += tb
        return self._summary(s)

    def _summary(self, s: Dict[str, Any]) -> Dict[str, Any]:
        attempts = self._attempts.get(s["id"], [])
        missed = sorted({a["word_id"] for a in attempts if not a["correct"]})
        return {
            "session_id": s["id"],
            "game_id": s["game_id"],
            "game_name": GAME_REGISTRY[s["game_id"]]["name"],
            "difficulty": s["difficulty"],
            "status": s["status"],
            "score": s["score"],
            "total_items": s["total_items"],
            "resolved_items": len(s["completed_item_ids"]),
            "attempted_count": s["attempted_count"],
            "correct_count": s["correct_count"],
            "incorrect_count": s["incorrect_count"],
            "accuracy": s["accuracy"],
            "best_streak": s["best_streak"],
            "hints_used": s["hints_used"],
            "avg_response_ms": s["avg_response_ms"],
            "duration_ms": s["duration_ms"],
            "missed_word_ids": missed,
            "xp_awarded": 0,
            "xp_status": "deferred_owner_rpc_pending",
            "fsrs_mastery_modified": False,
            "fsrs_note": "Game performance builds practice signals; FSRS-6 alone schedules reviews and MASTERED promotion.",
            "completed_at": s["completed_at"],
        }

    def get_stats(self, user_id: str) -> Dict[str, Any]:
        all_s = self.list_sessions(user_id, limit=200)
        completed = [s for s in all_s if s["status"] == "completed"]
        by_game: Dict[str, Dict[str, Any]] = {}
        game_counts = Counter()
        for s in all_s:
            gid = s["game_id"]
            game_counts[gid] += 1
            entry = by_game.setdefault(gid, {"game_id": gid, "name": GAME_REGISTRY[gid]["name"], "played": 0, "completed": 0, "best_score": 0, "avg_accuracy": 0.0, "_accs": []})
            entry["played"] += 1
            if s["status"] == "completed":
                entry["completed"] += 1
                entry["best_score"] = max(entry["best_score"], int(s["score"] or 0))
                entry["_accs"].append(float(s["accuracy"] or 0.0))
        for entry in by_game.values():
            accs = entry.pop("_accs")
            entry["avg_accuracy"] = round(sum(accs) / len(accs), 1) if accs else 0.0

        recent_accs = [
            {"session_id": s["id"], "game_id": s["game_id"], "accuracy": s["accuracy"], "score": s["score"], "completed_at": s["completed_at"]}
            for s in completed[:10]
        ]
        favourite = game_counts.most_common(1)[0][0] if game_counts else None
        weak_areas = [
            {"game_id": gid, "name": e["name"], "avg_accuracy": e["avg_accuracy"]}
            for gid, e in by_game.items()
            if e["completed"] > 0 and e["avg_accuracy"] < 70.0
        ]
        avg_acc_overall = round(sum(float(s["accuracy"] or 0.0) for s in completed) / len(completed), 1) if completed else 0.0
        active = [s for s in all_s if s.get("status") in ("active", "paused")]
        abandoned = [s for s in all_s if s.get("status") == "abandoned"]
        total_attempts = sum(int(s.get("attempted_count") or 0) for s in completed)
        from datetime import timedelta as _td
        done_days = set()
        for s in completed:
            ca = s.get("completed_at")
            if isinstance(ca, str):
                try:
                    dt = datetime.fromisoformat(ca.replace("Z", "+00:00"))
                    done_days.add(dt.date())
                except ValueError:
                    pass
        today_d = datetime.now(timezone.utc).date()
        streak_days = 0
        cursor = today_d if today_d in done_days else (today_d - _td(days=1))
        while cursor in done_days:
            streak_days += 1
            cursor = cursor - _td(days=1)
        return {
            "total_sessions": len(all_s),
            "completed_sessions": len(completed),
            # "Completed" counts genuinely finished sessions only; active/paused and abandoned are separate.
            "active_sessions": len(active),
            "abandoned_sessions": len(abandoned),
            "total_correct": sum(int(s.get("correct_count") or 0) for s in completed),
            "avg_accuracy": avg_acc_overall,
            "question_accuracy": round(100.0 * sum(int(s.get("correct_count") or 0) for s in completed) / max(1, total_attempts), 1) if completed else 0.0,
            "answered_questions": total_attempts,
            "current_streak_days": streak_days,
            "best_score": max((int(s["score"] or 0) for s in completed), default=0),
            "favourite_game_id": favourite,
            "per_game": list(by_game.values()),
            "accuracy_trend": recent_accs,
            "areas_needing_improvement": weak_areas,
            "recommended_difficulty": recommend_difficulty(completed),
            "xp_status": "deferred_owner_rpc_pending",
            "fsrs_mastery_modified": False,
        }

    def get_hub(self, user_id: str) -> Dict[str, Any]:
        today_d = utc_instant().date()                # one read: featured, challenge and "done today" agree
        today_ordinal = today_d.toordinal()
        keys = list(GAME_REGISTRY.keys())
        featured_id = keys[today_ordinal % len(keys)]
        challenge_id = keys[(today_ordinal + 2) % len(keys)]
        stats = self.get_stats(user_id)
        all_s = self.list_sessions(user_id, limit=200)
        recent = all_s[:8]
        today_str = today_d.isoformat()
        challenge_done = any(
            s["game_id"] == challenge_id
            and s["status"] == "completed"
            and float(s.get("accuracy") or 0.0) >= 75.0
            and str(s.get("completed_at") or "").startswith(today_str)
            for s in all_s
        )
        return {
            "featured_game": GAME_REGISTRY[featured_id],
            "daily_challenge": {
                "date": today_str,
                "game_id": challenge_id,
                "game_name": GAME_REGISTRY[challenge_id]["name"],
                "difficulty": stats["recommended_difficulty"],
                "target": "Complete 1 session with 75%+ accuracy",
                "completed": challenge_done,
            },
            "categories": list(GAME_CATEGORIES),
            "games": list(GAME_REGISTRY.values()),
            "recent_sessions": recent,
            "stats": stats,
            "future_backlog": FUTURE_GAME_BACKLOG,
        }


game_store = GameStore()
