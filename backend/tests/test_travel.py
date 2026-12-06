"""Travel and time-zone changes: learning day, new-word allowance, plans and streaks.

Policy (daily_plan.effective_learning_day / new_words_started):
  * Today's learning day = the later of the clock's date and the latest recorded learning
    day. Learning days never move backwards.
  * A new word counts on the learning day stamped on its first answer; the stamp never
    changes.
Pure: runs under pytest and with `python3 tests/test_travel.py`.
"""
import os
import sys
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import daily_plan as dp  # noqa: E402
import preferences as pf  # noqa: E402

UTC = timezone.utc
NY, LDN, BER = ZoneInfo("America/New_York"), ZoneInfo("Europe/London"), ZoneInfo("Europe/Berlin")
KOL, LA, SYD = ZoneInfo("Asia/Kolkata"), ZoneInfo("America/Los_Angeles"), ZoneInfo("Australia/Sydney")
LIMIT = 8


def first_answer(wid, at, day):
    """A stamped first answer on a new word (what the server records)."""
    return {"created_at": at, "props": {"word_id": wid, "correct": True, "attempt_id": f"a-{wid}",
                                        "new_word": True, "local_date": day.isoformat()}}


def session(tz, at, events, plans=()):
    """What the server computes for a request at `at` with clock `tz`."""
    day = dp.effective_learning_day(dp.local_day(at, tz), dp.recorded_learning_days(events, plans))
    used = dp.new_words_started(day, events, [], tz)
    return day, max(0, LIMIT - used)


def learn(n, tz, at, events, prefix):
    day, left = session(tz, at, events)
    taken = min(n, left)
    events += [first_answer(f"{prefix}{i}", at, day) for i in range(taken)]
    return day, taken


# ---------------------------------------------------------------- the nine journeys


def test_new_york_to_london_east_across_midnight():
    ev = []
    d1, n1 = learn(8, NY, datetime(2026, 12, 6, 3, 0, tzinfo=UTC), ev, "ny")      # 22:00 Dec 5 in New York
    assert (d1, n1) == (date(2026, 12, 5), 8)
    d2, left = session(LDN, datetime(2026, 12, 6, 9, 0, tzinfo=UTC), ev)          # 09:00 Dec 6 in London
    assert (d2, left) == (date(2026, 12, 6), 8)                                    # a new learning day
    assert dp.distinct_words_by_day(ev, LDN) == {date(2026, 12, 5): 8}            # yesterday's work stays put


def test_london_to_new_york_west_across_midnight_cannot_reopen_a_day():
    ev = []
    d1, n1 = learn(8, LDN, datetime(2026, 12, 7, 1, 0, tzinfo=UTC), ev, "ldn")    # 01:00 Dec 7 in London
    assert (d1, n1) == (date(2026, 12, 7), 8)
    # Lands in New York: 21:00 on Dec 6 there. The learning day stays Dec 7, allowance spent.
    d2, left = session(NY, datetime(2026, 12, 7, 2, 0, tzinfo=UTC), ev)
    assert (d2, left) == (date(2026, 12, 7), 0)
    # New York reaches Dec 7: still the same learning day, nothing new granted.
    assert session(NY, datetime(2026, 12, 7, 15, 0, tzinfo=UTC), ev) == (date(2026, 12, 7), 0)
    # New York reaches Dec 8: next learning day, full allowance.
    assert session(NY, datetime(2026, 12, 8, 6, 0, tzinfo=UTC), ev) == (date(2026, 12, 8), 8)


def test_berlin_to_kolkata():
    ev = []
    learn(5, BER, datetime(2026, 12, 6, 18, 0, tzinfo=UTC), ev, "b")              # 19:00 Dec 6 Berlin
    # 19:30 UTC = 01:00 Dec 7 in Kolkata: a new day; the 5 words stay on Dec 6.
    assert session(KOL, datetime(2026, 12, 6, 19, 30, tzinfo=UTC), ev) == (date(2026, 12, 7), 8)
    # Same flight, landing before Kolkata midnight: same day, the 5 words still count.
    assert session(KOL, datetime(2026, 12, 6, 18, 0, tzinfo=UTC), ev) == (date(2026, 12, 6), 3)


def test_kolkata_to_los_angeles_west():
    ev = []
    learn(8, KOL, datetime(2026, 12, 7, 3, 30, tzinfo=UTC), ev, "k")              # 09:00 Dec 7 Kolkata
    # 19:30 Dec 6 in Los Angeles at that moment: the day does not go back.
    assert session(LA, datetime(2026, 12, 7, 3, 30, tzinfo=UTC), ev) == (date(2026, 12, 7), 0)


def test_zone_change_without_crossing_midnight_shares_the_same_allowance():
    ev = []
    learn(5, NY, datetime(2026, 12, 6, 15, 0, tzinfo=UTC), ev, "a")               # 10:00 NY Dec 6
    assert session(LDN, datetime(2026, 12, 6, 16, 0, tzinfo=UTC), ev) == (date(2026, 12, 6), 3)   # 16:00 London


def test_manual_zone_overrides_the_device_and_device_mode_returns():
    manual = {"timezone_mode": "manual", "timezone": "Asia/Singapore"}
    assert pf.learning_clock(manual, "America/Los_Angeles", 480)[:2] == ("manual", "Asia/Singapore")
    back = {**manual, "timezone_mode": "device"}
    assert pf.learning_clock(back, "America/Los_Angeles", 480)[:2] == ("device", "America/Los_Angeles")


