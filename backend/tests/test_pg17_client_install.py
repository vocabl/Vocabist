"""Regression: PostgreSQL 17 client tools are installed without depending on unrelated apt sources.

Production content v2 run 49555394391 (#7) failed in the backup gate's "PostgreSQL 17 client tools" step:
`apt-get update` refreshed every apt source on the runner, and packages.microsoft.com answered 403
("InRelease ... is no longer signed"), so the backup verification and the import never ran. Every
workflow now installs the client with .github/scripts/install-pg17-client.sh, which gives apt a private
source set holding only the distribution's own sources and the signed PGDG repository.

Offline here: the source-set construction (--plan) against a fake /etc/apt that holds the failing
Microsoft source, the refusal cases, the absence of any insecure apt or curl option, and the workflow
wiring (including the backup gate's checks, unchanged). The real install, with a local source that
answers 403 configured on the runner, runs in the postgres17 job of backend-auth-tests.yml.
"""
import os
import re
import subprocess
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / ".github" / "scripts" / "install-pg17-client.sh"
WORKFLOWS = sorted((REPO / ".github" / "workflows").glob("*.yml"))
PGDG_FPR = "B97B0AFCAA1A47F044F244A07FCC7D46ACCC4CF8"
REPRODUCTION = "Reproduce run 49555394391"

UBUNTU_SOURCES = """Types: deb
URIs: http://azure.archive.ubuntu.com/ubuntu/
Suites: noble noble-updates noble-backports
Components: main universe restricted multiverse
Signed-By: /usr/share/keyrings/ubuntu-archive-keyring.gpg
"""
MICROSOFT = "deb [arch=amd64,armhf,arm64] https://packages.microsoft.com/ubuntu/24.04/prod noble main\n"


def os_release(tmp, distro="ubuntu", codename="noble"):
    p = tmp / "os-release"
    p.write_text(f'ID={distro}\nVERSION_CODENAME={codename}\n')
    return p


def plan(tmp, etc, distro="ubuntu"):
    env = dict(os.environ, PG17_ETC_APT=str(etc), PG17_OS_RELEASE=str(os_release(tmp, distro)))
    return subprocess.run(["bash", str(SCRIPT), "--plan"], env=env, capture_output=True, text=True, timeout=30)


def runner_like_etc(tmp):
    """The failing runner's apt configuration: Ubuntu's deb822 sources plus third-party sources."""
    etc = tmp / "etc-apt"
    (etc / "sources.list.d").mkdir(parents=True)
    (etc / "sources.list").write_text("# Ubuntu sources have moved to /etc/apt/sources.list.d/ubuntu.sources\n")
    (etc / "sources.list.d" / "ubuntu.sources").write_text(UBUNTU_SOURCES)
    (etc / "sources.list.d" / "microsoft-prod.list").write_text(MICROSOFT)
    (etc / "sources.list.d" / "github_git-lfs.list").write_text("deb https://packagecloud.io/github/git-lfs/ubuntu/ noble main\n")
    return etc


def files_in(out):
    return dict(re.findall(r"^== (\S+)\n(.*?)(?=^== |^apt options:)", out, re.S | re.M))


def test_the_private_source_set_holds_only_ubuntu_and_pgdg_never_microsoft(tmp_path):
    p = plan(tmp_path, runner_like_etc(tmp_path))
    assert p.returncode == 0, p.stderr
    files = files_in(p.stdout)
    assert set(files) == {"none.list", "ubuntu.sources", "pgdg.list"}
    assert files["ubuntu.sources"] == UBUNTU_SOURCES
    assert files["none.list"].strip() == ""
    assert files["pgdg.list"].strip() == ("deb [signed-by=/usr/share/postgresql-common/pgdg/apt.postgresql.org.asc] "
                                          "https://apt.postgresql.org/pub/repos/apt noble-pgdg main")
    assert "microsoft" not in p.stdout and "packagecloud" not in p.stdout
    src = re.search(r"^source set: (\S+)$", p.stdout, re.M).group(1)
    opts = re.search(r"^apt options: (.*)$", p.stdout, re.M).group(1)
    assert f"Dir::Etc::sourceparts={src}" in opts and f"Dir::Etc::sourcelist={src}/none.list" in opts


def test_a_one_line_sources_list_is_kept_and_its_comments_dropped(tmp_path):
    etc = tmp_path / "etc-apt"
    (etc / "sources.list.d").mkdir(parents=True)
    (etc / "sources.list").write_text("# comment\ndeb http://archive.ubuntu.com/ubuntu jammy main\n"
                                      "deb-src http://archive.ubuntu.com/ubuntu jammy main\n")
    (etc / "sources.list.d" / "microsoft-prod.list").write_text(MICROSOFT)
    p = plan(tmp_path, etc)
    assert p.returncode == 0, p.stderr
    files = files_in(p.stdout)
    assert files["distribution.list"].splitlines() == ["deb http://archive.ubuntu.com/ubuntu jammy main",
                                                       "deb-src http://archive.ubuntu.com/ubuntu jammy main"]
    assert "microsoft" not in p.stdout


def test_it_refuses_without_a_distribution_source_and_off_ubuntu(tmp_path):
    etc = tmp_path / "etc-apt"
    (etc / "sources.list.d").mkdir(parents=True)
    (etc / "sources.list.d" / "microsoft-prod.list").write_text(MICROSOFT)
    p = plan(tmp_path, etc)
    assert p.returncode != 0 and "no Ubuntu distribution source" in p.stderr
    p = plan(tmp_path, runner_like_etc(tmp_path / "x"), distro="debian")
    assert p.returncode != 0 and "expected an Ubuntu runner" in p.stderr


