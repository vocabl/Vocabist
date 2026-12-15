"""Import plan for the Track B content (pure: no I/O, no database).

Three kinds, each from the committed second-edition datasets (backend/content_library/v2):

    words      public.words rows, one per entry, with content_collection set
               (real_world_english, idioms_expressions, phrasal_verbs; migration 030)
    listening  public.listening_exercises rows (migration 030)
    drills     public.pronunciation_drills rows (migration 030)

The plan never updates anything. Each source record is classified exactly once:

    insert          new: not stored under its id or its identity key, valid, not repeated
    skip_identical  stored under the same id with the same written content (a re-run)
    skip_existing   stored already (same id or same identity key) with different content:
                    an editor may have changed it, or it is another entry; never overwritten
    duplicate       repeats an earlier record of the same dataset (identity key)
    invalid         fails its validator, its stored content hash, or the table's rules

Identity keys: words -> canonical_key (the table's unique key); listening -> normalised title;
drills -> focus + normalised text (+ the minimal pair).
"""
from __future__ import annotations

import hashlib
import json
import re
from typing import Any, Dict, Iterable, List, Optional, Tuple

from content_pipeline import normalize as nz
from content_pipeline import records as R
from content_pipeline.taxonomy import CATEGORIES

IMPORT_STATUS, IMPORT_PROVENANCE = "REVIEW", "AI_GENERATED"
ACTIONS = ("insert", "skip_identical", "skip_existing", "duplicate", "invalid")
KINDS = ("words", "listening", "drills")
WORD_COLLECTIONS = ("real_world_english", "idioms_expressions", "phrasal_verbs")
CATEGORY_OF = {"words": WORD_COLLECTIONS, "listening": ("listening",), "drills": ("listen_repeat",)}
TABLE = {"words": "words", "listening": "listening_exercises", "drills": "pronunciation_drills"}
SUBJECT = {"words": "", "listening": "listening:", "drills": "drill:"}
STATUS_FUNCTION = {"words": "set_word_status", "listening": "set_listening_status", "drills": "set_drill_status"}

# the columns each kind writes (status and provenance are fixed by the writer; ids are included)
WORD_COLUMNS = ("id", "headword", "canonical_key", "entry_type", "part_of_speech", "cefr", "topic", "simple_definition",
                "example", "easy_example", "meanings", "phrasal", "register", "collocations", "grammar_patterns",
                "common_mistakes", "regional_notes", "related", "synonyms", "antonyms", "confusing_words", "relations",
                "practice_items", "literal_meaning", "dialogue", "pronunciation", "translations", "contextual_examples",
                "school_relevance", "schema_version", "content_collection")
LISTENING_COLUMNS = ("id", "title", "genre", "topic", "level", "context", "speakers", "transcript", "questions",
                     "word_count", "estimated_duration_s", "variant")
DRILL_COLUMNS = ("id", "focus", "level", "text", "tip", "sound", "pair", "stress", "pattern", "full_form",
                 "reduced_form", "examples", "syllables", "variant")
COLUMNS = {"words": WORD_COLUMNS, "listening": LISTENING_COLUMNS, "drills": DRILL_COLUMNS}
# the live table must have these columns (with these PostgreSQL data types) before anything is written
REQUIRED_TYPES = {
    "words": {"id": "text", "headword": "text", "canonical_key": "text", "entry_type": "text", "content_collection": "text",
              "status": "text", "provenance": "text", "meanings": "jsonb", "phrasal": "jsonb", "practice_items": "jsonb",
              "related": "ARRAY", "synonyms": "ARRAY", "antonyms": "ARRAY", "confusing_words": "ARRAY",
              "relations": "jsonb", "dialogue": "jsonb", "regional_notes": "jsonb", "collocations": "jsonb"},
    "listening": {c: "text" for c in ("id", "title", "genre", "topic", "level", "context", "variant", "status", "provenance")}
                 | {"speakers": "jsonb", "transcript": "jsonb", "questions": "jsonb", "word_count": "integer",
                    "estimated_duration_s": "integer"},
    "drills": {c: "text" for c in ("id", "focus", "level", "text", "tip", "sound", "stress", "pattern", "full_form",
                                    "reduced_form", "variant", "status", "provenance")}
              | {"pair": "jsonb", "examples": "jsonb", "syllables": "integer"},
}
# NOT NULL columns of public.words that a written row must not leave NULL (their defaults, 002/018/021/023)
NOT_NULL_EMPTY = {"antonyms": [], "collocations": [], "confusing_words": [], "dialogue": [], "grammar_patterns": [],
                  "practice_items": {}, "regional_notes": [], "related": [], "synonyms": [], "schema_version": 1}
ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{2,79}$")
WORD_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,99}$")          # words ids are slugs of the headword (vocab_schema)
REQUIRED_FIELDS = {"words": ("headword", "entry_type", "cefr", "simple_definition", "example", "meanings", "register",
                             "practice_items"),
                   "listening": ("title", "genre", "level", "transcript", "questions", "speakers"),
                   "drills": ("focus", "level", "text", "tip")}


