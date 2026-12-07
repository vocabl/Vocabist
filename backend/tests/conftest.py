"""Shared pytest set-up: in-process rate-limit counters, quotas and answer caches never leak
between tests (they are per-process by design)."""
import pytest


def _clear():
    import rate_limit
    rate_limit.reset_local()
    try:
        from ai.tasks import semantic_search
        semantic_search._QUERY_CACHE.clear()
    except Exception:
        pass
    try:
        import sys
        srv = sys.modules.get("server")
        if srv is not None:
            srv._AI_DEFINE_CACHE.clear()
    except Exception:
        pass


@pytest.fixture(autouse=True)
def _fresh_in_process_state():
    _clear()
    yield
    _clear()
