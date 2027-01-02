"""Raman syllabus intelligence (Phase 6) & Raman product quality (Phase 11).

Proves the non-negotiable rules of the retrieval layer:
  1. approved-only retrieval, empty today, with a leak regression guard,
  2. labelled provenance (verified syllabus vs catalogue registration vs AI suggestion),
  3. no invention (system instruction guardrails + deterministic post-check),
  4. citations that say when a source was not verified,
  5. real learner data only and FSRS-6 as the only scheduler,
  6. privacy: no admin surface and no stored/logged message bodies.
"""
from __future__ import annotations

import os
import sys
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock

from fastapi.testclient import TestClient

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

import exam_syllabus_library as esl  # noqa: E402
import indian_exam_content as iec  # noqa: E402
import raman  # noqa: E402
import raman_syllabus as rsyl  # noqa: E402

SAMPLE_EXAMS = ("ielts_academic", "toefl_ibt", "ssc_cgl", "gre_verbal_reasoning", "cat_varc")


# --------------------------------------------------------------------------- rule 1: approved-only


def test_dataset_really_has_zero_approved_records():
    """The premise of every assertion below: nothing in either dataset is approved."""
    status = esl.library_status()
    assert status["approved_total"] == 0, "dataset gained approved records; revisit the empty-retrieval tests"
    assert status["exams_by_review_status"]["approved"] == 0
    for slug in iec.OFFICIAL_DOMAINS:
        content = iec.get_learner_exam_content(slug)
        assert content["approved_vocabulary"] == []
        assert content["approved_questions"] == []


def test_retrieval_returns_empty_verified_content_for_every_registered_exam():
    """With zero approved records, retrieval must return NO verified syllabus content at all."""
    for exam in esl.list_exams():
        retrieval = rsyl.retrieve_exam_syllabus(str(exam["exam_id"]))
        verified = retrieval["verified"]
        assert verified["is_empty"] is True, exam["exam_id"]
        assert verified["exam_record"] is None
        assert verified["topics"] == []
        assert verified["vocabulary_sets"] == []
        assert verified["vocabulary_lemmas"] == []
        assert verified["syllabus_topics"] == []
        assert verified["vocabulary_items"] == []
        assert verified["technical_terminology"] == []
        assert verified["practice_questions"] == []
        assert retrieval["verified_audit"]["passed"] is True


def test_unreviewed_content_exists_but_never_reaches_the_verified_block():
    """The datasets are not empty — they are unreviewed. Retrieval must not promote them."""
    retrieval = rsyl.retrieve_exam_syllabus("ielts_academic")
    counts = retrieval["review_status_counts"]
    assert counts["total_unreviewed"] > 0, "expected pending_review/research records for this exam"
    assert counts["approved"] == 0
    # The unreviewed topics are reachable from the library, and absent from the verified block.
    assert esl.get_topics("ielts_academic"), "library should still expose unreviewed topics to admins"
    assert retrieval["verified"]["topics"] == []


def test_leaked_unreviewed_content_is_detected_by_the_audit():
    """Regression guard: if unreviewed content ever lands in the verified block, fail loudly."""
    leaked = rsyl.empty_verified_block("ielts_academic")
    leaked["topics"] = [{"topic_id": "tp_leak", "title": "Listening", "review_status": "pending_review"}]
    audit = rsyl.audit_verified_content(leaked)
    assert audit["passed"] is False
    assert any(i.startswith("unreviewed_content_in_verified_block:topics:tp_leak:pending_review")
               for i in audit["issues"]), audit["issues"]

    for bad_status in ("research", "rejected", "needs_correction", "archived", ""):
        block = rsyl.empty_verified_block("ssc_cgl")
        block["vocabulary_sets"] = [{"set_id": "vset_leak", "review_status": bad_status}]
        assert rsyl.audit_verified_content(block)["passed"] is False, bad_status

    approved = rsyl.empty_verified_block("ssc_cgl")
    approved["topics"] = [{"topic_id": "tp_ok", "review_status": "approved"}]
    assert rsyl.audit_verified_content(approved)["passed"] is True


