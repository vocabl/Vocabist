"""Phase 9 addendum: administrator account recovery, in process (no production data).

- the operator diagnosis reports facts only (never a hash, token or password);
- the operator reset link is the normal single-use reset: only its hash is stored, using it
  sets a new password, signs out every session, and the account keeps its user id and data;
- the recovery is recorded as an event without any credential;
- administrator access comes only from the server's ADMIN_EMAILS / ADMIN_USER_IDS: the restored
  account reaches admin functions, an ordinary account gets 403, and registering the listed
  address as a new account does not make anyone an administrator when ADMIN_USER_IDS is set;
- no public endpoint accepts a role;
- email lookup falls back to a case-insensitive match with LIKE wildcards escaped."""
import asyncio
import io
import os
import re
import sys
from contextlib import redirect_stdout

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import password_reset  # noqa: E402
import server  # noqa: E402
from passwords import hash_password  # noqa: E402
from test_password_reset import ResetRepo  # noqa: E402
from tools import admin_account  # noqa: E402

ADMIN = "imsunil0202@gmail.com"
OLD = "forgotten-password-1"
NEW = "new-admin-password-2"


class Repo(ResetRepo):
    def __init__(self):
        super().__init__()
        self.users["admin1"] = {"user_id": "admin1", "email": ADMIN, "name": "Owner", "tier": "pro",
                                "onboarded": True, "password_hash": hash_password(OLD), "xp": 1234}


@pytest.fixture
def env(monkeypatch):
    repo = Repo()
    monkeypatch.setattr(server, "repo", repo)
    import db
    monkeypatch.setattr(db, "get_db", lambda: repo)
    password_reset.reset_rate_limits()
    yield TestClient(server.app), repo
    password_reset.reset_rate_limits()


def _login(c, email, pw):
    return c.post("/api/auth/login", json={"email": email, "password": pw})


def test_diagnosis_reports_facts_without_secrets(env):
    _, repo = env
    admin = dict(repo.users["admin1"])
    r = admin_account.describe(ADMIN, [admin], admin, 2, {"ADMIN_EMAILS": f"{ADMIN.upper()}, x@y.z",
                                                          "ADMIN_USER_IDS": "admin1"})
    acc = r["accounts"][0]
    assert acc["has_password"] and acc["password_hash_format_ok"] and not acc["google_only"]
    assert r["email_in_ADMIN_EMAILS"] is True and acc["user_id_in_ADMIN_USER_IDS"] is True
    assert any("most likely not the stored one" in f for f in r["findings"])
    assert admin["password_hash"] not in repr(r)                         # never the hash

    broken = {**admin, "password_hash": "sha256$abc", "email": "ImSunil0202@gmail.com "}
    r2 = admin_account.describe(ADMIN, [broken], None, None, {"ADMIN_EMAILS": ADMIN, "ADMIN_USER_IDS": "someone-else"})
    text = " ".join(r2["findings"])
    assert "not a bcrypt hash" in text and "differs in case" in text and "not in ADMIN_USER_IDS" in text
    assert "sha256$abc" not in repr(r2)

    google = {**admin, "password_hash": None}
    assert any("created with Google" in f for f in admin_account.describe(ADMIN, [google], google, 0, {})["findings"])
    none = admin_account.describe(ADMIN, [], None, None, {"ADMIN_EMAILS": ADMIN})
    assert none["accounts_found_ignoring_case"] == 0 and "set ADMIN_USER_IDS" in none["findings"][0]


