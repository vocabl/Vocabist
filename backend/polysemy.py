"""Word senses and context disambiguation for words with several meanings (pure, no I/O
beyond reading ``data/word_senses.json`` once).

Used by ``raman.validate_exercise`` (the single exercise validator) and by the practice
engine's meaning questions, so "What does 'capital' mean?" is only asked with a sentence that
shows which meaning is intended, and every option is judged against that sentence.

Senses come from two places:
  * ``data/word_senses.json``: hand-checked senses with part of speech, definition, gloss words,
    context cues, collocation patterns and example sentences (capital, bank, current, novel,
    present, fair, light, right, spring, mean, issue, scale, match, charge, fine, object,
    subject, record, address, run).
  * the word record itself: each distinct stored meaning (``meanings[].definition`` with its
    part of speech and examples) that no curated sense covers becomes a sense, and examples of
    meanings that map to a curated sense are added to that sense. So any word with two stored
    meanings is handled, not only the listed ones. Stored data is read, never changed.

A sentence is scored against each sense with four kinds of evidence, each reported:
  1. part of speech of the target in the sentence (determiner before it, "to"/modal/pronoun
     before it, "very/is" before it, inflection such as -ed/-ing/irregular past),
  2. collocation patterns ("capital letter", "in charge of", "run for president"),
  3. cue words elsewhere in the sentence,
  4. similarity to the sense's example sentences.
The result has a confidence: "high" (one sense clearly ahead), "low" (several senses close:
the sentence allows more than one reading) or "none" (no evidence either way).
"""
from __future__ import annotations

import json
import os
import re
from functools import lru_cache
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

_TOKEN = re.compile(r"[a-z]+(?:'[a-z]+)?")
_STOP = {
    "the", "a", "an", "of", "to", "and", "or", "in", "on", "for", "with", "that", "is", "it", "be", "as",
    "at", "by", "from", "this", "you", "your", "something", "someone", "somebody", "people", "person",
    "thing", "things", "used", "which", "who", "are", "was", "were", "has", "have", "had", "its", "their",
    "our", "my", "his", "her", "they", "we", "i", "he", "she", "very", "can", "will", "not", "no",
    "especially", "usually", "often", "kind", "type", "way", "such", "when", "what", "there", "so", "do",
    "does", "did", "been", "being", "me", "him", "them", "us", "if", "but", "all", "any", "some", "into",
    "about", "than", "then", "just", "also", "more", "most", "one", "get", "got",
}
_DETERMINERS = {"the", "a", "an", "this", "that", "these", "those", "my", "your", "his", "her", "its", "our",
                "their", "every", "each", "another", "no", "some", "any", "which", "whose", "first", "last", "next",
                "new", "old", "latest"}
_VERB_BEFORE = {"to", "will", "would", "can", "could", "should", "shall", "may", "might", "must", "i", "you", "we",
                "they", "he", "she", "don't", "doesn't", "didn't", "won't", "can't", "cannot", "please", "let's",
                "always", "never", "often", "usually", "also", "often", "sometimes"}
_ADJ_BEFORE = {"very", "so", "too", "quite", "rather", "really", "extremely", "is", "are", "was", "were", "be",
               "been", "seems", "seemed", "looks", "looked", "feel", "feels", "felt", "not", "isn't", "wasn't",
               "more", "most", "less", "pretty", "fairly", "perfectly", "that's", "it's"}
_FUNCTION_AFTER = {"of", "in", "at", "on", "to", "for", "from", "with", "by", "is", "was", "are", "were", "and",
                   "or", "but", "that", "which", "who", "has", "had", "will", "can", "", "near", "about", "as",
                   "down", "up", "through", "into", "across", "along", "over", "under", "back", "away", "before",
                   "after", "during", "since", "until", "because", "if", "when", "while", "than", "here", "there",
                   "now", "today", "yesterday", "tomorrow", "again", "too", "last", "this", "every"}
_SUBJECT_PRON = {"i", "you", "we", "they", "he", "she", "it"}

HIGH_MARGIN = 1.5          # top sense must lead the next by this much for "high" confidence
MIN_EVIDENCE = 1.0         # below this the sentence gives no usable evidence ("none")

_DATA_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "word_senses.json")


def _pos_set(v: Any) -> frozenset:
    if isinstance(v, str) and v:
        return frozenset({v})
    if isinstance(v, (list, tuple)):
        return frozenset(x for x in v if isinstance(x, str))
    return frozenset()


