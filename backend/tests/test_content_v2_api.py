"""Listening, Listen and Repeat and word collections through the API (in process, fake repository
emulating migration 030): learners see published rows only, answers and transcript are held back
until asked for, audio is generated only when switched on and only for stored text, practice is
recorded without XP; the admin lists drafts before import, previews them, publishes only after a
person's review, rejects with a reason, and bulk actions touch pending rows only."""
import copy
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import pytest  # noqa: E402

import content_v2_plan as P  # noqa: E402
import server  # noqa: E402
from content_pipeline import dataset  # noqa: E402
from test_library_api import LibraryRepo  # noqa: E402
from test_paths_api import env as paths_env  # noqa: E402,F401

H = {"Authorization": "Bearer admin"}


def rows(kind):
    p = P.plan(kind, P.source_entries(kind, dataset.load), [])
    return [i["row"] for i in p["items"] if i["action"] == "insert"]


class V2Repo(LibraryRepo):
    CONTENT_V2_SQL = True

    def __init__(self):
        super().__init__()
        self.v2 = {"listening": {}, "drills": {}}
        self.v2_audit = []

    def add_v2(self, kind, row, status="REVIEW"):
        self.v2[kind][row["id"]] = {**copy.deepcopy(row), "status": status, "provenance": "AI_GENERATED",
                                     "reviewed_by": None}

    async def list_content_v2(self, kind, status=None):
        return [copy.deepcopy(r) for r in self.v2[kind].values() if not status or r["status"] == status]

    async def get_content_v2(self, kind, item_id):
        r = self.v2[kind].get(item_id)
        return copy.deepcopy(r) if r else None

    async def update_content_v2(self, kind, item_id, updates):
        self.v2[kind][item_id].update(updates)

    async def set_content_v2_status(self, kind, item_id, to, actor, reason, details, expected=None):
        r = self.v2[kind].get(item_id)
        if not r:
            return {"status": "not_found"}
        if expected and r["status"] != expected:
            return {"status": "conflict"}
        frm, r["status"] = r["status"], to
        if to == "PUBLISHED":
            r["reviewed_by"] = actor
        self.v2_audit.append((kind, item_id, frm, to, reason))
        return {"status": "changed"}


@pytest.fixture
def env(monkeypatch, paths_env):
    c, _, who, _ = paths_env
    repo = V2Repo()
    monkeypatch.setattr(server, "repo", repo)
    import admin_routes
    from fastapi import FastAPI, HTTPException, Request
    from fastapi.testclient import TestClient

    async def admin_user(request: Request):
        if request.headers.get("Authorization") != "Bearer admin":
            raise HTTPException(status_code=401, detail="no")
        return {"user_id": "admin-1", "email": "admin@example.test"}
    app = FastAPI()
    app.include_router(admin_routes.build_admin_router(repo, admin_user))
    yield c, repo, TestClient(app)


# ------------------------------------------------------------------ learners
def test_learners_see_published_listening_only_and_answers_after_checking(env, monkeypatch):
    c, repo, _ = env
    ls = rows("listening")
    repo.add_v2("listening", ls[0], "PUBLISHED")
    repo.add_v2("listening", ls[1])                                  # pending review: invisible
    lst = c.get("/api/listening").json()
    assert [i["id"] for i in lst["items"]] == [ls[0]["id"]] and lst["audio_available"] is False
    assert c.get(f"/api/listening/{ls[1]['id']}").status_code == 404
    ex = c.get(f"/api/listening/{ls[0]['id']}").json()["exercise"]
    assert "transcript" not in ex and all("answer" not in q and "explanation" not in q for q in ex["questions"])
    assert ex["audio"] == {"available": False, "source": "device_speech"}
    tr = c.get(f"/api/listening/{ls[0]['id']}/transcript").json()["transcript"]
    assert tr == [{"speaker": t["speaker"], "text": t["text"]} for t in ls[0]["transcript"]]
    right = [q["answer"] for q in ls[0]["questions"]]
    out = c.post(f"/api/listening/{ls[0]['id']}/check", json={"answers": right}).json()
    assert out["correct"] == out["total"] == len(right) and out["results"][0]["evidence"]
    assert c.post(f"/api/listening/{ls[0]['id']}/check", json={"answers": [0]}).status_code == 422
    assert c.get("/api/listening").json()["items"][0]["done"] is True
    assert repo.xp == 0
    # filters
    assert c.get(f"/api/listening?genre={ls[0]['genre']}").json()["total"] == 1
    assert c.get("/api/listening?level=Z9").json()["total"] == 0


