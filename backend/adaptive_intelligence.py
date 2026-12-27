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


def _aware(v: Any) -> Optional[datetime]:
    if v is None:
        return None
    if isinstance(v, str):
        try:
            v = datetime.fromisoformat(v.replace("Z", "+00:00"))
        except ValueError:
            return None
    if not isinstance(v, datetime):
        return None
    return v if v.tzinfo else v.replace(tzinfo=timezone.utc)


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
    if response_ms is None:
        return {"status": "timing_missing", "is_slow": False, "threshold_ms": slow_threshold_ms(mode), "response_ms": None}
    try:
        ms = int(response_ms)
    except (TypeError, ValueError):
        return {"status": "timing_missing", "is_slow": False, "threshold_ms": slow_threshold_ms(mode), "response_ms": None}
    if ms < 0:
        return {"status": "timing_missing", "is_slow": False, "threshold_ms": slow_threshold_ms(mode), "response_ms": None}
    threshold = slow_threshold_ms(mode)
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
    m = str(mode or question_type or "").lower()
    cats: List[str] = []
    timing = analyze_response_time(response_ms, m, correct)

    if correct:
        if timing["is_slow"]:
            cats.append("slow_uncertain_response")
        return cats

    if confused_with:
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

    tail = list(recent_results or [])[-3:]
    if tail.count(0) >= REPEATED_MISTAKE_MIN:
        cats.append("repeated_mistake")

    return cats


