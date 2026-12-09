"""Profile photos through the API: upload, replacement, removal, own-account-only access,
failures that change nothing, and the 503 when the photo table (proposed migration 025) is not
there. In process; no database (tests/test_pg_avatars.py covers the table in PostgreSQL)."""
import copy
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import server  # noqa: E402
from test_avatar_images import jpeg, png, url  # noqa: E402
from test_password_reset import ResetRepo  # noqa: E402



class Repo(ResetRepo):
    def __init__(self, store=True):
        super().__init__()
        self.avatars = {} if store else None
        self.fail_put = False

    async def get_avatar(self, uid):
        if self.avatars is None:
            raise RuntimeError('relation "public.user_avatars" does not exist (42P01)')
        return copy.deepcopy(self.avatars.get(uid))

    async def put_avatar(self, uid, doc):
        if self.avatars is None:
            raise RuntimeError("PGRST205 Could not find the table 'public.user_avatars'")
        if self.fail_put:
            raise ConnectionError("database unreachable")
        self.avatars[uid] = copy.deepcopy(doc)

    async def delete_avatar(self, uid):
        if self.avatars is None:
            raise NotImplementedError
        self.avatars.pop(uid, None)


@pytest.fixture
def env(monkeypatch):
    repo = Repo()
    monkeypatch.setattr(server, "repo", repo)
    import password_reset
    password_reset.reset_rate_limits()
    c = TestClient(server.app)
    a = c.post("/api/auth/login", json={"email": "learner@x.org", "password": "old-password-1"}).json()["token"]
    b = c.post("/api/auth/login", json={"email": "other@x.org", "password": "other-password-1"}).json()["token"]
    yield c, repo, {"Authorization": f"Bearer {a}"}, {"Authorization": f"Bearer {b}"}


def test_upload_replace_and_remove(env):
    c, repo, A, _ = env
    assert c.get("/api/profile/avatar", headers=A).status_code == 404
    r = c.put("/api/profile/avatar", headers=A, json={"image": url(jpeg())})
    assert r.status_code == 200
    v1 = r.json()["version"]
    assert r.json()["user"]["picture"] == v1 and repo.users["u1"]["picture"] == v1
    got = c.get("/api/profile/avatar", headers=A)
    assert got.status_code == 200 and got.headers["cache-control"] == "private, no-store"
    assert got.json()["image"].startswith("data:image/jpeg;base64,") and got.json()["version"] == v1
    # replace
    v2 = c.put("/api/profile/avatar", headers=A, json={"image": url(png(), "image/png")}).json()["version"]
    assert v2 != v1 and repo.avatars["u1"]["content_type"] == "image/png" and len(repo.avatars) == 1
    # remove (twice is harmless); other profile data untouched
    assert c.delete("/api/profile/avatar", headers=A).json()["user"]["picture"] is None
    assert c.delete("/api/profile/avatar", headers=A).status_code == 200
    assert "u1" not in repo.avatars and repo.users["u1"]["name"] == "L" and repo.users["u1"]["email"] == "learner@x.org"


def test_a_photo_is_only_ever_served_to_its_owner(env):
    c, repo, A, B = env
    c.put("/api/profile/avatar", headers=A, json={"image": url(jpeg())})
    assert c.get("/api/profile/avatar", headers=B).status_code == 404          # B sees only B's (none)
    assert c.get("/api/profile/avatar").status_code == 401
    assert c.put("/api/profile/avatar", json={"image": url(jpeg())}).status_code == 401
    # no route accepts another account's id
    paths = [r.path for r in list(server.app.routes) + list(server.api.routes) if "avatar" in getattr(r, "path", "")]
    assert paths and all("{" not in p for p in paths), paths
    # B replacing or removing their photo leaves A's alone
    c.put("/api/profile/avatar", headers=B, json={"image": url(png(), "image/png")})
    c.delete("/api/profile/avatar", headers=B)
    assert repo.avatars["u1"]["content_type"] == "image/jpeg"


def test_rejected_or_failed_uploads_change_nothing(env):
    c, repo, A, _ = env
    v = c.put("/api/profile/avatar", headers=A, json={"image": url(jpeg())}).json()["version"]
    assert c.put("/api/profile/avatar", headers=A, json={"image": url(png(32, 32), "image/png")}).status_code == 422
    assert c.put("/api/profile/avatar", headers=A, json={"image": "data:image/svg+xml;base64,PHN2Zy8+" + "A" * 40}).status_code == 415
    assert c.put("/api/profile/avatar", headers=A, json={"image": "x" * 430_000}).status_code in (413, 422)
    repo.fail_put = True
    r = c.put("/api/profile/avatar", headers=A, json={"image": url(png(), "image/png")})
    assert r.status_code == 503 and "try again" in r.json()["detail"]
    assert repo.users["u1"]["picture"] == v and repo.avatars["u1"]["content_type"] == "image/jpeg"


def test_without_the_photo_table_the_api_says_so_and_removal_still_works(env, monkeypatch):
    c, _, A, _ = env
    repo = Repo(store=False)
    repo.users["u1"]["picture"] = "https://lh3.googleusercontent.com/a/photo"
    monkeypatch.setattr(server, "repo", repo)
    t = c.post("/api/auth/login", json={"email": "learner@x.org", "password": "old-password-1"}).json()["token"]
    H = {"Authorization": f"Bearer {t}"}
    r = c.put("/api/profile/avatar", headers=H, json={"image": url(jpeg())})
    assert r.status_code == 503 and r.json()["detail"] == server.AVATAR_UNAVAILABLE
    assert c.get("/api/profile/avatar", headers=H).status_code == 503
    assert c.delete("/api/profile/avatar", headers=H).json()["user"]["picture"] is None   # the Google picture can go
