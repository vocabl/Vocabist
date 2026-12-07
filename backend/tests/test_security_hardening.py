"""Security regression tests, batch 3 (audit 2026-12-07): SEC-09 API docs, SEC-10 headers,
SEC-11 CORS, SEC-12 filter injection, SEC-16 outbound URL checks."""
import asyncio
import json
import os
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
BACKEND = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, BACKEND)
sys.path.insert(0, HERE)

import server  # noqa: E402
from db.supabase_repo import like_contains, pgrst_quote  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402


def in_fresh_process(env_extra: dict, code: str):
    """Run `code` in a new interpreter: the app reads docs/CORS settings at import time."""
    env = {k: v for k, v in os.environ.items() if not k.startswith(("VOCABIST_ENV", "CORS_ORIGINS"))}
    env.update({"DB_BACKEND": "supabase", "SUPABASE_URL": "http://127.0.0.1:9", "SUPABASE_SERVICE_ROLE_KEY": "dummy-local-only",
                "VOCABIST_AI_STATE_DIR": "/tmp/vocabist-hardening-test", "PYTHONDONTWRITEBYTECODE": "1"})
    env.update(env_extra)
    prog = ("import sys, json; sys.path.insert(0, %r)\nfrom fastapi.testclient import TestClient\nimport server\n"
            "c = TestClient(server.app, raise_server_exceptions=False)\n" % BACKEND) + code
    out = subprocess.run([sys.executable, "-c", prog], capture_output=True, text=True, env=env, cwd=BACKEND, timeout=120)
    assert out.returncode == 0, out.stderr[-1500:]
    return json.loads(out.stdout.strip().splitlines()[-1])


# ------------------------------------------------------------------ SEC-09
def test_sec09_docs_and_schema_are_off_by_default_in_production():
    r = in_fresh_process({}, "print(json.dumps([c.get(p).status_code for p in ('/docs','/redoc','/openapi.json','/docs/oauth2-redirect')]))")
    assert r == [404, 404, 404, 404]


@pytest.mark.parametrize("env", ["production", "staging", "", "Production", "prod"])
def test_sec09_only_development_and_test_enable_docs(env):
    r = in_fresh_process({"VOCABIST_ENV": env}, "print(json.dumps([c.get(p).status_code for p in ('/docs','/openapi.json')]))")
    assert r == [404, 404]


@pytest.mark.parametrize("env", ["development", "test"])
def test_sec09_docs_remain_available_for_development(env):
    r = in_fresh_process({"VOCABIST_ENV": env}, "print(json.dumps([c.get(p).status_code for p in ('/docs','/openapi.json')]))")
    assert r == [200, 200]


def test_sec09_admin_routes_are_still_protected_when_docs_are_hidden():
    r = in_fresh_process({}, "print(json.dumps([c.get('/api/admin/dashboard').status_code, c.get('/api/admin/openapi.json').status_code, c.get('/api/admin/me').status_code]))")
    assert r == [401, 401, 401]


def test_sec09_the_schema_is_still_buildable_for_admins_and_tests():
    spec = server.app.openapi()
    assert sum(1 for p in spec["paths"] if p.startswith("/api/admin")) >= 40


# ------------------------------------------------------------------ SEC-10
def test_sec10_security_headers_on_every_kind_of_response():
    c = TestClient(server.app, raise_server_exceptions=False)
    for path, status in (("/healthz", 200), ("/api/", 200), ("/api/words", 401), ("/api/missing", 404)):
        r = c.get(path)
        assert r.status_code == status, path
        h = r.headers
        assert h["x-content-type-options"] == "nosniff", path
        assert h["referrer-policy"] == "no-referrer" and h["x-frame-options"] == "DENY", path
        assert h["strict-transport-security"].startswith("max-age=") and "preload" not in h["strict-transport-security"], path
        assert "frame-ancestors 'none'" in h["content-security-policy"], path
        assert "x-request-id" in h, path
    assert c.get("/api/words").headers["cache-control"] == "no-store"
    assert c.get("/api/").headers["cache-control"] == "no-store"


def test_sec10_refused_requests_also_carry_the_headers():
    c = TestClient(server.app, raise_server_exceptions=False)
    r = c.post("/api/auth/login", content=b"x", headers={"content-type": "application/x-www-form-urlencoded"})
    assert r.status_code == 415 and r.headers["x-content-type-options"] == "nosniff"


def test_sec10_pages_and_cached_audio_keep_their_own_headers():
    c = TestClient(server.app, raise_server_exceptions=False)
    page = c.get("/reset-password")
    assert "nonce-" in page.headers["content-security-policy"] and page.headers["cache-control"] == "no-store"
    assert "nonce-" in c.get("/verify-email").headers["content-security-policy"]
    from fastapi.responses import Response
    resp = Response(b"x", headers={"Cache-Control": "public, max-age=31536000, immutable"})
    server.apply_security_headers(resp, "/api/tts/abc.wav")
    assert resp.headers["cache-control"] == "public, max-age=31536000, immutable"


