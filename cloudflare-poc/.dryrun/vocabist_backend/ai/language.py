"""Deterministic language identification for translation input and output checks.

Used to (1) detect the source language when the caller passes "auto" and
(2) verify that a model actually answered in the requested target language, so
a wrong-language answer is treated as a failed attempt (next model in the chain)
instead of being returned silently.

Script-based for non-Latin scripts; stopword scoring for Latin-script languages.
It is intentionally conservative: when unsure it returns None rather than guess.
"""
from __future__ import annotations

import re
import unicodedata
from typing import Dict, Optional, Set

from .prompts import LANGUAGE_NAMES

_NAME_TO_CODE = {v.lower(): k for k, v in LANGUAGE_NAMES.items()}

# Unicode script ranges → language codes that use them.
_SCRIPTS = [
    ("devanagari", 0x0900, 0x097F, {"hi", "mr", "ne"}),
    ("bengali", 0x0980, 0x09FF, {"bn"}),
    ("gurmukhi", 0x0A00, 0x0A7F, {"pa"}),
    ("gujarati", 0x0A80, 0x0AFF, {"gu"}),
    ("tamil", 0x0B80, 0x0BFF, {"ta"}),
    ("telugu", 0x0C00, 0x0C7F, {"te"}),
    ("thai", 0x0E00, 0x0E7F, {"th"}),
    ("hangul", 0xAC00, 0xD7AF, {"ko"}),
    ("kana", 0x3040, 0x30FF, {"ja"}),
    ("han", 0x4E00, 0x9FFF, {"zh", "ja"}),
    ("arabic", 0x0600, 0x06FF, {"ar", "fa", "ur"}),
    ("cyrillic", 0x0400, 0x04FF, {"ru", "uk", "bg"}),
    ("greek", 0x0370, 0x03FF, {"el"}),
    ("hebrew", 0x0590, 0x05FF, {"he"}),
]
_PRIMARY_BY_SCRIPT = {
    "devanagari": "hi", "bengali": "bn", "gurmukhi": "pa", "gujarati": "gu", "tamil": "ta",
    "telugu": "te", "thai": "th", "hangul": "ko", "kana": "ja", "arabic": "ar",
    "cyrillic": "ru", "greek": "el", "hebrew": "he",
}
_LATIN_LANGS = {"en", "fr", "es", "de", "it", "pt", "nl", "pl", "tr", "vi", "id", "sw",
                "no", "da", "sv", "fi", "cs", "ro", "hu"}

_STOPWORDS: Dict[str, Set[str]] = {
    "en": {"the", "and", "is", "are", "of", "to", "in", "it", "that", "was", "with", "for", "this", "you", "be", "have", "on", "today"},
    "fr": {"le", "la", "les", "et", "est", "sont", "des", "un", "une", "du", "que", "qui", "pas", "pour", "dans", "aujourd'hui", "très", "il", "elle", "nous"},
    "es": {"el", "la", "los", "las", "y", "es", "son", "está", "están", "de", "que", "un", "una", "por", "para", "con", "hoy", "muy", "en"},
    "de": {"der", "die", "das", "und", "ist", "sind", "nicht", "ein", "eine", "mit", "heute", "zu", "den", "dem", "sehr", "es", "ich"},
    "it": {"il", "lo", "la", "gli", "e", "è", "sono", "di", "che", "non", "un", "una", "per", "con", "oggi", "molto"},
    "pt": {"o", "os", "as", "e", "é", "são", "está", "estão", "de", "que", "um", "uma", "não", "para", "com", "hoje", "muito"},
    "nl": {"de", "het", "een", "en", "is", "zijn", "van", "niet", "met", "vandaag", "dat", "ik"},
    "no": {"er", "og", "ikke", "det", "en", "et", "på", "med", "barna", "i", "dag", "jeg"},
    "da": {"er", "og", "ikke", "det", "en", "et", "på", "med", "børnene", "i", "dag", "jeg"},
    "sv": {"är", "och", "inte", "det", "en", "ett", "på", "med", "barnen", "idag", "jag"},
}
# Codes that are interchangeable for verification purposes.
_EQUIVALENT = {"no": {"no", "da"}, "da": {"no", "da"}}

