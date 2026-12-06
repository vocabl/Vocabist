"""Home's daily new-word count and the Progress charts use learning days (pure functions,
no network, no database).

* Home "new today" = words started on the learning day (daily_plan.first_learning_days),
  the same number the allowance uses, not progress creation time in today's clock.
* Progress chart buckets: stamped learning day; else the answer's calendar day in the
  clock recorded with it; else in the current IANA zone with each date's own offset.
"""
import os
import sys
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import daily_plan as dp  # noqa: E402
import progress_insights as pi  # noqa: E402
from home_summary import build_home_summary  # noqa: E402

NY = ZoneInfo("America/New_York")
LON = ZoneInfo("Europe/London")
BER = ZoneInfo("Europe/Berlin")
KOL = ZoneInfo("Asia/Kolkata")
ADL = ZoneInfo("Australia/Adelaide")
KTM = ZoneInfo("Asia/Kathmandu")
LIMIT = 8


def utc(*a):
    return datetime(*a, tzinfo=timezone.utc)


def row(wid, created, first_day=None, seen=1):
    r = {"word_id": wid, "status": "LEARNING", "times_seen": seen, "created_at": created,
         "last_reviewed_at": created, "next_review_at": created + timedelta(days=30)}
    if first_day:
        r["first_learning_day"] = first_day
    return r


def ans(wid, at, local_date=None, new=False, tz=None, aid=None, sid=None, correct=True):
    props = {"word_id": wid, "correct": correct, "new_word": new, "attempt_id": aid, "session_id": sid}
    if local_date:
        props["local_date"] = local_date
    if tz:
        props["tz"] = tz
    return {"event": "answer_submitted", "created_at": at, "props": props}


def home(progresses, events, now, tz, today=None):
    return build_home_summary({"daily_minutes": 10}, progresses, events, now, tz, today=today)


def left(day, events, progresses, tz):
    return LIMIT - dp.new_words_started(day, events, progresses, tz)


# ====================================================================== Home count

def test_new_word_learned_today_counts_once_with_duplicates_and_later_sessions():
    now = utc(2030, 5, 20, 12, 0)
    at = now - timedelta(hours=1)
    progresses = [row("a", at)]
    events = [ans("a", at, "2030-05-20", new=True, aid="s1:0", sid="s1"),
              ans("a", at, "2030-05-20", new=True, aid="s1:0", sid="s1"),          # duplicate attempt
              ans("a", at + timedelta(minutes=20), "2030-05-20", aid="s2:0", sid="s2")]  # later session
    h = home(progresses, events, now, KOL)
    assert h["today"]["new_words"] == 1 and h["today"]["words_practiced"] == 1 and h["today"]["reviews"] == 0
    assert dp.new_words_started(date(2030, 5, 20), events, progresses, KOL) == 1


def test_new_word_learned_yesterday_is_not_new_today():
    now = utc(2030, 5, 20, 12, 0)
    at = utc(2030, 5, 19, 10, 0)
    progresses = [row("a", at)]
    events = [ans("a", at, "2030-05-19", new=True), ans("a", now - timedelta(hours=1), "2030-05-20")]
    h = home(progresses, events, now, KOL)
    assert h["today"]["new_words"] == 0 and h["today"]["reviews"] == 1
    assert [d["new_words"] for d in h["week"]["days"]][-2:] == [1, 0]


def test_no_new_words():
    h = home([], [], utc(2030, 5, 20, 12, 0), NY)
    assert h["today"]["new_words"] == 0 and h["week"]["words_learned"] == 0


def test_exhausted_allowance_home_count_equals_allowance_used():
    now = utc(2030, 5, 20, 12, 0)
    at = now - timedelta(hours=2)
    progresses = [row(f"w{i}", at) for i in range(LIMIT)]
    events = [ans(f"w{i}", at, "2030-05-20", new=True, aid=f"s:{i}") for i in range(LIMIT)]
    h = home(progresses, events, now, KOL)
    assert h["today"]["new_words"] == LIMIT
    assert left(date(2030, 5, 20), events, progresses, KOL) == 0


