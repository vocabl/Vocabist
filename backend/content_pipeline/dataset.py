"""Accepted Phase 2 datasets: backend/content_library/v2/<category>.jsonl plus manifest.json.

One JSON object per line: {"record": <the stored row shape>, "meta": {...}}. "meta" is the
provenance the tables have no column for: dataset version, category and subcategory, model and
provider, generation time, prompt version, run id, content hash, validation flags and the
review status the record is imported with (always REVIEW). It never reaches a table; the
import writes provenance AI_GENERATED and an audit row with the batch and dataset version.

Files are append-only by design: `merge` adds newly accepted records after deduplicating them
again against everything already accepted, and never edits or removes an accepted record.
Removing one is a reviewed commit, not a pipeline action.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

from content_pipeline import dedup, records as R
from content_pipeline import normalize as nz
from content_pipeline.taxonomy import CATEGORIES, DATASET_VERSION

ROOT = Path(__file__).resolve().parent.parent / "content_library" / "v2"
MANIFEST = ROOT / "manifest.json"


def path(category: str, root: Path = ROOT) -> Path:
    return root / f"{category}.jsonl"


def load(category: str, root: Path = ROOT) -> List[Dict[str, Any]]:
    p = path(category, root)
    if not p.is_file():
        return []
    return [json.loads(line) for line in p.read_text(encoding="utf-8").splitlines() if line.strip()]


def records(category: str, root: Path = ROOT) -> List[Dict[str, Any]]:
    return [e["record"] for e in load(category, root)]


# ------------------------------------------------------------------ what already exists (repository content)
def existing(kind: str, *, include_v2: bool = True, root: Path = ROOT) -> List[Dict[str, Any]]:
    """Every record of this kind the repository already holds: the v1 library (imported to production
    in run 49227503197), the older curated content, and accepted v2 records."""
    out: List[Dict[str, Any]] = []
    if kind == "scenario":
        from content_batches import SCENARIO_LIBRARY_V1
        from content_batches.scenarios_p7 import SCENARIOS_P7
        from scenario_content import SCENARIOS
        out += [r for batch in SCENARIO_LIBRARY_V1.values() for r in batch] + list(SCENARIOS) + list(SCENARIOS_P7)
    elif kind == "comparison":
        from content_batches import COMPARISON_LIBRARY_V1
        from expression_content import COMPARISONS
        out += [r for batch in COMPARISON_LIBRARY_V1.values() for r in batch] + list(COMPARISONS)
    elif kind == "word":
        from content_batches import WORD_BATCHES
        from expression_content import EXPRESSIONS
        bank = Path(__file__).resolve().parent.parent / "word_bank.json"
        out += [w for b in WORD_BATCHES.values() for w in b] + list(EXPRESSIONS)
        if bank.is_file():
            out += [w for w in json.loads(bank.read_text()) if isinstance(w, dict) and w.get("headword")]
    if include_v2:
        for c in CATEGORIES.values():
            if c.kind == kind:
                out += records(c.slug, root)
    return out


def index(kind: str, *, root: Path = ROOT) -> dedup.Index:
    return dedup.build(kind, existing(kind, root=root))


# ------------------------------------------------------------------ merge accepted candidates into the dataset
def merge(category: str, candidates: Iterable[Dict[str, Any]], *, root: Path = ROOT) -> Dict[str, Any]:
    """Re-validate and re-deduplicate candidate entries ({record, meta}) and append the good ones.
    Returns counts; never rewrites existing lines."""
    kind = CATEGORIES[category].kind
    ix = index(kind, root=root)
    known = {nz.headword_key(w.get("headword")) for w in existing("word", root=root)} if kind == "word" else None
    added, dup, invalid = [], [], []
    for e in candidates:
        r = e["record"]
        v = R.validate_word(r, known_headwords=known) if kind == "word" else R.VALIDATORS[kind](r)
        pre = (e.get("meta") or {}).get("precheck") or {}
        if not v["ok"] or pre.get("outcome") in ("needs_correction", "blocked"):
            invalid.append({"id": r.get("id") or r.get("headword"),
                            "problems": v["problems"] or [f"ai_precheck:{pre.get('outcome')}"]})
            continue
        d = ix.check(r)
        if d:
            dup.append({"id": r.get("id") or r.get("headword"), **d})
            continue
        ix.add(r)
        flags = sorted(set(v["flags"]) | set(((e.get("meta") or {}).get("validation") or {}).get("flags") or []))
        meta = {**e.get("meta", {}), "validation": {"flags": flags}, "content_hash": nz.content_hash(r),
                "dataset_version": DATASET_VERSION, "category": category, "review_status": "REVIEW"}
        added.append({"record": r, "meta": meta})
    if added:
        root.mkdir(parents=True, exist_ok=True)
        with open(path(category, root), "a", encoding="utf-8") as f:
            for e in added:
                f.write(json.dumps(e, ensure_ascii=False, sort_keys=True) + "\n")
    return {"added": len(added), "duplicates": dup, "invalid": invalid}


def manifest(root: Path = ROOT) -> Dict[str, Any]:
    out: Dict[str, Any] = {"dataset_version": DATASET_VERSION, "categories": {}}
    for slug, c in CATEGORIES.items():
        entries = load(slug, root)
        by_sub: Dict[str, int] = {}
        by_level: Dict[str, int] = {}
        flags: Dict[str, int] = {}
        models: Dict[str, int] = {}
        for e in entries:
            m, r = e["meta"], e["record"]
            by_sub[m.get("sub", "?")] = by_sub.get(m.get("sub", "?"), 0) + 1
            lv = r.get("level") or r.get("cefr") or "?"
            by_level[lv] = by_level.get(lv, 0) + 1
            for fl in m.get("validation", {}).get("flags", []):
                flags[fl] = flags.get(fl, 0) + 1
            models[m.get("model") or "?"] = models.get(m.get("model") or "?", 0) + 1
        p = path(slug, root)
        out["categories"][slug] = {
            "label": c.label, "kind": c.kind, "target": c.target, "accepted": len(entries),
            "importable_now": c.importable, "by_sub": dict(sorted(by_sub.items())), "by_level": dict(sorted(by_level.items())),
            "flags_for_review": dict(sorted(flags.items())), "models": dict(sorted(models.items())),
            "file_sha256": hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else None,
        }
    out["total_accepted"] = sum(v["accepted"] for v in out["categories"].values())
    return out


def write_manifest(root: Path = ROOT) -> Dict[str, Any]:
    m = manifest(root)
    root.mkdir(parents=True, exist_ok=True)
    (root / "manifest.json").write_text(json.dumps(m, indent=2, sort_keys=True) + "\n")
    return m
