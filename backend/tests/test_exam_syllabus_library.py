"""Global exam syllabus library tests (M3/M4): dataset integrity, provenance honesty, topic
hierarchy, word de-duplication and the library's own status reporting."""
from __future__ import annotations

import os
import sys

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

import exam_syllabus_library as esl  # noqa: E402
import indian_exam_content as iec  # noqa: E402

LIB = esl.load_library()
EXAMS = LIB["exams"]
TOPICS = LIB["topics"]
VSETS = LIB["vocabulary_sets"]
LINKS = LIB["word_exam_links"]
ALL_RECORDS = [*EXAMS, *TOPICS, *VSETS, *LINKS]


def test_dataset_loads_and_is_cached():
    assert LIB["dataset_id"] == "global_exam_syllabus_v1"
    assert LIB["schema_version"] == 1
    # Self-contained: the cache is established inside the test rather than relying on the
    # module-level LIB still being the cached object. Another test module importing this package
    # may legitimately call reset_cache(), and that must not fail an unrelated assertion here.
    esl.reset_cache()
    first = esl.load_library()
    assert esl.load_library() is first, "load_library must return the cached object, not re-read the file"
    esl.reset_cache()
    fresh = esl.load_library()
    assert fresh is not first and fresh["dataset_id"] == first["dataset_id"]


def test_library_is_structurally_sound():
    report = esl.validate_library()
    assert report["ok"] is True, report["issues"][:20]
    assert report["counts"]["exams"] == len(EXAMS)
    assert report["counts"]["unique_lemmas"] == len({w.lower() for s in VSETS for w in s["word_refs"]})


def test_every_exam_has_all_required_keys():
    assert len(EXAMS) >= 50, "the library must cover the exams the phase brief names"
    for exam in EXAMS:
        missing = [f for f in esl.REQUIRED_EXAM_FIELDS if f not in exam]
        assert not missing, (exam.get("exam_id"), missing)


def test_every_provenance_class_is_one_of_the_four():
    assert esl.PROVENANCE_CLASSES == (
        "official_published_syllabus",
        "official_format_description",
        "expert_curated_exam_aligned",
        "ai_generated_draft_pending_review",
    )
    for record in ALL_RECORDS:
        if "provenance_class" in record:
            assert record["provenance_class"] in esl.PROVENANCE_CLASSES, record


def test_every_review_status_comes_from_indian_exam_content():
    for record in ALL_RECORDS:
        if "review_status" in record:
            assert record["review_status"] in iec.REVIEW_STATUSES, record


def test_nothing_is_approved_because_human_review_has_not_happened():
    for record in ALL_RECORDS:
        assert record.get("review_status") != "approved", record
    assert esl.library_status()["approved_total"] == 0


def test_approved_only_returns_empty_today():
    assert esl.approved_only(EXAMS) == []
    assert esl.approved_only(TOPICS) == []
    assert esl.approved_only(VSETS) == []
    assert esl.approved_only(ALL_RECORDS) == []
    # and it is a real filter, not a constant
    assert esl.approved_only([{"review_status": "approved", "x": 1}]) == [{"review_status": "approved", "x": 1}]


def test_no_source_claims_verification_without_a_real_recorded_status():
    for exam in EXAMS:
        status = exam["source_http_status"]
        if exam["source_verified"]:
            assert isinstance(status, int) and 200 <= status < 400, exam["exam_id"]
            assert exam["review_status"] == "pending_review", exam["exam_id"]
        else:
            # an unverified source must record why, and may never be treated as reviewed content
            assert exam["review_status"] == "research", exam["exam_id"]
            assert exam["notes"].strip(), exam["exam_id"]
        assert exam["source_verification_date"], exam["exam_id"]
        assert exam["official_source_url"].startswith("https://"), exam["exam_id"]


def test_unreachable_sources_record_the_failure_instead_of_claiming_success():
    unreachable = [e for e in EXAMS if e["source_http_status"] is None]
    assert unreachable, "the dataset must keep the exams whose authority could not be reached"
    for exam in unreachable:
        assert exam["source_verified"] is False
        assert exam["review_status"] == "research"
        assert exam["notes"].strip()
    # the SSC portal is known to time out from CI/sandboxes; it must not have been silently replaced
    ssc = [e for e in EXAMS if e["exam_id"].startswith("ssc_")]
    assert ssc
    for exam in ssc:
        assert exam["official_source_url"] == "https://ssc.gov.in/"
        assert exam["source_verified"] is False


def test_every_official_source_url_is_on_the_issuing_authority_domain():
    for exam in EXAMS:
        assert esl.is_authority_domain(exam["exam_id"], exam["official_source_url"]), exam["exam_id"]


def test_no_generated_wordlist_is_labelled_an_official_exam_wordlist():
    for vset in VSETS:
        assert vset["provenance_class"] == "expert_curated_exam_aligned", vset["set_id"]
    for link in LINKS:
        assert link["relevance_basis"].startswith("expert_curated_exam_aligned:"), link
    # vocabulary_topics carry their own provenance so they can never be read as an official list
    for exam in EXAMS:
        for entry in exam["vocabulary_topics"]:
            assert isinstance(entry, dict), exam["exam_id"]
            assert entry["provenance_class"] == "expert_curated_exam_aligned", exam["exam_id"]


