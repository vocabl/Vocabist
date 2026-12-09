"""Answer-leakage rules for practice questions (pure; tested in tests/test_answer_leak.py).

A question leaks its answer when the learner can find the right choice from the surface of the
text instead of from knowing the word, for example:

- "Which word means: Social describes people meeting, living, or working together?" with
  "social" among the options (the target word is in the stem);
- "What does 'social' mean?" whose right option is the only one that repeats "social";
- a fill-the-blank sentence that still contains "socially" elsewhere;
- "Which sentence uses X correctly?" where only the right sentence contains X.

Matching is token-based, case-insensitive and boundary-aware: a word is found as a whole token
(or a part of a hyphenated token), together with its inflections ("socials", "added",
"studies"), common derivations ("socially", "socialize", "happiness") and, for derived
headwords, its root ("unhappy" → "happy", "carefully" → "careful"). Unrelated words that
merely contain the letters are not matched ("art" does not match "article", "can" does not
match "canal").

`clean_definition` turns a self-referencing definition into a usable one when a simple, safe
rewrite exists ("Social describes …" → "used to describe …", "X means …" → "…"); otherwise the
caller must use another stored definition or no definition at all.
"""
from __future__ import annotations

import re
import unicodedata
from functools import lru_cache
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

_TOKEN = re.compile(r"[a-z0-9]+(?:['-][a-z0-9]+)*")
PARTICLES = {"about", "across", "after", "along", "around", "away", "back", "by", "down", "for", "forward",
             "in", "into", "off", "on", "onto", "out", "over", "round", "through", "to", "up", "upon", "with"}
# a few frequent irregular forms (definitions rarely need more)
IRREGULAR = {
    "be": {"am", "is", "are", "was", "were", "been", "being"}, "have": {"has", "had", "having"},
    "do": {"does", "did", "done", "doing"}, "go": {"goes", "went", "gone", "going"},
    "make": {"made"}, "take": {"took", "taken"}, "give": {"gave", "given"}, "get": {"got", "gotten"},
    "come": {"came"}, "see": {"saw", "seen"}, "know": {"knew", "known"}, "think": {"thought"},
    "buy": {"bought"}, "bring": {"brought"}, "find": {"found"}, "tell": {"told"}, "say": {"said"},
    "leave": {"left"}, "feel": {"felt"}, "keep": {"kept"}, "hold": {"held"}, "write": {"wrote", "written"},
    "speak": {"spoke", "spoken"}, "break": {"broke", "broken"}, "choose": {"chose", "chosen"},
    "begin": {"began", "begun"}, "run": {"ran"}, "lend": {"lent"}, "spend": {"spent"}, "send": {"sent"},
    "build": {"built"}, "teach": {"taught"}, "catch": {"caught"}, "fall": {"fell", "fallen"},
    "forget": {"forgot", "forgotten"}, "grow": {"grew", "grown"}, "lose": {"lost"}, "pay": {"paid"},
    "sell": {"sold"}, "understand": {"understood"}, "win": {"won"}, "child": {"children"},
    "person": {"people"}, "man": {"men"}, "woman": {"women"}, "good": {"better", "best"},
    "bad": {"worse", "worst"},
}
DERIV_SUFFIXES = ("ly", "ness", "ity", "ize", "ise", "ized", "ised", "izes", "ises", "izing", "ising", "ization",
                  "isation", "ist", "ists", "ism", "ment", "ments", "er", "ers", "al", "ally", "ful", "less",
                  "able", "ible", "ation", "ations", "ion", "ions", "ive", "ance", "ence", "ship", "hood")
INFL_SUFFIXES = ("s", "es", "ed", "d", "ing", "er", "est", "'s")
PREFIXES = ("un", "dis", "in", "im", "il", "ir", "mis", "non", "re", "over", "under", "pre", "de", "anti", "inter")
_STOP = {"the", "a", "an", "of", "to", "and", "or", "in", "on", "for", "with", "that", "is", "it", "be", "as",
         "at", "by", "from", "this", "you", "your", "something", "someone", "somebody", "people", "person", "thing"}


