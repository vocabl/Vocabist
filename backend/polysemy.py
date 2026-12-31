"""Sense inventory for common polysemous words (pure, deterministic, no I/O).

Used by ``raman.validate_exercise`` (the single exercise validator) and by the practice
engine's meaning questions, so a question such as "What does 'capital' mean?" is only asked
with a sentence that identifies the intended meaning.

Each sense has:
  * ``gloss``: content words that identify the sense in a *definition* (option text,
    explanation). Used to decide which sense an option or explanation describes.
  * ``cues``: content words that point to the sense in a *context sentence*.

This list never replaces or removes meanings in the vocabulary database: it only lets the
validator tell senses apart. Words with two or more distinct stored meanings are treated as
polysemous too (``senses_for(..., word=record)``), even when they are not listed here.
"""
from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List, Optional, Set

_TOKEN = re.compile(r"[a-z]+")
_STOP = {
    "the", "a", "an", "of", "to", "and", "or", "in", "on", "for", "with", "that", "is", "it", "be", "as",
    "at", "by", "from", "this", "you", "your", "something", "someone", "somebody", "people", "person",
    "thing", "things", "used", "which", "who", "are", "was", "were", "has", "have", "had", "its", "their",
    "our", "my", "his", "her", "they", "we", "i", "he", "she", "very", "can", "will", "not", "no",
    "especially", "usually", "often", "kind", "type", "way",
}


def _s(sid: str, label: str, gloss: Iterable[str], cues: Iterable[str]) -> Dict[str, Any]:
    return {"id": sid, "label": label, "gloss": frozenset(gloss), "cues": frozenset(cues)}


# Conservative, hand-checked senses. Cues are chosen so that typical example sentences of one
# sense do not also contain cues of another sense of the same word.
SENSES: Dict[str, List[Dict[str, Any]]] = {
    "capital": [
        _s("money", "money or property used to start or grow a business",
           {"money", "wealth", "funds", "financial", "finance", "invest", "investment", "investments", "business",
            "assets", "resources"},
           {"company", "companies", "raise", "raised", "raising", "invest", "invested", "investors", "investor",
            "business", "startup", "funds", "loan", "loans", "bank", "venture", "shares", "money", "firm", "profit",
            "stores", "shop"}),
        _s("city", "the city where a country's or region's government is based",
           {"city", "government", "seat", "town", "country"},
           {"city", "country", "visit", "visited", "government", "parliament", "located", "population", "tourists",
            "nation", "province", "largest", "france", "paris", "india", "delhi", "tokyo", "japan"}),
        _s("letter", "an uppercase letter, such as A rather than a",
           {"letter", "letters", "uppercase", "upper", "alphabet"},
           {"letter", "letters", "write", "written", "writes", "begin", "begins", "start", "starts", "names",
            "uppercase", "alphabet", "spell", "spelled", "sentence"}),
    ],
    "current": [
        _s("flow", "a steady flow of water or air in one direction",
           {"flow", "flowing", "movement", "moving", "water", "air", "river", "sea", "ocean", "stream", "direction"},
           {"river", "sea", "ocean", "swim", "swimmer", "swimmers", "swimming", "water", "tide", "boat", "carried",
            "swept", "downstream", "waves", "beach"}),
        _s("electric", "a flow of electricity",
           {"electricity", "electric", "electrical", "charge"},
           {"electric", "electrical", "wire", "wires", "circuit", "battery", "volts", "amps", "switch", "device"}),
        _s("now", "happening or existing now",
           {"present", "now", "happening", "existing", "latest", "today", "recent", "modern", "time"},
           {"events", "situation", "job", "address", "affairs", "trends", "prices", "president", "version", "news",
            "policy", "role", "position", "system", "model", "season"}),
    ],
    "novel": [
        _s("book", "a long written story about imaginary people and events",
           {"book", "story", "stories", "fiction", "fictional", "imaginary", "characters", "written"},
           {"read", "reading", "wrote", "written", "write", "writing", "published", "publish", "author", "writer",
            "chapter", "chapters", "pages", "library", "bestselling", "plot", "characters", "finished", "fiction"}),
        _s("new", "new, unusual and interesting",
           {"new", "unusual", "original", "different", "fresh", "innovative"},
           {"idea", "ideas", "approach", "solution", "solutions", "method", "technology", "concept", "design",
            "experience", "technique", "treatment"}),
    ],
    "present": [
        _s("gift", "something you give to someone, such as on a birthday",
           {"gift", "birthday", "occasion", "wrapped"},
           {"birthday", "gift", "wrapped", "wrap", "christmas", "bought", "gave", "received", "opened", "unwrap",
            "anniversary"}),
        _s("now", "the period of time that is happening now",
           {"now", "current", "currently", "existing", "happening", "period"},
           {"moment", "past", "future", "currently", "nowadays"}),
        _s("here", "in a particular place; attending",
           {"place", "attending", "attend", "attendance", "there", "here"},
           {"meeting", "class", "students", "ceremony", "attendance", "absent", "room", "lecture"}),
        _s("show", "to show or give something formally to others",
           {"show", "introduce", "formally", "formal", "officially", "audience", "deliver", "offer"},
           {"report", "results", "findings", "award", "plan", "project", "proposal", "presentation", "audience",
            "board", "committee", "slides", "evidence"}),
    ],
    "fair": [
        _s("just", "treating people equally or reasonably",
           {"just", "equal", "equally", "reasonable", "right", "honest", "rules", "treating", "treatment",
            "fairly", "unbiased"},
           {"unfair", "everyone", "rules", "decision", "referee", "equally", "judge", "treated", "deal", "trial",
            "punishment", "rule", "wages", "pay"}),
        _s("event", "an outdoor event with rides, games and things for sale",
           {"event", "market", "show", "entertainment", "rides", "outdoor", "games", "exhibition", "animals",
            "stalls"},
           {"rides", "ride", "county", "trade", "science", "stalls", "ferris", "booths", "candy", "exhibitors",
            "funfair"}),
        _s("light", "light in colour (hair or skin)",
           {"pale", "blonde", "colour", "color", "hair", "skin", "complexion"},
           {"hair", "skin", "complexion", "haired", "skinned", "blonde", "sunburn"}),
        _s("moderate", "quite large or quite good, but not very",
           {"moderate", "average", "quite", "reasonably", "amount", "fairly"},
           {"amount", "number", "distance", "bit"}),
    ],
    "bank": [
        _s("money", "an organisation that keeps and lends money",
           {"money", "lends", "lend", "loans", "savings", "financial", "organisation", "organization", "accounts"},
           {"account", "money", "loan", "deposit", "withdraw", "cash", "savings", "manager", "atm", "branch"}),
        _s("river", "the land along the side of a river",
           {"land", "side", "river", "edge", "slope", "shore"},
           {"river", "fishing", "fished", "grass", "water", "sat", "boat", "flooded", "muddy"}),
    ],
}

