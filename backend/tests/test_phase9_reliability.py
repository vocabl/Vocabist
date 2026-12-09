"""Phase 9 (performance and reliability), no network and no database:

- events are read in keyset pages, so a learner with more events than PostgREST returns per
  request (1000 on Supabase) is not silently truncated to an arbitrary subset;
- a learner's search text cannot change the PostgREST filter, and filter values are quoted;
- in-process dicts have ceilings and evict the oldest entries instead of clearing everything;
- bcrypt runs in a worker thread, so other requests are not stalled while a password is checked;
- /words reads progress only for the words on the page;
- PDF parsing runs off the event loop.
Measurements appear in pytest's warnings summary (and the GitHub job summary when GITHUB_STEP_SUMMARY is set)."""
import asyncio
import os
import sys
import time
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest  # noqa: E402

import process_state as ps  # noqa: E402

BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class Measurement(UserWarning):
    """A measured number, shown in pytest's warnings summary so CI logs keep it."""


def _summary(line: str) -> None:
    import warnings
    warnings.warn(line, Measurement)
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if path:
        with open(path, "a") as fh:
            fh.write(line + "\n")


def _src(name: str) -> str:
    with open(os.path.join(BACKEND, name)) as fh:
        return fh.read()


# --------------------------------------------------------------------------- bounded state
def test_bounded_put_evicts_oldest_and_refreshes_recency():
    d = {}
    for i in range(5):
        ps.bounded_put(d, i, i, 3)
    assert list(d) == [2, 3, 4]
    ps.bounded_put(d, 2, "again", 3)              # refreshed: now the newest
    ps.bounded_put(d, 5, 5, 3)
    assert list(d) == [4, 2, 5] and d[2] == "again"


def test_prune_unlocked_never_drops_a_held_lock():
    async def run():
        locks = {i: asyncio.Lock() for i in range(5)}
        await locks[1].acquire()
        ps.prune_unlocked(locks, 3)
        assert list(locks) == [1]
        ps.prune_unlocked(locks, 3)               # under the ceiling: untouched
        assert list(locks) == [1]
    asyncio.run(run())


def test_hit_dicts_forget_inactive_users_first():
    d = {}
    now = 10_000.0
    ps.record_hits(d, "old", [now - 4000], 2, now)          # outside the hour
    ps.record_hits(d, "active", [now - 10], 2, now)
    ps.record_hits(d, "new", [now], 2, now)
    assert set(d) == {"active", "new"}                       # the active user's limit is kept
    assert ps.window_hits(d, "active", now) == [now - 10]
    assert ps.window_hits(d, "old", now) == []


def test_server_uses_the_ceilings_everywhere():
    s = _src("server.py")
    assert "_RECENT_ATTEMPTS.clear()" not in s
    for name in ("_COMPLETED_SESSIONS", "_AUDIO_URL_CHECKS", "_speak_results", "_RECENT_ATTEMPTS"):
        assert f"bounded_put({name}," in s, name
    for name in ("_speak_hits", "_reply_hits", "_sentence_hits", "_translate_hits"):
        assert f"record_hits({name}," in s, name
    for direct in ("_speak_hits[uid] =", "_reply_hits[uid] =", '_sentence_hits[user["user_id"]] =',
                   "_translate_hits[user_id] =", "_speak_results[key] =", "_COMPLETED_SESSIONS[(uid, sid)] =",
                   "_AUDIO_URL_CHECKS[url] ="):
        assert direct not in s, direct


# --------------------------------------------------------------------------- event paging
class _Q:
    """Just enough of the postgrest query builder for get_events_since."""

    def __init__(self, rows, log):
        self.rows, self.log, self.f, self._limit, self._gt = rows, log, {}, None, None

    def select(self, *_a, **_k): return self
    def eq(self, k, v): self.f[k] = v; return self
    def gte(self, k, v): self.f["since"] = v; return self
    def gt(self, k, v): self._gt = v; return self
    def order(self, k, desc=False): assert k == "id"; return self
    def limit(self, n): self._limit = n; return self

    async def execute(self):
        rows = [r for r in self.rows if r["event"] == self.f["event"] and r["user_id"] == self.f["user_id"]
                and r["created_at"] >= self.f["since"] and (self._gt is None or r["id"] > self._gt)]
        rows.sort(key=lambda r: r["id"])
        self.log.append(len(rows[: min(self._limit, 1000)]))
        return type("R", (), {"data": rows[: min(self._limit, 1000)]})()     # PostgREST max-rows 1000


class _SB:
    def __init__(self, rows):
        self.rows, self.log = rows, []

    def table(self, name):
        assert name == "analytics_events"
        return _Q(self.rows, self.log)


def _repo(rows):
    pytest.importorskip("supabase")
    from db.supabase_repo import SupabaseRepository
    r = SupabaseRepository.__new__(SupabaseRepository)
    sb = _SB(rows)

    async def client():
        return sb
    r._client = client
    return r, sb


