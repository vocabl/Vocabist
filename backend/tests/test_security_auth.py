"""Security regression tests, batch 1 (audit 2026-12-07): SEC-02, SEC-03, SEC-04, SEC-05, SEC-14.

In-memory repository, capturing email sender, fake Google verification. No database, no network.
"""
import asyncio
import os
import re
import sys
import time

import httpx
import pytest
from fastapi.testclient import TestClient

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, HERE)

import email_delivery  # noqa: E402
import password_reset  # noqa: E402
import rate_limit  # noqa: E402
import server  # noqa: E402
from admin_routes import is_admin_user  # noqa: E402
from email_verification import email_is_verified  # noqa: E402
from passwords import (  # noqa: E402
    burn_verification, check_password_length, hash_password, hash_password_async, verify_password_async,
)
from security_fakes import CapturingSender, MemRepo  # noqa: E402

PW = "correct-horse-1"


@pytest.fixture
def env(monkeypatch):
    repo = MemRepo()
    sender = CapturingSender()
    monkeypatch.setattr(server, "repo", repo)
    monkeypatch.setenv("PASSWORD_RESET_URL_BASE", "https://api.example.org")
    monkeypatch.delenv("TRUSTED_PROXY_HOPS", raising=False)
    monkeypatch.delenv("TRUSTED_PROXY_CIDRS", raising=False)
    monkeypatch.delenv("ADMIN_EMAILS", raising=False)
    monkeypatch.delenv("ADMIN_USER_IDS", raising=False)
    email_delivery.set_email_sender(sender)
    rate_limit.reset_local()
    server._last_purge["t"] = 0.0
    yield TestClient(server.app), repo, sender
    email_delivery.set_email_sender(None)
    rate_limit.reset_local()


def xff(chain):
    return {"X-Forwarded-For": chain}


def login(c, email, password="wrong-password-0", ip_chain=None):
    return c.post("/api/auth/login", json={"email": email, "password": password},
                  headers=xff(ip_chain) if ip_chain else None)


# ------------------------------------------------------------------ SEC-02: client IP
class FakeReq:
    def __init__(self, peer, header=None):
        self.client = type("C", (), {"host": peer})() if peer else None
        self.headers = {"x-forwarded-for": header} if header is not None else {}


def test_sec02_forged_leftmost_entries_are_ignored(env):
    # one trusted proxy: only the LAST entry (written by our proxy) counts
    assert rate_limit.client_ip(FakeReq("10.0.0.1", "6.6.6.6, 203.0.113.9")) == "203.0.113.9"
    assert rate_limit.client_ip(FakeReq("10.0.0.1", "7.7.7.7, 8.8.8.8, 203.0.113.9")) == "203.0.113.9"


def test_sec02_no_header_or_garbage_falls_back_to_the_socket_peer(env):
    assert rate_limit.client_ip(FakeReq("10.0.0.1")) == "10.0.0.1"
    assert rate_limit.client_ip(FakeReq("10.0.0.1", "not-an-ip")) == "10.0.0.1"
    assert rate_limit.client_ip(FakeReq("10.0.0.1", "")) == "10.0.0.1"
    assert rate_limit.client_ip(FakeReq(None)) == "unknown"


def test_sec02_zero_hops_ignores_the_header_entirely(env, monkeypatch):
    monkeypatch.setenv("TRUSTED_PROXY_HOPS", "0")
    assert rate_limit.client_ip(FakeReq("10.0.0.1", "203.0.113.9")) == "10.0.0.1"


def test_sec02_two_hops_and_cidr_guard(env, monkeypatch):
    monkeypatch.setenv("TRUSTED_PROXY_HOPS", "2")
    assert rate_limit.client_ip(FakeReq("10.0.0.1", "1.1.1.1, 203.0.113.9, 172.16.0.5")) == "203.0.113.9"
    monkeypatch.setenv("TRUSTED_PROXY_CIDRS", "10.0.0.0/8")
    assert rate_limit.client_ip(FakeReq("10.0.0.1", "1.1.1.1, 203.0.113.9, 172.16.0.5")) == "203.0.113.9"
    # a peer outside the trusted network may not vouch for any forwarded address
    assert rate_limit.client_ip(FakeReq("198.51.100.77", "1.1.1.1, 203.0.113.9, 172.16.0.5")) == "198.51.100.77"


