"""Import plan for the Real-world English / Easily Confused Words library (pure; no I/O).

Given the library records (content_batches.library_records) and the rows already stored
(scenarios / word_comparisons, as read by tools/library_import.py), decide for every record:

    insert              new id, no duplicate, passes the gate and the table's CHECKs
    skip_identical      the id is stored with the same content
    skip_existing       the id is stored with different content (edited, reviewed or published):
                        never overwritten
    duplicate           a stored row with another id is the same item (same normalised title;
                        for comparisons also the same headword set): not inserted
    blocked             the record fails the publish gate, a table CHECK, or uses a category
                        the live table does not accept

Updates are never planned: the importer only inserts new rows as REVIEW / AI_GENERATED.
"""
from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

ACTIONS = ("insert", "skip_identical", "skip_existing", "duplicate", "blocked")
IMPORT_STATUS = "REVIEW"            # shown to editors as "pending review"
IMPORT_PROVENANCE = "AI_GENERATED"

SCENARIO_FIELDS = ("title", "category", "level", "objective", "context", "dialogue", "questions", "vocabulary",
                   "key_expressions", "regional_notes", "writing_task", "response_tasks")
COMPARISON_FIELDS = ("title", "level", "headwords", "summary", "items", "typical_errors", "questions", "regional_notes")
FIELDS = {"scenarios": SCENARIO_FIELDS, "comparisons": COMPARISON_FIELDS}
TABLE = {"scenarios": "scenarios", "comparisons": "word_comparisons"}

# Columns the importer writes (migrations 022 / 023): name -> PostgreSQL data_type.
REQUIRED_COLUMNS = {
    "scenarios": {"id": "text", "title": "text", "category": "text", "level": "text", "objective": "text",
                  "context": "text", "dialogue": "jsonb", "questions": "jsonb", "vocabulary": "jsonb",
                  "key_expressions": "jsonb", "regional_notes": "jsonb", "writing_task": "jsonb",
                  "response_tasks": "jsonb", "status": "text", "provenance": "text"},
    "word_comparisons": {"id": "text", "title": "text", "level": "text", "headwords": "jsonb", "summary": "text",
                         "items": "jsonb", "typical_errors": "jsonb", "questions": "jsonb", "regional_notes": "jsonb",
                         "status": "text", "provenance": "text"},
}

LEVELS = ("A1", "A2", "B1", "B2", "C1", "C2")
ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{2,79}$")


def norm_text(s: Any) -> str:
    t = unicodedata.normalize("NFKD", str(s or "")).lower()
    t = "".join(ch for ch in t if not unicodedata.combining(ch))
    t = t.replace("\u2019", "'").replace("\u201c", '"').replace("\u201d", '"')
    t = re.sub(r"[^a-z0-9' ]+", " ", t)
    return " ".join(t.split())


def headword_key(hws: Iterable[Any]) -> Tuple[str, ...]:
    return tuple(sorted(norm_text(h) for h in hws or []))


