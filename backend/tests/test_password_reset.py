"""Password reset: API behaviour, security properties and email provider.

In-memory repository and a capturing email sender; no database, no network.
"""
import copy
import hashlib
import logging
import os
import re
import sys
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import email_delivery  # noqa: E402
import password_reset  # noqa: E402
import server  # noqa: E402
from passwords import hash_password  # noqa: E402

OLD_PASSWORD = "old-password-1"
NEW_PASSWORD = "brand-new-password-2"


class ResetRepo:
    def __init__(self):
        self.users = {
            "u1": {"user_id": "u1", "email": "learner@x.org", "name": "L", "tier": "free",
                   "onboarded": True, "password_hash": hash_password(OLD_PASSWORD)},
            "u2": {"user_id": "u2", "email": "other@x.org", "name": "O", "tier": "free",
                   "onboarded": True, "password_hash": hash_password("other-password-1")},
            "g1": {"user_id": "g1", "email": "google@x.org", "name": "G", "tier": "free",
                   "onboarded": True, "password_hash": None},
        }
        self.sessions = {}
        self.resets = {}
        self.events = []

    async def get_user_by_email(self, email):
        return copy.deepcopy(next((u for u in self.users.values() if u["email"] == email), None))

    async def get_user_by_id(self, uid):
        return copy.deepcopy(self.users.get(uid))

    async def update_user(self, uid, upd):
        self.users[uid].update(upd)

    async def create_session(self, doc):
        self.sessions[doc["session_token"]] = dict(doc)

    async def get_session(self, token):
        return copy.deepcopy(self.sessions.get(token))

    async def delete_session(self, token):
        self.sessions.pop(token, None)

    async def delete_user_sessions(self, uid):
        for t in [t for t, s in self.sessions.items() if s["user_id"] == uid]:
            del self.sessions[t]

    async def create_password_reset(self, doc):
        assert doc["token_hash"] not in self.resets
        self.resets[doc["token_hash"]] = dict(doc)

    async def get_password_reset(self, h):
        return copy.deepcopy(self.resets.get(h))

    async def consume_password_reset(self, h, now):
        d = self.resets.get(h)
        if not d or d["used_at"] is not None or d["expires_at"] <= now:
            return None
        d["used_at"] = now
        return copy.deepcopy(d)

    async def invalidate_password_resets(self, uid, now):
        for d in self.resets.values():
            if d["user_id"] == uid and d["used_at"] is None:
                d["used_at"] = now

    async def log_event(self, uid, ev, props):
        self.events.append((uid, ev))


class CapturingSender(email_delivery.EmailSender):
    name = "capture"

    def __init__(self):
        self.sent = []

    async def send(self, message):
        self.sent.append(message)


@pytest.fixture
def env(monkeypatch):
    repo = ResetRepo()
    sender = CapturingSender()
    monkeypatch.setattr(server, "repo", repo)
    monkeypatch.setenv("PASSWORD_RESET_URL_BASE", "https://api.example.test")
    email_delivery.set_email_sender(sender)
    password_reset.reset_rate_limits()
    yield TestClient(server.app), repo, sender
    email_delivery.set_email_sender(None)
    password_reset.reset_rate_limits()


def token_from(message):
    m = re.search(r"/reset-password#token=([A-Za-z0-9_\-]+)", message.text)
    assert m, "reset link missing from email"
    return m.group(1)


def request_reset(client, email="learner@x.org"):
    return client.post("/api/auth/password-reset/request", json={"email": email})


def login(client, password, email="learner@x.org"):
    return client.post("/api/auth/login", json={"email": email, "password": password})


def bearer(t):
    return {"Authorization": f"Bearer {t}"}


# ------------------------------------------------------------------ request


