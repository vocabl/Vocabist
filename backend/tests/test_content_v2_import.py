"""Track B import (content_v2_plan.py, tools/content_v2_import.py, prod-content-v2.yml).

Pure tests run everywhere. PostgreSQL tests (VOCABIST_PG_TEST_DSN, a local *_test server) build
throwaway databases from the real migrations 001-024 + 026 + 030 and run the tool exactly as in
production except for the local connection (--allow-local): import, re-run, forced failure,
concurrent change, an edited row, a wrong project, no 030, learner data untouched, quiet output."""
import json
import os
import re
import shutil
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

HERE = Path(__file__).resolve().parent
BACKEND = HERE.parent
sys.path.insert(0, str(BACKEND))
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(BACKEND / "tools"))

import content_v2_import as I  # noqa: E402
import content_v2_plan as P  # noqa: E402
from content_pipeline import dataset  # noqa: E402
from content_pipeline import normalize as nz  # noqa: E402

DSN = os.environ.get("VOCABIST_PG_TEST_DSN", "")
needs_pg = pytest.mark.skipif(not DSN or not shutil.which("psql"), reason="VOCABIST_PG_TEST_DSN not set (CI postgres job)")
FP_LOCAL = I.hashlib.sha256(b"vocabist").hexdigest()
WORKFLOW = BACKEND.parent / ".github" / "workflows" / "prod-content-v2.yml"


def full_plan(kind, stored=(), topics=None):
    known = {nz.headword_key(w.get("headword")) for w in dataset.existing("word", include_v2=False)} if kind == "words" else None
    return P.plan(kind, P.source_entries(kind, dataset.load), list(stored), topics=topics, known_headwords=known)


# ------------------------------------------------------------------ pure: the plan
def test_every_committed_record_is_classified_once_and_none_is_invalid():
    for kind in P.KINDS:
        p = full_plan(kind)
        assert p["records"] == len(p["items"]) == sum(p["counts"].values())
        assert p["counts"]["invalid"] == 0, [i for i in p["items"] if i["action"] == "invalid"][:3]
        assert p["counts"]["insert"] > 0 and p["missing_fields"] == {}
        assert all(i["row"] is not None for i in p["items"] if i["action"] == "insert")


def test_word_rows_follow_the_ingest_shape_and_carry_their_collection():
    p = full_plan("words", topics={"everyday", "business", "academic"})
    rows = [i["row"] for i in p["items"] if i["action"] == "insert"]
    assert {r["content_collection"] for r in rows} == set(P.WORD_COLLECTIONS)
    for r in rows:
        assert r["id"] == I.re.sub(r"[^a-z0-9]+", "-", r["canonical_key"]).strip("-") or r["id"].startswith(r["id"])
        assert (r["content_collection"] == "phrasal_verbs") == (r["entry_type"] == "phrasal_verb")
        assert r["topic"] in {"everyday", "business", "academic", None}
        assert all(r[c] is not None for c in P.NOT_NULL_EMPTY)
        assert "status" not in r and "provenance" not in r
    # an unknown topic becomes NULL (words.topic references topics.slug), as content_ingest does
    assert {i["row"]["topic"] for i in full_plan("words", topics=set())["items"] if i["row"]} == {None}


def test_repeats_in_the_dataset_are_duplicates_not_inserts():
    p = full_plan("words")
    ids = [i["id"] for i in p["items"] if i["action"] == "insert"]
    assert len(ids) == len(set(ids))
    assert all(i["reason"][0].startswith("repeats") for i in p["items"] if i["action"] == "duplicate")


def test_stored_rows_are_never_overwritten_and_identical_rows_are_skipped():
    p0 = full_plan("drills")
    first = next(i for i in p0["items"] if i["action"] == "insert")
    stored_same = {**first["row"], "status": "REVIEW"}
    stored_edited = {**first["row"], "tip": first["row"]["tip"] + " Edited.", "status": "PUBLISHED"}
    assert next(i for i in full_plan("drills", [stored_same])["items"] if i["id"] == first["id"])["action"] == "skip_identical"
    edited = next(i for i in full_plan("drills", [stored_edited])["items"] if i["id"] == first["id"])
    assert edited["action"] == "skip_existing" and edited["row"] is None
    # same identity under another id: also left alone
    other = {**first["row"], "id": "lr-someone-elses-copy"}
    assert next(i for i in full_plan("drills", [other])["items"] if i["id"] == first["id"])["action"] == "skip_existing"


