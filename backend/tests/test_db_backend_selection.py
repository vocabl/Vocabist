"""Database backend selection: Supabase/PostgreSQL is the only supported production database.

OFFLINE: no database is contacted (the Mongo client is lazy; the Supabase repository is replaced by a stub).
Also proves the repository carries no Emergent runtime dependency and that the production image's
dependency list has no MongoDB driver.
"""
import logging
import os
import re
import sys

BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROOT = os.path.dirname(BACKEND)
sys.path.insert(0, BACKEND)

import pytest  # noqa: E402

import db  # noqa: E402
from db import UnsupportedDatabaseConfiguration, get_db  # noqa: E402


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    monkeypatch.setattr(db, "_repo", None)
    for v in ("DB_BACKEND", "VOCABIST_ALLOW_LEGACY_DB", "DUAL_WRITE_ENABLED"):
        monkeypatch.delenv(v, raising=False)
    yield
    # monkeypatch restores db._repo (the singleton other tests may rely on)


def test_an_unset_backend_fails_at_startup_with_an_explicit_message_not_a_mongo_fallback(monkeypatch):
    with pytest.raises(UnsupportedDatabaseConfiguration) as e:
        get_db()
    assert "DB_BACKEND is not set" in str(e.value) and "supabase" in str(e.value)
    assert db._repo is None
    monkeypatch.setenv("DB_BACKEND", "   ")
    with pytest.raises(UnsupportedDatabaseConfiguration, match="DB_BACKEND is not set"):
        get_db()


@pytest.mark.parametrize("value", ["mongo", "MONGO", " Mongo ", "dual"])
def test_legacy_backends_are_refused_unless_explicitly_allowed(monkeypatch, value):
    monkeypatch.setenv("DB_BACKEND", value)
    with pytest.raises(UnsupportedDatabaseConfiguration) as e:
        get_db()
    assert "legacy backend" in str(e.value) and "VOCABIST_ALLOW_LEGACY_DB=1" in str(e.value)
    assert db._repo is None


@pytest.mark.parametrize("flag", ["", "0", "false", "no", "off", "2"])
def test_only_an_explicit_truthy_opt_in_enables_a_legacy_backend(monkeypatch, flag):
    monkeypatch.setenv("DB_BACKEND", "mongo")
    monkeypatch.setenv("VOCABIST_ALLOW_LEGACY_DB", flag)
    with pytest.raises(UnsupportedDatabaseConfiguration):
        get_db()


@pytest.mark.parametrize("value", ["postgres", "sqlite", "supabase2", "firestore"])
def test_an_unknown_value_is_never_silently_replaced(monkeypatch, value):
    monkeypatch.setenv("DB_BACKEND", value)
    with pytest.raises(UnsupportedDatabaseConfiguration) as e:
        get_db()
    assert "Invalid DB_BACKEND" in str(e.value) and "'supabase'" in str(e.value)


def test_supabase_is_selected_and_cached(monkeypatch):
    import db.supabase_repo as sr

    class Stub:
        pass

    monkeypatch.setattr(sr, "SupabaseRepository", Stub)
    monkeypatch.setenv("DB_BACKEND", " Supabase ")
    first = get_db()
    assert isinstance(first, Stub) and get_db() is first
    db.reset_db_for_testing()
    assert get_db() is not first


def test_the_legacy_mongo_repository_still_works_when_deliberately_enabled(monkeypatch, caplog):
    pytest.importorskip("motor")
    monkeypatch.setenv("DB_BACKEND", "mongo")
    monkeypatch.setenv("VOCABIST_ALLOW_LEGACY_DB", "1")
    with caplog.at_level(logging.WARNING, logger="vocabist.db"):
        repo = get_db()
    from db.mongo_repo import MongoRepository
    assert isinstance(repo, MongoRepository)
    assert any("LEGACY database backend" in m and "not for production" in m for m in caplog.messages)


