"""Practice engine (Phase E).

Pure, deterministic question generation / selection / validation / scoring built
entirely from canonical vocabulary records. No MongoDB, no AI/LLM, no unseeded
randomness. The caller passes the target word plus a candidate ``pool`` (already
loaded from the DB) so this module stays DB-independent and testable.

Question contract (superset — keeps the legacy keys the app already reads:
``word_id/mode/prompt/options/answer/card/input/hint``):
    {question_id, word_id, headword, mode, prompt, options, answer,
     correct_answer, explanation, difficulty, source, metadata, [input, hint]}

Learner progression stays owned by Phase D (adaptive_learning); this engine only
generates/evaluates questions and reports the result for Phase D to consume.
"""
from __future__ import annotations

import random
import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from vocab_schema import normalize_headword
import answer_leak

MODES = [
    "multiple_choice", "synonym_select", "antonym_select", "true_false",
    "spelling", "fill_blank", "definition_recall", "sentence_completion",
    "context_choice", "word_usage", "confusing_words", "word_family",
    "word_recognition", "listening_choice", "listening_spelling", "listening_sentence", "sentence_usage",
    "collocation", "particle_choice", "word_order", "expression_context", "mixed_adaptive",
]
OPTION_MODES = {"multiple_choice", "synonym_select", "antonym_select", "true_false",
                "fill_blank", "sentence_completion", "context_choice", "word_usage",
                "confusing_words", "word_family", "word_recognition", "listening_choice", "listening_sentence",
                "collocation",
                "particle_choice", "word_order", "expression_context"}
# Phrasal verbs, idioms and expressions (migration 023): hand-written practice_items.
EXPRESSION_TYPES = {"phrasal_verb", "idiom", "expression"}
TWO_OPTION_MODES = {"true_false", "word_order"}
TEXT_MODES = {"spelling", "definition_recall", "listening_spelling"}
# Not scored: the learner writes a sentence; feedback comes from the existing
# sentence-feedback endpoint and never changes progress.
UNSCORED_MODES = {"sentence_usage"}
# Modes whose prompt is audio; the app may skip them when audio cannot play.
AUDIO_MODES = {"listening_choice", "listening_spelling", "listening_sentence"}
RELATION_FIELDS = ("synonyms", "antonyms", "related", "confusing_words", "word_family")
MIN_OPTIONS = 4
CEFR_RANK = {"A1": 0, "A2": 1, "B1": 2, "B2": 3, "C1": 4, "C2": 5}


# --------------------------------------------------------------------------- #
# canonical helpers
# --------------------------------------------------------------------------- #
def _rng(word_id: str, mode: str) -> random.Random:
    return random.Random(f"{word_id}|{mode}")


def relation_headwords(word: Dict[str, Any], field: str) -> List[str]:
    """Return relation headwords from the canonical relations block, falling
    back to legacy string arrays. Deterministic order, de-duped, self excluded."""
    self_key = normalize_headword(word.get("headword"))
    rels = word.get("relations") if isinstance(word.get("relations"), dict) else {}
    entries = rels.get(field)
    out: List[str] = []
    seen = set()
    if entries is None:
        entries = [{"headword": h} for h in (word.get(field, []) or [])]
    for e in entries:
        hw = e.get("headword") if isinstance(e, dict) else str(e)
        if not hw or not str(hw).strip():
            continue
        k = normalize_headword(hw)
        if not k or k == self_key or k in seen:
            continue
        seen.add(k)
        out.append(str(hw).strip())
    return out


def _stored_definition(word: Dict[str, Any]) -> str:
    """The word's first stored definition, as written (shown after answering)."""
    if word.get("simple_definition"):
        return word["simple_definition"]
    for m in word.get("meanings", []) or []:
        if m.get("definition"):
            return m["definition"]
    return ""


def _definition(word: Dict[str, Any]) -> str:
    """The definition used inside questions: a stored definition that does not name the word
    (answer_leak.question_definition), or "" when every stored definition names it, in which
    case no question shows a definition of this word."""
    return answer_leak.question_definition(word) or ""


def _example(word: Dict[str, Any]) -> str:
    for key in ("easy_example", "example"):
        if word.get(key):
            return word[key]
    for m in word.get("meanings", []) or []:
        for ex in m.get("examples", []) or []:
            if ex:
                return ex
    for ex in word.get("contextual_examples", []) or []:
        if ex:
            return ex
    return ""


def related_keys(word: Dict[str, Any]) -> set:
    """Normalised headwords connected to ``word`` by any stored relation (plus itself)."""
    keys = {normalize_headword(word.get("headword"))}
    for f in RELATION_FIELDS:
        keys.update(normalize_headword(h) for h in relation_headwords(word, f))
    keys.discard("")
    return keys


def _tokens(s: str) -> set:
    return {t for t in re.findall(r"[a-z]+", (s or "").lower()) if len(t) > 2}


def _too_similar(a: str, b: str) -> bool:
    """Two definitions that share most content words could both be "right"."""
    ta, tb = _tokens(a), _tokens(b)
    if not ta or not tb:
        return False
    return len(ta & tb) / min(len(ta), len(tb)) >= 0.6


def _is_connected(word: Dict[str, Any], cand: Dict[str, Any], keys: set) -> bool:
    """True if the candidate is related to the target in either direction, so it
    could also be a correct answer (e.g. a synonym's definition)."""
    if normalize_headword(cand.get("headword")) in keys:
        return True
    target = normalize_headword(word.get("headword"))
    return target in related_keys(cand)