def written_hash(kind: str, row: Dict[str, Any]) -> str:
    # relations hold resolved references to other words, which change as other words are added:
    # derived, so not part of "the same content"
    cols = [c for c in COLUMNS[kind] if c not in ("id", "relations")]
    return hashlib.sha256(json.dumps({c: row.get(c) for c in cols}, sort_keys=True, ensure_ascii=False,
                                     separators=(",", ":"), default=str).encode()).hexdigest()


def identity(kind: str, row: Dict[str, Any]) -> str:
    if kind == "words":
        return nz.headword_key(row.get("canonical_key") or row.get("headword"))
    if kind == "listening":
        return nz.norm_text(row.get("title"))
    pair = "|".join(nz.norm_text(p) for p in (row.get("pair") or []))
    return f"{row.get('focus')}:{nz.norm_text(row.get('text'))}:{pair}"


def schema_problems_for(kind: str, live: Dict[str, Any]) -> List[str]:
    """What must hold in the live database before anything is read or written (fixed texts)."""
    p: List[str] = []
    if live.get("read_only") != "on" or not live.get("write_refused"):
        p.append("the session was not confirmed read-only")
    if not live.get("table_exists"):
        return p + [f"public.{TABLE[kind]} does not exist (migration 030 not applied)"]
    if not live.get("function"):
        p.append(f"function {STATUS_FUNCTION[kind]} is missing")
    cols = live.get("columns") or {}
    for c, t in REQUIRED_TYPES[kind].items():
        if cols.get(c) is None:
            p.append(f"column {TABLE[kind]}.{c} is missing")
        elif t == "ARRAY" and cols[c] != "ARRAY" or t != "ARRAY" and cols[c] != t:
            p.append(f"column {TABLE[kind]}.{c} has an unexpected type")
    for c in COLUMNS[kind]:
        if c not in cols:
            p.append(f"column {TABLE[kind]}.{c} is missing")
    checks = " ".join((live.get("checks") or {}).values())
    if "'REVIEW'" not in checks or "'AI_GENERATED'" not in checks:
        p.append("status / provenance checks do not accept REVIEW / AI_GENERATED")
    if kind == "words":
        cc = (live.get("checks") or {}).get("words_content_collection_check", "")
        if not all(f"'{c}'" in cc for c in WORD_COLLECTIONS):
            p.append("words_content_collection_check does not list the three collections")
    return sorted(set(p))


# ------------------------------------------------------------------ source records -> rows
def source_entries(kind: str, load) -> List[Tuple[str, Dict[str, Any]]]:
    """(category, entry) pairs in dataset order. `load(category)` returns the jsonl entries."""
    return [(c, e) for c in CATEGORY_OF[kind] for e in load(c)]


