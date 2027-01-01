"""Sentence feedback categories (pure, deterministic).

The learner writes a sentence with a target word. The server can verify some things
itself; others only a language model can judge. Each category says which it is, so
the app never presents an AI opinion as a checked fact:

  verified by the server: target_word, length, originality, mechanics
  AI judgement (labelled): meaning, grammar

Every piece of advice also has an issue type, from most to least serious, so an optional
polish is never presented as a required grammar correction:

  grammar_error  the sentence is not grammatical            (correction needed)
  word_usage     a word is used with the wrong meaning/partner (correction needed)
  unnatural      understandable, but a speaker would say it differently (recommended)
  style          optional polish: capitals, punctuation, a smoother wording (optional)
  acceptable     correct and natural; other valid ways of saying it are accepted
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

MIN_WORDS = 4
WORD_RE = re.compile(r"[A-Za-z]+(?:['’-][A-Za-z]+)*")


def _norm(s: Optional[str]) -> str:
    return " ".join(re.findall(r"[a-z0-9']+", (s or "").lower()))


# --------------------------------------------------------------------------- #
# Issue types (shared with Raman's Sentence Coach)
ISSUE_TYPES = ("grammar_error", "word_usage", "unnatural", "style", "acceptable")
_RANK = {t: i for i, t in enumerate(ISSUE_TYPES)}
ISSUE_LABEL = {
    "grammar_error": "Grammar correction",
    "word_usage": "Word choice correction",
    "unnatural": "Recommended change",
    "style": "Optional polish",
    "acceptable": "Looks good",
}
# What the learner is told first. Honest for each case: no "Perfect!" for a sentence with an error.
VERDICT_MESSAGE = {
    "grammar_error": "Good try. There is one grammar point to fix, and then your idea comes across clearly.",
    "word_usage": "Good try. One word needs changing so the sentence says what you mean.",
    "unnatural": "Your meaning is clear. A small change would make it sound more natural.",
    "style": "Your sentence works. The note below is optional polish, not a mistake.",
    "acceptable": "Your sentence is correct. There are other good ways to say it too.",
}
_AI_ISSUE_ALIASES = {
    "grammar": "grammar_error", "grammar_error": "grammar_error", "grammatical": "grammar_error",
    "usage": "word_usage", "word_usage": "word_usage", "word_choice": "word_usage", "meaning": "word_usage",
    "unnatural": "unnatural", "naturalness": "unnatural", "awkward": "unnatural",
    "style": "style", "stylistic": "style", "optional": "style", "punctuation": "style", "mechanics": "style",
    "none": "acceptable", "acceptable": "acceptable", "correct": "acceptable", "": "acceptable",
}


def uses_word(sentence: str, headword: str, pos: Optional[str] = None) -> bool:
    """Whether the sentence uses the target word: any inflected or irregular form ("went" for
    "go", "studied" for "study") or a phrasal verb with its object inside ("gave it up"), never
    a derivative ("developer" for "develop"). `pos` = the word's part of speech (adjectives:
    "faster" for "fast"). One rule for the word page, scenarios and Raman's Sentence Coach
    (content_quality.uses_word)."""
    from content_quality import uses_word as _uses
    return _uses(sentence, headword, pos=pos)


def normalize_issue_type(v: Any) -> Optional[str]:
    if not isinstance(v, str):
        return None
    return _AI_ISSUE_ALIASES.get(v.strip().lower().replace(" ", "_").replace("-", "_"))


CHANGE_TYPES = ("grammar_error", "word_usage", "unnatural")   # a change is suggested for these


def language_issues(findings: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Findings that suggest changing the wording (not polish, not informal-register notes)."""
    return [f for f in findings if f["type"] in CHANGE_TYPES]