def test_a_changed_source_record_is_invalid_not_imported():
    entries = P.source_entries("listening", dataset.load)
    cat, e = entries[0]
    bad = json.loads(json.dumps(e))
    bad["record"]["title"] += " (edited after review)"                      # content hash no longer matches
    p = P.plan("listening", [(cat, bad)] + entries[1:], [])
    assert p["items"][0]["action"] == "invalid" and "content_hash_mismatch" in p["items"][0]["reason"]


def test_expected_counts_parsing():
    assert P.expected_counts("listening", "385") == {"listening": 385}
    assert P.expected_counts("words", "phrasal_verbs=1, real_world_english=2,idioms_expressions=3") == \
        {"phrasal_verbs": 1, "real_world_english": 2, "idioms_expressions": 3}
    for bad in ("", "x", "real_world_english=1", "real_world_english=1,real_world_english=2,phrasal_verbs=3",
                "users=1,idioms_expressions=2,phrasal_verbs=3"):
        with pytest.raises(ValueError):
            P.expected_counts("words", bad)


def test_schema_problems_before_migration_030():
    live = {"read_only": "on", "write_refused": True, "table_exists": False, "function": False}
    assert any("030" in p for p in P.schema_problems_for("listening", live))
    live = {"read_only": "on", "write_refused": True, "table_exists": True, "function": True,
            "columns": {c: "text" for c in P.COLUMNS["words"]}, "checks": {}}
    probs = P.schema_problems_for("words", live)
    assert any("content_collection_check" in p for p in probs) and any("unexpected type" in p for p in probs)


def test_write_sql_inserts_only_with_fixed_status_and_rollback_markers():
    p = full_plan("listening")
    sql = I.write_sql("listening", p, {"n": 0, "h": ""}, "workflow:t")
    tags = set(re.findall(r"\$v[0-9a-f]{16}\$", sql))
    assert len(tags) == 1
    tag = tags.pop()
    skeleton = re.sub(re.escape(tag) + r".*?" + re.escape(tag), "<literal>", sql, flags=re.S)   # the data, not the SQL
    up = skeleton.upper()
    assert len(up) < 20000                                    # ids, no record text
    assert up.startswith("SET TRANSACTION READ WRITE;\nLOCK TABLE PUBLIC.LISTENING_EXERCISES IN SHARE ROW EXCLUSIVE MODE;")
    for forbidden in ("UPDATE ", "DELETE ", "TRUNCATE", "DROP ", "ALTER "):
        assert forbidden not in up.replace("FOR UPDATE", ""), forbidden
    assert "ON CONFLICT DO NOTHING" in up and "'REVIEW', 'AI_GENERATED'" in skeleton
    for m in I.MARKERS:
        assert m in sql
    with pytest.raises(I.Stop):
        I.write_sql("listening", p, {"n": 0, "h": ""}, "bad'; actor")


def test_gates_refuse_before_any_connection():
    calls = []

    def factory():
        calls.append(1)
        raise AssertionError("no connection may be made")
    base = dict(kind="words", confirm="insert-words-drafts", backup_verified=True, expect_project_sha256=FP_LOCAL,
                expect_counts="real_world_english=1,idioms_expressions=1,phrasal_verbs=1")
    for kw, cat in (({"confirm": "insert-library-drafts"}, "confirm_phrase_missing"),
                    ({"backup_verified": False}, "backup_not_confirmed"),
                    ({"expect_project_sha256": "x"}, "expected_project_fingerprint_missing"),
                    ({"expect_counts": "1"}, "expected_counts_invalid")):
        with pytest.raises(I.Stop) as e:
            I.run_import(factory, SimpleNamespace(**{**base, **kw}), "t")
        assert e.value.category == cat
    assert calls == []