def test_retrieval_fails_closed_when_the_library_serves_unreviewed_records(monkeypatch):
    """If the approved-only filter were ever bypassed, retrieval drops the block entirely."""
    monkeypatch.setattr(esl, "approved_only", lambda items: [dict(i) for i in items])
    retrieval = rsyl.retrieve_exam_syllabus("ielts_academic")
    assert retrieval["verified_audit"]["passed"] is False
    assert retrieval["verified"]["is_empty"] is True
    assert retrieval["verified"]["topics"] == []
    assert "no human-reviewed syllabus" in retrieval["honest_statement"].lower()


def test_raman_says_plainly_that_no_reviewed_syllabus_exists():
    for exam_id in SAMPLE_EXAMS:
        retrieval = rsyl.retrieve_exam_syllabus(exam_id)
        statement = retrieval["honest_statement"]
        assert "No human-reviewed syllabus is available for" in statement, exam_id
        assert retrieval["exam_name"].split()[0].lower() in statement.lower()
        answer = rsyl.build_syllabus_answer(retrieval, intent="exam_vocabulary_scope")
        assert "No human-reviewed syllabus is available for" in answer
        assert "awaiting editorial review" in answer


def test_unregistered_exam_is_not_guessed_at():
    retrieval = rsyl.retrieve_exam_syllabus("totally_made_up_exam")
    assert retrieval["registered"] is False
    assert retrieval["catalogue"] is None
    assert retrieval["citations"] == []
    assert retrieval["verified"]["is_empty"] is True
    assert "not in Vocabist's exam registry" in retrieval["honest_statement"]


# --------------------------------------------------------------------------- rule 2: provenance


def test_context_blocks_label_every_provenance_class():
    retrieval = rsyl.retrieve_exam_syllabus("ssc_cgl")
    blocks = rsyl.build_context_blocks(
        retrieval,
        learner_facts={"target_exam_id": "ssc_cgl", "reviews_due": 4},
        suggestions=["Practise academic collocations"],
    )
    by_provenance = {b["provenance"]: b for b in blocks}
    assert set(by_provenance) == {
        rsyl.PROVENANCE_VERIFIED_SYLLABUS,
        rsyl.PROVENANCE_CATALOGUE_REGISTRY,
        rsyl.PROVENANCE_LEARNER_DATA,
        rsyl.PROVENANCE_AI_SUGGESTION,
    }
    assert by_provenance[rsyl.PROVENANCE_VERIFIED_SYLLABUS]["authoritative"] is True
    assert by_provenance[rsyl.PROVENANCE_CATALOGUE_REGISTRY]["authoritative"] is False
    assert by_provenance[rsyl.PROVENANCE_AI_SUGGESTION]["authoritative"] is False
    rendered = rsyl.render_context_blocks(blocks)
    assert "VERIFIED SYLLABUS (human-reviewed, authoritative)" in rendered
    assert "NOT syllabus content" in rendered
    assert "AI-GENERATED SUGGESTION" in rendered


def test_catalogue_metadata_is_never_merged_into_the_syllabus_block():
    retrieval = rsyl.retrieve_exam_syllabus("ielts_academic")
    catalogue = retrieval["catalogue"]
    assert catalogue["official_name"] == "IELTS Academic"
    assert catalogue["official_source_url"].startswith("https://ielts.org/")
    assert catalogue["registered_sections"] == ["Listening", "Reading", "Writing", "Speaking"]
    # The same section names must NOT appear as verified syllabus.
    assert retrieval["verified"]["sections"] == []
    assert retrieval["verified"]["topics"] == []
    answer = rsyl.build_syllabus_answer(retrieval, intent="syllabus_overview")
    assert "Catalogue registration (not syllabus)" in answer


def test_system_instruction_requires_the_distinction_in_the_reply():
    instruction = rsyl.SYLLABUS_SYSTEM_INSTRUCTION
    for needle in (
        "VERIFIED SYLLABUS",
        "CATALOGUE REGISTRATION",
        "AI-generated suggestion",
        "Label it as a suggestion in the reply itself",
        "no human-reviewed syllabus is available",
        "Never state an examination date",
        "Never state a word frequency",
        "coverage percentage",
        "source_verified=false",
        "FSRS-6 alone schedules reviews",
    ):
        assert needle in instruction, needle


