"""Preferences, learning clock, regional English and global time-zone behaviour.

Pure (standard library + zoneinfo): runs under pytest and with
`python3 tests/test_preferences.py`.
"""
import os
import sys
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import daily_plan as dp  # noqa: E402
import english_variants as ev  # noqa: E402
import preferences as pf  # noqa: E402

UTC = timezone.utc


def raises(fn, field=None):
    try:
        fn()
    except pf.PreferenceError as e:
        if field:
            assert e.field == field, (e.field, field)
        return True
    raise AssertionError("expected PreferenceError")


# ---------------------------------------------------------------- preferences model


def test_defaults_are_international_and_neutral():
    d = pf.defaults()
    assert d["english_variant"] == "international" and d["interface_locale"] == "en"
    assert d["country_code"] is None and d["timezone_mode"] == "device"
    assert d["notifications"]["daily_reminder"] is False and d["notifications"]["permission"] == "unknown"
    assert pf.needs_regional_setup(d)


def test_all_iso_country_codes_are_accepted_and_others_rejected():
    assert len(pf.ISO_COUNTRY_CODES) == 249
    for code in ("US", "GB", "IE", "DE", "FR", "NL", "ES", "IT", "SE", "NO", "DK", "FI", "CH", "AT", "BE",
                 "PT", "PL", "CA", "AU", "NZ", "IN", "SG", "AE", "XK", "AX", "GI"):
        assert pf.validate_patch({"country_code": code.lower()}) == {"country_code": code}
    for bad in ("UK", "EU", "USA", "", "ZZ", 12):
        raises(lambda: pf.validate_patch({"country_code": bad}), "country_code")


def test_country_does_not_change_language_or_english_variant():
    p = pf.merged({}, pf.validate_patch({"country_code": "GB"}))
    assert p["english_variant"] == "international" and p["interface_locale"] == "en"
    p = pf.merged({}, pf.validate_patch({"country_code": "IN"}))
    assert p["english_variant"] == "international"
    p = pf.merged({"english_variant": "american"}, pf.validate_patch({"country_code": "GB"}))
    assert p["english_variant"] == "american"          # an explicit choice is kept


def test_language_variant_and_display_choices_validate():
    ok = pf.validate_patch({
        "interface_locale": "de", "explanation_language": "ja", "english_variant": "canadian",
        "time_format": "24h", "date_format": "dmy", "week_start": "monday", "appearance": "dark",
        "difficulty": "challenging", "learning_goals": ["career", "writing", "career"],
        "notifications": {"daily_reminder": True, "reminder_time": "07:30", "permission": "denied"},
    })
    assert ok["learning_goals"] == ["career", "writing"]
    for k, v in [("interface_locale", "xx"), ("english_variant", "indian"), ("time_format", "12"),
                 ("date_format", "dd/mm"), ("week_start", "friday"), ("appearance", "blue"),
                 ("learning_goals", ["everyday", "nope"]), ("learning_language", "fr")]:
        raises(lambda: pf.validate_patch({k: v}), k)
    raises(lambda: pf.validate_patch({"notifications": {"reminder_time": "7:30"}}), "notifications.reminder_time")
    raises(lambda: pf.validate_patch({"notifications": {"daily_reminder": "yes"}}), "notifications.daily_reminder")
    raises(lambda: pf.validate_patch({"secret_token": "x"}), "secret_token")         # no free-form storage


def test_timezone_must_be_a_real_iana_zone():
    assert pf.validate_patch({"timezone": "Europe/Berlin"}) == {"timezone": "Europe/Berlin"}
    for bad in ("UTC+2", "GMT+05:30", "Mars/Olympus", "../etc", "+0530"):
        raises(lambda: pf.validate_patch({"timezone": bad}), "timezone")
    raises(lambda: pf.validate_patch({"timezone_mode": "manual", "timezone": None}), "timezone")


def test_merge_keeps_stored_values_and_repairs_invalid_ones():
    stored = {"english_variant": "british", "notifications": {"daily_reminder": True}, "unknown_key": 1,
              "time_format": "13h"}
    p = pf.merged(stored)
    assert p["english_variant"] == "british" and p["notifications"]["daily_reminder"] is True
    assert p["notifications"]["reminder_time"] == "19:00" and "unknown_key" not in p
    assert p["time_format"] == "auto"