def test_workflow_gates():
    w = WORKFLOW.read_text()
    on = w[w.index("\non:"):w.index("\npermissions:")]
    assert "workflow_dispatch:" in on and not any(t in on for t in ("push:", "pull_request", "schedule:", "workflow_run:"))
    assert "permissions:\n  contents: read\n" in w and "group: vocabist-production-db" in w
    jobs = {n: w[w.index(f"\n  {n}:\n"):] for n in ("dryrun", "backup-gate", "import")}
    jobs["dryrun"] = jobs["dryrun"][:jobs["dryrun"].index("\n  backup-gate:\n")]
    jobs["backup-gate"] = jobs["backup-gate"][:jobs["backup-gate"].index("\n  import:\n")]
    for j in jobs.values():
        assert "environment: vocabist-production-db" in j and "github.ref == 'refs/heads/main'" in j
    assert "needs: backup-gate" in jobs["import"]
    assert "VOCABIST_PROD_DB_URL" not in jobs["backup-gate"] and "VOCABIST_BACKUP_KEY" not in jobs["import"] + jobs["dryrun"]
    assert "--require-tables" in jobs["backup-gate"] and "words,topics,content_audit_log" in jobs["backup-gate"]
    assert "content_v2_import.py import" not in jobs["dryrun"] and "content_v2_import.py dryrun" in jobs["dryrun"]
    assert '[ "$CONFIRM" = "insert-$KIND-drafts" ]' in jobs["import"] and '[ "$BACKUP" = "true" ]' in jobs["import"]
    # the backup gate serves the import, generic corrections and dedicated drill-examples-apply
    assert 'WANT="correct-drill-examples-2027-01-01"' in jobs["backup-gate"]
    assert 'WANT="correct-$KIND-drafts"' in jobs["backup-gate"]
    assert 'WANT="insert-$KIND-drafts"' in jobs["backup-gate"]
    assert '[ "$CONFIRM" = "$WANT" ]' in jobs["backup-gate"] and '[ "$BACKUP" = "true" ]' in jobs["backup-gate"]
    assert '[ "$CONFIRM" = "correct-$KIND-drafts" ]' in jobs["import"]              # the correct-apply job, after import
    assert "needs: backup-gate" in jobs["import"].split("\n  correct-apply:\n")[1]
    assert "upload-artifact" not in w and "--allow-local" not in w and "pip install" not in w
    uses = re.findall(r"uses:\s*(\S+)", w)
    assert uses and all(re.fullmatch(r"[\w.-]+/[\w.-]+@[0-9a-f]{40}", u) for u in uses), uses
    assert "${{ inputs." not in "".join(l for l in w.splitlines() if l.strip().startswith(("python ", "--")))


# ------------------------------------------------------------------ PostgreSQL rehearsal
@pytest.fixture
def pgdb(monkeypatch):
    import pg_migrated_db as M
    name = M.create(f"v2_{os.urandom(3).hex()}_test", proposed=("026", "030"))
    M.psql(name, "INSERT INTO public.topics (slug, name) VALUES ('everyday', 'Everyday'), ('business', 'Business'), "
                 "('academic', 'Academic') ON CONFLICT (slug) DO NOTHING")
    M.psql(name, "INSERT INTO public.users (user_id, email) VALUES ('user_v2test001', 'v2-learner@example.invalid'); "
                 "INSERT INTO public.words (id, headword, canonical_key, status, provenance) VALUES "
                 "('pg-existing', 'existing word', 'existing word', 'PUBLISHED', 'CURATED'); "
                 "INSERT INTO public.user_word_progress (user_id, word_id) VALUES ('user_v2test001', 'pg-existing')")
    monkeypatch.setenv("VOCABIST_PROD_DB_URL", M.url(name))
    yield SimpleNamespace(name=name, psql=lambda sql: M.psql(name, sql), url=M.url(name))
    M.drop(name)


def counts_arg(kind, out):
    s = json.loads((out / "summary.json").read_text())
    if kind != "words":
        return str(s["classification"]["insert"])
    return ",".join(f"{c}={v['insert']}" for c, v in s["by_category"].items())


def tool(args, pgdb):
    os.environ["VOCABIST_PROD_DB_URL"] = pgdb.url
    return I.main(args)


def dry(kind, out, pgdb):
    assert tool(["dryrun", "--kind", kind, "--out", str(out), "--allow-local", "--expect-project-sha256", FP_LOCAL], pgdb) == 0
    return counts_arg(kind, out)


def imp(kind, out, pgdb, counts, fp=FP_LOCAL):
    rc = tool(["import", "--kind", kind, "--out", str(out), "--allow-local", "--expect-project-sha256", fp,
               "--confirm", f"insert-{kind}-drafts", "--backup-verified", "--expect-counts", counts], pgdb)
    return rc, json.loads((out / "summary.json").read_text())


