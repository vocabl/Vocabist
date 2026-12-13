"""Embed 8B isolation design (docs/ai/design/embedding_v3_isolated_store.sql) against REAL PostgreSQL + pgvector.

Everything runs inside one transaction that is rolled back: no table, function or row is left behind. Verifies the
facts the audit relies on: a vector column refuses another dimension (no truncation, padding or mixing), the identity
is enforced by constraints and by the search function, pgvector's ANN index limits for 2048 and 4096 dimensions, and
exact-search latency and storage per vector (CI runner; not production). Runs only in CI (VOCABIST_PG_TEST_DSN)."""
import os
import random
import sys
import time
import warnings

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
BACKEND = os.path.dirname(HERE)
sys.path.insert(0, HERE)

from test_pg_new_word_allowance import DSN, _safe_dsn  # noqa: E402

pytestmark = pytest.mark.skipif(not DSN, reason="VOCABIST_PG_TEST_DSN not set (PostgreSQL tests run in CI)")
DESIGN = os.path.join(os.path.dirname(BACKEND), "docs", "ai", "design", "embedding_v3_isolated_store.sql")
E8B, V3 = "nvidia/nemotron-3.5-embed-8b", "v3"


def vec(dim, seed):
    rng = random.Random(seed)
    return "[" + ",".join(f"{rng.uniform(-1, 1):.5f}" for _ in range(dim)) + "]"


@pytest.fixture
def tx():
    import psycopg2
    conn = psycopg2.connect(_safe_dsn())
    conn.autocommit = False
    cur = conn.cursor()
    cur.execute("CREATE EXTENSION IF NOT EXISTS vector")
    cur.execute("SAVEPOINT start")
    yield conn, cur
    conn.rollback()                                   # nothing survives the test
    conn.close()


def fails(cur, sql, args=None):
    import psycopg2
    cur.execute("SAVEPOINT s")
    try:
        cur.execute(sql, args)
        cur.execute("RELEASE SAVEPOINT s")
        return None
    except psycopg2.Error as e:
        cur.execute("ROLLBACK TO SAVEPOINT s")
        return (e.pgerror or str(e)).strip().splitlines()[0]


def test_the_design_store_refuses_other_dimensions_and_identities(tx):
    conn, cur = tx
    cur.execute(open(DESIGN).read())
    ins = "INSERT INTO public.word_embeddings_v3 (word_id, embedding, embedding_model, embedding_version, source_hash) " \
          "VALUES (%s, %s::vector, %s, %s, 'h')"
    assert fails(cur, ins, ("w1", vec(4096, 1), E8B, V3)) is None
    assert "expected 4096 dimensions" in fails(cur, ins, ("w2", vec(2048, 2), E8B, V3))     # no padding
    assert "check constraint" in fails(cur, ins, ("w3", vec(4096, 3), "nvidia/nemotron-3.5-embed-1b", V3))
    assert "check constraint" in fails(cur, ins, ("w4", vec(4096, 4), E8B, "v2"))
    # the production-shaped 2048 column refuses a 4096 vector (no truncation into the Embed 1B space)
    cur.execute("CREATE TEMP TABLE prod_shape (embedding vector(2048))")
    assert "expected 2048 dimensions" in fails(cur, "INSERT INTO prod_shape VALUES (%s::vector)", (vec(4096, 5),))
    # the search function refuses any other identity, and a 2048 query
    assert "VOCABIST_EMBEDDING_IDENTITY" in fails(
        cur, "SELECT * FROM public.match_word_embeddings_v3(%s::vector, %s, %s)", (vec(4096, 6), "nvidia/nemotron-3.5-embed-1b", "v2"))
    assert "VOCABIST_EMBEDDING_DIMENSIONS" in fails(cur, "SELECT * FROM public.match_word_embeddings_v3(%s::vector, %s, %s)", (vec(2048, 7), E8B, V3))
    cur.execute("SELECT word_id FROM public.match_word_embeddings_v3(%s::vector, %s, %s, 1, -1.0)", (vec(4096, 1), E8B, V3))
    assert cur.fetchall() == [("w1",)]
    for role in ("anon", "authenticated"):
        cur.execute("SELECT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = %s)", (role,))
        if cur.fetchone()[0]:
            cur.execute("SELECT has_table_privilege(%s, 'public.word_embeddings_v3', 'SELECT')", (role,))
            assert cur.fetchone()[0] is False


def test_pgvector_ann_index_limits_for_2048_and_4096_dimensions(tx):
    """Facts for the design: which columns can have an HNSW index at all."""
    conn, cur = tx
    cur.execute("SELECT extversion FROM pg_extension WHERE extname = 'vector'")
    version = cur.fetchone()[0]
    out = {}
    for name, coltype, ops in (("vector(2048)", "vector(2048)", "vector_cosine_ops"),
                               ("vector(4096)", "vector(4096)", "vector_cosine_ops"),
                               ("halfvec(2048)", "halfvec(2048)", "halfvec_cosine_ops"),
                               ("halfvec(4096)", "halfvec(4096)", "halfvec_cosine_ops")):
        t = "ix_" + name.replace("(", "_").replace(")", "")
        assert fails(cur, f"CREATE TEMP TABLE {t} (e {coltype})") is None
        out[name] = fails(cur, f"CREATE INDEX ON {t} USING hnsw (e {ops})")
    warnings.warn(f"Measurement: pgvector {version} HNSW: " + "; ".join(
        f"{k}: {'ok' if v is None else v}" for k, v in out.items()))
    assert out["vector(2048)"] and "2000 dimensions" in out["vector(2048)"]      # production column: no HNSW
    assert out["vector(4096)"] and "2000 dimensions" in out["vector(4096)"]
    assert out["halfvec(2048)"] is None                                          # a 2048 halfvec copy could be indexed
    assert out["halfvec(4096)"] and "4000 dimensions" in out["halfvec(4096)"]    # a 4096 column can never be indexed


def test_exact_search_cost_and_storage_for_both_spaces(tx):
    conn, cur = tx
    n = 1000
    results = {}
    for dim in (2048, 4096):
        t = f"exact_{dim}"
        cur.execute(f"CREATE TEMP TABLE {t} (id INT, e vector({dim}))")
        cur.execute(f"INSERT INTO {t} SELECT g, (SELECT array_agg(random()::real - 0.5) FROM generate_series(1, {dim}) "
                    f"WHERE g > 0)::vector FROM generate_series(1, {n}) g")
        cur.execute(f"SELECT avg(pg_column_size(e))::int FROM {t}")
        size = cur.fetchone()[0]
        q = vec(dim, 42)
        times = []
        for _ in range(5):
            t0 = time.monotonic()
            cur.execute(f"SELECT id FROM {t} ORDER BY e <=> %s::vector LIMIT 10", (q,))
            assert len(cur.fetchall()) == 10
            times.append((time.monotonic() - t0) * 1000)
        results[dim] = (size, sorted(times)[2])
    warnings.warn("Measurement: exact cosine top-10 over 1,000 vectors (CI runner, not production): "
                  + "; ".join(f"{d} dims: {ms:.1f} ms median, {s} bytes per vector" for d, (s, ms) in results.items()))
    assert results[4096][0] > 1.9 * results[2048][0]             # storage doubles
