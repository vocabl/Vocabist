"""Publish readiness for vocabulary entries (pure, deterministic, no AI, no I/O).

content_validation.validate_word checks that a record is well formed. This module
adds the teaching-quality rules a word must pass before learners see it:

  blocking (the publish endpoints refuse the word):
    MISSING_EXAMPLE         no example sentence
    EXAMPLE_LACKS_WORD      the example does not use the word (or a form of it)
    INVALID_IPA             an IPA string is not /.../ or [...] or contains digits,
                            capital Latin letters or spelling punctuation
    MALFORMED_COLLOCATIONS  collocations is not a list of short phrases with the word
    MALFORMED_CONTEXTUAL_EXAMPLES  contextual_examples entries are not {sentence, context}
                            with a sentence that uses the word
    RELATION_CONFLICT       the same word is listed as a synonym and an antonym (or as an
                            antonym and a related word)
    AI_NOT_REVIEWED         AI-generated content needs an explicit human review flag
                            (reviewed=true from the publish request)

  warnings (shown to the editor; publishing is allowed):
    MISSING_COLLOCATIONS, FEW_EXAMPLES, CIRCULAR_DEFINITION,
    PRONUNCIATION_ACCENT_UNVERIFIED (US and UK IPA identical, or only an IPA with no
    accent), RELATION_OVERLAP (synonym also listed as confusing word),
    RELATION_UNRESOLVED (relation headword not in the word bank, when known),
    FAMILY_INCLUDES_WORD, CHECK_NOUN_ANTONYMS (a noun with antonyms: often a contrast,
    not an opposite, in generated content)
"""
from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List, Optional, Set

from vocab_schema import normalize_headword

IPA_RE = re.compile(r"^(/[^/]{1,60}/|\[[^\[\]]{1,60}\])$")
IPA_FORBIDDEN = re.compile(r"[0-9A-Z!?;\"_]")
WORD_RE = re.compile(r"[a-z]+(?:['’-][a-z]+)*")
COLLOCATION_MAX_WORDS = 6
MIN_EXAMPLES = 2


def _tokens(text: Optional[str]) -> List[str]:
    return WORD_RE.findall((text or "").lower())


def _stems(headword: str, family: Iterable[str] = ()) -> Set[str]:
    """Forms that count as "the word" in a sentence: the headword, simple inflections
    (abate -> abates, abated, abating; study -> studies, studied) and listed family."""
    hw = normalize_headword(headword) or ""
    out = {hw}
    if hw.endswith("e"):
        out.add(hw[:-1])
    if hw.endswith("y") and len(hw) > 2:
        out.add(hw[:-1] + "i")
    if len(hw) >= 3 and hw[-1] not in "aeiouwxy" and hw[-2] in "aeiou" and hw[-3] not in "aeiou":
        out.add(hw + hw[-1])                          # stop -> stopped
    for f in family or ():
        k = normalize_headword(f if isinstance(f, str) else (f or {}).get("headword"))
        if k:
            out.add(k)
    return {s for s in out if s}


def uses_word(sentence: Optional[str], headword: str, family: Iterable[str] = ()) -> bool:
    text = (sentence or "").lower()
    if not text:
        return False
    stems = _stems(headword, family)
    if any(" " in s and s in text for s in stems):   # multi-word headwords ("take off")
        return True
    toks = _tokens(text)
    return any(t == s or (t.startswith(s) and len(t) - len(s) <= 4) for t in toks for s in stems if " " not in s)


def _relation_keys(word: Dict[str, Any], fld: str) -> Set[str]:
    rels = word.get("relations") if isinstance(word.get("relations"), dict) else {}
    entries = rels.get(fld) if rels.get(fld) is not None else word.get(fld)
    out = set()
    for e in entries or []:
        hw = e if isinstance(e, str) else (e or {}).get("headword") if isinstance(e, dict) else None
        k = normalize_headword(hw)
        if k:
            out.add(k)
    return out


def _circular(definition: str, headword: str) -> bool:
    hw = normalize_headword(headword) or ""
    if not hw or " " in hw:
        return False
    toks = _tokens(definition)
    # COBUILD-style full-sentence definitions name the word once at the start ("A class
    # is ...", "To study means ...", "Someone who is calm ..."); that is not circular.
    # Naming it again, or only inside the explanation, is.
    positions = [i for i, t in enumerate(toks) if t == hw]
    return len(positions) >= 2 or (len(positions) == 1 and positions[0] > 5)


def ipa_problems(value: Any) -> Optional[str]:
    if value in (None, ""):
        return None
    if not isinstance(value, str):
        return "not text"
    v = value.strip()
    if not IPA_RE.match(v):
        return "must be written between slashes /.../ or brackets [...]"
    if IPA_FORBIDDEN.search(v[1:-1]):
        return "contains digits, capital letters or punctuation that IPA does not use"
    return None


