"""Deploy the Vocabist API to the STAGING Worker (vocabist-api-staging).

Prerequisite (once): `npx wrangler login` (browser consent by the account owner).

Steps:
  1. sync_backend.py: fresh read-only copy of backend/ into src/vocabist_backend
  2. secrets: for each required name, read the value from ../backend/.env and
     pipe it to `wrangler secret put NAME` via stdin. Values are never printed,
     logged, or written to disk by this script.
  3. `pywrangler deploy` (uploads the Worker; prints the workers.dev URL)

Usage:  python deploy_staging.py [--skip-secrets] [--dry-run]
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ENV_FILE = HERE.parent / "backend" / ".env"
REQUIRED = ["SUPABASE_URL", "SUPABASE_SERVICE_ROLE_KEY", "NVIDIA_API_KEY"]
OPTIONAL = ["GOOGLE_OAUTH_CLIENT_IDS", "ADMIN_EMAILS"]


def read_env(path: Path) -> dict:
    vals = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        v = v.strip()
        if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
            v = v[1:-1]
        vals[k.strip()] = v
    return vals


def npx():
    return shutil.which("npx.cmd") or shutil.which("npx") or "npx"


def put_secret(name: str, value: str) -> bool:
    r = subprocess.run([npx(), "--yes", "wrangler", "secret", "put", name],
                       input=value, text=True, capture_output=True, cwd=HERE)
    ok = r.returncode == 0
    print(f"secret {name}: {'set' if ok else 'FAILED (rc=%d)' % r.returncode}")
    if not ok:
        # stderr may echo the command but never the value (it went to stdin)
        print("  " + (r.stderr or r.stdout).strip().splitlines()[-1][:200] if (r.stderr or r.stdout) else "")
    return ok


def main() -> int:
    args = set(sys.argv[1:])
    subprocess.run([sys.executable, str(HERE / "sync_backend.py")], check=True)
    if "--skip-secrets" not in args and "--dry-run" not in args:
        env = read_env(ENV_FILE)
        missing = [k for k in REQUIRED if not env.get(k)]
        if missing:
            print("missing required values in backend/.env: " + ", ".join(missing))
            return 2
        for k in REQUIRED + [k for k in OPTIONAL if env.get(k)]:
            if not put_secret(k, env[k]):
                return 3
    cmd = ["uv", "run", "pywrangler", "deploy"] + (["--dry-run", "--outdir", ".dryrun"] if "--dry-run" in args else [])
    return subprocess.run(cmd, cwd=HERE).returncode


if __name__ == "__main__":
    raise SystemExit(main())