@needs_pg
@pytest.mark.parametrize("kind", P.KINDS)
def test_import_then_rerun_and_nothing_else_changes(pgdb, tmp_path, kind):
    learner = pgdb.psql("SELECT md5(string_agg(to_jsonb(u)::text, ',')) FROM public.user_word_progress u")
    existing = pgdb.psql("SELECT md5(to_jsonb(w)::text) FROM public.words w WHERE id = 'pg-existing'")
    n = dry(kind, tmp_path / "d", pgdb)
    rc, r = imp(kind, tmp_path / "i", pgdb, n)
    assert rc == 0 and r["result"] == "imported" and r["write"] == "committed", r
    v = r["verification"]
    assert v["planned"] == v["stored_after"] == v["stored_as_written"] and v["previously_stored_rows_unchanged"]
    table = P.TABLE[kind]
    assert pgdb.psql(f"SELECT count(*) FROM public.{table} WHERE provenance = 'AI_GENERATED' AND status = 'REVIEW' "
                     f"AND reviewed_by IS NULL") == str(v["planned"])
    subj = P.SUBJECT[kind]
    assert pgdb.psql(f"SELECT count(*) FROM public.content_audit_log WHERE details->>'source' = '{I.SOURCE}' "
                     f"AND action = 'import' AND to_status = 'REVIEW' AND word_id LIKE '{subj}%'") == str(v["planned"])
    if kind == "words":
        assert pgdb.psql("SELECT count(DISTINCT content_collection) FROM public.words WHERE content_collection IS NOT NULL") == "3"
        assert pgdb.psql("SELECT count(*) FROM public.words WHERE content_collection IS NOT NULL AND entry_type = 'word'") == "0"
    assert pgdb.psql("SELECT md5(string_agg(to_jsonb(u)::text, ',')) FROM public.user_word_progress u") == learner
    assert pgdb.psql("SELECT md5(to_jsonb(w)::text) FROM public.words w WHERE id = 'pg-existing'") == existing
    rc, r = imp(kind, tmp_path / "i2", pgdb, n)
    assert rc == 0 and r["result"] == "already_imported_nothing_written"


@needs_pg
def test_a_failure_inside_the_transaction_leaves_nothing(pgdb, tmp_path, monkeypatch):
    n = dry("drills", tmp_path / "d", pgdb)
    real = I.write_sql

    def poisoned(kind, plan, state, actor):
        bad = json.loads(json.dumps(plan))
        it = next(i for i in bad["items"] if i["action"] == "insert")
        bad["items"].append({**it, "id": "lr-poison", "row": {**it["row"], "id": "lr-poison", "level": "Z9"}})
        return real(kind, bad, state, actor)
    monkeypatch.setattr(I, "write_sql", poisoned)
    rc, r = imp("drills", tmp_path / "i", pgdb, n)
    assert rc == 1 and r["stopped"].endswith("_rolled_back"), r
    assert pgdb.psql("SELECT count(*) FROM public.pronunciation_drills") == "0"
    assert pgdb.psql(f"SELECT count(*) FROM public.content_audit_log WHERE details->>'source' = '{I.SOURCE}'") == "0"


@needs_pg
def test_a_concurrent_change_rolls_back(pgdb, tmp_path, monkeypatch):
    n = dry("listening", tmp_path / "d", pgdb)
    real = I.write_sql

    def racing(kind, plan, state, actor):
        pgdb.psql("INSERT INTO public.listening_exercises (id, title, genre, topic, level, transcript, questions, word_count, "
                  "estimated_duration_s) VALUES ('ls-intruder', 'Intruder', 'story', 'misc', 'B1', "
                  "'[{\"speaker\": \"A\", \"text\": \"Hi.\"}]', '[{}]', 1, 1)")
        return real(kind, plan, state, actor)
    monkeypatch.setattr(I, "write_sql", racing)
    rc, r = imp("listening", tmp_path / "i", pgdb, n)
    assert rc == 1 and r["stopped"] == "state_changed_rolled_back", r
    assert pgdb.psql("SELECT count(*) FROM public.listening_exercises") == "1"