@lru_cache(maxsize=1)
def _inventory() -> Dict[str, Any]:
    with open(_DATA_PATH, encoding="utf-8") as f:
        data = json.load(f)
    words = {}
    for hw, entry in (data.get("words") or {}).items():
        senses = []
        for s in entry.get("senses") or []:
            senses.append({
                "id": s["id"], "pos": _pos_set(s.get("pos")), "label": s["definition"], "definition": s["definition"],
                "gloss": frozenset(s.get("gloss") or ()), "cues": frozenset(s.get("cues") or ()),
                "patterns": tuple(re.compile(p, re.I) for p in s.get("patterns") or ()),
                "examples": tuple(s.get("examples") or ()), "curated": True,
            })
        words[hw.lower()] = {"senses": senses, "irregular": tuple(entry.get("irregular") or ())}
    return words


def curated_words() -> List[str]:
    return sorted(_inventory())


def tokens(text: str) -> List[str]:
    return [t for t in _TOKEN.findall((text or "").lower()) if t not in _STOP]


def forms(headword: str) -> Set[str]:
    """Simple forms of each word of the headword plus listed irregular forms, so the target
    itself never counts as a cue or gloss word."""
    out: Set[str] = set()
    h0 = (headword or "").lower().strip()
    for h in h0.split():
        out |= {h, h + "s", h + "es", h + "ed", h + "d", h + "ing", h + "ly", h + "er"}
        if h.endswith("e"):
            out |= {h[:-1] + "ing", h[:-1] + "ed"}
        if len(h) > 2 and h[-1] not in "aeiouwy" and h[-2] in "aeiou" and h[-3] not in "aeiou":
            out |= {h + h[-1] + "ing", h + h[-1] + "ed"}
    out |= set((_inventory().get(h0) or {}).get("irregular") or ())
    return out


def _content(text: str, headword: str) -> Set[str]:
    fs = forms(headword)
    return {t for t in tokens(text) if t not in fs}