# ------------------------------------------------------------------ SEC-11
CORS_PROBE = ("def probe(origin):\n"
              "    r = c.options('/api/auth/login', headers={'Origin': origin, 'Access-Control-Request-Method': 'POST'})\n"
              "    g = c.get('/api/auth/providers', headers={'Origin': origin})\n"
              "    return [r.headers.get('access-control-allow-origin'), r.headers.get('access-control-allow-credentials'), g.headers.get('access-control-allow-origin')]\n"
              "print(json.dumps({o: probe(o) for o in ('https://evil.example', 'https://app.vocabist.example')}))")


def test_sec11_default_allows_no_cross_origin_access():
    r = in_fresh_process({}, CORS_PROBE)
    assert r["https://evil.example"] == [None, None, None] and r["https://app.vocabist.example"] == [None, None, None]


def test_sec11_listed_origins_only():
    r = in_fresh_process({"CORS_ORIGINS": "https://app.vocabist.example"}, CORS_PROBE)
    assert r["https://app.vocabist.example"][0] == "https://app.vocabist.example"
    assert r["https://evil.example"][0] is None and r["https://evil.example"][2] is None


def test_sec11_wildcard_must_be_asked_for_and_never_carries_credentials():
    r = in_fresh_process({"CORS_ORIGINS": "*"}, CORS_PROBE)
    assert r["https://evil.example"][0] == "*" and r["https://evil.example"][1] is None


# ------------------------------------------------------------------ SEC-12
def test_sec12_values_are_quoted_so_filter_syntax_stays_data():
    assert pgrst_quote("abate") == '"abate"'
    assert pgrst_quote('a,b)(c."d\\e') == '"a,b)(c.\\"d\\\\e"'
    assert like_contains("100%_x\\y") == "%100\\%\\_x\\\\y%"


def test_sec12_list_words_builds_one_quoted_pattern_for_hostile_input():
    from db.supabase_repo import SupabaseRepository

    class Q:
        def __init__(self):
            self.or_arg = None

        def eq(self, *a): return self
        def contains(self, *a): return self
        def order(self, *a, **k): return self
        def range(self, *a): return self
        def or_(self, arg):
            self.or_arg = arg
            return self

        async def execute(self):
            return type("R", (), {"count": 0, "data": []})()

    q = Q()

    class Table:
        def select(self, *a, **k): return q

    class Client:
        def table(self, name): return Table()

    repo = SupabaseRepository.__new__(SupabaseRepository)

    async def _client():
        return Client()
    repo._client = _client
    hostile = 'x%,id.neq.0),(status.eq.DRAFT'
    asyncio.run(repo.list_words(hostile, None, None, None, 0, 10))
    pattern = pgrst_quote(like_contains(hostile))
    assert q.or_arg == f"headword.ilike.{pattern},simple_definition.ilike.{pattern}"
    # the hostile text never appears outside a quoted value, so it cannot add a condition
    assert q.or_arg.count('"') == 4 and "\\%" in q.or_arg


def test_sec12_graph_batch_quotes_every_identifier():
    from db.supabase_repo import SupabaseRepository
    captured = {}

    class Q:
        def eq(self, *a): return self
        def or_(self, arg):
            captured["or"] = arg
            return self

        async def execute(self):
            return type("R", (), {"data": []})()

    class Table:
        def select(self, *a, **k): return Q()

    class Client:
        def table(self, n): return Table()
    repo = SupabaseRepository.__new__(SupabaseRepository)

    async def _client():
        return Client()
    repo._client = _client
    asyncio.run(repo.load_words_for_graph_batch(["a,b", "c"], ["k)"], ['h"q']))
    assert captured["or"] == 'id.in.("a,b","c"),canonical_key.in.("k)"),headword.in.("h\\"q")'


def test_sec12_long_search_is_refused_before_the_database():
    c = TestClient(server.app, raise_server_exceptions=False)
    assert c.get("/api/words?search=" + "a" * 101).status_code == 401           # auth first
    assert c.get("/api/search/hybrid?q=" + "a" * 201).status_code == 401


