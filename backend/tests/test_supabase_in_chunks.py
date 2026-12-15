"""SupabaseRepository id / headword lookups split a long IN list into chunks: the list travels in the
request URL and PostgREST caps a response at max-rows (often 1000). The admin view of the 1,152 Track B
words asks for all of them at once (admin_content_v2.stored)."""
import asyncio
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from db import supabase_repo as S  # noqa: E402

MAX_ROWS = 1000


class Query:
    def __init__(self, log, rows):
        self.log, self.rows, self.col, self.vals = log, rows, None, None

    def select(self, *_a, **_k):
        return self

    def in_(self, col, vals):
        self.col, self.vals = col, list(vals)
        return self

    async def execute(self):
        self.log.append(len(self.vals))
        url = "&".join(self.vals)
        assert len(url) < 8000, "IN list too long for one request URL"
        hit = [r for r in self.rows if r[self.col] in set(self.vals)][:MAX_ROWS]
        return type("R", (), {"data": hit})()


class Client:
    def __init__(self, rows):
        self.rows, self.log = rows, []

    def table(self, _name):
        return Query(self.log, self.rows)


def repo_with(rows):
    r = S.SupabaseRepository.__new__(S.SupabaseRepository)
    r._sb = Client(rows)
    return r


def test_long_id_list_is_fetched_in_chunks_and_nothing_is_lost():
    rows = [{"id": f"track-b-word-{i:05d}-long-slug", "headword": f"word {i}"} for i in range(1152)]
    repo = repo_with(rows)
    got = asyncio.run(repo.find_words_by_ids([r["id"] for r in rows] + [rows[0]["id"], ""]))
    assert sorted(w["id"] for w in got) == sorted(r["id"] for r in rows)
    assert max(repo._sb.log) <= S.SupabaseRepository.IN_CHUNK and len(repo._sb.log) == 8
    got = asyncio.run(repo.find_words_by_headwords([r["headword"] for r in rows[:300]]))
    assert len(got) == 300
    assert asyncio.run(repo.find_words_by_ids([])) == []


class PagedQuery:
    """table("words").select(..).order("id")[.eq][.gt].limit(n).execute(), capped at MAX_ROWS like PostgREST."""
    def __init__(self, rows, log):
        self.rows, self.log, self.filters, self.n = rows, log, [], None

    def select(self, *_a, **_k):
        return self

    def order(self, *_a, **_k):
        return self

    def eq(self, col, val):
        self.filters.append(lambda r: r.get(col) == val)
        return self

    def gt(self, col, val):
        self.filters.append(lambda r: r[col] > val)
        return self

    def limit(self, n):
        self.n = n
        return self

    async def execute(self):
        hit = sorted((r for r in self.rows if all(f(r) for f in self.filters)), key=lambda r: r["id"])
        self.log.append(1)
        return type("R", (), {"data": hit[:min(self.n or MAX_ROWS, MAX_ROWS)]})()


def test_published_words_are_read_in_pages_past_max_rows():
    rows = [{"id": f"w{i:05d}", "headword": f"w {i}", "status": "PUBLISHED" if i % 3 else "REVIEW"} for i in range(3600)]
    log = []
    repo = S.SupabaseRepository.__new__(S.SupabaseRepository)
    repo._sb = type("C", (), {"table": lambda self, _n: PagedQuery(rows, log)})()
    S._words_cache, S._words_cache_ts = None, None
    got = asyncio.run(repo.find_published_words())
    assert len(got) == 2400 and all(w["status"] == "PUBLISHED" for w in got) and len(log) == 4     # 3 full pages + empty
    S._words_cache, S._words_cache_ts = None, None
