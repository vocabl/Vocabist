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
    CHECK_NOUN_ANTONYMS (a noun with antonyms: often a contrast, not an opposite, in
    generated content), FAMILY_INFLECTION (a plural or -ed/-ing form listed as family)

  also blocking: FAMILY_INCLUDES_WORD, SELF_SYNONYM, SELF_RELATION (the word in its own
    antonyms, related or confused words), NON_ENGLISH_TEXT (relations or
    collocations containing non-English characters, e.g. a stray CJK character)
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
    """The headword and listed family members, normalised (inflections: word_forms)."""
    out = {normalize_headword(headword) or ""}
    for f in family or ():
        k = normalize_headword(f if isinstance(f, str) else (f or {}).get("headword"))
        if k:
            out.add(k)
    return {s for s in out if s}


IRREGULAR = {
    "be": {"was", "were", "been", "is", "are", "am"}, "bring": {"brought"}, "break": {"broke", "broken"},
    "buy": {"bought"}, "come": {"came"}, "do": {"did", "done", "does"}, "feel": {"felt"}, "find": {"found"},
    "get": {"got", "gotten"}, "give": {"gave", "given"}, "go": {"went", "gone", "goes"}, "have": {"had", "has"},
    "keep": {"kept"}, "know": {"knew", "known"}, "leave": {"left"}, "lend": {"lent"}, "make": {"made"},
    "meet": {"met"}, "put": {"put"}, "run": {"ran"}, "say": {"said", "says"}, "see": {"saw", "seen"},
    "send": {"sent"}, "set": {"set"}, "speak": {"spoke", "spoken"}, "take": {"took", "taken"},
    "tell": {"told"}, "think": {"thought"}, "write": {"wrote", "written"},
    "begin": {"began", "begun"}, "choose": {"chose", "chosen"}, "drive": {"drove", "driven"},
    "eat": {"ate", "eaten"}, "fall": {"fell", "fallen"}, "fly": {"flew", "flown"}, "forget": {"forgot", "forgotten"},
    "freeze": {"froze", "frozen"}, "grow": {"grew", "grown"}, "hold": {"held"}, "lead": {"led"}, "lose": {"lost"},
    "pay": {"paid"}, "rise": {"rose", "risen"}, "sell": {"sold"}, "sit": {"sat"}, "sleep": {"slept"},
    "spend": {"spent"}, "stand": {"stood"}, "teach": {"taught"}, "understand": {"understood"}, "win": {"won"},
    "wear": {"wore", "worn"},
    "bite": {"bit", "bitten"}, "hide": {"hid", "hidden"}, "ride": {"rode", "ridden"}, "shake": {"shook", "shaken"},
    "steal": {"stole", "stolen"}, "swim": {"swam", "swum"}, "sing": {"sang", "sung"}, "ring": {"rang", "rung"},
    "drink": {"drank", "drunk"}, "sink": {"sank", "sunk"}, "wake": {"woke", "woken"}, "tear": {"tore", "torn"},
    "throw": {"threw", "thrown"}, "blow": {"blew", "blown"}, "draw": {"drew", "drawn"}, "show": {"shown"},
    "fight": {"fought"}, "catch": {"caught"}, "hang": {"hung"}, "hear": {"heard"}, "mean": {"meant"},
    "deal": {"dealt"}, "feed": {"fed"}, "lay": {"laid"}, "light": {"lit"}, "dig": {"dug"}, "stick": {"stuck"},
    "strike": {"struck"}, "swing": {"swung"}, "bend": {"bent"}, "build": {"built"}, "seek": {"sought"},
    "sweep": {"swept"}, "weep": {"wept"}, "shoot": {"shot"}, "slide": {"slid"}, "spin": {"spun"},
    "swear": {"swore", "sworn"}, "bear": {"bore", "borne", "born"}, "beat": {"beaten"}, "become": {"became"},
    "forgive": {"forgave", "forgiven"}, "arise": {"arose", "arisen"}, "withdraw": {"withdrew", "withdrawn"},
    "undergo": {"underwent", "undergone"}, "overcome": {"overcame"}, "learn": {"learnt"}, "burn": {"burnt"},
    "dream": {"dreamt"}, "spell": {"spelt"}, "lie": {"lay", "lain"}, "will": {"would"}, "can": {"could"},
    "shall": {"should"}, "may": {"might"},
    # irregular plurals of nouns in the word bank
    "phenomenon": {"phenomena"}, "criterion": {"criteria"}, "analysis": {"analyses"}, "hypothesis": {"hypotheses"},
    "child": {"children"}, "person": {"people"}, "man": {"men"}, "woman": {"women"}, "foot": {"feet"},
    "tooth": {"teeth"}, "mouse": {"mice"}, "goose": {"geese"},
}
MAX_SEPARATION = 3       # words allowed between verb and particle ("turn the music down")