@needs_pg
def test_an_edited_row_is_never_overwritten(pgdb, tmp_path):
    p = full_plan("words", topics={"everyday", "business", "academic"})
    first = next(i for i in p["items"] if i["action"] == "insert")
    pgdb.psql("INSERT INTO public.words (id, headword, canonical_key, entry_type, status, provenance, reviewed_by, "
              f"simple_definition) VALUES ('{first['id']}', 'Edited', $k${first['row']['canonical_key']}$k$, "
              "'expression', 'PUBLISHED', 'AI_GENERATED', 'admin-1', 'edited by an editor')")
    n = dry("words", tmp_path / "d", pgdb)
    s = json.loads((tmp_path / "d" / "summary.json").read_text())
    assert s["classification"]["skip_existing"] >= 1
    rc, r = imp("words", tmp_path / "i", pgdb, n)
    assert rc == 0 and r["result"] == "imported", r
    assert pgdb.psql(f"SELECT headword || '|' || status || '|' || reviewed_by FROM public.words WHERE id = '{first['id']}'") == \
        "Edited|PUBLISHED|admin-1"


@needs_pg
def test_another_project_and_a_missing_030_write_nothing(pgdb, tmp_path):
    n = dry("drills", tmp_path / "d", pgdb)
    rc, r = imp("drills", tmp_path / "i", pgdb, n, fp="0" * 64)
    assert rc == 1 and r["stopped"] == "project_mismatch"
    rc, r = imp("drills", tmp_path / "i2", pgdb, "1")
    assert rc == 1 and r["stopped"] == "plan_differs_from_expected_counts"
    pgdb.psql("DROP TABLE public.pronunciation_drills CASCADE")
    rc, r = imp("drills", tmp_path / "i3", pgdb, n)
    assert rc == 1 and r["stopped"] == "schema_problems"


@needs_pg
def test_public_output_holds_counts_and_categories_only(pgdb, tmp_path, capsys, monkeypatch):
    # on GitHub Actions the tool masks the DSN with ::add-mask:: (a runner command, never shown in the log);
    # outside Actions nothing about the connection is printed at all, which is what this checks
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    n = dry("words", tmp_path / "d", pgdb)
    imp("words", tmp_path / "i", pgdb, n)
    text = capsys.readouterr().out + "".join(p.read_text() for p in (tmp_path / "d").iterdir()) + \
        "".join(p.read_text() for p in (tmp_path / "i").iterdir())
    for forbidden in ("existing word", "v2-learner@example.invalid", "postgresql://", "INSERT INTO", "give up"):
        assert forbidden not in text, forbidden
    some = next(i for i in full_plan("words")["items"] if i["action"] == "insert")
    assert some["row"]["headword"] not in text and some["id"] not in text


# ------------------------------------------------------------------ post-import audit (read-only)
def audit(kind, out, pgdb, fp=FP_LOCAL):
    rc = tool(["audit", "--kind", kind, "--out", str(out), "--allow-local", "--expect-project-sha256", fp], pgdb)
    return rc, json.loads((out / "summary.json").read_text())