def test_registered_email_gets_a_link_and_only_a_hash_is_stored(env):
    client, repo, sender = env
    r = request_reset(client)
    assert r.status_code == 200
    assert r.json() == {"ok": True, "message": password_reset.GENERIC_REQUEST_MESSAGE}
    assert len(sender.sent) == 1
    msg = sender.sent[0]
    assert msg.to == "learner@x.org"
    assert "https://api.example.test/reset-password#token=" in msg.text
    assert "https://api.example.test/reset-password#token=" in msg.html
    token = token_from(msg)
    assert len(token) >= 40
    (h, row), = repo.resets.items()
    assert h == hashlib.sha256(token.encode()).hexdigest()
    assert token not in repr(repo.resets)  # the token itself is never stored
    life = row["expires_at"] - row["created_at"]
    assert timedelta(minutes=29) < life <= timedelta(minutes=30)
    assert row["used_at"] is None


def test_unregistered_email_gets_the_identical_response_and_nothing_happens(env):
    client, repo, sender = env
    known = request_reset(client)
    unknown = request_reset(client, "nobody@x.org")
    assert unknown.status_code == known.status_code == 200
    assert unknown.json() == known.json()
    assert len(sender.sent) == 1  # only the registered one
    assert len(repo.resets) == 1


def test_email_is_matched_case_insensitively(env):
    client, _, sender = env
    assert request_reset(client, "Learner@X.org").status_code == 200
    assert sender.sent and sender.sent[0].to == "learner@x.org"


def test_google_only_account_gets_a_hint_and_no_token(env):
    client, repo, sender = env
    r = request_reset(client, "google@x.org")
    assert r.status_code == 200 and r.json()["message"] == password_reset.GENERIC_REQUEST_MESSAGE
    assert repo.resets == {}
    assert len(sender.sent) == 1 and "Google" in sender.sent[0].text
    assert "token=" not in sender.sent[0].text


def test_invalid_email_is_rejected_by_validation(env):
    client, _, _ = env
    assert request_reset(client, "not-an-email").status_code == 422


def test_new_request_cancels_the_previous_link(env):
    client, _, sender = env
    request_reset(client)
    request_reset(client)
    first, second = token_from(sender.sent[0]), token_from(sender.sent[1])
    assert first != second
    v = lambda t: client.post("/api/auth/password-reset/validate", json={"token": t}).json()["valid"]
    assert v(first) is False
    assert v(second) is True


def test_request_without_configured_email_still_answers_generically(env, caplog):
    client, repo, _ = env
    email_delivery.set_email_sender(email_delivery.DisabledSender())
    with caplog.at_level(logging.INFO):
        r = request_reset(client)
    assert r.status_code == 200 and r.json()["ok"] is True
    assert '"outcome": "not_configured"' in caplog.text


# ------------------------------------------------------------------ tokens


def test_invalid_token(env):
    client, _, _ = env
    assert client.post("/api/auth/password-reset/validate", json={"token": "garbage"}).json() == {"valid": False}
    r = client.post("/api/auth/password-reset/confirm", json={"token": "garbage", "new_password": NEW_PASSWORD})
    assert r.status_code == 400 and r.json()["detail"] == password_reset.INVALID_TOKEN_MESSAGE
    assert login(client, OLD_PASSWORD).status_code == 200


def test_expired_token(env):
    client, repo, sender = env
    request_reset(client)
    token = token_from(sender.sent[0])
    row = next(iter(repo.resets.values()))
    row["expires_at"] = password_reset.now_utc() - timedelta(seconds=1)
    assert client.post("/api/auth/password-reset/validate", json={"token": token}).json() == {"valid": False}
    r = client.post("/api/auth/password-reset/confirm", json={"token": token, "new_password": NEW_PASSWORD})
    assert r.status_code == 400
    assert login(client, OLD_PASSWORD).status_code == 200


def test_reused_token(env):
    client, _, sender = env
    request_reset(client)
    token = token_from(sender.sent[0])
    ok = client.post("/api/auth/password-reset/confirm", json={"token": token, "new_password": NEW_PASSWORD})
    assert ok.status_code == 200
    again = client.post("/api/auth/password-reset/confirm", json={"token": token, "new_password": "third-password-3"})
    assert again.status_code == 400
    assert client.post("/api/auth/password-reset/validate", json={"token": token}).json() == {"valid": False}
    assert login(client, NEW_PASSWORD).status_code == 200
    assert login(client, "third-password-3").status_code == 401