def test_existing_users_goals_come_from_their_onboarding_reason():
    assert pf.goals_from_reason("Competitive exams") == ["proficiency_test"]   # legacy label
    assert pf.goals_from_reason("IELTS") == ["proficiency_test"]
    assert pf.goals_from_reason("Career") == ["career"]
    assert pf.goals_from_reason(None) == [] and pf.goals_from_reason("something else") == []
    assert pf.reason_from_goals(["writing", "career"]) == "Academic English"
    assert pf.reason_from_goals(["proficiency_test"]) == "English test"
    assert pf.reason_from_goals([]) == "Everyday English"
    # Every mapped reason is one the profile API accepts (server.REASON_CHOICES).
    src = open(os.path.join(os.path.dirname(__file__), "..", "server.py")).read()
    choices = src[src.index("REASON_CHOICES = ("):src.index(")", src.index("REASON_CHOICES = ("))]
    for r in set(pf.GOAL_TO_REASON.values()):
        assert f'"{r}"' in choices, r


# ---------------------------------------------------------------- learning clock


def test_learning_clock_modes():
    manual = {"timezone": "Europe/London", "timezone_mode": "manual"}
    assert pf.learning_clock(manual, "America/New_York", 300)[:2] == ("manual", "Europe/London")
    assert pf.learning_clock({"timezone_mode": "device"}, "America/New_York", 300)[:2] == ("device", "America/New_York")
    assert pf.learning_clock({"timezone": "Asia/Kolkata"}, None, None)[:2] == ("stored", "Asia/Kolkata")
    assert pf.learning_clock({"timezone": "Asia/Kolkata"}, "Bogus/Zone", -330)[:2] == ("stored", "Asia/Kolkata")
    assert pf.learning_clock({}, None, -60)[0] == "offset"
    assert pf.learning_clock({}, None, None)[0] == "utc"


def test_device_zone_is_remembered_only_in_device_mode_and_only_on_change():
    now = datetime(2026, 12, 6, 12, tzinfo=UTC)
    assert pf.device_zone_update({"timezone": None}, "Europe/Paris", now)["timezone"] == "Europe/Paris"
    assert pf.device_zone_update({"timezone": "Europe/Paris"}, "Europe/Paris", now) is None
    assert pf.device_zone_update({"timezone": "Europe/Paris", "timezone_mode": "manual"}, "Asia/Tokyo", now) is None
    assert pf.device_zone_update({}, "not a zone", now) is None


# ---------------------------------------------------------------- the eight required zones

ZONES = ["America/New_York", "America/Los_Angeles", "Europe/London", "Europe/Paris", "Europe/Berlin",
         "Asia/Kolkata", "Asia/Singapore", "Australia/Sydney"]


def day_length(zone, d):
    z = ZoneInfo(zone)
    return dp.local_midnight_utc(d + timedelta(days=1), z) - dp.local_midnight_utc(d, z)


def test_every_day_of_2026_has_exact_boundaries_in_each_zone():
    for zone in ZONES:
        z = ZoneInfo(zone)
        lengths = set()
        d = date(2026, 1, 1)
        while d.year == 2026:
            start = dp.local_midnight_utc(d, z)
            assert dp.local_day(start, z) == d and dp.local_day(start - timedelta(microseconds=1), z) == d - timedelta(days=1)
            lengths.add(day_length(zone, d))
            d += timedelta(days=1)
        if zone in ("Asia/Kolkata", "Asia/Singapore"):
            assert lengths == {timedelta(hours=24)}, zone                       # no DST
        else:
            assert lengths == {timedelta(hours=23), timedelta(hours=24), timedelta(hours=25)}, zone


def test_known_2026_dst_days():
    assert day_length("America/New_York", date(2026, 3, 8)) == timedelta(hours=23)
    assert day_length("America/Los_Angeles", date(2026, 11, 1)) == timedelta(hours=25)
    assert day_length("Europe/London", date(2026, 3, 29)) == timedelta(hours=23)
    assert day_length("Europe/Paris", date(2026, 10, 25)) == timedelta(hours=25)
    assert day_length("Europe/Berlin", date(2026, 3, 29)) == timedelta(hours=23)
    assert day_length("Australia/Sydney", date(2026, 4, 5)) == timedelta(hours=25)      # DST ends
    assert day_length("Australia/Sydney", date(2026, 10, 4)) == timedelta(hours=23)     # DST starts


