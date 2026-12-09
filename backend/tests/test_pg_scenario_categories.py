"""Proposed migration 026 in real PostgreSQL: before it, the scenarios table rejects the twelve
new Real-world English categories; after it, every category in scenarios.CATEGORIES is accepted,
an unknown one is still rejected, existing rows are untouched, and running it twice is safe.
Also stores one library situation and one comparison of each kind as REVIEW to prove the
records fit the tables (lengths, JSON shapes). Runs only in CI."""
import json
import os
import sys
import uuid

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

from test_pg_new_word_allowance import DSN, _safe_dsn, one  # noqa: E402

pytestmark = pytest.mark.skipif(not DSN, reason="VOCABIST_PG_TEST_DSN not set (PostgreSQL tests run in CI)")
MIGRATION = os.path.join(os.path.dirname(HERE), "migrations", "proposed", "026_scenario_categories.sql")


CREATED = {"scenarios": [], "word_comparisons": []}


@pytest.fixture(scope="module")
def pg():
    from pg_allowance_worker import connect
    conn = connect(_safe_dsn())
    yield conn
    # Later test modules re-run migrations 022/023, whose narrower CHECK would fail on rows left
    # in the new categories: remove every row this module created.
    with conn.cursor() as c:
        for table, ids in CREATED.items():
            if ids:
                c.execute(f"DELETE FROM public.{table} WHERE id = ANY(%s)", (ids,))
    conn.close()


def _insert(pg, sid, category, **over):
    row = {"id": sid, "title": "A test situation", "category": category, "level": "B1",
           "objective": "Practise a test.", "context": "A short context.", **over}
    cols = list(row)
    vals = [json.dumps(v) if isinstance(v, (list, dict)) else v for v in row.values()]
    with pg.cursor() as c:
        c.execute(f"INSERT INTO public.scenarios ({', '.join(cols)}) VALUES ({', '.join(['%s'] * len(cols))})", vals)
    CREATED["scenarios"].append(sid)


def _constraint(pg):
    return one(pg, "SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conname = 'scenarios_category_check'")


def test_before_and_after_migration_026(pg):
    import psycopg2
    import scenarios as sc
    old_id = "pg-old-" + uuid.uuid4().hex[:8]
    _insert(pg, old_id, "everyday")
    if "hotels" not in _constraint(pg):                        # a fresh CI database: 026 not applied yet
        with pytest.raises(psycopg2.errors.CheckViolation):
            _insert(pg, "pg-new-" + uuid.uuid4().hex[:8], "hotels")
    with pg.cursor() as c:
        c.execute(open(MIGRATION).read())
        c.execute(open(MIGRATION).read())                       # safe to run twice
    for cat in sc.CATEGORIES:
        _insert(pg, f"pg-{cat.replace('_', '-')}-{uuid.uuid4().hex[:6]}", cat)
    with pytest.raises(psycopg2.errors.CheckViolation):
        _insert(pg, "pg-bad-" + uuid.uuid4().hex[:8], "not_a_category")
    assert one(pg, "SELECT category FROM public.scenarios WHERE id = %s", old_id) == "everyday"


def test_library_records_fit_the_tables(pg):
    from content_batches import library_records
    from content_batches.library import comparison_category
    seen = set()
    with pg.cursor() as c:
        c.execute(open(MIGRATION).read())
        for _, s in library_records("scenarios"):
            if s["category"] in seen:
                continue
            seen.add(s["category"])
            row = {k: s[k] for k in ("id", "title", "category", "level", "objective", "context", "dialogue", "questions",
                                     "vocabulary", "key_expressions", "regional_notes", "writing_task", "response_tasks")}
            row["id"] = row["id"][:70] + "-" + uuid.uuid4().hex[:6]
            _insert(pg, row.pop("id"), row.pop("category"), status="REVIEW", provenance="AI_GENERATED", **row)
        kinds = set()
        for _, cmp in library_records("comparisons"):
            k = comparison_category(cmp)
            if k in kinds:
                continue
            kinds.add(k)
            cid = cmp["id"][:70] + "-" + uuid.uuid4().hex[:6]
            c.execute("INSERT INTO public.word_comparisons (id, title, level, headwords, summary, items, typical_errors, "
                      "questions, regional_notes, status, provenance) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, 'REVIEW', "
                      "'AI_GENERATED')",
                      (cid, cmp["title"], cmp["level"], json.dumps(cmp["headwords"]), cmp["summary"], json.dumps(cmp["items"]),
                       json.dumps(cmp["typical_errors"]), json.dumps(cmp["questions"]), json.dumps(cmp["regional_notes"])))
            CREATED["word_comparisons"].append(cid)
    assert len(seen) >= 20 and len(kinds) == 7
