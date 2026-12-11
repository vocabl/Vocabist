"""Vocabulary inventory: what the repository ships versus what a database holds.

Read-only. Never changes a word.

    python tools/content_inventory.py               # repository files only (no database)
    python tools/content_inventory.py --database    # also the database the API is configured
                                                    # for (DB_BACKEND / SUPABASE_URL ...),
                                                    # read with list_words_by_status

The two are reported separately on purpose: the repository has 20 seed words
(seed_data.WORDS, published at startup) and 210 word-bank words (word_bank.json,
loaded only with SEED_WORD_BANK=1, as REVIEW / AI_GENERATED). A database may hold more or fewer
(imports, AI drafts, edits), so repository numbers are never production numbers.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from collections import Counter
from typing import Any, Dict, Iterable, List

HERE = os.path.dirname(os.path.abspath(__file__))
BACKEND = os.path.dirname(HERE)
sys.path.insert(0, BACKEND)

from content_quality import publish_readiness  # noqa: E402
from vocab_schema import normalize_headword  # noqa: E402


def summarize(words: Iterable[Dict[str, Any]], known: set) -> Dict[str, Any]:
    words = list(words)
    by = {k: Counter() for k in ("status", "cefr", "topic", "provenance", "part_of_speech")}
    have = Counter()
    blocking, warnings = Counter(), Counter()
    ready = 0
    for w in words:
        for k, c in by.items():
            c[str(w.get(k) or "(none)")] += 1
        pron = w.get("pronunciation") if isinstance(w.get("pronunciation"), dict) else {}
        checks = {
            "example": bool((w.get("example") or "").strip()),
            "contextual_examples": bool(w.get("contextual_examples")),
            "collocations": bool(w.get("collocations")),
            "ipa_us": bool(w.get("phonetic_us") or (pron.get("us") or {}).get("ipa")),
            "ipa_uk": bool(w.get("phonetic_uk") or (pron.get("uk") or {}).get("ipa")),
            "ipa_accent_unstated": bool(w.get("phonetic")) and not (w.get("phonetic_us") or w.get("phonetic_uk")),
            "audio": bool((w.get("audio") or {}).get("us_url") or (w.get("audio") or {}).get("uk_url")),
            "synonyms": bool(w.get("synonyms")),
            "antonyms": bool(w.get("antonyms")),
            "translations": bool(w.get("translations")),
        }
        for k, v in checks.items():
            have[k] += v
        r = publish_readiness(w, known_headwords=known)
        ready += r["ready"]
        for x in r["blocking"]:
            blocking[x["code"]] += 1
        for x in r["warnings"]:
            warnings[x["code"]] += 1
    return {"total": len(words), **{f"by_{k}": dict(sorted(c.items())) for k, c in by.items()},
            "fields_present": dict(have), "publish_ready": ready,
            "blocking_issues": dict(blocking), "warnings": dict(warnings)}


def repository() -> Dict[str, Any]:
    from seed_data import WORDS
    with open(os.path.join(BACKEND, "word_bank.json"), encoding="utf-8") as f:
        bank = json.load(f)
    known = {normalize_headword(w["headword"]) for w in list(WORDS) + list(bank)}
    seed = [{**w, "status": "PUBLISHED", "provenance": "CURATED"} for w in WORDS]
    # server.seed_content stores word-bank entries as REVIEW / AI_GENERATED
    bank = [{**w, "status": w.get("status") or "REVIEW", "provenance": w.get("provenance") or "AI_GENERATED"} for w in bank]
    overlap = {normalize_headword(w["headword"]) for w in WORDS} & {normalize_headword(w["headword"]) for w in bank}
    return {"source": "repository files (not a database)",
            "seed_data.WORDS": summarize(seed, known),
            "word_bank.json": summarize(bank, known),
            "headwords_in_both": len(overlap)}


async def database() -> Dict[str, Any]:
    from db import get_db
    repo = get_db()
    out: Dict[str, Any] = {"source": f"database (DB_BACKEND={os.environ.get('DB_BACKEND', '<not set>')})"}
    words: List[Dict[str, Any]] = []
    for status in ("PUBLISHED", "REVIEW", "DRAFT", "ARCHIVED"):
        offset = 0
        while True:
            total, page = await repo.list_words_by_status(status, provenance=None, search=None,
                                                          offset=offset, limit=200)
            words.extend(page)
            offset += len(page)
            if not page or offset >= total:
                break
    known = {normalize_headword(w.get("headword")) for w in words}
    out["all"] = summarize(words, known)
    out["published"] = summarize([w for w in words if w.get("status") == "PUBLISHED"], known)
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--database", action="store_true", help="also read the configured database (read-only)")
    args = ap.parse_args()
    report = {"repository": repository()}
    if args.database:
        report["database"] = asyncio.run(database())
    print(json.dumps(report, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
