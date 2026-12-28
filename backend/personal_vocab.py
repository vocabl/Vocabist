"""Personal Vocabulary Ecosystem — pure domain logic + persistent repository.

Integrates with existing Vocabist architecture:
  - Canonical Word DNA (`public.words`): read-only reference via `word_id`. Personal
    notes/meanings/examples/mnemonics NEVER overwrite shared Word DNA.
  - FSRS-6 (`progress` rows): sole authority for review scheduling and `MASTERED`.
    Saving, tagging, organising, or importing words NEVER alters FSRS state.
  - Adaptive Intelligence: consumes weakness & confusion pairs without duplicating them.
  - Raman AI Companion: safely exposes fenced personal notes (marked untrusted user text).
  - Games Hub: validates collection words against per-game minimum counts & eligibility.
  - Persistence: `SupabasePersonalVocabRepository` (default, raises 503 on DB outages,
    no silent memory fallback) and explicit `InMemoryPersonalVocabRepository` test adapter
    (`PERSONAL_VOCAB_BACKEND=memory`).
"""
from __future__ import annotations

import csv
import io
import logging
import os
import re
import secrets
import unicodedata
import uuid
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Sequence, Tuple

log = logging.getLogger("vocabist.personal_vocab")

ALLOWED_SOURCES = frozenset(
    {"canonical_save", "manual", "raman", "game", "discovery", "import_text", "import_csv"}
)
ALLOWED_COLLECTION_KINDS = frozenset({"collection", "list"})
MAX_IMPORT_BYTES = 64 * 1024
MAX_IMPORT_ITEMS = 200
CSV_EXPORT_HEADERS = ("headword", "meaning", "notes", "example", "mnemonic", "tags", "collections", "source")

GAME_MIN_WORDS: Dict[str, int] = {
    "match_cards": 4,
    "memory_cards": 4,
    "speed_blitz": 4,
    "word_builder": 3,
    "crossword": 3,
    "gravity_challenge": 4,
}

SMART_FOLDER_DEFS: List[Dict[str, str]] = [
    {"id": "recently_added", "name": "Recently Added", "icon": "clock-outline", "description": "Words saved in the last 14 days."},
    {"id": "needs_revision", "name": "Needs Revision", "icon": "refresh", "description": "Due according to FSRS-6 scheduling."},
    {"id": "frequently_incorrect", "name": "Frequently Incorrect", "icon": "alert-circle-outline", "description": "Words flagged by Adaptive Intelligence."},
    {"id": "favourites", "name": "Favourites", "icon": "star-outline", "description": "Words you starred for quick access."},
    {"id": "not_yet_studied", "name": "Not Yet Studied", "icon": "book-open-outline", "description": "Saved words with no FSRS study history yet."},
    {"id": "recently_mastered", "name": "Recently Mastered", "icon": "check-decagram-outline", "description": "Authoritatively marked MASTERED by FSRS-6."},
    {"id": "exam_vocabulary", "name": "Exam Vocabulary", "icon": "school-outline", "description": "Saved words linked to examination syllabi."},
]


class PersonalVocabPersistenceError(RuntimeError):
    """Raised when the durable personal vocabulary store is unavailable or fails."""


def _now_dt() -> datetime:
    return datetime.now(timezone.utc)


def _now_iso() -> str:
    return _now_dt().isoformat()


def _parse_iso(value: Any) -> Optional[datetime]:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        dt = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def normalize_key(text: str) -> str:
    """NFKC-normalize, trim, collapse whitespace, and lowercase for safe deduplication."""
    s = unicodedata.normalize("NFKC", str(text or "")).strip()
    s = re.sub(r"\s+", " ", s).lower()
    return s[:120]


