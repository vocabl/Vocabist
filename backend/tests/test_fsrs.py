"""FSRS-6 port (backend/fsrs_scheduler.py) against the official py-fsrs v6.3.4.

backend/fsrs_scheduler.py is named so it never shadows the official `fsrs` package.
The fixed expectations are copied from py-fsrs v6.3.4 tests/test_basic.py
(test_review_card, test_repeated_correct_reviews, test_memo_state). When the
official package is installed (CI: pip install fsrs==6.3.4) the port is also
compared step by step with it over many random rating sequences.
"""
import os
import random
import sys
from datetime import datetime, timedelta, timezone

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import fsrs_scheduler as vfsrs  # noqa: E402
from fsrs_scheduler import Card, Rating, Scheduler, State, DEFAULT_PARAMETERS  # noqa: E402

T0 = datetime(2022, 11, 29, 12, 30, 0, 0, timezone.utc)
G, A = Rating.Good, Rating.Again
TEST_RATINGS_1 = (G, G, G, G, G, G, A, A, G, G, G, G, G)


def _ref_module():
    """The official py-fsrs package, if installed."""
    try:
        import fsrs as ref  # type: ignore
    except ImportError:
        return None
    return ref if hasattr(ref, "Scheduler") else None


def test_published_fsrs6_default_parameters():
    assert len(DEFAULT_PARAMETERS) == 21          # FSRS-5 has 19; FSRS-6 adds w19, w20
    assert DEFAULT_PARAMETERS[:4] == (0.212, 1.2931, 2.3065, 8.2956)
    assert DEFAULT_PARAMETERS[19:] == (0.0658, 0.1542)
    s = Scheduler()
    assert s._DECAY == -0.1542                    # FSRS-6 trainable decay (FSRS-5 fixed -0.5)
    assert s._FACTOR == pytest.approx(0.9 ** (1 / -0.1542) - 1)


def test_reference_interval_history():
    s = Scheduler(enable_fuzzing=False)
    card, t, hist = Card(), T0, []
    for r in TEST_RATINGS_1:
        card = s.review_card(card, r, t)
        hist.append((card.due - card.last_review).days)
        t = card.due
    assert hist == [0, 2, 11, 46, 163, 498, 0, 0, 2, 4, 7, 12, 21]


def test_reference_repeated_easy_difficulty_floor():
    s = Scheduler(enable_fuzzing=False)
    card = Card()
    for i in range(10):
        card = s.review_card(card, Rating.Easy, datetime(2022, 11, 29, 12, 30, 0, i, timezone.utc))
    assert card.difficulty == 1.0


def test_reference_memo_state():
    s = Scheduler()
    card, t = Card(), T0
    for r, ivl in zip((A, G, G, G, G, G), (0, 0, 1, 3, 8, 21)):
        t += timedelta(days=ivl)
        card = s.review_card(card, r, t)
    assert card.stability == pytest.approx(53.62691, abs=1e-4)
    assert card.difficulty == pytest.approx(6.3574867, abs=1e-4)


def test_learning_steps_like_reference():
    s = Scheduler(enable_fuzzing=False)
    c = s.review_card(Card(), G, T0)
    assert c.state == State.Learning and c.step == 1
    assert (c.due - T0) == timedelta(minutes=10)
    c2 = s.review_card(Card(), Rating.Hard, T0)
    assert c2.step == 0 and (c2.due - T0) == timedelta(minutes=5.5)
    c3 = s.review_card(Card(), Rating.Easy, T0)
    assert c3.state == State.Review and c3.step is None


def test_lapse_goes_to_relearning_then_review():
    s = Scheduler(enable_fuzzing=False)
    c = s.review_card(Card(), Rating.Easy, T0)
    c = s.review_card(c, A, c.due)
    assert c.state == State.Relearning and c.step == 0
    assert (c.due - c.last_review) == timedelta(minutes=10)
    c = s.review_card(c, G, c.due)
    assert c.state == State.Review


def test_retrievability_bounds():
    s = Scheduler()
    assert s.retrievability(Card(), T0) == 0.0
    c = s.review_card(Card(), Rating.Easy, T0)
    assert s.retrievability(c, T0) == pytest.approx(1.0)
    r10 = s.retrievability(c, T0 + timedelta(days=10))
    r100 = s.retrievability(c, T0 + timedelta(days=100))
    assert 0 < r100 < r10 < 1
    # at exactly one stability's worth of days, R equals 90 % by definition
    c2 = Card(state=State.Review, step=None, stability=30.0, difficulty=5.0, due=T0, last_review=T0)
    assert s.retrievability(c2, T0 + timedelta(days=30)) == pytest.approx(0.9, abs=1e-9)