def test_topic_parent_always_resolves_and_the_hierarchy_is_acyclic():
    ids = {t["topic_id"] for t in TOPICS}
    assert len(ids) == len(TOPICS), "topic ids must be unique"
    for topic in TOPICS:
        parent = topic["parent_topic_id"]
        if parent is None:
            continue
        assert parent in ids, topic["topic_id"]
        assert parent != topic["topic_id"], topic["topic_id"]
        # walking up must terminate at a root
        seen, cursor, depth = {topic["topic_id"]}, parent, 0
        while cursor is not None:
            assert cursor not in seen or depth == 0, f"cycle at {topic['topic_id']}"
            seen.add(cursor)
            cursor = esl.get_topic(cursor)["parent_topic_id"]
            depth += 1
            assert depth < 10, f"hierarchy too deep at {topic['topic_id']}"


def test_topic_references_always_resolve():
    set_ids = {s["set_id"] for s in VSETS}
    source_ids = {s["source_id"] for s in LIB["sources"]}
    exam_ids = {e["exam_id"] for e in EXAMS}
    for topic in TOPICS:
        assert topic["exam_id"] in exam_ids, topic["topic_id"]
        for sid in topic["vocabulary_set_ids"]:
            assert sid in set_ids, (topic["topic_id"], sid)
        assert topic["source_references"], topic["topic_id"]
        for ref in topic["source_references"]:
            assert ref in source_ids, (topic["topic_id"], ref)


def test_a_word_is_never_duplicated_as_a_record_across_exams():
    owner: dict[str, str] = {}
    for vset in VSETS:
        for lemma in vset["word_refs"]:
            key = lemma.strip().lower()
            assert key not in owner, f"{lemma!r} is a duplicate record in {vset['set_id']} and {owner.get(key)}"
            owner[key] = vset["set_id"]
    # exam relevance is a link, never a copy: the same lemma may reach many exams
    shared = [lemma for lemma in owner if len(esl.exams_for_word(lemma)) > 1]
    assert shared, "the link model must let one word record serve several exams"
    # and every link points at a known lemma, exam and topic
    topic_ids = {t["topic_id"] for t in TOPICS}
    exam_ids = {e["exam_id"] for e in EXAMS}
    for link in LINKS:
        assert link["lemma"].strip().lower() in owner, link
        assert link["exam_id"] in exam_ids, link
        assert link["topic_id"] in topic_ids, link
    assert len({(l["lemma"], l["exam_id"], l["topic_id"]) for l in LINKS}) == len(LINKS)


def test_words_for_exam_is_deduplicated_and_sorted():
    for exam_id in ("gre_verbal_reasoning", "toefl_ibt", "cambridge_c2_proficiency"):
        words = esl.words_for_exam(exam_id)
        assert words, exam_id
        assert words == sorted(set(words)), exam_id
    assert esl.words_for_exam("ssc_cgl") == [], "an exam with no syllabus has no linked words"
    assert esl.words_for_exam("does_not_exist") == []


def test_lookup_helpers_filter_and_miss_cleanly():
    assert esl.get_exam("ielts_academic")["official_name"] == "IELTS Academic"
    assert esl.get_exam("IELTS_ACADEMIC")["exam_id"] == "ielts_academic", "lookup is case-insensitive"
    assert esl.get_exam("not_a_real_exam") is None
    assert esl.get_topic("not_a_real_topic") is None
    assert esl.get_vocabulary_set("not_a_real_set") is None

    indian = esl.list_exams(category="indian_competitive")
    assert indian and all(e["country_region"] == "india" for e in indian)
    assert esl.list_exams(country="india") and esl.list_exams(category="nope") == []

    sections = esl.get_sections("toeic_listening_reading")
    assert [s["name"] for s in sections] == ["Listening Section", "Reading Section"]
    assert esl.get_sections("ssc_cgl") == []

    roots = esl.get_topics("toefl_ibt", parent_topic_id="__root__")
    assert roots and all(t["parent_topic_id"] is None for t in roots)
    children = esl.get_topics("toefl_ibt", parent_topic_id=roots[0]["topic_id"])
    assert all(t["parent_topic_id"] == roots[0]["topic_id"] for t in children)
    assert esl.get_topics("toefl_ibt", section="Reading")

    sets = esl.get_vocabulary_sets("gre_verbal_reasoning")
    assert sets and len({s["set_id"] for s in sets}) == len(sets)


def test_returned_records_are_copies_so_callers_cannot_mutate_the_cache():
    exam = esl.get_exam("ielts_academic")
    exam["official_name"] = "tampered"
    assert esl.get_exam("ielts_academic")["official_name"] == "IELTS Academic"