def test_prompt_messages_carry_the_syllabus_rules_and_labelled_blocks():
    grounding = raman.ground_word_dna(None, exam_slug="ssc_cgl")
    syllabus = raman.build_syllabus_turn_context(
        user_message="What should I study for SSC CGL vocabulary?",
        exam_slug="ssc_cgl",
        learner_facts={"reviews_due": 2},
    )
    messages = raman.build_prompt_messages(
        mode="exam_prep", user_message="What should I study for SSC CGL vocabulary?",
        history=[], grounding=grounding, syllabus=syllabus,
    )
    system = messages[0]["content"]
    assert "EXAM SYLLABUS RULES" in system
    assert "VERIFIED SYLLABUS (human-reviewed, authoritative)" in system
    assert "CATALOGUE REGISTRATION" in system


# --------------------------------------------------------------------------- rule 3: no invention


def test_post_check_flags_invented_exam_dates_and_official_requirements():
    retrieval = rsyl.retrieve_exam_syllabus("ssc_cgl")
    context = rsyl.render_context_blocks(rsyl.build_context_blocks(retrieval))

    bad_date = rsyl.check_syllabus_claims("The SSC CGL exam will be held on 12 March 2026.", context)
    assert bad_date["passed"] is False
    assert any(i.startswith("unsupported_exam_date:") for i in bad_date["issues"])

    bad_iso = rsyl.check_syllabus_claims("Registration for the test closes 2026-04-01.", context)
    assert bad_iso["passed"] is False

    bad_req = rsyl.check_syllabus_claims(
        "The official syllabus requires a 5000-word vocabulary for this paper.", context)
    assert bad_req["passed"] is False
    assert any(i.startswith("unsupported_official_requirement:") for i in bad_req["issues"])

    bad_freq = rsyl.check_syllabus_claims(
        "Study the top 500 high-frequency words; they appear 12 times per paper.", context)
    assert bad_freq["passed"] is False
    assert any(i.startswith("unsupported_word_frequency:") for i in bad_freq["issues"])

    bad_cov = rsyl.check_syllabus_claims("You have covered 42% of the syllabus.", context)
    assert bad_cov["passed"] is False
    assert any(i.startswith("unsupported_coverage_percentage:") for i in bad_cov["issues"])

    bad_sched = rsyl.check_syllabus_claims("I have rescheduled your reviews for tomorrow.", context)
    assert bad_sched["passed"] is False
    assert any(i.startswith("claims_scheduling_authority:") for i in bad_sched["issues"])


def test_post_check_accepts_the_honest_grounded_answer():
    for exam_id in SAMPLE_EXAMS:
        retrieval = rsyl.retrieve_exam_syllabus(exam_id)
        context = rsyl.render_context_blocks(rsyl.build_context_blocks(retrieval))
        answer = rsyl.build_syllabus_answer(retrieval, intent="exam_vocabulary_scope")
        result = rsyl.check_syllabus_claims(answer, context)
        assert result["passed"] is True, (exam_id, result["issues"])


def test_a_date_present_in_the_grounded_context_is_not_flagged():
    retrieval = rsyl.retrieve_exam_syllabus("ielts_academic")
    context = rsyl.render_context_blocks(rsyl.build_context_blocks(retrieval))
    # 2027-01-02 is the recorded source_verification_date, so quoting it is grounded, not invented.
    assert "2027-01-02" in context
    ok = rsyl.check_syllabus_claims(
        "The official page was fetched on 2027-01-02 for this exam registration.", context)
    assert ok["passed"] is True, ok["issues"]


def test_response_validation_rejects_an_invented_exam_date_in_a_raman_turn():
    grounding = raman.ground_word_dna(None, exam_slug="ssc_cgl")
    bad = raman.validate_raman_response(
        "SSC CGL is scheduled on 12 March 2026 and the official syllabus requires 5000 words.",
        grounding,
    )
    assert bad["ok"] is False
    assert any(i.startswith("syllabus_invention:") for i in bad["issues"])
    good = raman.validate_raman_response(
        "No human-reviewed syllabus is available for SSC CGL yet. Check the official link for dates.",
        grounding,
    )
    assert good["ok"] is True, good["issues"]


# --------------------------------------------------------------------------- rule 4: citations


def test_citations_carry_source_url_date_and_verification_state():
    citations = rsyl.build_citations("ielts_academic")
    assert citations, "registered exam should carry at least one citation"
    primary = citations[0]
    assert primary["official_source_url"].startswith("https://ielts.org/")
    assert primary["source_verification_date"] == "2027-01-02"
    assert primary["source_verified"] is True
    assert primary["on_authority_domain"] is True
    assert "Source:" in primary["citation_text"]
    assert "NOT VERIFIED" not in primary["citation_text"]