def test_parameter_validation():
    with pytest.raises(ValueError):
        Scheduler(parameters=DEFAULT_PARAMETERS[:19])   # FSRS-5 length rejected
    bad = list(DEFAULT_PARAMETERS)
    bad[20] = 5.0
    with pytest.raises(ValueError):
        Scheduler(parameters=bad)
    with pytest.raises(ValueError):
        Scheduler().review_card(Card(), G, datetime(2024, 1, 1))  # naive datetime


def test_fuzz_is_deterministic_and_in_reference_range():
    s = Scheduler()
    base = Card(state=State.Review, step=None, stability=40.0, difficulty=5.0,
                due=T0, last_review=T0 - timedelta(days=40))
    a = s.review_card(base, G, T0, fuzz_key="user_1:w:1")
    b = s.review_card(base, G, T0, fuzz_key="user_1:w:1")
    assert a == b
    plain = Scheduler(enable_fuzzing=False).review_card(base, G, T0)
    ivl = (plain.due - T0).days
    lo, hi = s.fuzz_range(ivl)
    seen = set()
    for i in range(300):
        d = (s.review_card(base, G, T0, fuzz_key=f"k{i}").due - T0).days
        assert lo <= d <= hi
        seen.add(d)
    assert len(seen) > 1                      # keys actually spread due dates


def test_vocab_scheduler_config(monkeypatch):
    monkeypatch.delenv("FSRS_DESIRED_RETENTION", raising=False)
    s = vfsrs.vocab_scheduler()
    assert s.desired_retention == 0.9 and s.learning_steps == ()
    assert s.relearning_steps == (timedelta(minutes=10),)
    assert s.maximum_interval == vfsrs.DEFAULT_MAX_INTERVAL_DAYS
    monkeypatch.setenv("FSRS_DESIRED_RETENTION", "0.5")
    assert vfsrs.vocab_scheduler().desired_retention == 0.80
    monkeypatch.setenv("FSRS_DESIRED_RETENTION", "nonsense")
    assert vfsrs.vocab_scheduler().desired_retention == 0.9
    # no learning steps: a first Good gives a day-based interval, never "due now"
    c = vfsrs.vocab_scheduler(enable_fuzzing=False).review_card(Card(), G, T0)
    assert c.state == State.Review and (c.due - T0).days >= 1


def _random_sequences(n, seed=1234):
    rng = random.Random(seed)
    for _ in range(n):
        t, seq = T0, []
        for _ in range(rng.randint(1, 25)):
            seq.append((Rating(rng.randint(1, 4)), rng.choice([0, 0, 1, 2, 5, 13, 40, 200])))
        yield seq


CONFIGS = [
    dict(),
    dict(learning_steps=(), relearning_steps=(timedelta(minutes=10),), maximum_interval=1825),
    dict(desired_retention=0.85, learning_steps=(timedelta(minutes=1),), relearning_steps=()),
]


@pytest.mark.parametrize("cfg", CONFIGS)
def test_matches_official_package(cfg):
    ref = _ref_module()
    if ref is None:
        if os.environ.get("FSRS_REFERENCE_REQUIRED") == "1":
            pytest.fail("FSRS_REFERENCE_REQUIRED=1 but the official fsrs package is not importable")
        pytest.skip("official fsrs package not installed (CI installs fsrs==6.3.4)")
    rs = ref.Scheduler(enable_fuzzing=False, **cfg)
    ms = Scheduler(enable_fuzzing=False, **cfg)
    for seq in _random_sequences(300):
        rc, mc, t = ref.Card(card_id=1), Card(), T0
        for rating, gap in seq:
            t = t + timedelta(days=gap, minutes=7)
            rc, _ = rs.review_card(rc, ref.Rating(int(rating)), review_datetime=t)
            mc = ms.review_card(mc, rating, t)
            assert int(rc.state) == int(mc.state) and rc.step == mc.step
            assert rc.stability == pytest.approx(mc.stability, rel=1e-12)
            assert rc.difficulty == pytest.approx(mc.difficulty, rel=1e-12)
            assert rc.due == mc.due
            assert rs.get_card_retrievability(rc, t + timedelta(days=gap)) == pytest.approx(
                ms.retrievability(mc, t + timedelta(days=gap)), rel=1e-12)