def pick_distractor_words(word: Dict[str, Any], pool: List[Dict[str, Any]], n: int,
                          rng: random.Random, value=_definition,
                          exclude: Optional[set] = None) -> List[Tuple[str, Dict[str, Any]]]:
    """Deterministic distractors preferring same POS, then CEFR proximity, then
    topic. Words related to the target (synonyms, antonyms, family, confusing
    words, in either direction) are never used, and definition options that are
    too close in wording to the correct one are skipped, so each question keeps
    exactly one defensible answer. Returns (option_text, source_word) pairs."""
    wid = word.get("id")
    pos = word.get("part_of_speech")
    cefr = CEFR_RANK.get(word.get("cefr"), 3)
    topic = word.get("topic")
    correct_val = value(word)
    keys = related_keys(word) | set(exclude or ())

    def score(w: Dict[str, Any]) -> Tuple:
        return (
            0 if w.get("part_of_speech") == pos else 1,
            abs(CEFR_RANK.get(w.get("cefr"), 3) - cefr),
            0 if w.get("topic") == topic else 1,
        )

    hw = word.get("headword") or ""
    cands = [w for w in pool if w.get("id") != wid and not _is_connected(word, w, keys)
             # a form of the target ("socially" for "social") would be a second right answer
             and not answer_leak.same_word(w.get("headword") or "", hw)]
    rng.shuffle(cands)                      # deterministic tie-break (seeded)
    cands.sort(key=score)
    out: List[Tuple[str, Dict[str, Any]]] = []
    used = {normalize_headword(str(correct_val))}
    for w in cands:
        v = value(w)
        if not v:
            continue
        key = normalize_headword(str(v))
        if not key or key in used:
            continue
        if value is _definition and (_too_similar(v, str(correct_val)) or any(_too_similar(v, o) for o, _ in out)):
            continue
        if value is _definition and answer_leak.mention(v, hw):
            continue                      # a wrong option that names the target word would point to it
        used.add(key)
        out.append((v, w))
        if len(out) >= n:
            break
    return out


def pick_distractors(word: Dict[str, Any], pool: List[Dict[str, Any]], n: int,
                     rng: random.Random, value=_definition, exclude: Optional[set] = None) -> List[str]:
    return [v for v, _ in pick_distractor_words(word, pool, n, rng, value, exclude)]


def _headword(w: Dict[str, Any]) -> str:
    return w.get("headword") or ""


def word_forms(headword: str) -> List[str]:
    """Simple inflections (same rule as the sentence check in server.py)."""
    h = (headword or "").lower().strip()
    forms = {h, h + "s", h + "es", h + "ed", h + "d", h + "ing", h + "ly", h + "er", h + "est"}
    if h.endswith("e"):
        forms |= {h[:-1] + "ing", h[:-1] + "ed"}
    if h.endswith("y"):
        forms |= {h[:-1] + "ies", h[:-1] + "ied", h[:-1] + "ily"}
    if len(h) > 2 and h[-1] not in "aeiouwy" and h[-2] in "aeiou":
        forms |= {h + h[-1] + "ed", h + h[-1] + "ing"}
    return sorted(forms, key=len, reverse=True)


def _examples(word: Dict[str, Any]) -> List[str]:
    out: List[str] = []
    for key in ("example", "easy_example"):
        if word.get(key):
            out.append(word[key])
    for m in word.get("meanings", []) or []:
        for ex in (m.get("examples", []) if isinstance(m, dict) else []) or []:
            if ex:
                out.append(ex)
    seen, uniq = set(), []
    for e in out:
        k = " ".join(e.split()).lower()
        if k not in seen:
            seen.add(k)
            uniq.append(" ".join(e.split()))
    return uniq


def _exact_example(word: Dict[str, Any]) -> Optional[Tuple[str, str]]:
    """A stored example containing the headword as a whole word (exact form), and
    the sentence with that word blanked. Inflected-only examples are skipped so a
    blank never leaks a suffix ("_____d") or forces an ungrammatical option."""
    hw = word.get("headword") or ""
    if not hw.strip():
        return None
    pat = re.compile(rf"(?<![A-Za-z]){re.escape(hw)}(?![A-Za-z])", re.IGNORECASE)
    for ex in _examples(word):
        if pat.search(ex):
            blanked = pat.sub("_____", ex)
            if not answer_leak.mention(blanked, hw):      # no "socially" left next to the blank
                return ex, blanked
    return None


def _option_notes(pairs: List[Tuple[str, Dict[str, Any]]], kind: str) -> Dict[str, str]:
    """Short "why this is not it" notes for distractors, from stored data only."""
    notes = {}
    for v, w in pairs:
        if kind == "definition" and w.get("headword"):
            notes[v] = f"This is the meaning of \u201c{w['headword']}\u201d."
        elif kind == "headword" and _definition(w):
            notes[v] = f"\u201c{w['headword']}\u201d means: {_definition(w)}"
    return notes


# --------------------------------------------------------------------------- #
# question validation
# --------------------------------------------------------------------------- #
def validate_question(q: Optional[Dict[str, Any]]) -> bool:
    if not q or not q.get("word_id") or not q.get("prompt") or not q.get("mode"):
        return False
    answer = q.get("answer")
    if answer is None or str(answer).strip() == "":
        return False
    if q["mode"] in OPTION_MODES:
        opts = q.get("options") or []
        norm = [normalize_headword(str(o)) for o in opts]
        if any(not o for o in norm):
            return False                      # empty option
        if len(norm) != len(set(norm)):
            return False                      # duplicate options
        need = 2 if q["mode"] in TWO_OPTION_MODES else MIN_OPTIONS
        if len(opts) < need:
            return False
        if normalize_headword(str(answer)) not in norm:
            return False                      # correct answer absent
    return True


# --------------------------------------------------------------------------- #
# per-mode builders → dict or None (None = cannot build from canonical content)
# --------------------------------------------------------------------------- #
def _say(word: Dict[str, Any], *prompts: str) -> str:
    """The first wording that does not contain the answer word: the usual instruction can
    itself be the target ("choose", "listen", "mean", "word"), so alternatives say the same
    thing in other words. The question validator still checks the result."""
    for p in prompts:
        if not answer_leak.mention(p, word.get("headword") or ""):
            return p
    return prompts[0]