def test_audio_is_off_by_default_then_generated_for_stored_text_only(env, monkeypatch):
    c, repo, _ = env
    d = rows("drills")[0]
    repo.add_v2("drills", d, "PUBLISHED")
    assert c.get(f"/api/drills/{d['id']}/audio?part=0").status_code == 503
    made = []

    async def fake_tts(text):
        made.append(text)
        return "a" * 64
    monkeypatch.setattr(server, "make_tts", fake_tts)
    monkeypatch.setenv("CONTENT_AUDIO_TTS", "on")
    r = c.get(f"/api/drills/{d['id']}/audio?part=0").json()
    assert r["url"].endswith("/tts/" + "a" * 64 + ".wav") and made == [d["text"]]
    parts = len(c.get(f"/api/drills/{d['id']}").json()["drill"]["parts"])
    assert c.get(f"/api/drills/{d['id']}/audio?part={parts}").status_code == 404
    monkeypatch.setitem(server.CONTENT_AUDIO_LIMIT, "free", 1)
    server._content_audio_hits.clear()
    assert c.get(f"/api/drills/{d['id']}/audio?part=0").status_code == 200
    assert c.get(f"/api/drills/{d['id']}/audio?part=0").status_code == 429


def test_long_listening_turns_are_split_into_whole_clips(env, monkeypatch):
    import content_v2 as cv
    c, repo, _ = env
    ls = rows("listening")
    x = next(r for r in ls if any(len(t["text"]) > cv.TTS_MAX_CHARS for t in r["transcript"]))
    turn = next(i for i, t in enumerate(x["transcript"]) if len(t["text"]) > cv.TTS_MAX_CHARS)
    repo.add_v2("listening", x, "PUBLISHED")
    made = []

    async def fake_tts(text):
        made.append(text)
        return "b" * 64
    monkeypatch.setattr(server, "make_tts", fake_tts)
    monkeypatch.setenv("CONTENT_AUDIO_TTS", "on")
    server._content_audio_hits.clear()
    first = c.get(f"/api/listening/{x['id']}/audio?turn={turn}").json()
    assert first["chunks"] >= 2 and first["chunk"] == 0
    for j in range(1, first["chunks"]):
        assert c.get(f"/api/listening/{x['id']}/audio?turn={turn}&chunk={j}").status_code == 200
    assert c.get(f"/api/listening/{x['id']}/audio?turn={turn}&chunk={first['chunks']}").status_code == 404
    assert all(len(t) <= cv.TTS_MAX_CHARS for t in made)
    assert " ".join(made) == " ".join(x["transcript"][turn]["text"].split())       # nothing cut off
    assert cv.tts_chunks("Short one.") == ["Short one."] and cv.tts_chunks("  ") == []
    long_word = "x" * 650
    assert [len(p) for p in cv.tts_chunks(long_word)] == [300, 300, 50]


def test_drills_list_view_and_practice_event(env):
    c, repo, _ = env
    ds = rows("drills")
    with_ipa = next(d for d in ds if d.get("sound"))
    repo.add_v2("drills", with_ipa, "PUBLISHED")
    lst = c.get(f"/api/drills?focus={with_ipa['focus']}").json()
    assert lst["total"] == 1 and lst["items"][0]["sound"] == {"ipa": with_ipa["sound"], "verified": False}
    assert c.post(f"/api/drills/{with_ipa['id']}/practised", json={"repeats": 3, "recorded": True}).json() == {"ok": True}
    assert c.get("/api/drills").json()["items"][0]["done"] is True
    assert c.post("/api/drills/nope/practised", json={}).status_code == 404
    assert repo.xp == 0


def test_expressions_filter_by_collection(env, monkeypatch):
    c, repo, _ = env
    words = [{"id": "e1", "headword": "piece of cake", "entry_type": "idiom", "cefr": "B1", "status": "PUBLISHED",
              "content_collection": "idioms_expressions"},
             {"id": "e2", "headword": "could you give me a hand", "entry_type": "expression", "cefr": "A2",
              "status": "PUBLISHED", "content_collection": "real_world_english"},
             {"id": "e3", "headword": "set off", "entry_type": "phrasal_verb", "cefr": "A2", "status": "PUBLISHED",
              "phrasal": {"verb": "set", "particles": ["off"], "transitivity": "intransitive", "separable": None}}]

    async def cache():
        return words
    monkeypatch.setattr(server, "all_words_cache", cache)
    r = c.get("/api/expressions?collection=real_world_english").json()
    assert [e["id"] for e in r["expressions"]] == ["e2"]
    counts = {x["slug"]: x["count"] for x in c.get("/api/expressions").json()["collections"]}
    assert counts == {"real_world_english": 1, "idioms_expressions": 1, "phrasal_verbs": 0}
    assert c.get("/api/expressions?collection=users").status_code == 422


