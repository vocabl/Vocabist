"""Answer-leakage audit: every practice question the engine can build, before and after the fix.

    python tools/answer_leak_audit.py                      # repository content (no database)
    python tools/answer_leak_audit.py --database           # published words in the configured database
    python tools/answer_leak_audit.py --json out.json --markdown out.md --preview corrections.json

For every word and every scored question mode it builds the question twice:

- **before**: with the engine as it was at `--before-ref` (default b46a3ba, the last commit
  without the fix), loaded from git, without leak checks;
- **after**: with the current engine (stored definitions that name the word are rewritten or
  not used; every built question passes answer_leak.check_question, otherwise it is not built).

It counts leaked questions by rule, definitions that name their own word, definitions with no
usable form (human review), wrong options that are forms of the answer, and writes a correction
*preview* (proposed definition text per word). It never writes to a database: `--database` only
reads published words through the API's repository, like the API does when it builds a session.
"""
from __future__ import annotations

import argparse
import asyncio
import importlib.util
import json
import os
import subprocess
import sys
import types
from collections import Counter
from typing import Any, Dict, List, Optional

HERE = os.path.dirname(os.path.abspath(__file__))
BACKEND = os.path.dirname(HERE)
sys.path.insert(0, BACKEND)

import answer_leak as al  # noqa: E402
import practice_engine as pe  # noqa: E402
from vocab_schema import normalize_headword  # noqa: E402

SCORED_MODES = [m for m in pe._BUILDERS if m not in pe.UNSCORED_MODES]


def _old_engine(ref: str) -> Optional[types.ModuleType]:
    try:
        src = subprocess.run(["git", "show", f"{ref}:backend/practice_engine.py"], cwd=BACKEND,
                             capture_output=True, text=True, check=True).stdout
    except Exception:
        return None
    mod = types.ModuleType("practice_engine_before")
    mod.__file__ = "practice_engine_before.py"
    exec(compile(src, mod.__file__, "exec"), mod.__dict__)
    return mod


def repository_words() -> List[Dict[str, Any]]:
    from content_audit import load_sources
    out, seen = [], set()
    for name, items in load_sources().items():
        for w in items:
            key = normalize_headword(w.get("headword"))
            if not key or key in seen:
                continue
            seen.add(key)
            out.append({**w, "id": w.get("id") or key, "_source": name})
    return out


async def database_words() -> List[Dict[str, Any]]:
    from db import get_db
    repo = get_db()
    return [{**w, "_source": "database"} for w in await repo.find_published_words()]


def audit(words: List[Dict[str, Any]], before: Optional[types.ModuleType]) -> Dict[str, Any]:
    pool = words
    r: Dict[str, Any] = {"words": len(words), "modes": SCORED_MODES}
    # definitions
    defs = Counter()
    review, preview, examples_def = [], [], []
    for w in words:
        hw = w.get("headword") or ""
        raw = pe._stored_definition(w)
        if not raw:
            defs["no_definition"] += 1
            continue
        defs["definitions_inspected"] += 1
        kind = al.mention(raw, hw)
        if not kind:
            continue
        defs[f"names_own_word_{kind}"] += 1
        safe = al.question_definition(w)
        cleaned = al.clean_definition(raw, hw)
        if cleaned:
            defs["rewritten_safely"] += 1
            preview.append({"word_id": w["id"], "headword": hw, "field": "simple_definition", "current": raw,
                            "proposed": cleaned, "rule": "leading self-reference removed", "source": w.get("_source")})
        elif safe:
            defs["another_stored_definition_used"] += 1
        else:
            defs["no_safe_definition_human_review"] += 1
            review.append({"word_id": w["id"], "headword": hw, "current": raw, "source": w.get("_source")})
        if len(examples_def) < 15:
            examples_def.append({"headword": hw, "definition": raw, "match": kind, "question_definition": safe})
    r["definitions"] = dict(defs)
    r["human_review"] = review
    r["correction_preview"] = preview
    r["definition_examples"] = examples_def

    # questions
    for label, eng in (("before", before), ("after", pe)):
        if eng is None:
            r[label] = None
            continue
        c, by_mode, ex = Counter(), Counter(), []
        for w in words:
            for mode in SCORED_MODES:
                try:
                    q = eng.build_question(w, mode, pool)
                except Exception:
                    c["build_error"] += 1
                    continue
                if not q:
                    c["not_built"] += 1
                    continue
                c["built"] += 1
                codes = al.check_question(q, w.get("headword"))
                if codes:
                    c["leaked"] += 1
                    by_mode[mode] += 1
                    for code in codes:
                        c[f"rule:{code}"] += 1
                    if len(ex) < 25:
                        ex.append({"word": w.get("headword"), "mode": mode, "codes": codes,
                                   "prompt": q.get("prompt"), "answer": q.get("answer"), "options": q.get("options")})
                # wrong options that point to themselves (a definition naming its own word)
                notes = (q.get("metadata") or {}).get("option_notes") or {}
                for opt, note in notes.items():
                    if "meaning of \u201c" in note:
                        other = note.split("\u201c", 1)[1].split("\u201d", 1)[0]
                        if al.mention(opt, other):
                            c["distractor_names_its_own_word"] += 1
        r[label] = {"counts": dict(c), "leaked_by_mode": dict(by_mode), "examples": ex}
    return r


