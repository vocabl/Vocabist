"""Production content v2, dry-run job, executed step by step from the workflow file against a
disposable PostgreSQL database (never production).

Each `run:` step of the `dryrun` job is run with bash (-eo pipefail, as GitHub does) in the
working directory the workflow gives it, with the step's env (inputs and the database secret
substituted). The runner is imitated: a fresh workspace directory that holds the repository only
after the checkout step ran, RUNNER_TEMP and GITHUB_STEP_SUMMARY files, and GitHub's step rule
(after a failure only `always()` steps run).

The one difference from production: the database is local, so the harness puts a `python` shim
on PATH that adds --allow-local (the tool otherwise requires TLS verify-full to the Supabase
roots). The workflow text itself is used unchanged.
"""
import hashlib
import os
import re
import shutil
import stat
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
REPO = HERE.parents[1]
WORKFLOW = REPO / ".github" / "workflows" / "prod-content-v2.yml"
needs_pg = pytest.mark.skipif(not os.environ.get("VOCABIST_PG_TEST_DSN") or not shutil.which("psql"),
                              reason="needs VOCABIST_PG_TEST_DSN and psql")
FP_LOCAL = hashlib.sha256(b"vocabist").hexdigest()        # the local test role is the "project ref"


def expand(value, ctx):
    def sub(m):
        key = m.group(1).strip()
        if key not in ctx:
            raise AssertionError(f"the harness does not know {key}")
        return str(ctx[key])
    return re.sub(r"\$\{\{\s*([^}]+?)\s*\}\}", sub, str(value))


def run_job(tmp, job_name, inputs, db_url, workflow_text=None):
    wf = yaml.safe_load(workflow_text or WORKFLOW.read_text())
    job = wf["jobs"][job_name]
    ws, temp, bindir = tmp / "workspace", tmp / "runner-temp", tmp / "bin"
    for d in (ws, temp, bindir):
        d.mkdir(parents=True, exist_ok=True)
    summary = temp / "step-summary.md"
    summary.write_text("")
    shim = bindir / "python"
    shim.write_text("#!/bin/sh\ncase \"$1\" in tools/content_v2_import.py) exec %s \"$@\" --allow-local;; esac\nexec %s \"$@\"\n"
                    % (sys.executable, sys.executable))
    shim.chmod(shim.stat().st_mode | stat.S_IEXEC)
    ctx = {f"inputs.{k}": v for k, v in inputs.items()}
    ctx.update({"secrets.VOCABIST_PROD_DB_URL": db_url, "github.run_id": "1", "github.repository": "vocabl/Vocabist"})
    default_wd = ((job.get("defaults") or {}).get("run") or {}).get("working-directory")
    failed, results = False, []
    for s in job["steps"]:
        name = s.get("name") or s.get("uses")
        cond = str(s.get("if", ""))
        assert cond in ("", "always()"), f"harness only knows always(): {cond}"
        if failed and "always()" not in cond:
            results.append((name, "skipped", ""))
            continue
        if "uses" in s:
            if s["uses"].startswith("actions/checkout@"):
                for item in ("backend", ".github"):            # what the steps use from the repository
                    (ws / item).symlink_to(REPO / item, target_is_directory=True)
            results.append((name, "success", ""))
            continue
        wd = s.get("working-directory", default_wd) or "."
        cwd = ws / wd
        env = {"PATH": f"{bindir}:{os.environ['PATH']}", "HOME": str(tmp), "RUNNER_TEMP": str(temp),
               "GITHUB_STEP_SUMMARY": str(summary), "GITHUB_WORKSPACE": str(ws), "GITHUB_ACTIONS": "false",
               "DB_BACKEND": "mongo", "VOCABIST_ALLOW_LEGACY_DB": "1"}
        env.update({k: expand(v, ctx) for k, v in (s.get("env") or {}).items()})
        if not cwd.is_dir():          # what the runner reports when the working directory is missing
            results.append((name, "failure", f"working directory {wd} does not exist"))
            failed = True
            continue
        p = subprocess.run(["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", s["run"]], cwd=cwd, env=env,
                           capture_output=True, text=True, timeout=600)
        results.append((name, "success" if p.returncode == 0 else "failure", p.stdout + p.stderr))
        failed = failed or p.returncode != 0
    return results, summary.read_text(), temp


def outcome(results):
    return {n: r for n, r, _ in results}


def output_of(results, name):
    return next(o for n, _, o in results if n == name)


@pytest.fixture
def pgdb():
    import pg_migrated_db as M
    name = M.create(f"v2wf_{os.urandom(3).hex()}_test", proposed=("026", "030"))
    M.psql(name, "INSERT INTO public.topics (slug, name) VALUES ('everyday', 'Everyday'), ('business', 'Business'), "
                 "('academic', 'Academic') ON CONFLICT (slug) DO NOTHING")
    yield name, M.url(name), (lambda sql: M.psql(name, sql))
    M.drop(name)


STATE = ("SELECT concat_ws('|', (SELECT count(*) FROM public.words), (SELECT md5(coalesce(string_agg(to_jsonb(w)::text, ',' "
         "ORDER BY w.id), '')) FROM public.words w), (SELECT count(*) FROM public.listening_exercises), "
         "(SELECT count(*) FROM public.pronunciation_drills), (SELECT count(*) FROM public.content_audit_log))")

DRY, INPUTS_STEP = "Dry run (secret used only here; read-only)", "Inputs (validated before anything else)"
CLEANUP = ("Summary (aggregates only)", "Remove local output")


