"""Tests for scripts/secret_check.py. Standard library only:

    python3 -m unittest discover -s scripts/tests -v

Every "secret" here is synthetic and assembled at runtime from fragments, so this
file never contains a credential-shaped string (and does not trip the scanners).
"""
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

import secret_check as sc  # noqa: E402


def j(*parts):
    return "".join(parts)


FAKE = {
    "postgres-url-with-password": j("postgresql", "://postgres:", "Dummy", "Pass9@", "db.example.invalid:5432/postgres"),
    "mongodb-url-with-password": j("mongodb+srv", "://app:", "Dummy", "Pass9@", "cluster0.example.invalid/db"),
    "jwt": j("ey", "J", "hbGciOiJIUzI1NiIs", ".", "ey", "J", "yb2xlIjoic2VydmljZSJ9", ".", "c2lnbmF0dXJlLWR1bW15"),
    "supabase-secret-key": j("sb_", "secret_", "A" * 12, "b" * 12),
    "nvidia-api-key": j("nv", "api-", "Z" * 20, "y" * 20),
    "resend-api-key": j("re", "_", "Abc12345", "_", "D" * 10, "e" * 10),
    "google-api-key": j("AI", "za", "S" * 35),
    "google-oauth-client-secret": j("GOC", "SPX-", "q" * 28),
    "github-token": j("gh", "p_", "R" * 36),
    "aws-access-key-id": j("AK", "IA", "ABCDEFGHIJ234567"),
    "private-key": j("-----BEGIN ", "RSA PRIVATE", " KEY-----"),
}


class Rules(unittest.TestCase):
    def test_each_synthetic_secret_is_detected_by_its_rule(self):
        for rule, value in FAKE.items():
            with self.subTest(rule=rule):
                self.assertIn(rule, sc.scan_line("app/config.py", f'value = "{value}"'))

    def test_secret_assignments(self):
        line = j("SUPABASE_SERVICE_ROLE_KEY", "=", "x9Y8z7W6v5U4t3S2r1")
        self.assertIn("secret-assignment", sc.scan_line(".env", line))
        self.assertIn("secret-assignment", sc.scan_line("render.yaml", j("NVIDIA_API_KEY", ": ", "k" * 30)))

    def test_password_literal_in_docs_but_not_in_test_fixtures(self):
        line = j('password = "', "Real", "Looking9!", '"')
        self.assertIn("password-literal", sc.scan_line("backend/migrations/README.md", line))
        self.assertEqual(sc.scan_line("backend/tests/test_auth.py", line), [])
        self.assertEqual(sc.scan_line("frontend/tests/a.test.mjs", line), [])

    def test_placeholders_and_env_references_are_ignored(self):
        clean = [
            "export SUPABASE_DB_URL='postgresql://<DB_USER>:<DB_PASSWORD>@<DB_HOST>:<DB_PORT>/<DB_NAME>'",
            'url = f"postgresql://<DB_USER>:{encoded}@<DB_HOST>:<DB_PORT>/<DB_NAME>"',
            "DATABASE_URL=${DATABASE_URL}",
            "SUPABASE_SERVICE_ROLE_KEY=<your-service-role-key>",
            'SUPABASE_SERVICE_ROLE_KEY = os.environ.get("SUPABASE_SERVICE_ROLE_KEY", "")',
            'password = os.environ["DB_PASSWORD"]',
            "RESEND_API_KEY=",
            'MONGO_URL = os.environ.get("MONGO_URL", "mongodb://localhost:27017")',
            "postgresql://postgres@localhost:5432/postgres",
        ]
        for line in clean:
            with self.subTest(line=line):
                self.assertEqual(sc.scan_line("docs/x.md", line), [])

    def test_allow_marker(self):
        line = f'value = "{FAKE["nvidia-api-key"]}"  # secret-check: allow'
        self.assertEqual(sc.scan_line("app.py", line), [])

    def test_lockfiles_are_skipped(self):
        self.assertEqual(sc.scan_lines("frontend/package-lock.json", [(1, FAKE["jwt"])]), [])

    def test_only_vendored_cloudflare_packages_are_skipped(self):
        url = FAKE["postgres-url-with-password"]
        for p in ("cloudflare-poc/python_modules/pydantic/networks.py",
                  "cloudflare-poc/.dryrun/python_modules/pydantic/networks.py",
                  "cloudflare-poc/.wheel-cache/x/METADATA"):
            self.assertEqual(sc.scan_lines(p, [(1, url)]), [], p)
        # the proof of concept's own code, its results and look-alike paths elsewhere stay scanned
        for p in ("cloudflare-poc/src/vocabist_backend/server.py", "cloudflare-poc/results/G.json",
                  "backend/python_modules/x.py", "x/cloudflare-poc/python_modules/y.py", "cloudflare-poc/wrangler.toml"):
            self.assertEqual([r for _, _, r in sc.scan_lines(p, [(1, url)])], ["postgres-url-with-password"], p)


class Cli(unittest.TestCase):
    def run_cli(self, *args, cwd=None):
        return subprocess.run([sys.executable, os.path.join(os.path.dirname(HERE), "secret_check.py"), *args],
                              capture_output=True, text=True, cwd=cwd)

    def test_files_mode_reports_location_only_never_the_value(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "settings.py")
            with open(p, "w") as fh:
                fh.write("ok = 1\n")
                fh.write(f'URL = "{FAKE["postgres-url-with-password"]}"\n')
            r = self.run_cli(p)
            self.assertEqual(r.returncode, 1)
            self.assertIn(f"{p}:2: postgres-url-with-password", r.stdout)
            self.assertNotIn("DummyPass9", r.stdout + r.stderr)

    def test_files_mode_clean(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "clean.md")
            with open(p, "w") as fh:
                fh.write("postgresql://<DB_USER>:<DB_PASSWORD>@<DB_HOST>:<DB_PORT>/<DB_NAME>\n")
            self.assertEqual(self.run_cli(p).returncode, 0)

    def test_staged_mode_blocks_a_commit_with_a_secret(self):
        with tempfile.TemporaryDirectory() as d:
            g = lambda *a: subprocess.run(["git", *a], cwd=d, check=True, capture_output=True)
            g("init", "-q")
            with open(os.path.join(d, "a.py"), "w") as fh:
                fh.write("x = 1\n")
            g("add", "a.py")
            self.assertEqual(self.run_cli("--staged", cwd=d).returncode, 0)
            with open(os.path.join(d, "a.py"), "a") as fh:
                fh.write(f'KEY = "{FAKE["resend-api-key"]}"\n')
            g("add", "a.py")
            r = self.run_cli("--staged", cwd=d)
            self.assertEqual(r.returncode, 1)
            self.assertIn("a.py:2: resend-api-key", r.stdout)
            self.assertNotIn(FAKE["resend-api-key"], r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
