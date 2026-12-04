"""Drive the POC tests against the local Workers runtime (wrangler dev on :8787).

Usage: python run_tests.py <test> [...]   tests: A B C D E F G backend all
Writes results/<test>.json. Never prints secrets: responses only carry
presence flags, counts, timings and error text.
"""
import base64
import json
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import httpx

BASE = os.environ.get("POC_BASE", "http://127.0.0.1:8787")
OUT = Path(__file__).parent / "results"
OUT.mkdir(exist_ok=True)


def call(method, path, timeout=180, **kw):
    t = time.perf_counter()
    try:
        r = httpx.request(method, BASE + path, timeout=timeout, **kw)
        ms = round((time.perf_counter() - t) * 1000)
        try:
            body = r.json()
        except Exception:
            body = r.text[:2000]
        return {"status": r.status_code, "client_ms": ms, "body": body}
    except Exception as e:  # noqa: BLE001
        return {"error": f"{type(e).__name__}: {e}", "client_ms": round((time.perf_counter() - t) * 1000)}


def save(name, data):
    (OUT / f"{name}.json").write_text(json.dumps(data, indent=1, default=str), encoding="utf-8")


def test_A():
    return {"healthz": call("GET", "/healthz"), "healthz_2": call("GET", "/healthz"),
            "info": call("GET", "/poc/info"), "info_2": call("GET", "/poc/info")}


def test_backend():
    return {"import_backend": call("GET", "/poc/import-backend"),
            "real_healthz_via_api_router": call("GET", "/readyz"),
            "real_route_auth_providers": call("GET", "/api/auth/providers"),
            "real_route_root": call("GET", "/api/"),
            "real_route_me_no_token": call("GET", "/api/auth/me"),
            "real_route_words_no_token": call("GET", "/api/words?limit=5")}


def test_B():
    return {"supabase": call("GET", "/poc/supabase"), "readyz": call("GET", "/readyz")}


def test_C():
    return {"session_fixture_and_db_lookup": call("GET", "/poc/session"),
            "real_route_me_random_token": call("GET", "/api/auth/me",
                                               headers={"Authorization": "Bearer " + "z" * 43})}


def test_D():
    return {"bcrypt": call("GET", "/poc/bcrypt"),
            "real_login_unknown_email": call("POST", "/api/auth/login",
                                             json={"email": "nobody-poc@example.invalid", "password": "x" * 10})}


def test_D2():
    out = {}
    for op in ("noop", "direct_verify", "direct_hash", "passlib_verify", "noop"):
        runs = [call("GET", f"/poc/bcrypt-op?op={op}") for _ in range(3)]
        out[op] = {"client_ms": [r.get("client_ms") for r in runs],
                   "bodies": [r.get("body") for r in runs]}
    return out


def test_E():
    return {"nvidia": call("GET", "/poc/nvidia")}


class _Echo(BaseHTTPRequestHandler):
    sizes = []

    def do_POST(self):  # noqa: N802
        n = int(self.headers.get("Content-Length", "0"))
        self.rfile.read(n)
        _Echo.sizes.append(n)
        body = json.dumps({"choices": [{"message": {"content": "[]"}}],
                           "usage": {"prompt_tokens": 1, "completion_tokens": 1}}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


def test_F():
    srv = HTTPServer(("127.0.0.1", 8799), _Echo)
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    results = {}
    try:
        for mb in (1, 4, 7):
            raw = os.urandom(mb * 1024 * 1024)  # synthetic bytes, not a real image
            data_url = "data:image/jpeg;base64," + base64.b64encode(raw).decode()
            _Echo.sizes.clear()
            r = call("POST", "/poc/visual-memory",
                     json={"image": data_url, "echo_base_url": "http://127.0.0.1:8799"})
            r["upstream_request_bytes"] = list(_Echo.sizes)
            r["request_body_chars"] = len(data_url)
            results[f"{mb}MB_raw"] = r
    finally:
        srv.shutdown()
    return results


def test_G():
    a = call("GET", "/poc/bg/start?mode=create_task&delay=3")
    b = call("GET", "/poc/bg/start?mode=wait_until&delay=3")
    c = call("GET", "/poc/bg/start?mode=create_task&delay=45")
    time.sleep(12)
    s1 = call("GET", "/poc/bg/status")
    time.sleep(45)
    s2 = call("GET", "/poc/bg/status")
    return {"start_create_task_3s": a, "start_wait_until_3s": b, "start_create_task_45s": c,
            "status_after_12s": s1, "status_after_57s": s2}


def test_TTS():
    return {"tts": call("GET", "/poc/tts")}


def test_F7():
    """Single 7 MB (raw) synthetic image on a FRESH isolate (run right after a restart)."""
    srv = HTTPServer(("127.0.0.1", 8799), _Echo)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        info0 = call("GET", "/poc/import-backend")
        raw = os.urandom(7 * 1024 * 1024)
        data_url = "data:image/jpeg;base64," + base64.b64encode(raw).decode()
        r = call("POST", "/poc/visual-memory", json={"image": data_url, "echo_base_url": "http://127.0.0.1:8799"})
        return {"after_backend_import": info0, "single_7MB": r}
    finally:
        srv.shutdown()


TESTS = {"A": test_A, "backend": test_backend, "B": test_B, "C": test_C, "D": test_D,
         "D2": test_D2, "E": test_E, "F": test_F, "G": test_G, "TTS": test_TTS, "F7": test_F7}

if __name__ == "__main__":
    names = sys.argv[1:] or ["A"]
    if names == ["all"]:
        names = list(TESTS)
    for n in names:
        res = TESTS[n]()
        save(n, res)
        print(n, "done")
