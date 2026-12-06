"""Daily Learning Engine rules (backend/daily_plan.py). Pure: no database, no network.

Plain asserts and the standard library only, so these run under pytest and also with
`python3 tests/test_daily_plan.py` where pytest is not installed.
"""
import os
import sys
from datetime import date, datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import adaptive_learning as al  # noqa: E402
import daily_plan as dp  # noqa: E402

UTC = timezone.utc
NOW = datetime(2026, 12, 6, 9, 0, tzinfo=UTC)
IST = -330          # India, UTC+5:30 (getTimezoneOffset is UTC minus local)
NYC = 300           # New York in winter, UTC-5
CANDIDATES = [{"id": f"new{i:02d}"} for i in range(30)]


def prog(wid, status="LEARNING", due_in=None, last_ago=None, created_ago=timedelta(days=10), mastery=50.0,
         recent=None, times_seen=3):
    p = {"word_id": wid, "status": status, "mastery_score": mastery, "times_seen": times_seen,
         "recent_results": recent or [1], "created_at": NOW - created_ago}
    if due_in is not None:
        p["next_review_at"] = NOW + due_in
    if last_ago is not None:
        p["last_reviewed_at"] = NOW - last_ago
    return p


def compose(progresses=(), due=(), weak=(), minutes=10, allowance=8, now=NOW, tz=IST, candidates=CANDIDATES):
    return dp.compose_plan(day=dp.local_day(now, tz), now=now, tz=tz, daily_minutes=minutes,
                           due_ranked=list(due), weak_ranked=list(weak), progresses=list(progresses),
                           new_candidates=candidates, daily_new_allowance=allowance)


def acts(plan):
    return {a["id"]: a["word_ids"] for a in plan["activities"]}


def ans(wid, at, correct=True, session=None, attempt=None, mode="multiple_choice"):
    return {"created_at": at, "props": {"word_id": wid, "correct": correct, "session_id": session,
                                        "attempt_id": attempt, "mode": mode}}


def started(sid, ref, day):
    return {"created_at": NOW, "props": {"source": "plan", "ref": ref, "plan_date": day.isoformat(), "session_id": sid}}


# ---------------------------------------------------------------- new user / returning user


def test_new_user_gets_new_words_within_allowance_and_a_context_step():
    plan = compose()
    a = acts(plan)
    assert list(a) == ["new", "context"]
    assert a["new"] == [f"new{i:02d}" for i in range(8)]      # free allowance, best candidates first
    assert a["context"] == a["new"][:2]
    assert plan["target"] == 12 and plan["estimated_minutes"] >= 1
    assert plan["review_backlog"] == 0


def test_returning_user_mixes_review_weak_new_and_recall():
    due = [prog(f"due{i}", due_in=-timedelta(hours=i + 1)) for i in range(4)]
    weak = [prog("weak1", recent=[0, 0, 1], due_in=timedelta(days=2)), prog("due0", recent=[0])]
    recent_learned = [prog(f"rec{i}", status="RECALLING", due_in=timedelta(days=3), last_ago=timedelta(days=2),
                           mastery=40 + i) for i in range(4)]
    plan = compose(progresses=due + weak[:1] + recent_learned, due=due, weak=weak)
    a = acts(plan)
    assert a["review"] == [f"due{i}" for i in range(4)]
    assert a["weak"] == ["weak1"]                              # due0 is already in review
    assert len(a["new"]) == 7                                  # 12 - 4 reviews - 1 weak
    assert a["recall"] == ["rec0", "rec1", "rec2"]             # weakest first, max 3
    assert a["context"] == ["due0", "due1"]
    assert list(a) == ["review", "weak", "new", "context", "recall"]


def test_seen_and_mastered_words_are_never_new():
    progresses = [prog("new00", status="MASTERED"), prog("new01", status="SEEN"), prog("new02")]
    a = acts(compose(progresses=progresses))
    assert not {"new00", "new01", "new02"} & set(a["new"])
    assert a["new"][0] == "new03"


def test_due_mastered_words_are_maintenance_review_never_weak():
    # Smart Review (017): a mastered word that is due stays in review (maintenance; the
    # server's queue already caps how many); it is never offered as a weak word.
    due = [prog("m1", status="MASTERED", due_in=-timedelta(days=1)), prog("d1", due_in=-timedelta(days=1))]
    weak = [prog("m1", status="MASTERED")]
    a = acts(compose(progresses=due, due=due, weak=weak))
    assert a["review"] == ["m1", "d1"] and "weak" not in a