def content_hash(kind: str, row: Dict[str, Any]) -> str:
    body = {k: row.get(k) for k in FIELDS[kind]}
    return hashlib.sha256(json.dumps(body, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()


def table_check_problems(kind: str, r: Dict[str, Any], allowed_categories: Optional[Iterable[str]]) -> List[str]:
    """The CHECKs of migrations 022 / 023 / 026, so a planned insert cannot fail on the table."""
    out = []
    if not ID_RE.match(str(r.get("id") or "")):
        out.append("id format")
    if r.get("level") not in LEVELS:
        out.append("level")
    title = str(r.get("title") or "")
    if kind == "scenarios":
        if not (1 <= len(title) <= 120):
            out.append("title length")
        if not (1 <= len(str(r.get("objective") or "")) <= 300):
            out.append("objective length")
        if not (1 <= len(str(r.get("context") or "")) <= 1200):
            out.append("context length")
        for k in ("dialogue", "questions", "vocabulary", "key_expressions", "regional_notes", "response_tasks"):
            if not isinstance(r.get(k), list):
                out.append(f"{k} not an array")
        if r.get("writing_task") is not None and not isinstance(r.get("writing_task"), dict):
            out.append("writing_task not an object")
        if allowed_categories is not None and r.get("category") not in set(allowed_categories):
            out.append(f"category '{r.get('category')}' not accepted by the live table")
    else:
        if not (3 <= len(title) <= 120):
            out.append("title length")
        if not (10 <= len(str(r.get("summary") or "")) <= 600):
            out.append("summary length")
        hw = r.get("headwords")
        if not (isinstance(hw, list) and 2 <= len(hw) <= 4):
            out.append("headwords")
        for k in ("items", "typical_errors", "questions", "regional_notes"):
            if not isinstance(r.get(k), list):
                out.append(f"{k} not an array")
    return out


def gate_problems(kind: str, r: Dict[str, Any]) -> List[str]:
    """The publish gate as an editor would meet it after review (so a draft can be published)."""
    doc = {**r, "status": IMPORT_STATUS, "provenance": IMPORT_PROVENANCE}
    if kind == "scenarios":
        import scenarios as sc
        g = sc.readiness(doc, reviewed=True)
    else:
        import expressions as ex
        g = ex.comparison_readiness(doc, reviewed=True)
    return [b["code"] for b in g["blocking"]]


def plan(kind: str, records: Sequence[Tuple[str, Dict[str, Any]]], existing: Sequence[Dict[str, Any]],
         allowed_categories: Optional[Iterable[str]] = None) -> Dict[str, Any]:
    """records: (batch, record) pairs. existing: stored rows (at least id, status, the content fields)."""
    by_id = {str(e.get("id")): e for e in existing if e.get("id")}
    by_title: Dict[str, List[Dict[str, Any]]] = {}
    by_heads: Dict[Tuple[str, ...], List[Dict[str, Any]]] = {}
    by_hash: Dict[str, List[Dict[str, Any]]] = {}
    for e in existing:
        by_hash.setdefault(content_hash(kind, e), []).append(e)
        by_title.setdefault(norm_text(e.get("title")), []).append(e)
        if kind == "comparisons":
            by_heads.setdefault(headword_key(e.get("headwords")), []).append(e)
    items = []
    for batch, r in records:
        rid = r["id"]
        entry: Dict[str, Any] = {"id": rid, "batch": batch, "title": r.get("title"), "level": r.get("level"),
                                 "category": r.get("category")}
        problems = table_check_problems(kind, r, allowed_categories) + [f"gate {c}" for c in gate_problems(kind, r)]
        stored = by_id.get(rid)
        if stored is not None:
            same = content_hash(kind, stored) == content_hash(kind, r)
            entry.update(action="skip_identical" if same else "skip_existing", stored_status=stored.get("status"),
                         stored_reviewed=bool(stored.get("reviewed")))
        elif problems:
            entry.update(action="blocked", problems=problems)
        else:
            matches = [e for e in by_hash.get(content_hash(kind, r), []) if e.get("id") != rid]
            reason = "same content"
            if not matches:
                matches = [e for e in by_title.get(norm_text(r.get("title")), []) if e.get("id") != rid]
                reason = "same title"
            if kind == "comparisons" and reason != "same content":
                same_heads = [e for e in by_heads.get(headword_key(r.get("headwords")), []) if e.get("id") != rid]
                if same_heads:
                    matches, reason = same_heads + [m for m in matches if m not in same_heads], "same headwords"
            if matches:
                entry.update(action="duplicate", reason=reason,
                             matches=[{"id": m.get("id"), "status": m.get("status")} for m in matches])
            else:
                entry["action"] = "insert"
        items.append(entry)
    counts = {a: sum(1 for i in items if i["action"] == a) for a in ACTIONS}
    return {
        "kind": kind, "table": TABLE[kind], "records": len(items), "counts": {**counts, "update": 0},
        "import_status": IMPORT_STATUS, "import_provenance": IMPORT_PROVENANCE, "items": items,
        "existing_rows": len(existing),
        "existing_by_status": _count(e.get("status") for e in existing),
    }


def _count(values: Iterable[Any]) -> Dict[str, int]:
    out: Dict[str, int] = {}
    for v in values:
        out[str(v)] = out.get(str(v), 0) + 1
    return dict(sorted(out.items()))


def constraint_values(defn: str) -> List[str]:
    """Quoted values of a CHECK (... IN (...)) or = ANY (ARRAY[...]) definition from pg_get_constraintdef."""
    return re.findall(r"'([^']*)'", defn or "")


def schema_problems(columns: Dict[str, Dict[str, str]], checks: Dict[str, str], functions: Iterable[str],
                    categories_needed: Iterable[str]) -> List[str]:
    """columns: table -> {column: data_type}; checks: constraint name -> definition."""
    out = []
    for table, want in REQUIRED_COLUMNS.items():
        have = columns.get(table) or {}
        if not have:
            out.append(f"table public.{table} missing")
            continue
        for col, typ in want.items():
            if col not in have:
                out.append(f"{table}.{col} missing")
            elif have[col] != typ:
                out.append(f"{table}.{col} is {have[col]}, expected {typ}")
    cats = set(constraint_values(checks.get("scenarios_category_check", "")))
    missing = sorted(set(categories_needed) - cats)
    if not cats:
        out.append("scenarios_category_check not found")
    elif missing:
        out.append(f"scenarios_category_check lacks {missing}")
    for name, value in (("scenarios_status_check", IMPORT_STATUS), ("word_comparisons_status_check", IMPORT_STATUS),
                        ("scenarios_provenance_check", IMPORT_PROVENANCE),
                        ("word_comparisons_provenance_check", IMPORT_PROVENANCE)):
        if name not in checks:
            out.append(f"{name} not found")
        elif value not in constraint_values(checks[name]):
            out.append(f"{name} does not accept {value}")
    for fn in ("set_scenario_status", "set_comparison_status"):
        if fn not in set(functions):
            out.append(f"function public.{fn} missing (publish / reject would fail)")
    return out