def test_travel_east_does_not_move_yesterdays_words_into_today():
    # 20:00Z on Mar 5: 20:00 in London (Mar 5) but already 01:30 on Mar 6 in India.
    at = utc(2030, 3, 5, 20, 0)
    progresses = [row(f"w{i}", at) for i in range(3)]
    events = [ans(f"w{i}", at, "2030-03-05", new=True, tz="Europe/London") for i in range(3)]
    now = utc(2030, 3, 5, 23, 0)                                   # in India: Mar 6, 04:30
    h = home(progresses, events, now, KOL, today=date(2030, 3, 6))
    assert h["today"]["new_words"] == 0                            # creation time would say 3
    assert left(date(2030, 3, 6), events, progresses, KOL) == LIMIT
    assert {d["date"]: d["new_words"] for d in h["week"]["days"]}["2030-03-05"] == 3


def test_travel_west_keeps_words_on_the_learning_day():
    # Learned on Mar 6 in India (02:00Z = 07:30 IST). In New York it is still Mar 5,
    # but the learning day stays Mar 6 (the server passes it as `today`).
    at = utc(2030, 3, 6, 2, 0)
    progresses = [row(f"w{i}", at) for i in range(LIMIT)]
    events = [ans(f"w{i}", at, "2030-03-06", new=True, tz="Asia/Kolkata") for i in range(LIMIT)]
    now = utc(2030, 3, 6, 3, 0)                                    # 22:00 EST, Mar 5
    h = home(progresses, events, now, NY, today=date(2030, 3, 6))
    assert h["date"] == "2030-03-06" and h["today"]["new_words"] == LIMIT
    assert left(date(2030, 3, 6), events, progresses, NY) == 0
    week = {d["date"]: d["new_words"] for d in h["week"]["days"]}
    assert week["2030-03-06"] == LIMIT and week["2030-03-05"] == 0  # creation time in NY would say Mar 5


def test_recorded_first_learning_day_wins_over_creation_time_and_events():
    # The database's first_learning_day (migration 012) is authoritative.
    at = utc(2030, 5, 19, 23, 0)                                   # May 20 in India
    progresses = [row("a", at, first_day="2030-05-19")]
    events = [ans("a", at, "2030-05-20", new=True)]
    assert dp.first_learning_days(events, progresses, KOL) == {"a": date(2030, 5, 19)}
    h = home(progresses, events, utc(2030, 5, 20, 6, 0), KOL)
    assert h["today"]["new_words"] == 0


def test_legacy_rows_fall_back_to_creation_time_in_the_current_clock():
    at = utc(2030, 5, 19, 20, 0)                                   # May 20, 01:30 in India
    progresses = [row("a", at)]
    assert dp.first_learning_days([], progresses, KOL) == {"a": date(2030, 5, 20)}
    assert dp.first_learning_days([], progresses, NY) == {"a": date(2030, 5, 19)}


def test_home_still_counts_when_the_answer_log_is_unreadable():
    now = utc(2030, 5, 20, 12, 0)
    progresses = [row("a", now - timedelta(hours=1), first_day="2030-05-20")]
    h = home(progresses, None, now, KOL)
    assert h["activity_available"] is False and h["today"]["new_words"] == 1


# ====================================================================== Progress charts

def buckets(events, tz, today, progresses=(), days=30):
    a = pi.activity(events, list(progresses), utc(2031, 1, 1), tz, days=days, today=today)
    return {d["date"]: d["answered"] for d in a["days"]}, a


def test_new_york_dst_start_23_hour_day():
    # 2030-03-10: 02:00 EST -> 03:00 EDT. Mar 10 runs 05:00Z..04:00Z (23 hours).
    ev = [ans("a", utc(2030, 3, 10, 4, 59)),      # 23:59 EST Mar 9
          ans("b", utc(2030, 3, 10, 5, 0)),       # 00:00 EST Mar 10
          ans("c", utc(2030, 3, 11, 3, 59)),      # 23:59 EDT Mar 10
          ans("d", utc(2030, 3, 11, 4, 0))]       # 00:00 EDT Mar 11
    b, a = buckets(ev, NY, date(2030, 3, 20))
    assert (b["2030-03-09"], b["2030-03-10"], b["2030-03-11"]) == (1, 2, 1)
    assert sum(b.values()) == 4 and a["fallback_events"] == 4
    assert pi.window_start(utc(2030, 3, 20, 12), NY, days=30) == utc(2030, 2, 19, 5, 0)   # EST midnight