def _similar(a: Set[str], b: Set[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / min(len(a), len(b))


def _too_similar(a: Set[str], b: Set[str]) -> bool:
    return _similar(a, b) >= 0.6


def _definition_pos(text: str) -> Optional[str]:
    """Part of speech a dictionary definition is written for: "to ..." = verb, "a/an/the/
    someone/something ..." = noun. None when the wording does not say."""
    t = (text or "").strip().lower()
    if t.startswith("to "):
        return "verb"
    if re.match(r"^(a|an|the|someone|something|somebody|money|land|water|an area|one|written|people)\b", t):
        return "noun"
    if re.match(r"^(having|being|very|not|quite|good|unkind|correct|new|light|pale|happening|treating|in a|likely|"
                r"able|full|made|easy)\b", t):
        return "adjective"
    return None


# --------------------------------------------------------------------------- senses of a word
def _norm_def(d: str) -> str:
    return " ".join(_TOKEN.findall((d or "").lower()))


def _stored_meanings(word: Optional[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Distinct stored meanings of a word record: {definition, pos, examples}."""
    if not isinstance(word, dict):
        return []
    hw = word.get("headword") or ""
    out: List[Dict[str, Any]] = []
    seen: List[Set[str]] = []
    meanings = [m for m in (word.get("meanings") or []) if isinstance(m, dict)]
    cands: List[Dict[str, Any]] = []
    if word.get("simple_definition"):
        # the flat example fields belong to the main meaning, unless the same sentence is
        # explicitly stored as an example of a different meaning
        other = {" ".join(e.split()).lower() for m in meanings
                 if m.get("definition") and _norm_def(m["definition"]) != _norm_def(word["simple_definition"])
                 for e in (m.get("examples") or []) if isinstance(e, str)}
        flat = [e for e in (word.get("example"), word.get("easy_example"))
                if isinstance(e, str) and e.strip() and " ".join(e.split()).lower() not in other]
        cands.append({"definition": word["simple_definition"], "pos": word.get("part_of_speech"), "examples": flat})
    for m in meanings:
        if m.get("definition"):
            cands.append({"definition": m["definition"], "pos": m.get("part_of_speech") or word.get("part_of_speech"),
                          "examples": [e for e in (m.get("examples") or []) if isinstance(e, str) and e.strip()]})
    for c in cands:
        toks = _content(c["definition"], hw)
        dup = next((i for i, s in enumerate(seen) if s == toks or _too_similar(toks, s)), None)
        if dup is not None:
            out[dup]["examples"] = list(dict.fromkeys(out[dup]["examples"] + c["examples"]))
            continue
        seen.append(toks)
        out.append({**c, "definition": " ".join(c["definition"].split())})
    return out


def senses_for(headword: str, word: Optional[Dict[str, Any]] = None,
               extra_definitions: Optional[Iterable[str]] = None) -> List[Dict[str, Any]]:
    """Curated senses of the headword, plus one sense per distinct stored meaning that no
    curated sense covers. Examples of stored meanings that match a curated sense are added to
    it. Two or more senses = polysemous."""
    key = (headword or "").strip().lower()
    out = [dict(s) for s in (_inventory().get(key) or {}).get("senses", [])]
    stored = _stored_meanings(word)
    stored += [{"definition": d, "pos": None, "examples": []}
               for d in (extra_definitions or []) if isinstance(d, str) and d.strip()]
    for i, m in enumerate(stored):
        sid = sense_of_definition(key, m["definition"], out, pos=m.get("pos"))
        if sid:
            for s in out:
                if s["id"] == sid and m["examples"]:
                    s["examples"] = tuple(dict.fromkeys(tuple(s["examples"]) + tuple(m["examples"])))
            continue
        toks = _content(m["definition"], key)
        if not toks or any(not s.get("curated") and _too_similar(toks, set(s["gloss"])) for s in out):
            continue
        out.append({"id": f"stored{i}", "pos": _pos_set(m.get("pos") or _definition_pos(m["definition"])),
                    "label": m["definition"], "definition": m["definition"], "gloss": frozenset(toks),
                    "cues": frozenset(), "patterns": (), "examples": tuple(m["examples"]), "curated": False})
    return out


def is_polysemous(headword: str, word: Optional[Dict[str, Any]] = None,
                  extra_definitions: Optional[Iterable[str]] = None) -> bool:
    return len(senses_for(headword, word, extra_definitions)) >= 2


def sense_of_definition(headword: str, text: str, senses: Optional[List[Dict[str, Any]]] = None,
                        pos: Optional[str] = None) -> Optional[str]:
    """The sense a definition (option or explanation) describes, or None when unclear.
    Scores gloss-word overlap, similarity to the sense's own definition, and part of speech."""
    senses = senses if senses is not None else senses_for(headword)
    toks = _content(text, headword)
    if not toks or not senses:
        return None
    dpos = pos or _definition_pos(text)
    scored = []
    for s in senses:
        g = set(s["gloss"])
        own = _content(s.get("definition") or "", headword)
        if s.get("curated"):
            score = len(toks & g) + 2.0 * _similar(toks, own)
        else:
            score = 2.0 * _similar(toks, g) if _too_similar(toks, g) else 0.0
        if score and dpos and s.get("pos"):
            score += 0.5 if dpos in s["pos"] else -0.5
        scored.append((round(score, 3), s["id"]))
    scored.sort(reverse=True)
    if scored[0][0] < 1.0:
        return None
    if len(scored) > 1 and scored[0][0] - scored[1][0] < 0.5:
        return None
    return scored[0][1]


# --------------------------------------------------------------------------- context
def _target_positions(sentence: str, headword: str) -> List[Tuple[int, List[str], bool]]:
    """(index, tokens, punctuation_follows) for each use of the target in the sentence."""
    low = (sentence or "").lower()
    spans = list(_TOKEN.finditer(low))
    toks = [m.group(0) for m in spans]
    fs = forms(headword)
    if " " in (headword or "").strip():
        fs = forms(headword.lower().split()[0])
    out = []
    for i, m in enumerate(spans):
        if m.group(0) in fs:
            rest = low[m.end():].lstrip(" ")
            out.append((i, toks, bool(rest[:1]) and rest[:1] in ",.;:!?)\"'”"))
    return out


def target_pos(sentence: str, headword: str) -> Dict[str, float]:
    """Evidence for the part of speech of the target word in the sentence ({pos: weight})."""
    out: Dict[str, float] = {}
    hw = (headword or "").lower().strip().split()[0] if headword else ""
    irregular = set((_inventory().get((headword or "").lower().strip()) or {}).get("irregular") or ())
    for i, toks, punct in _target_positions(sentence, headword)[:1]:
        t = toks[i]
        prev = toks[i - 1] if i > 0 else ""
        prev2 = toks[i - 2] if i > 1 else ""
        nxt = "" if punct else (toks[i + 1] if i + 1 < len(toks) else "")

        def add(p, w):
            out[p] = out.get(p, 0.0) + w
        if t != hw and (t.endswith("ed") or (t.endswith("ing") and not hw.endswith("ing")) or t in irregular):
            if not (t.endswith("ing") and prev in _DETERMINERS):
                add("verb", 2.0)
        if prev in _DETERMINERS or prev.endswith("'s"):
            if nxt and nxt not in _FUNCTION_AFTER and not nxt.endswith("ly"):
                add("adjective", 1.5)
                add("noun", 0.5)
            else:
                add("noun", 2.0)
        elif prev in _VERB_BEFORE:
            if not out.get("verb"):
                add("verb", 2.0)
        elif prev in _ADJ_BEFORE:
            add("adjective", 2.0)
            if prev in ("is", "are", "was", "were", "be", "been") and t.endswith("ed"):
                add("verb", 1.0)              # passive: "was recorded"
        elif t == hw + "s" or t == hw + "es":
            if prev in _SUBJECT_PRON or prev2 in _SUBJECT_PRON:
                add("verb", 1.5)
            else:
                add("noun", 1.0)
        if not prev and nxt in _DETERMINERS:
            add("verb", 1.5)                  # imperative: "Match each word ...", "Turn ..."
    return out


def disambiguate(headword: str, sentence: str, senses: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
    """Score each sense against the sentence.

    Returns {scores, ranked, best, candidates, confidence, evidence}:
      * confidence "high": `best` leads every other sense by HIGH_MARGIN,
      * "low": several senses are close (`candidates`): the sentence allows more than one reading,
      * "none": no evidence; `candidates` is empty.
    """
    senses = senses if senses is not None else senses_for(headword)
    toks = _content(sentence, headword)
    pos_ev = target_pos(sentence, headword)
    scores: Dict[str, float] = {}
    specific: Dict[str, float] = {}          # evidence other than part of speech
    evidence: Dict[str, List[str]] = {}
    for s in senses:
        sc, ev = 0.0, []
        pos_part = 0.0
        pos_part = max((pos_ev.get(p, 0.0) for p in s.get("pos") or ()), default=0.0)
        if pos_part:
            sc += pos_part
            ev.append("pos:" + "/".join(sorted(p for p in s["pos"] if pos_ev.get(p))))
        for p in s.get("patterns") or ():
            if p.search(sentence or ""):
                sc += 4.0
                ev.append(f"pattern:{p.pattern}")
                break
        cue_hits = sorted(toks & set(s.get("cues") or ()))
        if cue_hits:
            sc += min(3.0, float(len(cue_hits)))
            ev.append("cues:" + ",".join(cue_hits))
        best_sim = 0.0
        for ex in s.get("examples") or ():
            if " ".join(ex.split()).lower() == " ".join((sentence or "").split()).lower():
                continue                       # a stored example is not evidence for itself
            shared = toks & _content(ex, headword)
            if len(shared) >= 2:               # one shared word ("strong", "today") is not evidence
                best_sim = max(best_sim, _similar(toks, _content(ex, headword)))
        if best_sim >= 0.34:
            sc += 2.0 * best_sim
            ev.append(f"example_similarity:{best_sim:.2f}")
        scores[s["id"]] = round(sc, 3)
        specific[s["id"]] = round(sc - pos_part, 3)
        evidence[s["id"]] = ev
    ranked = sorted(scores, key=lambda k: (-scores[k], -specific[k]))
    top = scores[ranked[0]] if ranked else 0.0
    if not ranked or top < MIN_EVIDENCE:
        return {"scores": scores, "ranked": ranked, "best": None, "candidates": [], "confidence": "none",
                "evidence": evidence}
    cands = [k for k in ranked if top - scores[k] < HIGH_MARGIN]
    # Part of speech narrows the choice to a group of senses; inside it, a sense with its own
    # evidence (pattern, cue, similar example) when no close rival has any is also clear.
    lead = ranked[0]
    # one cue word is not enough to be sure ("the bank by the river closed" must not be
    # decided by "river" alone). Two cues, or a collocation pattern, are.
    if len(cands) > 1 and specific[lead] >= 2.0 and all(specific[k] == 0 for k in cands[1:]):
        cands = [lead]
    conf = "high" if len(cands) == 1 else "low"
    return {"scores": scores, "ranked": ranked, "best": ranked[0] if conf == "high" else None,
            "candidates": cands, "confidence": conf, "evidence": evidence}


def context_senses(headword: str, sentence: str, senses: Optional[List[Dict[str, Any]]] = None) -> List[str]:
    """Senses the sentence points to: one id when clear, several when the sentence allows
    several readings, [] when it gives no evidence."""
    return disambiguate(headword, sentence, senses)["candidates"]


def mentions_headword(sentence: str, headword: str) -> bool:
    """True if the sentence uses the headword: a form of a single word, or a phrase (also an
    inflected or separated phrasal verb such as "put it off"; answer_leak.mention)."""
    hw = (headword or "").strip()
    if not hw:
        return False
    if " " in hw:
        import answer_leak
        return answer_leak.mention(sentence or "", hw, with_roots=False) is not None
    toks = set(_TOKEN.findall((sentence or "").lower()))
    return bool(toks & forms(hw))


def label(headword: str, sense_id: str, senses: Optional[List[Dict[str, Any]]] = None) -> Optional[str]:
    for s in senses if senses is not None else senses_for(headword):
        if s["id"] == sense_id:
            return s["label"]
    return None