def test_events_are_read_in_pages_not_truncated():
    since = datetime(2026, 12, 1, tzinfo=timezone.utc)
    rows = [{"id": i, "user_id": "u1", "event": "answer_submitted", "props": {"n": i},
             "created_at": (since + timedelta(seconds=i)).isoformat()} for i in range(1, 2501)]
    rows += [{"id": 5000 + i, "user_id": "u2", "event": "answer_submitted", "props": {},
              "created_at": since.isoformat()} for i in range(10)]
    repo, sb = _repo(rows)
    t = time.perf_counter()
    got = asyncio.run(repo.get_events_since("u1", "answer_submitted", since))
    ms = (time.perf_counter() - t) * 1000
    assert len(got) == 2500 and sb.log == [1000, 1000, 500]          # before: one request, 1000 arbitrary rows
    assert [e["props"]["n"] for e in got] == list(range(1, 2501))     # each event once, in order
    _summary(f"- get_events_since: 2,500 events read in {len(sb.log)} pages ({ms:.1f} ms with a fake client); "
             "before Phase 9 one request returned at most 1,000, in no defined order")


def test_events_paging_has_a_ceiling(monkeypatch):
    since = datetime(2026, 12, 1, tzinfo=timezone.utc)
    rows = [{"id": i, "user_id": "u1", "event": "e", "props": {}, "created_at": since.isoformat()} for i in range(1, 3001)]
    repo, sb = _repo(rows)
    monkeypatch.setattr(type(repo), "EVENTS_MAX_ROWS", 2000)
    assert len(asyncio.run(repo.get_events_since("u1", "e", since))) == 2000 and len(sb.log) == 2


# --------------------------------------------------------------------------- PostgREST filters
def _filters():
    pytest.importorskip("supabase")
    from db import supabase_repo
    return supabase_repo


def test_search_text_cannot_change_the_filter():
    sr = _filters()
    assert sr.postgrest_search_term("a,status.eq.DRAFT") == "a status.eq.DRAFT"
    assert sr.postgrest_search_term("x),or(id.eq.1") == "x or id.eq.1"
    assert sr.postgrest_search_term('"quoted" back\\slash: 100%_*') == "quoted back slash 100"
    assert sr.postgrest_search_term("  look   up ") == "look up"
    assert sr.postgrest_search_term(",,,") == "" and sr.postgrest_search_term(None) == ""
    assert len(sr.postgrest_search_term("a" * 500)) == 80
    assert sr.postgrest_search_term("don't well-known café") == "don't well-known café"


def test_filter_values_are_quoted():
    sr = _filters()
    assert sr.pgrst_quote("by and large") == '"by and large"'
    assert sr.pgrst_quote('say "hi", then') == '"say \\"hi\\", then"'
    assert sr.pgrst_quote("a\\b") == '"a\\\\b"'


# --------------------------------------------------------------------------- bcrypt off the loop
def test_password_checks_do_not_stall_other_requests():
    pytest.importorskip("bcrypt")
    import passwords as pw
    h = pw.hash_password("correct horse battery")

    async def max_gap(check):
        gaps, stop = [], asyncio.Event()

        async def ticker():
            last = time.perf_counter()
            while not stop.is_set():
                await asyncio.sleep(0.005)
                now = time.perf_counter()
                gaps.append(now - last)
                last = now
        task = asyncio.create_task(ticker())
        await asyncio.sleep(0.02)
        t = time.perf_counter()
        ok = await check()
        took = time.perf_counter() - t
        stop.set()
        await task
        return ok, took, max(gaps)

    async def blocking():
        return pw.verify_password("correct horse battery", h)

    ok1, took1, gap1 = asyncio.run(max_gap(blocking))
    ok2, took2, gap2 = asyncio.run(max_gap(lambda: pw.verify_password_async("correct horse battery", h)))
    assert ok1 and ok2
    assert gap1 >= took1 * 0.8                  # before: the loop stops for the whole check
    assert gap2 < max(0.1, took2 * 0.5)         # after: other work keeps running
    _summary(f"- bcrypt verify (cost {pw.BCRYPT_ROUNDS}): {took1 * 1000:.0f} ms; longest event-loop stall "
             f"{gap1 * 1000:.0f} ms when called directly, {gap2 * 1000:.0f} ms in a worker thread")


def test_handlers_use_the_threaded_password_functions():
    import re
    s = _src("server.py") + _src("password_reset.py")
    assert not re.search(r"(?<![\w.])(hash_password|verify_password)\(", s)       # no direct bcrypt call
    assert s.count("await verify_password_async(") == 3 and s.count("await hash_password_async(") == 3


# --------------------------------------------------------------------------- request work
def test_words_list_reads_progress_for_the_page_only_and_pdf_parsing_is_threaded():
    s = _src("server.py")
    body = s[s.index('@api.get("/words")'):s.index('@api.get("/words")') + 1600]
    assert "find_progress_by_words(user[\"user_id\"], ids)" in body and "get_all_progress" not in body
    pdf = s[s.index('@api.post("/extract-pdf"'):s.index('@api.post("/practice/build")')]
    assert "asyncio.to_thread(_pdf_text)" in pdf and "PDF_PARSE_TIMEOUT_S" in pdf
