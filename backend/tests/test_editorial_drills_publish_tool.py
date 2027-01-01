"""tools/editorial_drills_publish.py against the real admin and learner routes (in process, fake
repository emulating migration 030, populated like production: the 1,032 originals as REVIEW,
including lr-ship-sheap and the two drills whose examples were corrected only in the source)."""
import copy
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools"))

import pytest  # noqa: E402

import editorial_drills_publish as T  # noqa: E402
from test_content_v2_api import H, env, rows  # noqa: E402,F401
from test_paths_api import env as paths_env  # noqa: E402,F401

OLD_EXAMPLES = {"lr-bit-beat": ["It is a bit cold.", "It is hot outside."],
                "lr-bet-bat": ["I bet ten dollars.", "The cat sat on a mat."]}


def _callers(c, admin):
    def a(method, path, body=None):
        r = admin.request(method, path, headers=H, json=body)
        return r.status_code, (r.json() if r.content else None)

    def learner(method, path, body=None):
        r = c.request(method, path, json=body)
        return r.status_code, (r.json() if r.content else None)
    return a, learner


@pytest.fixture
def prod_like(env):
    c, repo, admin = env
    by_id = {r["id"]: r for r in rows("drills")}
    for rid, r in by_id.items():
        row = copy.deepcopy(r)
        if rid in OLD_EXAMPLES:
            row["examples"] = OLD_EXAMPLES[rid]          # production keeps the pre-correction text
        repo.add_v2("drills", row)
    sheep = by_id["lr-ship-sheep"]
    repo.add_v2("drills", {**copy.deepcopy(sheep), "id": "lr-ship-sheap", "pair": ["ship", "sheap"]})
    return c, repo, admin


def test_plan_is_read_only_and_finds_all_30_publishable(prod_like):
    c, repo, admin = prod_like
    a, _ = _callers(c, admin)
    before = copy.deepcopy(repo.v2["drills"])
    p = T.plan(a, T.load_ledger())
    assert p["ledger_entries"] == 30
    assert len(p["publishable"]) == 30 and p["blocked"] == {} and p["already_published"] == []
    assert repo.v2["drills"] == before and repo.v2_audit == []          # nothing written
    assert not set(p["publishable"]) & {"lr-bit-beat", "lr-bet-bat", "lr-ship-sheap"}


def test_publish_exactly_the_ledger_and_verify(prod_like):
    c, repo, admin = prod_like
    a, learner = _callers(c, admin)
    entries = T.load_ledger()
    ids = {e["id"] for e in entries}
    rep = T.publish(a, learner, entries, expect_count=30)
    assert rep["result"] == "published_and_verified", json.dumps(rep.get("verification"))[:800]
    assert set(rep["published"]) == ids and len(rep["published"]) == 30
    published = {k for k, v in repo.v2["drills"].items() if v["status"] == "PUBLISHED"}
    assert published == ids                                           # nothing else published
    v = rep["verification"]
    assert v["learner_visible_count"] == 30 and v["learner_duplicate_ids"] == [] and v["review_ids_visible"] == []
    assert v["visible_outside_ledger"] == []
    assert v["learner"]["audio_available"] is False                   # CONTENT_AUDIO_TTS stays off
    assert all(t[3] == "PUBLISHED" and t[2] == "REVIEW" for t in repo.v2_audit)
    # idempotent: a second run publishes nothing more
    again = T.publish(a, learner, entries, expect_count=30)
    assert again["published"] == [] and again["result"] == "published_and_verified"
    assert len(again["plan"]["already_published"]) == 30


def test_publish_stops_before_writing_when_a_check_fails(prod_like):
    c, repo, admin = prod_like
    a, learner = _callers(c, admin)
    entries = T.load_ledger()
    repo.v2["drills"][entries[3]["id"]]["tip"] = "edited in production"       # stored differs from review
    rep = T.publish(a, learner, entries, expect_count=30)
    assert rep["result"] == "stopped_checks_failed_nothing_written"
    assert entries[3]["id"] in rep["plan"]["blocked"]
    assert repo.v2_audit == [] and not any(v["status"] == "PUBLISHED" for v in repo.v2["drills"].values())


def test_publish_stops_when_the_count_differs(prod_like):
    c, repo, admin = prod_like
    a, learner = _callers(c, admin)
    rep = T.publish(a, learner, T.load_ledger(), expect_count=31)
    assert rep["result"] == "stopped_count_differs_nothing_written" and repo.v2_audit == []


def test_missing_row_and_duplicate_are_blocked(env):
    c, repo, admin = env
    a, _ = _callers(c, admin)
    entries = T.load_ledger()
    by_id = {r["id"]: r for r in rows("drills")}
    for e in entries[1:]:
        repo.add_v2("drills", by_id[e["id"]])
    dup = {**copy.deepcopy(by_id[entries[1]["id"]]), "id": "lr-duplicate-copy"}
    repo.add_v2("drills", dup, status="PUBLISHED")                 # an older published copy
    _, learner = _callers(c, admin)
    p = T.plan(a, entries, learner)
    assert "not stored" in " ".join(p["blocked"][entries[0]["id"]])
    assert any("duplicate" in x for x in p["blocked"][entries[1]["id"]])


def test_reject_duplicate_archives_only_lr_ship_sheap(prod_like):
    c, repo, admin = prod_like
    a, _ = _callers(c, admin)
    r = T.reject_duplicate(a)
    assert r["result"] == "rejected"
    assert repo.v2["drills"]["lr-ship-sheap"]["status"] == "ARCHIVED"
    assert [t[1] for t in repo.v2_audit] == ["lr-ship-sheap"]          # audited, not deleted
    assert "lr-ship-sheap" in repo.v2["drills"]
    assert T.reject_duplicate(a)["result"] == "already_archived_nothing_written"


def test_cli_refuses_without_token_or_confirmation(monkeypatch, capsys):
    monkeypatch.delenv("VOCABIST_ADMIN_TOKEN", raising=False)
    assert T.main(["plan", "--api", "https://example.invalid"]) == 2
    monkeypatch.setenv("VOCABIST_ADMIN_TOKEN", "x")
    assert T.main(["publish", "--api", "https://example.invalid"]) == 2
    assert T.main(["publish", "--api", "https://example.invalid", "--confirm", "publish-reviewed-drills",
                   "--expect-count", "31"]) == 2
    assert T.main(["reject-duplicate", "--api", "https://example.invalid", "--confirm", "yes"]) == 2
    with pytest.raises(SystemExit):
        T.http_caller("http://example.invalid", "x")                  # plain http refused
    assert "x" not in capsys.readouterr().out