def test_an_unverified_source_is_cited_as_unverified():
    unverified = [e for e in esl.list_exams() if not e.get("source_verified")]
    assert unverified, "dataset should record at least one source that could not be fetched"
    for exam in unverified:
        citation = rsyl.build_citations(str(exam["exam_id"]))[0]
        assert citation["source_verified"] is False
        assert "NOT VERIFIED" in citation["citation_text"]
        assert "could not be confirmed" in citation["citation_text"]
        answer = rsyl.build_syllabus_answer(rsyl.retrieve_exam_syllabus(str(exam["exam_id"])))
        assert "NOT VERIFIED" in answer


# --------------------------------------------------------------------------- intents


def test_every_supported_learner_intent_is_classified():
    cases = {
        "What should I study for IELTS Academic vocabulary?": ("exam_vocabulary_scope", "ielts_academic"),
        "Teach me high-frequency vocabulary for SSC CGL": ("high_frequency_vocabulary", "ssc_cgl"),
        "Build a preparation plan for CAT VARC": ("preparation_plan", "cat_varc"),
        "What topics remain in my syllabus?": ("remaining_syllabus", "ssc_cgl"),
        "Quiz me on today's exam vocabulary": ("daily_quiz", "ssc_cgl"),
        "Explain 'mitigate' in the GRE Verbal Reasoning exam context": ("word_in_exam_context", "gre_verbal_reasoning"),
        "Give me practice questions from my approved syllabus": ("practice_questions", "ssc_cgl"),
    }
    for message, (intent, exam_id) in cases.items():
        result = rsyl.classify_syllabus_intent(message, learner_exam_id="ssc_cgl")
        assert result["intent"] == intent, (message, result)
        assert result["exam_ids"][0] == exam_id, (message, result)
        assert result["is_syllabus_question"] is True

    compare = rsyl.classify_syllabus_intent("Compare IELTS Academic and TOEFL iBT vocabulary requirements")
    assert compare["intent"] == "compare_exams"
    assert compare["exam_ids"] == ["ielts_academic", "toefl_ibt"]

    plan = rsyl.classify_syllabus_intent("Build me a 30-day plan", learner_exam_id="ssc_cgl")
    assert plan["intent"] == "thirty_day_plan" and plan["horizon_days"] == 30

    word_q = rsyl.classify_syllabus_intent("Explain 'mitigate' in the SSC CGL exam context")
    assert word_q["word"] == "mitigate"

    assert set(c[0] for c in cases.values()) | {"compare_exams", "thirty_day_plan", "syllabus_overview"} \
        <= set(rsyl.SYLLABUS_INTENTS)


def test_plain_vocabulary_questions_are_not_treated_as_syllabus_questions():
    for message in (
        "What is the difference between affect and effect?",
        "Explain the word lucid",
        "Check my sentence: The report was lucid.",
    ):
        result = rsyl.classify_syllabus_intent(message, learner_exam_id="ssc_cgl")
        assert result["is_syllabus_question"] is False, message
        assert raman.build_syllabus_turn_context(user_message=message, exam_slug="ssc_cgl") is None


def test_comparison_reports_empty_verified_sets_without_inventing_a_comparison():
    rows = rsyl.compare_exam_requirements(["ielts_academic", "toefl_ibt"])
    assert [r["exam_id"] for r in rows] == ["ielts_academic", "toefl_ibt"]
    assert all(r["verified_topics"] == 0 and r["verified_vocabulary"] == 0 for r in rows)
    answer = rsyl.build_syllabus_answer(
        rsyl.retrieve_exam_syllabus("ielts_academic"), intent="compare_exams", comparison=rows)
    assert "nothing verified to compare yet" in answer
    assert rsyl.check_syllabus_claims(answer, "")["passed"] is True


def test_remaining_syllabus_uses_reviewed_topics_only():
    remaining = rsyl.remaining_syllabus("ielts_academic", covered_topic_ids=["tp_ielts_academic__listening"])
    assert remaining["verified_topics_total"] == 0
    assert remaining["remaining_topics"] == []
    assert remaining["has_verified_syllabus"] is False
    assert "No human-reviewed syllabus" in remaining["honest_statement"]


# --------------------------------------------------------------------------- rules 5 & 6 (Phase 11)