# ------------------------------------------------------------------ completion


def test_successful_reset_new_password_works_old_fails(env):
    client, repo, sender = env
    request_reset(client)
    token = token_from(sender.sent[0])
    assert client.post("/api/auth/password-reset/validate", json={"token": token}).json() == {"valid": True}
    r = client.post("/api/auth/password-reset/confirm", json={"token": token, "new_password": NEW_PASSWORD})
    assert r.status_code == 200 and r.json() == {"ok": True}
    assert repo.users["u1"]["password_hash"].startswith("$2b$12$")
    assert login(client, NEW_PASSWORD).status_code == 200
    assert login(client, OLD_PASSWORD).status_code == 401
    assert ("u1", "password_reset_completed") in repo.events


def test_reset_signs_out_every_session_of_that_user_only(env):
    client, repo, sender = env
    phone = login(client, OLD_PASSWORD).json()["token"]
    tablet = login(client, OLD_PASSWORD).json()["token"]
    other = login(client, "other-password-1", "other@x.org").json()["token"]
    assert client.get("/api/auth/me", headers=bearer(phone)).status_code == 200
    request_reset(client)
    client.post("/api/auth/password-reset/confirm",
                json={"token": token_from(sender.sent[0]), "new_password": NEW_PASSWORD})
    assert client.get("/api/auth/me", headers=bearer(phone)).status_code == 401
    assert client.get("/api/auth/me", headers=bearer(tablet)).status_code == 401
    assert client.get("/api/auth/me", headers=bearer(other)).status_code == 200
    fresh = login(client, NEW_PASSWORD).json()["token"]
    assert client.get("/api/auth/me", headers=bearer(fresh)).status_code == 200


def test_new_password_rules(env):
    client, _, sender = env
    request_reset(client)
    token = token_from(sender.sent[0])
    short = client.post("/api/auth/password-reset/confirm", json={"token": token, "new_password": "12345"})
    assert short.status_code == 422
    long = client.post("/api/auth/password-reset/confirm", json={"token": token, "new_password": "x" * 73})
    assert long.status_code == 422 and "72 bytes" in long.text
    # A rejected password does not burn the token.
    assert client.post("/api/auth/password-reset/validate", json={"token": token}).json() == {"valid": True}


# ------------------------------------------------------------------ rate limits


def test_request_rate_limit_per_email(env):
    client, _, sender = env
    for _ in range(3):
        assert request_reset(client).status_code == 200
    r = request_reset(client)
    assert r.status_code == 429
    assert int(r.headers["Retry-After"]) > 0
    assert "Try again in" in r.json()["detail"]
    assert len(sender.sent) == 3


def test_rate_limit_is_identical_for_unregistered_addresses(env):
    client, _, _ = env
    codes_known = [request_reset(client).status_code for _ in range(4)]
    codes_unknown = [request_reset(client, "nobody@x.org").status_code for _ in range(4)]
    assert codes_known == codes_unknown == [200, 200, 200, 429]


def test_request_rate_limit_per_ip(env):
    client, _, _ = env
    codes = [request_reset(client, f"user{i}@x.org").status_code for i in range(11)]
    assert codes[:10] == [200] * 10 and codes[10] == 429


def test_confirm_rate_limit_per_ip(env):
    client, _, _ = env
    codes = [client.post("/api/auth/password-reset/confirm",
                         json={"token": f"bad{i}", "new_password": NEW_PASSWORD}).status_code for i in range(11)]
    assert codes[:10] == [400] * 10 and codes[10] == 429


def test_validate_rate_limit_per_ip(env):
    client, _, _ = env
    codes = [client.post("/api/auth/password-reset/validate", json={"token": f"x{i}"}).status_code for i in range(31)]
    assert codes[:30] == [200] * 30 and codes[30] == 429


def test_sliding_window_limiter_expires_hits():
    t = [0.0]
    lim = password_reset.SlidingWindowLimiter(2, 60, clock=lambda: t[0])
    assert lim.hit("k") is None and lim.hit("k") is None
    assert lim.hit("k") == 60
    t[0] = 30
    assert lim.hit("k") == 30
    t[0] = 60
    assert lim.hit("k") is None  # the first hit left the window
    assert lim.hit("other") is None