def test_sec02_original_poc_bypass_is_closed(env, monkeypatch):
    """audit evidence/xff_poc.py: a new forged leftmost address per request gave a new
    rate-limit bucket (202 buckets for 200 requests). Now they all share one bucket."""
    monkeypatch.setenv("RL_LOGIN_FAIL_IP", "5/900")
    c, repo, _ = env
    codes = []
    for i in range(12):
        # different victim address each time, so the per-email limit cannot be what stops it
        r = login(c, f"victim{i}@example.org", ip_chain=f"10.1.{i}.{i}, 203.0.113.50")
        codes.append(r.status_code)
    assert codes[:5] == [401] * 5
    assert set(codes[5:]) == {429}, codes


def test_sec02_different_real_clients_do_not_block_each_other(env, monkeypatch):
    monkeypatch.setenv("RL_LOGIN_FAIL_IP", "3/900")
    c, _, _ = env
    for _ in range(3):
        login(c, "a@example.org", ip_chain="203.0.113.1")
    assert login(c, "b@example.org", ip_chain="203.0.113.1").status_code == 429
    assert login(c, "b@example.org", ip_chain="203.0.113.2").status_code == 401


def test_sec02_login_blocks_by_email_across_ips(env, monkeypatch):
    monkeypatch.setenv("RL_LOGIN_FAIL_EMAIL", "3/900")
    c, repo, _ = env
    repo.add_user("u1", "target@example.org", PW)
    for i in range(3):
        assert login(c, "target@example.org", ip_chain=f"203.0.113.{i + 1}").status_code == 401
    r = login(c, "target@example.org", PW, ip_chain="203.0.113.99")      # even the right password is held
    assert r.status_code == 429 and "Retry-After" in r.headers


def test_sec02_successful_logins_are_not_counted(env, monkeypatch):
    monkeypatch.setenv("RL_LOGIN_FAIL_EMAIL", "2/900")
    c, repo, _ = env
    repo.add_user("u1", "ok@example.org", PW)
    for _ in range(6):
        assert login(c, "ok@example.org", PW).status_code == 200


# ------------------------------------------------------------------ SEC-02/03: registration and Google limits
def register(c, email, password=PW, name="Learner", chain=None):
    return c.post("/api/auth/register", json={"email": email, "password": password, "name": name},
                  headers=xff(chain) if chain else None)


def test_sec03_registration_is_rate_limited_per_client(env, monkeypatch):
    monkeypatch.setenv("RL_REGISTER_IP", "3/3600")
    c, repo, _ = env
    codes = [register(c, f"n{i}@example.org", chain=f"{i}.{i}.{i}.{i}, 203.0.113.7").status_code for i in range(6)]
    assert codes[:3] == [200] * 3 and set(codes[3:]) == {429}, codes
    assert len(repo.users) == 3
    # another real client is unaffected
    assert register(c, "other@example.org", chain="203.0.113.8").status_code == 200


def test_sec03_registration_has_a_global_brake(env, monkeypatch):
    monkeypatch.setenv("RL_REGISTER_GLOBAL", "2/3600")
    c, repo, _ = env
    codes = [register(c, f"g{i}@example.org", chain=f"203.0.113.{i + 1}").status_code for i in range(4)]
    assert codes == [200, 200, 429, 429]