def test_dual_without_its_own_switch_is_mongo_only(monkeypatch, caplog):
    pytest.importorskip("motor")
    monkeypatch.setenv("DB_BACKEND", "dual")
    monkeypatch.setenv("VOCABIST_ALLOW_LEGACY_DB", "1")
    with caplog.at_level(logging.WARNING, logger="vocabist.db"):
        repo = get_db()
    from db.mongo_repo import MongoRepository
    assert type(repo) is MongoRepository and any("DUAL_WRITE_ENABLED" in m for m in caplog.messages)


def test_error_messages_never_contain_connection_strings_or_keys(monkeypatch):
    # synthetic values, assembled at run time so no connection-string-shaped literal is committed
    fake_pw = "hunt" + "er2"
    fake_key = "secret-service-" + "key-xyz"
    monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", fake_key)
    monkeypatch.setenv("MONGO_URL", "mongo" + "db://user:" + fake_pw + "@db.example.com/x")
    for value in ("", "mongo", "bogus"):
        monkeypatch.setenv("DB_BACKEND", value)
        with pytest.raises(UnsupportedDatabaseConfiguration) as e:
            get_db()
        assert fake_key not in str(e.value) and fake_pw not in str(e.value)


# --------------------------------------------------------------------------- #
# What production installs and how it is configured
# --------------------------------------------------------------------------- #
def _read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as f:
        return f.read()


def _requirements(path):
    out = []
    for line in _read(*path).splitlines():
        line = line.split("#", 1)[0].strip()
        if line and not line.startswith("-"):
            out.append(re.split(r"[=<>!~ ]", line, maxsplit=1)[0].lower())
    return out


def test_the_production_dependency_list_has_no_mongodb_driver():
    prod = _requirements(("backend", "requirements.txt"))
    assert "motor" not in prod and "pymongo" not in prod and "supabase" in prod
    assert _requirements(("backend", "requirements-legacy-mongo.txt")) == ["motor", "pymongo"]
    assert "-r requirements-legacy-mongo.txt" in _read("backend", "requirements-dev.txt")


def test_the_docker_image_installs_the_legacy_drivers_only_on_request():
    docker = _read("backend", "Dockerfile")
    assert "ARG WITH_LEGACY_MONGO=0" in docker
    assert 'if [ "$WITH_LEGACY_MONGO" = "1" ]' in docker
    assert docker.count("requirements-legacy-mongo.txt") == 2          # copied, and installed only inside the if


def test_every_deployment_descriptor_selects_supabase():
    render = _read("render.yaml")
    assert re.search(r"key: DB_BACKEND\s*\n\s*value: supabase", render)
    assert "DB_BACKEND=supabase" in _read("deploy", "cloud-run", "deploy.ps1")
    assert "VOCABIST_ALLOW_LEGACY_DB" not in render and "VOCABIST_ALLOW_LEGACY_DB" not in _read("deploy", "cloud-run", "deploy.ps1")


def test_there_is_no_emergent_runtime_dependency():
    """No source file, dependency list or deployment descriptor refers to Emergent. (Historical documents and the
    tests that assert its removal are not runtime.)"""
    hits = []
    scan = [("backend", {".py"}, {"tests", "__pycache__", "node_modules"}),
            ("frontend/app", {".ts", ".tsx"}, set()), ("frontend/src", {".ts", ".tsx"}, set()),
            ("apps/admin-web/app", {".ts", ".tsx"}, set()), ("apps/admin-web/lib", {".ts", ".tsx"}, set())]
    for base, exts, skip in scan:
        for dirpath, dirnames, files in os.walk(os.path.join(ROOT, base)):
            dirnames[:] = [d for d in dirnames if d not in skip and d != "node_modules"]
            for fn in files:
                if os.path.splitext(fn)[1] in exts:
                    with open(os.path.join(dirpath, fn), encoding="utf-8", errors="ignore") as f:
                        if re.search(r"emergent", f.read(), re.I):
                            hits.append(os.path.relpath(os.path.join(dirpath, fn), ROOT))
    for rel in (("backend", "requirements.txt"), ("backend", "Dockerfile"), ("render.yaml",)):
        if re.search(r"emergent", _read(*rel), re.I):
            hits.append("/".join(rel))
    assert hits == [], hits