# ------------------------------------------------------------------ leaks


def test_tokens_and_passwords_never_reach_the_logs(env, caplog):
    client, _, sender = env
    with caplog.at_level(logging.DEBUG):
        request_reset(client)
        token = token_from(sender.sent[0])
        client.post("/api/auth/password-reset/validate", json={"token": token})
        client.post("/api/auth/password-reset/confirm", json={"token": token, "new_password": NEW_PASSWORD})
        client.post("/api/auth/password-reset/confirm", json={"token": token, "new_password": NEW_PASSWORD})
    text = caplog.text
    assert token not in text
    assert hashlib.sha256(token.encode()).hexdigest() not in text
    assert NEW_PASSWORD not in text
    assert "learner@x.org" not in text


def test_reset_page_keeps_the_token_out_of_the_server(env):
    client, _, _ = env
    r = client.get("/reset-password")
    assert r.status_code == 200
    assert r.headers["cache-control"] == "no-store"
    assert r.headers["referrer-policy"] == "no-referrer"
    assert "frame-ancestors 'none'" in r.headers["content-security-policy"]
    nonce = re.search(r"script-src 'nonce-([^']+)'", r.headers["content-security-policy"]).group(1)
    assert f'nonce="{nonce}"' in r.text
    assert "location.hash" in r.text and "history.replaceState" in r.text
    assert "vocabist://reset-password" in r.text


# ------------------------------------------------------------------ provider


def test_provider_selection_from_environment(monkeypatch):
    email_delivery.set_email_sender(None)
    monkeypatch.delenv("EMAIL_PROVIDER", raising=False)
    assert isinstance(email_delivery.get_email_sender(), email_delivery.DisabledSender)
    monkeypatch.setenv("EMAIL_PROVIDER", "resend")
    monkeypatch.delenv("RESEND_API_KEY", raising=False)
    monkeypatch.setenv("EMAIL_FROM", "Vocabist <no-reply@example.test>")
    assert isinstance(email_delivery.get_email_sender(), email_delivery.DisabledSender)  # key missing
    monkeypatch.setenv("RESEND_API_KEY", "re_test_key")
    assert isinstance(email_delivery.get_email_sender(), email_delivery.ResendSender)
    assert email_delivery.email_configured() is True


def test_resend_sender_request_and_errors(monkeypatch):
    import asyncio
    import httpx

    seen = {}

    def handler(request):
        seen["url"] = str(request.url)
        seen["auth"] = request.headers.get("authorization")
        seen["body"] = request.read().decode()
        return httpx.Response(seen.get("status", 200), json={"id": "abc"})

    real = httpx.AsyncClient
    monkeypatch.setattr(email_delivery.httpx, "AsyncClient",
                        lambda **kw: real(transport=httpx.MockTransport(handler), **kw))
    sender = email_delivery.ResendSender("re_test_key", "Vocabist <no-reply@example.test>")
    msg = email_delivery.EmailMessage("a@x.org", "Subject", "text body", "<p>html</p>")
    asyncio.run(sender.send(msg))
    assert seen["url"] == email_delivery.RESEND_ENDPOINT
    assert seen["auth"] == "Bearer re_test_key"
    assert '"to":["a@x.org"]' in seen["body"].replace(" ", "")
    seen["status"] = 422
    with pytest.raises(email_delivery.EmailSendFailed) as e:
        asyncio.run(sender.send(msg))
    assert "text body" not in str(e.value) and "re_test_key" not in str(e.value)


def test_send_failure_does_not_change_the_response(env):
    client, _, _ = env

    class Failing(email_delivery.EmailSender):
        async def send(self, message):
            raise email_delivery.EmailSendFailed("provider status 500")

    email_delivery.set_email_sender(Failing())
    r = request_reset(client)
    assert r.status_code == 200 and r.json()["message"] == password_reset.GENERIC_REQUEST_MESSAGE
