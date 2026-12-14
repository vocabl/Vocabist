"""Loader for the second-edition library datasets (backend/content_library/v2/*.jsonl).

Each line is {"record": <row>, "meta": {...}}; only the record is exposed here, grouped into
batches named "lib-v2-<category prefix>-<subcategory>" in file order. The metadata (model,
generation time, validation flags) stays in the dataset file and is read by the admin preview.
Plain JSON reading, no pipeline import, so the API process loads it cheaply.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parent.parent / "content_library" / "v2"
PREFIX = {"scenarios": "lib-v2-", "confused_words": "lib-v2-confused-"}


def entries(category: str, root: Path = ROOT) -> List[Dict[str, Any]]:
    p = root / f"{category}.jsonl"
    if not p.is_file():
        return []
    return [json.loads(line) for line in p.read_text(encoding="utf-8").splitlines() if line.strip()]


def batches(category: str, root: Path = ROOT) -> Dict[str, List[Dict[str, Any]]]:
    out: Dict[str, List[Dict[str, Any]]] = {}
    for e in entries(category, root):
        name = PREFIX[category] + str(e.get("meta", {}).get("sub") or "misc")
        out.setdefault(name, []).append(e["record"])
    return out


def meta_by_id(category: str, root: Path = ROOT) -> Dict[str, Dict[str, Any]]:
    return {e["record"].get("id") or e["record"].get("headword"): e.get("meta", {}) for e in entries(category, root)}