def test_quick_actions_deep_link_to_existing_screens_and_use_real_numbers():
    actions = rsyl.build_quick_actions(
        target_exam_id="ielts", target_exam_name="IELTS", reviews_due=7,
        new_words_available=12, weak_words=3,
    )
    by_key = {a["key"]: a for a in actions}
    assert by_key["todays_plan"]["href"] == "/plan"
    assert by_key["review_due"]["href"] == "/review"
    assert by_key["review_due"]["label"] == "Review 7 due"
    assert by_key["syllabus"]["href"] == "/exam/ielts"
    assert by_key["quiz_me"]["href"] == "/session?source=exam&ref=ielts"
    assert by_key["my_progress"]["href"] == "/progress"
    assert by_key["mistakes"]["href"] == "/drills"
    assert by_key["mistakes"]["label"] == "My 3 weak words"
    assert by_key["exam_catalogue"]["href"] == "/exams"
    assert by_key["learn_new"]["href"] == "/session?source=exam&ref=ielts"
    # Only the action no screen can answer falls back to chat.
    assert [a["key"] for a in actions if a["kind"] == "ask"] == ["explain_word"]
    assert all(a["href"] for a in actions if a["kind"] == "navigate")

    # No exam goal and no due reviews: honest labels, no invented progress.
    empty = {a["key"]: a for a in rsyl.build_quick_actions()}
    assert empty["review_due"]["disabled"] is True
    assert empty["syllabus"]["href"] == "/exams"
    assert empty["quiz_me"]["href"] == "/(tabs)/practice"
    assert "learn_new" not in empty


def test_retrieval_layer_adds_no_scheduler_mastery_model_or_due_date_maths():
    """FSRS-6 stays the only scheduler: this module holds no second one and no date arithmetic."""
    source = open(os.path.join(BACKEND_DIR, "raman_syllabus.py"), encoding="utf-8").read()
    for banned in (
        "import smart_review", "import fsrs_scheduler", "from datetime", "import datetime",
        "timedelta", "next_review_at", "stability", "retrievability", "interval_days",
        "MASTERED =", "def schedule", "def next_review",
    ):
        assert banned not in source, banned
    # The plan numbers Raman shows are produced by exam_intelligence, not here.
    assert "def build_exam_study_plan" not in source
    assert "recommended_new_words_per_day" not in source.split("def build_syllabus_answer")[0]


