"""Model output -> stored record shapes, and the validation of every kind.

Scenarios, comparisons and word entries are built in exactly the shapes the existing tables
store, with the existing builders' conventions (content_batches.library, expression_content),
and are validated by the existing publish gates plus the library quality checks:

    scenario    scenarios.readiness(reviewed=True) + library_quality.scenario_problems
    comparison  expressions.comparison_readiness(reviewed=True) + library_quality.comparison_problems
    word        content_validation.validate_word + content_quality.publish_readiness(reviewed=True)

Drills (Listen and Repeat) and listening exercises have no table yet; their validators below
are new. Every kind also gets the Phase 2 checks (`common_problems`): English-only text, no AI
filler, no verification or source claims, no invented etymology, no audio claims.

A validation result is {"ok", "problems" (block acceptance), "flags" (accepted, but marked for
a person to check: regional usage claims, IPA, reduced forms, sensitive topics)}.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Sequence, Tuple

import expressions as ex
import library_quality as lq
import scenarios as sc
from content_batches.library import _rotate, _title
from content_pipeline import normalize as nz
from content_quality import uses_word

VARIANTS = ex.VARIANTS
REGISTERS = ("formal", "neutral", "informal")
TOPICS = ("everyday", "business", "academic", "science", "emotions", "society")
DRILL_FOCUS = ("word", "minimal_pair", "consonant", "vowel", "word_stress", "sentence_stress", "intonation",
               "connected_speech", "linking", "reduced_form", "sentence", "long_sentence")
LISTENING_GENRES = ("dialogue", "conversation", "announcement", "story", "interview", "workplace", "lecture",
                    "travel", "news")
LISTENING_QUESTION_TYPES = ("gist", "detail", "inference", "vocabulary", "attitude", "sequence")
WORDS_PER_MINUTE = 140          # duration estimate for text that has no audio yet
LISTENING_WORDS = {"A1": (40, 180), "A2": (60, 240), "B1": (90, 330), "B2": (120, 420), "C1": (150, 520),
                   "C2": (150, 600)}
NO_AUDIO = {"status": "not_generated"}

# Phase 2 content rules, shared by all kinds
FILLER = ("as an ai", "language model", "delve", "in today's fast-paced", "it is important to note",
          "in conclusion,", "tapestry", "embark on a journey", "unlock your potential", "lorem ipsum")
CLAIMS = ("verified by", "reviewed by an editor", "native speaker checked", "audio recorded", "source: oxford",
          "cambridge dictionary says", "according to the oxford", "according to merriam")
ETYMOLOGY = ("originally", "comes from", "the origin", "dates back", "was first used", "etymology", "derives from",
             "derived from")
SENSITIVE = ("suicide", "terroris", "racist", "rape", "drug dealer", "kill yourself", "porn", "nazi")
_QUOTE_CHARS = re.compile(r"[“”\"«»]")
_LOANWORD_ACCENTS = re.compile(r"[éèêëàâäïîôöüûç°×]")
_IPA = re.compile(r"[ɪəˈˌæʊʌɒɔɑɜθðʃʒŋːɛɐɚɝʤʧɹ]")
REGIONAL_WORDS = ("british", "american", "uk ", " us ", "australian", "canadian", "in the uk", "in the us")


def _strings(obj: Any) -> List[str]:
    if isinstance(obj, str):
        return [obj]
    if isinstance(obj, dict):
        return [s for k, v in obj.items() if not str(k).startswith("_") for s in _strings(v)]
    if isinstance(obj, (list, tuple)):
        return [s for v in obj for s in _strings(v)]
    return []


def common_problems(record: Dict[str, Any]) -> Tuple[List[str], List[str]]:
    texts = _strings(record)
    blob = " ".join(texts).lower().replace("’", "'")
    problems: List[str] = []
    flags: List[str] = []
    for t in texts:
        # English text, plus the accented letters of loanwords English uses (café, naïve, résumé)
        if not sc.LATIN.match(_IPA.sub("e", _LOANWORD_ACCENTS.sub("e", t.replace("\n", " ")))):
            problems.append("non_english_characters")
            break
    if any(_IPA.search(t) for t in texts):
        flags.append("ipa_needs_expert_check")
    for f in FILLER:
        if f in blob:
            problems.append(f"ai_filler:{f.strip()}")
    for c in CLAIMS:
        if c in blob:
            problems.append(f"verification_claim:{c}")
    for e in ETYMOLOGY:
        if e in blob:
            problems.append(f"etymology_claim:{e}")
    if re.search(r"https?://|www\.|\.mp3|\.wav", blob):
        problems.append("url_or_audio_reference")
    for s in SENSITIVE:
        if re.search(r"\b" + re.escape(s), blob):          # word start: "grapes" is not a match
            flags.append(f"sensitive_topic:{s}")
    if any(w in f" {blob} " for w in REGIONAL_WORDS) or record.get("regional_notes"):
        flags.append("regional_usage_claim")
    return problems, flags


def _result(problems: List[str], flags: List[str]) -> Dict[str, Any]:
    return {"ok": not problems, "problems": sorted(set(problems)), "flags": sorted(set(flags))}


def _clean(s: Any) -> str:
    return re.sub(r"\s+", " ", str(s or "")).strip()


def _list(v: Any) -> List[Any]:
    """A model sometimes returns one string where a list was asked for."""
    if isinstance(v, (list, tuple)):
        return list(v)
    return [v] if isinstance(v, (str, dict)) and v else []


def _opts(q: Dict[str, Any]) -> Optional[List[str]]:
    """Model questions give the right option and the wrong ones; the right one goes first."""
    right = _clean(q.get("correct"))
    wrong = [_clean(w) for w in _list(q.get("wrong")) if _clean(w)]
    if not right or not wrong:
        return None
    return [right] + [w for w in wrong if w.lower() != right.lower()][:3]


# ------------------------------------------------------------------ scenarios
def build_scenario(raw: Dict[str, Any], *, rid: str, category: str, level: str) -> Dict[str, Any]:
    text_parts = [raw.get("context") or ""] + [d.get("text", "") for d in raw.get("dialogue") or [] if isinstance(d, dict)]
    text = " ".join(text_parts).lower().replace("’", "'")
    vocab = [{"headword": _clean(v.get("headword")).lower(), "note": _clean(v.get("note"))}
             for v in raw.get("vocabulary") or [] if isinstance(v, dict)]
    vocab = [v for v in vocab if v["headword"] and v["note"] and uses_word(text, v["headword"])]
    exprs = [_clean(e).lower().rstrip(".!?") for e in _list(raw.get("key_expressions")) if _clean(e)]
    exprs = list(dict.fromkeys(e for e in exprs if e.replace("’", "'") in text))
    qs = []
    for q in raw.get("questions") or []:
        if not isinstance(q, dict):
            continue
        o = _opts(q)
        if o:
            qs.append({"type": _clean(q.get("type")), "prompt": _clean(q.get("prompt")), "options": o,
                       "explanation": _clean(q.get("explanation"))})
    reply = raw.get("reply") if isinstance(raw.get("reply"), dict) else {}
    target = _clean(reply.get("target"))
    return {
        "id": rid, "title": _clean(raw.get("title"))[:120], "category": category, "level": level,
        "objective": _clean(raw.get("objective")), "context": _clean(raw.get("context")),
        "dialogue": [{"speaker": _clean(d.get("speaker")), "text": _clean(d.get("text"))}
                     for d in raw.get("dialogue") or [] if isinstance(d, dict)],
        "questions": _rotate(rid, qs, 7),
        "vocabulary": vocab[:8],
        "key_expressions": exprs[:8],
        "regional_notes": [{"variant": _clean(n.get("variant")).lower(), "note": _clean(n.get("note"))}
                           for n in raw.get("regional_notes") or [] if isinstance(n, dict)],
        "writing_task": {"prompt": f"In two or three sentences, write what you would say in this situation. Use “{target}”."},
        "response_tasks": [{"turn": _clean(reply.get("turn")) or "You", "prompt": _clean(reply.get("prompt")),
                            "target": target, "model_answer": _clean(reply.get("model_answer"))}],
    }


def validate_scenario(s: Dict[str, Any]) -> Dict[str, Any]:
    gate = sc.readiness({**s, "status": "REVIEW", "provenance": "AI_GENERATED"}, reviewed=True)
    problems = [f"gate:{b['code']}" for b in gate["blocking"]]
    problems += [f"quality:{p}" for p in lq.scenario_problems(s)]
    if len(s.get("dialogue") or []) < 4:
        problems.append("dialogue_too_short")
    if len(s.get("questions") or []) < 4:
        problems.append("few_questions")
    if not s.get("key_expressions"):
        problems.append("no_key_expression_in_text")
    if len(s.get("vocabulary") or []) < 2:
        problems.append("few_vocabulary_items_in_text")
    p, f = common_problems(s)
    return _result(problems + p, f)


# ------------------------------------------------------------------ comparisons
def build_comparison(raw: Dict[str, Any], *, rid: str, level: str) -> Dict[str, Any]:
    items = []
    for i in raw.get("items") or []:
        if not isinstance(i, dict):
            continue
        exs = [_clean(e) for e in _list(i.get("examples")) if _clean(e)]
        item = {"headword": _clean(i.get("headword")), "part_of_speech": _clean(i.get("part_of_speech")).lower(),
                "meaning": _clean(i.get("meaning")), "use": _clean(i.get("use")), "grammar": _clean(i.get("grammar")),
                "example": exs[0] if exs else "", "examples": exs[:3]}
        if raw.get("spelling_confusion"):
            item["confusion"] = "spelling"
        items.append(item)
    heads = [i["headword"] for i in items]
    qs = []
    for q in raw.get("questions") or []:
        if isinstance(q, dict):
            o = _opts(q)
            if o:
                qs.append({"prompt": _clean(q.get("prompt")), "options": o, "explanation": _clean(q.get("explanation"))})
    return {
        "id": rid, "title": _title(heads) if heads else "", "level": level, "headwords": heads,
        "summary": _clean(raw.get("summary")), "items": items,
        "typical_errors": [{"wrong": _clean(e.get("wrong")), "right": _clean(e.get("right"))}
                           for e in raw.get("typical_errors") or [] if isinstance(e, dict)],
        "questions": _rotate(rid, qs, 3),
        "regional_notes": [{"variant": _clean(n.get("variant")).lower(), "note": _clean(n.get("note"))}
                           for n in raw.get("regional_notes") or [] if isinstance(n, dict)],
    }


def validate_comparison(c: Dict[str, Any]) -> Dict[str, Any]:
    gate = ex.comparison_readiness({**c, "status": "REVIEW", "provenance": "AI_GENERATED"}, reviewed=True)
    problems = [f"gate:{b['code']}" for b in gate["blocking"]]
    problems += [f"quality:{p}" for p in lq.comparison_problems(c)]
    flags: List[str] = []
    heads = [nz.headword_key(h) for h in c.get("headwords") or []]
    if len(set(heads)) != len(heads):
        problems.append("repeated_headword")
    if len(c.get("typical_errors") or []) < 2:
        problems.append("few_typical_errors")              # the library standard (tests/test_content_library.py)
    for e in c.get("typical_errors") or []:
        w, r = set(nz.tokens(e.get("wrong"))), set(nz.tokens(e.get("right")))
        if len(w & r) / max(1, len(w | r)) < 0.12:
            problems.append("typical_error_not_a_minimal_edit")   # the "wrong" line must be a near-copy of the right one
            break
    for i in c.get("items") or []:
        if len(i.get("examples") or []) < 2:
            problems.append("few_examples")
            break
        if not (i.get("part_of_speech") and i.get("meaning") and i.get("use")):
            problems.append("item_missing_part_of_speech_meaning_or_use")
            break
    for q in c.get("questions") or []:
        right = q["options"][q["answer"]]
        if not any(uses_word(right, h) or h.lower() in right.lower() for h in c.get("headwords") or []):
            flags.append("answer_form_check")   # e.g. irregular forms (stole); a person confirms
            break
    p, f = common_problems(c)
    return _result(problems + p, flags + f)


# ------------------------------------------------------------------ words (phrasal verbs, idioms, expressions)
def _practice(raw: Dict[str, Any], key: str, rid: str, step: int) -> Optional[Dict[str, Any]]:
    q = raw.get(key)
    if not isinstance(q, dict):
        return None
    o = _opts(q)
    if not o:
        return None
    rot = _rotate(rid, [{"options": o}], step)[0]
    item = {"options": rot["options"], "answer": rot["answer"], "explanation": _clean(q.get("explanation"))}
    if key != "order":
        item = {"sentence": _clean(q.get("sentence")), **item}
    return item


def build_word(raw: Dict[str, Any], *, entry_type: str, level: str, topic: str) -> Dict[str, Any]:
    """The same shape as expression_content._pv / _ex (the curated phrasal verbs and idioms)."""
    from expression_content import _ex, _pv
    head = _clean(raw.get("headword")).lower().rstrip(".!?") if entry_type == "phrasal_verb" else _clean(raw.get("headword")).rstrip(".")
    key = nz.slug(head)
    prac_raw = raw.get("practice") if isinstance(raw.get("practice"), dict) else {}
    practice = {}
    for k, step in (("particle", 3), ("order", 5), ("context", 7)):
        if entry_type != "phrasal_verb" and k != "context":
            continue
        it = _practice(prac_raw, k, key, step)
        if it:
            practice[k] = it
    register = _clean(raw.get("register")).lower() or "neutral"
    regional = [(_clean(n.get("variant")).lower(), _clean(n.get("note"))) for n in raw.get("regional_notes") or []
                if isinstance(n, dict)]
    # relation and collocation lists hold plain phrases: no quote marks; a collocation must contain
    # the expression itself (content_quality MALFORMED_COLLOCATIONS)
    def plain(v: Any) -> str:
        t = _clean(v)
        if "..." in t or "…" in t:
            return ""                                   # a frame ("Could you ...?") is not a relation
        return re.sub(r"[?!.,;:]+", "", _QUOTE_CHARS.sub("", t)).strip()
    related = [plain(r) for r in _list(raw.get("related")) if plain(r) and plain(r).lower() != head.lower()][:6]
    colls = [plain(c) for c in _list(raw.get("collocations")) if plain(c) and uses_word(plain(c), head)][:6]
    common = dict(register=register, regional=regional, related=related,
                  mistakes=_clean(raw.get("common_mistake")) or None, collocations=colls)
    if entry_type == "phrasal_verb":
        meanings = [{"definition": _clean(m.get("definition")), "example": _clean(m.get("example"))}
                    for m in raw.get("meanings") or [] if isinstance(m, dict) and _clean(m.get("definition"))][:4]
        if not meanings:
            meanings = [{"definition": "", "example": ""}]
        sep = raw.get("separable")
        trans = _clean(raw.get("transitivity")).lower()
        return _pv(head, level, topic, meanings, trans, None if trans == "intransitive" else bool(sep), practice,
                   grammar=[_clean(g) for g in _list(raw.get("grammar_patterns")) if _clean(g)][:4], **common)
    lit = (_clean(raw.get("literal_meaning")) or None) if entry_type == "idiom" else None
    dialogue = [(_clean(d.get("speaker")), _clean(d.get("text"))) for d in raw.get("dialogue") or [] if isinstance(d, dict)][:4]
    return _ex(head, entry_type, level, topic, _clean(raw.get("definition")), _clean(raw.get("example")), practice,
               literal=lit, dialogue=dialogue, easy=_clean(raw.get("easy_example")) or None, **common)


def validate_word(w: Dict[str, Any], *, known_headwords: Optional[set] = None) -> Dict[str, Any]:
    import content_quality as cq
    import content_validation as cv
    if not str(w.get("headword") or "").strip():
        return _result(["missing_headword"], [])
    problems = []
    res = cv.validate_word(dict(w))
    problems += [f"schema:{e['code']}" for e in (res.to_dict().get("errors") or [])]
    gate = cq.publish_readiness({**w, "status": "REVIEW", "provenance": "AI_GENERATED"}, reviewed=True,
                                known_headwords=known_headwords)
    problems += [f"gate:{b['code']}" for b in gate["blocking"]]
    if w.get("register") not in REGISTERS:
        problems.append("invalid_register")
    if "..." in str(w.get("headword") or "") or "…" in str(w.get("headword") or ""):
        problems.append("template_headword")          # a frame such as "Can I have ...?" is not an entry
    examples = [w.get("example")] + [m.get("example") for m in w.get("meanings") or []]
    for e in examples:
        if e and lq.sentence_problems(e, "example"):
            problems.append("example_sentence_form")
            break
    if not uses_word(w.get("example"), w.get("headword") or "", pos=w.get("part_of_speech")):
        problems.append("example_lacks_headword")
    if not (w.get("practice_items") or {}).get("context"):
        problems.append("no_context_exercise")
    for m in w.get("meanings") or []:
        if m.get("example") and not uses_word(m["example"], w.get("headword") or "", pos=w.get("part_of_speech")):
            problems.append("sense_example_lacks_headword")
            break
    flags = []
    if w.get("register") == "informal":
        flags.append("informal_register")
    p, f = common_problems(w)
    return _result(problems + p, flags + f)


# ------------------------------------------------------------------ drills (Listen and Repeat; text only)
_WORD = re.compile(r"^[A-Za-z][A-Za-z'\-]*$")


def build_drill(raw: Dict[str, Any], *, rid: str, focus: str, level: str) -> Dict[str, Any]:
    pair = [_clean(p).lower() for p in _list(raw.get("pair")) if _clean(p)][:2]
    text = _clean(raw.get("text"))
    if focus == "minimal_pair" and len(pair) == 2 and not text:
        text = f"{pair[0]} / {pair[1]}"
    d = {"id": rid, "focus": focus, "level": level, "text": text, "tip": _clean(raw.get("tip")),
         "sound": _clean(raw.get("sound")), "examples": [_clean(e) for e in _list(raw.get("examples")) if _clean(e)][:3],
         "variant": (_clean(raw.get("variant")).lower() or "international"), "audio": dict(NO_AUDIO)}
    if focus == "minimal_pair":
        d["pair"] = pair
    if focus in ("word_stress", "sentence_stress"):
        d["stress"] = _clean(raw.get("stress"))
    if focus == "reduced_form":
        d["full_form"] = _clean(raw.get("full_form"))
        d["reduced_form"] = _clean(raw.get("reduced_form"))
    if focus == "intonation":
        d["pattern"] = _clean(raw.get("pattern")).lower()
    return d


def _pair_forms(word: str) -> set:
    w = (word or "").strip().lower().replace("’", "'")
    forms = {w, w.replace("'", "")}
    if w in ("can't", "cannot", "cant"):
        forms |= {"can't", "cannot", "cant"}
    return {f for f in forms if f}


def _pair_covered(examples: Sequence[str], word: str) -> bool:
    """The word (or an accepted spelling/contraction of it) appears in an example."""
    forms = _pair_forms(word)
    for e in examples:
        if any(uses_word(e, f) for f in forms):
            return True
    return False


def validate_drill(d: Dict[str, Any]) -> Dict[str, Any]:
    problems, flags = [], ["pronunciation_detail_needs_expert_check"]
    focus, text = d.get("focus"), d.get("text") or ""
    if focus not in DRILL_FOCUS:
        problems.append("invalid_focus")
    if d.get("level") not in ("A1", "A2", "B1", "B2", "C1", "C2"):
        problems.append("invalid_level")
    if not (1 <= len(text) <= 300):
        problems.append("text_length")            # the TTS limit (server.clean_for_tts) is 300 characters
    if not d.get("tip") or len(d["tip"]) > 240:
        problems.append("tip_missing_or_long")
    if d.get("variant") not in VARIANTS:
        problems.append("invalid_variant")
    if d.get("audio") != NO_AUDIO:
        problems.append("audio_claimed")
    if focus in ("word", "consonant", "vowel", "word_stress"):
        if not all(_WORD.match(t) for t in text.split()) or len(text.split()) > 2:
            problems.append("not_a_word")
        for e in d.get("examples") or []:
            if lq.sentence_problems(e, "example") or not uses_word(e, text):
                problems.append("example_sentence")
                break
    if focus == "minimal_pair":
        pair = d.get("pair") or []
        if len(pair) != 2 or pair[0] == pair[1] or not all(_WORD.match(p) for p in pair):
            problems.append("invalid_pair")
        elif abs(len(pair[0]) - len(pair[1])) > 3:
            problems.append("pair_not_minimal")
        else:
            exs = [e for e in d.get("examples") or [] if isinstance(e, str)]
            # every example must use one of the pair, and each word must appear somewhere in
            # the examples: a pair drill cannot teach from unrelated sentences ("bit / beat"
            # with "It is hot outside" is a real defect this catches)
            if any(not any(_pair_covered([e], w) for w in pair) for e in exs):
                problems.append("pair_example_mismatch")
            for w in pair:
                if not _pair_covered(exs, w):
                    problems.append("pair_example_missing_word")
                    break
    if focus in ("word_stress", "sentence_stress"):
        st = d.get("stress") or ""
        if st.lower() != text.lower() or st == st.lower() or st == st.upper():
            problems.append("stress_marking")
    if focus in ("sentence", "long_sentence", "sentence_stress", "intonation", "connected_speech", "linking", "reduced_form"):
        if lq.sentence_problems(text, "text"):
            problems.append("sentence_form")
        words = len(text.split())
        if focus == "sentence" and not (3 <= words <= 12):
            problems.append("sentence_length")
        if focus == "long_sentence" and not (12 <= words <= 35):
            problems.append("sentence_length")
    if focus == "reduced_form":
        if not d.get("full_form") or not d.get("reduced_form"):
            problems.append("reduced_form_missing")
        flags.append("informal_spoken_form")
    if focus == "intonation" and d.get("pattern") not in ("rising", "falling", "rise-fall", "fall-rise"):
        problems.append("intonation_pattern")
    if d.get("sound"):
        flags.append("ipa_needs_expert_check")
    p, f = common_problems({k: v for k, v in d.items() if k not in ("audio", "variant")})
    return _result(problems + p, flags + f)


# ------------------------------------------------------------------ listening exercises (text only)
def build_listening(raw: Dict[str, Any], *, rid: str, genre: str, level: str) -> Dict[str, Any]:
    transcript = [{"speaker": _clean(t.get("speaker")), "text": _clean(t.get("text"))}
                  for t in raw.get("transcript") or [] if isinstance(t, dict)]
    words = sum(len(t["text"].split()) for t in transcript)
    qs = []
    for q in raw.get("questions") or []:
        if isinstance(q, dict):
            o = _opts(q)
            if o:
                qs.append({"type": _clean(q.get("type")).lower(), "prompt": _clean(q.get("prompt")), "options": o,
                           "explanation": _clean(q.get("explanation")), "evidence": _clean(q.get("evidence"))})
    return {
        "id": rid, "title": _clean(raw.get("title"))[:120], "genre": genre, "level": level,
        "speakers": [{"name": _clean(s.get("name")), "role": _clean(s.get("role"))}
                     for s in raw.get("speakers") or [] if isinstance(s, dict)],
        "transcript": transcript, "questions": _rotate(rid, qs, 5),
        "word_count": words, "estimated_duration_s": round(words * 60 / WORDS_PER_MINUTE),
        "variant": _clean(raw.get("variant")).lower() or "international", "audio": dict(NO_AUDIO),
    }


def validate_listening(x: Dict[str, Any]) -> Dict[str, Any]:
    problems, flags = [], []
    level = x.get("level")
    if level not in LISTENING_WORDS:
        problems.append("invalid_level")
    if x.get("genre") not in LISTENING_GENRES:
        problems.append("invalid_genre")
    if not x.get("title"):
        problems.append("missing_title")
    tr = x.get("transcript") or []
    names = {s["name"] for s in x.get("speakers") or [] if s.get("name")}
    if not tr:
        problems.append("missing_transcript")
    for t in tr:
        if not t["speaker"] or not t["text"]:
            problems.append("malformed_transcript_line")
            break
        if names and t["speaker"] not in names:
            problems.append("unknown_speaker")
            break
        if lq.sentence_problems(t["text"], "transcript"):
            problems.append("transcript_sentence_form")
            break
    if x.get("genre") in ("dialogue", "conversation", "interview", "workplace", "travel") and len({t["speaker"] for t in tr}) < 2:
        problems.append("needs_two_speakers")
    if x.get("genre") == "conversation" and len({t["speaker"] for t in tr}) < 3:
        problems.append("needs_three_speakers")
    lo, hi = LISTENING_WORDS.get(level, (0, 10 ** 6))
    if not (lo <= x.get("word_count", 0) <= hi):
        problems.append("length_for_level")
    full = nz.norm_text(" ".join(t["text"] for t in tr))
    qs = x.get("questions") or []
    if len(qs) < 4:
        problems.append("few_questions")
    if len({q["type"] for q in qs}) < 2:
        problems.append("few_question_types")
    for q in qs:
        if q["type"] not in LISTENING_QUESTION_TYPES:
            problems.append("invalid_question_type")
        if not q.get("explanation"):
            problems.append("missing_explanation")
        if len({o.lower() for o in q["options"]}) != len(q["options"]) or not (3 <= len(q["options"]) <= 4):
            problems.append("bad_options")
        ev = nz.norm_text(q.get("evidence"))
        if not ev or ev not in full:
            problems.append("evidence_not_in_transcript")   # every answer must be supported by the transcript
        ans = q.get("answer")
        if not isinstance(ans, int) or isinstance(ans, bool) or not (0 <= ans < len(q["options"])):
            # an edited or corrected record with a bad answer key is refused by the gate, not a server error
            problems.append("answer_out_of_range")
            continue
        if nz.norm_text(q["options"][ans]) and nz.norm_text(q["options"][ans]) in nz.norm_text(q["prompt"]):
            problems.append("answer_in_prompt")
    if x.get("audio") != NO_AUDIO:
        problems.append("audio_claimed")
    if x.get("variant") not in VARIANTS:
        problems.append("invalid_variant")
    if answer_length_cues(qs):
        flags.append("answer_length_cue")       # a reviewer balances the options; not blocking (Track B closure)
    p, f = common_problems({k: v for k, v in x.items() if k not in ("audio", "variant")})
    return _result(sorted(set(problems)) + p, flags + f)


def answer_length_cues(questions) -> List[int]:
    """Indexes of questions whose correct option gives itself away by length: it is the longest option, at
    least 30% and 10 characters longer than every distractor (measured on the 385 Track B exercises: 523 of
    1,911 questions). Learners can then pick it without listening."""
    out = []
    for i, q in enumerate(questions or []):
        opts, a = (q or {}).get("options") or [], (q or {}).get("answer")
        if not isinstance(a, int) or not (0 <= a < len(opts)) or len(opts) < 2:
            continue
        right, rest = len(str(opts[a])), max(len(str(o)) for j, o in enumerate(opts) if j != a)
        if right >= 1.3 * rest and right - rest >= 10:
            out.append(i)
    return out


BUILDERS = {"scenario": build_scenario, "comparison": build_comparison, "word": build_word,
            "drill": build_drill, "listening": build_listening}
VALIDATORS = {"scenario": validate_scenario, "comparison": validate_comparison, "word": validate_word,
              "drill": validate_drill, "listening": validate_listening}