@needs_pg
@pytest.mark.parametrize("kind", P.KINDS)
def test_audit_after_import_accounts_for_every_record_and_writes_nothing(pgdb, tmp_path, kind):
    taken = None
    if kind == "words":
        # a production word that already holds one dataset key under another id: the import skips it
        some = next(i for i in full_plan("words")["items"] if i["action"] == "insert")
        taken = some["row"]["canonical_key"]
        pgdb.psql("INSERT INTO public.words (id, headword, canonical_key, status, provenance) VALUES "
                  f"('pg-taken', 'taken', $k${taken}$k$, 'PUBLISHED', 'CURATED')")
    n = dry(kind, tmp_path / "d", pgdb)
    rc, r = imp(kind, tmp_path / "i", pgdb, n)
    assert rc == 0 and r["result"] == "imported"
    inserted = r["verification"]["stored_after"]
    state = pgdb.psql("SELECT md5(string_agg(to_jsonb(t)::text, ',' ORDER BY 1)) FROM (SELECT * FROM public.content_audit_log) t")
    rc, a = audit(kind, tmp_path / "a", pgdb)
    assert rc == 0 and a["result"] == "audit_ok", a
    g, c = a["audit"], a["content"]
    assert g["present"] == inserted and g["by_status"] == {"REVIEW": inserted} and g["by_provenance"] == {"AI_GENERATED": inserted}
    assert g["reviewed"] == 0 and g["audit_import_rows"] == inserted == g["ids_with_exactly_one_import_audit"]
    assert g["audit_import_rows_as_written"] == inserted and g["audit_other_actions"] == {} and g["import_runs"] == 1
    assert c["stored_as_written"] == inserted and c["required_missing"] == {} and c["json_shape_wrong"] == {}
    assert c["table_problems"] == {} and c["identity_duplicates_in_table"] == 0
    if kind == "words":
        assert g["topic_missing"] == 0 and g["canonical_key_duplicates"] == 0 and g["learner_progress_on_imported"] == 0
        assert a["skipped_identity_keys"] == 1 and inserted == a["dataset_records"] - 1
        assert g["skipped"]["n"] == 1 and g["skipped"]["collection_set"] == 0 and g["skipped"]["import_audit_rows"] == 0
        assert g["skipped"]["by_status"] == {"PUBLISHED": 1} and g["skipped"]["updated_after_first_import"] == 0
    rec = a["reconciliation"]
    assert rec["accounted"] is True and rec["records"]["inserted_by_import"] == inserted
    assert rec["records"]["same_headword_other_id"] == (1 if kind == "words" else 0)
    assert rec["records"]["same_id_conflict_content_differs"] == rec["records"]["missing"] == 0
    assert rec["audit_anomalies"] == {"ids_with_several_import_rows": 0, "import_rows_without_stored_record": 0}
    if kind == "listening":
        assert c["answer_index_out_of_range"] == 0
    assert pgdb.psql("SELECT md5(string_agg(to_jsonb(t)::text, ',' ORDER BY 1)) FROM (SELECT * FROM public.content_audit_log) t") == state
    # an editor's action shows up: one record published through the status function
    first = pgdb.psql(f"SELECT id FROM public.{P.TABLE[kind]} WHERE status = 'REVIEW' ORDER BY id LIMIT 1")
    pgdb.psql(f"SELECT public.{P.STATUS_FUNCTION[kind]}('{first}', 'ARCHIVED', 'admin-test', 'audit test', '{{}}'::jsonb, 'REVIEW')")
    rc, a = audit(kind, tmp_path / "a2", pgdb)
    assert a["audit"]["by_status"] == {"REVIEW": inserted - 1, "ARCHIVED": 1}
    assert a["audit"]["audit_other_actions"] and sum(a["audit"]["audit_other_actions"].values()) == 1


@needs_pg
def test_audit_needs_the_project_hash_and_stops_on_another_project(pgdb, tmp_path):
    rc, a = audit("drills", tmp_path / "x", pgdb, fp="")
    assert rc == 1 and a["stopped"] == "expected_project_fingerprint_missing"
    rc, a = audit("drills", tmp_path / "y", pgdb, fp="b" * 64)
    assert rc == 1 and a["stopped"] == "project_mismatch"


# ------------------------------------------------------------------ editorial corrections (REVIEW stays REVIEW)
def correct(kind, out, pgdb, apply=False, n=None, confirm=None, fp=FP_LOCAL, backup=True):
    args = ["correct", "--kind", kind, "--out", str(out), "--allow-local", "--expect-project-sha256", fp]
    if apply:
        args += ["--apply", "--confirm", confirm or f"correct-{kind}-drafts", "--expect-counts", str(n)] + (["--backup-verified"] if backup else [])
    rc = tool(args, pgdb)
    return rc, json.loads((out / "summary.json").read_text())