def test_sec03_unknown_and_known_addresses_cost_the_same_work(env, monkeypatch):
    """bcrypt runs for an unknown address too (no timing oracle for 'has an account')."""
    c, repo, _ = env
    repo.add_user("u1", "known@example.org", PW)
    repo.add_user("g1", "google@example.org", None)
    calls = []
    real = server.verify_password_async

    async def spy(*a, **k):
        calls.append("verify")
        return await real(*a, **k)

    real_burn = server.burn_verification

    async def burn_spy(*a, **k):
        calls.append("burn")
        return await real_burn(*a, **k)

    monkeypatch.setattr(server, "verify_password_async", spy)
    monkeypatch.setattr(server, "burn_verification", burn_spy)
    login(c, "known@example.org")
    login(c, "nobody@example.org")
    login(c, "google@example.org")
    assert calls == ["verify", "burn", "burn"]


@pytest.fixture
def google(monkeypatch):
    claims = {"email": "owner@example.org", "name": "Owner", "picture": None}

    async def fake_verify(id_token):
        if id_token.startswith("bad"):
            raise server.HTTPException(status_code=401, detail="Invalid Google token")
        return dict(claims)
    monkeypatch.setattr(server, "verify_google_id_token", fake_verify)
    return claims


def gsign(c, token="good-token-" + "x" * 20, chain=None):
    return c.post("/api/auth/google", json={"id_token": token}, headers=xff(chain) if chain else None)


def test_sec03_google_sign_in_is_rate_limited(env, google, monkeypatch):
    monkeypatch.setenv("RL_GOOGLE_IP", "3/900")
    c, _, _ = env
    codes = [gsign(c, chain=f"{i}.1.1.1, 203.0.113.5").status_code for i in range(6)]
    assert codes[:3] == [200] * 3 and set(codes[3:]) == {429}, codes


def test_sec03_failed_google_tokens_are_throttled_separately(env, google, monkeypatch):
    monkeypatch.setenv("RL_GOOGLE_FAIL_IP", "3/900")
    c, _, _ = env
    codes = [gsign(c, token="bad-token-" + "x" * 20, chain="203.0.113.6").status_code for i in range(6)]
    assert codes[:3] == [401] * 3 and set(codes[3:]) == {429}, codes


# ------------------------------------------------------------------ SEC-03: shared store behaviour
def run(coro):
    return asyncio.get_event_loop_policy().new_event_loop().run_until_complete(coro)


def test_sec03_limit_survives_a_process_restart_through_the_shared_store(env, monkeypatch):
    monkeypatch.setenv("RL_LOGIN_FAIL_EMAIL", "3/900")
    c, repo, _ = env
    repo.add_user("u1", "r@example.org", PW)
    for _ in range(3):
        login(c, "r@example.org")
    rate_limit.reset_local()                      # "restart": every in-process counter is gone
    r = login(c, "r@example.org", PW)
    assert r.status_code == 429, "the shared counter must still hold the limit"


def test_sec03_store_outage_does_not_disable_the_limit(env, monkeypatch):
    monkeypatch.setenv("RL_LOGIN_FAIL_EMAIL", "3/900")
    c, repo, _ = env
    repo.add_user("u1", "d@example.org", PW)
    repo.fail = True
    before = rate_limit.store_failures()
    codes = [login(c, "d@example.org").status_code for _ in range(5)]
    assert codes[:3] == [401] * 3 and set(codes[3:]) == {429}, codes   # local layer still enforces
    assert rate_limit.store_failures() > before                         # and the failure is counted/logged


def test_sec03_repository_without_shared_store_still_limits(env, monkeypatch):
    monkeypatch.setenv("RL_LOGIN_FAIL_EMAIL", "2/900")
    c, repo, _ = env
    repo.add_user("u1", "n@example.org", PW)
    monkeypatch.setattr(MemRepo, "rate_limit_hit", None, raising=False)   # as the legacy Mongo repository
    monkeypatch.delattr(MemRepo, "rate_limit_hit")
    codes = [login(c, "n@example.org").status_code for _ in range(4)]
    assert codes == [401, 401, 429, 429]