def _base(word: Dict[str, Any], mode: str) -> Dict[str, Any]:
    exs = _examples(word)
    return {"question_id": f"{word['id']}:{mode}", "word_id": word["id"],
            "headword": word["headword"], "mode": mode,
            "phonetic": word.get("phonetic"), "part_of_speech": word.get("part_of_speech"),
            "source": "canonical", "explanation": _definition(word) or _stored_definition(word),
            "example": exs[0] if exs else None, "metadata": {}}


def _finish(q: Dict[str, Any], answer, options=None) -> Dict[str, Any]:
    q["answer"] = answer
    q["correct_answer"] = answer
    if options is not None:
        q["options"] = options
    return q


# --------------------------------------------------------------------------- #
# words with several meanings (capital, current, novel, present, fair, ...)
# --------------------------------------------------------------------------- #
def _sense_examples(word: Dict[str, Any], definition: str) -> List[str]:
    """Stored examples that belong to the meaning `definition` was taken from: the word's main
    examples for its first meaning, else that meaning's own examples."""
    hw = word.get("headword") or ""
    target = _norm_text(definition)

    def same(d: Any) -> bool:
        return isinstance(d, str) and bool(d.strip()) and _norm_text(answer_leak.clean_definition(d, hw) or d) == target

    meanings = [m for m in (word.get("meanings") or []) if isinstance(m, dict)]
    idx = None
    if not same(word.get("simple_definition")):
        idx = next((i for i, m in enumerate(meanings) if same(m.get("definition"))), None)
    out: List[str] = []
    if idx is None or idx == 0:
        # flat examples, unless stored explicitly as an example of another meaning
        other = {" ".join(e.split()).lower() for k, m in enumerate(meanings) if k != (idx or 0)
                 and not same(m.get("definition")) for e in (m.get("examples") or []) if isinstance(e, str)}
        out += [e for e in (word.get(k) for k in ("example", "easy_example"))
                if isinstance(e, str) and " ".join(e.split()).lower() not in other]
        if meanings and (idx == 0 or not meanings[0].get("definition") or same(meanings[0].get("definition"))
                         or meanings[0].get("definition") == word.get("simple_definition")):
            out += list(meanings[0].get("examples") or [])
    else:
        out += list(meanings[idx].get("examples") or [])
    seen, uniq = set(), []
    for e in out:
        if isinstance(e, str) and e.strip():
            e = " ".join(e.split())
            if e.lower() not in seen:
                seen.add(e.lower())
                uniq.append(e)
    return uniq


def _sense_context(word: Dict[str, Any], definition: str, need_sentence: bool = True) -> Dict[str, Any]:
    """{polysemous, senses, sense, sentence, sentence_source, confidence, cue_senses}: for a word
    with several meanings, a sentence that shows the meaning `definition` describes.

    Order: a stored example of that meaning that polysemy.disambiguate reads as that meaning
    with high confidence; then a hand-checked example of the same sense from
    data/word_senses.json; then a stored example that gives no evidence for any other meaning.
    A sentence read as another meaning, or stored as another meaning's example, is never used.
    `sentence` is None when no sentence fits (the caller then does not build a meaning question)."""
    import polysemy
    hw = word.get("headword") or ""
    senses = polysemy.senses_for(hw, word)
    out: Dict[str, Any] = {"polysemous": len(senses) >= 2, "senses": senses, "sense": None, "sentence": None,
                           "sentence_source": None, "confidence": None, "cue_senses": [], "headword": hw}
    if not out["polysemous"]:
        return out
    want = polysemy.sense_of_definition(hw, definition, senses, pos=word.get("part_of_speech"))
    out["sense"] = want
    if not need_sentence:
        return out
    stored = [ex for ex in _sense_examples(word, definition)
              if polysemy.mentions_headword(ex, hw) and len(ex.split()) <= LISTENING_SENTENCE_MAX_WORDS]
    curated = []
    if want:
        own = next((x for x in senses if x["id"] == want and x.get("curated")), None)
        curated = list(own["examples"]) if own else []

    # a sentence stored as an example of another meaning (and not of this one) shows that meaning
    def _norm_ex(e: str) -> str:
        return " ".join(e.split()).lower()
    mine = {_norm_ex(e) for x in senses if x["id"] == want for e in x.get("examples") or ()}
    theirs = {_norm_ex(e) for x in senses if x["id"] != want for e in x.get("examples") or ()} - mine
    weak = None
    for source, pool in (("stored", stored), ("sense_inventory", curated)):
        for ex in pool:
            if _norm_ex(ex) in theirs:
                continue
            if answer_leak.mention(ex, hw) is None and source == "sense_inventory":
                continue
            d = polysemy.disambiguate(hw, ex, senses)
            if want and d["confidence"] == "high" and d["best"] == want:
                out.update(sentence=ex, sentence_source=source, confidence="high", cue_senses=[want])
                return out
            if source == "stored" and weak is None and (d["confidence"] == "none"
                                                         or (want in d["candidates"] and d["confidence"] == "low")):
                weak = (ex, d)
    if weak:
        ex, d = weak
        out.update(sentence=ex, sentence_source="stored", confidence=d["confidence"], cue_senses=d["candidates"])
    return out


def _sense_safe(sense: Dict[str, Any], pairs: List[Tuple[str, Dict[str, Any]]]) -> List[Tuple[str, Dict[str, Any]]]:
    """Wrong options for a polysemous word: a definition of another meaning of the word stays
    only when the sentence clearly points to the asked meaning (then it is a fair distractor);
    otherwise it could also be right and is left out."""
    if not sense.get("polysemous"):
        return pairs
    import polysemy
    hw_senses = sense["senses"]
    clear = bool(sense.get("sense")) and sense.get("confidence") == "high"
    out = []
    for v, w in pairs:
        s = polysemy.sense_of_definition(sense.get("headword") or "", v, hw_senses) if hw_senses else None
        if s and s != sense.get("sense") and not clear:
            continue
        if s and s == sense.get("sense"):
            continue                     # describes the same meaning: a second right answer
        out.append((v, w))
    return out


