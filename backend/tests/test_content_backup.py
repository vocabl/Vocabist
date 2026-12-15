"""Independent content backup (tools/content_backup.py): creation, encryption, identity, integrity,
freshness, completeness, schema, restore rehearsal, read-only behaviour, quiet logs, and the two
workflows that use it.

Database tests run only against a disposable local PostgreSQL (VOCABIST_PG_TEST_DSN, a *_test
database on localhost; CI provisions it). They create their own throwaway source databases and
restore targets and never contact production. The source databases are built from the real
migrations 018, 022, 023 and 026."""
import base64
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlparse

import pytest

HERE = Path(__file__).resolve().parent
BACKEND = HERE.parent
REPO = BACKEND.parent
sys.path.insert(0, str(BACKEND))
sys.path.insert(0, str(BACKEND / "tools"))

import content_backup as cb  # noqa: E402

DSN = os.environ.get("VOCABIST_PG_TEST_DSN", "")
TOOLS = ("psql", "pg_dump", "pg_restore", "gpg")
needs_pg = pytest.mark.skipif(not DSN or not all(shutil.which(t) for t in TOOLS),
                              reason="VOCABIST_PG_TEST_DSN and psql/pg_dump/pg_restore/gpg are needed (CI postgres job)")
KEY = base64.b64encode(bytes(range(32))).decode()              # fixed test keys derived from counters: not credentials
OTHER_KEY = base64.b64encode(bytes(range(100, 132))).decode()
SENTINEL_TITLE, SENTINEL_ACTOR, SENTINEL_EMAIL = "SENTINEL-TITLE-9f3a", "SENTINEL-ACTOR-9f3a", "learner-9f3a@example.invalid"
SENTINEL_PROGRESS = "learner-progress-9f3a"


# ------------------------------------------------------------------ helpers
def _url(db: str) -> str:
    u = urlparse(DSN)
    return u._replace(path="/" + db).geturl()


def psql(db: str, sql: str = "", *files):
    args = ["psql", "-X", "-q", "-At", "-v", "ON_ERROR_STOP=1", _url(db)]
    args += ["-c", sql] if sql else [x for f in files for x in ("-f", str(f))]
    p = subprocess.run(args, capture_output=True, text=True)
    assert p.returncode == 0, p.stderr[:300]
    return p.stdout.strip()


def make_source(tag: str, *, proposed=("026",), extension_schema=None, missing_table=None) -> str:
    """A throwaway database built from the real migrations 001-024 (+026, optionally 030), with
    content rows and one learner (whose data must never reach a backup)."""
    import pg_migrated_db as M
    name = M.create(f"bk_{tag}_{os.urandom(3).hex()}_test", proposed=proposed, extension_schema=extension_schema)
    psql(name, f"INSERT INTO public.users (user_id, email) VALUES ('user_bk0000001', '{SENTINEL_EMAIL}')")
    psql(name, "INSERT INTO public.topics (slug, name) VALUES ('everyday', 'Everyday') ON CONFLICT (slug) DO NOTHING; "
               "INSERT INTO public.words (id, headword, canonical_key, topic, status, provenance, simple_definition) VALUES "
               "('bk-alpha', 'alpha', 'alpha', 'everyday', 'PUBLISHED', 'CURATED', 'the first letter'), "
               "('bk-give-up', 'give up', 'give up', 'everyday', 'REVIEW', 'AI_GENERATED', 'stop trying')")
    psql(name, "INSERT INTO public.user_word_progress (user_id, word_id) VALUES ('user_bk0000001', 'bk-alpha')")
    psql(name, f"INSERT INTO public.scenarios (id, title, category, level, objective, context) VALUES "
               f"('lib-one', '{SENTINEL_TITLE}', 'dining', 'B1', 'obj', 'ctx'), ('old-two', 'Older', 'everyday', 'A2', 'o', 'c'); "
               "INSERT INTO public.word_comparisons (id, title, level, headwords, summary, items) VALUES "
               "('lib-cmp-one', 'borrow vs lend', 'A2', '[\"borrow\",\"lend\"]', 'borrow takes, lend gives out', '[]');")
    psql(name, f"INSERT INTO public.content_audit_log (word_id, action, actor, to_status) VALUES "
               f"('scenario:old-two', 'import', '{SENTINEL_ACTOR}', 'REVIEW'), ('word:x', 'status_change', 'editor', 'PUBLISHED')")
    if "030" in proposed:
        psql(name, "INSERT INTO public.pronunciation_drills (id, focus, level, text, tip) VALUES "
                   "('lr-think', 'consonant', 'A1', 'think', 'Put your tongue between your teeth.')")
    if missing_table:
        psql(name, f"DROP TABLE public.{missing_table} CASCADE")
    return name