def test_sec03_concurrent_requests_cannot_exceed_a_limit(env, monkeypatch):
    monkeypatch.setenv("RL_REGISTER_GLOBAL", "7/3600")
    c, repo, _ = env

    async def burst():
        ok = 0
        results = await asyncio.gather(*[rate_limit.consume(repo, "register_global", "all") for _ in range(40)],
                                       return_exceptions=True)
        for r in results:
            ok += r is None
        return ok
    assert run(burst()) == 7


def test_sec03_expired_sessions_are_purged_at_most_hourly(env):
    c, repo, _ = env
    repo.add_user("u1", "p@example.org", PW)
    login(c, "p@example.org", PW)
    login(c, "p@example.org", PW)
    assert repo.purged == 1


# ------------------------------------------------------------------ SEC-04: verification and linking
def token_from(message):
    m = re.search(r"/verify-email#token=([A-Za-z0-9_\-]+)", message.text)
    assert m, message.text
    return m.group(1)


def test_sec04_registration_sends_a_verification_link_and_account_starts_unverified(env):
    c, repo, sender = env
    r = register(c, "new@example.org")
    assert r.status_code == 200
    assert r.json()["user"]["email_verified"] is False
    assert len(sender.sent) == 1 and sender.sent[0].to == "new@example.org"
    assert "#token=" in sender.sent[0].text and "?token=" not in sender.sent[0].text   # fragment: never in logs
    assert not email_is_verified(repo.users[r.json()["user"]["user_id"]])


def test_sec04_registration_still_succeeds_when_email_cannot_be_sent(env):
    c, repo, sender = env
    email_delivery.set_email_sender(email_delivery.DisabledSender())
    assert register(c, "quiet@example.org").status_code == 200


def test_sec04_registration_succeeds_before_migration_023(env, monkeypatch):
    c, repo, sender = env

    async def boom(*a, **k):
        raise RuntimeError("relation email_verification_tokens does not exist")
    monkeypatch.setattr(repo, "create_email_verification", boom)
    assert register(c, "early@example.org").status_code == 200
    assert sender.sent == []


def test_sec04_verification_link_flow_single_use(env):
    c, repo, sender = env
    uid = register(c, "v@example.org").json()["user"]["user_id"]
    token = token_from(sender.sent[0])
    assert c.post("/api/auth/email/verify", json={"token": "wrong-" + token}).status_code == 400
    r = c.post("/api/auth/email/verify", json={"token": token})
    assert r.status_code == 200 and repo.users[uid]["email_verified"] is True
    assert c.post("/api/auth/email/verify", json={"token": token}).status_code == 400    # single use
    assert login(c, "v@example.org", PW).json()["user"]["email_verified"] is True


def test_sec04_token_for_an_old_address_is_refused(env):
    c, repo, sender = env
    uid = register(c, "old@example.org").json()["user"]["user_id"]
    token = token_from(sender.sent[0])
    repo.users[uid]["email"] = "changed@example.org"
    assert c.post("/api/auth/email/verify", json={"token": token}).status_code == 400
    assert repo.users[uid].get("email_verified") is not True


def test_sec04_expired_token_is_refused_and_resend_cancels_earlier_links(env):
    c, repo, sender = env
    reg = register(c, "e@example.org").json()
    first = token_from(sender.sent[0])
    h = {"Authorization": "Bearer " + reg["token"]}
    assert c.post("/api/auth/email/resend", headers=h).status_code == 200
    second = token_from(sender.sent[1])
    assert c.post("/api/auth/email/verify", json={"token": first}).status_code == 400      # superseded
    for d in repo.verifs.values():
        if d["used_at"] is None:
            d["expires_at"] = d["created_at"]                                              # expire the live one
    assert c.post("/api/auth/email/verify", json={"token": second}).status_code == 400


