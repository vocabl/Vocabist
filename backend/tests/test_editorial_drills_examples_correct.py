"""Tests for dedicated audited JSONB `examples` correction tool (lr-bit-beat & lr-bet-bat)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from tools import content_v2_import as I  # noqa: E402
from tools import editorial_drills_examples_correct as EC  # noqa: E402

PROPOSED_PATH = EC.CORRECTIONS_FILE
FAKE_FP = "a" * 64


def _base_rows():
    return {
        "lr-bit-beat": {
            "id": "lr-bit-beat",
            "focus": "minimal_pair",
            "level": "A1",
            "text": "bit / beat",
            "pair": ["bit", "beat"],
            "variant": "international",
            "audio": {"status": "not_generated"},
            "tip": "Bit is short and relaxed. Beat is longer with the lips spread wide.",
            "examples": ["It is a bit cold.", "It is hot outside."],
            "status": "REVIEW",
            "reviewed": False,
        },
        "lr-bet-bat": {
            "id": "lr-bet-bat",
            "focus": "minimal_pair",
            "level": "B2",
            "text": "bet / bat",
            "pair": ["bet", "bat"],
            "variant": "international",
            "audio": {"status": "not_generated"},
            "tip": "Bet has the open /e/ as in bed. For bat, the /æ/ is a wider, shorter vowel like in cat.",
            "examples": ["I bet ten dollars.", "The cat sat on a mat."],
            "status": "REVIEW",
            "reviewed": False,
        },
    }


def test_loads_strictly_approved_two_drill_manifest():
    corrections, sha = EC.load_approved_examples_corrections(PROPOSED_PATH)
    assert len(sha) == 64
    assert [c["id"] for c in corrections] == ["lr-bit-beat", "lr-bet-bat"]
    assert corrections[0]["to"] == ["It is a bit cold.", "Clap to the beat of the music."]
    assert corrections[1]["to"] == ["I bet ten dollars.", "He hit the ball with a bat."]


def test_rejects_unapproved_id_outside_allowlist(tmp_path):
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps({
        "corrections": [{
            "kind": "drills",
            "id": "lr-think",
            "field": "examples",
            "from": ["I think this is easy."],
            "to": ["I think carefully."],
            "reason": "Unauthorized edit attempt on unrelated drill.",
        }]
    }))
    with pytest.raises(I.Stop) as exc:
        EC.load_approved_examples_corrections(bad, expect_file_sha256=None)
    assert "correction_id_not_allowed:lr-think" in str(exc.value)


def test_rejects_wrong_before_value_as_conflict():
    corrections, _ = EC.load_approved_examples_corrections(PROPOSED_PATH)
    rows = _base_rows()
    rows["lr-bit-beat"]["examples"] = ["Completely unexpected old example."]
    plan = EC.plan_examples_corrections(corrections, rows)
    assert plan["counts"] == {"conflict": 1, "apply": 1}


def test_rejects_invalid_proposed_examples_missing_pair_word():
    row = _base_rows()["lr-bit-beat"]
    rd = EC.validate_proposed_examples(row, ["It is a bit cold.", "Still missing second word."])
    assert rd["ready"] is False
    codes = {b["code"] for b in rd["blocking"]}
    assert "PAIR_EXAMPLE_MISSING_WORD" in codes


def test_idempotent_already_applied_classification():
    corrections, _ = EC.load_approved_examples_corrections(PROPOSED_PATH)
    rows = _base_rows()
    rows["lr-bit-beat"]["examples"] = ["It is a bit cold.", "Clap to the beat of the music."]
    rows["lr-bet-bat"]["examples"] = ["I bet ten dollars.", "He hit the ball with a bat."]
    plan = EC.plan_examples_corrections(corrections, rows)
    assert plan["counts"] == {"already": 2}


def test_refuses_published_or_reviewed_rows():
    corrections, _ = EC.load_approved_examples_corrections(PROPOSED_PATH)
    rows = _base_rows()
    rows["lr-bit-beat"]["status"] = "PUBLISHED"
    rows["lr-bet-bat"]["reviewed"] = True
    plan = EC.plan_examples_corrections(corrections, rows)
    assert plan["counts"] == {"not_review": 2}


def test_sql_uses_explicit_jsonb_status_guard_and_audit_log():
    corrections, sha = EC.load_approved_examples_corrections(PROPOSED_PATH)
    sql = EC.correct_examples_sql(
        corrections,
        actor="admin:owner-check",
        corrections_sha256=sha,
        operation_id="op-test-001",
        timestamp_utc="2027-01-01T18:00:00Z",
    )
    assert "SET TRANSACTION READ WRITE;" in sql
    assert "LOCK TABLE public.pronunciation_drills IN SHARE ROW EXCLUSIVE MODE;" in sql
    assert "::jsonb, updated_at = now()" in sql
    assert "#>> '{}'" not in sql
    assert "AND status = 'REVIEW'" in sql
    assert "AND reviewed_by IS NULL" in sql
    assert "IF n <> 1 THEN RAISE EXCEPTION 'VOCABIST_EXAMPLES_STATE_CHANGED'; END IF;" in sql
    assert "INSERT INTO public.content_audit_log" in sql
    assert "'correct'" in sql
    assert "admin:owner-check" in sql
    assert "op-test-001" in sql
    assert "2027-01-01T18:00:00Z" in sql
    assert sha in sql
    # Must never publish
    assert "PUBLISHED" not in sql
    assert "reviewed_by =" not in sql


def test_run_examples_correction_guards_and_rollback(monkeypatch):
    state = {"rows": _base_rows(), "psql_rc": 0, "psql_err": "", "writes": 0}

    class FakeDB:
        def close(self):
            pass

        def psql(self, args, write=False, stdin=""):
            assert "-1" in args
            if state["psql_rc"] != 0:
                return state["psql_rc"], "", state["psql_err"]
            state["writes"] += 1
            state["rows"]["lr-bit-beat"]["examples"] = ["It is a bit cold.", "Clap to the beat of the music."]
            state["rows"]["lr-bet-bat"]["examples"] = ["I bet ten dollars.", "He hit the ball with a bat."]
            return 0, "", ""

    monkeypatch.setattr(I, "check_identity", lambda db, fp: fp[:8])
    monkeypatch.setattr(I, "read_live", lambda db, kind, ids: {"write_refused": True, "read_only": "on", "visibility": {"sees_all": True}})
    monkeypatch.setattr(EC.P, "schema_problems_for", lambda kind, live: [])
    monkeypatch.setattr(I, "_stored_rows", lambda db, kind, ids: {k: dict(v) for k, v in state["rows"].items() if k in ids})
    monkeypatch.setattr(EC.ro, "_json_query", lambda db, q: "digest-other-rows-unchanged")

    # 1. Plan is read-only
    plan_rep = EC.run_examples_correction(
        FakeDB, mode="plan", expect_project_sha256=FAKE_FP, actor="admin:owner"
    )
    assert plan_rep["result"] == "plan_ok"
    assert plan_rep["classification"] == {"apply": 2}
    assert state["writes"] == 0

    # 2. Missing confirm / backup rejected before write
    with pytest.raises(I.Stop) as exc:
        EC.run_examples_correction(
            FakeDB, mode="apply", expect_project_sha256=FAKE_FP, actor="admin:owner",
            confirm="wrong", backup_verified=True, expect_counts=2,
        )
    assert "confirm_phrase_missing" in str(exc.value)
    assert state["writes"] == 0

    # 3. Simulated failure triggers Stop (transaction rolled back by psql -1)
    state["psql_rc"] = 3
    state["psql_err"] = "ERROR: VOCABIST_EXAMPLES_STATE_CHANGED"
    with pytest.raises(I.Stop):
        EC.run_examples_correction(
            FakeDB, mode="apply", expect_project_sha256=FAKE_FP, actor="admin:owner",
            confirm=EC.CONFIRM_PHRASE, backup_verified=True, expect_counts=2,
        )
    assert state["writes"] == 0

    # 4. Successful apply
    state["psql_rc"] = 0
    state["psql_err"] = ""
    ok_rep = EC.run_examples_correction(
        FakeDB, mode="apply", expect_project_sha256=FAKE_FP, actor="admin:owner",
        confirm=EC.CONFIRM_PHRASE, backup_verified=True, expect_counts=2,
        operation_id="op-verified-1",
    )
    assert ok_rep["result"] == "corrected"
    assert ok_rep["write"] == "committed"
    assert ok_rep["verification"]["now_corrected"] == 2
    assert ok_rep["verification"]["still_review_unreviewed"] == 2
    assert ok_rep["verification"]["other_rows_unchanged"] is True
    assert state["writes"] == 1

    # 5. Idempotent retry writes nothing
    retry_rep = EC.run_examples_correction(
        FakeDB, mode="apply", expect_project_sha256=FAKE_FP, actor="admin:owner",
        confirm=EC.CONFIRM_PHRASE, backup_verified=True, expect_counts=2,
    )
    assert retry_rep["result"] == "already_corrected_nothing_written"
    assert state["writes"] == 1


def test_rejects_generic_track_b_corrections_dataset():
    generic = BACKEND / "content_library" / "v2" / "corrections" / "track-b-2026-12-15.json"
    assert generic.exists()
    # Rejected by pinned SHA-256
    with pytest.raises(I.Stop) as exc:
        EC.load_approved_examples_corrections(generic)
    assert "correction_file_sha256_mismatch" in str(exc.value)
    # Still rejected even if SHA-256 check is disabled (field/ID allowlist)
    with pytest.raises(I.Stop) as exc2:
        EC.load_approved_examples_corrections(generic, expect_file_sha256=None)
    assert str(exc2.value).startswith("correction_")


def test_rejects_partial_manifest_missing_second_approved_id(tmp_path):
    partial = tmp_path / "partial.json"
    partial.write_text(json.dumps({
        "corrections": [{
            "kind": "drills",
            "id": "lr-bit-beat",
            "field": "examples",
            "from": ["It is a bit cold.", "It is hot outside."],
            "to": ["It is a bit cold.", "Clap to the beat of the music."],
            "reason": "Minimal pair bit/beat missing second word.",
        }]
    }))
    with pytest.raises(I.Stop) as exc:
        EC.load_approved_examples_corrections(partial, expect_file_sha256=None)
    assert "correction_ids_mismatch:lr-bet-bat" in str(exc.value)


def test_rejects_mismatched_file_sha256():
    with pytest.raises(I.Stop) as exc:
        EC.load_approved_examples_corrections(PROPOSED_PATH, expect_file_sha256="0" * 64)
    assert "correction_file_sha256_mismatch" in str(exc.value)


def test_workflow_routes_dedicated_stages_exclusively_to_dedicated_tool():
    wf = (ROOT / ".github" / "workflows" / "prod-content-v2.yml").read_text(encoding="utf-8")
    assert "drill-examples-plan" in wf
    assert "drill-examples-apply" in wf
    # Split out the two dedicated job blocks
    plan_block = wf.split("  drill-examples-plan:\n", 1)[1].split("  drill-examples-apply:\n", 1)[0]
    apply_block = wf.split("  drill-examples-apply:\n", 1)[1]
    for name, block in (("plan", plan_block), ("apply", apply_block)):
        assert "tools/editorial_drills_examples_correct.py" in block, f"{name} must invoke dedicated tool"
        assert "content_v2_import.py" not in block, f"{name} must never route through content_v2_import.py"
        assert "track-b-2026-12-15.json" not in block, f"{name} must never reference generic Track B file"
        assert EC.EXPECTED_CORRECTIONS_SHA256 in block, f"{name} must pin approved correction SHA-256"
        assert "environment: vocabist-production-db" in block, f"{name} must use protected prod environment"
        assert "expected_project_sha256" in block, f"{name} must enforce full project SHA-256"
    assert "needs: backup-gate" in apply_block
    assert 'correct-drill-examples-2027-01-01' in apply_block
    assert '[ "$NC" = "2" ]' in apply_block
    # backup-gate must enforce exact confirm string for drill-examples-apply
    bg_block = wf.split("  backup-gate:\n", 1)[1].split("  import:\n", 1)[0]
    assert "inputs.stage == 'drill-examples-apply'" in bg_block
    assert 'WANT="correct-drill-examples-2027-01-01"' in bg_block