# ------------------------------------------------------------------ SEC-16
@pytest.mark.parametrize("url,ok", [
    ("https://api.dictionaryapi.dev/media/pronunciations/en/abate-us.mp3", True),
    ("https://example.org/a.mp3", True),
    ("http://example.org/a.mp3", False),
    ("https://127.0.0.1/a.mp3", False),
    ("https://169.254.169.254/latest/meta-data/", False),
    ("https://[::1]/a.mp3", False),
    ("https://10.0.0.5/a.mp3", False),
    ("https://localhost/a.mp3", False),
    ("https://intranet/a.mp3", False),
    ("https://service.internal/a.mp3", False),
    ("https://user:pw@example.org/a.mp3", False),
    ("https://example.org:8443/a.mp3", False),
    ("ftp://example.org/a.mp3", False),
    ("file:///etc/passwd", False),
    ("", False), (None, False),
])
def test_sec16_outbound_audio_urls_must_be_public_https(url, ok):
    assert server.safe_public_https_url(url) is ok


def test_sec16_a_redirect_to_an_internal_address_is_not_followed(monkeypatch):
    requested = []

    class Resp:
        def __init__(self, status, headers=None, content=b""):
            self.status_code, self.headers, self.content = status, headers or {}, content

    class Client:
        def __init__(self, *a, **k):
            assert k.get("follow_redirects") is False

        async def __aenter__(self): return self
        async def __aexit__(self, *a): return False

        async def get(self, url, **k):
            requested.append(url)
            return Resp(302, {"location": "https://169.254.169.254/latest/meta-data/"})
    monkeypatch.setattr(server.httpx, "AsyncClient", Client)
    server._AUDIO_URL_CHECKS.clear()
    assert asyncio.run(server.audio_url_ok("https://example.org/redirect.mp3")) is False
    assert requested == ["https://example.org/redirect.mp3"]


def test_sec16_a_normal_redirect_to_a_public_host_still_works(monkeypatch):
    class Resp:
        def __init__(self, status, headers=None, content=b""):
            self.status_code, self.headers, self.content = status, headers or {}, content

    class Client:
        def __init__(self, *a, **k): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *a): return False

        async def get(self, url, **k):
            if "cdn" not in url:
                return Resp(301, {"location": "https://cdn.example.org/a.mp3"})
            return Resp(206, {"content-type": "audio/mpeg"}, b"ID3")
    monkeypatch.setattr(server.httpx, "AsyncClient", Client)
    server._AUDIO_URL_CHECKS.clear()
    assert asyncio.run(server.audio_url_ok("https://example.org/a.mp3")) is True


def test_sec16_the_audio_check_cache_is_bounded(monkeypatch):
    class Client:
        def __init__(self, *a, **k): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *a): return False
        async def get(self, *a, **k): raise RuntimeError("offline")
    monkeypatch.setattr(server.httpx, "AsyncClient", Client)
    server._AUDIO_URL_CHECKS.clear()

    async def go():
        for i in range(server._AUDIO_URL_CHECKS_MAX + 50):
            await server.audio_url_ok(f"https://example.org/{i}.mp3")
    asyncio.run(go())
    assert len(server._AUDIO_URL_CHECKS) <= server._AUDIO_URL_CHECKS_MAX


def test_sec16_workflow_actions_are_pinned_to_commit_hashes():
    import re
    wf = os.path.join(BACKEND, "..", ".github", "workflows")
    if not os.path.isdir(wf):
        pytest.skip("no workflows directory")
    unpinned = []
    for name in sorted(os.listdir(wf)):
        for n, line in enumerate(open(os.path.join(wf, name), encoding="utf-8"), 1):
            m = re.search(r"uses:\s*([\w./-]+)@(\S+)", line)
            if m and not m.group(1).startswith("./") and not re.fullmatch(r"[0-9a-f]{40}", m.group(2)):
                unpinned.append(f"{name}:{n}")
    assert not unpinned, unpinned


def test_sec16_frontend_uses_one_package_manager():
    pkg = json.load(open(os.path.join(BACKEND, "..", "frontend", "package.json")))
    assert "packageManager" not in pkg                       # CI and the lockfile are npm
    assert os.path.exists(os.path.join(BACKEND, "..", "frontend", "package-lock.json"))


def test_sec16_the_first_url_is_checked_before_any_request_is_made(monkeypatch):
    """Found by mutation testing in the pre-deployment review: removing the up-front check on the
    first URL was not detected, because only redirect hops and the helper were tested."""
    created = []

    class Client:
        def __init__(self, *a, **k):
            created.append(1)               # (an exception here would be swallowed by audio_url_ok)
            raise RuntimeError("unreachable")
    monkeypatch.setattr(server.httpx, "AsyncClient", Client)
    server._AUDIO_URL_CHECKS.clear()
    for url in ("https://169.254.169.254/latest/meta-data/", "https://127.0.0.1/a.mp3", "http://example.org/a.mp3",
                "https://localhost/a.mp3", "https://intranet/a.mp3", None, ""):
        assert asyncio.run(server.audio_url_ok(url)) is False, url
    assert created == [], "an HTTP client was created for an unsafe address"
