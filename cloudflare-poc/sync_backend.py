"""Copy the backend's runtime modules into src/vocabist_backend/ (read-only snapshot).

The original backend/ is never modified. The copy is git-ignored. Secrets,
tests, migrations, tools and local AI state are excluded (same spirit as
backend/.dockerignore).
"""
import shutil
from pathlib import Path

HERE = Path(__file__).resolve().parent
SRC = HERE.parent / "backend"
DST = HERE / "src" / "vocabist_backend"
EXCLUDE_DIRS = {"tests", "migrations", "tools", "__pycache__", ".pytest_cache"}
EXCLUDE_FILES = {".env", "expansion_results.json", "expansion_continuation.json",
                 "Dockerfile", ".dockerignore", ".gcloudignore", ".gitignore",
                 "requirements.txt", "requirements-dev.txt"}
EXCLUDE_STATE = {"config.json", "usage.jsonl"}


def main():
    if DST.exists():
        shutil.rmtree(DST)
    n = 0
    for p in SRC.rglob("*"):
        rel = p.relative_to(SRC)
        if any(part in EXCLUDE_DIRS for part in rel.parts):
            continue
        if p.is_dir():
            continue
        if p.name in EXCLUDE_FILES or p.name.endswith((".env", ".pyc", ".log")):
            continue
        if rel.parts[:2] == ("ai", "state") and (p.name in EXCLUDE_STATE or "jobs" in rel.parts):
            continue
        out = DST / rel
        out.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(p, out)
        n += 1
    print(f"copied {n} files to {DST}")


if __name__ == "__main__":
    main()