# ---------------------------------------------------------------- due reviews / missed days


def test_due_review_order_is_kept_and_capped_at_the_target():
    due = [prog(f"d{i:02d}", due_in=-timedelta(days=3)) for i in range(40)]   # several missed days
    plan = compose(progresses=due, due=due)
    a = acts(plan)
    assert a["review"] == [f"d{i:02d}" for i in range(12)]
    assert plan["review_backlog"] == 28                         # left for later days, not dumped today
    assert "new" not in a                                       # no new words on a full review day
    assert sum(len(v) for k, v in a.items() if k in ("review", "weak", "new")) == 12


def test_missed_plan_does_not_carry_over_and_yesterday_is_not_reused():
    yesterday = dp.local_day(NOW, IST) - timedelta(days=1)
    old_plan = {"version": dp.PLAN_VERSION, "date": yesterday.isoformat(), "activities": [{"id": "new"}]}
    events = [{"created_at": NOW - timedelta(days=1), "props": {"plan_date": yesterday.isoformat(), "plan": old_plan}}]
    assert dp.pick_stored_plan(events, dp.local_day(NOW, IST)) is None


def test_new_word_allowance_is_per_local_day():
    day = dp.local_day(NOW, IST)
    met_today = [prog(f"t{i}", created_ago=timedelta(hours=1)) for i in range(5)]
    met_yesterday = [prog(f"y{i}", created_ago=timedelta(days=1, hours=1)) for i in range(5)]
    assert dp.new_words_started_on(met_today + met_yesterday, day, IST) == 5
    plan = compose(progresses=met_today + met_yesterday)
    assert len(acts(plan)["new"]) == 3                          # 8 allowed, 5 already met today
    full = compose(progresses=[prog(f"t{i}", created_ago=timedelta(hours=1)) for i in range(8)])
    assert "new" not in acts(full)


def test_rebuilding_after_finishing_does_not_refill_new_words():
    first = acts(compose())["new"]
    after = [prog(w, created_ago=timedelta(minutes=5)) for w in first]       # all 8 learned just now
    assert "new" not in acts(compose(progresses=after))


# ---------------------------------------------------------------- recall/failed recall (engine)


def test_failed_recall_reschedules_soon_and_counts_a_miss():
    p = al.update_progress({"status": "RECALLING", "times_seen": 5, "times_correct": 5, "consecutive_correct": 4,
                            "mastery_score": 70, "confidence_score": 70, "review_interval": 8}, False, 3000, {}, NOW)
    assert p["times_wrong"] == 1 and p["consecutive_correct"] == 0 and p["recent_results"][-1] == 0
    assert p["next_review_at"] - NOW <= timedelta(days=1)
    assert p["mastery_score"] < 70 and p["last_reviewed_at"] == NOW


def test_successful_recall_extends_the_interval():
    p = al.update_progress({"status": "LEARNING", "times_seen": 3, "times_correct": 3, "consecutive_correct": 2,
                            "mastery_score": 55, "confidence_score": 55, "review_interval": 2}, True, 2500, {}, NOW)
    assert p["times_correct"] == 4 and p["consecutive_correct"] == 3
    assert p["next_review_at"] - NOW >= timedelta(days=2)
    assert p["mastery_score"] > 55


def test_scheduling_is_deterministic():
    prev = {"status": "LEARNING", "times_seen": 2, "mastery_score": 40, "confidence_score": 40, "review_interval": 1}
    a = al.update_progress(dict(prev), True, 2000, {"cefr": "B2"}, NOW)
    b = al.update_progress(dict(prev), True, 2000, {"cefr": "B2"}, NOW)
    assert a == b


def test_plan_is_deterministic_for_the_same_inputs():
    due = [prog(f"d{i}", due_in=-timedelta(hours=1)) for i in range(3)]
    assert compose(progresses=due, due=due) == compose(progresses=due, due=due)


# ---------------------------------------------------------------- timezone boundaries


def test_local_day_and_midnight_across_timezones():
    late_utc = datetime(2026, 12, 5, 20, 0, tzinfo=UTC)          # 01:30 on Dec 6 in India
    assert dp.local_day(late_utc, IST) == date(2026, 12, 6)
    assert dp.local_day(late_utc, 0) == date(2026, 12, 5)
    assert dp.local_day(datetime(2026, 12, 6, 3, 0, tzinfo=UTC), NYC) == date(2026, 12, 5)   # 22:00 Dec 5
    assert dp.local_midnight_utc(date(2026, 12, 6), IST) == datetime(2026, 12, 5, 18, 30, tzinfo=UTC)
    assert dp.local_midnight_utc(date(2026, 12, 6), NYC) == datetime(2026, 12, 6, 5, 0, tzinfo=UTC)


