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


def test_body_without_content_length_is_bounded_while_streaming():
    """Chunked bodies declare no size, so only the streaming limit (FastAPI/Starlette
    max_body_size, app and /extract-pdf) can stop them."""
    boundary = "vocabistboundary"

    def chunks(total):
        yield (f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"a.pdf\"\r\n"
               "Content-Type: application/pdf\r\n\r\n%PDF-").encode()
        sent, piece = 0, b"0" * (256 * 1024)
        while sent < total:
            yield piece
            sent += len(piece)
        yield f"\r\n--{boundary}--\r\n".encode()

    r = client.post("/api/extract-pdf", content=chunks(10 * 1024 * 1024),
                    headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
    assert r.status_code == 413
    big_json = client.post("/api/visual-capture/extract", content=(b"x" * (1024 * 1024) for _ in range(13)),
                           headers={"Content-Type": "application/json"})
    assert big_json.status_code == 413


def test_json_endpoints_need_a_json_content_type():
    # FastAPI >= 0.132 strict_content_type: a JSON body sent as text/plain is refused (422).
    r = client.post("/api/auth/login", content=b'{"email": "a@b.example", "password": "x"}',
                    headers={"Content-Type": "text/plain"})
    assert r.status_code == 422
