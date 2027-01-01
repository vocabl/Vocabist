"""Daily Treasure Hunt: one UTC instant per request.

Before this fix the day key, the seed and the reset time came from three separate clock reads,
so a request at 00:00 UTC could return one day's key with the next day's reset (or words). Each
test drives the clock explicitly: `now=` for the pure functions, a scripted clock for the
session stores.
"""
import asyncio
import os
import sys
from datetime import datetime, timedelta, timezone

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import games  # noqa: E402
import games_repo as gr  # noqa: E402
from games import GameStore, daily_window_utc, generate_validated_game_payload, utc_instant  # noqa: E402

UTC = timezone.utc
IST = timezone(timedelta(hours=5, minutes=30))
PST = timezone(timedelta(hours=-8))


def _dth(now):
    p, k = generate_validated_game_payload("daily_treasure_hunt", difficulty="medium", now=now)
    return p, k


def _words(p):
    return [t["word_id"] for t in p["treasures"]]


def _reset_matches_key(p):
    day = datetime.strptime(p["daily_key_utc"], "%Y-%m-%d").replace(tzinfo=UTC)
    return p["reset_at_utc"] == (day + timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%SZ")


@pytest.mark.parametrize("now,key,reset", [
    (datetime(2027, 1, 1, 23, 59, 59, 999000, tzinfo=UTC), "2027-01-01", "2027-01-02T00:00:00Z"),   # 1
    (datetime(2027, 1, 2, 0, 0, 0, tzinfo=UTC), "2027-01-02", "2027-01-03T00:00:00Z"),              # 2
    (datetime(2027, 1, 2, 0, 0, 0, 1000, tzinfo=UTC), "2027-01-02", "2027-01-03T00:00:00Z"),        # 3
    (datetime(2027, 12, 31, 23, 59, 59, 999999, tzinfo=UTC), "2027-12-31", "2028-01-01T00:00:00Z"), # year end
    (datetime(2028, 2, 28, 12, 0, tzinfo=UTC), "2028-02-28", "2028-02-29T00:00:00Z"),               # leap year
])
def test_boundary_instants(now, key, reset):
    assert daily_window_utc(now) == (key, reset)
    p, _ = _dth(now)
    assert (p["daily_key_utc"], p["reset_at_utc"]) == (key, reset)
    assert _reset_matches_key(p)                                                                   # 6
    assert all(t["item_id"].startswith(f"th_{key}_") for t in p["treasures"])


class ScriptedClock(datetime):
    """games.datetime stand-in: each now() returns the next scripted instant (the last repeats)."""
    script = []
    calls = 0

    @classmethod
    def now(cls, tz=None):
        i = min(cls.calls, len(cls.script) - 1)
        cls.calls += 1
        t = cls.script[i]
        return t.astimezone(tz) if tz else t.replace(tzinfo=None)


@pytest.fixture
def crossing_midnight(monkeypatch):
    """The clock moves from 23:59:59.999 to 00:00:00.001 UTC after the first read."""
    ScriptedClock.script = [datetime(2027, 1, 1, 23, 59, 59, 999000, tzinfo=UTC),
                            datetime(2027, 1, 2, 0, 0, 0, 1000, tzinfo=UTC)]
    ScriptedClock.calls = 0
    monkeypatch.setattr(games, "datetime", ScriptedClock)
    monkeypatch.setattr(gr, "datetime", ScriptedClock)
    return ScriptedClock


def test_request_crossing_midnight_uses_one_instant(crossing_midnight):                         # 4
    p, k = generate_validated_game_payload("daily_treasure_hunt", difficulty="medium")
    assert crossing_midnight.calls == 1                      # read once for the whole request
    assert p["daily_key_utc"] == "2027-01-01" and p["reset_at_utc"] == "2027-01-02T00:00:00Z"
    assert _reset_matches_key(p)
    expected, _ = _dth(datetime(2027, 1, 1, 12, 0, tzinfo=UTC))
    assert _words(p) == _words(expected)                     # the words are Jan 1's, not Jan 2's


def test_session_store_crossing_midnight_keeps_started_at_on_the_same_day(crossing_midnight):
    s = GameStore().create_session("u-mid", "daily_treasure_hunt", difficulty="medium")
    assert s["payload"]["daily_key_utc"] == "2027-01-01"
    assert s["payload"]["reset_at_utc"] == "2027-01-02T00:00:00Z"
    assert s["started_at"].startswith("2027-01-01T23:59:59.999")


def test_supabase_repo_passes_its_instant(monkeypatch):
    """games_repo reads the clock once and hands the same instant to the generator."""
    seen = {}
    real = games.generate_validated_game_payload

    def spy(*a, **kw):
        seen["now"] = kw.get("now")
        return real(*a, **kw)
    monkeypatch.setattr(games, "generate_validated_game_payload", spy)
    fixed = datetime(2027, 1, 1, 23, 59, 59, 999000, tzinfo=UTC)
    monkeypatch.setattr(gr, "_now_dt", lambda: fixed)

    class Table:
        def __init__(self):
            self.rows = []

        def insert(self, row):
            self.rows.append(row)
            return self

        def select(self, *a, **k):
            return self

        def eq(self, *a, **k):
            return self

        def order(self, *a, **k):
            return self

        def limit(self, *a, **k):
            return self

        def range(self, *a, **k):
            return self

        async def execute(self):
            from types import SimpleNamespace
            return SimpleNamespace(data=[])

    table = Table()

    class SB:
        def table(self, name):
            return table

    repo = gr.SupabaseGameRepository.__new__(gr.SupabaseGameRepository)
    repo._rates = type("R", (), {"allow_session": lambda self, u: True})()
    repo.persistence_mode = "supabase"

    async def _sb():
        return SB()
    repo._sb = _sb

    async def _list(*a, **k):
        return []
    repo.list_sessions = _list
    asyncio.run(repo.create_session("u-sb", "daily_treasure_hunt", difficulty="medium"))
    assert seen["now"] == fixed
    row = table.rows[0]
    assert row["started_at"] == fixed.isoformat()
    assert row["payload"]["daily_key_utc"] == "2027-01-01" and row["payload"]["reset_at_utc"] == "2027-01-02T00:00:00Z"


def test_repeated_requests_same_utc_day_are_identical():                                        # 5
    day = [datetime(2027, 3, 4, h, m, tzinfo=UTC) for h, m in ((0, 0), (6, 30), (12, 0), (23, 59))]
    results = [_dth(t)[0] for t in day]
    assert len({r["daily_key_utc"] for r in results}) == 1
    assert len({r["reset_at_utc"] for r in results}) == 1
    assert all(_words(r) == _words(results[0]) for r in results)


def test_consecutive_utc_days_have_different_keys_and_words():                                  # 7
    days = [_dth(datetime(2027, 3, d, 12, 0, tzinfo=UTC))[0] for d in range(1, 8)]
    keys = [d["daily_key_utc"] for d in days]
    assert keys == [f"2027-03-0{d}" for d in range(1, 8)]
    for a, b in zip(days, days[1:]):
        assert _words(a) != _words(b)


def test_timezone_independent():                                                                # 8
    instant = datetime(2027, 1, 1, 20, 0, tzinfo=UTC)          # 01:30 on Jan 2 in India, 12:00 Jan 1 in PST
    for t in (instant, instant.astimezone(IST), instant.astimezone(PST)):
        p, _ = _dth(t)
        assert (p["daily_key_utc"], p["reset_at_utc"]) == ("2027-01-01", "2027-01-02T00:00:00Z")
    # a naive datetime is taken as UTC, never as the server's local time
    assert utc_instant(datetime(2027, 1, 1, 23, 0)) == datetime(2027, 1, 1, 23, 0, tzinfo=UTC)
    assert utc_instant(datetime(2027, 1, 2, 4, 0, tzinfo=IST)) == datetime(2027, 1, 1, 22, 30, tzinfo=UTC)


def test_answers_duplicates_idempotency_xp_and_fsrs_unchanged():
    store = GameStore()
    s = store.create_session("u-dth", "daily_treasure_hunt", difficulty="medium")
    items = s["payload"]["treasures"]
    keys = store._answer_keys[s["id"]]["items"]
    hw = [keys[t["item_id"]]["headword"] for t in items]
    wrong = store.submit_attempt("u-dth", s["id"], item_id=items[0]["item_id"], answer=hw[0][:-1], response_ms=300)
    assert wrong["correct"] is False
    with pytest.raises(ValueError, match="duplicate_item_submission"):
        store.submit_attempt("u-dth", s["id"], item_id=items[0]["item_id"], answer=hw[0], response_ms=300)
    ok = store.submit_attempt("u-dth", s["id"], item_id=items[1]["item_id"], answer=f"  {hw[1].upper()} ", response_ms=300)
    assert ok["correct"] is True
    assert wrong.get("xp_awarded", 0) == 0 and ok.get("xp_awarded", 0) == 0
    assert s["fsrs_mastery_modified"] is False

    async def replay():
        repo = gr.InMemoryGameRepository()
        sess = await repo.create_session("u-idem", "daily_treasure_hunt", difficulty="medium", raw_words=[])
        iid = sess["payload"]["treasures"][0]["item_id"]
        a = await repo.submit_attempt("u-idem", sess["id"], item_id=iid, answer="x", response_ms=200, idempotency_key="k1")
        b = await repo.submit_attempt("u-idem", sess["id"], item_id=iid, answer="x", response_ms=200, idempotency_key="k1")
        return a, b
    a, b = asyncio.run(replay())
    assert b.get("idempotent_replay") is True                 # the stored result, no second attempt
    assert {k: v for k, v in b.items() if k != "idempotent_replay"} == a


def test_hub_reads_the_day_once(monkeypatch):
    ScriptedClock.script = [datetime(2027, 1, 1, 23, 59, 59, 999000, tzinfo=UTC),
                            datetime(2027, 1, 2, 0, 0, 0, 1000, tzinfo=UTC)]
    ScriptedClock.calls = 0
    store = GameStore()
    monkeypatch.setattr(games, "datetime", ScriptedClock)
    hub = store.get_hub("u-hub")
    keys = list(games.GAME_REGISTRY)
    jan1 = datetime(2027, 1, 1).date().toordinal()
    assert hub["daily_challenge"]["game_id"] == keys[(jan1 + 2) % len(keys)]
