"""Request-body limits applied before a body is read (server.body_limit_error and the
request middleware): form bodies only on the upload route, declared sizes capped,
health checks unaffected. In process; no database."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fastapi.testclient import TestClient  # noqa: E402

import server  # noqa: E402

client = TestClient(server.app)


def test_rules():
    f = server.body_limit_error
    assert f("GET", "/api/words", {"content-type": "multipart/form-data"}) is None
    assert f("POST", "/api/auth/login", {"content-type": "application/json", "content-length": "80"}) is None
    assert f("POST", "/api/auth/login", {"content-type": "application/x-www-form-urlencoded"})[0] == 415
    assert f("POST", "/api/practice/answer", {"content-type": "multipart/form-data; boundary=x"})[0] == 415
    assert f("POST", "/api/extract-pdf", {"content-type": "multipart/form-data; boundary=x",
                                          "content-length": str(8 * 1024 * 1024)}) is None
    assert f("POST", "/api/extract-pdf", {"content-type": "multipart/form-data; boundary=x",
                                          "content-length": str(10 * 1024 * 1024)})[0] == 413
    assert f("POST", "/api/visual-capture/extract", {"content-type": "application/json",
                                                     "content-length": str(11 * 1024 * 1024)}) is None
    assert f("POST", "/api/visual-capture/extract", {"content-type": "application/json",
                                                     "content-length": str(13 * 1024 * 1024)})[0] == 413
    assert f("POST", "/api/auth/login", {"content-type": "application/json", "content-length": "x"})[0] == 400


def test_refused_before_authentication_or_parsing():
    r = client.post("/api/auth/login", data={"email": "a@b.example", "password": "x"})   # urlencoded form
    assert r.status_code == 415 and r.json()["request_id"] and r.headers["X-Request-ID"]
    big = client.post("/api/extract-pdf", files={"file": ("a.pdf", b"%PDF-" + b"0" * (9 * 1024 * 1024 + 10))})
    assert big.status_code == 413                                  # never reaches the 8 MB check after reading
    small = client.post("/api/extract-pdf", files={"file": ("a.pdf", b"%PDF-1.4")})
    assert small.status_code == 401                                # normal path: authentication runs
    assert client.get("/healthz").json() == {"status": "ok"}