def test_answers_just_before_and_after_local_midnight_land_on_different_days():
    before = datetime(2026, 12, 5, 18, 29, tzinfo=UTC)           # 23:59 Dec 5 IST
    after = datetime(2026, 12, 5, 18, 31, tzinfo=UTC)            # 00:01 Dec 6 IST
    counts = dp.distinct_words_by_day([ans("a", before), ans("b", after)], IST)
    assert counts == {date(2026, 12, 5): 1, date(2026, 12, 6): 1}


def test_offset_is_clamped_and_bad_values_fall_back_to_utc():
    assert dp.clamp_offset("-330") == -330 and dp.clamp_offset(9999) == 840
    assert dp.clamp_offset(None) == 0 and dp.clamp_offset("x") == 0


# ---------------------------------------------------------------- streaks


def test_streak_continues_restarts_and_is_counted_once_per_day():
    d = date(2026, 12, 6)
    assert dp.next_streak(4, 9, "2026-12-05", d, True) == (5, 9, "2026-12-06")
    assert dp.next_streak(4, 9, "2026-12-03", d, True) == (1, 9, "2026-12-06")     # missed days
    assert dp.next_streak(5, 9, "2026-12-06", d, True) == (5, 9, "2026-12-06")     # second session today
    assert dp.next_streak(0, 0, None, d, True) == (1, 1, "2026-12-06")
    assert dp.next_streak(9, 9, "2026-12-05", d, True) == (10, 10, "2026-12-06")


def test_streak_is_not_rewarded_for_too_little_work():
    d = date(2026, 12, 6)
    assert dp.next_streak(4, 9, "2026-12-05", d, False) == (4, 9, "2026-12-05")
    assert not dp.day_qualifies(4, None) and dp.day_qualifies(5, None)
    assert dp.day_qualifies(2, 2) and not dp.day_qualifies(1, 2)                   # small plan, fully done
    assert not dp.day_qualifies(0, 0)


def test_repeated_answers_on_one_word_or_duplicate_attempts_count_once():
    t = NOW - timedelta(minutes=5)
    events = [ans("a", t, attempt="x1"), ans("a", t, attempt="x2"), ans("a", t, attempt="x1"),
              ans("b", t, attempt="y1"), ans("b", t, attempt="y1")]
    assert dp.distinct_words_by_day(events, IST)[dp.local_day(NOW, IST)] == 2


def test_current_streak_expires_after_a_missed_local_day():
    assert dp.current_streak(6, "2026-12-05", date(2026, 12, 6)) == 6
    assert dp.current_streak(6, "2026-12-06", date(2026, 12, 6)) == 6
    assert dp.current_streak(6, "2026-12-04", date(2026, 12, 6)) == 0
    assert dp.current_streak(6, None, date(2026, 12, 6)) == 0


def test_week_consistency_counts_only_qualifying_days():
    today = dp.local_day(NOW, IST)
    ev = [ans(f"w{i}", NOW - timedelta(days=1, minutes=i), attempt=f"a{i}") for i in range(6)]     # yesterday: 6
    ev += [ans("z", NOW - timedelta(days=2), attempt="z1")]                                         # 2 days ago: 1
    ev += [ans(f"t{i}", NOW - timedelta(minutes=i), attempt=f"t{i}") for i in range(2)]             # today: 2 of a 2-item plan
    w = dp.week_consistency(ev, {today.isoformat(): 2}, today, IST)
    assert [d["qualified"] for d in w["days"]][-3:] == [False, True, True]
    assert w["qualified_days"] == 2 and w["of"] == 7


# ---------------------------------------------------------------- progress, resume, duplicates


def _plan_with(**lists):
    day = dp.local_day(NOW, IST)
    return {"version": 1, "date": day.isoformat(), "target": 12, "activities": [
        {"id": k, "kind": k, "mode": dp.ACTIVITY_MODE.get(k), "word_ids": v} for k, v in lists.items()]}, day