_VOWELS = "aeiou"
_ADJ_POS = ("adjective", "adj", "adj.", "adverb", "adv", "adv.")
# -er / -est are inflections only for adjectives and adverbs (fast -> faster, fastest). For any other
# word they make a different word (develop -> developer, teach -> teacher, farm -> farmer).
_COMPARATIVE_IRREGULAR = {"good": {"better", "best"}, "bad": {"worse", "worst"}, "well": {"better", "best"},
                          "far": {"farther", "further", "farthest", "furthest"}, "little": {"less", "least"},
                          "many": {"more", "most"}, "much": {"more", "most"}}
_F_PLURAL_EXCEPTIONS = {"roof", "chief", "belief", "proof", "cliff", "safe", "chef"}


def _is_adjective(pos: Optional[str]) -> bool:
    return str(pos or "").strip().lower() in _ADJ_POS


def _cvc(w: str) -> bool:
    """Ends consonant-vowel-consonant (stop, plan, big): the last letter may double."""
    return len(w) >= 3 and w[-1] not in _VOWELS + "wxy" and w[-2] in _VOWELS and w[-3] not in _VOWELS


def word_forms(word: str, pos: Optional[str] = None) -> Set[str]:
    """The word itself and its inflections: the same word, never a derivative.

    * every word: plural / third person (-s, -es, -ies, -ves), past (-ed, -d, -ied, doubled
      consonant, -cked), -ing (e dropped, ie -> ying, doubled consonant) and irregular forms.
      Nouns keep the verb endings because many headwords are both (book -> booked).
    * adjectives and adverbs only: comparative and superlative (-er, -est, -ier, -iest).
    * never: -er agent nouns, -ment, -ness, -ly, -tion or any other derivational suffix, and
      never an arbitrary longer word that merely starts with the headword (developer,
      development, catch for cat)."""
    w = normalize_headword(word) or ""
    if not w or " " in w:
        return {w} if w else set()
    out = {w} | set(IRREGULAR.get(w, ()))
    # -s / -es / -ies / -ves
    if w.endswith(("s", "x", "z", "ch", "sh", "o")):
        out.add(w + "es")
    out.add(w + "s")
    if w.endswith("y") and len(w) > 2 and w[-2] not in _VOWELS:
        out.add(w[:-1] + "ies")
    if w not in _F_PLURAL_EXCEPTIONS:
        if w.endswith("fe"):
            out.add(w[:-2] + "ves")
        elif w.endswith("f"):
            out.add(w[:-1] + "ves")
    # -ed / -ing
    if w.endswith("ie"):
        out |= {w + "d", w[:-2] + "ying"}
    elif w.endswith("ee") or w.endswith(("ye", "oe")):
        out |= {w + "d", w + "ing"}
    elif w.endswith("e"):
        out |= {w + "d", w[:-1] + "ing"}
    elif w.endswith("y") and len(w) > 2 and w[-2] not in _VOWELS:
        out |= {w[:-1] + "ied", w + "ing"}
    elif w.endswith("c"):
        out |= {w + "ed", w + "ing", w + "ked", w + "king"}
    else:
        out |= {w + "ed", w + "ing"}
        # doubling depends on stress (stop -> stopped, visit -> visited) and spelling variety
        # (travelled / traveled), so both spellings count; only real words appear in sentences
        if _cvc(w) or (w.endswith("l") and len(w) >= 3 and w[-2] in _VOWELS):
            out |= {w + w[-1] + "ed", w + w[-1] + "ing"}
    if _is_adjective(pos):
        out |= _COMPARATIVE_IRREGULAR.get(w, set())
        if w.endswith("e"):
            out |= {w + "r", w + "st"}
        elif w.endswith("y") and len(w) > 2 and w[-2] not in _VOWELS:
            out |= {w[:-1] + "ier", w[:-1] + "iest"}
        else:
            out |= {w + "er", w + "est"}
            if _cvc(w):
                out |= {w + w[-1] + "er", w + w[-1] + "est"}
    return out