# ------------------------------------------------------------------ admin
def test_admin_lists_drafts_before_import_with_metadata_and_filters(env):
    _, repo, admin = env
    assert admin.get("/api/admin/content/listening").status_code == 401
    r = admin.get("/api/admin/content/listening?limit=5", headers=H).json()
    assert r["library_total"] == len(rows("listening")) and r["by_status"] == {"NOT_IMPORTED": r["library_total"]}
    it = r["items"][0]
    assert it["meta"]["model"] and it["meta"]["dataset_version"] and it["audio"]["stored"] is False
    one = admin.get(f"/api/admin/content/listening/{it['id']}", headers=H).json()
    assert one["stored"] is None and one["learner_preview"]["transcript"] and one["readiness"]["blocking"][0]["code"] == "AI_NOT_REVIEWED"
    w = admin.get("/api/admin/content/words?collection=phrasal_verbs&limit=1", headers=H).json()
    assert w["by_collection"]["phrasal_verbs"] == w["total"] and w["items"][0]["group"] == "phrasal_verb"
    assert admin.get("/api/admin/content/words?collection=nope", headers=H).status_code == 422
    assert admin.get("/api/admin/content/users", headers=H).status_code == 422
    d = admin.get("/api/admin/content/drills?group=minimal_pair", headers=H).json()
    assert d["total"] and all(i["group"] == "minimal_pair" for i in d["items"])
    assert d["by_flag"].get("pronunciation_detail_needs_expert_check") == d["library_total"]


def test_admin_publish_needs_review_and_reject_needs_a_reason(env):
    c, repo, admin = env
    x = rows("listening")[2]
    repo.add_v2("listening", x)
    assert admin.post(f"/api/admin/content/listening/{x['id']}/publish", headers=H).status_code == 400
    assert admin.post(f"/api/admin/content/listening/{x['id']}/reject", headers=H, json={"reason": "x"}).status_code == 422
    assert admin.post(f"/api/admin/content/listening/{x['id']}/publish", headers=H, json={"reviewed": True}).status_code == 200
    assert repo.v2["listening"][x["id"]]["status"] == "PUBLISHED"
    assert c.get(f"/api/listening/{x['id']}").status_code == 200
    assert admin.post("/api/admin/content/words/e1/publish", headers=H, json={"reviewed": True}).status_code == 409


def test_admin_bulk_touches_pending_rows_only(env):
    _, repo, admin = env
    ds = rows("drills")[:3]
    repo.add_v2("drills", ds[0], "PUBLISHED")
    repo.add_v2("drills", ds[1])
    repo.add_v2("drills", ds[2])
    ids = [d["id"] for d in ds]

    def bulk(**kw):
        return admin.post("/api/admin/content/drills/bulk-status", headers=H, json=kw)
    assert bulk(ids=ids, action="reject", reason="no", confirm=3).status_code == 422
    assert bulk(ids=ids, action="publish", confirm=3).status_code == 422
    assert bulk(ids=ids, action="reject", reason="needs a rewrite", confirm=2).status_code == 422
    r = bulk(ids=ids, action="reject", reason="needs a rewrite", confirm=3).json()
    assert r["changed"] == ids[1:] and r["skipped"] == [{"id": ids[0], "status": "PUBLISHED"}]
    assert repo.v2["drills"][ids[0]]["status"] == "PUBLISHED"
    assert all(a[4] == "rejected: needs a rewrite" for a in repo.v2_audit)


def test_review_drafts_are_invisible_on_every_learner_route(env, monkeypatch):
    """Production holds 385 listening and 1,032 drill drafts (REVIEW): no learner route may serve them."""
    c, repo, _ = env
    monkeypatch.setenv("CONTENT_AUDIO_TTS", "on")

    async def fake_tts(text):
        raise AssertionError("no audio may be generated for a draft")
    monkeypatch.setattr(server, "make_tts", fake_tts)
    x, d = rows("listening")[0], rows("drills")[0]
    for status in ("REVIEW", "DRAFT", "ARCHIVED"):
        repo.add_v2("listening", x, status)
        repo.add_v2("drills", d, status)
        assert c.get("/api/listening").json()["items"] == [] and c.get("/api/drills").json()["items"] == []
        assert c.get(f"/api/listening?q={x['title'].split()[0]}").json()["total"] == 0
        for path in (f"/api/listening/{x['id']}", f"/api/listening/{x['id']}/transcript", f"/api/listening/{x['id']}/audio?turn=0",
                     f"/api/drills/{d['id']}", f"/api/drills/{d['id']}/audio?part=0"):
            assert c.get(path).status_code == 404, (status, path)
        assert c.post(f"/api/listening/{x['id']}/check", json={"answers": [0] * len(x["questions"])}).status_code == 404
        assert c.post(f"/api/drills/{d['id']}/practised", json={"repeats": 1}).status_code == 404