def test_the_script_keeps_every_verification_and_pins_key_and_major():
    s = SCRIPT.read_text()
    code = "\n".join(line for line in s.splitlines() if not line.lstrip().startswith("#"))
    for bad in ("trusted=yes", "allow-insecure", "allow-unauthenticated", "AllowInsecureRepositories",
                "AllowDowngradeToInsecureRepositories", "Verify-Peer", "Verify-Host", "--insecure", " -k ",
                "check-valid-until", "http://"):
        assert bad.lower() not in code.lower(), bad
    assert f'PGDG_FPR="{PGDG_FPR}"' in s
    assert re.search(r'\[ "\$fpr" = "\$PGDG_FPR" \] \|\| die', s)
    assert "curl -fsSL --proto '=https' --tlsv1.2" in s
    assert 'PGDG_KEY_URL="https://www.postgresql.org/media/keys/ACCC4CF8.asc"' in s
    assert "MAJOR=17" in s and 'postgresql-client-$MAJOR' in s
    assert 'grep -Eq " $MAJOR\\.[0-9]+"' in s                     # pg_dump, pg_restore and psql must be 17.x
    assert s.count('"${APT_OPTS[@]}"') == 2                      # update AND install use the private source set
    assert "set -euo pipefail" in s


def steps(wf):
    for jn, job in (wf.get("jobs") or {}).items():
        for i, st in enumerate(job.get("steps") or []):
            yield jn, i, st


@pytest.mark.parametrize("path", WORKFLOWS, ids=lambda p: p.name)
def test_no_workflow_installs_postgresql_or_refreshes_every_apt_source(path):
    wf = yaml.safe_load(path.read_text())
    for jn, i, st in steps(wf):
        run = str(st.get("run", ""))
        name = str(st.get("name", ""))
        if re.search(r"apt-get\b[^\n]*\bupdate\b", run):
            assert name.startswith(REPRODUCTION), f"{path.name}:{jn}[{i}] {name}: refreshes every apt source"
        if "postgresql-client" in run or "apt.postgresql.org" in run:
            pytest.fail(f"{path.name}:{jn}[{i}] {name}: installs PostgreSQL itself instead of the script")


def install_steps():
    out = []
    for path in WORKFLOWS:
        wf = yaml.safe_load(path.read_text())
        for jn, i, st in steps(wf):
            if "install-pg17-client.sh" in str(st.get("run", "")):
                out.append((path.name, jn, i, st, wf["jobs"][jn]))
    return out


def test_every_postgresql_17_install_uses_the_script_after_the_checkout_from_the_workspace_root():
    found = {(f, j) for f, j, *_ in install_steps()}
    assert {("prod-content-v2.yml", "backup-gate"), ("prod-content-write.yml", "backup-gate"),
            ("prod-content-backup.yml", "backup"), ("backend-auth-tests.yml", "postgres17")} <= found, found
    for f, jn, i, st, job in install_steps():
        assert st["run"].strip() == "bash .github/scripts/install-pg17-client.sh", (f, jn)
        assert st.get("working-directory") == ".", (f, jn)
        assert "if" not in st, (f, jn)                            # never skipped, never run after a failure
        first_checkout = next(k for k, s in enumerate(job["steps"]) if str(s.get("uses", "")).startswith("actions/checkout@"))
        assert first_checkout < i, (f, jn)


def test_the_ci_job_reproduces_the_failure_before_installing():
    job = yaml.safe_load((REPO / ".github/workflows/backend-auth-tests.yml").read_text())["jobs"]["postgres17"]
    names = [s.get("name", "") for s in job["steps"]]
    rep = next(k for k, n in enumerate(names) if n.startswith(REPRODUCTION))
    inst = next(k for k, s in enumerate(job["steps"]) if "install-pg17-client.sh" in str(s.get("run", "")))
    after = job["steps"][inst + 1]
    assert rep < inst
    r = job["steps"][rep]["run"]
    assert "send_error(403)" in r and "if sudo apt-get update -qq; then" in r and "not reproduced" in r
    assert "forbidden.before" in after["run"] and "zz-e2e-forbidden.list" in after["run"]


def test_the_backup_gate_keeps_every_check_and_the_import_still_waits_for_it():
    wf = yaml.safe_load((REPO / ".github/workflows/prod-content-v2.yml").read_text())
    gate = wf["jobs"]["backup-gate"]
    names = [s.get("name") or s.get("uses") for s in gate["steps"]]
    order = [next(k for k, n in enumerate(names) if n and n.startswith(p)) for p in
             ("Gate inputs", "PostgreSQL 17 client tools", "Backup run evidence", "Verify the encrypted backup")]
    assert order == sorted(order)
    verify = gate["steps"][order[3]]
    for arg in ("verify --bundle", "--manifest", "--expect-project-sha256", "--expect-run-id", "--max-age-hours",
                "--require-tables"):
        assert arg in verify["run"], arg
    assert "if" not in verify and verify["env"]["VOCABIST_BACKUP_KEY"] == "${{ secrets.VOCABIST_BACKUP_KEY }}"
    assert "run-evidence" in gate["steps"][order[2]]["run"]
    assert gate["services"]["restore-target"]["image"] == "postgres:17"
    assert wf["jobs"]["import"]["needs"] == "backup-gate"