@needs_pg
@pytest.mark.parametrize("kind,expect", [("words", "insert': 1152"), ("listening", "insert': 385"), ("drills", "insert': 1032")])
def test_dry_run_job_end_to_end_reads_only(tmp_path, pgdb, kind, expect):
    _, url, psql = pgdb
    before = psql(STATE)
    res, summary, temp = run_job(tmp_path, "dryrun", {"stage": "dryrun", "kind": kind, "expected_project_sha256": FP_LOCAL}, url)
    assert set(outcome(res).values()) == {"success"}, res
    assert "Result: `dry_run_ok`" in summary and "write: `not attempted`" in summary and expect in summary
    assert "'write_probe_refused': True" in summary and "'every_query_read_only': True" in summary
    assert psql(STATE) == before                      # nothing written: words, new tables and audit log unchanged
    assert not (temp / "v2").exists()                 # the local output is removed


@needs_pg
def test_missing_or_short_project_hash_stops_before_checkout_and_cleanup_still_runs(tmp_path, pgdb):
    _, url, psql = pgdb
    before = psql(STATE)
    for i, (fp, message) in enumerate((("", "must be 64 hex"), ("37c182885dce", "12-hex ai-audit fingerprint"))):
        res, summary, _ = run_job(tmp_path / str(i), "dryrun", {"stage": "dryrun", "kind": "words", "expected_project_sha256": fp}, url)
        o = outcome(res)
        assert o[INPUTS_STEP] == "failure" and message in output_of(res, INPUTS_STEP)
        assert o[DRY] == "skipped" and all(v == "skipped" for n, v in o.items() if n.startswith("actions/"))
        # run 49508757569 failed here: these steps started in backend/, which a runner without the checkout lacks
        assert all(o[n] == "success" for n in CLEANUP), res
        assert summary == ""
    assert psql(STATE) == before


@needs_pg
def test_wrong_project_hash_stops_the_dry_run_without_reading(tmp_path, pgdb):
    _, url, psql = pgdb
    before = psql(STATE)
    res, summary, _ = run_job(tmp_path, "dryrun", {"stage": "dryrun", "kind": "words", "expected_project_sha256": "a" * 64}, url)
    o = outcome(res)
    assert o[DRY] == "failure" and "project_mismatch" in summary and "Classification" not in summary
    assert all(o[n] == "success" for n in CLEANUP)
    assert psql(STATE) == before


def test_tool_refuses_a_live_dry_run_without_the_full_hash_before_connecting():
    sys.path.insert(0, str(REPO / "backend" / "tools"))
    sys.path.insert(0, str(REPO / "backend"))
    import content_v2_import as I
    from types import SimpleNamespace
    calls = []

    def factory():
        calls.append(1)
        raise AssertionError("no connection may be made")
    for fp in ("", "37c182885dce", "z" * 64):
        with pytest.raises(I.Stop) as e:
            I.run_dryrun(factory, SimpleNamespace(kind="words", expect_project_sha256=fp))
        assert e.value.category == "expected_project_fingerprint_missing"
    assert calls == []


@needs_pg
def test_audit_job_end_to_end_after_an_import_reads_only(tmp_path, pgdb):
    _, url, psql = pgdb
    sys.path.insert(0, str(REPO / "backend" / "tools"))
    sys.path.insert(0, str(REPO / "backend"))
    import json
    import content_v2_import as I
    os.environ["VOCABIST_PROD_DB_URL"] = url
    assert I.main(["dryrun", "--kind", "drills", "--out", str(tmp_path / "d"), "--allow-local", "--expect-project-sha256", FP_LOCAL]) == 0
    os.environ["VOCABIST_PROD_DB_URL"] = url
    assert I.main(["import", "--kind", "drills", "--out", str(tmp_path / "i"), "--allow-local", "--expect-project-sha256", FP_LOCAL,
                   "--confirm", "insert-drills-drafts", "--backup-verified", "--expect-counts", "1032"]) == 0
    before = psql(STATE)
    res, summary, temp = run_job(tmp_path / "wf", "audit", {"stage": "audit", "kind": "drills", "expected_project_sha256": FP_LOCAL}, url)
    assert set(outcome(res).values()) == {"success"}, res
    assert summary.count("Result: `audit_ok` (read-only)") == 3 and "by_status: `{'REVIEW': 1032}`" in summary
    assert "audit_import_rows_as_written: `1032`" in summary and "content stored_as_written: `1032`" in summary
    assert psql(STATE) == before and not (temp / "v2").exists()


@needs_pg
def test_correct_plan_job_is_read_only(tmp_path, pgdb):
    _, url, psql = pgdb
    sys.path.insert(0, str(REPO / "backend" / "tools"))
    sys.path.insert(0, str(REPO / "backend"))
    import content_v2_import as I
    os.environ["VOCABIST_PROD_DB_URL"] = url
    assert I.main(["dryrun", "--kind", "drills", "--out", str(tmp_path / "d"), "--allow-local", "--expect-project-sha256", FP_LOCAL]) == 0
    os.environ["VOCABIST_PROD_DB_URL"] = url
    assert I.main(["import", "--kind", "drills", "--out", str(tmp_path / "i"), "--allow-local", "--expect-project-sha256", FP_LOCAL,
                   "--confirm", "insert-drills-drafts", "--backup-verified", "--expect-counts", "1032"]) == 0
    before = psql(STATE)
    res, summary, _ = run_job(tmp_path / "wf", "correct-plan", {"stage": "correct", "kind": "drills", "expected_project_sha256": FP_LOCAL}, url)
    assert set(outcome(res).values()) == {"success"}, res
    n = len(I.load_corrections("drills")[0])
    assert "Result: `correct_plan_ok`; write: `not attempted`" in summary and f"Classification: `{{'apply': {n}}}`" in summary
    assert psql(STATE) == before