def test_sec04_resend_requires_login_and_is_limited(env, monkeypatch):
    monkeypatch.setenv("RL_VERIFY_RESEND_USER", "2/3600")
    c, repo, sender = env
    assert c.post("/api/auth/email/resend").status_code == 401
    reg = register(c, "r@example.org").json()
    h = {"Authorization": "Bearer " + reg["token"]}
    codes = [c.post("/api/auth/email/resend", headers=h).status_code for _ in range(4)]
    assert codes == [200, 200, 429, 429]


def test_sec04_verify_page_keeps_the_token_in_the_fragment(env):
    c, _, _ = env
    r = c.get("/verify-email")
    assert r.status_code == 200 and "nonce-" in r.headers["content-security-policy"]
    assert "location.hash" in r.text and r.headers["referrer-policy"] == "no-referrer"


def test_sec04_admin_needs_a_verified_email_or_a_pinned_id(env, monkeypatch):
    c, repo, _ = env
    monkeypatch.setenv("ADMIN_EMAILS", "boss@example.org")
    squatter = {"user_id": "u_x", "email": "boss@example.org", "password_hash": "h", "email_verified": False}
    assert is_admin_user(squatter) is False                   # registered the address first, never proved it
    assert is_admin_user({**squatter, "email_verified": True}) is True
    assert is_admin_user({"user_id": "u_g", "email": "boss@example.org", "password_hash": None}) is True   # Google
    monkeypatch.setenv("ADMIN_USER_IDS", "u_real")
    assert is_admin_user({**squatter, "email_verified": True}) is False      # pinned: id must match
    assert is_admin_user({"user_id": "u_real", "email": "boss@example.org", "password_hash": "h"}) is True
    assert is_admin_user({"user_id": "u_real", "email": "other@example.org", "password_hash": "h"}) is False


def test_sec04_unverified_squatter_cannot_use_admin_api(env, monkeypatch):
    c, repo, _ = env
    monkeypatch.setenv("ADMIN_EMAILS", "boss@example.org")
    token = register(c, "boss@example.org").json()["token"]
    h = {"Authorization": "Bearer " + token}
    assert c.get("/api/admin/me", headers=h).json()["is_admin"] is False
    assert c.get("/api/admin/dashboard", headers=h).status_code == 403
    assert c.get("/api/admin/openapi.json", headers=h).status_code == 403


def test_sec04_admin_after_verification_and_admin_openapi(env, monkeypatch):
    c, repo, sender = env
    monkeypatch.setenv("ADMIN_EMAILS", "boss@example.org")
    reg = register(c, "boss@example.org").json()
    c.post("/api/auth/email/verify", json={"token": token_from(sender.sent[0])})
    h = {"Authorization": "Bearer " + reg["token"]}
    assert c.get("/api/admin/me", headers=h).json()["is_admin"] is True
    spec = c.get("/api/admin/openapi.json", headers=h)
    assert spec.status_code == 200 and any(p.startswith("/api/admin") for p in spec.json()["paths"])


def test_sec04_pre_registration_attack_is_neutralised_by_google_sign_in(env, google):
    """Attacker registers the victim's address with a known password. The real owner then signs in
    with Google. The attacker's password and sessions must not survive."""
    c, repo, sender = env
    atk = register(c, "owner@example.org", password="attacker-pass-1").json()
    uid = atk["user"]["user_id"]
    attacker_headers = {"Authorization": "Bearer " + atk["token"]}
    assert c.get("/api/auth/me", headers=attacker_headers).status_code == 200
    r = gsign(c)
    assert r.status_code == 200 and r.json()["user"]["user_id"] == uid        # same account, progress kept
    assert repo.users[uid]["password_hash"] is None                            # attacker's password is gone
    assert login(c, "owner@example.org", "attacker-pass-1").status_code == 401
    assert c.get("/api/auth/me", headers=attacker_headers).status_code == 401  # attacker's session is gone
    assert c.get("/api/auth/me", headers={"Authorization": "Bearer " + r.json()["token"]}).status_code == 200
    assert repo.users[uid]["email_verified"] is True