def test_operator_reset_link_restores_sign_in_and_keeps_the_account(env, monkeypatch):
    c, repo = env
    old_session = _login(c, ADMIN, OLD).json()["token"]
    assert _login(c, ADMIN, "what-the-owner-typed").status_code == 401
    out = io.StringIO()
    with redirect_stdout(out):
        rc = admin_account.main(["reset-link", ADMIN, "--confirm", ADMIN.upper(), "--base-url", "https://api.example.test"])
    assert rc == 0
    printed = out.getvalue()
    token = re.search(r"/reset-password#token=([A-Za-z0-9_\-]+)", printed).group(1)
    assert len(repo.resets) == 1 and token not in repr(repo.resets)        # only the hash is stored
    assert ("admin1", "account_recovery_link_issued") in repo.events
    assert c.post("/api/auth/password-reset/confirm", json={"token": token, "new_password": NEW}).status_code == 200
    assert _login(c, ADMIN, OLD).status_code == 401
    me = _login(c, ADMIN, NEW)
    assert me.status_code == 200 and me.json()["user"]["user_id"] == "admin1"   # same account, not a new one
    assert repo.users["admin1"]["xp"] == 1234 and repo.users["admin1"]["tier"] == "pro"
    assert old_session not in repo.sessions and not [s for s in repo.sessions if s == old_session]
    assert c.get("/api/auth/me", headers={"Authorization": f"Bearer {old_session}"}).status_code == 401
    # single use
    assert c.post("/api/auth/password-reset/confirm", json={"token": token, "new_password": "again-123456"}).status_code == 400


def test_operator_tool_refuses_without_matching_confirmation_or_account(env):
    out = io.StringIO()
    with redirect_stdout(out):
        assert admin_account.main(["reset-link", ADMIN, "--confirm", "other@x.org", "--base-url", "https://a.test"]) == 2
        assert admin_account.main(["reset-link", "nobody@x.org", "--confirm", "nobody@x.org", "--base-url", "https://a.test"]) == 3
        assert admin_account.main(["reset-link", ADMIN, "--confirm", ADMIN, "--base-url", "http://plain.example"]) == 2
    _, repo = env
    assert repo.resets == {}


def test_admin_access_is_server_side_only(env, monkeypatch):
    c, repo = env
    monkeypatch.setenv("ADMIN_EMAILS", ADMIN)
    monkeypatch.setenv("ADMIN_USER_IDS", "admin1")
    admin_t = _login(c, ADMIN, OLD).json()["token"]
    user_t = _login(c, "learner@x.org", "old-password-1").json()["token"]
    H = lambda t: {"Authorization": f"Bearer {t}"}  # noqa: E731
    assert c.get("/api/admin/me", headers=H(admin_t)).json()["is_admin"] is True
    assert c.get("/api/admin/providers/readiness", headers=H(admin_t)).status_code == 200
    assert c.get("/api/admin/me", headers=H(user_t)).json()["is_admin"] is False
    assert c.get("/api/admin/providers/readiness", headers=H(user_t)).status_code == 403
    assert c.get("/api/admin/providers/readiness").status_code == 401
    # the listed address on another account (e.g. re-registered after deletion) is not an admin
    repo.users["admin1"]["email"] = "renamed@x.org"
    repo.users["intruder"] = {"user_id": "intruder", "email": ADMIN, "name": "X", "tier": "free",
                              "onboarded": True, "password_hash": hash_password("intruder-pass-1")}
    t = _login(c, ADMIN, "intruder-pass-1").json()["token"]
    assert c.get("/api/admin/providers/readiness", headers=H(t)).status_code == 403


def test_no_public_endpoint_accepts_a_role():
    fields = set(server.ProfileUpdateBody.model_fields)
    assert fields == {"name", "daily_minutes", "level", "reason"}
    # the allowlist is read only from the server environment, in admin_routes.py
    here = os.path.dirname(server.__file__)
    src = open(os.path.join(here, "server.py")).read()
    assert "ADMIN_EMAILS" not in src and "ADMIN_USER_IDS" not in src
    admin_src = open(os.path.join(here, "admin_routes.py")).read()
    assert admin_src.count('os.environ.get("ADMIN_EMAILS"') == 1 and admin_src.count('os.environ.get("ADMIN_USER_IDS"') == 1


def test_email_lookup_escapes_like_wildcards():
    pytest.importorskip("supabase")
    from db.supabase_repo import escape_like
    assert escape_like("a_b%c\\d@x.org") == "a\\_b\\%c\\\\d@x.org"
    assert escape_like(ADMIN) == ADMIN.replace("_", "\\_")