@needs_pg
@pytest.mark.parametrize("kind", ["drills", "listening"])
def test_corrections_plan_apply_rerun_and_audit(pgdb, tmp_path, kind):
    corrections, _ = I.load_corrections(kind)
    n = dry(kind, tmp_path / "d", pgdb)
    assert imp(kind, tmp_path / "i", pgdb, n)[0] == 0
    table = P.TABLE[kind]
    others = pgdb.psql(f"SELECT md5(string_agg(to_jsonb(t)::text, ',' ORDER BY id)) FROM public.{table} t "
                       f"WHERE id <> ALL ({I._ids_literal({c['id'] for c in corrections})})")
    rc, plan = correct(kind, tmp_path / "p", pgdb)
    assert rc == 0 and plan["result"] == "correct_plan_ok" and plan["classification"] == {"apply": len(corrections)}
    assert plan["write"] == "not attempted"
    # gates refuse before writing
    assert correct(kind, tmp_path / "g1", pgdb, apply=True, n=len(corrections), confirm="insert-drills-drafts")[1]["stopped"] == "confirm_phrase_missing"
    assert correct(kind, tmp_path / "g2", pgdb, apply=True, n=len(corrections), backup=False)[1]["stopped"] == "backup_not_confirmed"
    assert correct(kind, tmp_path / "g3", pgdb, apply=True, n=1)[1]["stopped"] == "plan_differs_from_expected_counts"
    rc, r = correct(kind, tmp_path / "a", pgdb, apply=True, n=len(corrections))
    assert rc == 0 and r["result"] == "corrected", r
    assert r["verification"] == {"planned": len(corrections), "now_corrected": len(corrections),
                                 "still_review_unreviewed": len({c["id"] for c in corrections}), "other_rows_unchanged": True}
    for c in corrections:
        if "index" in c:
            got = pgdb.psql(f"SELECT questions->{c['index']}->>'{c['key']}' FROM public.{table} WHERE id = '{c['id']}'")
        else:
            got = pgdb.psql(f"SELECT {c['field']} FROM public.{table} WHERE id = '{c['id']}'")
        assert got == c["to"], (c["id"], got)
    assert pgdb.psql(f"SELECT count(*) FROM public.content_audit_log WHERE action = 'correct' AND from_status = 'REVIEW' "
                     f"AND to_status = 'REVIEW' AND details->>'source' = 'prod-content-v2-correct'") == str(len(corrections))
    assert pgdb.psql(f"SELECT count(*) FROM public.{table} WHERE status <> 'REVIEW' OR reviewed_by IS NOT NULL") == "0"
    assert pgdb.psql(f"SELECT md5(string_agg(to_jsonb(t)::text, ',' ORDER BY id)) FROM public.{table} t "
                     f"WHERE id <> ALL ({I._ids_literal({c['id'] for c in corrections})})") == others
    rc, again = correct(kind, tmp_path / "b", pgdb, apply=True, n=len(corrections))
    assert rc == 0 and again["result"] == "already_corrected_nothing_written"
    rc, a = audit(kind, tmp_path / "au", pgdb)
    assert a["content"]["stored_as_written_or_corrected"] == a["audit"]["present"]
    assert a["audit"]["audit_other_actions"] == {"correct": len(corrections)}


@needs_pg
def test_corrections_refuse_a_changed_or_published_record(pgdb, tmp_path):
    corrections, _ = I.load_corrections("drills")
    n = dry("drills", tmp_path / "d", pgdb)
    assert imp("drills", tmp_path / "i", pgdb, n)[0] == 0
    first = corrections[0]
    pgdb.psql(f"UPDATE public.pronunciation_drills SET {first['field']} = 'edited by an editor' WHERE id = '{first['id']}'")
    rc, plan = correct("drills", tmp_path / "p", pgdb)
    assert plan["result"] == "correct_plan_conflicts" and plan["classification"]["conflict"] >= 1
    rc, r = correct("drills", tmp_path / "a", pgdb, apply=True, n=len(corrections) - 1)
    assert rc == 1 and r["stopped"] == "corrections_conflict"
    assert pgdb.psql("SELECT count(*) FROM public.content_audit_log WHERE action = 'correct'") == "0"
    other = next(c for c in corrections if c["id"] != first["id"])
    pgdb.psql(f"SELECT public.set_drill_status('{other['id']}', 'PUBLISHED', 'admin-test', 'test', '{{}}'::jsonb, 'REVIEW')")
    rc, plan = correct("drills", tmp_path / "p2", pgdb)
    assert plan["classification"].get("not_review", 0) >= 1


def test_corrections_file_is_whitelisted_and_matches_the_dataset():
    from content_pipeline import records as R
    import copy
    for kind, loader, validate in (("drills", "listen_repeat", R.validate_drill), ("listening", "listening", R.validate_listening)):
        corrections, sha = I.load_corrections(kind)
        assert corrections and len(sha) == 64
        rows = {r["id"]: copy.deepcopy(r) for r in dataset.records(loader)}
        for c in corrections:
            assert c["field"] in I.CORRECTABLE[kind]
            assert I.current_value(rows[c["id"]], c) == c["from"], c["id"]          # the committed text it replaces
        fixed = I.corrected_rows(kind, rows)
        for i in {c["id"] for c in corrections}:
            assert validate(fixed[i])["problems"] == [], i


