"""Vocabulary content audit (read-only). Exact counts for the repository's content.

    python tools/content_audit.py             # summary as JSON
    python tools/content_audit.py --markdown  # the report written to docs/CONTENT_QUALITY_REPORT.md

Runs the publish gate (content_quality.publish_readiness) on every entry plus checks that
are too heuristic to block publishing but help an editor:

  DUPLICATE_HEADWORD       the same canonical headword twice (bank, seed, expressions)
  POS_DEFINITION_MISMATCH  a verb defined like a noun ("To ..." missing) or a noun like a verb
  EASY_EXAMPLE_LACKS_WORD  the simple example does not use the word
  IPA_UK_MARKERS / IPA_US_MARKERS
                           an unlabelled IPA that shows one accent (/ɒ/, /əʊ/ = UK;
                           /oʊ/, /ɝ/, /ɚ/, rhotic /ɑːr/ /ɔːr/ = US): it must not be shown as
                           "the" pronunciation, nor labelled without a source
  SINGLE_SENSE_ONLY        no separate senses stored (not an error by itself)
  NO_GRAMMAR_PATTERNS / NO_REGISTER   content-model fields not filled yet
  TEMPLATED_EXAMPLE        the example opens with the same 2 words as 4+ other examples
"""
from __future__ import annotations

import argparse
import copy
import json
import os
import re
import sys
from collections import Counter, defaultdict
from typing import Any, Dict, Iterable, List

HERE = os.path.dirname(os.path.abspath(__file__))
BACKEND = os.path.dirname(HERE)
sys.path.insert(0, BACKEND)

from content_quality import publish_readiness, uses_word  # noqa: E402
from vocab_schema import normalize_headword  # noqa: E402

UK_IPA = re.compile(r"ɒ|əʊ|\(r\)")
US_IPA = re.compile(r"oʊ|ɝ|ɚ|[ɑɔ]ːr|ɑr\b")
AUDIT_CODES = ("DUPLICATE_HEADWORD", "POS_DEFINITION_MISMATCH", "EASY_EXAMPLE_LACKS_WORD", "IPA_UK_MARKERS",
               "IPA_US_MARKERS", "SINGLE_SENSE_ONLY", "NO_GRAMMAR_PATTERNS", "NO_REGISTER", "TEMPLATED_EXAMPLE")


def _pos_mismatch(w: Dict[str, Any]) -> bool:
    d = (w.get("simple_definition") or "").strip().lower()
    pos = (w.get("part_of_speech") or "").lower()
    hw = (w.get("headword") or "").lower()
    if not d:
        return False
    starts_verb = d.startswith("to ") or d.startswith("if you ") or d.startswith("when you ")
    if pos == "verb" and " " not in hw:
        return not starts_verb and not d.startswith(hw)
    if pos in ("noun", "adjective"):
        return d.startswith("to ")              # defined like a verb
    return False


def audit(entries: Iterable[Dict[str, Any]], source: str) -> Dict[str, Any]:
    entries = [copy.deepcopy(e) for e in entries]
    blocking, warnings, extra = Counter(), Counter(), Counter()
    per_entry: List[Dict[str, Any]] = []
    known = {normalize_headword(e.get("headword")) for e in entries}
    openings = Counter(" ".join((e.get("example") or "").split()[:2]).lower() for e in entries)
    by_status, by_prov, by_cefr, by_pos, by_type = Counter(), Counter(), Counter(), Counter(), Counter()
    ready = 0
    for e in entries:
        r = publish_readiness(e, known_headwords=known, reviewed=False)
        b = [x["code"] for x in r["blocking"]]
        wn = [x["code"] for x in r["warnings"]]
        a: List[str] = []
        if _pos_mismatch(e):
            a.append("POS_DEFINITION_MISMATCH")
        ez = e.get("easy_example")
        if ez and not uses_word(ez, e.get("headword") or "", e.get("word_family") or []):
            a.append("EASY_EXAMPLE_LACKS_WORD")
        ipa = e.get("phonetic") or ""
        if ipa and not (e.get("phonetic_us") or e.get("phonetic_uk")):
            if UK_IPA.search(ipa):
                a.append("IPA_UK_MARKERS")
            if US_IPA.search(ipa):
                a.append("IPA_US_MARKERS")
        if len(e.get("meanings") or []) < 2:
            a.append("SINGLE_SENSE_ONLY")
        if not e.get("grammar_patterns"):
            a.append("NO_GRAMMAR_PATTERNS")
        if not e.get("register"):
            a.append("NO_REGISTER")
        op = " ".join((e.get("example") or "").split()[:2]).lower()
        if op and openings[op] >= 5:
            a.append("TEMPLATED_EXAMPLE")
        blocking.update(b)
        warnings.update(wn)
        extra.update(a)
        ready += r["ready"]
        by_status[e.get("status") or "?"] += 1
        by_prov[e.get("provenance") or "?"] += 1
        by_cefr[e.get("cefr") or "none"] += 1
        by_pos[e.get("part_of_speech") or "none"] += 1
        by_type[e.get("entry_type") or "word"] += 1
        per_entry.append({"headword": e.get("headword"), "blocking": b, "warnings": wn, "audit": a})
    return {"source": source, "total": len(entries), "publish_ready_if_reviewed": sum(
        1 for p in per_entry if set(p["blocking"]) <= {"AI_NOT_REVIEWED"}), "publish_ready_now": ready,
            "by_status": dict(by_status), "by_provenance": dict(by_prov), "by_cefr": dict(sorted(by_cefr.items())),
            "by_part_of_speech": dict(by_pos), "by_entry_type": dict(by_type),
            "blocking": dict(blocking), "warnings": dict(warnings), "audit": dict(extra), "entries": per_entry}