def register_notes(findings: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return [f for f in findings if f.get("informal")]


def is_required(issue_type: Optional[str]) -> bool:
    """Corrections the learner should make (as opposed to recommended or optional changes)."""
    return issue_type in ("grammar_error", "word_usage")


def worst(types: List[Optional[str]]) -> str:
    ts = [t for t in types if t in _RANK]
    return min(ts, key=lambda t: _RANK[t]) if ts else "acceptable"


# --------------------------------------------------------------------------- #
# Deterministic learner-error rules. Each rule is narrow on purpose (high precision): a valid
# sentence must never be told it is wrong. Anything subtler is left to the labelled AI opinion.
_THIRD_PERSON = {"have": "has", "do": "does", "go": "goes", "be": "is"}
_AGREE_VERBS = ("go", "do", "have", "want", "like", "need", "make", "say", "come", "know", "think",
                "live", "work", "play", "eat", "study", "watch", "love", "hate", "speak", "write", "read")
# words before "he/she/it + base verb" that make the base form correct ("does she want", "let it go")
_BASE_OK_BEFORE = {"does", "did", "do", "will", "would", "can", "could", "should", "shall", "may", "might",
                   "must", "let", "lets", "make", "makes", "made", "help", "helps", "helped", "watch", "watched",
                   "saw", "see", "hear", "heard", "that", "doesn't", "didn't", "won't", "can't", "cannot",
                   "wouldn't", "shouldn't", "couldn't", "mustn't", "doesnt", "didnt", "wont", "cant", "to",
                   "have", "had", "feel", "felt", "bid"}
_PAST_TO_BASE = {"went": "go", "saw": "see", "ate": "eat", "came": "come", "took": "take", "made": "make",
                 "gave": "give", "got": "get", "wrote": "write", "bought": "buy", "thought": "think",
                 "knew": "know", "told": "tell", "found": "find", "left": "leave", "felt": "feel",
                 "said": "say", "did": "do", "had": "have", "ran": "run", "spoke": "speak"}
# simple past -> past participle, only where they differ ("has went" -> "has gone")
_PAST_TO_PARTICIPLE = {"went": "gone", "ate": "eaten", "saw": "seen", "came": "come", "took": "taken",
                       "gave": "given", "wrote": "written", "knew": "known", "did": "done", "spoke": "spoken",
                       "broke": "broken", "drove": "driven", "ran": "run", "began": "begun", "drank": "drunk",
                       "swam": "swum", "sang": "sung", "forgot": "forgotten", "chose": "chosen", "flew": "flown",
                       "grew": "grown", "threw": "thrown", "fell": "fallen", "rode": "ridden", "stole": "stolen",
                       "wore": "worn", "became": "become", "shook": "shaken", "hid": "hidden", "bit": "bitten"}
_PARTICIPLE_BASE = {"gone": "go", "eaten": "eat", "seen": "see", "come": "come", "taken": "take", "given": "give",
                    "written": "write", "known": "know", "done": "do", "spoken": "speak", "broken": "break",
                    "driven": "drive", "run": "run", "begun": "begin", "drunk": "drink", "swum": "swim",
                    "sung": "sing", "forgotten": "forget", "chosen": "choose", "flown": "fly", "grown": "grow",
                    "thrown": "throw", "fallen": "fall", "ridden": "ride", "stolen": "steal", "worn": "wear",
                    "become": "become", "shaken": "shake", "hidden": "hide", "bitten": "bite"}
# Informal but widely used English: never a mistake; a note on where it fits (type "acceptable").
_INFORMAL = [
    (r"\bain'?t\b", "“Ain't” is informal. It is fine in casual speech; in formal writing use “am not”, “isn't” or “aren't”."),
    (r"\bgonna\b", "“Gonna” is informal speech for “going to”. In writing, use “going to”."),
    (r"\bwanna\b", "“Wanna” is informal speech for “want to”. In writing, use “want to”."),
    (r"\bgotta\b", "“Gotta” is informal speech for “have got to”. In writing, use “have to”."),
    (r"\by'all\b", "“Y'all” is informal (common in the southern US). In formal writing, use “you” or “all of you”."),
]
# Both forms are standard English; a model that "corrects" one into the other is overruled.
_ACCEPTED_VARIANTS = [
    (r"\b(data) (is|are|was|were|has|have)\b", ("is", "are", "was", "were", "has", "have"),
     "Both “the data is” and “the data are” are correct. “Are” is more formal and common in science."),
    (r"\b(none of \w+(?: \w+)?) (is|are|was|were)\b", ("is", "are", "was", "were"),
     "After “none of”, both a singular and a plural verb are correct."),
    (r"\b(team|staff|government|family|committee|audience) (is|are|was|were|has|have)\b",
     ("is", "are", "was", "were", "has", "have"),
     "Group nouns can take a singular or a plural verb; British English often uses the plural."),
]
_COMPARATIVES = ("better", "worse", "bigger", "smaller", "faster", "easier", "happier", "larger", "older",
                 "younger", "stronger", "cheaper", "higher", "lower", "taller", "longer", "shorter")
_BARE_ADJ = ("big", "great", "huge", "amazing", "good", "important", "successful", "large", "incredible")
_AN_EXCEPTIONS = ("one", "once", "eu", "uni", "use", "usu", "ewe")


def _third(verb: str) -> str:
    v = verb.lower()
    if v in _THIRD_PERSON:
        return _THIRD_PERSON[v]
    if v.endswith(("s", "sh", "ch", "x", "o")):
        return v + "es"
    if v.endswith("y") and len(v) > 2 and v[-2] not in "aeiou":
        return v[:-1] + "ies"
    return v + "s"


def _keep_case(src: str, repl: str) -> str:
    return repl[:1].upper() + repl[1:] if src[:1].isupper() else repl


def _sub_once(sentence: str, start: int, end: int, repl: str) -> str:
    return sentence[:start] + _keep_case(sentence[start:end], repl) + sentence[end:]


def _explain_fix(s: str, mm: "re.Match[str]") -> str:
    """"explain me this?" -> "explain this to me?"; "explained me" -> "explained to me"."""
    pron = mm.group(1)
    rest = s[mm.end(1):]
    core = rest.rstrip(" .!?")
    punct = rest[len(core):].strip()
    if core.strip():
        return f"{s[:mm.start(1)]}{core.strip()} to {pron}{punct}"
    return _sub_once(s, mm.start(1), mm.end(1), "to " + pron)


def _finding(kind: str, message: str, why: str, suggestion: Optional[str] = None,
             alternatives: Optional[List[str]] = None) -> Dict[str, Any]:
    return {"type": kind, "required": is_required(kind), "label": ISSUE_LABEL[kind], "message": message,
            "why": why, "suggestion": suggestion, "alternatives": list(alternatives or [])[:2]}


def learner_checks(sentence: str) -> List[Dict[str, Any]]:
    """Common learner mistakes found by fixed rules, most serious first. Capital letters and
    end punctuation are reported as optional polish (`style`), never as grammar."""
    s = " ".join((sentence or "").split())
    out: List[Dict[str, Any]] = []
    if not s:
        return out
    low = s.lower()

    # --- grammar: subject-verb agreement
    # ("she were" is left alone: it is correct in "if she were", "as it were")
    m = re.search(r"\b(he|she|it)\s+(are)\b", low)
    if m:
        right = "is"
        out.append(_finding("grammar_error", f"Use “{right}” with “{m.group(1)}”, not “{m.group(2)}”.",
                            f"“{m.group(1).capitalize()}” is singular, so the verb is “{right}”.",
                            _sub_once(s, m.start(2), m.end(2), right)))
    m = re.search(r"\b(i)\s+(is|are)\b", low)
    if m:
        out.append(_finding("grammar_error", f"Use “am” with “I”, not “{m.group(2)}”.",
                            "“I” always takes “am” in the present tense.", _sub_once(s, m.start(2), m.end(2), "am")))
    m = re.search(r"\b(you|we|they)\s+(is|was)\b", low)
    if m:
        right = "are" if m.group(2) == "is" else "were"
        out.append(_finding("grammar_error", f"Use “{right}” with “{m.group(1)}”, not “{m.group(2)}”.",
                            f"“{m.group(1).capitalize()}” takes the plural verb “{right}”.",
                            _sub_once(s, m.start(2), m.end(2), right)))
    # he/she only: "it" + base verb is often correct ("Do you want it like that?")
    for m in re.finditer(rf"\b(he|she)\s+({'|'.join(_AGREE_VERBS)})\b", low):
        before = re.findall(r"[a-z']+", low[:m.start()])
        if before and before[-1] in _BASE_OK_BEFORE:
            continue
        verb = m.group(2)
        right = _third(verb)
        out.append(_finding("grammar_error", f"Use “{right}” after “{m.group(1)}”.",
                            f"In the present simple, he/she/it takes a verb ending in -s: “{m.group(1)} {right}”.",
                            _sub_once(s, m.start(2), m.end(2), right)))
        break
    m = re.search(r"\b(i|you|we|they)\s+(am|are|is)\s+agree\b", low)
    if m:
        out.append(_finding("grammar_error", "Say “I agree”, without “am”.",
                            "“Agree” is a verb, so it does not need “am/is/are” before it.",
                            s[:m.start(2)] + s[m.end(2) + 1:]))
    # --- grammar: have/has/had + simple past where English uses the past participle
    m = re.search(rf"\b(have|has|had|'ve|'d|haven't|hasn't|hadn't)\s+((?:not|never|already|just|ever|always|recently)\s+)?"
                  rf"({'|'.join(_PAST_TO_PARTICIPLE)})\b", low)
    if m:
        pp = _PAST_TO_PARTICIPLE[m.group(3)]
        out.append(_finding("grammar_error", f"After “{m.group(1)}”, use “{pp}”, not “{m.group(3)}”.",
                            f"The present perfect is have/has + past participle, and the past participle of "
                            f"“{_PARTICIPLE_BASE[pp]}” is “{pp}”.", _sub_once(s, m.start(3), m.end(3), pp)))
    # --- grammar: did + past form
    m = re.search(rf"\b(did|didn't|didnt)\s+(not\s+)?({'|'.join(_PAST_TO_BASE)})\b", low)
    if m:
        base = _PAST_TO_BASE[m.group(3)]
        out.append(_finding("grammar_error", f"After “{m.group(1)}”, use “{base}”, not “{m.group(3)}”.",
                            "“Did” already shows the past, so the main verb stays in its base form.",
                            _sub_once(s, m.start(3), m.end(3), base)))
    # --- grammar: double comparative
    m = re.search(rf"\bmore\s+({'|'.join(_COMPARATIVES)})\b", low)
    if m:
        out.append(_finding("grammar_error", f"Say “{m.group(1)}” without “more”.",
                            f"“{m.group(1).capitalize()}” is already a comparative form.",
                            s[:m.start()] + s[m.start(1):]))
    # --- grammar: a / an
    m = re.search(r"\ba\s+([aeio][a-z]*)\b", s)
    if m and not m.group(1).lower().startswith(_AN_EXCEPTIONS):
        out.append(_finding("grammar_error", f"Use “an” before “{m.group(1)}”.",
                            "“An” is used before a vowel sound.", _sub_once(s, m.start(), m.start() + 1, "an")))
    m = re.search(r"\ban\s+([bcdfgjklmnpqrstvwz][a-z]*)\b", s)          # not h (an hour) or x (an x-ray)
    if m:
        out.append(_finding("grammar_error", f"Use “a” before “{m.group(1)}”.",
                            "“A” is used before a consonant sound.", s[:m.start()] + _keep_case(s[m.start():m.start() + 2], "a") + s[m.start() + 2:]))

    # --- word usage: fixed partners learners often mix up
    usage = [
        (r"\bdiscuss(?:ed|es|ing)?\s+(about)\s", "Leave out “about” after “discuss”.",
         "“Discuss” is followed directly by the topic: “discuss the plan”.", lambda mm: s[:mm.start(1)] + s[mm.end(1) + 1:]),
        (r"\bexplain(?:ed|s|ing)?\s+(me|him|her|us|them)\b", "Say “explain to {0}”.",
         "You explain something to a person: “explain it to me”.", lambda mm: _explain_fix(s, mm)),
        (r"\b(make|makes|made|making)\s+(a\s+)?(photo|photos|picture|pictures)\b", "Say “take a photo”.",
         "In English you take a photo; “make” is not used with “photo”.",
         lambda mm: _sub_once(s, mm.start(1), mm.end(1), {"make": "take", "makes": "takes", "made": "took", "making": "taking"}[mm.group(1).lower()])),
        (r"\b(do|does|did|doing)\s+(a\s+)?(mistake|mistakes)\b", "Say “make a mistake”.",
         "“Mistake” goes with “make”, not “do”.",
         lambda mm: _sub_once(s, mm.start(1), mm.end(1), {"do": "make", "does": "makes", "did": "made", "doing": "making"}[mm.group(1).lower()])),
        (r"\b(say|says|said)\s+(me|him|her|us|them)\b", "Use “tell” when you name the listener.",
         "We “tell someone” something, but “say something (to someone)”.",
         lambda mm: _sub_once(s, mm.start(1), mm.end(1), {"say": "tell", "says": "tells", "said": "told"}[mm.group(1).lower()])),
        (r"\b(listen|listens|listened|listening)\s+(music|the music|the radio|him|her|me|them)\b", "Say “listen to”.",
         "“Listen” needs “to” before what you hear.", lambda mm: s[:mm.end(1)] + " to" + s[mm.end(1):]),
    ]
    for pat, msg, why, fix in usage:
        mm = re.search(pat, s, re.I)
        if mm:
            out.append(_finding("word_usage", msg.format(mm.group(mm.lastindex or 1).lower()), why, fix(mm)))

    # --- unnatural: a verb that needs an object followed only by an adjective ("achieve big")
    mm = re.search(rf"\b(achieve|achieves|achieved|achieving|accomplish|accomplished|attain|attained)\s+({'|'.join(_BARE_ADJ)})\s*([.!?]*)\s*$", s, re.I)
    if mm:
        adj = mm.group(2)
        head = s[:mm.start(2)]
        tail = mm.group(3)
        other = "great" if adj.lower() != "great" else "big"
        out.append(_finding(
            "unnatural", f"Add a noun after “{adj}”, for example “{adj} things”.",
            f"“{mm.group(1).capitalize()}” needs an object (what you achieve), and “{adj}” only describes it. "
            "Phrases such as “think big” and “dream big” are fixed expressions, but this one needs the noun.",
            f"{head}{adj} things{tail}",
            [f"{head}{other} things{tail}", f"{head}a lot{tail}"]))

    # --- informal register: correct English, noted (never a correction)
    for pat, note in _INFORMAL:
        if re.search(pat, low):
            f = _finding("acceptable", note, "Informal words are normal in conversation and chat messages.")
            f["label"] = "Informal English"
            f["informal"] = True
            out.append(f)
            break

    # --- optional polish: capitals and end punctuation
    polish = []
    if not s[0].isupper() and not s[0].isdigit():
        polish.append("Start the sentence with a capital letter.")
    if s[-1] not in ".!?\"'”’":
        polish.append("End the sentence with a full stop, question mark or exclamation mark.")
    if polish:
        for f in out:
            f["alternatives"] = [_polished(a) for a in f["alternatives"]]
        out.append(_finding("style", " ".join(polish),
                            "Capital letters and end punctuation make written English easier to read. "
                            "They are not grammar mistakes."))
    out.sort(key=lambda f: _RANK[f["type"]])
    return out


def _polished(text: str) -> str:
    t = text.strip()
    if t and not t[0].isupper():
        t = t[0].upper() + t[1:]
    if t and t[-1] not in ".!?\"'”’":
        t += "."
    return t


def apply_suggestions(sentence: str, findings: List[Dict[str, Any]]) -> Optional[str]:
    """The sentence with the most serious rule-based correction applied (and the polish, when
    that is all there is), or None when nothing changes."""
    s = " ".join((sentence or "").split())
    best = next((f for f in findings if f.get("suggestion")), None)
    out = best["suggestion"] if best else s
    if any(f["type"] == "style" for f in findings):
        out = _polished(out)
    return out if out != s else None


def verified_categories(sentence: str, word: Dict[str, Any], uses_word: bool) -> List[Dict[str, Any]]:
    s = " ".join((sentence or "").split())
    n = len(WORD_RE.findall(s))
    copied = _norm(s) in {_norm(word.get("example")), _norm(word.get("easy_example"))} - {""}
    issues_mech = []
    if s and not s[0].isupper() and not s[0].isdigit():
        issues_mech.append("Start the sentence with a capital letter.")
    if s and s[-1] not in ".!?\"'”’":
        issues_mech.append("End the sentence with a full stop, question mark or exclamation mark.")
    hw = word.get("headword") or "the word"
    return [
        {"category": "target_word", "source": "verified", "status": "ok" if uses_word else "issue",
         "message": None if uses_word else f"Use '{hw}' (or a form of it) in your sentence."},
        {"category": "length", "source": "verified", "status": "ok" if n >= MIN_WORDS else "issue",
         "message": None if n >= MIN_WORDS else f"Write a full sentence of at least {MIN_WORDS} words."},
        {"category": "originality", "source": "verified", "status": "issue" if copied else "ok",
         "message": "This is the example from the word page. Try your own sentence." if copied else None},
        # optional polish, never a grammar mistake (older apps show it as a note)
        {"category": "mechanics", "source": "verified", "status": "issue" if issues_mech else "ok",
         "severity": "optional", "message": " ".join(issues_mech) or None},
    ]


def ai_categories(ai: Optional[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """meaning / grammar from the AI result; status 'unknown' when there is none."""
    if not ai:
        return [{"category": c, "source": "ai", "status": "unknown", "message": None} for c in ("meaning", "grammar")]
    return [
        {"category": "meaning", "source": "ai", "status": "ok" if ai.get("meaning_fits") else "issue",
         "message": None if ai.get("meaning_fits") else ai.get("feedback")},
        {"category": "grammar", "source": "ai", "status": "ok" if ai.get("grammar_ok") else "issue",
         "message": None if ai.get("grammar_ok") else (ai.get("suggestion") or ai.get("feedback"))},
    ]


def should_ask_ai(categories: List[Dict[str, Any]], allow_missing_target: bool = False) -> bool:
    """AI feedback is spent only on a sentence that is long enough and not the copied
    example. By default the target word is also required; scenario replies opt into
    evaluating natural paraphrases that omit the exact target expression."""
    blocked = {"length", "originality"} if allow_missing_target else {"target_word", "length", "originality"}
    bad = {c["category"] for c in categories if c["status"] == "issue"}
    return not bad & blocked


# --------------------------------------------------------------------------- #
# Teacher-style feedback: Your sentence / What you did well / One improvement /
# A more natural version / Why / Try again. Each part says where it came from.
AI_TEXT_MAX = 300
_VERIFIED_ORDER = ("target_word", "length", "originality", "mechanics")


def _text(v: Any) -> Optional[str]:
    if not isinstance(v, str):
        return None
    v = " ".join(v.split())
    return v[:AI_TEXT_MAX] or None


def parse_ai_feedback(d: Any, sentence: str) -> Optional[Dict[str, Any]]:
    """Normalise the model's JSON. Returns None when there is nothing usable.
    A "natural version" identical to the learner's sentence is dropped (nothing to change).
    Legacy keys feedback/suggestion are kept for older app builds.

    `issue_type` (grammar_error / word_usage / unnatural / style / acceptable) is taken from
    the model when it gives one, else inferred from its booleans. A model that says the only
    change is optional style never ends up reported as a grammar error."""
    if not isinstance(d, dict):
        return None
    did_well = _text(d.get("did_well"))
    improvement = _text(d.get("improvement"))
    natural = _text(d.get("natural_version")) or _text(d.get("suggestion"))
    why = _text(d.get("why"))
    legacy = _text(d.get("feedback"))
    if natural and _norm(natural) == _norm(sentence):
        natural = None
    if not (did_well or improvement or legacy):
        return None
    meaning, grammar = bool(d.get("meaning_fits")), bool(d.get("grammar_ok"))
    if not improvement and legacy and not (meaning and grammar):
        improvement = legacy
    issue = normalize_issue_type(d.get("issue_type"))
    if issue is None:
        if not grammar:
            issue = "grammar_error"
        elif not meaning:
            issue = "word_usage"
        elif improvement or natural:
            issue = "style"            # both fine: whatever is suggested is optional
        else:
            issue = "acceptable"
    if issue == "acceptable" and (improvement or natural) and grammar and meaning:
        issue = "style"
    # keep the booleans consistent with the issue type the model chose
    if issue == "grammar_error":
        grammar = False
    elif issue == "word_usage":
        meaning = False
    else:
        grammar = True
        meaning = meaning or issue in ("unnatural", "style", "acceptable")
    alts: List[str] = []
    for a in d.get("alternatives") or []:
        a = _text(a)
        if a and _norm(a) != _norm(sentence) and _norm(a) not in {_norm(x) for x in alts} \
                and (not natural or _norm(a) != _norm(natural)):
            alts.append(a)
    return {
        "meaning_fits": meaning, "grammar_ok": grammar, "issue_type": issue,
        "did_well": did_well, "improvement": improvement, "natural_version": natural,
        "why": why if (improvement or natural) else None,
        "alternatives": alts[:2],
        "feedback": legacy or improvement or did_well,
        "suggestion": natural,
    }


def _verdict(issue: str, ai_checked: bool) -> Dict[str, Any]:
    msg = VERDICT_MESSAGE[issue]
    if issue == "acceptable" and not ai_checked:
        msg = "No common mistakes found. The automatic check of meaning and grammar was not available this time."
    return {"type": issue, "label": ISSUE_LABEL[issue], "required": is_required(issue), "message": msg}


def _variant_key(text: str, pat: str, verbs: tuple) -> str:
    t = _norm(text)
    return re.sub(pat, lambda m: m.group(1) + " VERB", t, flags=re.I)


def guard_ai(ai: Optional[Dict[str, Any]], sentence: str,
             findings: Optional[List[Dict[str, Any]]] = None) -> Optional[Dict[str, Any]]:
    """Overrule an AI "correction" that only swaps one standard variant for another (the data
    is/are) or only objects to informal words (ain't, gonna): the sentence is acceptable, with a
    note. Any other AI opinion is kept as it is (still labelled "ai")."""
    if not ai or ai.get("issue_type") in (None, "acceptable", "style"):
        return ai
    findings = learner_checks(sentence) if findings is None else findings
    if language_issues(findings):
        return ai
    nat = ai.get("natural_version") or ""
    for pat, verbs, note in _ACCEPTED_VARIANTS:
        if re.search(pat, sentence, re.I) and nat and _variant_key(nat, pat, verbs) == _variant_key(sentence, pat, verbs):
            return {**ai, "issue_type": "acceptable", "grammar_ok": True, "meaning_fits": True,
                    "improvement": None, "natural_version": None, "why": None, "variant_note": note,
                    "overruled": "accepted_variant"}
    informal = register_notes(findings)
    if informal:
        words = re.findall(r"“([^”]+)”", informal[0]["message"])[:1]
        about = " ".join(x for x in (ai.get("improvement"), ai.get("why")) if x).lower()
        if words and words[0].lower() in about:
            return {**ai, "issue_type": "style", "grammar_ok": True, "overruled": "informal_register"}
    return ai


def structured_feedback(sentence: str, word: Dict[str, Any], verified: List[Dict[str, Any]],
                        ai: Optional[Dict[str, Any]], findings: Optional[List[Dict[str, Any]]] = None,
                        allow_paraphrase: bool = False) -> Dict[str, Any]:
    """Assemble the teacher-style parts, with an honest verdict.

    A problem with the task itself (target word missing, too short, copied example) always
    comes first: it is certain. Otherwise the most serious language issue is the one
    improvement, from the rule checks (`learner_checks`, labelled "verified") or the AI
    (labelled "ai"); on a tie the AI's wording is used. Capital letters and end punctuation
    are only the improvement when there is nothing else; otherwise they become `polish`.
    `verdict` says whether the change is required (grammar_error, word_usage), recommended
    (unnatural) or optional (style), or that the sentence is fine (acceptable).

    allow_paraphrase (scenario replies): when the AI confirms the reply fits the situation and
    is grammatical without the exact target word, the missing word is not reported as an error;
    the learner gets the optional suggestion to try it with the target expression."""
    hw = word.get("headword") or "the word"
    issues = {c["category"]: c for c in verified if c["status"] == "issue" and c.get("message")}
    uses = "target_word" not in issues
    findings = learner_checks(sentence) if findings is None else findings
    ai = guard_ai(ai, sentence, findings)
    lang = language_issues(findings)
    rule = lang[0] if lang else None
    informal = register_notes(findings)
    ai_issue = (ai or {}).get("issue_type") or ("acceptable" if ai else None)
    ai_has_change = bool(ai and (ai.get("improvement") or ai.get("natural_version")))
    paraphrase_ok = bool(
        allow_paraphrase and not uses and ai
        and ai.get("meaning_fits") and ai.get("grammar_ok")
        and not ({"length", "originality"} & set(issues))
    )

    def part(text, source):
        return {"text": text, "source": source} if text else None

    did_well = part(ai and ai.get("did_well"), "ai") or (
        part(f"You used “{hw}” in a sentence of your own.", "verified")
        if uses and "originality" not in issues else None)
    if paraphrase_ok:
        did_well = did_well or part("Your reply fits the situation naturally.", "ai")
    blocking = None if paraphrase_ok else next(
        (issues[c] for c in ("target_word", "length", "originality") if c in issues), None)
    mechanics = issues.get("mechanics")

    improvement = natural = why = polish = None
    alternatives: List[Dict[str, Any]] = []
    improvement_type: Optional[str] = None
    if blocking:
        improvement = part(blocking["message"], "verified")
        improvement_type = "grammar_error" if blocking["category"] == "target_word" else None
    else:
        use_ai = ai_has_change and (not rule or _RANK.get(ai_issue, 9) <= _RANK[rule["type"]])
        if use_ai:
            improvement = part(ai.get("improvement"), "ai")
            natural = part(ai.get("natural_version"), "ai")
            why = part(ai.get("why"), "ai")
            alternatives = [{"text": a, "source": "ai"} for a in ai.get("alternatives") or []]
            improvement_type = ai_issue
        elif rule:
            improvement = part(rule["message"], "verified")
            natural = part(apply_suggestions(sentence, findings), "verified")
            why = part(rule["why"], "verified")
            alternatives = [{"text": a, "source": "verified"} for a in rule.get("alternatives") or []]
            improvement_type = rule["type"]
        if improvement or natural:
            if mechanics:
                polish = part(mechanics["message"], "verified")
        elif mechanics:
            improvement = part(mechanics["message"], "verified")
            improvement_type = "style"
    if not natural and ai and not blocking and improvement_type is None:
        alternatives = [{"text": a, "source": "ai"} for a in ai.get("alternatives") or []]
    verdict = None
    if not blocking:
        kinds = [improvement_type, "style" if polish or mechanics else None, ai_issue if ai else None,
                 rule["type"] if rule else None]
        verdict = _verdict(worst(kinds), ai_checked=bool(ai))
    if improvement or natural:
        prompt = "Rewrite your sentence with the improvement, in your own words."
    elif paraphrase_ok:
        prompt = f"Optional: try replying again using “{hw}”."
    else:
        prompt = f"Write a new sentence with “{hw}” about a different situation."
    note = part(informal[0]["message"], "verified") if informal and not blocking else None
    if not note and ai and ai.get("variant_note") and not blocking:
        note = part(ai["variant_note"], "verified")
    return {"your_sentence": sentence, "did_well": did_well, "improvement": improvement,
            "improvement_type": improvement_type, "natural_version": natural, "why": why,
            "alternatives": alternatives[:2], "polish": polish, "note": note, "verdict": verdict,
            "try_again": {"prompt": prompt}}
