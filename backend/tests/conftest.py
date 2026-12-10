"""Shared test setup: the lookup caches in server.py are process-wide, so each test starts empty."""
import sys

import pytest


@pytest.fixture(autouse=True)
def _empty_lookup_caches():
    srv = sys.modules.get("server")
    for name in ("_dict_cache", "_ai_cache"):
        cache = getattr(srv, name, None) if srv else None
        if isinstance(cache, dict):
            cache.clear()
    # per-process AI state must not leak between tests: a circuit opened by one test's simulated
    # outage, or a budget counter, would otherwise change the next test's routing
    try:
        from ai import budget, health
        health.breaker.reset()
        budget.reset()
    except ImportError:          # the AI package needs pydantic; pure-Python test runs may lack it
        pass
    yield
