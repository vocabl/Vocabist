"""PHASE 5 admin syllabus management (backend/admin_syllabus.py).

Real admin router, real fail-closed rules, in-memory stores. No network, no database.

The tests hold the module to its honesty contract as well as its behaviour: dashboard figures must equal what
the two versioned datasets themselves report, generation job counts must be reported as unavailable rather
than as zero, AI-generated drafts must never be approvable, and a decision must never claim to be persisted.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest  # noqa: E402

import admin_syllabus  # noqa: E402
import exam_syllabus_library as esl  # noqa: E402
import indian_exam_content as iec  # noqa: E402
from tests.test_admin2_foundation import H, build_env  # noqa: E402
from tests.test_admin2_platform import Repo  # noqa: E402

REVIEWER = "u_pub"        # content_publisher: content.read + exams.review
READER = "u_an"           # analyst: content.read, never exams.review
LEARNER = "u_learner"     # not an administrator at all


@pytest.fixture
def env(monkeypatch):
    esl.reset_cache()
    return build_env(monkeypatch, Repo)


def _patch_topic(monkeypatch, topic_id=None, **over):
    """Replace one topic in the snapshot the routes read (the server's own record, never a request's)."""
    real = admin_syllabus.library_snapshot

    def fake():
        snap = real()
        tid = topic_id or next(iter(snap["topics"]))
        snap["topics"] = {**snap["topics"], tid: {**snap["topics"][tid], **over}}
        return snap
    monkeypatch.setattr(admin_syllabus, "library_snapshot", fake)
    return topic_id or next(iter(real()["topics"]))


def _a_topic(client, **q):
    r = client.get("/api/admin/syllabus/topics", headers=H(REVIEWER), params=q)
    assert r.status_code == 200, r.text
    return r.json()["topics"][0]


def _actions(store, action):
    return [row for row in store.audit_rows if row["action"] == action]


# ======================================================================== authorization (fail closed)
def test_every_syllabus_route_needs_a_permission_and_a_learner_gets_nothing(env):
    client, _, _ = env
    reads = ["syllabus/dashboard", "syllabus/generation", "syllabus/exams", "syllabus/topics", "syllabus/gaps",
             "syllabus/exams/ielts_academic"]
    for path in reads:
        assert client.get(f"/api/admin/{path}", headers=H(LEARNER)).status_code == 403, path
        assert client.get(f"/api/admin/{path}", headers=H(READER)).status_code == 200, path
    assert client.get("/api/admin/syllabus/dashboard").status_code == 401


def test_review_needs_exams_review_and_a_reader_cannot_decide(env):
    client, _, store = env
    tid = _a_topic(client)["topic_id"]
    body = {"to_status": "rejected", "reason": "Not in the published syllabus", "expected_version": 0}
    for uid in (LEARNER, READER, "u_ed", "u_sup"):
        r = client.post(f"/api/admin/syllabus/topics/{tid}/review", headers=H(uid), json=body)
        assert r.status_code == 403, (uid, r.text)
        detail = r.json()["detail"]
        assert detail == "Admin access required" if uid == LEARNER else detail["code"] == "permission_required"
    bulk = {"topic_ids": [tid], "confirm": 1, "to_status": "rejected", "reason": "Not in the published syllabus"}
    assert client.post("/api/admin/syllabus/review/bulk", headers=H(READER), json=bulk).status_code == 403
    # nothing was recorded and nothing was audited
    assert _actions(store, "content.syllabus.decide") == []
    assert _actions(store, "content.syllabus.bulk_decide") == []
    assert admin_syllabus.syllabus_store_for(env[1]).decisions == {}


# ======================================================================== dashboard honesty
def test_dashboard_numbers_are_the_datasets_own_and_name_their_source(env):
    client, *_ = env
    d = client.get("/api/admin/syllabus/dashboard", headers=H(READER)).json()
    lib = esl.library_status()
    ind = iec.syllabus_generation_status()
    m = d["metrics"]
    assert m["exams_registered"]["by_source"] == {"global_exam_syllabus_v1": lib["exams_registered"],
                                                 "indian_exam_content_v1": ind["exams_registered"]}
    assert m["exams_registered"]["total"] == lib["exams_registered"] + ind["exams_registered"]
    assert m["exams_with_syllabus"]["by_source"]["global_exam_syllabus_v1"] == lib["exams_with_syllabus"]
    assert m["exams_with_syllabus"]["by_source"]["indian_exam_content_v1"] == ind["exams_with_topics"]
    assert m["exams_without_syllabus"]["by_source"]["indian_exam_content_v1"] == ind["exams_not_generated"]
    assert m["topics_total"]["total"] == lib["topics_total"] + ind["topics_total"]
    assert m["topics_pending_review"]["by_source"] == {
        "global_exam_syllabus_v1": lib["topics_by_review_status"]["pending_review"],
        "indian_exam_content_v1": ind["topics_pending_review"]}
    assert m["topics_approved"]["total"] == 0 and m["topics_rejected"]["total"] == 0
    assert m["topics_research"]["by_source"]["indian_exam_content_v1"] == ind["topics_research"]
    # a figure one dataset does not report is not invented: its part stays null and the reason is given
    inc = m["exams_with_incomplete_syllabus"]
    assert inc["by_source"]["indian_exam_content_v1"] is None and inc["complete"] is False
    assert "no completeness grade" in inc["incomplete_reason"]
    assert d["sources"]["global_exam_syllabus_v1"]["live_database_queried"] is False
    assert d["sources"]["indian_exam_content_v1"]["live_database_queried"] is False


def test_generation_failures_and_timestamps_are_unavailable_not_zero(env):
    client, *_ = env
    d = client.get("/api/admin/syllabus/dashboard", headers=H(READER)).json()
    gen = d["generation"]
    assert gen["available"] is False and gen["wired_to_vocabulary_jobs"] is False
    for key in ("generation_failures", "last_generation_timestamps"):
        assert gen[key]["available"] is False, key
        assert len(gen[key]["reason"]) > 20, key
        assert "value" not in gen[key] and "count" not in gen[key], key
        assert set(gen[key]) == {"available", "reason"}, key          # no count of any kind, not even 0
    assert gen["source_statements"]["global_exam_syllabus_v1"]["available"] is False
    assert gen["source_statements"]["indian_exam_content_v1"]["available"] is False
    # no metric on the dashboard is named after a generation job count
    assert not [k for k in d["metrics"] if "generation" in k or "failure" in k]
    # the dedicated endpoint says the same and offers no trigger
    g = client.get("/api/admin/syllabus/generation", headers=H(READER)).json()
    assert g["available"] is False and len(g["checked"]) == 3 and "no syllabus generation pipeline" in g["reason"]
    assert client.post("/api/admin/syllabus/generation", headers=H(REVIEWER), json={}).status_code == 405


# ======================================================================== browsing
def test_exam_browser_filters_paginate_and_report_gaps(env):
    client, *_ = env
    page = client.get("/api/admin/syllabus/exams", headers=H(READER), params={"limit": 5}).json()
    assert page["total"] == esl.library_status()["exams_registered"] and len(page["exams"]) == 5
    assert page["state_counts"]["without_syllabus"] == esl.library_status()["exams_without_syllabus"]
    nxt = client.get("/api/admin/syllabus/exams", headers=H(READER), params={"limit": 5, "offset": 5}).json()
    assert {e["exam_id"] for e in nxt["exams"]}.isdisjoint({e["exam_id"] for e in page["exams"]})
    intl = client.get("/api/admin/syllabus/exams", headers=H(READER),
                      params={"country": "international", "limit": 100}).json()
    assert intl["total"] and all(e["country_region"] == "international" for e in intl["exams"])
    with_syl = client.get("/api/admin/syllabus/exams", headers=H(READER),
                          params={"has_syllabus": False, "limit": 100}).json()
    assert all(e["syllabus_state"] == "without_syllabus" for e in with_syl["exams"])
    one = client.get("/api/admin/syllabus/exams", headers=H(READER), params={"q": "ielts"}).json()
    assert one["total"] >= 2
    # validation style: out-of-range paging and an unknown status are refused
    assert client.get("/api/admin/syllabus/exams", headers=H(READER), params={"limit": 500}).status_code == 422
    assert client.get("/api/admin/syllabus/exams", headers=H(READER), params={"offset": -1}).status_code == 422
    assert client.get("/api/admin/syllabus/exams", headers=H(READER),
                      params={"review_status": "made_up"}).status_code == 422
    assert client.get("/api/admin/syllabus/exams/not_an_exam", headers=H(READER)).status_code == 404


def test_exam_detail_lists_sections_topic_hierarchy_and_vocabulary(env):
    client, *_ = env
    d = client.get("/api/admin/syllabus/exams/ielts_academic", headers=H(READER)).json()
    assert [s["section_id"] for s in d["sections"]] == ["listening", "reading", "writing", "speaking"]
    assert d["topics"] and all(t["exam_id"] == "ielts_academic" for t in d["topics"])
    assert {t["topic_id"] for t in d["topic_hierarchy"]} == {t["topic_id"] for t in d["topics"]}
    assert d["summary"]["topics"] == len(d["topics"]) and d["summary"]["source_verified"] is True
    assert d["linked_lemmas"] == esl.words_for_exam("ielts_academic")
    assert d["persisted"] is False and d["review_storage"]["durable"] is False


def test_topic_browser_and_detail(env):
    client, *_ = env
    page = client.get("/api/admin/syllabus/topics", headers=H(READER), params={"limit": 10}).json()
    assert page["total"] == esl.library_status()["topics_total"]
    assert page["status_counts"]["pending_review"] == esl.library_status()["topics_by_review_status"]["pending_review"]
    no_vocab = client.get("/api/admin/syllabus/topics", headers=H(READER),
                          params={"has_vocabulary": False, "limit": 100}).json()
    assert no_vocab["total"] and all(not t["vocabulary_set_ids"] for t in no_vocab["topics"])
    tid = page["topics"][0]["topic_id"]
    d = client.get(f"/api/admin/syllabus/topics/{tid}", headers=H(READER)).json()
    assert d["topic"]["topic_id"] == tid and d["content"]["topic_id"] == tid
    assert "review_status" not in d["content"]                       # bookkeeping is not content
    assert d["allowed_transitions"] == sorted(iec.ALLOWED_TRANSITIONS[d["topic"]["status"]])
    assert d["exam"]["exam_id"] == d["topic"]["exam_id"]
    assert client.get("/api/admin/syllabus/topics/tp_nope", headers=H(READER)).status_code == 404


def test_gaps_name_the_missing_structure(env):
    client, *_ = env
    g = client.get("/api/admin/syllabus/gaps", headers=H(READER), params={"limit": 100}).json()
    snap = admin_syllabus.library_snapshot()
    with_topics = {str(t["exam_id"]) for t in snap["topics"].values()}
    assert g["counts"]["exams_without_topics"] == len([e for e in snap["exams"] if e not in with_topics])
    assert g["counts"]["topics_without_vocabulary_set"] == len(
        [t for t in snap["topics"].values() if not t.get("vocabulary_set_ids")])
    assert all(e["exam_id"] not in with_topics for e in g["exams_without_topics"])
    assert len(g["topics_without_vocabulary_set"]) <= 100


# ======================================================================== review
def test_a_decision_is_audited_before_and_after_and_is_never_claimed_persisted(env):
    client, repo, store = env
    tid = _a_topic(client)["topic_id"]
    url = f"/api/admin/syllabus/topics/{tid}/review"
    r = client.post(url, headers=H(REVIEWER), json={"to_status": "needs_correction",
                                                    "reason": "Section name does not match the 2027 page",
                                                    "expected_version": 0})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["topic"]["status"] == "needs_correction" and body["decision"]["version"] == 1
    assert body["persisted"] is False and body["review_storage"]["durable"] is False
    assert body["review_storage"]["kind"] == "memory" and "lost on restart" in body["review_storage"]["reason"]
    rows = _actions(store, "content.syllabus.decide")
    assert [x["result"] for x in rows] == ["requested", "succeeded"]
    assert rows[0]["subject_id"] == tid and rows[0]["actor_user_id"] == REVIEWER
    assert rows[0]["before"]["status"] == "pending_review" and rows[0]["after"]["status"] == "needs_correction"
    assert rows[0]["reason"].startswith("Section name") and rows[0]["details"]["durable"] is False
    # the decision is visible, with its history, and a stale version is refused
    d = client.get(f"/api/admin/syllabus/topics/{tid}", headers=H(REVIEWER)).json()
    assert d["topic"]["status"] == "needs_correction" and d["events"][0]["to_status"] == "needs_correction"
    assert d["events"][0]["reviewer_id"] == REVIEWER
    assert client.post(url, headers=H(REVIEWER), json={"to_status": "rejected", "reason": "stale version",
                                                        "expected_version": 0}).status_code == 409
    # learners still see only what the dataset approves: nothing
    assert esl.approved_only(esl.load_library()["topics"]) == []


def test_a_reason_is_required_and_bounded(env):
    client, _, store = env
    tid = _a_topic(client)["topic_id"]
    url = f"/api/admin/syllabus/topics/{tid}/review"
    for reason in ("", "ok", "x" * 501):
        r = client.post(url, headers=H(REVIEWER), json={"to_status": "rejected", "reason": reason,
                                                        "expected_version": 0})
        assert r.status_code == 422 and r.json()["detail"]["code"] == "reason_required", r.text
    r = client.post(url, headers=H(REVIEWER), json={"to_status": "rejected", "reason": "a good reason"})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "expected_version_required"
    assert _actions(store, "content.syllabus.decide") == []


def test_illegal_transitions_are_refused(env):
    client, _, store = env
    tid = _a_topic(client)["topic_id"]                                  # pending_review in the dataset
    url = f"/api/admin/syllabus/topics/{tid}/review"
    for to_status in ("research", "pending_review"):                    # not reachable from pending_review
        r = client.post(url, headers=H(REVIEWER), json={"to_status": to_status, "reason": "back to the start",
                                                        "expected_version": 0})
        assert r.status_code == 422 and r.json()["detail"]["code"] == "transition_refused", (to_status, r.text)
        assert r.json()["detail"]["message"] == f"transition_not_allowed:pending_review->{to_status}"
        assert r.json()["detail"]["allowed_transitions"] == sorted(iec.ALLOWED_TRANSITIONS["pending_review"])
    r = client.post(url, headers=H(REVIEWER), json={"to_status": "published", "reason": "not a status",
                                                    "expected_version": 0})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "transition_refused"
    assert _actions(store, "content.syllabus.decide") == []


@pytest.mark.parametrize("over,blocker", [
    ({"provenance_class": "ai_generated_draft_pending_review"}, "ai_generated_draft_cannot_be_approved_as_verified"),
    ({"provenance_class": "handwritten_guess"}, "invalid_provenance_class"),
    ({"source_references": []}, "missing_source_provenance"),
    ({"source_references": ["src_not_in_the_library"]}, "source_not_in_registry"),
    ({"vocabulary_set_ids": ["vset_does_not_exist"]}, "vocabulary_set_not_in_library"),
    ({"description": ""}, "incomplete_topic_record"),
    ({"exam_id": "exam_not_registered"}, "exam_not_registered"),
])
def test_approval_is_refused_on_the_servers_own_record(env, monkeypatch, over, blocker):
    client, _, store = env
    tid = _patch_topic(monkeypatch, **over)
    # the request claims everything that would make approval pass: all of it is ignored
    r = client.post(f"/api/admin/syllabus/topics/{tid}/review", headers=H(REVIEWER), json={
        "to_status": "approved", "reason": "Looks fine to me", "expected_version": 0,
        "provenance_class": "official_published_syllabus", "review_status": "approved",
        "topic": {"provenance_class": "official_published_syllabus", "source_references": ["src_ielts_academic"]}})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "approval_blocked", r.text
    assert blocker in r.json()["detail"]["blockers"]
    assert _actions(store, "content.syllabus.decide") == []
    assert admin_syllabus.syllabus_store_for(env[1]).decisions == {}


def test_an_official_claim_needs_a_verified_authority_source(env, monkeypatch):
    client, *_ = env
    real = admin_syllabus.library_snapshot

    def fake():
        snap = real()
        tid = "tp_ielts_academic__listening"
        snap["exams"] = {**snap["exams"], "ielts_academic": {**snap["exams"]["ielts_academic"],
                                                             "source_verified": False,
                                                             "official_source_url": "https://prep-site.example/ielts"}}
        snap["topics"] = {**snap["topics"], tid: dict(snap["topics"][tid])}
        return snap
    monkeypatch.setattr(admin_syllabus, "library_snapshot", fake)
    r = client.post("/api/admin/syllabus/topics/tp_ielts_academic__listening/review", headers=H(REVIEWER),
                    json={"to_status": "approved", "reason": "Checked against the authority page",
                          "expected_version": 0})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "approval_blocked"
    assert set(r.json()["detail"]["blockers"]) == {"official_claim_not_backed_by_a_verified_source",
                                                   "source_not_on_official_domain"}


def test_an_approvable_topic_can_be_approved_and_the_gate_is_not_vacuous(env, monkeypatch):
    client, _, store = env
    tid = _patch_topic(monkeypatch, "tp_ielts_academic__listening",
                       provenance_class="expert_curated_exam_aligned")   # no official claim to back
    assert admin_syllabus.approval_blockers(admin_syllabus.library_snapshot()["topics"][tid],
                                            admin_syllabus.library_snapshot()) == []
    r = client.post(f"/api/admin/syllabus/topics/{tid}/review", headers=H(REVIEWER),
                    json={"to_status": "approved", "reason": "Matches the published section list",
                          "expected_version": 0})
    assert r.status_code == 200, r.text
    assert r.json()["topic"]["status"] == "approved" and r.json()["persisted"] is False
    assert [x["result"] for x in _actions(store, "content.syllabus.decide")] == ["requested", "succeeded"]


def test_a_decision_stops_applying_when_the_topic_changes(env, monkeypatch):
    client, *_ = env
    tid = "tp_ielts_academic__listening"
    r = client.post(f"/api/admin/syllabus/topics/{tid}/review", headers=H(REVIEWER),
                    json={"to_status": "rejected", "reason": "Duplicated by the reading topic",
                          "expected_version": 0})
    assert r.status_code == 200, r.text
    _patch_topic(monkeypatch, tid, description="A different description.")
    d = client.get(f"/api/admin/syllabus/topics/{tid}", headers=H(REVIEWER)).json()
    assert d["topic"]["status"] == "pending_review" and d["topic"]["stale"] is True


# ======================================================================== bulk review
def test_bulk_review_needs_the_typed_confirm_count_and_caps_the_batch(env):
    client, _, store = env
    ids = [t["topic_id"] for t in client.get("/api/admin/syllabus/topics", headers=H(REVIEWER),
                                             params={"limit": 3}).json()["topics"]]
    base = {"to_status": "rejected", "reason": "Not in the published syllabus"}
    bad = client.post("/api/admin/syllabus/review/bulk", headers=H(REVIEWER),
                      json={**base, "topic_ids": ids, "confirm": 2})
    assert bad.status_code == 422 and bad.json()["detail"]["code"] == "confirm_required"
    assert bad.json()["detail"]["expected"] == 3
    assert client.post("/api/admin/syllabus/review/bulk", headers=H(REVIEWER),
                       json={**base, "topic_ids": ids}).status_code == 422          # no confirm at all
    too_many = client.post("/api/admin/syllabus/review/bulk", headers=H(REVIEWER),
                           json={**base, "topic_ids": [f"tp_{i}" for i in range(101)], "confirm": 101})
    assert too_many.status_code == 422 and too_many.json()["detail"]["code"] == "too_many_topics"
    assert too_many.json()["detail"]["max"] == 100
    assert client.post("/api/admin/syllabus/review/bulk", headers=H(REVIEWER),
                       json={**base, "topic_ids": [], "confirm": 0}).status_code == 422
    assert client.post("/api/admin/syllabus/review/bulk", headers=H(REVIEWER),
                       json={**base, "topic_ids": ids, "confirm": 3, "reason": "no"}).status_code == 422
    assert _actions(store, "content.syllabus.bulk_decide") == []
    assert admin_syllabus.syllabus_store_for(env[1]).decisions == {}
    # exactly 100 ids with a matching confirm is accepted (the cap is 100, not 99)
    hundred = [f"tp_missing_{i}" for i in range(100)]
    r = client.post("/api/admin/syllabus/review/bulk", headers=H(REVIEWER),
                    json={**base, "topic_ids": hundred, "confirm": 100})
    assert r.status_code == 200 and r.json()["counts"] == {"requested": 100, "succeeded": 0, "failed": 100,
                                                            "skipped": 0}
    assert {e["code"] for e in r.json()["errors"]} == {"not_found"}


def test_bulk_review_reports_each_item_instead_of_failing_the_batch(env, monkeypatch):
    client, _, store = env
    snap = admin_syllabus.library_snapshot()
    pending = [t for t in snap["topics"].values() if t["review_status"] == "pending_review"][:2]
    ids = [t["topic_id"] for t in pending] + ["tp_does_not_exist"]
    r = client.post("/api/admin/syllabus/review/bulk", headers=H(REVIEWER),
                    json={"topic_ids": ids, "confirm": 3, "to_status": "rejected",
                          "reason": "Superseded by the 2027 syllabus"})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["counts"] == {"requested": 3, "succeeded": 2, "failed": 1, "skipped": 0}
    assert {s["topic_id"] for s in out["succeeded"]} == {t["topic_id"] for t in pending}
    assert out["errors"] == [{"topic_id": "tp_does_not_exist", "code": "not_found"}]
    assert out["persisted"] is False and out["review_storage"]["durable"] is False
    rows = _actions(store, "content.syllabus.bulk_decide")
    assert [x["result"] for x in rows] == ["requested", "succeeded"]
    assert rows[1]["details"]["succeeded"] == 2 and rows[1]["details"]["failed"] == 1
    # the same call again: those two are already rejected, so they are skipped, not failed
    again = client.post("/api/admin/syllabus/review/bulk", headers=H(REVIEWER),
                        json={"topic_ids": [t["topic_id"] for t in pending], "confirm": 2,
                              "to_status": "rejected", "reason": "Superseded by the 2027 syllabus"}).json()
    assert again["counts"]["skipped"] == 2 and again["counts"]["succeeded"] == 0
    assert {s["code"] for s in again["skipped"]} == {"already_in_status"}


def test_bulk_approval_refuses_ai_drafts_per_item(env, monkeypatch):
    client, _, store = env
    real = admin_syllabus.library_snapshot
    good, bad = "tp_ielts_academic__listening", "tp_ielts_academic__reading"

    def fake():
        snap = real()
        snap["topics"] = {**snap["topics"],
                          good: {**snap["topics"][good], "provenance_class": "expert_curated_exam_aligned"},
                          bad: {**snap["topics"][bad], "provenance_class": "ai_generated_draft_pending_review"}}
        return snap
    monkeypatch.setattr(admin_syllabus, "library_snapshot", fake)
    r = client.post("/api/admin/syllabus/review/bulk", headers=H(REVIEWER),
                    json={"topic_ids": [good, bad], "confirm": 2, "to_status": "approved",
                          "reason": "Checked against the authority page"})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["counts"] == {"requested": 2, "succeeded": 1, "failed": 1, "skipped": 0}
    assert out["succeeded"][0]["topic_id"] == good
    assert out["errors"][0]["topic_id"] == bad and out["errors"][0]["code"] == "approval_blocked"
    assert "ai_generated_draft_cannot_be_approved_as_verified" in out["errors"][0]["blockers"]


# ======================================================================== store outage
def test_an_unavailable_store_fails_closed_and_changes_nothing(env):
    client, repo, store = env
    memory = admin_syllabus.syllabus_store_for(repo)
    tid = _a_topic(client)["topic_id"]
    memory.fail = True
    try:
        page = client.get("/api/admin/syllabus/topics", headers=H(READER)).json()
        assert page["persisted"] is False and page["total"] == esl.library_status()["topics_total"]
        for call in (
            client.post(f"/api/admin/syllabus/topics/{tid}/review", headers=H(REVIEWER),
                        json={"to_status": "rejected", "reason": "store is down", "expected_version": 0}),
            client.post("/api/admin/syllabus/review/bulk", headers=H(REVIEWER),
                        json={"topic_ids": [tid], "confirm": 1, "to_status": "rejected",
                              "reason": "store is down"}),
        ):
            assert call.status_code == 503 and call.json()["detail"]["code"] == "store_unavailable"
            assert "Nothing changed." in call.json()["detail"]["message"]
        assert _actions(store, "content.syllabus.decide") == []
    finally:
        memory.fail = False


def test_a_postgresql_deployment_has_no_syllabus_review_table(env):
    class SqlRepo(Repo):
        ADMIN_V2_SQL = True

    st = admin_syllabus.syllabus_store_for(SqlRepo())
    assert isinstance(st, admin_syllabus.UnavailableSyllabusReviewStore)
    state = admin_syllabus.storage_state(st)
    assert state == {"available": False, "durable": False, "kind": "unavailable", "reason": st.reason}
    assert "migration 047 does not fit" in st.reason


def test_the_route_permission_map_is_declared_by_the_module(env):
    import admin_rbac

    assert admin_syllabus.ROUTES
    for key, perm in admin_syllabus.ROUTES.items():
        assert admin_rbac.ROUTE_PERMISSIONS[key] == perm, key
        assert perm in ("content.read", "exams.review")
        assert (perm == "exams.review") is (key[0] == "POST")
