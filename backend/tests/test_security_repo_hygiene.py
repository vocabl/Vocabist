"""Repository hygiene (SEC-01, SEC-13): no credential-bearing connection strings or test
passwords in tracked files, no tracked .env files. Runs over `git ls-files`; skipped outside a
Git checkout. Prints only path:line, never matched text."""
import os
import re
import subprocess

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))


def tracked():
    try:
        out = subprocess.run(["git", "-C", ROOT, "ls-files", "-z"], capture_output=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError):
        pytest.skip("not a git checkout")
    return [p for p in out.decode().split("\0") if p]


def read(path):
    try:
        with open(os.path.join(ROOT, path), "r", encoding="utf-8", errors="ignore") as f:
            return f.read()
    except OSError:
        return ""


# scheme://user:password@host where the password is not a placeholder
DB_URL = re.compile(r"postgres(?:ql)?://[^:@/\s'\"]+:([^@\s'\"/]{4,})@", re.I)
PLACEHOLDER = re.compile(r"^[<{$].*|.*[>}]$|^\*+$|^x+$|^password$|^your[-_ ]|^<.*>$|^\{.*\}$", re.I)


def test_sec01_no_connection_string_with_a_password_in_tracked_files():
    hits = []
    for path in tracked():
        if path.endswith((".lock", "package-lock.json")) or path.startswith("backend/tests/test_security_repo_hygiene"):
            continue
        for n, line in enumerate(read(path).splitlines(), 1):
            for m in DB_URL.finditer(line):
                if not PLACEHOLDER.match(m.group(1)):
                    hits.append(f"{path}:{n}")
    # scripts/tests holds synthetic secrets for the scanner's own self-test
    hits = [h for h in hits if not h.startswith("scripts/tests/")]
    assert not hits, f"credential-bearing database URL in: {hits}"


def test_sec01_no_literal_database_password_assignment():
    pat = re.compile(r"""(?i)\b(db_?pass(word)?|database_password|postgres_password)\b\s*[:=]\s*["'][^"'<>{$\s]{6,}["']""")
    hits = []
    for path in tracked():
        if path.endswith((".lock", "package-lock.json")) or path.startswith(("scripts/tests/", "backend/tests/test_security_repo_hygiene")):
            continue
        for n, line in enumerate(read(path).splitlines(), 1):
            if pat.search(line):
                hits.append(f"{path}:{n}")
    assert not hits, f"literal database password in: {hits}"


def test_sec01_no_env_file_is_tracked_except_examples():
    bad = [p for p in tracked() if re.search(r"(^|/)\.env(\.|$)", p) and not p.endswith(".example")]
    assert not bad, bad


def test_sec01_service_role_key_never_appears_in_frontend_sources():
    hits = []
    for path in tracked():
        if path.startswith("frontend/") and path.endswith((".ts", ".tsx", ".js", ".json", ".mjs")) \
                and not path.endswith("package-lock.json") and "/tests/" not in path:
            if re.search(r"SERVICE_ROLE|service_role|NVIDIA_API_KEY|nvapi-|sb_secret_", read(path)):
                hits.append(path)
    assert not hits, hits
