#!/usr/bin/env python3
"""Block obvious credentials before they are committed. No dependencies.

    python3 scripts/secret_check.py --staged          # added lines in the index (pre-commit)
    python3 scripts/secret_check.py FILE [FILE ...]   # whole files

Prints only "path:line: rule" for each hit, never the matched text, and exits 1 if
anything was found. Gitleaks (CI, and the pre-commit hook when installed) is the
thorough scanner; this is the fast, always-available first line.

Placeholders such as <DB_PASSWORD>, ${VAR}, {encoded} or your-key-here are ignored.
To accept a reviewed false positive, end the line with:  # secret-check: allow
"""
from __future__ import annotations

import re
import subprocess
import sys
from typing import Iterable, List, Tuple

ALLOW_MARK = "secret-check: allow"

# (rule id, compiled regex). Keep in sync with .gitleaks.toml custom rules.
RULES: List[Tuple[str, "re.Pattern[str]"]] = [
    ("postgres-url-with-password",
     re.compile(r"\bpostgres(?:ql)?(?:\+[a-z0-9]+)?://[^:/@\s'\"<>{}$]+:([^@\s'\"<>{}$]{3,})@", re.I)),
    ("mongodb-url-with-password",
     re.compile(r"\bmongodb(?:\+srv)?://[^:/@\s'\"<>{}$]+:([^@\s'\"<>{}$]{3,})@", re.I)),
    ("jwt", re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}")),
    ("supabase-secret-key", re.compile(r"\bsb_secret_[A-Za-z0-9_-]{20,}")),
    ("nvidia-api-key", re.compile(r"\bnvapi-[A-Za-z0-9_-]{30,}")),
    ("resend-api-key", re.compile(r"\bre_[A-Za-z0-9]{6,}_[A-Za-z0-9]{16,}\b")),
    ("google-api-key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b")),
    ("google-oauth-client-secret", re.compile(r"\bGOCSPX-[A-Za-z0-9_-]{20,}")),
    ("github-token", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{40,})")),
    ("aws-access-key-id", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("private-key", re.compile(r"-----BEGIN (?:RSA |EC |DSA |OPENSSH |PGP |ENCRYPTED )?PRIVATE KEY")),
    # KEY=value / "key": "value" assignments of named secrets with a real-looking value.
    ("secret-assignment", re.compile(
        r"(?i)\b(?:supabase_service_role_key|service_role_key|nvidia_api_key|resend_api_key|"
        r"supabase_db_url|database_url|db_password|postgres_password|google_oauth_client_secret)"
        r"\s*[:=]\s*['\"]?([^\s'\"<>{}$#()][^\s'\"<>{}#()]{11,})(?=['\"\s,;]|$)")),
    # password = "literal" (code and docs). Test fixtures are excluded by path below.
    ("password-literal", re.compile(r"(?i)\b(?:db_?)?pass(?:word|wd)?\s*[:=]\s*['\"]([^'\"\s<>{}$]{8,})['\"]")),
]

PLACEHOLDER = re.compile(
    r"(?i)^(?:x{3,}|\*{3,}|\.{3,}|changeme|change[-_]?me|example|placeholder|redacted|your[-_].*|<.*>|\$\{.*\}|\{.*\})$")

# Values that read configuration instead of holding it.
CODE_REFERENCE = re.compile(r"^(?:os\.|process\.env|getenv|environ|env\[|ENV\[|secrets\.|self\.|settings\.)")

# Paths where synthetic passwords are expected (fixtures for throwaway test accounts).
PASSWORD_LITERAL_EXEMPT = re.compile(r"(^|/)(tests?|__tests__|fixtures)/|(^|/)test_[^/]*\.py$|\.test\.[mc]?[jt]sx?$")
# Never scanned: generated lockfiles (integrity hashes) and binary assets.
SKIP_PATHS = re.compile(r"(^|/)(package-lock\.json|yarn\.lock|pnpm-lock\.yaml)$|\.(png|jpe?g|gif|webp|ttf|otf|ico|apk|aab)$", re.I)
# Third-party packages vendored by the Cloudflare Workers proof of concept (pywrangler output:
# pydantic, cryptography, passlib, dnspython, pyjwt ...). Their docs and tests contain example
# credentials. Only these generated directories are skipped: cloudflare-poc/src, its results
# and every other path stay scanned. Keep in sync with the path allowlist in .gitleaks.toml.
VENDORED_PATHS = re.compile(r"^cloudflare-poc/(?:\.dryrun/)?python_modules/|^cloudflare-poc/\.wheel-cache/")


def scan_line(path: str, line: str) -> List[str]:
    if ALLOW_MARK in line:
        return []
    hits = []
    for rule, rx in RULES:
        if rule == "password-literal" and PASSWORD_LITERAL_EXEMPT.search(path):
            continue
        for m in rx.finditer(line):
            value = m.group(1) if m.groups() else m.group(0)
            if value and (PLACEHOLDER.match(value) or CODE_REFERENCE.match(value)):
                continue
            hits.append(rule)
            break
    return hits


def scan_lines(path: str, lines: Iterable[Tuple[int, str]]) -> List[Tuple[str, int, str]]:
    if SKIP_PATHS.search(path) or VENDORED_PATHS.search(path):
        return []
    out = []
    for n, text in lines:
        for rule in scan_line(path, text):
            out.append((path, n, rule))
    return out


def staged_added_lines() -> Iterable[Tuple[str, int, str]]:
    diff = subprocess.run(
        ["git", "diff", "--cached", "--no-color", "--unified=0", "--diff-filter=ACMR"],
        check=True, capture_output=True, text=True, errors="replace",
    ).stdout
    path, n = None, 0
    for raw in diff.splitlines():
        if raw.startswith("+++ "):
            path = raw[6:] if raw.startswith("+++ b/") else None
        elif raw.startswith("@@"):
            m = re.search(r"\+(\d+)", raw)
            n = int(m.group(1)) if m else 0
        elif raw.startswith("+") and path:
            yield path, n, raw[1:]
            n += 1


def main(argv: List[str]) -> int:
    findings: List[Tuple[str, int, str]] = []
    if argv[:1] == ["--staged"]:
        by_path: dict = {}
        for path, n, text in staged_added_lines():
            by_path.setdefault(path, []).append((n, text))
        for path, lines in by_path.items():
            findings += scan_lines(path, lines)
    elif argv:
        for path in argv:
            try:
                with open(path, encoding="utf-8", errors="replace") as fh:
                    findings += scan_lines(path, enumerate(fh, 1))
            except (IsADirectoryError, FileNotFoundError):
                continue
    else:
        print(__doc__.strip(), file=sys.stderr)
        return 2
    for path, n, rule in findings:
        print(f"{path}:{n}: {rule}")
    if findings:
        print(
            f"\nsecret-check: {len(findings)} possible credential(s). Values are not shown.\n"
            "Move the value to an environment variable (see docs/SECRETS.md). If it is a reviewed\n"
            "false positive, end the line with '# secret-check: allow'.",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
