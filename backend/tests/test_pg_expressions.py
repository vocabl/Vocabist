"""Migration 023 in real PostgreSQL: words.entry_type and expression fields (existing rows
stay 'word', constraints), word_comparisons (RLS, no client access, REVIEW default),
set_comparison_status (status + audit in one transaction), scenarios.response_tasks and
the 'meeting_people' category, idempotence. Runs only in CI."""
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
MIGRATION = os.path.join(os.path.dirname(HERE), "migrations", "023_expressions_and_comparisons.sql")
SIG = "public.set_comparison_status(text, text, text, text, jsonb, text)"


@pytest.fixture(scope="module")
def pg():
    from pg_allowance_worker import connect
    conn = connect(_safe_dsn())
    with conn.cursor() as c:
        c.execute(open(MIGRATION).read())
    yield conn
    conn.close()


def new_word(pg, **cols):
    wid = "ex_" + uuid.uuid4().hex[:8]
    keys = ["id", "headword", "canonical_key", "status"] + list(cols)
    vals = [wid, wid, wid, "REVIEW"] + [json.dumps(v) if isinstance(v, (dict, list)) else v for v in cols.values()]
    with pg.cursor() as c:
        c.execute(f"INSERT INTO public.words ({', '.join(keys)}) VALUES ({', '.join(['%s'] * len(keys))})", vals)
    return wid


def test_idempotent_and_server_only(pg):
    snap = lambda: (one(pg, "SELECT count(*) FROM pg_constraint WHERE conname LIKE 'words_%%' OR conname LIKE "  # noqa: E731
                            "'scenarios_%%'"),
                    one(pg, "SELECT count(*) FROM pg_indexes WHERE tablename IN ('words','word_comparisons')"))
    before = snap()
    with pg.cursor() as c:
        c.execute(open(MIGRATION).read())
    assert snap() == before
    assert one(pg, "SELECT relrowsecurity FROM pg_class WHERE relname = 'word_comparisons'") is True
    for role in ("anon", "authenticated"):
        for priv in ("SELECT", "INSERT", "UPDATE", "DELETE"):
            assert one(pg, "SELECT has_table_privilege(%s, 'public.word_comparisons', %s)", role, priv) is False
        assert one(pg, "SELECT has_function_privilege(%s, %s, 'EXECUTE')", role, SIG) is False
    assert one(pg, "SELECT has_function_privilege('service_role', %s, 'EXECUTE')", SIG) is True


def test_existing_words_stay_words_and_expression_constraints(pg):
    import psycopg2
    wid = new_word(pg)
    assert one(pg, "SELECT entry_type FROM public.words WHERE id = %s", wid) == "word"
    assert one(pg, "SELECT practice_items FROM public.words WHERE id = %s", wid) == {}
    pv = new_word(pg, entry_type="phrasal_verb", phrasal={"verb": "put", "particles": ["off"]},
                  practice_items={"order": {"options": ["a", "b"], "answer": 0}})
    assert one(pg, "SELECT phrasal->>'verb' FROM public.words WHERE id = %s", pv) == "put"
    for bad in ({"entry_type": "slang"}, {"entry_type": "idiom", "phrasal": {"verb": "x"}},
                {"regional_notes": {"not": "an array"}}, {"practice_items": ["not", "an", "object"]}):
        with pytest.raises(psycopg2.Error):
            new_word(pg, **bad)


def test_comparison_lifecycle_and_audit(pg):
    import psycopg2
    cid = "cmp-" + uuid.uuid4().hex[:8]
    with pg.cursor() as c:
        c.execute("INSERT INTO public.word_comparisons (id, title, level, headwords, summary, items) "
                  "VALUES (%s, 'Say or tell?', 'A2', '[\"say\",\"tell\"]', 'Tell needs a person.', '[]')", (cid,))
    assert one(pg, "SELECT status FROM public.word_comparisons WHERE id = %s", cid) == "REVIEW"
    with pytest.raises(psycopg2.Error):
        with pg.cursor() as c:
            c.execute("INSERT INTO public.word_comparisons (id, title, level, headwords, summary, items) "
                      "VALUES ('cmp-one', 'One', 'A2', '[\"say\"]', 'Only one headword.', '[]')")

    def st(to, expected=None):
        with pg.cursor() as c:
            c.execute("SELECT public.set_comparison_status(%s, %s, %s, %s, %s::jsonb, %s)",
                      (cid, to, "admin-1", "ok", json.dumps({"reviewed": True}), expected))
            return c.fetchone()[0]
    assert st("PUBLISHED", "REVIEW")["status"] == "changed"
    assert one(pg, "SELECT reviewed_by FROM public.word_comparisons WHERE id = %s", cid) == "admin-1"
    assert st("ARCHIVED", "REVIEW")["status"] == "conflict"
    assert st("PUBLISHED")["status"] == "unchanged"
    assert st("ARCHIVED")["status"] == "changed"
    assert one(pg, "SELECT count(*) FROM public.content_audit_log WHERE word_id = %s", "comparison:" + cid) == 2
    with pytest.raises(psycopg2.Error):
        st("GONE")


def test_scenarios_accept_reply_tasks_and_meeting_people(pg):
    import psycopg2
    sid = "scn-" + uuid.uuid4().hex[:8]
    with pg.cursor() as c:
        c.execute("INSERT INTO public.scenarios (id, title, category, level, objective, context, response_tasks) "
                  "VALUES (%s, 'Meet', 'meeting_people', 'A2', 'objective text', 'context text', %s::jsonb)",
                  (sid, json.dumps([{"turn": "Hi", "prompt": "Reply", "target": "nice to meet you",
                                     "model_answer": "Nice to meet you."}])))
    assert one(pg, "SELECT jsonb_array_length(response_tasks) FROM public.scenarios WHERE id = %s", sid) == 1
    with pytest.raises(psycopg2.Error):
        with pg.cursor() as c:
            c.execute("UPDATE public.scenarios SET response_tasks = '{}'::jsonb WHERE id = %s", (sid,))