def drop(name: str) -> None:
    subprocess.run(["psql", "-X", "-q", _url(urlparse(DSN).path.lstrip("/")), "-c", f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'],
                   capture_output=True)


def restore_dbs() -> str:
    return psql(urlparse(DSN).path.lstrip("/"), "SELECT count(*) FROM pg_database WHERE datname LIKE 'vocabist_restore_%'")


def fp_of(db: str) -> str:
    return cb.fingerprint(urlparse(_url(db)).username)         # local databases: the project "ref" is the user name


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setenv("VOCABIST_BACKUP_KEY", KEY)
    monkeypatch.setenv("VOCABIST_RESTORE_ADMIN_DSN", DSN)
    monkeypatch.setenv("GITHUB_ACTIONS", "false")
    for k in [k for k in os.environ if k.startswith("PG")]:
        monkeypatch.delenv(k)
    return monkeypatch


def run_backup(monkeypatch, db: str, out: Path, fp: str | None = None, run_id="42") -> int:
    monkeypatch.setenv("VOCABIST_PROD_DB_URL", _url(db))
    return cb.main(["backup", "--out", str(out), "--expect-project-sha256", fp or fp_of(db), "--run-id", run_id, "--allow-local"])


@pytest.fixture(scope="module")
def good(tmp_path_factory):
    """One real backup of a source database, shared by the read-only checks below."""
    mp = pytest.MonkeyPatch()
    mp.setenv("VOCABIST_BACKUP_KEY", KEY)
    mp.setenv("VOCABIST_RESTORE_ADMIN_DSN", DSN)
    db = make_source("good", extension_schema="extensions")
    out = tmp_path_factory.mktemp("good")
    try:
        rc = run_backup(mp, db, out)
        assert rc == 0
        yield {"db": db, "out": out, "fp": fp_of(db), "pub": json.loads((out / cb.PUBLIC_MANIFEST).read_text())}
    finally:
        mp.undo()
        drop(db)


def _verify_pair(good, pair, **kw):
    return verify(good, bundle=pair[0], manifest=pair[1], **kw)


def stop(category_prefix: str, fn, *a, **kw):
    with pytest.raises(cb.Stop) as e:
        fn(*a, **kw)
    assert e.value.category.startswith(category_prefix), e.value.category


def verify(good, bundle=None, manifest=None, **kw):
    kw.setdefault("expect_project_sha256", good["fp"])
    kw.setdefault("admin_dsn", DSN)
    return cb.verify_bundle(bundle or good["out"] / cb.CIPHERTEXT, manifest or good["out"] / cb.PUBLIC_MANIFEST, KEY, **kw)


def repack(good, tmp_path, mutate, *, resign=True, key=KEY):
    """A new encrypted bundle from the good one with `mutate(members)` applied, and its manifest."""
    plain = tmp_path / "plain.tar"
    cb.decrypt_file(good["out"] / cb.CIPHERTEXT, plain, KEY)
    members = cb.read_bundle(plain)
    mutate(members)
    if resign:
        inner = json.loads(members["manifest.json"])
        inner["members_sha256"] = {n: cb.hashlib.sha256(b).hexdigest() for n, b in members.items() if n != "manifest.json"}
        members["manifest.json"] = cb.canonical(inner).encode()
    tar = tmp_path / "new.tar"
    with tarfile.open(tar, "w") as tf:
        for n, b in members.items():
            ti = tarfile.TarInfo(n)
            ti.size = len(b)
            tf.addfile(ti, __import__("io").BytesIO(b))
    out = tmp_path / "new.tar.gpg"
    cb.encrypt_file(tar, out, key)
    pub = dict(good["pub"])
    pub["ciphertext"] = {**pub["ciphertext"], "sha256": cb.sha256_file(out), "bytes": out.stat().st_size, "key_id": cb.key_id(key)}
    (tmp_path / "new.manifest.json").write_text(json.dumps(pub))
    return out, tmp_path / "new.manifest.json"


_n = [0]


def variant(good, tmp_path, mutate, **kw):
    """repack() into its own numbered subdirectory; returns (bundle, manifest)."""
    _n[0] += 1
    d = tmp_path / f"v{_n[0]}"
    d.mkdir()
    return repack(good, d, mutate, **kw)


# ------------------------------------------------------------------ 1-3, 12: creation, encryption, identity, checksum
@needs_pg
def test_backup_creates_encrypted_verified_bundle(good):
    out, pub = good["out"], good["pub"]
    assert sorted(p.name for p in out.iterdir()) == sorted([cb.CIPHERTEXT, cb.PUBLIC_MANIFEST, cb.CHECKSUMS, "summary.json", "summary.md"])
    assert pub["covered_tables"] == list(cb.REQUIRED_TABLES)
    assert pub["row_counts"] == {"scenarios": 2, "word_comparisons": 1, "content_audit_log": 2, "topics": 1, "words": 2}
    assert pub["extensions"] == [["pg_trgm", "extensions"]]                 # restored into the same schema
    assert pub["restore_rehearsal"]["passed"] and "row_counts_and_sha256_digests_match" in pub["restore_rehearsal"]["checks"]
    assert pub["library_version"] == cb.LIBRARY_VERSION and pub["project_fingerprint_prefix"] == good["fp"][:8]
    assert "project_fingerprint" not in pub and good["fp"] not in json.dumps(pub)        # only a prefix is public
    assert pub["ciphertext"]["key_id"] == cb.key_id(KEY)


@needs_pg
def test_checksum_recorded_and_verified(good, tmp_path):
    out = good["out"]
    sums = dict(line.split("  ")[::-1] for line in (out / cb.CHECKSUMS).read_text().splitlines())
    assert sums[cb.CIPHERTEXT] == cb.sha256_file(out / cb.CIPHERTEXT) == good["pub"]["ciphertext"]["sha256"]
    assert sums[cb.PUBLIC_MANIFEST] == cb.sha256_file(out / cb.PUBLIC_MANIFEST)
    bad = json.loads((out / cb.PUBLIC_MANIFEST).read_text())
    bad["ciphertext"]["sha256"] = "0" * 64
    (tmp_path / "m.json").write_text(json.dumps(bad))
    stop("checksum_mismatch", verify, good, manifest=tmp_path / "m.json")


@needs_pg
def test_encryption_hides_content_and_decrypts_only_with_the_key(good, tmp_path):
    raw = (good["out"] / cb.CIPHERTEXT).read_bytes()
    for needle in (SENTINEL_TITLE, SENTINEL_ACTOR, "scenarios", "PGDMP"):
        assert needle.encode() not in raw
    stop("decryption_failed", cb.decrypt_file, good["out"] / cb.CIPHERTEXT, tmp_path / "x.tar", OTHER_KEY)
    plain = tmp_path / "ok.tar"
    cb.decrypt_file(good["out"] / cb.CIPHERTEXT, plain, KEY)
    members = cb.read_bundle(plain)
    assert set(members) == set(cb.MEMBERS) and members["content.dump"].startswith(b"PGDMP")
    # narrow scope: the archive holds the three tables and no learner table
    (tmp_path / "c.dump").write_bytes(members["content.dump"])
    toc = subprocess.run(["pg_restore", "--list", str(tmp_path / "c.dump")], capture_output=True, text=True).stdout
    assert sorted(re.findall(r"TABLE DATA public (\S+)", toc)) == sorted(cb.TABLES)
    assert "users" not in toc and SENTINEL_EMAIL.encode() not in members["content.dump"]
    assert "user_word_progress" not in toc and b"user_bk0000001" not in members["content.dump"]   # no learner data


@needs_pg
def test_decrypt_cli_with_key_file(good, tmp_path, capsys):
    (tmp_path / "key").write_text(KEY + "\n")
    rc = cb.main(["decrypt", "--bundle", str(good["out"] / cb.CIPHERTEXT), "--out", str(tmp_path / "o"), "--key-file", str(tmp_path / "key")])
    assert rc == 0 and sorted(p.name for p in (tmp_path / "o").iterdir()) == sorted(cb.MEMBERS)
    (tmp_path / "key").write_text(OTHER_KEY)
    assert cb.main(["decrypt", "--bundle", str(good["out"] / cb.CIPHERTEXT), "--out", str(tmp_path / "o2"), "--key-file", str(tmp_path / "key")]) == 1
    assert "decryption_failed" in capsys.readouterr().out


@needs_pg
def test_verify_accepts_a_good_backup_and_cleans_up(good):
    before = restore_dbs()
    r = verify(good)
    assert r["row_counts"]["scenarios"] == 2 and len(r["restore_checks"]) >= 7
    assert restore_dbs() == before                              # the disposable database was dropped


@needs_pg
def test_wrong_project_fingerprint_rejected_on_verify(good):
    stop("project_mismatch", verify, good, expect_project_sha256=cb.fingerprint("some-other-project"))
    stop("expected_project_fingerprint_missing", verify, good, expect_project_sha256="")


@needs_pg
def test_wrong_project_fingerprint_stops_backup_before_any_read(env, tmp_path, monkeypatch):
    db = make_source("wrongfp")
    try:
        monkeypatch.setattr(cb, "Snapshot", lambda *a: pytest.fail("production was read despite the identity mismatch"))
        assert run_backup(env, db, tmp_path / "o", fp=cb.fingerprint("not-this-project")) == 1
        assert json.loads((tmp_path / "o" / "summary.json").read_text()) == {"stopped": "project_mismatch"}
        assert [p.name for p in (tmp_path / "o").iterdir() if p.name.startswith("backup")] == []
    finally:
        drop(db)


# ------------------------------------------------------------------ 5-6: corrupted, missing
@needs_pg
def test_corrupted_backup_rejected(good, tmp_path):
    data = bytearray((good["out"] / cb.CIPHERTEXT).read_bytes())
    data[len(data) // 2] ^= 0x01
    bad = tmp_path / "bad.gpg"
    bad.write_bytes(bytes(data))
    stop("checksum_mismatch", verify, good, bundle=bad)                       # caught by the recorded checksum
    pub = json.loads((good["out"] / cb.PUBLIC_MANIFEST).read_text())          # and, if the checksum were forged, by gpg
    pub["ciphertext"]["sha256"] = cb.sha256_file(bad)
    (tmp_path / "m.json").write_text(json.dumps(pub))
    stop("decryption_failed", verify, good, bundle=bad, manifest=tmp_path / "m.json")
    truncated = tmp_path / "trunc.gpg"
    truncated.write_bytes(bytes(data)[:-300])
    pub["ciphertext"].update(sha256=cb.sha256_file(truncated), bytes=truncated.stat().st_size)
    (tmp_path / "m.json").write_text(json.dumps(pub))
    stop("decryption_failed", verify, good, bundle=truncated, manifest=tmp_path / "m.json")


@needs_pg
def test_missing_backup_rejected(good, tmp_path):
    stop("backup_missing", verify, good, bundle=tmp_path / "nope.gpg")
    stop("backup_missing", verify, good, manifest=tmp_path / "nope.json")
    (tmp_path / "junk.json").write_text("{not json")
    stop("manifest_invalid", verify, good, manifest=tmp_path / "junk.json")


@needs_pg
def test_wrong_key_rejected(good):
    with pytest.raises(cb.Stop) as e:
        cb.verify_bundle(good["out"] / cb.CIPHERTEXT, good["out"] / cb.PUBLIC_MANIFEST, OTHER_KEY,
                         expect_project_sha256=good["fp"], admin_dsn=DSN)
    assert e.value.category == "wrong_key"


# ------------------------------------------------------------------ 7: expired
@needs_pg
def test_expired_and_future_backups_rejected(good):
    now = datetime.now(timezone.utc)
    stop("backup_expired", verify, good, now=now + timedelta(hours=25))
    stop("backup_expired", verify, good, max_age_hours=1, now=now + timedelta(hours=2))
    stop("backup_timestamp_in_future", verify, good, now=now - timedelta(hours=1))
    assert verify(good, now=now + timedelta(hours=23))["age_hours"] > 22


# ------------------------------------------------------------------ 8-9: missing table, schema mismatch, incomplete
@needs_pg
def test_backup_with_a_missing_table_fails_closed(env, tmp_path):
    db = make_source("partial", missing_table="word_comparisons")
    try:
        assert run_backup(env, db, tmp_path / "o") == 1
        assert json.loads((tmp_path / "o" / "summary.json").read_text())["stopped"] == "required_table_missing"
        assert not (tmp_path / "o" / cb.CIPHERTEXT).exists()
    finally:
        drop(db)


@needs_pg
def test_schema_mismatch_variants_rejected(good, tmp_path):
    def edit(fn):
        def m(members):
            cat = json.loads(members["catalog.json"])
            fn(cat)
            members["catalog.json"] = cb.canonical(cat).encode()
        return m
    cases = {
        "rls": lambda c: c["objects"]["scenarios"].update(rls=False),
        "index": lambda c: c["objects"]["word_comparisons"]["indexes"].pop(),
        "grant": lambda c: c["objects"]["scenarios"]["grants"].append(["PUBLIC", "SELECT"]),
        "function": lambda c: c["functions"].pop(next(iter(c["functions"]))),
        "trigger": lambda c: c["objects"]["scenarios"]["triggers"].append("CREATE TRIGGER x"),
    }
    cases["constraint"] = lambda c: c["objects"]["scenarios"]["constraints"].pop()
    for name, fn in cases.items():
        stop("schema_mismatch", _verify_pair, good, variant(good, tmp_path, edit(fn)))


@needs_pg
def test_incomplete_bundles_rejected(good, tmp_path):
    # a bundle with a member missing
    d = tmp_path / "m"
    d.mkdir()
    plain = d / "p.tar"
    cb.decrypt_file(good["out"] / cb.CIPHERTEXT, plain, KEY)
    members = cb.read_bundle(plain)
    members.pop("functions.sql")
    with tarfile.open(d / "short.tar", "w") as tf:
        for n, b in members.items():
            ti = tarfile.TarInfo(n)
            ti.size = len(b)
            tf.addfile(ti, __import__("io").BytesIO(b))
    out = d / "short.gpg"
    cb.encrypt_file(d / "short.tar", out, KEY)
    pub = json.loads((good["out"] / cb.PUBLIC_MANIFEST).read_text())
    pub["ciphertext"].update(sha256=cb.sha256_file(out), bytes=out.stat().st_size)
    (d / "m.json").write_text(json.dumps(pub))
    stop("incomplete_backup", verify, good, bundle=out, manifest=d / "m.json")


@needs_pg
def test_archive_missing_a_table_or_with_an_extra_table_rejected(good, tmp_path):
    db = make_source("dumps")
    try:
        def dump(tables):
            f = tmp_path / ("-".join(tables) + ".dump")
            subprocess.run(["pg_dump", "--format=custom", "--no-owner", "-f", str(f), *[a for t in tables for a in ("--table", f"public.{t}")], _url(db)],
                           check=True, capture_output=True)
            return f.read_bytes()
        stop("incomplete_backup", _verify_pair, good,
             variant(good, tmp_path, lambda m: m.update({"content.dump": dump(["scenarios", "content_audit_log"])})))
        stop("unexpected_tables_in_backup", _verify_pair, good,
             variant(good, tmp_path, lambda m: m.update({"content.dump": dump([*cb.TABLES, "users"])})))
    finally:
        drop(db)


@needs_pg
def test_version_mismatch_rejected(good, tmp_path, monkeypatch):
    def set_version(m):
        inner = json.loads(m["manifest.json"])
        inner["library_version"] = "library-2020-01-v0"
        m["manifest.json"] = cb.canonical(inner).encode()
    stop("version_mismatch", _verify_pair, good, variant(good, tmp_path, set_version))
    monkeypatch.setattr(cb, "migration_hashes", lambda: {"026_scenario_categories.sql": "0" * 64})   # a migration changed after the backup
    stop("version_mismatch", verify, good)


@needs_pg
def test_tampered_inner_manifest_or_digests_rejected(good, tmp_path):
    def bad_digest(m):
        inner = json.loads(m["manifest.json"])
        inner["row_digests"]["scenarios"]["sha256"] = "0" * 64
        m["manifest.json"] = cb.canonical(inner).encode()
    stop("row_digest_mismatch", _verify_pair, good, variant(good, tmp_path, bad_digest))
    stop("member_checksum_mismatch", _verify_pair, good,
         variant(good, tmp_path, lambda m: m.update({"functions.sql": b"-- other\n"}), resign=False))
    stop("project_mismatch", _verify_pair, good, variant(good, tmp_path, lambda m: m.update(
        {"manifest.json": cb.canonical({**json.loads(m["manifest.json"]), "project_fingerprint": cb.fingerprint("other")}).encode()})))


@needs_pg
def test_run_id_must_match_the_manifest(good):
    assert verify(good, expect_run_id="42")
    stop("manifest_mismatch", verify, good, expect_run_id="43")


# ------------------------------------------------------------------ 10-11: restore success and failure
@needs_pg
def test_restore_failure_rejected(good, tmp_path):
    before = restore_dbs()
    stop("restore_functions_failed", _verify_pair, good, variant(good, tmp_path, lambda m: m.update({"functions.sql": b"THIS IS NOT SQL;\n"})))

    def truncate(m):
        m["content.dump"] = m["content.dump"][: len(m["content.dump"]) // 2]
    with pytest.raises(cb.Stop) as e:
        _verify_pair(good, variant(good, tmp_path, truncate))
    assert e.value.category.startswith(("dump_unreadable", "restore_failed"))
    assert restore_dbs() == before                              # nothing is left behind after a failed restore


@needs_pg
def test_restore_does_not_depend_on_production(good, tmp_path, monkeypatch, capsys):
    """The rehearsal runs from the encrypted file alone: the production URL and every PG* variable
    point at a host that does not exist, and the source database is not consulted."""
    monkeypatch.setenv("VOCABIST_BACKUP_KEY", KEY)
    monkeypatch.setenv("VOCABIST_RESTORE_ADMIN_DSN", DSN)
    monkeypatch.setenv("VOCABIST_PROD_DB_URL", "postgresql://postgres.zzzzzzzzzzzzzzzzzzzz:pw@aws-0-x.pooler.supabase.com:5432/postgres")
    for k, v in {"PGHOST": "prod.invalid", "PGUSER": "nobody", "PGDATABASE": "prod"}.items():
        monkeypatch.setenv(k, v)
    rc = cb.main(["verify", "--bundle", str(good["out"] / cb.CIPHERTEXT), "--manifest", str(good["out"] / cb.PUBLIC_MANIFEST),
                  "--out", str(tmp_path / "v"), "--expect-project-sha256", good["fp"], "--expect-run-id", "42"])
    assert rc == 0 and json.loads((tmp_path / "v" / "summary.json").read_text())["result"] == "backup_verified"
    assert "prod.invalid" not in capsys.readouterr().out


def test_restore_target_must_be_local(tmp_path):
    for dsn in ("postgresql://u:p@aws-0-x.pooler.supabase.com:5432/postgres", "postgresql://u@db.example.com/postgres",
                "postgresql://u@10.0.0.5/postgres"):
        stop("restore_database_not_local", cb.Disposable, dsn)
    stop("restore_database_not_configured", cb.Disposable, "")
    stop("restore_database_not_configured", cb.Disposable, "mysql://u@localhost/x")


# ------------------------------------------------------------------ read-only, quiet logs
@needs_pg
def test_snapshot_session_is_read_only_and_backup_changes_nothing(env, tmp_path):
    import prod_migrate
    db = make_source("ro")
    try:
        digest = psql(db, cb.digest_sql(cb.REQUIRED_TABLES))
        env.setenv("VOCABIST_PROD_DB_URL", _url(db))
        d = prod_migrate.Db(True)
        snap = cb.Snapshot(d)
        assert snap.info["read_only"] == "on"
        with pytest.raises(cb.Stop) as e:
            snap.query("CREATE TABLE public.zz_probe (x int)")
        assert e.value.category == "write_refused"
        snap.close()
        d.close()
        assert psql(db, "SELECT to_regclass('public.zz_probe') IS NULL") == "t"
        assert run_backup(env, db, tmp_path / "o") == 0
        assert psql(db, cb.digest_sql(cb.REQUIRED_TABLES)) == digest
    finally:
        drop(db)


@needs_pg
def test_no_sensitive_information_in_logs_or_outputs(env, tmp_path, capsys):
    db = make_source("quiet")
    secret_pw = "-".join(["unit", "test", "placeholder", "pw"])
    try:
        for label, fp in (("ok", None), ("bad", cb.fingerprint("another"))):
            out = tmp_path / label
            run_backup(env, db, out, fp=fp)
            captured = capsys.readouterr()
            text = captured.out + captured.err + "".join(p.read_text() for p in out.iterdir() if p.suffix in (".json", ".md") or p.name == cb.CHECKSUMS)
            for forbidden in (KEY, SENTINEL_TITLE, SENTINEL_ACTOR, SENTINEL_EMAIL, secret_pw, "postgresql://", "lib-one", "old-two", urlparse(DSN).hostname + ":" ):
                assert forbidden not in text, forbidden
            assert (fp or fp_of(db)) not in text                # the full fingerprint is never printed or published
        # a failing pg_dump reports a category, not the database's own message
        env.setattr(cb, "dump_tables", lambda *a: (_ for _ in ()).throw(cb.Stop("pg_dump_failed_query_failed")))
        run_backup(env, db, tmp_path / "fail")
        assert "pg_dump_failed_query_failed" in capsys.readouterr().out
    finally:
        drop(db)


@needs_pg
def test_production_processes_never_receive_the_key_or_restore_target(env, tmp_path):
    """psql (snapshot) and pg_dump talk to production: their environment carries libpq settings
    only. No helper process the tool starts (gpg, pg_restore, restore psql) gets the key either:
    gpg reads it on stdin."""
    db = make_source("envcheck")
    calls = []                                        # (program, env) for every process the tool starts
    real_popen = subprocess.Popen

    def spy_popen(cmd, *a, **kw):
        if kw.get("env") is not None:                 # the tool always passes an explicit env; test helpers do not
            calls.append((cmd[0], dict(kw["env"])))
        return real_popen(cmd, *a, **kw)
    env.setattr(cb.subprocess, "Popen", spy_popen)    # subprocess.run uses Popen too
    try:
        assert run_backup(env, db, tmp_path / "o") == 0
    finally:
        env.setattr(cb.subprocess, "Popen", real_popen)
        drop(db)
    prod = [(p, e) for p, e in calls if e.get("PGAPPNAME") == "vocabist-prod-migrate"]
    assert {p for p, _ in prod} == {"psql", "pg_dump"}, sorted({p for p, _ in prod})
    for p, e in prod:
        assert e.get("PGUSER") and e.get("PGHOST"), p
        for k in cb.NOT_FOR_PRODUCTION_PROCESSES:
            assert k not in e, (p, k)
    assert {p for p, _ in calls} >= {"gpg", "pg_restore", "psql", "pg_dump"}
    for p, e in calls:
        assert "VOCABIST_BACKUP_KEY" not in e and KEY not in "".join(e.values()), p


def test_key_must_be_strong(monkeypatch):
    for bad in ("", "short", "a" * 60, "abababababababababababababababababababababab"):
        monkeypatch.setenv("VOCABIST_BACKUP_KEY", bad)
        stop("encryption_key_missing_or_weak", cb.load_key)
    monkeypatch.setenv("VOCABIST_BACKUP_KEY", KEY)
    assert cb.load_key() == KEY
    assert len(cb.key_id(KEY)) == 12 and cb.key_id(KEY) != cb.key_id(OTHER_KEY) and KEY not in cb.key_id(KEY)


def test_bundle_reader_refuses_unsafe_archives(tmp_path):
    import io
    for names in (["../evil", *cb.MEMBERS], ["manifest.json", "manifest.json"], ["extra.txt", *cb.MEMBERS]):
        p = tmp_path / "x.tar"
        with tarfile.open(p, "w") as tf:
            for n in names:
                ti = tarfile.TarInfo(n)
                ti.size = 1
                tf.addfile(ti, io.BytesIO(b"x"))
        stop("bundle_malformed", cb.read_bundle, p)
    (tmp_path / "junk.tar").write_bytes(b"not a tar")
    stop("bundle_malformed", cb.read_bundle, tmp_path / "junk.tar")


# ------------------------------------------------------------------ evidence about the producing run
def _run(**kw):
    base = {"id": 7, "path": ".github/workflows/prod-content-backup.yml", "head_branch": "main", "event": "workflow_dispatch",
            "status": "completed", "conclusion": "success", "head_repository": {"full_name": "o/r"}, "repository": {"full_name": "o/r"}}
    return {**base, **kw}


def test_run_evidence():
    arts = {"artifacts": [{"name": "vocabist-content-backup-7", "expired": False}]}
    assert cb.check_run_evidence(_run(), arts, "7", "o/r") == "vocabist-content-backup-7"
    assert cb.check_run_evidence(_run(path=".github/workflows/prod-content-backup.yml@refs/heads/main"), arts, "7", "o/r")
    for bad in (_run(conclusion="failure"), _run(conclusion=None, status="in_progress"), _run(head_branch="feature"),
                _run(event="push"), _run(path=".github/workflows/other.yml"), _run(id=8),
                _run(head_repository={"full_name": "fork/r"})):
        stop("backup_run_not_acceptable", cb.check_run_evidence, bad, arts, "7", "o/r")
    stop("backup_artifact_missing", cb.check_run_evidence, _run(), {"artifacts": []}, "7", "o/r")
    stop("backup_artifact_expired", cb.check_run_evidence, _run(), {"artifacts": [{"name": "vocabist-content-backup-7", "expired": True}]}, "7", "o/r")
    stop("run_evidence_invalid", cb.check_run_evidence, [], arts, "7", "o/r")


# ------------------------------------------------------------------ the workflows
BACKUP_WF = (REPO / ".github" / "workflows" / "prod-content-backup.yml").read_text()
WRITE_WF = (REPO / ".github" / "workflows" / "prod-content-write.yml").read_text()


def _pinned(w: str):
    uses = re.findall(r"uses:\s*(\S+)", w)
    assert uses and all(re.fullmatch(r"[\w.-]+/[\w.-]+@[0-9a-f]{40}", u) for u in uses), uses


def test_backup_workflow_gates():
    w = BACKUP_WF
    on = w[w.index("\non:"):w.index("\npermissions:")]
    assert "workflow_dispatch:" in on
    for trig in ("push:", "pull_request", "schedule:", "workflow_call:", "workflow_run:"):
        assert trig not in on, trig
    assert "permissions:\n  contents: read\n" in w and "actions: write" not in w and "contents: write" not in w
    assert "environment: vocabist-production-db" in w and "if: github.ref == 'refs/heads/main'" in w
    assert "group: vocabist-production-db" in w and "cancel-in-progress: false" in w
    _pinned(w)
    assert sorted(set(re.findall(r"secrets\.(\w+)", w))) == ["VOCABIST_BACKUP_KEY", "VOCABIST_PROD_DB_URL"]
    inputs_step = w[w.index("Inputs (validated before anything else)"):w.index("actions/checkout")]
    assert '[ "$CONFIRM" = "create-content-backup" ]' in inputs_step and "[0-9a-fA-F]{64}" in inputs_step
    assert "${{ inputs." not in w[w.index("run: >-"):]
    assert "--allow-local" not in w and "pip install" not in w
    # only the encrypted file, the public manifest and the checksums leave the runner; never the summary or plaintext
    up = w[w.index("Upload the ENCRYPTED"):]
    assert [p.strip() for p in re.findall(r"\$\{\{ runner.temp \}\}/content-backup/(\S+)", up)] == ["backup.tar.gpg", "manifest.public.json", "SHA256SUMS"]
    assert "retention-days: 14" in up and "if-no-files-found: error" in up and "if: success()" in up
    assert "image: postgres:17" in w and "restore_admin@localhost" in w          # the restore target is a local container
    assert "VOCABIST_PROD_DB_URL" not in w[w.index("Upload the ENCRYPTED"):]      # the URL is never in scope of the upload
    assert "echo $VOCABIST" not in w and "echo \"$VOCABIST" not in w


def test_import_workflow_requires_the_backup_gate():
    w = WRITE_WF
    run_job, gate_job = w[w.index("\n  run:\n"):w.index("\n  backup-gate:\n")], w[w.index("\n  backup-gate:\n"):]
    assert "needs: backup-gate" in run_job
    assert "VOCABIST_PROD_DB_URL" not in gate_job and "library_write" not in gate_job and "prod_migrate" not in gate_job
    assert "VOCABIST_BACKUP_KEY" not in run_job
    assert "services:" in gate_job and "restore_admin@localhost" in gate_job
    # the owner's confirmation and the explicit phrase stay mandatory, and the gate repeats them
    for job in (run_job, gate_job):
        assert '[ "$CONFIRM" = "insert-library-drafts" ]' in job and '[ "$BACKUP" = "true" ]' in job
    assert "backup_run_id" in w and "backup_max_age_hours" in w
    assert "--expect-project-sha256" in gate_job and "--expect-run-id" in gate_job and "--max-age-hours" in gate_job
    assert "run-evidence" in gate_job and "actions: read" in gate_job and "contents: write" not in w
    assert "--confirm insert-library-drafts --backup-verified" in run_job.replace("\n", " ")
    assert "--expect-scenarios" in run_job and "--expect-comparisons" in run_job and 'default: "100"' in w and 'default: "149"' in w
    _pinned(w)


def test_import_tool_and_dry_run_are_not_changed_by_this_work():
    """The reviewed tools are untouched: the backup tool imports only the read-only error classifier."""
    src = (BACKEND / "tools" / "content_backup.py").read_text()
    assert "library_write" not in src and "import library_import as ro" in src
    assert not re.search(r"\b(INSERT INTO|UPDATE public|DELETE FROM|TRUNCATE|DROP TABLE|ALTER TABLE)\b", src.split("class Disposable")[0])


# ------------------------------------------------------------------ format 2: word content and migration 030 tables
@needs_pg
def test_backup_covers_030_tables_when_present_and_gates_name_what_they_need(env, tmp_path, good):
    db = make_source("m030", proposed=("026", "030"))
    try:
        out = tmp_path / "o"
        assert run_backup(env, db, out) == 0
        pub = json.loads((out / cb.PUBLIC_MANIFEST).read_text())
        assert pub["covered_tables"] == [*cb.REQUIRED_TABLES, *cb.OPTIONAL_TABLES]
        assert {"set_listening_status", "set_drill_status", "set_updated_at"} <= set(pub["covered_functions"])
        assert pub["row_counts"]["pronunciation_drills"] == 1 and pub["extensions"] == [["pg_trgm", "public"]]
        r = cb.verify_bundle(out / cb.CIPHERTEXT, out / cb.PUBLIC_MANIFEST, KEY, expect_project_sha256=fp_of(db),
                             admin_dsn=DSN, require_tables=("words", "topics", "pronunciation_drills"))
        assert "pronunciation_drills" in r["covered_tables"]
    finally:
        drop(db)
    # a backup taken before 030 cannot open the gate of an import that writes the 030 tables
    stop("required_table_not_covered", verify, good, require_tables=("listening_exercises",))
    stop("required_table_unknown", verify, good, require_tables=("users",))
    assert verify(good, require_tables=("words", "topics"))["covered_tables"] == list(cb.REQUIRED_TABLES)


@needs_pg
def test_words_trigger_index_and_fk_survive_the_restore(good, tmp_path):
    plain = tmp_path / "p.tar"
    cb.decrypt_file(good["out"] / cb.CIPHERTEXT, plain, KEY)
    cat = json.loads(cb.read_bundle(plain)["catalog.json"])
    words = cat["objects"]["words"]
    assert any("trg_words_updated_at" in t and "set_updated_at" in t for t in words["triggers"])
    assert any("extensions.gin_trgm_ops" in i[0] for i in words["indexes"])
    assert any(c[1] == "f" and "topics(slug)" in c[3] for c in words["constraints"])
    assert words["rls"] is True and cat["objects"]["topics"]["rls"] is True


def test_catalog_extensions_are_allow_listed():
    assert "pg_trgm" in cb.EXTENSIONS_ALLOWED and not cb.EXT_SCHEMA_RE.fullmatch('ext"; DROP')
    assert cb.coverage_for(["words"]) == (cb.REQUIRED_TABLES, cb.REQUIRED_FUNCTIONS)
    t, f = cb.coverage_for(["listening_exercises"])
    assert t[-1] == "listening_exercises" and f[-1] == "set_listening_status"
    stop("internal_unknown_table", cb.digest_sql, ("users",))


@needs_pg
def test_format_1_bundles_are_refused(good, tmp_path):
    pub = json.loads((good["out"] / cb.PUBLIC_MANIFEST).read_text())
    pub["format"] = "vocabist-content-backup/1"
    (tmp_path / "m.json").write_text(json.dumps(pub))
    stop("manifest_invalid", verify, good, manifest=tmp_path / "m.json")
