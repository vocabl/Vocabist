"""Reading and Learn-from-Text helpers (pure, deterministic; no I/O, no AI).

* normalize_lookup / lookup_candidates: the word a learner tapped, and the dictionary forms
  to try for it ("Studies," -> "studies", then "study"). Apostrophes and hyphens inside a word
  are kept ("well-known", "o'clock"); letters with accents are kept ("café").
* pick_sense: which stored meaning best fits the sentence the word was read in. A simple
  word-overlap score, used only to order meanings; ties keep the first (main) meaning.
* extract_candidates: candidate vocabulary from pasted text, with the sentence each word was
  found in. Grammar words, contractions and names are left out, and inflected forms are merged
  with their base form when both occur.
"""
from __future__ import annotations

import re
import unicodedata
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

MAX_WORD_LEN = 40
APOSTROPHES = "’‘ʼ`´"
# A word: letters (any script), optionally joined by an apostrophe or a hyphen.
WORD_RE = re.compile(r"[^\W\d_]+(?:['’-][^\W\d_]+)*")
CONTRACTION_SUFFIXES = ("n't", "'re", "'ve", "'ll", "'d", "'m")
SENSE_STOP = frozenset("""a an the and or but if of to in on at by for with from as is are was were be been being
this that these those it its it's he she they we you i his her their our your my me him them us not no so
very can could would should will shall may might must do does did have has had there here than then""".split())


def normalize_lookup(word: Any) -> Optional[str]:
    """The tapped token as a lookup key, or None if it holds no word."""
    if not isinstance(word, str):
        return None
    s = unicodedata.normalize("NFC", word).strip().lower()
    for a in APOSTROPHES:
        s = s.replace(a, "'")
    m = WORD_RE.search(s)
    if not m:
        return None
    w = m.group(0)
    return w if 1 <= len(w) <= MAX_WORD_LEN else None


def _lemma_variants(w: str, strict: bool = False) -> List[str]:
    """Possible base forms. strict=True (used to merge extracted words) needs a 3-letter stem
    for -ed/-ing, so "seed" never claims "see"; lookups may try shorter stems ("using" -> "use")."""
    out: List[str] = []
    add = out.append
    if w.endswith("'s"):
        add(w[:-2])
    if w.endswith("ies") and len(w) > 4:
        add(w[:-3] + "y")
    if w.endswith("ied") and len(w) > 4:
        add(w[:-3] + "y")
    if w.endswith(("ches", "shes", "sses", "xes", "zes")):
        add(w[:-2])
    if w.endswith("s") and not w.endswith(("ss", "us", "is")) and len(w) > 3:
        add(w[:-1])
    for suf in ("ing", "ed"):
        if w.endswith(suf) and len(w) - len(suf) >= (3 if strict else 2):
            stem = w[: -len(suf)]
            if len(stem) >= 3 and stem[-1] == stem[-2] and stem[-1] not in "aeiouls":
                add(stem[:-1])                       # stopped -> stop, running -> run
            add(stem)                                # walked -> walk
            add(stem + "e")                          # made-up "smiled" -> smile, "using" -> use
    if w.endswith("ier") and len(w) > 4:
        add(w[:-3] + "y")
    if w.endswith("iest") and len(w) > 5:
        add(w[:-4] + "y")
    return out


def lookup_candidates(norm: str) -> List[str]:
    """The word itself first, then possible base forms (never more than 6)."""
    seen, out = set(), []
    for c in [norm] + _lemma_variants(norm):
        if c and len(c) >= 2 and c not in seen and not c.endswith("'"):
            seen.add(c)
            out.append(c)
    return out[:6]


def _content_tokens(text: str) -> set:
    return {t for t in re.findall(r"[^\W\d_]+", (text or "").lower()) if len(t) > 2 and t not in SENSE_STOP}


def pick_sense(senses: Sequence[Dict[str, Any]], context: Optional[str], headword: str = "") -> Tuple[int, int]:
    """(index, score) of the meaning that shares most content words with the sentence.
    The headword itself does not count. Without a context, or on a tie, the first meaning wins."""
    if not senses:
        return 0, 0
    ctx = _content_tokens(context or "") - _content_tokens(headword)
    if not ctx:
        return 0, 0
    best, best_score = 0, 0
    for i, s in enumerate(senses):
        text = " ".join(str(s.get(k) or "") for k in ("definition", "example", "simple_definition"))
        score = len(ctx & _content_tokens(text))
        if score > best_score:
            best, best_score = i, score
    return best, best_score


SENTENCE_RE = re.compile(r"[^.!?\n]+[.!?]*")


def split_sentences(text: str) -> List[str]:
    return [s.strip() for s in SENTENCE_RE.findall(text or "") if s.strip()]


def _trim(s: str, n: int = 220) -> str:
    s = " ".join(s.split())
    return s if len(s) <= n else s[: n - 1].rstrip() + "…"


def extract_candidates(text: str, stopwords: Iterable[str] = (), limit: int = 60,
                       min_len: int = 4) -> Dict[str, Any]:
    """Candidate words from pasted text, in the order they first appear.

    Returns {"words": [...], "contexts": {word: sentence}, "skipped_names": [...], "truncated": bool}.
    """
    stop = {s.lower() for s in stopwords}
    order: List[str] = []
    contexts: Dict[str, str] = {}
    lower_seen, cap_seen = set(), set()
    for sentence in split_sentences(unicodedata.normalize("NFC", text or "")):
        tokens = list(WORD_RE.finditer(sentence))
        for i, m in enumerate(tokens):
            raw = m.group(0)
            for a in APOSTROPHES:
                raw = raw.replace(a, "'")
            w = raw.lower()
            if any(w.endswith(sfx) for sfx in CONTRACTION_SUFFIXES):
                continue                                   # don't, we're: grammar, not vocabulary
            if w.endswith("'s"):
                w, raw = w[:-2], raw[:-2]                  # possessive: the noun itself
            if "'" in w:
                continue
            w = w.strip("-")
            if len(w) < min_len or w in stop:
                continue
            first = i == 0
            if raw[:1].isupper() and not first:
                cap_seen.add(w)
            elif raw[:1].islower():
                lower_seen.add(w)
            if raw.isupper() and len(raw) > 1:
                cap_seen.add(w)                            # acronyms: NASA, UNESCO
            if w not in contexts:
                contexts[w] = _trim(sentence)
                order.append(w)
    names = [w for w in order if w in cap_seen and w not in lower_seen]
    keep = [w for w in order if w not in set(names)]
    # merge forms of one word ("walked", "walks", "walking", "walk"): the first one found stays
    merged: List[str] = []
    claimed: set = set()
    for w in keep:
        forms = {w, *_lemma_variants(w, strict=True)}
        if forms & claimed:
            continue
        claimed |= forms
        merged.append(w)
    return {"words": merged[:limit], "contexts": {w: contexts[w] for w in merged[:limit]},
            "skipped_names": names[:20], "truncated": len(merged) > limit}