def test_new_york_dst_end_25_hour_day():
    # 2030-11-03: 02:00 EDT -> 01:00 EST. Nov 3 runs 04:00Z..05:00Z next day (25 hours).
    ev = [ans("a", utc(2030, 11, 3, 3, 59)),      # 23:59 EDT Nov 2
          ans("b", utc(2030, 11, 3, 4, 0)),       # 00:00 EDT Nov 3
          ans("c", utc(2030, 11, 3, 5, 30)),      # 01:30 EDT Nov 3 (first 01:30)
          ans("d", utc(2030, 11, 3, 6, 30)),      # 01:30 EST Nov 3 (second 01:30)
          ans("e", utc(2030, 11, 4, 4, 59)),      # 23:59 EST Nov 3
          ans("f", utc(2030, 11, 4, 5, 0))]       # 00:00 EST Nov 4
    b, _ = buckets(ev, NY, date(2030, 11, 20))
    assert (b["2030-11-02"], b["2030-11-03"], b["2030-11-04"]) == (1, 4, 1)
    assert dp.local_midnight_utc(date(2030, 11, 4), NY) - dp.local_midnight_utc(date(2030, 11, 3), NY) == timedelta(hours=25)


def test_london_and_berlin_dst():
    # Both change on 2030-03-31 at 01:00Z.
    lon = [ans("a", utc(2030, 3, 30, 23, 30)),    # 23:30 GMT Mar 30
           ans("b", utc(2030, 3, 31, 22, 59)),    # 23:59 BST Mar 31
           ans("c", utc(2030, 3, 31, 23, 0))]     # 00:00 BST Apr 1
    b, _ = buckets(lon, LON, date(2030, 4, 10))
    assert (b["2030-03-30"], b["2030-03-31"], b["2030-04-01"]) == (1, 1, 1)
    ber = [ans("a", utc(2030, 3, 30, 22, 59)),    # 23:59 CET Mar 30 (a fixed +2 would say Mar 31)
           ans("b", utc(2030, 3, 30, 23, 0)),     # 00:00 CET Mar 31
           ans("c", utc(2030, 3, 31, 21, 59)),    # 23:59 CEST Mar 31
           ans("d", utc(2030, 3, 31, 22, 0))]     # 00:00 CEST Apr 1
    b, _ = buckets(ber, BER, date(2030, 4, 10))
    assert (b["2030-03-30"], b["2030-03-31"], b["2030-04-01"]) == (1, 2, 1)


def test_kolkata_has_no_dst_and_a_half_hour_offset():
    ev = [ans("a", utc(2030, 6, 1, 18, 29)), ans("b", utc(2030, 6, 1, 18, 30)),
          ans("c", utc(2030, 12, 1, 18, 29)), ans("d", utc(2030, 12, 1, 18, 30))]
    b, _ = buckets(ev, KOL, date(2030, 12, 20), days=220)
    assert (b["2030-06-01"], b["2030-06-02"], b["2030-12-01"], b["2030-12-02"]) == (1, 1, 1, 1)


def test_adelaide_half_hour_offset_across_its_dst_end():
    # ACDT (+10:30) until 2030-04-07 03:00 local, then ACST (+9:30).
    ev = [ans("a", utc(2030, 4, 5, 13, 29)),      # 23:59 ACDT Apr 5
          ans("b", utc(2030, 4, 5, 13, 30)),      # 00:00 ACDT Apr 6
          ans("c", utc(2030, 4, 8, 14, 29)),      # 23:59 ACST Apr 8
          ans("d", utc(2030, 4, 8, 14, 30))]      # 00:00 ACST Apr 9
    b, _ = buckets(ev, ADL, date(2030, 4, 20))
    assert (b["2030-04-05"], b["2030-04-06"], b["2030-04-08"], b["2030-04-09"]) == (1, 1, 1, 1)


def test_kathmandu_quarter_hour_offset():
    ev = [ans("a", utc(2030, 6, 1, 18, 14)), ans("b", utc(2030, 6, 1, 18, 15))]   # 23:59 / 00:00 (+5:45)
    b, _ = buckets(ev, KTM, date(2030, 6, 10))
    assert (b["2030-06-01"], b["2030-06-02"]) == (1, 1)
    assert dp.tz_from_label("UTC+05:45") == -345                    # recorded as an offset label


def test_thirty_day_chart_across_dst_has_one_answer_per_day():
    # One answer at 23:30 local time on each of 30 days spanning 2030-03-10 (EST -> EDT).
    today = date(2030, 3, 25)
    days = [today - timedelta(days=i) for i in range(29, -1, -1)]
    ev = [ans(f"w{i}", datetime(d.year, d.month, d.day, 23, 30, tzinfo=NY).astimezone(timezone.utc))
          for i, d in enumerate(days)]
    b, a = buckets(ev, NY, today)
    assert list(b.values()) == [1] * 30 and a["last_30"]["answered"] == 30 and a["last_7"]["answered"] == 7
    fixed = pi.activity(ev, [], utc(2031, 1, 1), 240, days=30, today=today)       # one EDT offset
    assert [d["answered"] for d in fixed["days"]] != [1] * 30                      # what the old chart did