_NEGATIVE_CONTRACTIONS = {"can't": "can", "cannot": "can", "won't": "will", "shan't": "shall"}
_CLITICS = {"'ll": "will", "'ve": "have", "'re": "be", "'m": "be", "'d": "would"}
# Second halves of closed compounds that keep the headword's meaning ("barefoot" for "bare",
# "weekday" for "week"). Deliberately a short list of common nouns: an open rule ("the rest is any
# English word") would accept carpet for car and manage for man.
_COMPOUND_TAILS = ("foot", "feet", "ball", "room", "book", "work", "time", "day", "days", "night", "light",
                   "side", "where", "thing", "body", "house", "land", "line", "way", "board", "yard",
                   "ground", "boat", "ship", "shop", "town", "place", "point", "word", "self", "bike", "cycle")


def _token_variants(tok: str) -> Set[str]:
    """The token and what it stands for: without a possessive ('s, s'), a negative contraction
    (can't -> can, isn't -> is) or a clitic (I'll -> I + will, she's -> she)."""
    t = tok.replace("’", "'")
    out = {t}
    if t in _NEGATIVE_CONTRACTIONS:
        out.add(_NEGATIVE_CONTRACTIONS[t])
    elif t.endswith("n't") and len(t) > 3:
        out.add(t[:-3])                               # isn't -> is, doesn't -> does, haven't -> have
    if t.endswith("'s") or t.endswith("s'"):
        out.add(t[:-2] if t.endswith("'s") else t[:-1])
    for clitic, full in _CLITICS.items():
        if t.endswith(clitic) and len(t) > len(clitic):
            out |= {t[:-len(clitic)], full}
    return {v.rstrip("'") for v in out if v}


def _form_of(tok: str, word: str, pos: Optional[str] = None) -> bool:
    """Whether a sentence token is `word` or one of its inflections (see word_forms).

    Also counted: the same word with a possessive or contraction (teacher's, can't), a part
    of a hyphenated compound ("well-developed", "long-term"), the whole compound when it is
    the headword ("check-in"), and a closed compound with a common second half (_COMPOUND_TAILS:
    "barefoot" for "bare"). Never a longer word that merely starts with the headword."""
    w = normalize_headword(word) or ""
    if not tok or not w:
        return False
    forms = word_forms(w, pos)
    variants = _token_variants(tok)
    if variants & forms:
        return True
    for t in variants:
        if "-" in t and "-" not in w and any(part in forms for part in t.split("-") if part):
            return True
        if len(w) >= 3 and t.startswith(w) and t[len(w):] in _COMPOUND_TAILS:
            return True
    return False


def _uses_phrase(toks: List[str], words: List[str]) -> bool:
    """First word in any form, then the rest in order; up to MAX_SEPARATION words may sit
    between the first and second word (an object), the remaining words are consecutive."""
    for i, t in enumerate(toks):
        # a phrase that starts with "in" / "on" also appears fused: "get into hot water"
        if not (_form_of(t, words[0]) or (len(words) > 1 and (words[0], t) in (("in", "into"), ("on", "onto")))):
            continue
        for gap in range(0, MAX_SEPARATION + 1):
            j = i + 1 + gap
            if toks[j:j + len(words) - 1] == words[1:]:
                return True
    return False