def sanitize_csv_cell(value: Any) -> str:
    """Neutralize CSV formula injection (CWE-1236) for spreadsheet exports."""
    s = "" if value is None else str(value)
    if s and s[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + s
    return s


def sanitize_note_for_prompt(note: Optional[str], max_len: int = 400) -> str:
    """Strip control chars and truncate learner notes before passing to Raman."""
    if not note:
        return ""
    cleaned = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", " ", str(note))
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned[:max_len]


def _clean_text(value: Any, max_len: int) -> Optional[str]:
    if value is None:
        return None
    s = unicodedata.normalize("NFKC", str(value)).strip()
    if not s:
        return None
    return s[:max_len]


def classify_fsrs_status(progress_row: Optional[Dict[str, Any]], now: Optional[datetime] = None) -> str:
    """Derive learning status strictly from authoritative FSRS progress row."""
    if not progress_row:
        return "not_started"
    raw_status = str(progress_row.get("status") or "").strip().upper()
    if raw_status == "MASTERED":
        return "mastered"
    ref_now = now or _now_dt()
    next_rev = _parse_iso(progress_row.get("next_review_at"))
    if next_rev is not None and next_rev <= ref_now:
        return "due"
    if raw_status == "RELEARNING":
        return "relearning"
    if raw_status == "RECALLING":
        return "recalling"
    if raw_status in ("LEARNING", "NEW") or int(progress_row.get("times_seen") or 0) > 0:
        return "learning"
    return "not_started"


def extract_text_candidates(raw_text: str, max_items: int = MAX_IMPORT_ITEMS) -> Tuple[List[Dict[str, Any]], int]:
    """Extract candidate words/phrases from pasted lists or paragraphs."""
    encoded = (raw_text or "").encode("utf-8", errors="ignore")
    if len(encoded) > MAX_IMPORT_BYTES:
        raise ValueError(f"Import text exceeds {MAX_IMPORT_BYTES // 1024} KB limit")

    raw_text = unicodedata.normalize("NFKC", raw_text or "")
    lines = [ln.strip() for ln in re.split(r"[\r\n,;]+", raw_text) if ln.strip()]
    seen: set[str] = set()
    candidates: List[Dict[str, Any]] = []
    invalid_count = 0

    # If the user pasted a single prose paragraph, tokenize words >= 4 letters.
    tokens: List[str]
    if len(lines) == 1 and len(lines[0].split()) > 6:
        tokens = re.findall(r"[A-Za-z][A-Za-z'\-]{3,}", lines[0])
    else:
        tokens = lines

    stop_words = {
        "the", "and", "that", "with", "from", "this", "have", "will", "your",
        "they", "were", "been", "their", "what", "when", "where", "which", "about",
        "there", "would", "could", "should", "into", "more", "some", "than", "then",
    }

    for tok in tokens:
        cleaned = tok.strip(" \t.,;:!?\"'()[]{}")
        if not cleaned or not re.search(r"[A-Za-z]", cleaned):
            invalid_count += 1
            continue
        if len(cleaned) > 80 or len(cleaned.split()) > 5:
            invalid_count += 1
            continue
        norm = normalize_key(cleaned)
        if not norm or norm in stop_words or norm in seen:
            continue
        seen.add(norm)
        candidates.append({
            "headword": cleaned,
            "normalized_key": norm,
            "personal_meaning": None,
            "personal_notes": None,
            "personal_example": None,
            "mnemonic": None,
            "tags": [],
        })
        if len(candidates) >= max_items:
            break
    return candidates, invalid_count


def parse_csv_import(raw_csv: str, max_rows: int = MAX_IMPORT_ITEMS) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Parse and validate CSV imports safely. Returns (valid_rows, invalid_rows)."""
    encoded = (raw_csv or "").encode("utf-8", errors="ignore")
    if len(encoded) > MAX_IMPORT_BYTES:
        raise ValueError(f"CSV file exceeds {MAX_IMPORT_BYTES // 1024} KB limit")

    reader = csv.DictReader(io.StringIO(raw_csv.lstrip("\ufeff")))
    if not reader.fieldnames:
        raise ValueError("CSV must include a header row with a 'word' or 'headword' column")

    norm_headers = {str(h).strip().lower(): h for h in reader.fieldnames if h}
    word_col = norm_headers.get("headword") or norm_headers.get("word")
    if not word_col:
        raise ValueError("CSV header must include 'word' or 'headword'")

    valid: List[Dict[str, Any]] = []
    invalid: List[Dict[str, Any]] = []
    seen_in_file: set[str] = set()

    for line_no, row in enumerate(reader, start=2):
        if len(valid) + len(invalid) >= max_rows:
            break
        raw_word = (row.get(word_col) or "").strip()
        if not raw_word or not re.search(r"[A-Za-z]", raw_word) or len(raw_word) > 120:
            invalid.append({"line": line_no, "value": raw_word[:60], "reason": "invalid_or_empty_word"})
            continue
        norm = normalize_key(raw_word)
        if norm in seen_in_file:
            invalid.append({"line": line_no, "value": raw_word[:60], "reason": "duplicate_in_file"})
            continue
        seen_in_file.add(norm)
        raw_tags = row.get(norm_headers.get("tags", "")) or ""
        tags = [t.strip()[:40] for t in re.split(r"[|;,]", raw_tags) if t.strip()][:8]
        valid.append({
            "headword": raw_word[:120],
            "normalized_key": norm,
            "personal_meaning": _clean_text(row.get(norm_headers.get("meaning", "")) or row.get(norm_headers.get("definition", "")), 1000),
            "personal_notes": _clean_text(row.get(norm_headers.get("notes", "")), 2000),
            "personal_example": _clean_text(row.get(norm_headers.get("example", "")), 1000),
            "mnemonic": _clean_text(row.get(norm_headers.get("mnemonic", "")), 500),
            "tags": tags,
        })
    return valid, invalid


def export_csv(enriched_entries: Sequence[Dict[str, Any]]) -> str:
    """Export personal vocabulary entries as RFC 4180 CSV with formula-injection protection."""
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(CSV_EXPORT_HEADERS)
    for e in enriched_entries:
        tag_str = "|".join(t.get("name", "") for t in (e.get("tags") or []) if t.get("name"))
        col_str = "|".join(c.get("name", "") for c in (e.get("collections") or []) if c.get("name"))
        writer.writerow([
            sanitize_csv_cell(e.get("headword", "")),
            sanitize_csv_cell(e.get("personal_meaning") or (e.get("canonical") or {}).get("simple_definition") or ""),
            sanitize_csv_cell(e.get("personal_notes") or ""),
            sanitize_csv_cell(e.get("personal_example") or ""),
            sanitize_csv_cell(e.get("mnemonic") or ""),
            sanitize_csv_cell(tag_str),
            sanitize_csv_cell(col_str),
            sanitize_csv_cell(e.get("source") or "manual"),
        ])
    return buf.getvalue()


def enrich_entry(
    entry: Dict[str, Any],
    *,
    canonical_by_id: Dict[str, Dict[str, Any]],
    progress_by_word: Dict[str, Dict[str, Any]],
    tags_by_entry: Dict[str, List[Dict[str, Any]]],
    collections_by_entry: Dict[str, List[Dict[str, Any]]],
    weak_word_ids: set[str],
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    """Attach read-only canonical Word DNA, FSRS status, tags, and collections without mutating DNA."""
    wid = entry.get("word_id")
    canon = canonical_by_id.get(wid) if wid else None
    prog = progress_by_word.get(wid) if wid else None
    fsrs_status = classify_fsrs_status(prog, now=now)
    canonical_view = None
    if canon:
        canonical_view = {
            "id": canon.get("id"),
            "headword": canon.get("headword"),
            "simple_definition": canon.get("simple_definition") or canon.get("definition"),
            "ipa": canon.get("ipa") or canon.get("pronunciation_ipa"),
            "pronunciation": canon.get("pronunciation"),
            "part_of_speech": canon.get("part_of_speech"),
            "cefr": canon.get("cefr") or canon.get("difficulty"),
            "synonyms": canon.get("synonyms") or [],
            "antonyms": canon.get("antonyms") or [],
            "collocations": canon.get("collocations") or [],
            "example_sentences": canon.get("example_sentences") or [],
            "exam_tags": canon.get("exam_tags") or canon.get("exams") or [],
            "provenance": canon.get("provenance") or "vocabist_canonical",
        }
    return {
        "id": entry["id"],
        "word_id": wid,
        "headword": entry["headword"],
        "normalized_key": entry["normalized_key"],
        "source": entry.get("source") or "manual",
        "is_canonical": canonical_view is not None,
        "canonical": canonical_view,
        "personal_meaning": entry.get("personal_meaning"),
        "personal_notes": entry.get("personal_notes"),
        "personal_example": entry.get("personal_example"),
        "mnemonic": entry.get("mnemonic"),
        "is_favourite": bool(entry.get("is_favourite")),
        "is_archived": bool(entry.get("is_archived")),
        "last_accessed_at": entry.get("last_accessed_at"),
        "created_at": entry.get("created_at"),
        "updated_at": entry.get("updated_at"),
        "learning_status": fsrs_status,
        "is_weak": bool(wid and wid in weak_word_ids),
        "times_seen": int(prog.get("times_seen") or 0) if prog else 0,
        "next_review_at": prog.get("next_review_at") if prog else None,
        "tags": tags_by_entry.get(entry["id"], []),
        "collections": collections_by_entry.get(entry["id"], []),
    }


def build_smart_folders(
    enriched_entries: Sequence[Dict[str, Any]],
    *,
    now: Optional[datetime] = None,
) -> List[Dict[str, Any]]:
    ref_now = now or _now_dt()
    cutoff_14d = ref_now - timedelta(days=14)
    counts = {
        "recently_added": 0,
        "needs_revision": 0,
        "frequently_incorrect": 0,
        "favourites": 0,
        "not_yet_studied": 0,
        "recently_mastered": 0,
        "exam_vocabulary": 0,
    }
    for e in enriched_entries:
        if e.get("is_archived"):
            continue
        created = _parse_iso(e.get("created_at"))
        if created and created >= cutoff_14d:
            counts["recently_added"] += 1
        if e.get("learning_status") == "due":
            counts["needs_revision"] += 1
        if e.get("is_weak"):
            counts["frequently_incorrect"] += 1
        if e.get("is_favourite"):
            counts["favourites"] += 1
        if e.get("learning_status") == "not_started":
            counts["not_yet_studied"] += 1
        if e.get("learning_status") == "mastered":
            counts["recently_mastered"] += 1
        canon = e.get("canonical") or {}
        if canon.get("exam_tags"):
            counts["exam_vocabulary"] += 1
    return [{**d, "count": counts[d["id"]]} for d in SMART_FOLDER_DEFS]


def filter_by_smart_folder(
    enriched_entries: Sequence[Dict[str, Any]],
    folder_id: str,
    *,
    now: Optional[datetime] = None,
) -> List[Dict[str, Any]]:
    ref_now = now or _now_dt()
    cutoff_14d = ref_now - timedelta(days=14)
    out: List[Dict[str, Any]] = []
    for e in enriched_entries:
        if e.get("is_archived"):
            continue
        if folder_id == "recently_added":
            c = _parse_iso(e.get("created_at"))
            if c and c >= cutoff_14d:
                out.append(e)
        elif folder_id == "needs_revision" and e.get("learning_status") == "due":
            out.append(e)
        elif folder_id == "frequently_incorrect" and e.get("is_weak"):
            out.append(e)
        elif folder_id == "favourites" and e.get("is_favourite"):
            out.append(e)
        elif folder_id == "not_yet_studied" and e.get("learning_status") == "not_started":
            out.append(e)
        elif folder_id == "recently_mastered" and e.get("learning_status") == "mastered":
            out.append(e)
        elif folder_id == "exam_vocabulary" and (e.get("canonical") or {}).get("exam_tags"):
            out.append(e)
    return out


def build_overview_and_analytics(
    enriched_entries: Sequence[Dict[str, Any]],
    collections: Sequence[Dict[str, Any]],
    tags: Sequence[Dict[str, Any]],
    *,
    confusion_pairs: Sequence[Dict[str, Any]] = (),
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    ref_now = now or _now_dt()
    active_entries = [e for e in enriched_entries if not e.get("is_archived")]
    cutoff_7d = ref_now - timedelta(days=7)

    status_counts: Counter[str] = Counter()
    level_counts: Counter[str] = Counter()
    weekly_buckets: Counter[str] = Counter()
    added_recently = 0
    practised = 0
    reviewed = 0
    mastered = 0

    for e in active_entries:
        st = e.get("learning_status") or "not_started"
        status_counts[st] += 1
        if e.get("times_seen", 0) > 0:
            practised += 1
        if st in ("due", "recalling", "relearning", "mastered"):
            reviewed += 1
        if st == "mastered":
            mastered += 1
        lvl = (e.get("canonical") or {}).get("cefr") or "unclassified"
        level_counts[str(lvl).upper() if lvl != "unclassified" else "unclassified"] += 1
        c_dt = _parse_iso(e.get("created_at"))
        if c_dt:
            if c_dt >= cutoff_7d:
                added_recently += 1
            iso_yr, iso_wk, _ = c_dt.isocalendar()
            weekly_buckets[f"{iso_yr}-W{iso_wk:02d}"] += 1

    active_collections = [c for c in collections if not c.get("is_archived")]
    recent_accessed = sorted(
        [e for e in active_entries if e.get("last_accessed_at")],
        key=lambda x: str(x.get("last_accessed_at") or ""),
        reverse=True,
    )[:6]
    recent_collections = sorted(
        active_collections,
        key=lambda x: str(x.get("updated_at") or ""),
        reverse=True,
    )[:5]

    due_count = status_counts.get("due", 0)
    weak_count = sum(1 for e in active_entries if e.get("is_weak"))
    if due_count > 0:
        next_action = {"kind": "review_due", "label": f"Review {due_count} due word{'s' if due_count != 1 else ''}", "href": "/review"}
    elif weak_count > 0:
        next_action = {"kind": "practice_weak", "label": f"Practise {weak_count} difficult word{'s' if weak_count != 1 else ''}", "href": "/session?source=saved"}
    elif active_entries:
        next_action = {"kind": "play_game", "label": "Play a game with your saved words", "href": "/games"}
    else:
        next_action = {"kind": "discover", "label": "Save your first words from Discover", "href": "/(tabs)/discover"}

    return {
        "counts": {
            "saved_words": len(active_entries),
            "practised_words": practised,
            "reviewed_words": reviewed,
            "mastered_words": mastered,
            "needs_revision": due_count,
            "learning": status_counts.get("learning", 0) + status_counts.get("relearning", 0) + status_counts.get("recalling", 0),
            "not_yet_studied": status_counts.get("not_started", 0),
            "difficult_words": weak_count,
            "collections": len(active_collections),
            "tags": len(tags),
            "added_last_7_days": added_recently,
        },
        "fsrs_authoritative": True,
        "status_breakdown": dict(status_counts),
        "level_distribution": dict(level_counts),
        "weekly_growth": [{"week": wk, "count": cnt} for wk, cnt in sorted(weekly_buckets.items())[-8:]],
        "collection_distribution": [
            {"id": c["id"], "name": c["name"], "count": int(c.get("word_count") or 0), "mastered": int(c.get("mastered_count") or 0)}
            for c in active_collections[:10]
        ],
        "confusion_pairs_count": len(confusion_pairs),
        "recently_accessed": recent_accessed,
        "recently_updated_collections": recent_collections,
        "smart_folders": build_smart_folders(active_entries, now=ref_now),
        "suggested_next_action": next_action,
    }


def recommend_discoveries(
    enriched_entries: Sequence[Dict[str, Any]],
    published_words: Sequence[Dict[str, Any]],
    *,
    weak_word_ids: set[str] = frozenset(),
    exam_slugs: Sequence[str] = (),
    limit: int = 12,
) -> List[Dict[str, Any]]:
    """Recommend unsaved canonical Vocabist words using saved relations, exams, and learner gaps."""
    saved_ids = {e["word_id"] for e in enriched_entries if e.get("word_id")}
    saved_norms = {e["normalized_key"] for e in enriched_entries}
    related_targets: set[str] = set()
    preferred_levels: Counter[str] = Counter()

    for e in enriched_entries:
        canon = e.get("canonical") or {}
        if canon.get("cefr"):
            preferred_levels[str(canon["cefr"]).upper()] += 1
        for syn in (canon.get("synonyms") or []):
            if isinstance(syn, str):
                related_targets.add(normalize_key(syn))

    top_level = preferred_levels.most_common(1)[0][0] if preferred_levels else None
    exam_set = {str(s).lower() for s in exam_slugs if s}

    scored: List[Tuple[int, str, Dict[str, Any]]] = []
    for w in published_words:
        wid = str(w.get("id") or "")
        hw = str(w.get("headword") or "").strip()
        if not wid or not hw:
            continue
        norm = normalize_key(hw)
        if wid in saved_ids or norm in saved_norms:
            continue
        score = 0
        reason = "Recommended canonical vocabulary"
        if wid in weak_word_ids:
            score += 4
            reason = "Reinforces your adaptive weakness areas"
        if norm in related_targets:
            score += 3
            reason = "Related to words already in your library"
        w_exams = {str(x).lower() for x in (w.get("exam_tags") or w.get("exams") or [])}
        if exam_set and w_exams & exam_set:
            score += 2
            reason = "Matches your exam interests"
        if top_level and str(w.get("cefr") or w.get("difficulty") or "").upper() == top_level:
            score += 1
            if reason == "Recommended canonical vocabulary":
                reason = f"Matches your {top_level} vocabulary level"
        scored.append((score, hw.lower(), {
            "word_id": wid,
            "headword": hw,
            "simple_definition": w.get("simple_definition") or w.get("definition"),
            "part_of_speech": w.get("part_of_speech"),
            "cefr": w.get("cefr") or w.get("difficulty"),
            "reason": reason,
            "provenance": "vocabist_canonical",
            "is_saved": False,
        }))

    scored.sort(key=lambda t: (-t[0], t[1]))
    return [item for _, _, item in scored[: max(1, min(limit, 50))]]


def build_collection_game_words(
    entries: Sequence[Dict[str, Any]],
    canonical_by_id: Dict[str, Dict[str, Any]],
    game_id: str,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Filter collection entries to eligible canonical words and check game minimums."""
    min_needed = GAME_MIN_WORDS.get(game_id, 4)
    eligible: List[Dict[str, Any]] = []
    excluded = 0
    for e in entries:
        wid = e.get("word_id")
        w = canonical_by_id.get(wid) if wid else None
        if not w or not (w.get("simple_definition") or w.get("definition")):
            excluded += 1
            continue
        eligible.append(w)
    meta = {
        "game_id": game_id,
        "min_required": min_needed,
        "eligible_count": len(eligible),
        "excluded_count": excluded,
        "ready": len(eligible) >= min_needed,
    }
    return eligible, meta


# ---------------------------------------------------------------------------
# Repository Interface (Supabase default + explicit InMemory test adapter)
# ---------------------------------------------------------------------------


class BasePersonalVocabRepository:
    persistence_mode: str = "supabase"

    async def list_entries(self, uid: str) -> List[Dict[str, Any]]: raise NotImplementedError
    async def get_entry(self, uid: str, entry_id: str) -> Optional[Dict[str, Any]]: raise NotImplementedError
    async def find_entry_by_norm(self, uid: str, norm: str) -> Optional[Dict[str, Any]]: raise NotImplementedError
    async def create_entry(self, row: Dict[str, Any]) -> Dict[str, Any]: raise NotImplementedError
    async def update_entry(self, uid: str, entry_id: str, updates: Dict[str, Any]) -> Optional[Dict[str, Any]]: raise NotImplementedError
    async def delete_entry(self, uid: str, entry_id: str) -> bool: raise NotImplementedError

    async def list_collections(self, uid: str) -> List[Dict[str, Any]]: raise NotImplementedError
    async def get_collection(self, uid: str, cid: str) -> Optional[Dict[str, Any]]: raise NotImplementedError
    async def get_collection_by_share_token(self, token: str) -> Optional[Dict[str, Any]]: raise NotImplementedError
    async def create_collection(self, row: Dict[str, Any]) -> Dict[str, Any]: raise NotImplementedError
    async def update_collection(self, uid: str, cid: str, updates: Dict[str, Any]) -> Optional[Dict[str, Any]]: raise NotImplementedError
    async def delete_collection(self, uid: str, cid: str) -> bool: raise NotImplementedError

    async def list_collection_items(self, uid: str, cid: Optional[str] = None) -> List[Dict[str, Any]]: raise NotImplementedError
    async def add_collection_item(self, row: Dict[str, Any]) -> None: raise NotImplementedError
    async def remove_collection_item(self, uid: str, cid: str, entry_id: str) -> None: raise NotImplementedError
    async def reorder_collection_items(self, uid: str, cid: str, ordered_entry_ids: Sequence[str]) -> None: raise NotImplementedError

    async def list_tags(self, uid: str) -> List[Dict[str, Any]]: raise NotImplementedError
    async def get_tag(self, uid: str, tid: str) -> Optional[Dict[str, Any]]: raise NotImplementedError
    async def create_tag(self, row: Dict[str, Any]) -> Dict[str, Any]: raise NotImplementedError
    async def update_tag(self, uid: str, tid: str, updates: Dict[str, Any]) -> Optional[Dict[str, Any]]: raise NotImplementedError
    async def delete_tag(self, uid: str, tid: str) -> bool: raise NotImplementedError

    async def list_entry_tags(self, uid: str) -> List[Dict[str, Any]]: raise NotImplementedError
    async def add_entry_tag(self, row: Dict[str, Any]) -> None: raise NotImplementedError
    async def remove_entry_tag(self, uid: str, entry_id: str, tag_id: str) -> None: raise NotImplementedError

    async def create_import_job(self, row: Dict[str, Any]) -> Dict[str, Any]: raise NotImplementedError
    async def get_import_job(self, uid: str, job_id: str) -> Optional[Dict[str, Any]]: raise NotImplementedError
    async def claim_import_job(self, uid: str, job_id: str) -> Optional[Dict[str, Any]]: raise NotImplementedError
    async def update_import_job(self, uid: str, job_id: str, updates: Dict[str, Any]) -> Optional[Dict[str, Any]]: raise NotImplementedError


class InMemoryPersonalVocabRepository(BasePersonalVocabRepository):
    """Explicit test/dev adapter ONLY — activated by PERSONAL_VOCAB_BACKEND=memory."""
    persistence_mode = "memory"

    def __init__(self) -> None:
        self.entries: Dict[str, Dict[str, Any]] = {}
        self.collections: Dict[str, Dict[str, Any]] = {}
        self.collection_items: Dict[Tuple[str, str], Dict[str, Any]] = {}
        self.tags: Dict[str, Dict[str, Any]] = {}
        self.entry_tags: Dict[Tuple[str, str], Dict[str, Any]] = {}
        self.import_jobs: Dict[str, Dict[str, Any]] = {}

    async def list_entries(self, uid: str) -> List[Dict[str, Any]]:
        rows = [dict(r) for r in self.entries.values() if r["user_id"] == uid]
        rows.sort(key=lambda r: str(r.get("updated_at") or ""), reverse=True)
        return rows

    async def get_entry(self, uid: str, entry_id: str) -> Optional[Dict[str, Any]]:
        r = self.entries.get(entry_id)
        return dict(r) if r and r["user_id"] == uid else None

    async def find_entry_by_norm(self, uid: str, norm: str) -> Optional[Dict[str, Any]]:
        for r in self.entries.values():
            if r["user_id"] == uid and r["normalized_key"] == norm:
                return dict(r)
        return None

    async def create_entry(self, row: Dict[str, Any]) -> Dict[str, Any]:
        self.entries[row["id"]] = dict(row)
        return dict(row)

    async def update_entry(self, uid: str, entry_id: str, updates: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        r = self.entries.get(entry_id)
        if not r or r["user_id"] != uid:
            return None
        r.update(updates)
        return dict(r)

    async def delete_entry(self, uid: str, entry_id: str) -> bool:
        r = self.entries.get(entry_id)
        if not r or r["user_id"] != uid:
            return False
        del self.entries[entry_id]
        self.collection_items = {k: v for k, v in self.collection_items.items() if k[1] != entry_id}
        self.entry_tags = {k: v for k, v in self.entry_tags.items() if k[0] != entry_id}
        return True

    async def list_collections(self, uid: str) -> List[Dict[str, Any]]:
        rows = [dict(r) for r in self.collections.values() if r["user_id"] == uid]
        rows.sort(key=lambda r: str(r.get("updated_at") or ""), reverse=True)
        return rows

    async def get_collection(self, uid: str, cid: str) -> Optional[Dict[str, Any]]:
        r = self.collections.get(cid)
        return dict(r) if r and r["user_id"] == uid else None

    async def get_collection_by_share_token(self, token: str) -> Optional[Dict[str, Any]]:
        for r in self.collections.values():
            if r.get("share_token") == token and not r.get("is_private", True) and not r.get("is_archived", False):
                return dict(r)
        return None

    async def create_collection(self, row: Dict[str, Any]) -> Dict[str, Any]:
        self.collections[row["id"]] = dict(row)
        return dict(row)

    async def update_collection(self, uid: str, cid: str, updates: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        r = self.collections.get(cid)
        if not r or r["user_id"] != uid:
            return None
        r.update(updates)
        return dict(r)

    async def delete_collection(self, uid: str, cid: str) -> bool:
        r = self.collections.get(cid)
        if not r or r["user_id"] != uid:
            return False
        del self.collections[cid]
        self.collection_items = {k: v for k, v in self.collection_items.items() if k[0] != cid}
        return True

    async def list_collection_items(self, uid: str, cid: Optional[str] = None) -> List[Dict[str, Any]]:
        rows = [
            dict(r) for r in self.collection_items.values()
            if r["user_id"] == uid and (cid is None or r["collection_id"] == cid)
        ]
        rows.sort(key=lambda r: int(r.get("position") or 0))
        return rows

    async def add_collection_item(self, row: Dict[str, Any]) -> None:
        self.collection_items[(row["collection_id"], row["entry_id"])] = dict(row)

    async def remove_collection_item(self, uid: str, cid: str, entry_id: str) -> None:
        key = (cid, entry_id)
        if key in self.collection_items and self.collection_items[key]["user_id"] == uid:
            del self.collection_items[key]

    async def reorder_collection_items(self, uid: str, cid: str, ordered_entry_ids: Sequence[str]) -> None:
        for idx, eid in enumerate(ordered_entry_ids):
            key = (cid, eid)
            if key in self.collection_items and self.collection_items[key]["user_id"] == uid:
                self.collection_items[key]["position"] = idx

    async def list_tags(self, uid: str) -> List[Dict[str, Any]]:
        rows = [dict(r) for r in self.tags.values() if r["user_id"] == uid]
        rows.sort(key=lambda r: r["name"].lower())
        return rows

    async def get_tag(self, uid: str, tid: str) -> Optional[Dict[str, Any]]:
        r = self.tags.get(tid)
        return dict(r) if r and r["user_id"] == uid else None

    async def create_tag(self, row: Dict[str, Any]) -> Dict[str, Any]:
        self.tags[row["id"]] = dict(row)
        return dict(row)

    async def update_tag(self, uid: str, tid: str, updates: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        r = self.tags.get(tid)
        if not r or r["user_id"] != uid:
            return None
        r.update(updates)
        return dict(r)

    async def delete_tag(self, uid: str, tid: str) -> bool:
        r = self.tags.get(tid)
        if not r or r["user_id"] != uid:
            return False
        del self.tags[tid]
        self.entry_tags = {k: v for k, v in self.entry_tags.items() if k[1] != tid}
        return True

    async def list_entry_tags(self, uid: str) -> List[Dict[str, Any]]:
        return [dict(r) for r in self.entry_tags.values() if r["user_id"] == uid]

    async def add_entry_tag(self, row: Dict[str, Any]) -> None:
        self.entry_tags[(row["entry_id"], row["tag_id"])] = dict(row)

    async def remove_entry_tag(self, uid: str, entry_id: str, tag_id: str) -> None:
        key = (entry_id, tag_id)
        if key in self.entry_tags and self.entry_tags[key]["user_id"] == uid:
            del self.entry_tags[key]

    async def create_import_job(self, row: Dict[str, Any]) -> Dict[str, Any]:
        self.import_jobs[row["id"]] = dict(row)
        return dict(row)

    async def get_import_job(self, uid: str, job_id: str) -> Optional[Dict[str, Any]]:
        r = self.import_jobs.get(job_id)
        return dict(r) if r and r["user_id"] == uid else None

    async def claim_import_job(self, uid: str, job_id: str) -> Optional[Dict[str, Any]]:
        r = self.import_jobs.get(job_id)
        if not r or r["user_id"] != uid or r.get("status") != "previewed":
            return None
        r["status"] = "confirmed"
        r["confirmed_at"] = _now_iso()
        return dict(r)

    async def update_import_job(self, uid: str, job_id: str, updates: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        r = self.import_jobs.get(job_id)
        if not r or r["user_id"] != uid:
            return None
        r.update(updates)
        return dict(r)


class SupabasePersonalVocabRepository(BasePersonalVocabRepository):
    """Real Supabase/PostgreSQL repository targeting Migration 039."""
    persistence_mode = "supabase"

    def __init__(self, get_client) -> None:
        self._get_client = get_client

    async def _sb(self):
        try:
            return await self._get_client()
        except Exception as exc:
            log.error("personal_vocab_client_unavailable: %s", type(exc).__name__)
            raise PersonalVocabPersistenceError("Personal vocabulary storage is unavailable.") from exc

    async def _exec(self, label: str, op):
        try:
            res = await op()
            return getattr(res, "data", None)
        except PersonalVocabPersistenceError:
            raise
        except Exception as exc:
            log.error("personal_vocab_%s_failed: %s", label, type(exc).__name__)
            raise PersonalVocabPersistenceError(f"Personal vocabulary operation failed ({label}).") from exc

    async def list_entries(self, uid: str) -> List[Dict[str, Any]]:
        sb = await self._sb()
        data = await self._exec("list_entries", lambda: sb.table("personal_vocab_entries").select("*").eq("user_id", uid).order("updated_at", desc=True).limit(1000).execute())
        return list(data or [])

    async def get_entry(self, uid: str, entry_id: str) -> Optional[Dict[str, Any]]:
        sb = await self._sb()
        data = await self._exec("get_entry", lambda: sb.table("personal_vocab_entries").select("*").eq("user_id", uid).eq("id", entry_id).limit(1).execute())
        return data[0] if data else None

    async def find_entry_by_norm(self, uid: str, norm: str) -> Optional[Dict[str, Any]]:
        sb = await self._sb()
        data = await self._exec("find_entry", lambda: sb.table("personal_vocab_entries").select("*").eq("user_id", uid).eq("normalized_key", norm).limit(1).execute())
        return data[0] if data else None

    async def create_entry(self, row: Dict[str, Any]) -> Dict[str, Any]:
        sb = await self._sb()
        data = await self._exec("create_entry", lambda: sb.table("personal_vocab_entries").insert(row).execute())
        return data[0] if data else dict(row)

    async def update_entry(self, uid: str, entry_id: str, updates: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        sb = await self._sb()
        data = await self._exec("update_entry", lambda: sb.table("personal_vocab_entries").update(updates).eq("user_id", uid).eq("id", entry_id).execute())
        return data[0] if data else None

    async def delete_entry(self, uid: str, entry_id: str) -> bool:
        sb = await self._sb()
        data = await self._exec("delete_entry", lambda: sb.table("personal_vocab_entries").delete().eq("user_id", uid).eq("id", entry_id).execute())
        return bool(data)

    async def list_collections(self, uid: str) -> List[Dict[str, Any]]:
        sb = await self._sb()
        data = await self._exec("list_collections", lambda: sb.table("personal_collections").select("*").eq("user_id", uid).order("updated_at", desc=True).limit(200).execute())
        return list(data or [])

    async def get_collection(self, uid: str, cid: str) -> Optional[Dict[str, Any]]:
        sb = await self._sb()
        data = await self._exec("get_collection", lambda: sb.table("personal_collections").select("*").eq("user_id", uid).eq("id", cid).limit(1).execute())
        return data[0] if data else None

    async def get_collection_by_share_token(self, token: str) -> Optional[Dict[str, Any]]:
        sb = await self._sb()
        data = await self._exec("get_shared", lambda: sb.table("personal_collections").select("*").eq("share_token", token).eq("is_private", False).eq("is_archived", False).limit(1).execute())
        return data[0] if data else None

    async def create_collection(self, row: Dict[str, Any]) -> Dict[str, Any]:
        sb = await self._sb()
        data = await self._exec("create_collection", lambda: sb.table("personal_collections").insert(row).execute())
        return data[0] if data else dict(row)

    async def update_collection(self, uid: str, cid: str, updates: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        sb = await self._sb()
        data = await self._exec("update_collection", lambda: sb.table("personal_collections").update(updates).eq("user_id", uid).eq("id", cid).execute())
        return data[0] if data else None

    async def delete_collection(self, uid: str, cid: str) -> bool:
        sb = await self._sb()
        data = await self._exec("delete_collection", lambda: sb.table("personal_collections").delete().eq("user_id", uid).eq("id", cid).execute())
        return bool(data)

    async def list_collection_items(self, uid: str, cid: Optional[str] = None) -> List[Dict[str, Any]]:
        sb = await self._sb()
        def _q():
            q = sb.table("personal_collection_items").select("*").eq("user_id", uid)
            if cid is not None:
                q = q.eq("collection_id", cid)
            return q.order("position", desc=False).limit(2000).execute()
        data = await self._exec("list_collection_items", _q)
        return list(data or [])

    async def add_collection_item(self, row: Dict[str, Any]) -> None:
        sb = await self._sb()
        await self._exec("add_collection_item", lambda: sb.table("personal_collection_items").upsert(row).execute())

    async def remove_collection_item(self, uid: str, cid: str, entry_id: str) -> None:
        sb = await self._sb()
        await self._exec("remove_collection_item", lambda: sb.table("personal_collection_items").delete().eq("user_id", uid).eq("collection_id", cid).eq("entry_id", entry_id).execute())

    async def reorder_collection_items(self, uid: str, cid: str, ordered_entry_ids: Sequence[str]) -> None:
        sb = await self._sb()
        for idx, eid in enumerate(ordered_entry_ids):
            await self._exec("reorder_item", lambda i=idx, e=eid: sb.table("personal_collection_items").update({"position": i}).eq("user_id", uid).eq("collection_id", cid).eq("entry_id", e).execute())

    async def list_tags(self, uid: str) -> List[Dict[str, Any]]:
        sb = await self._sb()
        data = await self._exec("list_tags", lambda: sb.table("personal_tags").select("*").eq("user_id", uid).order("name", desc=False).limit(200).execute())
        return list(data or [])

    async def get_tag(self, uid: str, tid: str) -> Optional[Dict[str, Any]]:
        sb = await self._sb()
        data = await self._exec("get_tag", lambda: sb.table("personal_tags").select("*").eq("user_id", uid).eq("id", tid).limit(1).execute())
        return data[0] if data else None

    async def create_tag(self, row: Dict[str, Any]) -> Dict[str, Any]:
        sb = await self._sb()
        data = await self._exec("create_tag", lambda: sb.table("personal_tags").insert(row).execute())
        return data[0] if data else dict(row)

    async def update_tag(self, uid: str, tid: str, updates: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        sb = await self._sb()
        data = await self._exec("update_tag", lambda: sb.table("personal_tags").update(updates).eq("user_id", uid).eq("id", tid).execute())
        return data[0] if data else None

    async def delete_tag(self, uid: str, tid: str) -> bool:
        sb = await self._sb()
        data = await self._exec("delete_tag", lambda: sb.table("personal_tags").delete().eq("user_id", uid).eq("id", tid).execute())
        return bool(data)

    async def list_entry_tags(self, uid: str) -> List[Dict[str, Any]]:
        sb = await self._sb()
        data = await self._exec("list_entry_tags", lambda: sb.table("personal_entry_tags").select("*").eq("user_id", uid).limit(5000).execute())
        return list(data or [])

    async def add_entry_tag(self, row: Dict[str, Any]) -> None:
        sb = await self._sb()
        await self._exec("add_entry_tag", lambda: sb.table("personal_entry_tags").upsert(row).execute())

    async def remove_entry_tag(self, uid: str, entry_id: str, tag_id: str) -> None:
        sb = await self._sb()
        await self._exec("remove_entry_tag", lambda: sb.table("personal_entry_tags").delete().eq("user_id", uid).eq("entry_id", entry_id).eq("tag_id", tag_id).execute())

    async def create_import_job(self, row: Dict[str, Any]) -> Dict[str, Any]:
        sb = await self._sb()
        data = await self._exec("create_import_job", lambda: sb.table("personal_import_jobs").insert(row).execute())
        return data[0] if data else dict(row)

    async def get_import_job(self, uid: str, job_id: str) -> Optional[Dict[str, Any]]:
        sb = await self._sb()
        data = await self._exec("get_import_job", lambda: sb.table("personal_import_jobs").select("*").eq("user_id", uid).eq("id", job_id).limit(1).execute())
        return data[0] if data else None

    async def claim_import_job(self, uid: str, job_id: str) -> Optional[Dict[str, Any]]:
        sb = await self._sb()
        data = await self._exec(
            "claim_import_job",
            lambda: sb.table("personal_import_jobs")
            .update({"status": "confirmed", "confirmed_at": _now_iso()})
            .eq("user_id", uid)
            .eq("id", job_id)
            .eq("status", "previewed")
            .execute(),
        )
        return data[0] if data else None

    async def update_import_job(self, uid: str, job_id: str, updates: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        sb = await self._sb()
        data = await self._exec("update_import_job", lambda: sb.table("personal_import_jobs").update(updates).eq("user_id", uid).eq("id", job_id).execute())
        return data[0] if data else None


def resolve_personal_vocab_repository(repo: Any) -> BasePersonalVocabRepository:
    """Resolve explicit test adapter or durable Supabase repository (never silent fallback)."""
    mode = os.environ.get("PERSONAL_VOCAB_BACKEND", "").strip().lower()
    if mode == "memory":
        return InMemoryPersonalVocabRepository()
    client_fn = getattr(repo, "_client", None)
    if callable(client_fn):
        return SupabasePersonalVocabRepository(client_fn)
    raise PersonalVocabPersistenceError("Personal vocabulary storage is not configured.")


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:16]}"


def new_share_token() -> str:
    return f"pv_{secrets.token_urlsafe(18)}"
