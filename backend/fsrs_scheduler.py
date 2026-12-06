"""FSRS-6 spaced-repetition scheduler (pure Python, no dependencies, no AI).

A faithful port of the scheduler in py-fsrs v6.3.4
(https://github.com/open-spaced-repetition/py-fsrs, tag v6.3.4,
fsrs/scheduler.py), MIT License, Copyright (c) 2022 Open Spaced Repetition.
The formulas, constants, default parameters (the 21 published FSRS-6 weights),
state machine and fuzz ranges are copied from that file; only the code shape
differs. The module is not called fsrs.py so it never shadows the official
package. tests/test_fsrs.py checks this port against the reference values in
py-fsrs's own test suite and, in CI, against the installed fsrs==6.3.4 package.

One deliberate difference: py-fsrs draws interval fuzz from random.random().
Vocabist needs the same answer to give the same schedule on every server and
on retries, so fuzz here comes from a SHA-256 of a caller-supplied key (for
example "user_id:word_id:review time"). The fuzz *range* is the reference one;
only the source of the uniform number in [0, 1) differs. With
enable_fuzzing=False the output is identical to py-fsrs.
"""
from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from enum import IntEnum
from typing import Optional, Sequence

FSRS_VERSION = "FSRS-6 (py-fsrs v6.3.4 port)"

FSRS_DEFAULT_DECAY = 0.1542
DEFAULT_PARAMETERS = (
    0.212, 1.2931, 2.3065, 8.2956, 6.4133, 0.8334, 3.0194, 0.001, 1.8722, 0.1666,
    0.796, 1.4835, 0.0614, 0.2629, 1.6483, 0.6014, 1.8729, 0.5425, 0.0912, 0.0658,
    FSRS_DEFAULT_DECAY,
)

STABILITY_MIN = 0.001
INITIAL_STABILITY_MAX = 100.0
LOWER_BOUNDS_PARAMETERS = (
    STABILITY_MIN, STABILITY_MIN, STABILITY_MIN, STABILITY_MIN, 1.0, 0.001, 0.001, 0.001,
    0.0, 0.0, 0.001, 0.001, 0.001, 0.001, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.1,
)
UPPER_BOUNDS_PARAMETERS = (
    INITIAL_STABILITY_MAX, INITIAL_STABILITY_MAX, INITIAL_STABILITY_MAX, INITIAL_STABILITY_MAX,
    10.0, 4.0, 4.0, 0.75, 4.5, 0.8, 3.5, 5.0, 0.25, 0.9, 4.0, 1.0, 6.0, 2.0, 2.0, 0.8, 0.8,
)

MIN_DIFFICULTY = 1.0
MAX_DIFFICULTY = 10.0

FUZZ_RANGES = (
    (2.5, 7.0, 0.15),
    (7.0, 20.0, 0.1),
    (20.0, math.inf, 0.05),
)


class Rating(IntEnum):
    Again = 1
    Hard = 2
    Good = 3
    Easy = 4


class State(IntEnum):
    Learning = 1
    Review = 2
    Relearning = 3


@dataclass(frozen=True)
class Card:
    """Memory state of one item. `step` is None in the Review state."""
    state: State = State.Learning
    step: Optional[int] = 0
    stability: Optional[float] = None
    difficulty: Optional[float] = None
    due: Optional[datetime] = None
    last_review: Optional[datetime] = None


def _utc(dt: datetime) -> datetime:
    if dt.tzinfo is None or dt.utcoffset() != timedelta(0):
        raise ValueError("datetime must be timezone-aware and set to UTC")
    return dt.astimezone(timezone.utc)


def deterministic_unit(key: str) -> float:
    """A reproducible number in [0, 1) derived from `key`."""
    digest = hashlib.sha256(key.encode("utf-8")).digest()
    return int.from_bytes(digest[:8], "big") / 2 ** 64