def test_midnight_boundaries_in_each_zone():
    # One second before and after local midnight on 2026-12-06 land on different days.
    for zone in ZONES:
        z = ZoneInfo(zone)
        m = dp.local_midnight_utc(date(2026, 12, 6), z)
        assert dp.local_day(m - timedelta(seconds=1), z) == date(2026, 12, 5)
        assert dp.local_day(m + timedelta(seconds=1), z) == date(2026, 12, 6)


# ---------------------------------------------------------------- travel and zone changes


def ans(wid, at, local_date=None, attempt=None):
    props = {"word_id": wid, "correct": True, "attempt_id": attempt or wid}
    if local_date:
        props["local_date"] = local_date
    return {"created_at": at, "props": props}


def test_answers_keep_the_date_they_were_given_when_the_learner_travels():
    # 23:00 on Dec 5 in New York = 04:00 Dec 6 in London. Stamped Dec 5 at answer time.
    at = datetime(2026, 12, 6, 4, 0, tzinfo=UTC)
    e = ans("a", at, local_date="2026-12-05")
    assert dp.event_local_day(e, ZoneInfo("Europe/London")) == date(2026, 12, 5)
    assert dp.event_local_day(ans("a", at), ZoneInfo("Europe/London")) == date(2026, 12, 6)   # unstamped legacy event
    counts = dp.distinct_words_by_day([e], ZoneInfo("Europe/London"))
    assert counts == {date(2026, 12, 5): 1}


def test_flying_east_continues_the_streak_without_a_double_count():
    # Studied Dec 5 in New York; lands in London when it is already Dec 6 there.
    s = dp.next_streak(3, 3, "2026-12-05", date(2026, 12, 6), True)
    assert s == (4, 4, "2026-12-06")
    assert dp.next_streak(*s, date(2026, 12, 6), True) == s


def test_flying_west_across_midnight_neither_resets_nor_double_counts():
    # Studied Dec 6 in London (counted), flies to New York where it is still Dec 5.
    assert dp.next_streak(4, 4, "2026-12-06", date(2026, 12, 5), True) == (4, 4, "2026-12-06")
    assert dp.current_streak(4, "2026-12-06", date(2026, 12, 5)) == 4
    # Next New York day (Dec 6) is the already-counted day: still no double count.
    assert dp.next_streak(4, 4, "2026-12-06", date(2026, 12, 6), True) == (4, 4, "2026-12-06")


def test_same_local_date_after_a_zone_change_reuses_the_same_plan():
    day = date(2026, 12, 6)
    plan = {"version": dp.PLAN_VERSION, "date": day.isoformat(), "activities": [{"id": "new", "word_ids": ["a"]}]}
    events = [{"created_at": datetime(2026, 12, 6, 8, tzinfo=UTC), "props": {"plan_date": "2026-12-06", "plan": plan}}]
    # 08:00 UTC is Dec 6 in both New York (03:00) and London (08:00): same plan, no second one.
    for zone in ("America/New_York", "Europe/London"):
        today = dp.local_day(datetime(2026, 12, 6, 9, tzinfo=UTC), ZoneInfo(zone))
        assert dp.pick_stored_plan(events, today) is plan


def test_manual_zone_overrides_the_device_for_every_calculation():
    prefs = {"timezone": "Asia/Singapore", "timezone_mode": "manual"}
    source, zone, offset, _ = pf.learning_clock(prefs, "America/Los_Angeles", 480)
    tz, label = dp.resolve_tz(zone, offset)
    at = datetime(2026, 12, 6, 20, tzinfo=UTC)      # Dec 7 04:00 in Singapore, Dec 6 12:00 in LA
    assert (source, label, dp.local_day(at, tz)) == ("manual", "Asia/Singapore", date(2026, 12, 7))


# ---------------------------------------------------------------- regional English


def test_spelling_variants_are_the_same_word():
    info = ev.regional_info("Colour")
    assert info["entries"][0]["kind"] == "spelling"
    assert info["entries"][0]["forms"]["american"] == "color"
    assert ev.spelling_for("color", "british") == "colour"
    assert ev.spelling_for("colour", "american") == "color"
    assert ev.spelling_for("organise", "canadian") == "organize"
    assert ev.spelling_for("color", "international") == "color"      # international keeps the stored form
    assert ev.spelling_for("abate", "british") == "abate"