def classify_learner_events(
    events: Iterable[Dict[str, Any]],
    progress_by_word: Optional[Dict[str, Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Classify deduplicated answer_submitted events into structured error diagnostics."""
    p_map = progress_by_word or {}
    deduped = pi.dedupe_answers(events)
    category_counts: Counter[str] = Counter()
    classified: List[Dict[str, Any]] = []
    slow_correct = 0
    slow_incorrect = 0
    timing_missing = 0

    for ev in deduped:
        props = ev.get("props") or {}
        wid = props.get("word_id")
        if not wid:
            continue
        correct = bool(props.get("correct"))
        mode = props.get("mode")
        confused_with = props.get("confused_with")
        response_ms = props.get("response_ms")
        prog = p_map.get(wid) or {}
        timing = analyze_response_time(response_ms, mode, correct)
        if timing["status"] == "timing_missing":
            timing_missing += 1
        elif timing["status"] == "slow_correct_hesitation":
            slow_correct += 1
        elif timing["status"] == "slow_incorrect":
            slow_incorrect += 1

        cats = classify_error_categories(
            correct=correct,
            mode=mode,
            confused_with=confused_with,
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
                "confused_with": confused_with,
                "response_ms": timing["response_ms"],
                "timing_status": timing["status"],
                "created_at": ev.get("created_at"),
                "fsrs_status": prog.get("status"),
            })

    return {
        "total_attempts": len(deduped),
        "error_events": classified,
        "category_counts": dict(category_counts),
        "response_time": {
            "threshold_base_ms": sr.SLOW_ANSWER_MS,
            "slow_correct_hesitations": slow_correct,
            "slow_incorrect": slow_incorrect,
            "timing_missing": timing_missing,
        },
    }


def detect_confusion_pairs(
    events: Iterable[Dict[str, Any]],
    words: Dict[str, Dict[str, Any]],
    *,
    min_occurrences: int = CONFUSION_MIN_OCCURRENCES,
) -> List[Dict[str, Any]]:
    """Detect repeated confusion pairs from actual substitution history.

    Requires at least `min_occurrences` (default 2) wrong answers selecting the
    confused word. Never infers a confusion pair from a single isolated mistake.
    """
    deduped = pi.dedupe_answers(events)
    buckets: Dict[Tuple[str, str], List[Dict[str, Any]]] = defaultdict(list)

    for ev in deduped:
        props = ev.get("props") or {}
        a, b = props.get("word_id"), props.get("confused_with")
        if not a or not b or a == b:
            continue
        if a not in words or b not in words:
            continue
        key = tuple(sorted((str(a), str(b))))
        buckets[key].append(ev)

    pairs: List[Dict[str, Any]] = []
    for (a, b), rows in buckets.items():
        wrong_rows = [r for r in rows if not bool((r.get("props") or {}).get("correct"))]
        if len(wrong_rows) < min_occurrences:
            continue
        modes = sorted({str((r.get("props") or {}).get("mode") or "unknown") for r in wrong_rows})
        # Check if recent half improved vs earlier half (requires at least 2 later attempts)
        sorted_all = sorted(rows, key=lambda r: _aware(r.get("created_at")) or datetime.min.replace(tzinfo=timezone.utc))
        mid = len(sorted_all) // 2
        improving: Optional[bool] = None
        if len(sorted_all) >= 4 and mid > 0:
            early_err = sum(1 for r in sorted_all[:mid] if not bool((r.get("props") or {}).get("correct"))) / len(sorted_all[:mid])
            late_err = sum(1 for r in sorted_all[mid:] if not bool((r.get("props") or {}).get("correct"))) / len(sorted_all[mid:])
            improving = late_err < early_err

        # Reuse Word DNA / relations to indicate verified relationship without inventing one
        rel_a = (words[a].get("relations") or {}) if isinstance(words[a].get("relations"), dict) else {}
        conf_a = {str(x.get("ref") or x.get("headword") or x).lower() for x in (rel_a.get("confusing_words") or []) if x}
        hw_b = str(words[b].get("headword") or "").lower()
        verified_relation = (b.lower() in conf_a) or (hw_b in conf_a)

        last_seen = sorted_all[-1].get("created_at") if sorted_all else None
        pairs.append({
            "word_a_id": a,
            "word_b_id": b,
            "word_a": words[a].get("headword") or a,
            "word_b": words[b].get("headword") or b,
            "frequency": len(wrong_rows),
            "total_interactions": len(rows),
            "modes": modes,
            "cross_mode": len(modes) >= 2,
            "improving": improving,
            "verified_relation": verified_relation,
            "last_confused_at": last_seen,
            "href": f"/session?source=list&ref={a},{b}&mode=multiple_choice",
            "mode": "multiple_choice",
            "reason": f"You confused “{words[a].get('headword', a)}” and “{words[b].get('headword', b)}” {len(wrong_rows)} times.",
        })

    pairs.sort(key=lambda p: (-p["frequency"], not p["cross_mode"], p["word_a"]))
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
    deduped = pi.dedupe_answers(events)
    skill_stats: Dict[str, Dict[str, int]] = {k: {"answered": 0, "correct": 0, "slow_correct": 0} for k in SKILL_KEYS}
    mode_stats: Dict[str, Dict[str, int]] = defaultdict(lambda: {"answered": 0, "correct": 0})
    recent_cutoff = now - timedelta(days=pi.WINDOW_DAYS)

    for ev in deduped:
        ts = _aware(ev.get("created_at"))
        if ts and ts < recent_cutoff:
            continue
        props = ev.get("props") or {}
        mode = str(props.get("mode") or "unknown").lower()
        correct = bool(props.get("correct"))
        sk = _skill_for_mode(mode)
        skill_stats[sk]["answered"] += 1
        mode_stats[mode]["answered"] += 1
        if correct:
            skill_stats[sk]["correct"] += 1
            mode_stats[mode]["correct"] += 1
            if analyze_response_time(props.get("response_ms"), mode, True)["is_slow"]:
                skill_stats[sk]["slow_correct"] += 1

    # Also track independent_usage from sentence_usage/context hits in progresses
    prog_list = [p for p in progresses if p.get("word_id") in words and int(p.get("times_seen") or 0) > 0]
    ctx_words = sum(1 for p in prog_list if int((p.get("skills") or {}).get("context") or 0) > 0)
    if prog_list:
        skill_stats["independent_usage"]["answered"] = len(prog_list)
        skill_stats["independent_usage"]["correct"] = ctx_words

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
        skills_out.append({
            "skill": k,
            "answered": ans,
            "correct": cor,
            "slow_correct": st["slow_correct"],
            "accuracy": acc,
            "evidence_level": level,
            "status": status,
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
        recent = list(p.get("recent_results") or [])[-3:]
        misses = recent.count(0)
        due = _aware(p.get("next_review_at"))
        is_overdue = bool(due and now - due >= sr.OVERDUE_AFTER)
        if p.get("status") != "MASTERED" and (misses >= REPEATED_MISTAKE_MIN or is_overdue):
            reasons = []
            if misses >= REPEATED_MISTAKE_MIN:
                reasons.append(f"Missed {misses} of last {len(recent)} answers")
            if is_overdue:
                reasons.append("Review is overdue")
            word_weakness.append({
                "word_id": wid,
                "headword": words[wid].get("headword") or wid,
                "status": p.get("status"),
                "recent_misses": misses,
                "is_overdue": is_overdue,
                "mastery_score": p.get("mastery_score"),
                "evidence_level": _evidence_level(int(p.get("times_seen") or 0), MIN_MODE_ATTEMPTS),
                "reasons": reasons,
            })
    word_weakness.sort(key=lambda w: (-w["recent_misses"], not w["is_overdue"], w["headword"]))

    return {
        "window_days": pi.WINDOW_DAYS,
        "general_progress": pi.vocabulary_counts(prog_list, now),
        "skills": skills_out,
        "modes": modes_out,
        "weak_words": word_weakness,
        "weakest_skills": [s for s in skills_out if s["status"] == "weak"],
        "insufficient_data": len(deduped) < MIN_SKILL_ATTEMPTS,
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

    Never modifies FSRS intervals or MASTERED promotion.
    """
    pairs = confusion_pairs if confusion_pairs is not None else detect_confusion_pairs(events, words)
    model = weakness_model if weakness_model is not None else build_weakness_model(progresses, events, words, now)
    base_recs = pr.recommendations(progresses, events, words, now, minutes=minutes)

    recs: List[Dict[str, Any]] = []
    seen_kinds: Set[str] = set()

    # 1. FSRS due / overdue always comes first (scheduling authority)
    for r in base_recs:
        if r["kind"] == "review":
            recs.append({**r, "priority_reason": "FSRS-6 scheduled review is due or overdue."})
            seen_kinds.add("review")

    # 2. Active confusion pairs (2+ repeated substitutions)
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

    # 4. Weak skill-specific remediation
    for sk in model.get("weakest_skills") or []:
        mode_map = {
            "recall": ("definition_recall", "Recall remediation", "Your meaning recall needs more practice."),
            "context": ("fill_blank", "Context remediation", "Your contextual usage needs more practice."),
            "collocations": ("collocation", "Collocation remediation", "Your collocation choices need more practice."),
            "spelling": ("spelling", "Spelling remediation", "Your spelling accuracy needs more practice."),
            "nuance": ("confusing_words", "Nuance distinction", "Distinguishing similar words needs more practice."),
            "listening": ("listening_choice", "Listening remediation", "Your listening recognition needs more practice."),
        }
        if sk["skill"] in mode_map:
            mode, title, reason = mode_map[sk["skill"]]
            target_ids = [w["word_id"] for w in weak_words[:4]] or [p["word_id"] for p in list(progresses)[:4] if p.get("word_id") in words]
            if target_ids:
                recs.append({
                    "kind": f"skill_{sk['skill']}",
                    "priority": 3,
                    "title": title,
                    "reason": f"{reason} ({sk['accuracy']}% across {sk['answered']} attempts)",
                    "word_ids": target_ids,
                    "words": [{"id": i, "headword": words[i].get("headword") or i} for i in target_ids if i in words],
                    "href": f"/session?source=list&ref={','.join(target_ids)}&mode={mode}",
                    "mode": mode,
                    "estimated_minutes": max(2, len(target_ids)),
                    "evidence": {"skill": sk["skill"], "accuracy": sk["accuracy"], "answered": sk["answered"]},
                    "priority_reason": f"Sufficient evidence shows weakness in {sk['skill']}.",
                })

    # 5. Carry over non-duplicated existing recommendations (recall_gap, context_gap, path, etc.)
    for r in base_recs:
        if r["kind"] not in seen_kinds:
            recs.append({**r, "priority_reason": "Existing evidence-based recommendation."})

    recs.sort(key=lambda r: int(r.get("priority", 99)))
    return recs


def measure_remediation_effectiveness(
    events: Iterable[Dict[str, Any]],
    remediation_started_at: Optional[datetime],
    *,
    target_word_ids: Optional[Set[str]] = None,
    min_attempts: int = MIN_REMEDIATION_ATTEMPTS,
) -> Dict[str, Any]:
    """Compare learner performance before and after remediation.

    Explicitly marks evidence_status="insufficient_data" when pre/post attempt
    counts are below `min_attempts`. Never equates correlation with proven causation.
    """
    deduped = pi.dedupe_answers(events)
    if target_word_ids:
        deduped = [e for e in deduped if (e.get("props") or {}).get("word_id") in target_word_ids]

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
    window_end = cutoff + timedelta(days=EFFECTIVENESS_WINDOW_DAYS)
    pre = [e for e in deduped if (_aware(e.get("created_at")) or cutoff) < cutoff]
    post = [e for e in deduped if cutoff <= (_aware(e.get("created_at")) or cutoff) <= window_end]

    def _stats(rows: List[Dict[str, Any]]) -> Tuple[Optional[int], Optional[int]]:
        if not rows:
            return None, None
        acc = round(100 * sum(1 for r in rows if bool((r.get("props") or {}).get("correct"))) / len(rows))
        times = [
            int((r.get("props") or {})["response_ms"])
            for r in rows
            if bool((r.get("props") or {}).get("correct")) and isinstance((r.get("props") or {}).get("response_ms"), (int, float))
        ]
        avg_ms = round(sum(times) / len(times)) if times else None
        return acc, avg_ms

    pre_acc, pre_ms = _stats(pre)
    post_acc, post_ms = _stats(post)

    if len(pre) < min_attempts or len(post) < min_attempts:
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
            "note": f"Needs at least {min_attempts} pre and {min_attempts} post attempts to assess improvement.",
        }

    delta = (post_acc or 0) - (pre_acc or 0)
    outcome = "improved" if delta >= 10 else ("declined" if delta <= -10 else "no_clear_change")
    return {
        "evidence_status": "sufficient",
        "window_days": EFFECTIVENESS_WINDOW_DAYS,
        "pre_attempts": len(pre),
        "post_attempts": len(post),
        "pre_accuracy": pre_acc,
        "post_accuracy": post_acc,
        "delta_accuracy_pct": delta,
        "pre_avg_recall_ms": pre_ms,
        "post_avg_recall_ms": post_ms,
        "outcome": outcome,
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
    prog_list = list(progresses)
    ev_list = list(events)
    p_by_word = {p["word_id"]: p for p in prog_list if p.get("word_id")}

    error_report = classify_learner_events(ev_list, p_by_word)
    confusion_pairs = detect_confusion_pairs(ev_list, words)
    weakness_model = build_weakness_model(prog_list, ev_list, words, now)
    recommendations = prioritise_adaptive_practice(
        prog_list,
        ev_list,
        words,
        now,
        confusion_pairs=confusion_pairs,
        weakness_model=weakness_model,
        minutes=minutes,
    )
    effectiveness = measure_remediation_effectiveness(ev_list, remediation_started_at)

    return {
        "fsrs_authoritative": True,
        "error_summary": {
            "total_attempts": error_report["total_attempts"],
            "category_counts": error_report["category_counts"],
            "response_time": error_report["response_time"],
        },
        "confusion_pairs": confusion_pairs,
        "weakness_model": weakness_model,
        "recommendations": recommendations,
        "effectiveness": effectiveness,
    }