class Scheduler:
    def __init__(
        self,
        parameters: Sequence[float] = DEFAULT_PARAMETERS,
        desired_retention: float = 0.9,
        learning_steps: Sequence[timedelta] = (timedelta(minutes=1), timedelta(minutes=10)),
        relearning_steps: Sequence[timedelta] = (timedelta(minutes=10),),
        maximum_interval: int = 36500,
        enable_fuzzing: bool = True,
    ) -> None:
        if len(parameters) != len(LOWER_BOUNDS_PARAMETERS):
            raise ValueError(f"Expected {len(LOWER_BOUNDS_PARAMETERS)} parameters, got {len(parameters)}.")
        bad = [
            f"parameters[{i}] = {p} is out of bounds: ({lo}, {hi})"
            for i, (p, lo, hi) in enumerate(zip(parameters, LOWER_BOUNDS_PARAMETERS, UPPER_BOUNDS_PARAMETERS))
            if not lo <= p <= hi
        ]
        if bad:
            raise ValueError("One or more parameters are out of bounds:\n" + "\n".join(bad))
        if not 0 < desired_retention < 1:
            raise ValueError("desired_retention must be between 0 and 1")
        self.parameters = tuple(float(p) for p in parameters)
        self.desired_retention = float(desired_retention)
        self.learning_steps = tuple(learning_steps)
        self.relearning_steps = tuple(relearning_steps)
        self.maximum_interval = int(maximum_interval)
        self.enable_fuzzing = bool(enable_fuzzing)
        self._DECAY = -self.parameters[20]
        self._FACTOR = 0.9 ** (1 / self._DECAY) - 1

    # ------------------------------------------------------------ public API
    def retrievability(self, card: Card, now: datetime) -> float:
        """Predicted probability of recall at `now` (0 for a never-reviewed card)."""
        if card.last_review is None or card.stability is None:
            return 0.0
        elapsed_days = max(0, (_utc(now) - card.last_review).days)
        return (1 + self._FACTOR * elapsed_days / card.stability) ** self._DECAY

    def review_card(self, card: Card, rating: Rating, review_datetime: datetime,
                    fuzz_key: Optional[str] = None) -> Card:
        rating = Rating(rating)
        now = _utc(review_datetime)
        p = self.parameters
        days_since = (now - card.last_review).days if card.last_review else None
        state, step = card.state, card.step
        s, d = card.stability, card.difficulty

        if state == State.Learning:
            if step is None:
                step = 0
            if s is None or d is None:
                s = self._initial_stability(rating)
                d = self._clamp_difficulty(self._initial_difficulty(rating))
            elif days_since is not None and days_since < 1:
                s = self._short_term_stability(s, rating)
                d = self._next_difficulty(d, rating)
            else:
                s = self._next_stability(d, s, self.retrievability(card, now), rating)
                d = self._next_difficulty(d, rating)
            state, step, interval = self._steps_transition(State.Learning, self.learning_steps, step, rating, s)

        elif state == State.Review:
            if s is None or d is None:
                raise ValueError("Review-state card needs stability and difficulty")
            if days_since is not None and days_since < 1:
                s = self._short_term_stability(s, rating)
            else:
                s = self._next_stability(d, s, self.retrievability(card, now), rating)
            d = self._next_difficulty(d, rating)
            if rating == Rating.Again and self.relearning_steps:
                state, step, interval = State.Relearning, 0, self.relearning_steps[0]
            else:
                interval = timedelta(days=self._next_interval(s))

        elif state == State.Relearning:
            if s is None or d is None or step is None:
                raise ValueError("Relearning-state card needs stability, difficulty and step")
            if days_since is not None and days_since < 1:
                s = self._short_term_stability(s, rating)
            else:
                s = self._next_stability(d, s, self.retrievability(card, now), rating)
            d = self._next_difficulty(d, rating)
            state, step, interval = self._steps_transition(State.Relearning, self.relearning_steps, step, rating, s)
        else:
            raise ValueError(f"Unknown card state: {state}")

        if self.enable_fuzzing and state == State.Review:
            interval = self._fuzzed_interval(interval, fuzz_key if fuzz_key is not None else now.isoformat())

        return replace(card, state=state, step=step, stability=s, difficulty=d,
                       due=now + interval, last_review=now)

    def next_interval_days(self, stability: float) -> int:
        return self._next_interval(stability)

    # --------------------------------------------------------- state machine
    def _steps_transition(self, cur, steps, step, rating, s):
        """Shared Learning / Relearning step logic (identical in the reference)."""
        if len(steps) == 0 or (step >= len(steps) and rating in (Rating.Hard, Rating.Good, Rating.Easy)):
            return State.Review, None, timedelta(days=self._next_interval(s))
        if rating == Rating.Again:
            return cur, 0, steps[0]
        if rating == Rating.Hard:
            if step == 0 and len(steps) == 1:
                return cur, step, steps[0] * 1.5
            if step == 0 and len(steps) >= 2:
                return cur, step, (steps[0] + steps[1]) / 2.0
            return cur, step, steps[step]
        if rating == Rating.Good:
            if step + 1 == len(steps):
                return State.Review, None, timedelta(days=self._next_interval(s))
            return cur, step + 1, steps[step + 1]
        return State.Review, None, timedelta(days=self._next_interval(s))  # Easy

    # -------------------------------------------------------------- formulas
    def _clamp_difficulty(self, d: float) -> float:
        return min(max(d, MIN_DIFFICULTY), MAX_DIFFICULTY)

    def _clamp_stability(self, s: float) -> float:
        return max(s, STABILITY_MIN)

    def _initial_stability(self, rating: Rating) -> float:
        return self._clamp_stability(self.parameters[rating - 1])

    def _initial_difficulty(self, rating: Rating) -> float:
        return self.parameters[4] - (math.e ** (self.parameters[5] * (rating - 1))) + 1

    def _next_interval(self, stability: float) -> int:
        ivl = (stability / self._FACTOR) * ((self.desired_retention ** (1 / self._DECAY)) - 1)
        ivl = round(ivl)
        return min(max(ivl, 1), self.maximum_interval)

    def _short_term_stability(self, stability: float, rating: Rating) -> float:
        p = self.parameters
        inc = (math.e ** (p[17] * (rating - 3 + p[18]))) * (stability ** -p[19])
        if rating in (Rating.Hard, Rating.Good, Rating.Easy):
            inc = max(inc, 1.0)
        return self._clamp_stability(stability * inc)

    def _next_difficulty(self, difficulty: float, rating: Rating) -> float:
        p = self.parameters
        arg_1 = self._initial_difficulty(Rating.Easy)
        delta = -(p[6] * (rating - 3))
        arg_2 = difficulty + (10.0 - difficulty) * delta / 9.0
        return self._clamp_difficulty(p[7] * arg_1 + (1 - p[7]) * arg_2)

    def _next_stability(self, difficulty, stability, retrievability, rating) -> float:
        if rating == Rating.Again:
            s = self._next_forget_stability(difficulty, stability, retrievability)
        else:
            s = self._next_recall_stability(difficulty, stability, retrievability, rating)
        return self._clamp_stability(s)

    def _next_forget_stability(self, difficulty, stability, retrievability) -> float:
        p = self.parameters
        long_term = (p[11] * (difficulty ** -p[12]) * (((stability + 1) ** p[13]) - 1)
                     * (math.e ** ((1 - retrievability) * p[14])))
        short_term = stability / (math.e ** (p[17] * p[18]))
        return min(long_term, short_term)

    def _next_recall_stability(self, difficulty, stability, retrievability, rating) -> float:
        p = self.parameters
        hard_penalty = p[15] if rating == Rating.Hard else 1
        easy_bonus = p[16] if rating == Rating.Easy else 1
        return stability * (1 + (math.e ** p[8]) * (11 - difficulty) * (stability ** -p[9])
                            * ((math.e ** ((1 - retrievability) * p[10])) - 1)
                            * hard_penalty * easy_bonus)

    def fuzz_range(self, interval_days: int) -> tuple[int, int]:
        delta = 1.0
        for start, end, factor in FUZZ_RANGES:
            delta += factor * max(min(float(interval_days), end) - start, 0.0)
        min_ivl = max(2, round(interval_days - delta))
        max_ivl = min(round(interval_days + delta), self.maximum_interval)
        return min(min_ivl, max_ivl), max_ivl

    def _fuzzed_interval(self, interval: timedelta, key: str) -> timedelta:
        days = interval.days
        if days < 2.5:
            return interval
        lo, hi = self.fuzz_range(days)
        fuzzed = deterministic_unit(key) * (hi - lo + 1) + lo
        return timedelta(days=min(math.floor(fuzzed), self.maximum_interval))


