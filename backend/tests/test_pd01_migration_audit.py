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