def uses_word(sentence: Optional[str], headword: str, family: Iterable[str] = (), *,
              pos: Optional[str] = None) -> bool:
    """Whether `sentence` uses `headword`: the word or an inflection of it (word_forms), an
    irregular form ("went" for "go"), a phrasal verb with its object inside ("gave it up"), or
    a listed `family` member (or its inflections). A longer word that only starts with the
    headword does not count: "developer" and "development" do not use "develop".
    `pos` (the headword's part of speech) enables comparatives for adjectives ("faster")."""
    text = (sentence or "").lower().replace("’", "'")
    if not text:
        return False
    stems = _stems(headword, family)
    # multi-word headwords and family entries written out in full ("take off"), as whole words:
    # "take office" does not use "take off"
    if any(" " in s and re.search(r"(?<![a-z'-])" + re.escape(s) + r"(?![a-z-])", text) for s in stems):
        return True
    hw = normalize_headword(headword) or ""
    if " " in hw:
        # within one clause: "Turn left, then go down" does not use "turn down"
        return any(_uses_phrase(_tokens(c), hw.split()) for c in re.split(r"[,.;:!?()\n]", text))
    toks = _tokens(text)
    if any(_form_of(t, hw, pos) for t in toks):
        return True
    fam = {normalize_headword(f if isinstance(f, str) else (f or {}).get("headword")) for f in family or ()}
    return any(_form_of(t, f) for t in toks for f in fam if f and " " not in f)


LATIN_TEXT = re.compile(r"[a-z0-9][a-z0-9'’ .\-]*")


def _inflections(hw: str, pos: str) -> Set[str]:
    """Regular inflections (noun plurals; verb -s and -ed forms): the same word, not a
    family member. -ing forms are not flagged: many are established nouns (learning,
    opening) and belong to the family."""
    if not hw or " " in hw:
        return set()
    pos = pos.lower()
    out = set()
    if pos == "noun":
        out |= {hw + "s", hw + "es"} | ({hw[:-1] + "ies"} if hw.endswith("y") else set())
    if pos == "verb":
        base = hw[:-1] if hw.endswith("e") else hw
        out |= {hw + "s", hw + "es", hw + "ed", hw + "d", base + "ed"}
        if hw.endswith("y"):
            out |= {hw[:-1] + "ied", hw[:-1] + "ies"}
        if len(hw) >= 3 and hw[-1] not in "aeiouwxy" and hw[-2] in "aeiou" and hw[-3] not in "aeiou":
            out |= {hw + hw[-1] + "ed"}
    return out - {hw}