def test_progress_counts_answers_today_and_names_the_next_activity():
    plan, day = _plan_with(review=["r1", "r2"], new=["n1", "n2"], context=["r1"])
    t = NOW - timedelta(minutes=3)
    p = dp.plan_progress(plan, [ans("r1", t, attempt="1"), ans("r2", t, attempt="2", correct=False)], {}, IST)
    by = {a["id"]: a for a in p["activities"]}
    assert by["review"]["completed"] and by["review"]["done"] == 2
    assert by["new"]["remaining_word_ids"] == ["n1", "n2"] and p["next_activity"] == "new"
    assert by["context"]["done"] == 0                          # context needs its own session
    assert p["done_items"] == 2 and p["total_items"] == 5 and not p["completed"]
    assert p["answered"] == 2 and p["correct"] == 1 and p["accuracy"] == 50


def test_context_and_recall_count_only_in_their_own_session():
    plan, day = _plan_with(context=["c1"], recall=["k1"])
    t = NOW - timedelta(minutes=1)
    sessions = dp.plan_sessions([started("sCTX", "context", day), started("sOLD", "recall", day - timedelta(days=1))], day)
    assert sessions == {"sCTX": "context"}
    p = dp.plan_progress(plan, [ans("c1", t, session="sCTX", attempt="1"), ans("k1", t, session="sOTHER", attempt="2")],
                         sessions, IST)
    by = {a["id"]: a for a in p["activities"]}
    assert by["context"]["completed"] and not by["recall"]["completed"]


def test_interrupted_session_resumes_with_only_the_remaining_items():
    plan, day = _plan_with(new=["n1", "n2", "n3", "n4"])
    t = NOW - timedelta(minutes=2)
    p = dp.plan_progress(plan, [ans("n1", t, attempt="1"), ans("n2", t, attempt="2")], {}, IST)   # app closed here
    assert p["activities"][0]["remaining_word_ids"] == ["n3", "n4"] and p["next_activity"] == "new"
    p2 = dp.plan_progress(plan, [ans(w, t, attempt=w) for w in ["n1", "n2", "n3", "n4"]], {}, IST)
    assert p2["completed"] and p2["next_activity"] is None and p2["minutes_left"] == 0


def test_duplicate_attempts_do_not_inflate_progress_or_accuracy():
    plan, day = _plan_with(review=["r1", "r2"])
    t = NOW - timedelta(minutes=1)
    p = dp.plan_progress(plan, [ans("r1", t, attempt="A", correct=False), ans("r1", t, attempt="A", correct=False)], {}, IST)
    assert p["done_items"] == 1 and p["answered"] == 1 and p["accuracy"] == 0


def test_answers_from_yesterday_do_not_complete_today():
    plan, day = _plan_with(review=["r1"])
    p = dp.plan_progress(plan, [ans("r1", NOW - timedelta(days=1), attempt="1")], {}, IST)
    assert not p["completed"] and p["done_items"] == 0


def test_progress_is_consistent_done_plus_remaining_equals_total():
    plan, day = _plan_with(review=["a", "b", "c"], weak=["d"], new=["e", "f"], recall=["g"])
    t = NOW - timedelta(minutes=1)
    p = dp.plan_progress(plan, [ans(w, t, attempt=w) for w in ["a", "c", "e", "g"]], {}, IST)
    for a in p["activities"]:
        assert a["done"] + len(a["remaining_word_ids"]) == a["total"]
    assert p["done_items"] == sum(a["done"] for a in p["activities"]) == 3     # g needs a recall session


def test_earliest_stored_plan_wins_and_bad_versions_are_ignored():
    day = dp.local_day(NOW, IST)
    p1 = {"version": 1, "date": day.isoformat(), "activities": [{"id": "new", "word_ids": ["a"]}]}
    p2 = {"version": 1, "date": day.isoformat(), "activities": [{"id": "new", "word_ids": ["b"]}]}
    old = {"version": 0, "date": day.isoformat(), "activities": []}
    ev = [{"created_at": NOW, "props": {"plan_date": day.isoformat(), "plan": p2}},
          {"created_at": NOW - timedelta(seconds=1), "props": {"plan_date": day.isoformat(), "plan": p1}},
          {"created_at": NOW - timedelta(seconds=9), "props": {"plan_date": day.isoformat(), "plan": old}}]
    assert dp.pick_stored_plan(ev, day) is p1