def norm(text: str) -> str:
    t = unicodedata.normalize("NFKC", text or "").lower()
    t = t.replace("\u2019", "'").replace("\u2018", "'").replace("\u2010", "-").replace("\u2011", "-").replace("\u2013", " ")
    return t


def tokens(text: str) -> List[str]:
    """Word tokens; a possessive "'s" is dropped ("society's" → "society")."""
    out = []
    for t in _TOKEN.findall(norm(text)):
        if t.endswith("'s"):
            t = t[:-2]
        out.append(t.strip("'"))
    return [t for t in out if t]


def _token_parts(tok: str) -> List[str]:
    return [tok] + ([p for p in tok.split("-") if p] if "-" in tok else [])


def _attach(stem: str, suffix: str) -> List[str]:
    """stem + suffix with the usual spelling changes (drop e, y → i, double a final consonant)."""
    out = [stem + suffix]
    vowel = suffix[0] in "aeiouy"
    if stem.endswith("e") and vowel:
        out.append(stem[:-1] + suffix)
    if stem.endswith("y") and len(stem) > 2 and stem[-2] not in "aeiou" and suffix[0] != "i":
        out.append(stem[:-1] + "i" + suffix)
    if (vowel and len(stem) > 2 and stem[-1] not in "aeiouwxy" and stem[-2] in "aeiou"
            and (len(stem) < 3 or stem[-3] not in "aeiou")):
        out.append(stem + stem[-1] + suffix)
    if suffix == "ly" and stem.endswith("le"):
        out.append(stem[:-1] + "y")                   # simple → simply
    if suffix == "ly" and stem.endswith("ic"):
        out.append(stem + "ally")                     # basic → basically
    return out


@lru_cache(maxsize=4096)
def variants(word: str) -> frozenset:
    """The word, its inflections and (for words of 4+ letters) common derivations."""
    w = norm(word).strip()
    if not w:
        return frozenset()
    out = {w}
    for s in INFL_SUFFIXES:
        out.update(_attach(w, s.lstrip("'")) if s != "'s" else [w])
    if len(w) >= 4:
        for s in DERIV_SUFFIXES:
            out.update(_attach(w, s))
    out.update(IRREGULAR.get(w, ()))
    return frozenset(out)


@lru_cache(maxsize=4096)
def roots(word: str) -> frozenset:
    """Roots a derived word is built from ("unhappy" → "happy", "socially" → "social",
    "happiness" → "happy"), only when the root has 4+ letters and is not a function word."""
    w = norm(word).strip()
    found = set()
    for p in PREFIXES:
        if w.startswith(p) and len(w) - len(p) >= 4:
            found.add(w[len(p):])
    for s in sorted(DERIV_SUFFIXES + ("ly",), key=len, reverse=True):
        if w.endswith(s) and len(w) - len(s) >= 4:
            stem = w[: -len(s)]
            found.update({stem, stem + "e"})
            if stem.endswith("i"):
                found.add(stem[:-1] + "y")
            if len(stem) > 4 and stem[-1] == stem[-2]:
                found.add(stem[:-1])
    found -= _STOP
    found.discard(w)
    return frozenset(r for r in found if len(r) >= 4)


def _match_single(word: str, toks: Sequence[str], with_roots: bool) -> Optional[str]:
    forms = variants(word)
    rts = roots(word) if with_roots else frozenset()
    root_forms = set()
    for r in rts:
        root_forms.update(variants(r) if len(r) >= 5 else {r, r + "s"})
    w = norm(word).strip()
    for t in toks:
        for part in _token_parts(t):
            if part == w:
                return "exact"
            if part in forms:
                return "variant"
            if part in root_forms:
                return "root"
    return None


