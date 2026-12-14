"""Listening exercises and Listen and Repeat drills (migration 030): publish gates, learner views,
scoring, and the word collections (words.content_collection).

Learners see PUBLISHED rows only. A listening exercise is answered before its transcript is shown
(the transcript is a separate request, so the client decides when to reveal it); answers,
explanations and the evidence quotes come back only from /check. Audio is never stored on a row:
it is generated on demand from the stored text (server.make_tts, cached by text hash) when content
audio is switched on, and the app falls back to device speech otherwise.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from content_pipeline import records as R

LEVELS = ("A1", "A2", "B1", "B2", "C1", "C2")
GENRES = {"dialogue": "Everyday dialogue", "conversation": "Conversation", "announcement": "Announcement",
          "story": "Short story", "interview": "Interview", "workplace": "Workplace discussion",
          "lecture": "Educational talk", "travel": "Travel conversation", "news": "News-style report"}
FOCUS = {"word": "Individual words", "minimal_pair": "Minimal pairs", "consonant": "Consonant sounds",
         "vowel": "Vowel contrasts", "word_stress": "Word stress", "sentence_stress": "Sentence stress",
         "intonation": "Intonation", "connected_speech": "Connected speech", "linking": "Linking",
         "reduced_form": "Reduced forms", "sentence": "Everyday sentences", "long_sentence": "Longer sentences"}
COLLECTIONS = {"real_world_english": "Real-world English", "idioms_expressions": "Idioms and expressions",
               "phrasal_verbs": "Phrasal verbs"}
QUESTION_LABELS = {"gist": "Main idea", "detail": "Detail", "inference": "Inference", "vocabulary": "Vocabulary",
                   "attitude": "Attitude", "sequence": "Order of events"}


# ------------------------------------------------------------------ publish gates
def _gate(problems: List[str], s: Dict[str, Any], reviewed: bool) -> Dict[str, Any]:
    block = [{"code": p.split(":")[0].upper(), "message": p} for p in problems]
    if s.get("provenance") == "AI_GENERATED" and not reviewed:
        block.append({"code": "AI_NOT_REVIEWED", "message": "AI-generated content needs a person's review before publishing"})
    return {"ready": not block, "blocking": block, "warnings": []}


def listening_readiness(x: Dict[str, Any], *, reviewed: bool = False) -> Dict[str, Any]:
    return _gate(R.validate_listening({**x, "audio": R.NO_AUDIO})["problems"], x, reviewed)


def drill_readiness(d: Dict[str, Any], *, reviewed: bool = False) -> Dict[str, Any]:
    return _gate(R.validate_drill({**d, "audio": R.NO_AUDIO, "pair": d.get("pair") or None,
                                   "examples": d.get("examples") or []})["problems"], d, reviewed)


# ------------------------------------------------------------------ learner views
def listening_summary(x: Dict[str, Any]) -> Dict[str, Any]:
    return {"id": x.get("id"), "title": x.get("title"), "genre": x.get("genre"), "genre_label": GENRES.get(x.get("genre")),
            "topic": x.get("topic"), "level": x.get("level"), "context": x.get("context"),
            "speakers": len(x.get("speakers") or []), "questions": len(x.get("questions") or []),
            "estimated_duration_s": x.get("estimated_duration_s"), "word_count": x.get("word_count")}


def listening_view(x: Dict[str, Any], audio_available: bool) -> Dict[str, Any]:
    """Before answering: no transcript, no answers, no explanations, no evidence."""
    return {**listening_summary(x),
            "speakers": [{"name": s.get("name"), "role": s.get("role")} for s in x.get("speakers") or [] if isinstance(s, dict)],
            "turns": len(x.get("transcript") or []),
            "variant": x.get("variant"),
            "questions": [{"type": q.get("type"), "type_label": QUESTION_LABELS.get(q.get("type")), "prompt": q.get("prompt"),
                           "options": q.get("options")} for q in x.get("questions") or [] if isinstance(q, dict)],
            "audio": {"available": audio_available, "source": "generated_on_demand" if audio_available else "device_speech"}}


def transcript(x: Dict[str, Any]) -> List[Dict[str, str]]:
    return [{"speaker": t.get("speaker"), "text": t.get("text")} for t in x.get("transcript") or [] if isinstance(t, dict)]


def score_listening(x: Dict[str, Any], answers: List[int]) -> Dict[str, Any]:
    qs = [q for q in x.get("questions") or [] if isinstance(q, dict)]
    if len(answers) != len(qs):
        raise ValueError(f"Send one answer per question ({len(qs)})")
    results = [{"correct": a == q.get("answer"), "answer": q.get("answer"), "explanation": q.get("explanation"),
                "evidence": q.get("evidence")} for a, q in zip(answers, qs)]
    return {"results": results, "correct": sum(r["correct"] for r in results), "total": len(qs),
            "transcript": transcript(x)}


def drill_view(d: Dict[str, Any], audio_available: bool) -> Dict[str, Any]:
    out = {"id": d.get("id"), "focus": d.get("focus"), "focus_label": FOCUS.get(d.get("focus")), "level": d.get("level"),
           "text": d.get("text"), "tip": d.get("tip"), "examples": [e for e in d.get("examples") or [] if isinstance(e, str)],
           "variant": d.get("variant"),
           "audio": {"available": audio_available, "source": "generated_on_demand" if audio_available else "device_speech"}}
    if d.get("sound"):
        # written by the author and not verified by a phonetician: shown as a guide, labelled as such
        out["sound"] = {"ipa": d["sound"], "verified": False}
    for k in ("pair", "stress", "pattern", "full_form", "reduced_form", "syllables"):
        if d.get(k):
            out[k] = d[k]
    return out


def drill_parts(d: Dict[str, Any]) -> List[str]:
    """The texts a learner can listen to, in a fixed order: the target, each pair word, each example."""
    parts = [str(d.get("text") or "")]
    parts += [str(p) for p in d.get("pair") or []]
    parts += [str(e) for e in d.get("examples") or []]
    return [p for p in parts if p.strip()]


def filter_rows(rows: List[Dict[str, Any]], *, q: Optional[str] = None, level: Optional[str] = None,
                field: Optional[str] = None, value: Optional[str] = None, text_of=None) -> List[Dict[str, Any]]:
    from content_pipeline import normalize as nz
    terms = nz.norm_text(q).split() if q else []
    lv = (level or "").upper()
    out = []
    for r in rows:
        if lv and r.get("level") != lv:
            continue
        if field and value and r.get(field) != value:
            continue
        if terms:
            blob = nz.norm_text(text_of(r) if text_of else " ".join(str(v) for v in r.values() if isinstance(v, str)))
            if not all(t in blob for t in terms):
                continue
        out.append(r)
    return out


TTS_MAX_CHARS = 300      # server.clean_for_tts keeps at most 300 characters per clip


def tts_chunks(text: str, limit: int = TTS_MAX_CHARS) -> List[str]:
    """Split a transcript turn into clips the speech service accepts whole: at sentence ends first,
    then at commas or spaces, never inside a word. Joined with spaces they give the original text."""
    import re
    words = " ".join(str(text or "").split())
    if len(words) <= limit:
        return [words] if words else []
    sentences = re.split(r"(?<=[.!?])\s+", words)
    pieces: List[str] = []
    for s in sentences:
        while len(s) > limit:
            cut = max(s.rfind(", ", 0, limit), s.rfind("; ", 0, limit))
            cut = cut + 1 if cut > limit // 3 else s.rfind(" ", 0, limit)
            if cut <= 0:
                cut = limit
            pieces.append(s[:cut].strip())
            s = s[cut:].strip()
        if s:
            pieces.append(s)
    out: List[str] = []
    for piece in pieces:
        if out and len(out[-1]) + 1 + len(piece) <= limit:
            out[-1] = out[-1] + " " + piece
        else:
            out.append(piece)
    return out


def listening_text(x: Dict[str, Any]) -> str:
    return " ".join([str(x.get("title") or ""), str(x.get("context") or ""), str(x.get("topic") or "")])


def drill_text(d: Dict[str, Any]) -> str:
    return " ".join([str(d.get("text") or ""), str(d.get("tip") or ""), " ".join(d.get("pair") or [])])