def test_unavailable_words_are_dropped_from_a_stored_plan():
    plan, day = _plan_with(review=["a", "gone"], new=["gone2"])
    cleaned = dp.drop_unavailable_words(plan, {"a"})
    assert acts(cleaned) == {"review": ["a"]}



# ---------------------------------------------------------------- IANA zones and DST

from zoneinfo import ZoneInfo  # noqa: E402

NY = ZoneInfo("America/New_York")


def test_resolve_tz_prefers_the_zone_then_the_offset_then_utc():
    tz, label = dp.resolve_tz("Asia/Kolkata", -330)
    assert isinstance(tz, ZoneInfo) and label == "Asia/Kolkata"
    assert dp.resolve_tz("Not/AZone", -330) == (-330, "UTC+05:30")
    assert dp.resolve_tz("../../etc/passwd", 300) == (300, "UTC-05:00")
    assert dp.resolve_tz("x" * 80, None) == (0, "UTC")
    assert dp.resolve_tz(None, None) == (0, "UTC")
    assert dp.resolve_tz("", "abc") == (0, "UTC")
    assert dp.tz_label(NY) == "America/New_York" and dp.tz_label(-330) == "UTC+05:30"
    assert dp.tz_label(0) == "UTC"


def test_tz_from_label_reads_the_recorded_clock():
    assert dp.tz_from_label("America/New_York") == NY
    assert dp.tz_from_label("UTC") == 0
    assert dp.tz_from_label("UTC+05:30") == IST and dp.tz_from_label("UTC-05:00") == 300
    assert dp.tz_from_label("UTC+05:45") == -345
    for bad in (None, "", "Mars/Olympus", "UTC+15:00", "../etc", 42, "x" * 80):
        assert dp.tz_from_label(bad) is None
    for tz in (NY, IST, 0, 300):                          # round trip with tz_label
        assert dp.tz_from_label(dp.tz_label(tz)) == tz


def test_dst_spring_forward_uses_the_offset_in_force_at_each_moment():
    # 2026-03-08 02:00 EST -> 03:00 EDT. 04:30 UTC is 23:30 on Mar 7 (EST).
    late = datetime(2026, 3, 8, 4, 30, tzinfo=UTC)
    assert dp.local_day(late, NY) == date(2026, 3, 7)
    assert dp.local_day(late, 240) == date(2026, 3, 8)    # a fixed EDT offset gets it wrong
    assert dp.local_midnight_utc(date(2026, 3, 8), NY) == datetime(2026, 3, 8, 5, 0, tzinfo=UTC)
    assert dp.local_midnight_utc(date(2026, 3, 9), NY) == datetime(2026, 3, 9, 4, 0, tzinfo=UTC)   # 23-hour day


def test_dst_fall_back_day_has_25_hours():
    start = dp.local_midnight_utc(date(2026, 11, 1), NY)
    end = dp.local_midnight_utc(date(2026, 11, 2), NY)
    assert start == datetime(2026, 11, 1, 4, 0, tzinfo=UTC) and end - start == timedelta(hours=25)
    assert dp.local_day(datetime(2026, 11, 2, 4, 30, tzinfo=UTC), NY) == date(2026, 11, 1)   # 23:30 EST


def test_day_boundaries_are_exact_all_year_in_unusual_zones():
    zones = ["America/New_York", "Europe/London", "Australia/Lord_Howe", "America/Santiago",
             "Asia/Kolkata", "Pacific/Chatham", "America/Havana", "Asia/Tehran"]
    for name in zones:
        z = ZoneInfo(name)
        d = date(2026, 1, 1)
        for _ in range(366):
            start = dp.local_midnight_utc(d, z)
            assert dp.local_day(start, z) == d, (name, d)
            assert dp.local_day(start - timedelta(seconds=1), z) == d - timedelta(days=1), (name, d)
            assert timedelta(hours=22) <= dp.local_midnight_utc(d + timedelta(days=1), z) - start <= timedelta(hours=26)
            d += timedelta(days=1)


def test_streak_continues_across_a_dst_change():
    # Study late on Sat Mar 7 (EST) and late on Sun Mar 8 (EDT): two consecutive local days.
    d1 = dp.local_day(datetime(2026, 3, 8, 4, 30, tzinfo=UTC), NY)    # 23:30 EST Mar 7
    d2 = dp.local_day(datetime(2026, 3, 9, 3, 30, tzinfo=UTC), NY)    # 23:30 EDT Mar 8
    assert (d1, d2) == (date(2026, 3, 7), date(2026, 3, 8))
    s1 = dp.next_streak(0, 0, None, d1, True)
    s2 = dp.next_streak(s1[0], s1[1], s1[2], d2, True)
    assert s2 == (2, 2, "2026-03-08")