def test_vocabulary_pairs_are_labelled_as_regional_not_wrong():
    for us, uk in [("apartment", "flat"), ("elevator", "lift"), ("vacation", "holiday"),
                   ("truck", "lorry"), ("sidewalk", "pavement")]:
        for w in (us, uk):
            e = next(x for x in ev.regional_info(w)["entries"] if x["kind"] == "vocabulary")
            assert e["forms"] == {"american": us, "british": uk}
    assert ev.spelling_for("apartment", "british") == "apartment"   # vocabulary is never auto-replaced


def test_one_form_can_have_both_a_spelling_and_a_vocabulary_note():
    kinds = sorted(e["kind"] for e in ev.regional_info("check")["entries"])
    assert kinds == ["spelling", "vocabulary"]


def test_dataset_integrity():
    seen = set()
    for row in ev.SPELLING:
        us, uk = row[0], row[1]
        assert us != uk and us.islower() and uk.islower()
        assert (us, uk) not in seen
        seen.add((us, uk))
    for us, uk, _ in ev.VOCABULARY:
        assert us != uk and us == us.lower() or "'" in uk
    assert ev.accent_for("american") == "us" and ev.accent_for("british") == "uk"
    assert ev.accent_for("australian") is None and ev.accent_for("international") is None



# ---------------------------------------------------------------- acceptance scenario and data safety

ROOT = os.path.join(os.path.dirname(__file__), "..", "..")


def test_germany_english_interface_german_explanations_american_english_berlin():
    combo = {"country_code": "DE", "interface_locale": "en", "explanation_language": "de",
             "learning_language": "en", "english_variant": "american",
             "timezone_mode": "manual", "timezone": "Europe/Berlin"}
    p = pf.merged({}, pf.validate_patch(combo))
    for k, v in combo.items():
        assert p[k] == v, k
    # Each later change touches only its own field.
    for change in ({"country_code": "AT"}, {"interface_locale": "fr"}, {"english_variant": "british"}):
        p2 = pf.merged(p, pf.validate_patch(change))
        assert {k: p2[k] for k in combo} == {**{k: p[k] for k in combo}, **change}


def test_migrations_010_and_011_are_additive():
    for name in ("010_password_reset_tokens.sql", "011_profile_preferences.sql"):
        sql = open(os.path.join(os.path.dirname(__file__), "..", "migrations", name)).read()
        code = "\n".join(l.split("--", 1)[0] for l in sql.splitlines()).upper()
        # Statements, not clauses: "ON DELETE CASCADE" in a foreign key is not a data change.
        statements = [st.strip() for st in code.split(";") if st.strip()]
        for st in statements:
            assert st.startswith(("CREATE TABLE IF NOT EXISTS", "CREATE INDEX IF NOT EXISTS", "COMMENT ON",
                                  "ALTER TABLE", "REVOKE")), (name, st[:60])
            if st.startswith("ALTER TABLE"):
                assert ("ADD COLUMN IF NOT EXISTS" in st or "ENABLE ROW LEVEL SECURITY" in st), (name, st[:80])
            for bad in ("DROP ", "TRUNCATE", "RENAME ", "ALTER COLUMN"):
                assert bad not in st, (name, bad)
    sql11 = open(os.path.join(os.path.dirname(__file__), "..", "migrations", "011_profile_preferences.sql")).read()
    assert "ADD COLUMN IF NOT EXISTS preferences JSONB NOT NULL DEFAULT '{}'::jsonb" in sql11


def test_documented_counts_match_the_datasets():
    doc = open(os.path.join(ROOT, "docs", "INTERNATIONAL.md")).read()
    assert f"{len(ev.SPELLING)} spelling variants" in doc, len(ev.SPELLING)
    assert f"{len(ev.VOCABULARY)} US/UK vocabulary pairs" in doc, len(ev.VOCABULARY)
    assert f"{len(pf.COUNTRY_CODES)} countries and territories" in doc
    assert (len(ev.SPELLING), len(ev.VOCABULARY), len(pf.ISO_COUNTRY_CODES), len(pf.COUNTRY_CODES)) == (34, 48, 249, 250)


def test_vocabulary_pairs_are_unique_and_never_clash_with_spellings():
    pairs = [(us, uk) for us, uk, _ in ev.VOCABULARY]
    assert len(pairs) == len(set(pairs))
    spelling_pairs = {(r[0], r[1]) for r in ev.SPELLING}
    assert not spelling_pairs & set(pairs)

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
