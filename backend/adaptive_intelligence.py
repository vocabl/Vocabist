"""Adaptive Vocabulary Intelligence — deterministic error classification,
confusion-pair detection, learner weakness modelling, adaptive practice
prioritisation, and remediation effectiveness measurement.

Pure Python, no AI calls, no I/O. Built strictly on top of existing
authoritative Vocabist modules:
  - smart_review (FSRS-6 authority, SLOW_ANSWER_MS, skill_of, mode sets)
  - progress_insights (dedupe_answers, MIN_ANSWERS_FOR_RATE, WINDOW_DAYS)
  - practice_recommendations (CONFUSION_MIN, MAX_WORDS)

FSRS-6 remains the sole authority for review scheduling and MASTERED promotion.
"""
from __future__ import annotations

import math
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

import practice_recommendations as pr
import progress_insights as pi
import smart_review as sr

# Configurable evidence thresholds (explicitly documented in docs/ADAPTIVE_VOCABULARY_INTELLIGENCE.md)
CONFUSION_MIN_OCCURRENCES = pr.CONFUSION_MIN          # 2+ repeated substitutions before inferring a pair
MIN_SKILL_ATTEMPTS = pi.MIN_ANSWERS_FOR_RATE          # 5+ attempts before showing a skill rate or flagging weakness
MIN_MODE_ATTEMPTS = 3                                 # 3+ attempts for mode-level breakdown
MIN_REMEDIATION_ATTEMPTS = 3                          # 3+ pre and 3+ post attempts before claiming improvement
REPEATED_MISTAKE_MIN = 2                              # 2+ misses in last 3 answers
EFFECTIVENESS_WINDOW_DAYS = 7                         # 7-day post-remediation window
MAX_VALID_RESPONSE_MS = 600_000                       # 10 minutes; larger values are treated as invalid/idle timing

# Mode-specific response-time multipliers relative to smart_review.SLOW_ANSWER_MS (25_000 ms)
MODE_TIME_MULTIPLIER: Dict[str, float] = {
    "spelling": 1.4,
    "listening_spelling": 1.6,
    "definition_recall": 1.6,
    "sentence_usage": 2.0,
    "listening_choice": 1.3,
    "listening_sentence": 1.5,
}

# Authoritative 11-category error taxonomy
ERROR_CATEGORIES = (
    "meaning_confusion",
    "confusable_word_substitution",
    "incorrect_contextual_usage",
    "collocation_mistake",
    "spelling_error",
    "pronunciation_mistake",
    "recall_failure",
    "recognition_failure",
    "sentence_construction_error",
    "slow_uncertain_response",
    "repeated_mistake",
)

# Meaningful vocabulary skills tracked separately (never collapsed to one arbitrary score)
SKILL_KEYS = (
    "recognition",
    "recall",
    "context",
    "nuance",
    "sentence_construction",
    "independent_usage",
    "spelling",
    "collocations",
    "listening",
)

# Supported remediation targets for all 9 skills (uses existing modes/routes only)
SKILL_REMEDIATION_MAP: Dict[str, Tuple[str, str, str, str]] = {
    # skill: (mode, title, reason, target_kind)
    "recognition": ("multiple_choice", "Recognition remediation", "Your basic word recognition needs more practice.", "list"),
    "recall": ("definition_recall", "Recall remediation", "Your meaning recall needs more practice.", "list"),
    "context": ("fill_blank", "Context remediation", "Your contextual usage needs more practice.", "list"),
    "nuance": ("confusing_words", "Nuance distinction", "Distinguishing similar words needs more practice.", "list"),
    "sentence_construction": ("sentence_usage", "Sentence construction practice", "Building natural sentences needs more practice.", "list"),
    "independent_usage": ("sentence_usage", "Independent usage practice", "Using words independently in your own sentences needs more practice.", "word_page"),
    "spelling": ("spelling", "Spelling remediation", "Your spelling accuracy needs more practice.", "list"),
    "collocations": ("collocation", "Collocation remediation", "Your collocation choices need more practice.", "list"),
    "listening": ("listening_choice", "Listening remediation", "Your listening recognition needs more practice.", "list"),
}


def _aware(v: Any) -> Optional[datetime]:
    """Parse a datetime or ISO-8601 string into timezone-aware UTC datetime, or None."""
    if v is None or isinstance(v, (bool, int, float)):
        return None
    if isinstance(v, str):
        raw = v.strip()
        if not raw:
            return None
        try:
            v = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError:
            return None
    if not isinstance(v, datetime):
        return None
    return v if v.tzinfo else v.replace(tzinfo=timezone.utc)


def _parse_correct(value: Any) -> Optional[bool]:
    """Strictly validate correctness as an actual boolean (never truthy strings like 'false')."""
    if isinstance(value, bool):
        return value
    return None


def _safe_props(ev: Any) -> Dict[str, Any]:
    if not isinstance(ev, dict):
        return {}
    p = ev.get("props")
    return p if isinstance(p, dict) else {}


def _safe_recent_results(value: Any) -> List[int]:
    if not isinstance(value, list):
        return []
    out: List[int] = []
    for x in value:
        if isinstance(x, bool):
            out.append(1 if x else 0)
        elif isinstance(x, int) and x in (0, 1):
            out.append(x)
    return out


def _safe_positive_int(value: Any, default: int, *, minimum: int = 1, maximum: int = 1000) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return default
    if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
        return default
    n = int(value)
    return max(minimum, min(maximum, n))