# ------------------------------------------------------------------ Vocabist
DEFAULT_MAX_INTERVAL_DAYS = 1825   # five years: vocabulary still surfaces occasionally


def _bounded_env_float(name: str, default: float, lo: float, hi: float) -> float:
    import os
    try:
        v = float(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default
    return min(max(v, lo), hi)


def vocab_scheduler(enable_fuzzing: bool = True) -> Scheduler:
    """The scheduler Vocabist uses for words.

    learning_steps=() means a new word gets a day-based interval from its first
    rating (the sessions themselves already repeat a new word within the day);
    a lapse goes to a single 10-minute relearning step, as in the reference.
    """
    import os
    retention = _bounded_env_float("FSRS_DESIRED_RETENTION", 0.9, 0.80, 0.97)
    try:
        max_ivl = int(os.environ.get("FSRS_MAX_INTERVAL_DAYS", DEFAULT_MAX_INTERVAL_DAYS))
    except (TypeError, ValueError):
        max_ivl = DEFAULT_MAX_INTERVAL_DAYS
    max_ivl = min(max(max_ivl, 30), 36500)
    return Scheduler(desired_retention=retention, learning_steps=(),
                     relearning_steps=(timedelta(minutes=10),),
                     maximum_interval=max_ivl, enable_fuzzing=enable_fuzzing)
