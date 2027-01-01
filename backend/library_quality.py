"""Deterministic quality checks for library content (pure; tests/test_content_library.py).

Runs on top of the publish gates (scenarios.readiness, expressions.comparison_readiness) and
adds what those do not check:

- database limits the gates do not repeat (title, objective, context and summary lengths), so an
  import never fails on a table CHECK;
- surface checks of every learner-visible sentence: starts with a capital letter, quote or digit,
  ends with sentence punctuation, no doubled spaces or doubled words ("the the"), balanced
  brackets and quotes;
- exercise structure: one blank per fill-in prompt, distinct options, the right option is an
  option, an explanation, and the answer-leakage rule (answer_leak.check_question): the right
  option must not be printed in the prompt;
- comparison examples: every example sentence uses its word.

These are not a grammar checker: they catch typing and structure faults, not every grammar
error. Editorial review stays required before publishing (AI_NOT_REVIEWED in the gates).
"""
from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List

import answer_leak

BLANK = "____"
_START = re.compile(r"^[\"'\u201c\u2018(]?[A-Z0-9\u00a3$\u20ac]")
_END = re.compile(r"[.?!\u2026][\"'\u201d\u2019)]*$|[\"'\u201d\u2019]$")
_DOUBLE_WORD = re.compile(r"\b([A-Za-z]+) \1\b", re.I)
_SIGN_OFF = re.compile(r"^(?:(?:kind|best|warm|warmest)\s+(?:regards|wishes)|best|cheers|regards|yours\s+(?:faithfully|sincerely|truly)|sincerely|many thanks|thanks)\b", re.I)
_ALLOWED_DOUBLE = {"that that", "had had", "very very", "no no", "bye bye", "so so", "far far"}


def sentence_problems(text: str, where: str) -> List[str]:
    t = text or ""
    out = []
    if not t.strip():
        return [f"{where}: empty"]
    if t != t.strip() or "  " in t:
        out.append(f"{where}: extra spaces")
    if not _START.match(t.strip()):
        out.append(f"{where}: does not start with a capital letter")
    if not _END.search(t.strip()):
        out.append(f"{where}: does not end with sentence punctuation")
    m = _DOUBLE_WORD.search(t)
    if m and m.group(0).lower() not in _ALLOWED_DOUBLE:
        out.append(f"{where}: repeated word '{m.group(0)}'")
    if t.count("(") != t.count(")"):
        out.append(f"{where}: unbalanced brackets")
    if t.count("\u201c") != t.count("\u201d") or t.count('"') % 2:
        out.append(f"{where}: unbalanced quotes")
    return out


def _exercise_problems(q: Dict[str, Any], where: str, needs_blank: bool) -> List[str]:
    out = []
    opts = q.get("options") or []
    ans = q.get("answer")
    if not (isinstance(ans, int) and not isinstance(ans, bool) and 0 <= ans < len(opts)):
        return [f"{where}: answer is not one of the options"]
    if len({str(o).strip().lower() for o in opts}) != len(opts):
        out.append(f"{where}: options repeat")
    prompt = str(q.get("prompt") or "")
    if needs_blank and prompt.count(BLANK) != 1:
        out.append(f"{where}: needs exactly one blank")
    if not str(q.get("explanation") or "").strip():
        out.append(f"{where}: no explanation")
    else:
        out += sentence_problems(q["explanation"], f"{where} explanation")
    # the answer-leakage rule for exercises with a fixed answer index: the right option must not
    # be printed in the prompt (same token-aware matching as answer_leak.check_question)
    right = answer_leak.tokens(str(opts[ans]))
    stem = answer_leak.tokens(prompt)
    if right and len(right) <= len(stem) and any(stem[i:i + len(right)] == right for i in range(len(stem) - len(right) + 1)) \
            and not (len(right) == 1 and right[0] in answer_leak._STOP):
        out.append(f"{where}: the right option is printed in the prompt")
    return out


def scenario_problems(s: Dict[str, Any]) -> List[str]:
    import scenarios as sc
    out = []
    r = sc.readiness({**s, "provenance": "CURATED"})
    out += [f"gate: {b['code']}" for b in r["blocking"]]
    if not (1 <= len(s.get("title") or "") <= 120):
        out.append("title length")
    if not (1 <= len(s.get("objective") or "") <= 300):
        out.append("objective length")
    if not (1 <= len(s.get("context") or "") <= 1200):
        out.append("context length")
    out += sentence_problems(s.get("objective") or "", "objective")
    out += sentence_problems(s.get("context") or "", "context")
    for i, d in enumerate(s.get("dialogue") or []):
        problems = sentence_problems(d.get("text") or "", f"dialogue {i + 1}")
        if _SIGN_OFF.match(d.get("text") or ""):          # "Kind regards, Ravi Shah" has no full stop
            problems = [p for p in problems if "sentence punctuation" not in p]
        out += problems
    for i, q in enumerate(s.get("questions") or []):
        out += _exercise_problems(q, f"question {i + 1}", needs_blank=False)
    for i, t in enumerate(s.get("response_tasks") or []):
        out += sentence_problems(t.get("model_answer") or "", f"reply {i + 1} model answer")
    return out


def comparison_problems(c: Dict[str, Any]) -> List[str]:
    import content_quality as cq
    import expressions as ex
    out = []
    r = ex.comparison_readiness({**c, "provenance": "CURATED"})
    out += [f"gate: {b['code']}" for b in r["blocking"]]
    if not (3 <= len(c.get("title") or "") <= 120):
        out.append("title length")
    if not (10 <= len(c.get("summary") or "") <= 600):
        out.append("summary length")
    out += sentence_problems(c.get("summary") or "", "summary")
    for it in c.get("items") or []:
        hw = it.get("headword") or ""
        for j, e in enumerate(it.get("examples") or [it.get("example")]):
            out += sentence_problems(e or "", f"{hw} example {j + 1}")
            if not cq.uses_word(e, hw, pos=it.get("part_of_speech")):
                out.append(f"{hw} example {j + 1}: does not use '{hw}'")
        if not str(it.get("meaning") or "").strip():
            out.append(f"{hw}: no meaning")
    for i, q in enumerate(c.get("questions") or []):
        out += _exercise_problems(q, f"question {i + 1}", needs_blank=True)
    for i, e in enumerate(c.get("typical_errors") or []):
        out += sentence_problems(e.get("wrong") or "", f"mistake {i + 1} wrong")
        out += sentence_problems(e.get("right") or "", f"mistake {i + 1} right")
    return out


def summarize(records: Iterable[Dict[str, Any]], kind: str) -> Dict[str, Any]:
    fn = scenario_problems if kind == "scenarios" else comparison_problems
    bad = {}
    total = 0
    for r in records:
        total += 1
        p = fn(r)
        if p:
            bad[r["id"]] = p
    return {"total": total, "with_problems": len(bad), "problems": bad}