def word_row(category: str, rec: Dict[str, Any], *, id_by_key: Dict[str, str], known_ids: set,
             topics: Optional[set]) -> Tuple[Optional[Dict[str, Any]], List[str]]:
    """The words row exactly as the ingest path would build it (content_validation.validate_word
    normalisation, canonical id and key), plus content_collection. Returns (row, problems)."""
    from content_validation import validate_word
    from vocab_schema import canonical_id, normalize_headword
    problems: List[str] = []
    res = validate_word(dict(rec), id_by_key=id_by_key, known_word_ids=known_ids, known_exam_slugs=set())
    if not res.valid:
        return None, [f"schema:{e['code']}" for e in res.to_dict().get("errors") or []]
    doc = dict(res.normalized_data or {})
    key = normalize_headword(rec.get("headword"))
    row = {c: doc.get(c) for c in WORD_COLUMNS}
    row.update(id=canonical_id(rec.get("headword")), canonical_key=key,
               headword=" ".join(str(rec.get("headword") or "").split()),       # the author's casing ("I", names)
               content_collection=category, literal_meaning=rec.get("literal_meaning"),
               dialogue=rec.get("dialogue") or [])
    for c, empty in NOT_NULL_EMPTY.items():          # NOT NULL columns: the table default, never NULL
        if row.get(c) is None:
            row[c] = empty
    if topics is not None and row.get("topic") and row["topic"] not in topics:
        row["topic"] = None                         # words.topic references topics(slug), as content_ingest does
    if row["entry_type"] not in ("phrasal_verb", "idiom", "expression"):
        problems.append("unsupported_entry_type")
    if (category == "phrasal_verbs") != (row["entry_type"] == "phrasal_verb"):
        problems.append("collection_entry_type_mismatch")
    if not row["id"] or not WORD_ID_RE.match(row["id"]):
        problems.append("invalid_id")
    return row, problems


def listening_row(rec: Dict[str, Any], meta: Dict[str, Any]) -> Dict[str, Any]:
    brief = meta.get("brief") or {}
    row = {c: rec.get(c) for c in LISTENING_COLUMNS}
    row["topic"] = str(meta.get("sub") or "general")
    row["context"] = str(brief.get("situation") or "")[:400]
    return row


def drill_row(rec: Dict[str, Any]) -> Dict[str, Any]:
    row = {c: rec.get(c) for c in DRILL_COLUMNS}
    row["sound"] = rec.get("sound") or None
    row["pair"] = rec.get("pair") or None
    for k in ("stress", "pattern", "full_form", "reduced_form"):
        row[k] = rec.get(k) or None
    row["syllables"] = None                         # not supplied by the source; never guessed
    return row


def table_problems(kind: str, row: Dict[str, Any]) -> List[str]:
    """The table CHECKs of migration 030 (and words' own), re-checked before any write."""
    p = []
    if kind == "listening":
        if not ID_RE.match(str(row.get("id") or "")):
            p.append("invalid_id")
        if not re.match(r"^[a-z0-9][a-z0-9-]{1,40}$", row["topic"]):
            p.append("invalid_topic")
        if not (1 <= len(row.get("title") or "") <= 120):
            p.append("title_length")
        if not (1 <= len(row.get("transcript") or []) <= 60) or not (1 <= len(row.get("questions") or []) <= 12):
            p.append("transcript_or_questions_size")
        if not (1 <= int(row.get("word_count") or 0) <= 2000) or not (1 <= int(row.get("estimated_duration_s") or 0) <= 1200):
            p.append("length_out_of_range")
    elif kind == "drills":
        if not ID_RE.match(str(row.get("id") or "")):
            p.append("invalid_id")
        if not (1 <= len(row.get("text") or "") <= 300) or not (1 <= len(row.get("tip") or "") <= 240):
            p.append("text_or_tip_length")
        if row.get("pair") is not None and row.get("focus") != "minimal_pair":
            p.append("pair_only_for_pairs")
        if row.get("pattern") is not None and row.get("focus") != "intonation":
            p.append("pattern_only_for_intonation")
        if row.get("sound") and len(row["sound"]) > 80:
            p.append("sound_length")
    return p


def validate(kind: str, category: str, entry: Dict[str, Any], known_headwords: set) -> List[str]:
    """The Phase 2 validators plus the dataset's own content hash (the committed record is exactly
    what was accepted and reviewed for import)."""
    rec, meta = entry.get("record") or {}, entry.get("meta") or {}
    problems = []
    if meta.get("content_hash") != nz.content_hash(rec):
        problems.append("content_hash_mismatch")
    if meta.get("review_status") != IMPORT_STATUS or "status" in rec or "provenance" in rec:
        problems.append("status_in_source")
    v = R.validate_word(rec, known_headwords=known_headwords) if kind == "words" else \
        (R.validate_listening(rec) if kind == "listening" else R.validate_drill(rec))
    problems += v["problems"]
    if (meta.get("precheck") or {}).get("outcome") in ("needs_correction", "blocked"):
        problems.append("ai_precheck_rejected")
    return problems