# ------------------------------------------------------------------ reconciliation (the Track B 9-word case)
def test_skip_reasons_name_same_id_conflicts_apart_from_same_headword_conflicts():
    p0 = full_plan("words")
    a, b = [i for i in p0["items"] if i["action"] == "insert"][:2]
    stored = [{**a["row"], "simple_definition": "an older, different word"},           # same id, other content
              {**b["row"], "id": "older-" + b["id"]}]                                   # same headword, other id
    r = I.skip_reasons(full_plan("words", stored))
    assert r == {"same_id_content_differs": 1, "same_identity_other_id": 1}
    s = I.public_summary("words", full_plan("words", stored), None, "test")
    assert s["skip_existing_by_reason"] == r and "same id 1" in I.markdown(s)


def test_reconcile_puts_every_dataset_record_in_exactly_one_category():
    p = P.plan("drills", P.source_entries("drills", dataset.load), [])
    plan_rows = {i["id"]: i["row"] for i in p["items"] if i.get("row")}
    ids = sorted(plan_rows)
    ins, conflict, identical, missing = ids[:5], ids[5], ids[6], ids[7]
    stored = {i: dict(plan_rows[i]) for i in ins + [identical]}
    stored[conflict] = {**plan_rows[conflict], "text": "an earlier drill under the same id"}
    info = {"import_audited": {i: 1 for i in ins} | {ins[0]: 2, "ghost": 1},
            "updated_after_insert": [ins[1], conflict]}
    rest = [i for i in ids if i not in stored and i != missing]
    stored.update({i: dict(plan_rows[i]) for i in rest})
    info["import_audited"].update({i: 1 for i in rest})
    r = I.reconcile("drills", plan_rows, stored, info, set(), invalid=2)
    c = r["records"]
    assert c["inserted_by_import"] == len(ins) + len(rest) and c["same_id_conflict_content_differs"] == 1
    assert c["same_id_identical_not_audited"] == 1 and c["missing"] == 1 and c["invalid_in_dataset"] == 2
    assert r["accounted"] is True and sum(c.values()) == len(plan_rows) + 2
    assert r["updated_after_insert"] == {"inserted_by_import": 1, "pre_existing_same_id": 1}
    assert r["audit_anomalies"] == {"ids_with_several_import_rows": 1, "import_rows_without_stored_record": 1}
    md = I.audit_markdown({"kind": "drills", "dataset_version": "v", "result": "audit_ok", "project_fingerprint_prefix": "x",
                           "safety": {}, "dataset_records": len(plan_rows), "audit": {}, "content": {}, "reconciliation": r})
    assert "Same id already stored with different content: skipped, not overwritten | 1 |" in md and "adds up" in md
    for i in ids:                                                            # counts only: no id leaves the tool
        assert i not in json.dumps(r)


@needs_pg
def test_audit_reports_a_same_id_earlier_word_and_its_later_update(pgdb, tmp_path):
    """Production: 9 dataset ids already held other AI words; the import skipped them, the old audit reported
    'skipped 0' and three of them had a later updated_at. The reconciliation names all of it."""
    some = [i for i in full_plan("words")["items"] if i["action"] == "insert"][3]
    pgdb.psql("INSERT INTO public.words (id, headword, canonical_key, status, provenance) VALUES "
              f"($i${some['id']}$i$, 'an earlier entry', $k${some['row']['canonical_key']}$k$, 'REVIEW', 'AI_GENERATED')")
    n = dry("words", tmp_path / "d", pgdb)
    d = json.loads((tmp_path / "d" / "summary.json").read_text())
    assert d["skip_existing_by_reason"] == {"same_id_content_differs": 1, "same_identity_other_id": 0}
    rc, r = imp("words", tmp_path / "i", pgdb, n)
    assert rc == 0 and r["result"] == "imported"
    pgdb.psql(f"UPDATE public.words SET created_at = now() - interval '1 hour' WHERE id = $i${some['id']}$i$")   # trigger: updated_at = now()
    rc, a = audit("words", tmp_path / "a", pgdb)
    rec = a["reconciliation"]
    assert rc == 0 and rec["accounted"] is True
    assert rec["records"]["same_id_conflict_content_differs"] == 1 and rec["records"]["inserted_by_import"] == a["dataset_records"] - 1
    assert rec["updated_after_insert"] == {"inserted_by_import": 0, "pre_existing_same_id": 1}
    assert a["audit"]["present"] == a["dataset_records"] and a["audit"]["audit_import_rows"] == a["dataset_records"] - 1
    md = (tmp_path / "a" / "summary.md").read_text() if (tmp_path / "a" / "summary.md").exists() else I.audit_markdown(a)
    assert "Same id already stored with different content" in md and some["id"] not in md