def test_toggling_the_manual_zone_cannot_re_earn_allowance():
    ev = []
    at = datetime(2026, 12, 6, 15, 0, tzinfo=UTC)                                # Dec 6 everywhere except +14
    learn(8, NY, at, ev, "x")
    assert session(NY, at, ev)[1] == 0
    # Jump to UTC+14 (Dec 7 there): the next learning day can start early, once.
    kiri = ZoneInfo("Pacific/Kiritimati")
    d, n = learn(8, kiri, at, ev, "y")
    assert (d, n) == (date(2026, 12, 7), 8)
    # Back to New York (Dec 6), forward again, back again: no further allowance today.
    for tz in (NY, kiri, ZoneInfo("Pacific/Pago_Pago"), NY):
        assert session(tz, at + timedelta(minutes=5), ev) == (date(2026, 12, 7), 0)
    # Over real days the total stays bounded: Dec 8 in New York gives one day's allowance.
    assert session(NY, datetime(2026, 12, 8, 15, 0, tzinfo=UTC), ev) == (date(2026, 12, 8), 8)


# ---------------------------------------------------------------- rules


def test_learning_day_never_moves_backwards_and_ignores_impossible_stamps():
    d = date(2026, 12, 6)
    assert dp.effective_learning_day(d, []) == d
    assert dp.effective_learning_day(d, [date(2026, 12, 5)]) == d
    assert dp.effective_learning_day(d, [date(2026, 12, 7)]) == date(2026, 12, 7)
    assert dp.effective_learning_day(d, [date(2026, 12, 8)]) == date(2026, 12, 8)   # UTC-12 vs UTC+14: two dates apart
    assert dp.effective_learning_day(d, [date(2026, 12, 9)]) == d                   # > clock + 2: impossible, ignored


def test_extreme_zones_two_dates_apart_still_keep_the_later_day():
    ev = []
    at = datetime(2026, 12, 6, 11, 30, tzinfo=UTC)          # 23:30 Dec 5 at UTC-12, 01:30 Dec 7 at UTC+14
    d, n = learn(8, ZoneInfo("Pacific/Kiritimati"), at, ev, "k")
    assert (d, n) == (date(2026, 12, 7), 8)
    assert session(ZoneInfo("Etc/GMT+12"), at, ev) == (date(2026, 12, 7), 0)


def test_recorded_days_come_from_stamped_answers_and_stored_plans():
    ev = [first_answer("a", NOW, date(2026, 12, 6)), {"created_at": NOW, "props": {"word_id": "b"}}]
    plans = [{"created_at": NOW, "props": {"plan_date": "2026-12-07"}}, {"props": {"plan_date": "bad"}}]
    assert dp.recorded_learning_days(ev, plans) == {date(2026, 12, 6), date(2026, 12, 7)}


NOW = datetime(2026, 12, 6, 12, tzinfo=UTC)


def test_stamped_and_legacy_new_words_are_counted_once():
    day = date(2026, 12, 6)
    ev = [first_answer("a", NOW, day), first_answer("b", NOW - timedelta(days=1), date(2026, 12, 5))]
    progresses = [
        {"word_id": "a", "created_at": NOW},                        # stamped today: counted once
        {"word_id": "b", "created_at": NOW},                        # stamped yesterday: not today
        {"word_id": "c", "created_at": NOW - timedelta(hours=1)},   # legacy (no stamp): by creation time
        {"word_id": "d", "created_at": NOW - timedelta(days=2)},    # legacy, another day
    ]
    assert dp.new_words_started(day, ev, progresses, NY) == 2       # a + c


def test_allowance_is_never_negative():
    ev = [first_answer(f"w{i}", NOW, date(2026, 12, 6)) for i in range(11)]   # e.g. a plan upgrade/downgrade
    assert session(NY, NOW, ev)[1] == 0


def test_answers_keep_their_stamped_day_for_plan_progress_after_travel():
    plan = {"version": 1, "date": "2026-12-05", "activities": [
        {"id": "new", "kind": "new", "mode": None, "word_ids": ["a", "b"]}]}
    late_ny = datetime(2026, 12, 6, 3, 0, tzinfo=UTC)               # 22:00 Dec 5 NY = 03:00 Dec 6 London
    ev = [first_answer("a", late_ny, date(2026, 12, 5))]
    p = dp.plan_progress(plan, ev, {}, LDN)                          # viewed later from London
    assert p["done_items"] == 1                                      # still counts for Dec 5


def test_sydney_dst_change_keeps_one_learning_day_per_date():
    # Sydney DST starts Oct 4 2026 (23-hour day). Two answers either side of 02:00 local.
    a = datetime(2026, 10, 3, 15, 30, tzinfo=UTC)    # 01:30 AEST Oct 4
    b = datetime(2026, 10, 3, 16, 30, tzinfo=UTC)    # 03:30 AEDT Oct 4
    assert dp.local_day(a, SYD) == dp.local_day(b, SYD) == date(2026, 10, 4)


if __name__ == "__main__":
    tests = [(n, f) for n, f in sorted(globals().items()) if n.startswith("test_") and callable(f)]
    failed = 0
    for name, fn in tests:
        try:
            fn()
            print(f"ok   {name}")
        except Exception as e:  # noqa: BLE001
            failed += 1
            print(f"FAIL {name}: {type(e).__name__}: {e}")
    print(f"\n{len(tests) - failed} passed, {failed} failed")
    sys.exit(1 if failed else 0)