def mention(text: str, headword: str, with_roots: bool = True) -> Optional[str]:
    """How `text` mentions `headword`: 'exact', 'variant', 'root' or None. Multiword headwords
    ("look after", "by and large") match as a phrase whose first word may be inflected; a
    two-word phrasal verb also matches with up to two words between ("put it off")."""
    if not text or not headword:
        return None
    toks = tokens(text)
    hw = tokens(headword)
    if not toks or not hw:
        return None
    if len(hw) == 1:
        return _match_single(hw[0], toks, with_roots)
    first = variants(hw[0])
    rest = hw[1:]
    gap = 2 if (len(hw) == 2 and hw[1] in PARTICLES) else 0
    for i, t in enumerate(toks):
        if t != hw[0] and t not in first:
            continue
        for g in range(gap + 1):
            seg = toks[i + 1 + g: i + 1 + g + len(rest)]
            if len(seg) == len(rest) and all(a == b or (j == len(rest) - 1 and a in variants(b)) for j, (a, b) in enumerate(zip(seg, rest))):
                return "exact" if t == hw[0] and g == 0 else "variant"
    return None


def same_word(a: str, b: str) -> bool:
    """True if two option texts are the same word or forms of one another ("social" / "socially")."""
    ta, tb = tokens(a), tokens(b)
    if not ta or not tb:
        return False
    if len(ta) == 1 and len(tb) == 1:
        x, y = ta[0], tb[0]
        return x == y or x in variants(y) or y in variants(x) or x in roots(y) or y in roots(x)
    return ta == tb


# --------------------------------------------------------------------------- definitions
_Q = r"[\"'\u201c\u201d\u2018\u2019]?"


def _rewrites(hw: str) -> List[Tuple[re.Pattern, str]]:
    h = r"(?:%s)" % "|".join(sorted((re.escape(v) for v in variants(hw)), key=len, reverse=True))
    lead = rf"^\s*(?:the\s+(?:word\s+|term\s+)?|to\s+|a\s+|an\s+)?{_Q}{h}{_Q}"
    return [
        (re.compile(lead + r"\s*(?:\([^)]*\)\s*)?(?:describes|is\s+used\s+to\s+describe|is\s+a\s+word\s+for|describes\s+something\s+that)\s+(.+)$", re.I),
         r"used to describe \1"),
        (re.compile(lead + r"\s+(?:means|meaning|refers\s+to|is\s+defined\s+as)\s+(.+)$", re.I), r"\1"),
        (re.compile(lead + r"\s+(?:is|are)\s+((?:a|an|the|when|something|someone|somebody|used|very|not|having|relating|connected|done|made|full|able)\b.+)$", re.I), r"\1"),
        (re.compile(lead + r"(?:\s+(?:something|someone|somebody|sth|sb))?\s+(?:is\s+)?to\s+(.+)$", re.I), r"to \1"),
        (re.compile(lead + r"\s*[:\u2013\u2014-]\s*(.+)$", re.I), r"\1"),
    ]


def clean_definition(definition: str, headword: str) -> Optional[str]:
    """The definition if it does not mention the headword; a safe rewrite of a definition that
    only names the headword at its start; otherwise None (do not use it in a question)."""
    d = " ".join((definition or "").split())
    if not d or not headword:
        return None
    if not mention(d, headword):
        return d
    for rx, repl in _rewrites(headword):
        m = rx.match(d)
        if not m:
            continue
        out = rx.sub(repl, d, count=1).strip()
        out = out[:1].lower() + out[1:] if out[:2] != out[:2].upper() else out
        if len(tokens(out)) >= 2 and not mention(out, headword):
            return out
    return None


