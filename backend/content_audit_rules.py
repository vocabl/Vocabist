"""Phase 5 vocabulary audit rules (pure, deterministic, read-only; no AI, no I/O).

Each rule returns findings in one evidence format:

    {"source", "id", "canonical_key", "headword", "field", "code", "excerpt",
     "problem", "why", "evidence", "suggestion", "confidence", "severity", "automatable"}

Confidence: high (a clear structural, factual or mechanical error), medium (likely, but
context matters), low (an editorial signal). Severity: critical, high, medium, low.

These checks find what a program can find (empty fields, duplicates, invalid labels, broken
or circular relations, formatting). They cannot prove that a definition is accurate; that
needs an editor. Editorial findings are recorded separately (docs/product/PHASE_5_CONTENT_FINDINGS.md).
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from typing import Any, Dict, Iterable, List, Optional, Sequence

from content_quality import ipa_problems, uses_word
from vocab_schema import canonical_id, normalize_headword

CEFR_VALUES = ("A1", "A2", "B1", "B2", "C1", "C2")
POS_VALUES = ("noun", "verb", "adjective", "adverb", "preposition", "conjunction", "pronoun", "determiner",
              "interjection", "phrasal verb", "idiom", "expression", "phrase", "collocation")
RELATION_FIELDS = ("synonyms", "antonyms", "related", "confusing_words")
TEXT_FIELDS = ("simple_definition", "example", "easy_example", "easy_meaning", "detailed_definition",
               "usage_notes", "common_mistakes", "mnemonic")
DEF_MIN_WORDS, DEF_MAX_WORDS = 3, 40
# Exams aimed at advanced learners. A1/A2 words tagged with them are unsupported claims.
ADVANCED_EXAMS = ("gre", "gmat", "sat")
SEVERITY_ORDER = {"critical": 0, "high": 1, "medium": 2, "low": 3}


def _rel_headwords(word: Dict[str, Any], field: str) -> List[str]:
    out = []
    rel = word.get("relations") if isinstance(word.get("relations"), dict) else {}
    for v in list(word.get(field) or []) + list(rel.get(field) or []):
        h = v.get("headword") if isinstance(v, dict) else v
        if isinstance(h, str) and h.strip():
            out.append(h.strip())
    return out


def _excerpt(v: Any, n: int = 90) -> str:
    s = v if isinstance(v, str) else repr(v)
    s = " ".join(s.split())
    return s if len(s) <= n else s[: n - 1] + "…"


def _finding(src: str, w: Dict[str, Any], field: str, code: str, excerpt: Any, problem: str, why: str, *,
             confidence: str, severity: str, automatable: bool, suggestion: str = "", evidence: str = "") -> Dict[str, Any]:
    hw = str(w.get("headword") or "")
    return {
        "source": src, "id": w.get("id") or canonical_id(hw), "canonical_key": normalize_headword(hw),
        "headword": hw, "field": field, "code": code, "excerpt": _excerpt(excerpt) if excerpt is not None else "",
        "problem": problem, "why": why, "evidence": evidence or "deterministic check (content_audit_rules.py)",
        "suggestion": suggestion, "confidence": confidence, "severity": severity, "automatable": automatable,
    }


def _ends_sentence(s: str) -> bool:
    return bool(re.search(r"[.!?…][\"'”’)]?$", s.strip()))


def entry_findings(src: str, w: Dict[str, Any], *, all_keys: Optional[set] = None,
                   frequency_rank: Optional[Dict[str, int]] = None) -> List[Dict[str, Any]]:
    """Deterministic findings for one entry."""
    out: List[Dict[str, Any]] = []
    f = lambda *a, **k: out.append(_finding(src, w, *a, **k))  # noqa: E731
    hw = str(w.get("headword") or "").strip()
    key = normalize_headword(hw)
    pos = str(w.get("part_of_speech") or "").strip().lower()
    cefr = w.get("cefr")
    d = str(w.get("simple_definition") or "")
    ex = str(w.get("example") or "")
    family = list(w.get("word_family") or [])

    # --- required fields and empty values
    if not hw:
        f("headword", "MISSING_HEADWORD", None, "no headword", "the entry cannot be shown or found",
          confidence="high", severity="critical", automatable=False)
    if not d.strip():
        f("simple_definition", "MISSING_DEFINITION", None, "no definition", "a learner cannot learn the meaning",
          confidence="high", severity="critical", automatable=False)
    if not ex.strip():
        f("example", "MISSING_EXAMPLE", None, "no example sentence", "usage is not shown",
          confidence="high", severity="high", automatable=False)
    for fld in TEXT_FIELDS:
        v = w.get(fld)
        if isinstance(v, str) and v and not v.strip():
            f(fld, "BLANK_TEXT", v, f"{fld} is only whitespace", "shows as an empty section",
              confidence="high", severity="medium", automatable=True, suggestion="store null instead")
        elif isinstance(v, str) and v != v.strip() or isinstance(v, str) and "  " in v:
            f(fld, "WHITESPACE", v, f"{fld} has leading/trailing or double spaces", "formatting",
              confidence="high", severity="low", automatable=True, suggestion="collapse spaces")

    # --- labels
    if cefr is not None and cefr not in CEFR_VALUES:
        f("cefr", "INVALID_CEFR", cefr, "not one of A1–C2", "level filters and plans skip it",
          confidence="high", severity="high", automatable=False)
    if not cefr:
        f("cefr", "MISSING_CEFR", None, "no level", "level filters and plans skip it",
          confidence="high", severity="medium", automatable=False)
    if pos and pos not in POS_VALUES:
        f("part_of_speech", "INVALID_POS", pos, "not a recognised part of speech", "questions and labels use it",
          confidence="high", severity="medium", automatable=False)
    meanings = [m for m in (w.get("meanings") or []) if isinstance(m, dict)]
    if meanings and pos and str(meanings[0].get("part_of_speech") or "").lower() not in ("", pos):
        f("meanings", "FIRST_SENSE_POS_DIFFERS", meanings[0].get("part_of_speech"),
          f"first sense is '{meanings[0].get('part_of_speech')}' but the entry says '{pos}'",
          "the label and the first meaning disagree", confidence="high", severity="medium", automatable=False)
    if meanings and d.strip() and (meanings[0].get("definition") or "").strip() not in ("", d.strip()):
        f("meanings", "FIRST_SENSE_DIFFERS_FROM_DEFINITION", meanings[0].get("definition"),
          "the first sense is not the main definition", "two different 'main' meanings are shown",
          confidence="medium", severity="low", automatable=False)

    # --- definition
    if d.strip():
        n = len(d.split())
        if " " not in key and uses_word(_defining_part(d, hw), hw, ()):
            f("simple_definition", "CIRCULAR_DEFINITION", d, "the definition uses the headword (or a form of it)",
              "a learner who does not know the word cannot understand it", confidence="medium", severity="medium",
              automatable=False, suggestion="define it without the word itself")
        if n < DEF_MIN_WORDS:
            f("simple_definition", "DEFINITION_TOO_SHORT", d, f"{n} word(s)",
              "may be too vague to teach the meaning (fine for simple opposites such as 'not difficult')",
              confidence="low", severity="low", automatable=False)
        if n > DEF_MAX_WORDS:
            f("simple_definition", "DEFINITION_TOO_LONG", d, f"{n} words", "hard to read for a learner",
              confidence="low", severity="low", automatable=False)
        if pos == "verb" and " " not in key and not re.match(r"(to |if you |when you |you )", d.strip().lower()) \
                and not d.strip().lower().startswith(key):
            f("simple_definition", "VERB_DEFINED_AS_NON_VERB", d, "a verb definition that does not start 'to …'",
              "the definition may describe a different part of speech", confidence="medium", severity="medium",
              automatable=False)
        if pos in ("noun", "adjective", "adverb") and d.strip().lower().startswith("to "):
            f("simple_definition", "NON_VERB_DEFINED_AS_VERB", d, f"a {pos} defined like a verb ('to …')",
              "the definition describes a different part of speech", confidence="high", severity="high",
              automatable=False)

    # --- examples
    if ex.strip():
        if not uses_word(ex, hw, family, pos=pos):
            f("example", "EXAMPLE_LACKS_WORD", ex, "the example does not use the word", "it cannot show usage",
              confidence="high", severity="high", automatable=False)
        if not _ends_sentence(ex):
            f("example", "EXAMPLE_NOT_A_SENTENCE", ex, "does not end with . ! or ?", "formatting",
              confidence="high", severity="low", automatable=True, suggestion="add the final full stop")
        if ex.strip()[:1].islower():
            f("example", "EXAMPLE_LOWERCASE_START", ex, "starts with a lower-case letter", "formatting",
              confidence="high", severity="low", automatable=True)
        ez = str(w.get("easy_example") or "")
        if ez.strip() and normalize_headword(ez) == normalize_headword(ex):
            f("easy_example", "EASY_EXAMPLE_SAME_AS_EXAMPLE", ez, "the easy example repeats the example",
              "no second context is given", confidence="high", severity="low", automatable=False)
        if d.strip() and len(set(_words(d)) & set(_words(ex))) >= max(6, int(0.7 * len(set(_words(d))))):
            f("example", "EXAMPLE_REPEATS_DEFINITION", ex, "the example mostly repeats the definition",
              "it does not show a real context", confidence="medium", severity="medium", automatable=False)

    # --- IPA
    for fld in ("phonetic", "phonetic_us", "phonetic_uk"):
        p = ipa_problems(w.get(fld))
        if p:
            f(fld, "MALFORMED_IPA", w.get(fld), p, "a wrong transcription teaches the wrong sound",
              confidence="high", severity="high", automatable=False)

    # --- relations
    rels = {fld: _rel_headwords(w, fld) for fld in RELATION_FIELDS}
    for fld, items in rels.items():
        keys = [normalize_headword(x) for x in items]
        if key and key in keys:
            f(fld, "SELF_RELATION", hw, f"the word is listed in its own {fld}", "circular and meaningless",
              confidence="high", severity="medium", automatable=True, suggestion=f"remove '{hw}' from {fld}")
        dup = [k for k, c in Counter(keys).items() if c > 1]
        if dup:
            f(fld, "DUPLICATE_RELATION", ", ".join(dup), f"listed twice in {fld}", "duplicate links",
              confidence="high", severity="low", automatable=True, suggestion="keep one")
        if all_keys is not None:
            missing = [x for x, k in zip(items, keys) if k and k not in all_keys]
            if missing:
                f(fld, "RELATION_TARGET_NOT_IN_CONTENT", ", ".join(missing[:6]),
                  f"{len(missing)} {fld} target(s) are not entries in this content",
                  "shown as text, not as a link (not an error)", confidence="high", severity="low", automatable=False)
    fam = [normalize_headword(x) for x in family if isinstance(x, str)]
    if key and key in fam:
        f("word_family", "SELF_RELATION", hw, "the word is listed in its own word family", "circular and meaningless",
          confidence="high", severity="low", automatable=True, suggestion=f"remove '{hw}' from word_family")
    dupf = [k for k, c in Counter(fam).items() if c > 1]
    if dupf:
        f("word_family", "DUPLICATE_RELATION", ", ".join(dupf), "listed twice in word_family", "duplicate links",
          confidence="high", severity="low", automatable=True, suggestion="keep one")
    both = set(map(normalize_headword, rels["synonyms"])) & set(map(normalize_headword, rels["antonyms"]))
    if both:
        f("antonyms", "SYNONYM_ALSO_ANTONYM", ", ".join(sorted(both)), "the same word is a synonym and an antonym",
          "contradictory", confidence="high", severity="high", automatable=False)

    # --- exam claims
    exams = [str(x).lower() for x in (w.get("exam_relevance") or [])]
    adv = [x for x in exams if x in ADVANCED_EXAMS]
    if cefr in ("A1", "A2") and adv:
        f("exam_relevance", "BASIC_WORD_TAGGED_ADVANCED_EXAM", ", ".join(adv),
          f"a {cefr} word is tagged as {', '.join(x.upper() for x in adv)} vocabulary",
          "an unsupported exam claim: these lists target advanced vocabulary", confidence="high",
          severity="medium", automatable=True, suggestion=f"remove {', '.join(adv)}")

    # --- level versus frequency (a signal only, never proof)
    if frequency_rank is not None and " " not in key and cefr in CEFR_VALUES:
        r = frequency_rank.get(key)
        if cefr in ("A1", "A2") and r is None:
            f("cefr", "BASIC_LEVEL_BUT_RARE", cefr, f"{cefr}, but not among the 10,000 most frequent words",
              "may be too advanced for the level", confidence="low", severity="low", automatable=False,
              evidence="frequency list given with --frequency-list (rank not found)")
        if cefr in ("C1", "C2") and r is not None and r <= 1500:
            f("cefr", "ADVANCED_LEVEL_BUT_VERY_COMMON", cefr, f"{cefr}, but frequency rank {r}",
              "may be easier than the level says (the advanced sense may still justify it)",
              confidence="low", severity="low", automatable=False,
              evidence=f"frequency list given with --frequency-list (rank {r})")
    return out


FRAME_VERBS = ("is", "are", "means", "mean", "refers", "describes", "feels", "has", "does", "was")


def _defining_part(d: str, hw: str) -> str:
    """The definition without a leading frame that names the word: "To afford something means
    ...", "An alternative is ...", "Someone who is calm feels ...". Learner dictionaries define
    in full sentences like these; only a later use of the word is circular."""
    toks = d.split()
    for i, t in enumerate(toks[:6]):
        if uses_word(t, hw, ()):
            rest = toks[i + 1:]
            for j, r in enumerate(rest[:4]):
                if r.lower().strip(",") in FRAME_VERBS:
                    return " ".join(rest[j + 1:])
            return " ".join(rest)
    return d


def _words(s: str) -> List[str]:
    return [t for t in re.findall(r"[a-z']+", (s or "").lower()) if len(t) > 3]


INFLECTIONS = (("ies", "y"), ("es", ""), ("s", ""), ("ed", ""), ("ed", "e"), ("ing", ""), ("ing", "e"),
               ("er", ""), ("est", ""), ("ier", "y"), ("iest", "y"))


def collection_findings(sources: Dict[str, Sequence[Dict[str, Any]]]) -> List[Dict[str, Any]]:
    """Findings that need the whole collection: duplicates and inflected headwords."""
    out: List[Dict[str, Any]] = []
    where: Dict[str, List[tuple]] = defaultdict(list)
    examples: Dict[str, List[tuple]] = defaultdict(list)
    for src, items in sources.items():
        for w in items:
            k = normalize_headword(w.get("headword"))
            if k:
                where[k].append((src, w))
            e = normalize_headword(w.get("example"))
            if e:
                examples[e].append((src, w))
    for k, hits in where.items():
        if len(hits) > 1:
            poses = {str(w.get("part_of_speech") or "").lower() for _, w in hits}
            same = len(poses) == 1
            for src, w in hits:
                out.append(_finding(src, w, "headword", "DUPLICATE_HEADWORD", w.get("headword"),
                                    f"'{k}' appears {len(hits)} times ({', '.join(s for s, _ in hits)})",
                                    "two entries for one word split progress" if same else
                                    "may be a homonym or a second part of speech: check before merging",
                                    confidence="high" if same else "medium", severity="medium", automatable=False,
                                    suggestion="never merge automatically; an editor decides"))
    for e, hits in examples.items():
        if len(hits) > 1:
            for src, w in hits:
                out.append(_finding(src, w, "example", "DUPLICATE_EXAMPLE", w.get("example"),
                                    f"the same example is used by {len(hits)} entries", "one context taught twice",
                                    confidence="high", severity="low", automatable=False))
    keys = set(where)
    for k, hits in where.items():
        if " " in k:
            continue
        for suf, rep in INFLECTIONS:
            if k.endswith(suf) and len(k) - len(suf) >= 3:
                base = k[: -len(suf)] + rep
                if base in keys and base != k:
                    for src, w in hits:
                        out.append(_finding(src, w, "headword", "INFLECTED_HEADWORD", w.get("headword"),
                                            f"looks like a form of '{base}', which is also an entry",
                                            "an ordinary inflection should not be a separate headword",
                                            confidence="low", severity="low", automatable=False,
                                            suggestion="check; keep only if it has its own meaning"))
                    break
    return out


def summarize(findings: Iterable[Dict[str, Any]]) -> Dict[str, Any]:
    findings = list(findings)
    by = {k: Counter(x[k] for x in findings) for k in ("code", "severity", "confidence", "source")}
    entries = {(x["source"], x["canonical_key"]) for x in findings}
    return {"findings": len(findings), "entries_with_findings": len(entries),
            **{f"by_{k}": dict(sorted(v.items(), key=lambda kv: (SEVERITY_ORDER.get(kv[0], 9), -kv[1], kv[0])))
               for k, v in by.items()}}