def test_library_status_is_honest_about_what_it_is():
    status = esl.library_status()
    assert status["live_database_queried"] is False
    assert status["generation_jobs"]["available"] is False
    assert status["generation_jobs"]["reason"]
    assert "generation-job" in status["generation_jobs"]["reason"]
    assert status["exams_registered"] == len(EXAMS)
    assert (status["exams_with_syllabus"] + status["exams_with_incomplete_syllabus"]
            + status["exams_without_syllabus"]) == len(EXAMS)
    assert status["topics_total"] == len(TOPICS)
    assert sum(status["topics_by_review_status"].values()) == len(TOPICS)
    assert sum(status["exams_by_review_status"].values()) == len(EXAMS)
    assert status["exams_by_review_status"]["approved"] == 0
    assert status["exams_by_provenance_class"]["ai_generated_draft_pending_review"] == 0
    assert status["sources_verified"] + status["sources_unverified"] == len(EXAMS)
    assert set(status["topics_by_review_status"]) == set(iec.REVIEW_STATUSES)


def test_coverage_report_counts_every_exam_by_provenance_and_review_status():
    rows = esl.coverage_report()
    assert len(rows) == len(EXAMS)
    by_id = {r["exam_id"]: r for r in rows}
    for exam in EXAMS:
        row = by_id[exam["exam_id"]]
        assert set(row["counts_by_provenance_class"]) == set(esl.PROVENANCE_CLASSES)
        assert set(row["counts_by_review_status"]) == set(iec.REVIEW_STATUSES)
        assert row["counts_by_review_status"]["approved"] == 0
        assert sum(row["counts_by_provenance_class"].values()) >= 1
        assert row["topics"] == len(esl.get_topics(exam["exam_id"]))
        assert row["linked_lemmas"] == len(esl.words_for_exam(exam["exam_id"]))
    gre = by_id["gre_verbal_reasoning"]
    assert gre["provenance_class"] == "official_format_description" and gre["topics"] >= 3


def test_the_phase_brief_exams_are_all_registered():
    required = {
        "ielts_academic", "ielts_general_training", "toefl_ibt", "pte_academic",
        "duolingo_english_test", "toeic_listening_reading", "toeic_speaking_writing",
        "cambridge_a2_key", "cambridge_b1_preliminary", "cambridge_b2_first", "cambridge_c1_advanced",
        "cambridge_c2_proficiency", "celpip_general", "oet", "languagecert_international_esol",
        "trinity_ise", "linguaskill",
        "gre_verbal_reasoning", "gmat_verbal_reasoning", "sat_reading_writing", "act_english_reading",
        "lsat_reading_comprehension",
        "ssc_cgl", "ssc_chsl", "ssc_cpo", "ssc_mts", "ibps_po", "ibps_clerk", "sbi_po", "sbi_clerk",
        "upsc_cds", "upsc_nda", "afcat", "cat_varc", "xat_verbal_ability", "cuet_ug_english",
        "rpsc_ras",
    }
    registered = {e["exam_id"] for e in EXAMS}
    assert not required - registered, sorted(required - registered)


def test_exams_with_a_fetched_source_carry_the_facts_that_source_published():
    toeic = esl.get_exam("toeic_listening_reading")
    assert toeic["provenance_class"] == "official_published_syllabus"
    listening, reading = toeic["sections"]
    assert (listening["parts"], listening["questions"]) == (4, 100)
    assert (reading["parts"], reading["questions"]) == (3, 100)
    assert "Incomplete Sentences" in toeic["question_types"]

    gre = esl.get_exam("gre_verbal_reasoning")
    assert gre["reading_skills"], "the GRE page publishes an explicit ability list"
    assert "Text Completion" in gre["question_types"]

    sat = esl.get_exam("sat_reading_writing")
    assert len(sat["reading_skills"]) == 4, "the four published SAT content domains"


def test_unsourced_fields_are_empty_rather_than_guessed():
    for exam_id in ("ssc_cgl", "afcat", "languagecert_international_esol", "gmat_verbal_reasoning"):
        exam = esl.get_exam(exam_id)
        assert exam["sections"] == []
        assert exam["question_types"] == []
        assert exam["vocabulary_topics"] == []
        assert exam["cefr_mapping"] is None
        assert exam["syllabus_version"] is None
        assert esl.get_topics(exam_id) == []
    # a 2xx that served no authority content is still recorded as unverified, with the reason
    gmat = esl.get_exam("gmat_verbal_reasoning")
    assert gmat["source_http_status"] == 200 and gmat["source_verified"] is False
    assert "firewall" in gmat["notes"].lower()


def test_sources_log_matches_the_dataset():
    import json
    path = os.path.join(BACKEND_DIR, "data", esl.SOURCES_LOG_FILENAME)
    with open(path, "r", encoding="utf-8") as fh:
        log = json.load(fh)
    assert log["dataset_id"] == LIB["dataset_id"]
    canonical = {e["exam_id"]: e for e in log["entries"] if e["attempt"] == "canonical"}
    assert set(canonical) == {e["exam_id"] for e in EXAMS}
    for exam in EXAMS:
        entry = canonical[exam["exam_id"]]
        assert entry["requested_url"] == exam["official_source_url"]
        assert entry["checked_at"] == exam["source_verification_date"]
        assert entry["authority_content_served"] == exam["source_verified"]
        if entry["http_status"] is None:
            assert entry["transport_error"], exam["exam_id"]