def _with_sense(q: Dict[str, Any], word: Dict[str, Any], sense: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Check a meaning question about a polysemous word with the shared exercise validator
    (raman.validate_exercise), then note the sentence and the word's other meanings."""
    if not sense.get("polysemous"):
        return q
    import raman
    opts = list(q.get("options") or [])
    if q.get("answer") not in opts:
        return None
    check = raman.validate_exercise({
        "kind": "mcq", "headword": word.get("headword"), "prompt": q["prompt"], "options": opts,
        "answer_index": opts.index(q["answer"]), "explanation": q.get("explanation") or "",
        "context_sentence": sense.get("sentence"), "word": word,
        **({"sense_id": sense["sense"]} if sense.get("sense") else {}),
    })
    if not check["ok"]:
        return None
    hw = word.get("headword") or ""
    q["metadata"]["sentence"] = sense["sentence"]
    q["example"] = sense["sentence"]
    q["metadata"]["sense"] = sense.get("sense")
    q["metadata"]["sentence_source"] = sense.get("sentence_source")
    q["metadata"]["context_confidence"] = sense.get("confidence")
    others = [s["label"] for s in sense["senses"] if s["id"] != sense.get("sense")]
    if sense.get("sense") and others:
        q["metadata"]["other_meanings"] = others
        base = str(q.get("explanation") or q["answer"]).rstrip(" .")
        tail = ", but not in this sentence." if sense.get("confidence") == "high" else "."
        q["explanation"] = (f"{base}. \u201c{hw}\u201d has other meanings too "
                            f"(such as {_join_meanings(others[:2])}){tail}")
    return q


def _join_meanings(items: List[str]) -> str:
    return "; ".join(i.rstrip(".") for i in items)


def _mc(word, pool, rng):
    correct = _definition(word)
    if not correct:
        return None
    et = word.get("entry_type") or "word"
    same = [w for w in pool if (w.get("entry_type") or "word") == et]
    sense = _sense_context(word, correct)
    if sense["polysemous"] and not sense["sentence"]:
        return None          # "What does capital mean?" has several right answers without a sentence
    pairs = _sense_safe(sense, pick_distractor_words(word, same if len(same) >= 4 else pool, 8, rng, value=_definition))
    if len(pairs) < 3:
        return None
    pairs = pairs[:3]
    opts = [correct] + [v for v, _ in pairs]
    rng.shuffle(opts)
    q = _base(word, "multiple_choice")
    if sense["sentence"]:
        q["prompt"] = f"What does \u201c{word['headword']}\u201d mean in this sentence?\n\u201c{sense['sentence']}\u201d"
    else:
        q["prompt"] = f"What does \u201c{word['headword']}\u201d mean?"
    q["metadata"]["option_notes"] = _option_notes(pairs, "definition")
    q = _finish(q, correct, opts)
    return _with_sense(q, word, sense)


def _word_recognition(word, pool, rng):
    """Definition → choose the word. Synonyms are excluded from the options
    (they would also fit the definition)."""
    d = _definition(word)
    if not d:
        return None
    pairs = pick_distractor_words(word, pool, 3, rng, value=_headword)
    if len(pairs) < 3:
        return None
    opts = [word["headword"]] + [v for v, _ in pairs]
    rng.shuffle(opts)
    q = _base(word, "word_recognition")
    q["prompt"] = _say(word, f"Which word means: {d}", f"Find the word for this meaning: {d}",
                       f"Choose the matching term: {d}")
    q["metadata"]["option_notes"] = _option_notes(pairs, "headword")
    return _finish(q, word["headword"], opts)


def _listening_choice(word, pool, rng):
    pairs = pick_distractor_words(word, pool, 3, rng, value=_headword)
    if len(pairs) < 3:
        return None
    opts = [word["headword"]] + [v for v, _ in pairs]
    rng.shuffle(opts)
    q = _base(word, "listening_choice")
    q["prompt"] = _say(word, "Listen, then choose the word you hear.", "Which word do you hear?",
                       "Play the recording and pick what you heard.")
    q["audio"] = True
    q["metadata"]["option_notes"] = _option_notes(pairs, "headword")
    return _finish(q, word["headword"], opts)


LISTENING_SENTENCE_MAX_WORDS = 25


def _in_text(headword: str, text_low: str, tokens: set) -> bool:
    """True if the headword (or a simple inflection of it) is in the text as a whole word."""
    h = (headword or "").lower().strip()
    if not h:
        return False
    if " " in h or "-" in h:
        return re.search(rf"(?<![a-z]){re.escape(h)}(?![a-z])", text_low) is not None
    return any(f in tokens for f in word_forms(h))


def listening_sentence_source(word: Dict[str, Any]) -> Optional[Tuple[int, str]]:
    """(index, sentence): the first stored example (word_lesson.word_examples order, the same
    list /words/{id}/example-audio indexes) that contains the headword in its exact form and is
    short enough to follow by ear. None when no stored sentence qualifies."""
    from word_lesson import word_examples
    hw = (word.get("headword") or "").strip()
    if not hw:
        return None
    pat = re.compile(rf"(?<![A-Za-z]){re.escape(hw)}(?![A-Za-z])", re.IGNORECASE)
    for i, ex in enumerate(word_examples(word)):
        if pat.search(ex) and len(ex.split()) <= LISTENING_SENTENCE_MAX_WORDS:
            return i, ex
    return None


def _listening_sentence(word, pool, rng):
    """Hear one stored example sentence, then choose which word was in it. Every option except
    the answer is absent from the sentence (no inflection of it either), so exactly one option
    can be heard. The app shows the sentence only in the feedback after answering."""
    src = listening_sentence_source(word)
    if not src:
        return None
    index, sentence = src
    low = sentence.lower()
    tokens = set(re.findall(r"[a-z]+(?:'[a-z]+)?", low))
    absent = [w for w in pool if not _in_text(_headword(w), low, tokens)]
    pairs = pick_distractor_words(word, absent, 3, rng, value=_headword)
    if len(pairs) < 3:
        return None
    opts = [word["headword"]] + [v for v, _ in pairs]
    rng.shuffle(opts)
    q = _base(word, "listening_sentence")
    q["prompt"] = _say(word, "Listen to the sentence, then choose the word you heard in it.",
                       "Which word is in the sentence you hear?", "Play the recording: which of these is in it?")
    q["audio"] = True
    q["audio_kind"] = "sentence"
    q["sentence"] = sentence
    q["example_index"] = index
    q["example"] = sentence          # shown, with the word highlighted, after answering
    q["metadata"]["option_notes"] = {v: "This word was not in the sentence." for v, _ in pairs}
    return _finish(q, word["headword"], opts)


def _listening_spelling(word, pool, rng):
    hw = word["headword"]
    if " " in hw.strip() or len(hw) < 3:
        return None
    q = _base(word, "listening_spelling")
    q["prompt"] = _say(word, "Listen, then type the word you hear.", "Type what you hear.",
                       "Spell the word from the recording.")
    q["input"] = "text"
    q["audio"] = True
    q["hint"] = f"{len(hw)} letters"
    return _finish(q, hw, [])


def _sentence_usage(word, pool, rng):
    if not _definition(word):
        return None
    q = _base(word, "sentence_usage")
    q["prompt"] = f"Write your own sentence using \u201c{word['headword']}\u201d."
    q["input"] = "sentence"
    q["metadata"]["scored"] = False
    return _finish(q, word["headword"], [])


def _relation_select(word, pool, rng, field, mode, label):
    targets = relation_headwords(word, field)
    if not targets:
        return None
    correct = targets[0]
    # every other stored relation (e.g. other synonyms) is excluded from the options
    pairs = pick_distractor_words(word, pool, 3, rng, value=_headword)
    pairs = [(v, w) for v, w in pairs if normalize_headword(v) != normalize_headword(correct)]
    if len(pairs) < 3:
        return None
    opts = [correct] + [v for v, _ in pairs[:3]]
    rng.shuffle(opts)
    q = _base(word, mode)
    q["prompt"] = f"Which word is {label} of \u201c{word['headword']}\u201d?"
    q["metadata"]["option_notes"] = _option_notes(pairs[:3], "headword")
    q["explanation"] = (f"\u201c{correct}\u201d is {'similar' if field == 'synonyms' else 'opposite'} in meaning to "
                        f"\u201c{word['headword']}\u201d ({_definition(word)}).")
    return _finish(q, correct, opts)


def _true_false(word, pool, rng):
    correct_def = _definition(word)
    if not correct_def:
        return None
    show_true = rng.random() > 0.5
    if show_true:
        shown, answer = correct_def, "True"
    else:
        ds = pick_distractors(word, pool, 6, rng, value=_definition)
        sense = _sense_context(word, correct_def, need_sentence=False)
        if sense["polysemous"]:
            # "False" must be false for every meaning of the word, not only the one stored first
            import polysemy
            ds = [d for d in ds if not polysemy.sense_of_definition(word["headword"], d, sense["senses"])]
        if not ds:
            return None
        shown, answer = ds[0], "False"
    q = _base(word, "true_false")
    q["prompt"] = f"\u201c{word['headword']}\u201d means: {shown}"
    return _finish(q, answer, ["True", "False"])


def _spelling(word, pool, rng):
    d = _definition(word)
    if not d:
        return None
    q = _base(word, "spelling")
    q["prompt"] = _say(word, f"Spell the word that means: {d}", f"Type the word for this meaning: {d}",
                       f"Write the term: {d}")
    q["input"] = "text"
    hw = word["headword"]
    q["hint"] = hw[0] + "\u2022" * (len(hw) - 1)
    return _finish(q, hw, [])


def _fill_blank(word, pool, rng, mode="fill_blank"):
    found = _exact_example(word)
    if not found:
        return None
    example, blanked = found
    # distractors with the same part of speech keep the sentence grammatical,
    # so the blank is not answerable from grammar alone
    pairs = [(v, w) for v, w in pick_distractor_words(word, pool, 6, rng, value=_headword)
             if " " not in v.strip()]
    same_pos = [p for p in pairs if p[1].get("part_of_speech") == word.get("part_of_speech")]
    pairs = (same_pos + [p for p in pairs if p not in same_pos])[:3]
    if len(pairs) < 3:
        return None
    opts = [word["headword"]] + [v for v, _ in pairs]
    rng.shuffle(opts)
    q = _base(word, mode)
    verbs = (["Fill the blank", "Choose the missing word", "Complete it"] if mode == "fill_blank"
             else ["Which word completes the sentence", "Choose the missing word", "Complete it"])
    q["prompt"] = _say(word, *[f"{v}:\n{blanked}" for v in verbs])
    q["metadata"]["sentence"] = example
    q["metadata"]["option_notes"] = _option_notes(pairs, "headword")
    return _finish(q, word["headword"], opts)


def _collocation(word, pool, rng):
    """Natural word partners: one stored collocation with the word blanked out
    ("a ____ decision"). Only collocations that contain the exact headword once are
    used, so the answer is the headword itself; distractors share its part of speech."""
    hw = normalize_headword(word.get("headword"))
    usable = []
    for c in word.get("collocations") or []:
        if not isinstance(c, str):
            continue
        toks = c.split()
        idx = [i for i, t in enumerate(toks) if normalize_headword(t.strip(".,;:!?")) == hw]
        if len(toks) >= 2 and len(idx) == 1:
            usable.append((c, toks, idx[0]))
    if not usable or " " in hw:
        return None
    c, toks, i = usable[rng.randrange(len(usable))]
    pairs = [(v, w) for v, w in pick_distractor_words(word, pool, 8, rng, value=_headword) if " " not in v.strip()]
    same_pos = [p for p in pairs if p[1].get("part_of_speech") == word.get("part_of_speech")]
    pairs = (same_pos + [p for p in pairs if p not in same_pos])[:3]
    if len(pairs) < 3:
        return None
    opts = [word["headword"]] + [v for v, _ in pairs]
    rng.shuffle(opts)
    q = _base(word, "collocation")
    phrase = " ".join("____" if j == i else t for j, t in enumerate(toks))
    q["prompt"] = _say(word, f"Which word completes this common phrase?\n{phrase}", f"Choose the missing word:\n{phrase}",
                       f"Complete it:\n{phrase}")
    q["metadata"]["collocation"] = c
    q["metadata"]["option_notes"] = _option_notes(pairs, "headword")
    q["explanation"] = f"\u201c{c}\u201d is a natural combination. {_definition(word) or ''}".strip()
    return _finish(q, word["headword"], opts)


def _practice_item(word, kind):
    items = word.get("practice_items") if isinstance(word.get("practice_items"), dict) else {}
    it = items.get(kind)
    if not isinstance(it, dict):
        return None
    opts, ans = it.get("options"), it.get("answer")
    if not (isinstance(opts, list) and isinstance(ans, int) and 0 <= ans < len(opts)):
        return None
    return it


def _authored(word, rng, kind, mode, prompt):
    """A hand-written, reviewed item (expression_content / admin edit). Options are shuffled
    deterministically per word and mode; the explanation is the item's own."""
    it = _practice_item(word, kind)
    if not it:
        return None
    right = it["options"][it["answer"]]
    opts = list(it["options"])
    rng.shuffle(opts)
    q = _base(word, mode)
    q["prompt"] = prompt + (f"\n{it['sentence']}" if it.get("sentence") else "")
    q["explanation"] = it.get("explanation") or q["explanation"]
    return _finish(q, right, opts)


def _particle_choice(word, pool, rng):
    return _authored(word, rng, "particle", "particle_choice", "Choose the missing word:")


def _word_order(word, pool, rng):
    return _authored(word, rng, "order", "word_order", "Which sentence is correct?")


def _expression_context(word, pool, rng):
    return _authored(word, rng, "context", "expression_context", "Which expression fits best?")


def _definition_recall(word, pool, rng):
    d = _definition(word)
    if not d:
        return None
    q = _base(word, "definition_recall")
    q["prompt"] = f"What does \u201c{word['headword']}\u201d mean? (type the meaning)"
    q["input"] = "text"
    return _finish(q, d, [])


def _context_choice(word, pool, rng):
    correct = _definition(word)
    sense = _sense_context(word, correct) if correct else {"polysemous": False, "sentence": None}
    found = _exact_example(word)
    example = found[0] if found else None
    if sense["polysemous"]:
        # only a sentence that uses the meaning being asked about (the first stored example
        # may show another meaning, e.g. "the capital of France" for capital = money)
        example = sense["sentence"]
    elif not example:
        # an inflected use still shows the word in context (nothing is blanked here)
        forms = word_forms(word.get("headword") or "")
        for ex in _examples(word):
            if any(re.search(rf"(?<![A-Za-z]){re.escape(f)}(?![A-Za-z])", ex, re.IGNORECASE) for f in forms):
                example = ex
                break
    if not example or not correct:
        return None
    if sense["polysemous"]:
        pairs = _sense_safe(sense, pick_distractor_words(word, pool, 8, rng, value=_definition))[:3]
    else:
        pairs = pick_distractor_words(word, pool, 3, rng, value=_definition)
    if len(pairs) < 3:
        return None
    opts = [correct] + [v for v, _ in pairs]
    rng.shuffle(opts)
    q = _base(word, "context_choice")
    q["prompt"] = f"In this sentence, what does \u201c{word['headword']}\u201d mean?\n\u201c{example}\u201d"
    q["metadata"]["sentence"] = example
    q["metadata"]["option_notes"] = _option_notes(pairs, "definition")
    q = _finish(q, correct, opts)
    return _with_sense(q, word, sense) if sense["polysemous"] else q


def _word_usage(word, pool, rng):
    correct = _example(word)
    if not correct or not re.search(re.escape(word["headword"]), correct, re.IGNORECASE):
        return None
    # distractor sentences: other words' examples (they correctly use OTHER words,
    # so they do not correctly use the target word). Deterministic, no fabrication.
    others = [w for w in pool if w.get("id") != word["id"] and _example(w)
              and not re.search(re.escape(word["headword"]), _example(w), re.IGNORECASE)]
    rng.shuffle(others)
    ds = [_example(w) for w in others[:3]]
    if len(ds) < 3:
        return None
    opts = [correct] + ds
    rng.shuffle(opts)
    q = _base(word, "word_usage")
    q["prompt"] = f"Which sentence uses \u201c{word['headword']}\u201d correctly?"
    return _finish(q, correct, opts)


def _confusing_words(word, pool, rng):
    targets = relation_headwords(word, "confusing_words")
    if not targets:
        return None
    d = _definition(word)
    if not d:
        return None
    ds = targets[:3]
    extra = pick_distractors(word, pool, 3 - len(ds), rng, value=lambda w: w.get("headword")) if len(ds) < 3 else []
    opts = [word["headword"]] + ds + extra
    # de-dup preserve order
    seen, clean = set(), []
    for o in opts:
        k = normalize_headword(o)
        if k and k not in seen:
            seen.add(k); clean.append(o)
    if len(clean) < MIN_OPTIONS:
        return None
    rng.shuffle(clean)
    q = _base(word, "confusing_words")
    q["prompt"] = _say(word, f"Which word means: {d}?", f"Find the word for this meaning: {d}",
                       f"Choose the matching term: {d}")
    q["metadata"]["confusing_with"] = targets
    return _finish(q, word["headword"], clean)


def _word_family(word, pool, rng):
    family = [f for f in (relation_headwords(word, "word_family")) if normalize_headword(f) != normalize_headword(word["headword"])]
    if not family:
        return None
    correct = family[0]
    ds = pick_distractors(word, pool, 3, rng, value=lambda w: w.get("headword"))
    ds = [d for d in ds if normalize_headword(d) != normalize_headword(correct)]
    if len(ds) < 3:
        return None
    opts = [correct] + ds[:3]
    rng.shuffle(opts)
    q = _base(word, "word_family")
    q["prompt"] = f"Which word belongs to the same word family as \u201c{word['headword']}\u201d?"
    return _finish(q, correct, opts)


_BUILDERS = {
    "multiple_choice": _mc,
    "synonym_select": lambda w, p, r: _relation_select(w, p, r, "synonyms", "synonym_select", "a synonym"),
    "antonym_select": lambda w, p, r: _relation_select(w, p, r, "antonyms", "antonym_select", "an antonym"),
    "true_false": _true_false,
    "spelling": _spelling,
    "fill_blank": _fill_blank,
    "definition_recall": _definition_recall,
    "sentence_completion": lambda w, p, r: _fill_blank(w, p, r, mode="sentence_completion"),
    "context_choice": _context_choice,
    "word_usage": _word_usage,
    "confusing_words": _confusing_words,
    "word_family": _word_family,
    "word_recognition": _word_recognition,
    "listening_choice": _listening_choice,
    "listening_spelling": _listening_spelling,
    "listening_sentence": _listening_sentence,
    "sentence_usage": _sentence_usage,
    "collocation": _collocation,
    "particle_choice": _particle_choice,
    "word_order": _word_order,
    "expression_context": _expression_context,
}


def build_question(word: Dict[str, Any], mode: str, pool: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """Build one validated question, or None if the canonical content can't
    support this mode (caller should fall back)."""
    builder = _BUILDERS.get(mode)
    if not builder:
        return None
    q = builder(word, pool, _rng(word["id"], mode))
    if q is None or not validate_question(q):
        return None
    leaks = answer_leak.check_question(q, word.get("headword"))
    if leaks:
        _log_leak(word.get("id"), mode, leaks)
        return None                       # the caller falls back to another mode, or skips the word
    q.setdefault("difficulty", 0.5)
    return q


_LEAK_LOGGED: Dict[Tuple[str, str], bool] = {}


def _log_leak(word_id: Any, mode: str, codes: List[str]) -> None:
    """One line per word and mode per process: content ids and rule codes only."""
    key = (str(word_id), mode)
    if key in _LEAK_LOGGED:
        return
    if len(_LEAK_LOGGED) > 5000:
        _LEAK_LOGGED.clear()
    _LEAK_LOGGED[key] = True
    import json
    import logging
    logging.getLogger("vocabist").info(json.dumps({"event": "question_leak_rejected", "word_id": str(word_id),
                                                   "mode": mode, "codes": codes}))


# --------------------------------------------------------------------------- #
# adaptive mode selection + fallback
# --------------------------------------------------------------------------- #
def _last_result(progress: Dict[str, Any]) -> Optional[int]:
    recent = (progress or {}).get("recent_results") or []
    if recent:
        return recent[-1]
    if (progress or {}).get("times_seen"):
        return 1 if (progress or {}).get("consecutive_correct", 0) > 0 else 0
    return None


LONG_GAP_DAYS = 21


def _days_since(v: Any, now: Optional[datetime]) -> Optional[float]:
    if v is None or now is None:
        return None
    if isinstance(v, str):
        try:
            v = datetime.fromisoformat(v.replace("Z", "+00:00"))
        except ValueError:
            return None
    if not isinstance(v, datetime):
        return None
    if v.tzinfo is None:
        v = v.replace(tzinfo=timezone.utc)
    return (now - v).total_seconds() / 86400


def needs_reinforcement(progress: Optional[Dict[str, Any]]) -> bool:
    """Two misses in the last three answers: show a short recap before asking again."""
    recent = list((progress or {}).get("recent_results") or [])[-3:]
    return recent.count(0) >= 2


def select_practice_mode(word: Dict[str, Any], progress: Optional[Dict[str, Any]],
                         session_modes: Optional[List[str]] = None,
                         now: Optional[datetime] = None) -> Tuple[str, List[str]]:
    """Deterministically choose a concrete mode from learner state (Phase D
    signals: status, mastery, recent results, time since last review) and the
    available canonical content. Recognition first for new or shaky words,
    production (spelling, context, opposites) once recall is reliable.
    Returns (mode, reason_codes)."""
    progress = progress or {}
    session_modes = session_modes or []
    status = progress.get("status", "NEW")
    mastery = float(progress.get("mastery_score", 0))
    last = _last_result(progress)
    reasons: List[str] = []

    has_conf = bool(relation_headwords(word, "confusing_words"))
    tiers: List[str]
    if (word.get("entry_type") or "word") in EXPRESSION_TYPES:
        # Expressions: meaning first, then the expression in a situation, then its grammar
        # (particle, word order), then producing its meaning from memory.
        reasons.append("expression")
        if status in ("NEW", "SEEN"):
            tiers = ["multiple_choice", "expression_context"]
        elif status == "LEARNING":
            tiers = ["expression_context", "particle_choice", "multiple_choice"]
        elif status == "RECALLING":
            tiers = ["word_order", "particle_choice", "expression_context", "definition_recall"]
        else:
            tiers = ["definition_recall", "word_order", "expression_context", "particle_choice"]
    elif status in ("NEW", "SEEN"):
        reasons.append("high_recognition")
        tiers = ["multiple_choice", "word_recognition", "synonym_select"]
    elif status == "LEARNING":
        reasons.append("weak_recall")
        tiers = ["word_recognition", "fill_blank", "synonym_select", "listening_choice", "multiple_choice"]
    elif status == "RECALLING":
        reasons.append("needs_context")
        tiers = ["fill_blank", "context_choice", "collocation", "antonym_select", "spelling", "listening_spelling",
                 "word_recognition"]
    else:  # MASTERED
        reasons.append("mastery_challenge")
        tiers = ["spelling", "context_choice", "collocation", "antonym_select", "listening_spelling", "synonym_select"]

    # Skill balance (Smart Review, smart_review.py): a word becomes RECALLING only after a
    # correct recall answer and MASTERED only after recall AND context answers, so a word
    # that keeps being recognised is asked to be recalled, and one that is recalled is
    # asked in context. Applied only after a correct answer; the rules below (long gap,
    # confusing pair, mistakes) still come first when they apply.
    sk = progress.get("skills") if isinstance(progress.get("skills"), dict) else {}

    def _n(k):
        try:
            return int(sk.get(k) or 0)
        except (TypeError, ValueError):
            return 0
    recognised = _n("recognition") or int(progress.get("times_correct") or 0)
    if status in ("LEARNING", "RECALLING", "MASTERED") and last == 1:
        if recognised >= 2 and _n("recall") == 0:
            reasons.append("needs_recall")
            tiers = ["spelling", "listening_spelling"] + tiers
        elif _n("recall") > 0 and _n("context") == 0:
            reasons.append("needs_context_evidence")
            tiers = ["fill_blank", "context_choice", "sentence_completion"] + tiers

    gap = _days_since(progress.get("last_reviewed_at"), now)
    if status in ("RECALLING", "MASTERED") and gap is not None and gap >= LONG_GAP_DAYS:
        reasons.append("long_gap")
        tiers = ["word_recognition", "context_choice"] + tiers
    if has_conf and last == 0:
        reasons.append("confusing_pair")
        tiers = ["confusing_words"] + tiers
    if needs_reinforcement(progress):
        reasons.append("repeated_errors")
        tiers = ["multiple_choice", "word_recognition"] + tiers
    elif last == 0 and mastery < 40:
        reasons.append("recent_error")
        tiers = ["multiple_choice"] + tiers

    # prefer a mode not just used, when an equally-valid alternative exists
    seen, ordered = set(), []
    for m in [m for m in tiers if m not in session_modes[-2:]] + tiers:
        if m not in seen:
            seen.add(m)
            ordered.append(m)
    return ordered[0] if ordered else "multiple_choice", reasons


# canonical fallback order when the chosen mode can't be built (typed-meaning
# recall is not used: it cannot be scored reliably without a language model)
_FALLBACK_ORDER = ["multiple_choice", "word_recognition", "fill_blank", "context_choice",
                   "spelling", "synonym_select", "true_false"]


def generate_question(word: Dict[str, Any], pool: List[Dict[str, Any]],
                      progress: Optional[Dict[str, Any]] = None,
                      requested_mode: Optional[str] = None,
                      session_modes: Optional[List[str]] = None,
                      allow_audio: bool = True,
                      now: Optional[datetime] = None) -> Optional[Dict[str, Any]]:
    """Resolve the mode (respecting an explicit request; ``mixed_adaptive``/None
    → adaptive selection), build it, and gracefully fall back through other
    valid modes. Returns a validated question or None if nothing can be built."""
    reasons: List[str] = []
    if requested_mode and requested_mode not in ("mixed_adaptive", None):
        first = requested_mode
    else:
        first, reasons = select_practice_mode(word, progress, session_modes, now)

    tried = []
    order = [first] + [m for m in _FALLBACK_ORDER if m != first]
    for mode in order:
        if not allow_audio and mode in AUDIO_MODES:
            continue
        tried.append(mode)
        q = build_question(word, mode, pool)
        if q:
            q["difficulty"] = round(float((progress or {}).get("difficulty", 0.5) or 0.5), 3)
            q["metadata"]["reason_codes"] = reasons
            q["metadata"]["selected_mode"] = q["mode"]
            q["reinforce"] = needs_reinforcement(progress)
            if len(tried) > 1:
                q["metadata"]["fell_back_from"] = first
            return q
    return None


def rebuild_question(word: Dict[str, Any], mode: str, pool: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """Rebuild a question deterministically (same word + mode → same answer) so
    the server can score an answer without trusting the client."""
    if mode not in _BUILDERS or mode in UNSCORED_MODES:
        return None
    q = build_question(word, mode, pool)
    if q and mode in ("multiple_choice", "context_choice"):
        # a session started before the leak fix showed the stored definition as the right option;
        # choosing it is still right (server-side only: never sent to the app)
        raw = _stored_definition(word)
        if raw and _norm_text(raw) != _norm_text(str(q["answer"])):
            q["accepted_answers"] = [raw]
    return q


# --------------------------------------------------------------------------- #
# answer evaluation
# --------------------------------------------------------------------------- #
def _norm_text(s: str) -> str:
    # Accents are folded first ('café' and 'cafe' both -> 'cafe'), so a learner who types
    # without diacritics is still right and an accented word is not reduced to 'caf'.
    import unicodedata
    s = unicodedata.normalize("NFKD", (s or "").lower().strip())
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = re.sub(r"[^a-z0-9 ]", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def score_answer(question: Dict[str, Any], answer: str,
                 response_time_ms: int = 0) -> Dict[str, Any]:
    """Deterministic evaluation. Option modes → normalized equality. Spelling →
    normalized exact word. definition_recall → token-overlap (≥0.6) so exact
    wording isn't required. No LLM."""
    mode = question.get("mode")
    correct = str(question.get("answer", ""))
    na = _norm_text(answer)
    nc = _norm_text(correct)
    reasons: List[str] = []

    if mode == "definition_recall":
        ct = set(nc.split())
        at = set(na.split())
        overlap = len(ct & at) / len(ct) if ct else 0.0
        ok = na == nc or (len(na) >= 3 and overlap >= 0.6)
        reasons.append("meaning_match" if ok else "meaning_mismatch")
    elif mode in TEXT_MODES:  # spelling
        ok = na == nc
        reasons.append("correct_spelling" if ok else "spelling_error")
    else:
        ok = na == nc or any(na == _norm_text(str(a)) for a in question.get("accepted_answers") or [])
        reasons.append("correct_option" if ok else "wrong_option")

    return {"correct": bool(ok), "normalized_answer": na,
            "response_time_ms": response_time_ms, "reason_codes": reasons}