def _extract_confusing_refs(word_doc: Any) -> Set[str]:
    """Safely extract lowercase ref/headword strings from dict- or string-form Word DNA relations."""
    if not isinstance(word_doc, dict):
        return set()
    rel = word_doc.get("relations")
    if not isinstance(rel, dict):
        return set()
    raw = rel.get("confusing_words")
    if not isinstance(raw, list):
        return set()
    refs: Set[str] = set()
    for item in raw:
        if isinstance(item, dict):
            ref = item.get("ref")
            hw = item.get("headword")
            if isinstance(ref, str) and ref.strip():
                refs.add(ref.strip().lower())
            if isinstance(hw, str) and hw.strip():
                refs.add(hw.strip().lower())
        elif isinstance(item, str) and item.strip():
            refs.add(item.strip().lower())
    return refs


def _valid_response_ms(value: Any) -> Optional[int]:
    """Return validated response_ms in [0, MAX_VALID_RESPONSE_MS], else None."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            return None
        ms = int(round(value))
    elif isinstance(value, int):
        ms = value
    elif isinstance(value, str):
        try:
            f = float(value.strip())
        except ValueError:
            return None
        if math.isnan(f) or math.isinf(f):
            return None
        ms = int(round(f))
    else:
        return None
    if ms < 0 or ms > MAX_VALID_RESPONSE_MS:
        return None
    return ms


def _evidence_level(attempts: int, min_sufficient: int = MIN_SKILL_ATTEMPTS) -> str:
    if attempts < min_sufficient:
        return "insufficient"
    if attempts < min_sufficient * 2:
        return "moderate"
    return "sufficient"


def slow_threshold_ms(mode: Optional[str]) -> int:
    mult = MODE_TIME_MULTIPLIER.get(str(mode or "").lower(), 1.0)
    return int(round(sr.SLOW_ANSWER_MS * mult))


def analyze_response_time(response_ms: Optional[Any], mode: Optional[str], correct: bool) -> Dict[str, Any]:
    """Classify response timing without treating slow correct answers as knowledge failures."""
    threshold = slow_threshold_ms(mode)
    if response_ms is None:
        return {"status": "timing_missing", "is_slow": False, "threshold_ms": threshold, "response_ms": None}
    ms = _valid_response_ms(response_ms)
    if ms is None:
        return {"status": "timing_invalid", "is_slow": False, "threshold_ms": threshold, "response_ms": None}
    is_slow = ms > threshold
    if not is_slow:
        status = "normal_correct" if correct else "normal_incorrect"
    else:
        status = "slow_correct_hesitation" if correct else "slow_incorrect"
    return {"status": status, "is_slow": is_slow, "threshold_ms": threshold, "response_ms": ms}


def classify_error_categories(
    *,
    correct: bool,
    mode: Optional[str],
    confused_with: Optional[str] = None,
    response_ms: Optional[Any] = None,
    recent_results: Optional[List[int]] = None,
    question_type: Optional[str] = None,
) -> List[str]:
    """Deterministically classify one practice attempt into ERROR_CATEGORIES."""
    parsed_correct = _parse_correct(correct)
    if parsed_correct is None:
        return []
    m = str(mode or question_type or "").lower()
    cats: List[str] = []
    timing = analyze_response_time(response_ms, m, parsed_correct)

    if parsed_correct:
        if timing["is_slow"]:
            cats.append("slow_uncertain_response")
        return cats

    if isinstance(confused_with, str) and confused_with.strip():
        cats.append("confusable_word_substitution")
    if m == "collocation":
        cats.append("collocation_mistake")
    elif m in ("spelling", "listening_spelling"):
        cats.append("spelling_error")
    elif m in ("listening_choice", "listening_sentence"):
        cats.append("pronunciation_mistake")
    elif m == "sentence_usage":
        cats.append("sentence_construction_error")
    elif m in ("fill_blank", "sentence_completion", "context_choice", "word_usage", "particle_choice", "word_order", "expression_context"):
        cats.append("incorrect_contextual_usage")
    elif m == "definition_recall":
        cats.append("recall_failure")
    elif m in ("confusing_words", "synonym_select", "antonym_select"):
        cats.append("meaning_confusion")
    elif m in sr.RECOGNITION_MODES:
        cats.append("recognition_failure")
    else:
        cats.append("meaning_confusion")

    if timing["is_slow"]:
        cats.append("slow_uncertain_response")

    tail = _safe_recent_results(recent_results)[-3:]
    if tail.count(0) >= REPEATED_MISTAKE_MIN:
        cats.append("repeated_mistake")

    return cats


def _dedupe_safe(events: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Materialise and deduplicate dict events safely (supports one-pass generators)."""
    raw_list = [e for e in events if isinstance(e, dict) and isinstance(e.get("props"), dict)]
    return pi.dedupe_answers(raw_list)