def publish_readiness(word: Dict[str, Any], *, known_headwords: Optional[Set[str]] = None,
                      reviewed: bool = False) -> Dict[str, Any]:
    blocking: List[Dict[str, str]] = []
    warnings: List[Dict[str, str]] = []

    def block(code, fld, msg):
        blocking.append({"code": code, "field": fld, "message": msg})

    def warn(code, fld, msg):
        warnings.append({"code": code, "field": fld, "message": msg})

    hw = str(word.get("headword") or "")
    family = list(word.get("word_family") or [])

    # examples
    example = (word.get("example") or "").strip()
    if not example:
        block("MISSING_EXAMPLE", "example", "an example sentence is required")
    elif not uses_word(example, hw, family):
        block("EXAMPLE_LACKS_WORD", "example", f"the example does not use '{hw}'")
    ctx = word.get("contextual_examples")
    n_examples = (1 if example else 0) + (1 if (word.get("easy_example") or "").strip() else 0)
    if ctx not in (None, []):
        ok = isinstance(ctx, list)
        for e in ctx if ok else []:
            if not isinstance(e, dict) or not isinstance(e.get("sentence"), str) \
                    or not uses_word(e["sentence"], hw, family) \
                    or (e.get("context") is not None and not isinstance(e.get("context"), str)):
                ok = False
                break
        if not ok:
            block("MALFORMED_CONTEXTUAL_EXAMPLES", "contextual_examples",
                  "each contextual example needs a sentence that uses the word and an optional context label")
        else:
            n_examples += len(ctx)
    if n_examples < MIN_EXAMPLES:
        warn("FEW_EXAMPLES", "contextual_examples", f"only {n_examples} example(s); learners need at least {MIN_EXAMPLES}")

    # collocations
    col = word.get("collocations")
    if col in (None, []):
        warn("MISSING_COLLOCATIONS", "collocations", "no collocations (common word partners)")
    elif not isinstance(col, list) or any(
            not isinstance(c, str) or not c.strip() or len(c.split()) < 2
            or len(c.split()) > COLLOCATION_MAX_WORDS or not uses_word(c, hw, family) for c in col):
        block("MALFORMED_COLLOCATIONS", "collocations",
              f"collocations must be phrases of 2-{COLLOCATION_MAX_WORDS} words that contain the word")

    # definition
    definition = (word.get("simple_definition") or "").strip()
    if definition and _circular(definition, hw):
        warn("CIRCULAR_DEFINITION", "simple_definition", f"the definition uses '{hw}' to explain itself")

    # pronunciation
    pron = word.get("pronunciation") if isinstance(word.get("pronunciation"), dict) else {}
    ipas = {"phonetic": word.get("phonetic"), "phonetic_us": word.get("phonetic_us"),
            "phonetic_uk": word.get("phonetic_uk"), "pronunciation.ipa": pron.get("ipa")}
    for acc in ("us", "uk"):
        a = pron.get(acc) if isinstance(pron.get(acc), dict) else {}
        ipas[f"pronunciation.{acc}.ipa"] = a.get("ipa")
    for fld, v in ipas.items():
        p = ipa_problems(v)
        if p:
            block("INVALID_IPA", fld, f"{fld} {p}")
    def accent_ipa(acc):
        a = pron.get(acc)
        return word.get(f"phonetic_{acc}") or (a.get("ipa") if isinstance(a, dict) else None)
    us, uk = accent_ipa("us"), accent_ipa("uk")
    if us and uk and us == uk:
        warn("PRONUNCIATION_ACCENT_UNVERIFIED", "pronunciation",
             "US and UK IPA are identical; check that both accents really match")
    elif not us and not uk and (word.get("phonetic") or pron.get("ipa")):
        warn("PRONUNCIATION_ACCENT_UNVERIFIED", "pronunciation",
             "the IPA has no accent; add US and UK forms")

    # relations
    syn, ant = _relation_keys(word, "synonyms"), _relation_keys(word, "antonyms")
    rel, conf = _relation_keys(word, "related"), _relation_keys(word, "confusing_words")
    for k in sorted(syn & ant):
        block("RELATION_CONFLICT", "antonyms", f"'{k}' is listed as both a synonym and an antonym")
    for k in sorted(ant & rel):
        block("RELATION_CONFLICT", "related", f"'{k}' is listed as both an antonym and a related word")
    for k in sorted(syn & conf):
        warn("RELATION_OVERLAP", "confusing_words", f"'{k}' is listed as a synonym and a confusing word")
    hw_key = normalize_headword(hw)
    fam = {normalize_headword(f if isinstance(f, str) else (f or {}).get("headword")) for f in family}
    if hw_key and hw_key in fam:
        warn("FAMILY_INCLUDES_WORD", "word_family", f"the word family lists '{hw}' itself")
    if ant and str(word.get("part_of_speech") or "").lower() == "noun":
        warn("CHECK_NOUN_ANTONYMS", "antonyms",
             "most nouns have no true antonym; check that these are opposites, not just contrasts")
    if known_headwords is not None:
        for k in sorted((syn | ant | rel) - known_headwords):
            warn("RELATION_UNRESOLVED", "relations", f"'{k}' is not in the word bank yet")

    # provenance
    prov = str(word.get("provenance") or "").upper()
    if prov == "AI_GENERATED" and not (reviewed or word.get("human_reviewed")):
        block("AI_NOT_REVIEWED", "provenance", "AI-generated content must be reviewed by a person before publishing")

    return {"ready": not blocking, "blocking": blocking, "warnings": warnings}