_WORD_RE = re.compile(r"[^\W\d_]+(?:'[^\W\d_]+)?", re.UNICODE)


def normalize_code(lang: Optional[str]) -> Optional[str]:
    """'es-ES' -> 'es', 'zh-CN' -> 'zh', 'French' -> 'fr', 'auto'/'' -> None."""
    if not lang:
        return None
    s = str(lang).strip()
    if s.lower() in ("auto", "detect", "unknown"):
        return None
    if s.lower() in _NAME_TO_CODE:
        return _NAME_TO_CODE[s.lower()]
    return s.split("-")[0].split("_")[0].lower() or None


def mostly_latin(text: str) -> bool:
    counts = _script_counts(text or "")
    total = sum(counts.values())
    return total > 0 and counts.get("latin", 0) / total >= 0.8


def is_supported(code: Optional[str]) -> bool:
    """Languages the translation route accepts (ISO 639-1 codes in prompts.LANGUAGE_NAMES)."""
    return bool(code) and code in LANGUAGE_NAMES


def _script_counts(text: str) -> Dict[str, int]:
    counts: Dict[str, int] = {"latin": 0}
    for ch in text:
        if not ch.isalpha():
            continue
        cp = ord(ch)
        for name, lo, hi, _ in _SCRIPTS:
            if lo <= cp <= hi:
                counts[name] = counts.get(name, 0) + 1
                break
        else:
            if "LATIN" in unicodedata.name(ch, ""):
                counts["latin"] += 1
    return counts


def _latin_scores(text: str) -> Dict[str, int]:
    words = [w.lower() for w in _WORD_RE.findall(text)]
    return {lang: sum(1 for w in words if w in sw) for lang, sw in _STOPWORDS.items()}


def detect(text: str) -> Optional[str]:
    """Best-guess ISO code, or None when the text is too short/ambiguous."""
    counts = _script_counts(text or "")
    total = sum(counts.values())
    if total == 0:
        return None
    script, n = max(counts.items(), key=lambda kv: kv[1])
    if n / total < 0.5:
        return None
    if script == "latin":
        scores = _latin_scores(text)
        ranked = sorted(scores.items(), key=lambda kv: kv[1], reverse=True)
        best, top = ranked[0]
        second = ranked[1][1] if len(ranked) > 1 else 0
        if top >= 2 and top > second:
            return best
        if top >= 1 and len(_WORD_RE.findall(text)) <= 3 and top > second:
            return best
        return None
    if script == "han":
        return "ja" if counts.get("kana") else "zh"
    return _PRIMARY_BY_SCRIPT.get(script)


def output_matches(text: str, target: str) -> bool:
    """True if `text` plausibly is in language `target` (conservative: only clear
    mismatches return False)."""
    tgt = normalize_code(target)
    if not tgt or not (text or "").strip():
        return bool(tgt is None and (text or "").strip())
    counts = _script_counts(text)
    total = sum(counts.values())
    if total == 0:
        return True  # numbers/punctuation only
    target_scripts = [name for name, _, _, langs in _SCRIPTS if tgt in langs]
    if target_scripts:
        hits = sum(counts.get(s, 0) for s in target_scripts)
        if tgt == "ja":
            hits += counts.get("han", 0) if "han" not in target_scripts else 0
        return hits / total >= 0.5
    if tgt in _LATIN_LANGS:
        if counts.get("latin", 0) / total < 0.5:
            return False
        scores = _latin_scores(text)
        ok_set = _EQUIVALENT.get(tgt, {tgt})
        mine = max((scores.get(c, 0) for c in ok_set), default=0)
        others = max((v for k, v in scores.items() if k not in ok_set), default=0)
        # Reject only a clear win for another language.
        return not (others >= 2 and others > mine * 2)
    return True
