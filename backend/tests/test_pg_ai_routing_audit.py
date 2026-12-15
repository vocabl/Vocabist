"""prod_migrate jobs-audit, AI section (migration 029 state): read-only counts of the vocabulary-generation
routing override, model flags, calls per model since the PR #13 deploy and reservation states. Built from
the real migrations on the local test server (never production)."""
import json
import os
import shutil
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "tools"), str(HERE.parent)]
needs_pg = pytest.mark.skipif(not os.environ.get("VOCABIST_PG_TEST_DSN") or not shutil.which("psql"),
                              reason="needs VOCABIST_PG_TEST_DSN and psql")


def event(model, ok=True, fallback=False, task="vocabulary_generation", ts="2026-12-15T16:00:00Z"):
    return (f"('{os.urandom(16).hex()}'::uuid, '{ts}', 'app', '{task}', 'nvidia', '{model}', {str(ok).lower()}, 0, "
            f"'{{\"fallback\": {str(fallback).lower()}}}'::jsonb)")


@needs_pg
def test_ai_routing_audit_counts_calls_per_model_since_the_deploy():
    import pg_migrated_db as M
    import prod_migrate as PM
    name = M.create(f"airt_{os.urandom(3).hex()}_test", proposed=("026", "027", "029"))
    try:
        rows = ",".join([event("inkling-2-mini"), event("inkling-2-mini", ok=False), event("nemotron-lightning", fallback=True),
                         event("nemotron-bolt", ts="2026-12-14T10:00:00Z"),                      # before PR #13
                         event("nemotron-bolt", task="classification")])
        M.psql(name, "INSERT INTO public.ai_usage_events (id, ts, scope, task, provider, model, success, charged_tokens, event) "
                     f"VALUES {rows}")
        M.psql(name, "INSERT INTO public.ai_settings (key, value, updated_by) VALUES ('routing:vocabulary_generation', "
                     "'{\"chain\": [\"nemotron-super-vl\", \"nemotron-bolt\"], \"enabled\": true}', 'admin-test'), "
                     "('model:nemotron-bolt', '{\"enabled\": true}', 'admin-test')")
        out = json.loads(M.psql(name, PM.AI_ROUTING_AUDIT_SQL))
        since = out["vocabulary_generation_since_pr13"]
        assert since == {"inkling-2-mini": {"calls": 2, "ok": 1, "fallback": 0},
                         "nemotron-lightning": {"calls": 1, "ok": 1, "fallback": 1}}
        assert "nemotron-bolt" not in since and out["tasks_since_pr13"]["classification"] == {"nemotron-bolt": 1}
        assert out["vocabulary_generation_override_chain"] == ["nemotron-super-vl", "nemotron-bolt"]
        assert out["routing_overrides"] == ["routing:vocabulary_generation"] and out["model_enabled_flags"] == {"nemotron-bolt": True}
        assert out["reservations_by_status"] == {} and out["reservations_reserved_past_expiry"] == 0
    finally:
        M.drop(name)