def classify_learner_events(
    events: Iterable[Dict[str, Any]],
    progress_by_word: Optional[Dict[str, Dict[str, Any]]] = None,
    *,
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    """Classify deduplicated answer_submitted events into structured error diagnostics.

    When `now` is provided, undated, malformed, and future-dated events are
    excluded from current counts so diagnostics stay consistent with the
    weakness model.
    """
    p_map = progress_by_word or {}
    now_aware = _aware(now) if now is not None else None
    deduped = _dedupe_safe(events)
    category_counts: Counter[str] = Counter()
    classified: List[Dict[str, Any]] = []
    slow_correct = 0
    slow_incorrect = 0
    timing_missing = 0
    timing_invalid = 0
    skipped_invalid_correct = 0
    skipped_undated = 0
    skipped_future = 0
    valid_attempts = 0

    for ev in deduped:
        if now_aware is not None:
            ts = _aware(ev.get("created_at"))
            if ts is None:
                skipped_undated += 1
                continue
            if ts > now_aware:
                skipped_future += 1
                continue
        props = _safe_props(ev)
        wid = props.get("word_id")
        if not isinstance(wid, str) or not wid.strip():
            continue
        correct = _parse_correct(props.get("correct"))
        if correct is None:
            skipped_invalid_correct += 1
            continue
        valid_attempts += 1
        mode = props.get("mode")
        confused_with = props.get("confused_with")
        response_ms = props.get("response_ms")
        prog = p_map.get(wid) or {}
        timing = analyze_response_time(response_ms, mode, correct)
        if timing["status"] == "timing_missing":
            timing_missing += 1
        elif timing["status"] == "timing_invalid":
            timing_invalid += 1
        elif timing["status"] == "slow_correct_hesitation":
            slow_correct += 1
        elif timing["status"] == "slow_incorrect":
            slow_incorrect += 1

        cats = classify_error_categories(
            correct=correct,
            mode=mode,
            confused_with=confused_with if isinstance(confused_with, str) else None,
            response_ms=response_ms,
            recent_results=prog.get("recent_results"),
            question_type=props.get("question_type"),
        )
        for c in cats:
            category_counts[c] += 1
        if cats:
            classified.append({
                "word_id": wid,
                "attempt_id": props.get("attempt_id"),
                "mode": mode,
                "correct": correct,
                "error_categories": cats,
                "primary_category": cats[0],
                "confused_with": confused_with if isinstance(confused_with, str) else None,
                "response_ms": timing["response_ms"],
                "timing_status": timing["status"],
                "created_at": ev.get("created_at"),
                "fsrs_status": prog.get("status"),
            })

    return {
        "total_attempts": valid_attempts,
        "skipped_invalid_attempts": skipped_invalid_correct,
        "skipped_undated_attempts": skipped_undated,
        "skipped_future_attempts": skipped_future,
        "error_events": classified,
        "category_counts": dict(category_counts),
        "response_time": {
            "threshold_base_ms": sr.SLOW_ANSWER_MS,
            "max_valid_ms": MAX_VALID_RESPONSE_MS,
            "slow_correct_hesitations": slow_correct,
            "slow_incorrect": slow_incorrect,
            "timing_missing": timing_missing,
            "timing_invalid": timing_invalid,
        },
    }


def detect_confusion_pairs(
    events: Iterable[Dict[str, Any]],
    words: Dict[str, Dict[str, Any]],
    *,
    min_occurrences: int = CONFUSION_MIN_OCCURRENCES,
    now: Optional[datetime] = None,
    window_days: int = pi.WINDOW_DAYS,
) -> List[Dict[str, Any]]:
    """Detect repeated confusion pairs from actual substitution history.

    Requires at least `min_occurrences` (default 2) wrong answers selecting the
    confused word. Never infers a confusion pair from a single isolated mistake.
    When `now` is provided, future-dated and stale events older than
    `window_days` are excluded so old mistakes do not dominate indefinitely.
    """
    threshold = _safe_positive_int(min_occurrences, CONFUSION_MIN_OCCURRENCES, minimum=2, maximum=50)
    now_aware = _aware(now) if now is not None else None
    cutoff = (now_aware - timedelta(days=max(1, int(window_days)))) if now_aware is not None else None
    deduped = _dedupe_safe(events)
    buckets: Dict[Tuple[str, str], List[Dict[str, Any]]] = defaultdict(list)

    for ev in deduped:
        if now_aware is not None:
            ts = _aware(ev.get("created_at"))
            if ts is None or ts > now_aware or (cutoff is not None and ts < cutoff):
                continue
        props = _safe_props(ev)
        a, b = props.get("word_id"), props.get("confused_with")
        if not isinstance(a, str) or not isinstance(b, str) or not a or not b or a == b:
            continue
        if a not in words or b not in words:
            continue
        if _parse_correct(props.get("correct")) is None:
            continue
        key = tuple(sorted((a, b)))
        buckets[key].append(ev)

    pairs: List[Dict[str, Any]] = []
    for (a, b), rows in buckets.items():
        wrong_rows = [r for r in rows if _parse_correct(_safe_props(r).get("correct")) is False]
        if len(wrong_rows) < threshold:
            continue
        modes = sorted({str(_safe_props(r).get("mode") or "unknown") for r in wrong_rows})
        dated_rows = [(ts, r) for r in rows if (ts := _aware(r.get("created_at"))) is not None]
        dated_rows.sort(key=lambda pair: (pair[0], str(_safe_props(pair[1]).get("attempt_id") or "")))
        sorted_all = [r for _, r in dated_rows]

        mid = len(sorted_all) // 2
        improving: Optional[bool] = None
        if len(sorted_all) >= 4 and mid > 0:
            early_err = sum(1 for r in sorted_all[:mid] if _parse_correct(_safe_props(r).get("correct")) is False) / len(sorted_all[:mid])
            late_err = sum(1 for r in sorted_all[mid:] if _parse_correct(_safe_props(r).get("correct")) is False) / len(sorted_all[mid:])
            improving = late_err < early_err

        # Reuse Word DNA / relations safely (supports both dict-form and string-form entries)
        conf_a = _extract_confusing_refs(words.get(a))
        conf_b = _extract_confusing_refs(words.get(b))
        hw_a = str((words.get(a) or {}).get("headword") or "").strip().lower()
        hw_b = str((words.get(b) or {}).get("headword") or "").strip().lower()
        verified_relation = (b.lower() in conf_a) or (hw_b in conf_a) or (a.lower() in conf_b) or (hw_a in conf_b)

        last_seen = sorted_all[-1].get("created_at") if sorted_all else None
        word_a_name = (words.get(a) or {}).get("headword") or a
        word_b_name = (words.get(b) or {}).get("headword") or b
        pairs.append({
            "word_a_id": a,
            "word_b_id": b,
            "word_a": word_a_name,
            "word_b": word_b_name,
            "frequency": len(wrong_rows),
            "total_interactions": len(rows),
            "modes": modes,
            "cross_mode": len(modes) >= 2,
            "improving": improving,
            "verified_relation": verified_relation,
            "last_confused_at": last_seen,
            "href": f"/session?source=list&ref={a},{b}&mode=multiple_choice",
            "mode": "multiple_choice",
            "reason": f"You confused “{word_a_name}” and “{word_b_name}” {len(wrong_rows)} times.",
        })

    pairs.sort(key=lambda p: (
        -p["frequency"],
        p["improving"] is True,
        not p["cross_mode"],
        p["word_a"],
        p["word_b"],
        p["word_a_id"],
        p["word_b_id"],
    ))
    return pairs


def _skill_for_mode(mode: Optional[str]) -> str:
    m = str(mode or "").lower()
    if m == "collocation":
        return "collocations"
    if m in ("spelling", "listening_spelling"):
        return "spelling"
    if m in ("listening_choice", "listening_sentence"):
        return "listening"
    if m == "sentence_usage":
        return "sentence_construction"
    if m in ("confusing_words", "synonym_select", "antonym_select"):
        return "nuance"
    if m == "definition_recall":
        return "recall"
    if m in sr.CONTEXT_MODES:
        return "context"
    return "recognition"


def build_weakness_model(
    progresses: Iterable[Dict[str, Any]],
    events: Iterable[Dict[str, Any]],
    words: Dict[str, Dict[str, Any]],
    now: datetime,
) -> Dict[str, Any]:
    """Deterministic multi-dimensional learner weakness model.

    Maintains separate profiles for:
      - word_weakness
      - skill_weakness (9 distinct vocabulary skills)
      - mode_weakness (per practice mode)
      - general_progress
    Never collapses the entire learner profile into one arbitrary score.
    """
    now_aware = _aware(now) or datetime.now(timezone.utc)
    prog_list_all = [p for p in progresses if isinstance(p, dict)]
    deduped = _dedupe_safe(events)
    skill_stats: Dict[str, Dict[str, int]] = {k: {"answered": 0, "correct": 0, "slow_correct": 0} for k in SKILL_KEYS}
    mode_stats: Dict[str, Dict[str, int]] = defaultdict(lambda: {"answered": 0, "correct": 0})
    recent_cutoff = now_aware - timedelta(days=pi.WINDOW_DAYS)
    undated_skipped = 0
    invalid_skipped = 0
    counted_events = 0

    for ev in deduped:
        ts = _aware(ev.get("created_at"))
        # Do NOT count undated, malformed, or future events as current evidence
        if ts is None or ts < recent_cutoff or ts > now_aware:
            if ts is None:
                undated_skipped += 1
            continue
        props = _safe_props(ev)
        correct = _parse_correct(props.get("correct"))
        if correct is None:
            invalid_skipped += 1
            continue
        counted_events += 1
        mode = str(props.get("mode") or "unknown").lower()
        sk = _skill_for_mode(mode)
        skill_stats[sk]["answered"] += 1
        mode_stats[mode]["answered"] += 1
        if correct:
            skill_stats[sk]["correct"] += 1
            mode_stats[mode]["correct"] += 1
            if analyze_response_time(props.get("response_ms"), mode, True)["is_slow"]:
                skill_stats[sk]["slow_correct"] += 1

    # Track independent_usage only from actual context/usage evidence — never mark
    # recognition-only learners as 0% weak in independent_usage.
    prog_list = [p for p in prog_list_all if p.get("word_id") in words and _safe_positive_int(p.get("times_seen"), 0, minimum=0) > 0]
    usage_attempted = 0
    usage_hits = 0
    for p in prog_list:
        sk_map = p.get("skills") if isinstance(p.get("skills"), dict) else {}
        ctx_hits = _safe_positive_int(sk_map.get("context"), 0, minimum=0)
        sent_hits = _safe_positive_int(sk_map.get("sentence_usage"), 0, minimum=0)
        if ctx_hits > 0 or sent_hits > 0:
            usage_attempted += 1
            usage_hits += 1
    if usage_attempted > 0 and skill_stats["independent_usage"]["answered"] == 0:
        skill_stats["independent_usage"]["answered"] = usage_attempted
        skill_stats["independent_usage"]["correct"] = usage_hits

    skills_out: List[Dict[str, Any]] = []
    for k in SKILL_KEYS:
        st = skill_stats[k]
        ans = st["answered"]
        cor = st["correct"]
        level = _evidence_level(ans, MIN_SKILL_ATTEMPTS)
        acc = round(100 * cor / ans) if level != "insufficient" else None
        status = (
            "insufficient_data" if level == "insufficient"
            else ("weak" if acc is not None and acc < 65 else ("developing" if acc is not None and acc < 85 else "strong"))
        )
        fluency_note = (
            "Accurate but slow retrieval detected; hesitation is not a knowledge failure."
            if st["slow_correct"] > 0 and status == "strong"
            else None
        )
        skills_out.append({
            "skill": k,
            "answered": ans,
            "correct": cor,
            "slow_correct": st["slow_correct"],
            "accuracy": acc,
            "evidence_level": level,
            "status": status,
            "fluency_note": fluency_note,
        })

    modes_out: List[Dict[str, Any]] = []
    for m, st in sorted(mode_stats.items()):
        ans = st["answered"]
        level = _evidence_level(ans, MIN_MODE_ATTEMPTS)
        acc = round(100 * st["correct"] / ans) if level != "insufficient" else None
        modes_out.append({
            "mode": m,
            "answered": ans,
            "correct": st["correct"],
            "accuracy": acc,
            "evidence_level": level,
        })

    word_weakness: List[Dict[str, Any]] = []
    for p in prog_list:
        wid = p["word_id"]
        recent = _safe_recent_results(p.get("recent_results"))[-3:]
        misses = recent.count(0)
        due = _aware(p.get("next_review_at"))
        is_overdue = bool(due and now_aware - due >= sr.OVERDUE_AFTER)
        if p.get("status") != "MASTERED" and (misses >= REPEATED_MISTAKE_MIN or is_overdue):
            reasons = []
            if misses >= REPEATED_MISTAKE_MIN:
                reasons.append(f"Missed {misses} of last {len(recent)} answers")
            if is_overdue:
                reasons.append("Review is overdue")
            word_weakness.append({
                "word_id": wid,
                "headword": (words.get(wid) or {}).get("headword") or wid,
                "status": p.get("status"),
                "recent_misses": misses,
                "is_overdue": is_overdue,
                "mastery_score": p.get("mastery_score"),
                "evidence_level": _evidence_level(_safe_positive_int(p.get("times_seen"), 0, minimum=0), MIN_MODE_ATTEMPTS),
                "reasons": reasons,
            })
    word_weakness.sort(key=lambda w: (-w["recent_misses"], not w["is_overdue"], w["headword"], w["word_id"]))

    return {
        "window_days": pi.WINDOW_DAYS,
        "general_progress": pi.vocabulary_counts(prog_list, now_aware),
        "skills": skills_out,
        "modes": modes_out,
        "weak_words": word_weakness,
        "weakest_skills": [s for s in skills_out if s["status"] == "weak"],
        "insufficient_data": counted_events < MIN_SKILL_ATTEMPTS,
        "undated_events_skipped": undated_skipped,
        "invalid_events_skipped": invalid_skipped,
    }


def prioritise_adaptive_practice(
    progresses: Iterable[Dict[str, Any]],
    events: Iterable[Dict[str, Any]],
    words: Dict[str, Dict[str, Any]],
    now: datetime,
    *,
    confusion_pairs: Optional[List[Dict[str, Any]]] = None,
    weakness_model: Optional[Dict[str, Any]] = None,
    minutes: int = 10,
) -> List[Dict[str, Any]]:
    """Deterministic `mixed_adaptive` prioritisation with transparent reasons.

    Materialises iterables so generators work safely across multiple passes.
    Never modifies FSRS intervals or MASTERED promotion.
    """
    now_aware = _aware(now) or datetime.now(timezone.utc)
    prog_list = [p for p in progresses if isinstance(p, dict)]
    ev_list = [e for e in events if isinstance(e, dict)]
    safe_minutes = _safe_positive_int(minutes, 10, minimum=3, maximum=60)

    pairs = confusion_pairs if confusion_pairs is not None else detect_confusion_pairs(ev_list, words, now=now_aware)
    model = weakness_model if weakness_model is not None else build_weakness_model(prog_list, ev_list, words, now_aware)
    # Filter events to valid booleans AND valid in-window past timestamps before passing to legacy practice_recommendations
    recent_cutoff = now_aware - timedelta(days=pi.WINDOW_DAYS)
    clean_events = [
        e for e in ev_list
        if _parse_correct(_safe_props(e).get("correct")) is not None
        and (ts := _aware(e.get("created_at"))) is not None
        and recent_cutoff <= ts <= now_aware
    ]
    base_recs = pr.recommendations(prog_list, clean_events, words, now_aware, minutes=safe_minutes)

    recs: List[Dict[str, Any]] = []
    seen_kinds: Set[str] = set()

    # 1. FSRS due / overdue always comes first (scheduling authority)
    for r in base_recs:
        if r["kind"] == "review":
            recs.append({**r, "priority_reason": "FSRS-6 scheduled review is due or overdue."})
            seen_kinds.add("review")

    # 2. Active confusion pairs (2+ repeated substitutions within the active window)
    if pairs:
        top = pairs[0]
        recs.append({
            "kind": "confusion_remediation",
            "priority": 1,
            "title": f"Distinguish “{top['word_a']}” vs “{top['word_b']}”",
            "reason": top["reason"],
            "word_ids": [top["word_a_id"], top["word_b_id"]],
            "words": [
                {"id": top["word_a_id"], "headword": top["word_a"]},
                {"id": top["word_b_id"], "headword": top["word_b"]},
            ],
            "href": top["href"],
            "mode": "multiple_choice",
            "estimated_minutes": 2,
            "evidence": {"frequency": top["frequency"], "cross_mode": top["cross_mode"]},
            "priority_reason": "Repeated confusion pair detected across practice attempts.",
        })
        seen_kinds.add("confusion")
    else:
        # Never surface an unverified legacy confusion card when the recency-filtered detector found none
        seen_kinds.add("confusion")

    # 3. Struggling / weak words (capped at 5 to avoid punishment fatigue)
    weak_words = (model.get("weak_words") or [])[:5]
    if weak_words:
        ids = [w["word_id"] for w in weak_words]
        recs.append({
            "kind": "weak_word_remediation",
            "priority": 2,
            "title": f"Reinforce {len(ids)} weak {'word' if len(ids) == 1 else 'words'}",
            "reason": f"These {len(ids)} words need reinforcement based on recent mistakes or overdue reviews.",
            "word_ids": ids,
            "words": [{"id": w["word_id"], "headword": w["headword"]} for w in weak_words],
            "href": "/session?source=weak",
            "mode": "mixed_adaptive",
            "estimated_minutes": max(2, len(ids)),
            "evidence": {"words": len(ids)},
            "priority_reason": "Repeated mistakes detected; capped for reinforcement variety.",
        })
        seen_kinds.add("struggling")

    # 4. Weak skill-specific remediation (covers all 9 SKILL_KEYS using supported modes/routes)
    sorted_prog_ids = sorted(
        {str(p["word_id"]) for p in prog_list if isinstance(p.get("word_id"), str) and p.get("word_id") in words}
    )
    weakest_sorted = sorted(
        model.get("weakest_skills") or [],
        key=lambda s: (s.get("accuracy") if s.get("accuracy") is not None else 101, -int(s.get("answered") or 0), str(s.get("skill") or "")),
    )
    for sk in weakest_sorted:
        spec = SKILL_REMEDIATION_MAP.get(sk["skill"])
        if not spec:
            continue
        mode, title, reason, target_kind = spec
        target_ids = [w["word_id"] for w in weak_words[:4]] or sorted_prog_ids[:4]
        if not target_ids:
            continue
        href = f"/word/{target_ids[0]}" if target_kind == "word_page" else f"/session?source=list&ref={','.join(target_ids)}&mode={mode}"
        recs.append({
            "kind": f"skill_{sk['skill']}",
            "priority": 3,
            "title": title,
            "reason": f"{reason} ({sk['accuracy']}% across {sk['answered']} attempts)",
            "word_ids": target_ids,
            "words": [{"id": i, "headword": (words.get(i) or {}).get("headword") or i} for i in target_ids if i in words],
            "href": href,
            "mode": mode,
            "estimated_minutes": max(2, len(target_ids)),
            "evidence": {"skill": sk["skill"], "accuracy": sk["accuracy"], "answered": sk["answered"]},
            "priority_reason": f"Sufficient evidence shows weakness in {sk['skill']}.",
        })

    # 5. Carry over non-duplicated existing recommendations (recall_gap, context_gap, path, etc.)
    for r in base_recs:
        if r["kind"] not in seen_kinds:
            recs.append({**r, "priority_reason": "Existing evidence-based recommendation."})

    # 6. Gentle optional fluency practice for slow-but-accurate learners (never treated as weakness)
    total_slow_correct = sum(int(s.get("slow_correct") or 0) for s in (model.get("skills") or []))
    if not weak_words and not weakest_sorted and total_slow_correct >= MIN_MODE_ATTEMPTS:
        recs.append({
            "kind": "fluency_practice",
            "priority": 4,
            "title": "Optional retrieval speed practice",
            "reason": f"Your answers are accurate, with {total_slow_correct} slower recalls. Short timed reviews can build fluency without affecting mastery.",
            "word_ids": sorted_prog_ids[:4],
            "words": [{"id": i, "headword": (words.get(i) or {}).get("headword") or i} for i in sorted_prog_ids[:4]],
            "href": "/session?source=smart",
            "mode": "mixed_adaptive",
            "estimated_minutes": 3,
            "evidence": {"slow_correct_hesitations": total_slow_correct},
            "priority_reason": "Hesitation signal only; accuracy is strong and this is not a knowledge failure.",
        })

    # 7. Sensible cold-start default so new learners always have an honest next step
    if not recs and model.get("insufficient_data"):
        recs.append({
            "kind": "smart_review_default",
            "priority": 5,
            "title": "Start a Smart Review session",
            "reason": "Not enough practice history yet to personalise weaknesses. Complete a short session to gather evidence.",
            "word_ids": sorted_prog_ids[:4],
            "words": [{"id": i, "headword": (words.get(i) or {}).get("headword") or i} for i in sorted_prog_ids[:4]],
            "href": "/session?source=smart",
            "mode": "mixed_adaptive",
            "estimated_minutes": min(5, safe_minutes),
            "evidence": {"insufficient_data": True},
            "priority_reason": "Deterministic default while learner evidence is still sparse.",
        })

    recs.sort(key=lambda r: (int(r.get("priority", 99)), str(r.get("kind", "")), str(r.get("title", ""))))
    return recs


def measure_remediation_effectiveness(
    events: Iterable[Dict[str, Any]],
    remediation_started_at: Optional[datetime],
    *,
    now: Optional[datetime] = None,
    target_word_ids: Optional[Set[str]] = None,
    min_attempts: int = MIN_REMEDIATION_ATTEMPTS,
) -> Dict[str, Any]:
    """Compare learner performance before and after remediation.

    Handles missing, malformed, and future remediation timestamps explicitly.
    Skips undated events rather than assigning them to the post-remediation window.
    Explicitly marks evidence_status="insufficient_data" when pre/post attempt
    counts are below `min_attempts`. Never equates correlation with proven causation.
    """
    now_aware = _aware(now) or datetime.now(timezone.utc)
    threshold = _safe_positive_int(min_attempts, MIN_REMEDIATION_ATTEMPTS, minimum=1, maximum=100)
    deduped = _dedupe_safe(events)
    if target_word_ids:
        deduped = [e for e in deduped if _safe_props(e).get("word_id") in target_word_ids]

    if not remediation_started_at:
        return {
            "evidence_status": "no_remediation_recorded",
            "pre_attempts": 0,
            "post_attempts": 0,
            "pre_accuracy": None,
            "post_accuracy": None,
            "delta_accuracy_pct": None,
            "outcome": "insufficient_data",
            "note": "No remediation timestamp available to compare before and after.",
        }

    cutoff = _aware(remediation_started_at)
    if cutoff is None:
        return {
            "evidence_status": "invalid_remediation_timestamp",
            "pre_attempts": 0,
            "post_attempts": 0,
            "pre_accuracy": None,
            "post_accuracy": None,
            "delta_accuracy_pct": None,
            "outcome": "insufficient_data",
            "note": "Remediation timestamp is invalid and cannot be compared.",
        }
    if cutoff > now_aware:
        return {
            "evidence_status": "future_remediation_timestamp",
            "pre_attempts": 0,
            "post_attempts": 0,
            "pre_accuracy": None,
            "post_accuracy": None,
            "delta_accuracy_pct": None,
            "outcome": "insufficient_data",
            "note": "Remediation start time is in the future; post-remediation evidence cannot exist yet.",
        }

    pre_start = cutoff - timedelta(days=pi.WINDOW_DAYS)
    window_end = min(cutoff + timedelta(days=EFFECTIVENESS_WINDOW_DAYS), now_aware)
    pre: List[Dict[str, Any]] = []
    post: List[Dict[str, Any]] = []
    for e in deduped:
        ts = _aware(e.get("created_at"))
        if ts is None or _parse_correct(_safe_props(e).get("correct")) is None:
            continue
        if pre_start <= ts < cutoff:
            pre.append(e)
        elif cutoff <= ts <= window_end:
            post.append(e)

    def _stats(rows: List[Dict[str, Any]]) -> Tuple[Optional[int], Optional[int]]:
        if not rows:
            return None, None
        acc = round(100 * sum(1 for r in rows if _parse_correct(_safe_props(r).get("correct")) is True) / len(rows))
        times: List[int] = []
        for r in rows:
            props = _safe_props(r)
            if _parse_correct(props.get("correct")) is True:
                ms = _valid_response_ms(props.get("response_ms"))
                if ms is not None:
                    times.append(ms)
        avg_ms = round(sum(times) / len(times)) if times else None
        return acc, avg_ms

    pre_acc, pre_ms = _stats(pre)
    post_acc, post_ms = _stats(post)

    if len(pre) < threshold or len(post) < threshold:
        return {
            "evidence_status": "insufficient_data",
            "pre_attempts": len(pre),
            "post_attempts": len(post),
            "pre_accuracy": pre_acc,
            "post_accuracy": post_acc,
            "delta_accuracy_pct": None,
            "pre_avg_recall_ms": pre_ms,
            "post_avg_recall_ms": post_ms,
            "outcome": "insufficient_data",
            "note": f"Needs at least {threshold} pre and {threshold} post attempts to assess improvement.",
        }

    delta = (post_acc or 0) - (pre_acc or 0)
    post_sorted = sorted(
        [(ts, r) for r in post if (ts := _aware(r.get("created_at"))) is not None],
        key=lambda pair: (pair[0], str(_safe_props(pair[1]).get("attempt_id") or "")),
    )
    post_regression_detected = False
    if len(post_sorted) >= 4:
        mid = len(post_sorted) // 2
        early_post_acc = round(100 * sum(1 for _, r in post_sorted[:mid] if _parse_correct(_safe_props(r).get("correct")) is True) / mid)
        late_post_acc = round(100 * sum(1 for _, r in post_sorted[mid:] if _parse_correct(_safe_props(r).get("correct")) is True) / (len(post_sorted) - mid))
        if early_post_acc >= 75 and late_post_acc <= 50:
            post_regression_detected = True

    if post_regression_detected and delta >= 10:
        outcome = "uncertain"
    elif delta >= 10:
        outcome = "improved"
    elif delta <= -10:
        outcome = "declined"
    else:
        outcome = "no_clear_change"

    limitations = [
        "Observational before/after comparison only; cannot prove causation.",
        f"Pre window ({pi.WINDOW_DAYS}d) is longer than post window ({EFFECTIVENESS_WINDOW_DAYS}d).",
    ]
    if post_regression_detected:
        limitations.append("Accuracy declined in the second half of the post-remediation window.")

    return {
        "evidence_status": "sufficient",
        "observational": True,
        "window_days": EFFECTIVENESS_WINDOW_DAYS,
        "pre_window_days": pi.WINDOW_DAYS,
        "post_window_days": EFFECTIVENESS_WINDOW_DAYS,
        "pre_attempts": len(pre),
        "post_attempts": len(post),
        "pre_accuracy": pre_acc,
        "post_accuracy": post_acc,
        "delta_accuracy_pct": delta,
        "pre_avg_recall_ms": pre_ms,
        "post_avg_recall_ms": post_ms,
        "post_regression_detected": post_regression_detected,
        "outcome": outcome,
        "limitations": limitations,
        "note": "Observed correlation over 7 days; not a controlled causal study.",
    }


def build_adaptive_insights(
    progresses: Iterable[Dict[str, Any]],
    events: Iterable[Dict[str, Any]],
    words: Dict[str, Dict[str, Any]],
    now: datetime,
    *,
    remediation_started_at: Optional[datetime] = None,
    minutes: int = 10,
) -> Dict[str, Any]:
    """Assemble the complete Adaptive Vocabulary Intelligence payload for one learner."""
    now_aware = _aware(now) or datetime.now(timezone.utc)
    prog_list = [p for p in progresses if isinstance(p, dict)]
    ev_list = [e for e in events if isinstance(e, dict)]
    p_by_word = {p["word_id"]: p for p in prog_list if isinstance(p.get("word_id"), str)}

    error_report = classify_learner_events(ev_list, p_by_word, now=now_aware)
    confusion_pairs = detect_confusion_pairs(ev_list, words, now=now_aware)
    weakness_model = build_weakness_model(prog_list, ev_list, words, now_aware)
    recommendations = prioritise_adaptive_practice(
        prog_list,
        ev_list,
        words,
        now_aware,
        confusion_pairs=confusion_pairs,
        weakness_model=weakness_model,
        minutes=minutes,
    )
    effectiveness = measure_remediation_effectiveness(ev_list, remediation_started_at, now=now_aware)

    return {
        "fsrs_authoritative": True,
        "error_summary": {
            "total_attempts": error_report["total_attempts"],
            "skipped_invalid_attempts": error_report["skipped_invalid_attempts"],
            "skipped_undated_attempts": error_report["skipped_undated_attempts"],
            "skipped_future_attempts": error_report["skipped_future_attempts"],
            "category_counts": error_report["category_counts"],
            "response_time": error_report["response_time"],
        },
        "confusion_pairs": confusion_pairs,
        "weakness_model": weakness_model,
        "recommendations": recommendations,
        "effectiveness": effectiveness,
    }


def build_word_adaptive_context(
    word_id: str,
    word_doc: Dict[str, Any],
    progress: Optional[Dict[str, Any]],
    events: Iterable[Dict[str, Any]],
    words: Dict[str, Dict[str, Any]],
    now: datetime,
) -> Dict[str, Any]:
    """Build unified, FSRS-authoritative adaptive context for one word detail view.

    Strictly reuses `detect_confusion_pairs` and `build_weakness_model` as the
    single source of truth. Never modifies FSRS state or fabricates weakness
    when evidence is insufficient.
    """
    now_aware = _aware(now) or datetime.now(timezone.utc)
    prog_dict = progress if isinstance(progress, dict) else None
    word_map = dict(words) if isinstance(words, dict) else {}
    if isinstance(word_id, str) and word_id and isinstance(word_doc, dict):
        word_map.setdefault(word_id, word_doc)

    # Filter events to this word (plus any confusion pairs referencing it)
    ev_list = [e for e in events if isinstance(e, dict)]
    word_events = [
        e for e in ev_list
        if _safe_props(e).get("word_id") == word_id or _safe_props(e).get("confused_with") == word_id
    ]
    prog_list = [prog_dict] if prog_dict else []

    due = _aware(prog_dict.get("next_review_at")) if prog_dict else None
    is_due = bool(due and due <= now_aware)
    is_overdue = bool(due and now_aware - due >= sr.OVERDUE_AFTER)
    review_status = {
        "status": (prog_dict or {}).get("status") or "NEW",
        "is_due": is_due,
        "is_overdue": is_overdue,
        "next_review_at": due.isoformat() if due else None,
        "srs_stability": (prog_dict or {}).get("srs_stability"),
    }

    confusion_pairs = detect_confusion_pairs(word_events, word_map, now=now_aware)
    model = build_weakness_model(prog_list, word_events, word_map, now_aware)
    weak_entry = next((w for w in model["weak_words"] if w["word_id"] == word_id), None)
    word_attempts = sum(
        1
        for e in _dedupe_safe(word_events)
        if _safe_props(e).get("word_id") == word_id
        and _parse_correct(_safe_props(e).get("correct")) is not None
        and (ts := _aware(e.get("created_at"))) is not None
        and (now_aware - timedelta(days=pi.WINDOW_DAYS)) <= ts <= now_aware
    )
    evidence_level = _evidence_level(word_attempts, MIN_MODE_ATTEMPTS)

    recommended_action: Optional[Dict[str, Any]] = None
    if is_due:
        recommended_action = {
            "kind": "review",
            "category": "scheduled_review",
            "title": "Complete scheduled FSRS review",
            "reason": "This word is due for review according to your FSRS-6 schedule.",
            "mode": "mixed_adaptive",
            "href": f"/session?source=list&ref={word_id}&mode=mixed_adaptive",
        }
    elif confusion_pairs:
        top = confusion_pairs[0]
        recommended_action = {
            "kind": "confusion_remediation",
            "category": "supplementary_practice",
            "title": f"Distinguish “{top['word_a']}” vs “{top['word_b']}”",
            "reason": top["reason"],
            "mode": top["mode"],
            "href": top["href"],
        }
    elif weak_entry:
        recommended_action = {
            "kind": "weak_word_remediation",
            "category": "supplementary_practice",
            "title": "Reinforce this word",
            "reason": "; ".join(weak_entry["reasons"]) or "Recent practice shows repeated mistakes.",
            "mode": "mixed_adaptive",
            "href": f"/session?source=list&ref={word_id}&mode=mixed_adaptive",
        }

    return {
        "fsrs_authoritative": True,
        "word_id": word_id,
        "review_status": review_status,
        "is_weak": weak_entry is not None,
        "weakness_reasons": weak_entry["reasons"] if weak_entry else [],
        "evidence_level": evidence_level,
        "attempts_in_window": word_attempts,
        "insufficient_data": evidence_level == "insufficient",
        "confusion_pairs": confusion_pairs,
        "recommended_action": recommended_action,
    }