def test_sec04_google_does_not_strip_a_verified_password_account(env, google):
    c, repo, sender = env
    reg = register(c, "owner@example.org", password="owner-pass-12").json()
    c.post("/api/auth/email/verify", json={"token": token_from(sender.sent[0])})
    r = gsign(c)
    assert r.status_code == 200 and r.json()["user"]["user_id"] == reg["user"]["user_id"]
    assert login(c, "owner@example.org", "owner-pass-12").status_code == 200   # both methods keep working
    assert c.get("/api/auth/me", headers={"Authorization": "Bearer " + reg["token"]}).status_code == 200


def test_sec04_google_created_accounts_are_verified_and_duplicates_are_refused(env, google):
    c, repo, _ = env
    r = gsign(c)
    assert r.json()["user"]["email_verified"] is True
    assert register(c, "owner@example.org").status_code == 409             # no second account for the address
    assert register(c, "OWNER@example.org").status_code == 409             # case-insensitive
    assert len([u for u in repo.users.values() if u["email"] == "owner@example.org"]) == 1


def test_sec04_existing_unverified_students_can_still_log_in_and_learn(env):
    c, repo, _ = env
    repo.add_user("u1", "legacy@example.org", PW)             # a pre-023 account: no email_verified key
    r = login(c, "legacy@example.org", PW)
    assert r.status_code == 200 and r.json()["user"]["email_verified"] is False
    assert c.get("/api/auth/me", headers={"Authorization": "Bearer " + r.json()["token"]}).status_code == 200


def test_sec04_completing_a_password_reset_proves_the_address(env):
    c, repo, sender = env
    reg = register(c, "reset@example.org", password="old-password-1").json()
    uid = reg["user"]["user_id"]
    sender.sent.clear()
    c.post("/api/auth/password-reset/request", json={"email": "reset@example.org"})
    tok = re.search(r"/reset-password#token=([A-Za-z0-9_\-]+)", sender.sent[0].text).group(1)
    r = c.post("/api/auth/password-reset/confirm", json={"token": tok, "new_password": "new-password-22"})
    assert r.status_code == 200
    assert repo.users[uid]["email_verified"] is True
    assert c.get("/api/auth/me", headers={"Authorization": "Bearer " + reg["token"]}).status_code == 401


# ------------------------------------------------------------------ SEC-05: bcrypt off the event loop
def test_sec05_existing_hashes_still_verify_and_wrong_ones_do_not():
    legacy = hash_password("legacy-password-1")          # $2b$12$ like every stored hash
    assert legacy.startswith("$2b$12$")

    async def go():
        assert await verify_password_async("legacy-password-1", legacy) is True
        assert await verify_password_async("legacy-password-2", legacy) is False
        assert await verify_password_async("x", "not-a-hash") is False
        assert await verify_password_async(None, legacy) is False
        h = await hash_password_async("brand-new-pass-1")
        assert h.startswith("$2b$12$") and await verify_password_async("brand-new-pass-1", h)
        await burn_verification("anything")
    run(go())


def test_sec05_event_loop_stays_responsive_during_concurrent_logins():
    """Audit PoC: 4 inline bcrypt checks froze the loop for ~800 ms. Now a ticker running beside
    8 concurrent verifications must never see a stall anywhere near one bcrypt (~250 ms)."""
    h = hash_password("some-password-1")

    async def go():
        gaps, stop = [], False

        async def ticker():
            last = time.perf_counter()
            while not stop:
                await asyncio.sleep(0.005)
                now = time.perf_counter()
                gaps.append(now - last)
                last = now
        t = asyncio.create_task(ticker())
        await asyncio.sleep(0.05)
        await asyncio.gather(*[verify_password_async("wrong-guess", h) for _ in range(8)])
        stop = True
        await t
        return max(gaps)
    worst = run(go())
    assert worst < 0.12, f"event loop stalled for {worst * 1000:.0f} ms"


