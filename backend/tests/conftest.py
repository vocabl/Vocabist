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


# ------------------------------------------------------------------------------------------------------------
# Admin 2.0 compatibility for the test suites written before roles existed (test-only; never in production).
#
# Production fails closed: without ADMIN_ROLES no administrator holds any permission, every admin route needs a
# permission, the 12-hour admin session limit reads the real session, and step-up actions need a grant. The
# older suites exercise content, AI and entitlement behaviour with fake users that have no session and no role,
# so, for them only, an administrator (is_admin_user still applies) is treated as a super_admin with a valid
# session and step-up grant. Test modules named test_admin2_* and test_pg_admin2_* run with the real rules, and
# any test that sets ADMIN_ROLES itself gets the real role parsing.
# ------------------------------------------------------------------------------------------------------------
class _AnyUserSuperAdmin(dict):
    def get(self, key, default=None):
        return frozenset({"super_admin"})

    def __contains__(self, key):
        return True


@pytest.fixture(autouse=True)
def _legacy_admin_roles(request, monkeypatch):
    name = request.module.__name__.rsplit(".", 1)[-1]
    if name.startswith(("test_admin2_", "test_pg_admin2_")):
        yield
        return
    try:
        import admin_rbac
        import admin_stepup
    except ImportError:
        yield
        return
    real_config, real_age, real_grant = admin_rbac.role_config, admin_rbac.session_age_ok, admin_stepup.grant_valid

    def legacy_config():
        import os
        if os.environ.get("ADMIN_ROLES"):
            return real_config()
        return admin_rbac.RoleConfig(True, _AnyUserSuperAdmin(), (), "rm1:legacy-tests")

    def legacy_age(session, now=None):
        # fake repositories in these suites build sessions without created_at (production always has it)
        return True if session is None or not session.get("created_at") else real_age(session, now)

    async def legacy_grant(store, ctx, session):
        return "2999-01-01T00:00:00+00:00"

    monkeypatch.setattr(admin_rbac, "role_config", legacy_config)
    monkeypatch.setattr(admin_rbac, "session_age_ok", legacy_age)
    monkeypatch.setattr(admin_stepup, "grant_valid", legacy_grant)
    yield