# Options/explanations need this many gloss hits (more than any other sense) to be assigned.
_MIN_HITS = 1


def tokens(text: str) -> List[str]:
    return [t for t in _TOKEN.findall((text or "").lower()) if t not in _STOP]


def _forms(headword: str) -> Set[str]:
    """Simple forms of each word of the headword (a phrase such as "put off" gives forms of
    both words), so the target itself never counts as a cue or gloss word."""
    out: Set[str] = set()
    for h in (headword or "").lower().split():
        out |= {h, h + "s", h + "es", h + "ed", h + "d", h + "ing", h + "ly"}
        if h.endswith("e"):
            out |= {h[:-1] + "ing", h[:-1] + "ed"}
    return out


def _content(text: str, headword: str) -> Set[str]:
    forms = _forms(headword)
    return {t for t in tokens(text) if t not in forms}


def _too_similar(a: Set[str], b: Set[str]) -> bool:
    if not a or not b:
        return False
    return len(a & b) / min(len(a), len(b)) >= 0.6


def _stored_definitions(word: Optional[Dict[str, Any]]) -> List[str]:
    """Distinct stored meaning definitions of a word record (first one = primary)."""
    if not isinstance(word, dict):
        return []
    hw = word.get("headword") or ""
    out: List[str] = []
    seen: List[Set[str]] = []
    cands = [word.get("simple_definition")] + [
        m.get("definition") for m in (word.get("meanings") or []) if isinstance(m, dict)]
    for d in cands:
        if not isinstance(d, str) or not d.strip():
            continue
        toks = _content(d, hw)
        if any(_too_similar(toks, s) or toks == s for s in seen):
            continue
        seen.append(toks)
        out.append(" ".join(d.split()))
    return out


def senses_for(headword: str, word: Optional[Dict[str, Any]] = None,
               extra_definitions: Optional[Iterable[str]] = None) -> List[Dict[str, Any]]:
    """Curated senses of the headword, plus one sense per distinct stored definition that no
    curated sense already covers. Two or more senses = polysemous."""
    key = (headword or "").strip().lower()
    out = [dict(s) for s in SENSES.get(key, [])]
    defs = _stored_definitions(word) + [d for d in (extra_definitions or []) if isinstance(d, str) and d.strip()]
    for i, d in enumerate(defs):
        if sense_of_definition(key, d, out):
            continue
        toks = _content(d, key)
        if not toks or any(not s.get("curated", True) and _too_similar(toks, set(s["gloss"])) for s in out):
            continue
        out.append({"id": f"stored{i}", "label": d, "gloss": frozenset(toks), "cues": frozenset(), "curated": False})
    return out


def is_polysemous(headword: str, word: Optional[Dict[str, Any]] = None,
                  extra_definitions: Optional[Iterable[str]] = None) -> bool:
    return len(senses_for(headword, word, extra_definitions)) >= 2


def sense_of_definition(headword: str, text: str, senses: Optional[List[Dict[str, Any]]] = None) -> Optional[str]:
    """The sense a definition (option or explanation) describes, or None when unclear."""
    senses = senses if senses is not None else senses_for(headword)
    toks = _content(text, headword)
    if not toks:
        return None
    scored = []
    for s in senses:
        g = set(s["gloss"])
        hits = len(toks & g)
        if not s.get("curated", True):
            # stored definitions match by overall similarity, not a single shared word
            hits = hits if _too_similar(toks, g) else 0
        scored.append((hits, s["id"]))
    scored.sort(reverse=True)
    if not scored or scored[0][0] < _MIN_HITS:
        return None
    if len(scored) > 1 and scored[1][0] == scored[0][0]:
        return None
    return scored[0][1]


def context_senses(headword: str, sentence: str, senses: Optional[List[Dict[str, Any]]] = None) -> List[str]:
    """Senses the sentence points to (most cue words first). Empty = the sentence gives no cue;
    two or more with the same count = the sentence allows several meanings."""
    senses = senses if senses is not None else senses_for(headword)
    toks = _content(sentence, headword)
    scored = [(len(toks & set(s["cues"])), s["id"]) for s in senses if s["cues"]]
    best = max((h for h, _ in scored), default=0)
    if best == 0:
        return []
    return [sid for h, sid in scored if h == best]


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
    return bool(toks & _forms(hw))


def label(headword: str, sense_id: str, senses: Optional[List[Dict[str, Any]]] = None) -> Optional[str]:
    for s in senses if senses is not None else senses_for(headword):
        if s["id"] == sense_id:
            return s["label"]
    return None
