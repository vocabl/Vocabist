"""Regression: every GitHub Actions working directory exists, and steps that can run without the
repository checked out never start in a repository subdirectory.

Production content v2 run 49508757569 failed this way: the input check stopped the job before
actions/checkout, then the `if: always()` summary and cleanup steps inherited the job default
`working-directory: backend`, which does not exist on a runner that has not checked out the
repository ("An error occurred trying to start process '/usr/bin/bash' with working directory
'.../Vocabist/backend'"). A step can run without the checkout when it comes before the checkout
step, or when its condition lets it run after an earlier failure (always(), failure(), cancelled()).
"""
import re
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parents[2]
WORKFLOWS = sorted((REPO / ".github" / "workflows").glob("*.yml"))
# directories that always exist on the runner, checked out or not
ALWAYS_THERE = {None, ".", "./", "${{ github.workspace }}"}
AFTER_FAILURE = re.compile(r"\b(always|failure|cancelled)\(\)")
# directories a workflow creates itself before using them: (directory, text an earlier step of the job must run)
GENERATED = {"frontend/android": "expo prebuild"}


def load(path):
    return yaml.safe_load(path.read_text())


def is_checkout(step):
    return str(step.get("uses", "")).startswith("actions/checkout@")


def effective_wd(wf, job, step):
    for scope in (step, (job.get("defaults") or {}).get("run") or {}, (wf.get("defaults") or {}).get("run") or {}):
        if "working-directory" in scope:
            return scope["working-directory"]
    return None


def steps_without_checkout(job):
    """(index, step) of run steps that may execute before or without a successful checkout. A step
    whose condition requires the checkout step's success (steps.<id>.outcome == 'success') is safe."""
    steps = job.get("steps") or []
    first = next((i for i, s in enumerate(steps) if is_checkout(s)), None)
    cid = steps[first].get("id") if first is not None else None
    out = []
    for i, s in enumerate(steps):
        if "run" not in s:
            continue
        cond = str(s.get("if", ""))
        before = first is None or i < first
        after_failure = bool(AFTER_FAILURE.search(cond))
        guarded = bool(cid) and f"steps.{cid}.outcome == 'success'" in cond
        if (before or after_failure) and not guarded:
            out.append((i, s))
    return out


def all_steps(wf):
    for jname, job in (wf.get("jobs") or {}).items():
        for i, s in enumerate(job.get("steps") or []):
            yield jname, job, i, s


@pytest.mark.parametrize("path", WORKFLOWS, ids=lambda p: p.name)
def test_every_working_directory_exists_in_the_repository(path):
    wf = load(path)
    for jname, job, i, s in all_steps(wf):
        wd = effective_wd(wf, job, s)
        if wd in ALWAYS_THERE or "${{" in str(wd) or "run" not in s:
            continue
        if wd in GENERATED:
            earlier = "\n".join(str(x.get("run", "")) for x in (job.get("steps") or [])[:i])
            assert GENERATED[wd] in earlier, f"{path.name} job {jname}: {wd!r} is used before a step creates it"
            continue
        assert (REPO / wd).is_dir(), f"{path.name} job {jname}: working-directory {wd!r} is not a repository directory"


@pytest.mark.parametrize("path", WORKFLOWS, ids=lambda p: p.name)
def test_steps_that_can_run_without_the_checkout_start_where_the_runner_has_a_directory(path):
    wf = load(path)
    bad = []
    for jname, job in (wf.get("jobs") or {}).items():
        for i, s in steps_without_checkout(job):
            wd = effective_wd(wf, job, s)
            if wd not in ALWAYS_THERE:
                bad.append(f"{jname} step {i + 1} ({s.get('name') or s['run'][:40]!r}): working-directory {wd!r}")
    assert not bad, f"{path.name}: these steps can run before or without actions/checkout: {bad}"


def test_the_rule_catches_the_failure_seen_in_run_49508757569():
    """The shape of the workflow that failed, reduced: job default backend, input check, checkout,
    then an always() cleanup."""
    wf = yaml.safe_load("""
jobs:
  dryrun:
    defaults: {run: {working-directory: backend}}
    steps:
      - {name: Inputs, working-directory: ., run: exit 1}
      - {uses: actions/checkout@0000000000000000000000000000000000000000}
      - {name: Dry run, run: python tools/content_v2_import.py dryrun}
      - {name: Remove local output, if: always(), run: rm -rf x}
""")
    job = wf["jobs"]["dryrun"]
    flagged = [(s["name"], effective_wd(wf, job, s)) for _, s in steps_without_checkout(job)
               if effective_wd(wf, job, s) not in ALWAYS_THERE]
    assert flagged == [("Remove local output", "backend")]


# ------------------------------------------------------------------ Production content v2 paths
V2 = REPO / ".github" / "workflows" / "prod-content-v2.yml"


def v2_steps():
    wf = load(V2)
    return wf, {j: {s.get("name") or s.get("uses"): s for s in job["steps"]} for j, job in wf["jobs"].items()}


def test_v2_scripts_are_referenced_relative_to_their_working_directory():
    wf, jobs = v2_steps()
    for jname, steps in jobs.items():
        for name, s in steps.items():
            run = s.get("run") or ""
            for script in re.findall(r"python\s+([\w./-]+\.py)", run):
                wd = effective_wd(wf, wf["jobs"][jname], s) or "."
                assert (REPO / wd / script).is_file(), f"{jname}/{name}: {wd}/{script} does not exist"
    # the tool reads the committed datasets and the reviewed migration helpers from the repository
    assert (REPO / "backend" / "content_library" / "v2" / "manifest.json").is_file()
    for f in ("real_world_english", "idioms_expressions", "phrasal_verbs", "listening", "listen_repeat"):
        assert (REPO / "backend" / "content_library" / "v2" / f"{f}.jsonl").is_file(), f
    for f in ("tools/prod_migrate.py", "tools/content_backup.py", "tools/library_import.py", "content_v2_plan.py",
              "migrations/proposed/030_content_collections_listening_drills.sql"):
        assert (REPO / "backend" / f).is_file(), f


def test_v2_dry_run_needs_the_full_project_hash_and_never_writes():
    wf, jobs = v2_steps()
    inp = wf[True]["workflow_dispatch"]["inputs"]["expected_project_sha256"]      # PyYAML reads "on:" as True
    assert inp["required"] is True and "64" in inp["description"] and "12" in inp["description"]
    dry = jobs["dryrun"]
    check = dry["Inputs (validated before anything else)"]["run"]
    assert "grep -Eqx '[0-9a-fA-F]{64}'" in check
    run = dry["Dry run (secret used only here; read-only)"]
    assert "content_v2_import.py dryrun" in run["run"] and '--expect-project-sha256 "$FP"' in run["run"]
    text = "\n".join(str(s.get("run", "")) for s in dry.values())
    for forbidden in ("content_v2_import.py import", "--confirm", "--backup-verified", "--allow-local", "VOCABIST_BACKUP_KEY"):
        assert forbidden not in text, forbidden
    # the database secret reaches only the dry-run step, in the dry-run job
    holders = [n for n, s in dry.items() if "VOCABIST_PROD_DB_URL" in str(s.get("env", {}))]
    assert holders == ["Dry run (secret used only here; read-only)"]