def question_definition(word: Dict) -> Optional[str]:
    """The first stored definition that can be shown in a question without naming the word:
    simple definition, then the definitions of each meaning (same part of speech first), then
    the easy meaning and the detailed definition. None if every one names the word."""
    hw = word.get("headword") or ""
    pos = word.get("part_of_speech")
    meanings = [m for m in (word.get("meanings") or []) if isinstance(m, dict) and m.get("definition")]
    meanings.sort(key=lambda m: 0 if m.get("part_of_speech") in (None, pos) else 1)
    for cand in [word.get("simple_definition")] + [m["definition"] for m in meanings] + [
            word.get("easy_meaning"), word.get("detailed_definition")]:
        if isinstance(cand, str) and cand.strip():
            c = clean_definition(cand, hw)
            if c:
                return c
    return None


# --------------------------------------------------------------------------- whole questions
# Answer is the target word: the target must not be visible before answering.
HEADWORD_ANSWER_MODES = {"word_recognition", "spelling", "fill_blank", "sentence_completion", "collocation",
                         "confusing_words", "listening_choice", "listening_spelling", "listening_sentence"}
# The stem names the target on purpose ("What does X mean?"); the options must not give it away.
STEM_NAMES_TARGET = {"multiple_choice", "context_choice", "true_false", "definition_recall", "synonym_select",
                     "antonym_select", "word_usage", "word_family", "sentence_usage"}


def _visible_stem(q: Dict) -> str:
    parts = [q.get("prompt") or ""]
    if q.get("hint") and q.get("mode") not in ("spelling",):        # spelling shows the first letter on purpose
        parts.append(str(q["hint"]))
    if q.get("why"):
        parts.append(str(q["why"]))
    return "\n".join(parts)


def _strip_quoted_target(prompt: str, hw: str) -> str:
    for o, c in (("\u201c", "\u201d"), ('"', '"'), ("'", "'")):
        prompt = prompt.replace(f"{o}{hw}{c}", " ")
    return prompt


def check_question(q: Dict, headword: Optional[str] = None) -> List[str]:
    """Leak codes for a built question (empty = safe). Uses only what the question carries,
    so it can also check stored session items."""
    hw = headword or q.get("headword") or ""
    mode = q.get("mode") or ""
    answer = str(q.get("answer") if q.get("answer") is not None else q.get("correct_answer") or "")
    options = [str(o) for o in (q.get("options") or [])]
    codes: List[str] = []
    if not hw:
        return codes
    stem = _visible_stem(q)
    if mode in HEADWORD_ANSWER_MODES:
        if mention(stem, hw):
            codes.append("target_in_stem")
        if any(tokens(o) != tokens(answer) and same_word(o, answer) for o in options):
            codes.append("option_is_form_of_answer")
    elif mode in STEM_NAMES_TARGET:
        # the stem names the target on purpose; only a definition shown in it must not name it again
        if mode == "true_false":
            shown = (q.get("prompt") or "").split("means:", 1)[-1]
            if mention(shown, hw):
                codes.append("target_in_stem_text")
        if options and answer and mode not in ("synonym_select", "antonym_select", "word_family"):
            right = [o for o in options if tokens(o) == tokens(answer)]
            if right and mention(right[0], hw):
                codes.append("target_in_correct_option")
                if not any(mention(o, hw) for o in options if tokens(o) != tokens(answer)):
                    codes.append("only_correct_option_names_target")
        if mode in ("definition_recall",) and mention(answer, hw):
            codes.append("target_in_answer_definition")
    # any mode: the correct answer must not be printed in the stem (beyond the quoted target)
    if answer and mode not in ("true_false", "listening_spelling", "spelling") and len(tokens(answer)) >= 1:
        rest = _strip_quoted_target(stem, hw) if mode in STEM_NAMES_TARGET else stem
        at = tokens(answer)
        st = tokens(rest)
        if at and len(at) <= len(st) and any(st[i:i + len(at)] == at for i in range(len(st) - len(at) + 1)) \
                and not (mode in STEM_NAMES_TARGET and at == tokens(hw)):
            if not (len(at) == 1 and at[0] in _STOP):
                codes.append("answer_in_stem")
    return sorted(set(codes))


def leak_free(q: Dict, headword: Optional[str] = None) -> bool:
    return not check_question(q, headword)