def test_no_admin_surface_and_no_message_logging_in_the_syllabus_layer():
    """Privacy posture: no admin endpoint, no logging, no analytics of what a learner typed."""
    import ast
    source = open(os.path.join(BACKEND_DIR, "raman_syllabus.py"), encoding="utf-8").read()
    tree = ast.parse(source)

    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module)
    assert imported == {"__future__", "re", "typing", "exam_syllabus_library", "indian_exam_content"}, imported

    called = {
        node.func.id if isinstance(node.func, ast.Name) else getattr(node.func, "attr", "")
        for node in ast.walk(tree) if isinstance(node, ast.Call)
    }
    for banned in ("print", "open", "log", "log_event", "info", "warning", "getLogger", "write"):
        assert banned not in called, banned

    names = {n.name for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
    parts = {part for n in names for part in n.split("_")}
    assert not (parts & {"admin", "log", "logs", "logging", "track", "analytics", "store", "save"}), names
    # No module-level mutable state, so nothing a learner typed can accumulate anywhere.
    assignments = [
        t.id for n in tree.body if isinstance(n, ast.Assign) for t in n.targets if isinstance(t, ast.Name)
    ]
    assert all(a.isupper() or a.startswith("_") for a in assignments), assignments


def test_http_raman_syllabus_endpoints(monkeypatch):
    import server
    import session_tokens

    now = datetime.now(timezone.utc)
    tok = "tok-raman-syl-user-000000000000000000000"
    tok_adm = "tok-raman-syl-admin-00000000000000000000"
    sessions = {
        session_tokens.hash_token(tok): {"user_id": "u_syl", "expires_at": now + timedelta(days=1)},
        session_tokens.hash_token(tok_adm): {"user_id": "u_syladm", "expires_at": now + timedelta(days=1)},
    }
    users = {
        "u_syl": {"user_id": "u_syl", "email": "syl@example.invalid", "role": "user",
                  "email_verified": True, "tier": "pro"},
        "u_syladm": {"user_id": "u_syladm", "email": "sadm@example.invalid", "role": "admin",
                     "email_verified": True, "tier": "pro"},
    }
    profile = {
        "user_id": "u_syl", "exam_slug": "ielts", "exam_date": "2026-06-01", "daily_minutes": 15,
        "level": "B2", "preferences": {"difficulty": "challenging"},
    }
    exam_words = [
        {"id": "w_mitigate", "headword": "mitigate", "status": "PUBLISHED", "cefr": "B2",
         "simple_definition": "To make something less severe.", "exam_relevance": ["ielts"]},
        {"id": "w_lucid", "headword": "lucid", "status": "PUBLISHED", "cefr": "B2",
         "simple_definition": "Clear and easy to understand.", "exam_relevance": ["ielts"]},
    ]
    progresses = [
        {"user_id": "u_syl", "word_id": "w_mitigate", "status": "LEARNING", "times_seen": 3,
         "next_review_at": now - timedelta(hours=2)},
    ]

    monkeypatch.setenv("ADMIN_EMAILS", "sadm@example.invalid")
    monkeypatch.setattr(server.repo, "get_session", lambda h: AsyncMock(return_value=sessions.get(h))())
    monkeypatch.setattr(server.repo, "get_user_by_id", lambda uid: AsyncMock(return_value=users.get(uid))())
    monkeypatch.setattr(server.repo, "get_profile", AsyncMock(return_value=profile))
    monkeypatch.setattr(server.repo, "update_profile", AsyncMock(return_value=None))
    monkeypatch.setattr(server.repo, "get_all_progress", AsyncMock(return_value=progresses))
    monkeypatch.setattr(server.repo, "find_published_words_by_exam", AsyncMock(return_value=exam_words))
    monkeypatch.setattr(server.repo, "get_answer_events_since", AsyncMock(return_value=[]))

    client = TestClient(server.app)
    headers = {"Authorization": f"Bearer {tok}"}

    # Every new endpoint requires authentication.
    for method, path in (
        ("get", "/api/raman/syllabus/exams"),
        ("get", "/api/raman/syllabus/ielts_academic"),
        ("post", "/api/raman/syllabus/ask"),
        ("get", "/api/raman/quick-actions"),
        ("get", "/api/raman/study-plan"),
    ):
        res = client.post(path, json={"message": "x"}) if method == "post" else client.get(path)
        assert res.status_code == 401, path

    # Catalogue: registration is reported, verified syllabus is not claimed.
    r_exams = client.get("/api/raman/syllabus/exams", headers=headers)
    assert r_exams.status_code == 200
    cat = r_exams.json()
    assert cat["approved_records_in_dataset"] == 0
    assert cat["exams_with_verified_syllabus"] == 0
    assert len(cat["exams"]) == len(esl.list_exams())
    assert all(e["has_verified_syllabus"] is False for e in cat["exams"])
    assert [c["exam_id"] for c in cat["catalogue_candidates_for_target"]] == [
        "ielts_academic", "ielts_general_training"]

    # One exam: empty verified block, catalogue kept separate, citations present.
    r_one = client.get("/api/raman/syllabus/ielts_academic", headers=headers)
    assert r_one.status_code == 200
    one = r_one.json()
    assert one["verified"]["is_empty"] is True
    assert one["verified"]["topics"] == []
    assert one["catalogue"]["official_name"] == "IELTS Academic"
    assert one["citations"][0]["source_verified"] is True
    assert one["verified_audit"]["passed"] is True
    assert "No human-reviewed syllabus" in one["honest_statement"]
    assert client.get("/api/raman/syllabus/not_a_real_exam", headers=headers).status_code == 404

    # Ask: grounded, honest, and never stored (no conversation is created).
    before = len(_raman_conversations(server))
    r_ask = client.post("/api/raman/syllabus/ask", headers=headers, json={
        "message": "What should I study for IELTS Academic vocabulary?"})
    assert r_ask.status_code == 200
    ask = r_ask.json()
    assert ask["is_syllabus_question"] is True
    assert ask["conversation_stored"] is False
    assert ask["syllabus"]["intent"] == "exam_vocabulary_scope"
    assert ask["syllabus"]["primary_exam_id"] == "ielts_academic"
    assert ask["syllabus"]["retrieval"]["verified"]["is_empty"] is True
    assert ask["syllabus"]["verified_audit"]["passed"] is True
    assert "No human-reviewed syllabus is available for IELTS Academic" in ask["reply"]
    assert ask["validation"]["ok"] is True
    assert len(_raman_conversations(server)) == before, "syllabus questions must not be stored"

    # A non-syllabus question is handed back to ordinary tutoring.
    r_plain = client.post("/api/raman/syllabus/ask", headers=headers, json={
        "message": "What is the difference between affect and effect?"})
    assert r_plain.status_code == 200 and r_plain.json()["is_syllabus_question"] is False
    assert r_plain.json()["quick_actions"]

    # Quick actions: built from the learner's own FSRS-6 due count and exam goal.
    r_qa = client.get("/api/raman/quick-actions", headers=headers)
    assert r_qa.status_code == 200
    qa = r_qa.json()
    assert qa["target_exam_slug"] == "ielts"
    assert qa["has_verified_syllabus"] is False
    assert qa["fsrs_authoritative"] is True
    keys = {a["key"]: a for a in qa["quick_actions"]}
    assert keys["review_due"]["label"] == "Review 1 due"      # the one overdue progress row
    assert keys["review_due"]["href"] == "/review"
    assert keys["todays_plan"]["href"] == "/plan"
    assert keys["syllabus"]["href"] == "/exam/ielts"

    # Study plan: delegated to exam_intelligence; FSRS-6 stays authoritative.
    r_plan = client.get("/api/raman/study-plan?horizon_days=30", headers=headers)
    assert r_plan.status_code == 200
    plan = r_plan.json()
    assert plan["fsrs_authoritative"] is True
    assert plan["readiness"]["fsrs_authoritative"] is True
    assert plan["pathway"]["fsrs_authoritative"] is True
    assert plan["daily_plan"]["fsrs_authoritative"] is True
    assert plan["horizon_plan"]["days_left"] == 30
    assert plan["planner"].startswith("exam_intelligence")
    assert "mistake_analysis" in plan and "error_summary" in plan["mistake_analysis"]
    assert plan["daily_plan"]["remaining_new_words"] == 1     # 2 published words, 1 started

    # Privacy: no admin route exposes syllabus questions or their replies.
    assert client.get("/api/admin/raman/syllabus", headers={"Authorization": f"Bearer {tok_adm}"}).status_code == 404
    assert client.get("/api/admin/raman/quick-actions", headers={"Authorization": f"Bearer {tok_adm}"}).status_code == 404


def _raman_conversations(server_module):
    import raman as _raman
    return _raman.raman_store.list_conversations("u_syl")


def test_new_raman_routes_are_learner_scoped_and_add_no_admin_surface():
    import server
    paths = server.app.openapi()["paths"]
    raman_paths = sorted(p for p in paths if "raman" in p)
    assert "/api/raman/syllabus/exams" in raman_paths
    assert "/api/raman/syllabus/{exam_id}" in raman_paths
    assert "/api/raman/syllabus/ask" in raman_paths
    assert "/api/raman/quick-actions" in raman_paths
    assert "/api/raman/study-plan" in raman_paths
    # Phase 6/11 add no admin surface: the admin-visible Raman routes are exactly the two
    # pre-existing aggregate counters, and none of the new routes sits under /api/admin.
    admin_raman = [p for p in raman_paths if "admin" in p]
    assert admin_raman == ["/api/admin/raman/feedback", "/api/admin/raman/metrics"], admin_raman
    for new_path in (
        "/api/raman/syllabus/exams", "/api/raman/syllabus/{exam_id}", "/api/raman/syllabus/ask",
        "/api/raman/quick-actions", "/api/raman/study-plan",
    ):
        assert "admin" not in new_path
        methods = set()
        for method in paths[new_path]:
            methods.add(method)
        assert methods <= {"get", "post"}, (new_path, methods)


def test_xp_rule_is_untouched():
    """Phase 11 must not change XP: +10 correct / +2 incorrect, granted only by the answer flow."""
    source = open(os.path.join(BACKEND_DIR, "server.py"), encoding="utf-8").read()
    assert source.count("xp_gain = 10 if correct else 2") == 3
    assert "xp_gain = 10 if correct" in source and "else 2" in source
    raman_src = open(os.path.join(BACKEND_DIR, "raman.py"), encoding="utf-8").read()
    syl_src = open(os.path.join(BACKEND_DIR, "raman_syllabus.py"), encoding="utf-8").read()
    for src in (raman_src, syl_src):
        assert "increment_user_xp" not in src
        assert "award_xp" not in src
        assert "xp_gain" not in src
