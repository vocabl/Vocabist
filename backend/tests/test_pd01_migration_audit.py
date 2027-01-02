"""Unit & disposable PostgreSQL 17 integration tests for PD-01 read-only migration audit."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from tools import pd01_migration_audit as A  # noqa: E402


def _all_true_probes():
    return {spec["id"]: {k: True for k, _ in spec["checks"]} for spec in A.MIGRATION_SPECS}


def _ro_meta():
    return {
        "project_fingerprint_prefix": "37c18288",
        "server_version": "17.4",
        "db_role": "audit_ro",
        "tls_verified": True,
        "read_only_confirmed": True,
        "write_probe_refused": True,
    }


def test_classify_checks_all_states():
    assert A.classify_checks({"a": True, "b": True}) == A.APPLIED
    assert A.classify_checks({"a": False, "b": False}) == A.MISSING
    assert A.classify_checks({"a": True, "b": False}) == A.INCONSISTENT
    assert A.classify_checks({"a": True, "b": None}) == A.UNVERIFIED
    assert A.classify_checks({}) == A.NOT_APPLICABLE


def test_evaluate_snapshot_pass_when_all_applied_and_045_047_absent():
    rep = A.evaluate_snapshot(
        meta=_ro_meta(),
        probe_results=_all_true_probes(),
        proposed_present={k: False for _, k, _ in A.PROPOSED_045_047_OBJECTS},
    )
    assert rep["conclusion"] == "PASS"
    assert rep["blockers"] == []
    assert rep["unexpected_045_047_objects"] == []
    md = A.render_markdown(rep)
    assert "**`PASS`**" in md


def test_evaluate_snapshot_fail_on_missing_migration():
    probes = _all_true_probes()
    probes["025"] = {"table:user_avatars": False}
    rep = A.evaluate_snapshot(
        meta=_ro_meta(),
        probe_results=probes,
        proposed_present={},
    )
    assert rep["conclusion"] == "FAIL"
    assert "025:MISSING" in rep["blockers"]


def test_evaluate_snapshot_fail_on_partial_041_missing_rls():
    probes = _all_true_probes()
    probes["041"]["rls:social_challenges"] = False
    rep = A.evaluate_snapshot(
        meta=_ro_meta(),
        probe_results=probes,
        proposed_present={},
    )
    assert rep["conclusion"] == "FAIL"
    assert "041:INCONSISTENT" in rep["blockers"]
    m041 = next(m for m in rep["migrations"] if m["id"] == "041")
    assert "rls:social_challenges" in m041["missing_objects"]


def test_evaluate_snapshot_fail_on_unhardened_xp_function():
    probes = _all_true_probes()
    probes["043"]["priv:increment_user_xp_no_public"] = False
    rep = A.evaluate_snapshot(
        meta=_ro_meta(),
        probe_results=probes,
        proposed_present={},
    )
    assert rep["conclusion"] == "FAIL"
    assert "043:INCONSISTENT" in rep["blockers"]


def test_evaluate_snapshot_fail_on_unexpected_045_047_object():
    rep = A.evaluate_snapshot(
        meta=_ro_meta(),
        probe_results=_all_true_probes(),
        proposed_present={"table:admin_action_log": True},
    )
    assert rep["conclusion"] == "FAIL"
    assert "045:table:admin_action_log" in rep["unexpected_045_047_objects"]
    assert "unexpected_045_047_objects_present" in rep["blockers"]


def test_evaluate_snapshot_blocks_if_not_read_only():
    bad = _ro_meta()
    bad["write_probe_refused"] = False
    with pytest.raises(A.AuditBlocked):
        A.evaluate_snapshot(meta=bad, probe_results=_all_true_probes(), proposed_present={})


def test_main_blocks_without_credentials(tmp_path, monkeypatch):
    monkeypatch.delenv("VOCABIST_PROD_DB_URL", raising=False)
    rc = A.main(["--out", str(tmp_path), "--expect-project-sha256", "a" * 64])
    assert rc == 2
    data = json.loads((tmp_path / "audit.json").read_text())
    assert data["conclusion"] == "BLOCKED"
    assert data["blocker"] == "production_db_url_not_configured"


def test_main_blocks_on_bad_project_fingerprint(tmp_path):
    rc = A.main(["--out", str(tmp_path), "--expect-project-sha256", "not-64-hex"])
    assert rc == 2
    data = json.loads((tmp_path / "audit.json").read_text())
    assert data["conclusion"] == "BLOCKED"


def test_workflow_safety_gates():
    wf = (ROOT / ".github" / "workflows" / "pd01-migration-audit.yml").read_text(encoding="utf-8")
    assert "name: PD-01 Production Read-Only Migration Audit" in wf
    assert "workflow_dispatch:" in wf
    assert "push:" not in wf and "pull_request:" not in wf and "schedule:" not in wf
    assert "environment: vocabist-production-db" in wf
    assert "contents: read" in wf
    assert "tools/pd01_migration_audit.py" in wf
    # Must never apply, repair, seed, or deploy (check non-comment YAML lines)
    code_lines = "\n".join(ln for ln in wf.splitlines() if not ln.lstrip().startswith("#")).lower()
    for forbidden in ("apply", "prod_migrate.py", "content_v2_import.py", "seed", "deploy"):
        assert forbidden not in code_lines, f"Unexpected token in workflow: {forbidden}"


def test_disposable_postgres_readonly_audit():
    dsn = os.environ.get("VOCABIST_PG_TEST_DSN", "").strip()
    if not dsn:
        pytest.skip("VOCABIST_PG_TEST_DSN not set (runs in CI postgres17 job)")
    rep = A.run_live_audit(dsn=dsn, project_fingerprint_prefix="ci/pg17", tls_verified=False)
    assert rep["meta"]["read_only_confirmed"] is True
    assert rep["meta"]["write_probe_refused"] is True
    # Every migration spec must produce a valid classification (no unhandled SQL errors)
    valid = {A.APPLIED, A.MISSING, A.INCONSISTENT, A.UNVERIFIED, A.NOT_APPLICABLE}
    assert len(rep["migrations"]) == len(A.MIGRATION_SPECS)
    for m in rep["migrations"]:
        assert m["status"] in valid


def test_verify_project_identity_matches_canonical_repo_formula():
    import hashlib
    from types import SimpleNamespace
    from tools import content_v2_import as c2

    ref = "abcdefghijklmnopqrst"
    expected = hashlib.sha256(ref.encode()).hexdigest()
    fake_db = SimpleNamespace(env={"PGUSER": f"postgres.{ref}", "PGSSLMODE": "verify-full"})
    assert A.project_ref_from_db(fake_db) == c2.project_ref(fake_db) == ref
    assert A.verify_project_identity(fake_db, expected) == expected
    # Case-insensitive 64-hex comparison
    assert A.verify_project_identity(fake_db, expected.upper()) == expected


@pytest.mark.parametrize("bad_fp", ["", "   ", "37c18288", "z" * 64, "a" * 63, "a" * 65])
def test_verify_project_identity_rejects_missing_or_malformed(bad_fp):
    from types import SimpleNamespace

    fake_db = SimpleNamespace(env={"PGUSER": "postgres.someproject"})
    with pytest.raises(A.AuditBlocked, match="expected_project_sha256_missing_or_invalid"):
        A.verify_project_identity(fake_db, bad_fp)


def test_verify_project_identity_rejects_mismatch():
    import hashlib
    from types import SimpleNamespace

    fake_db = SimpleNamespace(env={"PGUSER": "postgres.actualproject"})
    wrong_fp = hashlib.sha256(b"otherproject").hexdigest()
    with pytest.raises(A.AuditBlocked, match="project_fingerprint_mismatch"):
        A.verify_project_identity(fake_db, wrong_fp)


@pytest.mark.parametrize("bad_user", ["", "   ", "postgres."])
def test_verify_project_identity_rejects_missing_project_ref(bad_user):
    import hashlib
    from types import SimpleNamespace

    fake_db = SimpleNamespace(env={"PGUSER": bad_user})
    with pytest.raises(A.AuditBlocked, match="project_ref_missing"):
        A.verify_project_identity(fake_db, hashlib.sha256(b"anything").hexdigest())


def test_main_uses_db_env_without_dsn_and_verifies_identity(tmp_path, monkeypatch):
    import hashlib
    import tools.prod_migrate as pm

    ref = "testprojref123456789"
    fp = hashlib.sha256(ref.encode()).hexdigest()
    closed = {"called": False}
    captured = {}

    class FakeDb:
        def __init__(self, allow_local=False):
            assert allow_local is False
            self.env = {
                "PGHOST": "aws-0-ap-south-1.pooler.supabase.com",
                "PGPORT": "5432",
                "PGDATABASE": "postgres",
                "PGUSER": f"postgres.{ref}",
                "PGPASSFILE": "/tmp/fake-pgpass",
                "PGSSLMODE": "verify-full",
            }

        def close(self):
            closed["called"] = True

    def fake_run_live_audit(*, dsn=None, env=None, project_fingerprint_prefix="", tls_verified=False):
        captured["dsn"] = dsn
        captured["env"] = env
        captured["prefix"] = project_fingerprint_prefix
        captured["tls"] = tls_verified
        return A.evaluate_snapshot(
            meta={
                "project_fingerprint_prefix": project_fingerprint_prefix,
                "server_version": "17.4",
                "db_role": "postgres",
                "tls_verified": tls_verified,
                "read_only_confirmed": True,
                "write_probe_refused": True,
            },
            probe_results=_all_true_probes(),
            proposed_present={k: False for _, k, _ in A.PROPOSED_045_047_OBJECTS},
        )

    monkeypatch.setenv("VOCABIST_PROD_DB_URL", "mocked-for-fake-db")
    monkeypatch.setattr(pm, "Db", FakeDb)
    monkeypatch.setattr(A, "run_live_audit", fake_run_live_audit)

    rc = A.main(["--out", str(tmp_path), "--expect-project-sha256", fp])
    assert rc == 0
    assert closed["called"] is True
    assert captured["dsn"] is None
    assert captured["env"]["PGSSLMODE"] == "verify-full"
    assert captured["prefix"] == fp[:8]
    assert captured["tls"] is True
    out_text = (tmp_path / "audit.json").read_text() + (tmp_path / "audit.md").read_text()
    assert "supersecret" not in out_text
    assert ref not in out_text


def test_main_blocks_before_catalogue_on_identity_mismatch(tmp_path, monkeypatch):
    import hashlib
    import tools.prod_migrate as pm

    closed = {"called": False}
    audit_called = {"called": False}

    class FakeDb:
        def __init__(self, allow_local=False):
            self.env = {"PGUSER": "postgres.actualref", "PGSSLMODE": "verify-full"}

        def close(self):
            closed["called"] = True

    def fake_run_live_audit(**kwargs):
        audit_called["called"] = True
        raise AssertionError("run_live_audit must not run on fingerprint mismatch")

    monkeypatch.setenv("VOCABIST_PROD_DB_URL", "mocked-for-fake-db")
    monkeypatch.setattr(pm, "Db", FakeDb)
    monkeypatch.setattr(A, "run_live_audit", fake_run_live_audit)

    wrong_fp = hashlib.sha256(b"differentref").hexdigest()
    rc = A.main(["--out", str(tmp_path), "--expect-project-sha256", wrong_fp])
    assert rc == 2
    assert closed["called"] is True
    assert audit_called["called"] is False
    data = json.loads((tmp_path / "audit.json").read_text())
    assert data["conclusion"] == "BLOCKED"
    assert data["blocker"] == "project_fingerprint_mismatch"


def test_main_blocks_when_tls_verify_full_not_set(tmp_path, monkeypatch):
    import hashlib
    import tools.prod_migrate as pm

    ref = "testref"
    fp = hashlib.sha256(ref.encode()).hexdigest()

    class FakeDb:
        def __init__(self, allow_local=False):
            self.env = {"PGUSER": f"postgres.{ref}", "PGSSLMODE": "require"}

        def close(self):
            pass

    monkeypatch.setenv("VOCABIST_PROD_DB_URL", "mocked-for-fake-db")
    monkeypatch.setattr(pm, "Db", FakeDb)

    rc = A.main(["--out", str(tmp_path), "--expect-project-sha256", fp])
    assert rc == 2
    data = json.loads((tmp_path / "audit.json").read_text())
    assert data["conclusion"] == "BLOCKED"
    assert data["blocker"] == "tls_verify_full_required"


def test_main_blocks_and_redacts_on_db_connection_error(tmp_path, monkeypatch):
    import hashlib
    import tools.prod_migrate as pm

    secret = "TOP_SECRET_PASSWORD_999"

    class BrokenDb:
        def __init__(self, allow_local=False):
            raise pm.Stop(f"bad url containing {secret}")

    monkeypatch.setenv("VOCABIST_PROD_DB_URL", "mocked-for-fake-db")
    monkeypatch.setattr(pm, "Db", BrokenDb)

    rc = A.main(["--out", str(tmp_path), "--expect-project-sha256", hashlib.sha256(b"ref").hexdigest()])
    assert rc == 2
    text = (tmp_path / "audit.json").read_text() + (tmp_path / "audit.md").read_text()
    assert secret not in text
    assert json.loads((tmp_path / "audit.json").read_text())["blocker"] == "production_db_connection_invalid"


def test_run_live_audit_blocks_when_readonly_not_on(monkeypatch):
    monkeypatch.setattr(A, "_run_psql_readonly", lambda *a, **kw: (1, "off", "ERROR: read-only transaction"))
    with pytest.raises(A.AuditBlocked, match="read_only_enforcement_failed"):
        A.run_live_audit(dsn=None, env={})


def test_run_live_audit_blocks_when_write_probe_not_refused(monkeypatch):
    monkeypatch.setattr(A, "_run_psql_readonly", lambda *a, **kw: (0, "on", ""))
    with pytest.raises(A.AuditBlocked, match="read_only_enforcement_failed"):
        A.run_live_audit(dsn=None, env={})


def test_run_live_audit_blocks_on_catalogue_query_failure(monkeypatch):
    calls = iter([
        (1, "on", "ERROR: cannot execute CREATE TABLE in a read-only transaction"),
        (1, "", "ERROR: permission denied for relation pg_proc"),
    ])
    monkeypatch.setattr(A, "_run_psql_readonly", lambda *a, **kw: next(calls))
    with pytest.raises(A.AuditBlocked, match="catalogue_query_failed"):
        A.run_live_audit(dsn=None, env={})

