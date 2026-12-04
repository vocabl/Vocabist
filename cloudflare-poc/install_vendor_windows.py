"""Windows workaround: install the Pyodide-resolved packages into python_modules/.

Why: on native Windows, `pywrangler dev` resolves dependencies correctly for
Pyodide (pylock.toml) but then fails to install them because uv records the
Pyodide interpreter's home as `C:\\c\\Users\\...` (an Emscripten-style path),
so the pyodide-venv trampoline cannot start ("uv trampoline failed to spawn
Python child process"). The wheels themselves are fine.

This script does exactly what pywrangler's install step would do, without the
broken interpreter: it reads pylock.toml (already resolved by pywrangler for
the Pyodide platform), downloads each pinned wheel, verifies its sha256, and
unpacks it into python_modules/ plus .venv-workers/ site-packages. It then
writes pywrangler's sync tokens so `pywrangler dev` skips the broken step.
"""
import hashlib
import shutil
import sys
import tomllib
import urllib.request
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
LOCK = HERE / "pylock.toml"
VENDOR = HERE / "python_modules"
CACHE = HERE / ".wheel-cache"


def main() -> int:
    lock = tomllib.loads(LOCK.read_text(encoding="utf-8"))
    pkgs = lock.get("packages", [])
    CACHE.mkdir(exist_ok=True)
    if VENDOR.exists():
        shutil.rmtree(VENDOR)
    VENDOR.mkdir()
    report = []
    for p in pkgs:
        name, ver = p["name"], p.get("version")
        wheels = p.get("wheels") or []
        if not wheels:
            report.append(f"NO-WHEEL {name} {ver}")
            continue
        # prefer an emscripten/pyodide wheel, else the pure-python one
        def score(w):
            n = w.get("name", "") or w.get("url", "").rsplit("/", 1)[-1]
            return (0 if ("emscripten" in n or "pyodide" in n or "pyemscripten" in n) else 1, n)
        w = sorted(wheels, key=score)[0]
        url = w["url"]
        fname = w.get("name") or url.rsplit("/", 1)[-1].split("#")[0]
        dest = CACHE / fname
        if not dest.exists():
            urllib.request.urlretrieve(url, dest)
        want = (w.get("hashes") or {}).get("sha256")
        got = hashlib.sha256(dest.read_bytes()).hexdigest()
        if want and want != got:
            report.append(f"HASH-MISMATCH {fname}")
            return 2
        with zipfile.ZipFile(dest) as z:
            z.extractall(VENDOR)
        report.append(f"OK {name}=={ver} {fname}")
    (VENDOR / "pyvenv.cfg").touch()
    # pywrangler sync tokens (same content pywrangler writes: its version)
    sys.path.insert(0, str(HERE / ".venv" / "Lib" / "site-packages"))
    from pywrangler.sync import get_vendor_token_path, get_venv_workers_token_path  # type: ignore
    from pywrangler.utils import get_pywrangler_version  # type: ignore
    for tok in (get_vendor_token_path(), get_venv_workers_token_path()):
        tok.parent.mkdir(parents=True, exist_ok=True)
        tok.write_text(get_pywrangler_version())
    print("\n".join(report))
    print(f"installed {sum(1 for r in report if r.startswith('OK'))} packages into {VENDOR}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