def authored_checks() -> Dict[str, Any]:
    """Hand-written items: expression practice items and comparison questions (answer printed in
    the sentence before answering)."""
    from expression_content import COMPARISONS, EXPRESSIONS
    out = Counter()
    bad = []
    for e in EXPRESSIONS:
        for kind, it in (e.get("practice_items") or {}).items():
            out["expression_items"] += 1
            right = it["options"][it["answer"]]
            q = {"mode": f"authored_{kind}", "headword": e["headword"], "prompt": it.get("sentence") or "", "answer": right,
                 "options": it["options"]}
            codes = al.check_question(q, e["headword"])
            if codes:
                out["expression_items_leaked"] += 1
                bad.append({"item": f"{e['headword']}:{kind}", "codes": codes})
    for c in COMPARISONS:
        for i, qq in enumerate(c.get("questions") or []):
            out["comparison_questions"] += 1
            right = qq["options"][qq["answer"]]
            q = {"mode": "comparison", "headword": right, "prompt": qq["prompt"], "answer": right, "options": qq["options"]}
            if al.check_question(q, right):
                out["comparison_questions_leaked"] += 1
                bad.append({"item": f"{c['id']}:{i}", "codes": al.check_question(q, right)})
    return {"counts": dict(out), "leaks": bad}


def markdown(r: Dict[str, Any]) -> str:
    b, a = r["before"]["counts"] if r["before"] else {}, r["after"]["counts"]
    lines = [f"# Answer-leakage audit ({r['scope']})", "",
             f"Words: **{r['words']}**; scored modes per word: {len(r['modes'])}.", "",
             "| | Before | After |", "|---|---|---|"]
    for k in ("built", "leaked", "not_built", "distractor_names_its_own_word"):
        lines.append(f"| {k} | {b.get(k, '–')} | {a.get(k, 0)} |")
    rules = sorted({k for k in list(b) + list(a) if k.startswith("rule:")})
    for k in rules:
        lines.append(f"| {k} | {b.get(k, 0)} | {a.get(k, 0)} |")
    lines += ["", "Definitions: " + ", ".join(f"{k} {v}" for k, v in sorted(r["definitions"].items())), ""]
    return "\n".join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--database", action="store_true")
    ap.add_argument("--before-ref", default="b46a3ba")
    ap.add_argument("--json")
    ap.add_argument("--markdown")
    ap.add_argument("--preview")
    a = ap.parse_args(argv)
    words = asyncio.run(database_words()) if a.database else repository_words()
    r = audit(words, _old_engine(a.before_ref))
    r["scope"] = "database (published words, read only)" if a.database else "repository content files"
    r["authored"] = authored_checks()
    if a.json:
        json.dump(r, open(a.json, "w"), indent=1, ensure_ascii=False, default=str)
    if a.preview:
        json.dump({"note": "Preview only: nothing is applied. Review each line before any edit.",
                   "corrections": r["correction_preview"], "human_review": r["human_review"]},
                  open(a.preview, "w"), indent=1, ensure_ascii=False)
    text = markdown(r)
    if a.markdown:
        open(a.markdown, "w").write(text)
    print(text)
    return 1 if (r["after"]["counts"].get("leaked") or 0) else 0


if __name__ == "__main__":
    sys.exit(main())