def _raw_texts(word: Dict[str, Any], fld: str) -> Set[str]:
    """Entries of a relation (or collocation) field as written, before normalisation."""
    rels = word.get("relations") if isinstance(word.get("relations"), dict) else {}
    entries = rels.get(fld) if rels.get(fld) is not None else word.get(fld)
    out = set()
    for e in entries or []:
        t = e if isinstance(e, str) else (e or {}).get("headword") if isinstance(e, dict) else None
        if isinstance(t, str) and t.strip():
            out.add(t)
    return out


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
    wpos = word.get("part_of_speech")       # adjectives: comparatives count ("cheaper" for "cheap")

    # examples
    example = (word.get("example") or "").strip()
    if not example:
        block("MISSING_EXAMPLE", "example", "an example sentence is required")
    elif not uses_word(example, hw, family, pos=wpos):
        block("EXAMPLE_LACKS_WORD", "example", f"the example does not use '{hw}'")
    ctx = word.get("contextual_examples")
    n_examples = (1 if example else 0) + (1 if (word.get("easy_example") or "").strip() else 0)
    if ctx not in (None, []):
        ok = isinstance(ctx, list)
        for e in ctx if ok else []:
            if not isinstance(e, dict) or not isinstance(e.get("sentence"), str) \
                    or not uses_word(e["sentence"], hw, family, pos=wpos) \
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
    if col in (None, []) and (word.get("entry_type") or "word") in ("word", "phrasal_verb"):
        warn("MISSING_COLLOCATIONS", "collocations", "no collocations (common word partners)")
    elif not isinstance(col, list) or any(
            not isinstance(c, str) or not c.strip() or len(c.split()) < 2
            or len(c.split()) > COLLOCATION_MAX_WORDS or not uses_word(c, hw, family, pos=wpos) for c in col):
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
        block("FAMILY_INCLUDES_WORD", "word_family", f"the word family lists '{hw}' itself")
    infl = sorted(f for f in fam if f and f in _inflections(hw_key, str(word.get("part_of_speech") or "")))
    if infl:
        warn("FAMILY_INFLECTION", "word_family",
             f"{', '.join(infl)}: an inflection of '{hw}', not a different word of the family")
    for fld in ("synonyms", "antonyms", "related", "word_family", "collocations"):
        bad = sorted(k for k in _raw_texts(word, fld) if not LATIN_TEXT.fullmatch(k.strip().lower()))
        if bad:
            block("NON_ENGLISH_TEXT", fld, f"{fld} contains text that is not English words: {', '.join(bad)}")
    for k in sorted(syn & {hw_key}):
        block("SELF_SYNONYM", "synonyms", f"'{hw}' is listed as its own synonym")
    for fld in ("antonyms", "related", "confusing_words"):
        if hw_key and hw_key in {normalize_headword(t) for t in _raw_texts(word, fld)}:
            block("SELF_RELATION", fld, f"'{hw}' is listed in its own {fld.replace('_', ' ')}")
    if ant and str(word.get("part_of_speech") or "").lower() == "noun":
        warn("CHECK_NOUN_ANTONYMS", "antonyms",
             "most nouns have no true antonym; check that these are opposites, not just contrasts")
    if known_headwords is not None:
        for k in sorted((syn | ant | rel) - known_headwords):
            warn("RELATION_UNRESOLVED", "relations", f"'{k}' is not in the word bank yet")

    # phrasal verbs, idioms, expressions (migration 023)
    from expressions import expression_problems
    for prob in expression_problems(word):
        block(prob["code"], prob["field"], prob["message"])

    # provenance
    prov = str(word.get("provenance") or "").upper()
    if prov == "AI_GENERATED" and not (reviewed or word.get("human_reviewed")):
        block("AI_NOT_REVIEWED", "provenance", "AI-generated content must be reviewed by a person before publishing")

    return {"ready": not blocking, "blocking": blocking, "warnings": warnings}


# --------------------------------------------------------------------------- new word fields
REGISTERS = {"formal", "neutral", "informal", "technical"}
DOMAINS = {"everyday", "work", "business", "education", "academic", "travel", "social", "technology",
           "science", "health", "society", "emotions", "writing", "reading"}


def model_field_problems(word: Dict[str, Any]) -> List[Dict[str, str]]:
    """register / grammar_patterns / domains (migration 021), when present."""
    out = []
    reg = word.get("register")
    if reg not in (None, "") and reg not in REGISTERS:
        out.append({"code": "INVALID_REGISTER", "field": "register",
                    "message": f"register must be one of {sorted(REGISTERS)}"})
    pats = word.get("grammar_patterns")
    if pats not in (None, []):
        hw = str(word.get("headword") or "")
        if not isinstance(pats, list) or any(
                not isinstance(p, str) or not (2 <= len(p.split()) <= 8) or not uses_word(p, hw, word.get("word_family") or [])
                for p in pats):
            out.append({"code": "MALFORMED_GRAMMAR_PATTERNS", "field": "grammar_patterns",
                        "message": "grammar patterns are short phrases with the word, e.g. 'decide to do something'"})
    doms = word.get("domains")
    if doms not in (None, []) and (not isinstance(doms, list) or any(d not in DOMAINS for d in doms)):
        out.append({"code": "INVALID_DOMAIN", "field": "domains", "message": f"domains must be from {sorted(DOMAINS)}"})
    return out