def test_listening_answer_length_cue_is_flagged_for_reviewers():
    from content_pipeline import records as R
    q = lambda opts, a: {"options": opts, "answer": a}
    assert R.answer_length_cues([q(["Yes", "No", "Because the train was cancelled this morning"], 2)]) == [0]
    assert R.answer_length_cues([q(["At the bus stop", "At the station", "At home"], 0)]) == []        # longest, but no cue
    assert R.answer_length_cues([q(["short", "a much longer distractor option"], 0)]) == []
    assert R.answer_length_cues([{"options": ["a"], "answer": 5}, None]) == []
    import admin_content_v2 as A
    row = {"questions": [q(["Yes", "No", "Because the train was cancelled this morning"], 2)]}
    assert "answer_length_cue" in A._flags("listening", row, {})
    assert A._flags("drills", row, {"validation": {"flags": ["ipa_needs_expert_check"]}}) == ["ipa_needs_expert_check"]


def test_pair_drills_with_unrelated_examples_are_blocked_from_publication(env):
    """Editorial quality gate: minimal-pair examples must use the pair words.
    These three records in the v2 dataset had unrelated examples (e.g. 'bit / beat' with
    'It is hot outside.') that the old validator accepted; they must stay unpublishable."""
    from content_pipeline import records as R
    c, repo, admin = env
    bad = {"id": "lr-bad-pair", "focus": "minimal_pair", "level": "A1", "text": "bit / beat",
           "pair": ["bit", "beat"], "examples": ["It is a bit cold.", "It is hot outside."],
           "tip": "Bit is short. Beat is long.", "sound": "/ɪ/ vs /iː/", "variant": "international"}
    v = R.validate_drill({**bad, "audio": R.NO_AUDIO})
    assert not v["ok"] and ({"pair_example_mismatch", "pair_example_missing_word"} & set(v["problems"]))
    row = P.drill_row(bad)
    repo.add_v2("drills", row)
    r = admin.post("/api/admin/content/drills/lr-bad-pair/publish", headers=H, json={"reviewed": True})
    assert r.status_code == 400 and repo.v2["drills"]["lr-bad-pair"]["status"] == "REVIEW"
    # the three corrected dataset records and the full-form "cannot" variant are publishable
    fixed = [r for r in rows("drills") if r["id"] in {"lr-bit-beat", "lr-bet-bat", "lr-ship-sheep", "lr-cant-can"}]
    assert len(fixed) == 4
    for good in fixed:
        repo.add_v2("drills", good)
        assert admin.post(f"/api/admin/content/drills/{good['id']}/publish", headers=H,
                          json={"reviewed": True}).status_code == 200


def test_initial_reviewed_drill_collection_publishes_and_lists(env):
    """The 30-drill editorial collection (content_library/v2/editorial) passes the real workflow:
    import as REVIEW, publish only with reviewed=true, then learners see exactly those 30."""
    import json
    from content_pipeline import dataset
    c, repo, admin = env
    ledger = json.load(open(os.path.join(os.path.dirname(__file__), "..", "content_library", "v2",
                                         "editorial", "listen_repeat_initial_review.json")))
    ids = [e["id"] for e in ledger["entries"]]
    assert len(ids) == 30 and len(set(ids)) == 30
    by_id = {r["id"]: r for r in rows("drills")}
    for rid in ids:
        repo.add_v2("drills", by_id[rid])
    # learners see nothing until a person reviews and publishes
    assert c.get("/api/drills").json()["items"] == []
    assert admin.post(f"/api/admin/content/drills/{ids[0]}/publish", headers=H, json={}).status_code == 400
    for rid in ids:
        r = admin.post(f"/api/admin/content/drills/{rid}/publish", headers=H, json={"reviewed": True})
        assert r.status_code == 200, (rid, r.text)
    out = c.get("/api/drills?limit=50").json()
    assert out["available"] is True and out["total"] == 30
    assert len(out["items"]) == 30 and {i["id"] for i in out["items"]} == set(ids)
    assert all(i["audio"]["source"] == "device_speech" for i in out["items"])   # TTS stays off
    assert all(i["text"] for i in out["items"])
    assert c.get("/api/drills/lr-bit-beat").status_code == 404                  # rejected draft not public