def test_new_word_allowance_counts_the_local_day_in_a_zone():
    now = datetime(2026, 3, 9, 3, 30, tzinfo=UTC)      # 23:30 EDT Mar 8
    rows = [{"word_id": "a", "created_at": datetime(2026, 3, 8, 4, 30, tzinfo=UTC)},   # Mar 7 local
            {"word_id": "b", "created_at": datetime(2026, 3, 8, 5, 0, tzinfo=UTC)}]    # Mar 8 00:00 local
    assert dp.new_words_started_on(rows, dp.local_day(now, NY), NY) == 1


def test_stored_plan_records_the_zone_label_as_json():
    import json
    plan = dp.compose_plan(day=date(2026, 3, 8), now=datetime(2026, 3, 8, 12, tzinfo=UTC), tz=NY,
                           daily_minutes=10, due_ranked=[], weak_ranked=[], progresses=[],
                           new_candidates=CANDIDATES, daily_new_allowance=8)
    assert plan["timezone"] == "America/New_York"
    json.dumps(plan)


# ---------------------------------------------------------------- daily new-word limit


def test_cap_new_words_keeps_seen_words_and_limits_unseen():
    ids = ["s1", "u1", "u2", "s2", "u3", "u1"]
    assert dp.cap_new_words(ids, {"s1", "s2"}, 2) == (["s1", "u1", "u2", "s2"], 1)
    assert dp.cap_new_words(ids, {"s1", "s2"}, 0) == (["s1", "s2"], 3)
    assert dp.cap_new_words(ids, set(), None) == (ids, 0)


def test_plan_defers_new_items_when_the_allowance_was_used_elsewhere():
    plan, day = _plan_with(review=["r1"], new=[f"n{i}" for i in range(8)], context=["n0", "n1"])
    p = dp.plan_progress(plan, [], {}, IST, seen_ids={"r1"}, new_allowance_left=3)
    by = {a["id"]: a for a in p["activities"]}
    assert by["new"]["remaining_word_ids"] == ["n0", "n1", "n2"] and by["new"]["deferred"] == 5
    assert by["new"]["total"] == 3 and by["context"]["deferred"] == 0       # n0, n1 stay servable
    assert p["deferred_items"] == 5 and p["total_items"] == 1 + 3 + 2


def test_plan_completes_when_only_deferred_items_remain():
    plan, day = _plan_with(review=["r1"], new=["n0", "n1"])
    t = NOW - timedelta(minutes=1)
    p = dp.plan_progress(plan, [ans("r1", t, attempt="1")], {}, IST, seen_ids={"r1"}, new_allowance_left=0)
    assert p["completed"] and p["next_activity"] is None and p["deferred_items"] == 2
    assert p["done_items"] == 1 and p["total_items"] == 1


def test_learning_plan_words_does_not_defer_the_rest_of_the_plan():
    # Allowance 8 at creation, 3 learned from the plan so far -> 5 left, 5 unseen remaining: nothing deferred.
    plan, day = _plan_with(new=[f"n{i}" for i in range(8)])
    t = NOW - timedelta(minutes=1)
    seen = {"n0", "n1", "n2"}
    p = dp.plan_progress(plan, [ans(w, t, attempt=w) for w in seen], {}, IST, seen_ids=seen, new_allowance_left=5)
    assert p["deferred_items"] == 0 and p["activities"][0]["remaining_word_ids"] == ["n3", "n4", "n5", "n6", "n7"]


def test_without_allowance_information_nothing_is_deferred():
    plan, day = _plan_with(new=["n0", "n1"])
    assert dp.plan_progress(plan, [], {}, IST)["deferred_items"] == 0


def test_replayed_events_do_not_inflate_distinct_words_or_plan_progress():
    plan, day = _plan_with(review=["a", "b", "c", "d", "e", "f"])
    t = NOW - timedelta(minutes=1)
    replay = [ans("a", t, attempt="x")] * 10 + [ans("a", t, attempt=f"y{i}") for i in range(10)]
    assert dp.distinct_words_by_day(replay, IST)[dp.local_day(NOW, IST)] == 1
    assert not dp.day_qualifies(1, 6)
    assert dp.plan_progress(plan, replay, {}, IST)["done_items"] == 1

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