# --------------------------------------------------------------------------- articles
CEFR_LEVELS = ("A1", "A2", "B1", "B2", "C1", "C2")
ARTICLE_WORDS = {"A1": (60, 160), "A2": (70, 200), "B1": (70, 240), "B2": (90, 300), "C1": (90, 340), "C2": (90, 360)}


def article_readiness(article: Dict[str, Any], *, topics: Optional[Set[str]] = None,
                      reviewed: bool = False) -> Dict[str, Any]:
    """Publish gate for reading articles (same idea as publish_readiness for words)."""
    blocking: List[Dict[str, str]] = []
    warnings: List[Dict[str, str]] = []

    def block(code, fld, msg):
        blocking.append({"code": code, "field": fld, "message": msg})

    def warn(code, fld, msg):
        warnings.append({"code": code, "field": fld, "message": msg})

    body = str(article.get("body") or "")
    low = " ".join(body.lower().split())
    level = article.get("level")
    if not str(article.get("title") or "").strip():
        block("MISSING_TITLE", "title", "a title is required")
    if level not in CEFR_LEVELS:
        block("INVALID_LEVEL", "level", f"level must be one of {CEFR_LEVELS}")
    if topics is not None and article.get("topic") not in topics:
        block("INVALID_TOPIC", "topic", "topic must be an existing topic")
    n = len(body.split())
    lo, hi = ARTICLE_WORDS.get(level, (60, 400))
    if not lo <= n <= hi:
        block("BODY_LENGTH", "body", f"{n} words; {level or 'this'} articles should have {lo}-{hi}")
    if not str(article.get("excerpt") or "").strip():
        warn("MISSING_EXCERPT", "excerpt", "an introduction helps learners choose")

    qs = article.get("questions")
    if not isinstance(qs, list):
        block("MALFORMED_QUESTIONS", "questions", "questions must be a list")
        qs = []
    for i, q in enumerate(qs):
        ok = isinstance(q, dict) and str(q.get("question") or "").strip() and isinstance(q.get("options"), list)
        opts = [str(o).strip() for o in (q.get("options") or [])] if ok else []
        if not ok or not 2 <= len(opts) <= 5 or len(set(o.lower() for o in opts)) != len(opts) or not all(opts) \
                or not isinstance(q.get("answer"), int) or not 0 <= q["answer"] < len(opts) \
                or not str(q.get("explanation") or "").strip():
            block("MALFORMED_QUESTION", f"questions[{i}]",
                  "each question needs text, 2-5 different options, the index of the right one and an explanation")
    if len(qs) < 2:
        warn("FEW_QUESTIONS", "questions", "add at least two comprehension questions")

    for e in article.get("key_expressions") or []:
        if not isinstance(e, str) or " ".join(e.lower().split()) not in low:
            block("EXPRESSION_NOT_IN_TEXT", "key_expressions", f"'{e}' does not appear in the text")
    for v in article.get("vocabulary") or []:
        hw = v.get("headword") if isinstance(v, dict) else None
        if not hw or not str(v.get("note") or "").strip():
            block("MALFORMED_VOCABULARY", "vocabulary", "each vocabulary note needs a headword and a note")
        elif not uses_word(body, hw):
            block("VOCABULARY_NOT_IN_TEXT", "vocabulary", f"'{hw}' does not appear in the text")

    prov = str(article.get("provenance") or "").upper()
    if prov == "AI_GENERATED" and not (reviewed or article.get("human_reviewed")):
        block("AI_NOT_REVIEWED", "provenance", "AI-generated articles must be reviewed by a person before publishing")
    return {"ready": not blocking, "blocking": blocking, "warnings": warnings}
