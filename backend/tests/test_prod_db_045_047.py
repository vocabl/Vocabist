"""Unit and workflow safety tests for PD-13 prod_db_045_047 runner and workflow."""
from __future__ import annotations

import hashlib
import shutil
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from tools import prod_db_045_047 as M  # noqa: E402


def test_all_9_reviewed_sha256_pins_match_disk():
    pins = M.load_and_verify_pins()
    assert len(pins) == 9
    expected = {
        "proposed/045_admin_security_foundation.sql",
        "proposed/045_admin_security_foundation_rollback.sql",
        "verify/045_functional_check.sql",
        "proposed/046_admin_platform.sql",
        "proposed/046_admin_platform_rollback.sql",
        "verify/046_functional_check.sql",
        "proposed/047_admin_roles_and_exam_review.sql",
        "proposed/047_admin_roles_and_exam_review_rollback.sql",
        "verify/047_functional_check.sql",
    }
    assert set(pins.keys()) == expected


def test_tampered_sql_file_fails_pin_verification(tmp_path):
    fake_mig = tmp_path / "migrations"
    shutil.copytree(M.MIGRATIONS / "proposed", fake_mig / "proposed")
    shutil.copytree(M.MIGRATIONS / "verify", fake_mig / "verify")
    target = fake_mig / "proposed/045_admin_security_foundation.sql"
    target.write_text(target.read_text(encoding="utf-8") + "\n-- tamper\n", encoding="utf-8")
    with pytest.raises(M.MigrationGateError, match="sha256_mismatch"):
        M.load_and_verify_pins(M.PIN_FILE, fake_mig)


def test_validate_inputs_accepts_valid_precheck_and_apply():
    fp = "a" * 64
    M.validate_inputs(stage="precheck", expected_project_sha256=fp)
    for st in ("apply-045", "apply-046", "apply-047"):
        M.validate_inputs(stage=st, expected_project_sha256=fp, confirm=st, backup_run_id="53162455446")


@pytest.mark.parametrize(
    "kwargs,match",
    [
        ({"stage": "apply-048", "expected_project_sha256": "a" * 64}, "unknown_stage"),
        ({"stage": "precheck", "expected_project_sha256": "short"}, "expected_project_sha256_missing_or_invalid"),
        ({"stage": "apply-045", "expected_project_sha256": "a" * 64, "confirm": "wrong", "backup_run_id": "123456"}, "confirm_mismatch"),
        ({"stage": "apply-046", "expected_project_sha256": "a" * 64, "confirm": "apply-046", "backup_run_id": ""}, "backup_run_id_missing_or_invalid"),
        ({"stage": "apply-047", "expected_project_sha256": "a" * 64, "confirm": "apply-047", "backup_run_id": "abc"}, "backup_run_id_missing_or_invalid"),
    ],
)
def test_validate_inputs_rejects_invalid(kwargs, match):
    with pytest.raises(M.MigrationGateError, match=match):
        M.validate_inputs(**kwargs)


def test_main_blocks_without_url_and_on_non_verify_full_tls(monkeypatch):
    monkeypatch.delenv("VOCABIST_PROD_DB_URL", raising=False)
    assert M.main(["precheck", "--expect-project-sha256", "a" * 64]) == 1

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
    assert M.main(["precheck", "--expect-project-sha256", fp]) == 1


def test_main_blocks_on_project_mismatch_before_execution(monkeypatch):
    import tools.prod_migrate as pm

    called = {"exec": False}

    class FakeDb:
        def __init__(self, allow_local=False):
            self.env = {"PGUSER": "postgres.actualref", "PGSSLMODE": "verify-full"}

        def close(self):
            pass

    def fake_exec(**kwargs):
        called["exec"] = True
        raise AssertionError("execute_stage must not run on mismatch")

    monkeypatch.setenv("VOCABIST_PROD_DB_URL", "mocked-for-fake-db")
    monkeypatch.setattr(pm, "Db", FakeDb)
    monkeypatch.setattr(M, "execute_stage", fake_exec)

    wrong_fp = hashlib.sha256(b"otherref").hexdigest()
    rc = M.main(["apply-045", "--expect-project-sha256", wrong_fp, "--backup-run-id", "53162455446", "--confirm", "apply-045"])
    assert rc == 1
    assert called["exec"] is False


def test_workflow_safety_gates():
    wf = (ROOT / ".github" / "workflows" / "prod-db-045-047.yml").read_text(encoding="utf-8")
    assert "workflow_dispatch:" in wf
    assert "push:" not in wf and "pull_request:" not in wf and "schedule:" not in wf
    assert "if: github.ref == 'refs/heads/main'" in wf
    assert "environment: vocabist-production-db" in wf
    assert "contents: read" in wf
    assert "tools/prod_db_045_047.py" in wf
    assert "sslmode=require" not in wf
    for st in ("precheck", "apply-045", "apply-046", "apply-047"):
        assert st in wf