def test_answers_keep_their_recorded_day_after_a_time_zone_change():
    # Recorded in New York (stamped, and one older answer with only its clock label);
    # the student now lives in India. Nothing moves to India's dates.
    ev = [ans("a", utc(2030, 5, 10, 2, 0), "2030-05-09", tz="America/New_York"),   # 22:00 EDT May 9
          ans("b", utc(2030, 5, 10, 3, 0), tz="America/New_York")]                 # 23:00 EDT May 9, no stamp
    b, a = buckets(ev, KOL, date(2030, 5, 20))
    assert b["2030-05-09"] == 2 and b["2030-05-10"] == 0 and a["fallback_events"] == 0


def test_eastward_and_westward_travel_use_the_learning_day():
    # East: answered at 20:00Z Mar 5 in London (stamped Mar 5), viewed from India.
    east = [ans("a", utc(2030, 3, 5, 20, 0), "2030-03-05", tz="Europe/London")]
    b, _ = buckets(east, KOL, date(2030, 3, 6))
    assert b["2030-03-05"] == 1 and b["2030-03-06"] == 0
    # West: stamped Mar 6 in India; in New York the calendar day was Mar 5. The chart
    # ends on the learning day (Mar 6) and the answer stays there.
    west = ans("b", utc(2030, 3, 6, 3, 0), "2030-03-06", tz="America/New_York")
    b, a = buckets([west], NY, date(2030, 3, 6))
    assert a["days"][-1]["date"] == "2030-03-06" and b["2030-03-06"] == 1
    assert dp.event_calendar_day(west, NY) == date(2030, 3, 5)        # the distinction is kept
    assert dp.event_local_day(west, NY) == date(2030, 3, 6)


def test_missing_history_falls_back_to_the_current_zone_and_is_counted():
    ev = [ans("a", utc(2030, 5, 9, 20, 0)),                           # no stamp, no clock
          ans("b", utc(2030, 5, 9, 20, 0), "2030-05-09")]
    b, a = buckets(ev, KOL, date(2030, 5, 20))
    assert b["2030-05-10"] == 1 and b["2030-05-09"] == 1 and a["fallback_events"] == 1


def test_chart_buckets_sum_to_the_eligible_events():
    today = date(2030, 3, 25)
    start = pi.window_start(utc(2030, 3, 25, 12), NY, days=30, today=today)
    ev = [ans(f"w{i}", start + timedelta(hours=7 * i)) for i in range(120)]        # some after today
    eligible = [e for e in ev if dp.event_local_day(e, NY) and
                today - timedelta(days=29) <= dp.event_local_day(e, NY) <= today]
    _, a = buckets(ev, NY, today)
    assert sum(d["answered"] for d in a["days"]) == len(eligible) == a["last_30"]["answered"]
    assert 0 < len(eligible) < len(ev)


def test_chart_new_words_use_the_learning_day_started():
    today = date(2030, 3, 6)
    at = utc(2030, 3, 6, 3, 0)                                        # Mar 5 in New York
    progresses = [row("a", at, first_day="2030-03-06"), row("b", at)]  # b: legacy row
    _, a = buckets([], NY, today, progresses)
    nw = {d["date"]: d["new_words"] for d in a["days"]}
    assert nw["2030-03-06"] == 1 and nw["2030-03-05"] == 1


def test_recent_sessions_use_the_learning_day_and_zone_offsets():
    s_at = utc(2030, 3, 11, 3, 30)                                     # 23:30 EDT Mar 10
    sessions = [{"answered": 2, "correct": 2, "source": "review", "created_at": s_at},
                {"answered": 1, "correct": 1, "source": "new", "created_at": utc(2030, 3, 10, 4, 30)}]  # 23:30 EST Mar 9
    completed = [{"props": {"session_id": "S1", "answered": 2}, "created_at": s_at}]
    answers = [ans("a", s_at, "2030-03-11", sid="S1", aid="S1:0"), ans("b", s_at, "2030-03-11", sid="S1", aid="S1:1")]
    rs = pi.recent_sessions(sessions, completed, answers, NY)
    assert [r["date"] for r in rs] == ["2030-03-11", "2030-03-09"]    # stamped day; DST-aware fallback