def test_sec05_other_requests_are_served_while_logins_run(env, monkeypatch):
    c, repo, _ = env
    repo.add_user("u1", "busy@example.org", PW)

    async def go():
        transport = httpx.ASGITransport(app=server.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://t") as ac:
            async def health_latencies():
                out = []
                for _ in range(15):
                    t0 = time.perf_counter()
                    r = await ac.get("/healthz")
                    assert r.status_code == 200
                    out.append(time.perf_counter() - t0)
                    await asyncio.sleep(0.02)
                return out
            logins = [ac.post("/api/auth/login", json={"email": "busy@example.org", "password": "bad-pass-1"},
                              headers=xff(f"203.0.113.{i + 1}")) for i in range(6)]
            res = await asyncio.gather(health_latencies(), *logins)
            return max(res[0])
    monkeypatch.setenv("RL_LOGIN_FAIL_EMAIL", "100/900")
    assert run(go()) < 0.15


# ------------------------------------------------------------------ SEC-14: password rules
@pytest.mark.parametrize("bad", ["short1", "1234567", "password", "PASSWORD123", "12345678", "iloveyou"])
def test_sec14_weak_passwords_are_refused_when_chosen(bad):
    with pytest.raises(ValueError):
        check_password_length(bad)


def test_sec14_registration_enforces_the_new_minimum_but_old_short_passwords_still_log_in(env):
    c, repo, _ = env
    assert register(c, "weak@example.org", password="abc1234").status_code == 422
    assert register(c, "weak@example.org", password="password123").status_code == 422
    # a student whose six-character password pre-dates the rule can still sign in
    repo.add_user("old", "oldpw@example.org", "abc123")
    assert login(c, "oldpw@example.org", "abc123").status_code == 200
    # ...but cannot choose another short one
    h = {"Authorization": "Bearer " + login(c, "oldpw@example.org", "abc123").json()["token"]}
    r = c.post("/api/auth/password", json={"current_password": "abc123", "new_password": "abc124"}, headers=h)
    assert r.status_code == 422


def test_sec14_reset_confirm_enforces_the_minimum(env):
    c, repo, sender = env
    register(c, "rp@example.org")
    sender.sent.clear()
    c.post("/api/auth/password-reset/request", json={"email": "rp@example.org"})
    tok = re.search(r"/reset-password#token=([A-Za-z0-9_\-]+)", sender.sent[0].text).group(1)
    assert c.post("/api/auth/password-reset/confirm", json={"token": tok, "new_password": "short1"}).status_code == 422


def test_sec14_password_change_and_delete_are_rate_limited(env, monkeypatch):
    monkeypatch.setenv("RL_PASSWORD_CHANGE_USER", "3/900")
    c, repo, _ = env
    repo.add_user("u1", "pc@example.org", PW)
    h = {"Authorization": "Bearer " + login(c, "pc@example.org", PW).json()["token"]}
    codes = [c.post("/api/auth/password", json={"current_password": "wrong-one-1", "new_password": "another-pass-9"},
                    headers=h).status_code for _ in range(5)]
    assert codes[:3] == [400] * 3 and set(codes[3:]) == {429}


def test_sec02_admin_diagnostic_shows_the_resolved_address_not_the_forged_one(env, monkeypatch):
    c, repo, sender = env
    monkeypatch.setenv("ADMIN_EMAILS", "boss@example.org")
    repo.add_user("boss", "boss@example.org", PW, verified=True)
    h = {"Authorization": "Bearer " + login(c, "boss@example.org", PW).json()["token"]}
    r = c.get("/api/admin/diagnostics/client-ip", headers={**h, **xff("9.9.9.9, 203.0.113.77")})
    assert r.status_code == 200
    d = r.json()
    assert d["resolved"] == "203.0.113.77" and d["trusted_proxy_hops"] == 1
    repo.add_user("plain", "plain@example.org", PW, verified=True)
    h2 = {"Authorization": "Bearer " + login(c, "plain@example.org", PW).json()["token"]}
    assert c.get("/api/admin/diagnostics/client-ip", headers=h2).status_code == 403