# ------------------------------------------------------------------ the plan
def plan(kind: str, entries: Iterable[Tuple[str, Dict[str, Any]]], stored: List[Dict[str, Any]], *,
         topics: Optional[set] = None, known_headwords: Optional[set] = None) -> Dict[str, Any]:
    """stored: live rows of the target table, each with id and the written columns (words: at least
    id, canonical_key, headword and the written columns of rows that might be re-imported)."""
    if kind not in KINDS:
        raise ValueError(kind)
    by_id = {str(r["id"]): r for r in stored}
    by_key: Dict[str, str] = {}
    for r in stored:
        by_key.setdefault(identity(kind, r), str(r["id"]))
    from vocab_schema import normalize_headword
    id_by_key = {normalize_headword(r.get("canonical_key") or r.get("headword")): str(r["id"]) for r in stored} if kind == "words" else {}
    known = set(known_headwords or set()) | set(id_by_key)
    known_ids = set(by_id)
    items, seen, seen_ids = [], {}, set()
    counts = {a: 0 for a in ACTIONS}
    by_cat: Dict[str, Dict[str, int]] = {}
    missing_fields: Dict[str, int] = {}
    for category, e in entries:
        rec, meta = e.get("record") or {}, e.get("meta") or {}
        problems = validate(kind, category, e, known)
        if kind == "words":
            own = normalize_headword(rec.get("headword"))
            held = id_by_key.pop(own, None)            # a stored copy of this very entry is not a duplicate of it
            try:
                row, p2 = word_row(category, rec, id_by_key=id_by_key, known_ids=known_ids, topics=topics)
            finally:
                if held is not None:
                    id_by_key[own] = held
            problems += p2
        elif kind == "listening":
            row = listening_row(rec, meta)
        else:
            row = drill_row(rec)
        if row is not None:
            problems += table_problems(kind, row)
            for c in REQUIRED_FIELDS[kind]:
                if row.get(c) in (None, "", [], {}):
                    missing_fields[c] = missing_fields.get(c, 0) + 1
        rid = str((row or {}).get("id") or rec.get("id") or rec.get("headword") or "")
        key = identity(kind, row) if row else ""
        if problems or row is None:
            action, reason = "invalid", sorted(set(problems))
        elif rid in by_id:
            same = written_hash(kind, by_id[rid]) == written_hash(kind, row)
            action, reason = ("skip_identical" if same else "skip_existing"), ["same id"]
        elif key in by_key:
            action, reason = "skip_existing", ["same identity as stored " + by_key[key]]
        elif key in seen or rid in seen_ids:
            action, reason = "duplicate", ["repeats " + seen.get(key, rid)]
        else:
            action, reason = "insert", []
            seen[key] = rid
            seen_ids.add(rid)
        counts[action] += 1
        c = by_cat.setdefault(category, {a: 0 for a in ACTIONS})
        c[action] += 1
        items.append({"category": category, "id": rid, "action": action, "reason": reason,
                      "row": row if action == "insert" else None,
                      "batch": f"v2-{category}-{meta.get('sub') or 'misc'}"})
    return {"kind": kind, "table": TABLE[kind], "counts": counts, "by_category": by_cat, "items": items,
            "records": len(items), "missing_fields": missing_fields, "import_status": IMPORT_STATUS,
            "import_provenance": IMPORT_PROVENANCE}


def expected_counts(kind: str, text: str) -> Dict[str, int]:
    """Workflow input: "real_world_english=611,idioms_expressions=352,phrasal_verbs=195" (words) or "385"."""
    text = (text or "").strip()
    if kind != "words":
        if not re.fullmatch(r"[0-9]{1,5}", text):
            raise ValueError("expected count must be a number")
        return {CATEGORY_OF[kind][0]: int(text)}
    out = {}
    for part in text.split(","):
        m = re.fullmatch(r"(real_world_english|idioms_expressions|phrasal_verbs)=([0-9]{1,5})", part.strip())
        if not m or m.group(1) in out:
            raise ValueError("expected counts must be collection=number for each word collection")
        out[m.group(1)] = int(m.group(2))
    if set(out) != set(WORD_COLLECTIONS):
        raise ValueError("expected counts must name all three word collections")
    return out


assert set(WORD_COLLECTIONS) <= set(CATEGORIES)