def load_sources() -> Dict[str, List[Dict[str, Any]]]:
    from seed_data import WORDS
    from expression_content import EXPRESSIONS
    bank = json.load(open(os.path.join(BACKEND, "word_bank.json"), encoding="utf-8"))
    seed = [{**w, "status": "PUBLISHED", "provenance": "CURATED"} for w in WORDS]
    bank = [{**w, "status": "REVIEW", "provenance": "AI_GENERATED"} for w in bank]
    expr = [{**w, "status": "REVIEW", "provenance": "AI_GENERATED"} for w in EXPRESSIONS]   # corrected in 7.1
    from content_batches import WORD_BATCHES, PROVENANCE
    out = {"seed_data.WORDS": seed, "word_bank.json": bank, "expression_content.EXPRESSIONS": expr}
    for name, items in WORD_BATCHES.items():
        out[f"content_batches/{name}"] = [{**w, "status": "REVIEW", "provenance": PROVENANCE} for w in items]
    return out


def duplicates(sources: Dict[str, List[Dict[str, Any]]]) -> Dict[str, List[str]]:
    where = defaultdict(list)
    for name, items in sources.items():
        for e in items:
            where[normalize_headword(e.get("headword"))].append(name)
    return {k: v for k, v in where.items() if len(v) > 1}


def run() -> Dict[str, Any]:
    src = load_sources()
    out = {name: audit(items, name) for name, items in src.items()}
    dups = duplicates(src)
    for rep in out.values():
        for p in rep["entries"]:
            if normalize_headword(p["headword"]) in dups:
                p["audit"].append("DUPLICATE_HEADWORD")
                rep["audit"]["DUPLICATE_HEADWORD"] = rep["audit"].get("DUPLICATE_HEADWORD", 0) + 1
    return {"sources": out, "duplicates": dups}


def markdown(r: Dict[str, Any]) -> str:
    lines = ["# Content quality report", "",
             "Generated by `python backend/tools/content_audit.py --markdown` from the repository (not a database).",
             "Re-run it after editing content; the counts below are exact for the commit that contains this file.", ""]
    for name, rep in r["sources"].items():
        lines += [f"## {name}", "", f"- Entries: **{rep['total']}**",
                  f"- Publishable now (gate passes): **{rep['publish_ready_now']}**",
                  f"- Would pass once a person reviews it (only `AI_NOT_REVIEWED` blocks): "
                  f"**{rep['publish_ready_if_reviewed']}**",
                  f"- CEFR: {', '.join(f'{k} {v}' for k, v in rep['by_cefr'].items())}",
                  f"- Part of speech: {', '.join(f'{k} {v}' for k, v in sorted(rep['by_part_of_speech'].items()))}",
                  f"- Entry types: {', '.join(f'{k} {v}' for k, v in rep['by_entry_type'].items())}", "",
                  "| Check | Kind | Entries |", "|---|---|---|"]
        for kind, counts in (("blocking", rep["blocking"]), ("warning", rep["warnings"]), ("audit", rep["audit"])):
            for code, n in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])):
                lines.append(f"| `{code}` | {kind} | {n} |")
        flagged = [p for p in rep["entries"] if set(p["audit"]) & {"POS_DEFINITION_MISMATCH", "EASY_EXAMPLE_LACKS_WORD",
                                                                  "DUPLICATE_HEADWORD"}]
        if flagged:
            lines += ["", "Entries to fix first:", ""]
            for p in flagged[:40]:
                codes = sorted(set(p["audit"]) & {"POS_DEFINITION_MISMATCH", "EASY_EXAMPLE_LACKS_WORD", "DUPLICATE_HEADWORD"})
                lines.append(f"- {p['headword']}: {', '.join(codes)}")
        lines.append("")
    if r["duplicates"]:
        lines += ["## Duplicates across sources", ""] + [f"- {k}: {', '.join(v)}" for k, v in sorted(r["duplicates"].items())] + [""]
    return "\n".join(lines)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--markdown", action="store_true")
    a = ap.parse_args()
    res = run()
    if a.markdown:
        print(markdown(res))
    else:
        print(json.dumps({k: {kk: vv for kk, vv in v.items() if kk != "entries"} for k, v in res["sources"].items()},
                         indent=2))
